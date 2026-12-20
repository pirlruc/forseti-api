# forseti-api

Backend service and single-origin runtime container (`ghcr.io/pirlruc/forseti`) for **Forseti** — the internal engineering guardrails browser and deviation tracker.

## Architecture

- **Runtime:** Python 3.13, FastAPI, SQLAlchemy 2, Alembic, PostgreSQL 18 (`pg_trgm` + generated weighted `tsvector`), `uvicorn`.
- **Interactive authentication:** Argon2id passwords, HMAC-SHA256 session and CSRF digests (`__Host-forseti_session` / `__Host-forseti_csrf` over HTTPS), exponential login lockout, and RFC 9457 `application/problem+json` error responses. See [Authentication](#authentication).
- **Automated OIDC ingestion (`POST /api/v1/reports`):** Verifies GitHub Actions RS256 OIDC bearer tokens against GitHub's JWKS, enforces repository owner and tag policies, caps bodies at 256 KiB, rate-limits per IP and per `repository_id`, prevents `jti` replay transactionally, and computes deviation findings (`unknown_id`, `deprecated_id`, `review_expired`, `review_due_30d`, `missing_epic`, `threshold_mismatch`).
- **Dual-layer tunnel isolation:** `TunnelScopeGate` rejects any request carrying `Cf-Connecting-Ip`, `CF-Ray`, or `CDN-Loop` unless `(method, path)` is in `FORSETI_PUBLIC_PATHS` (default `POST:/api/v1/reports,GET:/api/v1/healthz`).
- **Bundled SPA:** Serves the pinned [`pirlruc/forseti-web`](https://github.com/pirlruc/forseti-web) build (`web.lock`) from `/app/web`.

## Authentication

| Routes | Credentials |
|--------|-------------|
| `POST /api/v1/auth/login`, `GET /api/v1/healthz`, `GET /api/v1/readyz`, static web files | None |
| `POST /api/v1/reports` | GitHub Actions OIDC bearer token |
| Every other `GET` | Session cookie |
| Every other `POST` | Session cookie and the `x-csrf-token` header |

Create an account with `forseti create-admin`. There is no self-registration.

### Client addresses behind a proxy

Rate limits use the client address. List your reverse proxies so that only they can forward it:

```bash
FORSETI_TRUSTED_PROXIES=192.0.2.10,198.51.100.0/24
```

Forseti then takes the last `X-Forwarded-For` entry that is not one of those proxies. Requests from any other peer use the peer address. `FORSETI_TRUSTED_PROXY=true` is the older setting. It accepts the header from any peer, so use it only when nothing but the proxy can reach the service.

## Container Hardening

The runtime image runs as numeric UID/GID `10001:10001` with `--read-only` root filesystem (`tmpfs` at `/tmp`), `--cap-drop ALL`, `no-new-privileges:true`, and an HTTP `HEALTHCHECK` against `http://127.0.0.1:8000/api/v1/healthz`. Application files belong to root. At container startup `forseti serve` runs the migrations under a PostgreSQL advisory lock before it starts `uvicorn`.

## Backup and Restore (`pgdata` Volume)

`compose.yaml` persists PostgreSQL state in the named volume `pgdata`. Back up and restore using `pg_dump` / `pg_restore` against the running `db` service:

```bash
# Backup logical dump
docker compose exec -T db pg_dump -U "${POSTGRES_USER:-forseti}" -Fc "${POSTGRES_DB:-forseti}" > forseti-db.dump

# Restore into a fresh volume
docker compose exec -T db pg_restore -U "${POSTGRES_USER:-forseti}" -d "${POSTGRES_DB:-forseti}" --clean --if-exists < forseti-db.dump
```

## Local Verification

```bash
cp .env.example .env
bash scripts/check-ci-local.sh
```

Set `FORSETI_TEST_DB_PORT` or `FORSETI_HOST_PORT` when ports 54330 or 8000 are already in use.

## License

MIT — see [`LICENSE`](LICENSE). Security reporting: [`SECURITY.md`](SECURITY.md).
