#!/bin/bash
# Publish the version in app/__init__.py: commit what has changed, push, and push the tag v<version>. The tag
# makes GitHub build the installers and attach them to a Release (.github/workflows/release.yml); the app's
# update check then finds it.
#
#     ./packaging/release.sh
#
# For the next version: change __version__ in app/__init__.py, then run this again.
set -euo pipefail
cd "$(dirname "$0")/.."

VERSION="$(sed -n 's/^__version__ = "\(.*\)"$/\1/p' app/__init__.py)"
TAG="v$VERSION"
if ! git remote get-url origin >/dev/null 2>&1; then
  echo "This folder has no GitHub repository yet. Run ./packaging/setup_repo.sh first." >&2
  exit 1
fi
SLUG="$(sed -n 's/^REPO = "\(.*\)"$/\1/p' app/repo.py)"
if git rev-parse -q --verify "refs/tags/$TAG" >/dev/null || [[ -n "$(git ls-remote --tags origin "refs/tags/$TAG" 2>/dev/null)" ]]; then
  echo "Version $VERSION is already published (tag $TAG). For a new one, raise __version__ in app/__init__.py." >&2
  exit 1
fi
if [[ -n "$(git status --porcelain)" ]]; then
  echo "Changes not yet committed:"
  git status --short | head -n 20
  printf "Commit them all as \"Traslado %s\" and publish? [Y/n] " "$VERSION"
  IFS= read -r a || a=""
  case "${a:-Y}" in y|Y|yes|Yes) ;; *) echo "Nothing published."; exit 1 ;; esac
  git add -A
  git commit -q -m "Traslado $VERSION"
fi
git push origin HEAD:main
git tag -a "$TAG" -m "Traslado $VERSION"
git push origin "$TAG"
echo
echo "Published $TAG. GitHub is building the installers now (about 20 minutes)."
if [[ -n "$SLUG" ]]; then
  echo "  Progress:   https://github.com/$SLUG/actions"
  echo "  Downloads:  https://github.com/$SLUG/releases/tag/$TAG"
fi
