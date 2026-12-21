#!/usr/bin/env bash
# Local parity for forseti-api quality, OpenAPI, container, and security gates (CI-008).
# ci-jobs: python-quality openapi-diff container-lint container-iac container-build compose-smoke docs pins secrets-sast supply-chain suppressions scaffold-verify codeql dependency-review required
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "${ROOT}"

uv sync --frozen --all-groups
docker compose -f docker-compose.test.yml up -d --wait

uv run ruff format --check src tests
uv run ruff check src tests
uv run mypy . --exclude '(\.devops|\.venv|migrations|docs|\.github)' --strict --any-exprs-report /tmp/forseti-mypy-any
uv run python - <<'PY'
import sys
from pathlib import Path

lines = Path("/tmp/forseti-mypy-any/any-exprs.txt").read_text(encoding="utf-8").splitlines()
total_line = [ln for ln in lines if ln.strip().startswith("Total")]
if not total_line:
    sys.exit("missing Total line in mypy any-exprs.txt")
parts = total_line[-1].split()
anys = int(parts[1])
sloc = sum(
    sum(1 for ln in p.read_text(encoding="utf-8").splitlines() if ln.strip() and not ln.strip().startswith("#"))
    for folder in ("src", "tests")
    for p in Path(folder).rglob("*.py")
)
density = (anys * 1000.0) / max(sloc, 1)
print(f"mypy any density: {density:.3f} per 1K SLOC ({anys} any / {sloc} SLOC)")
if density >= 1.0:
    sys.exit(f"mypy any density {density:.3f} >= 1.0 per 1K SLOC")
PY
# Same scope as CI: "." resolves imports from the repository root. docs is a submodule.
PYLINT_ARGS=(. '--ignore=.devops,build,.gradle,.venv,.github,docs' '--ignore-paths=^(\./)?scripts(/|$)')
uv run pylint "${PYLINT_ARGS[@]}" --fail-under=9.5
uv run python - "${PYLINT_ARGS[@]}" <<'PY'
import json
import subprocess
import sys
from pathlib import Path


def findings(cmd: list[str]) -> list[dict[str, object]]:
    out = subprocess.run(cmd, capture_output=True, text=True, check=False)
    return json.loads(out.stdout or "[]")


# Same scope and sum as the CI gate "Code issues per KLoC": the whole repo, pylint plus ruff.
pylint = findings(["pylint", *sys.argv[1:], "--output-format=json", "--exit-zero"])
ruff = findings(
    ["ruff", "check", "src", "tests", "--extend-select", "D107", "--output-format=json"]
)
errors = [i for i in pylint if i.get("type") in ("error", "fatal")]
sloc = sum(
    sum(1 for ln in p.read_text(encoding="utf-8").splitlines() if ln.strip() and not ln.strip().startswith("#"))
    for folder in ("src", "tests")
    for p in Path(folder).rglob("*.py")
)
total = len(pylint) + len(ruff)
rate = (total * 1000.0) / max(sloc, 1)
print(f"code issues: pylint={len(pylint)} ruff={len(ruff)} rate={rate:.2f}/1K SLOC")
if errors:
    sys.exit(f"pylint errors found: {errors[:3]}")
if rate > 5.0:
    sys.exit(f"code issue rate {rate:.2f} > 5.0 per 1K SLOC")
PY
uv run pytest -q --cov-report=json
uv run python - <<'PY'
import json
import sys
from pathlib import Path

cov = json.loads(Path("coverage.json").read_text(encoding="utf-8"))["totals"]
num_br = int(cov.get("num_branches", 0))
cov_br = int(cov.get("covered_branches", 0))
br_pct = (cov_br * 100.0 / num_br) if num_br else 100.0
print(f"pure branch coverage: {br_pct:.2f}% ({cov_br}/{num_br})")
if br_pct < 95.0:
    sys.exit(f"pure branch coverage {br_pct:.2f}% < 95.0%")
PY
uv run interrogate . -e .devops -e .venv -e migrations -e docs -e .github --fail-under 95
uv run pydoclint src
uv run bandit -c pyproject.toml -r src -q
uv run pip-audit

