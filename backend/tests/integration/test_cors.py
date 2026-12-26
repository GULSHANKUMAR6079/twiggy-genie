"""Focused CORS policy regression tests verifying explicit origin enforcement."""

from __future__ import annotations

from collections.abc import Generator

import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings, get_settings
from app.main import create_app


@pytest.fixture
def configured_cors_client(
    seeded_db_url: str, monkeypatch: pytest.MonkeyPatch
) -> Generator[TestClient, None, None]:
    monkeypatch.setenv(
        "CORS_ORIGINS",
        "https://frontend-six-gamma-m0pzlon78d.vercel.app/, http://localhost:5173, http://127.0.0.1:5173",
    )
    get_settings.cache_clear()
    try:
        app = create_app()
        with TestClient(app) as tc:
            yield tc
    finally:
        get_settings.cache_clear()


def test_cors_default_settings_support_local_dev_without_wildcard():
    settings = Settings(_env_file=None)  # type: ignore[call-arg]
    assert settings.cors_origin_list == [
        "http://localhost:5173",
        "http://127.0.0.1:5173",
    ]
    assert "*" not in settings.cors_origin_list


def test_cors_allows_configured_production_and_local_origins_with_credentials(
    configured_cors_client: TestClient,
):
    allowed_origins = [
        "https://frontend-six-gamma-m0pzlon78d.vercel.app",
        "http://localhost:5173",
        "http://127.0.0.1:5173",
    ]
    for origin in allowed_origins:
        preflight = configured_cors_client.options(
            "/api/users/me",
            headers={
                "Origin": origin,
                "Access-Control-Request-Method": "GET",
                "Access-Control-Request-Headers": "Authorization, Content-Type",
            },
        )
        assert preflight.status_code == 200, f"Preflight failed for {origin}: {preflight.text}"
        assert preflight.headers.get("access-control-allow-origin") == origin
        assert preflight.headers.get("access-control-allow-credentials") == "true"
        assert "authorization" in (preflight.headers.get("access-control-allow-headers") or "").lower()

        resp = configured_cors_client.get("/health", headers={"Origin": origin})
        assert resp.status_code == 200
        assert resp.headers.get("access-control-allow-origin") == origin
        assert resp.headers.get("access-control-allow-credentials") == "true"
        expose = resp.headers.get("access-control-expose-headers") or ""
        assert "Mcp-Session-Id" in expose
        assert "X-Request-Id" in expose
        assert "Origin" in (resp.headers.get("vary") or "")


def test_cors_blocks_disallowed_origins_and_lookalike_domains(
    configured_cors_client: TestClient,
):
    disallowed_origins = [
        "https://evil.example.com",
        "https://frontend-six-gamma-m0pzlon78d.vercel.app.evil.com",
        "https://other-project.vercel.app",
        "http://localhost:9999",
    ]
    for origin in disallowed_origins:
        preflight = configured_cors_client.options(
            "/api/users/me",
            headers={
                "Origin": origin,
                "Access-Control-Request-Method": "GET",
                "Access-Control-Request-Headers": "Authorization",
            },
        )
        assert preflight.status_code == 400
        assert "Disallowed CORS origin" in preflight.text
        assert preflight.headers.get("access-control-allow-origin") is None

        resp = configured_cors_client.get("/health", headers={"Origin": origin})
        assert resp.status_code == 200
        assert resp.headers.get("access-control-allow-origin") is None


def test_cors_ignores_wildcard_entry_in_configuration(
    seeded_db_url: str, monkeypatch: pytest.MonkeyPatch
):
    monkeypatch.setenv("CORS_ORIGINS", "*, http://localhost:5173, *")
    get_settings.cache_clear()
    try:
        settings = get_settings()
        assert settings.cors_origin_list == ["http://localhost:5173"]

        app = create_app()
        with TestClient(app) as tc:
            bad = tc.options(
                "/health",
                headers={
                    "Origin": "https://untrusted.example.org",
                    "Access-Control-Request-Method": "GET",
                },
            )
            assert bad.status_code == 400
            assert bad.headers.get("access-control-allow-origin") is None

            good = tc.get("/health", headers={"Origin": "http://localhost:5173"})
            assert good.status_code == 200
            assert good.headers.get("access-control-allow-origin") == "http://localhost:5173"
            assert good.headers.get("access-control-allow-credentials") == "true"
    finally:
        get_settings.cache_clear()


def test_cors_credentialed_authenticated_request_enforces_origin(
    configured_cors_client: TestClient,
):
    tok_resp = configured_cors_client.post(
        "/api/eval/token",
        json={"diet": "veg", "allergens": [], "city": "Bengaluru", "budget": 500},
        headers={"Origin": "https://frontend-six-gamma-m0pzlon78d.vercel.app"},
    )
    assert tok_resp.status_code == 201
    assert tok_resp.headers.get("access-control-allow-origin") == "https://frontend-six-gamma-m0pzlon78d.vercel.app"
    assert tok_resp.headers.get("access-control-allow-credentials") == "true"
    token = tok_resp.json()["token"]

    ok_resp = configured_cors_client.get(
        "/api/users/me",
        headers={
            "Origin": "https://frontend-six-gamma-m0pzlon78d.vercel.app",
            "Authorization": f"Bearer {token}",
        },
    )
    assert ok_resp.status_code == 200
    assert ok_resp.headers.get("access-control-allow-origin") == "https://frontend-six-gamma-m0pzlon78d.vercel.app"
    assert ok_resp.headers.get("access-control-allow-credentials") == "true"

    blocked_resp = configured_cors_client.get(
        "/api/users/me",
        headers={
            "Origin": "https://attacker.example.com",
            "Authorization": f"Bearer {token}",
        },
    )
    assert blocked_resp.status_code == 200
    assert blocked_resp.headers.get("access-control-allow-origin") is None
