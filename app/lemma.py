"""Lightweight English lemmatizer (no external data files).

``candidates(word)`` returns possible base forms, most likely first.  The
caller verifies them against the loaded dictionaries, so over-generation is
harmless and keeps the rules simple and predictable.
"""

from __future__ import annotations

import itertools
import re

# past / past participle -> base
_IRREGULAR_VERBS = """
arise arose arisen|awake awoke awoken|be was were been being am is are|bear bore borne born|beat beat beaten|
become became become|begin began begun|bend bent bent|bet bet bet|bid bade bidden|bind bound bound|bite bit bitten|
bleed bled bled|blow blew blown|break broke broken|breed bred bred|bring brought brought|broadcast broadcast|
build built built|burn burnt burned|burst burst|buy bought bought|cast cast|catch caught caught|choose chose chosen|
cling clung clung|come came come|cost cost|creep crept crept|cut cut|deal dealt dealt|dig dug dug|dive dove dived|
do did done does doing|draw drew drawn|dream dreamt dreamed|drink drank drunk|drive drove driven|dwell dwelt|
eat ate eaten|fall fell fallen|feed fed fed|feel felt felt|fight fought fought|find found found|flee fled fled|
fling flung flung|fly flew flown flies|forbid forbade forbidden|forecast forecast|foresee foresaw foreseen|
forget forgot forgotten|forgive forgave forgiven|freeze froze frozen|get got gotten|give gave given|go went gone goes|
grind ground ground|grow grew grown|hang hung hanged|have had has having|hear heard heard|hide hid hidden|hit hit|
hold held held|hurt hurt|keep kept kept|kneel knelt knelt|know knew known|lay laid laid|lead led led|lean leant|
leap leapt leapt|learn learnt learnt|leave left left|lend lent lent|let let|lie lay lain lying|light lit lit|
lose lost lost|make made made|mean meant meant|meet met met|mislead misled|mistake mistook mistaken|
misunderstand misunderstood|overcome overcame overcome|overtake overtook overtaken|pay paid paid|prove proven|
put put|quit quit|read read|rid rid|ride rode ridden|ring rang rung|rise rose risen|run ran run|saw sawn|say said said|
see saw seen|seek sought sought|sell sold sold|send sent sent|set set|sew sewn|shake shook shaken|shed shed|
shine shone shone|shoot shot shot|show showed shown|shrink shrank shrunk|shut shut|sing sang sung|sink sank sunk|
sit sat sat|slay slew slain|sleep slept slept|slide slid slid|sling slung|slit slit|smell smelt|sow sown|
speak spoke spoken|speed sped sped|spell spelt|spend spent spent|spill spilt|spin spun spun|spit spat spat|
split split|spoil spoilt|spread spread|spring sprang sprung|stand stood stood|steal stole stolen|stick stuck stuck|
sting stung stung|stink stank stunk|stride strode stridden|strike struck struck stricken|string strung|
strive strove striven|swear swore sworn|sweep swept swept|swell swelled swollen|swim swam swum|swing swung swung|
take took taken|teach taught taught|tear tore torn|tell told told|think thought thought|throw threw thrown|
thrust thrust|tread trod trodden|undergo underwent undergone|understand understood understood|
undertake undertook undertaken|undo undid undone|upset upset|wake woke woken|wear wore worn|weave wove woven|
weep wept wept|win won won|wind wound wound|withdraw withdrew withdrawn|withhold withheld|withstand withstood|
wring wrung wrung|write wrote written|can could|will would|shall should|may might|must must
"""

_IRREGULAR_OTHER = {
    # nouns
    "children": "child", "men": "man", "women": "woman", "feet": "foot", "teeth": "tooth",
    "geese": "goose", "mice": "mouse", "lice": "louse", "people": "person", "oxen": "ox",
    "data": "datum", "criteria": "criterion", "phenomena": "phenomenon", "analyses": "analysis",
    "crises": "crisis", "theses": "thesis", "hypotheses": "hypothesis", "diagnoses": "diagnosis",
    "cacti": "cactus", "fungi": "fungus", "nuclei": "nucleus", "stimuli": "stimulus",
    "radii": "radius", "syllabi": "syllabus", "indices": "index", "appendices": "appendix",
    "matrices": "matrix", "vertices": "vertex", "media": "medium", "bacteria": "bacterium",
    "curricula": "curriculum", "wives": "wife", "knives": "knife", "lives": "life",
    "leaves": "leaf", "halves": "half", "selves": "self", "wolves": "wolf", "shelves": "shelf",
    "thieves": "thief", "loaves": "loaf", "calves": "calf", "elves": "elf",
    "dice": "die", "pence": "penny",
    # adjectives / adverbs
    "better": "good", "best": "good", "worse": "bad", "worst": "bad", "more": "many",
    "most": "many", "less": "little", "least": "little", "further": "far", "furthest": "far",
    "farther": "far", "farthest": "far", "elder": "old", "eldest": "old",
}

