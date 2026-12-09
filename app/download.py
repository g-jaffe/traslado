"""The default model, fetched for people who have no model of their own.

The app does not fetch anything by itself: about 18 GB is too much to start unasked. When no model is found, the
library and the settings offer this one with a single button. The two files (the model and its image projector)
are downloaded to the app's data folder, a download that was interrupted is picked up where it stopped, and when
both are there the app starts using them."""
import logging
import os
import shutil
import threading
import urllib.error
import urllib.request

from .paths import data_dir

log = logging.getLogger("traslado.download")

# The models the app offers, largest first. All are 4-bit (Q4_K_M) builds with the projector they see images through,
# all under Apache 2.0. Which one suits a computer is worked out from its memory (app/hardware.py, recommend()).
#   - Qwen3.8 27B: the best transcription of the three; for a 24 GB graphics card or a Mac with 32 GB.
#   - Qwen3.5 9B and 4B: the same family in smaller sizes (Qwen3.8 27B is built on the Qwen3.5 design), for smaller
#     cards and for computers without one. "Qwen3.8 9B" and "4B" on Hugging Face are other people's distillations,
#     not Qwen's, and are not used.
# "gb" is each file's size; "kv" is the context memory per token assumed before the file is here to be read.
# The projector's file name differs between uploaders, so "find" says how to recognise it if the name here is wrong.
CATALOG = [
    {"id": "qwen3.8-27b", "label": "Qwen3.8 27B (4-bit)", "repo": "bartowski/Qwen3.8-27B-GGUF", "kv": 145_000,
     "files": [{"name": "Qwen3.8-27B-Q4_K_M.gguf", "role": "model", "gb": 17.4},
               {"name": "mmproj-Qwen3.8-27B-f16.gguf", "role": "mmproj", "gb": 0.9}],
     "needs": "about 24 GB of memory (a Mac with 32 GB, or a 24 GB graphics card)",
     "about": "The most accurate of the three, and the slowest."},
    {"id": "qwen3.5-9b", "label": "Qwen3.5 9B (4-bit)", "repo": "bartowski/Qwen_Qwen3.5-9B-GGUF", "kv": 52_000,
     "also": ["unsloth/Qwen3.5-9B-GGUF"],
     "files": [{"name": "Qwen_Qwen3.5-9B-Q4_K_M.gguf", "role": "model", "gb": 6.2},
               {"name": "mmproj-Qwen_Qwen3.5-9B-f16.gguf", "role": "mmproj", "gb": 0.92}],
     "needs": "about 10 GB of memory (a Mac with 16 GB, or a graphics card with 10 to 12 GB; shared with memory on an 8 GB card)",
     "about": "A middle size: about three times faster than the 27B, less sure on difficult hands."},
    {"id": "qwen3.5-4b", "label": "Qwen3.5 4B (4-bit)", "repo": "bartowski/Qwen_Qwen3.5-4B-GGUF", "kv": 25_000,
     "also": ["unsloth/Qwen3.5-4B-GGUF"],
     "files": [{"name": "Qwen_Qwen3.5-4B-Q4_K_M.gguf", "role": "model", "gb": 3.0},
               {"name": "mmproj-Qwen_Qwen3.5-4B-f16.gguf", "role": "mmproj", "gb": 0.7}],
     "needs": "about 6 GB of memory (a graphics card with 6 to 8 GB, or a computer without one)",
     "about": "The smallest: for small graphics cards, or the processor alone. Expect more lines to review."},
]
DEFAULT_MODEL = CATALOG[0]
BASE = "https://huggingface.co/{repo}/resolve/main/{name}?download=true"
LISTING = "https://huggingface.co/api/models/{repo}"


def by_id(model_id):
    return next((m for m in CATALOG if m["id"] == model_id), None)


def model_bytes(m):
    """(weights, projector) in bytes, as the catalogue gives them."""
    return (sum(f["gb"] for f in m["files"] if f["role"] == "model") * 1e9,
            sum(f["gb"] for f in m["files"] if f["role"] == "mmproj") * 1e9)


