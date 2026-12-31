"""Application database: lookup history (word book), dictionary groups, settings."""

from __future__ import annotations

import copy
import json
import sqlite3
import threading
import time
from contextlib import contextmanager

DEFAULT_SETTINGS: dict = {
    "dict_order": [],          # dictionary ids in display order
    "dict_disabled": [],       # ids hidden everywhere
    "prefer_lemma": False,     # jump straight to the base form when the query is an inflection
    "record_history": True,
    "pron_accent": "uk",       # uk | us   (accent used for Anki audio)
    "llm": {
        "provider": "anthropic",   # anthropic | openai (any OpenAI-compatible endpoint)
        "base_url": "",
        "api_key": "",
        "model": "claude-opus-5",
        "auto": False,             # run AI analysis automatically on the sentence page
    },
    "anki": {
        "url": "http://127.0.0.1:8765",
        "deck": "MyDict",
        "model": "",
        "front_field": "",
        "back_field": "",
        "back_dict": "auto",
        "include_css": True,
        "include_audio": True,
        "tags": "mydict",
    },
}

_CHOICES = {"pron_accent": ("uk", "us"), "llm.provider": ("anthropic", "openai")}

SCHEMA_VERSION = 1
_SCHEMA = """
CREATE TABLE IF NOT EXISTS words (
    word TEXT PRIMARY KEY,
    count INTEGER NOT NULL DEFAULT 0,
    first_at INTEGER NOT NULL,
    last_at INTEGER NOT NULL,
    forms TEXT NOT NULL DEFAULT '[]',
    dicts TEXT NOT NULL DEFAULT '[]',
    anki_at INTEGER
);
CREATE INDEX IF NOT EXISTS ix_words_last ON words(last_at);
CREATE TABLE IF NOT EXISTS groups (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    dicts TEXT NOT NULL DEFAULT '[]',
    pos INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS settings (k TEXT PRIMARY KEY, v TEXT NOT NULL);
"""


def _now() -> int:
    return int(time.time())


def _coerce(value, default, path: str):
    """Validate a settings value against the type of its default; raises ValueError."""
    if isinstance(default, bool):
        if not isinstance(value, bool):
            raise ValueError(path)
        return value
    if isinstance(default, str):
        if not isinstance(value, str):
            raise ValueError(path)
        value = value.strip()[:500]
        if path in _CHOICES and value not in _CHOICES[path]:
            raise ValueError(path)
        return value
    if isinstance(default, list):
        if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
            raise ValueError(path)
        return value[:1000]
    raise ValueError(path)


def _loads(text: str, fallback):
    try:
        return json.loads(text)
    except (ValueError, TypeError):
        return fallback


