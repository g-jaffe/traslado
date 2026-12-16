"""Where the lines of writing are on a page, measured from the image itself.

A vision model reads the words well but places them loosely: the positions it reports are often shifted or on a
different scale. So the boxes shown over the scan do not come from the model. They are located on the image
(by the text detector in detect.py; by the simpler ink measurement below when that is not available) and the
model's lines are then matched to them in reading order, checked against the length of each line's text. The model's own positions are
used only as a hint for that matching (after removing any overall shift and scale), and as a fallback when the
page cannot be measured (heavy skew, very faint ink).

Method: estimate the paper by blurring, keep what is clearly darker than the paper, and count ink per pixel row.
Rows of writing show up as ridges in that profile; a ridge that is much taller than the others is two lines whose
ascenders and descenders touch, and is split at its thinnest point. Each band is then trimmed left and right to
its ink. Pillow only, no other dependency.
"""
from PIL import Image, ImageChops, ImageFilter

H = 1000                      # the page is measured at 1000 rows, so a row index is already "per mille of height"


def _values(img):
    """The pixel values of a one-channel picture, in order. (Image.getdata is to go in Pillow 14; for a greyscale
    picture its bytes are the same values.)"""
    return list(img.tobytes()) if img.mode == "L" else [img.getpixel((x, y)) for y in range(img.height) for x in range(img.width)]


def _profile(mask, box=None):
    """Mean ink (0..255) per row of the mask (or of a region of it)."""
    region = mask.crop(box) if box else mask
    return _values(region.resize((1, region.height), Image.BOX))


def _columns(mask, top, bottom):
    region = mask.crop((0, top, mask.width, bottom))
    return _values(region.resize((region.width, 1), Image.BOX))


def _smooth(vals, k):
    if k <= 1:
        return list(vals)
    out, half, n = [], k // 2, len(vals)
    acc = sum(vals[:half + 1])
    cnt = half + 1
    for i in range(n):
        out.append(acc / cnt)
        j_in, j_out = i + half + 1, i - half
        if j_in < n:
            acc += vals[j_in]
            cnt += 1
        if j_out >= 0:
            acc -= vals[j_out]
            cnt -= 1
    return out


def _runs(vals, thr, min_len, max_gap):
    runs, start, gap = [], None, 0
    for i, v in enumerate(vals):
        if v > thr:
            if start is None:
                start = i
            gap = 0
        elif start is not None:
            gap += 1
            if gap > max_gap:
                runs.append((start, i - gap + 1))
                start, gap = None, 0
    if start is not None:
        runs.append((start, len(vals) - gap))
    return [(a, b) for a, b in runs if b - a >= min_len]