def recommend(mach, ctx=None, use="auto"):
    """Which of the models on offer suits this computer, and how each would run. -> (id, {id: plan}).
    The largest that runs entirely on the graphics card (or within a Mac's memory); failing that the largest that
    runs mostly on the card; failing that (the processor alone, where size costs the most time) the smallest."""
    from . import hardware
    plans = {}
    for m in CATALOG:
        w, p = model_bytes(m)
        plans[m["id"]] = hardware.plan(hardware.needs(w, p, m["kv"], ctx or hardware.GOOD_CTX), mach, use)
    order = [m["id"] for m in CATALOG]
    pick = next((i for i in order if plans[i]["fits"] and plans[i]["mode"] == "gpu"), None) \
        or next((i for i in order if plans[i]["fits"] and plans[i]["mode"] == "shared" and plans[i]["on_gpu"] >= 0.5), None) \
        or next((i for i in reversed(order) if plans[i]["fits"]), None) or order[-1]
    return pick, plans


def models_dir():
    p = data_dir() / "models"
    p.mkdir(parents=True, exist_ok=True)
    return p


def _context():
    import ssl
    try:
        import certifi                                         # a packaged app has no system certificates to hand
        return ssl.create_default_context(cafile=certifi.where())
    except Exception:
        return ssl.create_default_context()


