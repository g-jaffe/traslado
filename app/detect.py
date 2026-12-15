"""Finding the lines of writing on a page with a small text-detection network.

The network is PP-OCRv4's detector (a DBNet, about 5 MB, see app/models/NOTICE.txt), run with onnxruntime on the
CPU. It answers one question per pixel: is this part of a piece of text? Unlike counting dark pixels, it is not
fooled by the dark edge of a scan, the shadow in a book's gutter, stains or ruled lines, because it has learnt
what text looks like. It does not read anything.

What this module adds around it:

  fragments   the network's text regions, as boxes with a confidence
  ink check   writing showing through from the other side of the leaf is much fainter than the page's own
              writing; regions far fainter than the page's typical line are dropped
  lines       fragments are chained left to right into lines. Chaining is local (each fragment joins the one
              beside it), so a line that slopes or curves with the page stays one line
  edge strip  a narrow column of text hugging the left or right edge, cut off by it, is the facing page
              curling into the picture and is dropped

Every box has real left and right edges, taken from where the detected text starts and ends.

`available()` is False when onnxruntime, numpy or the model file is missing; callers then fall back to the
simpler measurement in layout.py.
"""
import logging
import os
import threading

from PIL import Image, ImageFilter

log = logging.getLogger("traslado.detect")
LONG_SIDE = 1280              # the page is analysed at this size (a multiple of 32, as the network requires)
THRESH, BOX_THRESH, UNCLIP = 0.3, 0.5, 1.6
_state = {"session": None, "tried": False, "np": None}
_lock = threading.Lock()


def model_path():
    return os.path.join(os.path.dirname(os.path.abspath(__file__)), "models", "text_det.onnx")


