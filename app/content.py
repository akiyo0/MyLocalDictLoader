"""HTML policy shared by lookup and flashcards. Dictionary CSS stays separate."""

from __future__ import annotations

import re
from urllib.parse import unquote

import nh3

_FORMATTING = {
    "font", "font-family", "font-size", "font-style", "font-weight", "color", "background-color",
    "line-height", "letter-spacing", "white-space", "text-align", "text-decoration", "text-indent",
    "vertical-align", "border", "border-collapse", "margin", "padding", "width", "max-width",
}
_ATTRIBUTES = {
    **nh3.ALLOWED_ATTRIBUTES,
    "*": {"id", "class", "style", "title", "lang", "dir", "bookmark", "eid", "core"},
    "a": {"href", "name"},
    "font": {"size", "color", "face"},
}
_RESOURCE = re.compile(r"^/api/res/[a-f0-9]{10}/.+")
_TAGS = nh3.ALLOWED_TAGS | {"font", "tfoot"}


def _attribute(tag: str, name: str, value: str) -> str | None:
    if name == "href" and tag == "a":
        return value if value.lower().startswith(("https://", "http://", "entry://", "bword://", "sound://", "#")) else None
    if name in ("src", "href"):
        if not _RESOURCE.fullmatch(value) or ".." in unquote(value).replace("\\", "/").split("/"):
            return None
        if tag == "link" and not value.partition("?")[0].lower().endswith(".css"):
            return None
    return value


_ENTRY = nh3.Cleaner(
    tags=_TAGS | {"link"},
    attributes={**_ATTRIBUTES, "link": {"href"}},
    set_tag_attribute_values={"link": {"rel": "stylesheet"}},
    filter_style_properties=_FORMATTING,
    attribute_filter=_attribute,
    url_schemes={"http", "https", "entry", "bword", "sound"},
)
_CARD = nh3.Cleaner(
    tags=_TAGS - {"img"},
    attributes=_ATTRIBUTES,
    filter_style_properties=_FORMATTING,
    attribute_filter=_attribute,
    url_schemes={"http", "https"},
)


def entry_html(html: str) -> str:
    return _ENTRY.clean(html)


def card_html(html: str) -> str:
    return _CARD.clean(html)
