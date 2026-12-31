from __future__ import annotations

from typing import Literal

from fastapi import APIRouter
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel, Field

from .. import anki
from .deps import Svc

router = APIRouter()


class CardsBody(BaseModel):
    words: list[str] = Field(max_length=anki.MAX_CARDS)
    back_dict: str = "auto"
    include_css: bool = True
    accent: Literal["uk", "us"] = "uk"


def _cards(body: CardsBody, svc) -> list[dict]:
    return anki.make_cards(body.words, svc.catalog.ready(), body.back_dict, body.include_css, body.accent)


@router.post("/api/anki/cards")
def anki_cards(body: CardsBody, svc: Svc):
    return _cards(body, svc)


@router.post("/api/anki/export")
def anki_export(body: CardsBody, svc: Svc):
    cards = _cards(body, svc)
    fname, text = anki.export_text(cards)
    return PlainTextResponse(text, headers={
        "Content-Disposition": f'attachment; filename="{fname}"',
        "X-Skipped-Words": str(sum(not card["back"] for card in cards)),
    })
