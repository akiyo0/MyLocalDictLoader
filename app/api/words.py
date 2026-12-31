from __future__ import annotations

from fastapi import APIRouter, Query
from pydantic import BaseModel, Field

from .. import lookup as lk
from .deps import Svc

router = APIRouter()


@router.get("/api/words")
def words(svc: Svc, q: str = Query("", max_length=200), sort: str = "recent", status: str = "all",
          limit: int = Query(200, ge=1, le=5000), offset: int = Query(0, ge=0)):
    total, items = svc.store.words(q.strip(), sort, status, limit, offset)
    names = svc.catalog.names()
    for it in items:
        it["dict_names"] = [names.get(i, "?") for i in it["dicts"]]
    return {"total": total, "items": items}


@router.get("/api/recent")
def recent(svc: Svc, limit: int = Query(20, ge=1, le=200)):
    return svc.store.recent(limit)


class WordList(BaseModel):
    words: list[str] = Field(max_length=10000)


class MarkBody(WordList):
    done: bool = True


class AddItem(BaseModel):
    query: str = Field(max_length=500)
    form: str = Field(default="", max_length=500)


class AddBody(BaseModel):
    group: int | None = Field(default=None, ge=0)
    items: list[AddItem] = Field(max_length=300)


@router.post("/api/words/add")
def add_words(body: AddBody, svc: Svc):
    """Add several words / phrases to the word book (used by the sentence page)."""
    ready = svc.catalog.ready(body.group)
    prefer_lemma = svc.store.settings()["prefer_lemma"]
    records, missing = [], []
    for it in body.items:
        q = lk.clean_query(it.query)
        if not q:
            continue
        r = lk.resolve(q, ready, prefer_lemma)
        if not r.results:
            missing.append(q)
            continue
        form = lk.clean_query(it.form) or r.redirected_from
        if form and form.lower() == r.headword.lower():
            form = None
        records.append((r.headword, form, [d.id for d, _ in r.results]))
    svc.store.record_many(records)
    return {"added": [word for word, _, _ in records], "missing": missing}


@router.post("/api/words/delete")
def delete_words(body: WordList, svc: Svc):
    svc.store.delete_words(body.words)
    return {"ok": True}


@router.post("/api/words/anki")
def mark_words(body: MarkBody, svc: Svc):
    svc.store.mark_anki(body.words, body.done)
    return {"ok": True}
