import re
from urllib.parse import urlparse

if __package__:
    from .models import Evidence, ExtractedOffer
else:
    from models import Evidence, ExtractedOffer


FREE_EMAIL_DOMAINS = {
    "aol.com",
    "gmail.com",
    "hotmail.com",
    "icloud.com",
    "live.com",
    "outlook.com",
    "proton.me",
    "protonmail.com",
    "rediffmail.com",
    "yahoo.com",
    "yandex.com",
}
HIGH_PRESSURE_PATTERN = re.compile(
    r"\b(?:act now|pay now|pay today|pay.{0,30}immediately|"
    r"send.{0,20}(?:now|immediately)|confirm.{0,20}(?:now|immediately)|"
    r"respond.{0,20}immediately|urgent(?:ly)?|today only|last chance|limited seats?|"
    r"within\s+\d+\s*(?:minutes?|hours?)|or lose (?:the )?(?:offer|job|seat|opportunity)|"
    r"expires? today)\b",
    re.IGNORECASE,
)
SENSITIVE_REQUEST_PATTERN = re.compile(
    r"\b(?:(?:send|share|provide|submit|enter|upload|verify)\b.{0,30}"
    r"\b(otp|one[- ]time password|bank login|card details|cvv)\b|"
    r"(otp|one[- ]time password|bank login|card details|cvv)\b.{0,30}"
    r"\b(?:send|share|provide|submit|enter|upload|verify)\b)",
    re.IGNORECASE,
)
SENSITIVE_NEGATION_PATTERN = re.compile(
    r"\b(?:do not|don't|never|avoid|must not|should not)(?:\s+\w+){0,2}\s*$",
    re.IGNORECASE,
)
NO_FEE_PHRASES = (
    "never asks candidates to pay",
    "never asks candidates for money",
    "never charges candidates",
    "does not charge candidates",
    "does not ask candidates for money",
    "no recruitment fees",
    "no fees are charged",
)
OFFER_URL_PATTERN = re.compile(r"""https?://[^\s<>"']+""", re.IGNORECASE)
SHORTENER_DOMAINS = {
    "bit.ly",
    "cutt.ly",
    "goo.gl",
    "is.gd",
    "lnkd.in",
    "ow.ly",
    "rb.gy",
    "rebrand.ly",
    "t.co",
    "tinyurl.com",
}


def _text(evidence: Evidence) -> str:
    return f"{evidence.title} {evidence.snippet}".lower()


def _query_sources(evidence: list[Evidence], *query_types: str) -> list[Evidence]:
    return [item for item in evidence if any(query_type in item.query_types for query_type in query_types)]


def _contains_phrase(value: str | None, text: str) -> bool:
    if not value:
        return False
    return bool(re.search(
        rf"(?<!\w){re.escape(value.strip().casefold())}(?!\w)",
        text.casefold(),
    ))


def _mentions_company(item: Evidence, company: str | None) -> bool:
    if not company:
        return False
    text = _text(item)
    if _contains_phrase(company, text):
        return True
    return any(
        _contains_phrase(token, text)
        for token in company.split()
        if len(token) > 3
    )


def _mentions_domain(item: Evidence, domain: str | None) -> bool:
    if not domain:
        return False
    normalized = domain.lower().removeprefix("www.")
    return (
        item.domain.lower().removeprefix("www.") == normalized
        or item.domain.lower().removeprefix("www.").endswith(f".{normalized}")
        or _contains_phrase(normalized, _text(item))
    )


def _matches_amount(amount: str | None, item: Evidence) -> bool:
    if not amount:
        return False
    if _contains_phrase(amount, _text(item)):
        return True
    amount_digits = re.sub(r"\D", "", amount)
    if len(amount_digits) < 3:
        return False
    result_amounts = {
        re.sub(r"\D", "", value)
        for value in re.findall(r"\d[\d,]*", _text(item))
    }
    return amount_digits in result_amounts


