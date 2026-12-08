"""Channel parity: one filter set for search, stream and raw_stream; dedupe on eventId.

Everything runs against the in-process WebSocket server and the fake clock, never the network.
"""

from __future__ import annotations

import asyncio
import copy
import logging
import typing
from typing import Any

import pytest

import finlight_client
from finlight_client import (
    ARTICLE_FILTER_KEYS,
    DEDUPE_CACHE_SIZE,
    RAW_FILTER_KEYS,
    ArticleFilters,
    FinlightClient,
    FinlightConfig,
    FinlightValidationError,
    RawFilters,
    RawStreamParams,
    SearchChannel,
    SearchParams,
    StreamEvent,
    StreamParams,
    _params,
)
from tests.support import FakeClock, WsServer, load, settle

# Written down from contract.md 2.2 and 3.2, not derived from the SDK.
CONTRACT_FILTERS = [
    "query", "sources", "optInSources", "excludeSources", "sourceTypes", "excludeSourceTypes", "languages",
    "tickers", "countries", "categories", "hasContent", "roles", "minRelevance", "sectors", "companyCountries",
    "exchanges", "eventTypes", "eventDirections", "minImportance",
]
CONTRACT_RAW_FILTERS = ["query", "sources", "excludeSources", "sourceTypes", "excludeSourceTypes", "languages"]
SEARCH_CHANNEL = ["from", "to", "orderBy", "order", "limit", "cursor", "include"]
STREAM_CHANNEL = ["include", "includeUpdates", "clientNonce"]
RAW_CHANNEL = ["includeUpdates", "clientNonce"]

ARTICLE = load("fixtures/decode/full-article.json")["wire"]
RAW_ARTICLE = load("fixtures/decode/raw-skeleton.json")["wire"]
ADMITTED = {"event": "connection.admitted", "payloadVersion": 3,
            "data": {"leaseId": "l1", "serverNow": 1795467845123, "clientNonce": "n"}}

# One value per wire filter, of the right shape.
SAMPLE: dict[str, Any] = {
    "query": "ticker:NVDA", "sources": ["a.example"], "optInSources": ["b.example"],
    "excludeSources": ["c.example"], "sourceTypes": ["newswire"], "excludeSourceTypes": ["blog"],
    "languages": ["en", "de"], "tickers": ["NVDA"], "countries": ["US"], "categories": ["markets"],
    "hasContent": True, "roles": ["subject"], "minRelevance": 0.5, "sectors": ["Technology"],
    "companyCountries": ["US"], "exchanges": ["XNAS"], "eventTypes": ["mna"], "eventDirections": ["positive"],
    "minImportance": "high",
}


def snake(wire: str) -> str:
    out = ""
    for ch in wire:
        out += "_" + ch.lower() if ch.isupper() else ch
    return "from_" if out == "from" else out


def article_frame(event: str, event_id: str | None, data: dict[str, Any], **extra: Any) -> dict[str, Any]:
    frame: dict[str, Any] = {"event": event, "payloadVersion": 3, "data": data}
    if event_id is not None:
        frame = {"eventId": event_id, "event": event, "occurredAt": "2026-09-18T12:03:05.123Z",
                 "payloadVersion": 3, **extra, "data": data}
    return frame


def make(server: WsServer, clock: FakeClock, **options: Any) -> FinlightClient:
    return FinlightClient(api_key="k", wss_url=server.url, clock=clock, random=lambda: 0.0, **options)


class Consumer:
    def __init__(self, stream: Any) -> None:
        self.items: list[StreamEvent] = []
        self.error: BaseException | None = None
        self.task = asyncio.ensure_future(self._run(stream))

    async def _run(self, stream: Any) -> None:
        try:
            async for event in stream:
                self.items.append(event)
        except Exception as exc:  # noqa: BLE001
            self.error = exc

    async def wait_items(self, n: int) -> None:
        for _ in range(600):
            if len(self.items) >= n or self.task.done():
                break
            await asyncio.sleep(0.005)
        assert len(self.items) >= n, self.items

    def pairs(self) -> list[tuple[str, str | None]]:
        return [(i.kind, i.event_id) for i in self.items]


@pytest.fixture
def offline() -> FinlightClient:
    return FinlightClient(api_key="k", base_url="http://127.0.0.1:9", wss_url="ws://127.0.0.1:9", max_retries=0)


# ---------------------------------------------------------------------------
# Types and key tables
# ---------------------------------------------------------------------------


