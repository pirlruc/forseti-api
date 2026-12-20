# AI Agent Handoff

Living snapshot for the next agent. The authored backlog is [`docs/issues.yml`](issues.yml). Do not copy it here.

**Last updated: 2026-12-20 — `FRS-API-003`.*
**Last agent focus:** `FRS-API-003` security, data correctness, and error handling (`v0.3.0`).

---

## What this repo is

Public Python 3.13 / FastAPI / PostgreSQL 18 service (`pirlruc/forseti-api`) and container image (`ghcr.io/pirlruc/forseti`).

**Visibility rule (A1):** This repository is **public**. NEVER commit exported guardrails catalog files, guardrail text, or rationale here. All committed fixtures must be synthetic (`"guardrails_version": "0.0.0-synthetic"`).

## Pins

- `docs/guardrails`: annotated tag `1.21.0` (`8dc0fe022d8a87232ed30ecd394295bd99d2864b`)
- `.github/scaffold`: annotated tag `1.20.0` (`34a6801ce1fb5a65c2ee8b1ed45fb0bdb61a89a8`)
- `pydevops`: `3.11.4` (`7fa606a1fea58cd82dd221a0befe37925bac22a5`)
- `commondevops`: `v6.20.1` (`b42163fe5b4b922f545fb1811d0397ac1d70af08`)
- `containerdevops`: `6.17.1` (`0932e93c135aff3a2fc90c358cd45a8cdbc13f4a`)

## Delivery status

| Item | Status |
|------|--------|
| Initial scaffold seed (`main`, `--archetype service`) | done |
| `FRS-API-001` API, Postgres 18 schema, OIDC ingest, container, CI | done (`v0.1.2` @ `e2a82e3`) |
| `FRS-API-002` Wave 2 hardening, migration `0002`, UX enablers, SBOM | done (`v0.2.4`) |
| `web.lock` -> `forseti-web` `v0.2.0` | done (`v0.2.5`) |
| `web.lock` -> `forseti-web` `v0.2.1` | done (`v0.2.6`) |
| Local `RUN_ZAP=1` DAST parity + `release.yml` `append-digests` (`REL-PUB-005`) | done (`v0.2.7`) |
| `FRS-API-003` Data correctness, security, and error handling | done (`v0.3.0`) |
| `web.lock` -> `forseti-web` `v0.3.0` | done (`v0.3.1`) |

## Verification

```bash
bash scripts/check-ci-local.sh
```

If port 54330 or 8000 is taken, set `FORSETI_TEST_DB_PORT` or `FORSETI_HOST_PORT`.

Release by pushing an annotated tag only. `common-release-sign.yml` creates the GitHub Release, and an existing release makes it fail. Bump `version` in `pyproject.toml` first: the tag must match.

## Known pitfalls

- CI lints the whole repository with `pylint .`. Import test helpers as `tests.conftest` and `tests.support`, because bare names fail there. An extra `sys.path` entry in `pyproject.toml` makes pylint stop with a fatal error and no score.
- `check_suppressions.py` compares commits with `main`. Commit before you rely on its result.
- The OpenAPI gate treats a new `security` entry or a retyped 422 `detail` as breaking. Route requirements are in `x-required-security-schemes`, and `detail` stays a list for validation errors.
- Ingest takes a shared advisory lock and import an exclusive one (`catalog_lock.py`). Any new code that changes the catalog must take the exclusive lock.
- SQLAlchemy `text()` scalars are typed `Any` and count against the mypy density gate. Use `select()` in tests.
- `pydevops` runs `mypy . --strict --any-exprs-report` (`< 1.0 Any / 1K SLOC`), `radon` (`CC <= 8`, `MI >= 40`), and `interrogate` (`>= 95%`) across both `src/` and `tests/`. Keep test modules modular and use `forseti.jsonutil.loads_object` instead of `json.loads`.
- `.syft.yaml` excludes `.devops` and `.venv` so `syft`/`pip-audit` evaluate only the application dependency lock.
- To test an unreleased SPA, inject its build via `docker build --build-context web-assets=../forseti-web/dist .`.
- Pass `--build` to every local `docker compose up`. Without it, Compose reuses an old image and the smoke test checks the wrong version.
- `verify-multiarch.sh` passes `--platform` to `container-structure-test`, so `release.yml` runs full multi-arch CST.
- Production `compose.yaml` requires `POSTGRES_PASSWORD` and `FORSETI_SESSION_SECRET` in `.env`; CI and local smoke tests overlay `compose.smoke.yaml`.

## Suggested next work

- Deploy `v0.3.1` to the homelab LAN.

*Last updated: 2026-12-20 — `FRS-API-003`.*
