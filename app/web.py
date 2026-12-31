"""FastAPI application factory."""

from __future__ import annotations

import base64
import binascii
import logging
import mimetypes
import os
import secrets
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles

from .api import ROUTERS
from .api.deps import get_lang
from .config import Config
from .i18n import ApiError, translate
from .services import Services

log = logging.getLogger("mydict")

for _ext, _type in ((".css", "text/css"), (".js", "text/javascript"), (".mjs", "text/javascript"),
                    (".spx", "audio/ogg"), (".webp", "image/webp"), (".woff2", "font/woff2"),
                    (".woff", "font/woff"), (".ttf", "font/ttf"), (".otf", "font/otf")):
    mimetypes.add_type(_type, _ext)

# paths reachable without a password: health checks, and sounds that Anki downloads by itself
_PUBLIC_PREFIXES = ("/healthz", "/api/audio/")


class RevalidatingStatic(StaticFiles):
    """Static files are re-validated on every load (cheap 304s), so a deploy never leaves stale JS behind."""

    async def get_response(self, path, scope):
        resp = await super().get_response(path, scope)
        resp.headers["Cache-Control"] = "no-cache"
        return resp


def _error(request: Request, http_status: int, key: str, **params) -> JSONResponse:
    return JSONResponse({"detail": translate(key, get_lang(request), **params), "code": key}, status_code=http_status)


def _authorized(header: str | None, cfg: Config) -> bool:
    if not header or not header.lower().startswith("basic "):
        return False
    try:
        user, _, pwd = base64.b64decode(header[6:]).decode("utf-8").partition(":")
    except (binascii.Error, UnicodeDecodeError):
        return False
    user_ok = secrets.compare_digest(user.encode(), cfg.auth_user.encode())
    password_ok = secrets.compare_digest(pwd.encode(), cfg.auth_password.encode())
    return user_ok and password_ok


def create_app(cfg: Config | None = None) -> FastAPI:
    cfg = cfg or Config.from_env()
    logging.basicConfig(level=cfg.log_level, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    services = Services(cfg)

    @asynccontextmanager
    async def lifespan(_app):
        log.info("dictionaries: %s | fonts: %s | data: %s | ffmpeg: %s | auth: %s", cfg.dict_dir, cfg.font_dir,
                 cfg.data_dir, services.audio.ffmpeg or "not found", "on" if cfg.auth_enabled else "off")
        try:
            services.start()
            yield
        finally:
            services.close()

    app = FastAPI(title="MyDict", lifespan=lifespan, docs_url="/api/docs", redoc_url=None)
    app.state.services = services

    if cfg.auth_enabled:
        @app.middleware("http")
        async def basic_auth(request: Request, call_next):
            if request.url.path.startswith(_PUBLIC_PREFIXES) or _authorized(request.headers.get("authorization"), cfg):
                return await call_next(request)
            return Response(translate("unauthorized", get_lang(request)), status_code=401,
                            headers={"WWW-Authenticate": 'Basic realm="MyDict", charset="UTF-8"'})

    @app.exception_handler(ApiError)
    async def on_api_error(request: Request, exc: ApiError):
        return _error(request, exc.status, exc.key, **exc.params)

    @app.exception_handler(RequestValidationError)
    async def on_validation_error(request: Request, exc: RequestValidationError):
        log.info("invalid request %s: %s", request.url.path, exc.errors()[:3])
        return JSONResponse({"detail": "invalid request", "errors": exc.errors()[:5]}, status_code=422)

    @app.exception_handler(Exception)
    async def on_error(request: Request, exc: Exception):  # never leak a stack trace to the page; log it
        log.exception("unhandled error on %s", request.url.path)
        return _error(request, 500, "internal_error")

    for router in ROUTERS:
        app.include_router(router)

    app.mount("/static", RevalidatingStatic(directory=cfg.static_dir), name="static")
    index_html = os.path.join(cfg.static_dir, "index.html")

    @app.get("/", include_in_schema=False)
    def index():
        return FileResponse(index_html, headers={
            "Cache-Control": "no-cache",
            "Content-Security-Policy": (
                "img-src 'self' data:; font-src 'self' data:; style-src 'self' 'unsafe-inline'; "
                "object-src 'none'; frame-src 'none'; base-uri 'none'"
            ),
        })

    return app
