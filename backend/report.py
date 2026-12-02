import json
import logging
import os

import httpx

if __package__:
    from .evidence import Evidence
    from .llm import PROMPTS, gemini_json
    from .models import ExtractedOffer
else:
    from evidence import Evidence
    from llm import PROMPTS, gemini_json
    from models import ExtractedOffer


BANNED_WORDS = ("safe", "100%", "guaranteed", "definitely a scam")
logger = logging.getLogger(__name__)


def _short(value: object, max_words: int = 3) -> str:
    if not isinstance(value, str):
        return ""
    value = value.strip()
    if any(term in value.casefold() for term in BANNED_WORDS):
        return ""
    words = value.split()
    return " ".join(words[:max_words])


def red_flag_details(
    flags: list[str],
    offer: ExtractedOffer,
    findings: list[dict] | None = None,
) -> list[str]:
    details = []
    fee_amount = _short(offer.fee_amount, 3)
    email_domain = _short(offer.email_domain, 2)
    labels = {
        "asks_fee": f"Fee requested{': ' + fee_amount if fee_amount else ''}",
        "personal_payment_channel": (
            f"Personal payment requested via {offer.payment_channel}"
            if offer.payment_channel else "Personal payment channel requested"
        ),
        "free_email_recruiter": (
            f"Recruiter uses a personal email domain ({email_domain})"
            if email_domain else "Recruiter uses a personal email domain"
        ),
        "high_pressure_urgency": "High-pressure deadline wording found in the offer",
        "sensitive_info_requested": "Offer requests sensitive account or payment details",
        "suspicious_link": "A shortened or deceptive link appears in the offer",
    }
    if "suspicious_link" in flags:
        link_finding = next(
            (
                finding for finding in findings or []
                if finding.get("claim_id") == "suspicious_link"
            ),
            {},
        )
        link_host = str(link_finding.get("text", "")).removeprefix("Link domain: ")
        if link_host and link_host != link_finding.get("text"):
            labels["suspicious_link"] = f"Suspicious offer link: {link_host[:120]}"
    for flag in flags:
        if flag in labels and labels[flag] not in details:
            details.append(labels[flag])
    return details


def _profile_action(
    offer: ExtractedOffer,
    profile: dict | None,
    relevance: dict | None,
) -> str | None:
    profile = profile or {}
    relevance = relevance or {}
    role = _short(offer.role, 3) or "this role"

    locations = profile.get("preferred_locations") or []
    if locations:
        location = _short(locations[0])
        if location:
            return f"Confirm {role} is available in {location}."

    work_mode = _short(profile.get("work_mode"))
    if work_mode:
        return f"Confirm {role} offers your preferred {work_mode} work mode."

    skills = profile.get("key_skills") or []
    if skills:
        matches = {str(item).casefold() for item in relevance.get("skill_matches", [])}
        skill = next((str(item) for item in skills if str(item).casefold() not in matches), str(skills[0]))
        skill = _short(skill, 1)
        if skill:
            return f"Ask whether {skill} is required for {role}."

    education = profile.get("education") or []
    for entry in education:
        if isinstance(entry, dict):
            field = _short(entry.get("field") or entry.get("degree"))
            if field:
                return f"Confirm the {field} requirement for {role}."

    experience = profile.get("experience") or []
    for entry in experience:
        if isinstance(entry, dict):
            title = _short(entry.get("title"))
            if title:
                return f"Relate your {title} experience to {role}."

    projects = profile.get("projects") or []
    for entry in projects:
        if isinstance(entry, dict):
            name = _short(entry.get("name"))
            if name:
                return f"Ask how your {name} project fits {role}."

    target_roles = profile.get("target_roles") or []
    if target_roles:
        target = _short(target_roles[0])
        if target:
            return f"Compare {role} duties with your {target} target."
    return None


