"""Read-only search tools over free public APIs: job boards, OpenAlex and arXiv.

None of these need an account or an API key and none of them cost money. Every result is
untrusted outside content: it reaches agents as quoted data, and each record carries an id
(J1, W1, A1, X1) that later steps use instead of copying URLs or names.
"""

from __future__ import annotations

import html
import json
from datetime import UTC, datetime
from typing import Any, Literal

import httpx
from defusedxml import ElementTree
from pydantic import BaseModel, Field
from sqlalchemy import select

from app.core.config import get_settings
from app.models import CandidateProfile
from app.tools.base import Permission, Tool, ToolContext, ToolError, ToolResult
from app.tools.extract import json_block, keywords
from app.tools.http import html_to_text, safe_get

ARBEITNOW_URL = "https://www.arbeitnow.com/api/job-board-api"
REMOTIVE_URL = "https://remotive.com/api/remote-jobs"
OPENALEX_WORKS_URL = "https://api.openalex.org/works"
ARXIV_URL = "https://export.arxiv.org/api/query"


class _HttpTool(Tool):
    permission = Permission.read
    rate_limit_per_minute = 20
    timeout_seconds = 45.0

    def __init__(self, transport: httpx.AsyncBaseTransport | None = None, resolver=None) -> None:
        self.transport = transport
        self.resolver = resolver

    async def _get(self, url: str, params: dict[str, Any] | None = None) -> httpx.Response:
        settings = get_settings()
        kwargs = {"resolver": self.resolver} if self.resolver else {}
        response = await safe_get(
            url,
            params=params,
            max_bytes=settings.tool_http_max_bytes * 3,
            request_timeout=settings.tool_http_timeout_seconds,
            transport=self.transport,
            **kwargs,
        )
        if response.status_code >= 400:
            raise ToolError(f"{httpx.URL(url).host} answered HTTP {response.status_code}")
        return response

    async def _get_json(self, url: str, params: dict[str, Any] | None = None) -> Any:
        response = await self._get(url, params)
        try:
            return response.json()
        except (json.JSONDecodeError, UnicodeDecodeError) as exc:
            raise ToolError(f"{httpx.URL(url).host} returned something that isn't JSON") from exc


def _plain(value: str | None, limit: int) -> str:
    if not value:
        return ""
    text = html_to_text(value)[1] if "<" in value else value
    text = " ".join(html.unescape(text).split())
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


# ---------------------------------------------------------------- jobs


class JobSearchInput(BaseModel):
    query: str = Field(min_length=2, max_length=2000)
    location: str | None = Field(default=None, max_length=120)
    remote_only: bool = False
    # Fill in location and remote_only from the user's saved job preferences when not given.
    use_profile_preferences: bool = True
    limit: int = Field(default=15, ge=1, le=40)
    sources: list[Literal["arbeitnow", "remotive"]] = Field(
        default_factory=lambda: ["remotive", "arbeitnow"], min_length=1
    )


