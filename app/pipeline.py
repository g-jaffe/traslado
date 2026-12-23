"""The work: one background thread that takes pages through the two passes and documents through the structure
pass, plus the connection test, the temperature limit and the speed estimate.

Pass 1 reads a page into lines. Pass 2 sends the same image back with the draft and asks only for the lines that
are wrong; those lines are flagged for the user with the suggested text. Nothing is changed without the user.
"""
import copy
import json
import os
import re
import difflib
import logging
import threading
import time
import uuid

from . import detect, figures, ingest, keychain, layout, models, modeltest, outline, schemas, tags, thermal
from .llama_runtime import ManagedServer, find_llama_server
from . import hardware
from . import regularise
from . import llm as llm_fit
from .llm import Client, LLMError
from .store import new_event

log = logging.getLogger("traslado.pipeline")
COOL_MARGIN = 5.0                 # once paused for heat, continue this many degrees below the limit
BOX_VERSION = 2                   # how line boxes are found; pages boxed by an older way are done again at start


def edit_distance(a, b):
    """The number of single-character changes (insert, delete, replace) that turn a into b."""
    if len(a) < len(b):
        a, b = b, a
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i]
        for j, cb in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ca != cb)))
        prev = cur
    return prev[-1]


def page_reference(page):
    """A page's text as it stands, in reading order, on one line: what a model's transcription is scored against.
    Marginal notes are left out (a first transcription of the whole page does not separate them the same way)."""
    return " ".join(" ".join(str(ln.get("text") or "") for ln in page.get("lines") or [] if ln.get("role") != "margin").split())


class NoModel(RuntimeError):
    """The app is set to run a model itself and there is none to run."""


def normalize_lines(raw):
    """The model's lines -> (the lines the app keeps, a rough vertical position per line or None).
    The model's positions are kept only as hints: boxes are measured from the image (place_lines)."""
    out, hints = [], []
    for item in raw or []:
        text = " ".join(str(item.get("text") or "").split())
        if not text:
            continue
        try:
            top, bottom = float(item.get("top")), float(item.get("bottom"))
            hint = (top + bottom) / 2.0
        except (TypeError, ValueError):
            top, bottom, hint = -1.0, -1.0, None
        role = item.get("role") if item.get("role") in schemas.ROLES else "text"
        out.append({"id": len(out) + 1, "top": top, "bottom": bottom, "left": None, "right": None, "role": role,
                    "draft": text, "text": text, "status": "ok", "suggest": None})
        hints.append(hint)
    return out, hints


def locate(image):
    """The lines of writing on a page image -> (boxes in per mille, top to bottom; how they were found).
    The text detector when it is available, the simpler ink measurement otherwise."""
    if image is None:
        return [], None
    got = detect.lines(image)
    if got is not None:
        return got, "detector"
    return layout.detect_lines(image), "ink"


def place_lines(lines, hints, image):
    """Give every line its box, with real left and right edges.

    The boxes are located on the image and the model's lines are matched to them in order, checked against the
    length of each line's text (layout.align). Each line gets box_ok: does its box agree with its text? When
    the page cannot be located that way, the model's own positions are used if they at least describe a page
    read from top to bottom (full width, box_ok False); otherwise the lines get no box.
    -> ("image" | "model" | None, is any match in doubt?, the located boxes)"""
    boxes, _how = locate(image)
    placed, share, agree = layout.align(hints, boxes, [ln["text"] for ln in lines]) if boxes else ([], 0.0, [])
    if boxes and lines and share >= 0.6:
        for ln, bx, good in zip(lines, placed, agree):
            for k in ("top", "bottom", "left", "right"):
                ln[k] = int(bx[k]) if bx else None
            ln["box_ok"] = bool(bx) and bool(good)
        return "image", (share < 1.0 or not all(agree)), boxes
    good = [ln for ln in lines if ln["top"] is not None and 0 <= ln["top"] < ln["bottom"] <= 1000]
    rising = sum(1 for a, b in zip(good, good[1:]) if b["top"] >= a["top"] - 5)
    usable = bool(lines) and len(good) >= 0.8 * len(lines) and (len(good) < 2 or rising >= 0.8 * (len(good) - 1))
    for ln in lines:
        ok = usable and ln["top"] is not None and 0 <= ln["top"] < ln["bottom"] <= 1000
        ln["top"], ln["bottom"] = (int(ln["top"]), int(ln["bottom"])) if ok else (None, None)
        ln["left"], ln["right"], ln["box_ok"] = None, None, False
    return ("model" if usable else None), bool(lines), boxes


def marked_image(path, boxes, side):
    """The page with the located boxes drawn on it and numbered, as JPEG bytes: what the model is shown when it
    is asked which box each transcribed line is in."""
    import io
    from PIL import Image, ImageDraw, ImageFont
    with Image.open(path) as im:
        im = im.convert("RGB")
        im.thumbnail((int(side), int(side)), Image.LANCZOS)
        d = ImageDraw.Draw(im)
        w, h = im.size
        for k, b in enumerate(boxes, 1):
            x0, y0, x1, y1 = w * b["left"] / 1000.0, h * b["top"] / 1000.0, w * b["right"] / 1000.0, h * b["bottom"] / 1000.0
            d.rectangle([x0, y0, x1, y1], outline=(214, 30, 30), width=2)
            size = int(max(14, min(30, (y1 - y0) * 0.75)))
            try:
                font = ImageFont.load_default(size=size)
            except TypeError:
                font = ImageFont.load_default()
            label = str(k)
            tw = d.textlength(label, font=font) + 8
            lx = x0 - tw - 2 if x0 - tw - 2 >= 0 else x0 + 2          # in the margin beside the line when there is room
            d.rectangle([lx, y0, lx + tw, y0 + size + 4], fill=(214, 30, 30))
            d.text((lx + 4, y0 + 1), label, fill="white", font=font)
        buf = io.BytesIO()
        im.save(buf, "JPEG", quality=88)
        return buf.getvalue()


def apply_confirmation(lines, boxes, answer):
    """The model's answer to "which numbered box holds each line?" -> were the boxes reassigned from it?
    The answer is used only when it is usable: one number per line, real box numbers, hardly any box used
    twice, and mostly in reading order. Anything else leaves the matching as it was."""
    try:
        picks = [int(v) for v in answer]
    except (TypeError, ValueError):
        return False
    if len(picks) != len(lines) or any(v < 0 or v > len(boxes) for v in picks):
        return False
    used = [v for v in picks if v]
    if len(used) < 0.6 * len(lines) or len(set(used)) < 0.9 * len(used):
        return False
    if sum(1 for a, b in zip(used, used[1:]) if b > a) < 0.8 * max(1, len(used) - 1):
        return False
    seen = set()
    for ln, v in zip(lines, picks):
        bx = boxes[v - 1] if v and v not in seen else None
        seen.add(v)
        for k in ("top", "bottom", "left", "right"):
            ln[k] = int(bx[k]) if bx else None
        ln["box_ok"] = bool(bx)
    return True


def region_lines(lines, box, image):
    """Lines read from a part of a page -> the same lines with boxes in the coordinates of the whole page.
    box: the part, {x0, y0, x1, y1} in per mille of the page. image: the cut-out that was read."""
    hints = [((ln["top"] + ln["bottom"]) / 2.0) if ln["top"] is not None and ln["top"] >= 0 else None for ln in lines]
    kind, _doubt, _boxes = place_lines(lines, hints, image)
    bw, bh = box["x1"] - box["x0"], box["y1"] - box["y0"]
    for ln in lines:
        if kind and ln["top"] is not None:
            ln["top"], ln["bottom"] = int(box["y0"] + ln["top"] * bh / 1000.0), int(box["y0"] + ln["bottom"] * bh / 1000.0)
            if ln["left"] is not None:
                ln["left"], ln["right"] = int(box["x0"] + ln["left"] * bw / 1000.0), int(box["x0"] + ln["right"] * bw / 1000.0)
            else:
                ln["left"], ln["right"] = int(box["x0"]), int(box["x1"])
        else:
            ln["top"] = ln["bottom"] = ln["left"] = ln["right"] = None
    if lines and all(ln["top"] is None for ln in lines):               # nothing located: share the area out evenly
        step = bh / float(len(lines))
        for i, ln in enumerate(lines):
            ln.update(top=int(box["y0"] + i * step), bottom=int(box["y0"] + (i + 1) * step), left=int(box["x0"]), right=int(box["x1"]), box_ok=False)
    return lines


_NUMBER = re.compile(r"^[\s.·…,;:()\[\]-]*(\d{1,4}|[ivxlcdm]{1,8})[\s.·…,;:()\[\]-]*$", re.I)


def table_rows(lines):
    """A table of contents, an index, a list of accounts: each entry has its page number or its sum at the far end of
    its row, and a model often gives that number as a line of its own, or calls it a note in the margin. They are
    not notes. A line that is only a number is joined to the entry it is level with (or, without places, the line
    before it), and where a page still has many "marginal notes" (more than a third of its lines, and more than
    three) they are taken back into the text: real marginal notes are few. -> the lines, renumbered."""
    if len(lines) < 4:
        return lines
    out = []
    for ln in lines:
        text = ln.get("text") or ""
        if _NUMBER.match(text) and out and ln.get("role") != "heading":
            # (a line that could not be placed has no top and bottom at all: None, not a number)
            at = lambda x: all(isinstance(x.get(k), (int, float)) and x.get(k) >= 0 for k in ("top", "bottom"))
            placed = [q for q in out if q.get("role") not in ("margin",) and at(q) and at(ln)
                      and min(q["bottom"], ln["bottom"]) - max(q["top"], ln["top"]) > 0.5 * min(q["bottom"] - q["top"], ln["bottom"] - ln["top"])
                      and not _NUMBER.search(q["text"].split()[-1])]
            # without places, only a number the model called a marginal note goes to the line before it (a page's own
            # number, standing alone at its head or foot, stays a line)
            prev = placed[-1] if placed else (out[-1] if ln.get("role") == "margin" and out[-1].get("role") != "margin" else None)
            if prev is not None and prev.get("role") != "heading":
                prev["text"] = prev["draft"] = f"{prev['text']} {text.strip()}"
                if prev.get("right") is not None and ln.get("right") is not None:
                    prev["right"] = max(prev["right"], ln["right"])
                continue
        out.append(ln)
    notes = [ln for ln in out if ln.get("role") == "margin"]
    if len(notes) > 3 and len(notes) > len(out) / 3.0:
        for ln in notes:
            ln["role"] = "text"
    for k, ln in enumerate(out):
        ln["id"] = k + 1
    return out


def figure_text(lines, figs):
    """Words that stand inside a picture (the names on a map, the labels of a diagram) are not lines of writing: they
    lie at any angle and anywhere, and the boxes found for them were a clutter of bands across the picture. Such a
    line keeps its text and is marked as belonging to the picture ("fig": its id), and has no place of its own on
    the page: nothing is drawn for it over the picture. A line is taken as a picture's when its box lies in the
    picture, or, where it has no trusted box, when it stands at the height of a picture that fills the page's
    width (or the whole page). -> how many were marked."""
    count = 0
    for ln in lines:
        if ln.get("pin") or ln.get("role") == "margin":
            continue
        num = lambda k: ln.get(k) if isinstance(ln.get(k), (int, float)) and ln.get(k) >= 0 else None
        top, bottom, left, right = num("top"), num("bottom"), num("left"), num("right")
        if top is None or bottom is None:
            continue
        cy = (top + bottom) / 2.0
        for f in figs or []:
            wide = f.get("whole") or f["x1"] - f["x0"] >= 600
            inside_y = f.get("whole") or f["y0"] + 12 <= cy <= f["y1"] - 12
            if left is not None and right is not None and ln.get("box_ok"):
                hit = inside_y and f["x0"] <= (left + right) / 2.0 <= f["x1"]
            else:
                hit = inside_y and wide
            if hit:
                for k in ("top", "bottom", "left", "right"):
                    ln[k] = None
                ln["fig"], ln["box_ok"] = f.get("id") or True, False
                if ln.get("role") in ("para", "item", "heading"):
                    ln["role"] = "text"
                count += 1
                break
    return count


