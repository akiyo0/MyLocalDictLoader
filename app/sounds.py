"""Helpers for the sound:// links found in dictionary entries."""

from __future__ import annotations

import re
from urllib.parse import quote

_SOUND_HREF_RE = re.compile(r"""href\s*=\s*["']sound://([^"']+)["']""", re.I)
_UK_RE = re.compile(r"(^|[/\\_\-.])(uk|gb|br|bre)([/\\_\-.]|$)", re.I)


def sound_links(html: str) -> list[str]:
    return _SOUND_HREF_RE.findall(html)


def is_uk(path: str) -> bool:
    return bool(_UK_RE.search(path))


def pick_sounds(html: str) -> dict[str, str]:
    """-> {"uk": path, "us": path} from the sound links of one entry."""
    out: dict[str, str] = {}
    for p in sound_links(html):
        out.setdefault("uk" if is_uk(p) else "us", p)
        if len(out) == 2:
            break
    return out


def audio_url(dict_id: str, path: str) -> str:
    return f"/api/audio/{dict_id}/" + quote(path.replace("\\", "/").lstrip("/"), safe="/")
