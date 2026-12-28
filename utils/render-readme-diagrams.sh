#!/usr/bin/env bash
set -euo pipefail

ARCHIFY_DIR="${ARCHIFY:-/home/vimkim/.agents/skills/archify}"
SOURCE_JSON="${1:-assets/readme/source/how-it-works.json}"
TMP_DIR="$(mktemp -d)"
trap 'rm -rf "${TMP_DIR:?}" .archify' EXIT

node "${ARCHIFY_DIR}/bin/archify.mjs" finalize dataflow "${SOURCE_JSON}" "${TMP_DIR}/how-it-works.html" --repo-root . --quality showcase --json
rm -f assets/readme/how-it-works-light.svg assets/readme/how-it-works-dark.svg
node "${ARCHIFY_DIR}/bin/export-svg.mjs" "${TMP_DIR}/how-it-works.html" assets/readme/how-it-works-light.svg light
node "${ARCHIFY_DIR}/bin/export-svg.mjs" "${TMP_DIR}/how-it-works.html" assets/readme/how-it-works-dark.svg dark
