from datetime import datetime, timezone
from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse

if __package__:
    from .models import Evidence, ExtractedOffer
else:
    from models import Evidence, ExtractedOffer


JOB_BOARD_DOMAINS = {
    "glassdoor.com",
    "indeed.com",
    "indeed.co.in",
    "internshala.com",
    "hirist.tech",
    "linkedin.com",
    "monsterindia.com",
    "naukri.com",
    "shine.com",
    "unstop.com",
    "wellfound.com",
}


def _host_matches(host: str, domain: str) -> bool:
    return host == domain or host.endswith(f".{domain}")


def _dedupe_key(url: str) -> str:
    parsed = urlparse(url)
    query = [
        (key, value)
        for key, value in parse_qsl(parsed.query, keep_blank_values=True)
        if not key.lower().startswith("utm_") and key.lower() not in {"fbclid", "gclid"}
    ]
    return urlunparse(parsed._replace(query=urlencode(query), fragment=""))


def source_type(url: str, company_domain: str | None) -> str:
    host = (urlparse(url).hostname or "").lower().removeprefix("www.")
    if any(_host_matches(host, domain) for domain in ("reddit.com", "quora.com")) or host.startswith("forum."):
        return "forum"
    if any(
        _host_matches(host, domain)
        for domain in ("news.google.com", "timesofindia.com", "hindustantimes.com")
    ):
        return "news"
    if company_domain:
        domain_url = company_domain if "://" in company_domain else f"//{company_domain}"
        expected = (urlparse(domain_url).hostname or company_domain).lower().removeprefix("www.")
        if _host_matches(host, expected):
            return "official"
    if any(_host_matches(host, domain) for domain in JOB_BOARD_DOMAINS):
        return "job_board"
    return "unknown"


def process_evidence(groups: dict[str, list[dict]], offer: ExtractedOffer) -> list[Evidence]:
    evidence: list[Evidence] = []
    seen: dict[str, Evidence] = {}
    retrieved_at = datetime.now(timezone.utc).isoformat()
    company_domain = offer.company_domain
    if not company_domain and offer.website_url:
        company_domain = urlparse(offer.website_url).netloc

    for group_name, results in groups.items():
        for position, result in enumerate(results):
            url = result.get("url") or result.get("href")
            if not url:
                continue
            parsed_url = urlparse(url)
            if parsed_url.scheme not in {"http", "https"} or not parsed_url.netloc:
                continue
            dedupe_key = _dedupe_key(url)
            query_type = group_name if group_name in {
                "official",
                "careers",
                "role",
                "recruiter",
                "email_domain",
                "pay",
                "fraud_notice",
                "scam_reports",
                "registration_news",
            } else None
            if dedupe_key in seen:
                if query_type and query_type not in seen[dedupe_key].query_types:
                    seen[dedupe_key].query_types.append(query_type)
                continue
            title = result.get("title") or result.get("name") or "Search result"
            contents = result.get("contents") or {}
            snippets = (
                result.get("snippet")
                or result.get("snippets")
                or contents.get("highlights")
                or []
            )
            if isinstance(snippets, list):
                snippet = " ".join(
                    item if isinstance(item, str) else str(
                        item.get("snippet") or item.get("text") or item.get("content") or ""
                    )
                    for item in snippets[:2]
                )
            else:
                snippet = str(snippets)
            if not snippet:
                snippet = str(result.get("description") or "")
            domain = (parsed_url.hostname or "").removeprefix("www.")
            item = Evidence(
                id=f"e{len(evidence) + 1}",
                claim_id="",
                url=url,
                title=title,
                snippet=snippet,
                source_type=source_type(url, company_domain),
                retrieved_at=retrieved_at,
                domain=domain,
                query_types=[query_type] if query_type else [],
            )
            evidence.append(item)
            seen[dedupe_key] = item
    return evidence
