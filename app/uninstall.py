"""Removing Traslado from this computer, from inside the app (Settings > Uninstall Traslado).

What Traslado keeps outside its own program, in three groups the person chooses from:

    models     the models it downloaded (its data folder's "models"): gigabytes, deleted by default
    other      settings, logs, the engine's working files, the access key in the system's key store
    documents  the documents themselves: scans, transcriptions, history. Kept unless the person asks

Models found elsewhere (LM Studio, Ollama, a file chosen by hand) are never touched: they belong to those programs.

The program itself:
    Mac        the app is moved to the Trash a moment after Traslado quits (it cannot remove itself while running)
    Windows    the uninstaller Traslado was installed with is started after it quits, told to leave the data alone
               (the choices were made here, and acted on already)
    from source  nothing: the project folder is the person's own, and is said so
"""
import logging
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

from . import APP_NAME, keychain
from .paths import FROZEN, IS_MAC, IS_WIN, data_dir

log = logging.getLogger("traslado.uninstall")


def _size(p):
    p = Path(p)
    if p.is_file():
        return p.stat().st_size
    total = 0
    for dp, _dns, fns in os.walk(p):
        for fn in fns:
            try:
                total += os.path.getsize(os.path.join(dp, fn))
            except OSError:
                pass
    return total


def data_dirs():
    """Every folder Traslado may have kept data in: the one in use, and the other one an earlier version may have
    made (on Windows, a folder under .local\\share before 0.26)."""
    out = [data_dir()]                                # (this makes the folder when it is missing: harmless)
    if IS_WIN:
        for p in (Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local") / APP_NAME,
                  Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share") / APP_NAME):
            if p.is_dir() and p.resolve() not in [q.resolve() for q in out]:
                out.append(p)
    return out


def app_location():
    """-> (path, how): the installed program and how it goes. how: "trash" (Mac), "uninstaller" (Windows), or
    "source" (run from a project folder: not removed)."""
    if not FROZEN:
        return None, "source"
    exe = Path(sys.executable).resolve()
    if IS_MAC:
        bundle = next((p for p in exe.parents if p.suffix == ".app"), None)
        return (str(bundle), "trash") if bundle else (None, "source")
    if IS_WIN:
        unins = sorted(exe.parent.glob("unins*.exe"))
        return (str(unins[-1]), "uninstaller") if unins else (str(exe.parent), "source")
    return None, "source"


def inventory():
    """What there is to remove, for the dialog: sizes in bytes, documents counted."""
    models, docs, other = [], [], []
    for d in data_dirs():
        for child in d.iterdir() if d.is_dir() else []:
            (models if child.name == "models" else docs if child.name == "docs" else other).append(child)
    logs = Path.home() / "Library" / "Logs" / APP_NAME if IS_MAC else None      # the Mac keeps logs apart; elsewhere they are in the data folder
    if logs and logs.is_dir() and not any(str(logs).startswith(str(d)) for d in data_dirs()):
        other.append(logs)
    n_docs = sum(1 for d in docs for c in d.iterdir() if c.is_dir()) if docs else 0
    where, how = app_location()
    return {"models": {"bytes": sum(_size(p) for p in models), "paths": [str(p) for p in models]},
            "documents": {"bytes": sum(_size(p) for p in docs), "count": n_docs, "paths": [str(p) for p in docs]},
            "other": {"bytes": sum(_size(p) for p in other), "paths": [str(p) for p in other]},
            "app": {"path": where, "how": how}, "folders": [str(d) for d in data_dirs()]}


def _remove(p):
    p = Path(p)
    try:
        if p.is_dir() and not p.is_symlink():
            shutil.rmtree(p)
        elif p.exists() or p.is_symlink():
            p.unlink()
        return True
    except OSError as e:
        log.warning("could not remove %s: %s", p, e)
        return False


def remove(models=True, other=True, documents=False):
    """Delete what was chosen. The engine must be stopped first (its files are in use otherwise). -> what was not
    removed, so it can be said. The data folder itself goes when nothing is left in it."""
    os.chdir(str(Path.home()))                       # the app works inside its data folder; Windows will not delete a folder in use
    inv = inventory()
    left = []
    groups = (("models", models), ("other", other), ("documents", documents))
    for name, on in groups:
        if on:
            left += [p for p in inv[name]["paths"] if not _remove(p)]
    if other:
        try:
            keychain.delete_key()
        except Exception:
            pass
    for d in data_dirs():
        try:
            if d.is_dir() and not any(d.iterdir()):
                d.rmdir()
        except OSError:
            pass
    return left


def remove_program_after_exit():
    """Start what removes the program itself once this process has ended. -> how ("trash", "uninstaller", "source")."""
    where, how = app_location()
    if how == "trash":
        trash = Path.home() / ".Trash" / f"{APP_NAME} {time.strftime('%Y-%m-%d %H.%M.%S')}.app"
        subprocess.Popen(["/bin/sh", "-c", f'sleep 2; mv "{where}" "{trash}" 2>/dev/null || rm -rf "{where}"'],
                         start_new_session=True, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    elif how == "uninstaller":
        # started a few seconds later (ping is the console-free way to wait), once Traslado is gone; /KEEPDATA: the data was dealt with here already
        flags = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0) | getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(subprocess, "CREATE_NO_WINDOW", 0)
        subprocess.Popen(f'cmd /c ping -n 4 127.0.0.1 >nul & "{where}" /VERYSILENT /SUPPRESSMSGBOXES /NORESTART /KEEPDATA',
                         creationflags=flags, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    return how
