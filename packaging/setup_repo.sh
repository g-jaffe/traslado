#!/bin/bash
# Put Traslado in a GitHub repository of yours, so that GitHub builds the installers and the app can tell
# people when a newer version is out. Run it once (the first ./packaging/build_mac.sh offers to):
#
#     ./packaging/setup_repo.sh
#
# It asks for the repository's owner and name and whether it is public, then:
#   1. writes "owner/name" into app/repo_address.py (the address the app looks at for updates);
#   2. makes the folder a git repository and commits everything in it;
#   3. creates the repository on GitHub and pushes;
#   4. offers to publish this version (packaging/release.sh).
#
# It uses GitHub's own command-line tool, gh, to sign in and create the repository: you sign in in your
# browser, and gh keeps the login in the Keychain. This script never sees, asks for or stores a password or
# token. Without gh it asks you to create an empty repository on github.com and pushes to that.
#
# Options:
#     --again      set it up again (another repository)
#     --no-gh      do not use gh, even if it is installed
#     REMOTE=...   push to this address instead of https://github.com/owner/name.git (SSH, for example)
set -euo pipefail
cd "$(dirname "$0")/.."

FIRST="" AGAIN="" USE_GH=1
for a in "$@"; do
  case "$a" in
    --first-run) FIRST=1 ;;
    --again) AGAIN=1 ;;
    --no-gh) USE_GH="" ;;
    *) echo "Unknown option: $a" >&2; exit 2 ;;
  esac
done

REPO_FILE=app/repo_address.py
VERSION="$(sed -n 's/^__version__ = "\(.*\)"$/\1/p' app/__init__.py)"
current() { [[ -f "$REPO_FILE" ]] && sed -n 's/^REPO = "\(.*\)"$/\1/p' "$REPO_FILE" || true; }
write_repo() {                            # write_repo "owner/name"   (empty: this copy does not look for updates)
  printf '%s\n' '"""The GitHub repository this copy of Traslado is published in. Written by packaging/setup_repo.sh.' \
    'See app/repo.py. Not a secret."""' "REPO = \"$1\"" > "$REPO_FILE"
}
ask() {                                   # ask "Question" "default"  ->  $REPLY
  local a
  if [[ -n "${2:-}" ]]; then printf "%s [%s]: " "$1" "$2"; else printf "%s: " "$1"; fi
  IFS= read -r a || a=""
  REPLY="${a:-${2:-}}"
}
confirm() {                               # confirm "Question" "Y"|"N"
  local a d="${2:-Y}"
  if [[ "$d" == "Y" ]]; then printf "%s [Y/n] " "$1"; else printf "%s [y/N] " "$1"; fi
  IFS= read -r a || a=""
  a="${a:-$d}"
  [[ "$a" == "y" || "$a" == "Y" || "$a" == "yes" || "$a" == "Yes" ]]
}

if [[ -z "$AGAIN" && -d .git ]] && git remote get-url origin >/dev/null 2>&1; then
  echo "Already set up: $(git remote get-url origin)"
  echo "Publish a version with ./packaging/release.sh. To use another repository: ./packaging/setup_repo.sh --again"
  exit 0
fi

echo
echo "== A GitHub repository for Traslado"
echo "GitHub can build the Mac and Windows installers from this folder and hold them for download, and the"
echo "app can then tell people when a newer version is out."
if [[ -n "$FIRST" ]]; then
  if ! confirm "Set that up now? (No: the build carries on; ./packaging/setup_repo.sh does it later)"; then
    exit 0
  fi
fi

if ! command -v git >/dev/null 2>&1; then
  echo "git is not installed. On a Mac: xcode-select --install   Then run this again." >&2
  exit 1
fi

# --- signing in --------------------------------------------------------------------------------------------
LOGIN=""
if [[ -n "$USE_GH" ]] && ! command -v gh >/dev/null 2>&1; then
  if command -v brew >/dev/null 2>&1 && confirm "GitHub's tool 'gh' creates the repository for you. Install it with Homebrew?"; then
    brew install gh
  fi
  command -v gh >/dev/null 2>&1 || USE_GH=""
fi
if [[ -n "$USE_GH" ]]; then
  if ! gh auth status --hostname github.com >/dev/null 2>&1; then
    echo "Signing in to GitHub: gh opens your browser."
    gh auth login --hostname github.com --git-protocol https --web --scopes workflow
  fi
  # pushing the build recipe (.github/workflows) needs the "workflow" permission on the login
  if ! gh auth status --hostname github.com 2>&1 | grep -q "workflow"; then
    echo "The GitHub login needs one more permission (workflow) to push the build recipe."
    gh auth refresh --hostname github.com --scopes workflow
  fi
  gh auth setup-git --hostname github.com >/dev/null 2>&1 || true
  LOGIN="$(gh api user --jq .login 2>/dev/null || true)"
