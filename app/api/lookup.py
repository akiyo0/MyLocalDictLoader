from __future__ import annotations

import time

from fastapi import APIRouter, Query

from .. import lookup as lk
from ..i18n import ApiError
from .deps import Svc

router = APIRouter()


@router.get("/api/lookup")
def lookup(svc: Svc, q: str = Query(max_length=1000), group: int | None = None, dicts: str | None = None,
           record: bool = True):
    t0 = time.perf_counter()
    q = lk.clean_query(q)
    if not q:
        raise ApiError(400, "empty_query")
    settings = svc.store.settings()
    selected = svc.catalog.select(group, dicts)
    r = lk.resolve(q, selected, svc.catalog.ready(), settings["prefer_lemma"])
    if r.results and record and settings["record_history"]:
        svc.store.record(r.headword, r.redirected_from, [d.id for d, _ in r.results])
    hit = {d.id for d, _ in r.results}
    return {
        "query": q,
        "headword": r.headword,
        "redirected_from": r.redirected_from,
        "lemmas": r.lemmas,
        "suggestions": [] if r.results else lk.suggestions_for_missing(q, selected),
        "pron": lk.pronunciations(r.results),
        "results": lk.serialize_results(r.results),
        "missing": [d.name for d in selected if d.ready and d.id not in hit],
        "not_ready": [d.name for d in selected if not d.ready],
        "ms": round((time.perf_counter() - t0) * 1000, 1),
    }


@router.get("/api/suggest")
def suggest(svc: Svc, q: str = Query(max_length=200), group: int | None = None, dicts: str | None = None,
            limit: int = Query(12, ge=1, le=50)):
    q = q.strip()
    return lk.prefix_suggest(q, svc.catalog.select(group, dicts), limit) if q else []