def test_filter_lists_equal_the_contract() -> None:
    assert [_params.wire_name(k) for k in ARTICLE_FILTER_KEYS] == CONTRACT_FILTERS
    assert [_params.wire_name(k) for k in RAW_FILTER_KEYS] == CONTRACT_RAW_FILTERS
    assert [snake(w) for w in CONTRACT_FILTERS] == list(ARTICLE_FILTER_KEYS)


def test_types_are_made_of_the_lists() -> None:
    def keys(t: Any) -> list[str]:
        return list(typing.get_type_hints(t))

    assert keys(ArticleFilters) == list(ARTICLE_FILTER_KEYS)
    assert keys(RawFilters) == list(RAW_FILTER_KEYS)
    assert set(RAW_FILTER_KEYS) < set(ARTICLE_FILTER_KEYS)
    assert keys(SearchChannel) == [snake(k) for k in SEARCH_CHANNEL]
    assert keys(SearchParams) == list(ARTICLE_FILTER_KEYS) + [snake(k) for k in SEARCH_CHANNEL]
    assert keys(StreamParams) == list(ARTICLE_FILTER_KEYS) + [snake(k) for k in STREAM_CHANNEL]
    assert keys(RawStreamParams) == list(RAW_FILTER_KEYS) + [snake(k) for k in RAW_CHANNEL]
    for t in (ArticleFilters, RawFilters, SearchChannel, SearchParams, StreamParams, RawStreamParams):
        assert t.__total__ is False  # every key optional


def test_field_tables_are_derived_from_the_lists() -> None:
    wire = lambda fields: [w for _, w, _ in fields]  # noqa: E731
    assert wire(_params.SEARCH_FIELDS) == CONTRACT_FILTERS + SEARCH_CHANNEL
    assert wire(_params.STREAM_FIELDS) == CONTRACT_FILTERS + STREAM_CHANNEL
    assert wire(_params.RAW_STREAM_FIELDS) == CONTRACT_RAW_FILTERS + RAW_CHANNEL
    assert "payloadVersion" not in wire(_params.STREAM_FIELDS)
    # The shared filters have the same kind everywhere, so the same local checks.
    kinds = {w: k for _, w, k in _params.SEARCH_FIELDS}
    for fields in (_params.STREAM_FIELDS, _params.RAW_STREAM_FIELDS):
        for _, w, k in fields:
            if w in CONTRACT_FILTERS:
                assert kinds[w] == k


def test_public_names_are_exported() -> None:
    for name in ("ArticleFilters", "RawFilters", "SearchChannel", "SearchParams", "StreamParams",
                 "RawStreamParams", "ARTICLE_FILTER_KEYS", "RAW_FILTER_KEYS", "DEDUPE_CACHE_SIZE"):
        assert name in finlight_client.__all__


# ---------------------------------------------------------------------------
# Local key errors, word for word from the contract
# ---------------------------------------------------------------------------

SW = "use include with payloadVersion 3"
KEY_CASES: list[tuple[str, str, Any, str]] = []
for method in ("search", "stream", "raw_stream"):
    KEY_CASES += [
        (method, "language", "en", "renamed to languages"),
        (method, "exclude_empty_content", True, "renamed to has_content"),
        (method, "source", "a.example", "renamed to sources"),
        (method, "event_type", ["mna"], "unknown field"),
        (method, "bogus", 1, "unknown field"),
    ]
    for key in ("include_content", "include_entities", "include_events", "extended"):
        KEY_CASES.append((method, key, True, "unknown field" if method == "raw_stream" else SW))
for method in ("stream", "raw_stream"):
    for key in ("from_", "to", "order_by", "order", "limit", "cursor"):
        KEY_CASES.append((method, key, "x", "not available on a stream"))
    KEY_CASES.append((method, "payload_version", 3, "set by the SDK; leave it out"))
KEY_CASES.append(("search", "payload_version", 3, "unknown field"))
for key in ("optInSources", "tickers", "countries", "categories", "hasContent", "roles", "minRelevance",
            "sectors", "companyCountries", "exchanges", "eventTypes", "eventDirections", "minImportance"):
    KEY_CASES.append(("raw_stream", snake(key), SAMPLE[key], "not available on raw: raw is delivered before tagging"))
KEY_CASES += [
    ("raw_stream", "include", ["content", "events"], "raw delivers the skeleton only: content, events"),
    ("raw_stream", "include", [], "raw delivers the skeleton only"),
]


