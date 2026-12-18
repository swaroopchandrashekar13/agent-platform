"""Turn an approved script into scenes and YouTube metadata.

The scriptwriter is asked to end its answer with a fenced JSON block:

    {"title": "...", "description": "...", "tags": ["..."],
     "scenes": [{"heading": "...", "narration": "...", "on_screen": "..."}]}

When there is no usable JSON (for example the offline demo model wrote the script), the text
is split into scenes at its headings or paragraphs instead, so the pipeline still produces a
draft video, clearly marked as demo content.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from app.tools.extract import extract_json_blocks

WORDS_PER_SECOND = 2.5  # about 150 words a minute
MAX_SCENES = 40
MAX_NARRATION_CHARS = 1_500
FENCE = re.compile(r"```.*?```", re.S)
HEADING = re.compile(r"^#{1,6}\s+(.+)$", re.M)
MARKUP = re.compile(r"[*_`>#]+")


@dataclass
class Scene:
    heading: str
    narration: str
    on_screen: str = ""

    @property
    def estimated_seconds(self) -> float:
        return max(3.0, round(len(self.narration.split()) / WORDS_PER_SECOND, 1))

    def as_dict(self) -> dict:
        return {
            "heading": self.heading,
            "narration": self.narration,
            "on_screen": self.on_screen,
            "seconds": self.estimated_seconds,
        }


@dataclass
class ParsedScript:
    title: str
    description: str
    tags: list[str]
    scenes: list[Scene] = field(default_factory=list)
    from_json: bool = False


def clean(text: str) -> str:
    text = MARKUP.sub("", text)
    return re.sub(r"\s+", " ", text).strip()


def _str(value: object, limit: int) -> str:
    return clean(value)[:limit] if isinstance(value, str) else ""


def _from_json(obj: dict) -> ParsedScript | None:
    raw_scenes = obj.get("scenes")
    if not isinstance(raw_scenes, list):
        return None
    scenes = []
    for item in raw_scenes[:MAX_SCENES]:
        if not isinstance(item, dict):
            continue
        narration = _str(item.get("narration"), MAX_NARRATION_CHARS)
        if not narration:
            continue
        scenes.append(
            Scene(
                heading=_str(item.get("heading"), 80),
                narration=narration,
                on_screen=_str(item.get("on_screen"), 200),
            )
        )
    if not scenes:
        return None
    tags = [clean(t)[:30] for t in obj.get("tags") or [] if isinstance(t, str) and clean(t)]
    return ParsedScript(
        title=_str(obj.get("title"), 100),
        description=(obj.get("description") or "")[:4_500]
        if isinstance(obj.get("description"), str)
        else "",
        tags=tags[:15],
        scenes=scenes,
        from_json=True,
    )


def _from_text(text: str) -> list[Scene]:
    body = FENCE.sub("", text)
    parts: list[tuple[str, str]] = []
    headings = list(HEADING.finditer(body))
    if headings:
        for i, match in enumerate(headings):
            end = headings[i + 1].start() if i + 1 < len(headings) else len(body)
            parts.append((match.group(1), body[match.end() : end]))
    else:
        for para in re.split(r"\n\s*\n", body):
            parts.append(("", para))
    scenes = []
    for heading, chunk in parts:
        narration = clean(chunk)
        if not narration:
            continue
        # Long sections become several scenes so a slide never sits for minutes.
        words = narration.split()
        for start in range(0, len(words), 120):
            piece = " ".join(words[start : start + 120])
            scenes.append(Scene(heading=clean(heading)[:80], narration=piece[:MAX_NARRATION_CHARS]))
            if len(scenes) >= MAX_SCENES:
                return scenes
    return scenes


def parse_script(text: str, *, fallback_title: str) -> ParsedScript:
    for block in reversed(extract_json_blocks(text)):
        if isinstance(block, dict):
            parsed = _from_json(block)
            if parsed is not None:
                parsed.title = parsed.title or fallback_title[:100]
                return parsed
    scenes = _from_text(text)
    return ParsedScript(title=fallback_title[:100], description="", tags=[], scenes=scenes)


def script_text(scenes: list[Scene]) -> str:
    out = []
    for i, scene in enumerate(scenes, 1):
        out.append(f"Scene {i}" + (f": {scene.heading}" if scene.heading else ""))
        out.append(scene.narration)
        out.append("")
    return "\n".join(out).strip()
