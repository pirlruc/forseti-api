# AI Agent Handoff

Living snapshot for the next agent. The authored backlog is [`docs/issues.yml`](issues.yml). Do not copy it here.

**Last updated:** 2026-12-15
**Last agent focus:** Omitted optional per-platform CST in `release.yml` (`v0.1.2`) while keeping `DOCKER-TEST-002` multi-arch smoke checks and `ci.yml` CST enforcement.

---

## What this repo is

Public Python 3.13 / FastAPI / PostgreSQL 18 service (`pirlruc/forseti-api`) and container image (`ghcr.io/pirlruc/forseti`).

**Visibility rule (A1):** This repository is **public**. NEVER commit exported guardrails catalog files, guardrail text, or rationale here. All committed fixtures must be synthetic (`"guardrails_version": "0.0.0-synthetic"`).

## Pins

- `docs/guardrails`: annotated tag `1.21.0` (`8dc0fe022d8a87232ed30ecd394295bd99d2864b`)
- `.github/scaffold`: annotated tag `1.20.0` (`34a6801ce1fb5a65c2ee8b1ed45fb0bdb61a89a8`)
- `pydevops`: `3.11.1` (`efef9824f9c61698334a5926b79017babaf1add7`)
- `commondevops`: `v6.19.0` (`1a22d46de18ac1d0d427c708d455329da387fada`)
- `containerdevops`: `6.15.0` (`d68ecd9aee85456463a8295e48d410ea66001779`)

## Delivery status

| Item | Status |
|------|--------|
| Initial scaffold seed (`main`, `--archetype service`) | done |
| `FRS-API-001` API, Postgres 18 schema, OIDC ingest, container, CI | done (local verified, `web.lock` pinned to `forseti-web` `v0.1.0`, opening PR for `v0.1.0` release) |

## Verification

```bash
bash scripts/check-ci-local.sh
```

## Known pitfalls

- `pydevops` `3.11.1` runs `mypy . --strict --any-exprs-report` (`< 1.0 Any / 1K SLOC`), `radon` (`CC <= 8`, `MI >= 40`), and `interrogate` (`>= 95%`) across both `src/` and `tests/`. Keep test modules modular and use `forseti.jsonutil.loads_object` instead of `json.loads`.
- `.syft.yaml` excludes `.devops` and `.venv` so `syft`/`pip-audit` evaluate only the application dependency lock.
- Before `forseti-web` `v0.1.0` releases in P8.1, local Docker builds can inject built SPA assets via `docker build --build-context web-assets=../forseti-web/dist .`.
- `containerdevops@6.15.0` `verify-multiarch.sh` passes `DOCKER_DEFAULT_PLATFORM=linux/arm64` to `container-structure-test`, which ignores it and errors on `linux/arm64`; keep `structure_test_config` in `ci.yml` `container-build` and omit it in `release.yml` while keeping `verify_platforms: true` and `verify_command: "/app/.venv/bin/python --version"`.

## Suggested next work

- Complete `forseti-web` (`FRW-WEB-001`) and P7 local end-to-end integration.
- In P8.2, pin `web.lock` and `Dockerfile` `web-assets` stage to released `forseti-web` `v0.1.0`, merge PR, and release signed `ghcr.io/pirlruc/forseti:0.1.0`.

*Last updated: 2026-12-08 — implemented `FRS-API-001` on `feature-api-v0-1-0`.*
