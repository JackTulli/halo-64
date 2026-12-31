#!/bin/bash
# libdragon's tools the ROM builder runs (tools/n64/rombuilder.py), built for
# Windows with MinGW-w64 (apt install mingw-w64), statically: mksprite,
# audioconv64, mkdfs, n64tool, ed64romconfig and mkasset (every cartridge's
# maps are compressed: compress_map.py). From a copy of libdragon's tools, so
# that its own build (Linux objects in the same folders) is left as it is.
# And this repository's own: horizon (level_horizon/horizon.c).
# (--pc-expansion, which once added mkasset, is still taken)
# Not taken: libdragon-audioconv64-stat.patch (rombuilder_unix.py's and
# README.md's). MinGW's stat() fills the record of a path that is not there
# with zeros, so audioconv64 takes it for neither a file nor a folder.
#
#     tools/n64/build_windows_tools.sh <libdragon> <output folder> [--pc-expansion]
set -e
LIBDRAGON=${1:-$HOME/n64/libdragon}
OUT=${2:-build/windows-tools}
TARGETS=(mksprite audioconv64 mkdfs n64tool ed64romconfig mkasset)
BINARIES=(mksprite/mksprite.exe audioconv64/audioconv64.exe mkdfs/mkdfs.exe n64tool.exe ed64romconfig.exe
          mkasset/mkasset.exe)
case "${3:-}" in
    "" | --pc-expansion) ;;
    *) echo "Usage: $0 <libdragon> <output folder> [--pc-expansion]" >&2; exit 2 ;;
esac
WORK=$(mktemp -d)
trap '/bin/rm -rf "$WORK"' EXIT
/bin/cp -r "$LIBDRAGON/tools" "$LIBDRAGON/include" "$LIBDRAGON/src" "$WORK/"
cd "$WORK/tools"
find . \( -name "*.o" -o -name "*.d" -o -name "*.a" \) -delete
make -j"$(nproc)" CC=x86_64-w64-mingw32-gcc CXX=x86_64-w64-mingw32-g++ AR=x86_64-w64-mingw32-ar \
	LDFLAGS="-pthread -static -static-libgcc -static-libstdc++" \
	"${TARGETS[@]}"
cd - > /dev/null
mkdir -p "$OUT"
for tool in "${BINARIES[@]}"; do
	/bin/cp "$WORK/tools/$tool" "$OUT/"
done
x86_64-w64-mingw32-gcc -O3 -ffp-contract=off -static -o "$OUT/horizon.exe" "$(dirname "$0")/level_horizon/horizon.c" -lm
/bin/cp "$LIBDRAGON/LICENSE.md" "$OUT/libdragon-LICENSE.md"
ls -la "$OUT"
