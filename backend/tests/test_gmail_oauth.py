import asyncio
import base64
import json
import os
import tempfile
import time
from pathlib import Path
from unittest.mock import patch
from urllib.parse import parse_qs, urlparse

import httpx
from starlette.responses import Response

import app as app_module
import gmail_filter
import gmail_oauth
from models import ExtractedOffer


for storage_variable in (
    "DATABASE_URL",
    "SUPABASE_DB_URL",
    "UPSTASH_REDIS_REST_URL",
    "UPSTASH_REDIS_REST_TOKEN",
):
    os.environ.pop(storage_variable, None)


def check_session_secret_setup():
    with tempfile.TemporaryDirectory() as directory:
        env_file = Path(directory) / ".env"
        env_file.write_text("GEMINI_API_KEY=preserve-me\nSESSION_SECRET=\n", encoding="utf-8")
        with patch.object(app_module, "ENV_FILE", env_file), patch.dict(
            os.environ,
            {
                "SESSION_SECRET": "",
                "RENDER": "",
                "VERCEL": "",
                "K_SERVICE": "",
                "DYNO": "",
                "RAILWAY_ENVIRONMENT": "",
            },
        ):
            app_module.ensure_session_secret()
            generated = os.environ["SESSION_SECRET"]
            lines = env_file.read_text(encoding="utf-8").splitlines()
        assert len(generated) >= 60
        assert lines[0] == "GEMINI_API_KEY=preserve-me"
        assert lines[-1] == f"SESSION_SECRET={generated}"


def check_hosted_session_secret_is_required():
    with tempfile.TemporaryDirectory() as directory:
        env_file = Path(directory) / ".env"
        with patch.object(app_module, "ENV_FILE", env_file), patch.dict(
            os.environ,
            {"SESSION_SECRET": "", "RENDER": "true"},
        ):
            try:
                app_module.ensure_session_secret()
            except RuntimeError as error:
                assert "SESSION_SECRET must be explicitly configured" in str(error)
            else:
                raise AssertionError("Hosted startup accepted a missing SESSION_SECRET")
            assert not env_file.exists()


def check_expanded_gmail_search_terms():
    query = gmail_oauth.GMAIL_SEARCH_QUERY.lower()
    for term in (
        '"employment agreement"',
        '"contract offer"',
        '"join us as"',
        '"finalize terms"',
        '"offer stage"',
        "onboarding",
        '"paid project sprint"',
        '"trial project"',
    ):
        assert term in query
    print("PASS: Gmail search includes casual, attachment, contract, trial, and onboarding cues")


def _encoded_body(text: str) -> str:
    return base64.urlsafe_b64encode(text.encode("utf-8")).decode("ascii").rstrip("=")


def check_gmail_text_cleanup():
    html_body = f"""<html><head><style>.hidden {{ display: none; }}</style>
    <script>tracker()</script></head><body>
    <p>Hello&#8203; Aryan,</p>
    <p>Role: Data Analyst</p>
    <ul><li>Company: Northgate Labs</li><li>Stipend: Rs 18,000/month</li>
    <li>Terms: no application fee</li></ul>
    <p>Recruiter: Asha Singh, &lt;jobs@example.com&gt;</p>
    <p>Apply: https://jobs.example.com/apply?utm_source=newsletter&amp;token=abc</p>
    <p>Tracking: https://tracker.example.com/{'x' * 200}</p>
    <img width="1" height="1" src="https://tracker.example.com/pixel">
    </body></html>"""
    cleaned = gmail_oauth._clean_email_body(html_body + "\u0000")
    assert "Role: Data Analyst" in cleaned
    assert "• Company: Northgate Labs" in cleaned
    assert "Stipend: Rs 18,000/month" in cleaned
    assert "Recruiter: Asha Singh, <jobs@example.com>" in cleaned
    assert "https://jobs.example.com/apply" in cleaned
    assert "utm_source" not in cleaned and "?token=" not in cleaned
    assert "tracker.example.com" not in cleaned
    assert ".hidden" not in cleaned and "tracker()" not in cleaned
    assert "<p>" not in cleaned and "<img" not in cleaned
    assert "\u200b" not in cleaned and "\u0000" not in cleaned

    quoted = gmail_oauth._clean_email_body(
        "Role: Analyst\nOn Fri, Nov 20, 2026, Recruiter wrote:\n> Previous message"
    )
    assert quoted == "Role: Analyst"
    assert gmail_oauth._clean_email_body("Role: Analyst\n> Previous message") == "Role: Analyst"
    footer = gmail_oauth._clean_email_body(
        "Role: Analyst\nRecruiter: jobs@example.com\n\nUnsubscribe from these updates\nboilerplate"
    )
    assert footer == "Role: Analyst\nRecruiter: jobs@example.com"

    message = gmail_oauth._email_message({
        "id": "clean-message",
        "payload": {
            "headers": [
                {"name": "Subject", "value": "Internship offer"},
                {"name": "From", "value": "Recruiter <jobs@example.com>"},
            ],
            "mimeType": "text/plain",
            "body": {"data": _encoded_body("Role: Data Intern\nStipend: Rs 12,000")},
        },
    })
    assert message["offer_text"] == (
        "Subject: Internship offer\n"
        "From: Recruiter <jobs@example.com>\n\n"
        "Role: Data Intern\nStipend: Rs 12,000"
    )