# only used inside phrases: "give him up" -> "give sb up"
_PHRASE_SUBST = {
    "me": ["sb"], "him": ["sb"], "her": ["sb", "one's"], "us": ["sb"], "them": ["sb"],
    "you": ["sb"], "someone": ["sb"], "somebody": ["sb"], "something": ["sth"],
    "it": ["sth"], "this": ["sth"], "that": ["sth"],
    "my": ["one's"], "your": ["one's"], "his": ["one's"], "our": ["one's"], "their": ["one's"],
}

_IRREGULAR: dict[str, list[str]] = {}
for _grp in _IRREGULAR_VERBS.replace("\n", "").split("|"):
    _forms = _grp.split()
    if not _forms:
        continue
    _base = _forms[0]
    for _f in _forms[1:]:
        if _f != _base:
            _IRREGULAR.setdefault(_f, []).append(_base)
for _k, _v in _IRREGULAR_OTHER.items():
    _IRREGULAR.setdefault(_k, []).append(_v)

_VOWELS = set("aeiou")
_WORD_RE = re.compile(r"^[a-z][a-z'\-]*$")


def _add(out: list[str], w: str) -> None:
    if w and len(w) > 1 and w not in out:
        out.append(w)


def word_candidates(word: str) -> list[str]:
    """Base-form candidates for a single word (excluding the word itself)."""
    w = word.lower().strip()
    out: list[str] = []
    if not _WORD_RE.match(w):
        return out
    for b in _IRREGULAR.get(w, []):
        _add(out, b)
    if w.endswith("'s") or w.endswith("s'"):
        _add(out, w[:-2])
    n = len(w)

    def undouble(stem: str):
        if len(stem) >= 3 and stem[-1] == stem[-2] and stem[-1] not in _VOWELS and stem[-1] not in "lsz":
            _add(out, stem[:-1])
        elif len(stem) >= 3 and stem[-1] == stem[-2] and stem[-1] in "l":
            _add(out, stem[:-1])  # travelled -> travel

    # -ing
    if w.endswith("ing") and n > 4:
        stem = w[:-3]
        if stem.endswith("y") and n > 5:
            _add(out, stem[:-1] + "ie")  # lying -> lie
        undouble(stem)
        _add(out, stem)
        _add(out, stem + "e")
    # -ed
    if w.endswith("ied") and n > 4:
        _add(out, w[:-3] + "y")
    if w.endswith("ed") and n > 3:
        stem = w[:-2]
        undouble(stem)
        _add(out, stem)
        _add(out, w[:-1])  # liked -> like
    # -s / -es / -ies / -ves
    if w.endswith("ies") and n > 4:
        _add(out, w[:-3] + "y")
    if w.endswith("ves") and n > 4:
        _add(out, w[:-3] + "f")
        _add(out, w[:-3] + "fe")
    if w.endswith("es") and n > 3:
        _add(out, w[:-2])
    if w.endswith("s") and not w.endswith("ss") and n > 2:
        _add(out, w[:-1])
    # comparatives
    if w.endswith("ier") and n > 4:
        _add(out, w[:-3] + "y")
    if w.endswith("iest") and n > 5:
        _add(out, w[:-4] + "y")
    if w.endswith("er") and n > 4:
        stem = w[:-2]
        undouble(stem)
        _add(out, stem)
        _add(out, w[:-1])
    if w.endswith("est") and n > 5:
        stem = w[:-3]
        undouble(stem)
        _add(out, stem)
        _add(out, w[:-2])
    # adverbs
    if w.endswith("ily") and n > 4:
        _add(out, w[:-3] + "y")
    if w.endswith("ly") and n > 4:
        _add(out, w[:-2])
    return [c for c in out if c != w]


_SPLIT_RE = re.compile(r"\s+")


def candidates(query: str, limit: int = 40) -> list[str]:
    """Candidate base forms for a word or phrase (excluding the query itself)."""
    q = _SPLIT_RE.sub(" ", query.strip().lower())
    if not q or not q.isascii():
        return []
    tokens = q.split(" ")
    if len(tokens) == 1:
        return word_candidates(q)
    if len(tokens) > 6:
        return []
    options = []
    for i, t in enumerate(tokens):
        if i == 0:
            opts = [t] + word_candidates(t)
        else:  # later tokens: only irregular forms / placeholders, keeps the product small
            opts = [t] + _IRREGULAR.get(t, []) + _PHRASE_SUBST.get(t, [])
        options.append(opts[:6])
    out: list[str] = []
    for combo in itertools.product(*options):
        phrase = " ".join(combo)
        if phrase != q and phrase not in out:
            out.append(phrase)
        if len(out) >= limit:
            break
    # phrases are often stored with placeholders: "look after sb", "give sth up"
    base = out[:8] + [q]
    for p in base:
        for suffix in (" sth", " sb", " sb/sth", " sth/sb"):
            _add(out, p + suffix)
    return [c for c in out if c != q]
