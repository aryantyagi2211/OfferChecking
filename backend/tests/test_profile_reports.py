import asyncio
import json
import os
import tempfile
import time
from unittest.mock import patch

import httpx

import app as app_module
from models import ExtractedOffer
from report import dynamic_actions, red_flag_details, validate_output
from relevance import score_relevance
from rule_engine import build_findings


def check_profile_relevance():
    empty = score_relevance({}, "Data Analyst", "Python SQL internship")
    assert empty["relevance_score"] is None
    assert empty["relevance_verdict"] == "PROFILE_NOT_SET"

    background_only = {
        "headline": "Backend developer",
        "bio": "I build Python APIs and data tools.",
        "education": [{"degree": "Computer Science", "field": "Software Engineering"}],
        "experience": [{"title": "Backend developer", "description": "Built Python APIs"}],
        "projects": [{"name": "Offer parser", "description": "NLP and Python"}],
    }
    relevant_background = score_relevance(
        background_only,
        None,
        "Backend developer opening using Python APIs and NLP.",
    )
    unrelated_background = score_relevance(
        background_only,
        None,
        "Sales consultant role focused on customer outreach.",
    )
    assert relevant_background["relevance_score"] > unrelated_background["relevance_score"]
    assert relevant_background["profile_context_match"] > 0
    assert "overlaps with your profile background" in relevant_background["relevance_summary"]
    assert "background details" in unrelated_background["relevance_summary"]
    assert unrelated_background["profile_context_match"] == 0

    profile = {
        "target_roles": ["Data Analyst", "Product Analyst"],
        "key_skills": ["Python", "SQL", "Tableau"],
        "preferred_locations": ["Bengaluru"],
        "work_mode": "Remote",
    }
    result = score_relevance(
        profile,
        "Data Analyst",
        "Data Analyst internship, remote in Bengaluru. Work with Python and SQL.",
    )
    assert result["relevance_score"] == 86
    assert result["relevance_verdict"] == "STRONG_MATCH"
    assert result["matched_roles"] == ["Data Analyst"]
    assert result["skill_matches"] == ["Python", "SQL"]
    assert any("Tableau" in item for item in result["gaps_or_flags"])
    assert any("Target role match" in item for item in result["match_bullets"])
    assert any("Tableau" in item for item in result["mismatch_bullets"])

    full_profile = {
        "target_roles": ["Data Analyst"],
        "key_skills": ["Python", "SQL"],
        "preferred_locations": ["Bengaluru"],
        "work_mode": "Remote",
        "education": [{
            "degree": "BSc",
            "institution": "Example University",
            "field": "Computer Science",
        }],
        "experience": [{
            "title": "Data Intern",
            "company": "Example Co",
            "description": "Built SQL dashboards",
        }],
        "projects": [{
            "name": "OfferCheck",
            "description": "Built an offer analysis tool",
        }],
    }
    full_result = score_relevance(
        full_profile,
        "Data Analyst",
        "Data Analyst in Bengaluru, remote. Python and SQL. BSc Computer Science "
        "at Example University. Data Intern at Example Co built SQL dashboards. "
        "OfferCheck offer analysis tool.",
    )
    assert full_result["relevance_score"] == 100
    assert any("Education overlap" in item for item in full_result["match_bullets"])
    assert any("Experience overlap" in item for item in full_result["match_bullets"])
    assert any("Project overlap" in item for item in full_result["match_bullets"])
    education_only = score_relevance(
        {"education": [{"field": "Computer Science"}]},
        None,
        "Sales consultant role.",
    )
    assert education_only["relevance_score"] == 0
    assert education_only["relevance_verdict"] != "PROFILE_NOT_SET"