def _suspicious_offer_link(
    offer_text: str,
    company_domain: str,
) -> tuple[str, str] | None:
    for match in OFFER_URL_PATTERN.finditer(offer_text):
        url = match.group(0).rstrip(".,;:!?)]}")
        host = (urlparse(url).hostname or "").lower().removeprefix("www.")
        if not host:
            continue
        if any(host == domain or host.endswith(f".{domain}") for domain in SHORTENER_DOMAINS):
            return url, host
        if any(label.startswith("xn--") for label in host.split(".")):
            return url, host
        if company_domain and company_domain in host and not (
            host == company_domain or host.endswith(f".{company_domain}")
        ):
            return url, host
    return None


def _unique_sources(evidence: list[Evidence], limit: int = 2) -> list[Evidence]:
    unique = {item.id: item for item in evidence}
    return list(unique.values())[:limit]


def _highlight(value: str | None, offer_text: str) -> str | None:
    if not value:
        return None
    match = re.search(re.escape(value), offer_text, flags=re.IGNORECASE)
    return match.group(0) if match else None


def _finding(
    claim_id: str,
    text: str,
    status: str,
    reason: str,
    evidence: list[Evidence] | None = None,
    highlight: str | None = None,
    basis: str = "external_search",
) -> dict:
    evidence = _unique_sources(evidence or [])
    return {
        "claim_id": claim_id,
        "text": text,
        "status": status,
        "reason": reason,
        "evidence_ids": [item.id for item in evidence],
        "highlight": highlight,
        "basis": basis,
    }


