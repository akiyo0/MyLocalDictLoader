"""Sentence "big bang": split a sentence into tokens, detect dictionary phrases,
and pre-select the words a learner probably wants to look up.

Everything here is local and deterministic; the optional LLM pass (llm.py)
only refines the result.
"""

from __future__ import annotations

import re

from . import lemma

STOPWORDS = set("""
a an the and or but nor so yet for of in on at to from by with without into onto upon about above below over under
between among through during before after since until till against within along across behind beyond near off out up
down around than as if then else when while where why how what which who whom whose that this these those there here
i me my mine myself you your yours yourself yourselves he him his himself she her hers herself it its itself we us our
ours ourselves they them their theirs themselves one ones someone something anyone anything everyone everything nobody
nothing somebody anybody everybody all any both each few many more most much other others some such no not only own
same too very just also even ever still already again once always never often sometimes can could may might must shall
should will would do does did done doing be is am are was were been being have has had having get gets got let lets
make made go goes went say said see saw know knew think thought take took come came give gave tell told
yes okay ok oh well really quite rather perhaps maybe s t d ll m re ve don doesn didn isn aren wasn weren won wouldn
shouldn couldn can't don't doesn't didn't isn't aren't wasn't weren't won't wouldn't shouldn't couldn't i'm you're
he's she's it's we're they're i've you've we've they've i'd you'd he'd she'd we'd they'd i'll you'll he'll she'll
we'll they'll that's there's here's what's let's mr mrs ms dr
""".split())

# common verbs are skipped when auto-selecting single words, but they still anchor phrases ("come on")
_COMMON_VERBS = set("do does did done doing get gets got let lets make made go goes went say said see saw know knew "
                    "think thought take took come came give gave tell told be is am are was were been being "
                    "have has had having".split())
FUNCTION_WORDS = STOPWORDS - _COMMON_VERBS

_TOKEN_RE = re.compile(
    r"[A-Za-z]+(?:['’][A-Za-z]+)*(?:-[A-Za-z]+(?:['’][A-Za-z]+)*)*"   # words, don't, well-known
    r"|\d+(?:[.,:]\d+)*"                                               # numbers
    r"|[぀-ヿㇰ-ㇿ㐀-鿿豈-﫿ｦ-ﾟ]+"                   # CJK / kana runs
    r"|\s+"
    r"|.", re.S)

_OBJECT_WORDS = {"it", "him", "her", "them", "me", "us", "you", "this", "that", "these", "those", "one"}
_PLACEHOLDERS = {"sb", "sth", "sb/sth", "sth/sb", "one's", "sb's", "oneself"}


def _real_words(phrase: str) -> int:
    """Number of words that are not placeholders ("give sth" -> 1, "give sth up" -> 2)."""
    return sum(1 for w in phrase.split() if w not in _PLACEHOLDERS)


MAX_PHRASE = 5
MAX_CJK_WORD = 6


def _is_cjk(s: str) -> bool:
    return bool(re.match(r"[぀-ヿㇰ-ㇿ㐀-鿿豈-﫿ｦ-ﾟ]", s))


def tokenize(text: str, dicts) -> list[dict]:
    """-> [{"t": text, "k": "w"|"c"|"n"|"s"|"p"}] (word, cjk word, number, space, punctuation)."""
    out = []
    for m in _TOKEN_RE.finditer(text):
        t = m.group(0)
        if t[0].isascii() and t[0].isalpha():
            out.append({"t": t, "k": "w"})
        elif t[0].isdigit():
            out.append({"t": t, "k": "n"})
        elif _is_cjk(t):
            for w in _segment_cjk(t, dicts):
                out.append({"t": w, "k": "c"})
        elif t.isspace():
            out.append({"t": " ", "k": "s"})
        else:
            out.append({"t": t, "k": "p"})
    return out


def _segment_cjk(run: str, dicts) -> list[str]:
    """Forward maximum matching against the loaded dictionaries."""
    words, i = [], 0
    while i < len(run):
        cands = [run[i:i + n] for n in range(min(MAX_CJK_WORD, len(run) - i), 1, -1)]
        found = set()
        for d in dicts:
            found |= d.existing(cands)
        hit = next((c for c in cands if c in found), run[i])
        words.append(hit)
        i += len(hit)
    return words


def _first_existing(cands: list[str], dicts) -> str | None:
    if not cands:
        return None
    found = set()
    for d in dicts:
        found |= d.existing(cands)
    return next((c for c in cands if c.lower() in found), None)


def resolve_query(text: str, dicts) -> tuple[str, bool]:
    """Best dictionary headword for a surface form -> (query, found)."""
    t = text.strip().replace("’", "'")
    q = _first_existing([t.lower()] + lemma.candidates(t), dicts)
    return (q, True) if q else (t, False)


