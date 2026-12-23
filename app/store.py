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
An outline:  {state: none|queued|working|ready|error, error, at, sections[{id, title, level, page, line, locked, by, kind?}]}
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
                   "notes": "",            # the editor's notes to the model, for every page of this document
                   "parts": [],            # prompts added to those notes from the library: [{name, text}]
                   "images": False,        # the index, entities, tagging and questions are given each page's picture with its text
                   "abbr": None,           # abbreviations expanded in [brackets]: True / False; None = as before 0.48 (see schemas.abbr_on)
                   "period": True,         # early modern Spanish hand: period spelling kept, abbreviations handled
                   "abbrev": "expand",     # with period on: "expand" -> q[ue], or "keep" as written
                   "check": "on",          # "on": each page is checked against its scan after it is transcribed; "off": never by itself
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
        opts.setdefault(k, False if k == "period" else copy.deepcopy(v))         # an older document keeps how it was read
    # A document opened from a Traslado file before 0.59.2 had its library notes and the abbreviations' switch written
    # out as text ("[{'name': ...}]", "None"): they are read back into what they were.
    def as_list(v):
        if isinstance(v, str):
            try:
                v = __import__("ast").literal_eval(v) if v.strip().startswith("[") else []
            except (ValueError, SyntaxError):
                v = []
        return [x for x in v if isinstance(x, dict) and str(x.get("text") or "").strip()] if isinstance(v, list) else []
    opts["parts"] = as_list(opts.get("parts"))
    if not isinstance(opts.get("abbr"), bool):
        opts["abbr"] = {"True": True, "False": False}.get(str(opts.get("abbr")), None)
    for p in doc.get("pages") or []:
        if isinstance(p, dict) and "parts" in p and not isinstance(p["parts"], list):
            p["parts"] = as_list(p["parts"])
    # (the language and the words to expect had boxes of their own before 0.48: they are now part of the notes)
    old = [f"It is written in {opts['language']}." if str(opts.get("language") or "").strip() else "",
           ("Names and words that may appear (use them only where the writing matches): " + " ".join(str(opts["hints"]).split())) if str(opts.get("hints") or "").strip() else ""]
    if any(old):
        opts["notes"] = " ".join(x for x in [str(opts.get("notes") or "").strip()] + old if x)[:1400]
        opts["language"], opts["hints"] = "", ""
    for p in doc.get("pages", []):
        p.setdefault("rev", 1 if p.get("lines") or p.get("state") == "ready" else 0)
        if "boxes" not in p:
            p["boxes"] = "model" if p.get("bands") else None
        p.setdefault("stats", {})
        # automatic masks from before the page was turned (earlier versions turned them with it: a band across the page)
        turn = int((p.get("reg") or {}).get("turn") or 0)
        if turn and any(m.get("by") == "auto" and "img" not in m for m in p.get("masks") or []):
            p["masks"] = [m for m in p["masks"] if m.get("by") != "auto" or "img" in m]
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

    def add_page(self, doc_id, image, thumb, state="waiting", q=None, qat=0.0):
        """image, thumb: PIL images (RGB). state: "waiting" (in line for the model) or "new" (imported, and left
        alone until someone asks for it to be transcribed). q, qat: the request it belongs to, and when it was made."""
        with self.lock:
            doc = self.docs[doc_id]
            n = len(doc["pages"]) + 1
            image.save(self.page_path(doc_id, n), "JPEG", quality=90)
            thumb.save(self.page_path(doc_id, n, thumb=True), "JPEG", quality=80)
            doc["pages"].append({"n": n, "w": image.width, "h": image.height, "state": state if state in ("waiting", "new") else "waiting",
                                 "error": "", "checked": False, "rev": 0, "boxes": None, "lines": [], "stats": {},
                                 **({"q": q, "qat": qat} if q else {})})
            self._save(doc)
            return n

    def turn_page(self, doc_id, n, deg):
        """Turn a page's picture (and its thumbnail) by deg anticlockwise: 90, 180 or 270. -> (width, height) after.
        The page's record is the caller's to update (its size, and anything placed on the picture)."""
        from PIL import Image
        deg = int(deg) % 360
        with self.lock:
            for thumb, q in ((False, 92), (True, 80)):
                path = self.page_path(doc_id, n, thumb=thumb)
                if os.path.isfile(path):
                    with Image.open(path) as im:
                        out = im.convert("RGB").rotate(deg, expand=True)
                    out.save(path, "JPEG", quality=q)
                    if not thumb:
                        size = out.size
            return size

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
                "fresh": states.count("new"),
                "current": current, "checked": sum(1 for p in pages if p.get("checked")), "eta": eta,
                "outline": (doc.get("outline") or {}).get("state", "none"),
                "sections": len((doc.get("outline") or {}).get("sections") or [])}

    def queue(self):
        """What is in line for the model, as the requests that were made: one entry for "transcribe these pages",
        however many pages, one for a keyword list, and so on, in the order they will be worked on (the newest
        first). -> [{doc, name, q, kind, at, left, total, pages, paused}]."""
        with self.lock:
            out = []
            for doc in self.docs.values():
                made, groups = doc.get("created") or 0, {}
                asked = {}                                 # pages of each request, done ones too: how far it has come
                for p in doc["pages"]:
                    asked[p.get("q") or ""] = asked.get(p.get("q") or "", 0) + 1
                for p in doc["pages"]:
                    if p.get("state") in ACTIVE:
                        g = groups.setdefault(p.get("q") or "", {"at": 0.0, "pages": [], "kinds": set(), "now": None, "work": 0.0})
                        g["work"] += WEIGHT.get(p.get("state"), 0.0)
                        g["at"] = max(g["at"], float(p.get("qat") or 0))
                        g["pages"].append(p["n"])
                        g["kinds"].add(p.get("qk") or ("check" if p["state"] == "checking" and p.get("lines") else "transcribe"))
                for q, g in groups.items():
                    out.append({"doc": doc["id"], "name": doc["name"], "q": q, "kind": "check" if g["kinds"] == {"check"} else "transcribe",
                                "at": g["at"], "left": len(g["pages"]), "of": len(doc["pages"]), "first": min(g["pages"]),
                                "pages": g["pages"][:400], "paused": bool(doc.get("paused")), "made": made,
                                "work": round(g["work"], 2), "total": max(asked.get(q, 0), len(g["pages"]))})
                for kind, j in (doc.get("jobs") or {}).items():
                    if j.get("state") in ("queued", "working"):
                        out.append({"doc": doc["id"], "name": doc["name"], "q": "job:" + kind, "kind": kind, "at": float(j.get("qat") or 0),
                                    "left": max(0, int(j.get("total") or 0) - int(j.get("done") or 0)), "of": int(j.get("total") or 0),
                                    "query": str(j.get("query") or "")[:80], "paused": False, "made": made,
                                    "done": int(j.get("done") or 0), "started": float(j.get("started") or 0), "writing": bool(j.get("writing"))})
                if doc["outline"].get("state") in ("queued", "working"):
                    out.append({"doc": doc["id"], "name": doc["name"], "q": "outline", "kind": "outline", "at": float(doc["outline"].get("qat") or time.time()),
                                "left": 0, "of": 0, "paused": False, "made": made, "scenes": bool(doc["outline"].get("scenes")),
                                "part": int(doc["outline"].get("part") or 0), "parts": int(doc["outline"].get("parts") or 0), "sub": int(doc["outline"].get("sub") or 0), "subs": int(doc["outline"].get("subs") or 0),
                                "started": float(doc["outline"].get("started") or 0) if doc["outline"].get("state") == "working" else 0.0})
            out.sort(key=lambda it: (it["paused"], -it["at"], it["made"]))
            return out

    def text_chars(self, doc_id):
        """How much transcription a document has, in characters (for the time its text takes the model to read)."""
        with self.lock:
            doc = self.docs.get(doc_id)
            return sum(len(ln.get("text") or "") for p in (doc or {}).get("pages", []) for ln in p.get("lines") or [])

    def newer_than(self, at):
        """Is anything in line that was asked for after `at`? Work that takes many calls (the index, its summaries)
        asks this between calls and steps aside for it: what was asked for most recently is done first."""
        at = float(at or 0)
        with self.lock:
            for doc in self.docs.values():
                if doc["outline"].get("state") == "queued" and float(doc["outline"].get("qat") or 0) > at:
                    return True
                if any(j.get("state") in ("queued", "working") and float(j.get("qat") or 0) > at for j in (doc.get("jobs") or {}).values()):
                    return True
                if not doc.get("paused") and any(p.get("state") in ("checking", "waiting") and float(p.get("qat") or 0) > at for p in doc["pages"]):
                    return True
        return False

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
        pass or 'job' for a keyword list, tagging or search; or None.

        What was asked for most recently is done first. Every request (transcribe these pages, check them again,
        build the keyword list, work out the structure) carries the time it was made; the newest request with work
        left is the one worked on, a page waiting for its check before one not yet transcribed, then in page order.
        Pages of a paused document, and pages that were imported but never asked for ("new"), are left alone.
        Last of all comes the automatic structure of a document whose pages are all done."""
        with self.lock:
            docs = sorted(self.docs.values(), key=lambda d: d.get("created") or 0)
            best = None                                    # (sort key, answer)

            def offer(at, created, rank, n, answer):
                nonlocal best
                key = (-float(at or 0), created or 0, rank, n)
                if best is None or key < best[0]:
                    best = (key, answer)
            for doc in docs:
                made = doc.get("created") or 0
                if doc["outline"].get("state") == "queued":
                    offer(doc["outline"].get("qat") or time.time(), made, 0, 0, (doc["id"], 0, "outline"))
                for j in (doc.get("jobs") or {}).values():
                    if j.get("state") in ("queued", "working"):
                        offer(j.get("qat") or 0, made, 0, 0, (doc["id"], 0, "job"))
                if doc.get("paused"):
                    continue
                for p in doc["pages"]:
                    if p.get("state") in ("checking", "waiting"):
                        offer(p.get("qat") or 0, made, 1 if p["state"] == "checking" else 2, p["n"], (doc["id"], p["n"], p["state"]))
            if best is not None:
                return best[1]
            if auto_outline:
                for doc in docs:
                    if doc.get("paused") or doc["outline"].get("state") != "none":
                        continue
                    pages = doc["pages"]
                    if pages and all(p.get("state") in ("ready", "error") for p in pages) and any(p.get("lines") for p in pages):
                        return doc["id"], 0, "outline"
            return None
