"""The candidate profile: the only source agents may use for facts about the user."""

from __future__ import annotations

import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import CandidateProfile

FIELD_LABELS = {
    "full_name": "Name",
    "headline": "Headline",
    "summary": "Summary",
    "skills": "Skills",
    "experience": "Experience",
    "education": "Education",
    "publications": "Publications",
    "research_interests": "Research interests",
    "job_preferences": "Job preferences",
    "resume_text": "Resume",
}


async def get_profile(session: AsyncSession, user_id: uuid.UUID) -> CandidateProfile | None:
    return (
        await session.execute(select(CandidateProfile).where(CandidateProfile.user_id == user_id))
    ).scalar_one_or_none()


def is_filled(profile: CandidateProfile | None, field: str) -> bool:
    if profile is None:
        return False
    value = getattr(profile, field, None)
    if isinstance(value, dict):
        return any(bool(v) for v in value.values())
    return bool(value)


def render_profile(profile: CandidateProfile | None) -> str:
    if profile is None or not any(is_filled(profile, f) for f in FIELD_LABELS):
        return "The user has not filled in a profile yet."
    parts: list[str] = []
    for field, label in FIELD_LABELS.items():
        if not is_filled(profile, field):
            continue
        value = getattr(profile, field)
        if isinstance(value, list):
            text = ", ".join(str(v) for v in value)
        elif isinstance(value, dict):
            text = "; ".join(
                f"{k.replace('_', ' ')}: {', '.join(map(str, v)) if isinstance(v, list) else v}"
                for k, v in value.items()
                if v not in (None, "", [], False)
            )
        else:
            text = str(value).strip()
        parts.append(f"## {label}\n{text}")
    return "\n\n".join(parts)
