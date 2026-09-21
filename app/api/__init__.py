"""HTTP API.  Each module is a thin router over the services in ``app.services``."""

from . import anki, bang, dicts, groups, lookup, settings, system, words

ROUTERS = [system.router, dicts.router, groups.router, lookup.router, words.router,
           anki.router, bang.router, settings.router]
