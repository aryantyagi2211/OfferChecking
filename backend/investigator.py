import asyncio
import logging
import os
from collections.abc import Awaitable, Callable
from urllib.parse import urlparse

import httpx


SEARCH_URL = "https://ydc-index.io/v1/search"
ProgressCallback = Callable[[dict], Awaitable[None]]
logger = logging.getLogger(__name__)


def _quoted_term(value: str | None, limit: int = 120) -> str:
    if not value:
        return ""
    cleaned = " ".join(value.replace('"', " ").split())[:limit]
    return f'"{cleaned}"' if cleaned else ""


async def search_one(client: httpx.AsyncClient, query: str) -> list[dict]:
    api_key = os.getenv("YOU_API_KEY")
    if not api_key:
        raise RuntimeError("YOU_API_KEY is not configured")

    response = await client.post(
        SEARCH_URL,
        headers={
            "X-API-Key": api_key,
            "Content-Type": "application/json",
        },
        json={
            "query": query,
            "count": 5,
            "country": "IN",
            "language": "EN",
            "extraction": {"extraction_mode": "highlights"},
        },
    )
    response.raise_for_status()
    data = response.json()
    results = data.get("results", [])
    if isinstance(results, dict):
        results = results.get("web", [])
    return results if isinstance(results, list) else []


def build_queries(
    company: str | None,
    role: str | None,
    website_url: str | None = None,
    company_domain: str | None = None,
    recruiter: str | None = None,
    email_domain: str | None = None,
    pay: str | None = None,
    fee_asked: bool | None = None,
    urgency: str | None = None,
    payment_channel: str | None = None,
    fee_amount: str | None = None,
) -> dict[str, str]:
    company_name = company or "unknown company"
    company_term = _quoted_term(company) or company_name
    role_term = _quoted_term(role)
    role_query_term = role_term or "job"
    domain_source = company_domain or website_url
    domain_url = (
        domain_source
        if domain_source and "://" in domain_source
        else f"//{domain_source or ''}"
    )
    domain_host = urlparse(domain_url).hostname if domain_source else None
    site = f"site:{domain_host}" if domain_host else ""
    queries = {
        "official": f"{company_term} official website {site}".strip(),
        "careers": f"{company_term} careers internships jobs {site}".strip(),
        "registration_news": f"{company_term} company registration business news",
    }
    if role:
        queries["role"] = f"{company_term} {role_term} job opening careers {site}".strip()
    if recruiter:
        queries["recruiter"] = (
            f'{_quoted_term(recruiter)} {company_term} recruiter hiring {role_term} role'
        ).strip()
    if email_domain:
        queries["email_domain"] = (
            f'{_quoted_term(email_domain)} {company_term} recruiter official email'
        ).strip()
    if pay:
        queries["pay"] = (
            f"{company_term} {role_query_term} "
            f'{_quoted_term(pay)} salary stipend'
        ).strip()
    if fee_asked is True or fee_amount or urgency or payment_channel:
        risk_terms = " ".join(filter(None, (
            "recruitment fee" if fee_asked is True or fee_amount else "",
            _quoted_term(fee_amount),
            _quoted_term(payment_channel),
            _quoted_term(urgency),
        )))
        queries["fraud_notice"] = (
            f"{company_term} official recruitment fraud notice candidate {risk_terms} {site}"
        ).strip()
        queries["scam_reports"] = (
            f"{company_term} {role_query_term} {risk_terms} "
            "recruitment fee scam urgency complaints"
        ).strip()
    return queries


async def investigate(
    company: str | None,
    role: str | None,
    website_url: str | None = None,
    company_domain: str | None = None,
    progress: ProgressCallback | None = None,
    recruiter: str | None = None,
    email_domain: str | None = None,
    pay: str | None = None,
    fee_asked: bool | None = None,
    urgency: str | None = None,
    payment_channel: str | None = None,
    fee_amount: str | None = None,
) -> dict[str, list[dict]]:
    queries = build_queries(
        company,
        role,
        website_url,
        company_domain,
        recruiter,
        email_domain,
        pay,
        fee_asked,
        urgency,
        payment_channel,
        fee_amount,
    )
    labels = {
        "official": "Finding the company's official site",
        "careers": "Checking the company's careers pages",
        "role": "Checking the specific role",
        "recruiter": "Checking the named recruiter",
        "email_domain": "Checking the sender's email domain",
        "pay": "Checking the stated pay details",
        "fraud_notice": "Looking for the company's recruitment-fraud notice",
        "scam_reports": "Searching reports about fake offers",
        "registration_news": "Checking company registration and news",
    }

    async def run_search(key: str, query: str, client: httpx.AsyncClient) -> tuple[str, list[dict]]:
        if progress:
            await progress({
                "type": "step",
                "id": f"search_{key}",
                "label": labels[key],
                "status": "running",
                "query": query,
            })
        results = await search_one(client, query)
        if progress:
            await progress({
                "type": "step",
                "id": f"search_{key}",
                "label": labels[key],
                "status": "done",
                "query": query,
            })
        return key, results

    async with httpx.AsyncClient(timeout=30) as client:
        keys = list(queries)
        outcomes = await asyncio.gather(
            *(run_search(key, queries[key], client) for key in keys),
            return_exceptions=True,
        )
    results = {}
    for key, outcome in zip(keys, outcomes):
        if isinstance(outcome, BaseException):
            if not isinstance(outcome, Exception):
                raise outcome
            logger.warning(
                "You.com search %s failed (%s); leaving related claims unverified.",
                key,
                type(outcome).__name__,
            )
            if progress:
                await progress({
                    "type": "step",
                    "id": f"search_{key}",
                    "label": f"Could not complete: {labels[key]}",
                    "status": "error",
                    "query": queries[key],
                })
            results[key] = []
            continue
        result_key, result_items = outcome
        results[result_key] = result_items
    return results