def check_dynamic_report_advice():
    offer = ExtractedOffer(
        company="Northgate Technologies",
        recruiter="Rohit",
        email_domain="gmail.com",
        role="Data Analyst",
        fee_asked=True,
        fee_amount="Rs 1,999",
        urgency="today",
    )
    offer_text = "Pay Rs 1,999 today only or this offer expires today."
    findings, flags, verdict = build_findings(offer, [], offer_text)
    profile = {
        "target_roles": ["Data Analyst"],
        "key_skills": ["Python"],
        "preferred_locations": ["Bengaluru"],
    }
    relevance = score_relevance(profile, offer.role, offer_text)
    actions = dynamic_actions(offer, findings, flags, verdict, profile, relevance)
    assert verdict == "HIGH_RISK"
    assert len(actions) == 3 and len(set(actions)) == 3
    assert any("Rs 1,999" in item for item in actions)
    assert any("Bengaluru" in item for item in actions)
    assert all(len(item.split()) <= 12 for item in actions)
    red_flags = red_flag_details(flags, offer)
    assert any("Fee requested: Rs 1,999" in item for item in red_flags)
    assert any("gmail.com" in item for item in red_flags)
    assert any("High-pressure" in item for item in red_flags)

    other_offer = ExtractedOffer(company="Riverbend Software", role="UX Designer")
    other_findings, other_flags, other_verdict = build_findings(
        other_offer, [], "UX Designer opportunity."
    )
    other_actions = dynamic_actions(
        other_offer,
        other_findings,
        other_flags,
        other_verdict,
        {"target_roles": ["UX Designer"]},
        score_relevance({"target_roles": ["UX Designer"]}, "UX Designer", "UX Designer opportunity."),
    )
    assert actions != other_actions


def check_suspicious_links_and_separate_red_flags():
    offer = ExtractedOffer(
        company="Northgate",
        company_domain="northgate.com",
        email_domain="gmail.com",
        role="Data Analyst",
        fee_asked=True,
        fee_amount="Rs 999",
        urgency="pay today",
    )
    offer_text = (
        "Pay Rs 999 today only or lose the role. "
        "Use https://northgate.com.verify-login.net/offer"
    )
    findings, flags, verdict = build_findings(offer, [], offer_text)
    assert "asks_fee" in flags
    assert "high_pressure_urgency" in flags
    assert "suspicious_link" in flags
    assert verdict == "HIGH_RISK"
    link_finding = next(item for item in findings if item["claim_id"] == "suspicious_link")
    assert link_finding["basis"] == "offer_text"
    assert link_finding["evidence_ids"] == []

    flags_details = red_flag_details(flags, offer, findings)
    assert any("Fee requested" in item for item in flags_details)
    assert any("deadline" in item for item in flags_details)
    assert any("link" in item.lower() for item in flags_details)
    assert any("verify-login.net" in item for item in flags_details)

    actions = dynamic_actions(offer, findings, flags, verdict)
    assert len(actions) == 3 and len(set(actions)) == 3
    assert any("pay" in item.lower() for item in actions)
    assert any("link" in item.lower() for item in actions)

    report = validate_output(
        {
            "headline": "Review this offer",
            "summary": "Some details could not be confirmed.",
            "claims": [],
            "cant_verify": ["Fee request missing", "Urgency missing", "Link missing"],
            "do_this": [],
            "ask_them": [],
        },
        [],
        findings,
        verdict,
        flags=flags,
    )
    assert all(
        not any(term in item.casefold() for term in ("fee", "urgency", "link"))
        for item in report["cant_verify"]
    )
    assert report["cant_verify"]
    assert all("email" not in item.casefold() for item in report["cant_verify"])

    legitimate_link_offer = ExtractedOffer(
        company="Northgate",
        company_domain="northgate.com",
        fee_asked=False,
    )
    _, legitimate_flags, _ = build_findings(
        legitimate_link_offer,
        [],
        "Apply at https://careers.northgate.com/jobs",
    )
    assert "suspicious_link" not in legitimate_flags


