#!/bin/bash
# Runs one of the release's Linux steps in the pinned container, the same on
# GitHub and on any PC with Docker (an arm64 Mac too, more slowly):
#
#     tools/release/container.sh programs   build/release/programs
#     tools/release/container.sh tools      build/release/tools
#     tools/release/container.sh tests
#
# The folder is the step's output, inside the repository. Downloads and the
# N64 toolchain are kept in build/release (downloads, sdk) for the next time;
# the programs' build folder is build/n64, as README.md's.
set -euo pipefail
cd "$(dirname "$0")/../.."
. tools/release/sources.sh
case "${1:-}" in
programs) packages=("${PROGRAM_PACKAGES[@]}") step=(tools/release/programs.sh "${2:?output folder}") ;;
tools) packages=("${TOOL_PACKAGES[@]}") step=(tools/release/windows_tools.sh "${2:?output folder}") ;;
tests) packages=("${TEST_PACKAGES[@]}") step=(tools/release/tests.sh) ;;
*) awk 'NR > 1 && !/^#/ { exit } NR > 1 { sub(/^# ?/, ""); print }' "$0" >&2; exit 2 ;;
esac
mkdir -p build/release/sdk
docker run --rm --platform linux/amd64 -v "$PWD:/halo-64" -w /halo-64 -v "$PWD/build/release/sdk:/root/n64" -e RELEASE_SDK=/root/n64 \
	-e JOBS "$CONTAINER" bash -euc '
	echo "Acquire::Retries 5; APT::Update::Error-Mode any;" > /etc/apt/apt.conf.d/90release
	apt-get -qq update
	DEBIAN_FRONTEND=noninteractive apt-get -qq install -y --no-install-recommends "${@:2:$1}" > /dev/null
	exec "${@:$1 + 2}"' step "${#packages[@]}" "${packages[@]}" "${step[@]}"
