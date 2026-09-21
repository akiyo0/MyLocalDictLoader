"""Optional LLM refinement of the sentence analysis.

Providers:
  * anthropic - Claude via the official ``anthropic`` SDK (structured JSON output)
  * openai    - any OpenAI-compatible chat endpoint (DeepSeek, Qwen, Kimi, Ollama, ...)
"""

from __future__ import annotations

import json
import logging
import urllib.error
import urllib.request

log = logging.getLogger("mydict.llm")

TIMEOUT = 60

_GLOSS_LANG = {
    "zh": ("Simplified Chinese", "Chinese"),
    "ja": ("Japanese", "Japanese"),
    "en": ("simple English", "English"),
}

_PROMPT = """You help a learner of English (native language: {native}) read a sentence with a dictionary.
You receive the sentence and its word tokens, each with an index.

Identify the lexical units worth looking up:
- phrasal verbs, idioms and fixed expressions, including separated ones (e.g. tokens of "turn the lights off" -> "turn off")
- single content words

For each unit return:
- tokens: the indices of the tokens that form it (for a separated phrasal verb, only the verb and particle)
- lemma: the dictionary headword in base form ("came" -> "come", "gave it up" -> "give up", "children" -> "child");
  for idioms use the usual dictionary form with "sb"/"sth"/"one's" placeholders where appropriate
- gloss: a short meaning in {gloss} that fits this context (a few words)
- select: true if an intermediate learner would probably need to look it up; false for very common words

Do not return units for articles, pronouns, auxiliaries or prepositions unless they are part of a phrase.
Also give a natural {gloss} translation of the whole sentence{en_note}.
If the sentence is not English (e.g. Chinese or Japanese), return units for its words instead, with glosses in {gloss}."""

SCHEMA = {
    "type": "object",
    "properties": {
        "translation": {"type": "string"},
        "units": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "tokens": {"type": "array", "items": {"type": "integer"}},
                    "lemma": {"type": "string"},
                    "gloss": {"type": "string"},
                    "select": {"type": "boolean"},
                },
                "required": ["tokens", "lemma", "gloss", "select"],
                "additionalProperties": False,
            },
        },
    },
    "required": ["translation", "units"],
    "additionalProperties": False,
}


class LLMError(Exception):
    """Carries an i18n message key (see i18n.MESSAGES) and its parameters."""

    def __init__(self, key: str, **params):
        super().__init__(key)
        self.key = key
        self.params = params


def system_prompt(lang: str) -> str:
    gloss, native = _GLOSS_LANG.get(lang, _GLOSS_LANG["zh"])
    en_note = " (for an English sentence, a simpler paraphrase)" if lang == "en" else ""
    return _PROMPT.format(native=native, gloss=gloss, en_note=en_note)


def _user_message(text: str, tokens: list[dict]) -> str:
    listing = "\n".join(f"{i}: {tk['t']}" for i, tk in enumerate(tokens) if tk["k"] in ("w", "c"))
    return f"Sentence:\n{text}\n\nTokens (index: token):\n{listing}"


def _call_anthropic(cfg: dict, system: str, user: str) -> dict:
    try:
        import anthropic
    except ImportError as e:
        raise LLMError("llm_no_sdk") from e
    kwargs = {"api_key": cfg["api_key"], "timeout": TIMEOUT, "max_retries": 1}
    if cfg.get("base_url"):
        kwargs["base_url"] = cfg["base_url"]
    client = anthropic.Anthropic(**kwargs)
    model = cfg.get("model") or "claude-opus-5"
    params = dict(
        model=model,
        max_tokens=16000,
        system=system,
        messages=[{"role": "user", "content": user}],
        output_config={"effort": "low", "format": {"type": "json_schema", "schema": SCHEMA}},
    )
    try:
        if model.startswith(("claude-opus-5", "claude-fable-5-1")):
            # server-side refusal fallback: if the model declines, the API retries on a fallback model
            resp = client.beta.messages.create(
                betas=["server-side-fallback-2026-07-01"], extra_body={"fallbacks": "default"}, **params)
        else:
            resp = client.messages.create(**params)
    except anthropic.AuthenticationError as e:
        raise LLMError("llm_bad_key") from e
    except anthropic.PermissionDeniedError as e:
        raise LLMError("llm_forbidden") from e
    except anthropic.NotFoundError as e:
        raise LLMError("llm_model_not_found", model=model) from e
    except anthropic.RateLimitError as e:
        raise LLMError("llm_rate_limited") from e
    except anthropic.APIStatusError as e:
        raise LLMError("llm_api_error", status=e.status_code, message=e.message) from e
    except anthropic.APIConnectionError as e:
        raise LLMError("llm_connect_failed", detail=str(e)) from e
    if resp.stop_reason == "refusal":
        raise LLMError("llm_refused")
    if resp.stop_reason == "max_tokens":
        raise LLMError("llm_truncated")
    return _parse_json(next((b.text for b in resp.content if b.type == "text"), ""))