def check_google_oauth_config_file_lookup():
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        paths = (
            root / "backend" / "client_secret.json",
            root / "client_secret.json",
            root / "etc" / "secrets" / "client_secret.json",
        )
        for path in paths:
            path.parent.mkdir(parents=True, exist_ok=True)

        with (
            patch.object(gmail_oauth, "GOOGLE_CLIENT_SECRET_FILES", paths),
            patch.dict(os.environ, {
                "GOOGLE_CLIENT_ID": "",
                "GOOGLE_CLIENT_SECRET": "",
                "GOOGLE_REDIRECT_URI": "",
            }),
        ):
            for path in paths:
                for candidate in paths:
                    candidate.unlink(missing_ok=True)
                path.write_text(json.dumps({
                    "web": {
                        "client_id": "file-client-id",
                        "client_secret": "file-client-secret",
                        "redirect_uris": [
                            "https://offercheck.example/auth/google/callback",
                        ],
                    },
                }), encoding="utf-8")
                assert gmail_oauth._oauth_config() == (
                    "file-client-id",
                    "file-client-secret",
                    "https://offercheck.example/auth/google/callback",
                )

            with patch.dict(os.environ, {
                "GOOGLE_CLIENT_ID": "environment-client-id",
                "GOOGLE_CLIENT_SECRET": "environment-client-secret",
                "GOOGLE_REDIRECT_URI": "https://override.example/auth/google/callback",
            }):
                assert gmail_oauth._oauth_config() == (
                    "environment-client-id",
                    "environment-client-secret",
                    "https://override.example/auth/google/callback",
                )


def check_gmail_cookie_survives_cold_start():
    secret = b"stable-test-session-secret"
    session = gmail_oauth.GmailSession(
        access_token="test-access-token",
        refresh_token="test-refresh-token",
        expires_at=1900000000,
        user_id="test-google-user",
        email="candidate@example.com",
        name="Test Candidate",
        picture="https://example.com/avatar.png",
    )
    cookie = gmail_oauth._encode_session_cookie(session, secret)
    assert "test-access-token" not in cookie
    assert "test-refresh-token" not in cookie
    assert "candidate@example.com" not in cookie
    with patch.dict(os.environ, {"SESSION_SECRET": secret.decode("utf-8")}):
        gmail_oauth.sessions.clear()
        assert gmail_oauth._session_id_from_cookie(cookie) == cookie
        decoded = gmail_oauth._session_for_cookie(cookie)
        assert decoded == session
        assert cookie in gmail_oauth.sessions
        tampered = cookie[:-1] + ("A" if cookie[-1] != "A" else "B")
        assert gmail_oauth._session_id_from_cookie(tampered) is None
        expired_cookie = gmail_oauth._encode_session_cookie(
            gmail_oauth.GmailSession("expired-token", None, time.time() - 1),
            secret,
        )
        assert gmail_oauth._session_id_from_cookie(expired_cookie) is None


