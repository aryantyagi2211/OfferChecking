import asyncio
import importlib
import logging

import httpx

from backend.extractor import _load_demo_fallbacks


def test_missing_demo_fallback_file_disables_only_preset_fallbacks(tmp_path, caplog):
    missing_file = tmp_path / "missing-demo-fallbacks.json"

    with caplog.at_level(logging.WARNING):
        assert _load_demo_fallbacks(missing_file) == []

    assert "preset extraction fallbacks are disabled" in caplog.text


def test_health_cors_preflight_and_sse_error_are_extension_ready(monkeypatch):
    monkeypatch.setenv("SESSION_SECRET", "test-session-secret")
    monkeypatch.setenv("CHROME_EXTENSION_ORIGINS", "chrome-extension://testextensionid")
    for marker in ("RENDER", "VERCEL", "K_SERVICE", "DYNO", "RAILWAY_ENVIRONMENT"):
        monkeypatch.delenv(marker, raising=False)

    app_module = importlib.import_module("backend.app")

    async def verify_endpoints():
        transport = httpx.ASGITransport(app=app_module.app)
        async with httpx.AsyncClient(
            transport=transport,
            base_url="http://testserver",
        ) as client:
            origin = "chrome-extension://testextensionid"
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

            stream = await client.get("/stream/missing-job", headers={"Origin": origin})
            assert stream.status_code == 200
            assert stream.headers["content-type"].startswith("text/event-stream")
            assert stream.headers["cache-control"] == "no-cache"
            assert stream.headers["x-accel-buffering"] == "no"
            assert "process-local" in stream.text
            assert stream.headers["access-control-allow-origin"] == origin

    asyncio.run(verify_endpoints())
