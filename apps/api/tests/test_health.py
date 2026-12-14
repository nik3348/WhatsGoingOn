"""Unit tests for GET /health (DB ping stubbed; live check is Step 0a smoke)."""

import pytest
from fastapi.testclient import TestClient

import app.main as main_module
from app.main import app

client = TestClient(app)


def test_health_ok_when_db_answers(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(main_module, "ping_db", lambda: True)

    response = client.get("/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok", "db": "ok"}


def test_health_503_when_db_down(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(main_module, "ping_db", lambda: False)

    response = client.get("/health")

    assert response.status_code == 503
    assert response.json() == {"status": "error", "db": "unavailable"}


def test_health_allows_web_origin(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(main_module, "ping_db", lambda: True)

    response = client.get("/health", headers={"Origin": "http://localhost:3000"})

    assert response.headers["access-control-allow-origin"] == "http://localhost:3000"
