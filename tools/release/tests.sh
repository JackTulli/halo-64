#!/bin/bash
# The host tests (tests/), with what some need: Invader's tag definitions and
# a display (the ROM Builder's window).
# Linux with tools/release/sources.sh's TEST_PACKAGES;
# tools/release/container.sh tests runs it in a container.
set -euo pipefail
cd "$(dirname "$0")/../.."
. tools/release/sources.sh
WORK=$(mktemp -d)
trap '/bin/rm -rf "$WORK"' EXIT
checkout "$(pinned INVADER_URL)" "$(pinned INVADER_COMMIT)" "$WORK/invader"
INVADER_DEFINITIONS=$WORK/invader/src/tag/hek/definition xvfb-run -a python3 -B -m unittest discover -s tests
