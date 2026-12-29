"""Defense-in-depth token gate for `/internal/*` endpoints."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from tcg_api.app import create_app
from tcg_api.config import get_settings


@pytest.fixture(autouse=True)
def _clear_settings_cache() -> None:
    get_settings.cache_clear()


def test_internal_route_rejects_missing_token_when_configured(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("TCG_API_INTERNAL_TOKEN", "s3cr3t-internal-token")
    get_settings.cache_clear()

    with TestClient(create_app()) as client:
        response = client.get("/internal/annotation/images")

    assert response.status_code == 404


def test_internal_route_rejects_wrong_token_when_configured(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("TCG_API_INTERNAL_TOKEN", "s3cr3t-internal-token")
    get_settings.cache_clear()

    with TestClient(create_app()) as client:
        response = client.get(
            "/internal/annotation/images",
            headers={"X-Internal-Token": "wrong-token"},
        )

    assert response.status_code == 404


def test_internal_route_accepts_matching_token_when_configured(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("TCG_API_INTERNAL_TOKEN", "s3cr3t-internal-token")
    get_settings.cache_clear()

    with TestClient(create_app()) as client:
        response = client.get(
            "/internal/annotation/images",
            headers={"X-Internal-Token": "s3cr3t-internal-token"},
        )

    # Without a configured database the route proceeds past auth and answers 503.
    assert response.status_code == 503


def test_internal_route_allows_unauthenticated_when_token_unset(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("TCG_API_INTERNAL_TOKEN", raising=False)
    get_settings.cache_clear()

    with TestClient(create_app()) as client:
        response = client.get("/internal/annotation/images")

    assert response.status_code == 503
