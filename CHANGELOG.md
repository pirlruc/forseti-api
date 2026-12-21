# Changelog

All notable changes to `forseti-api` will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]


### Fixed

- The scheduled Scorecard and token-audit workflows start. GitHub rejected them, because the caller did not match the reusable workflow. The local checks now compare every caller with its pinned workflow.

## [0.3.1] - 2026-12-20

### Changed

- Bundle `forseti-web` v0.3.0. It fixes sign-out, expired sessions, "Load more", and the "Review expired" view, and it adds keyboard support. The API is unchanged.

### Fixed

- The local smoke test builds the image. Before, it could reuse an old one.

## [0.3.0] - 2026-12-20

### Upgrade notes

- No new migration. A 0.2.x database works in place.
- `/openapi.json` is no longer served. Use the `openapi.json` release asset.
- Set `FORSETI_TRUSTED_PROXIES` to the addresses of your reverse proxies. The older `FORSETI_TRUSTED_PROXY=true` still works, but it trusts any peer.
- Startup refuses a session secret that still has the `.env.example` placeholder.

### Security

- Keep used OIDC token IDs until no token with that ID can verify, in ingest and in `forseti purge-jti`. They could be purged while the token was still accepted.
- Lock unknown usernames exactly like known ones, so a login response no longer shows which accounts exist.
- Read the client address from the trusted end of `X-Forwarded-For`. The first entry, which a client can set, was used before.
- Match tunnel requests on the path the router uses, not on a normalized copy.
- Authenticate index uploads before reading the body, and stop reading at the size limit.
- Hide bound values in database error messages.
- Keep application files in the image owned by root, and separate the tunnel and database networks in `compose.yaml`.

### Added

- Declare the security schemes and the 401 and 403 responses in OpenAPI. `x-required-security-schemes` names what each route needs.
- `FORSETI_TRUSTED_PROXIES`, `FORSETI_HOST_PORT` (Compose), and `FORSETI_TEST_DB_PORT` (tests).
- Problem codes `invalid_request`, `method_not_allowed`, `bad_request`, `internal_error`, `jwks_unavailable`, and `tag_mismatch`.
- Log every rejected report, including rate limits and schema errors.
- Delete expired sessions, and sign-in records older than 90 days, at sign-in.

### Changed

- All errors use `application/problem+json`. Validation errors keep `detail` as a list but no longer repeat the submitted values.
- Facet counts ignore the facet's own filter, so the other choices stay visible.
- The release fails early when the tag and the package version differ.
- Bump `commondevops` to v6.20.1, `containerdevops` to 6.17.1, and `pydevops` to 3.11.4.

### Deprecated

- The `after_id` query parameter of `GET /api/v1/deviations` never had an effect. Use `cursor`.

### Fixed

- Page deviations by review date without skipping rows.
- Stop an import that overlaps an ingest from leaving the report in `pending_version`. Importing a known index again repairs reports already stuck.
- Compare `org_default` with the deviating guardrail's own threshold when guardrails in a pack share a key.
- Re-evaluate review findings in report diffs, guardrail details, and repeated ingests.
- Accept a repeated report that was stored with the pre-0.2.0 hash.
- Answer duplicate index entries, NUL characters, and out-of-range numbers with a 4xx instead of a 500.
- Refuse a fetched index whose version differs from the requested tag.
- Keep verifying tokens through a JWKS outage or one bad key, and answer 503 when no keys are available.
- Accept percent-encoded characters in the database password.
- Keep loggers enabled after in-process migrations.
- Report the real version in the API document. It said 0.1.2.
- Resolve a reused repository name to the repository that reported last.
- Let the `0002` downgrade run when guardrails share a threshold key.

### Removed

- `release-digests.yml`, which never ran. `release.yml` already adds the digest table.

## [0.2.7] - 2026-12-16

### Added

- Add opt-in `RUN_ZAP=1` OWASP ZAP baseline scan against `docker-compose.dast.yml` in `scripts/check-ci-local.sh`.
- Append container image index and multi-arch platform digests directly in `release.yml` (`append-digests` job) so `REL-PUB-005` digest tables are published automatically on tag releases.

### Fixed

- Pass explicit `:${{ github.event.release.tag_name }}` tag to `common-release-digests.yml` in `.github/workflows/release-digests.yml`.

## [0.2.6] - 2026-12-16

### Changed

- Pin `web.lock` to `pirlruc/forseti-web` `v0.2.1` (`forseti-web-dist.tar.gz` SHA-256 `ff6a12c2b13779488723eb7000fcf0b0c59781164c9102ac72487db82ee6488a`).

## [0.2.5] - 2026-12-15

### Changed

- Pin `web.lock` to `pirlruc/forseti-web` `v0.2.0` (`forseti-web-dist.tar.gz` SHA-256 `a5c45f19d5e5ac8f8a42ed16ef7f6044524a43949dc51f4e85b5f00b5fa452e0`).

## [0.2.4] - 2026-12-15

### Fixed

- Restore `release.yml` trigger to `push: tags: v*` so `common-release-sign.yml` creates the GitHub Release and signed assets cleanly, and move `common-release-digests.yml` to `.github/workflows/release-digests.yml` on `release: published`.

