"""FastAPI dependencies shared by the routers."""

from __future__ import annotations

from typing import Annotated

from fastapi import Depends, Request

from ..i18n import pick_lang
from ..services import Services


def get_services(request: Request) -> Services:
    return request.app.state.services


def get_lang(request: Request) -> str:
    return pick_lang(request.headers.get("x-lang") or request.headers.get("accept-language"))


Svc = Annotated[Services, Depends(get_services)]
Lang = Annotated[str, Depends(get_lang)]

RESOURCE_HEADERS = {"Cache-Control": "private, no-cache", "X-Content-Type-Options": "nosniff",
                    "Content-Security-Policy": "sandbox; default-src 'none'"}
