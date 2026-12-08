# Changelog

## 3.1.0 (unreleased)

The stream takes the same filters as search. Only the renamed stream filters break; everything else is additive.

Built and tested against the finlight API v3 contract kit 3.1.0-rc.2.

### Breaking

- `stream()` and `raw_stream()`: `language` (one string) is now `languages` (a list, `["en"]` by default on the server, several languages are delivered live).
- `stream()` only: `exclude_empty_content` is now `has_content`. `raw_stream()` never had `exclude_empty_content` and takes no `has_content` (raw is delivered before tagging).
- Why a minor release: since the server update for this release, the v3 stream rejects the old names with `VALIDATION_FAILED` (no aliases), so code with the old names fails at runtime on any SDK version. The SDK now raises `FinlightValidationError` for them before the dial, with the issue `renamed to languages` or `renamed to has_content`.

### Added

- One filter set for `articles.search`, `stream()` and `raw_stream()`: the typed dicts `ArticleFilters` (19 filters), `RawFilters` (the 6 raw filters), `SearchChannel`, `SearchParams`, `StreamParams` and `RawStreamParams`, and the key lists `ARTICLE_FILTER_KEYS` and `RAW_FILTER_KEYS`. `stream()` now takes `languages`, `has_content`, `roles`, `min_relevance`, `event_types`, `event_directions`, `min_importance`, `sectors`, `company_countries` and `exchanges`; `raw_stream()` takes `languages`. The methods take `**params: Unpack[...]`, so a type checker rejects a raw filter that raw does not take.
- `client_nonce` on `stream()` and `raw_stream()`. When set, exactly this value is sent on every connection of the stream (also after a reconnect or a rotation). Without it the SDK makes one per connection, as before. An empty `client_nonce` (`""`) is rejected locally with `FinlightValidationError`.
- Frame metadata on `StreamEvent`: `event_id`, `occurred_at`, `payload_version` and `changed_fields` (each `None` when the frame has none). Existing fields and the way you build a `StreamEvent` do not change.
- `DEDUPE_CACHE_SIZE` (10000), the most `eventId` values a stream remembers.
- Unknown keywords raise `FinlightValidationError` (still a `TypeError`) with `param` set to the key and the issue text of the contract, for example `stream parameter "limit": not available on a stream`, `raw_stream parameter "roles": not available on raw: raw is delivered before tagging`, `search parameter "extended": use include with payloadVersion 3`. Before, an unknown keyword was a bare `TypeError`.
- A `payload_version` you set on `stream()` or `raw_stream()` is refused locally with the issue `set by the SDK; leave it out` (the SDK sends `payloadVersion` 3 itself).

### Changed

- Duplicates are dropped by `eventId` (contract 3.3), one cache per stream. It survives reconnects and rotations and is never shared between streams. A frame without `eventId` is delivered without dedupe. Before, the key was the event name, the article id and a hash of the data.
- `dedupe_cache_size` defaults to 10000 (was 1000). A larger value is capped to 10000 with one warning when the config is built. `0` turns dedupe off.
- `include=None` on `raw_stream()` is accepted and means not set, like every `None` (it was a `TypeError` before).
- `languages=[]` and `min_relevance` outside 0 to 1 are checked locally on streams too, as on search.
- `errors[].issue`: when a detail has no `issue`, its constraint texts are joined with `, ` (they were joined with `; `).
- `published_at` is `None` for articles that had epoch 0 as publish date (the server no longer sends it; the SDK delivers what it gets).

## 3.0.0 (2026-11-29)

**Breaking release.** 3.0.0 speaks only the finlight API v3 (REST `/v3`, WebSocket `payloadVersion` 3,
v3 webhooks). Code written for 2.x does not run unchanged. To stay on 2.x, pin `finlight-client<3`.
Migration guide: https://docs.finlight.me/migration/v2-to-v3

Contract kit: 3.0.0-rc.6.

### Removed

- Everything from API v1 and v2: `FinlightApi`, `ApiConfig`, `ArticleService`, `SourcesService`,
  `WebSocketClient`, `RawWebSocketClient`, `WebhookService`, the v2 models and parameter classes.
- `setup.py` (the package is built from `pyproject.toml`).
- Python 3.7 to 3.9.
- Since the release candidate for contract kit 3.0.0-rc.6: the SDK's own company cache.
  `FinlightConfig.company_cache_size` and `CacheInfo.not_modified` are gone; `companies.get` no longer
  keeps records or revalidates them on its own. `cache_info(record)` (`etag`, `cache_control`) and the
  `if_none_match` option stay.

