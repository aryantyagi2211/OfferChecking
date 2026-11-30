import re
import unicodedata
from typing import Any


TOKEN = re.compile(r"[a-z0-9+#]+", re.IGNORECASE)
STOPWORDS = {
    "a", "an", "and", "at", "be", "for", "from", "in", "into", "is", "of",
    "on", "or", "the", "to", "with", "work", "role", "job", "experience",
    "project", "intern", "internship",
}
LOCATION_ALIASES = {
    "bengaluru": {"bengaluru", "bangalore"},
    "bangalore": {"bengaluru", "bangalore"},
    "mumbai": {"mumbai", "bombay"},
    "bombay": {"mumbai", "bombay"},
}
WORK_MODE_ALIASES = {
    "remote": (r"\bremote\b", r"\bwfh\b", r"\bwork from home\b"),
    "hybrid": (r"\bhybrid\b",),
    "onsite": (r"\bon[ -]?site\b", r"\bin[ -]?office\b", r"\boffice based\b"),
    "on-site": (r"\bon[ -]?site\b", r"\bin[ -]?office\b", r"\boffice based\b"),
    "in-office": (r"\bon[ -]?site\b", r"\bin[ -]?office\b", r"\boffice based\b"),
}


def _tokens(value: str) -> set[str]:
    normalized = unicodedata.normalize("NFKC", value).casefold()
    return {
        token for token in TOKEN.findall(normalized)
        if len(token) > 1 and token not in STOPWORDS
    }


def _entry_texts(profile: dict[str, Any], section: str, *keys: str) -> list[tuple[str, str]]:
    entries = profile.get(section, [])
    if not isinstance(entries, list):
        return []
    texts = []
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        values = [
            value.strip()
            for key in keys
            if isinstance((value := entry.get(key)), str) and value.strip()
        ]
        if values:
            texts.append((values[0], " ".join(values)))
    return texts


def _coverage(profile_text: str, offer_text: str) -> float:
    profile_tokens = _tokens(profile_text)
    if not profile_tokens:
        return 0.0
    return len(profile_tokens & _tokens(offer_text)) / len(profile_tokens)


def _location_matches(location: str, offer_text: str) -> bool:
    normalized_offer = unicodedata.normalize("NFKC", offer_text).casefold()
    location_key = location.strip().casefold()
    candidates = LOCATION_ALIASES.get(location_key, {location_key})
    return any(
        re.search(rf"(?<!\w){re.escape(candidate)}(?!\w)", normalized_offer)
        for candidate in candidates if candidate
    )


def _work_mode_matches(work_mode: str, offer_text: str) -> bool:
    normalized_mode = work_mode.strip().casefold()
    patterns = WORK_MODE_ALIASES.get(normalized_mode)
    if patterns:
        return any(re.search(pattern, offer_text, re.IGNORECASE) for pattern in patterns)
    return bool(normalized_mode and normalized_mode in offer_text.casefold())


def _strings(value: Any) -> list[str]:
    if not isinstance(value, list):
        return []
    return [item.strip() for item in value if isinstance(item, str) and item.strip()]