def dynamic_actions(
    offer: ExtractedOffer,
    findings: list[dict],
    flags: list[str],
    verdict: str,
    profile: dict | None = None,
    relevance: dict | None = None,
) -> list[str]:
    company = _short(offer.company) or "the company"
    findings_by_id = {item["claim_id"]: item for item in findings}
    risk_actions = []
    if offer.fee_asked:
        fee = _short(offer.fee_amount, 3)
        risk_actions.append(
            f"Do not pay {fee}; verify it on {company}'s official site."
            if fee else f"Do not pay before verifying the fee with {company}."
        )
    if "sensitive_info_requested" in flags:
        risk_actions.append(f"Do not share OTPs or bank details with {company}.")
    if "personal_payment_channel" in flags:
        channel = _short(offer.payment_channel, 1) or "the requested channel"
        risk_actions.append(f"Do not send {channel}; verify it with {company} first.")
    if "suspicious_link" in flags:
        risk_actions.append(
            f"Avoid the suspicious link; open {company}'s official careers page instead."
        )
    if "free_email_recruiter" in flags:
        risk_actions.append(f"Request a reply from {company}'s official email domain.")
    if "high_pressure_urgency" in flags:
        risk_actions.append(f"Pause; verify the deadline with {company} before replying.")

    verification_actions = []
    if findings_by_id.get("company", {}).get("status") != "SUPPORTED":
        verification_actions.append(
            f"Confirm {company} through its official website before responding."
        )
    if findings_by_id.get("role", {}).get("status") != "SUPPORTED" and offer.role:
        role = _short(offer.role, 3)
        verification_actions.append(f"Ask {company} for the job ID for {role}.")
    if findings_by_id.get("recruiter", {}).get("status") != "SUPPORTED" and offer.recruiter:
        recruiter = _short(offer.recruiter, 2)
        verification_actions.append(
            f"Verify {recruiter} using contact details on {company}'s official site."
        )
    if findings_by_id.get("pay", {}).get("status") != "SUPPORTED" and offer.pay:
        verification_actions.append(f"Request written pay details from {company}.")

    profile_action = _profile_action(offer, profile, relevance)
    if profile_action:
        profile_actions = [profile_action]
    elif verdict == "HIGH_RISK":
        role = _short(offer.role, 2) or "offer"
        profile_actions = [f"Keep this {role} message for reference."]
    elif verdict == "NO_RED_FLAGS_FOUND":
        profile_actions = [f"Confirm the recruiter at {company} before sharing documents."]
    else:
        profile_actions = [f"Wait for {company}'s official email before accepting."]

    selected = []

    def add_action(candidate: str) -> None:
        if candidate not in selected and len(selected) < 3:
            selected.append(candidate)

    for candidate in risk_actions[:2]:
        add_action(candidate)
    for candidate in verification_actions:
        if len(selected) >= 2:
            break
        add_action(candidate)
    add_action(profile_actions[0])
    for candidate in verification_actions:
        add_action(candidate)

    role = _short(offer.role, 2)
    fallbacks = [
        f"Compare {role} details with {company}'s careers page."
        if role else "Keep the original message while checking the sender.",
        f"Keep a copy of this {role or 'offer'} message.",
        f"Ask {company} to confirm the offer in writing.",
    ]
    for candidate in fallbacks:
        if len(selected) == 3:
            break
        if candidate not in selected:
            selected.append(candidate)
    actions = selected[:3]
    if len(actions) != 3 or any(
        len(action.split()) > 12
        or any(term in action.casefold() for term in BANNED_WORDS)
        for action in actions
    ):
        raise ValueError("Dynamic advice failed wording or length checks")
    return actions


def standard_questions(offer: ExtractedOffer) -> list[str]:
    questions = [
        "Can you email me from an official company address?",
        "What is the job ID on the careers page?",
    ]
    if offer.fee_asked:
        questions.append("Why is a fee needed?")
    return questions[:3]


VERIFY_LABELS = {
    "company": ("Company presence", "Company ki pehchaan"),
    "recruiter": ("Recruiter identity", "Recruiter ki pehchaan"),
    "email_or_domain": ("Sender's company email", "Sender ka company email"),
    "role": ("Role listing", "Role ki listing"),
    "pay": ("Pay details", "Pay ki details"),
}


def _unverified_external_items(
    findings: list[dict],
    language: str,
    flags: list[str] | None = None,
) -> list[str]:
    language_index = 1 if language == "hinglish" else 0
    flags = flags or []
    missing = []
    for finding in findings:
        if (
            finding.get("status") != "UNVERIFIED"
            or finding.get("basis", "external_search") != "external_search"
        ):
            continue
        if (
            finding.get("claim_id") == "email_or_domain"
            and "free_email_recruiter" in flags
        ):
            continue
        labels = VERIFY_LABELS.get(finding.get("claim_id"))
        if labels and labels[language_index] not in missing:
            missing.append(labels[language_index])
    return missing[:3]