@pytest.mark.parametrize(("method", "key", "value", "issue"), KEY_CASES,
                         ids=[f"{m}-{k}-{i[:12]}" for m, k, _, i in KEY_CASES])
def test_unknown_keys_fail_locally_with_the_contract_text(
    offline: FinlightClient, method: str, key: str, value: Any, issue: str
) -> None:
    call = {"search": offline.articles.search, "stream": offline.stream, "raw_stream": offline.raw_stream}[method]
    with pytest.raises(FinlightValidationError) as info:
        call(**{key: value})  # type: ignore[arg-type]
    assert str(info.value) == f'{method} parameter "{key}": {issue}'
    assert info.value.param == key
    assert isinstance(info.value, TypeError)  # unknown keywords raised TypeError before; still do


def test_search_all_names_itself_in_the_key_error(offline: FinlightClient) -> None:
    with pytest.raises(FinlightValidationError) as info:
        offline.articles.search_all(language="en")  # type: ignore[call-arg]
    assert str(info.value) == 'search_all parameter "language": renamed to languages'


async def test_rejected_keys_never_dial(ws_server: WsServer, fake_clock: FakeClock) -> None:
    client = make(ws_server, fake_clock)
    for call, key in ((client.stream, "language"), (client.stream, "limit"), (client.raw_stream, "roles")):
        with pytest.raises(FinlightValidationError):
            call(**{key: ["en"]})  # type: ignore[arg-type]
    await settle()
    assert ws_server.dials == []


# ---------------------------------------------------------------------------
# Raw takes no enrichment filter and no include; nothing is sent quietly
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("key", ["roles", "min_relevance", "event_types", "min_importance", "tickers",
                                 "has_content", "opt_in_sources", "include"])
async def test_rf4_raw_rejects_enrichment_locally(ws_server: WsServer, fake_clock: FakeClock, key: str) -> None:
    client = make(ws_server, fake_clock)
    value: Any = ["content"] if key == "include" else {"min_relevance": 0.5, "has_content": True,
                                                       "min_importance": "high"}.get(key, ["x"])
    with pytest.raises(FinlightValidationError) as info:
        client.raw_stream(**{key: value})  # type: ignore[arg-type]
    assert info.value.param == key
    assert "not available on raw" in str(info.value) or key == "include"
    assert ws_server.dials == []


def test_rf4_the_type_checker_rejects_them_too(tmp_path: Any) -> None:
    api = pytest.importorskip("mypy.api")
    code = (
        "from finlight_client import FinlightClient\n"
        "c = FinlightClient(api_key='k')\n"
        "c.raw_stream(roles=['subject'])\n"
        "c.raw_stream(include=['content'])\n"
        "c.stream(language='en')\n"
        "c.raw_stream(languages=['en'], sources=['a.example'], include_updates=True)\n"
        "c.stream(languages=['en'], roles=['subject'], min_relevance=0.5, has_content=False)\n"
        "from typing import Optional, Sequence\n"
        "def f(q: Optional[str], n: Optional[int], inc: Optional[Sequence[str]], langs: Optional[list[str]]) -> None:\n"
        "    c.articles.search(query=q, limit=n, include=inc, languages=langs, from_=None)\n"
        "    c.articles.search_all(query=q, limit=n)\n"
        "    c.stream(query=q, include=inc, languages=langs, has_content=None, min_relevance=None)\n"
        "    c.raw_stream(languages=langs, query=q, include_updates=None, client_nonce=None)\n"
    )
    probe = tmp_path / "consumer.py"
    probe.write_text(code, encoding="utf-8")
    out, _, _ = api.run([str(probe), "--strict", "--no-incremental", "--python-version", "3.10",
                         "--cache-dir", str(tmp_path / "cache")])
    errors = [ln for ln in out.splitlines() if ln.startswith(str(probe)) and ": error:" in ln]
    assert [ln[len(str(probe)):].split(":")[1] for ln in errors] == ["3", "4", "5"], out


# ---------------------------------------------------------------------------
# Absent, false and [] reach the wire as the caller set them
# ---------------------------------------------------------------------------


async def subscribe_frame(server: WsServer, clock: FakeClock, call: Any, **kwargs: Any) -> dict[str, Any]:
    client = make(server, clock, nonce_factory=lambda: "c-gen")
    stream = call(client, **kwargs)
    consumer = Consumer(stream)
    conn = await server.next_connection()
    frame = await conn.recv()
    await stream.close()
    await asyncio.wait_for(consumer.task, 3)
    assert isinstance(frame, dict)
    return frame


