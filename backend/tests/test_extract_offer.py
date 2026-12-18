import asyncio
import importlib
import json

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


def _configured_llm(monkeypatch, response, expected_text=None, expected_title=None):
    monkeypatch.setenv("GROQ_API_KEY", "test-groq-key")
    monkeypatch.setenv("ANALYZE_API_KEY", "test-gemini-key")
    monkeypatch.setenv("EXTRACT_MODEL", "test-extract-model")

    async def fake_gemini_json(prompt, payload, model, task):
        assert "untrusted data" in prompt
        assert payload["page_url"].startswith("https://")
        assert payload["page_title"] == (expected_title or "Data Intern offer")
        if expected_text is not None:
            assert payload["page_text"] == expected_text
        assert model == "test-extract-model"
        assert task == "analysis"
        return response

    monkeypatch.setattr(gmail_filter, "gemini_json", fake_gemini_json)


def test_extract_offer_endpoint_returns_only_validated_offer_text(monkeypatch):
    offer_text = (
        "We are pleased to offer you the Data Intern role.\n"
        "Stipend: Rs 15,000 per month."
    )
    _configured_llm(
        monkeypatch,
        {"is_offer": True, "offer_text": offer_text, "confidence": "high"},
    )

    response = _post_extract({
        "text": f"Navigation\n{offer_text}\nPrivacy policy",
        "url": "https://example.test/offer",
        "title": "Data Intern offer",
    })

    assert response.status_code == 200
    assert response.json() == {
        "is_offer": True,
        "offer_text": offer_text,
        "source": "llm",
        "reason": "Offer text extracted from the page.",
    }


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
        "source": "llm",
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
    assert response.json()["source"] == "extractor_error"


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
    assert result["source"] == "deterministic"
    assert "Data Intern role" in result["offer_text"]
    assert "Footer" not in result["offer_text"]


def test_extract_offer_endpoint_caps_page_text_length():
    response = _post_extract({
        "text": "x" * 20_001,
        "url": "https://example.test/offer",
        "title": "Offer",
    })

    assert response.status_code == 422


def test_gmail_open_internship_email_is_extracted_without_inbox_chrome(monkeypatch):
    gmail_body = (
        "Dear Aryan,\n"
        "Congratulations! You have been selected for our Summer Internship "
        "Program as a Data Intern.\n"
        "This is a conditional offer subject to document verification.\n"
        "Training begins on 12 January. Monthly stipend: Rs 18,000.\n"
        "Please confirm your acceptance by 5 January."
    )
    inbox_chrome = "Inbox\nCompose\nChat\nMeet\nUnread messages\n"
    page_text = (
        f"{inbox_chrome}\n"
        "Subject: Your Data Intern selection\n\n"
        "From: Campus Hiring <careers@example.test>\n\n"
        f"{gmail_body}"
        "\n\nOlder inbox message preview\nWeekly job digest"
    )
    _configured_llm(
        monkeypatch,
        {"is_offer": True, "offer_text": gmail_body},
        expected_text=page_text,
        expected_title="Gmail",
    )

    response = _post_extract({
        "text": page_text,
        "url": "https://mail.google.com/mail/u/0/#inbox/thread-123",
        "title": "Gmail",
    })

    assert response.status_code == 200
    result = response.json()
    assert result["is_offer"] is True
    assert result["source"] == "llm"
    assert result["offer_text"] == gmail_body
    assert "Inbox\nCompose\nChat\nMeet" not in result["offer_text"]
    assert "Weekly job digest" not in result["offer_text"]


def test_truncated_page_is_not_reported_as_confirmed_no_offer(monkeypatch):
    _configured_llm(
        monkeypatch,
        {"is_offer": False, "offer_text": ""},
        expected_title="Offer page",
    )

    response = _post_extract({
        "text": "Navigation, footer, and partial page content.",
        "url": "https://example.test/offer",
        "title": "Offer page",
        "truncated": True,
    })

    assert response.status_code == 200
    assert response.json() == {
        "is_offer": False,
        "offer_text": "",
        "source": "page_truncated",
        "reason": (
            "Page text was truncated, so OfferCheck could not rule out an offer. "
            "Open the email body or paste the offer text directly."
        ),
    }


def test_extractor_failure_has_distinct_structured_response(monkeypatch):
    _configured_llm(monkeypatch, None)

    async def timeout(*args, **kwargs):
        raise httpx.TimeoutException("provider timeout")

    monkeypatch.setattr(gmail_filter, "gemini_json", timeout)
    response = _post_extract({
        "text": "Selected for the Data Intern internship. Stipend Rs 18,000.",
        "url": "https://example.test/offer",
        "title": "Internship selection",
    })

    assert response.status_code == 503
    assert response.json() == {
        "is_offer": False,
        "offer_text": "",
        "source": "extractor_unavailable",
        "reason": "Could not reach the offer extractor. Paste the text manually or try again.",
    }


def test_malformed_provider_json_is_logged_and_reported_as_extractor_error(
    monkeypatch,
    caplog,
):
    caplog.set_level("INFO", logger=gmail_filter.__name__)
    _configured_llm(monkeypatch, None)

    async def malformed_json(*args, **kwargs):
        raise json.JSONDecodeError("invalid", "{", 0)

    monkeypatch.setattr(gmail_filter, "gemini_json", malformed_json)
    response = _post_extract({
        "text": "Selected for the Data Intern internship. Stipend Rs 18,000.",
        "url": "https://example.test/offer",
        "title": "Internship selection",
    })

    assert response.status_code == 200
    assert response.json()["is_offer"] is False
    assert response.json()["source"] == "extractor_error"
    assert "reason=malformed_json" in caplog.text
