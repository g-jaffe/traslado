"""Sharing a document with another Traslado user, and merging what comes back.

A .traslado file is a zip: manifest.json, doc.json (the document with all its lines, its structure and its full
history of changes) and the page images. It can be made at any point, also while pages are still unread; the
person who opens it can review, edit, and let their own model read the rest.

Opening a file for a document that is already in the library merges the two copies instead of adding a second
one. The merge is computed from the histories:

  - the two histories are joined (every change has its own id, so nothing is counted twice) and put in time order;
  - for each page, the copy that has been read more recently is kept (a page read on only one side comes across);
  - every line then takes the latest decision anyone made about it for that reading of the page, and the same
    holds for "page checked", the document's name, its reading settings and its structure.

So a file can go back and forth any number of times, and each side ends up with the same text and the whole
record of who changed what and when. If two people change the same line, the later change wins and the earlier
one stays in the history, from where it can be restored.

One limit: if both people let their own model read the same page separately, the two readings cannot be merged
line by line. The reading with more review work on it is kept.

Everything in a file is treated as untrusted data: it is checked and cut to shape before it is used.
"""
import io
import json
import time
import zipfile

from PIL import Image

from . import __version__
from .store import DEFAULT_OPTIONS, new_event, new_outline, upgrade

FORMAT = "traslado-document"
FORMAT_VERSION = 1
EXT = ".traslado"
MAX_PAGES = 5000
MAX_IMAGE = 60 * 2 ** 20
MAX_DOC = 300 * 2 ** 20
ORDER = {"waiting": 0, "error": 0, "reading": 0, "checking": 1, "ready": 2}
STATUSES = ("ok", "flag", "fixed", "kept", "edited")
ROLES = ("text", "para", "heading", "item", "margin")


class PackageError(ValueError):
    """The file cannot be used. The message can be shown to the user."""


# ---------------------------------------------------------------------------------------------------- writing
def pack(doc, store, who="", extra=None):
    """-> the bytes of a .traslado file for this document. extra is (file name, bytes): an export of the text to
    carry along in the file's "export" folder, for a reader without Traslado; it is ignored when the file is opened."""
    out = {k: v for k, v in doc.items() if k not in ("id", "paused")}
    manifest = {"format": FORMAT, "version": FORMAT_VERSION, "app": __version__, "uid": doc.get("uid"),
                "name": doc.get("name"), "pages": len(doc.get("pages") or []), "exported_by": who or "",
                "exported_at": round(time.time(), 3)}
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("manifest.json", json.dumps(manifest, ensure_ascii=False, indent=1))
        z.writestr("doc.json", json.dumps(out, ensure_ascii=False))
        if extra:
            z.writestr("export/" + extra[0], extra[1])
        for p in doc.get("pages") or []:
            for thumb, folder in ((False, "pages"), (True, "thumbs")):
                path = store.page_path(doc["id"], p["n"], thumb=thumb)
                if path.is_file():
                    z.write(path, f"{folder}/{int(p['n']):04d}.jpg", compress_type=zipfile.ZIP_STORED)
    return buf.getvalue()


# ---------------------------------------------------------------------------------------------------- reading
def _s(v, n):
    return str(v if v is not None else "")[:n]


def _i(v, lo, hi, default=None):
    try:
        return max(lo, min(hi, int(v)))
    except (TypeError, ValueError):
        return default


def _line(raw, k):
    if not isinstance(raw, dict):
        raw = {}
    sug = raw.get("suggest")
    return {"id": _i(raw.get("id"), 1, 100000, k), "box_ok": bool(raw.get("box_ok", True)), "top": _i(raw.get("top"), 0, 1000), "bottom": _i(raw.get("bottom"), 0, 1000),
            "left": _i(raw.get("left"), 0, 1000), "right": _i(raw.get("right"), 0, 1000),
            "role": raw.get("role") if raw.get("role") in ROLES else "text", "indent": _i(raw.get("indent"), 0, 4, 0) or 0,
            "pin": bool(raw.get("pin")), "grp": str(raw.get("grp") or "")[:24],
            "draft": _s(raw.get("draft"), 1000), "text": _s(raw.get("text"), 1000),
            "status": raw.get("status") if raw.get("status") in STATUSES else "ok",
            "suggest": {"text": _s(sug.get("text"), 1000), "kind": _s(sug.get("kind"), 20)} if isinstance(sug, dict) else None}


