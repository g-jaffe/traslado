# -*- mode: python ; coding: utf-8 -*-
# PyInstaller recipe for Traslado. Run through packaging/build_mac.sh (Traslado.app and its .dmg) or
# packaging/build_win.ps1 (the Traslado folder and its Setup.exe); both also add llama.cpp. Builds for the
# processor type of the Python it is run with.
import os
import sys

from PyInstaller.utils.hooks import collect_data_files

ROOT = os.path.abspath(os.path.join(SPECPATH, ".."))
sys.path.insert(0, ROOT)
from app import APP_NAME, __version__                      # noqa: E402

datas = [(os.path.join(ROOT, "app", "web"), os.path.join("app", "web")),
         (os.path.join(ROOT, "app", "models"), os.path.join("app", "models"))]     # the text detector
datas += collect_data_files("docx")                        # python-docx's blank document and styles
datas += collect_data_files("fpdf")
hidden = ["certifi", ]
try:
    import pi_heif                                         # noqa: F401
    hidden.append("pi_heif")
except Exception:
    pass
# the licences of everything bundled (packaging/collect_licenses.py writes them before this recipe runs)
if os.path.isdir(os.path.join(SPECPATH, "build", "licenses")):
    datas.append((os.path.join(SPECPATH, "build", "licenses"), "licenses"))
datas.append((os.path.join(ROOT, "THIRD_PARTY_NOTICES.md"), "licenses"))

# squeezer.py also holds its benchmark, which imports these inside functions. The app never calls them.
excludes = ["matplotlib", "llama_cpp", "torch", "outlines", "xgrammar", "llguidance", "guidance", "instructor",
            "openai", "httpx", "pydantic", "tkinter", "pytest", "playwright",
            "pillow_heif"]     # an environment made before 0.28.0 may still have it; the app ships pi_heif only

icon = os.path.join(SPECPATH, "build", "Traslado.ico" if sys.platform == "win32" else "Traslado.icns")
icon = icon if os.path.isfile(icon) else None

a = Analysis([os.path.join(ROOT, "traslado.py")], pathex=[ROOT], binaries=[], datas=datas, hiddenimports=hidden,
             hookspath=[], runtime_hooks=[], excludes=excludes, noarchive=False)
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name=APP_NAME, debug=False, strip=False, upx=False,
          console=False, disable_windowed_traceback=False, argv_emulation=False, target_arch=None,
          codesign_identity=None, entitlements_file=None, icon=icon)
coll = COLLECT(exe, a.binaries, a.datas, strip=False, upx=False, name=APP_NAME)
if sys.platform == "darwin":
  app = BUNDLE(coll, name=APP_NAME + ".app", icon=icon, bundle_identifier="app.traslado.mac",
               info_plist={
                   "CFBundleName": APP_NAME,
                   "CFBundleDisplayName": APP_NAME,
                   "CFBundleShortVersionString": __version__,
                   "CFBundleVersion": __version__,
                   "LSMinimumSystemVersion": "12.0",
                   "NSHighResolutionCapable": True,
                   "LSApplicationCategoryType": "public.app-category.productivity",
                   # the window loads the app's own pages from http://127.0.0.1
                   "NSAppTransportSecurity": {"NSAllowsLocalNetworking": True},
                   # macOS asks the user before an app may reach other devices on the network
                   "NSLocalNetworkUsageDescription": "Traslado connects to the model server you chose on your network.",
                   "NSHumanReadableCopyright": "",
               })
