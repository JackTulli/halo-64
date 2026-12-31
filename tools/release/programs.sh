#!/bin/bash
# The cartridges' release programs for the ROM Builder's package, from this
# checkout: multiplayer, campaign, online, custom, pc-expansion and map-packs.
# No Halo data is read.
# As README.md "From the sources" builds them, with pinned sources
# (tools/release/sources.sh). Linux with that file's PROGRAM_PACKAGES;
# tools/release/container.sh programs runs it in a container.
#
#     tools/release/programs.sh <output folder>
#
# RELEASE_SDK: the folder for the toolchain, libdragon, tiny3d and Invader
# (default build/release/sdk), made again when the pinned ones change. The
# programs hold its path in their assertions' texts: the container's,
# /root/n64, is the releases'.
set -euo pipefail
cd "$(dirname "$0")/../.."
. tools/release/sources.sh
OUT=${1:?output folder}
JOBS=${JOBS:-$(nproc)}
DOWNLOADS=$PWD/build/release/downloads SDK=${RELEASE_SDK:-$PWD/build/release/sdk}
# (README.md's folder: the modules hold their path in it)
BUILD=build/n64
LOG=$PWD/build/release/programs.log
export N64_INST=$SDK/toolchain TINY3D=$SDK/tiny3d
mkdir -p "$DOWNLOADS" "$SDK"

# make's output in a log, its end when it fails
logged() {
	"$@" > "$LOG" 2>&1 || {
		grep -E -B2 -A8 'FAILED|error' "$LOG" | head -60
		tail -20 "$LOG"
		return 1
	}
}

# the toolchain, libdragon and tiny3d, kept for the next build
LIBDRAGON=$(pinned LIBDRAGON_COMMIT) INVADER=$(pinned INVADER_COMMIT) PATCH=$PWD/port/n64/devtools/libdragon-rspq-buffer.patch
FROM="$TOOLCHAIN_SHA256 $LIBDRAGON $TINY3D_COMMIT $INVADER $(sha256sum < "$PATCH")"
if [ "$(cat "$SDK/built-from" 2> /dev/null)" != "$FROM" ]; then
	# (only a folder that this script has made is emptied)
	[ -f "$SDK/built-from" ] || [ -z "$(ls -A "$SDK")" ] || { echo "$SDK has other files in it" >&2; exit 1; }
	find "$SDK" -mindepth 1 -delete
	echo "not finished" > "$SDK/built-from"
	download "$TOOLCHAIN_URL" "$TOOLCHAIN_SHA256" "$DOWNLOADS/toolchain.deb"
	dpkg-deb -x "$DOWNLOADS/toolchain.deb" "$SDK/deb"
	mv "$SDK/deb/opt/libdragon" "$SDK/toolchain"
	echo "libdragon"
	checkout "$(pinned LIBDRAGON_URL)" "$LIBDRAGON" "$SDK/libdragon"
	git -C "$SDK/libdragon" apply "$PATCH"
	logged make -C "$SDK/libdragon" -j"$JOBS" install tools-install
	echo "tiny3d"
	checkout "$TINY3D_URL" "$TINY3D_COMMIT" "$TINY3D"
	logged make -C "$TINY3D" -j"$JOBS"
	checkout "$(pinned INVADER_URL)" "$INVADER" "$SDK/invader"
	echo "$FROM" > "$SDK/built-from"
fi

# (no module of an earlier build stays)
/bin/rm -rf "$OUT"
[ ! -d "$BUILD" ] || find "$BUILD" -name '*.dso' -delete
python3 tools/n64_build.py --release --programs-only --build-dir "$BUILD" \
	--definitions "$SDK/invader/src/tag/hek/definition"
# (the multiplayer and campaign cartridges are ninja's default)
logged ninja -j"$JOBS" -f "$BUILD/build.ninja"
logged ninja -j"$JOBS" -f "$BUILD/build.ninja" online custom pc-expansion map-packs

# (halo.elf too: the packaging reads in it that the test flags are left out)
for cartridge in . campaign online custom pc-expansion map-packs; do
	mkdir -p "$OUT/$cartridge"
	/bin/cp "$BUILD/$cartridge"/halo.{elf,elf.stripped,elf.sym,msym} "$BUILD/$cartridge"/*.dso "$OUT/$cartridge/"
done
(cd "$OUT" && find . -type f ! -name halo.elf | sort | xargs sha256sum)