def _section(raw, pages):
    if not isinstance(raw, dict):
        return None
    page = _i(raw.get("page"), 1, max(1, pages))
    if page is None:
        return None
    return {"id": _s(raw.get("id"), 24) or None, "title": _s(raw.get("title"), 160), "level": _i(raw.get("level"), 1, 3, 1),
            "page": page, "line": _i(raw.get("line"), 1, 100000, 1), "locked": bool(raw.get("locked")),
            "by": "user" if raw.get("by") == "user" else "model"}


def _event(raw, pages):
    if not isinstance(raw, dict) or not raw.get("id"):
        return None
    data = raw.get("data") if isinstance(raw.get("data"), dict) else {}
    clean = {}
    for k, v in list(data.items())[:12]:
        if k == "sections" and isinstance(v, list):
            clean[k] = [s for s in (_section(x, pages) for x in v[:2000]) if s]
        elif k == "lines" and isinstance(v, list):                 # the lines a region read put on the page
            clean[k] = [_line(x, 0) for x in v[:120] if isinstance(x, dict)]
        elif k == "removed" and isinstance(v, list):
            clean[k] = [i for i in (_i(x, 1, 100000) for x in v[:400]) if i]
        elif k == "box" and isinstance(v, dict):
            clean[k] = {a: _i(v.get(a), 0, 1000, 0) for a in ("x0", "y0", "x1", "y1")}
        elif isinstance(v, (bool, int, float)) or v is None:
            clean[_s(k, 24)] = v
        elif isinstance(v, str):
            clean[_s(k, 24)] = v[:1000]
        elif isinstance(v, dict) and k == "options":
            clean[k] = {a: b for a, b in v.items() if a in DEFAULT_OPTIONS and a != "parts" and (isinstance(b, (bool, str)) or (a == "abbr" and b is None))}
            if isinstance(v.get("parts"), list):
                clean[k]["parts"] = __import__("app.schemas", fromlist=["x"]).clean_parts(v["parts"])
    try:
        t = float(raw.get("t"))
    except (TypeError, ValueError):
        t = 0.0
    return {"id": _s(raw["id"], 32), "t": t, "who": _s(raw.get("who"), 60), "kind": _s(raw.get("kind"), 20),
            "page": _i(raw.get("page"), 0, MAX_PAGES), "line": _i(raw.get("line"), 0, 100000),
            "rev": _i(raw.get("rev"), 0, 100000), "data": clean}