## [0.2.3] - 2026-12-15

### Fixed

- Mount `${{ github.workspace }}` read-only and redirect `syft -q dir:. -o cyclonedx-json` stdout to `forseti-sbom.cdx.json` on the host runner so non-root container UIDs do not hit permission denied.

## [0.2.2] - 2026-12-15

### Fixed

- Grant `packages: read` and log in to GHCR in the `release.yml` `prepare` job before pulling `ghcr.io/pirlruc/ci-supply-chain` to generate `forseti-sbom.cdx.json`.

## [0.2.1] - 2026-12-15

### Fixed

- Trigger `release.yml` on `release: published` and remove unsupported `tag` and `scripts_ref` inputs from `common-release-digests.yml` so release image, SBOM, cosign, and digest publishing complete cleanly.

## [0.2.0] - 2026-12-15

### Security

- Always run `password_matches` in `attempt_login` even when `user is None` so dummy Argon2id verification is never short-circuited.
- Replace `tmpfs` and `trust` auth in `compose.yaml` with named `pgdata` volume, required `POSTGRES_PASSWORD`, required `FORSETI_SESSION_SECRET`, and `CLOUDFLARED_TUNNEL_TOKEN` (with `compose.smoke.yaml` for CI smoke).
- Add `threading.Lock` and bounded stale-key eviction to `LoginThrottle` and `SlidingWindowLimiter`.
- Offload blocking OIDC verification and DB ingest/upload work from the asyncio event loop via `anyio.to_thread.run_sync`.
- Emit redacted `report_rejected` audit logs on `OidcError` and opportunistically purge expired `oidc_jti` rows during ingest.

### Fixed

- Use Postgres `ON CONFLICT` / savepoints for concurrent repo/report upserts and return `409 version_conflict` on duplicate catalog tag/commit conflicts.
- Compute `payload_sha256` from canonicalized JSON (`sort_keys=True`) for idempotent repeat detection.
- Handle empty `.sha256` assets cleanly in `fetcher.py` without `IndexError`.
- Dynamically evaluate `review_expired` and `review_due_30d` against today's UTC date in dashboard and repo queries.
- Migration `0002_wave2_schema`: allow shared threshold keys across multiple guardrails (`uq_thresholds_version_pack_key_gid`), convert `CHAR(40)` commit columns to `VARCHAR(40)`, and align `Guardrail.search` ORM `Computed(...)`.
- Escape `%` and `_` in `ilike` search, align cursor rank rounding with DB-returned `rounded_rank`, prevent cross-repo diffs, preserve duplicate `(gid, key)` deviations in diffs, cache SPA assets and return `404` for missing `/assets/*`, eliminate N+1 queries in `list_repos` / `list_repo_reports`, and cache `expected_head_revision` in `readyz`.
- Add bounded retries to `Dockerfile` `web-assets-fetch` download (`CI-054`).

### Added

- Backward-compatible OpenAPI 3.1 enablers: `total` on `GuardrailSearchPage` and `DeviationsPage`, active filter params on `/api/v1/guardrails/facets`, `review_after` and `sort` on `/api/v1/deviations`, semver-sorted version lists/history, and `guardrails_version_tag` on reports.
- Release CycloneDX SBOM generation (`forseti-sbom.cdx.json`), `common-release-digests.yml`, `containerdevops 6.16.1` with multi-arch CST re-enabled, and scheduled `scorecard.yml` + `token-audit.yml`.

## [0.1.2] - 2026-12-15

### Fixed

- Omit optional per-platform `structure_test_config` in `release.yml` to avoid the `containerdevops@6.15.0` `verify-multiarch.sh` `DOCKER_DEFAULT_PLATFORM` mismatch on `linux/arm64`, while keeping `DOCKER-TEST-002` multi-arch smoke verification (`python --version`) in `release.yml` and full `container-structure-test` enforcement in `ci.yml`.

## [0.1.1] - 2026-12-15

### Fixed

- Pass `verify_command: "/app/.venv/bin/python --version"` to `container-publish.yml` so multi-arch `DOCKER-TEST-002` verification succeeds on the `FROM scratch` runtime image without `/bin/true`.

### Added

- FastAPI service (`forseti`) with PostgreSQL 18 schema, `pg_trgm`, generated weighted `tsvector` full-text search, and `current_deviations` SQL view (`FRS-API-001`).
- GitHub Actions OIDC RS256 report ingestion (`POST /api/v1/reports`) with dual-layer tunnel scoping, 256 KiB streaming body limit, per-IP and per-repository rate limits, transactional `oidc_jti` replay cache, and `pending_version` promotion on catalog import.
- Argon2id session authentication with HMAC-SHA256 cookie/CSRF digests, exponential lockout throttle, and redacted JSON structured logging.
- Admin catalog import via multipart JSON upload and SHA-256-verified GitHub Releases fetch, plus CLI (`forseti migrate`, `create-admin`, `import-index`, `fetch-guardrails`, `purge-jti`).
- Hardened multi-stage runtime container (`ghcr.io/pirlruc/forseti`, non-root UID `10001`, read-only root filesystem, `< 300 MB`), Compose stacks, OpenAPI 3.1 contract, and CI/release workflows.
