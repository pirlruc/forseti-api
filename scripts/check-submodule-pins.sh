#!/bin/sh
# SC-DEP-004: gitlink SHAs must equal the peeled annotated tags named here.
# Token-free so a Dependabot gitsubmodule pull request fails closed on an untagged tip.
set -eu

ROOT="$(git rev-parse --show-toplevel)"
cd "${ROOT}"

# Peeled commit for annotated tag guardrails 1.21.0.
GR_TAG="1.21.0"
GR_EXPECT="8dc0fe022d8a87232ed30ecd394295bd99d2864b"

# Peeled commit for annotated tag github-scaffold 1.20.0.
SC_TAG="1.20.0"
SC_EXPECT="34a6801ce1fb5a65c2ee8b1ed45fb0bdb61a89a8"

gr="$(git rev-parse 'HEAD:docs/guardrails')"
if [ "${gr}" != "${GR_EXPECT}" ]; then
	echo "SC-DEP-004: docs/guardrails gitlink ${gr} != ${GR_TAG} ${GR_EXPECT}" >&2
	exit 1
fi

sc="$(git rev-parse 'HEAD:.github/scaffold')"
if [ "${sc}" != "${SC_EXPECT}" ]; then
	echo "SC-DEP-004: .github/scaffold gitlink ${sc} != ${SC_TAG} ${SC_EXPECT}" >&2
	exit 1
fi

echo "SC-DEP-004: docs/guardrails @ ${GR_TAG} (${GR_EXPECT})"
echo "SC-DEP-004: .github/scaffold @ ${SC_TAG} (${SC_EXPECT})"
