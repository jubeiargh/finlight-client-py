"""Building request bodies and subscribe frames.

Only keys the caller set are sent (``None`` means "not set"). Keys come from a
fixed list; values of vocabularies are not checked. Only the shape is checked,
before anything goes on the wire.
"""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from datetime import date, datetime
from typing import Any, Literal, Optional, TypedDict, Union

from ._timeutil import format_date, format_datetime
from .errors import FinlightValidationError

TimeValue = Union[str, datetime, date]

# (python name, wire name, kind). The filters are the single source: the key tables of search, stream
# and raw_stream are built from them, in the order of the contract kit (contract.md 2.2).
ARTICLE_FILTERS: tuple[tuple[str, str, str], ...] = (
    ("query", "query", "str"),
    ("sources", "sources", "strlist"),
    ("opt_in_sources", "optInSources", "strlist"),
    ("exclude_sources", "excludeSources", "strlist"),
    ("source_types", "sourceTypes", "strlist"),
    ("exclude_source_types", "excludeSourceTypes", "strlist"),
    ("languages", "languages", "languages"),
    ("tickers", "tickers", "strlist"),
    ("countries", "countries", "strlist"),
    ("categories", "categories", "strlist"),
    ("has_content", "hasContent", "bool"),
    ("roles", "roles", "strlist"),
    ("min_relevance", "minRelevance", "unit"),
    ("sectors", "sectors", "strlist"),
    ("company_countries", "companyCountries", "strlist"),
    ("exchanges", "exchanges", "strlist"),
    ("event_types", "eventTypes", "strlist"),
    ("event_directions", "eventDirections", "strlist"),
    ("min_importance", "minImportance", "str"),
)

#: The 19 filters of search and enriched streams (python names, kit order).
ARTICLE_FILTER_KEYS: tuple[str, ...] = tuple(py for py, _, _ in ARTICLE_FILTERS)

#: The subset raw takes: raw is delivered before tagging.
RAW_FILTER_KEYS: tuple[str, ...] = (
    "query", "sources", "exclude_sources", "source_types", "exclude_source_types", "languages",
)
assert set(RAW_FILTER_KEYS) <= set(ARTICLE_FILTER_KEYS)

_FILTER_BY_KEY = {py: (py, wire, kind) for py, wire, kind in ARTICLE_FILTERS}
_WIRE_NAMES = {py: wire for py, wire, _ in ARTICLE_FILTERS}


def _pick(keys: Sequence[str]) -> tuple[tuple[str, str, str], ...]:
    return tuple(_FILTER_BY_KEY[key] for key in keys)


SEARCH_CHANNEL_FIELDS: tuple[tuple[str, str, str], ...] = (
    ("from_", "from", "time"),
    ("to", "to", "time"),
    ("order_by", "orderBy", "str"),
    ("order", "order", "str"),
    ("limit", "limit", "limit"),
    ("cursor", "cursor", "str"),
    ("include", "include", "include"),
)
_INCLUDE = ("include", "include", "include")
_INCLUDE_UPDATES = ("include_updates", "includeUpdates", "bool")
_CLIENT_NONCE = ("client_nonce", "clientNonce", "nonce")

SEARCH_FIELDS: tuple[tuple[str, str, str], ...] = ARTICLE_FILTERS + SEARCH_CHANNEL_FIELDS
STREAM_FIELDS: tuple[tuple[str, str, str], ...] = ARTICLE_FILTERS + (_INCLUDE, _INCLUDE_UPDATES, _CLIENT_NONCE)
RAW_STREAM_FIELDS: tuple[tuple[str, str, str], ...] = _pick(RAW_FILTER_KEYS) + (_INCLUDE_UPDATES, _CLIENT_NONCE)


def wire_name(key: str) -> str:
    """The wire name of a filter key (``has_content`` is ``hasContent``)."""
    return _WIRE_NAMES[key]


