<!-- Generated from .cursor/ by scripts/render-agent-instructions.py. Edit the source under .cursor/, then re-run that script. -->

# Agent instructions

`.cursor/rules/*.mdc` is the source of truth. This file is its always-on
projection for every agent that reads AGENTS.md (https://agents.md/): Cursor,
Claude Code through CLAUDE.md, Antigravity, and Codex. If both are in context,
follow the rules once. Edit the `.mdc` files and re-run
`scripts/render-agent-instructions.py`.

## Where each tool finds the rest

| Item | Cursor | Claude Code | Antigravity |
|------|--------|-------------|-------------|
| Glob-scoped rules | `.cursor/rules/*.mdc` | `.claude/rules/*.md` | `.agents/skills/<name>/` |
| Workflow skills | `.cursor/skills/` | `.claude/skills/` | `.cursor/skills/` via `skills.json` |
| Roles | `.cursor/agents/` | `.claude/agents/` | `role-*` skills in the plugin |
| MCP servers | `.cursor/mcp.json` | `.mcp.json` | the plugin's `mcp_config.json` |

The Antigravity plugin is `.agents/plugins/scaffold/` and `skills.json` is in `.agents/`.
Only the Cursor column is edited by hand. `.agents/skills` keeps
`disable-model-invocation` because Cursor already attaches that text by glob;
Antigravity ignores the field. Glob-scoped rules are indexed in
[SKILLS.md](SKILLS.md) (https://agentskills.io/specification).

- [public-docs-hygiene](.agents/skills/public-docs-hygiene/SKILL.md)
- [continuous-improvement](.agents/skills/continuous-improvement/SKILL.md)
- [python-quality-gates](.agents/skills/python-quality-gates/SKILL.md)
- [container-images](.agents/skills/container-images/SKILL.md)
- [dependency-updates](.agents/skills/dependency-updates/SKILL.md)
- [supply-chain-artifacts](.agents/skills/supply-chain-artifacts/SKILL.md)
- [release-publish](.agents/skills/release-publish/SKILL.md)
- [android-quality-gates](.agents/skills/android-quality-gates/SKILL.md)
- [ansible-roles](.agents/skills/ansible-roles/SKILL.md)
- [compose-ui](.agents/skills/compose-ui/SKILL.md)
- [cpp-quality-gates](.agents/skills/cpp-quality-gates/SKILL.md)
- [java-quality-gates](.agents/skills/java-quality-gates/SKILL.md)
- [jni-native](.agents/skills/jni-native/SKILL.md)
- [kotlin-quality-gates](.agents/skills/kotlin-quality-gates/SKILL.md)
- [lean-proofs](.agents/skills/lean-proofs/SKILL.md)
- [mcp-quality-gates](.agents/skills/mcp-quality-gates/SKILL.md)
- [node-quality-gates](.agents/skills/node-quality-gates/SKILL.md)
- [opentofu-iac](.agents/skills/opentofu-iac/SKILL.md)
- [protobuf-quality-gates](.agents/skills/protobuf-quality-gates/SKILL.md)
- [rust-quality-gates](.agents/skills/rust-quality-gates/SKILL.md)
- [shell-quality-gates](.agents/skills/shell-quality-gates/SKILL.md)
- [sops-secrets](.agents/skills/sops-secrets/SKILL.md)
- [swift-ios-remote](.agents/skills/swift-ios-remote/SKILL.md)
- [workflow-authoring](.agents/skills/workflow-authoring/SKILL.md)

Hand-authored workflow skills in `.cursor/skills/`:
- [show-me-your-work](.cursor/skills/show-me-your-work/SKILL.md)
- [statechart](.cursor/skills/statechart/SKILL.md)
- [verified-delivery](.cursor/skills/verified-delivery/SKILL.md)

## Subagent roles

Source: `.cursor/agents/`. Claude Code runs the generated `.claude/agents/`. Antigravity has no subagents: load the `role-<name>` skill from the `scaffold` plugin. `.cursor/agent-models.yml` sets the model per tool (`<role>`, `claude.<role>`, `antigravity.<role>`); a missing entry is `inherit`.

- `app-engineer`
- `architect`
- `architect-critical`
- `escalation`
- `infra-engineer`
- `ui-designer`
- `verifier`

## Always-on rules

# Execution discipline

1. Change one repository. A sibling checkout stays read-only unless the task names it.
2. Route the work to a role. A high-blast-radius trigger (FFI or memory layout, a Lean spec, an infrastructure state migration, a public API or ABI, concurrency, auth) goes to `architect-critical`. Other design goes to `architect`, which hands off on the first trigger.
3. C, C++, CMake, Rust, Lean, and JNI native code go to `systems-cv-engineer`. Screens, themes, SwiftUI views, CSS, and TSX go to `ui-designer`. Other Python, Kotlin, TypeScript, and Swift go to `app-engineer`. OpenTofu, Ansible, Dockerfiles, shell, and workflows go to `infra-engineer`.
4. Start the role the way the tool allows. Cursor starts `.cursor/agents/<role>`. Claude Code starts the `.claude/agents/<role>` subagent. Antigravity has no subagents: load the `role-<role>` skill, or open a second agent with it. A tool that cannot start a role does the role inline and says which role it is acting as.
5. Plan, then route, then implement, then verify. Work is not done until real checks have passed and their output is pasted. The `verifier` role runs them where the tool can start it; otherwise the implementer runs them and pastes the output.
6. Do not silence a failure. A new suppression, a skipped test, `sorry`, an empty catch, or a lowered gate does not pass. A cited deviation is the only exception (CI-067).
7. After two failed attempts at the same error, hand the diagnosis to the `escalation` role, or stop and name the parent model to switch to. A rule file cannot change that model.

---

# Agent workflow guardrails

## No approval needed

- Web search and fetch
- Reading the repo, running tools already on PATH, project-local environments, builds, and tests — see [build-test-environments.mdc](.cursor/rules/build-test-environments.mdc)
- Commits on a feature branch, using [Conventional Commits](.cursor/rules/conventional-commits.mdc), including submodule pointer bumps
- Annotated tag creation for a release
- Creating, switching, and deleting `feature-*` branches, locally and on the remote
- Non-force pushes to feature branches
- Pull request creation, closing, and merging. Merge only when the required checks are green
- `gh release create` for a release that already has its annotated tag. The notes follow [public-docs-hygiene.mdc](.cursor/rules/public-docs-hygiene.mdc)
- Issue create, update, and close through `issues-sync.py`: run `--dry-run` first and show its output, then sync. `gh issue edit`, `gh issue comment`, and `gh issue close` with an explanatory comment are also allowed

## Never without explicit approval

| Action | Examples |
|--------|----------|
| Installing on the system OS | `apt-get install`, `brew install`, `pip install` / `pip install --user` into system Python, `npm i -g`, SDK/toolchain installers, `vcpkg install` outside the manifest |
| Pushing to the default branch | `git push origin main` |
| Rewriting pushed history | `git push --force`, `git reset --hard` of pushed commits, amending a pushed commit |
| Moving or deleting releases | Deleting or moving an existing tag or GitHub Release |
| Deleting other branches | Deleting a branch whose name does not start with `feature-`, locally or on the remote |
| Repository administration | Visibility, secrets, branch protection, rulesets, and other repo settings |
| Lowering a guardrail gate | See [guardrails-compliance.mdc](.cursor/rules/guardrails-compliance.mdc). Engineering Lead approval still applies |

When a task requires a gated action above, stop and ask, stating exactly what will be run.
Approval is per action, not per session.

## Branch naming

Create branches as `feature-<purpose>`, lowercase, hyphen-separated:

- `feature-odr-concepts`, `feature-protobuf-export`, `feature-agent-rules`
- not `feat/odr`, `nuno/fix`, `patch-1`

## Related

- Commit message format: [conventional-commits.mdc](.cursor/rules/conventional-commits.mdc)
- Handoff hygiene: [ai-agent-handoff.mdc](.cursor/rules/ai-agent-handoff.mdc)
- Build/test environments (local, venv, then Docker): [build-test-environments.mdc](.cursor/rules/build-test-environments.mdc)
- Guardrail compliance before finishing: [guardrails-compliance.mdc](.cursor/rules/guardrails-compliance.mdc)
- Issue and decision methodology: [github-issue-adr.mdc](.cursor/rules/github-issue-adr.mdc)
- Referencing other repos: [cross-repo-links.mdc](.cursor/rules/cross-repo-links.mdc)

---

# Conventional Commits

When creating a commit, use [Conventional Commits](https://www.conventionalcommits.org/):

```
<type>(<scope>): <subject>

[optional body]

[optional footer(s)]
```

## Format rules

- **Subject:** imperative mood, lowercase, no trailing period, ~72 chars max
- **Scope:** optional but recommended — module, library folder, or area (e.g. `api`, `layout`, `ci`, `docs`)
- **Body:** explain *why*, not *what*; wrap at ~72 chars
- **Breaking changes:** `feat!:` or footer `BREAKING CHANGE: <description>`

## Allowed types

| Type | Use for |
|------|---------|
| `feat` | New capability or user-visible behavior |
| `fix` | Bug fix |
| `docs` | Documentation only |
| `chore` | Maintenance, tooling, deps (no production code behavior change) |
| `refactor` | Code change without fixing a bug or adding a feature |
| `test` | Tests only |
| `ci` | CI/CD workflow or pipeline changes |
| `build` | Build system, CMake, Gradle, vcpkg |
| `perf` | Performance improvement |
| `style` | Formatting, whitespace (no logic change) |

## Examples

```
feat(api): add is_detected_v concept alias

fix(ci): restore blocking flag on cpp-docs workflow

docs(issues): document github-scaffold sync in issues-index

chore(scaffold): sync epic template Y-statement section

refactor(layout): simplify page element layout validation

test(flow): cover typed graph cycle detection
```

## Scope guardrails

Which git actions need approval lives in
[agent-workflow.mdc](.cursor/rules/agent-workflow.mdc). Do not amend, force-push, or skip
hooks unless the user requests it. Match the consuming repo's existing commit
message style when in doubt.

## Related

- Approval gates and branch naming: [agent-workflow.mdc](.cursor/rules/agent-workflow.mdc)
- Issue methodology: [github-issue-adr.mdc](.cursor/rules/github-issue-adr.mdc)
- Handoff hygiene: [ai-agent-handoff.mdc](.cursor/rules/ai-agent-handoff.mdc)

---

# AI agent handoff maintenance

`docs/ai-agent-handoff.md` is the living handoff doc for the next agent. Treat it as part of session hygiene.

## At session start

When the task involves repo work (not pure Q&A), read `docs/ai-agent-handoff.md` before making changes.

## At session end

Before finishing, update `docs/ai-agent-handoff.md` if **any** of the following changed during the session:

- Delivery phase status, reconciliation, or GitHub issue/milestone state
- Verification commands, CI workflows, or quality gates
- Toolchain pins, key paths, or module architecture
- New pitfalls, workarounds, or agent conventions discovered
- Suggested next work priorities

Skip updates for read-only questions with no repo impact.

## What to update (keep concise)

| Section | Update when |
|---------|-------------|
| Delivery status table | Phase/epic marked done or reconciliation completed |
| Commands / CI | New or changed build, test, or deploy commands |
| Known pitfalls | New failure mode and fix |
| Suggested next work | Priorities shift after completed work |
| Recent history | Notable commits or branch context worth remembering |

Do **not** duplicate full content from `docs/issues.yml` or `README.md` — link to them and keep only the snapshot an agent needs in the first two minutes.

## Related docs

When handoff status changes, also update `docs/issues.yml` when closing or reconciling phases.

When guardrails are referenced, use [`docs/guardrails/`](https://github.com/pirlruc/guardrails) in the consuming repository — see [guardrails-compliance.mdc](.cursor/rules/guardrails-compliance.mdc).

Issue methodology: [github-issue-adr.mdc](.cursor/rules/github-issue-adr.mdc) (Epic = decision record; applies to **new issues only**).

When recording commits in **Recent history**, use [Conventional Commits](https://www.conventionalcommits.org/) — see [conventional-commits.mdc](.cursor/rules/conventional-commits.mdc).

Record host-only gaps that cannot use a project-local env or Docker under known pitfalls — see [build-test-environments.mdc](.cursor/rules/build-test-environments.mdc).

Refresh the footer line: `*Last updated: …*`.

---

# Build and test environments

Use what is already available locally before reaching for a container. Docker remains the path when a
tool is missing from the host and cannot be satisfied by a project-local environment.

## Order of preference

1. Tools already on the host PATH — no install.
2. Project-local environments that do not touch the system OS — e.g. `.venv` / `uv sync`, project
   `node_modules` / `npm ci`, CMake or Gradle builds into repo build directories.
3. Docker, the repo `.devcontainer/`, or a repo container runner when the tool is not available via (1)
   or (2).
4. Host-only cases that cannot be containerized (device or emulator tests, host-native valgrind,
   platform SDKs). Document a new gap in `docs/ai-agent-handoff.md` under known pitfalls.

## What needs no approval

- Running tools already on PATH
- Creating or using project-local envs (`uv sync`, `pip install` into `.venv`, `npm ci` in the repo)
- Configuring and building into repo build directories
- Running tests
- Pulling and running Docker images

## What needs approval

Installing into the **system OS** — see [agent-workflow.mdc](.cursor/rules/agent-workflow.mdc). Needing a missing
tool is the signal to use a project-local env or to containerize, not to install system-wide.

## Keeping host and container builds apart

Use a distinct build directory per execution context so CMake and Gradle caches never mix absolute paths:

```bash
build/            # container
build-host/       # host-native
```

## Reference implementation

A consumer runs host PATH plus a project-local virtualenv first and fills the remaining gaps in Docker via `scripts/check-ci-docker.sh`, with a per-tool host-versus-Docker table. Mirror that structure when adding container runners to a repo.

## Local CI before push

GitHub Actions is the merge gate, not the first place a change is tested. Run the repository local parity script (`scripts/check-ci-local.sh` or `common/scripts/check-ci-local.sh`) and fix failures before `git push`. Docker runs only the tools that script queues. Push one pull request when the local run is green.

## Related

- Approval gates for system installs: [agent-workflow.mdc](.cursor/rules/agent-workflow.mdc)
- Recording host-only gaps: [ai-agent-handoff.mdc](.cursor/rules/ai-agent-handoff.mdc)

---

# Cross-repo linkage

Every repository is standalone. Where a sibling repo happens to sit on disk is incidental to the machine it was
cloned on, so nothing committed may depend on it.

## Use

```markdown
https://github.com/pirlruc/<repo>
https://github.com/pirlruc/<repo>/tree/<ref>/<path>
https://github.com/pirlruc/<repo>/blob/<ref>/<path>
```

Pin `<ref>` to a tag or SHA when the link backs a decision, a threshold, or a pinned submodule. Use `main` only for
links that should always track the tip.

## Do not use

| Anti-pattern | Why |
|--------------|-----|
| `../../guardrails/cpp/guardrails.md` | Assumes a shared parent directory |
| `/home/<user>/Developer/...` | Machine-specific absolute path |
| `documentation/guardrails/...` from another repo | Assumes a monorepo that does not exist |
| A library folder name as a path root (`some-lib/docs/issues.yml`) | Assumes the old monorepo layout |

## Scope

Applies to markdown, `.mdc` rules, scripts, CI workflows, and `.gitmodules` URLs.

Relative paths remain correct **within** a repo — `docs/issues.yml`, `.github/scaffold/scripts/sync-templates.sh` —
including into a submodule checkout, because the submodule is part of that repo's tree.

## Consuming another repo's content

Pin it as a submodule with an HTTPS URL and reference it through the local mount point:

```bash
git submodule add https://github.com/pirlruc/guardrails.git docs/guardrails
```

Scripts that need the consuming repo root derive it from `git rev-parse --show-toplevel` or an explicit
`CONSUMING_REPO_ROOT`, never from a hardcoded folder list.

## Related

- Submodule pointer bumps: [agent-workflow.mdc](.cursor/rules/agent-workflow.mdc)
- Guardrails submodule pinning: [guardrails-compliance.mdc](.cursor/rules/guardrails-compliance.mdc)

---

# Guardrails compliance

Each repo pins [pirlruc/guardrails](https://github.com/pirlruc/guardrails) at `docs/guardrails/`. That submodule is
the org default, not a suggestion. Before finishing repo work, confirm the repo still complies with it.

## Check

1. The submodule is initialized and pinned (`git submodule status docs/guardrails` shows a SHA, not `-`).
2. Gates the change touches match `docs/guardrails/<lang>/profile.thresholds.yml`.
3. Behaviour the change touches matches the principles in `docs/guardrails/<lang>/guardrails.md`.
4. Every existing entry in `docs/guardrail-deviations.yml` is still needed and past-due `review:` dates are raised.

## When the repo does not comply

Never silently lower a gate, loosen a CI condition, or add a suppression to make a check pass. Choose one of three
paths and say which you are taking:

| Situation | Action |
|-----------|--------|
| The repo is wrong | Fix the repo to meet the guardrail |
| The guardrail is wrong for everyone | Propose the change to [pirlruc/guardrails](https://github.com/pirlruc/guardrails) with an explanation and **ask for approval**. If rejected, fall back to one of the other two rows |
| The guardrail is right but this repo genuinely cannot meet it | Record a deviation |

Stricter than the org default is always allowed and needs no record.

## Recording a deviation

One entry in the repo's `docs/guardrail-deviations.yml`, and nowhere else. Numeric fields are omitted when the
guardrail is not parameterized by a number:

```yaml
deviations:
  - id: CPP-TEST-003
    key: statement_coverage
    org_default: 95
    repo_value: 90
    why: Legacy module lacks fixture coverage; remediating in Phase 2
    epic: COV-001
    owner: <maintainer>
    approved_by: Engineering Lead
    review: 2026-12-31
```

Lowering a gate below the org default requires an Epic acting as the decision record and Engineering Lead approval.
`issues-sync.py` renders these entries into the Epic body — do not also paste them into `docs/issues.yml` or into the
issue text by hand.

Field definitions: [guardrails deviation rule](https://github.com/pirlruc/guardrails#deviation-rule).
Process and approval flow:
[guardrail-compliance.md](https://github.com/pirlruc/methodologies/blob/1.17.0/github-issue-adr/docs/process/guardrail-compliance.md).

## Related

- Approval gates: [agent-workflow.mdc](.cursor/rules/agent-workflow.mdc)
- Epic as decision record: [github-issue-adr.mdc](.cursor/rules/github-issue-adr.mdc)

---

# github-issue-adr methodology

[github-issue-adr](https://github.com/pirlruc/methodologies/tree/1.17.0/github-issue-adr) is the methodology for every
repo carrying this scaffold. Do not introduce a second decision-record format alongside it.

## Core model

| Concept | Where it lives |
|---------|----------------|
| Decision record | An **Epic** issue — not an ADR markdown file |
| Unit of work | A **Task** issue, linked as a native sub-issue of its Epic |
| Decision log | The GitHub issue list, filtered by the `epic` label |
| Authored backlog | `docs/issues.yml` in the repo |

Applies to **new** issues only. Existing issues are not retroactively reformatted.

## Rules

- New Epic issues include a **Decision (Y-statement)**: `In the context of <use case>, facing <concern>, we decided <option>, to achieve <benefit>, accepting <trade-off>.` Standard Tasks do not. Do not rewrite an existing issue only to add one.
- Do not create `docs/adr/` or `decisions/` markdown trees. If a decision needs recording, it is an Epic.
- Do not maintain task checklists in the Epic body — they drift from the sub-issues. Use native sub-issue linking.
- Title IDs are stable and cited everywhere: `Epic: [TOOL-001] …`, `Task: [TOOL-001-T1] …`.
- Cite Guardrail IDs (e.g. `CPP-TEST-003`) in Epic constraints, Task verification, and PR descriptions.
- Every PR references its Task, and its Epic when the change is Major.

## docs/issues.yml is the source of truth

Author issues in `docs/issues.yml`, then sync. Never hardcode issue content into scripts, and never hand-create an
issue that the manifest should own — the two drift immediately.

```bash
python3 .github/scaffold/scripts/issues-sync.py --repo pirlruc/<repo> --yaml docs/issues.yml --dry-run
```

Sync issues with `issues-sync.py`. Run `--dry-run` first and show the result, then sync.
See [agent-workflow.mdc](.cursor/rules/agent-workflow.mdc). `status: rejected` requires `resolution`.

Schema: [`docs/issues-schema.md`](https://github.com/pirlruc/github-scaffold/blob/main/docs/issues-schema.md).

## Related

- Guardrail compliance and deviations: [guardrails-compliance.mdc](.cursor/rules/guardrails-compliance.mdc)
- Approval gates: [agent-workflow.mdc](.cursor/rules/agent-workflow.mdc)
- Handoff hygiene: [ai-agent-handoff.mdc](.cursor/rules/ai-agent-handoff.mdc)

---

# Service archetype

This file is seeded once and then owned by the repository. The scaffold does not overwrite it.

An HTTP service commits an OpenAPI document and diffs it in CI (APP-HTTP-004). Database migrations replay cleanly from empty through upgrade, downgrade, and re-upgrade (APP-SQL-001). Web UIs verify key flows end-to-end with Playwright (NODE-TEST-004). Structured logs redact secrets and credentials (APP-LOG-001).

---
