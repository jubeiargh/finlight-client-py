# Contract kit changelog

## 3.1.0-rc.2 (2026-12-07)

- REST v3 (2.1) rejects unknown request fields instead of removing them silently: 400 `VALIDATION_FAILED`, one
  `errors[]` entry per field, with the issue texts of stream subscribe and webhook criteria. Search body:
  `renamed to languages`, `renamed to hasContent`, `renamed to sources` for the v2 names,
  `use include with payloadVersion 3` for `includeContent`, `includeEntities`, `includeEvents` and `extended`,
  `unknown field` for any other key. Lookup query strings: `unknown field`
  for any parameter the route does not take (`/v3/companies/{companyId}` and `/v3/sources` take none). Such a
  request is counted like every failed validation.
- A search body with a key issue and a value issue (`{"language": "en", "minRelevance": 2}`) is answered with both
  entries in one 400, key issues first, the same entries stream subscribe (3.2) and webhook criteria (4.1) give.
- Several issues of one field are joined with `, ` on every channel, as REST always did. Stream subscribe and webhook
  criteria joined them with `; ` before.
- R-12 (`fixtures/requests/search-unknown-key.json`) records the server's answer: 400 problem+json with
  `errors[0]` = `{field: "eventType", issue: "unknown field"}` instead of a 200 with the filter ignored. Clients
  still reject unknown keys locally before sending.

## 3.1.0-rc.1 (2026-12-07)

- WebSocket article frames (3.3) carry `eventId`, `occurredAt` and, on `article.updated`, `changedFields`, with the
  semantics of the webhook envelope (4.1); no `subscriptionId`. The initial push carries them too (`article.created`,
  `occurredAt` = `availableAt`, `firstSeenAt` if absent). `eventId` is per account and channel (account, channel, article, event, `occurredAt`): the same on every
  enriched connection of the account (enriched and raw differ), a re-subscribe replays the first push with the same
  `eventId` (a deduping client drops it even if the new `include` adds fields), so the first push, a later live `article.created` and the push replayed after reconnect
  or rotation share it. Dedupe on `eventId` replaces event + `data.id` + payload (S-04).
- WebSocket subscribe (3.2): `includeEvents` is answered like `includeContent`, `includeEntities` and `extended`
  (`use include with payloadVersion 3`) on enriched; on raw it stays `unknown field`. Before it was `unknown field`
  on both.
- Webhook criteria (4.1) on v3 are the filter contract of 2.2 plus `includeUpdates` (raw: the raw subset). Old names,
  unknown fields, v2 switches and REST-only keys are rejected with 400 and `details`. A payload version switch
  translates the renamed filters or answers 409.
- Stream subscribe (3.2): `optInSources` applies to the initial push only; live delivery does not honor it yet.
- WebSocket subscribe (3.2) runs on the filter contract of `POST /v3/articles/search`: `languages` (list, several
  languages deliver live) replaces `language`, `hasContent` replaces `excludeEmptyContent`, and the enrichment filters
  work on the stream. Raw takes `query`, `sources`, `excludeSources`, `sourceTypes`, `excludeSourceTypes`, `languages`.
- Unknown subscribe keys are rejected with `VALIDATION_FAILED` (`unknown field`, `renamed to ...`,
  `not available on a stream`, `not available on raw`) instead of dropped silently.
- Every v3 `VALIDATION_FAILED` detail is `{field, issue, constraints: {<field>: <issue>}, allowedValues?}`. S-07, S-08
  and S-29 change accordingly (the raw include issue is `raw delivers the skeleton only: <values>`).
- A query-language error on subscribe is `VALIDATION_FAILED` with the REST field names; `SEARCH_FAILED` is only for a
  failing search. Source conflicts fail like REST.
- R-13, R-14 and all subscribe frames send `languages: ["en"]`. New sessions S-30 (renamed field), S-31 (key not
  available on a stream), S-32 (bad query).
- `publishedAt` is never epoch 0 any more. When the source gives no usable publish time (none, invalid, or before
  1990), the server delivers the `firstSeenAt` value; null only when the article has neither. contract.md 2.5
  `publishedAt` says so.
- D-07 (`fixtures/decode/legacy-values.json`): `publishedAt` is now null (the legacy document has epoch 0 and no
  ingest time). Wire shape unchanged, the field was nullable before.
- D-07 is now titled "Legacy values" (it no longer describes values delivered as they are).
- contract.md 2.5 `revisedAt`: null when it equals the source's publish time (the stored value, not the delivered
  `publishedAt`). The server also drops a revision before 1990. `publishedAt` notes that sorting and filtering use
  the stored value, so articles indexed before the rule can still sort and filter as 1970 until reindexed.

## 3.0.0-rc.6 (2026-11-25)

- Clients keep no cache of company records. The config option for its size (`companyCacheSize` and its
  per-language names) is gone, and a 304 is never answered with a stored record.
- `companies.get` sends `If-None-Match` only with the caller's `ifNoneMatch`; a 304 returns "not modified"
  (the language null). `cacheInfo(record)` still exposes `ETag` and `Cache-Control`, so callers can cache
  the records themselves.
- R-08: without a caller `ifNoneMatch` no `If-None-Match` header is sent.
- R-09: the clause "when the SDK revalidates its own cached copy it returns that record" is removed.
- contract.md 2.6: states that clients do not cache and that a 304 also costs 1 credit.
- contract.md 2.3 and 2.4: the article lookups no longer "reach every article". By id and by link, an article
  from a custom source needs the custom-source grant, and the article must lie in the plan's date window;
  otherwise 404 `NOT_FOUND`, the same as an unknown article. Wire shapes are unchanged.
- conformance.md E-03: the expected `errors[].field` is `badQuery`, as in the fixture, contract.md 2.8 and the
  server (the text said `query`). Text only, the fixture is unchanged.
- contract.md 3.2: the raw stream checks the query on subscribe too. The query is compiled as it will be stored;
  a query that cannot be built is answered with `connection.error` `SEARCH_FAILED` (the query error as `message`)
  and the connection is closed, like a failed initial search on the enriched stream. Nothing is stored.
  Text only, no new fixture.
- contract.md 2.6: a `q` that is empty or only whitespace counts as not given (the server trims it), so it is the
  "neither" case of `q` xor `ids` (400). Clients refuse it before sending. Text only, no new fixture.

## 3.0.0-rc.5 (2026-11-24)

- Every lookup request (`/v3/companies`, `/v3/companies/{companyId}`, `/v3/sources`) costs 1 credit,
  a 304 and error answers included.