def margin_from_boxes(lines):
    """A note written in the margin stands outside the column the text is written in. Where the lines' boxes
    are trusted, a short line whose box lies wholly to the left or right of that column is taken as a
    marginal note (role "margin"): it is kept out of the running text and shown and exported as a footnote."""
    ok = [ln for ln in lines if ln.get("box_ok") and ln.get("left") is not None and ln.get("right") is not None]
    if len(ok) < 5:
        return lines
    widest = max(ln["right"] - ln["left"] for ln in ok)
    full = [ln for ln in ok if ln["right"] - ln["left"] >= 0.5 * widest]
    if len(full) < 3:
        return lines
    lefts, rights = sorted(ln["left"] for ln in full), sorted(ln["right"] for ln in full)
    col_l, col_r = lefts[len(lefts) // 4], rights[(3 * len(rights)) // 4]
    # The other way round first: a line the model called a marginal note that begins exactly where the lines of
    # the text begin is no note but a short line of the text: the last word of a paragraph left alone on its
    # line, a line of dialogue of one word. A note stands beside the column, not in it. (Where the text begins is
    # taken from the lines themselves, so this holds for a page of two columns as for one.)
    starts = [ln["left"] for ln in full]
    for ln in ok:
        if ln.get("role") == "margin" and sum(1 for x in starts if abs(x - ln["left"]) <= 12) >= 3 and ln["right"] <= col_r + 12:
            ln["role"] = "text"
    found = []
    for ln in ok:
        # (wholly beside the column: a word or two at the column's own left edge is narrow too, but begins with it)
        outside = (ln["right"] <= col_l + 12 and ln["left"] < col_l - 15) or ln["left"] >= col_r - 12
        if outside and ln["right"] - ln["left"] <= 0.35 * (col_r - col_l) and ln.get("role") in ("text", "para", "item") \
                and not _NUMBER.match(ln.get("text") or ""):         # a page or line number is not a note
            found.append(ln)
    if len(found) > max(3, len(lines) / 3.0):
        return lines                                   # that many: a table or a list set in columns, not notes
    for ln in found:
        ln["role"] = "margin"
    return lines


def indent_from_boxes(lines):
    """Paragraphs in a manuscript begin with an indented line. Where the lines' boxes are trusted, a line that
    starts clearly to the right of the page's left margin but runs on to the right margin is taken as the start
    of a paragraph (role "para", indent 1) unless the model already gave it a role of its own. A short line set
    in from both sides (a centred heading, a signature) is left alone."""
    ok = [ln for ln in lines if ln.get("box_ok") and ln.get("left") is not None and ln.get("right") is not None and ln.get("role") != "margin"]
    if len(ok) < 4:
        return lines
    lefts, rights = sorted(ln["left"] for ln in ok), sorted(ln["right"] for ln in ok)
    margin, edge = lefts[len(lefts) // 4], rights[(3 * len(rights)) // 4]      # where most lines begin and end
    for ln in ok:
        set_in = ln["left"] - margin
        if 28 <= set_in <= 240 and ln["right"] >= edge - 60 and ln.get("role") in ("text", "para"):
            ln["role"], ln["indent"] = "para", 1
    return lines


def all_unclear(lines):
    """Is every line nothing but [unclear] marks?"""
    return all(not re.sub(r"[\W_]+", "", re.sub(r"\[unclear\]", "", ln.get("text") or "", flags=re.I)) for ln in lines)


def replace_region(page, removed, new_lines, before=None, keep_ids=False):
    """Put lines read from a part of the page in place of the lines that were there. Existing lines keep their
    ids (the history refers to them); the new lines get ids after the highest one (keep_ids: they come from
    a shared file's history and keep the ids they were given there). -> the new lines, with ids.
    removed: ids to take out. before: the id of the line the new ones go in front of (None: where the first
    removed line was, else by position on the page, else at the end)."""
    old = page.get("lines") or []
    removed = set(removed or [])
    next_id = max([ln["id"] for ln in old] + [0]) + 1
    fresh = []
    for k, ln in enumerate(new_lines):
        fresh.append(dict(ln, id=(ln.get("id") if keep_ids else None) or next_id + k))
    at = None
    if before is not None:
        at = next((i for i, ln in enumerate(old) if ln["id"] == before), None)
    if at is None and removed:
        at = next((i for i, ln in enumerate(old) if ln["id"] in removed), None)
    if at is None:
        top = min([ln["top"] for ln in fresh if ln.get("top") is not None] or [None]) if fresh else None
        if top is not None:
            at = next((i for i, ln in enumerate(old) if ln.get("top") is not None and ln["top"] > top), len(old))
        else:
            at = len(old)
    kept_before = [ln for ln in old[:at] if ln["id"] not in removed]
    kept_after = [ln for ln in old[at:] if ln["id"] not in removed]
    page["lines"] = kept_before + fresh + kept_after
    return fresh


def apply_fixes(lines, fixes):
    """Turn the check pass's answer into flags. A fix that repeats the draft is no fix."""
    for fx in fixes or []:
        try:
            i = int(fx.get("line")) - 1
        except (TypeError, ValueError):
            continue
        if not 0 <= i < len(lines):
            continue
        new = " ".join(str(fx.get("text") or "").split())
        ln = lines[i]
        if not new or new == ln["draft"] or ln["status"] != "ok":
            continue
        kind = fx.get("kind") if fx.get("kind") in schemas.FIX_KINDS else "word"
        ln["suggest"], ln["status"] = {"text": new, "kind": kind}, "flag"
    for ln in lines:
        if ln["status"] == "ok" and "[unclear]" in ln["draft"].lower():
            ln["suggest"], ln["status"] = None, "flag"
    return lines


class _Halt:
    """What a model call watches: set when the app is quitting, or when the page being worked on was sent back
    to be read again (so its answer would be thrown away anyway)."""

    def __init__(self, stop, cancel):
        self.stop, self.cancel = stop, cancel

    def is_set(self):
        return self.stop.is_set() or self.cancel.is_set()


# the model's words for which way the writing lies, as degrees to turn the picture anticlockwise to make it upright
WAYS = {"upright": 0, "turned_right": 90, "upside_down": 180, "turned_left": 270}
WAY_NAMES = {v: k for k, v in WAYS.items()}


def survey_summary(pages):
    """What the model's look over the document comes to, for the person: the most common answer to each question."""
    seen = [v for v in pages.values() if isinstance(v, dict)]
    if not seen:
        return {}
    most = lambda key: max(set(v.get(key) for v in seen), key=lambda x: sum(1 for v in seen if v.get(key) == x))
    count = lambda fn: sum(1 for v in seen if fn(v))
    return {"looked": len(seen), "writing": most("writing"), "two_pages": count(lambda v: v.get("pages") == 2),
            "facing_strip": count(lambda v: v.get("facing_strip")), "turned": count(lambda v: v.get("way") not in (None, "upright")),
            "columns": max(int(v.get("columns") or 1) for v in seen), "margin_notes": count(lambda v: v.get("margin_notes")),
            "footnotes": count(lambda v: v.get("footnotes")), "pictures": count(lambda v: v.get("picture"))}


TOUCHED = ("fixed", "kept", "edited")      # line states that record a decision by the person


def turned(q, deg, size):
    """A page's record after its picture was turned deg anticlockwise (the picture itself is turned by the store).
    The person's masks turn with it. Masks found automatically (the fold of a book) are dropped: they were found on
    the picture the wrong way round, and the fold is looked for again before the page is next transcribed. Line
    places and the boxes and columns found on the picture are dropped too. -> was the page's text worked on by the
    person (then it is not transcribed again by itself)?"""
    q["img"] = int(q.get("img") or 0) + 1                  # the picture changed: the screen fetches it again
    q["w"], q["h"] = size
    q["masks"] = layout.turn_masks([m for m in q.get("masks") or [] if m.get("by") != "auto"], deg)
    q["boxes"], q["columns"] = None, []
    q.pop("figures", None)                                 # looked for again on the picture as it now is
    q.pop("fig_drop", None)
    for ln in q.get("lines") or []:
        for k in ("top", "bottom", "left", "right"):
            ln.pop(k, None)
    return any(ln.get("status") in TOUCHED for ln in q.get("lines") or [])


def stale_masks(q):
    """Take off a page's automatic masks that were found on another picture of it: before it was turned (an earlier
    version turned the fold's mask with the page, which left a band across it), or on a version that did not note
    which picture a mask was found on while the page has been turned. The fold is looked for again. -> any taken off?"""
    now, turn = int(q.get("img") or 0), int((q.get("reg") or {}).get("turn") or 0)
    keep = [m for m in q.get("masks") or [] if m.get("by") != "auto" or (m["img"] == now if "img" in m else not turn)]
    gone = len(keep) != len(q.get("masks") or [])
    if gone:
        q["masks"] = keep
    return gone


def read_again(q, who_asked=None):
    """Send a page back to be transcribed from the start (its text came from the picture the wrong way round)."""
    pins = [ln for ln in q.get("lines") or [] if ln.get("pin")]
    q.update(state="waiting", lines=pins, error="", checked=False, stats={}, boxes=None, tags=[], tagged=0)
    if who_asked:
        q.update(who_asked)


def keep_search(d, j, model):
    """A finished search (or a follow-up answered from its conversation) is kept with the document, newest first: it
    was slow to make. A question asked again on its own replaces its earlier answer; a turn of a conversation never
    replaces another."""
    j.update(result={"query": j.get("query"), "hits": j["acc"], "summary": j.get("summary")})
    led = {x.get("chat") for x in d.get("searches") or []}           # questions that opened a conversation with follow-ups
    kept = [x for x in d.get("searches") or [] if x.get("query") != j.get("query") or x.get("chat") or j.get("chat") or x.get("id") in led]
    turn = {"id": uuid.uuid4().hex[:10], "query": j.get("query") or "", "hits": sorted(j["acc"], key=lambda h: h["page"]) if j.get("chat") else list(j["acc"]),
            "summary": j.get("summary"), "t": round(time.time(), 1), "model": (model or "")[:80], "pages": sum(1 for p in d["pages"] if p.get("lines"))}
    for k in ("chat", "asked"):
        if j.get(k):
            turn[k] = j[k]
    if j.get("direct"):
        turn["direct"] = True
    d["searches"] = ([turn] + kept)[:80]


class Engine:
    def __init__(self, settings, store):
        self.settings, self.store = settings, store
        self.managed = ManagedServer(settings)
        self.stop = threading.Event()
        self.cancel = threading.Event()         # give up the call in progress (its page is to be read again)
        self.live = {"doc": None, "page": None, "lines": []}    # the transcription as the model writes it
        self._seen = {}                                          # fold and columns found, by page picture
        self.clock = {"key": None, "t0": 0.0}                   # when work on the current page began
        self.halt = _Halt(self.stop, self.cancel)
        self.wake = threading.Event()
        self.held = False                       # the whole queue is paused by the user: nothing new is started until it is let go
        self.busy = threading.Lock()            # held for one step, or for a connection test
        self.client, self.client_sig = None, None
        self.foreign = False             # a model other than the chosen one is loaded (a comparison is under way)
        self.status = {"state": "idle", "message": "", "doc": None, "page": None, "step": None, "last": None}
        self.thermal_note = ""
        self.in_call = False
        self.paused_s = 0.0                     # time the model has spent paused for heat
        self.thread = self.watcher = None

    # -- the client for the saved settings
    def _sig(self, be):
        return (be.get("mode"), be.get("url"), be.get("model"), be.get("model_path"), be.get("mmproj_path"))

    def _auto_model(self):
        """Nothing chosen yet: take the largest model on this computer that has an image projector."""
        found = models.list_models(self.settings.get().get("model_dirs"))
        pick = next((m for m in found if m["mmproj"]), None)
        if pick is None:
            return None
        self.settings.update({"backend": {"model_path": pick["path"], "mmproj_path": pick["mmproj"], "model_label": pick["name"]}})
        log.info("no model was chosen: using %s", pick["name"])
        return pick

    def _make_client(self, be, adv, key=None, stop=None):
        if be.get("mode") == "managed":
            if not find_llama_server()[0]:
                raise NoModel("This copy of the app has no llama.cpp engine. Choose another way to run the model in Settings.")
            if not be.get("model_path"):
                pick = self._auto_model()
                if pick is None:
                    raise NoModel("No vision model was found on this computer. Download the default one from the library, or choose one in Settings.")
                be = dict(be, model_path=pick["path"], mmproj_path=pick["mmproj"])
            url = self.managed.ensure(be.get("model_path"), be.get("mmproj_path") or "", max(hardware.MIN_CTX, int(adv.get("ctx") or 16384)),
                                      adv.get("mtp") or "auto", stop)
            c = Client(url)
        else:
            if not be.get("url"):
                raise NoModel("No server address is set. Enter one in Settings.")
            if be.get("mode") != "remote":
                key = None                             # a server on this Mac is never sent the remote key
            elif key is None:
                key = keychain.get_key()
            c = Client(be["url"], key, be.get("model") or None)
        c.probe()
        return c

    def get_client(self):
        s = self.settings.get()
        be = s["backend"]
        if self.client is not None and self.client_sig == self._sig(be):
            if be.get("mode") != "managed" or self.managed.status()["state"] == "running":
                return self.client
        managed = be.get("mode") == "managed"
        self._set("starting" if managed else "connecting",
                  "Starting the model. Large models take a minute or two." if managed else "Connecting to the model.")
        self.client = self._make_client(be, s["advanced"], stop=self.stop)
        self.client_sig = self._sig(self.settings.get()["backend"])
        return self.client

    def model_label(self):
        be = self.settings.get()["backend"]
        return be.get("model_label") or be.get("model") or be.get("model_path") or ""

    # -- "Test connection"
    def test(self, backend, key=None, more=False):
        """Try a backend end to end: reach it, find out what it supports, and have it read a sample image.
        On success the backend is saved and becomes the one in use. -> a result for the settings screen."""
        s = self.settings.get()
        be = dict(s["backend"], **{k: v for k, v in (backend or {}).items() if k in s["backend"]})
        with self.busy:
            try:
                self._set("starting" if be["mode"] == "managed" else "connecting", "Testing the connection.")
                key = key or None                      # an empty field means "keep the saved key"
                c = self._make_client(be, s["advanced"], key=key)
                self._set("starting" if be["mode"] == "managed" else "connecting", "Testing the model on a few small tasks.")
                steps = modeltest.run(c, more)
                if not steps[0].get("ok"):
                    return {"ok": False, "caps": {}, "steps": steps, "message": "The server answered, but this model did not read the sample image. "
                                                                                 "Choose a model that accepts images."}
                info = {"out_tokens": steps[0].get("tokens") or 0, "total_s": steps[0].get("seconds") or 0}
            except (LLMError, RuntimeError) as e:
                return {"ok": False, "message": str(e), "caps": {}}
            except Exception as e:
                log.exception("connection test failed")
                return {"ok": False, "message": f"The test failed ({type(e).__name__}).", "caps": {}}
            finally:
                self._set("idle", "")
            if be["mode"] == "remote" and key:
                keychain.set_key(key)
            if not be.get("model_label"):
                be["model_label"] = c.model or ""
            if be["mode"] != "managed":
                be["model"] = c.model or be.get("model") or ""
            caps = dict(c.caps, mode=c.mode, mtp=self.managed.mtp if be["mode"] == "managed" else None,
                        sample_tokens=info["out_tokens"], sample_seconds=round(info["total_s"], 2))
            caps.pop("models", None)
            self.settings.update({"backend": be, "caps": caps})
            self.client, self.client_sig = c, self._sig(be)
            self.wake.set()
            weak = [x["label"].lower() for x in steps[1:] if x.get("grade") == "poor"]
            self._grade_tasks(be, steps)
            caps["tests"] = {x["key"]: bool(x.get("ok")) for x in steps}
            self.settings.update({"caps": caps})
            return {"ok": True, "caps": caps, "steps": steps,
                    "message": "Connected. The model read the sample line" + (f", but did poorly at: {', '.join(weak)}. "
                                                                              "Those are turned off for this model; you can turn them on." if weak else
                                                                              " and did well enough at every task tried.")}

    # -- what this model is trusted with
    @staticmethod
    def model_key(be):
        if (be or {}).get("mode") == "managed":
            return "file:" + os.path.basename(be.get("model_path") or "")
        return "server:" + (be.get("url") or "") + "|" + (be.get("model") or "")

    def _grade_tasks(self, be, steps):
        """After a test: each task graded poor is turned off for this model, others on; a choice the person made
        for this model stands."""
        key = self.model_key(be)
        rec = (self.settings.get().get("model_tasks") or {}).get(key) or {}
        rec = {"grade": dict(rec.get("grade") or {}), "on": dict(rec.get("on") or {}), "by": dict(rec.get("by") or {})}
        for st in steps:
            if st["key"] in modeltest.TASKS:
                rec["grade"][st["key"]] = st["grade"]
                if rec["by"].get(st["key"]) != "you":
                    rec["on"][st["key"]], rec["by"][st["key"]] = st["grade"] != "poor", "test"
        self.settings.update({"model_tasks": {key: rec}})

    def tasks(self):
        """-> {task: {"on", "grade", "by", "label"}} for the model in use."""
        s = self.settings.get()
        rec = (s.get("model_tasks") or {}).get(self.model_key(s["backend"])) or {}
        return {k: {"on": (rec.get("on") or {}).get(k, True), "grade": (rec.get("grade") or {}).get(k),
                    "by": (rec.get("by") or {}).get(k), "label": label} for k, label in modeltest.TASKS.items()}

    def task_on(self, task):
        return self.tasks()[task]["on"]

    def set_task(self, task, on):
        """The person's choice for the model in use: kept, also across later tests of the same model."""
        s = self.settings.get()
        key = self.model_key(s["backend"])
        rec = (s.get("model_tasks") or {}).get(key) or {}
        rec = {"grade": dict(rec.get("grade") or {}), "on": dict(rec.get("on") or {}), "by": dict(rec.get("by") or {})}
        rec["on"][task], rec["by"][task] = bool(on), "you"
        self.settings.update({"model_tasks": {key: rec}})
        return self.tasks()

    # -- lifecycle
    def start(self):
        self.thread = threading.Thread(target=self._run, name="traslado-pipeline", daemon=True)
        self.thread.start()
        self.watcher = threading.Thread(target=self._watch_heat, name="traslado-thermal", daemon=True)
        self.watcher.start()

    def shutdown(self):
        self.stop.set()
        self.wake.set()
        self.managed.stop(final=True)
        if self.thread is not None:
            self.thread.join(5)

    def poke(self):
        self.wake.set()

    def stop_job(self, doc_id):
        """A job on this document was called off: give up its call if one is running."""
        st = self.status
        if st.get("state") == "working" and st.get("step") == "job" and st.get("doc") == doc_id:
            self.cancel.set()
        self.wake.set()

    def drop(self, doc_id, pages):
        """Work on these pages of this document was called off (0: its structure pass): if the model is on one of
        them now, give that call up."""
        st = self.status
        if st.get("state") == "working" and st.get("doc") == doc_id and ((st.get("page") or 0) in pages):
            self.cancel.set()
        self.wake.set()

    def restart(self, doc_id, n):
        """Someone asked for this page to be read again, now. Whatever page the model is on is given up at once:
        if it is this page, its answer is no longer wanted; if it is another, that page goes back in line
        behind this one (it loses the part of a call it had done, and the person waiting does not wait)."""
        st = self.status
        if st.get("state") == "working" and st.get("step") in ("read", "check"):
            self.cancel.set()
        self.wake.set()

    def _set(self, state, message="", doc=None, page=None, step=None):
        self.status.update(state=state, message=message, doc=doc, page=page, step=step)

    def _live(self, doc_id, n, partial, before=None):
        self.live = {"doc": doc_id, "page": n, "lines": (before or []) + schemas.lines_so_far(partial)}

    def snapshot(self):
        out = dict(self.status)
        if out.get("state") in ("working", "cooling") and out.get("page") and self.clock["key"] == (out.get("doc"), out.get("page")):
            out["page_elapsed"] = round(time.time() - self.clock["t0"], 2) if out["state"] == "working" else None
        if self.live["doc"] and self.live["doc"] == out.get("doc"):
            out["live"] = {"page": self.live["page"], "lines": self.live["lines"]}
        out["managed"] = self.managed.status()
        out["held"] = bool(self.held)
        out["speed"] = self.speed()
        adv = self.settings.get()["advanced"]
        if adv.get("temp_limit_gpu") or adv.get("temp_limit_cpu"):
            out["thermal"] = dict(thermal.latest(), note=self.thermal_note, paused=bool(self.managed.suspended))
        return out

    # -- temperature limit
    def _limits(self):
        adv = self.settings.get()["advanced"]
        return float(adv.get("temp_limit_gpu") or 0), float(adv.get("temp_limit_cpu") or 0)

    def _cool(self, doc=None, page=None, step=None):
        """Before a call: if this computer is at a limit, wait until it is COOL_MARGIN below it."""
        lg, lc = self._limits()
        if not (lg or lc):
            self.thermal_note = ""
            return
        r = thermal.read(0)
        if r["gpu"] is None and r["cpu"] is None and r["pressure"] is None:
            self.thermal_note = "No temperature can be read on this computer, so the limit has no effect here."
            return
        self.thermal_note = ""
        hot = thermal.over(r, lg, lc)
        while hot and not self.stop.is_set():
            self._set("cooling", f"Paused to cool: {hot}. Transcription continues {COOL_MARGIN:.0f}°C below the limit.", doc, page, step)
            self.stop.wait(3)
            lg, lc = self._limits()
            hot = thermal.over(thermal.read(0), lg, lc, COOL_MARGIN)

    def _watch_heat(self):
        """During a call: a model the app runs itself is paused in place when a limit is reached and continued
        when it has cooled, so one long page cannot overheat the machine. (A model on a server the app did not
        start cannot be paused mid-page; the wait between pages still applies to it.)"""
        while not self.stop.is_set():
            self.stop.wait(2)
            try:
                lg, lc = self._limits()
                if lg or lc:
                    thermal.read(1.5)                  # keeps the reading the interface shows fresh
                if self.managed.suspended:
                    self.paused_s += 2
                    if not self.in_call or not (lg or lc) or not thermal.over(thermal.read(0), lg, lc, COOL_MARGIN):
                        self.managed.suspend(False)
                        if self.status["state"] == "cooling":
                            self._set("working", "", self.status["doc"], self.status["page"], self.status["step"])
                elif self.in_call and (lg or lc):
                    hot = thermal.over(thermal.read(0), lg, lc)
                    if hot and self.managed.suspend(True):
                        self._set("cooling", f"Paused to cool: {hot}. Transcription continues {COOL_MARGIN:.0f}°C below the limit.",
                                  self.status["doc"], self.status["page"], self.status["step"])
            except Exception:
                log.exception("temperature watch")
        self.managed.suspend(False)

    def _call(self, fn):
        """One model call, with the pause time for heat taken out of its measured duration."""
        before = self.paused_s
        self.in_call = True
        try:
            data, info = fn()
        finally:
            self.in_call = False
        waited = self.paused_s - before
        if waited:
            info["total_s"] = max(0.0, info["total_s"] - waited)
            info["write_s"] = max(0.0, info["write_s"] - waited)
        return data, info

    # -- speed
    def _measure_text(self, chars, seconds):
        """Keep a running figure of the seconds this model takes to read a thousand characters of transcription."""
        if chars < 200 or seconds <= 0:
            return
        sp, label, rate = self.settings.get().get("text_speed") or {}, self.model_label(), seconds / (chars / 1000.0)
        if sp.get("model") != label or not sp.get("n"):
            sp = {"model": label, "sec_per_kchar": rate, "n": 1}
        else:
            sp = {"model": label, "sec_per_kchar": 0.7 * sp["sec_per_kchar"] + 0.3 * rate, "n": sp["n"] + 1}
        self.settings.update({"text_speed": sp})

    def text_speed(self):
        sp = self.settings.get().get("text_speed") or {}
        return sp["sec_per_kchar"] if sp.get("n") and sp.get("model") == self.model_label() else None

    def speed(self):
        sp = self.settings.get().get("speed") or {}
        if sp.get("n") and sp.get("model") == self.model_label():
            return {"sec_per_page": round(sp["sec_per_page"], 1), "pages": sp["n"], "model": sp["model"]}
        return None

    def _measure(self, seconds):
        """A page is finished: fold its time into the estimate for this model (recent pages count more)."""
        if seconds <= 0:
            return
        sp, label = self.settings.get().get("speed") or {}, self.model_label()
        if sp.get("model") != label or not sp.get("n"):
            sp = {"model": label, "sec_per_page": float(seconds), "n": 1}
        else:
            sp = {"model": label, "sec_per_page": 0.7 * sp["sec_per_page"] + 0.3 * float(seconds), "n": sp["n"] + 1}
        self.settings.update({"speed": sp})

    # -- the worker
    def _run(self):
        backoff = 3
        self._rebox_old_pages()
        while not self.stop.is_set():
            self.wake.clear()
            if self.held:                                  # paused by the user: the model stays loaded, nothing is started
                if self.status["state"] not in ("waiting", "nomodel"):
                    self._set("idle", "")
                self.wake.wait(2)
                continue
            adv = self.settings.get()["advanced"]
            work = self.store.next_work(bool(adv.get("auto_outline", True)))
            if not work:
                if self.status["state"] not in ("waiting", "nomodel"):
                    self._set("idle", "")
                self.wake.wait(2)
                continue
            doc_id, n, state = work
            with self.busy:
                self.cancel.clear()
                try:
                    client = self.get_client()
                    backoff = 3
                    self._cool(doc_id, n or None, state)
                    if self.stop.is_set():
                        break
                    if self.foreign and not (state == "job" and self._comparing(doc_id)):
                        # a comparison left another model loaded: the chosen one comes back before anything else is done
                        self.foreign, self.client = False, None
                        client = self.get_client()
                    if state == "job":
                        self._job(client, doc_id)
                    elif state == "outline":
                        self._outline(client, doc_id)
                    elif state == "waiting":
                        self._read(client, doc_id, n)
                    else:
                        self._check(client, doc_id, n)
                    rest = float(adv.get("rest_seconds") or 0)
                    if rest > 0 and state not in ("outline", "job"):
                        self._set("cooling", f"Resting {rest:.0f} s between pages.", doc_id, n, None)
                        self.stop.wait(min(rest, 600))
                except NoModel as e:
                    self.client = None
                    self._reset(doc_id, n, state)
                    self._set("nomodel", str(e))
                    self.wake.wait(20)                 # looking for model files is not free: do not do it in a tight loop
                except (LLMError, RuntimeError) as e:
                    msg = str(e)
                    if msg == "stopped" and self.cancel.is_set() and not self.stop.is_set():
                        self.cancel.clear()            # given up on purpose: the page is already queued again
                        log.info("page %s: call given up, the page is being read again", n)
                        d = self.store.get(doc_id)
                        if d and n and d["pages"][n - 1].get("state") in ("reading", "checking"):
                            self._reset(doc_id, n, state)   # the request was for another page: this one goes back in line
                        continue
                    if msg == "stopped" or self.stop.is_set():
                        self._reset(doc_id, n, state)
                        break
                    managed = self.settings.get()["backend"].get("mode") == "managed"
                    if managed and self.managed.mtp and ("HTTP 5" in msg or self.managed.status()["state"] != "running"):
                        log.warning("a call failed with MTP drafts on; restarting the model without them")
                        self.managed.forget_mtp()
                        self.managed.stop()
                        self.client = None
                        self._reset(doc_id, n, state)
                        continue
                    if getattr(e, "retryable", False) or isinstance(e, RuntimeError):
                        self.client = None
                        self._reset(doc_id, n, state)
                        self._set("waiting", msg)
                        log.warning("model not reachable: %s", msg)
                        self.wake.wait(backoff)
                        backoff = min(30, backoff * 2)
                        continue
                    self._fail(doc_id, n, msg)
                except KeyError:
                    pass                               # the document was deleted while it was being worked on
                except Exception as e:
                    log.exception("step failed")
                    self._fail(doc_id, n, f"Something went wrong here ({type(e).__name__}).")
        self._set("idle", "")

    def _reset(self, doc_id, n, state):
        try:
            if state == "job":
                pass                                   # a job keeps its own place: the unfinished step is simply done again
            elif state == "outline":
                self.store.mutate(doc_id, lambda d: d["outline"].update(state="queued") if d["outline"]["state"] == "working" else None)
            else:
                self.store.mutate(doc_id, lambda d: d["pages"][n - 1].update(state=state))
        except (KeyError, IndexError):
            pass

    def _fail(self, doc_id, n, message):
        try:
            if not n:
                self.store.mutate(doc_id, lambda d: d["outline"].update(state="error", error=message))
            else:
                self.store.mutate(doc_id, lambda d: d["pages"][n - 1].update(state="error", error=message))
        except (KeyError, IndexError):
            pass

    def _inputs(self, doc_id, n):
        doc = self.store.get(doc_id)
        if doc is None:
            raise KeyError(doc_id)
        adv = self.settings.get()["advanced"]
        jpeg = ingest.jpeg_for_model(self.store.page_path(doc_id, n), adv.get("image_side") or 1600, doc["pages"][n - 1].get("masks"))
        return doc, adv, jpeg

    def _note(self, info, step):
        managed = self.settings.get()["backend"].get("mode") == "managed"
        self.status["last"] = {"step": step, "tokens": int(info["out_tokens"]), "seconds": round(info["total_s"], 1),
                               "write_seconds": round(info["write_s"], 1), "mode": info["mode"],
                               "mtp": bool(self.managed.mtp) if managed else None}
        return {"tokens": int(info["out_tokens"]), "seconds": round(info["total_s"], 3), "mode": info["mode"]}

    def _auto_mask(self, doc_id, n, sure=False):
        """Look for the fold of a book on this page and mask the facing page. -> was a mask added?
        Every transcription of a page with no mask looks again, unless the person took a mask off by hand
        (mask_keep). With sure, only a fold seen in nearly every strip of the picture counts."""
        path = self.store.page_path(doc_id, n)
        key = ("fold", doc_id, n, self._picture_sig(path), sure)
        if key in self._seen:
            found = self._seen[key]
        else:
            found = self._fold_found(path, sure)
            self._remember(key, found)
        added = {"yes": False}
        return self._save_fold(doc_id, n, found, added)

    # Layout found on a page's picture is kept for as long as the picture is the same, so a page asked for again
    # (its note changed, or read again) goes back to the model at once instead of being looked over again.
    def _picture_sig(self, path):
        try:
            st = os.stat(path)
            return (st.st_mtime_ns, st.st_size)
        except OSError:
            return None

    def _remember(self, key, value):
        if len(self._seen) > 256:
            self._seen.clear()
        self._seen[key] = value

    def _fold_found(self, path, sure):
        fold = layout.find_fold(path)
        found = layout.fold_mask(path) if fold and (not sure or fold["strips"] >= 8) else []
        if found:
            # Two pages photographed together are both wanted: each is transcribed as a column, and a "facing page"
            # masked there would hide one of them. And a picture is never masked as a facing page: on a title spread
            # the mask lay over the illustration.
            try:
                from PIL import Image
                with Image.open(path) as im:
                    im = im.convert("RGB")
                    if len(detect.columns(im)) >= 2:
                        return []
                    m = found[0]
                    if any(figures.overlap(f, m) > 0.5 and not f.get("whole") for f in figures.find(im)):
                        return []
            except Exception:
                log.exception("fold: the page could not be looked over")
        if found:
            # A ruled frame or the edge of the leaves can look like a fold. If nothing is written beyond the line there
            # is nothing to keep out, and no mask is made.
            try:
                from PIL import Image
                got = detect.fragments(Image.open(path))
            except Exception:
                got = None
            if got is not None:
                frags, w, h = got
                if not any(found[0]["x0"] <= 1000.0 * (f["x0"] + f["x1"]) / (2.0 * w) <= found[0]["x1"] for f in frags):
                    found = []
                elif layout.text_crosses(fold, frags, w, h):
                    # Lines of writing run across the line: it is the edge of a block of text (or a ruled line), not
                    # a fold, and a mask there would cut the starts of real lines. Seen on a book photographed open
                    # at both pages, whose left text edge was taken for the fold.
                    found = []
        return found

    def _save_fold(self, doc_id, n, found, added):

        def save(d):
            p = d["pages"][n - 1]
            if p.get("masks") or p.get("mask_keep"):
                return
            p.setdefault("masks", [])
            if found:
                p["masks"] = [dict(m, img=int(p.get("img") or 0)) for m in copy.deepcopy(found)]
                added["yes"] = True
                d["history"].append(new_event("", "masks", page=n, rev=p.get("rev"), data={"count": len(found), "auto": True}))
        self.store.mutate(doc_id, save)
        if added["yes"]:
            log.info("page %s: the facing page beyond the fold is masked", n)
        return added["yes"]

    def _regularise(self, doc_id, n):
        """Once per page, before it is first transcribed: turn it the right way up, and note whether it is a
        picture rather than a page of writing (app/regularise.py). -> the page's "reg" record."""
        doc = self.store.get(doc_id) or {"pages": []}
        p = doc["pages"][n - 1]
        if p.get("reg") is not None:
            return p["reg"]
        try:
            r = regularise.look(self.store.page_path(doc_id, n))
        except Exception:
            log.exception("page %s: could not be looked over", n)
            r = {"turn": 0, "vote": 0.0, "agree": 0.0, "sure": False, "doubt": True, "lines": 0, "across": True, "picture": False, "paper": 1.0}
        turn, how = r["turn"], "detector"
        if not r["sure"]:
            # a weak vote: the model's look over the document, when it saw this page, and else the pages around it
            seen = ((doc.get("survey") or {}).get("pages") or {}).get(str(n)) or {}
            said = {"upright": 0, "upside_down": 180, "turned_left": 270, "turned_right": 90}.get(seen.get("way"))
            if said is not None and said % 180 == r["turn"] % 180 and r.get("doubt", True):
                turn, how = said, "model"
            else:
                near = [(q["reg"]["turn"], q["reg"].get("sure")) for q in doc["pages"] if q.get("reg") and q["n"] != n and abs(q["n"] - n) <= 4]
                turn = regularise.settle(r["turn"], r["vote"], near, r.get("doubt", True))
                how = "pages around" if turn != r["turn"] else "detector"
        reg = dict(r, turn=turn, how=how, by="auto")
        if turn:
            size = self.store.turn_page(doc_id, n, turn)
            log.info("page %s: turned %d degrees anticlockwise to be upright (%s, vote %.2f)", n, turn, how, r["vote"])
        else:
            size = None

        def save(d):
            q = d["pages"][n - 1]
            q["reg"] = reg
            if size:
                turned(q, turn, size)
                d["history"].append(new_event("", "turned", page=n, rev=q.get("rev"), data={"deg": turn, "auto": True}))
        self.store.mutate(doc_id, save)
        return reg

    def _read(self, client, doc_id, n):
        reg = self._regularise(doc_id, n)
        picture = bool(reg.get("picture"))
        fold = ((self.store.get(doc_id) or {}).get("options") or {}).get("fold") or "auto"
        self.store.mutate(doc_id, lambda d: stale_masks(d["pages"][n - 1]))
        first = (self.store.get(doc_id) or {"pages": []})["pages"][n - 1]
        if fold in ("on", "auto") and not picture and not first.get("masks") and not first.get("mask_keep"):
            # before the page is transcribed: always when the document is set to look, and otherwise when the fold
            # is plain to see; a fainter one is left for the model to say whether this is a book
            self._auto_mask(doc_id, n, sure=fold == "auto")
        doc, adv, jpeg = self._inputs(doc_id, n)
        # The page's layout is found before the page is marked as with the model ("reading" means the model has
        # it). The engine already says it is on this page, so asking for it again, or for another page, can stop it
        # here: that is checked before the model is called.
        self._set("working", "", doc_id, n, "read")
        opts = doc.get("options") or {}
        cols = []
        if (opts.get("columns") or "auto") == "auto" and not picture:     # a cover or a map is not cut into columns
            # Two pages photographed together, or a page set in columns: each column is cut out and transcribed on
            # its own, left to right, so lines are never read across the gap between them.
            path, masks = self.store.page_path(doc_id, n), doc["pages"][n - 1].get("masks")
            key = ("cols", doc_id, n, self._picture_sig(path), json.dumps(masks or [], sort_keys=True))
            if key not in self._seen:
                with ingest.masked(path, masks) as im:
                    self._remember(key, detect.columns(im))
            cols = self._seen[key]
        if self.cancel.is_set() or self.stop.is_set():
            raise LLMError("stopped")
        self.clock = {"key": (doc_id, n), "t0": time.time()}
        self.live = {"doc": doc_id, "page": n, "lines": []}
        self.store.mutate(doc_id, lambda d: d["pages"][n - 1].update(state="reading", error=""))
        if len(cols) >= 2:
            lines, info = [], None
            for k, (x0, x1) in enumerate(cols):
                before = [ln["text"] for ln in lines]
                part, inf = self._read_cut(client, doc, doc_id, n, {"x0": x0, "y0": 0, "x1": x1, "y1": 1000}, adv,
                                           f"\nThe image is column {k + 1} of {len(cols)} of the picture (one page of several photographed together, or one "
                                           "column of a page), cut out. Transcribe this column only, from its top to its bottom."
                                           + schemas.page_note(doc["pages"][n - 1].get("note"), doc["pages"][n - 1].get("parts")), 4096,
                                           on_text=lambda t, before=before: self._live(doc_id, n, t, before))
                part = table_rows(part)
                figure_text(part, self._found_figs(doc_id, n, doc["pages"][n - 1].get("masks"), cols))
                margin_from_boxes(part)                # the margins and indentations of each column are its own
                indent_from_boxes(part)
                lines += part
                info = inf if info is None else dict(inf, **{key: info[key] + inf[key] for key in ("out_tokens", "total_s", "write_s") if key in info and key in inf})
            for i, ln in enumerate(lines):
                ln["id"] = i + 1
            if lines and all_unclear(lines):
                lines = []
            self.live = {"doc": doc_id, "page": n, "lines": [ln["text"] for ln in lines]}
            boxes = "image" if any(ln.get("top") is not None for ln in lines) else None
            self._save_read(doc_id, n, lines, boxes, info, cols)
            self._figures(client, doc_id, n, cols)
            return
        instruction = (schemas.READ_INSTRUCTION.format(guess=schemas.guess_line(opts)) + "\n\n" + schemas.doc_context(opts)
                       + schemas.page_note(doc["pages"][n - 1].get("note"), doc["pages"][n - 1].get("parts")))
        data, info = self._call(lambda: client.structured("read", schemas.READ_SCHEMA, instruction, jpeg, None, schemas.SYSTEM,
                                                          bool(adv.get("short_keys")), 4096, self.halt,
                                                          on_text=lambda t: self._live(doc_id, n, t)))
        page_now = doc["pages"][n - 1]
        if fold == "auto" and not picture and data.get("book") is True and not page_now.get("masks") and not page_now.get("mask_keep"):
            # The model says this is an open book. If the fold is found, the facing page is masked and the page is
            # read once more without it; this first reading is not kept.
            if self._auto_mask(doc_id, n):
                self.store.mutate(doc_id, lambda d: d["pages"][n - 1].update(state="waiting") if d["pages"][n - 1].get("state") == "reading" else None)
                return
        lines, hints = normalize_lines(data.get("lines"))
        joined = table_rows([dict(ln, _h=h) for ln, h in zip(lines, hints)])
        lines, hints = [{k: v for k, v in ln.items() if k != "_h"} for ln in joined], [ln["_h"] for ln in joined]
        if lines and all_unclear(lines):
            # nothing on the page could be made out at all: a blank leaf, a cover, a photograph of something else.
            # It is taken as a page with no writing, not as lines to review one by one.
            lines, hints = [], []
        self.live = {"doc": doc_id, "page": n, "lines": [ln["text"] for ln in lines]}
        masks = (self.store.get(doc_id) or doc)["pages"][n - 1].get("masks")
        # Pictures first: the words inside one are not placed as lines (see figure_text), and the line finder is not shown
        # the pictures, whose hatching and labels it took for lines of writing.
        figs = self._found_figs(doc_id, n, masks, [])
        hide = (masks or []) + [{k: f[k] for k in ("x0", "y0", "x1", "y1")} for f in figs if not f.get("whole")]
        if any(f.get("whole") for f in figs):
            boxes, doubt, located = None, False, []          # the page is a picture: nothing on it is a line to place
            figure_text(lines, figs)
        else:
            boxes, doubt, located = place_lines(lines, hints, ingest.masked(self.store.page_path(doc_id, n), hide) if hide else self.store.page_path(doc_id, n))
            # a line that found no box of its own and stands at the height of a picture, or whose box lies in one
            taken = figure_text(lines, figs)
            if taken and not any(ln.get("box_ok") is False and not ln.get("fig") for ln in lines):
                doubt = False                                # the only lines in doubt were the picture's words
        if doubt and located and lines and adv.get("confirm_boxes", True):
            info = self._confirm_boxes(client, doc_id, n, lines, located, adv, info)
        lines = table_rows(lines)                      # again with the measured places: notes that are really a column
        margin_from_boxes(lines)
        indent_from_boxes(lines)
        self._save_read(doc_id, n, lines, boxes, info, [])
        self._figures(client, doc_id, n, [])

    def _found_figs(self, doc_id, n, masks, cols):
        """The pictures on a page's picture (app/figures.py), found once for each picture of the page."""
        path = self.store.page_path(doc_id, n)
        key = ("figs", doc_id, n, self._picture_sig(path), json.dumps(masks or [], sort_keys=True), json.dumps([list(c) for c in cols or []]))
        if key not in self._seen:
            try:
                from PIL import Image
                with Image.open(path) as im:
                    found = figures.find(im, masks=masks, cols=cols if len(cols or []) >= 2 else None)
            except Exception:
                log.exception("page %s: pictures could not be looked for", n)
                found = []
            self._remember(key, found)
        return [dict(f) for f in self._seen[key]]

    def _figures(self, client, doc_id, n, cols):
        """After a page is transcribed: the pictures on it (app/figures.py), each with its caption: the one printed
        with it, else one the model writes from the picture and the text around it. Pictures the person removed
        stay removed; ones they marked, and captions they or the model wrote, are kept."""
        doc = self.store.get(doc_id)
        if not doc:
            return
        p = doc["pages"][n - 1]
        if p.get("state") not in ("checking", "ready") or (doc.get("options") or {}).get("figures", "on") == "off":
            return
        path, masks = self.store.page_path(doc_id, n), p.get("masks")
        found = self._found_figs(doc_id, n, masks, cols)
        made = {}

        def place(d):
            q = d["pages"][n - 1]
            old = q.get("figures") or []
            dropped = q.get("fig_drop") or []
            keep = [f for f in old if f.get("by") == "you"]          # marked by the person
            for f in found:
                if any(figures.overlap(f, x) > 0.5 for x in dropped + keep):
                    continue
                was = next((x for x in old if x.get("by") != "you" and figures.overlap(f, x) > 0.6), None)
                g = {"id": was["id"] if was else "f" + uuid.uuid4().hex[:6], "x0": f["x0"], "y0": f["y0"], "x1": f["x1"], "y1": f["y1"],
                     "whole": bool(f.get("whole")), "by": "auto"}
                if was and was.get("caption_from") in ("model", "you"):
                    g.update(caption=was.get("caption", ""), caption_from=was["caption_from"])
                keep.append(g)
            keep.sort(key=lambda f: (f["y0"], f["x0"]))
            lines = q.get("lines") or []
            for ln in lines:
                ln.pop("cap", None)
            figure_text(lines, keep)                       # words inside a picture are its own, not lines of the page
            for f in keep:
                if f.get("caption_from") not in ("model", "you"):
                    text, ids = figures.match_caption(f, lines, len(keep))
                    f.update(caption=text, caption_from="page" if text else "", cap_lines=ids)
                    for ln in lines:
                        if ln["id"] in ids:
                            ln["cap"] = f["id"]
                f["after"] = figures.after_line(f, lines)
            q["figures"] = keep
            made["todo"] = [f["id"] for f in keep if not f.get("caption")]
        self.store.mutate(doc_id, place)
        for fid in made.get("todo") or []:
            self._caption(client, doc_id, n, fid)

    def _caption(self, client, doc_id, n, fid):
        """The model writes a caption for one picture, from the picture and the text of this page and the pages before
        it, as much of it as fits."""
        doc = self.store.get(doc_id)
        fig = next((f for f in (doc or {"pages": []})["pages"][n - 1].get("figures") or [] if f["id"] == fid), None)
        if not fig:
            return
        from PIL import Image
        import io as _io
        with Image.open(self.store.page_path(doc_id, n)) as im:
            cut = figures.crop(im, fig)
        cut.thumbnail((1024, 1024))
        buf = _io.BytesIO()
        cut.save(buf, "JPEG", quality=88)
        adv = self.settings.get()["advanced"]
        room = max(2000, int(adv.get("ctx") or 16384) - 3500) * 3            # characters of text that fit beside the image
        parts = []
        for q in reversed(doc["pages"][:n]):
            text = " ".join(ln["text"] for ln in q.get("lines") or [] if ln.get("role") != "margin" and (ln.get("text") or "").strip())
            if not text:
                continue
            piece = f"=== PAGE {q['n']}{' (the page the picture is on)' if q['n'] == n else ''} ===\n{text}"
            if sum(len(x) for x in parts) + len(piece) > room:
                if not parts:
                    parts.append(piece[:room])
                break
            parts.append(piece)
        tail = "THE TEXT AROUND THE PICTURE:\n" + "\n\n".join(reversed(parts)) if parts else "There is no text on this page or the pages before it."
        self._set("working", "Writing a caption for a picture", doc_id, n, "caption")
        try:
            data, info = self._call(lambda: client.structured("caption", schemas.CAPTION_SCHEMA, schemas.CAPTION_INSTRUCTION, buf.getvalue(), tail,
                                                              schemas.SYSTEM, bool(adv.get("short_keys")), 300, self.halt))
        except LLMError as e:
            if str(e) == "stopped":
                raise
            log.warning("page %s: no caption for a picture (%s)", n, e)
            return
        finally:
            self._set("idle", "")
        text = " ".join(str(data.get("caption") or "").split())[:300]
        if not text:
            return

        def save(d):
            for f in d["pages"][n - 1].get("figures") or []:
                if f["id"] == fid and f.get("caption_from") != "you":
                    f.update(caption=text, caption_from="model")
        self.store.mutate(doc_id, save)

    def _save_read(self, doc_id, n, lines, boxes, info, cols):
        """Put a page's new transcription in place and pass it on to the check."""
        stat = self._note(info, "read")
        rid, label = uuid.uuid4().hex[:12], self.model_label()
        done = {"empty": False}

        def save(d):
            p = d["pages"][n - 1]
            if p.get("state") != "reading":
                return                                 # paused, re-queued or changed meanwhile
            p.pop("urgent", None)
            # marginal notes transcribed from a marked area are kept across a new transcription (their area is masked)
            for k, pin in enumerate(ln for ln in p.get("lines") or [] if ln.get("pin")):
                lines.append(dict(pin, id=len(lines) + 1))
            # with the document's checking pass turned off, the page is done as it was transcribed
            check = (d.get("options") or {}).get("check", "on") != "off" and self.task_on("revise")
            p.update(lines=lines, boxes=boxes, boxv=BOX_VERSION, columns=[list(c) for c in cols], state="checking" if lines and check else "ready", checked=False,
                     rev=int(p.get("rev") or 0) + 1, rid=rid)
            p.setdefault("stats", {})["read"] = stat
            d["history"].append(new_event("", "read", page=n, rev=p["rev"], data={"rid": rid, "lines": len(lines), "model": label[:80]}))
            done["empty"] = not lines
        self.store.mutate(doc_id, save)
        if done["empty"]:
            self._measure(stat["seconds"])

    def _check(self, client, doc_id, n):
        doc, adv, jpeg = self._inputs(doc_id, n)
        if self.clock["key"] != (doc_id, n):               # the read was in an earlier session: count its time too
            spent = float(((doc["pages"][n - 1].get("stats") or {}).get("read") or {}).get("seconds") or 0)
            self.clock = {"key": (doc_id, n), "t0": time.time() - spent}
        self._set("working", "", doc_id, n, "check")
        opts = doc.get("options") or {}
        lines = doc["pages"][n - 1]["lines"]
        instruction = (schemas.CHECK_INSTRUCTION.format(guess=schemas.guess_line(opts)) + "\n\n" + schemas.doc_context(opts)
                       + schemas.page_note(doc["pages"][n - 1].get("note"), doc["pages"][n - 1].get("parts")))
        # the text as it stands: the first transcription, or what the person has since made of a line
        tail = "DRAFT:\n" + schemas.draft_listing([ln.get("text") or ln["draft"] for ln in lines])
        data, info = self._call(lambda: client.structured("check", schemas.CHECK_SCHEMA, instruction, jpeg, tail, schemas.SYSTEM,
                                                          bool(adv.get("short_keys")), 2048, self.halt))
        stat = self._note(info, "check")
        took = {"s": 0.0}

        def save(d):
            p = d["pages"][n - 1]
            if p.get("state") != "checking":
                return                                 # re-read or changed meanwhile: this answer is stale
            apply_fixes(p["lines"], data.get("fixes"))
            p["state"] = "ready"
            p.setdefault("stats", {})["check"] = stat
            took["s"] = stat["seconds"] + float((p["stats"].get("read") or {}).get("seconds") or 0)
        self.store.mutate(doc_id, save)
        self._measure(took["s"])

    def _outline(self, client, doc_id):
        doc = self.store.get(doc_id)
        if doc is None:
            raise KeyError(doc_id)
        if not any(p.get("lines") for p in doc["pages"]):
            self.store.mutate(doc_id, lambda d: d["outline"].update(state="error", error="No page has been transcribed yet."))
            return
        s = self.settings.get()
        self.store.mutate(doc_id, lambda d: d["outline"].update(state="working", error=""))
        n_ctx = client.caps.get("n_ctx") or (s["advanced"].get("ctx") if s["backend"].get("mode") == "managed" else None) or 8192

        def progress(k, total, sub=0, subs=0):
            if k > 1:                                  # a long text is several calls: cool down and rest between them too
                self.in_call = False
                self._cool(doc_id, None, "outline")
                rest = float(s["advanced"].get("rest_seconds") or 0)
                if rest > 0:
                    self._set("cooling", f"Resting {rest:.0f} s between parts.", doc_id, None, "outline")
                    self.stop.wait(min(rest, 600))
                self.in_call = True
            self._set("working", (f"Checking title {sub} of {subs} on its page" if subs else f"Part {k} of {total}") if total > 1 else "", doc_id, None, "outline")
            # where it stands is kept with the document, so the interface can show it steadily (the engine's own
            # message changes with every pause to cool) and work out the time left from the parts done
            self.store.mutate(doc_id, lambda d: d["outline"].update(part=int(k), parts=int(total), sub=int(sub), subs=int(subs)) if d["outline"].get("state") == "working" else None)
        resume = doc["outline"].get("resume")          # put down earlier for newer work: taken up where it stopped
        if not resume:
            # (a list emptied for a rewrite, when it was asked for, stays empty until the first sections come)
            self.store.mutate(doc_id, lambda d: d["outline"].update(part=0, parts=0, sub=0, subs=0, started=time.time(), live=d["outline"].get("live") if d["outline"].pop("cleared", False) else None))
        self.store.mutate(doc_id, lambda d: d["outline"].update(paused=False))
        self._set("working", "", doc_id, None, "outline")
        scenes = bool(doc["outline"].get("scenes"))       # the third step alone: summaries inside the sections there are
        keep = bool(doc["outline"].get("keep")) or scenes
        asked_at = float(doc["outline"].get("qat") or 0)

        def stays(d):                                  # the sections that are kept whatever the model finds
            out = [dict(x) for x in d["outline"].get("sections") or [] if x.get("locked") or keep]
            return [x for x in out if not (scenes and x.get("kind") == "scene" and not x.get("locked"))]

        def live(found):                               # what has been found so far, for the interface to show as it grows
            def put(d):
                if d["outline"].get("state") == "working":
                    d["outline"]["live"] = outline.tidy([dict(x) for x in found], stays(d), d, d["outline"].get("sections"))
            self.store.mutate(doc_id, put)
        def reading(lo, hi, sec):                      # the pages the call in hand reads (shown on the page list), and whose summaries
            self.store.mutate(doc_id, lambda d: d["outline"].update(reading={"from": int(lo), "to": int(hi), "id": sec}))
        hooks = {"resume": resume, "live": live, "reading": reading, "pause": lambda: self.held or self.store.newer_than(asked_at),
                 "image": lambda n: ingest.jpeg_for_model(self.store.page_path(doc_id, n), 1024, doc["pages"][n - 1].get("masks"))}
        if (doc.get("options") or {}).get("images"):   # the document's setting: each page's picture goes with its text
            hooks["pictures"] = hooks["image"]
        if keep:                                       # adding only: the model is told every section there is, is locked
            doc = dict(doc, outline=dict(doc["outline"], sections=[dict(x, locked=True) for x in doc["outline"].get("sections") or []]))
        try:
            sections, info = self._call(lambda: self._outline_call(client, doc, n_ctx, bool(s["advanced"].get("short_keys")), progress, hooks))
        except outline.Paused as e:
            # something newer is in line: this goes back in line as it stands, and is taken up again after it
            self.store.mutate(doc_id, lambda d: d["outline"].update(state="queued", resume=e.state, paused=True) if d["outline"].get("state") == "working" else None)
            return
        self.status["last"] = {"step": "outline", "tokens": int(info["tokens"]), "seconds": round(info["seconds"], 1),
                               "write_seconds": round(info["seconds"], 1), "mode": client.mode, "mtp": None}

        def save(d):
            if d["outline"].get("state") != "working":
                return
            was = {(x["page"], x["line"], x["level"]): bool(x.get("locked")) for x in d["outline"].get("sections") or []}
            now_locked = [dict(x) for x in d["outline"].get("sections") or [] if x.get("locked") or keep]   # locked while it ran
            if scenes and sections:                    # the summaries made before give way to the new ones (when there are new ones)
                now_locked = [x for x in now_locked if not (x.get("kind") == "scene" and not was.get((x["page"], x["line"], x["level"])))]
            final = outline.tidy([x for x in sections if not x.get("locked")], now_locked, d, d["outline"].get("sections"))
            if keep:                                   # what was kept only for this run goes back to how its padlock stood
                for x in final:
                    if (x["page"], x["line"], x["level"]) in was:
                        x["locked"] = was[(x["page"], x["line"], x["level"])]
            note = ""
            if scenes:                                 # what came of it is said, above all when little or nothing did
                made, bits = len(sections), []
                if not info.get("asked"):
                    bits.append("No summaries were added: " + ("every section is too short to need one." if info.get("short") else "there is no section without sections of its own to summarise."))
                else:
                    if not made:
                        bits.append("No summaries were added.")
                    if info.get("failed"):
                        bits.append(f"The model's answer could not be used for {info['failed']} of {info['asked']} sections ({info.get('why') or 'no reason given'}).")
                    if info.get("empty"):
                        bits.append(f"For {info['empty']} of {info['asked']} sections the model gave no summary, or placed it on lines outside the section.")
                note = " ".join(bits)
            d["outline"].update(state="ready", error="", note=note, at=time.time(), sections=final, keep=False, scenes=False, resume=None, live=None, paused=False)
            d["history"].append(new_event("", "outline", data={"sections": final, "source": "model"}))
        self.store.mutate(doc_id, save)

    def _outline_call(self, client, doc, n_ctx, short_keys, progress, hooks=None):
        if doc["outline"].get("scenes"):
            sections, info = outline.scenes(client, doc, n_ctx, short_keys, self.stop, progress, hooks)
        else:
            sections, info = outline.build(client, doc, n_ctx, short_keys, self.stop, progress, grouping=not doc["outline"].get("keep"), hooks=hooks)
        info.update(total_s=info["seconds"], write_s=info["seconds"])
        return sections, info

    def n_ctx(self, client=None):
        """The model's context size in tokens, as far as it is known."""
        s = self.settings.get()
        client = client or self.client
        return ((client.caps.get("n_ctx") if client is not None else None)
                or (s["advanced"].get("ctx") if s["backend"].get("mode") == "managed" else None) or 8192)

    def _comparing(self, doc_id):
        doc = self.store.get(doc_id)
        return bool(doc) and any(k == "compare" and j.get("state") in ("queued", "working") for k, j in (doc.get("jobs") or {}).items()) \
            and not any(k != "compare" and j.get("state") in ("queued", "working") for k, j in doc["jobs"].items())

    def _compare(self, doc_id, doc, job, update, adv):
        """One step of "compare models on your checked pages": one page transcribed by one of the models, from the
        scan alone (the first pass, nothing saved), and scored against the page's text as the person left it.

        The score is the character error rate: the single-character changes needed to turn the model's text into
        the checked text, per hundred characters of the checked text. Lower is better. The checked text came from
        correcting some model's transcription, so that model starts with an advantage: its mistakes that nobody
        noticed count as right."""
        if job.get("todo") is None:
            pages = [p["n"] for p in doc["pages"] if p.get("checked") and page_reference(p)]
            want = max(1, min(10, int(job.get("count") or 3)))
            if len(pages) > want:                                       # spread over the document
                pages = [pages[int(round(i * (len(pages) - 1) / (want - 1)))] for i in range(want)] if want > 1 else pages[:1]
            pages = sorted(set(pages))
            if not pages:
                raise LLMError("No page of this document is marked as checked yet. Check a few pages first: they are what the models are measured against.")
            todo = [[mi, n] for mi in range(len(job["models"])) for n in pages]
            rows = [{"label": m["label"], "pages": 0, "chars": 0, "errors": 0, "seconds": 0.0, "error": "", "how": ""} for m in job["models"]]
            update(lambda d, j: j.update(state="working", todo=todo, total=len(todo), done=0, rows=rows, pages=pages))
            return
        mi, n = job["todo"][0]
        m = job["models"][mi]
        rows = [dict(r) for r in job["rows"]]
        if not rows[mi]["error"]:
            try:
                self._set("working", f"Comparing models: {m['label']}, page {n}", doc_id, n, "job")
                url = self.managed.ensure(m["path"], m.get("mmproj") or "", max(hardware.MIN_CTX, int(adv.get("ctx") or 16384)),
                                          adv.get("mtp") or "auto", self.stop)
                self.foreign = True
                c = Client(url)
                c.probe()
                placed = self.managed.status().get("placed") or {}
                t0 = time.time()
                lines, _info = self._read_cut(c, doc, doc_id, n, {"x0": 0, "y0": 0, "x1": 1000, "y1": 1000}, adv, "", 4096)
                took = time.time() - t0
                got = " ".join(" ".join(str(ln.get("text") or "") for ln in lines).split())
                ref = page_reference(doc["pages"][n - 1])
                rows[mi].update(pages=rows[mi]["pages"] + 1, chars=rows[mi]["chars"] + len(ref), errors=rows[mi]["errors"] + edit_distance(got, ref),
                                seconds=round(rows[mi]["seconds"] + took, 2),
                                how={"gpu": "on the graphics card", "shared": "shared with memory", "cpu": "processor only"}.get(placed.get("mode"), ""))
            except LLMError as e:
                if str(e) == "stopped" or getattr(e, "retryable", False):
                    raise
                rows[mi]["error"] = str(e)[:300]
            except RuntimeError as e:                                   # the model did not start
                if str(e) == "stopped":
                    raise
                rows[mi]["error"] = str(e)[:300]
        last = len(job["todo"]) == 1

        def step(d, j):
            j.update(todo=j["todo"][1:], done=j["done"] + 1, rows=rows)
            if last:
                out = []
                for r in rows:
                    cer = round(100.0 * r["errors"] / r["chars"], 2) if r["chars"] else None
                    out.append({"label": r["label"], "pages": r["pages"], "cer": cer, "accuracy": None if cer is None else round(max(0.0, 100.0 - cer), 1),
                                "seconds": round(r["seconds"] / r["pages"], 1) if r["pages"] else None, "error": r["error"], "how": r["how"]})
                d["compare"] = {"at": time.time(), "pages": j.get("pages") or [], "rows": out}
                j.update(state="done", todo=[])
        update(step)

    def _survey(self, client, doc_id, doc, job, update, adv):
        """One step of "look over the document": the model describes one sample page, from a small picture (one
        picture a call works with any vision model and any context). When all are done, what it said is used
        where the detector was unsure (app/regularise.py), and summed up for the person."""
        if job.get("todo") is None:
            ns = [p["n"] for p in doc["pages"]]
            want = max(1, min(len(ns), int(job.get("count") or 6)))
            pick = sorted(set(ns[int(round(i * (len(ns) - 1) / max(1, want - 1)))] for i in range(want))) if want > 1 else ns[:1]
            update(lambda d, j: j.update(state="working", todo=pick, total=len(pick), done=0))
            return
        n = job["todo"][0]
        self._set("working", f"Looking over the document: page {n}", doc_id, n, "job")
        jpeg = ingest.jpeg_for_model(self.store.page_path(doc_id, n), 1024)
        data, info = self._call(lambda: client.structured("survey", schemas.SURVEY_SCHEMA, schemas.SURVEY_INSTRUCTION, jpeg, None, schemas.SYSTEM,
                                                          bool(adv.get("short_keys")), 400, self.halt))
        seen = {k: data.get(k) for k in schemas.SURVEY_SCHEMA["properties"]}
        # what it says of the way round is about the picture as it is now: put it as it was when imported,
        # so it can be compared with the detector's answer for the original picture
        reg = doc["pages"][n - 1].get("reg") or {}
        if reg.get("turn") and seen.get("way") in WAYS:
            seen["way"] = WAY_NAMES[(WAYS[seen["way"]] + int(reg["turn"])) % 360]
        last = len(job["todo"]) == 1

        def step(d, j):
            sv = d.setdefault("survey", {"pages": {}})
            sv.setdefault("pages", {})[str(n)] = seen
            j.update(todo=j["todo"][1:], done=j["done"] + 1)
            if last:
                sv.update(at=time.time(), summary=survey_summary(sv["pages"]))
                j.update(state="done", todo=[])
        update(step)
        if last:
            self._apply_survey(doc_id)

    def _figures_job(self, client, doc_id, doc, job, update):
        """One step of "find the pictures": one transcribed page, its pictures found and the ones with no printed
        caption given one by the model."""
        if job.get("todo") is None:
            pick = [p["n"] for p in doc["pages"] if p.get("state") == "ready"]
            update(lambda d, j: j.update(state="working", todo=pick, total=len(pick), done=0) if pick else j.update(state="done", todo=[]))
            return
        n = job["todo"][0]
        self._set("working", f"Finding pictures: page {n}", doc_id, n, "job")
        cols = [tuple(c) for c in doc["pages"][n - 1].get("columns") or []]
        self._figures(client, doc_id, n, cols)
        update(lambda d, j: j.update(todo=j["todo"][1:], done=j["done"] + 1, **({"state": "done"} if len(j["todo"]) == 1 else {})))

    def _apply_survey(self, doc_id):
        """Pages the detector was unsure of, already turned: turned round when the model saw them the other way."""
        doc = self.store.get(doc_id) or {}
        seen = (doc.get("survey") or {}).get("pages") or {}
        for p in doc.get("pages") or []:
            reg, said = p.get("reg"), (seen.get(str(p["n"])) or {}).get("way")
            if not reg or reg.get("sure") or not reg.get("doubt", True) or reg.get("by") == "you" or said not in WAYS or p.get("state") in ("reading", "checking"):
                continue
            want = WAYS[said]
            if want % 180 == int(reg.get("turn") or 0) % 180 and want != int(reg.get("turn") or 0):
                deg = (want - int(reg["turn"])) % 360
                size = self.store.turn_page(doc_id, p["n"], deg)

                def change(d, n=p["n"], deg=deg, size=size, want=want):
                    q = d["pages"][n - 1]
                    worked = turned(q, deg, size)
                    if q.get("state") in ("ready", "error") and q.get("lines") and not worked:
                        read_again(q)                      # transcribed the wrong way up: transcribed again
                    q["reg"] = dict(q["reg"], turn=want, how="model")
                    d["history"].append(new_event("", "turned", page=n, rev=q.get("rev"), data={"deg": deg, "auto": True}))
                self.store.mutate(doc_id, change)
                log.info("page %s: turned round, as the model saw it", p["n"])

    def _job(self, client, doc_id):
        """One step of the work the user asked for on a document's keywords: one part of the text for the list
        or a search, one group of pages for tagging. The engine comes back for the next step, so pages asked
        for again, the temperature limit and quitting all get their turn in between."""
        doc = self.store.get(doc_id)
        if doc is None:
            raise KeyError(doc_id)
        kind, job = next(((k, j) for k, j in doc["jobs"].items() if j.get("state") in ("queued", "working")), (None, None))
        if job is None:
            return
        adv = self.settings.get()["advanced"]
        short = bool(adv.get("short_keys"))
        ctx = self.n_ctx(client)
        vocab = doc["vocab"]
        if not job.get("started"):                         # when its first step began: the time left is worked out from it
            self.store.mutate(doc_id, lambda d: (d["jobs"].get(kind) or {}).setdefault("started", time.time()))

        def update(fn):
            def change(d):
                j = d["jobs"].get(kind)
                if j is not None and j.get("id") == job["id"] and j.get("state") in ("queued", "working"):
                    fn(d, j)
            self.store.mutate(doc_id, change)

        def finish(info):
            self.status["last"] = {"step": "job", "tokens": int(info.get("out_tokens") or 0), "seconds": round(float(info.get("total_s") or 0), 1),
                                   "write_seconds": round(float(info.get("total_s") or 0), 1), "mode": client.mode, "mtp": None}
        try:
            if kind == "compare":
                self._compare(doc_id, doc, job, update, adv)
                return
            if kind == "survey":
                self._survey(client, doc_id, doc, job, update, adv)
                return
            if kind == "figures":
                self._figures_job(client, doc_id, doc, job, update)
                return
            turns = []
            if kind == "search" and job.get("chat"):
                # a follow-up: the turns of its conversation so far, oldest first
                turns = sorted((x for x in doc.get("searches") or [] if (x.get("chat") or x.get("id")) == job["chat"]), key=lambda x: x.get("t") or 0)
            if kind == "search" and job.get("full") is None:
                # before anything is read: does the request want a short reply, or everything of a kind, in groups?
                self._set("working", "Looking at the request", doc_id, None, "job")
                update(lambda d, j: j.update(state="working"))
                try:
                    full, info = self._call(lambda: tags.intent_step(client, job.get("query"), short, self.halt))
                except LLMError as e:
                    if str(e) == "stopped" or getattr(e, "retryable", False):
                        raise
                    full, info = False, None
                if info:
                    finish(info)
                update(lambda d, j: j.update(full=bool(full)))
                return                                 # (one call a turn of the engine: newer work can come first)
            if kind == "search" and turns and not job.get("decided"):
                if not tags.chat_fits(turns, ctx, job.get("query")):
                    raise LLMError("This conversation has grown as long as the model's context allows. Start a new conversation to go on.")
                self._set("working", "Answering a follow-up", doc_id, None, "job")
                update(lambda d, j: j.update(state="working", writing=True, src=sorted({h["page"] for h in tags.merged_hits(turns)})))      # (written from the pages of the conversation: they are marked)
                got, info = self._call(lambda: tags.follow_step(client, job.get("query"), turns, ctx, short, self.halt))
                finish(info)
                if got["action"] == "answer" and job.get("full") and got.get("hits"):
                    # everything was asked for, and the pages are already here: the full, grouped reply is written from them
                    try:
                        summ, more = self._call(lambda: tags.summary_step(client, job.get("query"), tags.merged_hits(turns), ctx, short, self.halt, turns=turns, full=True))
                        finish(more)
                        if summ.get("points"):
                            cited = {r["page"] for pt in summ["points"] for r in pt["refs"]}
                            got = dict(got, summary=summ, hits=[h for h in tags.merged_hits(turns) if h["page"] in cited])
                    except LLMError as e:
                        if str(e) == "stopped" or getattr(e, "retryable", False):
                            raise
                if got["action"] == "answer":
                    # answered from what the conversation already holds: no page is read again
                    label = self.model_label()

                    def done(d, j):
                        j.update(decided=True, direct=True, todo=[], total=1, done=1, acc=got["hits"], summary=got["summary"], writing=False)
                        keep_search(d, j, label)
                        j.update(state="done", acc=[], at=time.time())
                    update(done)
                    return
                else:
                    update(lambda d, j: j.update(decided=True, asked=got["search"], writing=False))
                    return                             # the next step divides the text and begins the search it asked for
            if job.get("todo") is None:                # first step: divide the work
                if hasattr(client, "measure"):          # how long this text really is for this model
                    client.measure("\n".join(t for _n, t in tags.read_pages(doc)[:6]))
                if kind == "tag":
                    only = set(job["pages"]) if job.get("pages") else None
                    pl = tags.plan(doc, vocab["items"], ctx, bool(job.get("batch")), only)
                    todo = pl["groups"]
                    if not vocab["items"]:
                        raise LLMError("The list is empty: there is nothing to tag with.")
                    if not pl["fits"]:
                        raise LLMError("The list is too long for this model's context. Shorten it, or raise the context size in Settings.")
                else:
                    fixed = (len(tags.VOCAB_INSTRUCTION) + len(job.get("prompt") or "") + 3400 if kind == "vocab"
                             else len(tags.TYPES_INSTRUCTION) + len(tags.TYPES_NOTES) + 2 * len(job.get("prompt") or "") + 600 if kind == "types"
                             else (len(tags.TITLE_INSTRUCTION) + len(tags.TITLE_MORE) + 900 if kind == "title" else len(tags.SEARCH_INSTRUCTION) + 500))
                    todo = [[n for n, _t in part] for part in tags.parts(tags.read_pages(doc), ctx, fixed, 1500 if kind == "vocab" else 2400 if kind == "search" else 900)]
                    if kind in ("search", "vocab", "types") and (doc.get("options") or {}).get("images"):
                        # the pictures are looked at too (the document's setting): a call takes one picture, so the
                        # pages are read one at a time
                        todo = [[n] for part in todo for n in part]
                        if kind == "types" and len(todo) > 3:
                            todo = [todo[0], todo[len(todo) // 2], todo[-1]]
                    if kind == "types" and len(todo) > 3:
                        # the types are the broadest look at the document: its beginning, middle and end are enough
                        todo = [todo[0], todo[len(todo) // 2], todo[-1]]
                if not todo:
                    raise LLMError("No page has been transcribed yet.")
                update(lambda d, j: j.update(state="working", todo=todo, total=len(todo), done=0, acc=[], npages=sum(len(g) for g in todo)))
                job = dict(job, todo=todo, total=len(todo), done=0, acc=[])
            group = job["todo"][0]
            k, total = job["done"] + 1, job["total"]
            span = f"pages {group[0]}–{group[-1]}" if len(group) > 1 else f"page {group[0]}"
            label = {"vocab": "Finding the entities", "tag": "Tagging", "search": "Searching", "title": "Finding a title", "types": "Choosing the categories"}[kind]
            self._set("working", f"{label}: {span}" + (f" (step {k} of {total})" if total > 1 else ""), doc_id, None, "job")
            update(lambda d, j: j.update(now=list(group)))
            part = tags.read_pages(doc, set(group))

            def writing(items):                            # the entries of the call in hand, as the model writes them (shown, not kept)
                update(lambda d, j: j.update(stream=list(items)))
            pics = bool((doc.get("options") or {}).get("images"))      # the document's setting: the model is shown the pages' pictures too

            def picture(n):
                try:
                    return ingest.jpeg_for_model(self.store.page_path(doc_id, n), 1024, doc["pages"][n - 1].get("masks"))
                except Exception:
                    return None                            # (a picture that cannot be read: the page goes by its text)
            pic = picture(part[0][0]) if pics and kind in ("search", "vocab", "types") and len(part) == 1 else None
            if kind == "vocab":
                so_far = [x["term"] for x in vocab["items"] if job.get("keep")] + [x["term"] for x in job["acc"]]
                found, info = self._call(lambda: tags.vocab_step(client, part, job.get("prompt"), job["types"], so_far, len(doc["pages"]), short, self.halt, on_part=writing, image=pic))
                update(lambda d, j: j.update(acc=j["acc"] + found, todo=j["todo"][1:], done=j["done"] + 1, stream=[]))
            elif kind == "types":
                so_far = [t for t in vocab["types"] if job.get("keep")] + list(job["acc"])
                found, info = self._call(lambda: tags.types_step(client, part, job.get("prompt"), so_far, bool(job.get("keep")), short, self.halt, on_part=writing, image=pic))
                update(lambda d, j: j.update(acc=j["acc"] + [t for t in found if t not in j["acc"]], todo=j["todo"][1:], done=j["done"] + 1, stream=[]))
            elif kind == "search":
                found, info = self._call(lambda: tags.search_step(client, part, job.get("asked") or job.get("query"), short, self.halt, full=bool(job.get("full")), image=pic))
                hits = job["acc"] + found
                summary = None
                if len(job["todo"]) == 1 and hits:
                    # every page has been read: one more call writes the reply from the pages' notes and quotes
                    self._set("working", "Searching: writing the answer", doc_id, None, "job")
                    # (a follow-up: with the conversation so far, and the pages cited earlier beside the new ones)
                    use = tags.merged_hits(turns, hits) if turns else hits
                    # what this last step found is shown while the answer is written, and every page the answer is
                    # written from is marked in the page list (src), not the pages of the step just read
                    update(lambda d, j: j.update(now=[], writing=True, stream=list(found), src=sorted({h["page"] for h in use})))

                    def wrote(k, total):                   # a full reply is written a part of the pages at a time
                        self._set("working", "Searching: writing the answer" + (f" (part {k} of {total})" if total > 1 else ""), doc_id, None, "job")
                        update(lambda d, j: j.update(wpart=k, wparts=total))
                    try:
                        summary, more = self._call(lambda: tags.summary_step(client, job.get("query"), use, ctx, short, self.halt, turns=turns, full=bool(job.get("full")), progress=wrote))
                        if turns:
                            cited = {r["page"] for pt in summary.get("points") or [] for r in pt["refs"]}
                            new = {h["page"] for h in hits}
                            found = found + [h for h in use if h["page"] in cited and h["page"] not in new]      # earlier pages it cites travel with this turn
                        info = dict(info, **{k: (info.get(k) or 0) + (more.get(k) or 0) for k in ("out_tokens", "total_s", "write_s")})
                    except LLMError as e:
                        if str(e) == "stopped" or getattr(e, "retryable", False):
                            raise
                        log.warning("search: no closing answer (%s)", e)
                        summary = {"kind": "find", "answer": "", "points": [], "failed": str(e)[:200]}
                update(lambda d, j: j.update(acc=j["acc"] + found, todo=j["todo"][1:], done=j["done"] + 1, summary=summary, writing=False, stream=[], src=None, wpart=None, wparts=None))
            elif kind == "title":
                so_far = job["acc"][-1] if job["acc"] else None
                got, info = self._call(lambda: tags.title_step(client, part, so_far, len(doc["pages"]), short, self.halt))
                update(lambda d, j: j.update(acc=[got], todo=j["todo"][1:], done=j["done"] + 1))
            else:
                got, info = self._call(lambda: (lambda r: (r[0], dict(r[1], write_s=r[1]["total_s"])))(tags.tag_step(client, doc, group, vocab["items"], short, self.halt, picture=picture if pics else None)))

                def save(d, j):
                    valid = {x["id"] for x in d["vocab"]["items"]}
                    for n, ids in got.items():
                        p = d["pages"][n - 1]
                        p["tags"] = [i for i in ids if i in valid]
                        p["tagged"] = int(p.get("rev") or 0)
                    j.update(todo=j["todo"][1:], done=j["done"] + 1, fin=(j.get("fin") or []) + sorted(got), now=[])
                update(save)
            finish(info)
            if kind in ("search", "vocab", "title", "types"):       # how fast this computer reads text: for the estimate shown before a search
                self._measure_text(sum(len(t) for _n, t in part), float(info.get("total_s") or 0))

            def close(d, j):
                if j["todo"]:
                    return
                if kind == "vocab":
                    kept = [x for x in d["vocab"]["items"] if j.get("keep")]
                    have = {tags.norm(x["term"]) for x in kept}
                    fresh = [{"id": uuid.uuid4().hex[:8], "term": x["term"], "type": x["type"], "about": x.get("about") or "", "by": "model", "count": 0}
                             for x in j["acc"] if tags.norm(x["term"]) not in have]
                    items = (kept + fresh)[:tags.MAX_ITEMS]
                    d["vocab"].update(prompt=j.get("prompt") or "", types=j["types"], items=tags.order(tags.count_terms(d, items)))
                    live = {x["id"] for x in items}
                    for p in d["pages"]:
                        if p.get("tags"):
                            p["tags"] = [t for t in p["tags"] if t in live]
                    d["history"].append(new_event(j.get("who") or "", "vocab", data={"items": len(items), "source": "model"}))
                    j.update(result={"added": len(fresh)})
                elif kind == "types":
                    kept = [t for t in d["vocab"]["types"] if j.get("keep")]
                    new = tags.clean_types(kept + [t for t in j["acc"] if t not in kept]) if (kept or j["acc"]) else d["vocab"]["types"]
                    if any(x["type"] not in new for x in d["vocab"]["items"]):
                        # entries of a type that is gone are not thrown away: they wait under "other" to be sorted
                        new = (new[:11] + ["other"]) if "other" not in new else new
                        for x in d["vocab"]["items"]:
                            if x["type"] not in new:
                                x["type"] = "other"
                    added = [t for t in new if t not in d["vocab"]["types"]]
                    d["vocab"].update(types=new, prompt=j.get("prompt") or d["vocab"].get("prompt") or "")
                    d["history"].append(new_event(j.get("who") or "", "vocab", data={"types": len(new), "source": "model"}))
                    j.update(result={"added": added, "types": new})
                elif kind == "search":
                    keep_search(d, j, self.model_label())
                elif kind == "title":
                    title = (j["acc"][-1]["title"] if j["acc"] else "").strip()
                    if not title:
                        j.update(state="error", error="The model did not propose a title.", acc=[])
                        return
                    was = d["name"]
                    if title != was:
                        d["name"] = title[:120]
                        d["history"].append(new_event(j.get("who") or "", "rename", data={"name": d["name"], "from": was, "source": "model"}))
                    j.update(result={"title": d["name"], "was": was})
                else:
                    tags.count_terms(d, d["vocab"]["items"])
                    d["history"].append(new_event(j.get("who") or "", "tagged", data={"pages": j.get("npages") or j["total"]}))
                j.update(state="done", acc=[], at=time.time())
            update(close)
        except LLMError as e:
            if str(e) == "stopped" or getattr(e, "retryable", False):
                raise
            over = llm_fit.overflow(e)
            group = (job.get("todo") or [[]])[0]
            if over is not None and len(group) > 1:
                # This step was longer than the model's context: count fewer characters per token from now on
                # and take its pages in two halves. The next turn of the worker carries on from there.
                llm_fit.tighten(over)
                half = (len(group) + 1) // 2
                update(lambda d, j: j.update(todo=[group[:half], group[half:]] + j["todo"][1:], total=j["total"] + 1))
                return
            if over is not None:
                e = LLMError(f"Page {group[0] if group else '?'} with the instructions is longer than the model's context "
                             f"({ctx} tokens). Raise the context size in Settings, under Advanced.")
            update(lambda d, j: j.update(state="error", error=str(e), acc=[]))
        except RuntimeError:
            raise
        except Exception as e:
            log.exception("keyword job failed")
            update(lambda d, j: j.update(state="error", error=f"Something went wrong here ({type(e).__name__}).", acc=[]))

    def _confirm_boxes(self, client, doc_id, n, lines, located, adv, info):
        """The matching of lines to boxes is in doubt (a stray box, a line not located, a length that does not
        fit). Show the model the page with the boxes numbered and ask which box each line is in. It reads a
        number next to a line far more reliably than it reports a position. A failed or unusable answer leaves
        the matching as it was. -> info with this call's tokens and time added."""
        try:
            self.in_call = False
            self._cool(doc_id, n, "read")              # a second call for the same page: the limit applies before it too
            self._set("working", "Confirming line positions", doc_id, n, "read")
            picture = marked_image(self.store.page_path(doc_id, n), located, adv.get("image_side") or 1600)
            tail = (f"There are {len(located)} boxes, numbered 1 to {len(located)}.\nLINES:\n"
                    + schemas.draft_listing([ln["text"] for ln in lines]))
            data, more = self._call(lambda: client.structured("confirm", schemas.CONFIRM_SCHEMA, schemas.CONFIRM_INSTRUCTION, picture,
                                                              tail, schemas.SYSTEM, bool(adv.get("short_keys")), 700, self.halt))
            took = apply_confirmation(lines, located, data.get("boxes"))
            log.info("page %s: line positions %s by the model", n, "confirmed" if took else "not changed")
            info = dict(info)
            for k in ("out_tokens", "write_s", "read_s", "total_s"):
                info[k] = (info.get(k) or 0) + (more.get(k) or 0)
        except LLMError as e:
            if str(e) == "stopped":
                raise
            log.warning("confirming line positions failed: %s", e)
        return info

    def name_note(self, text):
        """An abbreviation of one to four letters and a short name for a note, from the model -> {abbr, name}. Waits a little for the step in hand; raises
        RuntimeError when the model stays busy."""
        if not self.busy.acquire(timeout=25):
            raise RuntimeError("The model is busy with other work. Type a name, or try again when it is free.")
        try:
            client = self.get_client()
            data, _info = client.structured("notename", schemas.NOTE_NAME_SCHEMA, schemas.NOTE_NAME_INSTRUCTION, None, "THE NOTE:\n" + text,
                                            schemas.SYSTEM, bool(self.settings.get()["advanced"].get("short_keys")), 60, self.halt)
            abbr = re.sub(r"[^A-Za-z0-9]", "", str(data.get("abbr") or ""))[:4].upper()
            name = " ".join(str(data.get("name") or "").split()).strip(" .")[:40]
            if not abbr and not name:
                raise RuntimeError("The model gave no name. Type one.")
            return {"abbr": abbr or "".join(w[0] for w in name.split()[:4]).upper(), "name": name}
        finally:
            self.busy.release()

    def read_region(self, doc_id, n, box, note=""):
        """Read one part of a page again, cut out so the model sees only that. -> the lines it read, with boxes
        on the whole page. Waits for the step in progress to finish. Raises LLMError / RuntimeError."""
        doc = self.store.get(doc_id)
        if doc is None:
            raise KeyError(doc_id)
        with self.busy:
            client = self.get_client()
            self._cool(doc_id, n, "region")
            adv = self.settings.get()["advanced"]
            self._set("working", "Transcribing the selected area", doc_id, n, "region")
            try:
                lines, info = self._read_cut(client, doc, doc_id, n, box, adv,
                                             "\nThe image is one part of the page, cut out to be read closely. Transcribe only what is in it; "
                                             "a line cut off by the edge of the cut-out is given as far as it can be read."
                                             + schemas.page_note(note or doc["pages"][n - 1].get("note"), doc["pages"][n - 1].get("parts")), 2048)
            finally:
                self._set("idle", "")
            self._note(info, "region")
            return lines

    def _read_cut(self, client, doc, doc_id, n, box, adv, more, max_tokens, on_text=None):
        """Transcribe one cut-out of a page (a marked area, a column) -> (its lines with boxes on the whole page,
        the call's figures)."""
        from PIL import Image
        import io
        with ingest.masked(self.store.page_path(doc_id, n), doc["pages"][n - 1].get("masks")) as im:
            w, h = im.size
            crop = im.crop((int(w * box["x0"] / 1000.0), int(h * box["y0"] / 1000.0), int(w * box["x1"] / 1000.0), int(h * box["y1"] / 1000.0)))
        if crop.width < 8 or crop.height < 8:
            raise LLMError("That area is too small to transcribe.")
        sent = crop.copy()
        sent.thumbnail((int(adv.get("image_side") or 1600),) * 2, Image.LANCZOS)
        if max(sent.size) < 900:                                         # a small cut-out is enlarged so the writing is not tiny
            f = 900.0 / max(sent.size)
            sent = sent.resize((int(sent.width * f), int(sent.height * f)), Image.LANCZOS)
        buf = io.BytesIO()
        sent.save(buf, "JPEG", quality=90)
        opts = doc.get("options") or {}
        instruction = schemas.READ_INSTRUCTION.format(guess=schemas.guess_line(opts)) + "\n\n" + schemas.doc_context(opts) + more
        data, info = self._call(lambda: client.structured("read", schemas.READ_SCHEMA, instruction, buf.getvalue(), None,
                                                          schemas.SYSTEM, bool(adv.get("short_keys")), max_tokens, self.halt, on_text=on_text))
        lines, _hints = normalize_lines(data.get("lines"))
        return region_lines(lines, box, crop), info

    def rebox(self, doc_id, pages):
        """Locate the lines of these pages on their scans again, with the text as it stands now (edits
        included). The text detector and the matching only: the model is not asked, nothing is read again.
        -> {page n: how many of its lines now have a confirmed position}."""
        out = {}
        for n in pages:
            def fix(d, n=n):
                p = d["pages"][n - 1]
                if not p.get("lines"):
                    return
                hints = [None] * len(p["lines"])        # the old positions may be what is wrong: go by reading order and the text
                kept = [{k: ln.get(k) for k in ("top", "bottom", "left", "right", "box_ok")} for ln in p["lines"]]
                got, _doubt, _boxes = place_lines(p["lines"], hints, ingest.masked(self.store.page_path(d["id"], n), p.get("masks")))
                if got != "image":
                    for ln, old in zip(p["lines"], kept):
                        ln.update(old)
                else:
                    p["boxes"] = "image"
                p["boxv"] = BOX_VERSION
                out[n] = sum(1 for ln in p["lines"] if ln.get("box_ok"))
            self.store.mutate(doc_id, fix)
        return out

    def _rebox_old_pages(self):
        """Pages whose boxes were found an older way (the model's own positions, or the first ink measurement)
        are located again with the current method, so their highlights line up too."""
        try:
            for summary in self.store.list():
                doc = self.store.get(summary["id"])
                todo = [p["n"] for p in doc["pages"] if p.get("lines") and p.get("boxv") != BOX_VERSION]
                for n in todo:
                    if self.stop.is_set():
                        return

                    def fix(d, n=n):
                        p = d["pages"][n - 1]
                        hints = [((ln["top"] + ln["bottom"]) / 2.0) if ln.get("top") is not None and ln.get("bottom") is not None else None
                                 for ln in p["lines"]]
                        kept = [{k: ln.get(k) for k in ("top", "bottom", "left", "right")} for ln in p["lines"]]
                        got, _doubt, _boxes = place_lines(p["lines"], hints, self.store.page_path(d["id"], n))
                        if got != "image":                     # could not be located: leave what was there
                            for ln, old in zip(p["lines"], kept):
                                ln.update(old)
                        else:
                            p["boxes"] = "image"
                        p["boxv"] = BOX_VERSION
                    self.store.mutate(summary["id"], fix)
        except Exception:
            log.exception("locating lines on older pages")


def engine_info():
    exe, where = find_llama_server()
    return {"available": bool(exe), "where": where}
