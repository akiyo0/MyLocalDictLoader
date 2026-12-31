from __future__ import annotations

import logging
import time

from fastapi import APIRouter
from pydantic import BaseModel, Field

from .. import bigbang, llm
from ..i18n import ApiError
from .deps import Lang, Svc

log = logging.getLogger("mydict.api.bang")
router = APIRouter()

MAX_TEXT = 2000


class TextBody(BaseModel):
    group: int | None = Field(default=None, ge=0)
    text: str = Field(max_length=MAX_TEXT * 2)


def _text(body: TextBody) -> str:
    text = body.text.strip()[:MAX_TEXT]
    if not text:
        raise ApiError(400, "empty_text")
    return text


def _mark_seen(svc, units: list[dict]) -> None:
    known = svc.store.known([u["query"] for u in units])
    for u in units:
        u["seen"] = u["query"].lower() in known


def _run_llm(svc, text: str, tokens: list[dict], lang: str) -> dict:
    try:
        return llm.analyze(svc.store.settings()["llm"], text, tokens, lang)
    except llm.LLMError as e:
        raise ApiError(502, e.key, **e.params) from e
    except Exception as e:  # never let a provider quirk crash the page
        log.exception("llm failed")
        raise ApiError(502, "llm_failed", detail=str(e)) from e


@router.post("/api/bang")
def bang(body: TextBody, svc: Svc):
    t0 = time.perf_counter()
    res = bigbang.analyze(_text(body), svc.catalog.ready(body.group))
    _mark_seen(svc, res["units"])
    res["ms"] = round((time.perf_counter() - t0) * 1000, 1)
    return res


@router.post("/api/bang/ai")
def bang_ai(body: TextBody, svc: Svc, lang: Lang):
    text = _text(body)
    ds = svc.catalog.ready(body.group)
    tokens = bigbang.tokenize(text, ds)
    out = _run_llm(svc, text, tokens, lang)
    units = bigbang.units_from_llm(tokens, out["units"], ds)
    _mark_seen(svc, units)
    return {"tokens": tokens, "units": units, "translation": out["translation"]}


@router.post("/api/llm/test")
def llm_test(svc: Svc, lang: Lang):
    sample = "She gave up smoking last year."
    out = _run_llm(svc, sample, bigbang.tokenize(sample, []), lang)
    return {"ok": True, "translation": out["translation"], "units": len(out["units"])}