async def check_public_report_shares():
    with tempfile.TemporaryDirectory() as directory:
        config = {
            "OFFER_CHECK_STORAGE_DIR": directory,
            "OFFER_CHECK_PUBLIC_URL": "https://share.example.test",
            "DATABASE_URL": "",
            "SUPABASE_DB_URL": "",
            "UPSTASH_REDIS_REST_URL": "",
            "UPSTASH_REDIS_REST_TOKEN": "",
            "VERCEL": "",
        }
        transport = httpx.ASGITransport(app=app_module.app)
        with patch.dict(os.environ, config):
            async with httpx.AsyncClient(
                transport=transport,
                base_url="http://testserver",
            ) as client:
                offer = {
                    "verdict_level": "HIGH_RISK",
                    "headline": "Fee requested from applicant@example.com",
                    "summary": "Call +91 98765 43210 before paying.",
                    "email_metadata": {"from": "applicant@example.com"},
                    "access_token": "private-token-value",
                    "offer_text": "Private original email body",
                    "red_flags": ["Contact applicant@example.com"],
                    "claims": [{
                        "claim_id": "c1",
                        "status": "CONTRADICTED",
                        "text": "Email applicant@example.com",
                        "reason": "Phone +91 98765 43210",
                        "highlight": "Private original email body",
                        "evidence_ids": ["e1"],
                    }],
                    "sources": [{
                        "id": "e1",
                        "url": "https://company.example/fraud?token=private&ref=official",
                        "title": "Official notice",
                        "domain": "company.example",
                        "source_type": "official",
                        "snippet": "Contact applicant@example.com",
                    }],
                }
                created = await client.post(
                    "/api/reports/share",
                    json={"kind": "offer", "report": offer},
                )
                assert created.status_code == 200
                share = created.json()
                assert share["share_url"].startswith("https://share.example.test/share/")
                assert len(share["token"]) >= 30

                response = await client.get(f"/api/share/{share['token']}")
                assert response.status_code == 200
                snapshot = response.json()
                assert snapshot["kind"] == "offer"
                report = snapshot["report"]
                assert report["verdict_level"] == "HIGH_RISK"
                assert "email_metadata" not in report
                assert "access_token" not in report
                assert "offer_text" not in report
                assert "highlight" not in report["claims"][0]
                serialized = json.dumps(snapshot)
                assert "applicant@example.com" not in serialized
                assert "98765 43210" not in serialized
                assert "private-token-value" not in serialized
                assert "token=private" not in serialized
                assert "ref=official" in report["sources"][0]["url"]

                page = await client.get(f"/share/{share['token']}?print=1")
                assert page.status_code == 200
                assert "sharedReport" in page.text and "share.js" in page.text
                assert page.headers["x-robots-tag"] == "noindex, nofollow"
                assert (await client.get("/api/share/not-a-valid-token")).status_code == 404

                job_report = {
                    "verdict_level": "WORTH_APPLYING",
                    "verdict_label": "Worth Applying",
                    "fit_score": 84,
                    "headline": "Strong skill match",
                    "summary": "Role summary.",
                    "company": "Example Co",
                    "role": "Data Analyst",
                    "url": "https://jobs.example.test/role?session=private&source=board",
                    "signals": {
                        "company_verified": "Confirmed",
                        "posting_freshness": "Active",
                        "fee_risk": "None found",
                        "private_email_header": "applicant@example.com",
                    },
                    "matched_skills": ["Python"],
                    "missing_skills": ["Tableau"],
                    "user_profile": {"name": "Private User"},
                }
                job_share = await client.post(
                    "/api/reports/share",
                    json={"kind": "job_post", "report": job_report},
                )
                assert job_share.status_code == 200
                shared_job = (await client.get(f"/api/share/{job_share.json()['token']}")).json()
                assert shared_job["kind"] == "job_post"
                assert shared_job["report"]["fit_score"] == 84
                assert shared_job["report"]["signals"] == {
                    "company_verified": "Confirmed",
                    "posting_freshness": "Active",
                    "fee_risk": "None found",
                }
                assert "user_profile" not in shared_job["report"]
                assert "session=" not in shared_job["report"]["url"]


