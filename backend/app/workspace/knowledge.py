"""Knowledge base search with PostgreSQL full-text search (no external service)."""

from __future__ import annotations

import uuid
from dataclasses import dataclass

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import KnowledgeDocument


@dataclass
class SearchHit:
    document: KnowledgeDocument
    rank: float
    snippet: str


async def search_documents(
    session: AsyncSession, owner_id: uuid.UUID, query: str, *, limit: int = 10
) -> list[SearchHit]:
    query = query.strip()[:500]
    if not query:
        return []
    tsquery = func.websearch_to_tsquery("english", query)
    rank = func.ts_rank_cd(KnowledgeDocument.search_vector, tsquery)
    snippet = func.ts_headline(
        "english",
        KnowledgeDocument.content,
        tsquery,
        "MaxWords=40, MinWords=15, MaxFragments=2, StartSel=«, StopSel=»",
    )
    rows = (
        await session.execute(
            select(KnowledgeDocument, rank.label("rank"), snippet.label("snippet"))
            .where(
                KnowledgeDocument.owner_id == owner_id,
                KnowledgeDocument.search_vector.op("@@")(tsquery),
            )
            .order_by(rank.desc(), KnowledgeDocument.created_at.desc())
            .limit(limit)
        )
    ).all()
    if not rows:
        # Full-text search needs whole words; fall back to any word as a substring.
        words = [w for w in query.lower().split() if len(w) > 2][:6]
        if not words:
            return []
        conds = [KnowledgeDocument.title.ilike(f"%{w}%") for w in words] + [
            KnowledgeDocument.content.ilike(f"%{w}%") for w in words
        ]
        docs = (
            await session.execute(
                select(KnowledgeDocument)
                .where(KnowledgeDocument.owner_id == owner_id, or_(*conds))
                .order_by(KnowledgeDocument.created_at.desc())
                .limit(limit)
            )
        ).scalars()
        return [SearchHit(d, 0.0, d.content[:300]) for d in docs]
    return [SearchHit(doc, float(r or 0), s or "") for doc, r, s in rows]