async def test_rf5_false_zero_and_empty_lists_are_sent(ws_server: WsServer, fake_clock: FakeClock) -> None:
    frame = await subscribe_frame(
        ws_server, fake_clock, FinlightClient.stream, query="q", has_content=False, tickers=[], sources=[],
        roles=[], min_relevance=0, client_nonce="c-mine")
    assert frame == {"payloadVersion": 3, "query": "q", "hasContent": False, "tickers": [], "sources": [],
                     "roles": [], "minRelevance": 0, "clientNonce": "c-mine"}


async def test_rf5_raw_frame_is_exact(ws_server: WsServer, fake_clock: FakeClock) -> None:
    frame = await subscribe_frame(ws_server, fake_clock, FinlightClient.raw_stream, sources=[],
                                  exclude_source_types=[], client_nonce="c-mine")
    assert frame == {"payloadVersion": 3, "sources": [], "excludeSourceTypes": [], "clientNonce": "c-mine"}


async def test_rf5_no_parameters_sends_only_the_channel_keys(ws_server: WsServer, fake_clock: FakeClock) -> None:
    for call in (FinlightClient.stream, FinlightClient.raw_stream):
        frame = await subscribe_frame(ws_server, fake_clock, call)
        assert frame == {"payloadVersion": 3, "clientNonce": "c-gen"}


async def test_rf5_none_counts_as_not_set(ws_server: WsServer, fake_clock: FakeClock) -> None:
    frame = await subscribe_frame(ws_server, fake_clock, FinlightClient.stream, query=None, languages=None,
                                  has_content=None)
    assert frame == {"payloadVersion": 3, "clientNonce": "c-gen"}


async def test_all_filters_reach_the_stream_and_the_raw_frame(ws_server: WsServer, fake_clock: FakeClock) -> None:
    frame = await subscribe_frame(ws_server, fake_clock, FinlightClient.stream,
                                  **{snake(k): v for k, v in SAMPLE.items()})
    assert {k: v for k, v in frame.items() if k not in ("payloadVersion", "clientNonce")} == SAMPLE
    raw = {k: SAMPLE[k] for k in CONTRACT_RAW_FILTERS}
    frame = await subscribe_frame(ws_server, fake_clock, FinlightClient.raw_stream,
                                  **{snake(k): v for k, v in raw.items()})
    assert {k: v for k, v in frame.items() if k not in ("payloadVersion", "clientNonce")} == raw


@pytest.mark.parametrize("raw", [False, True])
def test_value_checks_of_the_search_apply_to_streams(offline: FinlightClient, raw: bool) -> None:
    call = offline.raw_stream if raw else offline.stream
    for bad in ({"languages": []}, {"languages": "en"}, {"min_relevance": 1.5}, {"min_relevance": -0.1},
                {"query": 5}, {"sources": "a.example"}, {"has_content": "yes"}):
        if raw and ("min_relevance" in bad or "has_content" in bad):
            continue  # not raw filters
        with pytest.raises(FinlightValidationError):
            call(**bad)  # type: ignore[arg-type]
    call(languages=["en"])
    if not raw:
        call(min_relevance=0, min_importance="whatever-the-server-says")  # vocabularies stay open


# ---------------------------------------------------------------------------
# clientNonce
# ---------------------------------------------------------------------------


async def test_client_nonce_is_sent_on_every_connection(ws_server: WsServer, fake_clock: FakeClock) -> None:
    client = make(ws_server, fake_clock, nonce_factory=lambda: "never")
    stream = client.stream(client_nonce="c-fixed")
    consumer = Consumer(stream)
    conn = await ws_server.next_connection()
    assert (await conn.recv())["clientNonce"] == "c-fixed"
    await conn.close(1001)
    for _ in range(10):
        if len(ws_server.dials) > 1:
            break
        await fake_clock.advance(0.5)
    conn2 = await ws_server.next_connection()
    assert (await conn2.recv())["clientNonce"] == "c-fixed"
    await stream.close()
    await asyncio.wait_for(consumer.task, 3)


async def test_without_a_client_nonce_each_connection_gets_its_own(ws_server: WsServer, fake_clock: FakeClock) -> None:
    client = make(ws_server, fake_clock)
    stream = client.stream()
    consumer = Consumer(stream)
    conn = await ws_server.next_connection()
    first = (await conn.recv())["clientNonce"]
    await conn.close(1001)
    for _ in range(10):
        if len(ws_server.dials) > 1:
            break
        await fake_clock.advance(0.5)
    second = (await (await ws_server.next_connection()).recv())["clientNonce"]
    assert first.startswith("c-") and second.startswith("c-") and first != second
    await stream.close()
    await asyncio.wait_for(consumer.task, 3)