async def check_profile_and_report_api():
    with tempfile.TemporaryDirectory() as directory:
        config = {
            "SESSION_SECRET": "profile-storage-test-secret",
            "OFFER_CHECK_STORAGE_DIR": directory,
            "DATABASE_URL": "",
            "SUPABASE_DB_URL": "",
            "UPSTASH_REDIS_REST_URL": "",
            "UPSTASH_REDIS_REST_TOKEN": "",
            "VERCEL": "",
        }
        transport = httpx.ASGITransport(app=app_module.app)
        with patch.dict(os.environ, config):
            async with httpx.AsyncClient(
                transport=transport,
                base_url="http://testserver",
            ) as client:
                profile_response = await client.put(
                    "/api/profile",
                    json={
                        "name": "Aryan",
                        "headline": "CS student",
                        "target_roles": ["Data Analyst", "Product Analyst"],
                        "key_skills": ["Python", "SQL"],
                        "preferred_locations": ["Bengaluru"],
                        "work_mode": "Remote",
                        "notes": "Looking for internships",
                        "bio": "Aspiring analyst with Python experience.",
                        "education": [
                            {
                                "degree": "BSc",
                                "institution": "Example University",
                                "field": "Computer Science",
                                "graduation_year": "2027",
                            }
                        ],
                        "experience": [
                            {
                                "title": "Data Intern",
                                "company": "Example Co",
                                "duration": "3 months",
                                "description": "Built SQL dashboards",
                            }
                        ],
                        "projects": [
                            {
                                "name": "OfferCheck",
                                "description": "Built an offer analysis tool",
                                "url": "https://example.com/project",
                            }
                        ],
                    },
                )
                assert profile_response.status_code == 200
                assert profile_response.json()["storage_mode"] == "local_json"
                assert profile_response.json()["profile"]["target_roles"] == [
                    "Data Analyst",
                    "Product Analyst",
                ]
                saved_profile = (await client.get("/api/profile")).json()["profile"]
                assert saved_profile["name"] == "Aryan"
                assert saved_profile["education"][0]["field"] == "Computer Science"
                assert saved_profile["experience"][0]["title"] == "Data Intern"
                assert saved_profile["projects"][0]["name"] == "OfferCheck"

                full_report = {
                    "headline": "Data analyst internship",
                    "summary": "A report with evidence.",
                    "verdict_level": "UNVERIFIED",
                    "relevance_score": 79,
                    "sources": [{"id": "e1", "url": "https://example.com"}],
                    "email_metadata": {"sender": "Recruiter <jobs@example.com>"},
                    "email_checks": ["DKIM passed"],
                }
                report_id = "report-test-1"
                saved_response = await client.put(
                    f"/api/reports/{report_id}",
                    json={"report": full_report, "saved": False},
                )
                assert saved_response.status_code == 200
                assert saved_response.json()["storage_mode"] == "local_json"
                listed = await client.get("/api/reports")
                assert listed.json()["reports"][0]["id"] == report_id
                assert listed.json()["reports"][0]["report"] == full_report
                details = await client.get(f"/api/reports/{report_id}")
                assert details.json()["report"] == full_report

                toggled = await client.post(
                    f"/api/reports/{report_id}/save",
                    json={"saved": True},
                )
                assert toggled.status_code == 401
                saved_detail = (await client.get(f"/api/reports/{report_id}")).json()
                assert saved_detail["saved"] is False
                saved_list = await client.get("/api/reports?saved_only=true")
                assert saved_list.json()["reports"] == []

                unsaved = await client.post(
                    f"/api/reports/{report_id}/save",
                    json={"saved": False},
                )
                assert unsaved.status_code == 401
                assert (await client.get("/api/reports?saved_only=true")).json()["reports"] == []

                unauthenticated_saved_put = await client.put(
                    "/api/reports/report-test-2",
                    json={"report": full_report, "saved": True},
                )
                assert unauthenticated_saved_put.status_code == 401
                await client.put(
                    "/api/reports/report-test-2",
                    json={"report": full_report, "saved": False},
                )
                cleared = await client.delete("/api/reports")
                assert cleared.status_code == 200 and cleared.json()["deleted"] == 2

                deleted = await client.delete(f"/api/reports/{report_id}")
                assert deleted.status_code == 404
                assert (await client.get(f"/api/reports/{report_id}")).status_code == 404