class JobSearch(_HttpTool):
    name = "jobs.search"
    description = (
        "Search public job boards (Remotive and Arbeitnow, both free, no account) for postings "
        "that match a free-text query. Returns ranked postings with ids J1, J2, ... and a JSON "
        "block that later steps use to refer to them."
    )
    input_model = JobSearchInput
    output_description = "Numbered postings (title, company, location, link, snippet) + JSON"

    async def run(self, ctx: ToolContext, args: JobSearchInput) -> ToolResult:
        location, remote_only = args.location, args.remote_only
        if args.use_profile_preferences and (location is None or not remote_only):
            profile = (
                await ctx.session.execute(
                    select(CandidateProfile).where(CandidateProfile.user_id == ctx.user_id)
                )
            ).scalar_one_or_none()
            prefs = (profile.job_preferences or {}) if profile else {}
            if location is None and prefs.get("locations"):
                location = str(prefs["locations"][0])[:120]
            remote_only = remote_only or bool(prefs.get("remote_only"))
        terms = keywords(args.query, limit=6)
        if not terms:
            raise ToolError("The query has no usable search words")

        jobs: list[dict[str, Any]] = []
        notes: list[str] = []
        for source in args.sources:
            try:
                if source == "remotive":
                    jobs.extend(await self._remotive(terms))
                else:
                    jobs.extend(await self._arbeitnow())
            except ToolError as exc:
                notes.append(f"{source} could not be searched: {exc}")
        if notes and len(notes) == len(args.sources):
            raise ToolError("; ".join(notes))

        ranked = []
        seen: set[str] = set()
        for job in jobs:
            key = (job["url"] or f"{job['source']}:{job['external_id']}").lower()
            if key in seen:
                continue
            seen.add(key)
            if remote_only and not job["remote"]:
                continue
            if location and not job["remote"] and location.lower() not in job["location"].lower():
                continue
            score = _job_score(job, terms)
            if score > 0:
                ranked.append((score, job))
        ranked.sort(key=lambda p: p[1]["posted"] or "", reverse=True)  # newest first...
        ranked.sort(key=lambda p: -p[0])  # ...within the same score (sort is stable)
        top = [job for _, job in ranked[: args.limit]]
        for i, job in enumerate(top, 1):
            job["id"] = f"J{i}"

        lines = [
            f"Job search for: {', '.join(terms)}"
            + (f" | location: {location}" if location else "")
            + (" | remote only" if remote_only else ""),
            f"Sources: {', '.join(args.sources)}. Postings are third-party content.",
        ]
        lines += [f"Note: {n}" for n in notes]
        if not top:
            lines.append("No matching postings were found.")
        for job in top:
            lines.append(
                f"\n[{job['id']}] {job['title']} at {job['company'] or 'unknown company'}\n"
                f"Location: {job['location'] or 'not given'}"
                f"{' (remote)' if job['remote'] else ''} | Source: {job['source']}"
                f"{' | Posted: ' + job['posted'] if job['posted'] else ''}\n"
                f"Link: {job['url']}\n"
                f"Tags: {', '.join(job['tags'][:8]) or 'none'}\n"
                f"Description: {job['snippet']}"
            )
        records = [
            {k: job[k] for k in ("id", "title", "company", "location", "url", "source", "remote")}
            | {"external_id": job["external_id"]}
            for job in top
        ]
        lines.append("\nRecords (refer to postings by id):\n" + json_block(records))
        return ToolResult(text="\n".join(lines), data={"count": len(top), "jobs": records})

    async def _remotive(self, terms: list[str]) -> list[dict[str, Any]]:
        data = await self._get_json(REMOTIVE_URL, {"search": " ".join(terms[:3]), "limit": 60})
        out = []
        for j in (data or {}).get("jobs", [])[:200]:
            out.append(
                {
                    "source": "remotive",
                    "external_id": str(j.get("id", "")),
                    "title": _plain(j.get("title"), 200),
                    "company": _plain(j.get("company_name"), 200),
                    "location": _plain(j.get("candidate_required_location"), 200),
                    "remote": True,
                    "url": str(j.get("url") or "")[:1000],
                    "tags": [str(t)[:40] for t in (j.get("tags") or [])][:20],
                    "posted": str(j.get("publication_date") or "")[:10],
                    "snippet": _plain(j.get("description"), 700),
                    "_text": _plain(j.get("description"), 6000).lower(),
                }
            )
        return out

    async def _arbeitnow(self) -> list[dict[str, Any]]:
        data = await self._get_json(ARBEITNOW_URL)
        out = []
        for j in (data or {}).get("data", [])[:200]:
            created = j.get("created_at")
            posted = (
                datetime.fromtimestamp(created, UTC).date().isoformat()
                if isinstance(created, int | float)
                else ""
            )
            out.append(
                {
                    "source": "arbeitnow",
                    "external_id": str(j.get("slug", "")),
                    "title": _plain(j.get("title"), 200),
                    "company": _plain(j.get("company_name"), 200),
                    "location": _plain(j.get("location"), 200),
                    "remote": bool(j.get("remote")),
                    "url": str(j.get("url") or "")[:1000],
                    "tags": [str(t)[:40] for t in (j.get("tags") or [])][:20],
                    "posted": posted,
                    "snippet": _plain(j.get("description"), 700),
                    "_text": _plain(j.get("description"), 6000).lower(),
                }
            )
        return out


def _job_score(job: dict[str, Any], terms: list[str]) -> int:
    title = job["title"].lower()
    tags = " ".join(job["tags"]).lower()
    score = 0
    for t in terms:
        score += 3 * (t in title) + 2 * (t in tags) + (t in job["_text"])
    return score


# ---------------------------------------------------------------- OpenAlex


class ScholarInput(BaseModel):
    query: str = Field(min_length=2, max_length=2000)
    limit: int = Field(default=12, ge=1, le=40)
    since_year: int | None = Field(default=None, ge=1900, le=2100)
    # Report an unreachable source in the output instead of failing the step.
    soft_fail: bool = False


