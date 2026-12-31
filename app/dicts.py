"""Dictionary discovery, lookup and resource resolution."""

from __future__ import annotations

import hashlib
import logging
import os
import re
import threading
import weakref
from urllib.parse import quote

from .mdict import MDictFile

log = logging.getLogger("mydict.dicts")

SKIP_DIRS = {"@eadir", ".git", "__pycache__", "#recycle"}
MAX_LINK_DEPTH = 5


def _natural_mdd_key(stem: str, fname: str):
    # "x.mdd" -> 0, "x.1.mdd" -> 1, "x.2.mdd" -> 2 ...
    middle = fname[len(stem):-4].strip(".")
    return int(middle) if middle.isdigit() else (0 if not middle else 999)


class Dictionary:
    def __init__(self, dict_root: str, mdx_path: str, index_dir: str, name: str):
        rel = os.path.relpath(mdx_path, dict_root).replace("\\", "/")
        self.rel = rel
        self.id = hashlib.sha1(rel.encode("utf-8")).hexdigest()[:10]
        self.name = name
        self.folder = os.path.dirname(mdx_path)
        self.stem = os.path.basename(mdx_path)[:-4]
        self.mdx = MDictFile(mdx_path, index_dir)
        self.status = "pending"  # pending | indexing | ready | error
        self.error = ""
        try:
            mdds = [f for f in os.listdir(self.folder)
                    if f.lower().endswith(".mdd") and f.lower().startswith(self.stem.lower() + ".")]
        except OSError as e:
            mdds = []
            self.status, self.error = "error", str(e)
        mdds.sort(key=lambda f: _natural_mdd_key(self.stem, f))
        self.mdds = [MDictFile(os.path.join(self.folder, f), index_dir) for f in mdds]
        self.audio_only = False
        self.loose: dict[str, str] = {}
        self.css_files: list[str] = []

    # ------------------------------------------------------------------
    def open(self) -> None:
        if self.status == "error":
            return
        self.status = "indexing"
        try:
            self.mdx.open()
            for m in self.mdds:
                m.open()
            self._scan_loose()
            self.audio_only = self._detect_audio_only()
            self.status = "ready"
        except Exception as e:  # keep the app alive if one dictionary is broken
            log.exception("failed to open %s", self.rel)
            self.close()
            self.status = "error"
            self.error = str(e) or e.__class__.__name__

    def close(self) -> None:
        self.mdx.close()
        for m in self.mdds:
            m.close()

    @property
    def ready(self) -> bool:
        return self.status == "ready"

    def _scan_loose(self) -> None:
        loose = {}
        for root, dirs, files in os.walk(self.folder):
            dirs[:] = [d for d in dirs if d.lower() not in SKIP_DIRS]
            depth = os.path.relpath(root, self.folder).count(os.sep)
            if depth > 3:
                continue
            for f in files:
                low = f.lower()
                if low.endswith((".mdx", ".mdd")):
                    continue
                full = os.path.join(root, f)
                relp = os.path.relpath(full, self.folder).replace("\\", "/").lower()
                loose[relp] = full
        self.loose = loose
        # the "<dict name>.css" next to the .mdx is applied automatically (MDict convention)
        auto = (self.stem + ".css").lower()
        self.css_files = [auto] if auto in loose or self._mdd_has(auto) else []

    def _mdd_has(self, path: str) -> bool:
        return any(m.find(path) for m in self.mdds)

    def _detect_audio_only(self) -> bool:
        """Pronunciation-only dictionaries have tiny text entries full of sound:// links."""
        rows = self.mdx._query("SELECT start, end FROM entries WHERE id % ? = 0 LIMIT 30",
                               (max(1, self.mdx.num_entries // 30),))
        if not rows:
            return False
        text_len, sounds = 0, 0
        for s, e in rows:
            h = self.mdx.read_text(s, e)
            sounds += h.count("sound://")
            text_len += len(re.sub(r"<[^>]+>", "", h).strip())
        return sounds >= len(rows) and text_len / len(rows) < 120

    # ------------------------------------------------------------------
    def has(self, word: str) -> bool:
        return self.ready and self.mdx.has(word)

    def existing(self, words: list[str]) -> set[str]:
        return self.mdx.existing(words) if self.ready else set()

    def is_core(self, word: str) -> bool:
        """Oxford-style dictionaries flag the most common words with core="y" (the ★ mark)."""
        if not self.ready:
            return False
        for _, s, e in self.mdx.find(word)[:2]:
            head = self.mdx.read_text(s, min(e, s + 700))
            if 'core="y"' in head:
                return True
        return False

    def lookup(self, word: str, loose: bool = False) -> list[tuple[str, str]]:
        """-> [(headword, raw html)], following @@@LINK redirects."""
        if not self.ready:
            return []
        out: list[tuple[str, str]] = []
        seen_html: set[str] = set()
        self._collect(word, loose, out, seen_html, set(), 0)
        return out

    def _collect(self, word, loose, out, seen_html, visited, depth):
        if depth > MAX_LINK_DEPTH or word.lower() in visited:
            return
        visited.add(word.lower())
        for key, s, e in self.mdx.find(word, loose=loose):
            text = self.mdx.read_text(s, e).strip()
            if text.startswith("@@@LINK="):
                target = text[8:].strip().splitlines()[0].strip() if text[8:].strip() else ""
                if target:
                    self._collect(target, False, out, seen_html, visited, depth + 1)
                continue
            if text and text not in seen_html:
                seen_html.add(text)
                out.append((key.strip(), text))

    def prefix(self, p: str, limit: int) -> list[str]:
        return self.mdx.prefix(p, limit) if self.ready else []

    # ------------------------------------------------------------------
    def resource(self, path: str) -> bytes | None:
        p = path.replace("\\", "/").lstrip("/")
        if not p or ".." in p.split("/"):
            return None
        full = self.loose.get(p.lower())
        if full and os.path.isfile(full) and not os.path.islink(full):
            with open(full, "rb") as f:
                return f.read()
        for m in self.mdds:
            hit = m.find(p)
            if hit:
                _, s, e = hit[0]
                return m.read(s, e)
        return None

    def res_url(self, path: str) -> str:
        return f"/api/res/{self.id}/" + quote(path.replace("\\", "/").lstrip("/"), safe="/")

    # ------------------------------------------------------------------
    _ATTR_RE = re.compile(r"""(\b(?:src|href)\s*=\s*)(?:"([^"]*)"|'([^']*)'|([^\s>"']+))""", re.I)
    _RES_EXT = re.compile(r"\.(css|js|png|jpe?g|gif|svg|webp|bmp|ico|woff2?|ttf|otf|mp3|wav|ogg|spx)$", re.I)
    _SCHEME = ("http:", "https:", "data:", "entry:", "sound:", "bword:", "#", "javascript:", "mailto:", "//", "/api/")

    def rewrite_html(self, html: str) -> str:
        def fix(m):
            prefix = m.group(1)
            val = m.group(2) if m.group(2) is not None else (m.group(3) if m.group(3) is not None else m.group(4))
            v = val.strip()
            low = v.lower()
            if not v or low.startswith(self._SCHEME):
                return m.group(0)
            if low.startswith("file://"):
                v = v[7:]
            if prefix.lower().startswith("href") and not self._RES_EXT.search(low.split("?")[0]):
                return m.group(0)
            return f'{prefix}"{self.res_url(v)}"'
        return self._ATTR_RE.sub(fix, html)

    _CSS_URL_RE = re.compile(r"""url\(\s*(['"]?)(/[^'")]+)\1\s*\)""", re.I)

    def rewrite_css(self, css: str) -> str:
        return self._CSS_URL_RE.sub(lambda m: f'url("{self.res_url(m.group(2))}")', css)

    def info(self) -> dict:
        return {
            "id": self.id, "name": self.name, "file": self.rel, "status": self.status, "error": self.error,
            "entries": self.mdx.num_entries, "resources": len(self.mdds), "audio_only": self.audio_only,
            "title": self.mdx.header.get("Title", ""),
        }


# ----------------------------------------------------------------------
# registry
# ----------------------------------------------------------------------

class Registry:
    """All dictionaries found under the dictionary folder.  Loading runs in a background thread."""

    def __init__(self, dict_dir: str, index_dir: str):
        self.dict_dir = dict_dir
        self.index_dir = index_dir
        self.dicts: dict[str, Dictionary] = {}  # replaced atomically, never mutated in place
        self._lock = threading.Condition()
        self._closed = False
        self._retired: weakref.WeakSet[Dictionary] = weakref.WeakSet()
        self._loading = False
        self._rescan = False

    def discover(self) -> list[Dictionary]:
        if not os.path.isdir(self.dict_dir):
            log.warning("dictionary dir %s does not exist", self.dict_dir)
            return []
        per_folder: dict[str, list[str]] = {}

        def onerror(e: OSError):
            log.warning("cannot scan %s: %s", getattr(e, "filename", "?"), e)

        for root, dirs, files in os.walk(self.dict_dir, onerror=onerror):
            dirs[:] = sorted(d for d in dirs if d.lower() not in SKIP_DIRS and not d.startswith("."))
            for f in sorted(files):
                if f.lower().endswith(".mdx") and not f.startswith("."):
                    per_folder.setdefault(root, []).append(os.path.join(root, f))
        found = []
        for folder, mdxs in per_folder.items():
            for p in mdxs:
                own_folder = len(mdxs) == 1 and os.path.abspath(folder) != os.path.abspath(self.dict_dir)
                name = os.path.basename(folder) if own_folder else os.path.basename(p)[:-4]
                found.append(Dictionary(self.dict_dir, p, self.index_dir, name))
        return found

    def _reserve(self) -> bool:
        with self._lock:
            if self._closed:
                return False
            if self._loading:
                self._rescan = True
                return False
            self._loading = True
            return True

    def load(self) -> None:
        if self._reserve():
            self._scan()

    def load_async(self) -> None:
        # Reserve synchronously so the first status poll cannot miss the scan.
        if self._reserve():
            try:
                threading.Thread(target=self._scan, name="dict-loader", daemon=True).start()
            except RuntimeError:
                with self._lock:
                    self._loading = False
                    self._lock.notify_all()
                raise

    def _scan(self) -> None:
        while True:
            try:
                self._load_once()
            except Exception:
                log.exception("dictionary scan failed")
            with self._lock:
                if self._rescan and not self._closed:
                    self._rescan = False
                    continue
                self._loading = False
                self._lock.notify_all()
                return

    def _load_once(self) -> None:
        previous = self.dicts
        candidates = self.discover()
        # Publish pending entries on first start. During rescans keep serving the old generation.
        if not previous:
            self.dicts = {d.id: d for d in candidates}
        new = {}
        for candidate in candidates:
            candidate.open()  # unchanged files reuse their versioned SQLite indexes
            old = previous.get(candidate.id)
            if not candidate.ready and old and old.ready:
                old.error = candidate.error
                new[old.id] = old
            else:
                new[candidate.id] = candidate
        self.dicts = new
        for did, old in previous.items():
            if new.get(did) is not old:
                self._retired.add(old)
                # A lookup holds its Dictionary until rendering completes. Do not close under it.
                for file in (old.mdx, *old.mdds):
                    weakref.finalize(old, file.close)

    @property
    def loading(self) -> bool:
        with self._lock:
            return self._loading

    def get(self, did: str) -> Dictionary | None:
        return self.dicts.get(did)

    def close(self) -> None:
        with self._lock:
            self._closed = True
            self._lock.wait_for(lambda: not self._loading)
        for d in [*self.dicts.values(), *self._retired]:
            d.close()
