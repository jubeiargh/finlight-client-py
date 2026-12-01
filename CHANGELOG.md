# Changelog

## 2.4.2

Docs only: pinned install line, README fixes; no code changes.

- README: install with `pip install "finlight-client<3"`. 3.x speaks finlight API v3 only.
- README: note at the top that 2.x speaks API v2, with links to 3.x and the migration guide.
- README: the Flask webhook example answers 400 instead of 500 when the `X-Webhook-Signature` header is missing.
