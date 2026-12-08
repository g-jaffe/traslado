"""Where things live: the user's data, the logs, and the files shipped inside the app."""
import os
import platform
import sys
from pathlib import Path

from . import APP_NAME

IS_MAC = platform.system() == "Darwin"
IS_WIN = platform.system() == "Windows"
LLAMA_EXE = "llama-server.exe" if IS_WIN else "llama-server"
FROZEN = bool(getattr(sys, "frozen", False))


def data_dir() -> Path:
    env = os.environ.get("TRASLADO_HOME")
    if env:
        p = Path(env).expanduser()
    elif IS_MAC:
        p = Path.home() / "Library" / "Application Support" / APP_NAME
    else:
        p = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share") / APP_NAME
        if IS_WIN and not p.exists():
            # Windows: %LOCALAPPDATA%\Traslado. A folder made by an earlier version (above) stays in use.
            p = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local") / APP_NAME
    p.mkdir(parents=True, exist_ok=True)
    return p


def log_dir() -> Path:
    p = (Path.home() / "Library" / "Logs" / APP_NAME) if IS_MAC and not os.environ.get("TRASLADO_HOME") \
        else data_dir() / "logs"
    p.mkdir(parents=True, exist_ok=True)
    return p


def project_root() -> Path:
    return Path(__file__).resolve().parent.parent


def web_dir() -> Path:
    if FROZEN:
        return Path(getattr(sys, "_MEIPASS", Path(sys.executable).parent)) / "app" / "web"
    return Path(__file__).resolve().parent / "web"


def licenses_dir() -> Path:
    """Where the licences of the bundled software are: inside the app, or the project folder when run from source
    (THIRD_PARTY_NOTICES.md there; the full texts are gathered at build time by packaging/collect_licenses.py)."""
    if FROZEN:
        return Path(getattr(sys, "_MEIPASS", Path(sys.executable).parent)) / "licenses"
    built = project_root() / "packaging" / "build" / "licenses"
    return built if built.is_dir() else project_root()


def machine_arch() -> str:
    """'arm64' or 'x64', the two builds llama.cpp publishes for the Mac."""
    m = platform.machine().lower()
    return "arm64" if ("arm" in m or "aarch64" in m) else "x64"


def bundled_llama_dir():
    """The llama.cpp folder shipped inside the app (Contents/Resources/llama), or the one the build script
    fetched when running from source. None when there is none."""
    cands = []
    if FROZEN:
        exe = Path(sys.executable).resolve()
        cands.append(exe.parent.parent / "Resources" / "llama")
        cands.append(exe.parent / "llama")
    cands.append(project_root() / "packaging" / "build" / "llama" / (("win-" if IS_WIN else "") + machine_arch()))
    for c in cands:
        if (c / LLAMA_EXE).is_file():
            return c
    return None