def _split_tall(runs, prof):
    """A run much taller than the typical one holds several touching lines: cut it at its thinnest rows."""
    if len(runs) < 3:
        return runs
    hs = sorted(b - a for a, b in runs)
    med = hs[len(hs) // 2]
    out = []
    for a, b in runs:
        parts = int(round((b - a) / float(med))) if med else 1
        if parts < 2 or (b - a) < 1.7 * med:
            out.append((a, b))
            continue
        cuts, lo = [], a
        for k in range(1, parts):
            centre = a + (b - a) * k // parts
            w = max(2, med // 3)
            lo_i, hi_i = max(lo + 3, centre - w), min(b - 3, centre + w)
            if hi_i <= lo_i:
                continue
            cut = min(range(lo_i, hi_i), key=lambda i: prof[i])
            cuts.append(cut)
            lo = cut
        edges = [a] + cuts + [b]
        out += [(edges[i], edges[i + 1]) for i in range(len(edges) - 1) if edges[i + 1] - edges[i] >= 4]
    return out


def detect_lines(path_or_image):
    """-> [{top, bottom, left, right}] in per mille of the page, top to bottom. [] when nothing usable is found."""
    try:
        img = path_or_image if isinstance(path_or_image, Image.Image) else Image.open(path_or_image)
        gray = img.convert("L")
        w = max(200, min(1400, int(round(gray.width * H / float(gray.height)))))
        gray = gray.resize((w, H), Image.BILINEAR)
        paper = gray.filter(ImageFilter.BoxBlur(max(8, w // 40)))
        ink = ImageChops.subtract(paper, gray)                     # how much darker than the paper around it
        hist = ink.histogram()
        total, acc, p995 = sum(hist), 0, 0
        for v in range(255, -1, -1):
            acc += hist[v]
            if acc >= total * 0.005:
                p995 = v
                break
        if p995 < 14:                                              # hardly any ink on the page
            return []
        thr = max(10, int(p995 * 0.35))
        mask = ink.point(lambda v: 255 if v > thr else 0)
        edge_x, edge_y = int(w * 0.02), int(H * 0.012)             # scanner edges and shadows
        clean = Image.new("L", mask.size, 0)
        clean.paste(mask.crop((edge_x, edge_y, w - edge_x, H - edge_y)), (edge_x, edge_y))
        mask = clean
        prof = _smooth(_profile(mask), 5)
        peak = sorted(prof)[int(len(prof) * 0.97)]
        if peak <= 0.5:
            return []
        runs = _runs(prof, max(0.4, peak * 0.14), 5, 2)
        runs = _split_tall(runs, prof)
        out = []
        for a, b in runs:
            cols = _smooth(_columns(mask, a, b), 3)
            hit = [i for i, v in enumerate(cols) if v > 6]
            if not hit or hit[-1] - hit[0] < w * 0.03:
                continue                                           # a speck or a rule, not a line of writing
            pad_y, pad_x = 3, int(w * 0.008)
            out.append({"top": max(0, a - pad_y), "bottom": min(H, b + pad_y),
                        "left": int(round(1000.0 * max(0, hit[0] - pad_x) / w)),
                        "right": int(round(1000.0 * min(w, hit[-1] + pad_x) / w))})
        return out
    except Exception:
        return []


def _norm(vals):
    lo, hi = min(vals), max(vals)
    if hi - lo < 1e-9:
        return [0.5 for _ in vals]
    return [(v - lo) / (hi - lo) for v in vals]


def align(hints, boxes, texts=None):
    """Match the model's lines (in reading order) to the located boxes, and check the match against the text.

    hints: one rough vertical centre per line, any scale, or None where the model gave nothing usable.
    texts: the transcribed lines. A line of forty characters cannot sit in a box three words wide, so the
           length of each line is compared with the width of its box (relative to the page's own characters
           per width). That is what lets a stray box be skipped instead of shifting every line after it, and
           what marks a match as doubtful.
    -> (one box or None per line, share of lines matched to a located box, one True/False per line: does the
        box agree with the text?)

    Lines and boxes are aligned in order, each allowed to go unmatched, by how close their relative positions
    are and how well their lengths agree. A line left without a box (two lines located as one, say) gets one
    interpolated from its neighbours and is marked as not agreeing."""
    import math
    m, n = len(hints), len(boxes)
    if not m:
        return [], 1.0, []
    if not n:
        return [None] * m, 0.0, [False] * m
    usable = [h for h in hints if h is not None]
    rising = sum(1 for a, b in zip(usable, usable[1:]) if b >= a)
    if len(usable) == m and m > 1 and rising >= 0.8 * (m - 1):
        a = _norm(hints)
    else:
        a = [i / float(max(1, m - 1)) for i in range(m)]           # no usable hints: spread the lines evenly
    b = _norm([(x["top"] + x["bottom"]) / 2.0 for x in boxes])
    fit = None
    if texts and len(texts) == m:
        heights = sorted(max(1, x["bottom"] - x["top"]) for x in boxes)
        h_med = float(heights[len(heights) // 2])
        widths = [max(1.0, (x["right"] - x["left"])) / h_med for x in boxes]      # box width in line heights
        lens = [max(1, len(t)) for t in texts]
        per = sorted(lens)[m // 2] / sorted(widths)[n // 2]                         # characters per line height, typically
        fit = [[abs(math.log(lens[i] / (per * widths[j]))) for j in range(n)] for i in range(m)]
    if n == m and fit is None:
        return [dict(x) for x in boxes], 1.0, [True] * m
    # Leaving a line or a box unmatched has to cost more than an ordinary good match and less than a bad one.
    # With the text to go by, a good match costs about 0.1 (a tenth off in length, a little off in position)
    # and a stray box costs 0.5 or more, so skipping one of each (0.4) sits between the two.
    skip = 0.2 if fit else 0.5 / max(m, n) + 0.02
    w_pos = 0.5 if fit else 1.0
    INF = float("inf")
    cost = [[INF] * (n + 1) for _ in range(m + 1)]
    back = [[0] * (n + 1) for _ in range(m + 1)]
    cost[0][0] = 0.0
    for i in range(m + 1):
        for j in range(n + 1):
            c = cost[i][j]
            if c == INF:
                continue
            if i < m and j < n:
                step = c + w_pos * abs(a[i] - b[j]) + (0.5 * min(1.5, fit[i][j]) if fit else 0.0)
                if step < cost[i + 1][j + 1]:
                    cost[i + 1][j + 1], back[i + 1][j + 1] = step, 1
            if i < m and c + skip < cost[i + 1][j]:
                cost[i + 1][j], back[i + 1][j] = c + skip, 2
            if j < n and c + skip < cost[i][j + 1]:
                cost[i][j + 1], back[i][j + 1] = c + skip, 3
    out, agree = [None] * m, [False] * m
    i, j = m, n
    while i > 0 or j > 0:
        step = back[i][j]
        if step == 1:
            out[i - 1] = dict(boxes[j - 1])
            agree[i - 1] = fit is None or fit[i - 1][j - 1] < 0.6
            i, j = i - 1, j - 1
        elif step == 2:
            i -= 1
        else:
            j -= 1
    matched = sum(1 for x in out if x)
    for k in range(m):                                             # fill the gaps from the neighbours
        if out[k]:
            continue
        prev = next((out[p] for p in range(k - 1, -1, -1) if out[p] and not out[p].get("guess")), None)
        nxt = next((out[q] for q in range(k + 1, m) if out[q] and not out[q].get("guess")), None)
        if prev and nxt and nxt["top"] > prev["bottom"]:
            top, bottom = prev["bottom"], nxt["top"]
            typical = (prev["bottom"] - prev["top"] + nxt["bottom"] - nxt["top"]) / 2.0
            if bottom - top > 1.6 * typical:                       # a wide gap: a line-sized box in its middle
                mid = (top + bottom) / 2.0
                top, bottom = int(mid - typical / 2), int(mid + typical / 2)
            out[k] = {"top": top, "bottom": bottom, "left": min(prev["left"], nxt["left"]),
                      "right": max(prev["right"], nxt["right"]), "guess": True}
    for x in out:
        if x:
            x.pop("guess", None)
    return out, matched / float(m), agree


# ------------------------------------------------------------------------------------------- the fold of a book
def find_fold(path_or_image):
    """A photograph or scan of an open book often shows a strip of the facing page beyond the fold, and a
    reader (person or model) picks up its words. This looks for the fold, or the edge of the leaf lying over
    the page: a narrow darker line running down the picture, in its outer part, with paper on both sides.

    The line is often faint (the shadow of a leaf's edge on the next one) and seldom upright, so it is looked
    for in many horizontal strips with a low bar in each, and accepted only when the places found in most of
    the strips lie on one straight line.

    -> {"x": the line's position half way down, "top" and "bottom": where it meets the top and bottom of the
        picture (all in per mille of the width), "side": "left" | "right" (the smaller side, the one that is
        not the page), "share": that side's share of the width, "strips": how many strips showed it}
       or None.

    It goes by the colour of the paper in each column, not by the ink, so columns of writing do not look like
    a fold. A true double page, with the fold near the middle, is left alone: only the outer two fifths of
    each side are searched."""
    from PIL import Image
    img = path_or_image if hasattr(path_or_image, "convert") else Image.open(path_or_image)
    W, H, N = 480, 640, 10
    g = img.convert("L").resize((W, H), Image.BILINEAR)
    px = g.load()
    strips = [(int(H * (0.05 + 0.09 * k)), int(H * (0.05 + 0.09 * (k + 1)))) for k in range(N)]
    reach = int(W * 0.08)

    def candidates(y0, y1):
        """The narrow darker lines with paper on both sides in one strip -> [(x, depth)], deepest first."""
        cols = []
        for x in range(W):
            col = sorted(px[x, y] for y in range(y0, y1))
            cols.append(col[int(len(col) * 0.6)])              # the paper, whatever is written on it
        sm = [sum(cols[max(0, x - 1):x + 2]) / len(cols[max(0, x - 1):x + 2]) for x in range(W)]
        page = sorted(sm)[int(W * 0.6)]                        # the usual paper brightness
        if page < 60:
            return []
        out = []
        for x in list(range(int(W * 0.03), int(W * 0.42))) + list(range(int(W * 0.58), int(W * 0.97))):
            if sm[x] > min(sm[max(0, x - 3):x + 4]):
                continue                                       # not the bottom of a dip
            base = min(max(sm[max(0, x - reach):max(1, x - 3)]), max(sm[x + 4:x + reach + 1] or [0]))
            depth = base - sm[x]
            if base >= 0.72 * page and depth >= max(7, 0.04 * page):
                out.append((x, depth))
        out.sort(key=lambda c: -c[1])
        kept = []
        for c in out:
            if all(abs(c[0] - k[0]) >= 8 for k in kept):
                kept.append(c)
        return kept[:5]

    found = [(0.5 * (y0 + y1), candidates(y0, y1)) for y0, y1 in strips]
    points = [(y, x, d) for y, cs in found for x, d in cs]
    tol, best = 0.012 * W, None
    for i, (ya, xa, _da) in enumerate(points):
        for yb, xb, _db in points[i + 1:]:
            if yb - ya < 0.25 * H:
                continue
            slope = (xb - xa) / (yb - ya)
            if abs(slope) * H > 0.2 * W:
                continue                                       # leaning too far to be a fold
            support = []
            for y, cs in found:
                near = [(x, d) for x, d in cs if abs(x - (xa + slope * (y - ya))) <= tol]
                if near:
                    x, d = max(near, key=lambda c: c[1])
                    support.append((y, x, d))
            score = sum(min(d, 40.0) for _y, _x, d in support)
            if len(support) >= 6 and (best is None or (len(support), score) > (len(best[0]), best[1])):
                best = (support, score)
    if best is None:
        return None
    sup = best[0]
    my, mx = sum(y for y, _x, _d in sup) / len(sup), sum(x for _y, x, _d in sup) / len(sup)
    slope = sum((y - my) * (x - mx) for y, x, _d in sup) / max(1e-6, sum((y - my) ** 2 for y, _x, _d in sup))
    at = lambda y: max(0.0, min(1000.0, 1000.0 * (mx + slope * (y - my)) / W))
    pos = at(H / 2.0)
    side = "left" if pos < 500 else "right"
    share = pos / 1000.0 if side == "left" else 1 - pos / 1000.0
    if share > 0.42:
        return None
    return {"x": int(round(pos)), "top": int(round(at(0))), "bottom": int(round(at(H))), "side": side, "share": round(share, 3),
            "cut": int(round(pos)), "lean": int(round(at(H) - at(0))), "strips": len(sup)}


def fold_mask(path_or_image):
    """-> the mask for the facing page, in per mille: a four-cornered area that follows the fold, however it
    leans [{x0, y0, x1, y1, pts, by: "auto"}], or []."""
    f = find_fold(path_or_image)
    if not f:
        return []
    if f["side"] == "left":
        pts = [[0, 0], [f["top"], 0], [f["bottom"], 1000], [0, 1000]]
    else:
        pts = [[f["top"], 0], [1000, 0], [1000, 1000], [f["bottom"], 1000]]
    return clean_masks([{"pts": pts, "by": "auto"}])


def clean_masks(raw):
    """Masks from the interface or a file -> valid areas in per mille (at most 12). A mask is a rectangle
    (x0, y0, x1, y1) or, with "pts", a shape of 3 to 40 corners; a shape also carries the rectangle around it."""
    out = []
    for m in (raw or [])[:12]:
        if not isinstance(m, dict):
            continue
        by = "auto" if m.get("by") == "auto" else "user"
        pts = m.get("pts")
        if isinstance(pts, list) and pts:
            try:
                pts = [[max(0, min(1000, int(round(float(q[0]))))), max(0, min(1000, int(round(float(q[1])))))] for q in pts[:40]]
            except (TypeError, ValueError, IndexError):
                continue
            xs, ys = [q[0] for q in pts], [q[1] for q in pts]
            if len(pts) >= 3 and max(xs) - min(xs) >= 5 and max(ys) - min(ys) >= 5:
                out.append({"x0": min(xs), "y0": min(ys), "x1": max(xs), "y1": max(ys), "pts": pts, "by": by})
                if by == "auto" and isinstance(m.get("img"), int):
                    out[-1]["img"] = m["img"]              # which picture of the page it was found on
            continue
        try:
            x0, y0, x1, y1 = (max(0, min(1000, int(round(float(m.get(k)))))) for k in ("x0", "y0", "x1", "y1"))
        except (TypeError, ValueError):
            continue
        if x1 - x0 >= 5 and y1 - y0 >= 5:
            out.append({"x0": x0, "y0": y0, "x1": x1, "y1": y1, "by": by})
    return out


def turn_masks(masks, deg):
    """The same masks on the picture turned deg anticlockwise (90, 180, 270), in per mille."""
    deg = int(deg) % 360

    def turn(x, y):
        for _ in range(deg // 90):
            x, y = y, 1000 - x                     # a quarter anticlockwise: what was at the right is now at the top
        return [x, y]
    out = []
    for m in masks or []:
        pts = m.get("pts") or [[m["x0"], m["y0"]], [m["x1"], m["y0"]], [m["x1"], m["y1"]], [m["x0"], m["y1"]]]
        out.append({"pts": [turn(p[0], p[1]) for p in pts], "by": m.get("by") or "user"})
    return clean_masks(out)


def text_crosses(fold, frags, w, h):
    """Does writing run across this fold line? frags: the detector's boxes (pixels of a w x h picture). A fold
    has the page on one side and the facing page on the other: no line of writing crosses it. Two or more boxes
    reaching well over it on both sides mean it is something else."""
    if not fold:
        return False
    at = lambda y: w * (fold["top"] + (fold["bottom"] - fold["top"]) * (y / float(h))) / 1000.0
    reach = 0.015 * w
    crossing = 0
    for f in frags:
        x = at((f["y0"] + f["y1"]) / 2.0)
        if f["x0"] < x - reach and f["x1"] > x + reach:
            crossing += 1
    return crossing >= 2
