"""The endpoint's access key. On a Mac it is kept in the login Keychain through the `security` command, never in
the settings file or the logs. Elsewhere (running from source) it lives in memory for the session, or comes from
$TRASLADO_API_KEY."""
import os
import subprocess

from . import APP_NAME
from .paths import IS_MAC as _MAC

# TRASLADO_NO_KEYCHAIN=1 keeps the key in memory even on a Mac. The checks set it, so that running them never
# reads, replaces or removes the key the person has saved.
IS_MAC = _MAC and not os.environ.get("TRASLADO_NO_KEYCHAIN")

_SERVICE = APP_NAME + " endpoint key"
_ACCOUNT = "default"
_memory = {}


def get_key():
    if IS_MAC:
        try:
            r = subprocess.run(["security", "find-generic-password", "-s", _SERVICE, "-a", _ACCOUNT, "-w"],
                               capture_output=True, text=True, timeout=15)
            if r.returncode == 0:
                return r.stdout.rstrip("\n") or None
        except Exception:
            pass
        return None
    return _memory.get("key") or os.environ.get("TRASLADO_API_KEY") or None


def set_key(value):
    """Store the key, or remove it when value is empty. -> True when it worked."""
    if not value:
        return delete_key()
    if IS_MAC:
        try:
            r = subprocess.run(["security", "add-generic-password", "-U", "-s", _SERVICE, "-a", _ACCOUNT, "-w", value],
                               capture_output=True, text=True, timeout=15)
            return r.returncode == 0
        except Exception:
            return False
    _memory["key"] = value
    return True


def delete_key():
    if IS_MAC:
        try:
            subprocess.run(["security", "delete-generic-password", "-s", _SERVICE, "-a", _ACCOUNT],
                           capture_output=True, text=True, timeout=15)
        except Exception:
            return False
        return True
    _memory.pop("key", None)
    return True