async def check_account_scoped_remote_sync():
    remote_data = {}
    saved_update_calls = []

    def authenticated_user(request):
        user_id = request.cookies.get("test_google_user")
        return {"id": user_id, "email": f"{user_id}@example.com"} if user_id else None

    def get_profile(user_id):
        return remote_data.get(user_id, {}).get("profile")

    def put_profile(user_id, profile):
        remote_data.setdefault(user_id, {"profile": None, "reports": {}})["profile"] = profile

    def list_reports(user_id, saved_only=False):
        reports = list(remote_data.get(user_id, {}).get("reports", {}).values())
        return [item for item in reports if not saved_only or item["saved"]]

    def put_report(user_id, report_id, report, saved=False, created_at=None):
        user = remote_data.setdefault(user_id, {"profile": None, "reports": {}})
        record = {
            "id": report_id,
            "report": report,
            "saved": saved,
            "created_at": created_at or "2026-11-30T00:00:00+00:00",
            "saved_at": "2026-11-30T00:00:00+00:00" if saved else None,
        }
        user["reports"][report_id] = record
        return record

    def get_report(user_id, report_id):
        return remote_data.get(user_id, {}).get("reports", {}).get(report_id)

    def set_report_saved(user_id, report_id, saved):
        saved_update_calls.append((user_id, report_id, saved))
        record = get_report(user_id, report_id)
        if record:
            record["saved"] = saved
            record["saved_at"] = "2026-11-30T00:00:00+00:00" if saved else None
        return record

    transport = httpx.ASGITransport(app=app_module.app)
    test_config = {
        "SESSION_SECRET": "remote-storage-test-secret",
        "SUPABASE_DB_URL": "postgresql://test-connection",
        "DATABASE_URL": "",
        "UPSTASH_REDIS_REST_URL": "",
        "UPSTASH_REDIS_REST_TOKEN": "",
        "VERCEL": "1",
    }
    with (
        patch.dict(os.environ, test_config),
        patch.object(app_module, "authenticated_user_from_request", authenticated_user),
        patch.object(app_module.user_storage, "has_remote_storage", lambda: True),
        patch.object(app_module.user_storage, "storage_mode", lambda: "postgres"),
        patch.object(app_module.user_storage, "get_profile", get_profile),
        patch.object(app_module.user_storage, "put_profile", put_profile),
        patch.object(app_module.user_storage, "list_reports", list_reports),
        patch.object(app_module.user_storage, "put_report", put_report),
        patch.object(app_module.user_storage, "get_report", get_report),
        patch.object(app_module.user_storage, "set_report_saved", set_report_saved),
    ):
        async with httpx.AsyncClient(
            transport=transport,
            base_url="http://testserver",
        ) as first_browser, httpx.AsyncClient(
            transport=transport,
            base_url="http://testserver",
        ) as second_browser, httpx.AsyncClient(
            transport=transport,
            base_url="http://testserver",
        ) as another_user:
            first_browser.cookies.set("test_google_user", "google-sub-1")
            second_browser.cookies.set("test_google_user", "google-sub-1")
            another_user.cookies.set("test_google_user", "google-sub-2")

            await first_browser.put(
                "/api/profile",
                json={"name": "Aryan", "target_roles": ["Analyst"]},
            )
            full_report = {
                "headline": "Analyst offer",
                "verdict_level": "HIGH_RISK",
                "sources": [{"id": "e1", "url": "https://example.com"}],
                "email_metadata": {"from": "jobs@example.com"},
            }
            await first_browser.put(
                "/api/reports/report-remote",
                json={"report": full_report},
            )
            saved = await first_browser.post(
                "/api/reports/report-remote/save",
                json={"saved": True, "report": full_report},
            )
            assert saved.status_code == 200 and saved.json()["stored"] is True
            assert saved_update_calls == []
            repeated_save = await first_browser.post(
                "/api/reports/report-remote/save",
                json={"saved": True, "report": full_report},
            )
            assert repeated_save.status_code == 200
            assert repeated_save.json()["saved"] is True
            assert len([
                item for item in (await first_browser.get("/api/reports")).json()["reports"]
                if item["id"] == "report-remote"
            ]) == 1
            for report_id, verdict in (
                ("report-remote", "HIGH_RISK"),
                ("report-unverified", "UNVERIFIED"),
                ("report-evidence", "NO_RED_FLAGS_FOUND"),
            ):
                report_payload = (
                    full_report
                    if report_id == "report-remote"
                    else {"headline": verdict, "verdict_level": verdict, "sources": []}
                )
                if report_id == "report-remote":
                    save_response = saved
                else:
                    response = await first_browser.put(
                        f"/api/reports/{report_id}",
                        json={"report": report_payload, "saved": False},
                    )
                    assert response.status_code == 200
                    response = await first_browser.post(
                        f"/api/reports/{report_id}/save",
                        json={"saved": True, "report": report_payload},
                    )
                    save_response = response
                assert save_response.status_code == 200
                assert save_response.json()["saved"] is True

            history = (await first_browser.get("/api/reports")).json()["reports"]
            assert {
                item["report"]["verdict_level"] for item in history
            } == {"HIGH_RISK", "UNVERIFIED", "NO_RED_FLAGS_FOUND"}
            saved_history = (await first_browser.get(
                "/api/reports?saved_only=true"
            )).json()["reports"]
            assert {item["id"] for item in saved_history} == {
                "report-remote",
                "report-unverified",
                "report-evidence",
            }

            synced_profile = (await second_browser.get("/api/profile")).json()
            synced_reports = (await second_browser.get("/api/reports")).json()
            assert synced_profile["profile"]["name"] == "Aryan"
            assert any(
                item["report"] == full_report and item["saved"]
                for item in synced_reports["reports"]
            )

            unsaved = await first_browser.post(
                "/api/reports/report-remote/save",
                json={"saved": False, "report": full_report},
            )
            assert unsaved.status_code == 200 and unsaved.json()["saved"] is False
            assert saved_update_calls == [("google-sub-1", "report-remote", False)]
            saved_after_unsave = (await first_browser.get(
                "/api/reports?saved_only=true"
            )).json()["reports"]
            assert {item["id"] for item in saved_after_unsave} == {
                "report-unverified",
                "report-evidence",
            }
            synced_saved_after_unsave = (await second_browser.get(
                "/api/reports?saved_only=true"
            )).json()["reports"]
            assert {item["id"] for item in synced_saved_after_unsave} == {
                "report-unverified",
                "report-evidence",
            }
            remaining_history = (await first_browser.get("/api/reports")).json()["reports"]
            assert len(remaining_history) == 3

            isolated_profile = (await another_user.get("/api/profile")).json()
            isolated_reports = (await another_user.get("/api/reports")).json()
            assert isolated_profile["profile"]["name"] == ""
            assert isolated_reports["reports"] == []


