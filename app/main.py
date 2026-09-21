"""Entry point: ``uvicorn app.main:app``."""

from .web import create_app

app = create_app()
