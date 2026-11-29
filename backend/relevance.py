import re
import unicodedata
from typing import Any


TOKEN = re.compile(r"[a-z0-9+#]+", re.IGNORECASE)


def _tokens(value: str) -> set[str]:
    normalized = unicodedata.normalize("NFKC", value).casefold()
    return {token for token in TOKEN.findall(normalized) if len(token) > 1}


def score_relevance(
    profile: dict[str, Any] | None,
    role: str | None,
    offer_text: str,
) -> dict[str, Any]:
    profile = profile or {}
    target_roles = [
        item.strip()
        for item in profile.get("target_roles", [])
        if isinstance(item, str) and item.strip()
    ]
    skills = [
        item.strip()
        for item in profile.get("key_skills", [])
        if isinstance(item, str) and item.strip()
    ]
    locations = [
        item.strip()
        for item in profile.get("preferred_locations", [])
        if isinstance(item, str) and item.strip()
    ]
    work_mode = str(profile.get("work_mode") or "").strip()
    profile_configured = bool(target_roles or skills or locations or work_mode)
    if not profile_configured:
        return {
            "relevance_score": None,
            "relevance_verdict": "PROFILE_NOT_SET",
            "matched_roles": [],
            "skill_matches": [],
            "gaps_or_flags": [],
            "relevance_summary": "Add target roles or skills to see how this offer fits your profile.",
        }

    text_tokens = _tokens(offer_text)
    role_tokens = _tokens(role or "")
    components: list[tuple[int, float]] = []
    matched_roles: list[str] = []
    gaps: list[str] = []

    if target_roles and role:
        best_role_coverage = 0.0
        for target in target_roles:
            target_tokens = _tokens(target)
            coverage = (
                len(role_tokens & target_tokens) / len(target_tokens)
                if target_tokens else 0.0
            )
            best_role_coverage = max(best_role_coverage, coverage)
            if coverage >= 0.6:
                matched_roles.append(target)
            else:
                gaps.append(f"Target role not closely matched: {target}")
        components.append((55, best_role_coverage))
    elif target_roles:
        gaps.extend(f"Could not assess target role: {target}" for target in target_roles)

    skill_matches = [
        skill
        for skill in skills
        if _tokens(skill) and _tokens(skill).issubset(text_tokens)
    ]
    if skills:
        components.append((35, len(skill_matches) / len(skills)))
        gaps.extend(f"Skill not mentioned: {skill}" for skill in skills if skill not in skill_matches)

    preferences = locations + ([work_mode] if work_mode else [])
    if preferences:
        preference_matches = [
            item
            for item in locations
            if item.casefold() in offer_text.casefold()
        ]
        if work_mode and work_mode.casefold() in offer_text.casefold():
            preference_matches.append(work_mode)
        components.append((10, len(preference_matches) / len(preferences)))
        if not preference_matches:
            gaps.append("Preferred location or work mode was not confirmed in the offer")

    possible_weight = sum(weight for weight, _ in components)
    score = round(
        100 * sum(weight * fit for weight, fit in components) / possible_weight
    ) if possible_weight else 0
    verdict = "STRONG_MATCH" if score >= 75 else "POTENTIAL_MATCH" if score >= 45 else "LOW_MATCH"
    if matched_roles and skill_matches:
        summary = f"Role match for {', '.join(matched_roles)}; {len(skill_matches)} listed skill(s) appear in the offer."
    elif matched_roles:
        summary = f"The offer aligns with target role: {', '.join(matched_roles)}."
    elif skill_matches:
        summary = f"The offer mentions {len(skill_matches)} listed skill(s), but target-role fit is unclear."
    else:
        summary = "The offer has limited overlap with the roles and skills in your profile."

    return {
        "relevance_score": score,
        "relevance_verdict": verdict,
        "matched_roles": matched_roles,
        "skill_matches": skill_matches,
        "gaps_or_flags": gaps,
        "relevance_summary": summary,
    }
