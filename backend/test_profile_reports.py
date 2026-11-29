import asyncio
import json
import os
import tempfile
from unittest.mock import patch

import httpx

import app as app_module
from models import ExtractedOffer
from relevance import score_relevance


def check_profile_relevance():
    empty = score_relevance({}, "Data Analyst", "Python SQL internship")
    assert empty["relevance_score"] is None
    assert empty["relevance_verdict"] == "PROFILE_NOT_SET"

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
    assert result["relevance_score"] == 88
    assert result["relevance_verdict"] == "STRONG_MATCH"
    assert result["matched_roles"] == ["Data Analyst"]
    assert result["skill_matches"] == ["Python", "SQL"]
    assert any("Tableau" in item for item in result["gaps_or_flags"])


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
                    },
                )
                assert profile_response.status_code == 200
                assert profile_response.json()["storage_mode"] == "local_json"
                assert profile_response.json()["profile"]["target_roles"] == [
                    "Data Analyst",
                    "Product Analyst",
                ]
                assert (await client.get("/api/profile")).json()["profile"]["name"] == "Aryan"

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
                details = await client.get(f"/api/reports/{report_id}")
                assert details.json()["report"] == full_report

                toggled = await client.post(
                    f"/api/reports/{report_id}/save",
                    json={"saved": True},
                )
                assert toggled.status_code == 200 and toggled.json()["saved"] is True
                saved_list = await client.get("/api/reports?saved_only=true")
                assert [item["id"] for item in saved_list.json()["reports"]] == [report_id]

                unsaved = await client.post(
                    f"/api/reports/{report_id}/save",
                    json={"saved": False},
                )
                assert unsaved.status_code == 200 and unsaved.json()["saved"] is False
                assert (await client.get("/api/reports?saved_only=true")).json()["reports"] == []

                await client.put(
                    "/api/reports/report-test-2",
                    json={"report": full_report, "saved": True},
                )
                cleared = await client.delete("/api/reports")
                assert cleared.status_code == 200 and cleared.json()["deleted"] == 2

                deleted = await client.delete(f"/api/reports/{report_id}")
                assert deleted.status_code == 404
                assert (await client.get(f"/api/reports/{report_id}")).status_code == 404


async def check_analysis_includes_relevance():
    async def fake_extract_offer(text, hints):
        return ExtractedOffer(company="Example", role="Data Analyst"), False

    async def fake_investigate(company, role, website, domain, progress):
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


if __name__ == "__main__":
    check_profile_relevance()
    asyncio.run(check_profile_and_report_api())
    asyncio.run(check_analysis_includes_relevance())
    print("profile_reports: scoring, profile persistence, report history, saving, and deletion passed")
