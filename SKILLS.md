<!-- Generated from .cursor/ by scripts/render-agent-instructions.py. Edit the source under .cursor/, then re-run that script. -->

# Skills

Index of the file-scoped Cursor rules. Each row's instructions are in that `SKILL.md` ([Agent Skills](https://agentskills.io/specification)). Cursor applies the matching `.cursor/rules/*.mdc` glob and does not auto-invoke these skills. Other agents apply a skill when its description matches the files being edited.

| Skill | Globs | Instructions |
|-------|-------|--------------|
| `public-docs-hygiene` | `**/README.md,**/CHANGELOG.md,**/docker-hub.md,**/github-packages.md,**/app-readme.md,**/RELEASE*.md` | [SKILL.md](.agents/skills/public-docs-hygiene/SKILL.md) |
| `continuous-improvement` | `docs/continuous-improvement.md,docs/issues-schema.md,AGENTS.md,.cursor/rules/**,.cursor/agents/**,.cursor/skills/**,scripts/**,templates/**,.github/workflows/**` | [SKILL.md](.agents/skills/continuous-improvement/SKILL.md) |
| `python-quality-gates` | `**/*.py,!**/build/**,!**/.venv/**` | [SKILL.md](.agents/skills/python-quality-gates/SKILL.md) |
| `container-images` | `**/Dockerfile*,**/.dockerignore,**/container-structure-test*.y*ml,**/*compose*.y*ml` | [SKILL.md](.agents/skills/container-images/SKILL.md) |
| `dependency-updates` | `**/dependabot.yml,**/dependabot.yaml` | [SKILL.md](.agents/skills/dependency-updates/SKILL.md) |
| `supply-chain-artifacts` | `**/*sbom*,**/cosign*,**/*provenance*,**/license_gate*,**/attestation*` | [SKILL.md](.agents/skills/supply-chain-artifacts/SKILL.md) |
| `release-publish` | `**/CHANGELOG*,**/RELEASE*,**/.release-please*,**/release-please*,**/commitizen*,**/cz.yaml,**/.cz.toml,**/action-gh-release*` | [SKILL.md](.agents/skills/release-publish/SKILL.md) |
| `android-quality-gates` | `**/AndroidManifest.xml` | [SKILL.md](.agents/skills/android-quality-gates/SKILL.md) |
| `ansible-roles` | `roles/**,**/playbooks/**` | [SKILL.md](.agents/skills/ansible-roles/SKILL.md) |
| `compose-ui` | `**/*Screen.kt,**/*UiState.kt,**/*ViewModel.kt` | [SKILL.md](.agents/skills/compose-ui/SKILL.md) |
| `cpp-quality-gates` | `**/*.{h,hh,hpp,hxx,c,cc,cpp,cxx},**/CMakeLists.txt,**/*.cmake,**/.clang-tidy,!**/build/**,!**/third_party/**` | [SKILL.md](.agents/skills/cpp-quality-gates/SKILL.md) |
| `java-quality-gates` | `**/*.java,**/pom.xml,**/build.gradle` | [SKILL.md](.agents/skills/java-quality-gates/SKILL.md) |
| `jni-native` | `**/src/main/cpp/**,**/jni/**,**/*jni*,**/Android.mk,**/Application.mk` | [SKILL.md](.agents/skills/jni-native/SKILL.md) |
| `kotlin-quality-gates` | `**/*.{kt,kts},!**/build/**` | [SKILL.md](.agents/skills/kotlin-quality-gates/SKILL.md) |
| `lean-proofs` | `**/*.{lean,lean-toolchain},**/lakefile.lean,**/lakefile.toml` | [SKILL.md](.agents/skills/lean-proofs/SKILL.md) |
| `mcp-quality-gates` | `**/mcp.json,**/.mcp.json,**/mcp_config.json` | [SKILL.md](.agents/skills/mcp-quality-gates/SKILL.md) |
| `node-quality-gates` | `**/*.{ts,tsx,js,mjs,cjs},**/package.json,!**/node_modules/**,!**/dist/**` | [SKILL.md](.agents/skills/node-quality-gates/SKILL.md) |
| `opentofu-iac` | `**/*.tf,**/*.tfvars,**/*.hcl,**/*.tofu,**/*.tftest.hcl` | [SKILL.md](.agents/skills/opentofu-iac/SKILL.md) |
| `protobuf-quality-gates` | `**/*.proto` | [SKILL.md](.agents/skills/protobuf-quality-gates/SKILL.md) |
| `rust-quality-gates` | `**/*.rs,**/Cargo.toml` | [SKILL.md](.agents/skills/rust-quality-gates/SKILL.md) |
| `shell-quality-gates` | `**/*.sh` | [SKILL.md](.agents/skills/shell-quality-gates/SKILL.md) |
| `sops-secrets` | `**/*.sops.*,**/.sops.yaml` | [SKILL.md](.agents/skills/sops-secrets/SKILL.md) |
| `swift-ios-remote` | `**/*.swift,**/Package.swift,**/*.xcodeproj/**` | [SKILL.md](.agents/skills/swift-ios-remote/SKILL.md) |
| `workflow-authoring` | `**/.github/workflows/*.{yml,yaml},**/.github/actions/**/action.y*ml` | [SKILL.md](.agents/skills/workflow-authoring/SKILL.md) |

Hand-authored workflow skills live in `.cursor/skills/`. The renderer lists them and does not rewrite them.

| Skill | Source | Instructions |
|-------|--------|--------------|
| `show-me-your-work` | hand-authored | [SKILL.md](.cursor/skills/show-me-your-work/SKILL.md) |
| `statechart` | hand-authored | [SKILL.md](.cursor/skills/statechart/SKILL.md) |
| `verified-delivery` | hand-authored | [SKILL.md](.cursor/skills/verified-delivery/SKILL.md) |