def validate_output(
    output: dict,
    evidence: list[Evidence],
    findings: list[dict],
    verdict: str,
    language: str = "simple_english",
    flags: list[str] | None = None,
) -> dict:
    text = json.dumps(output).lower()
    if any(word in text for word in BANNED_WORDS):
        raise ValueError("Banned wording found")
    if len(output.get("headline", "").split()) > 8:
        raise ValueError("Report headline exceeds the word limit")
    if len(output.get("summary", "").split()) > 20:
        raise ValueError("Report summary exceeds the word limit")

    valid_ids = {item.id for item in evidence}
    for claim in output.get("claims", []):
        claim["evidence_ids"] = [
            evidence_id
            for evidence_id in claim.get("evidence_ids", [])
            if evidence_id in valid_ids
        ]
        if not claim["evidence_ids"]:
            claim["status"] = "UNVERIFIED"

    generated_claims = {claim.get("claim_id"): claim for claim in output.get("claims", [])}
    output["claims"] = []
    for finding in findings:
        claim = generated_claims.get(finding["claim_id"], {})
        finding_evidence_ids = list(dict.fromkeys(
            evidence_id
            for evidence_id in finding["evidence_ids"]
            if evidence_id in valid_ids
        ))
        finding_evidence_id_set = set(finding_evidence_ids)
        generated_evidence_ids = [
            evidence_id for evidence_id in dict.fromkeys(claim.get("evidence_ids", []))
            if evidence_id in finding_evidence_id_set
        ]
        evidence_ids = generated_evidence_ids or finding_evidence_ids
        output["claims"].append({
            "claim_id": finding["claim_id"],
            "status": finding["status"] if evidence_ids or not finding_evidence_ids else "UNVERIFIED",
            "text": finding["text"],
            "reason": claim.get("reason") or finding["reason"],
            "evidence_ids": evidence_ids,
            "highlight": finding.get("highlight"),
            "basis": finding.get("basis", "external_search"),
        })
    if any(len(claim["text"].split()) > 10 or len(claim["reason"].split()) > 14 for claim in output["claims"]):
        raise ValueError("Report claim exceeds a word limit")
    output["cant_verify"] = _unverified_external_items(findings, language, flags)
    for field, limit in (("cant_verify", 12), ("do_this", 12), ("ask_them", 15)):
        if any(len(item.split()) > limit for item in output.get(field, [])):
            raise ValueError(f"Report {field} item exceeds the word limit")

    output["verdict_level"] = verdict
    return output


async def compose_report(
    offer: ExtractedOffer,
    evidence: list[Evidence],
    findings: list[dict],
    flags: list[str],
    verdict: str,
    language: str,
    offer_text: str,
) -> dict:
    prompt = (PROMPTS / "report_system.txt").read_text(encoding="utf-8")
    model = os.getenv("ANALYZE_MODEL")
    if not model:
        raise RuntimeError("ANALYZE_MODEL is not configured")

    actions = dynamic_actions(offer, findings, flags, verdict)
    questions = standard_questions(offer)
    used_rule_based_report = False
    payload = {
        "verdict_level": verdict,
        "language": language,
        "claims": findings,
        "evidence": [item.model_dump() for item in evidence],
        "flags": flags,
        "standard_actions": actions,
        "standard_questions": questions,
        "offer_text": offer_text,
    }

    try:
        output = await gemini_json(prompt, payload, model)
        output = validate_output(output, evidence, findings, verdict, language, flags)
    except (httpx.HTTPError, RuntimeError, ValueError):
        logger.exception("Report generation failed; returning rule-based report")
        used_rule_based_report = True
        output = {
            "headline": "We could not confirm this offer.",
            "summary": "The available evidence was limited. Review the checks below.",
            "claims": [
                {
                    "claim_id": finding["claim_id"],
                    "status": finding["status"],
                    "text": finding["text"],
                    "reason": finding["reason"],
                    "evidence_ids": finding["evidence_ids"],
                    "highlight": finding.get("highlight"),
                }
                for finding in findings
            ],
            "cant_verify": [],
            "do_this": actions,
            "ask_them": questions,
        }
        output = validate_output(output, evidence, findings, verdict, language, flags)

    output["language"] = language
    output["do_this"] = actions
    output["ask_them"] = questions
    cited_ids = {
        evidence_id
        for claim in output.get("claims", [])
        for evidence_id in claim.get("evidence_ids", [])
    }
    output["sources"] = [
        item.model_dump() for item in evidence if item.id in cited_ids
    ]
    output["used_rule_based_report"] = used_rule_based_report
    return output