async def check_analysis_includes_relevance():
    investigation_inputs = {}

    async def fake_extract_offer(text, hints):
        return ExtractedOffer(company="Example", role="Data Analyst"), False

    async def accept_offer(candidates):
        assert candidates[0]["body"] == "Data Analyst internship with Python and SQL"
        return {"analysis-input": {"is_offer": True}}

    async def fake_investigate(company, role, website, domain, progress, **kwargs):
        investigation_inputs.update(kwargs)
        return []

    async def fake_compose_report(offer, evidence, findings, flags, verdict, language, offer_text):
        return {
            "headline": "Offer reviewed",
            "summary": "Review the evidence before responding.",
            "claims": [],
            "sources": [],
            "cant_verify": [],
            "do_this": [],
            "ask_them": [],
        }

    profile = {
        "name": "",
        "headline": "",
        "target_roles": ["Data Analyst"],
        "key_skills": ["Python", "SQL"],
        "preferred_locations": [],
        "work_mode": "",
        "notes": "",
    }
    transport = httpx.ASGITransport(app=app_module.app)
    async with httpx.AsyncClient(
        transport=transport,
        base_url="http://testserver",
    ) as client:
        with (
            patch.object(app_module, "extract_offer", fake_extract_offer),
            patch.object(app_module, "classify_gmail_candidates", accept_offer),
            patch.object(app_module, "investigate", fake_investigate),
            patch.object(app_module, "process_evidence", lambda groups, offer: []),
            patch.object(app_module, "build_findings", lambda offer, evidence, text: ([], [], "UNVERIFIED")),
            patch.object(app_module, "compose_report", fake_compose_report),
        ):
            started = await client.post(
                "/analyze",
                data={
                    "text": "Data Analyst internship with Python and SQL",
                    "profile_json": json.dumps(profile),
                },
            )
            assert started.status_code == 202
            stream = await client.get(f"/stream/{started.json()['job_id']}")
    report_lines = [
        json.loads(line.removeprefix("data: "))
        for line in stream.text.splitlines()
        if line.startswith("data: ")
    ]
    reports = [event for event in report_lines if event.get("type") == "report"]
    assert len(reports) == 1
    report = reports[0]
    assert report["relevance_score"] == 100
    assert report["relevance_verdict"] == "STRONG_MATCH"
    assert report["matched_roles"] == ["Data Analyst"]
    assert report["skill_matches"] == ["Python", "SQL"]
    assert len(report["do_this"]) == 3
    assert report["match_bullets"]
    assert investigation_inputs == {
        "recruiter": None,
        "email_domain": None,
        "pay": None,
        "fee_asked": None,
        "urgency": None,
        "payment_channel": None,
        "fee_amount": None,
    }