def check_gmail_cookie_clears_securely_on_hosted_runtime():
    with patch.dict(os.environ, {"VERCEL": "1", "GOOGLE_REDIRECT_URI": ""}):
        response = Response()
        gmail_oauth.clear_session_cookies(response)
    assert "secure" in response.headers["set-cookie"].lower()


class FakeGoogleClient:
    candidate_mode = "paged"

    def __init__(self, timeout=None):
        self.timeout = timeout

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc_value, traceback):
        return False

    async def post(self, url, data=None, headers=None):
        assert url == gmail_oauth.GOOGLE_TOKEN_URL
        token = "test-access-token"
        if data["grant_type"] == "refresh_token":
            assert data["refresh_token"] == "test-refresh-token"
            token = "refreshed-access-token"
        else:
            assert data["grant_type"] == "authorization_code"
            if data.get("code") == "other-account-code":
                token = "other-access-token"
        request = httpx.Request("POST", url)
        return httpx.Response(
            200,
            json={
                "access_token": token,
                "refresh_token": "test-refresh-token" if data["grant_type"] == "authorization_code" else None,
                "expires_in": 3600,
            },
            request=request,
        )

    async def get(self, url, params=None, headers=None):
        if url == gmail_oauth.GOOGLE_USERINFO_URL:
            token = headers["Authorization"].split()[-1]
            user_id = "other-google-user" if token == "other-access-token" else "test-google-user"
            return httpx.Response(
                200,
                json={
                    "sub": user_id,
                    "email": f"{user_id}@example.com",
                    "email_verified": True,
                    "name": "Test Candidate",
                    "picture": "https://example.com/avatar.png",
                },
                request=httpx.Request("GET", url),
            )
        assert headers["Authorization"] in {
            "Bearer test-access-token",
            "Bearer refreshed-access-token",
        }
        request = httpx.Request("GET", url)
        if url.endswith("/messages"):
            assert params["maxResults"] == "25"
            assert "freelance" in params["q"]
            assert '"offer letter"' in params["q"]
            assert '"internship offer"' in params["q"]
            assert '"job offer"' in params["q"]
            assert '"pleased to offer"' in params["q"]
            assert '"selected for"' in params["q"]
            assert '"appointment letter"' in params["q"]
            assert '"joining date"' in params["q"]
            assert "CTC" in params["q"]
            assert "-unsubscribe" in params["q"]
            assert "-from:unstop.news" in params["q"]
            assert "-from:linkedin.com" in params["q"]
            assert "-from:internshala.com" in params["q"]
            assert "-from:naukri.com" in params["q"]
            assert '-"recommended opportunities"' in params["q"]
            assert '-"view all internships"' in params["q"]
            assert '-"view all competitions"' in params["q"]
            assert '-"register here"' in params["q"]
            assert "-category:promotions" in params["q"]
            assert "-category:social" in params["q"]
            if self.candidate_mode == "empty":
                return httpx.Response(200, json={"messages": []}, request=request)
            if self.candidate_mode == "few":
                return httpx.Response(
                    200,
                    json={
                        "messages": [
                            {"id": "message-1"},
                            {"id": "message-weekly-digest"},
                            {"id": "message-noise"},
                            {"id": "message-2"},
                        ],
                    },
                    request=request,
                )
            if params.get("pageToken"):
                return httpx.Response(
                    200,
                    json={"messages": [{"id": "message-10"}, {"id": "message-11"}]},
                    request=request,
                )
            return httpx.Response(
                200,
                json={
                    "messages": [
                        *({"id": f"message-{number}"} for number in range(1, 10)),
                        {"id": "message-weekly-digest"},
                        {"id": "message-noise"},
                    ],
                    "nextPageToken": "page-2",
                },
                request=request,
            )
        message_id = url.rsplit("/", 1)[-1]
        assert message_id.startswith("message-")
        if message_id == "message-noise":
            subject = "Limited-time offer: headphones"
            body_text = "Save 30 percent on headphones during our store sale."
            headers = []
            internal_date = "1800000000000"
        elif message_id == "message-1":
            subject = "Internship offer"
            body_text = "Role: Data Intern\nStipend: Rs 12,000"
            headers = [
                {"name": "From", "value": "Recruiter <jobs@example.org>"},
                {"name": "Reply-To", "value": "reply@gmail.com"},
                {"name": "Received-SPF", "value": "pass"},
                {"name": "Authentication-Results", "value": "mx.example; dkim=fail"},
                {"name": "Subject", "value": subject},
                {"name": "Date", "value": "Sat, 21 Nov 2026 10:00:00 +0000"},
            ]
            internal_date = "1799999999000"
        elif message_id == "message-weekly-digest":
            subject = "Weekly internship opportunities"
            body_text = (
                "This week: several internships for students. "
                "Review the available positions."
            )
            headers = [
                {"name": "From", "value": "Weekly Updates <weekly@example.org>"},
                {"name": "Subject", "value": subject},
                {"name": "Date", "value": "Sat, 21 Nov 2026 10:00:00 +0000"},
            ]
            internal_date = "1800000001000"
        else:
            subject = f"Data internship offer {message_id}"
            body_text = f"Role: Data Intern {message_id}; Stipend Rs 12,000."
            headers = [
                {"name": "From", "value": "Recruiter <jobs@example.org>"},
                {"name": "Subject", "value": subject},
                {"name": "Date", "value": "Sat, 21 Nov 2026 10:00:00 +0000"},
            ]
            internal_date = str(1799999998000 - int(message_id.split("-")[-1]) * 1000)
        return httpx.Response(
            200,
            json={
                "id": message_id,
                "internalDate": internal_date,
                "snippet": (
                    "Student internships this week"
                    if message_id == "message-weekly-digest"
                    else "An internship offer" if message_id != "message-noise" else "Store sale"
                ),
                "payload": {
                    "mimeType": "multipart/alternative",
                    "headers": headers,
                    "parts": [
                        {
                            "mimeType": "text/html",
                            "body": {"data": _encoded_body("<p>HTML fallback</p>")},
                        },
                        {
                            "mimeType": "text/plain",
                            "body": {"data": _encoded_body(body_text)},
                        },
                    ],
                },
            },
            request=request,
        )


