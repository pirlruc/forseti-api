# forseti-api

Backend service and container image for **Forseti** — the internal engineering guardrails browser and deviation tracker.

## Architecture

- **Runtime:** Python 3.13, FastAPI, PostgreSQL 18, Alembic migrations, `uvicorn`
- **Authentication:** Session + CSRF cookies for interactive browser endpoints; GitHub Actions OIDC JWT verification (`RS256`) for automated deviation ingestion
- **Static SPA serving:** Serves the built [`pirlruc/forseti-web`](https://github.com/pirlruc/forseti-web) bundle pinned via `web.lock` inside the single-origin runtime container image (`ghcr.io/pirlruc/forseti`)
- **Exposure:** Interactive UI/API stays private; only `POST /api/v1/reports` is exposed via an optional narrow tunnel route with dual-layer `(method, path)` enforcement

## Repository layout

- `docs/guardrails/` — pinned org guardrails submodule (`1.21.0`)
- `.github/scaffold/` — pinned repository scaffold submodule (`1.20.0`, `service` archetype)
- `docs/issues.yml` — authored backlog (synced via `issues-sync.py`)
- `docs/ai-agent-handoff.md` — living session handoff snapshot

## License

MIT — see [`LICENSE`](LICENSE). Security reporting: [`SECURITY.md`](SECURITY.md).