async def check_analysis_limits_and_job_expiry():
    original_jobs = dict(app_module.jobs)
    original_requests = app_module.analysis_requests.copy()
    app_module.jobs.clear()
    app_module.analysis_requests.clear()
    transport = httpx.ASGITransport(app=app_module.app)
    try:
        async with httpx.AsyncClient(
            transport=transport,
            base_url="http://testserver",
        ) as client:
            oversized_text = await client.post(
                "/analyze",
                data={"text": "x" * (app_module.MAX_OFFER_TEXT_CHARS + 1)},
            )
            assert oversized_text.status_code == 413
            oversized_body = await client.post(
                "/analyze",
                data={"text": "A job offer."},
                headers={"content-length": str(app_module.MAX_ANALYZE_REQUEST_BYTES + 1)},
            )
            assert oversized_body.status_code == 413
            oversized_profile = await client.post(
                "/analyze",
                data={
                    "text": "A genuine job offer for review.",
                    "profile_json": "x" * (app_module.MAX_PROFILE_JSON_CHARS + 1),
                },
            )
            assert oversized_profile.status_code == 413
            oversized_hint = await client.post(
                "/analyze",
                data={
                    "text": "A genuine job offer for review.",
                    "company": "x" * (app_module.MAX_HINT_FIELD_CHARS + 1),
                },
            )
            assert oversized_hint.status_code == 413

            app_module.analysis_requests.clear()
            with patch.object(app_module, "ANALYSIS_RATE_MAX_REQUESTS", 1):
                first = await client.post(
                    "/analyze",
                    data={
                        "text": "A genuine job offer for review.",
                        "profile_json": "{}",
                    },
                )
                second = await client.post(
                    "/analyze",
                    data={
                        "text": "Another genuine job offer for review.",
                        "profile_json": "{}",
                    },
                )
            assert first.status_code == 202
            assert second.status_code == 429
            assert int(second.headers["retry-after"]) > 0

            expired_job_id = "expired-job-test"
            app_module.jobs[expired_job_id] = {
                "created_at": time.monotonic() - app_module.ANALYSIS_JOB_TTL_SECONDS - 1
            }
            app_module._evict_expired_analysis_jobs()
            assert expired_job_id not in app_module.jobs

            app_module.analysis_requests.clear()
            with patch.object(app_module, "MAX_PENDING_ANALYSIS_JOBS", 0):
                busy = await client.post(
                    "/analyze",
                    data={
                        "text": "A genuine job offer for review.",
                        "profile_json": "{}",
                    },
                )
            assert busy.status_code == 503
            assert busy.headers["retry-after"] == "30"
    finally:
        app_module.jobs.clear()
        app_module.jobs.update(original_jobs)
        app_module.analysis_requests.clear()
        app_module.analysis_requests.update(original_requests)


if __name__ == "__main__":
    check_profile_relevance()
    check_dynamic_report_advice()
    check_suspicious_links_and_separate_red_flags()
    asyncio.run(check_public_report_shares())
    asyncio.run(check_profile_and_report_api())
    asyncio.run(check_account_scoped_remote_sync())
    asyncio.run(check_analysis_includes_relevance())
    asyncio.run(check_analysis_limits_and_job_expiry())
    print("profile_reports: scoring, profile persistence, report history, saving, and deletion passed")
