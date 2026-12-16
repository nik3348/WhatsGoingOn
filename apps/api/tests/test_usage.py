"""Client-IP resolution and daily usage counter tests."""

from collections.abc import Iterator
from datetime import UTC, datetime, timedelta, timezone

import pytest
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.db import SessionLocal, ping_db
from app.models import AskUsage
from app.usage import (
    check_and_record,
    resolve_client_ip,
    seconds_until_midnight,
    utc_today,
)


def test_untrusted_peer_headers_are_ignored() -> None:
    headers = {
        "cf-connecting-ip": "203.0.113.7",
        "x-forwarded-for": "203.0.113.7",
    }
    assert resolve_client_ip("198.51.100.9", headers, {"127.0.0.1"}) == "198.51.100.9"


def test_trusted_peer_cf_header_wins() -> None:
    headers = {"cf-connecting-ip": "203.0.113.7", "x-forwarded-for": "198.51.100.1"}
    assert resolve_client_ip("127.0.0.1", headers, {"127.0.0.1"}) == "203.0.113.7"


def test_trusted_peer_cf_header_key_is_case_insensitive() -> None:
    headers = {"CF-Connecting-IP": "203.0.113.8"}
    assert resolve_client_ip("127.0.0.1", headers, {"127.0.0.1"}) == "203.0.113.8"


def test_trusted_peer_xff_walks_past_trusted_hops() -> None:
    trusted = {"10.0.0.9", "2.2.2.2"}
    assert (
        resolve_client_ip("10.0.0.9", {"x-forwarded-for": "1.1.1.1, 2.2.2.2"}, trusted)
        == "1.1.1.1"
    )
    assert (
        resolve_client_ip("10.0.0.9", {"x-forwarded-for": "10.0.0.9, 2.2.2.2"}, trusted)
        == "10.0.0.9"
    )


def test_unknown_peer_fallback() -> None:
    assert resolve_client_ip(None, {}, {"127.0.0.1"}) == "unknown"
    assert resolve_client_ip("  ", {}, set()) == "unknown"


@pytest.mark.parametrize(
    ("now", "expected"),
    [
        (datetime(2026, 1, 1, 0, 0, tzinfo=UTC), 86400),
        (datetime(2026, 1, 1, 12, 0, tzinfo=UTC), 43200),
        (datetime(2026, 1, 1, 23, 59, 59, tzinfo=UTC), 1),
    ],
)
def test_seconds_until_midnight(now: datetime, expected: int) -> None:
    assert seconds_until_midnight(now) == expected


def test_utc_today_converts_to_utc() -> None:
    # 2026-01-01 01:00 at +02:00 is still 2025-12-31 in UTC.
    now = datetime(2026, 1, 1, 1, 0, tzinfo=timezone(timedelta(hours=2)))
    assert utc_today(now).isoformat() == "2025-12-31"


@pytest.fixture
def db_session() -> Iterator[Session]:
    if not ping_db():
        pytest.skip("PostgreSQL is not reachable; skipping usage tests")
    with SessionLocal() as session:
        yield session


def _cleanup_day(session: Session, now: datetime) -> None:
    session.execute(delete(AskUsage).where(AskUsage.day == utc_today(now)))
    session.commit()


def _count(session: Session, *, kind: str, key: str, now: datetime) -> int:
    row = session.scalar(
        select(AskUsage).where(
            AskUsage.identity_kind == kind,
            AskUsage.identity_key == key,
            AskUsage.day == utc_today(now),
        )
    )
    return row.count if row is not None else 0