def _openalex_params(args: ScholarInput, per_page: int) -> dict[str, Any]:
    since = args.since_year or datetime.now(UTC).year - 6
    params: dict[str, Any] = {
        "search": " ".join(keywords(args.query, limit=8)) or args.query[:200],
        "per-page": per_page,
        "filter": f"from_publication_date:{since}-01-01",
        "select": (
            "id,display_name,publication_year,cited_by_count,doi,authorships,"
            "primary_location,abstract_inverted_index"
        ),
    }
    mailto = get_settings().openalex_mailto
    if mailto:  # an operator contact for OpenAlex's polite pool; never a user's address
        params["mailto"] = mailto
    return params


def _abstract(inverted: dict[str, list[int]] | None, limit: int = 900) -> str:
    if not inverted:
        return ""
    positions: list[tuple[int, str]] = []
    for word, idxs in inverted.items():
        positions.extend((i, word) for i in idxs[:200])
    text = " ".join(w for _, w in sorted(positions)[:400])
    return _plain(text, limit)


def _venue(work: dict[str, Any]) -> str:
    source = ((work.get("primary_location") or {}).get("source")) or {}
    return _plain(source.get("display_name"), 200)


class ScholarWorks(_HttpTool):
    name = "scholar.search_works"
    description = (
        "Search OpenAlex (free, open scholarly index) for recent papers on a topic. Returns "
        "papers with ids W1, W2, ... (title, year, authors, venue, citations, DOI, abstract)."
    )
    input_model = ScholarInput
    output_description = "Numbered papers + JSON records"

    async def run(self, ctx: ToolContext, args: ScholarInput) -> ToolResult:
        try:
            data = await self._get_json(OPENALEX_WORKS_URL, _openalex_params(args, args.limit))
        except ToolError as exc:
            if args.soft_fail:
                return ToolResult(text=f"OpenAlex could not be reached ({exc}). No papers.")
            raise
        works = (data or {}).get("results", [])[: args.limit]
        lines = [f"OpenAlex papers for: {args.query[:200]}", "Papers are third-party content."]
        records = []
        for i, w in enumerate(works, 1):
            wid = f"W{i}"
            authors = [
                _plain(((a.get("author") or {}).get("display_name")), 120)
                for a in (w.get("authorships") or [])[:8]
            ]
            link = w.get("doi") or w.get("id") or ""
            records.append(
                {
                    "id": wid,
                    "title": _plain(w.get("display_name"), 300),
                    "year": w.get("publication_year"),
                    "authors": authors,
                    "url": str(link)[:500],
                    "openalex_id": str(w.get("id") or "")[:100],
                }
            )
            lines.append(
                f"\n[{wid}] {_plain(w.get('display_name'), 300)} ({w.get('publication_year')})\n"
                f"Authors: {', '.join(authors) or 'unknown'}\n"
                f"Venue: {_venue(w) or 'unknown'} | Cited by: {w.get('cited_by_count', 0)}\n"
                f"Link: {link}\n"
                f"Abstract: {_abstract(w.get('abstract_inverted_index')) or 'not available'}"
            )
        if not works:
            lines.append("No papers were found.")
        lines.append("\nRecords (refer to papers by id):\n" + json_block(records))
        return ToolResult(text="\n".join(lines), data={"count": len(records), "works": records})


