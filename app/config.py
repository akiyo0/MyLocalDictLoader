"""Runtime configuration, read once from environment variables."""

from __future__ import annotations

import os
from dataclasses import dataclass

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _path(env: str, default: str) -> str:
    return os.path.abspath(os.environ.get(env) or default)


@dataclass(frozen=True)
class Config:
    dict_dir: str
    data_dir: str
    font_dir: str
    static_dir: str
    log_level: str = "INFO"
    auth_user: str = ""
    auth_password: str = ""

    @property
    def auth_enabled(self) -> bool:
        return bool(self.auth_user and self.auth_password)

    @classmethod
    def from_env(cls) -> "Config":
        return cls(
            dict_dir=_path("DICT_DIR", os.path.join(BASE_DIR, "Dict")),
            data_dir=_path("DATA_DIR", os.path.join(BASE_DIR, "data")),
            font_dir=_path("FONT_DIR", os.path.join(BASE_DIR, "Front")),
            static_dir=os.path.join(BASE_DIR, "app", "static"),
            log_level=os.environ.get("LOG_LEVEL", "INFO").upper(),
            auth_user=os.environ.get("AUTH_USER", ""),
            auth_password=os.environ.get("AUTH_PASSWORD", ""),
        )