def test_check_and_record_increments_then_denies_at_limit(
    db_session: Session,
) -> None:
    now = datetime(2031, 1, 1, tzinfo=UTC)
    try:
        first = check_and_record(
            db_session,
            identity_kind="guest_ip",
            identity_key="198.51.100.9",
            identity_limit=2,
            global_limit=0,
            now=now,
        )
        second = check_and_record(
            db_session,
            identity_kind="guest_ip",
            identity_key="198.51.100.9",
            identity_limit=2,
            global_limit=0,
            now=now,
        )
        third = check_and_record(
            db_session,
            identity_kind="guest_ip",
            identity_key="198.51.100.9",
            identity_limit=2,
            global_limit=0,
            now=now,
        )
        db_session.commit()

        assert first.allowed and first.reason is None
        assert second.allowed
        assert not third.allowed
        assert third.reason == "guest_limit"
        assert third.retry_after_seconds >= 1
        # Denied asks net to zero: the third call's increment is compensated,
        # so repeated denied retries cannot burn allowance (or the global cap).
        assert _count(db_session, kind="guest_ip", key="198.51.100.9", now=now) == 2
    finally:
        _cleanup_day(db_session, now)


def test_check_and_record_global_checked_first(db_session: Session) -> None:
    now = datetime(2031, 1, 2, tzinfo=UTC)
    try:
        first = check_and_record(
            db_session,
            identity_kind="guest_ip",
            identity_key="198.51.100.10",
            identity_limit=50,
            global_limit=1,
            now=now,
        )
        second = check_and_record(
            db_session,
            identity_kind="guest_ip",
            identity_key="198.51.100.11",
            identity_limit=50,
            global_limit=1,
            now=now,
        )
        db_session.commit()

        assert first.allowed
        assert not second.allowed
        assert second.reason == "global_limit"
    finally:
        _cleanup_day(db_session, now)


def test_identity_denials_do_not_burn_global_budget(db_session: Session) -> None:
    now = datetime(2031, 1, 5, tzinfo=UTC)
    try:
        first = check_and_record(
            db_session,
            identity_kind="guest_ip",
            identity_key="198.51.100.20",
            identity_limit=1,
            global_limit=2,
            now=now,
        )
        assert first.allowed

        # Repeated denials for the capped guest must not consume global budget.
        for _ in range(5):
            denied = check_and_record(
                db_session,
                identity_kind="guest_ip",
                identity_key="198.51.100.20",
                identity_limit=1,
                global_limit=2,
                now=now,
            )
            assert not denied.allowed
            assert denied.reason == "guest_limit"
        db_session.commit()
        assert _count(db_session, kind="global", key="all", now=now) == 1

        # A different guest still has the second global slot.
        other = check_and_record(
            db_session,
            identity_kind="guest_ip",
            identity_key="198.51.100.21",
            identity_limit=1,
            global_limit=2,
            now=now,
        )
        db_session.commit()
        assert other.allowed
    finally:
        _cleanup_day(db_session, now)


def test_check_and_record_zero_limit_disables_tier(db_session: Session) -> None:
    now = datetime(2031, 1, 3, tzinfo=UTC)
    try:
        for _ in range(5):
            decision = check_and_record(
                db_session,
                identity_kind="guest_ip",
                identity_key="198.51.100.12",
                identity_limit=0,
                global_limit=0,
                now=now,
            )
            assert decision.allowed
        db_session.commit()

        assert _count(db_session, kind="guest_ip", key="198.51.100.12", now=now) == 0
        assert _count(db_session, kind="global", key="all", now=now) == 0
    finally:
        _cleanup_day(db_session, now)


def test_check_and_record_user_reason(db_session: Session) -> None:
    now = datetime(2031, 1, 4, tzinfo=UTC)
    try:
        check_and_record(
            db_session,
            identity_kind="user",
            identity_key="42",
            identity_limit=1,
            global_limit=0,
            now=now,
        )
        denied = check_and_record(
            db_session,
            identity_kind="user",
            identity_key="42",
            identity_limit=1,
            global_limit=0,
            now=now,
        )
        db_session.commit()

        assert not denied.allowed
        assert denied.reason == "user_limit"
    finally:
        _cleanup_day(db_session, now)
