"""The library on disk: one folder per document under <data>/docs, holding doc.json, the page images and
their thumbnails. Everything stays on this machine unless the user exports it.

A document:  {id, uid, name, created, paused, options{...}, pages[...], outline{...}, history[...]}
             id  = this copy's folder name;  uid = the document's identity, kept when it is shared, so two
             people's copies of the same document can be merged
A page:      {n, w, h, state, error, checked, rev, boxes, lines[...], stats{}}
             state: waiting -> reading -> checking -> ready   (or error)
             rev   = how many times the page has been read; decisions belong to one reading of the page
             boxes = "image" (measured from the scan) | "model" (the model's own positions) | None
A line:      {id, top, bottom, left, right, role, draft, text, status, suggest{text, kind}|null}
             draft  = what the first read wrote (never changed afterwards)
             text   = what the document says now
             status = ok | flag (needs a decision) | fixed (suggestion accepted) | kept (first read kept) | edited
An outline:  {state: none|queued|working|ready|error, error, at, sections[{id, title, level, page, line, locked, by}]}
History:     every change, as {id, t, who, kind, page, line, rev, data}. It travels with a shared document and
             is what a merge is computed from (see package.py).
"""
import copy
import json
import os
import shutil
import threading
import time
import uuid
from pathlib import Path

from .paths import data_dir

DEFAULT_OPTIONS = {"kind": "other", "language": "", "hints": "", "never_guess": True,
                   "period": True,         # early modern Spanish hand: period spelling kept, abbreviations handled
                   "abbrev": "expand",     # with period on: "expand" -> q[ue], or "keep" as written
                   "fold": "auto",
                   "columns": "auto"}      # two pages in one picture, or text in columns: "auto" each is transcribed on its own, "off" never         # masking the facing page: "auto" when the model says it is a book, "on" always look, "off" never
ACTIVE = ("waiting", "reading", "checking")
WEIGHT = {"waiting": 1.0, "reading": 0.7, "checking": 0.3}     # share of a page's work still to do


def new_outline():
    return {"state": "none", "error": "", "at": 0, "sections": []}


def new_event(who, kind, page=None, line=None, rev=None, data=None, t=None):
    return {"id": uuid.uuid4().hex[:16], "t": round(t if t is not None else time.time(), 3), "who": who or "",
            "kind": kind, "page": page, "line": line, "rev": rev, "data": data or {}}


def upgrade(doc):
    """Bring a document written by an earlier version up to the current shape."""
    doc.setdefault("uid", uuid.uuid4().hex)
    doc.setdefault("history", [])
    doc.setdefault("paused", False)
    doc.setdefault("jobs", {})                 # at most one of each kind: "vocab", "tag", "search"
    doc.setdefault("searches", [])             # searches the model has done, with what it found
    if not isinstance(doc.get("vocab"), dict):
        doc["vocab"] = {"prompt": "", "types": ["person", "place", "institution", "work", "date", "keyword"], "items": []}
    if not isinstance(doc.get("outline"), dict):
        doc["outline"] = new_outline()
    for k, v in new_outline().items():
        doc["outline"].setdefault(k, copy.deepcopy(v))
    opts = doc.setdefault("options", {})
    for k, v in DEFAULT_OPTIONS.items():
        opts.setdefault(k, False if k == "period" else v)         # an older document keeps how it was read
    for p in doc.get("pages", []):
        p.setdefault("rev", 1 if p.get("lines") or p.get("state") == "ready" else 0)
        if "boxes" not in p:
            p["boxes"] = "model" if p.get("bands") else None
        p.setdefault("stats", {})
        p.setdefault("checked", False)
        p.setdefault("error", "")
        for ln in p.get("lines", []):
            ln.setdefault("left", None)
            ln.setdefault("right", None)
            ln.setdefault("suggest", None)
    return doc


