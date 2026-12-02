import asyncio
import base64
import json
import os
import time
from unittest import TestCase
from unittest.mock import patch

import httpx

import gmail_filter
import gmail_oauth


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


def check_clean_body_classification():
    html_offer = """<html><head><style>.tracking{display:none}</style></head>
    <body><p>Dear Aryan, we are pleased to offer you the Data Intern role.</p>
    <p>Stipend: Rs 30,000. Joining date: 15 January.</p>
    <div style="display:none">Weekly opportunities. Apply now.</div>
    <p>Unsubscribe from marketing updates</p></body></html>"""
    encoded_body = base64.urlsafe_b64encode(html_offer.encode()).decode().rstrip("=")
    offer_message = gmail_oauth._email_message({
        "id": "clean-offer",
        "snippet": "An internship offer",
        "payload": {
            "mimeType": "multipart/mixed",
            "headers": [
                {"name": "From", "value": "Recruiter <jobs@example.com>"},
                {"name": "Subject", "value": "Your Data Intern offer"},
            ],
            "parts": [
                {
                    "mimeType": "text/html",
                    "body": {"data": encoded_body},
                },
                {
                    "mimeType": "application/pdf",
                    "filename": "Offer_Letter.pdf",
                    "body": {"attachmentId": "attachment-1"},
                },
            ],
        },
    })
    application_message = _email(
        id="application-receipt",
        sender="Careers <noreply@example.com>",
        subject="We received your application",
        body="This is an automated confirmation that your application was submitted.",
    )
    calls = []

    async def fake_classifier(system_prompt, payload, model, task):
        calls.append((system_prompt, payload))
        return {
            "classifications": [
                {
                    "id": "clean-offer",
                    "is_offer": True,
                    "classification": "DIRECT_OFFER",
                    "reason": "Role, stipend, and joining date are stated.",
                    "badge": "Offer PDF Attached",
                },
                {
                    "id": "application-receipt",
                    "is_offer": False,
                    "classification": "NOISE_DIGEST",
                    "reason": "Automated application receipt only.",
                    "badge": "Not an Offer",
                },
            ]
        }

    with (
        patch.dict(os.environ, {"GMAIL_CLASSIFY_MODEL": "fast-test-model"}),
        patch.object(gmail_filter, "gemini_json", fake_classifier),
    ):
        results = asyncio.run(
            gmail_filter.classify_gmail_candidates([offer_message, application_message])
        )

    assert len(calls) == 1
    system_prompt, payload = calls[0]
    assert "cleaned body_text" in system_prompt
    assert "application-received/submitted receipts without an offer" in system_prompt
    offer_payload = payload["emails"][0]
    assert offer_payload["from"] == "Recruiter <jobs@example.com>"
    assert offer_payload["subject"] == "Your Data Intern offer"
    assert offer_payload["attachment_names"] == ["Offer_Letter.pdf"]
    assert "Stipend: Rs 30,000" in offer_payload["body_text"]
    assert "Weekly opportunities" not in offer_payload["body_text"]
    assert "Unsubscribe" not in offer_payload["body_text"]
    assert "<style>" not in offer_payload["body_text"]
    assert results["clean-offer"]["is_offer"] is True
    assert results["clean-offer"]["filter_badge"] == "Offer PDF Attached"
    assert results["clean-offer"]["filter_reason"] == "Role, stipend, and joining date are stated."
    assert results["application-receipt"]["is_offer"] is False
    assert results["application-receipt"]["classification"] == "NOISE_DIGEST"
    print("PASS: cleaned HTML offer body + metadata classified; application receipt rejected")


