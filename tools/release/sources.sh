# shellcheck shell=bash disable=SC2034,SC2191
# What the release builds download, each thing pinned (sourced by the scripts
# in this folder). A build stops when a download is not the pinned one.
# libdragon's and Invader's commits are tools/n64/rombuilder_unix.py's,
# libsamplerate's is tools/n64/invader_lite/build.sh's.

# the container the Linux steps run in: Ubuntu 24.04 for x86-64
CONTAINER=ubuntu@sha256:2cdbdced2e493da98397988c0b9d4da21e8d4e4294a9bda51ee17d2df95e246a

# libdragon's MIPS toolchain (GCC 16.2.0, 15 September 2026). The release it
# is in is a rolling one: when libdragon replaces the file, the hash no longer
# fits and the build stops. Then: take the new hash, build, compare.
TOOLCHAIN_URL=https://github.com/DragonMinded/libdragon/releases/download/toolchain-continuous-prerelease/gcc-toolchain-mips64-x86_64.deb
TOOLCHAIN_SHA256=fac8e6572493a66468b7d45df41b042f90b1a630ec96aa218bd5fb1f320a0a4d
TINY3D_URL=https://github.com/HailToDodongo/tiny3d
TINY3D_COMMIT=f2eccc3998967f1915be58d52f1c5bb6d5598a8c

# the online kit (halo64-link's link/sc64/make-kit.sh --template): the one in
# a published ROM Builder, as its maker built and tested it
ONLINE_KIT_URL=https://github.com/JackTulli/halo-64/releases/download/v0.8.0/Halo64RomBuilder.zip
ONLINE_KIT_SHA256=6bb30b64bbece9578877a3b53f24515bea14514f095a975feb08171daec50f6c

# Ubuntu's packages. MinGW's code goes into the Windows tools, so its versions
# are pinned: they are in Ubuntu 24.04's own archive, whose signed index
# (which apt checks) gives each version one hash and never changes.
PROGRAM_PACKAGES=(build-essential ca-certificates curl git ninja-build python3)
TOOL_PACKAGES=("${PROGRAM_PACKAGES[@]}" cmake
	mingw-w64-common=11.0.1-3build1 mingw-w64-x86-64-dev=11.0.1-3build1
	binutils-mingw-w64-x86-64=2.41.90.20240122-1ubuntu1+11.4
	{gcc,g++}-mingw-w64-x86-64{,-posix,-win32}=13.2.0-6ubuntu1+26.1
	libz-mingw-w64{,-dev}=1.3.1+dfsg-1)
TEST_PACKAGES=(build-essential ca-certificates curl git ninja-build python3 python3-pil python3-tk xauth xvfb)

# download <url> <sha256> <file>: kept for the next build
download() {
	[ -f "$3" ] || curl -fsSL --retry 3 -o "$3" "$1"
	echo "$2  $3" | sha256sum --check --quiet || {
		/bin/rm -f "$3"
		echo "$1 is not the file pinned in tools/release/sources.sh" >&2
		return 1
	}
}

# checkout <repository> <commit> <folder>: that commit, without its history
checkout() {
	git -c init.defaultBranch=main init -q "$3"
	git -C "$3" fetch -q --depth 1 "$1" "$2"
	git -C "$3" -c advice.detachedHead=false checkout -q FETCH_HEAD
}

# pinned <name>: a constant of tools/n64/rombuilder_unix.py
pinned() {
	python3 -c "from tools.n64 import rombuilder_unix as r; print(r.$1)"
}