@pytest.mark.parametrize("bad", ["", 5, ["x"]])
def test_client_nonce_must_be_a_non_empty_string(offline: FinlightClient, bad: Any) -> None:
    for call in (offline.stream, offline.raw_stream):
        with pytest.raises(FinlightValidationError):
            call(client_nonce=bad)


# ---------------------------------------------------------------------------
# Frame metadata
# ---------------------------------------------------------------------------


async def test_frame_metadata_lands_on_the_item(ws_server: WsServer, fake_clock: FakeClock) -> None:
    stream = make(ws_server, fake_clock).stream()
    consumer = Consumer(stream)
    conn = await ws_server.next_connection()
    await conn.send(article_frame("article.created", "evt_1", ARTICLE))
    await conn.send(article_frame("article.updated", "evt_2", ARTICLE, changedFields=["title", "summary"]))
    await consumer.wait_items(2)
    created, updated = consumer.items
    assert (created.event_id, created.occurred_at, created.payload_version, created.changed_fields) == (
        "evt_1", "2026-09-18T12:03:05.123Z", 3, None)
    assert updated.event_id == "evt_2" and updated.changed_fields == ["title", "summary"]
    assert (created.kind, created.event, created.data.id) == ("created", "article.created", ARTICLE["id"])
    await stream.close()


async def test_a_frame_without_event_id_is_delivered_without_dedupe(ws_server: WsServer, fake_clock: FakeClock) -> None:
    stream = make(ws_server, fake_clock).stream()
    consumer = Consumer(stream)
    conn = await ws_server.next_connection()
    for _ in range(2):
        await conn.send(article_frame("article.created", None, ARTICLE))
    await consumer.wait_items(2)
    item = consumer.items[0]
    assert (item.event_id, item.occurred_at, item.payload_version, item.changed_fields) == (None, None, 3, None)
    await stream.close()


async def test_metadata_of_the_wrong_type_reads_as_missing(ws_server: WsServer, fake_clock: FakeClock) -> None:
    stream = make(ws_server, fake_clock).stream()
    consumer = Consumer(stream)
    conn = await ws_server.next_connection()
    await conn.send({"eventId": 7, "event": "article.created", "occurredAt": 5, "payloadVersion": "3",
                     "changedFields": "title", "data": ARTICLE, "brandNewKey": 1})
    await consumer.wait_items(1)
    item = consumer.items[0]
    assert (item.event_id, item.occurred_at, item.payload_version, item.changed_fields) == (None, None, None, None)
    await stream.close()


def test_stream_event_stays_buildable_the_old_way() -> None:
    event = StreamEvent(event="article.created", kind="created", data=None)
    assert event.event_id is None and event.changed_fields is None


# ---------------------------------------------------------------------------
# Dedupe on eventId
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("raw", [False, True])
async def test_rf1_reconnect_keeps_the_cache(ws_server: WsServer, fake_clock: FakeClock, raw: bool) -> None:
    data = RAW_ARTICLE if raw else ARTICLE
    client = make(ws_server, fake_clock, nonce_factory=lambda: "n")
    stream = (client.raw_stream if raw else client.stream)()
    consumer = Consumer(stream)
    conn = await ws_server.next_connection()
    await conn.recv()
    await conn.send(article_frame("article.created", "evt_1", data))
    await consumer.wait_items(1)
    await conn.close(1001)
    for _ in range(10):
        if len(ws_server.dials) > 1:
            break
        await fake_clock.advance(0.5)
    conn2 = await ws_server.next_connection()
    await conn2.recv()
    await conn2.send(ADMITTED)
    await conn2.send(article_frame("article.created", "evt_1", data))  # the replayed push
    await conn2.send(article_frame("article.updated", "evt_2", data))  # same article, new eventId
    await consumer.wait_items(2)
    await settle(0.05)
    assert consumer.pairs() == [("created", "evt_1"), ("updated", "evt_2")]
    await stream.close()


async def test_rf2_parallel_streams_do_not_share_a_cache(ws_server: WsServer, fake_clock: FakeClock) -> None:
    client = make(ws_server, fake_clock)
    one, two = client.stream(include=["companies"]), client.stream(include=["events"])
    c1, c2 = Consumer(one), Consumer(two)
    conn_a = await ws_server.next_connection()
    conn_b = await ws_server.next_connection()
    for conn in (conn_a, conn_b):
        await conn.recv()
        await conn.send(article_frame("article.created", "evt_same", ARTICLE))
    await c1.wait_items(1)
    await c2.wait_items(1)
    assert c1.pairs() == c2.pairs() == [("created", "evt_same")]
    await one.close()
    await two.close()