def build_findings(
    offer: ExtractedOffer,
    evidence: list[Evidence],
    offer_text: str = "",
) -> tuple[list[dict], list[str], str]:
    findings: list[dict] = []
    flags: list[str] = []
    official = [
        item for item in evidence
        if item.source_type == "official" and item.official_domain_verified
    ]
    company_domain_url = offer.company_domain or offer.website_url or ""
    company_domain_url = company_domain_url if "://" in company_domain_url else f"//{company_domain_url}"
    company_domain = (urlparse(company_domain_url).hostname or "").lower().removeprefix("www.")

    company_matches = [
        item for item in official
        if offer.company and (
            _mentions_company(item, offer.company)
            or (
                company_domain
                and (
                    item.domain == company_domain
                    or item.domain.endswith(f".{company_domain}")
                )
            )
        )
    ]
    company_context = company_matches or [
        item
        for item in _query_sources(evidence, "official", "registration_news")
        if _mentions_company(item, offer.company)
    ][:2]
    findings.append(_finding(
        "company",
        f"Company: {offer.company}" if offer.company else "Company not named",
        "SUPPORTED" if company_matches else "UNVERIFIED",
        "An official result names this company." if company_matches
        else "A related result mentions this company, but did not confirm an official presence."
        if company_context
        else "We could not confirm the company from official sources.",
        company_context[:2],
        _highlight(offer.company, offer_text),
    ))

    recruiter_matches = [
        item for item in official
        if _contains_phrase(offer.recruiter, _text(item))
    ]
    recruiter_context = recruiter_matches or [
        item for item in _query_sources(evidence, "recruiter")
        if _contains_phrase(offer.recruiter, _text(item))
        and (not offer.company or _mentions_company(item, offer.company))
    ]
    findings.append(_finding(
        "recruiter",
        f"Recruiter: {offer.recruiter}" if offer.recruiter else "Recruiter not named",
        "SUPPORTED" if recruiter_matches else "UNVERIFIED",
        "An official company result names this recruiter."
        if recruiter_matches
        else "Recruiter-specific results are linked, but cannot confirm this person's identity."
        if recruiter_context
        else "Search results cannot confirm this person's identity.",
        recruiter_context,
        highlight=_highlight(offer.recruiter, offer_text),
    ))

    domain_sources: list[Evidence] = []
    email_domain = (offer.email_domain or "").lower()
    email_context = [
        item for item in _query_sources(evidence, "email_domain")
        if (
            _mentions_domain(item, email_domain)
            or _mentions_domain(item, company_domain)
        )
        and (not offer.company or _mentions_company(item, offer.company))
    ]
    official_email_sources = [
        item for item in official
        if (email_domain and (
            item.domain == email_domain
            or item.domain.endswith(f".{email_domain}")
            or f"@{email_domain}" in _text(item)
        ))
    ]
    if email_domain and company_domain:
        if email_domain == company_domain or email_domain.endswith(f".{company_domain}"):
            domain_sources = official_email_sources
            domain_status = "SUPPORTED" if domain_sources else "UNVERIFIED"
            domain_reason = "The offer's email domain matches the supplied company domain." if domain_sources else "The matching domain could not be confirmed by an official result."
        else:
            domain_sources = [
                item for item in official
                if f"@{company_domain}" in _text(item)
            ]
            domain_status = "CONTRADICTED" if domain_sources else "UNVERIFIED"
            domain_reason = (
                "An official result lists a different recruiter email domain."
                if domain_sources else "We could not confirm this sender's company domain."
            )
    else:
        domain_status = "UNVERIFIED"
        domain_reason = "We could not confirm this sender's company domain."
    if email_domain in FREE_EMAIL_DOMAINS and offer.company:
        flags.append("free_email_recruiter")
    if domain_status == "UNVERIFIED" and email_context:
        domain_reason = "Sender-domain search results are linked, but do not confirm this address."

    findings.append(_finding(
        "email_or_domain",
        f"Sender domain: {email_domain or company_domain}" if email_domain or company_domain else "Sender domain not provided",
        domain_status,
        domain_reason if domain_sources else (
            "Official company pages are linked, but do not confirm this sender's address."
            if company_domain and official else domain_reason
        ),
        _unique_sources(domain_sources or email_context),
        _highlight(email_domain, offer_text) or _highlight(company_domain, offer_text),
    ))

    role_matches = [
        item for item in official
        if _contains_phrase(offer.role, _text(item))
    ]
    role_context = role_matches or [
        item for item in _query_sources(evidence, "role", "careers")
        if _contains_phrase(offer.role, _text(item))
        and (not offer.company or _mentions_company(item, offer.company))
    ]
    findings.append(_finding(
        "role",
        f"Role: {offer.role}" if offer.role else "Role not named",
        "SUPPORTED" if role_matches else "UNVERIFIED",
        "An official result lists this role." if role_matches
        else "Careers search results are linked, but did not confirm this role."
        if role_context
        else "We could not confirm this role on official results.",
        role_context,
        _highlight(offer.role, offer_text),
    ))

    pay_matches = [
        item for item in official
        if _matches_amount(offer.pay, item)
        and (not offer.company or _mentions_company(item, offer.company))
        and (not offer.role or _contains_phrase(offer.role, _text(item)))
    ]
    pay_context = pay_matches or [
        item for item in _query_sources(evidence, "pay")
        if _matches_amount(offer.pay, item)
        and (not offer.company or _mentions_company(item, offer.company))
        and (not offer.role or _contains_phrase(offer.role, _text(item)))
    ]
    findings.append(_finding(
        "pay",
        f"Pay: {offer.pay}" if offer.pay else "Pay not mentioned",
        "SUPPORTED" if pay_matches else "UNVERIFIED",
        "An official result includes these pay details." if pay_matches
        else "Related careers results are linked, but do not confirm this amount."
        if pay_context
        else "We could not confirm these pay details.",
        pay_context,
        _highlight(offer.pay, offer_text),
    ))

    fee_evidence = [
        item for item in official
        if any(phrase in _text(item) for phrase in NO_FEE_PHRASES)
    ]
    fee_context = []
    if offer.fee_asked is True:
        fee_context = fee_evidence or [
            item for item in _query_sources(evidence, "fraud_notice")
            if any(
                term in _text(item)
                for term in ("fee", "charge", "deposit", "candidate payment")
            )
            and (not offer.company or _mentions_company(item, offer.company))
        ][:2]
    if offer.fee_asked is True:
        flags.append("asks_fee")
        fee_status = "CONTRADICTED" if fee_evidence else "SUPPORTED"
        fee_reason = (
            "The company's own result says it does not charge candidates."
            if fee_evidence else "The pasted offer asks the candidate to pay a fee."
        )
    elif offer.fee_asked is False:
        fee_status = "SUPPORTED"
        fee_reason = "No candidate fee was found in the offer."
    else:
        fee_status = "UNVERIFIED"
        fee_reason = "We could not determine whether the offer asks for a fee."
    findings.append(_finding(
        "fee_asked",
        f"Fee requested: {offer.fee_amount or 'yes'}" if offer.fee_asked is True
        else "No fee request found" if offer.fee_asked is False
        else "Fee request not confirmed",
        fee_status,
        fee_reason,
        fee_context,
        _highlight(offer.fee_amount, offer_text),
        basis="offer_text",
    ))

    payment_channel = offer.payment_channel
    if payment_channel in {"UPI", "crypto", "gift_card", "cash"}:
        flags.append("personal_payment_channel")
    findings.append(_finding(
        "payment_channel",
        f"Payment channel: {payment_channel}" if payment_channel else "Payment channel not mentioned",
        "SUPPORTED" if payment_channel else "UNVERIFIED",
        "The offer names this payment channel." if payment_channel else "No payment channel was identified.",
        highlight=_highlight(payment_channel, offer_text),
        basis="offer_text",
    ))

    high_pressure = bool(
        HIGH_PRESSURE_PATTERN.search(offer_text)
        or (
            offer.urgency
            and HIGH_PRESSURE_PATTERN.search(offer.urgency)
        )
    )
    if high_pressure:
        flags.append("high_pressure_urgency")
    findings.append(_finding(
        "urgency",
        f"Urgency: {offer.urgency}" if offer.urgency else "No urgency wording found",
        "SUPPORTED" if offer.urgency or high_pressure else "UNVERIFIED",
        "The offer uses high-pressure urgency wording." if high_pressure
        else "The offer includes a deadline, but no high-pressure wording was found."
        if offer.urgency
        else "No clear time pressure was identified.",
        highlight=_highlight(offer.urgency, offer_text),
        basis="offer_text",
    ))

    sensitive_request = next(
        (
            match for match in SENSITIVE_REQUEST_PATTERN.finditer(offer_text)
            if not SENSITIVE_NEGATION_PATTERN.search(
                offer_text[max(0, match.start() - 40):match.start()]
            )
        ),
        None,
    )
    sensitive_term = next(
        (group for group in sensitive_request.groups() if group),
        None,
    ) if sensitive_request else None
    if sensitive_request:
        flags.append("sensitive_info_requested")
    findings.append(_finding(
        "sensitive_info",
        f"Sensitive information requested: {sensitive_term}"
        if sensitive_term else "No sensitive information request found",
        "SUPPORTED" if sensitive_request else "UNVERIFIED",
        "The offer asks for sensitive account or payment details."
        if sensitive_request else "No sensitive account or payment details were identified.",
        highlight=sensitive_term,
        basis="offer_text",
    ))

    suspicious_link = _suspicious_offer_link(offer_text, company_domain)
    if suspicious_link:
        link, host = suspicious_link
        flags.append("suspicious_link")
        findings.append(_finding(
            "suspicious_link",
            f"Link domain: {host}",
            "SUPPORTED",
            "The offer contains a shortened, deceptive, or encoded link.",
            highlight=link,
            basis="offer_text",
        ))

    if any(flag in flags for flag in (
        "asks_fee",
        "personal_payment_channel",
        "free_email_recruiter",
        "high_pressure_urgency",
        "sensitive_info_requested",
        "suspicious_link",
    )):
        verdict = "HIGH_RISK"
    elif (
        findings[0]["status"] == "SUPPORTED"
        and findings[3]["status"] == "SUPPORTED"
        and offer.fee_asked is False
        and not flags
    ):
        verdict = "NO_RED_FLAGS_FOUND"
    else:
        verdict = "UNVERIFIED"

    return findings, flags, verdict