def clean_document(raw):
    """Cut a document from a file to the shape the app uses, dropping anything unexpected."""
    if not isinstance(raw, dict) or not isinstance(raw.get("pages"), list) or not raw.get("uid"):
        raise PackageError("This file does not hold a Traslado document.")
    if len(raw["pages"]) > MAX_PAGES:
        raise PackageError("This document has too many pages to open.")
    opts = {}
    for k, default in DEFAULT_OPTIONS.items():
        v = (raw.get("options") or {}).get(k, default) if isinstance(raw.get("options"), dict) else default
        # (each option in its own kind: the library notes are a list and the abbreviations' switch may be unset; both
        #  were once written out as text here, which the notes panel then could not read)
        from . import schemas
        if k == "parts":
            opts[k] = schemas.clean_parts(v)
        elif k == "abbr":
            opts[k] = v if isinstance(v, bool) else None
        elif k == "notes":
            opts[k] = schemas.note_text(v, 1400)
        else:
            opts[k] = bool(v) if isinstance(default, bool) else _s(v, 600)
    pages = []
    for k, p in enumerate(raw["pages"], 1):
        if not isinstance(p, dict):
            p = {}
        state = p.get("state") if p.get("state") in ORDER else "waiting"
        lines = [_line(x, i) for i, x in enumerate((p.get("lines") or [])[:400], 1)] if isinstance(p.get("lines"), list) else []
        if len({ln["id"] for ln in lines}) != len(lines):          # ids must be unique: number them again if not
            for i, ln in enumerate(lines, 1):
                ln["id"] = i
        stats = {}
        for step in ("read", "check"):
            sv = (p.get("stats") or {}).get(step) if isinstance(p.get("stats"), dict) else None
            if isinstance(sv, dict):
                stats[step] = {"tokens": _i(sv.get("tokens"), 0, 10 ** 7, 0), "seconds": float(_i(sv.get("seconds"), 0, 10 ** 6, 0)),
                               "mode": _s(sv.get("mode"), 20)}
        pages.append({"n": k, "w": _i(p.get("w"), 1, 100000, 1000), "h": _i(p.get("h"), 1, 100000, 1400),
                      "state": "waiting" if state == "reading" else state, "error": _s(p.get("error"), 300),
                      "checked": bool(p.get("checked")), "rev": _i(p.get("rev"), 0, 100000, 0), "rid": _s(p.get("rid"), 32),
                      "boxes": p.get("boxes") if p.get("boxes") in ("image", "model") else None, "lines": lines, "stats": stats,
                      "boxv": _i(p.get("boxv"), 0, 100, 0), "note": _s(p.get("note"), 800), "parts": __import__("app.schemas", fromlist=["x"]).clean_parts(p.get("parts")),
                      "bookmark": " ".join(_s(p.get("bookmark"), 60).split()),
                      "regions": [_s(x, 32) for x in (p.get("regions") or [])[:500] if isinstance(x, str)],
                      "tags": [_s(x, 12) for x in (p.get("tags") or [])[:60] if isinstance(x, str)],
                      "tagged": _i(p.get("tagged"), 0, 100000, 0),
                      "masks": __import__("app.layout", fromlist=["x"]).clean_masks(p.get("masks")), "mask_keep": bool(p.get("mask_keep")),
                      "columns": [[int(a), int(b)] for a, b in (p.get("columns") or [])[:6]] if isinstance(p.get("columns"), list) else []})
    outline = new_outline()
    ro = raw.get("outline") if isinstance(raw.get("outline"), dict) else {}
    outline["sections"] = [s for s in (_section(x, len(pages)) for x in (ro.get("sections") or [])[:2000]) if s]
    outline["state"] = "ready" if (ro.get("state") == "ready" or outline["sections"]) else "none"
    try:
        outline["at"] = float(ro.get("at") or 0)
    except (TypeError, ValueError):
        outline["at"] = 0
    history = [e for e in (_event(x, len(pages)) for x in (raw.get("history") or [])[:200000]) if e]
    rc = raw.get("cover") if isinstance(raw.get("cover"), dict) else {}
    from . import tags
    rv = raw.get("vocab") if isinstance(raw.get("vocab"), dict) else {}
    types = tags.clean_types(rv.get("types"))
    vocab = {"prompt": _s(rv.get("prompt"), 1200), "types": types, "items": tags.clean_items(rv.get("items"), types)}
    by_raw = {str(x.get("id")): x for x in (rv.get("items") or []) if isinstance(x, dict)}
    for it in vocab["items"]:                          # as it was in the file, not "edited by hand"
        it["by"] = "model" if (by_raw.get(it["id"]) or {}).get("by") == "model" else "user"
    live = {x["id"] for x in vocab["items"]}
    for p in pages:
        p["tags"] = [t for t in p["tags"] if t in live]
    tags.count_terms({"pages": pages}, vocab["items"])
    return upgrade({"uid": _s(raw["uid"], 64), "name": _s(raw.get("name"), 120) or "Untitled", "created": time.time(),
                    "cover": {"page": _i(rc.get("page"), 1, max(1, len(pages)), 1), "custom": False, "v": 0},
                    "vocab": vocab, "jobs": {},
                    "paused": False, "options": opts, "pages": pages, "outline": outline, "history": history})


def unpack(data):
    """The bytes of a .traslado file -> (manifest, document, {page: image bytes}, {page: thumbnail bytes}).
    Raises PackageError."""
    try:
        z = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile:
        raise PackageError("This is not a Traslado file.")
    names = {i.filename: i for i in z.infolist()}
    if "manifest.json" not in names or "doc.json" not in names:
        raise PackageError("This is not a Traslado file.")
    try:
        manifest = json.loads(z.read("manifest.json")[:2 ** 20])
    except ValueError:
        raise PackageError("This Traslado file is damaged.")
    if not isinstance(manifest, dict) or manifest.get("format") != FORMAT:
        raise PackageError("This is not a Traslado file.")
    if _i(manifest.get("version"), 0, 10 ** 6, 0) > FORMAT_VERSION:
        raise PackageError("This file was made by a newer version of Traslado. Update the app to open it.")
    if names["doc.json"].file_size > MAX_DOC:
        raise PackageError("This document is too large to open.")
    try:
        doc = clean_document(json.loads(z.read("doc.json")))
    except ValueError as e:
        raise e if isinstance(e, PackageError) else PackageError("This Traslado file is damaged.")
    images, thumbs = {}, {}
    for p in doc["pages"]:
        for folder, into in (("pages", images), ("thumbs", thumbs)):
            name = f"{folder}/{p['n']:04d}.jpg"
            info = names.get(name)
            if info is None or info.file_size > MAX_IMAGE:
                if folder == "pages":
                    raise PackageError(f"The image of page {p['n']} is missing from this file.")
                continue
            raw = z.read(name)
            try:
                with Image.open(io.BytesIO(raw)) as im:
                    im.verify()
            except Exception:
                raise PackageError(f"The image of page {p['n']} in this file cannot be read.")
            into[p["n"]] = raw
    manifest = {"name": _s(manifest.get("name"), 120), "exported_by": _s(manifest.get("exported_by"), 60),
                "exported_at": manifest.get("exported_at"), "app": _s(manifest.get("app"), 20)}
    return manifest, doc, images, thumbs


