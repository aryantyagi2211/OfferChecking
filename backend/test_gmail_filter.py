import asyncio
import os
from unittest.mock import patch

import gmail_filter


def _email(**overrides):
    message = {
        "id": "mail-1",
        "sender": "Recruiter <recruiter@example.com>",
        "subject": "Internship offer",
        "snippet": "",
        "body": "Dear Aryan, we are pleased to offer you a Data Intern role. Stipend Rs 30,000.",
        "headers_summary": {},
        "attachment_names": [],
    }
    message.update(overrides)
    return message


def check_bulk_digest_and_quiz_prefilters():
    unstop_digest = _email(
        sender="Unstop News <digest@unstop.news>",
        subject="Recommended opportunities this week",
        body=(
            "View all internships. Multiple roles from different companies.\n"
            "- Company: Alpha\nApply Now\n- Company: Beta\nApply Now"
        ),
        headers_summary={
            "list-unsubscribe": "<mailto:unsubscribe@unstop.news>",
            "precedence": "bulk",
        },
    )
    eligible, reason = gmail_filter.prefilter_gmail_candidate(unstop_digest, True)
    assert not eligible
    assert "mailing list header" in reason
    assert "multiple apply-now links" in reason
    assert "multiple company listings" in reason
    assert gmail_filter.deterministic_gmail_classification(unstop_digest) == "NOISE_DIGEST"

    campus_quiz = _email(
        sender="Tata Crucible <events@tatacrucible.com>",
        subject="Campus quiz registration is open",
        body="Register here for the Tata Crucible quiz and win prizes.",
        headers_summary={"list-unsubscribe": "<https://example.com/unsubscribe>"},
    )
    eligible, _ = gmail_filter.prefilter_gmail_candidate(campus_quiz, False)
    assert not eligible


def check_direct_offer_and_recruiter_fallbacks():
    selection = _email(
        subject="Selection confirmation",
        body="Congratulations, you have been selected for an internship.",
    )
    assert gmail_filter.has_strong_direct_offer_signal(selection)
    assert gmail_filter.deterministic_gmail_classification(selection) == "DIRECT_OFFER"

    offer = _email(
        subject="Your appointment letter",
        attachment_names=["Offer_Letter.pdf"],
        headers_summary={"list-unsubscribe": "<mailto:unsubscribe@example.com>"},
    )
    eligible, _ = gmail_filter.prefilter_gmail_candidate(offer, True)
    assert eligible
    assert gmail_filter.deterministic_gmail_classification(offer) == "DIRECT_OFFER"
    badge = gmail_filter._classification_result(offer, "DIRECT_OFFER")
    assert badge["filter_badge"] == "Offer PDF Attached"

    recruiter = _email(
        subject="Software Engineer role at Northgate",
        body="Hi Aryan, I'm reaching out about a specific role on our engineering team.",
    )
    eligible, _ = gmail_filter.prefilter_gmail_candidate(recruiter, True)
    assert eligible
    assert gmail_filter.deterministic_gmail_classification(recruiter) == "RECRUITER_OUTREACH"


def check_single_batch_classification_and_timeout_fallback():
    messages = [
        _email(id="offer-1", attachment_names=["Offer_Letter.pdf"]),
        _email(
            id="recruiter-1",
            subject="Software Engineer role",
            body="I'm a recruiter reaching out about a specific role. " + ("x" * 800),
        ),
        _email(
            id="bulk-1",
            subject="Weekly job digest",
            body="Read this week's list of openings. Apply Now. Apply Now.",
            headers_summary={"list-unsubscribe": "<mailto:unsubscribe@example.com>"},
        ),
    ]
    calls = []

    async def fake_classifier(system_prompt, payload, model, task):
        calls.append((system_prompt, payload, model, task))
        return {
            "classifications": [
                {"id": "offer-1", "classification": "DIRECT_OFFER"},
                {"id": "recruiter-1", "classification": "RECRUITER_OUTREACH"},
                {"id": "bulk-1", "classification": "NOISE_DIGEST"},
            ]
        }

    with (
        patch.dict(os.environ, {"GMAIL_CLASSIFY_MODEL": "fast-test-model"}),
        patch.object(gmail_filter, "gemini_json", fake_classifier),
    ):
        results = asyncio.run(gmail_filter.classify_gmail_candidates(messages))

    assert len(calls) == 1
    supplied = calls[0][1]["emails"]
    assert [email["id"] for email in supplied] == ["offer-1", "recruiter-1", "bulk-1"]
    assert len(supplied[1]["content_excerpt"]) == 750
    assert supplied[0]["attachment_names"] == ["Offer_Letter.pdf"]
    assert results["offer-1"]["filter_badge"] == "Offer PDF Attached"
    assert results["recruiter-1"]["filter_badge"] == "Recruiter Thread"
    assert results["bulk-1"]["classification"] == "NOISE_DIGEST"

    async def timeout_classifier(*args, **kwargs):
        raise asyncio.TimeoutError()

    with (
        patch.dict(os.environ, {"GMAIL_CLASSIFY_MODEL": "fast-test-model"}),
        patch.object(gmail_filter, "gemini_json", timeout_classifier),
    ):
        fallback = asyncio.run(gmail_filter.classify_gmail_candidates(messages))
    assert fallback["offer-1"]["classification"] == "DIRECT_OFFER"
    assert fallback["recruiter-1"]["classification"] == "RECRUITER_OUTREACH"
    assert fallback["bulk-1"]["classification"] == "NOISE_DIGEST"


if __name__ == "__main__":
    check_bulk_digest_and_quiz_prefilters()
    check_direct_offer_and_recruiter_fallbacks()
    check_single_batch_classification_and_timeout_fallback()
    print("gmail_filter: bulk noise filtering, direct offers, batched classification, and fallback passed")