class ScholarAuthors(_HttpTool):
    name = "scholar.search_authors"
    description = (
        "Find researchers active on a topic using OpenAlex: looks at recent papers on the topic "
        "and ranks their authors, favouring senior (last) authors. Returns researchers with "
        "ids A1, A2, ... (name, institution, matching papers, OpenAlex profile link)."
    )
    input_model = ScholarInput
    output_description = "Numbered researchers with evidence papers + JSON records"

    async def run(self, ctx: ToolContext, args: ScholarInput) -> ToolResult:
        try:
            data = await self._get_json(OPENALEX_WORKS_URL, _openalex_params(args, 100))
        except ToolError as exc:
            if args.soft_fail:
                return ToolResult(text=f"OpenAlex could not be reached ({exc}). No researchers.")
            raise
        people: dict[str, dict[str, Any]] = {}
        for w in (data or {}).get("results", []):
            title = _plain(w.get("display_name"), 200)
            for a in w.get("authorships") or []:
                author = a.get("author") or {}
                aid = str(author.get("id") or "")
                if not aid:
                    continue
                insts = a.get("institutions") or []
                p = people.setdefault(
                    aid,
                    {
                        "name": _plain(author.get("display_name"), 200),
                        "institution": _plain((insts[0] or {}).get("display_name"), 300)
                        if insts
                        else "",
                        "openalex_id": aid[:100],
                        "papers": [],
                        "last_author": 0,
                        "citations": 0,
                    },
                )
                if not p["institution"] and insts:
                    p["institution"] = _plain((insts[0] or {}).get("display_name"), 300)
                p["papers"].append(f"{title} ({w.get('publication_year')})")
                p["citations"] += int(w.get("cited_by_count") or 0)
                if a.get("author_position") == "last":
                    p["last_author"] += 1
        ranked = sorted(
            people.values(),
            key=lambda p: (-(len(p["papers"]) + p["last_author"]), -p["citations"], p["name"]),
        )[: args.limit]
        lines = [
            f"Researchers on: {args.query[:200]} (from up to 100 recent OpenAlex papers)",
            "Counts cover only the sampled papers. Institutions are as listed on those papers "
            "and may be out of date. Emails are not available from this source.",
        ]
        records = []
        for i, p in enumerate(ranked, 1):
            aid = f"A{i}"
            url = p["openalex_id"]
            records.append(
                {
                    "id": aid,
                    "name": p["name"],
                    "institution": p["institution"],
                    "openalex_id": url,
                    "url": url,
                    "papers": p["papers"][:5],
                }
            )
            lines.append(
                f"\n[{aid}] {p['name']}, {p['institution'] or 'institution unknown'}\n"
                f"Matching papers: {len(p['papers'])} (last author on {p['last_author']}) | "
                f"Citations of those papers: {p['citations']}\n"
                f"Profile: {url}\n"
                "Papers: " + "; ".join(p["papers"][:4])
            )
        if not ranked:
            lines.append("No researchers were found.")
        lines.append("\nRecords (refer to researchers by id):\n" + json_block(records))
        return ToolResult(text="\n".join(lines), data={"count": len(records), "authors": records})


# ---------------------------------------------------------------- arXiv

ATOM = "{http://www.w3.org/2005/Atom}"


class ArxivInput(BaseModel):
    query: str = Field(min_length=2, max_length=2000)
    limit: int = Field(default=10, ge=1, le=30)
    soft_fail: bool = False


class ArxivSearch(_HttpTool):
    name = "arxiv.search"
    description = (
        "Search arXiv (free preprint server) for papers on a topic. Returns preprints with ids "
        "X1, X2, ... Preprints are not peer reviewed."
    )
    input_model = ArxivInput
    output_description = "Numbered preprints + JSON records"
    rate_limit_per_minute = 10  # arXiv asks clients to go slowly

    async def run(self, ctx: ToolContext, args: ArxivInput) -> ToolResult:
        terms = keywords(args.query, limit=5)
        if not terms:
            raise ToolError("The query has no usable search words")
        params = {
            "search_query": " AND ".join(f"all:{t}" for t in terms),
            "start": 0,
            "max_results": args.limit,
            "sortBy": "relevance",
        }
        try:
            response = await self._get(ARXIV_URL, params)
            root = ElementTree.fromstring(response.content)
        except ToolError as exc:
            if args.soft_fail:
                return ToolResult(text=f"arXiv could not be reached ({exc}). No preprints.")
            raise
        except ElementTree.ParseError as exc:
            if args.soft_fail:
                return ToolResult(text="arXiv returned an unreadable answer. No preprints.")
            raise ToolError("arXiv returned an unreadable answer") from exc
        lines = [f"arXiv preprints for: {', '.join(terms)}", "Preprints are not peer reviewed."]
        records = []
        for i, entry in enumerate(root.findall(f"{ATOM}entry")[: args.limit], 1):
            xid = f"X{i}"
            title = _plain(entry.findtext(f"{ATOM}title"), 300)
            url = (entry.findtext(f"{ATOM}id") or "").strip()[:500]
            published = (entry.findtext(f"{ATOM}published") or "")[:10]
            authors = [
                _plain(a.findtext(f"{ATOM}name"), 120) for a in entry.findall(f"{ATOM}author")[:8]
            ]
            records.append(
                {"id": xid, "title": title, "year": published[:4], "authors": authors, "url": url}
            )
            lines.append(
                f"\n[{xid}] {title} ({published})\nAuthors: {', '.join(authors)}\nLink: {url}\n"
                f"Abstract: {_plain(entry.findtext(f'{ATOM}summary'), 900)}"
            )
        if not records:
            lines.append("No preprints were found.")
        lines.append("\nRecords (refer to preprints by id):\n" + json_block(records))
        return ToolResult(text="\n".join(lines), data={"count": len(records), "papers": records})