async def test_rf3_the_cache_is_bounded_and_forgets_the_oldest(ws_server: WsServer, fake_clock: FakeClock) -> None:
    assert DEDUPE_CACHE_SIZE == 10_000
    assert FinlightConfig(api_key="k").dedupe_cache_size == DEDUPE_CACHE_SIZE
    stream = make(ws_server, fake_clock).stream()
    consumer = Consumer(stream)
    conn = await ws_server.next_connection()
    await conn.recv()
    total = DEDUPE_CACHE_SIZE + 1
    for i in range(1, total + 1):
        await conn.ws.send(f'{{"eventId":"evt_{i}","event":"article.created","payloadVersion":3,"data":{_article_json()}}}')
    await consumer.wait_items(total)
    assert len(consumer.items) == total  # all different: all delivered
    await conn.send(article_frame("article.created", "evt_2", ARTICLE))
    await conn.send(article_frame("article.created", f"evt_{total}", ARTICLE))
    await settle(0.1)
    assert len(consumer.items) == total  # still remembered: dropped
    await conn.send(article_frame("article.created", "evt_1", ARTICLE))  # pushed out as the oldest
    await consumer.wait_items(total + 1)
    assert consumer.items[-1].event_id == "evt_1"
    await stream.close()


def _article_json() -> str:
    import json

    return json.dumps(ARTICLE, separators=(",", ":"))


def test_the_cache_size_is_capped_with_one_warning(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.WARNING, logger="finlight_client")
    assert FinlightConfig(api_key="k", dedupe_cache_size=500).dedupe_cache_size == 500
    assert FinlightConfig(api_key="k", dedupe_cache_size=0).dedupe_cache_size == 0
    assert FinlightConfig(api_key="k", dedupe_cache_size=DEDUPE_CACHE_SIZE).dedupe_cache_size == DEDUPE_CACHE_SIZE
    assert [r for r in caplog.records if r.levelno == logging.WARNING] == []
    config = FinlightConfig(api_key="k", dedupe_cache_size=50_000)
    assert config.dedupe_cache_size == DEDUPE_CACHE_SIZE
    warnings = [r.getMessage() for r in caplog.records if r.levelno == logging.WARNING]
    assert warnings == ["finlight: dedupe_cache_size 50000 is above the maximum; using 10000"]
    FinlightClient(config=config)  # building a client does not warn again
    assert len([r for r in caplog.records if r.levelno == logging.WARNING]) == 1


async def test_cache_size_zero_turns_dedupe_off(ws_server: WsServer, fake_clock: FakeClock) -> None:
    stream = make(ws_server, fake_clock, dedupe_cache_size=0).stream()
    consumer = Consumer(stream)
    conn = await ws_server.next_connection()
    for _ in range(2):
        await conn.send(article_frame("article.created", "evt_1", ARTICLE))
    await consumer.wait_items(2)
    await stream.close()


async def test_a_dropped_duplicate_leaves_last_seen_alone(ws_server: WsServer, fake_clock: FakeClock) -> None:
    stream = make(ws_server, fake_clock).stream()
    consumer = Consumer(stream)
    conn = await ws_server.next_connection()
    await conn.send(article_frame("article.created", "evt_1", ARTICLE))
    await consumer.wait_items(1)
    seen = stream.last_seen_at
    later = copy.deepcopy(ARTICLE)
    later["availableAt"] = "2030-01-01T00:00:00.000Z"
    await conn.send(article_frame("article.created", "evt_1", later))
    await settle(0.05)
    assert len(consumer.items) == 1 and stream.last_seen_at == seen
    await stream.close()


# ---------------------------------------------------------------------------
# errors[].issue: the detail's issue, else its constraints joined with ", "
# ---------------------------------------------------------------------------


def test_issue_is_the_detail_issue_else_the_constraints_joined_with_comma() -> None:
    from finlight_client.errors import _issues_from

    issues = _issues_from([
        {"field": "a", "issue": "unknown field", "constraints": {"x": "one"}},
        {"field": "b", "constraints": {"x": "one", "y": "two"}},
        {"field": "c"},
    ])
    assert [i.issue for i in issues] == ["unknown field", "one, two", None]
