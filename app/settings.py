"""The settings file (settings.json in the data folder). No secrets are written here."""
import copy
import json
import os
import threading

from .paths import data_dir

DEFAULTS = {
    "backend": {
        "mode": "managed",     # "managed" (the app runs llama.cpp itself: the default) | "local" | "remote"
        "url": "",             # local / remote: the server's base address
        "model": "",           # local / remote: the model name to ask for
        "model_path": "",      # managed: the .gguf file
        "mmproj_path": "",     # managed: its image projector, when it is a separate file
        "model_label": "",     # what to show in the sidebar
    },
    "caps": {},                # what the last successful test found the server can do
    "advanced": {
        "short_keys": False,   # the Squeezer's lossy step: off until the user turns it on
        "image_side": 1600,    # longest side, in pixels, of the page image sent to the model
        "ctx": 16384,          # context size for the server the app starts itself
        "gpu": "auto",         # auto | cpu : where the app's own engine puts the model ("cpu": never on the graphics card)
        "mtp": "auto",         # auto | off : the model's own multi-token-prediction drafts
        "temp_limit_gpu": 0,   # degrees C; the model is paused while this computer's GPU is at or above it (0 = off)
        "temp_limit_cpu": 0,   # the same for the CPU
        "rest_seconds": 0,     # a pause after every page, for a model on a computer that cannot be measured
        "auto_outline": True,  # work out a document's structure when its last page is read
        "auto_transcribe": False,  # start transcribing a document as soon as it is imported (off: when it is asked for)
        "confirm_boxes": True, # when lines and located boxes do not clearly match, ask the model which box holds each line
    },
    "model_tasks": {},         # model -> {"grade": {task: good|fair|poor}, "on": {task: bool}, "by": {task: "test"|"you"}}
    "mtp_known": {},           # model file -> does it start with drafts on? (found by trying once)
    "model_dirs": [],          # extra folders to look in for .gguf files
    "embed": {"model": "", "model_path": ""},      # search by meaning: the app's own small embedding model
    "user_name": "",           # the name written into the history of changes (default: the login name)
    "saved_notes": [],         # notes for the model the user keeps for reuse on other pages
    "speed": {},               # {"model": label, "sec_per_page": seconds, "n": pages measured}
    "text_speed": {},          # {"model": label, "sec_per_kchar": seconds to read 1000 characters of text, "n": steps measured}
    "check_updates": True,     # look on GitHub for a newer version when the app starts (only if app/repo.py names one)
    "update_skip": "",         # a version the user chose not to be told about again
    "anim": {"style": "beads", "color": "#7C3AED", "speed": 1.0, "weight": "medium"},      # how work in progress is marked on pages and sections
    "doc_defaults": {},        # the reading settings last chosen for a document: new documents start with them
}


ANIM_STYLES = ("beads", "dashes", "comet", "glow", "still")
ANIM_WEIGHTS = ("thin", "medium", "bold")


def clean_anim(x, base=None):
    """The marking of work in progress as it is kept: a known style and weight, a #rrggbb colour, a speed from 0.25 to 4."""
    out = dict(DEFAULTS["anim"], **(base or {}))
    x = x if isinstance(x, dict) else {}
    if x.get("style") in ANIM_STYLES:
        out["style"] = x["style"]
    if x.get("weight") in ANIM_WEIGHTS:
        out["weight"] = x["weight"]
    c = str(x.get("color") or "")
    if len(c) == 7 and c[0] == "#" and all(ch in "0123456789abcdefABCDEF" for ch in c[1:]):
        out["color"] = c.upper()
    try:
        if "speed" in x:
            out["speed"] = round(max(0.25, min(4.0, float(x["speed"]))), 2)
    except (TypeError, ValueError):
        pass
    return out


class Settings:
    def __init__(self, path=None):
        self.path = str(path or data_dir() / "settings.json")
        self.lock = threading.RLock()
        self.data = copy.deepcopy(DEFAULTS)
        try:
            with open(self.path, encoding="utf-8") as f:
                self._merge(self.data, json.load(f))
        except (OSError, ValueError):
            pass

    @staticmethod
    def _merge(base, new):
        for k, v in (new or {}).items():
            if isinstance(v, dict) and isinstance(base.get(k), dict) and k not in ("caps", "mtp_known", "speed", "text_speed"):
                Settings._merge(base[k], v)
            else:
                base[k] = v

    def get(self):
        with self.lock:
            return copy.deepcopy(self.data)

    def update(self, patch):
        with self.lock:
            self._merge(self.data, patch)
            self.save()
            return copy.deepcopy(self.data)

    def save(self):
        with self.lock:
            tmp = self.path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(self.data, f, indent=1)
            os.replace(tmp, self.path)

    @property
    def configured(self):
        return bool(self.data["backend"].get("mode"))

    @property
    def who(self):
        """The name recorded with each change."""
        name = (self.data.get("user_name") or "").strip()
        if name:
            return name[:60]
        try:
            import getpass
            return getpass.getuser()[:60]
        except Exception:
            return "someone"
