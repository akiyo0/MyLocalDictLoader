from __future__ import annotations

import mimetypes

from fastapi import APIRouter
from fastapi.responses import Response
from pydantic import BaseModel, Field

from ..i18n import ApiError
from .deps import RESOURCE_HEADERS, Svc

router = APIRouter()


def dict_list(svc) -> list[dict]:
    disabled = set(svc.store.settings()["dict_disabled"])
    return [{**d.info(), "enabled": d.id not in disabled} for d in svc.catalog.ordered(include_disabled=True)]


@router.get("/api/dicts")
def list_dicts(svc: Svc):
    return dict_list(svc)


class DictOrder(BaseModel):
    order: list[str] = Field(max_length=1000)
    disabled: list[str] = Field(default=[], max_length=1000)


@router.put("/api/dicts")
def save_dict_order(body: DictOrder, svc: Svc):
    svc.store.update_settings({"dict_order": body.order, "dict_disabled": body.disabled})
    return dict_list(svc)


@router.post("/api/dicts/rescan")
def rescan(svc: Svc):
    svc.registry.load_async()
    return {"ok": True}


@router.get("/api/res/{did}/{path:path}")
def resource(did: str, path: str, svc: Svc):
    d = svc.catalog.get_ready(did)
    data = d.resource(path) if d else None
    if data is None:
        raise ApiError(404, "not_found")
    ctype = mimetypes.guess_type(path)[0] or "application/octet-stream"
    if ctype == "text/css":
        return Response(d.rewrite_css(data.decode("utf-8", "ignore")), media_type="text/css; charset=utf-8",
                        headers=RESOURCE_HEADERS)
    return Response(data, media_type=ctype, headers=RESOURCE_HEADERS)


@router.get("/api/audio/{did}/{path:path}")
def audio_file(did: str, path: str, svc: Svc, playback: bool = False):
    d = svc.catalog.get_ready(did)
    data = d.resource(path) if d else None
    if data is None:
        raise ApiError(404, "sound_not_found")
    res = svc.audio.get(f"{did}/{path}", path, data, playback=playback)
    if res is None:
        raise ApiError(415, "audio_unconvertible")
    body, ctype = res
    return Response(body, media_type=ctype, headers={"Cache-Control": "no-cache"})