class Downloader:
    def __init__(self, on_done=None, base=BASE, model=None, listing=LISTING):
        self.model = model or DEFAULT_MODEL
        self.base, self.on_done, self.listing = base, on_done, listing
        self.use = False                 # the person chose this model themselves: use it when it is here
        self.lock = threading.Lock()
        self.stop = threading.Event()
        self.thread = None
        self.status = {"state": "idle", "file": "", "got": 0, "total": 0, "error": ""}

    # -- what the interface shows
    def paths(self):
        d = models_dir()
        return {f["role"]: str(d / f["name"]) for f in self.model["files"]}

    def present(self, model=None):
        d = models_dir()
        return all(os.path.isfile(str(d / f["name"])) for f in (model or self.model)["files"])

    def busy(self):
        with self.lock:
            return self.thread is not None and self.thread.is_alive()

    def offer(self, model):
        """Which model the download button stands for, when nothing is being downloaded."""
        if model and not self.busy() and model is not self.model:
            self.model = model
            with self.lock:
                self.status = {"state": "idle", "file": "", "got": 0, "total": 0, "error": ""}

    def state(self):
        with self.lock:
            st = dict(self.status)
        total_gb = round(sum(f["gb"] for f in self.model["files"]), 1)
        return dict(st, id=self.model.get("id", ""), label=self.model["label"], repo=self.model["repo"], gb=total_gb,
                    needs=self.model["needs"], present=self.present())

    def _set(self, **kw):
        with self.lock:
            self.status.update(kw)

    # -- doing it
    def start(self, model=None, use=False):
        with self.lock:
            if self.thread is not None and self.thread.is_alive():
                if model is not None and model is not self.model:
                    return f"{self.model['label']} is being downloaded. Stop that first, or wait for it."
                return ""
            if model is not None:
                self.model = model
            self.use = bool(use)
            want = sum(f["gb"] for f in self.model["files"]) * 1e9
            have = sum(os.path.getsize(p + ".part") for p in self.paths().values() if os.path.isfile(p + ".part"))
            have += sum(os.path.getsize(p) for p in self.paths().values() if os.path.isfile(p))
            free = shutil.disk_usage(str(models_dir())).free
            if free < want - have + 2e9:
                return f"Not enough room on the disk: the model needs about {want / 1e9:.0f} GB and {free / 1e9:.0f} GB are free."
            self.stop.clear()
            self.status = {"state": "working", "file": "", "got": int(have), "total": int(want), "error": ""}
            self.thread = threading.Thread(target=self._run, name="traslado-download", daemon=True)
            self.thread.start()
        return ""

    def cancel(self):
        self.stop.set()

    def _run(self):
        try:
            sizes = {}
            for f in self.model["files"]:
                dest = os.path.join(str(models_dir()), f["name"])
                if os.path.isfile(dest):
                    sizes[f["name"]] = os.path.getsize(dest)
                    continue
                self._set(file=f["name"])
                try:
                    self._fetch(self.base.format(repo=self.model["repo"], name=f["name"]), dest, sizes, f)
                except urllib.error.HTTPError as e:
                    if e.code != 404:
                        raise
                    # not under that name: look the file up in the repository's own listing (and the others named)
                    repo, name = self._find(f)
                    self._fetch(self.base.format(repo=repo, name=name), dest, sizes, f)
                if self.stop.is_set():
                    self._set(state="stopped")
                    return
            self._set(state="done", file="")
            if self.on_done:
                try:
                    self.on_done(self.paths(), self.model["label"], self.use)
                except TypeError:                              # an older two-argument hook
                    self.on_done(self.paths(), self.model["label"])
        except Exception as e:                                 # no network, the file moved, the disk filled up
            log.exception("download failed")
            reason = getattr(e, "reason", None) or getattr(e, "strerror", None) or str(e)
            self._set(state="error", error=f"The download stopped: {reason}. Press Download to carry on from where it stopped.")

    def _find(self, f):
        """A file that is not where the catalogue says: find it by what it is. The model: the Q4_K_M build. The
        projector: a file with "mmproj" in its name, the 16-bit one if there are several. -> (repo, name)."""
        import json
        for repo in [self.model["repo"]] + list(self.model.get("also") or []):
            try:
                req = urllib.request.Request(self.listing.format(repo=repo), headers={"User-Agent": "Traslado"})
                with urllib.request.urlopen(req, timeout=30, context=_context() if self.listing.startswith("https") else None) as r:
                    names = [str(x.get("rfilename") or "") for x in (json.load(r).get("siblings") or [])]
            except Exception:
                continue
            names = [n for n in names if n.lower().endswith(".gguf") and "/" not in n]
            if f["role"] == "mmproj":
                got = sorted((n for n in names if "mmproj" in n.lower()), key=lambda n: ("f16" not in n.lower(), len(n)))
            else:
                got = sorted((n for n in names if "mmproj" not in n.lower() and "q4_k_m" in n.lower()), key=len)
            if got:
                return repo, got[0]
        raise OSError(f"the file {f['name']} was not found in {self.model['repo']}")

    def _fetch(self, url, dest, sizes, f):
        part = dest + ".part"
        have = os.path.getsize(part) if os.path.isfile(part) else 0
        req = urllib.request.Request(url, headers={"User-Agent": "Traslado", **({"Range": f"bytes={have}-"} if have else {})})
        try:
            resp = urllib.request.urlopen(req, timeout=60, context=_context() if url.startswith("https") else None)
        except urllib.error.HTTPError as e:
            if e.code == 416 and have:                         # the part file is already the whole file
                os.replace(part, dest)
                return
            raise
        with resp:
            if have and resp.status != 206:                    # the server sent the whole file again
                have = 0
            length = int(resp.headers.get("Content-Length") or 0)
            sizes[f["name"]] = have + length
            others = sum(v for k, v in sizes.items() if k != f["name"])
            rest = sum(x["gb"] * 1e9 for x in self.model["files"] if x["name"] not in sizes)
            self._set(total=int(others + have + length + rest))
            with open(part, "ab" if have else "wb") as out:
                got = have
                while not self.stop.is_set():
                    chunk = resp.read(1 << 20)
                    if not chunk:
                        break
                    out.write(chunk)
                    got += len(chunk)
                    self._set(got=int(others + got))
        if self.stop.is_set():
            return
        if length and os.path.getsize(part) != have + length:
            raise OSError("the connection closed before the file was complete")
        os.replace(part, dest)
