"""Helpers for passing structured data between steps.

Search tools end their output with a fenced JSON block of the records they found, each with a
short id such as J1, A3 or W2. Agents refer to records only by those ids, and the save tools
look the ids up again in the search output. That way an agent can't invent a job posting, a
URL or a researcher: anything it names that isn't in the search results is ignored.
"""

from __future__ import annotations

import json
import re
from typing import Any

FENCE = re.compile(r"```json\s*\n(.*?)\n\s*```", re.DOTALL | re.IGNORECASE)
DEMO_MARKER = "[DEMO OUTPUT"
MAX_JSON_CHARS = 400_000


def json_block(records: list[dict[str, Any]]) -> str:
    return "```json\n" + json.dumps(records, ensure_ascii=False, indent=1) + "\n```"


def extract_json_blocks(text: str) -> list[Any]:
    """Every fenced ```json block in the text that parses, in order."""
    found: list[Any] = []
    for match in FENCE.finditer(text or ""):
        body = match.group(1)
        if len(body) > MAX_JSON_CHARS:
            continue
        try:
            found.append(json.loads(body))
        except json.JSONDecodeError:
            continue
    return found


def extract_records(text: str) -> list[dict[str, Any]]:
    """The last fenced JSON list of objects in the text (agents may show drafts earlier)."""
    for value in reversed(extract_json_blocks(text)):
        if isinstance(value, dict):
            for key in ("items", "picks", "shortlist", "results", "drafts"):
                if isinstance(value.get(key), list):
                    value = value[key]
                    break
        if isinstance(value, list) and all(isinstance(v, dict) for v in value):
            return value
    return []


def index_by_id(records: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    return {str(r["id"]).strip().upper(): r for r in records if r.get("id")}


def clean_id(value: Any) -> str:
    return str(value or "").strip().strip("[]").upper()


def as_score(value: Any) -> int | None:
    try:
        score = int(round(float(value)))
    except (TypeError, ValueError):
        return None
    return max(0, min(100, score))


def is_demo(*texts: str) -> bool:
    return any(DEMO_MARKER in (t or "") for t in texts)


STOPWORDS = frozenset(
    """a an and are as at be by for from i in into is it me my of on or our please that the
    their them these this to want we with you your find search look looking roles role jobs job
    position positions opening openings work working about who which what professor professors
    phd research researchers researcher papers paper recent latest top best good help need""".split()
)


def keywords(text: str, limit: int = 6) -> list[str]:
    """Distinct search terms from a free-text objective, in order."""
    words = re.findall(r"[A-Za-z0-9][A-Za-z0-9+#.\-]*", text.lower())
    out: list[str] = []
    for w in words:
        w = w.strip(".-")
        if len(w) < 2 or w in STOPWORDS or w in out:
            continue
        out.append(w)
        if len(out) >= limit:
            break
    return out
