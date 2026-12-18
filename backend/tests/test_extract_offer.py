import asyncio
import importlib

import httpx

from backend import gmail_filter


def _post_extract(payload):
    app_module = importlib.import_module("backend.app")

    async def request():
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app_module.app),
            base_url="http://testserver",
        ) as client:
            return await client.post("/api/extract-offer", json=payload)

    return asyncio.run(request())


def _configured_llm(monkeypatch, response):
    monkeypatch.setenv("GROQ_API_KEY", "test-groq-key")
    monkeypatch.setenv("ANALYZE_API_KEY", "test-gemini-key")
    monkeypatch.setenv("EXTRACT_MODEL", "test-extract-model")

    async def fake_gemini_json(prompt, payload, model, task):
        assert "untrusted data" in prompt
        assert payload["page_url"] == "https://example.test/offer"
        assert payload["page_title"] == "Data Intern offer"
        assert model == "test-extract-model"
        assert task == "analysis"
        return response

    monkeypatch.setattr(gmail_filter, "gemini_json", fake_gemini_json)


def test_extract_offer_endpoint_returns_only_validated_offer_text(monkeypatch):
    offer_text = (
        "We are pleased to offer you the Data Intern role.\n"
        "Stipend: Rs 15,000 per month."
    )
    _configured_llm(monkeypatch, {"is_offer": True, "offer_text": offer_text})

    response = _post_extract({
        "text": f"Navigation\n{offer_text}\nPrivacy policy",
        "url": "https://example.test/offer",
        "title": "Data Intern offer",
    })

    assert response.status_code == 200
    assert response.json() == {"is_offer": True, "offer_text": offer_text}


def test_extract_offer_endpoint_rejects_non_offer(monkeypatch):
    _configured_llm(monkeypatch, {"is_offer": False, "offer_text": ""})

    response = _post_extract({
        "text": "A newsletter about science and weather.",
        "url": "https://example.test/offer",
        "title": "Data Intern offer",
    })

    assert response.status_code == 200
    assert response.json() == {
        "is_offer": False,
        "offer_text": "",
        "reason": "No job, internship, or freelance offer found on this page.",
    }


def test_extract_offer_endpoint_fails_closed_on_malformed_llm_output(monkeypatch):
    _configured_llm(
        monkeypatch,
        {"is_offer": "true", "offer_text": "We are pleased to offer you a role."},
    )

    response = _post_extract({
        "text": "We are pleased to offer you the Data Intern role.",
        "url": "https://example.test/offer",
        "title": "Data Intern offer",
    })

    assert response.status_code == 200
    assert response.json()["is_offer"] is False
    assert response.json()["offer_text"] == ""


def test_extract_offer_endpoint_uses_deterministic_fallback_without_llm_keys(monkeypatch):
    for key in (
        "GROQ_API_KEY",
        "ANALYZE_API_KEY",
        "GEMINI_ANALYZE_API_KEY",
        "GEMINI_API_KEY",
        "VISION_API_KEY",
        "GEMINI_VISION_API_KEY",
    ):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setenv("EXTRACT_MODEL", "test-extract-model")
    monkeypatch.setattr(
        gmail_filter,
        "gemini_json",
        lambda *args, **kwargs: (_ for _ in ()).throw(
            AssertionError("The LLM must not run when no API key is configured.")
        ),
    )

    response = _post_extract({
        "text": (
            "Dear Aryan,\n"
            "We are pleased to offer you the Data Intern role.\n"
            "Stipend: Rs 15,000 per month.\n"
            "Joining date: 1 June.\n"
            "Footer: view our newsletter."
        ),
        "url": "https://example.test/offer",
        "title": "Data Intern offer",
    })

    assert response.status_code == 200
    result = response.json()
    assert result["is_offer"] is True
    assert "Data Intern role" in result["offer_text"]
    assert "Footer" not in result["offer_text"]


def test_extract_offer_endpoint_caps_page_text_length():
    response = _post_extract({
        "text": "x" * 20_001,
        "url": "https://example.test/offer",
        "title": "Offer",
    })

    assert response.status_code == 422