def analyze(text: str, dicts, known: set[str] | None = None) -> dict:
    tokens = tokenize(text[:2000], dicts)
    lexical = [i for i, tk in enumerate(tokens) if tk["k"] in ("w", "c")]
    units: list[dict] = []

    # --- phrases: longest dictionary match starting at each word, contiguous within a clause
    words = [i for i, tk in enumerate(tokens) if tk["k"] == "w"]
    in_phrase: set[int] = set()
    pos = 0
    while pos < len(words):
        best = None
        for n in range(min(MAX_PHRASE, len(words) - pos), 1, -1):
            span = words[pos:pos + n]
            # only spaces between the tokens (punctuation breaks a phrase)
            if any(tokens[j]["k"] not in ("s",) for j in range(span[0] + 1, span[-1]) if j not in span):
                continue
            surface = " ".join(tokens[j]["t"].lower() for j in span).replace("’", "'")
            if all(tokens[j]["t"].lower() in FUNCTION_WORDS for j in span):
                continue
            cands = [surface] + lemma.candidates(surface)[:24]
            q = _first_existing(cands, dicts)
            if q and _real_words(q) >= 2:
                best = (span, q)
                break
            # separated phrasal verb: "gave it up" -> "give up" (only the verb + particle are linked)
            inner = span[1:-1]
            if inner and all(tokens[j]["t"].lower() in _OBJECT_WORDS for j in inner):
                outer = [span[0], span[-1]]
                surface2 = " ".join(tokens[j]["t"].lower() for j in outer)
                q = _first_existing([surface2] + lemma.candidates(surface2)[:12], dicts)
                if q and _real_words(q) >= 2:
                    best = (outer, q)
                    break
        if best:
            span, q = best
            units.append({"idx": span, "text": " ".join(tokens[j]["t"] for j in span),
                          "query": q, "kind": "phrase", "found": True, "sel": True})
            in_phrase.update(span)
            pos = words.index(span[-1]) + 1
        else:
            pos += 1

    # --- single words
    word_units = []
    for i in lexical:
        tk = tokens[i]
        q, found = resolve_query(tk["t"], dicts) if tk["k"] == "w" else (tk["t"], bool(_first_existing([tk["t"]], dicts)))
        word_units.append({"idx": [i], "text": tk["t"], "query": q, "kind": "word", "found": found, "sel": False})

    # --- auto-select words a learner likely needs (not stopwords, not core vocabulary, not part of a phrase)
    first_word = words[0] if words else -1
    for u in word_units:
        i = u["idx"][0]
        t = u["text"]
        low = t.lower()
        if not u["found"] or i in in_phrase:
            continue
        if tokens[i]["k"] == "c":  # CJK: select dictionary words of 2+ characters
            u["sel"] = len(t) >= 2
            continue
        if low in STOPWORDS or u["query"].lower() in STOPWORDS or len(low) <= 2:
            continue
        if t[0].isupper() and i != first_word and not t.isupper():
            continue  # probably a proper noun
        if any(d.is_core(u["query"]) for d in dicts):
            continue
        u["sel"] = True

    units = units + word_units
    known = known or set()
    for n, u in enumerate(units):
        u["id"] = n
        u["seen"] = u["query"].lower() in known
        u["gloss"] = ""
    return {"tokens": tokens, "units": units, "translation": ""}


def is_sentence(text: str) -> bool:
    words = re.findall(r"[A-Za-z]+(?:['’][A-Za-z]+)*", text)
    if len(words) >= 3:
        return True
    cjk = re.findall(r"[぀-ヿㇰ-ㇿ㐀-鿿豈-﫿ｦ-ﾟ]", text)
    return len(cjk) >= 8 or (len(cjk) >= 4 and bool(re.search(r"[，。！？；,.!?]", text)))


def units_from_llm(tokens: list[dict], llm_units: list[dict], dicts) -> list[dict]:
    """Turn validated LLM units into page units, mapping each lemma onto a real dictionary headword."""
    units = []
    for n, u in enumerate(llm_units):
        surface = " ".join(tokens[i]["t"] for i in u["idx"])
        q, found = resolve_query(u["lemma"], dicts)  # the model's lemma, if a dictionary has it
        if not found:
            q, found = resolve_query(surface, dicts)
        units.append({"id": n, "idx": u["idx"], "text": surface, "query": q, "found": found, "sel": u["sel"],
                      "kind": "phrase" if len(u["idx"]) > 1 or " " in u["lemma"] else "word",
                      "gloss": u["gloss"], "seen": False})
    return units