def check_bulk_digest_and_quiz_prefilters():
    unstop_digest = _email(
        sender="Unstop News <digest@unstop.news>",
        subject="10+ brands are actively hiring! RECOMMENDED OPPORTUNITIES",
        body=(
            "Multiple roles from different companies. View All Internships.\n"
            "Company: Alpha - Data Intern\nApply Now\n"
            "Company: Beta - Product Intern\nApply Now\n"
            "Company: Gamma - Software Intern\nApply Now"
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
    print("PASS: Unstop multi-company digest -> NOISE_DIGEST, pre-filtered")

    offer_letter_webinar = _email(
        sender="Marketing <news@example.com>",
        subject="Offer Letter Webinar: 10+ brands are hiring",
        body=(
            "We are pleased to offer you a free webinar on writing an offer letter.\n"
            "Company: Alpha - Data Internship\nApply Now\n"
            "Company: Beta - Product Internship\nApply Now"
        ),
        headers_summary={
            "list-unsubscribe": "<mailto:unsubscribe@example.com>",
            "precedence": "bulk",
        },
    )
    eligible, _ = gmail_filter.prefilter_gmail_candidate(offer_letter_webinar, True)
    assert not eligible
    assert gmail_filter.deterministic_gmail_classification(offer_letter_webinar) == "NOISE_DIGEST"
    print("PASS: Offer-letter marketing webinar -> NOISE_DIGEST, fallback-safe")

    campus_quiz = _email(
        sender="Tata Crucible <events@tatacrucible.com>",
        subject="Tata Crucible Campus Quiz: register here",
        body=(
            "Register here for the Tata Crucible Campus Quiz. Win an internship "
            "as a prize, plus cash prizes and vouchers."
        ),
        headers_summary={"list-unsubscribe": "<https://example.com/unsubscribe>"},
    )
    eligible, reason = gmail_filter.prefilter_gmail_candidate(campus_quiz, True)
    assert not eligible
    assert "mailing list header" in reason
    assert "contest or promotional language" in reason
    assert gmail_filter.deterministic_gmail_classification(campus_quiz) == "NOISE_DIGEST"
    print("PASS: Tata Crucible quiz with internship prize -> NOISE_DIGEST, pre-filtered")


def check_direct_offer_and_recruiter_fallbacks():
    selection = _email(
        subject="Selection confirmation",
        body="Congratulations, you have been selected for an internship.",
    )
    assert gmail_filter.has_strong_direct_offer_signal(selection)
    assert gmail_filter.deterministic_gmail_classification(selection) == "DIRECT_OFFER"
    print("PASS: Personal internship selection confirmation -> DIRECT_OFFER")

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
    print("PASS: Direct appointment offer with PDF -> DIRECT_OFFER, Offer PDF Attached")

    recruiter = _email(
        subject="Software Engineer role at Northgate",
        body="Hi Aryan, I'm reaching out about a specific role on our engineering team.",
    )
    eligible, _ = gmail_filter.prefilter_gmail_candidate(recruiter, True)
    assert eligible
    assert gmail_filter.deterministic_gmail_classification(recruiter) == "RECRUITER_OUTREACH"
    print("PASS: Role-specific recruiter message -> RECRUITER_OUTREACH")


def check_broadened_offer_allow_rules():
    messages = [
        _email(
            id="casual-join",
            subject="Join our Product Analyst team",
            body=(
                "Hi Aryan, we'd love you to join us as a Product Analyst. "
                "Let's finalize terms this week."
            ),
        ),
        _email(
            id="finalize-terms",
            subject="Product Analyst role - terms",
            body="Hi Aryan, the team is ready to finalize terms for the role.",
        ),
        _email(
            id="attachment-only-offer",
            subject="Documents attached",
            body="",
            attachment_names=["Offer_Letter.pdf"],
        ),
        _email(
            id="attached-agreement",
            subject="Employment agreement attached",
            body="Please review and sign the attached agreement before your start date.",
            attachment_names=["Employment_Agreement.pdf"],
        ),
        _email(
            id="freelance-contract",
            subject="Freelance contract opportunity",
            body="We are offering you a six-week freelance contract as a designer.",
        ),
        _email(
            id="paid-trial-sprint",
            subject="Paid project sprint",
            body=(
                "We'd like to offer you a two-week paid trial project with our design team."
            ),
        ),
        _email(
            id="selection-update",
            subject="Selection confirmed for Product Analyst",
            body=(
                "Congratulations Aryan, you've been selected for the Product Analyst role. "
                "We will share the remaining terms shortly."
            ),
        ),
        _email(
            id="onboarding-update",
            subject="Onboarding confirmed",
            body="Your onboarding is scheduled for Monday. Welcome to the team.",
        ),
    ]

    for message in messages:
        eligible, reason = gmail_filter.prefilter_gmail_candidate(
            message,
            gmail_oauth.is_job_related_email(message),
        )
        assert eligible, f"{message['id']} was rejected: {reason}"
        assert gmail_filter.deterministic_gmail_classification(message) == "DIRECT_OFFER"

    with patch.dict(os.environ, {}, clear=True):
        fallback = asyncio.run(gmail_filter.classify_gmail_candidates(messages))
    assert all(fallback[message["id"]]["is_offer"] is True for message in messages)
    assert all(
        fallback[message["id"]]["classification"] == "DIRECT_OFFER"
        for message in messages
    )

    prompt = gmail_filter.GMAIL_CLASSIFIER_PROMPT.lower()
    for phrase in (
        "compensation, formal ctc, or",
        "finalize offer terms",
        "attachment_names",
        "freelance, contract, trial",
        "selection, offer-stage",
        "assessment invitations",
    ):
        assert phrase in prompt

    application_receipt = _email(
        id="plain-application-receipt",
        subject="Application received for Software Engineer",
        body="We received your application. This is not an offer or selection update.",
    )
    assessment_invite = _email(
        id="assessment-invite",
        subject="Coding assessment for Software Engineer",
        body="Please complete the coding assessment by Friday.",
    )
    assessment_selection = _email(
        id="assessment-selection",
        subject="Software Engineer assessment",
        body="You have been selected for a coding assessment, scheduled for Friday.",
    )
    job_description_attachment = _email(
        id="job-description-attachment",
        subject="Application received for Software Engineer",
        body="We received your application.",
        attachment_names=["Job_Description.pdf"],
    )
    assert gmail_filter.deterministic_gmail_classification(application_receipt) == "NOISE_DIGEST"
    assert gmail_filter.deterministic_gmail_classification(assessment_invite) == "NOISE_DIGEST"
    assert (
        gmail_filter.deterministic_gmail_classification(assessment_selection)
        == "NOISE_DIGEST"
    )
    assert not gmail_filter.has_strong_direct_offer_signal(job_description_attachment)
    assert (
        gmail_filter.deterministic_gmail_classification(job_description_attachment)
        == "NOISE_DIGEST"
    )
    print(
        "PASS: Casual, attachment, freelance/trial, selection, and onboarding offers "
        "pass deterministic fallback without salary figures"
    )
    print("PASS: Plain application receipt and assessment invite remain filtered")


def check_single_batch_classification_and_timeout_fallback():
    messages = [
        _email(id="offer-1", attachment_names=["Offer_Letter.pdf"]),
        _email(
            id="recruiter-1",
            subject="Software Engineer role",
            body="I'm a recruiter reaching out about a specific role. " + ("x" * 1500),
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
                {
                    "id": "offer-1",
                    "is_offer": True,
                    "classification": "DIRECT_OFFER",
                    "reason": "Offer letter with role details.",
                    "badge": "Offer PDF Attached",
                },
                {
                    "id": "recruiter-1",
                    "is_offer": True,
                    "classification": "RECRUITER_OUTREACH",
                    "reason": "Recruiter asks about a specific engineering role.",
                    "badge": "Recruiter Thread",
                },
                {
                    "id": "bulk-1",
                    "is_offer": False,
                    "classification": "NOISE_DIGEST",
                    "reason": "Bulk roundup with multiple openings.",
                    "badge": "Not an Offer",
                },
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
    assert len(supplied[1]["body_text"]) == 1200
    assert supplied[1]["from"] == "Recruiter <recruiter@example.com>"
    assert supplied[0]["attachment_names"] == ["Offer_Letter.pdf"]
    assert results["offer-1"]["filter_badge"] == "Offer PDF Attached"
    assert results["offer-1"]["filter_reason"] == "Offer letter with role details."
    assert results["recruiter-1"]["filter_badge"] == "Recruiter Thread"
    assert results["recruiter-1"]["filter_reason"] == "Recruiter asks about a specific engineering role."
    assert results["bulk-1"]["classification"] == "NOISE_DIGEST"
    assert results["bulk-1"]["filter_badge"] == "Not an Offer"
    assert results["bulk-1"]["filter_reason"] == "Bulk roundup with multiple openings."
    print("PASS: 3 emails classified in one LLM batch with classification/reason badges")

    async def slow_classifier(*args, **kwargs):
        await asyncio.sleep(1)

    with (
        patch.dict(os.environ, {"GMAIL_CLASSIFY_MODEL": "fast-test-model"}),
        patch.object(gmail_filter, "CLASSIFIER_TIMEOUT_SECONDS", 0.01),
        patch.object(gmail_filter, "gemini_json", slow_classifier),
    ):
        start = time.monotonic()
        fallback = asyncio.run(gmail_filter.classify_gmail_candidates(messages))
        elapsed = time.monotonic() - start
    assert fallback["offer-1"]["classification"] == "DIRECT_OFFER"
    assert fallback["recruiter-1"]["classification"] == "RECRUITER_OUTREACH"
    assert fallback["bulk-1"]["classification"] == "NOISE_DIGEST"
    assert elapsed < 0.5
    print("PASS: LLM timeout -> deterministic fallback within configured timeout")


def check_missing_key_rate_limit_and_malformed_json_fallbacks():
    messages = [
        _email(id="offer-fallback"),
        _email(
            id="digest-fallback",
            subject="Weekly internships",
            body="A list of openings. Apply Now. Apply Now.",
            headers_summary={"list-unsubscribe": "<mailto:unsubscribe@example.com>"},
        ),
        _email(
            id="webinar-fallback",
            sender="Marketing <news@example.com>",
            subject="Offer Letter Webinar: 10+ brands are hiring",
            body=(
                "Join our webinar on writing an offer letter.\n"
                "Company: Alpha - Data Internship\nApply Now\n"
                "Company: Beta - Product Internship\nApply Now"
            ),
            headers_summary={
                "list-unsubscribe": "<mailto:unsubscribe@example.com>",
                "precedence": "bulk",
            },
        ),
    ]
    expected = {
        "offer-fallback": "DIRECT_OFFER",
        "digest-fallback": "NOISE_DIGEST",
        "webinar-fallback": "NOISE_DIGEST",
    }

    with patch.dict(os.environ, {"GMAIL_CLASSIFY_MODEL": "fast-test-model"}, clear=True):
        with TestCase().assertLogs("gmail_filter", level="WARNING") as captured:
            missing_key = asyncio.run(gmail_filter.classify_gmail_candidates(messages))
    assert {key: value["classification"] for key, value in missing_key.items()} == expected
    assert "RuntimeError" in "\n".join(captured.output)
    assert "GEMINI_API_KEY" not in "\n".join(captured.output)
    print("PASS: Missing provider API key -> deterministic fallback; no key logged")

    secret_marker = "do-not-log-test-key"
    request = httpx.Request("POST", "https://provider.invalid")
    response = httpx.Response(429, request=request)
    rate_limit_error = httpx.HTTPStatusError(
        f"rate limit; {secret_marker}",
        request=request,
        response=response,
    )

    async def rate_limited_classifier(*args, **kwargs):
        raise rate_limit_error

    with patch.dict(os.environ, {"GMAIL_CLASSIFY_MODEL": "fast-test-model"}, clear=True):
        with patch.object(gmail_filter, "gemini_json", rate_limited_classifier):
            with TestCase().assertLogs("gmail_filter", level="WARNING") as captured:
                rate_limited = asyncio.run(gmail_filter.classify_gmail_candidates(messages))
    assert {key: value["classification"] for key, value in rate_limited.items()} == expected
    assert secret_marker not in "\n".join(captured.output)
    print("PASS: Provider HTTP 429 -> deterministic fallback; no secret logged")

    async def malformed_classifier(*args, **kwargs):
        raise json.JSONDecodeError(secret_marker, "{}", 0)

    with patch.dict(os.environ, {"GMAIL_CLASSIFY_MODEL": "fast-test-model"}, clear=True):
        with patch.object(gmail_filter, "gemini_json", malformed_classifier):
            with TestCase().assertLogs("gmail_filter", level="WARNING") as captured:
                malformed = asyncio.run(gmail_filter.classify_gmail_candidates(messages))
    assert {key: value["classification"] for key, value in malformed.items()} == expected
    assert secret_marker not in "\n".join(captured.output)
    print("PASS: Malformed JSON -> deterministic fallback; no model content logged")

    async def malformed_shape_classifier(*args, **kwargs):
        return {"classifications": "not-a-list"}

    with patch.dict(os.environ, {"GMAIL_CLASSIFY_MODEL": "fast-test-model"}, clear=True):
        with patch.object(gmail_filter, "gemini_json", malformed_shape_classifier):
            with TestCase().assertLogs("gmail_filter", level="WARNING") as captured:
                malformed_shape = asyncio.run(
                    gmail_filter.classify_gmail_candidates(messages)
                )
    assert {key: value["classification"] for key, value in malformed_shape.items()} == expected
    assert "malformed response" in "\n".join(captured.output)
    print("PASS: Malformed classifier schema -> warning + deterministic fallback")

    async def inconsistent_classifier(*args, **kwargs):
        return {
            "classifications": [
                {
                    "id": "offer-fallback",
                    "is_offer": False,
                    "classification": "DIRECT_OFFER",
                },
                {
                    "id": "digest-fallback",
                    "is_offer": True,
                    "classification": "NOISE_DIGEST",
                },
            ]
        }

    with patch.dict(os.environ, {"GMAIL_CLASSIFY_MODEL": "fast-test-model"}, clear=True):
        with patch.object(gmail_filter, "gemini_json", inconsistent_classifier):
            inconsistent = asyncio.run(gmail_filter.classify_gmail_candidates(messages))
    assert {key: value["classification"] for key, value in inconsistent.items()} == expected
    print("PASS: Inconsistent is_offer/category output -> deterministic fallback")


if __name__ == "__main__":
    check_clean_body_classification()
    check_bulk_digest_and_quiz_prefilters()
    check_direct_offer_and_recruiter_fallbacks()
    check_broadened_offer_allow_rules()
    check_single_batch_classification_and_timeout_fallback()
    check_missing_key_rate_limit_and_malformed_json_fallbacks()
    print("gmail_filter: all Gmail filter checks passed")
