#!/bin/bash
# Build Traslado.app and its .dmg installer. Run on a Mac:
#
#     ./packaging/build_mac.sh
#
# It builds for the processor type of the Python it uses. On an Apple Silicon Mac that is Apple Silicon.
# For an Intel build, run it on an Intel Mac, or with an Intel Python under Rosetta:
#
#     PYTHON=/usr/local/bin/python3 arch -x86_64 ./packaging/build_mac.sh
#
# Options (environment variables):
#     PYTHON=python3.12     the Python to build with (3.10 or newer)
#     LLAMA_TAG=b1234       a specific llama.cpp release to ship instead of the newest
#     TRASLADO_SKIP_REPO=1  do not offer the GitHub repository setup on the first build
#
# The app is signed "ad hoc": no Apple Developer ID. On the Mac that built it, it opens normally. On another
# Mac, the first launch needs a right-click > Open (macOS 14 and earlier) or System Settings > Privacy &
# Security > Open Anyway (macOS 15 and later).
set -euo pipefail
cd "$(dirname "$0")/.."

if [[ "$(uname -s)" != "Darwin" ]]; then
  echo "This script builds the Mac app and has to run on a Mac." >&2
  exit 1
fi

# The first build offers to put the project in a GitHub repository of yours (packaging/setup_repo.sh), so that
# the app it builds knows where to look for updates. Asked once; never on GitHub's machines or without a terminal.
if [[ -t 0 && -z "${CI:-}" && -z "${TRASLADO_SKIP_REPO:-}" && ! -f packaging/build/.repo-asked ]] \
   && ! grep -q '^REPO = "..*"' app/repo_address.py 2>/dev/null; then
  ./packaging/setup_repo.sh --first-run \
    || echo "(The repository setup did not finish. The build carries on; ./packaging/setup_repo.sh tries again.)"
  mkdir -p packaging/build && touch packaging/build/.repo-asked
fi

PY="${PYTHON:-python3}"
MACHINE="$("$PY" -c 'import platform; print(platform.machine())')"
case "$MACHINE" in
  arm64)  ARCH=arm64; LABEL="Apple Silicon" ;;
  x86_64) ARCH=x64;   LABEL="Intel" ;;
  *) echo "Unsupported processor type: $MACHINE" >&2; exit 1 ;;
esac
VERSION="$("$PY" -c 'import app; print(app.__version__)')"
B=packaging/build
DIST=packaging/dist
APP="$DIST/$ARCH/Traslado.app"
DMG="$DIST/Traslado-$VERSION-$ARCH.dmg"
echo "== Traslado $VERSION for $LABEL ($ARCH), built with $("$PY" --version)"

echo "== 1/6  Python environment"
VENV="$B/venv-$ARCH"
if [[ ! -x "$VENV/bin/python" ]]; then "$PY" -m venv "$VENV"; fi
"$VENV/bin/python" -m pip install --quiet --upgrade pip
"$VENV/bin/python" -m pip install --quiet -r requirements.txt "pyinstaller>=6.6"

echo "== 2/6  Checks (no model needed)"
"$VENV/bin/python" tests/test_core.py

echo "== 3/6  llama.cpp for $ARCH"
"$VENV/bin/python" packaging/fetch_llama.py --arch "$ARCH" ${LLAMA_TAG:+--tag "$LLAMA_TAG"}

echo "== 4/6  Icon and app bundle"
"$VENV/bin/python" packaging/make_icon.py
rm -rf "$DIST/$ARCH" "$B/work-$ARCH"
"$VENV/bin/python" packaging/collect_licenses.py      # the licences of everything bundled go inside the app
"$VENV/bin/python" -m PyInstaller packaging/Traslado.spec --noconfirm --distpath "$DIST/$ARCH" --workpath "$B/work-$ARCH" --log-level WARN
rm -rf "$DIST/$ARCH/Traslado"                      # the unbundled copy PyInstaller leaves next to the .app

echo "== 5/6  Add llama.cpp and sign"
mkdir -p "$APP/Contents/Resources/llama"
cp -R "$B/llama/$ARCH/." "$APP/Contents/Resources/llama/"
xattr -cr "$APP"
find "$APP/Contents/Resources/llama" -type f \( -name 'llama-server' -o -name '*.dylib' \) -exec codesign --force --sign - {} \;
codesign --force --deep --sign - "$APP"
codesign --verify --deep "$APP"
"$APP/Contents/Resources/llama/llama-server" --version 2>&1 | head -n 2 || { echo "The bundled llama-server does not run." >&2; exit 1; }
"$APP/Contents/MacOS/Traslado" --selfcheck

echo "== 6/6  Disk image"
rm -f "$DMG"
if command -v create-dmg >/dev/null 2>&1; then
  # the laid-out window from the design: the app on the left, Applications on the right
  create-dmg --volname "Traslado" --window-size 720 480 --icon-size 128 \
    --icon "Traslado.app" 200 230 --app-drop-link 520 230 --hide-extension "Traslado.app" --no-internet-enable \
    "$DMG" "$APP" >/dev/null
else
  STAGE="$(mktemp -d)"
  cp -R "$APP" "$STAGE/"
  ln -s /Applications "$STAGE/Applications"
  hdiutil create -volname "Traslado" -srcfolder "$STAGE" -ov -format UDZO "$DMG" >/dev/null
  rm -rf "$STAGE"
  echo "   (plain layout; 'brew install create-dmg' gives the arranged drag-to-Applications window)"
fi

echo
echo "Built: $DMG  ($(du -h "$DMG" | cut -f1))"
echo "App:   $APP"
