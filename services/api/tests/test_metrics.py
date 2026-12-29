"""Internal Prometheus-compatible HTTP metrics endpoint (`/internal/metrics`)."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from tcg_api.app import create_app
from tcg_api.config import get_settings


@pytest.fixture(autouse=True)
def _reset_settings() -> None:
    get_settings.cache_clear()


def test_internal_metrics_exposes_http_counters_and_latency_histogram() -> None:
    with TestClient(create_app()) as client:
        assert client.get("/health").status_code == 200
        response = client.get("/internal/metrics")

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/plain")
    body = response.text
    assert "tcg_api_http_requests_total" in body
    assert 'method="GET",route="/health",status="200"' in body
    assert "tcg_api_http_request_duration_seconds_bucket" in body
    assert 'le="0.25"' in body


def test_internal_metrics_never_leaks_raw_404_paths() -> None:
    with TestClient(create_app()) as client:
        assert client.get("/secret-user-path-42").status_code == 404
        response = client.get("/internal/metrics")

    assert response.status_code == 200
    assert "secret-user-path-42" not in response.text
    assert 'route="unmatched",status="404"' in response.text


def test_internal_metrics_enforces_internal_token_when_configured(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("TCG_API_INTERNAL_TOKEN", "metrics-secret")
    get_settings.cache_clear()

    with TestClient(create_app()) as client:
        assert client.get("/internal/metrics").status_code == 404
        ok = client.get("/internal/metrics", headers={"X-Internal-Token": "metrics-secret"})
        assert ok.status_code == 200


def test_internal_metrics_is_omitted_from_frontend_openapi_schema() -> None:
    schema = create_app().openapi()
    assert "/internal/metrics" not in schema["paths"]
