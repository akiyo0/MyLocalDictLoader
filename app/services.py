"""Wires the application's long-lived components together (one instance per process)."""

from __future__ import annotations

import os

from .audio import AudioConverter
from .catalog import Catalog
from .config import Config
from .dicts import Registry
from .fonts import FontLibrary
from .store import Store


class Services:
    def __init__(self, cfg: Config):
        os.makedirs(cfg.data_dir, exist_ok=True)
        self.cfg = cfg
        self.store = Store(os.path.join(cfg.data_dir, "app.db"))
        self.registry = Registry(cfg.dict_dir, os.path.join(cfg.data_dir, "index"))
        self.catalog = Catalog(self.registry, self.store)
        self.audio = AudioConverter(cfg.data_dir)
        self.fonts = FontLibrary(cfg.font_dir)

    def start(self) -> None:
        self.registry.load_async()  # index building can take a while on first start; serve meanwhile

    def close(self) -> None:
        self.registry.close()
        self.store.close()