uv run python - <<'PY'
import json
import subprocess
import sys

cc = json.loads(subprocess.check_output(["radon", "cc", "-j", "-s", "src", "tests"], text=True))
scores: list[int] = []


def walk_cc(node: object) -> None:
    if isinstance(node, dict):
        val = node.get("complexity")
        if isinstance(val, int):
            scores.append(val)
        for child in node.values():
            walk_cc(child)
    elif isinstance(node, list):
        for child in node:
            walk_cc(child)


walk_cc(cc)
worst = max(scores) if scores else 0
avg = sum(scores) / len(scores) if scores else 0.0
if worst > 8 or avg > 5.0:
    sys.exit(f"radon cc failed: worst={worst} avg={avg:.2f}")

mi = json.loads(subprocess.check_output(["radon", "mi", "-j", "src", "tests"], text=True))
indexes: list[float] = []


def walk_mi(node: object) -> None:
    if isinstance(node, dict):
        val = node.get("mi")
        if isinstance(val, (int, float)):
            indexes.append(float(val))
        for child in node.values():
            walk_mi(child)
    elif isinstance(node, list):
        for child in node:
            walk_mi(child)


walk_mi(mi)
lowest = min(indexes) if indexes else 100.0
mean = sum(indexes) / len(indexes) if indexes else 100.0
if lowest < 40.0 or mean < 60.0:
    sys.exit(f"radon mi failed: lowest={lowest:.2f} avg={mean:.2f}")
print(f"radon ok: worst_cc={worst} avg_cc={avg:.2f} min_mi={lowest:.2f} avg_mi={mean:.2f}")
PY

tmp_openapi="$(mktemp)"
trap 'rm -f "${tmp_openapi}"' EXIT
uv run python scripts/export-openapi.py "${tmp_openapi}"
diff -u openapi.json "${tmp_openapi}"
if git show origin/main:openapi.json >/dev/null 2>&1; then
	base_openapi="$(mktemp)"
	git show origin/main:openapi.json >"${base_openapi}"
	bash scripts/openapi-diff.sh "${base_openapi}" openapi.json
	rm -f "${base_openapi}"
fi

uv run python scripts/lint-doc-links.py
uv run python scripts/validate-yaml.py \
	.syft.yaml compose.yaml compose.smoke.yaml docker-compose.test.yml docker-compose.dast.yml \
	container-structure-test.yaml docs/issues.yml docs/guardrail-deviations.yml \
	docs/issues-sync-targets.yml .github/dependabot.yml \
	.github/workflows/*.yml
uv run python .github/scaffold/scripts/check-reusable-callers.py .github/workflows/*.yml
uv run python scripts/check_suppressions.py --base origin/main
sh scripts/check-submodule-pins.sh

# Amendment A1: ensure zero real index filename references exist in tracked files.
A1_TOKEN="guardrails""-index"
if git grep -nl "${A1_TOKEN}" -- ':!docs/guardrails' ':!.github/scaffold'; then
	echo "A1 failure: forbidden index filename token found in tracked files" >&2
	exit 1
fi

docker build -t forseti:local .
docker compose -f compose.yaml -f compose.smoke.yaml -p forseti-smoke up -d --build --wait
docker compose -f compose.yaml -f compose.smoke.yaml -p forseti-smoke down -v
bash scripts/check-ci-docker.sh
if [ "${RUN_ZAP:-0}" = "1" ]; then
	dast_down() {
		docker compose -f docker-compose.dast.yml -p forseti-dast down -v >/dev/null 2>&1 || true
	}
	trap dast_down EXIT
	docker compose -f docker-compose.dast.yml -p forseti-dast up -d --build --wait
	docker run --rm --network host \
		-v "${ROOT}/.zap:/zap/wrk:ro" \
		ghcr.io/zaproxy/zaproxy:stable@sha256:d0fa70b1d435b883ed66ab97f8b50a5406dc75e9fbaeef80a8884293c8f9437c \
		zap-baseline.py -t "http://127.0.0.1:${FORSETI_HOST_PORT:-8000}" -c rules.tsv -I
	dast_down
	trap - EXIT
fi
echo "forseti-api local CI ok"
