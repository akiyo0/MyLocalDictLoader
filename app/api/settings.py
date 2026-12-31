from __future__ import annotations

from fastapi import APIRouter, Body

from .. import llm
from .deps import Svc

router = APIRouter()

KEY_MASK = "•" * 8


def public_settings(s: dict) -> dict:
    """Never send the API key back to the browser - only a masked hint."""
    key = s["llm"].get("api_key") or ""
    s["llm"] = {**s["llm"], "api_key": KEY_MASK if key else "", "has_key": bool(key),
                "configured": llm.configured(s["llm"])}
    return s


@router.get("/api/settings")
def get_settings(svc: Svc):
    return public_settings(svc.store.settings())


@router.put("/api/settings")
def put_settings(svc: Svc, body: dict = Body(...)):
    if isinstance(body.get("llm"), dict):
        body["llm"] = dict(body["llm"])
        body["llm"].pop("configured", None)
        if str(body["llm"].get("api_key", "")).startswith(KEY_MASK):
            body["llm"].pop("api_key")  # the masked value was echoed back -> keep the stored key
    return public_settings(svc.store.update_settings(body))
