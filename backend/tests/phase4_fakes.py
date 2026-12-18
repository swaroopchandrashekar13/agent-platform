"""Fake public APIs for Phase 4 tests: job boards, OpenAlex and arXiv."""

from __future__ import annotations

import httpx

REMOTIVE = {
    "jobs": [
        {
            "id": 101,
            "url": "https://remotive.com/remote-jobs/software-dev/backend-engineer-101",
            "title": "Backend Engineer (Python/FastAPI)",
            "company_name": "Acme Data",
            "candidate_required_location": "Europe",
            "publication_date": "2026-12-01T10:00:00",
            "tags": ["python", "fastapi", "postgresql"],
            "description": "<p>Build <b>FastAPI</b> services on PostgreSQL. Senior level.</p>"
            "<script>alert(1)</script>",
        },
        {
            "id": 102,
            "url": "https://remotive.com/remote-jobs/design/product-designer-102",
            "title": "Product Designer",
            "company_name": "Pixel Co",
            "candidate_required_location": "Worldwide",
            "publication_date": "2026-12-02T10:00:00",
            "tags": ["figma"],
            "description": "<p>Design things.</p>",
        },
        {
            "id": 103,
            "url": "https://remotive.com/remote-jobs/software-dev/python-dev-103",
            "title": "Python Developer",
            "company_name": "Beta Labs",
            "candidate_required_location": "USA",
            "publication_date": "2026-12-03T10:00:00",
            "tags": ["python", "django"],
            "description": "<p>Django and Python backend work.</p>",
        },
    ]
}

ARBEITNOW = {
    "data": [
        {
            "slug": "senior-backend-engineer-berlin-1",
            "company_name": "Spree GmbH",
            "title": "Senior Backend Engineer",
            "description": "<p>Python, FastAPI and Kubernetes in Berlin.</p>",
            "remote": False,
            "url": "https://www.arbeitnow.com/jobs/companies/spree/senior-backend-engineer-1",
            "tags": ["Python", "Backend"],
            "location": "Berlin",
            "created_at": 1764900000,
        },
        {
            "slug": "python-engineer-munich-2",
            "company_name": "Isar AG",
            "title": "Python Engineer",
            "description": "<p>Python backend work in Munich, on site.</p>",
            "remote": False,
            "url": "https://www.arbeitnow.com/jobs/companies/isar/python-engineer-2",
            "tags": ["Python"],
            "location": "Munich",
            "created_at": 1764900000,
        },
    ]
}


def _work(i: int, title: str, authors: list[tuple[str, str, str, str]], year: int = 2025) -> dict:
    return {
        "id": f"https://openalex.org/W{i}",
        "display_name": title,
        "publication_year": year,
        "cited_by_count": 10 * i,
        "doi": f"https://doi.org/10.1234/w{i}",
        "primary_location": {"source": {"display_name": "Journal of Graph Learning"}},
        "abstract_inverted_index": {"Graph": [0], "networks": [1], "for": [2], "molecules": [3]},
        "authorships": [
            {
                "author_position": pos,
                "author": {"id": f"https://openalex.org/{aid}", "display_name": name},
                "institutions": [{"display_name": inst}] if inst else [],
            }
            for aid, name, inst, pos in authors
        ],
    }


OPENALEX = {
    "results": [
        _work(
            1,
            "Message passing networks for molecular property prediction",
            [
                ("A111", "Student One", "Uni A", "first"),
                ("A900", "Dr. Ada Graph", "Uni of Somewhere", "last"),
            ],
        ),
        _work(
            2,
            "Equivariant graph models for drug discovery",
            [
                ("A222", "Student Two", "Uni B", "first"),
                ("A900", "Dr. Ada Graph", "Uni of Somewhere", "last"),
            ],
        ),
        _work(
            3,
            "A survey of molecular graph learning",
            [("A333", "Prof. Bo Node", "Institute C", "last")],
        ),
    ]
}

ARXIV = """<?xml version="1.0" encoding="UTF-8"?>
<feed xmlns="http://www.w3.org/2005/Atom">
  <entry>
    <id>http://arxiv.org/abs/2601.00001v1</id>
    <published>2026-01-05T00:00:00Z</published>
    <title>Graph transformers for
      molecules</title>
    <summary>We study graph transformers on molecular benchmarks.</summary>
    <author><name>Cara Preprint</name></author>
  </entry>
</feed>"""


class FakeWeb:
    """One mock transport for every public API the Phase 4 tools call."""

    def __init__(self, *, fail: set[str] | None = None) -> None:
        self.fail = fail or set()
        self.requests: list[httpx.Request] = []

    def handler(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        host = request.url.host
        if host in self.fail:
            return httpx.Response(503, text="unavailable")
        if host == "remotive.com":
            return httpx.Response(200, json=REMOTIVE)
        if host == "www.arbeitnow.com":
            return httpx.Response(200, json=ARBEITNOW)
        if host == "api.openalex.org":
            return httpx.Response(200, json=OPENALEX)
        if host == "export.arxiv.org":
            return httpx.Response(200, text=ARXIV, headers={"content-type": "application/atom+xml"})
        return httpx.Response(404)

    @property
    def transport(self) -> httpx.MockTransport:
        return httpx.MockTransport(self.handler)

    def hosts(self) -> list[str]:
        return [r.url.host for r in self.requests]


async def public_resolver(host: str) -> list[str]:
    return ["93.184.216.34"]


def install_fake_web(registry, web: FakeWeb) -> None:
    from app.tools.research import ArxivSearch, JobSearch, ScholarAuthors, ScholarWorks

    for cls in (JobSearch, ScholarWorks, ScholarAuthors, ArxivSearch):
        registry.replace(cls(transport=web.transport, resolver=public_resolver))
