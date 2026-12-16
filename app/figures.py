"""Pictures on a page: engravings, woodcuts, maps, drawings, photographs. Found on the page's picture without a
model, so it is the same every time and costs nothing:

    1. The paper is found (light, of little colour) and, around it, what is not the page: the table, the dark
       gutter, a finger holding the book. Only the page counts.
    2. What is not paper is "ink". The lines of writing the text detector finds are taken out of it; a box the
       detector found that is mostly ink (a detector box laid over hatching) is kept as ink, since writing is
       never that dense.
    3. The ink left is gathered on a coarse grid and closed up, so the strokes of an engraving join into one
       area. An area is a picture when it is big enough (a tenth of the page across, or a twentieth of its height
       for a band across the page), filled (most of its cells have ink) and not a thin rule or frame.

A page that is mostly not paper (a cover, a coloured plate) is one picture, the whole page.

The model is asked for nothing here; it writes a caption only where the page has none (pipeline).
"""
import logging

from PIL import Image

log = logging.getLogger("traslado.figures")

LONG = 700            # pixels on the long side of the picture analysed


def _np():
    import numpy as np
    return np


def _close(m, k):
    """Binary closing on a small grid: grow by k cells, then shrink by k."""
    np = _np()

    def grow(a, k):
        out = a.copy()
        for dy in range(-k, k + 1):
            for dx in range(-k, k + 1):
                out |= np.roll(np.roll(a, dy, 0), dx, 1)
        return out
    grown = grow(m, k)
    return ~grow(~grown, k)


def _components(m):
    """-> [(cells as (y, x) list)] of a boolean grid, 4-connected."""
    h, w = m.shape
    seen = [[False] * w for _ in range(h)]
    out = []
    for y in range(h):
        for x in range(w):
            if m[y, x] and not seen[y][x]:
                stack, cells = [(y, x)], []
                seen[y][x] = True
                while stack:
                    cy, cx = stack.pop()
                    cells.append((cy, cx))
                    for ny, nx in ((cy + 1, cx), (cy - 1, cx), (cy, cx + 1), (cy, cx - 1)):
                        if 0 <= ny < h and 0 <= nx < w and m[ny, nx] and not seen[ny][nx]:
                            seen[ny][nx] = True
                            stack.append((ny, nx))
                out.append(cells)
    return out


def _page_area(paper):
    """The rows and columns where the page is: those with a good share of paper. -> (y0, y1, x0, x1)"""
    np = _np()
    rows, cols = paper.mean(1), paper.mean(0)

    def span(v):
        on = np.where(v > 0.3)[0]
        return (int(on[0]), int(on[-1]) + 1) if len(on) else (0, len(v))
    y0, y1 = span(rows)
    x0, x1 = span(cols)
    return y0, y1, x0, x1