class ArticleFilters(TypedDict, total=False):
    """The 19 article filters of search, stream and (a subset) raw_stream. Every key is optional.

    ``None`` means "not set". ``False``, ``0`` and empty lists are values and are sent as given.
    """

    query: Optional[str]
    sources: Optional[Sequence[str]]
    opt_in_sources: Optional[Sequence[str]]
    exclude_sources: Optional[Sequence[str]]
    source_types: Optional[Sequence[str]]
    exclude_source_types: Optional[Sequence[str]]
    languages: Optional[Sequence[str]]
    tickers: Optional[Sequence[str]]
    countries: Optional[Sequence[str]]
    categories: Optional[Sequence[str]]
    has_content: Optional[bool]
    roles: Optional[Sequence[str]]
    min_relevance: Optional[float]
    sectors: Optional[Sequence[str]]
    company_countries: Optional[Sequence[str]]
    exchanges: Optional[Sequence[str]]
    event_types: Optional[Sequence[str]]
    event_directions: Optional[Sequence[str]]
    min_importance: Optional[str]


class RawFilters(TypedDict, total=False):
    """The filters raw takes (raw is delivered before tagging): a subset of :class:`ArticleFilters`."""

    query: Optional[str]
    sources: Optional[Sequence[str]]
    exclude_sources: Optional[Sequence[str]]
    source_types: Optional[Sequence[str]]
    exclude_source_types: Optional[Sequence[str]]
    languages: Optional[Sequence[str]]


class SearchChannel(TypedDict, total=False):
    """The keys only a search has."""

    from_: Optional[TimeValue]
    to: Optional[TimeValue]
    order_by: Optional[str]
    order: Optional[str]
    limit: Optional[int]
    cursor: Optional[str]
    include: Optional[Sequence[str]]


class SearchParams(ArticleFilters, SearchChannel, total=False):
    """Keyword arguments of ``articles.search``: the filters plus the search keys."""


class StreamParams(ArticleFilters, total=False):
    """Keyword arguments of ``client.stream``: the filters plus ``include``, ``include_updates`` and
    ``client_nonce`` (sent on every connection of the stream; the SDK makes one per connection otherwise)."""

    include: Optional[Sequence[str]]
    include_updates: Optional[bool]
    client_nonce: Optional[str]


class RawStreamParams(RawFilters, total=False):
    """Keyword arguments of ``client.raw_stream``: the raw filters plus ``include_updates`` and
    ``client_nonce``. Raw has no ``include``."""

    include_updates: Optional[bool]
    client_nonce: Optional[str]


# --------------------------------------------------------------------------
# Keys that are not part of a channel: the issue texts of the contract (3.2 and 2.1)
# --------------------------------------------------------------------------

_RENAMED = {"language": "languages", "exclude_empty_content": "has_content", "source": "sources"}
_V2_SWITCHES = ("include_content", "include_entities", "include_events", "extended")  # v2-switch
_REST_ONLY = ("from_", "from", "to", "order_by", "order", "limit", "cursor")
_Channel = Literal["search", "stream", "raw"]


class UnknownKeyError(FinlightValidationError, TypeError):
    """An unknown keyword. Still a ``TypeError``, as an unknown keyword argument always was."""


def _key_issue(channel: _Channel, key: str) -> str:
    if key in _RENAMED:
        return f"renamed to {_RENAMED[key]}"
    if key in _V2_SWITCHES:
        return "unknown field" if channel == "raw" else "use include with payloadVersion 3"
    if channel != "search":
        if key in _REST_ONLY:
            return "not available on a stream"
        if key == "payload_version":
            return "set by the SDK; leave it out"
        if channel == "raw" and key in _FILTER_BY_KEY:
            return "not available on raw: raw is delivered before tagging"
    return "unknown field"


def reject_unknown_keys(
    method: str,
    channel: _Channel,
    fields: Sequence[tuple[str, str, str]],
    values: Mapping[str, Any],
) -> None:
    """Fail on the first key the channel does not take, before anything goes on the wire.

    ``channel`` is ``"search"``, ``"stream"`` or ``"raw"``. The message is
    ``<method> parameter "<key>": <issue>`` with the issue text of the contract.
    """
    allowed = {py for py, _, _ in fields}
    if channel == "raw" and values.get("include") is not None:
        items = values["include"]
        listed = ", ".join(str(v) for v in items) if isinstance(items, (list, tuple)) else str(items)
        issue = "raw delivers the skeleton only" + (f": {listed}" if listed else "")
        raise UnknownKeyError(f'{method} parameter "include": {issue}', param="include")
    for key in values:
        if key not in allowed and not (channel == "raw" and key == "include"):
            raise UnknownKeyError(f'{method} parameter "{key}": {_key_issue(channel, key)}', param=key)