async def check_google_login_and_account_isolation():
    with tempfile.TemporaryDirectory() as directory:
        test_config = {
            "SESSION_SECRET": "google-login-test-secret",
            "GOOGLE_CLIENT_ID": "test-client-id",
            "GOOGLE_CLIENT_SECRET": "test-client-secret",
            "GOOGLE_REDIRECT_URI": gmail_oauth.DEFAULT_REDIRECT_URI,
            "DATABASE_URL": "",
            "SUPABASE_DB_URL": "",
            "UPSTASH_REDIS_REST_URL": "",
            "UPSTASH_REDIS_REST_TOKEN": "",
            "OFFER_CHECK_STORAGE_DIR": directory,
            "VERCEL": "",
        }
        transport = httpx.ASGITransport(app=app_module.app)
        test_client_class = httpx.AsyncClient
        with patch.dict(os.environ, test_config), patch.object(
            gmail_oauth.httpx,
            "AsyncClient",
            FakeGoogleClient,
        ):
            async with test_client_class(
                transport=transport,
                base_url="http://testserver",
            ) as client:
                for code, expected_id in (
                    ("test-auth-code", "test-google-user"),
                    ("other-account-code", "other-google-user"),
                ):
                    start = await client.get(
                        "/auth/google/start",
                        params={"mode": "login"},
                    )
                    params = parse_qs(urlparse(start.headers["location"]).query)
                    assert set(params["scope"][0].split()) == set(gmail_oauth.LOGIN_SCOPES)
                    assert "access_type" not in params
                    callback = await client.get(
                        "/auth/google/callback",
                        params={
                            "code": code,
                            "state": params["state"][0],
                        },
                    )
                    assert callback.status_code == 303
                    me = (await client.get("/api/auth/me")).json()
                    assert me["authenticated"] is True
                    assert me["user"]["id"] == expected_id
                    cookie = client.cookies.get(gmail_oauth.SESSION_COOKIE)
                    assert cookie and "example.com" not in cookie
                    if expected_id == "test-google-user":
                        await client.put(
                            "/api/profile",
                            json={"name": "Account One", "target_roles": ["Analyst"]},
                        )
                        await client.put(
                            "/api/reports/account-one-report",
                            json={"report": {"headline": "Account One report"}},
                        )
                    else:
                        profile = (await client.get("/api/profile")).json()["profile"]
                        reports = (await client.get("/api/reports")).json()["reports"]
                        assert profile["name"] == ""
                        assert reports == []
                        await client.put(
                            "/api/profile",
                            json={"name": "Account Two"},
                        )

                logout = await client.post("/api/auth/logout")
                assert logout.status_code == 200
                assert client.cookies.get(gmail_oauth.SESSION_COOKIE) is None
                assert (await client.get("/api/auth/me")).json()["authenticated"] is False


