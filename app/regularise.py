"""Before a page is transcribed: is it the right way up, and is it a picture rather than a page of writing?

Both are answered on this computer, without the language model, from the text detector Traslado already runs
(app/detect.py) and one more small network from the same project, PaddleOCR's text direction classifier
(app/models/text_cls.onnx, 0.6 MB, Apache-2.0), which says whether a line of text is upright or upside down.

Which way the writing runs
    The detector finds text whichever way it lies, and the boxes it draws show which way the lines run: wide and
    short for writing across the picture, tall and narrow for writing turned a quarter. That settles "across" or
    "turned a quarter", reliably, in the pass the app makes anyway.

Which way up
    Across, the writing is upright or upside down; turned, it is turned left or right. The classifier settles
    that: the lines are cut out (one line each: the detector's boxes on small print often hold two or three, so
    they are split at the light rows between them), the middle of each is classified as it is and turned round,
    and the differences are averaged. Upright writing gives a clear positive vote. On very small print (a
    two-page spread photographed at 1,350 pixels, or handwriting) single pieces are shaky, so the vote is over up
    to three pieces of each of 40 lines, and is taken when it is strong or when the pieces agree well (a t value
    of 2.5). Only a page whose pieces barely agree is settled by the pages around it: pages photographed one
    after another are usually the same way round, but one turned over among them must not be turned back. The language model's look over the document can settle it too (see pipeline).

    On the 24 pictures of a photographed paperback (pages 9 to 24 turned a quarter, 13 to 24 two pages a
    picture) this finds the right way up for all of them.

A picture, not a page of writing
    A cover, a photograph or a map in colour: most of the picture is not paper. Paper is light and of little
    colour; a picture where it is under a third of the area is taken as a picture. Such a page is still
    transcribed (a cover has its title), but no fold is looked for and it is not divided into columns: both
    went wrong on a book cover, which had a "fold" masked where its artwork had a line.
"""
import logging
import os
import threading

from PIL import Image

from . import detect

log = logging.getLogger("traslado.regularise")

_state = {"session": None, "tried": False}
_lock = threading.Lock()
SURE = 0.25            # a vote at least this strong is taken on its own
AGREE = 2.5            # ... and so is a weaker one whose pieces agree this well (a t value over the pieces)
DOUBT = 1.5            # only a page whose pieces agree less than this is settled by the pages around it
LINES, PIECES = 40, 3  # lines that vote, and pieces of each


def model_path():
    return os.path.join(os.path.dirname(os.path.abspath(__file__)), "models", "text_cls.onnx")