def _fail(message: str) -> FinlightValidationError:
    return FinlightValidationError(message)


def str_list(name: str, value: Any) -> list[str]:
    if isinstance(value, (str, bytes)) or not isinstance(value, (list, tuple)):
        raise _fail(f"{name} must be a list of strings")
    out: list[str] = []
    for item in value:
        if not isinstance(item, str):
            raise _fail(f"{name} must contain only strings")
        out.append(item)
    return out


def include_list(value: Any) -> list[str]:
    items = str_list("include", value)
    if len(items) > 3:
        raise _fail("include takes at most 3 values")
    return items


def time_value(name: str, value: Any) -> str:
    if isinstance(value, str):
        return value
    if isinstance(value, datetime):
        if value.tzinfo is None or value.tzinfo.utcoffset(value) is None:
            raise _fail(f"{name} is a datetime without a time zone; pass an aware datetime")
        return format_datetime(value)
    if isinstance(value, date):
        return format_date(value)
    raise _fail(f"{name} must be a string, datetime or date")


def _convert(name: str, kind: str, value: Any) -> Any:
    if kind == "str":
        if not isinstance(value, str):
            raise _fail(f"{name} must be a string")
        return value
    if kind == "strlist":
        return str_list(name, value)
    if kind == "languages":
        items = str_list(name, value)
        if not items:
            raise _fail("languages must not be empty")
        return items
    if kind == "include":
        return include_list(value)
    if kind == "nonce":
        if not isinstance(value, str) or not value:
            raise _fail("client_nonce must be a non-empty string")
        return value
    if kind == "bool":
        if not isinstance(value, bool):
            raise _fail(f"{name} must be True or False")
        return value
    if kind == "time":
        return time_value(name, value)
    if kind == "unit":
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise _fail(f"{name} must be a number")
        if not 0 <= value <= 1:
            raise _fail(f"{name} must be between 0 and 1")
        return value
    if kind == "limit":
        if isinstance(value, bool) or not isinstance(value, int):
            raise _fail("limit must be an integer")
        if not 1 <= value <= 100:
            raise _fail("limit must be between 1 and 100")
        return value
    raise AssertionError(kind)  # pragma: no cover


def build_body(fields: Sequence[tuple[str, str, str]], values: Mapping[str, Any]) -> dict[str, Any]:
    body: dict[str, Any] = {}
    for py_name, wire_name, kind in fields:
        value = values.get(py_name)
        if value is None:
            continue
        try:
            converted = _convert(py_name, kind, value)
        except FinlightValidationError as exc:
            exc.param = exc.param or py_name
            raise
        if kind == "include" and not converted:
            continue  # an empty include is left out
        body[wire_name] = converted
    return body


def dumps(body: dict[str, Any]) -> bytes:
    """Compact JSON, UTF-8. An empty body is ``{}``."""
    return json.dumps(body, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode("utf-8")


def build_subscribe(
    fields: Sequence[tuple[str, str, str]], values: Mapping[str, Any]
) -> dict[str, Any]:
    """The subscribe frame without ``clientNonce`` (added per connection; the caller's own if given).

    Built only from the fixed key list, never by copying caller objects, so no
    other key can reach the wire. ``payloadVersion`` is always the integer 3.
    """
    frame: dict[str, Any] = {"payloadVersion": 3}
    frame.update(build_body(fields, values))
    frame.pop("clientNonce", None)  # checked above; sent per connection
    return frame


def include_query(include: Optional[Sequence[str]]) -> list[tuple[str, str]]:
    if include is None:
        return []
    try:
        items = include_list(include)
    except FinlightValidationError as exc:
        exc.param = "include"
        raise
    if not items:
        return []
    return [("include", ",".join(items))]


def company_ids(value: Any) -> list[int]:
    try:
        return _company_ids(value)
    except FinlightValidationError as exc:
        exc.param = "ids"
        raise


def _company_ids(value: Any) -> list[int]:
    if isinstance(value, (str, bytes)) or not isinstance(value, (list, tuple)):
        raise _fail("ids must be a list of integers")
    if not 1 <= len(value) <= 10:
        raise _fail("ids takes 1 to 10 company ids")
    out: list[int] = []
    for item in value:
        if isinstance(item, bool) or not isinstance(item, int) or item < 1:
            raise _fail("ids must be integers >= 1")
        out.append(item)
    return out
