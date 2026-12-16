# AI Agent Handoff

Living snapshot for the next agent. The authored backlog is [`docs/issues.yml`](issues.yml). Do not copy it here.

**Last updated:** 2026-12-16
**Last agent focus:** Added `RUN_ZAP=1` local DAST parity in `scripts/check-ci-local.sh` and `append-digests` in `release.yml` (`REL-PUB-005`) for `v0.2.7`.

---

## What this repo is

Public Python 3.13 / FastAPI / PostgreSQL 18 service (`pirlruc/forseti-api`) and container image (`ghcr.io/pirlruc/forseti`).

**Visibility rule (A1):** This repository is **public**. NEVER commit exported guardrails catalog files, guardrail text, or rationale here. All committed fixtures must be synthetic (`"guardrails_version": "0.0.0-synthetic"`).

## Pins

- `docs/guardrails`: annotated tag `1.21.0` (`8dc0fe022d8a87232ed30ecd394295bd99d2864b`)
- `.github/scaffold`: annotated tag `1.20.0` (`34a6801ce1fb5a65c2ee8b1ed45fb0bdb61a89a8`)
- `pydevops`: `3.11.1` (`efef9824f9c61698334a5926b79017babaf1add7`)
- `commondevops`: `v6.19.0` (`1a22d46de18ac1d0d427c708d455329da387fada`)
- `containerdevops`: `6.16.1` (`dd23f7c382691b2481641cd45c38bb0ef5ad3211`)

## Delivery status

| Item | Status |
|------|--------|
| Initial scaffold seed (`main`, `--archetype service`) | done |
| `FRS-API-001` API, Postgres 18 schema, OIDC ingest, container, CI | done (`v0.1.2` @ `e2a82e3`) |
| `FRS-API-002` Wave 2 hardening, migration `0002`, UX enablers, SBOM | done (`v0.2.4`) |
| `web.lock` -> `forseti-web` `v0.2.0` | done (`v0.2.5`) |
| `web.lock` -> `forseti-web` `v0.2.1` | done (`v0.2.6`) |
| Local `RUN_ZAP=1` DAST parity + `release.yml` `append-digests` (`REL-PUB-005`) | done (`v0.2.7`) |

## Verification

```bash
bash scripts/check-ci-local.sh
```

## Known pitfalls

- `pydevops` `3.11.1` runs `mypy . --strict --any-exprs-report` (`< 1.0 Any / 1K SLOC`), `radon` (`CC <= 8`, `MI >= 40`), and `interrogate` (`>= 95%`) across both `src/` and `tests/`. Keep test modules modular and use `forseti.jsonutil.loads_object` instead of `json.loads`.
- `.syft.yaml` excludes `.devops` and `.venv` so `syft`/`pip-audit` evaluate only the application dependency lock.
- Before `forseti-web` `v0.1.0` releases in P8.1, local Docker builds can inject built SPA assets via `docker build --build-context web-assets=../forseti-web/dist .`.
- `containerdevops` `6.16.1` fixes `verify-multiarch.sh` by passing `--platform` explicitly to `container-structure-test`, so `release.yml` runs full multi-arch CST.
- Production `compose.yaml` requires `POSTGRES_PASSWORD` and `FORSETI_SESSION_SECRET` in `.env`; CI and local smoke tests overlay `compose.smoke.yaml`.

## Suggested next work

- Track Phase 7/8 follow-up issues filed in `ops/*`, `guardrails`, `github-scaffold`, and `methodologies`.

*Last updated: 2026-12-15 — Wave 2 hardening and OpenAPI enablers (`FRS-API-002`).*
