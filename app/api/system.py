from __future__ import annotations

from fastapi import APIRouter
from fastapi.responses import FileResponse

from ..i18n import ApiError
from .deps import Svc

router = APIRouter()


@router.get("/healthz")
def healthz():
    return {"ok": True}


@router.get("/api/status")
def status(svc: Svc):
    return {
        "loading": svc.catalog.loading(),
        "ffmpeg": svc.audio.available,
        "dict_dir": svc.cfg.dict_dir,
        "font_dir": svc.cfg.font_dir,
        "stats": svc.store.stats(),
    }


@router.get("/api/fonts")
def list_fonts(svc: Svc):
    return svc.fonts.list()


@router.get("/api/fonts/{fid}")
def font_file(fid: str, svc: Svc):
    found = svc.fonts.path(fid)
    if not found:
        raise ApiError(404, "font_not_found")
    path, mime = found
    # the id changes whenever the file changes, so the file can be cached for a long time
    return FileResponse(path, media_type=mime, headers={"Cache-Control": "public, max-age=31536000, immutable"})
