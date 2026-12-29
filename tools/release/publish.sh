#!/bin/bash
# Publishes a checked package with its notes on GitHub (gh, with GH_TOKEN):
#
#     tools/release/publish.sh nightly <version> <Halo64RomBuilder.zip> <notes.md>
#     tools/release/publish.sh stable  <version> <Halo64RomBuilder.zip> <notes.md>
#     tools/release/publish.sh undo    <version>
#
# From a clean checkout of the commit it was built from. nightly: a draft with
# the zip, then the tag of a commit of its own that stamps the version (main is
# not touched), then the draft made public as a pre-release, so that "Latest"
# stays the last release. A tag is there only when its release is complete.
# undo: after a nightly's publishing that failed or was cut off, takes away
# what it has made, so that the next night builds again; nothing else.
# stable: a draft for its maker to edit; GitHub makes the tag when the draft is
# published.
set -euo pipefail
cd "$(dirname "$0")/../.."
KIND=$1 VERSION=$2 ZIP=${3:-} NOTES=${4:-}
TAG=v$VERSION
# (which nightly is on its way)
HALFWAY=build/release/publishing

if [ "$KIND" = undo ]; then
	[ "$(cat "$HALFWAY" 2> /dev/null)" = "$TAG" ] || exit 0
	# (the tag first: a draft without one hinders nothing)
	git push -q origin ":refs/tags/$TAG" || true
	gh release delete "$TAG" --yes || true
	exit
fi
if git ls-remote --exit-code origin "refs/tags/$TAG" > /dev/null; then
	echo "there is a $TAG already" >&2
	exit 1
fi
if [ "$KIND" = stable ]; then
	if gh release view "$TAG" > /dev/null 2>&1; then
		echo "there is a draft of $TAG already: delete it first" >&2
		exit 1
	fi
	gh release create "$TAG" "$ZIP" --draft --target "$(git rev-parse HEAD)" --title "Halo 64 $TAG" --notes-file "$NOTES"
	exit
fi

mkdir -p "$(dirname "$HALFWAY")"
echo "$TAG" > "$HALFWAY"
# (a draft without a tag, left by a run that was cut off)
gh release delete "$TAG" --yes > /dev/null 2>&1 || true
gh release create "$TAG" "$ZIP" --draft --prerelease --title "Halo 64 $TAG" --notes-file "$NOTES"
BOT="github-actions[bot]"
BOT_MAIL="41898282+$BOT@users.noreply.github.com"
python3 tools/release/versions.py stamp "$VERSION"
git -c user.name="$BOT" -c user.email="$BOT_MAIL" commit -q -m "N64: version $VERSION, a nightly build" tools/n64/version.py
git tag "$TAG"
git push -q origin "refs/tags/$TAG"
gh release edit "$TAG" --draft=false --prerelease --latest=false
/bin/rm "$HALFWAY"