def _session():
    with _lock:
        if not _state["tried"]:
            _state["tried"] = True
            try:
                import onnxruntime as ort
                opts = ort.SessionOptions()
                opts.intra_op_num_threads = max(1, min(4, (os.cpu_count() or 2) // 2))
                opts.log_severity_level = 3
                _state["session"] = ort.InferenceSession(model_path(), opts, providers=["CPUExecutionProvider"])
            except Exception as e:
                log.warning("the text direction classifier is not available (%s)", type(e).__name__)
        return _state["session"]


def _classify(crops):
    """-> [probability that each line crop is upright], or None without the classifier."""
    import numpy as np
    session = _session()
    if session is None or not crops:
        return None
    arr = []
    for c in crops:
        c = c.convert("RGB")
        w = min(192, max(1, int(round(c.width * 48.0 / max(1, c.height)))))
        a = (np.asarray(c.resize((w, 48), Image.BILINEAR), dtype=np.float32)[:, :, ::-1] / 255.0 - 0.5) / 0.5    # BGR, as trained
        pad = np.zeros((48, 192, 3), np.float32)
        pad[:, :w] = a
        arr.append(pad.transpose(2, 0, 1))
    out = session.run(None, {session.get_inputs()[0].name: np.stack(arr)})[0]
    return [float(r[0]) for r in out]


def _single_lines(im, boxes):
    """Cut boxes that hold several lines of small print into one box per line, at the light rows between them."""
    import numpy as np
    g = im.convert("L")
    out = []
    for (x0, y0, x1, y1) in boxes:
        c = np.asarray(g.crop((int(x0), int(y0), int(x1), int(y1))), dtype=np.float32)
        if c.shape[0] < 6 or c.shape[1] < 6:
            continue
        paper, dark = np.percentile(c, 92), np.percentile(c, 3)
        ink = (c < paper - 0.45 * (paper - dark)).mean(axis=1)
        k = max(1, c.shape[0] // 40)
        sm = np.convolve(ink, np.ones(k) / k, mode="same")
        if sm.max() <= 0:
            continue
        on = sm > 0.25 * sm.max()
        runs, start = [], None
        for i, v in enumerate(list(on) + [False]):
            if v and start is None:
                start = i
            if not v and start is not None:
                runs.append((start, i))
                start = None
        if not runs:
            continue
        tallest = max(b - a for a, b in runs)
        for a, b in runs:
            if b - a < 0.45 * tallest:
                continue
            pad = int(0.35 * (b - a))
            out.append((x0, y0 + max(0, a - pad), x1, y0 + min(c.shape[0], b + pad)))
    return [b for b in out if b[2] - b[0] > 3 * (b[3] - b[1])]


def which_way(image, got=None):
    """-> {"turn": degrees to turn the picture anticlockwise to make the writing upright (0, 90, 180, 270),
           "vote": how sure (-1..1: the strength for that answer), "lines": lines voting, "across": bool}
    or None when there is no detector or no writing. got: detect.fragments(image), if already made."""
    got = got if got is not None else detect.fragments(image)
    if not got or not got[0]:
        return None
    frags, w, h = got
    wide = sum(f["x1"] - f["x0"] for f in frags if f["x1"] - f["x0"] > 2.5 * (f["y1"] - f["y0"])) / float(w)
    tall = sum(f["y1"] - f["y0"] for f in frags if f["y1"] - f["y0"] > 2.5 * (f["x1"] - f["x0"])) / float(h)
    if wide <= 0 and tall <= 0:
        return {"turn": 0, "vote": 0.0, "agree": 0.0, "lines": 0, "across": True}
    across = wide >= tall
    im = image if across else image.rotate(90, expand=True)              # anticlockwise: turned writing now runs across
    sx, sy = image.width / float(w), image.height / float(h)
    boxes = []
    for f in frags:
        x0, y0, x1, y1 = f["x0"] * sx, f["y0"] * sy, f["x1"] * sx, f["y1"] * sy
        if across and x1 - x0 > 2.5 * (y1 - y0):
            boxes.append((x0, y0, x1, y1))
        elif not across and y1 - y0 > 2.5 * (x1 - x0):
            boxes.append((y0, image.width - x1, y1, image.width - x0))  # the same box in the turned picture
    lines = sorted(_single_lines(im, boxes), key=lambda b: -(b[2] - b[0]))[:LINES]
    base = 0 if across else 90
    if not lines:
        return {"turn": base, "vote": 0.0, "agree": 0.0, "lines": 0, "across": across}
    crops = []
    for (x0, y0, x1, y1) in lines:
        span = min(x1 - x0, 4 * (y1 - y0))                                   # pieces of the line, four heights wide
        k = max(1, min(PIECES, int((x1 - x0) // max(1.0, span))))
        for i in range(k):
            mid = x0 + (i + 0.5) * (x1 - x0) / k
            crops.append(im.crop((int(mid - span / 2), int(y0), int(mid + span / 2), int(y1))))
    a, b = _classify(crops), _classify([c.rotate(180) for c in crops])
    if a is None:
        return {"turn": base, "vote": 0.0, "agree": 0.0, "lines": 0, "across": across}
    d = [x - y for x, y in zip(a, b)]                                       # as it is, against turned round: + is upright
    vote = sum(d) / len(d)
    agree = 0.0
    if len(d) > 1:
        sd = (sum((x - vote) ** 2 for x in d) / (len(d) - 1)) ** 0.5
        agree = abs(vote) / (sd / len(d) ** 0.5) if sd > 0 else 99.0         # how far the pieces agree (a t value)
    return {"turn": (base + (180 if vote < 0 else 0)) % 360, "vote": round(abs(vote), 3), "agree": round(min(agree, 99.0), 2),
            "lines": len(crops), "across": across}


def paper_share(image):
    """How much of the picture is paper: light, and of little colour, near the brightest common shade."""
    import numpy as np
    small = image.convert("RGB")
    small.thumbnail((400, 400))
    hsv = np.asarray(small.convert("HSV"), dtype=np.float32)
    g = np.asarray(small.convert("L"), dtype=np.float32)
    level = np.percentile(g, 85)
    return float(((g > level - 40) & (hsv[:, :, 1] / 255.0 < 0.35)).mean())


def look(path_or_image):
    """Everything this module says about a page. -> {turn, vote, sure, lines, picture, paper}"""
    image = path_or_image if hasattr(path_or_image, "convert") else Image.open(path_or_image)
    image = image.convert("RGB")
    paper = paper_share(image)
    way = which_way(image) or {"turn": 0, "vote": 0.0, "agree": 0.0, "lines": 0, "across": True}
    sure = way["vote"] >= SURE or (way["lines"] >= 12 and way["agree"] >= AGREE) or (way["turn"] == 0 and way["lines"] == 0)
    return {"turn": way["turn"], "vote": way["vote"], "agree": way["agree"], "sure": sure, "doubt": not sure and way["agree"] < DOUBT,
            "lines": way["lines"], "across": way["across"], "picture": paper < 0.33, "paper": round(paper, 3)}


def settle(turn, vote, neighbours, doubt=True):
    """A weak vote: take the way round of the pages around it that were sure, when they agree with this page on
    whether the writing runs across or is turned a quarter. neighbours: [(turn, sure)] of the nearest pages.
    Only a page in real doubt (its pieces barely agree) is settled so: one page upside down among upright ones
    gives a weak vote that still points the right way, and the pages around must not turn it back."""
    if not doubt:
        return turn
    family = turn % 180
    near = [t for t, s in neighbours if s and t % 180 == family]
    if not near:
        return turn
    return max(set(near), key=near.count)