### Added

- `FinlightClient` and `FinlightConfig` with `articles.search`, `articles.search_all`
  (`SearchAllResult`), `articles.get`, `articles.get_by_link`, `companies.search`, `companies.get_many`,
  `companies.get` (`cache_info(record)`, your own `if_none_match`) and `sources.list`. Lists carry `skipped`
  (`SkippedEntry`) for entries that could not be read.
  Lookups (`companies.*`, `sources.list`) cost 1 credit per call from the same monthly quota and burst
  limit as articles (`get_many` 1 per call); a 304 answer and errors cost 1 credit too.
  The SDK keeps no cache of company records: `companies.get` sends `If-None-Match` only with your
  `if_none_match` and returns `None` on a 304. To save credits, keep the records yourself and do not call
  again within `max-age`.
- `client.stream(...)` and `client.raw_stream(...)` return a `FinlightStream` (async iterator of
  `StreamEvent`): ping and pong watchdog, rotation before the 2 hour limit, the same subscribe after every
  reconnect, duplicate filter, `takeover` option, typed terminal errors (`PreemptedError`).
  Hooks get info objects: `on_admitted(AdmittedInfo)`, `on_reconnect(ReconnectInfo)`,
  `on_error(FinlightError)`, `on_quota_wait(QuotaWaitInfo)`.
- The reconnect backoff starts again from the base only after a pong or an article arrived on the
  connection. `connection.admitted` alone does not reset it (it comes before the subscribe is checked).
- Rotation opens the new connection before closing the old one. If that dial is refused or fails (for
  example 403 at a connection limit of 1, a network error or a 5xx), the stream closes the old connection
  and dials again at once, without `on_error`. Only a second failure waits as usual. A 401, missing
  WebSocket access or an exhausted quota with `quota_reconnect=False` still end the stream.
- When the monthly WebSocket quota is exhausted (dial 403 "quota exceeded" or `connection.preempted`
  with reason `quota_exceeded`), the stream tries again every hour until the quota allows it, logging a
  warning and calling `on_quota_wait` each time. On by default; `quota_reconnect=False` ends the stream
  with the error instead; `quota_reconnect_interval` sets the interval. A preempt with reason
  `connection_limit` stays terminal.
- `Webhooks.construct_event`, `Webhooks.construct_event_from_values` and `Webhooks.verify_signature`
  (`DEFAULT_WEBHOOK_TOLERANCE` 300 s). A correctly signed body that is not `payloadVersion` 3 returns
  `WrongPayloadVersion` (answer it with 2xx). Verification failures carry a snake_case `reason`.
- Errors: `FinlightApiError` (with `api_kind`) and one subclass per kind, `FinlightValidationError`
  (`param`), `FinlightNetworkError`, `FinlightTimeoutError`, `FinlightDecodeError` (`path`, `raw`),
  `WebhookVerificationError`, `PreemptedError`. Every error has a `kind` string.
- Retries: up to 3 for 5xx, network errors and timeouts; never for 400, 401, 403, 404 and monthly 429.
  A monthly 429 fails at once on REST, also inside `search_all`.
  A burst 429 waits exactly `Retry-After` (10 s without it) and retries once.
  This is on by default (`retry_on_burst="once"`); set `retry_on_burst="off"` to turn it off.
- `articles.search`, `articles.search_all`, `stream` and `raw_stream` take `source_types` and
  `exclude_source_types` (`sourceTypes`, `excludeSourceTypes`). The streams send them only when set. An
  unknown value ends a stream with `ValidationFailedError` (field `sourceTypes`, `allowed_values`), without
  a reconnect. Servers older than this filter drop the keys silently.
- Vocabulary constants (`EventType`, `CompanyRole`, `IncludeBlock`, `SortOrder`, `SourceType`,
  `RateLimitType`, ...) as plain strings; unknown values are kept. `SourceType` has 7 values: `newswire`,
  `press_release`, `financial_media`, `general_media`, `aggregator`, `blog`, `government`.
  `source.type` and `Source.type` are `None` when the source is not classified.
- `py.typed`, `User-Agent: finlight-client-python/3.0.0` and `x-client-version` on every request.
- Conformance suite: the shared API v3 contract kit runs in pytest (`CONFORMANCE.md`).

### Requirements

- Python 3.10+, `requests` 2.31+, `pydantic` 2.7+, `websockets` 15.0+.