else
  echo "Without gh: create the repository yourself in a moment; git will ask for your GitHub login when it pushes."
fi

# --- the questions -----------------------------------------------------------------------------------------
OLD="$(current)"
while :; do
  DEF="$LOGIN"; [[ -n "$OLD" ]] && DEF="${OLD%%/*}"
  ask "Owner (your GitHub user name, or an organisation)" "$DEF"
  OWNER="${REPLY%%/*}"
  if [[ "$OWNER" =~ ^[A-Za-z0-9][A-Za-z0-9-]{0,38}$ ]]; then break; fi
  echo "  That is not a GitHub name (letters, digits and hyphens)."
done
while :; do
  ask "Repository name" "traslado"
  NAME="$REPLY"
  if [[ "$NAME" =~ ^[A-Za-z0-9._-]{1,100}$ ]]; then break; fi
  echo "  Letters, digits, dots, hyphens and underscores only."
done
echo "Public: anyone can download the installers, and the app can see new versions."
echo "Private: only you (and people you invite) can; the app's update check finds nothing."
VIS=public
confirm "Make it public?" || VIS=private
SLUG="$OWNER/$NAME"
URL="${REMOTE:-https://github.com/$SLUG.git}"

# --- the local repository ----------------------------------------------------------------------------------
if [[ ! -d .git ]]; then
  git init -q
  git symbolic-ref HEAD refs/heads/main
fi
for pat in "*.gguf" ".venv/" "venv/"; do                 # models and environments never belong in the repository
  grep -qxF "$pat" .gitignore 2>/dev/null || echo "$pat" >> .gitignore
done
if [[ -z "$(git config user.name || true)" ]]; then
  ask "Your name, for the history of changes" "${LOGIN:-$(id -un)}"
  git config user.name "$REPLY"
fi
if [[ -z "$(git config user.email || true)" ]]; then
  MAIL=""
  if [[ -n "$LOGIN" ]]; then
    ID="$(gh api user --jq .id 2>/dev/null || true)"
    MAIL="${ID:+$ID+}$LOGIN@users.noreply.github.com"      # GitHub's address that keeps your own private
  fi
  ask "E-mail for the history of changes" "$MAIL"
  git config user.email "$REPLY"
fi

if [[ "$VIS" == "public" ]]; then
  write_repo "$SLUG"
  [[ "$(current)" == "$SLUG" ]] || { echo "Could not write $REPO_FILE" >&2; exit 1; }
else
  write_repo ""                             # private: there is nothing the app could look at
fi

BIG="$(git ls-files -co --exclude-standard -z | xargs -0 -I{} find {} -maxdepth 0 -type f -size +95M 2>/dev/null || true)"
if [[ -n "$BIG" ]]; then
  echo "These files are too big for GitHub (100 MB a file). Move them out of the folder, then run this again:" >&2
  echo "$BIG" >&2
  exit 1
fi
git add -A
if ! git diff --cached --quiet 2>/dev/null || ! git rev-parse HEAD >/dev/null 2>&1; then
  git commit -q -m "Traslado $VERSION"
fi
git branch -M main

# --- GitHub ------------------------------------------------------------------------------------------------
git remote remove origin >/dev/null 2>&1 || true
if [[ -n "$USE_GH" && -z "${REMOTE:-}" ]]; then
  if gh repo view "$SLUG" >/dev/null 2>&1; then
    echo "$SLUG is already on GitHub."
    confirm "Push this folder to it? (It should be empty: a repository with other content refuses the push)" || exit 1
    git remote add origin "$URL"
    git push -u origin main
  else
    echo "Creating $SLUG ($VIS) and pushing ..."
    gh repo create "$SLUG" "--$VIS" --source . --remote origin --push \
      --description "Traslado: handwriting to text with a model you run yourself"
  fi
else
  if [[ -z "${REMOTE:-}" ]]; then
    echo
    echo "Create the repository now: https://github.com/new"
    echo "   Owner: $OWNER    Name: $NAME    $VIS    and leave 'Add a README' off (it has to be empty)."
    ask "Press Enter when it is there" ""
  fi
  git remote add origin "$URL"
  git push -u origin main
fi

mkdir -p packaging/build && touch packaging/build/.repo-asked
echo
echo "Done. The code is at https://github.com/$SLUG"
if [[ "$VIS" == "private" ]]; then
  echo "It is private, so this copy of the app does not look for updates. Make the repository public and run"
  echo "./packaging/setup_repo.sh --again to turn that on."
fi
echo
echo "Publishing a version makes GitHub build the Mac (Apple Silicon and Intel) and Windows installers and put"
echo "them on https://github.com/$SLUG/releases. It takes about 20 minutes."
if confirm "Publish Traslado $VERSION now?"; then
  ./packaging/release.sh
else
  echo "Later: ./packaging/release.sh"
fi