class Store:
    def __init__(self, path: str):
        self._db = sqlite3.connect(path, check_same_thread=False, isolation_level=None, timeout=10)
        self._lock = threading.RLock()
        self._settings_cache: dict | None = None
        with self._lock:
            self._db.execute("PRAGMA journal_mode=WAL")
            self._db.execute("PRAGMA synchronous=NORMAL")
            self._db.execute("PRAGMA busy_timeout=5000")
            self._db.executescript(_SCHEMA)
            if self._db.execute("PRAGMA user_version").fetchone()[0] < SCHEMA_VERSION:
                self._db.execute(f"PRAGMA user_version={SCHEMA_VERSION}")

    def close(self):
        with self._lock:
            self._db.close()

    def _exec(self, sql, args=()):
        with self._lock:
            return self._db.execute(sql, args).fetchall()

    @contextmanager
    def _tx(self):
        """Serialised write transaction; always rolled back on error so the connection stays usable."""
        with self._lock:
            self._db.execute("BEGIN IMMEDIATE")
            try:
                yield self._db
            except BaseException:
                self._db.execute("ROLLBACK")
                raise
            self._db.execute("COMMIT")

    # ---------------- settings --------------------------------------
    def settings(self) -> dict:
        with self._lock:
            if self._settings_cache is None:
                out = copy.deepcopy(DEFAULT_SETTINGS)
                for k, v in self._db.execute("SELECT k, v FROM settings").fetchall():
                    if k not in out:
                        continue
                    val = _loads(v, None)
                    try:
                        if isinstance(out[k], dict) and isinstance(val, dict):
                            for kk, vv in val.items():
                                if kk in out[k]:
                                    out[k][kk] = _coerce(vv, DEFAULT_SETTINGS[k][kk], f"{k}.{kk}")
                        else:
                            out[k] = _coerce(val, DEFAULT_SETTINGS[k], k)
                    except ValueError:
                        continue  # ignore a corrupt stored value, keep the default
                self._settings_cache = out
            return copy.deepcopy(self._settings_cache)

    def update_settings(self, patch: dict) -> dict:
        """Merge a partial update.  Unknown keys and values of the wrong type are ignored."""
        with self._lock:
            return self._merge_settings(patch)

    def _merge_settings(self, patch: dict) -> dict:
        cur = self.settings()
        previous = cur["llm"].copy()
        changed = {}
        for k, v in (patch or {}).items():
            if k not in DEFAULT_SETTINGS:
                continue
            default = DEFAULT_SETTINGS[k]
            if isinstance(default, dict):
                if not isinstance(v, dict):
                    continue
                for kk, vv in v.items():
                    if kk not in default:
                        continue
                    try:
                        cur[k][kk] = _coerce(vv, default[kk], f"{k}.{kk}")
                        changed[k] = cur[k]
                    except ValueError:
                        continue
            else:
                try:
                    cur[k] = changed[k] = _coerce(v, default, k)
                except ValueError:
                    continue
        model = cur["llm"]
        if any(model[k] != previous[k] for k in ("provider", "base_url")):
            # A target change must never forward existing credentials or automatically send text.
            if model["api_key"] == previous["api_key"]:
                model["api_key"] = ""
            model["auto"] = False
        if changed:
            with self._tx() as db:
                for k, v in changed.items():
                    db.execute("INSERT OR REPLACE INTO settings VALUES (?, ?)", (k, json.dumps(v, ensure_ascii=False)))
            self._settings_cache = None
        return self.settings()

    # ---------------- groups ----------------------------------------
    def groups(self) -> list[dict]:
        rows = self._exec("SELECT id, name, dicts FROM groups ORDER BY pos, id")
        return [{"id": r[0], "name": r[1], "dicts": _loads(r[2], [])} for r in rows]

    def save_group(self, gid: int | None, name: str, dicts: list[str]) -> int | None:
        with self._tx() as db:
            if gid is not None:
                cur = db.execute("UPDATE groups SET name=?, dicts=? WHERE id=?", (name, json.dumps(dicts), gid))
                return gid if cur.rowcount else None
            pos = db.execute("SELECT COALESCE(MAX(pos), 0) + 1 FROM groups").fetchone()[0]
            cur = db.execute("INSERT INTO groups (name, dicts, pos) VALUES (?, ?, ?)", (name, json.dumps(dicts), pos))
            return cur.lastrowid

    def delete_group(self, gid: int) -> None:
        with self._tx() as db:
            db.execute("DELETE FROM groups WHERE id=?", (gid,))

    def reorder_groups(self, ids: list[int]) -> None:
        with self._tx() as db:
            for i, gid in enumerate(ids):
                db.execute("UPDATE groups SET pos=? WHERE id=?", (i, gid))

    # ---------------- word book -------------------------------------
    def record(self, word: str, form: str | None, dict_ids: list[str]) -> None:
        self.record_many([(word, form, dict_ids)])

    def record_many(self, records: list[tuple[str, str | None, list[str]]]) -> None:
        """Commit one selection together. Callers resolve dictionary lookups before taking the lock."""
        if not records:
            return
        now = _now()
        with self._tx() as db:
            for word, form, dict_ids in records:
                word = word.strip()
                if word:
                    self._record(db, now, word, form, dict_ids)

    @staticmethod
    def _record(db, now, word, form, dict_ids):
        row = db.execute("SELECT forms, dicts FROM words WHERE word=?", (word,)).fetchone()
        if row is None:
            forms = [form] if form and form != word else []
            db.execute(
                "INSERT INTO words (word, count, first_at, last_at, forms, dicts) VALUES (?, 1, ?, ?, ?, ?)",
                (word, now, now, json.dumps(forms, ensure_ascii=False), json.dumps(dict_ids)))
            return
        forms = _loads(row[0], [])
        if form and form != word and form not in forms:
            forms.append(form)
        dicts = _loads(row[1], [])
        dicts += [d for d in dict_ids if d not in dicts]
        db.execute("UPDATE words SET count=count+1, last_at=?, forms=?, dicts=? WHERE word=?",
                   (now, json.dumps(forms[-10:], ensure_ascii=False), json.dumps(dicts), word))

    _ORDERS = {
        "recent": "last_at DESC",
        "count": "count DESC, last_at DESC",
        "alpha": "word COLLATE NOCASE ASC",
        "first": "first_at DESC",
    }

    def words(self, q: str = "", sort: str = "recent", status: str = "all",
              limit: int = 200, offset: int = 0) -> tuple[int, list[dict]]:
        where, args = [], []
        if q:
            esc = q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
            where.append("word LIKE ? ESCAPE '\\'")
            args.append(f"%{esc}%")
        if status == "pending":
            where.append("anki_at IS NULL")
        elif status == "done":
            where.append("anki_at IS NOT NULL")
        w = ("WHERE " + " AND ".join(where)) if where else ""
        order = self._ORDERS.get(sort, self._ORDERS["recent"])
        limit = max(1, min(int(limit), 10000))
        offset = max(0, int(offset))
        with self._lock:
            total = self._db.execute(f"SELECT COUNT(*) FROM words {w}", args).fetchone()[0]
            rows = self._db.execute(
                f"SELECT word, count, first_at, last_at, forms, dicts, anki_at FROM words {w} "
                f"ORDER BY {order} LIMIT ? OFFSET ?", args + [limit, offset]).fetchall()
        return total, [{
            "word": r[0], "count": r[1], "first_at": r[2], "last_at": r[3],
            "forms": _loads(r[4], []), "dicts": _loads(r[5], []), "anki_at": r[6],
        } for r in rows]

    def known(self, words: list[str]) -> set[str]:
        """Which of the words (case-insensitive) are already in the word book."""
        ws = list({w.lower() for w in words if w})
        out: set[str] = set()
        for i in range(0, len(ws), 500):
            chunk = ws[i:i + 500]
            q = "SELECT lower(word) FROM words WHERE lower(word) IN (%s)" % ",".join("?" * len(chunk))
            out.update(r[0] for r in self._exec(q, chunk))
        return out

    def recent(self, limit: int = 20) -> list[str]:
        limit = max(1, min(int(limit), 200))
        return [r[0] for r in self._exec("SELECT word FROM words ORDER BY last_at DESC LIMIT ?", (limit,))]

    def stats(self) -> dict:
        r = self._exec("SELECT COUNT(*), COALESCE(SUM(count),0), COUNT(anki_at) FROM words")[0]
        return {"words": r[0], "lookups": r[1], "exported": r[2]}

    def mark_anki(self, words: list[str], done: bool) -> None:
        val = _now() if done else None
        with self._tx() as db:
            db.executemany("UPDATE words SET anki_at=? WHERE word=?", [(val, w) for w in words])

    def delete_words(self, words: list[str]) -> None:
        with self._tx() as db:
            db.executemany("DELETE FROM words WHERE word=?", [(w,) for w in words])