def _call_openai(cfg: dict, system: str, user: str) -> dict:
    base = (cfg.get("base_url") or "").rstrip("/")
    if not base:
        raise LLMError("llm_need_base_url")
    url = base if base.endswith("/chat/completions") else base + "/chat/completions"
    example = {"translation": "...", "units": [{"tokens": [0, 1], "lemma": "...", "gloss": "...", "select": True}]}
    body = {
        "model": cfg.get("model") or "",
        "messages": [
            {"role": "system", "content": system + "\n\nReply with a single JSON object shaped like: "
             + json.dumps(example, ensure_ascii=False)},
            {"role": "user", "content": user},
        ],
        "response_format": {"type": "json_object"},
        "temperature": 0.2,
    }
    headers = {"Content-Type": "application/json"}
    if cfg.get("api_key"):
        headers["Authorization"] = f"Bearer {cfg['api_key']}"
    req = urllib.request.Request(url, data=json.dumps(body).encode("utf-8"), method="POST", headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
            data = json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        detail = e.read().decode("utf-8", "ignore")[:300]
        if e.code == 401:
            raise LLMError("llm_bad_key") from e
        raise LLMError("llm_api_error", status=e.code, message=detail) from e
    except (urllib.error.URLError, TimeoutError, OSError, ValueError) as e:
        raise LLMError("llm_connect_failed", detail=f"{base}: {e}") from e
    try:
        text = data["choices"][0]["message"]["content"]
    except (KeyError, IndexError, TypeError) as e:
        raise LLMError("llm_bad_response") from e
    return _parse_json(text)


def _parse_json(text: str) -> dict:
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end < 0:
        raise LLMError("llm_bad_response")
    try:
        data = json.loads(text[start:end + 1])
    except ValueError as e:
        raise LLMError("llm_bad_response") from e
    if not isinstance(data, dict):
        raise LLMError("llm_bad_response")
    return data


def configured(cfg: dict) -> bool:
    return bool(cfg.get("api_key")) or (cfg.get("provider") == "openai" and bool(cfg.get("base_url")))


def analyze(cfg: dict, text: str, tokens: list[dict], lang: str = "zh") -> dict:
    """-> {"translation": str, "units": [{"idx": [int], "lemma", "gloss", "sel"}]} (validated)."""
    if not configured(cfg):
        raise LLMError("llm_not_configured")
    system, user = system_prompt(lang), _user_message(text, tokens)
    raw = _call_anthropic(cfg, system, user) if cfg.get("provider") == "anthropic" else _call_openai(cfg, system, user)
    valid = {i for i, tk in enumerate(tokens) if tk["k"] in ("w", "c")}
    units = []
    for u in raw.get("units") or []:
        if not isinstance(u, dict):
            continue
        idx = sorted({int(i) for i in (u.get("tokens") or []) if isinstance(i, (int, float)) and int(i) in valid})
        lemma = str(u.get("lemma") or "").strip()
        if idx and lemma:
            units.append({"idx": idx, "lemma": lemma[:80], "gloss": str(u.get("gloss") or "")[:60],
                          "sel": bool(u.get("select"))})
    return {"translation": str(raw.get("translation") or "")[:1000], "units": units}