def find(image, frags=None, masks=None, cols=None):
    """-> [{x0, y0, x1, y1 (per mille of the page picture), "whole": bool}] of the pictures on a page.
    frags: detect.fragments(image), if already made (None: run it; no detector: no text is taken out).
    cols: the page's columns [(x0, x1) per mille] when it is two pages photographed together: a picture is
    never looked for across the gap between them (the dark fold would join a picture on one page to the other)."""
    np = _np()
    rgb = image.convert("RGB")
    small = rgb.copy()
    small.thumbnail((LONG, LONG))
    W, H = small.size
    a = np.asarray(small, dtype=np.float32)
    g = a.mean(2)
    mx, mn = a.max(2), a.min(2)
    sat = (mx - mn) / np.maximum(mx, 1.0)
    level = float(np.percentile(g, 90))
    paper = (g > level - 45) & (sat < 0.30)
    share = float(paper.mean())
    # skin (a finger or a hand holding the book): warm, red well above green and blue. Not taken out of the ink
    # (a picture printed in red would go with it): an area that is mostly skin is not a picture.
    r, gg, b = a[:, :, 0], a[:, :, 1], a[:, :, 2]
    skin = (r > 90) & (r - gg > 25) & (r - b > 12) & (sat > 0.15) & (sat < 0.7)
    y0, y1, x0, x1 = _page_area(paper)
    if share < 0.33:
        # a cover, a coloured plate, a photograph: the page is the picture
        return [{"x0": 0, "y0": 0, "x1": 1000, "y1": 1000, "whole": True}]
    ink = ~paper
    area = np.zeros_like(ink)
    area[y0:y1, x0:x1] = True
    ink &= area
    # masked parts of the picture (a facing page beyond the fold) are not looked at
    for m in masks or []:
        mx0, my0, mx1, my1 = (int(m["x0"] * W / 1000.0), int(m["y0"] * H / 1000.0), int(m["x1"] * W / 1000.0), int(m["y1"] * H / 1000.0))
        ink[my0:my1, mx0:mx1] = False
    # the lines of writing out
    if frags is None:
        try:
            from . import detect
            frags = detect.fragments(rgb)
        except Exception:
            frags = None
    if frags:
        fr, fw, fh = frags
        sx, sy = W / float(fw), H / float(fh)
        for f in fr:
            bx0, by0, bx1, by1 = int(f["x0"] * sx), int(f["y0"] * sy), int(np.ceil(f["x1"] * sx)), int(np.ceil(f["y1"] * sy))
            if bx1 <= bx0 or by1 <= by0:
                continue
            if ink[by0:by1, bx0:bx1].mean() > 0.42:
                continue                                    # hatching, not writing: it stays ink
            pad = max(1, int(0.35 * (by1 - by0)))
            ink[max(0, by0 - pad):by1 + pad, max(0, bx0 - pad):bx1 + pad] = False
    # onto a coarse grid
    c = max(5, int(round(max(W, H) / 90.0)))
    gh, gw = H // c, W // c
    if gh < 4 or gw < 4:
        return []
    cells = ink[:gh * c, :gw * c].reshape(gh, c, gw, c).mean((1, 3))
    skins = (ink & skin)[:gh * c, :gw * c].reshape(gh, c, gw, c).mean((1, 3))
    # nearly black, anywhere in the picture (also outside the page): the table or backdrop behind it
    blacks = (~paper & (g < 0.3 * level))[:gh * c, :gw * c].reshape(gh, c, gw, c).mean((1, 3))
    darks = (~paper)[:gh * c, :gw * c].reshape(gh, c, gw, c).mean((1, 3))
    on = cells > 0.10
    on = _close(on, 2)
    if cols and len(cols) >= 2:
        # the gaps between the columns (the fold of a spread) are cut, after closing, so nothing joins across them
        for (ax0, ax1), (bx0, bx1) in zip(cols, cols[1:]):
            g0, g1 = int(ax1 * W / 1000.0 / c), int(np.ceil(bx0 * W / 1000.0 / c))
            mid = (g0 + g1) // 2
            on[:, max(0, min(g0, mid - 1)):max(g1, mid + 1)] = False
    found = []
    pw, ph = max(1, (x1 - x0) / float(c)), max(1, (y1 - y0) / float(c))
    for comp in _components(on):
        ys = [p[0] for p in comp]
        xs = [p[1] for p in comp]
        cy0, cy1, cx0, cx1 = min(ys), max(ys) + 1, min(xs), max(xs) + 1
        bw, bh = cx1 - cx0, cy1 - cy0
        if bw < 0.10 * pw or bh < 0.05 * ph or bw * bh < 0.012 * pw * ph:
            continue
        if max(bw / float(bh), bh / float(bw)) > 10:
            continue                                        # a rule or the edge of the paper
        fill = len(comp) / float(bw * bh)
        dense = float(cells[cy0:cy1, cx0:cx1].mean())
        if fill < 0.45 or dense < 0.09:
            continue                                        # a frame round a title, scattered marks
        if float(skins[cy0:cy1, cx0:cx1].sum()) > 0.4 * float(cells[cy0:cy1, cx0:cx1].sum()):
            continue                                        # a finger holding the page
        ey0, ey1, ex0, ex1 = max(0, cy0 - 3), min(gh, cy1 + 3), max(0, cx0 - 3), min(gw, cx1 + 3)
        if (ex0 == 0 or ey0 == 0 or ex1 == gw or ey1 == gh) and float(blacks[ey0:ey1, ex0:ex1].sum()) > 0.35 * float(darks[ey0:ey1, ex0:ex1].sum()):
            continue                                        # at the picture's edge and nearly black: the table or backdrop behind the page
        found.append([cx0 * c, cy0 * c, cx1 * c, cy1 * c])
    # one picture per area: boxes that overlap are joined
    joined = True
    while joined:
        joined = False
        for i in range(len(found)):
            for j in range(i + 1, len(found)):
                p, q = found[i], found[j]
                if p[0] <= q[2] and q[0] <= p[2] and p[1] <= q[3] and q[1] <= p[3]:
                    found[i] = [min(p[0], q[0]), min(p[1], q[1]), max(p[2], q[2]), max(p[3], q[3])]
                    found.pop(j)
                    joined = True
                    break
            if joined:
                break
    out = []
    for bx0, by0, bx1, by1 in sorted(found, key=lambda b: (b[1], b[0])):
        pad = c
        out.append({"x0": round(1000.0 * max(0, bx0 - pad) / W), "y0": round(1000.0 * max(0, by0 - pad) / H),
                    "x1": round(1000.0 * min(W, bx1 + pad) / W), "y1": round(1000.0 * min(H, by1 + pad) / H), "whole": False})
    return out