def _session():
    with _lock:
        if not _state["tried"]:
            _state["tried"] = True
            try:
                import numpy as np
                import onnxruntime as ort
                opts = ort.SessionOptions()
                opts.intra_op_num_threads = max(1, min(4, (os.cpu_count() or 2) // 2))
                opts.log_severity_level = 3
                _state["session"] = ort.InferenceSession(model_path(), opts, providers=["CPUExecutionProvider"])
                _state["np"] = np
            except Exception as e:
                log.warning("the text detector is not available (%s); using the simpler line measurement", type(e).__name__)
        return _state["session"], _state["np"]


def available():
    return _session()[0] is not None


def _components(mask, prob, np):
    """Connected regions of a boolean image -> ([(id, x0, y0, x1, y1, area, mean probability)], an image holding
    each pixel's region id, 0 outside every region). Row runs joined with a union-find, so no image library is
    needed."""
    h, w = mask.shape
    labels = np.zeros((h, w), dtype=np.int32)
    parent, boxes = [], []                 # boxes[i] = [x0, y0, x1, y1, area, sum of probability]

    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i
    prev = []                              # (start, end, label) runs of the row above
    padded = np.zeros((h, w + 2), dtype=np.int8)
    padded[:, 1:-1] = mask
    edges = np.diff(padded, axis=1)
    csum = np.cumsum(prob, axis=1)
    for y in range(h):
        starts = np.flatnonzero(edges[y] == 1)
        if not len(starts):
            prev = []
            continue
        ends = np.flatnonzero(edges[y] == -1)
        cur, k = [], 0
        for s, e in zip(starts.tolist(), ends.tolist()):      # the run covers columns s .. e-1
            total = float(csum[y, e - 1] - (csum[y, s - 1] if s else 0.0))
            label = -1
            while k < len(prev) and prev[k][1] <= s:
                k += 1
            j = k
            while j < len(prev) and prev[j][0] < e:
                other = find(prev[j][2])
                if label < 0:
                    label = other
                elif other != label:
                    parent[other] = label
                    a, b = boxes[label], boxes[other]
                    boxes[label] = [min(a[0], b[0]), min(a[1], b[1]), max(a[2], b[2]), max(a[3], b[3]), a[4] + b[4], a[5] + b[5]]
                j += 1
            if label < 0:
                label = len(parent)
                parent.append(label)
                boxes.append([s, y, e, y + 1, 0, 0.0])
            b = boxes[label]
            boxes[label] = [min(b[0], s), min(b[1], y), max(b[2], e), y + 1, b[4] + (e - s), b[5] + total]
            cur.append((s, e, label))
            labels[y, s:e] = label + 1
        prev = cur
    if parent:
        roots = np.array([0] + [find(i) + 1 for i in range(len(parent))], dtype=np.int32)
        labels = roots[labels]
    out = []
    for i in range(len(parent)):
        if parent[i] == i:
            x0, y0, x1, y1, area, total = boxes[i]
            out.append((i + 1, x0, y0, x1, y1, area, total / max(1, area)))
    return out, labels


def fragments(image):
    """-> ([{x0, y0, x1, y1, score, ink}] in pixels of the analysed image, its width, its height), or None when
    the detector is not available."""
    session, np = _session()
    if session is None:
        return None
    rgb = image.convert("RGB")
    scale = LONG_SIDE / float(max(rgb.size))
    w = max(32, int(round(rgb.width * scale / 32.0)) * 32)
    h = max(32, int(round(rgb.height * scale / 32.0)) * 32)
    small = rgb.resize((w, h), Image.BILINEAR)
    arr = np.asarray(small, dtype=np.float32)[:, :, ::-1]                # the network was trained on BGR
    arr = ((arr / 255.0 - 0.5) / 0.5).transpose(2, 0, 1)[None]
    prob = session.run(None, {session.get_inputs()[0].name: np.ascontiguousarray(arr)})[0][0, 0]
    gray = small.convert("L")
    paper = gray.filter(ImageFilter.BoxBlur(max(8, w // 40)))
    ink = np.clip(np.asarray(paper, dtype=np.int16) - np.asarray(gray, dtype=np.int16), 0, 255)   # darker than the paper around it
    out = []
    regions, labels = _components(prob > THRESH, prob, np)
    for rid, x0, y0, x1, y1, area, score in regions:
        bw, bh = x1 - x0, y1 - y0
        if min(bw, bh) < 3 or score < BOX_THRESH:
            continue
        d = UNCLIP * bw * bh / (2.0 * (bw + bh))                         # the network marks a shrunken core of the text
        ex0, ey0 = max(0, int(x0 - d)), max(0, int(y0 - d))
        ex1, ey1 = min(w, int(round(x1 + d))), min(h, int(round(y1 + d)))
        own = ink[y0:y1, x0:x1][labels[y0:y1, x0:x1] == rid]             # the ink under this region's own pixels only
        strength = float(np.percentile(own, 97)) if own.size else 0.0
        out.append({"x0": ex0, "y0": ey0, "x1": ex1, "y1": ey1, "core": (x0, y0, x1, y1), "id": rid, "grow": d,
                    "score": float(score), "ink": strength})
    return _own_ink(out, ink, labels, np), w, h


def _own_ink(frags, ink, labels, np):
    """Keep the page's own writing and drop what shows through from the other side of the leaf.

    Show-through is much fainter than the writing on this side. The page's usual ink strength is taken from its
    fragments; each fragment is then cut back to the columns where its own pixels hold ink of at least about
    half that strength. (Only its own pixels: a neighbouring line's ink must not count for it.) A fragment with
    none is show-through and goes. One where a faint mirrored line runs on from a real line (the detector often
    joins them) is trimmed to the real line, which also puts its left and right edges where the writing actually
    starts and ends."""
    if not frags:
        return frags
    levels = sorted(f["ink"] for f in frags)
    typical = levels[int(len(levels) * 0.6)]
    if typical <= 8:
        return frags                       # a very faint page: nothing to compare against
    need = 0.45 * typical
    out = []
    for f in frags:
        cx0, cy0, cx1, cy1 = f["core"]
        strong = (ink[cy0:cy1, cx0:cx1] >= need) & (labels[cy0:cy1, cx0:cx1] == f["id"])
        cols = np.flatnonzero(strong.any(axis=0))
        if len(cols) < max(4, 0.03 * (cx1 - cx0)):
            continue
        rows = np.flatnonzero(strong.any(axis=1))
        lo, hi = int(np.percentile(cols, 1)), int(np.percentile(cols, 99))
        top, bot = int(np.percentile(rows, 2)), int(np.percentile(rows, 98))
        # the region cut back to its strong ink, in both directions, then grown again by what the network
        # shrinks a region of that size by (a faint line joined on above or below would otherwise make the
        # box twice as tall, and too wide)
        tw, th = hi + 1 - lo, bot + 1 - top
        grow = min(f["grow"], UNCLIP * tw * th / (2.0 * (tw + th)) + 1.0)
        x0, x1 = max(f["x0"], int(cx0 + lo - grow)), min(f["x1"], int(round(cx0 + hi + 1 + grow)))
        y0, y1 = max(f["y0"], int(cy0 + top - grow)), min(f["y1"], int(round(cy0 + bot + 1 + grow)))
        if x1 - x0 >= 4 and y1 - y0 >= 3:
            out.append(dict(f, x0=x0, x1=x1, y0=y0, y1=y1))
    return out


def _chain(frags, width):
    """Fragments -> lines. A fragment joins the line whose last fragment is just to its left at about the same
    height. Only neighbours are compared, so a sloping line is followed along its slope. A short piece of text
    cut off by the left or right edge of the picture only joins a line it nearly touches: it is more likely the
    facing page than the end of this page's line."""
    lines = []
    cut_off = lambda f: (f["x0"] <= 0.03 * width or f["x1"] >= 0.97 * width) and (f["x1"] - f["x0"]) < 0.14 * width
    for f in sorted(frags, key=lambda f: f["x0"]):
        fh, fc = f["y1"] - f["y0"], (f["y0"] + f["y1"]) / 2.0
        best, best_gap = None, None
        for ln in lines:
            last = ln[-1]
            lh, lc = last["y1"] - last["y0"], (last["y0"] + last["y1"]) / 2.0
            gap = f["x0"] - last["x1"]
            reach = 0.6 if (cut_off(f) or cut_off(last)) else 2.5
            if gap > reach * max(fh, lh) or gap < -0.5 * min(f["x1"] - f["x0"], last["x1"] - last["x0"]):
                continue
            if abs(fc - lc) > 0.45 * max(fh, lh) or not 0.4 < fh / float(lh) < 2.5:
                continue
            if best is None or gap < best_gap:
                best, best_gap = ln, gap
        if best is None:
            lines.append([f])
        else:
            best.append(f)
    return lines


def lines(path_or_image):
    """-> [{top, bottom, left, right, score}] in per mille of the page, in reading order (top to bottom), or
    None when the detector is not available. [] when no writing is found."""
    try:
        image = path_or_image if isinstance(path_or_image, Image.Image) else Image.open(path_or_image)
        got = fragments(image)
    except Exception:
        log.exception("text detection failed")
        return None
    if got is None:
        return None
    frags, w, h = got
    if not frags:
        return []
    out = []
    for ln in _chain(frags, w):
        x0, x1 = min(f["x0"] for f in ln), max(f["x1"] for f in ln)
        y0, y1 = min(f["y0"] for f in ln), max(f["y1"] for f in ln)
        if len(ln) > 2:                                                  # a sloping line: its own height, not the slope's
            hs = sorted(f["y1"] - f["y0"] for f in ln)
            med = hs[len(hs) // 2]
            if y1 - y0 > 2.2 * med:
                mid = sum((f["y0"] + f["y1"]) / 2.0 * (f["x1"] - f["x0"]) for f in ln) / max(1, sum(f["x1"] - f["x0"] for f in ln))
                y0, y1 = int(mid - 1.1 * med), int(mid + 1.1 * med)
        out.append({"x0": x0, "y0": max(0, y0), "x1": x1, "y1": min(h, y1), "score": sum(f["score"] for f in ln) / len(ln)})
    if len(out) >= 4:
        # the facing page curling into the picture: narrow pieces of text cut off by the left or right edge,
        # apart from the block where the page's own lines start and end
        lefts = sorted(b["x0"] for b in out if b["x1"] - b["x0"] > 0.25 * w)
        rights = sorted(b["x1"] for b in out if b["x1"] - b["x0"] > 0.25 * w)
        if len(lefts) >= 3:
            block_l, block_r = lefts[len(lefts) // 4], rights[-(len(rights) // 4) - 1]
            keep = []
            for b in out:
                narrow = (b["x1"] - b["x0"]) < 0.14 * w
                at_left = b["x0"] <= 0.03 * w and b["x1"] < block_l - 0.02 * w
                at_right = b["x1"] >= 0.97 * w and b["x0"] > block_r + 0.02 * w
                if not (narrow and (at_left or at_right)):
                    keep.append(b)
            out = keep
    out.sort(key=lambda b: ((b["y0"] + b["y1"]) / 2.0, b["x0"]))
    return [{"top": int(round(1000.0 * b["y0"] / h)), "bottom": int(round(1000.0 * b["y1"] / h)),
             "left": int(round(1000.0 * b["x0"] / w)), "right": int(round(1000.0 * b["x1"] / w)), "score": round(b["score"], 3)}
            for b in out if b["y1"] - b["y0"] >= 4 and b["x1"] - b["x0"] >= 0.02 * w]


def columns(path_or_image):
    """Is the writing in more than one column: two pages of a book in one picture, or a page set in columns?
    -> the columns from left to right as [(x0, x1)] in per mille of the picture, touching at the middle of the
    gap between them; [] when there is one column, or the detector is not available.

    A column break is an upright band with no writing in it, at least 1.8 % of the picture wide, with a real
    share of the writing on each side (a fifth or more). So a narrow column of speakers' names beside a play's
    text, or notes in a margin, do not split the page: they hold too little of the writing."""
    try:
        image = path_or_image if isinstance(path_or_image, Image.Image) else Image.open(path_or_image)
        got = fragments(image)
    except Exception:
        log.exception("column detection failed")
        return []
    if not got or not got[0]:
        return []
    frags, w, _h = got
    inks = sorted(f["ink"] for f in frags)
    strong = [f for f in frags if f["ink"] >= 0.45 * inks[len(inks) // 2]]      # not the writing showing through from the other side
    if len(strong) < 8:
        return []
    cover = [0.0] * w                                         # how much writing stands above each place across the page
    for f in strong:
        for x in range(max(0, f["x0"]), min(w, f["x1"])):
            cover[x] += f["y1"] - f["y0"]
    total, top = float(sum(cover)), max(cover)
    if total <= 0:
        return []
    first = next(x for x in range(w) if cover[x] > 0)
    last = next(x for x in range(w - 1, -1, -1) if cover[x] > 0)
    gaps, x = [], first                                       # the empty upright bands: (start, end)
    while x <= last:
        if cover[x] <= 0.04 * top:
            a = x
            while x <= last and cover[x] <= 0.04 * top:
                x += 1
            # A band near the middle of the picture may be narrower: the gutter between the two pages of a book
            # photographed open is often only a centimetre of paper (1 % of the picture), where a gap between columns
            # elsewhere has to be wider not to be mistaken for the space between two words.
            middle = 0.38 * w <= (a + x) / 2.0 <= 0.62 * w
            if x - a >= (0.008 if middle else 0.018) * w:
                gaps.append((a, x))
        else:
            x += 1
    # A band divides two columns only if each holds a real share of the writing. A thin column (speakers' names
    # hanging beside a play's text, notes in a margin) joins its nearer neighbour: the narrower band goes first.
    while gaps:
        bounds = [0] + [g[1] for g in gaps]
        ends = [g[0] for g in gaps] + [w]
        shares = [sum(cover[bounds[k]:ends[k]]) / total for k in range(len(bounds))]
        thin = min(range(len(shares)), key=lambda k: shares[k])
        if shares[thin] >= 0.18:
            break
        # one gap at the middle of the picture: two pages photographed together, where one of them may hold only a
        # few lines (the end of a chapter). Each half is still a page of its own.
        if len(gaps) == 1 and 0.38 * w <= sum(gaps[0]) / 2.0 <= 0.62 * w and shares[thin] >= 0.03:
            break
        beside = [k for k in (thin - 1, thin) if 0 <= k < len(gaps)]
        gaps.pop(min(beside, key=lambda k: gaps[k][1] - gaps[k][0]))
    cuts = [(a + b) // 2 for a, b in gaps]
    if not cuts:
        # Two pages photographed open can nearly touch at the gutter, so there is no band wide enough. If at the
        # middle of the picture there is a place that no line of writing crosses, with plenty of writing on both
        # sides, the picture is still two pages (a page of prose always has lines across its middle).
        band = range(int(0.40 * w), int(0.60 * w))
        low = min(band, key=lambda x: cover[x]) if len(band) else None
        if low is not None and cover[low] <= 0.05 * top and not any(f["x0"] < low - 0.004 * w and f["x1"] > low + 0.004 * w for f in strong):
            left = sum(cover[:low]) / total
            if 0.25 <= left <= 0.75:
                cuts = [low]
    if not cuts:
        return []
    edges = [0] + [int(round(1000.0 * c / w)) for c in cuts] + [1000]
    return [(edges[k], edges[k + 1]) for k in range(len(edges) - 1)]
