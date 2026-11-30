import re
import unicodedata
from typing import Any


TOKEN = re.compile(r"[a-z0-9+#]+", re.IGNORECASE)


def _tokens(value: str) -> set[str]:
    normalized = unicodedata.normalize("NFKC", value).casefold()
    return {token for token in TOKEN.findall(normalized) if len(token) > 1}


def _entry_texts(profile: dict[str, Any], section: str, *keys: str) -> list[str]:
    entries = profile.get(section, [])
    if not isinstance(entries, list):
        return []
    texts = []
    for entry in entries:
        if isinstance(entry, dict):
            text = " ".join(
                value.strip()
                for key in keys
                if isinstance((value := entry.get(key)), str) and value.strip()
            )
            if text:
                texts.append(text)
    return texts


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
    context_texts = [
        value.strip()
        for value in (profile.get("headline"), profile.get("bio"))
        if isinstance(value, str) and value.strip()
    ]
    context_texts.extend(_entry_texts(profile, "education", "degree", "field"))
    context_texts.extend(_entry_texts(profile, "experience", "title", "description"))
    context_texts.extend(_entry_texts(profile, "projects", "name", "description"))
    context_tokens = _tokens(" ".join(context_texts))
    profile_configured = bool(
        target_roles or skills or locations or work_mode or context_tokens
    )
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
    profile_context_match = (
        round(100 * len(context_tokens & text_tokens) / len(context_tokens))
        if context_tokens else None
    )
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
    core_score = (
        100 * sum(weight * fit for weight, fit in components) / possible_weight
        if possible_weight else None
    )
    if profile_context_match is not None and core_score is not None:
        score = round(core_score * 0.85 + profile_context_match * 0.15)
    elif core_score is not None:
        score = round(core_score)
    else:
        score = profile_context_match or 0
    verdict = "STRONG_MATCH" if score >= 75 else "POTENTIAL_MATCH" if score >= 45 else "LOW_MATCH"
    if matched_roles and skill_matches:
        summary = f"Role match for {', '.join(matched_roles)}; {len(skill_matches)} listed skill(s) appear in the offer."
    elif matched_roles:
        summary = f"The offer aligns with target role: {', '.join(matched_roles)}."
    elif skill_matches:
        summary = f"The offer mentions {len(skill_matches)} listed skill(s), but target-role fit is unclear."
    elif context_tokens:
        summary = (
            "The offer overlaps with your profile background."
            if profile_context_match is not None and profile_context_match >= 25
            else "The offer has limited overlap with the background details in your profile."
        )
    else:
        summary = "The offer has limited overlap with the roles and skills in your profile."
    if profile_context_match is not None:
        summary += f" Profile background overlap: {profile_context_match}%."
        if profile_context_match < 20:
            gaps.append("Profile background has limited overlap with details in the offer")

    return {
        "relevance_score": score,
        "relevance_verdict": verdict,
        "matched_roles": matched_roles,
        "skill_matches": skill_matches,
        "profile_context_match": profile_context_match,
        "gaps_or_flags": gaps,
        "relevance_summary": summary,
    }