class Store:
    def __init__(self, root=None):
        self.root = Path(root or data_dir() / "docs")
        self.root.mkdir(parents=True, exist_ok=True)
        self.lock = threading.RLock()
        self.docs = {}
        for d in sorted(self.root.iterdir()):
            f = d / "doc.json"
            if f.is_file():
                try:
                    with open(f, encoding="utf-8") as fh:
                        doc = upgrade(json.load(fh))
                    self.docs[doc["id"]] = doc
                except (OSError, ValueError, KeyError):
                    continue
        # work that was under way when the app last quit starts that step again
        for doc in self.docs.values():
            changed = False
            for p in doc.get("pages", []):
                if p.get("state") == "reading":
                    p["state"], changed = "waiting", True
            if doc["outline"].get("state") == "working":
                doc["outline"]["state"], changed = "queued", True
            if changed:
                self._save(doc)

    # -- files
    def dir(self, doc_id):
        return self.root / doc_id

    def cover_path(self, doc_id):
        """The picture that stands for the document in lists: its own image if one was given, else a page."""
        doc = self.get(doc_id) or {}
        cover = doc.get("cover") or {}
        own = self.dir(doc_id) / "cover.jpg"
        if cover.get("custom") and own.is_file():
            return own
        n = int(cover.get("page") or 1)
        return self.page_path(doc_id, n if 1 <= n <= len(doc.get("pages") or []) else 1, thumb=True)

    def page_path(self, doc_id, n, thumb=False):
        return self.dir(doc_id) / ("thumbs" if thumb else "pages") / f"{int(n):04d}.jpg"

    def _save(self, doc):
        d = self.dir(doc["id"])
        d.mkdir(parents=True, exist_ok=True)
        tmp = d / "doc.json.tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(doc, f, ensure_ascii=False)
        os.replace(tmp, d / "doc.json")

    # -- documents
    def create(self, name, options=None, who=""):
        with self.lock:
            opts = dict(DEFAULT_OPTIONS)
            opts.update({k: v for k, v in (options or {}).items() if k in DEFAULT_OPTIONS})
            doc = {"id": uuid.uuid4().hex[:12], "uid": uuid.uuid4().hex,
                   "name": (name or "Untitled").strip()[:120] or "Untitled", "created": time.time(), "paused": False,
                   "options": opts, "pages": [], "outline": new_outline(), "history": []}
            upgrade(doc)
            doc["options"] = opts                      # (upgrade's defaults for older documents do not apply to a new one)
            doc["history"].append(new_event(who, "created", data={"name": doc["name"]}))
            for sub in ("pages", "thumbs"):
                (self.dir(doc["id"]) / sub).mkdir(parents=True, exist_ok=True)
            self.docs[doc["id"]] = doc
            self._save(doc)
            return copy.deepcopy(doc)

    def adopt(self, doc, images, thumbs):
        """Add a document that came from a shared file as a new local copy. images, thumbs: {page n: bytes}."""
        with self.lock:
            doc = upgrade(copy.deepcopy(doc))
            doc["id"] = uuid.uuid4().hex[:12]
            doc["created"] = time.time()
            for sub in ("pages", "thumbs"):
                (self.dir(doc["id"]) / sub).mkdir(parents=True, exist_ok=True)
            for n, raw in images.items():
                with open(self.page_path(doc["id"], n), "wb") as f:
                    f.write(raw)
            for n, raw in thumbs.items():
                with open(self.page_path(doc["id"], n, thumb=True), "wb") as f:
                    f.write(raw)
            for p in doc["pages"]:
                if p.get("state") == "reading":
                    p["state"] = "waiting"
            if doc["outline"].get("state") == "working":
                doc["outline"]["state"] = "queued"
            self.docs[doc["id"]] = doc
            self._save(doc)
            return doc["id"]

    def by_uid(self, uid):
        with self.lock:
            return next((d["id"] for d in self.docs.values() if d.get("uid") == uid), None)

    def add_page(self, doc_id, image, thumb):
        """image, thumb: PIL images (RGB). The page starts in the 'waiting' state."""
        with self.lock:
            doc = self.docs[doc_id]
            n = len(doc["pages"]) + 1
            image.save(self.page_path(doc_id, n), "JPEG", quality=90)
            thumb.save(self.page_path(doc_id, n, thumb=True), "JPEG", quality=80)
            doc["pages"].append({"n": n, "w": image.width, "h": image.height, "state": "waiting", "error": "",
                                 "checked": False, "rev": 0, "boxes": None, "lines": [], "stats": {}})
            self._save(doc)
            return n

    def get(self, doc_id):
        with self.lock:
            doc = self.docs.get(doc_id)
            return copy.deepcopy(doc) if doc else None

    def mutate(self, doc_id, fn):
        """Change a document under the lock and save it. fn(doc) may return a value, which is passed back."""
        with self.lock:
            doc = self.docs.get(doc_id)
            if doc is None:
                raise KeyError(doc_id)
            out = fn(doc)
            self._save(doc)
            return out

    def delete(self, doc_id):
        with self.lock:
            self.docs.pop(doc_id, None)
            shutil.rmtree(self.dir(doc_id), ignore_errors=True)

    @staticmethod
    def remaining(doc):
        """Pages' worth of model work still to do in this document."""
        return sum(WEIGHT.get(p.get("state"), 0.0) for p in doc.get("pages", []))

    @staticmethod
    def summary(doc, sec_per_page=None, ahead=0.0):
        pages = doc.get("pages", [])
        states = [p.get("state") for p in pages]
        flags = sum(1 for p in pages for ln in p.get("lines", []) if ln.get("status") == "flag")
        current = next((p["n"] for p in pages if p.get("state") in ("reading", "checking")), None)
        left = Store.remaining(doc)
        eta = None
        if sec_per_page and left > 0 and not doc.get("paused"):
            eta = int(round((left + ahead) * sec_per_page))
        cover = doc.get("cover") or {}
        return {"id": doc["id"], "uid": doc.get("uid"), "name": doc["name"], "created": doc.get("created"),
                "cover": {"page": int(cover.get("page") or 1), "custom": bool(cover.get("custom")), "v": int(cover.get("v") or 0)},
                "paused": bool(doc.get("paused")), "pages": len(pages), "ready": states.count("ready"),
                "errors": states.count("error"), "active": sum(1 for s in states if s in ACTIVE), "flags": flags,
                "current": current, "checked": sum(1 for p in pages if p.get("checked")), "eta": eta,
                "outline": (doc.get("outline") or {}).get("state", "none"),
                "sections": len((doc.get("outline") or {}).get("sections") or [])}

    def queue_ahead(self, doc_id):
        """Pages' worth of work in documents that will be read before this one (older, not paused)."""
        with self.lock:
            me = self.docs.get(doc_id)
            if me is None:
                return 0.0
            return sum(self.remaining(d) for d in self.docs.values()
                       if d["id"] != doc_id and not d.get("paused") and (d.get("created") or 0) < (me.get("created") or 0))

    def list(self, sec_per_page=None):
        with self.lock:
            out, ahead = [], 0.0
            for d in sorted(self.docs.values(), key=lambda d: d.get("created") or 0):      # the order they are read in
                out.append(self.summary(d, sec_per_page, ahead))
                if not d.get("paused"):
                    ahead += self.remaining(d)
            return sorted(out, key=lambda s: -(s.get("created") or 0))

    def next_work(self, auto_outline=True):
        """The next job for the model -> (doc_id, page n, state), with n = 0 and state 'outline' for a structure
        pass, or None. A structure the user asked for comes first; then pages, oldest document first, a page
        waiting for its check before one not yet read; then the automatic structure of finished documents."""
        with self.lock:
            docs = sorted(self.docs.values(), key=lambda d: d.get("created") or 0)
            for doc in docs:
                if doc["outline"].get("state") == "queued":
                    return doc["id"], 0, "outline"
            for doc in docs:                           # a page someone asked to have read again goes first
                if doc.get("paused"):
                    continue
                for p in doc["pages"]:
                    if p.get("urgent") and p.get("state") in ("checking", "waiting"):
                        return doc["id"], p["n"], p["state"]
            regular = None
            for doc in docs:
                if doc.get("paused") or regular is not None:
                    continue
                for want in ("checking", "waiting"):
                    for p in doc["pages"]:
                        if p.get("state") == want and regular is None:
                            regular = (doc["id"], p["n"], want)
            for doc in docs:                           # keyword lists, tagging and searches the user asked for
                if any(j.get("state") in ("queued", "working") for j in (doc.get("jobs") or {}).values()):
                    return doc["id"], 0, "job"
            if regular is not None:
                return regular
            if auto_outline:
                for doc in docs:
                    if doc.get("paused") or doc["outline"].get("state") != "none":
                        continue
                    pages = doc["pages"]
                    if pages and all(p.get("state") in ("ready", "error") for p in pages) and any(p.get("lines") for p in pages):
                        return doc["id"], 0, "outline"
            return None