def score_relevance(
    profile: dict[str, Any] | None,
    role: str | None,
    offer_text: str,
) -> dict[str, Any]:
    profile = profile or {}
    target_roles = _strings(profile.get("target_roles"))
    skills = _strings(profile.get("key_skills"))
    locations = _strings(profile.get("preferred_locations"))
    work_mode = profile.get("work_mode")
    work_mode = work_mode.strip() if isinstance(work_mode, str) else ""
    education = _entry_texts(profile, "education", "field", "degree", "institution")
    experience = _entry_texts(profile, "experience", "title", "description", "company")
    projects = _entry_texts(profile, "projects", "name", "description")
    headline = profile.get("headline") if isinstance(profile.get("headline"), str) else ""
    bio = profile.get("bio") if isinstance(profile.get("bio"), str) else ""
    profile_context = " ".join(
        [headline, bio]
        + [text for _, text in education + experience + projects]
    ).strip()
    profile_context_tokens = _tokens(profile_context)
    profile_context_match = (
        round(100 * len(profile_context_tokens & _tokens(offer_text)) / len(profile_context_tokens))
        if profile_context_tokens else None
    )

    criteria_present = bool(
        target_roles or skills or locations or work_mode or education or experience
        or projects or headline.strip() or bio.strip()
    )
    if not criteria_present:
        return {
            "relevance_score": None,
            "relevance_verdict": "PROFILE_NOT_SET",
            "matched_roles": [],
            "skill_matches": [],
            "profile_context_match": None,
            "match_bullets": [],
            "mismatch_bullets": [],
            "gaps_or_flags": [],
            "relevance_summary": "Add profile details to see how this offer fits your goals.",
        }

    components: list[tuple[int, float]] = []
    match_bullets: list[str] = []
    mismatch_bullets: list[str] = []
    matched_roles: list[str] = []
    role_text = role or offer_text

    if target_roles:
        role_coverages = [_coverage(target, role_text) for target in target_roles]
        components.append((25, max(role_coverages, default=0.0)))
        for target, coverage in zip(target_roles, role_coverages):
            if coverage >= 0.6:
                matched_roles.append(target)
                match_bullets.append(f"Target role match: {target}")
            else:
                mismatch_bullets.append(f"Target role not confirmed: {target}")

    skill_matches = [
        skill for skill in skills
        if _tokens(skill) and _tokens(skill).issubset(_tokens(offer_text))
    ]
    if skills:
        components.append((25, len(skill_matches) / len(skills)))
        match_bullets.extend(f"Skill mentioned: {skill}" for skill in skill_matches)
        mismatch_bullets.extend(
            f"Skill not mentioned: {skill}" for skill in skills if skill not in skill_matches
        )

    for section, entries, weight in (
        ("Education", education, 15),
        ("Experience", experience, 15),
        ("Project", projects, 10),
    ):
        if not entries:
            continue
        coverages = [_coverage(text, offer_text) for _, text in entries]
        components.append((weight, sum(coverages) / len(coverages)))
        for (label, _), coverage in zip(entries, coverages):
            short_label = label[:80]
            if coverage >= 0.25:
                match_bullets.append(f"{section} overlap: {short_label}")
            else:
                mismatch_bullets.append(f"{section} not confirmed: {short_label}")

    preferences = []
    if locations:
        location_matches = [location for location in locations if _location_matches(location, offer_text)]
        preferences.extend((location in location_matches) for location in locations)
        match_bullets.extend(f"Preferred location: {location}" for location in location_matches)
        mismatch_bullets.extend(
            f"Preferred location not confirmed: {location}"
            for location in locations if location not in location_matches
        )
    if work_mode:
        mode_match = _work_mode_matches(work_mode, offer_text)
        preferences.append(mode_match)
        if mode_match:
            match_bullets.append(f"Work mode: {work_mode}")
        else:
            mismatch_bullets.append(f"Preferred work mode not confirmed: {work_mode}")
    if preferences:
        components.append((10, sum(preferences) / len(preferences)))

    context_text = " ".join(item for item in (headline, bio) if item.strip())
    context_tokens = _tokens(context_text)
    if context_tokens:
        context_score = len(context_tokens & _tokens(offer_text)) / len(context_tokens)
        components.append((10, context_score))
        if context_score >= 0.25:
            match_bullets.append("Headline or bio overlaps with the offer")
        else:
            mismatch_bullets.append("Headline or bio fit is not clear from the offer")

    possible_weight = sum(weight for weight, _ in components)
    score = round(
        100 * sum(weight * fit for weight, fit in components) / possible_weight
    ) if possible_weight else 0
    verdict = "STRONG_MATCH" if score >= 75 else "POTENTIAL_MATCH" if score >= 45 else "LOW_MATCH"

    if matched_roles and skill_matches:
        summary = (
            f"Role match for {', '.join(matched_roles)}; "
            f"{len(skill_matches)} listed skill(s) appear in the offer."
        )
    elif matched_roles:
        summary = f"The offer aligns with target role: {', '.join(matched_roles)}."
    elif skill_matches:
        summary = f"The offer mentions {len(skill_matches)} listed skill(s), but target-role fit is unclear."
    elif profile_context_match is not None and profile_context_match >= 25:
        summary = "The offer overlaps with your profile background."
    elif profile_context_match is not None:
        summary = "The offer has limited overlap with the background details in your profile."
    else:
        summary = "The offer has limited overlap with your profile criteria."

    if profile_context_match is not None:
        summary += f" Profile background overlap: {profile_context_match}%."
    return {
        "relevance_score": score,
        "relevance_verdict": verdict,
        "matched_roles": matched_roles,
        "skill_matches": skill_matches,
        "profile_context_match": profile_context_match,
        "match_bullets": match_bullets[:8],
        "mismatch_bullets": mismatch_bullets[:8],
        "gaps_or_flags": mismatch_bullets[:8],
        "relevance_summary": summary,
    }
