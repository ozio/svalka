#!/usr/bin/env bash
# Cut a Svalka release: scripts/release.sh major|minor|patch [--dry-run]
#
# - bumps VERSION (SemVer)
# - stamps the version into the svalka:begin marker of skills/svalka/rules-snippet.md
# - turns "## [Unreleased]" in CHANGELOG.md into "## [X.Y.Z] — YYYY-MM-DD"
#   (and opens a fresh empty Unreleased section)
# - commits, tags vX.Y.Z, pushes, creates a GitHub Release with that section as notes
set -euo pipefail
cd "$(dirname "$0")/.."

part="${1:-}"; dry="${2:-}"
case "$part" in major|minor|patch) ;; *) echo "usage: $0 major|minor|patch [--dry-run]" >&2; exit 2;; esac

[ -z "$(git status --porcelain)" ] || { echo "working tree is not clean" >&2; exit 1; }
[ "$(git branch --show-current)" = main ] || { echo "release from main only" >&2; exit 1; }

old="$(tr -d '[:space:]' < skills/svalka/VERSION)"
IFS=. read -r ma mi pa <<<"$old"
case "$part" in
  major) new="$((ma + 1)).0.0" ;;
  minor) new="$ma.$((mi + 1)).0" ;;
  patch) new="$ma.$mi.$((pa + 1))" ;;
esac
today="$(date +%Y-%m-%d)"

# Release notes = body of the Unreleased section; refuse to release nothing.
notes="$(awk '/^## \[Unreleased\]/{f=1;next} /^## \[/{f=0} f' CHANGELOG.md | sed -e '/./,$!d')"
[ -n "$(printf '%s' "$notes" | tr -d '[:space:]')" ] || { echo "CHANGELOG.md: [Unreleased] is empty" >&2; exit 1; }
printf '%s' "$notes" | grep -q '\*\*Upgrade:\*\*' || { echo "CHANGELOG.md: [Unreleased] needs an **Upgrade:** line" >&2; exit 1; }

echo "Svalka $old -> $new"
if [ "$dry" = "--dry-run" ]; then printf '\n%s\n' "$notes"; exit 0; fi

echo "$new" > skills/svalka/VERSION
sed -i.bak -E "s/<!-- svalka:begin v[0-9.]+/<!-- svalka:begin v$new/" skills/svalka/rules-snippet.md && rm skills/svalka/rules-snippet.md.bak
awk -v v="$new" -v d="$today" '
  /^## \[Unreleased\]/ { print; print ""; print "## [" v "] — " d; next }
  { print }' CHANGELOG.md > CHANGELOG.md.tmp && mv CHANGELOG.md.tmp CHANGELOG.md

git add skills/svalka/VERSION skills/svalka/rules-snippet.md CHANGELOG.md
git commit -q -m "Release v$new"
git tag -a "v$new" -m "Svalka v$new"
git push -q origin main "v$new"
gh release create "v$new" --title "Svalka v$new" --notes "$notes"
echo "released v$new"