async def run_gmail_oauth_checks():
    check_session_secret_setup()
    check_hosted_session_secret_is_required()
    check_google_oauth_config_file_lookup()
    check_gmail_cookie_survives_cold_start()
    check_gmail_cookie_clears_securely_on_hosted_runtime()
    test_config = {
        "SESSION_SECRET": "test-session-secret",
        "GOOGLE_CLIENT_ID": "test-client-id",
        "GOOGLE_CLIENT_SECRET": "test-client-secret",
        "GOOGLE_REDIRECT_URI": gmail_oauth.DEFAULT_REDIRECT_URI,
    }
    classifier_batches = []

    async def fake_batch_classifier(messages):
        classifier_batches.append([message["id"] for message in messages])
        return {
            message["id"]: {
                "is_offer": message["id"] != "message-weekly-digest",
                "classification": (
                    "NOISE_DIGEST"
                    if message["id"] == "message-weekly-digest"
                    else "DIRECT_OFFER"
                ),
                "filter_badge": (
                    "Filtered"
                    if message["id"] == "message-weekly-digest"
                    else "Direct Offer"
                ),
                "filter_reason": (
                    "Classified as a bulk digest or promotion."
                    if message["id"] == "message-weekly-digest"
                    else "Personal job or internship offer details found."
                ),
            }
            for message in messages
        }

    gmail_oauth.sessions.clear()
    transport = httpx.ASGITransport(app=app_module.app)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
        with patch.dict(os.environ, test_config):
            with (
                patch.object(gmail_oauth.httpx, "AsyncClient", FakeGoogleClient),
                patch.object(gmail_oauth, "classify_gmail_candidates", fake_batch_classifier),
            ):
                start = await client.get("/auth/google/start")
                assert start.status_code == 302
                authorization = urlparse(start.headers["location"])
                params = parse_qs(authorization.query)
                assert authorization.netloc == "accounts.google.com"
                assert set(params["scope"][0].split()) == {
                    *gmail_oauth.LOGIN_SCOPES,
                    gmail_oauth.GMAIL_SCOPE,
                }
                assert params["access_type"] == ["offline"]
                assert params["redirect_uri"] == [gmail_oauth.DEFAULT_REDIRECT_URI]
                state = params["state"][0]
                assert client.cookies.get(gmail_oauth.STATE_COOKIE) == state

                callback = await client.get(
                    "/auth/google/callback",
                    params={"code": "test-auth-code", "state": state},
                )
                assert callback.status_code == 303
                assert callback.headers["location"] == "/"
                session_cookie_header = callback.headers["set-cookie"].lower()
                assert "httponly" in session_cookie_header
                assert "samesite=lax" in session_cookie_header
                assert "secure" not in session_cookie_header
                assert client.cookies.get(gmail_oauth.SESSION_COOKIE)

                gmail_oauth.sessions.clear()
                auth_status = await client.get("/api/auth/me")
                assert auth_status.json()["user"] == {
                    "id": "test-google-user",
                    "email": "test-google-user@example.com",
                    "name": "Test Candidate",
                    "picture": "https://example.com/avatar.png",
                }
                wrong_account_start = await client.get(
                    "/auth/google/start",
                    params={"mode": "gmail"},
                )
                wrong_state = parse_qs(
                    urlparse(wrong_account_start.headers["location"]).query
                )["state"][0]
                mismatch = await client.get(
                    "/auth/google/callback",
                    params={"code": "other-account-code", "state": wrong_state},
                )
                assert mismatch.headers["location"] == "/?gmail_error=account_mismatch"
                assert (await client.get("/api/auth/me")).json()["user"]["id"] == "test-google-user"
                status = await client.get("/api/gmail/status")
                assert status.json() == {"configured": True, "connected": True}

                messages = await client.get("/api/gmail/messages")
                assert messages.status_code == 200
                found_messages = messages.json()["messages"]
                assert len(found_messages) == 10
                assert [message["id"] for message in found_messages] == [
                    f"message-{number}" for number in range(1, 11)
                ]
                assert messages.json()["filtered_count"] == 2
                assert "message-weekly-digest" in classifier_batches[-1]
                assert "message-10" in classifier_batches[-1]
                assert "message-11" in classifier_batches[-1]
                assert "message-noise" not in classifier_batches[-1]
                print("PASS: /api/gmail/messages excludes pre-filtered and AI-classified noise")
                message = found_messages[0]
                assert message["sender"] == "Recruiter <jobs@example.org>"
                assert message["subject"] == "Internship offer"
                assert message["date"] == "Sat, 21 Nov 2026 10:00:00 +0000"
                assert message["snippet"] == "An internship offer"
                assert message["body"] == "Role: Data Intern\nStipend: Rs 12,000"
                assert message["offer_text"] == (
                    "Subject: Internship offer\n"
                    "From: Recruiter <jobs@example.org>\n\n"
                    "Role: Data Intern\nStipend: Rs 12,000"
                )
                assert message["is_offer"] is True
                assert message["classification"] == "DIRECT_OFFER"
                assert message["filter_badge"] == "Direct Offer"

                FakeGoogleClient.candidate_mode = "few"
                few_messages = await client.get("/api/gmail/messages")
                assert [item["id"] for item in few_messages.json()["messages"]] == ["message-1", "message-2"]
                assert few_messages.json()["filtered_count"] == 2
                FakeGoogleClient.candidate_mode = "empty"
                empty_messages = await client.get("/api/gmail/messages")
                assert empty_messages.json() == {"messages": [], "filtered_count": 0}
                FakeGoogleClient.candidate_mode = "paged"

                session_id = next(iter(gmail_oauth.sessions))
                gmail_oauth.sessions[session_id].expires_at = 0
                refreshed = await client.get("/api/gmail/messages")
                assert refreshed.status_code == 200
                assert len(refreshed.json()["messages"]) == 10
                assert gmail_oauth.sessions[session_id].access_token == "refreshed-access-token"
                assert len(classifier_batches) == 4
                assert all(len(batch) <= gmail_oauth.GMAIL_PAGE_SIZE for batch in classifier_batches)
                assert classifier_batches[0].count("message-weekly-digest") == 1
                assert (await client.get("/api/auth/me")).json()["user"]["id"] == "test-google-user"
                no_llm_keys = {
                    "GMAIL_CLASSIFY_MODEL": "fast-test-model",
                    "GROQ_API_KEY": "",
                    "GEMINI_API_KEY": "",
                    "GEMINI_ANALYZE_API_KEY": "",
                    "ANALYZE_API_KEY": "",
                }
                with (
                    patch.dict(os.environ, no_llm_keys),
                    patch.object(
                        gmail_oauth,
                        "classify_gmail_candidates",
                        gmail_filter.classify_gmail_candidates,
                    ),
                ):
                    fallback_response = await client.get("/api/gmail/messages")
                assert fallback_response.status_code == 200
                assert len(fallback_response.json()["messages"]) == 10
                assert fallback_response.json()["filtered_count"] == 2
                assert "message-weekly-digest" not in {
                    item["id"] for item in fallback_response.json()["messages"]
                }
                print("PASS: /api/gmail/messages stays 200 and filters noise without LLM keys")
                metadata = {}
                offer_text, header_flags = await gmail_oauth.load_gmail_offer_text(
                    session_id,
                    "message-1",
                    metadata,
                )
                assert "Stipend: Rs 12,000" in offer_text
                assert offer_text.startswith(
                    "Subject: Internship offer\n"
                    "From: Recruiter <jobs@example.org>\n\n"
                )
                assert "Date:" not in offer_text
                assert header_flags == ["Reply-To does not match From", "DKIM failed"]
                assert metadata == {
                    "sender": "Recruiter <jobs@example.org>",
                    "subject": "Internship offer",
                    "date": "Sat, 21 Nov 2026 10:00:00 +0000",
                }

                captured_flags = []

                async def fake_extract_offer(text, hints):
                    assert "Role: Data Intern" in text
                    return ExtractedOffer(company="Example", role="Data Intern"), False

                async def accept_analysis_offer(candidates):
                    assert "Role: Data Intern" in candidates[0]["body"]
                    return {"analysis-input": {"is_offer": True}}

                async def fake_investigate(company, role, website, domain, progress, **kwargs):
                    return []

                async def fake_compose_report(offer, evidence, findings, flags, verdict, language, offer_text):
                    captured_flags.extend(flags)
                    return {
                        "verdict_level": verdict,
                        "headline": "Email reviewed",
                        "summary": "Email details were included.",
                        "claims": [],
                        "sources": [],
                        "cant_verify": [],
                        "do_this": [],
                        "ask_them": [],
                    }

                with (
                    patch.object(app_module, "extract_offer", fake_extract_offer),
                    patch.object(app_module, "classify_gmail_candidates", accept_analysis_offer),
                    patch.object(app_module, "investigate", fake_investigate),
                    patch.object(app_module, "process_evidence", lambda groups, offer: []),
                    patch.object(app_module, "build_findings", lambda offer, evidence, text: ([], [], "UNVERIFIED")),
                    patch.object(app_module, "compose_report", fake_compose_report),
                ):
                    started = await client.post(
                        "/analyze",
                        data={
                            "text": "Internship offer",
                            "gmail_message_id": "message-1",
                        },
                    )
                    assert started.status_code == 202
                    stream = await client.get(f"/stream/{started.json()['job_id']}")
                assert stream.status_code == 200
                assert "Email reviewed" in stream.text
                assert captured_flags == ["Reply-To does not match From", "DKIM failed"]
                report_event = next(
                    event
                    for line in stream.text.splitlines()
                    if line.startswith("data: ")
                    for event in [json.loads(line.removeprefix("data: "))]
                    if event.get("type") == "report"
                )
                assert report_event["email_metadata"] == {
                    "sender": "Recruiter <jobs@example.org>",
                    "subject": "Internship offer",
                    "date": "Sat, 21 Nov 2026 10:00:00 +0000",
                }
                assert report_event["email_checks"] == [
                    "Reply-To does not match From",
                    "DKIM failed",
                ]

                disconnected = await client.post("/api/gmail/disconnect")
                assert disconnected.status_code == 200
                assert disconnected.json() == {"connected": False}
                status = await client.get("/api/gmail/status")
                assert status.json()["connected"] is False
                assert (await client.get("/api/auth/me")).json()["authenticated"] is True
                messages = await client.get("/api/gmail/messages")
                assert messages.status_code == 401
                assert messages.json()["detail"] == "Connect Gmail to view your messages."

                with patch.dict(os.environ, {"GOOGLE_CLIENT_ID": "", "GOOGLE_CLIENT_SECRET": ""}):
                    unconfigured = await client.get("/api/gmail/status")
                    assert unconfigured.json() == {"configured": False, "connected": False}
                    start = await client.get("/auth/google/start")
                    assert start.headers["location"] == "/?gmail_error=not_configured"

    print("gmail_oauth: session secret, OAuth, email cleanup/import, header checks, and disconnect passed")


if __name__ == "__main__":
    check_gmail_text_cleanup()
    check_expanded_gmail_search_terms()
    asyncio.run(run_gmail_oauth_checks())
    asyncio.run(check_google_login_and_account_isolation())
