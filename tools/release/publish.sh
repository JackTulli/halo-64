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
# what that run has made, so that the next night builds again; nothing else.
# What it cannot take away, it names.
# stable: a draft for its maker to edit; GitHub makes the tag when the draft is
# published.
set -euo pipefail
cd "$(dirname "$0")/../.."
KIND=$1 VERSION=$2 ZIP=${3:-} NOTES=${4:-}
TAG=v$VERSION
# (what this run has made of a nightly: "draft", "tag <commit>")
MADE=build/release/$TAG.made

# the commit of the tag on GitHub, nothing when there is none; fails when GitHub does not answer
tag_there() {
	git ls-remote origin "refs/tags/$TAG" | cut -f 1
}

if [ "$KIND" = undo ]; then
	[ -f "$MADE" ] || exit 0
	if [ "$(gh release view "$TAG" --json isDraft --jq .isDraft)" = false ]; then
		echo "$TAG is public and complete: it stays"
		exit
	fi
	# (the tag first: a draft without one hinders nothing)
	commit=$(sed -n 's/^tag //p' "$MADE")
	if [ -n "$commit" ]; then
		if ! there=$(tag_there) || { [ "$there" = "$commit" ] && ! git push -q origin ":refs/tags/$TAG"; }; then
			echo "::error::The tag $TAG and its hidden draft may still be there: then this code is not built again." \
				"Publish it, but only if git ls-remote origin refs/tags/$TAG shows the tag (else GitHub makes one" \
				"on main, without the version): gh release edit $TAG --draft=false --prerelease --latest=false --verify-tag." \
				"Or take both away: gh release delete $TAG --cleanup-tag"
			exit 1
		fi
	fi
	if grep -qx draft "$MADE"; then
		gh release delete "$TAG" --yes && exit
	else
		gh release view "$TAG" > /dev/null 2>&1 || exit 0
	fi
	echo "::error::A draft of $TAG stays, without a tag. Delete it: gh release delete $TAG"
	exit 1
fi
there=$(tag_there)
if [ -n "$there" ]; then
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

mkdir -p "$(dirname "$MADE")"
: > "$MADE"
# (a draft without a tag, left by a run that was cut off)
gh release delete "$TAG" --yes > /dev/null 2>&1 || true
gh release create "$TAG" "$ZIP" --draft --prerelease --title "Halo 64 $TAG" --notes-file "$NOTES"
echo draft >> "$MADE"
BOT="github-actions[bot]"
BOT_MAIL="41898282+$BOT@users.noreply.github.com"
python3 tools/release/versions.py stamp "$VERSION"
git -c user.name="$BOT" -c user.email="$BOT_MAIL" commit -q -m "N64: version $VERSION, a nightly build" tools/n64/version.py
git tag "$TAG"
# (before the push, which can arrive and still be cut off: undo looks whether this commit is there)
echo "tag $(git rev-parse HEAD)" >> "$MADE"
git push -q origin "refs/tags/$TAG"
gh release edit "$TAG" --draft=false --prerelease --latest=false
/bin/rm "$MADE"
