# Changelog

All notable changes to `forseti-api` will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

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
