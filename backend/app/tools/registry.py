"""The central tool registry."""

from __future__ import annotations

from app.tools.base import Tool


class ToolRegistry:
    def __init__(self, tools: list[Tool] | None = None) -> None:
        self._tools: dict[str, Tool] = {}
        for tool in tools or []:
            self.register(tool)

    def register(self, tool: Tool) -> None:
        if tool.name in self._tools:
            raise ValueError(f"Tool '{tool.name}' is already registered")
        self._tools[tool.name] = tool

    def replace(self, tool: Tool) -> None:
        self._tools[tool.name] = tool

    def get(self, name: str) -> Tool | None:
        return self._tools.get(name)

    def names(self) -> frozenset[str]:
        return frozenset(self._tools)

    def all(self) -> list[Tool]:
        return sorted(self._tools.values(), key=lambda t: t.name)


def default_tools() -> list[Tool]:
    from app.tools.builtin import InAppNotify, WebFetch
    from app.tools.email import EmailSend
    from app.tools.media import (
        MediaRender,
        MediaThumbnail,
        MediaVoiceover,
        VideoCreate,
        VideoSaveScript,
        VideoSummary,
        YouTubePublish,
        YouTubeSearch,
    )
    from app.tools.research import ArxivSearch, JobSearch, ScholarAuthors, ScholarWorks
    from app.tools.workspace import (
        ContactsSave,
        EmailDraft,
        JobsSavePack,
        KnowledgeSave,
        KnowledgeSearch,
        ProfileRead,
    )

    return [
        WebFetch(),
        InAppNotify(),
        ProfileRead(),
        KnowledgeSearch(),
        KnowledgeSave(),
        JobSearch(),
        ScholarWorks(),
        ScholarAuthors(),
        ArxivSearch(),
        JobsSavePack(),
        ContactsSave(),
        EmailDraft(),
        EmailSend(),
        VideoCreate(),
        VideoSaveScript(),
        MediaVoiceover(),
        MediaRender(),
        MediaThumbnail(),
        VideoSummary(),
        YouTubeSearch(),
        YouTubePublish(),
    ]


_registry: ToolRegistry | None = None


def get_registry() -> ToolRegistry:
    global _registry
    if _registry is None:
        _registry = ToolRegistry(default_tools())
    return _registry
