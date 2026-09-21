"""Word lookup across dictionaries: exact / loose match, base forms, suggestions, pronunciation.

Pure functions over lists of dictionaries - no web framework or database here.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from . import lemma, sounds
from .dicts import Dictionary

MAX_QUERY = 120
_SPACE_RE = re.compile(r"\s+")

Results = list  # [(Dictionary, [(key, html)])]


def clean_query(q: str) -> str:
    q = _SPACE_RE.sub(" ", (q or "").replace("　", " ")).strip()
    return q.strip("\"'“”‘’.,;:!?()[]{}<>").strip()[:MAX_QUERY]


def search(q: str, dicts: list[Dictionary], loose_fallback: bool = True) -> Results:
    results = [(d, e) for d in dicts if (e := d.lookup(q))]
    if not results and loose_fallback:  # "co-operate" -> "cooperate", "come-on" -> "come on"
        results = [(d, e) for d in dicts if (e := d.lookup(q, loose=True))]
    return results


def found_lemmas(q: str, dicts: list[Dictionary], limit: int = 5) -> list[str]:
    """Base-form candidates that really exist in at least one dictionary, most likely first."""
    ql = q.lower()
    cands = [c for c in lemma.candidates(q) if c != ql]
    if not cands:
        return []
    found: set[str] = set()
    for d in dicts:
        found |= d.existing(cands)
    return [c for c in cands if c in found][:limit]


@dataclass
class Resolution:
    headword: str
    redirected_from: str | None
    results: Results
    lemmas: list[str] = field(default_factory=list)


def resolve(q: str, selected: list[Dictionary], all_ready: list[Dictionary], prefer_lemma: bool = False) -> Resolution:
    """Find what to show for a query: the word itself, or its base form when only that exists."""
    lemmas = found_lemmas(q, all_ready)
    headword, redirected_from, results = q, None, []
    if prefer_lemma and lemmas:
        results = search(lemmas[0], selected, loose_fallback=False)
        if results:
            headword, redirected_from = lemmas[0], q
    if not results:
        results = search(q, selected)
    if not results:
        for cand in lemmas:
            results = search(cand, selected, loose_fallback=False)
            if results:
                headword, redirected_from = cand, q
                break
    # keep the dictionary's capitalisation ("English", "UN") when it only differs by case
    for _, entries in results:
        if entries[0][0].lower() == headword.lower():
            headword = entries[0][0]
            break
    return Resolution(headword, redirected_from, results, [l for l in lemmas if l.lower() != headword.lower()])


def suggestions_for_missing(q: str, dicts: list[Dictionary], limit: int = 20) -> list[str]:
    seen, out = set(), []
    for probe in (q, q[:max(3, len(q) - 2)]):
        for d in dicts:
            for w in d.prefix(probe, 8):
                if w.lower() not in seen:
                    seen.add(w.lower())
                    out.append(w)
        if out:
            break
    return out[:limit]


def prefix_suggest(q: str, dicts: list[Dictionary], limit: int = 12) -> list[str]:
    seen, out = set(), []
    for d in dicts:
        for w in d.prefix(q, limit):
            if w.lower() not in seen:
                seen.add(w.lower())
                out.append(w)
    out.sort(key=lambda w: (w.lower() != q.lower(), len(w), w.lower()))
    return out[:limit]


def pronunciations(results: Results) -> dict[str, str]:
    """{"uk": url, "us": url} - pronunciation dictionaries first, then any entry with sound links."""
    pron: dict[str, str] = {}
    for d, entries in sorted(results, key=lambda r: not r[0].audio_only):
        for _, h in entries:
            for k, p in sounds.pick_sounds(h).items():
                pron.setdefault(k, sounds.audio_url(d.id, p))
        if len(pron) == 2:
            break
    return pron


def serialize_results(results: Results) -> list[dict]:
    return [{
        "dict": d.id,
        "name": d.name,
        "audio_only": d.audio_only,
        "css": [d.res_url(c) for c in d.css_files],
        "entries": [{"key": k, "html": d.rewrite_html(h)} for k, h in entries],
    } for d, entries in results]
