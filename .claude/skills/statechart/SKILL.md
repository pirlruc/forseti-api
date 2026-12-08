---
name: statechart
description: Run TLC on a TLA+ model in a digest-pinned JRE and report the shortest counterexample.
---

<!-- Generated from .cursor/ by scripts/render-agent-instructions.py. Edit the source under .cursor/, then re-run that script. -->

# Statechart

Copyright (c) 2026 Lauren Tan. Adapted under the MIT License from
<https://github.com/cursor/plugins/blob/4d765844c6c93c170ea776e338068c78f9d56030/pstack/skills/statechart/SKILL.md>

Work in a scratch directory under the home directory. Docker Desktop does not share `/tmp`.

```sh
curl -fsSL -o tla2tools.jar https://github.com/tlaplus/tlaplus/releases/download/v1.7.4/tla2tools.jar
echo "936a262061c914694dfd669a543be24573c45d5aa0ff20a8b96b23d01e050e88  tla2tools.jar" | sha256sum -c
docker run --rm -v "$SCRATCH:/work" -w /work \
  docker.io/library/eclipse-temurin:21-jre-noble@sha256:d8c4be3c3bfbb003cf84ce7ad32dd73533cee8f21bd8a0a1f9a38eaddcdfd443 \
  java -cp tla2tools.jar tlc2.TLC SPEC
```

v1.7.4 is the latest stable jar. A run without `@sha256:` is not this skill. Report the shortest counterexample in the operator's words. Do not commit the chart unless the task asks for it.

A Lean proof uses `lake build` and the axiom audit in the Lean pack (LEAN-PROOF-002). TLC does not check Lean.
