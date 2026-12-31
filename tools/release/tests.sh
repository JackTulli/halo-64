#!/bin/bash
# The host tests (tests/, and tools/n64/test_*.py beside the tools), with what
# some need: Invader's tag definitions and a display (the ROM Builder's window).
# Linux with tools/release/sources.sh's TEST_PACKAGES;
# tools/release/container.sh tests runs it in a container.
set -euo pipefail
cd "$(dirname "$0")/../.."
. tools/release/sources.sh
WORK=$(mktemp -d)
trap '/bin/rm -rf "$WORK"' EXIT
checkout "$(pinned INVADER_URL)" "$(pinned INVADER_COMMIT)" "$WORK/invader"
export INVADER_DEFINITIONS=$WORK/invader/src/tag/hek/definition
xvfb-run -a python3 -B -m unittest discover -s tests
python3 -B -m unittest $(basename -s .py tools/n64/test_*.py | sed 's/^/tools.n64./')
