"""Web fonts served from the font folder (FONT_DIR, "Front" by default).

Only fonts in that folder are offered - the browser downloads them from this
server, so the UI looks the same on every device regardless of installed fonts.
"""

from __future__ import annotations

import hashlib
import logging
import os
import struct
import threading

log = logging.getLogger("mydict.fonts")

FORMATS = {".ttf": "truetype", ".otf": "opentype", ".ttc": "collection", ".woff": "woff", ".woff2": "woff2"}
MIME = {".ttf": "font/ttf", ".otf": "font/otf", ".ttc": "font/collection", ".woff": "font/woff", ".woff2": "font/woff2"}

# Windows language ids in the OpenType "name" table
_LANG_IDS = {"zh": (0x0804, 0x0404, 0x0C04, 0x1004), "ja": (0x0411,), "en": (0x0409,)}


def read_font_names(path: str) -> dict[str, str]:
    """Family / full names per UI language from a TTF/OTF/TTC file ({} if unreadable)."""
    try:
        with open(path, "rb") as f:
            head = f.read(12)
            if head[:4] == b"ttcf":  # collection: use the first font
                f.seek(12)
                (offset,) = struct.unpack(">I", f.read(4))
                f.seek(offset)
                head = f.read(12)
            if head[:4] not in (b"\x00\x01\x00\x00", b"OTTO", b"true"):
                return {}
            (num_tables,) = struct.unpack(">H", head[4:6])
            name_off = name_len = None
            for _ in range(num_tables):
                tag, _chk, off, length = struct.unpack(">4sIII", f.read(16))
                if tag == b"name":
                    name_off, name_len = off, length
                    break
            if name_off is None:
                return {}
            f.seek(name_off)
            table = f.read(min(name_len, 1 << 20))
    except (OSError, struct.error):
        return {}
    try:
        _fmt, count, str_off = struct.unpack(">HHH", table[:6])
        records = {}
        for i in range(count):
            pid, eid, lid, nid, length, off = struct.unpack(">HHHHHH", table[6 + i * 12:18 + i * 12])
            if nid not in (1, 4) or pid != 3:  # Windows platform, family (1) or full name (4)
                continue
            raw = table[str_off + off:str_off + off + length]
            records[(lid, nid)] = raw.decode("utf-16-be", "ignore").strip()
    except struct.error:
        return {}
    names = {}
    for lang, lids in _LANG_IDS.items():
        for nid in (4, 1):
            name = next((records[(lid, nid)] for lid in lids if records.get((lid, nid))), "")
            if name:
                names[lang] = name
                break
    return names


class FontLibrary:
    def __init__(self, font_dir: str):
        self.font_dir = font_dir
        self._lock = threading.Lock()
        self._sig = None
        self._fonts: list[dict] = []
        self._paths: dict[str, str] = {}

    def _signature(self):
        try:
            entries = sorted((e.name, e.stat().st_size, int(e.stat().st_mtime))
                             for e in os.scandir(self.font_dir) if e.is_file())
        except OSError:
            return ()
        return tuple(entries)

    def _scan(self) -> None:
        sig = self._signature()
        if sig == self._sig:
            return
        fonts, paths = [], {}
        for name, size, mtime in sig:
            ext = os.path.splitext(name)[1].lower()
            if ext not in FORMATS:
                continue
            path = os.path.join(self.font_dir, name)
            # the id changes when the file changes, so it can be cached "forever" by browsers
            fid = hashlib.sha1(f"{name}:{size}:{mtime}".encode("utf-8")).hexdigest()[:12]
            names = read_font_names(path)
            fallback = os.path.splitext(name)[0]
            fonts.append({
                "id": fid, "file": name, "size": size, "format": FORMATS[ext],
                "names": {lang: names.get(lang) or names.get("en") or next(iter(names.values()), fallback)
                          for lang in ("zh", "en", "ja")},
                "url": f"/api/fonts/{fid}",
            })
            paths[fid] = path
        fonts.sort(key=lambda f: f["file"].lower())
        self._fonts, self._paths, self._sig = fonts, paths, sig
        log.info("fonts: %d in %s", len(fonts), self.font_dir)

    def list(self) -> list[dict]:
        with self._lock:
            self._scan()
            return list(self._fonts)

    def path(self, fid: str) -> tuple[str, str] | None:
        """-> (file path, mime type) for a font id."""
        with self._lock:
            self._scan()
            p = self._paths.get(fid)
        if not p or not os.path.isfile(p):
            return None
        return p, MIME.get(os.path.splitext(p)[1].lower(), "application/octet-stream")
