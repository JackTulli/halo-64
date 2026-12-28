#!/bin/bash
# Publishes a checked package with its notes on GitHub (gh, with GH_TOKEN):
#
#     tools/release/publish.sh nightly <version> <Halo64RomBuilder.zip> <notes.md>
#     tools/release/publish.sh stable  <version> <Halo64RomBuilder.zip> <notes.md>
#
# From a clean checkout of the commit it was built from. nightly: a commit of
# its own that stamps the version (main is not touched), its tag, and a
# pre-release, so that "Latest" stays the last release. stable: a draft for
# its maker to edit; GitHub makes the tag when the draft is published.
set -euo pipefail
cd "$(dirname "$0")/../.."
KIND=$1 VERSION=$2 ZIP=$3 NOTES=$4
TAG=v$VERSION
if [ "$KIND" = stable ]; then
	gh release create "$TAG" "$ZIP" --draft --target "$(git rev-parse HEAD)" --title "Halo 64 $TAG" --notes-file "$NOTES"
	exit
fi
BOT="github-actions[bot]"
BOT_MAIL="41898282+$BOT@users.noreply.github.com"
python3 tools/release/versions.py stamp "$VERSION"
git -c user.name="$BOT" -c user.email="$BOT_MAIL" commit -q -m "N64: version $VERSION, a nightly build" tools/n64/version.py
git tag "$TAG"
git push -q origin "refs/tags/$TAG"
# (no tag without its release: the next night builds again)
gh release create "$TAG" "$ZIP" --verify-tag --prerelease --latest=false --title "Halo 64 $TAG" --notes-file "$NOTES" || {
	git push -q origin ":refs/tags/$TAG"
	exit 1
}
