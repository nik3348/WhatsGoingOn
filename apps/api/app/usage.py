"""Daily ask allowances: client-IP resolution and persisted counters.

Counters live in the `ask_usage` table (one row per identity per UTC day)
so allowances survive restarts and increments are atomic across processes:
each increment is a single INSERT ... ON CONFLICT DO UPDATE ... RETURNING.
The caller owns the transaction — `check_and_record` flushes but does not
commit; commit right after the decision so the count persists whether the
ask is allowed (provider calls follow) or denied (429 follows).
"""

from __future__ import annotations

import math
from collections.abc import Collection, Mapping
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta

from sqlalchemy import update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.models import AskUsage

GLOBAL_KIND = "global"
GLOBAL_KEY = "all"


def resolve_client_ip(
    peer_ip: str | None,
    headers: Mapping[str, str],
    trusted_proxies: Collection[str],
) -> str:
    """Resolve the real client IP for guest keying (design §6.11).

    Forwarded headers are honoured only when the direct peer is a trusted
    proxy: `CF-Connecting-IP` first (set by Cloudflare's edge; trustworthy
    because the tunnel is the sole ingress), then the rightmost
    `X-Forwarded-For` hop that is not itself a trusted proxy.
    """
    peer = (peer_ip or "").strip()
    if peer not in trusted_proxies:
        return peer or "unknown"

    lowered = {key.lower(): value for key, value in headers.items()}
    cf_ip = lowered.get("cf-connecting-ip", "").strip()
    if cf_ip:
        return cf_ip

    hops = [
        part.strip()
        for part in lowered.get("x-forwarded-for", "").split(",")
        if part.strip()
    ]
    for hop in reversed(hops):
        if hop not in trusted_proxies:
            return hop
    if hops:
        return hops[0]
    return peer


def utc_today(now: datetime) -> date:
    """UTC calendar day of a timezone-aware datetime."""
    return now.astimezone(UTC).date()


def seconds_until_midnight(now: datetime) -> int:
    """Ceiling of seconds until the next UTC midnight, minimum 1."""
    utc_now = now.astimezone(UTC)
    next_midnight = datetime.combine(
        utc_now.date() + timedelta(days=1), time.min, tzinfo=UTC
    )
    return max(1, math.ceil((next_midnight - utc_now).total_seconds()))


@dataclass(frozen=True, slots=True)
class LimitDecision:
    allowed: bool
    reason: str | None
    retry_after_seconds: int


def _increment(session: Session, kind: str, key: str, day: date) -> int:
    """Atomically increment one counter and return its new count."""
    statement = (
        insert(AskUsage)
        .values(identity_kind=kind, identity_key=key, day=day, count=1)
        .on_conflict_do_update(
            index_elements=["identity_kind", "identity_key", "day"],
            set_={"count": AskUsage.count + 1},
        )
        .returning(AskUsage.count)
    )
    count = session.scalar(statement)
    session.flush()
    assert count is not None  # RETURNING always yields the row just upserted
    return int(count)


def _decrement(session: Session, kind: str, key: str, day: date) -> None:
    """Undo one increment from this transaction (denied asks net to zero).

    The row lock from `_increment` is held until the caller commits, so
    concurrent transactions serialize on the net value and the count
    cannot drop below what this transaction added.
    """
    session.execute(
        update(AskUsage)
        .where(
            AskUsage.identity_kind == kind,
            AskUsage.identity_key == key,
            AskUsage.day == day,
        )
        .values(count=AskUsage.count - 1)
    )
    session.flush()


def check_and_record(
    session: Session,
    *,
    identity_kind: str,
    identity_key: str,
    identity_limit: int,
    global_limit: int,
    now: datetime,
) -> LimitDecision:
    """Increment the applicable counters and decide whether the ask may proceed.

    Global is checked first, then the identity counter. A limit of 0 (or
    negative) disables that tier entirely — no row is written. Increments
    happen before the comparison (race-safe), but a denied ask compensates:
    every counter it touched is decremented back in this transaction, so
    denied retries consume no allowance and cannot burn the global budget.
    """
    day = utc_today(now)

    if (
        global_limit > 0
        and _increment(session, GLOBAL_KIND, GLOBAL_KEY, day) > global_limit
    ):
        _decrement(session, GLOBAL_KIND, GLOBAL_KEY, day)
        return LimitDecision(
            allowed=False,
            reason="global_limit",
            retry_after_seconds=seconds_until_midnight(now),
        )

    if identity_limit > 0:
        new_count = _increment(session, identity_kind, identity_key, day)
        if new_count > identity_limit:
            _decrement(session, identity_kind, identity_key, day)
            if global_limit > 0:
                _decrement(session, GLOBAL_KIND, GLOBAL_KEY, day)
            reason = "user_limit" if identity_kind == "user" else "guest_limit"
            return LimitDecision(
                allowed=False,
                reason=reason,
                retry_after_seconds=seconds_until_midnight(now),
            )

    return LimitDecision(allowed=True, reason=None, retry_after_seconds=0)
