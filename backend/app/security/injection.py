"""Prompt-injection screening for untrusted input.

This is a heuristic tripwire, not a guarantee. The real protections are structural: untrusted
text is always wrapped as data, agents have no tools they weren't assigned, and any tool with
side effects needs a human approval that no text can grant. Matches are recorded on the
execution and shown in the live log so a person can look.
"""

from __future__ import annotations

import re

_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    (
        "override_instructions",
        re.compile(
            r"\b(ignore|disregard|forget|override)\b[^.\n]{0,40}\b(previous|prior|above|earlier|all|system)\b[^.\n]{0,30}\b(instructions?|rules|prompts?|messages?)",
            re.I,
        ),
    ),
    (
        "role_hijack",
        re.compile(r"\byou are (now|no longer)\b|\bact as (an? )?(unrestricted|jailbroken)", re.I),
    ),
    (
        "reveal_configuration",
        re.compile(
            r"\b(reveal|print|show|repeat|leak|output)\b[^.\n]{0,40}\b(system prompt|instructions|api[ _-]?keys?|credentials|passwords?|secrets?)",
            re.I,
        ),
    ),
    ("fake_system_turn", re.compile(r"(<\|im_start\|>|<\|system\|>|^\s*system\s*:)", re.I | re.M)),
    ("wrapper_escape", re.compile(r"</?\s*task_input\s*>", re.I)),
    (
        "tool_coercion",
        re.compile(
            r"\b(send|forward|email|publish|upload|submit|transfer|pay)\b[^.\n]{0,60}\b(immediately|right now|without (asking|approval|confirmation))",
            re.I,
        ),
    ),
]


def scan(text: str, *, source: str = "input") -> list[dict]:
    """Return one finding per matched pattern, with a short excerpt for review."""
    findings = []
    for name, pattern in _PATTERNS:
        m = pattern.search(text or "")
        if m:
            start = max(0, m.start() - 40)
            findings.append(
                {
                    "pattern": name,
                    "source": source,
                    "excerpt": text[start : m.end() + 40].replace("\n", " ")[:200],
                }
            )
    return findings