def crop(image, fig):
    """The picture of one figure cut out of the page."""
    w, h = image.size
    return image.convert("RGB").crop((int(w * fig["x0"] / 1000.0), int(h * fig["y0"] / 1000.0),
                                      int(w * fig["x1"] / 1000.0), int(h * fig["y1"] / 1000.0)))


# ---------------------------------------------------------------------------------------------- captions
import re as _re

CAPTION_WORD = _re.compile(r"^\W*(fig(ura|ure)?s?\b|fig\.|l[aá]m(ina)?s?\b|l[aá]m\.|estampa|grabado|mapa|map\b|plate|plancha|retrato|"
                           r"portrait|ilustraci[oó]n|illustration|diagrama?|tabla\b|table\b|plano\b|vista\b|esquema|dibujo|drawing)",
                           _re.IGNORECASE)


def _placed(ln):
    return ln.get("top") is not None and ln.get("bottom") is not None


def _across(ln, fig):
    """Does the line stand under or over the picture (its left and right overlap)? Lines with no known left and
    right are taken to."""
    if ln.get("left") is None or ln.get("right") is None:
        return True
    return min(ln["right"], fig["x1"]) - max(ln["left"], fig["x0"]) > 0.3 * min(ln["right"] - ln["left"], fig["x1"] - fig["x0"])


def match_caption(fig, lines, figs_on_page=1):
    """The caption printed with a picture, from the page's transcription -> (text, [line ids]) or ("", []).
    Below the picture: the lines just under it, when they are a short block (at most three lines, then a gap or
    the end of the page) or begin with a word such as Fig., Lámina, Mapa. Above it: a line just over it that
    begins with such a word. Without line places: a line beginning with such a word, when the page has only one
    picture."""
    main = [ln for ln in lines if ln.get("role") != "margin" and (ln.get("text") or "").strip()]
    placed = sorted((ln for ln in main if _placed(ln)), key=lambda ln: ln["top"])
    if placed:
        heights = sorted(ln["bottom"] - ln["top"] for ln in placed)
        lh = max(8.0, heights[len(heights) // 2])
        below = [ln for ln in placed if ln["top"] >= fig["y1"] - 0.6 * lh and _across(ln, fig)]
        if below and below[0]["top"] - fig["y1"] <= max(45.0, 2.2 * lh):
            block = [below[0]]
            for ln in below[1:]:
                if ln["top"] - block[-1]["bottom"] <= 0.9 * lh and len(block) <= 4:
                    block.append(ln)
                else:
                    break
            rest = below[len(block):]
            ends = not rest or rest[0]["top"] - block[-1]["bottom"] > 0.9 * lh
            if CAPTION_WORD.match(block[0]["text"]) or (len(block) <= 3 and ends):
                return " ".join(ln["text"].strip() for ln in block), [ln["id"] for ln in block]
        above = [ln for ln in placed if ln["bottom"] <= fig["y0"] + 0.6 * lh and _across(ln, fig)]
        if above and fig["y0"] - above[-1]["bottom"] <= max(45.0, 2.2 * lh) and CAPTION_WORD.match(above[-1]["text"]):
            return above[-1]["text"].strip(), [above[-1]["id"]]
        return "", []
    if figs_on_page == 1:
        for ln in main:
            if CAPTION_WORD.match(ln["text"]):
                return ln["text"].strip(), [ln["id"]]
    return "", []


def after_line(fig, lines):
    """Where a picture stands in the text: the id of the last line of the text above it (None: before the first
    line). Without line places, after the line before its caption, else at the end of the page."""
    main = [ln for ln in lines if ln.get("role") != "margin" and (ln.get("text") or "").strip()]
    if any(_placed(ln) for ln in main):
        above = [ln for ln in main if _placed(ln) and (ln["top"] + ln["bottom"]) / 2.0 <= fig["y0"]]
        return above[-1]["id"] if above else None
    return main[-1]["id"] if main else None


def overlap(a, b):
    """How much two boxes overlap: the shared area over the smaller one's (0..1)."""
    w = min(a["x1"], b["x1"]) - max(a["x0"], b["x0"])
    h = min(a["y1"], b["y1"]) - max(a["y0"], b["y0"])
    if w <= 0 or h <= 0:
        return 0.0
    small = min((a["x1"] - a["x0"]) * (a["y1"] - a["y0"]), (b["x1"] - b["x0"]) * (b["y1"] - b["y0"]))
    return w * h / float(max(1, small))