# ---------------------------------------------------------------------------------------------------- merging
def _decisions(history, page):
    """How many review decisions the history holds for this reading of a page."""
    return sum(1 for e in history if e.get("page") == page["n"] and e.get("kind") in ("line", "checked")
               and (e["data"].get("rid") or "") == (page.get("rid") or ""))


def replay(doc):
    """Bring a document's lines, names, settings and structure to what its history says, in time order."""
    by_n = {p["n"]: p for p in doc["pages"]}
    for e in sorted(doc["history"], key=lambda e: (e["t"], e["id"])):
        kind, data = e["kind"], e["data"]
        p = by_n.get(e.get("page"))
        same_reading = p is not None and e.get("rev") == p.get("rev") and (data.get("rid") or "") in ("", p.get("rid") or "")
        if kind == "line" and same_reading:
            ln = next((x for x in p["lines"] if x["id"] == e.get("line")), None)
            if ln is not None and isinstance(data.get("text"), str) and data.get("status") in STATUSES:
                ln["text"], ln["status"] = data["text"], data["status"]
                if data.get("role") in ROLES:              # the line's place in the layout was changed too
                    ln["role"], ln["indent"] = data["role"], _i(data.get("indent"), 0, 4, 0) or 0
        elif kind == "checked" and same_reading:
            p["checked"] = bool(data.get("checked"))
        elif kind == "region" and same_reading and e["id"] not in (p.get("regions") or []):
            from .pipeline import replace_region
            new = [dict(x) for x in data.get("lines") or [] if x.get("id")]
            stays = {x["id"] for x in p["lines"]} - set(data.get("removed") or [])
            if (new or data.get("removed")) and not stays & {x["id"] for x in new}:         # two people adding lines at once: the first stands
                replace_region(p, data.get("removed") or [], new, None, keep_ids=True)
            p.setdefault("regions", []).append(e["id"])
        elif kind == "note" and p is not None:
            p["note"] = str(data.get("note") or "")[:800]
        elif kind == "bookmark" and p is not None:
            p["bookmark"] = " ".join(str(data.get("name") or "").split())[:60]
        elif kind == "rename" and data.get("name"):
            doc["name"] = str(data["name"])[:120]
        elif kind == "options" and isinstance(data.get("options"), dict):
            doc["options"].update({k: v for k, v in data["options"].items() if k in DEFAULT_OPTIONS})
        elif kind == "outline" and isinstance(data.get("sections"), list):
            doc["outline"]["sections"] = [dict(s) for s in data["sections"]]
            doc["outline"]["state"], doc["outline"]["at"], doc["outline"]["error"] = "ready", e["t"], ""


def merge(local, incoming, who=""):
    """Merge a copy that came from a file into the local document (changed in place).
    -> {"events": new changes taken in, "pages": pages taken from the file, "people": who made those changes}."""
    known = {e["id"] for e in local["history"]}
    fresh = [e for e in incoming["history"] if e["id"] not in known]
    union = sorted(local["history"] + fresh, key=lambda e: (e["t"], e["id"]))
    theirs = {p["n"]: p for p in incoming["pages"]}
    taken = 0
    for i, p in enumerate(local["pages"]):
        q = theirs.get(p["n"])
        if q is None:
            continue
        if q["rev"] > p["rev"]:
            take = True
        elif q["rev"] < p["rev"]:
            take = False
        elif (q.get("rid") or "") != (p.get("rid") or "") and q["rev"] > 0:
            take = _decisions(union, q) > _decisions(union, p)        # read separately on both sides
        else:
            take = ORDER.get(q["state"], 0) > ORDER.get(p["state"], 0)
        if take:
            keep = {"n": p["n"], "w": p["w"], "h": p["h"]}
            local["pages"][i] = dict({k: v for k, v in q.items()}, **keep)
            taken += 1
    local["history"] = union
    replay(local)
    people = sorted({e["who"] for e in fresh if e.get("who")})
    local["history"].append(new_event(who, "merge", data={"changes": len(fresh), "pages": taken, "from": ", ".join(people)[:200]}))
    return {"events": len(fresh), "pages": taken, "people": people}
