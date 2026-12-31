"""Build Anki cards (and the Anki text-import file) from dictionary entries."""

from __future__ import annotations

import html as html_lib
import re
import time

from . import content, lookup
from .dicts import Dictionary

MAX_CARDS = 2000

_SCRIPT_RE = re.compile(r"<script\b[^>]*>.*?</script>", re.I | re.S)
_LINK_TAG_RE = re.compile(r"<link\b[^>]*>", re.I)
_LINK_HREF_RE = re.compile(r"""<link\b[^>]*href\s*=\s*["']?([^"'\s>]+\.css)""", re.I)
_SOUND_A_RE = re.compile(r"""<a\b[^>]*href\s*=\s*["']sound://[^>]*>.*?</a>""", re.I | re.S)
_IMG_RE = re.compile(r"<img\b[^>]*>", re.I)
_ENTRY_A_RE = re.compile(r"""<a\b[^>]*href\s*=\s*["'](?:entry|bword)://[^"']*["'][^>]*>(.*?)</a>""", re.I | re.S)
_WS_RE = re.compile(r">\s+<")


def scope_css(css: str, scope: str) -> str:
    """Prefix every selector with ``scope`` so dictionary styles only affect the card body."""
    css = re.sub(r"/\*.*?\*/", "", css, flags=re.S)
    out = []
    i, n = 0, len(css)
    while i < n:
        brace = css.find("{", i)
        if brace < 0:
            break
        head = css[i:brace].strip()
        depth, j = 1, brace + 1
        while j < n and depth:
            if css[j] == "{":
                depth += 1
            elif css[j] == "}":
                depth -= 1
            j += 1
        body = css[brace + 1:j - 1]
        if head.startswith("@media") or head.startswith("@supports"):
            out.append(f"{head}{{{scope_css(body, scope)}}}")
        elif head.startswith("@"):
            if not head.startswith("@import") and not head.startswith("@charset"):
                out.append(f"{head}{{{body}}}")
        elif head:
            sels = []
            for sel in head.split(","):
                sel = re.sub(r"^(html|body)\b", "", sel.strip()).strip()
                sels.append(f"{scope} {sel}" if sel else scope)
            out.append(f"{', '.join(sels)}{{{body}}}")
        i = j
    return "\n".join(out)


def clean_entry(html: str) -> str:
    html = _SCRIPT_RE.sub("", html)
    html = _LINK_TAG_RE.sub("", html)
    html = _SOUND_A_RE.sub("", html)
    html = _IMG_RE.sub("", html)
    html = _ENTRY_A_RE.sub(r"<u>\1</u>", html)
    html = _WS_RE.sub("> <", html)
    return content.card_html(html.strip())


def entry_css(d: Dictionary, raw_entries: list[str]) -> str:
    names = list(d.css_files)
    for h in raw_entries:
        for href in _LINK_HREF_RE.findall(h):
            if href.lower() not in (x.lower() for x in names):
                names.append(href)
    seen, parts = set(), []
    for name in names:
        data = d.resource(name)
        if not data:
            continue
        text = data.decode("utf-8", "ignore")
        if text not in seen:
            seen.add(text)
            parts.append(text)
    return "\n".join(parts)


def build_back(d: Dictionary, entries: list[tuple[str, str]], include_css: bool) -> str:
    raws = [h for _, h in entries]
    body = '<hr class="mdx-sep">'.join(clean_entry(h) for h in raws)
    if not html_lib.unescape(re.sub(r"<[^>]+>", "", body)).strip():
        return ""
    scope = f"mdx-{d.id}"
    html = f'<div class="mdx-card {scope}">{body}</div>'
    if include_css:
        css = entry_css(d, raws)
        if css:
            # Cards must be self-contained. Never let stylesheet text close the style element.
            css = scope_css(css, "." + scope)
            if not re.search(r"url\s*\(|@import|image-set\s*\(|[<\\\\]", css, re.I):
                html = f"<style>{css}</style>{html}"
    return html


def _find_sound(word: str, results: lookup.Results, accent: str) -> dict | None:
    pronunciations = lookup.pronunciations(results)
    if not pronunciations:
        return None
    actual = accent if accent in pronunciations else next(iter(pronunciations))
    safe = re.sub(r"[^\w.-]+", "_", word)[:60]
    return {"url": pronunciations[actual], "filename": f"mydict_{safe}_{actual}.mp3"}


def make_cards(words: list[str], dicts: list[Dictionary], back_dict: str = "auto",
               include_css: bool = True, accent: str = "uk") -> list[dict]:
    cards = []
    for word in words[:MAX_CARDS]:
        # Keep the original front (including old word-book spellings), resolve back and sound together.
        matches = lookup.resolve(word, dicts).results
        ordered = sorted(matches, key=lambda pair: (pair[0].id != back_dict, pair[0].audio_only))
        back, source = "", None
        for dictionary, entries in ordered:
            # audio_only is a heuristic. A short definition may still remain after removing links.
            back = build_back(dictionary, entries, include_css)
            if back:
                source = dictionary.name
                break
        cards.append({"word": word, "front": word, "back": back, "source": source,
                      "audio": _find_sound(word, matches, accent)})
    return cards


def export_text(cards: list[dict]) -> tuple[str, str]:
    """Anki "Import File" format -> (file name, content)."""
    lines = ["#separator:tab", "#html:true", "#columns:Front\tBack", "#tags:mydict"]
    for c in cards:
        if not c["back"]:
            continue
        front = re.sub(r"[\t\r\n]+", " ", html_lib.escape(c["front"]))
        back = re.sub(r"[\t\r\n]+", " ", c["back"])
        lines.append(f"{front}\t{back}")
    return time.strftime("mydict-anki-%Y%m%d-%H%M.txt"), "\n".join(lines) + "\n"
