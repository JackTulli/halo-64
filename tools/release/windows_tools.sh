#!/bin/bash
# What the ROM Builder's package takes beside the cartridges' programs, built
# or fetched from pinned sources (tools/release/sources.sh), with no Halo data:
#
#     tools/release/windows_tools.sh <output folder>
#
# <output folder>/tools       libdragon's tools and our own for Windows (tools/n64/build_windows_tools.sh)
# <output folder>/ce-tools    invader-lite and ogg2wav for Windows (tools/n64/invader_lite/build.sh): the
#                             Custom Edition and PC Expansion cartridges' map conversion
# <output folder>/invader     the files of Invader's source the package carries
# <output folder>/online-kit  Halo 64 Link's kit
#
# Linux with that file's TOOL_PACKAGES; tools/release/container.sh tools runs
# it in a container.
set -euo pipefail
cd "$(dirname "$0")/../.."
. tools/release/sources.sh
OUT=${1:?output folder}
export JOBS=${JOBS:-$(nproc)}
DOWNLOADS=build/release/downloads
/bin/rm -rf "$OUT"
mkdir -p "$OUT" "$DOWNLOADS"
WORK=$(mktemp -d)
trap '/bin/rm -rf "$WORK"' EXIT

checkout "$(pinned LIBDRAGON_URL)" "$(pinned LIBDRAGON_COMMIT)" "$WORK/libdragon"
bash tools/n64/build_windows_tools.sh "$WORK/libdragon" "$PWD/$OUT/tools" > "$WORK/log" 2>&1 || { tail -40 "$WORK/log"; exit 1; }

checkout "$(pinned INVADER_URL)" "$(pinned INVADER_COMMIT)" "$WORK/invader"
# (the commit that build.sh names: by itself it takes a tag and only warns)
LITE=tools/n64/invader_lite/build.sh
checkout "$(sed -n 's/^LIBSAMPLERATE_URL=//p' "$LITE")" "$(sed -n 's/^LIBSAMPLERATE_COMMIT=//p' "$LITE")" "$WORK/libsamplerate"
LIBSAMPLERATE_SOURCE=$WORK/libsamplerate "$LITE" "$WORK/invader" "$WORK/invader-lite" windows
/bin/cp -r "$WORK/invader-lite/dist" "$OUT/ce-tools"
mkdir "$OUT/invader"
tar -C "$WORK/invader" -c LICENSE.md include/invader/hek/fourcc.hpp src/bitmap/p8/p8_palette src/tag/hek/definition |
	tar -C "$OUT/invader" -x

download "$ONLINE_KIT_URL" "$ONLINE_KIT_SHA256" "$DOWNLOADS/online-kit-from.zip"
python3 - "$DOWNLOADS/online-kit-from.zip" "$OUT/online-kit" <<'EOF'
import sys
import zipfile
from pathlib import Path
prefix = "Halo64RomBuilder/_internal/payload/online-kit/"
with zipfile.ZipFile(sys.argv[1]) as archive:
    for name in archive.namelist():
        if name.startswith(prefix) and not name.endswith("/"):
            target = Path(sys.argv[2]) / name[len(prefix):]
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(archive.read(name))
EOF
(cd "$OUT" && find . -name '*.exe' | sort | xargs sha256sum)
