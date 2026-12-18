import asyncio
import importlib
import logging

import httpx
from starlette.requests import Request
from starlette.responses import Response

from backend import gmail_oauth
from backend.extractor import _load_demo_fallbacks
from backend.session_auth import auth_cookie_samesite


def test_missing_demo_fallback_file_disables_only_preset_fallbacks(tmp_path, caplog):
    missing_file = tmp_path / "missing-demo-fallbacks.json"

    with caplog.at_level(logging.WARNING):
        assert _load_demo_fallbacks(missing_file) == []

    assert "preset extraction fallbacks are disabled" in caplog.text


def test_health_cors_preflight_and_sse_error_are_extension_ready(monkeypatch):
    monkeypatch.setenv("SESSION_SECRET", "test-session-secret")
    extension_origin = "chrome-extension://mkpacickekcohnkpkjhdihneeaccifpj"
    monkeypatch.setenv("CHROME_EXTENSION_ORIGINS", extension_origin)
    for marker in ("RENDER", "VERCEL", "K_SERVICE", "DYNO", "RAILWAY_ENVIRONMENT"):
        monkeypatch.delenv(marker, raising=False)

    app_module = importlib.reload(importlib.import_module("backend.app"))

    async def verify_endpoints():
        transport = httpx.ASGITransport(app=app_module.app)
        async with httpx.AsyncClient(
            transport=transport,
            base_url="http://testserver",
        ) as client:
            origin = extension_origin
            health = await client.get("/health", headers={"Origin": origin})
            assert health.status_code == 200
            assert health.json() == {"status": "ok"}
            assert health.headers["access-control-allow-origin"] == origin
            assert health.headers["access-control-allow-credentials"] == "true"
            assert "set-cookie" not in health.headers

            preflight = await client.options(
                "/analyze",
                headers={
                    "Origin": origin,
                    "Access-Control-Request-Method": "POST",
                    "Access-Control-Request-Headers": "content-type",
                },
            )
            assert preflight.status_code == 200
            assert preflight.headers["access-control-allow-origin"] == origin
            assert "POST" in preflight.headers["access-control-allow-methods"]

            extract_preflight = await client.options(
                "/api/extract-offer",
                headers={
                    "Origin": origin,
                    "Access-Control-Request-Method": "POST",
                    "Access-Control-Request-Headers": "content-type",
                },
            )
            assert extract_preflight.status_code == 200
            assert extract_preflight.headers["access-control-allow-origin"] == origin
            assert "POST" in extract_preflight.headers["access-control-allow-methods"]

            stream = await client.get("/stream/missing-job", headers={"Origin": origin})
            assert stream.status_code == 200
            assert stream.headers["content-type"].startswith("text/event-stream")
            assert stream.headers["cache-control"] == "no-cache"
            assert stream.headers["x-accel-buffering"] == "no"
            assert "process-local" in stream.text
            assert stream.headers["access-control-allow-origin"] == origin

    asyncio.run(verify_endpoints())


def test_extension_auth_cookies_use_none_only_when_explicitly_configured(monkeypatch):
    extension_origin = "chrome-extension://mkpacickekcohnkpkjhdihneeaccifpj"
    monkeypatch.setenv("CHROME_EXTENSION_ORIGINS", extension_origin)
    assert auth_cookie_samesite(secure=True) == "none"
    assert auth_cookie_samesite(secure=False) == "lax"

    monkeypatch.setenv("CHROME_EXTENSION_ORIGINS", "https://offercheck-lfok.onrender.com")
    assert auth_cookie_samesite(secure=True) == "lax"

    monkeypatch.setenv("CHROME_EXTENSION_ORIGINS", extension_origin)
    monkeypatch.setenv("SESSION_SECRET", "test-extension-session-secret")
    monkeypatch.setenv("RENDER", "true")
    response = Response()
    session = gmail_oauth.GmailSession(user_id="extension-test-user")
    gmail_oauth._set_session_cookie(
        response,
        session,
        "https://offercheck-lfok.onrender.com/auth/google/callback",
    )
    cookie_header = response.headers["set-cookie"].lower()
    assert "samesite=none" in cookie_header
    assert "secure" in cookie_header


def test_identity_cookie_supports_configured_extension_origin(monkeypatch):
    extension_origin = "chrome-extension://mkpacickekcohnkpkjhdihneeaccifpj"
    monkeypatch.setenv("CHROME_EXTENSION_ORIGINS", extension_origin)
    monkeypatch.setenv("SESSION_SECRET", "test-extension-session-secret")
    monkeypatch.setenv("RENDER", "true")
    app_module = importlib.import_module("backend.app")
    scope = {
        "type": "http",
        "method": "GET",
        "scheme": "https",
        "path": "/api/auth/me",
        "raw_path": b"/api/auth/me",
        "query_string": b"",
        "headers": [(b"host", b"offercheck-lfok.onrender.com")],
        "server": ("offercheck-lfok.onrender.com", 443),
        "client": ("127.0.0.1", 12345),
        "http_version": "1.1",
    }

    async def verify_cookie():
        async def continue_request(request):
            return Response()

        response = await app_module.identify_browser(Request(scope), continue_request)
        return response.headers["set-cookie"].lower()

    cookie_header = asyncio.run(verify_cookie())
    assert "offercheck_user=" in cookie_header
    assert "samesite=none" in cookie_header
    assert "secure" in cookie_header
