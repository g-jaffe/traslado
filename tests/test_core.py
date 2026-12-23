"""End-to-end checks of everything that does not need a Mac or a real model. Run:  python tests/test_core.py

Covered: the Squeezer's own selftest; what the app sends on each kind of server (grammar / JSON-schema / free);
the capability probe; a full document through both passes via the HTTP API; line decisions; pause, re-read and
recovery from a model stuck repeating itself; every export format; the request token.
"""
import io
import json
import os
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ["TRASLADO_HOME"] = tempfile.mkdtemp(prefix="traslado-test-")
os.environ.pop("TRASLADO_API_KEY", None)
# The checks must come out the same on any computer, so they see none of this one's models, engines or keys:
# an empty home folder (where LM Studio, Ollama, Hugging Face and llama.cpp keep models), no model folders from
# the environment, an empty working folder, no llama-server from the PATH or a build made here, no Keychain.
_EMPTY = tempfile.mkdtemp(prefix="traslado-home-")
for _v in ("HOME", "USERPROFILE", "LOCALAPPDATA"):
    os.environ[_v] = _EMPTY
for _v in ("LLAMA_MODELS", "LLAMA_CACHE", "HF_HUB_CACHE", "HF_HOME", "OLLAMA_MODELS", "XDG_DATA_HOME", "TRASLADO_LLAMA_SERVER",
           "TRASLADO_REPO", "TRASLADO_UPDATE_API"):
    os.environ.pop(_v, None)
os.environ["TRASLADO_NO_KEYCHAIN"] = "1"
os.environ["TRASLADO_NO_LOCAL_ENGINE"] = "1"
os.chdir(_EMPTY)

import mock_llm                                            # noqa: E402
from PIL import Image, ImageDraw, ImageFont                # noqa: E402

from app import export as exporter, ingest, schemas        # noqa: E402
from app.llm import Client, LLMError                       # noqa: E402
from app.pipeline import apply_fixes, normalize_lines, place_lines      # noqa: E402
from hard_page import hard_page                                           # noqa: E402
from app.server import create_app as _create_app          # noqa: E402


def create_app(*a, manual=False, **k):
    """The app as the checks use it. Most of them were written when a document was transcribed as soon as it was
    imported, and still want that: they turn the setting on. manual=True leaves it as it ships (off)."""
    app = _create_app(*a, **k)
    if not manual:
        app.settings.update({"advanced": dict(app.settings.get()["advanced"], auto_transcribe=True)})
    return app
from app.vendor import squeezer as sqz                     # noqa: E402

PASSED = []


def ok(name):
    PASSED.append(name)
    print("  ok  " + name, flush=True)


def page_image(w=1240, h=1754):
    """The mock server's sample page, drawn where its line positions say."""
    img = Image.new("RGB", (w, h), "#FBF8EF")
    d = ImageDraw.Draw(img)
    font = ImageFont.load_default(size=44)
    for top, bottom, _role, text, _wrong in mock_llm.PAGE:
        d.text((110, h * top / 1000 + 8), text, fill="#23314F", font=font)
    return img


def as_bytes(img, fmt="JPEG"):
    buf = io.BytesIO()
    img.save(buf, fmt)
    return buf.getvalue()


def wait_for(fn, what, limit=30):
    t0 = time.time()
    while time.time() - t0 < limit:
        v = fn()
        if v:
            return v
        time.sleep(0.1)
    raise AssertionError("timed out waiting for " + what)


def test_squeezer():
    sqz.cmd_selftest(None)
    for name, schema in (("read", schemas.READ_SCHEMA), ("check", schemas.CHECK_SCHEMA)):
        for short in ("off", "auto", "all"):
            sq = sqz.Squeezer(schema, "compact", short)
            assert sq.grammar.startswith("root ::=")
            sample = ({"lines": [{"top": 1, "bottom": 2, "role": "para", "text": 'He said "hi", twice'}]} if name == "read"
                      else {"fixes": [{"line": 3, "kind": "name", "text": "Mrs. Albright"}]})
            assert sq.parse(sq.encode(sample)) == sample, (name, short)
    sq = sqz.Squeezer(schemas.READ_SCHEMA, "compact", "off")
    assert "jchar{0,300}" in sq.grammar, "the line length limit must be a hard limit in the grammar"
    ok("squeezer selftest; the app's two schemas round-trip in every key setting")


def test_client_modes():
    for plain in (False, True):
        srv, st, url = mock_llm.start(plain=plain)
        try:
            c = Client(url)
            caps = c.probe()
            assert caps["grammar"] is (not plain), caps
            assert caps["json_schema"] is True, caps
            assert c.mode == ("json_schema" if plain else "grammar")
            st.bodies.clear()
            data, info = c.structured("read", schemas.READ_SCHEMA, schemas.READ_INSTRUCTION.format(guess=schemas.GUESS_BEST),
                                      ingest.sample_image(), None, schemas.SYSTEM)
            assert data["lines"][0]["text"] == mock_llm.SAMPLE_LINE
            body = st.bodies[-1]
            assert body["temperature"] == 0
            parts = body["messages"][-1]["content"]
            assert [p["type"] for p in parts] == ["text", "image_url"], "fixed text first, then the image"
            if plain:
                assert "grammar" not in body and body["response_format"]["type"] == "json_schema"
            else:
                assert body["grammar"].startswith("root ::=") and "response_format" not in body
                assert body["chat_template_kwargs"] == {"enable_thinking": False}
                assert "FORMAT: write the JSON on ONE line" in parts[0]["text"], "the Squeezer's note must be in the prompt"
                assert "dry_multiplier" not in body, "DRY is for retries only"
            # short keys: the wire schema and legend go in the prompt, the answer comes back with ordinary keys
            data, info = c.structured("read", schemas.READ_SCHEMA, schemas.READ_INSTRUCTION.format(guess=schemas.GUESS_BEST),
                                      ingest.sample_image(), None, schemas.SYSTEM, short_keys=True)
            assert data["lines"][0]["text"] == mock_llm.SAMPLE_LINE and set(data["lines"][0]) == {"top", "bottom", "role", "text"}
            assert c.squeezer("read", schemas.READ_SCHEMA) is c.squeezer("read", schemas.READ_SCHEMA), "one Squeezer per schema"
        finally:
            srv.shutdown()
    try:
        Client("http://127.0.0.1:9").probe()
        raise AssertionError("an unreachable server must raise")
    except LLMError as e:
        assert e.retryable
    ok("client: grammar on llama.cpp-like servers, JSON-schema fallback elsewhere, short keys, unreachable server")


def test_free_mode_parse():
    from app.llm import _strip_wrapping
    assert json.loads(_strip_wrapping('<think>hm</think>Here:\n```json\n{"a": 1}\n```')) == {"a": 1}
    ok("free mode: thinking blocks and code fences are stripped")


def test_line_logic():
    raw = [{"top": t, "bottom": b, "role": r, "text": w or x} for t, b, r, x, w in mock_llm.PAGE]
    lines, hints = normalize_lines(raw)
    assert [ln["id"] for ln in lines] == list(range(1, 9)) and len(hints) == 8
    assert place_lines(lines, hints, None)[0] == "model" and lines[0]["top"] == 60, "without an image the model's positions are the fallback"
    assert not any(ln["box_ok"] for ln in lines), "positions taken from the model are never marked as confirmed"
    apply_fixes(lines, [{"line": 3, "kind": "number", "text": "spacing about 6 inches apart."},
                        {"line": 1, "kind": "word", "text": lines[0]["draft"]},        # same as the draft: not a fix
                        {"line": 99, "kind": "word", "text": "x"}])                    # no such line
    assert [ln["status"] for ln in lines] == ["ok", "ok", "flag", "ok", "ok", "ok", "flag", "ok"]
    assert lines[6]["suggest"] is None, "an [unclear] line with no suggestion is still flagged"
    bad, hints = normalize_lines([{"top": 900, "bottom": 950, "role": "x", "text": "a"}, {"top": 10, "bottom": 5, "role": "text", "text": "b"}])
    assert place_lines(bad, hints, None)[0] is None and bad[0]["top"] is None and bad[0]["role"] == "text"
    ok("line logic: fixes become flags; unusable positions are dropped")


def test_line_boxes():
    """Boxes are located on the image and matched to the model's lines, checked against the text. So a model
    that reports shifted or rescaled positions, a stray box off the page, or a line that was not located do
    not move the highlights off the writing."""
    from app import detect, layout
    from app.pipeline import apply_confirmation, marked_image, region_lines, replace_region
    img = page_image()
    texts = [t[3] for t in mock_llm.PAGE]
    # the simple ink measurement (the fallback when the detector cannot load)
    ink = layout.detect_lines(img)
    assert len(ink) == 8, ink
    assert layout.detect_lines(Image.new("RGB", (800, 1100), "#EFE6CF")) == [] and layout.align([None, None], []) == ([None, None], 0.0, [False, False])
    # the detector
    assert detect.available(), "the text detector model is part of the app"
    boxes = detect.lines(img)
    assert len(boxes) == 8, boxes
    for bx, (top, _bottom, _r, text, _w) in zip(boxes, mock_llm.PAGE):
        assert abs(bx["top"] - (top + 8)) <= 12 and 15 <= bx["bottom"] - bx["top"] <= 50, bx
        assert 60 <= bx["left"] <= 100, bx                       # the writing starts at 110 of 1240 pixels
    widths = [bx["right"] - bx["left"] for bx in boxes]
    order = sorted(range(8), key=lambda k: len(texts[k]))
    assert widths[order[0]] < widths[order[-1]] - 100, "left and right edges follow each line: a short line gets a short box"
    # the model's positions: shifted down by a third of the page and on another scale
    raw = [{"top": t * 1.6 + 300, "bottom": b * 1.6 + 300, "role": r, "text": x} for t, b, r, x, _w in mock_llm.PAGE]
    lines, hints = normalize_lines(raw)
    kind, doubt, located = place_lines(lines, hints, img)
    assert kind == "image" and not doubt and len(located) == 8
    assert [ln["top"] for ln in lines] == [bx["top"] for bx in boxes] and all(ln["box_ok"] for ln in lines)
    assert [ln["right"] for ln in lines] == [bx["right"] for bx in boxes]
    # stray boxes: one above the page (a page edge), one short one in the middle. The text decides.
    stray = ([{"top": 5, "bottom": 30, "left": 400, "right": 470}] + boxes[:4]
             + [{"top": boxes[3]["bottom"] + 4, "bottom": boxes[4]["top"] - 4, "left": 900, "right": 980}] + boxes[4:])
    placed, share, agree = layout.align(hints, stray, texts)
    assert [x["top"] for x in placed] == [bx["top"] for bx in boxes] and share == 1.0 and all(agree)
    placed, share, agree = layout.align([None] * 8, stray, texts)
    assert [x["top"] for x in placed] == [bx["top"] for bx in boxes], "also with no positions from the model at all"
    # a line that was not located gets a box between its neighbours, marked as not confirmed
    placed, share, agree = layout.align(hints, boxes[:3] + boxes[4:], texts)
    assert share == 7 / 8 and all(placed) and boxes[2]["bottom"] <= placed[3]["top"] < placed[3]["bottom"] <= boxes[4]["top"]
    assert agree == [True, True, True, False, True, True, True, True]
    # a hard page: tilted, with the scanner bed, the gutter shadow, writing showing through and a facing page
    for tilt in (0.0, 2.5, -2.0):
        hard, truth = hard_page(tilt=tilt)
        found = detect.lines(hard)
        assert len(found) == len(truth) == 8, (tilt, found)
        for f, (_text, x0, y0, x1, y1) in zip(found, truth):      # truth is where the line was drawn before tilting
            slack = 12 if tilt == 0 else 60
            assert abs((f["top"] + f["bottom"]) / 2 - (y0 + y1) / 2) <= slack, (tilt, f, y0, y1)
            assert abs(f["left"] - x0) <= slack and abs(f["right"] - x1) <= slack, (tilt, f, x0, x1)
    # the confirmation: the page with numbered boxes, and the model's answer used only when it is usable
    path = os.path.join(os.environ["TRASLADO_HOME"], "marked-test.jpg")
    img.save(path, "JPEG")
    assert marked_image(path, stray, 1200)[:2] == b"\xff\xd8"
    lines, hints = normalize_lines(raw)
    assert apply_confirmation(lines, stray, [2, 3, 4, 5, 7, 8, 9, 10]) and [ln["top"] for ln in lines] == [bx["top"] for bx in boxes]
    lines[0]["top"] = 1
    assert not apply_confirmation(lines, stray, [1, 1, 1, 1, 1, 1, 1, 1]) and not apply_confirmation(lines, stray, [9, 8, 7, 6, 5, 4, 3, 2])
    assert not apply_confirmation(lines, stray, [1, 2, 3]) and not apply_confirmation(lines, stray, "x") and lines[0]["top"] == 1
    # lines read from a part of the page land in page coordinates; replaced lines go, the others keep their ids
    part, _h = normalize_lines([{"top": 200, "bottom": 450, "role": "text", "text": "uno"}, {"top": 550, "bottom": 800, "role": "text", "text": "dos"}])
    region_lines(part, {"x0": 100, "y0": 400, "x1": 600, "y1": 500}, None)
    assert [(ln["top"], ln["bottom"], ln["left"], ln["right"]) for ln in part] == [(420, 445, 100, 600), (455, 480, 100, 600)]
    page = {"lines": [{"id": k, "top": k * 100} for k in range(1, 6)]}
    fresh = replace_region(page, [3, 4], part)
    assert [ln["id"] for ln in page["lines"]] == [1, 2, 6, 7, 5] and [ln["id"] for ln in fresh] == [6, 7]
    ok("line boxes: located by the detector with real left and right edges, matched to the text; strays and gaps handled")


def read_heads(st):
    """The fixed first part of every page-reading call the stand-in server received."""
    out = []
    for body in st.bodies:
        content = body["messages"][-1]["content"]
        head = content[0]["text"] if isinstance(content, list) else ""
        if "Transcribe this page" in head or "Check a transcription" in head:
            out.append(head)
    return out


def test_app_flow():
    srv, st, url = mock_llm.start()
    app = create_app()
    app.engine.start()
    cl = app.test_client()
    H = {"X-Traslado-Token": app.token}
    get_doc = lambda i: cl.get(f"/api/docs/{i}", headers=H).get_json()
    try:
        assert cl.get("/api/state").status_code == 403, "requests without the token are refused"
        assert cl.get("/api/state", headers=H, base_url="http://evil.example").status_code == 403, "other hosts are refused"
        s = cl.get("/api/state", headers=H).get_json()
        assert s["backend"]["mode"] == "managed", "a new installation assumes the model runs here, with no setup screen"
        assert cl.get("/api/docs", headers=H).get_json()["docs"] == [], "the library works before any model is set up"
        r = cl.post("/api/backend/test", headers=H, json={"mode": "remote", "url": "http://127.0.0.1:9"}).get_json()
        assert r["ok"] is False and "No answer" in r["message"]
        r = cl.post("/api/backend/test", headers=H, json={"mode": "remote", "url": url + "/v1", "key": "secret-key"}).get_json()
        assert r["ok"] is True, r
        assert r["caps"]["mode"] == "grammar" and r["state"]["has_key"]
        assert st.bodies and all("secret-key" not in json.dumps(b) for b in st.bodies)
        with open(os.path.join(os.environ["TRASLADO_HOME"], "settings.json")) as f:
            assert "secret-key" not in f.read(), "the key is never written to the settings file"
        cl.post("/api/settings", headers=H, json={"user_name": "Ana"})
        st.bodies.clear()

        # import: a two-page PDF and a PNG -> one document with three pages
        img = page_image()
        pdf = io.BytesIO()
        img.save(pdf, "PDF", save_all=True, append_images=[img])
        r = cl.post("/api/docs", headers=H, data={"files": [(io.BytesIO(pdf.getvalue()), "Garden notebook.pdf"),
                                                            (io.BytesIO(as_bytes(img, "PNG")), "extra.png")]},
                    content_type="multipart/form-data")
        assert r.status_code == 200, r.get_data(as_text=True)
        doc_id = r.get_json()["doc"]["id"]
        assert r.get_json()["doc"]["pages"] == 3 and r.get_json()["doc"]["name"] == "Garden notebook"
        bad = cl.post("/api/docs", headers=H, data={"files": [(io.BytesIO(b"not a picture"), "notes.xyz")]},
                      content_type="multipart/form-data")
        assert bad.status_code == 400 and "not a PDF or an image" in bad.get_json()["error"]

        got = wait_for(lambda: (lambda d: d if d["summary"]["ready"] == 3 and d["summary"]["outline"] == "ready" else None)(get_doc(doc_id)),
                       "three pages read and checked, and the structure worked out")
        doc = got["doc"]
        assert doc["options"]["period"] is True, "the early modern Spanish rules are on for a new document"
        heads = read_heads(st)
        assert len(heads) == 6 and all("early modern Spanish document, manuscript or printed" in t and "d[ic]ho" in t and "Never modernise" in t for t in heads)
        p1 = doc["pages"][0]
        assert [ln["status"] for ln in p1["lines"]] == ["ok", "ok", "flag", "ok", "flag", "ok", "flag", "ok"], p1["lines"]
        assert p1["lines"][2]["suggest"] == {"text": "spacing about 6 inches apart.", "kind": "number"}
        assert p1["lines"][2]["text"] == "spacing about 8 inches apart.", "nothing changes until the user decides"
        assert p1["boxes"] == "image" and 60 <= p1["lines"][0]["top"] <= 76 and p1["lines"][0]["right"] > 400, p1["lines"][0]
        assert p1["stats"]["read"]["mode"] == "grammar" and p1["rev"] == 1 and p1["rid"]
        assert cl.get(f"/api/docs/{doc_id}/pages/1/image?t={app.token}").mimetype == "image/jpeg"
        assert cl.get(f"/api/docs/{doc_id}/pages/1/image").status_code == 403

        # speed: measured from the first pages, and used to say how long the rest will take
        sp = got["engine"]["speed"]
        assert sp and sp["pages"] == 3 and sp["sec_per_page"] >= 0 and got["summary"]["eta"] is None, sp
        from app.store import Store
        waiting = dict(doc, pages=[dict(p, state=s_) for p, s_ in zip(doc["pages"], ("ready", "checking", "waiting"))])
        assert Store.summary(waiting, 40.0, ahead=2.0)["eta"] == round((0.3 + 1.0 + 2.0) * 40), "own pages plus the queue ahead"
        assert Store.summary(dict(waiting, paused=True), 40.0)["eta"] is None and Store.summary(waiting, None)["eta"] is None

        # decisions, each recorded with who made it
        act = lambda lid, **kw: cl.post(f"/api/docs/{doc_id}/pages/1/lines/{lid}", headers=H, json=kw).get_json()["doc"]["pages"][0]["lines"][lid - 1]
        ln = act(3, action="accept")
        assert (ln["text"], ln["status"]) == ("spacing about 6 inches apart.", "fixed")
        ln = act(5, action="keep")
        assert (ln["text"], ln["status"]) == ("Mrs. Allbright says frost is likely", "kept")
        ln = act(7, action="edit", text="Check again Thursday - bring  twine ")
        assert (ln["text"], ln["status"]) == ("Check again Thursday - bring twine", "edited")
        ln = act(5, action="reopen")
        assert ln["status"] == "flag"
        assert cl.get("/api/docs", headers=H).get_json()["docs"][0]["flags"] == 1 + 3 + 3
        hist = cl.get(f"/api/docs/{doc_id}/history?page=1&line=5", headers=H).get_json()["history"]
        assert [(e["who"], e["data"]["action"], e["data"]["status"]) for e in hist] == [("Ana", "keep", "kept"), ("Ana", "reopen", "flag")]

        # exports follow the structure: the first line of each page is a section in the stand-in model's answer
        prev = cl.get(f"/api/docs/{doc_id}/preview?layout=reflow&page=1", headers=H).get_json()
        whole = cl.get(f"/api/docs/{doc_id}/preview?layout=reflow&page=1&all=1", headers=H).get_json()
        assert prev["sheets"] is None and [x["n"] for x in whole["sheets"]] == list(range(1, whole["pages"] + 1)) and whole["sheets"][0]["blocks"] == prev["blocks"] and whole["sheets"][0]["w"] > 0
        assert [b["type"] for b in prev["blocks"]] == ["section", "para", "para", "para"], prev["blocks"]
        assert prev["unreviewed"] == 7
        md = cl.post(f"/api/docs/{doc_id}/export", headers=H, json={"format": "md", "layout": "reflow"}).get_data(as_text=True)
        assert "## March 14 - Seed trial, bed 3" in md
        assert "Sowed 24 rows of the heirloom beans, spacing about 6 inches apart. Soil was still cold; covered with straw." in md
        assert "<mark>Mrs. Allbright says frost is likely</mark> until the first week of April." in md
        txt = cl.post(f"/api/docs/{doc_id}/export", headers=H, json={"format": "txt", "layout": "lines", "mark": False}).get_data(as_text=True)
        assert "spacing about 6 inches apart.\nSoil was still cold; covered with straw.\n" in txt and "[?]" not in txt
        import docx
        r = cl.post(f"/api/docs/{doc_id}/export", headers=H, json={"format": "docx", "layout": "reflow", "images": True})
        d = docx.Document(io.BytesIO(r.get_data()))
        assert any("spacing about 6 inches apart." in p.text for p in d.paragraphs) and len(d.inline_shapes) == 3
        import pypdfium2 as pdfium
        r = cl.post(f"/api/docs/{doc_id}/export", headers=H, json={"format": "pdf"})
        out = pdfium.PdfDocument(r.get_data())
        assert len(out) == 3
        tp = out[0].get_textpage()
        hidden = tp.get_text_range()
        assert "spacing about 6 inches apart." in hidden and "long-handled hoe" in hidden, hidden
        # the hidden text sits on its written line: the first line's box in the PDF matches the measured box
        w_pt, h_pt = out[0].get_size()
        l, b, r_, t = tp.get_rect(0) if tp.count_rects() else (0, 0, 0, 0)
        box = p1["lines"][0]
        assert abs((h_pt - t) / h_pt * 1000 - box["top"]) < 25 and abs(l / w_pt * 1000 - box["left"]) < 15 \
            and abs(r_ / w_pt * 1000 - box["right"]) < 25, ((l, b, r_, t), box)

        # re-read, pause, document settings
        cl.post(f"/api/docs/{doc_id}/pages/2/reread", headers=H)
        wait_for(lambda: get_doc(doc_id)["summary"]["ready"] == 3, "page 2 read again")
        assert get_doc(doc_id)["doc"]["pages"][1]["rev"] == 2
        cl.patch(f"/api/docs/{doc_id}", headers=H, json={"paused": True, "options": {"notes": "Albright, Thursday", "period": False}})
        cl.post(f"/api/docs/{doc_id}/pages/3/reread", headers=H)
        time.sleep(1.0)
        assert get_doc(doc_id)["doc"]["pages"][2]["state"] == "waiting", "a paused document is left alone"
        st.bodies.clear()
        cl.patch(f"/api/docs/{doc_id}", headers=H, json={"paused": False})
        wait_for(lambda: get_doc(doc_id)["summary"]["ready"] == 3, "page 3 after resume")
        heads = read_heads(st)
        assert len(heads) == 2 and all("a page of a document, handwritten or printed" in t and "Notes from the editor about this document (follow them where they apply): Albright, Thursday" in t for t in heads), "the document's notes reach the prompt"
        assert not any("early modern Spanish" in t for t in heads), "the period rules can be switched off for a document"
        cl.patch(f"/api/docs/{doc_id}", headers=H, json={"options": {"period": True, "abbrev": "keep"}})
        assert "do not expand them" in schemas.doc_context(get_doc(doc_id)["doc"]["options"])
        r2 = cl.post("/api/docs", headers=H, data={"files": [(io.BytesIO(as_bytes(img, "PNG")), "second.png")]}, content_type="multipart/form-data")
        o2 = get_doc(r2.get_json()["doc"]["id"])["doc"]["options"]
        assert o2["period"] is True and o2["abbrev"] == "keep" and o2["hints"] == "" and o2["notes"] == "", o2
        cl.delete(f"/api/docs/{r2.get_json()['doc']['id']}", headers=H)

        # structure: edit it, lock a section, have the model rewrite the rest around it
        secs = get_doc(doc_id)["doc"]["outline"]["sections"]
        assert [(x["page"], x["line"], x["level"]) for x in secs] == [(1, 1, 1), (2, 1, 1), (3, 1, 1)] and not any(x["locked"] for x in secs)
        secs[1].update(title="Segunda parte, de mi mano", level=2, locked=True, by="user")
        secs.append({"title": "Sobre la helada", "level": 3, "page": 1, "line": 5, "locked": True, "by": "user"})
        secs.append({"title": "Una mas", "level": 2, "page": 3, "line": 4, "locked": False, "by": "user"})
        saved = cl.put(f"/api/docs/{doc_id}/outline", headers=H, json={"sections": secs}).get_json()["doc"]["outline"]["sections"]
        assert [(x["page"], x["line"]) for x in saved] == [(1, 1), (1, 5), (2, 1), (3, 1), (3, 4)]
        st.bodies.clear()
        cl.post(f"/api/docs/{doc_id}/outline/build", headers=H)
        after = wait_for(lambda: (lambda d: d["doc"]["outline"] if d["summary"]["outline"] == "ready" and st.bodies else None)(get_doc(doc_id)), "the rewrite")["sections"]
        asked = [b for b in st.bodies if "Work out the structure" in json.dumps(b)]         # (titles in doubt are looked at on their pages afterwards)
        sent = asked[-1]["messages"][-1]["content"][-1]["text"]
        assert "LOCKED SECTIONS" in sent and "2.1 level 2: Segunda parte, de mi mano" in sent and "1.5 level 3: Sobre la helada" in sent, sent[:400]
        assert "image_url" not in json.dumps(asked[-1]), "the structure pass reads the text, not the images"
        assert "March 14 - Seed trial, bed 3   [heading]" in sent, "lines set as headings are marked for it"
        looked = [b for b in st.bodies if "one of its entries is said to begin on this page" in json.dumps(b)]
        assert looked and all("image_url" in json.dumps(b) for b in looked), "a title in doubt is checked against the picture of its page"
        kept = {(x["page"], x["line"]): x for x in after}
        assert kept[(2, 1)]["title"] == "Segunda parte, de mi mano" and kept[(2, 1)]["level"] == 2 and kept[(2, 1)]["locked"]
        assert kept[(1, 5)]["title"] == "Sobre la helada" and kept[(1, 5)]["locked"]
        assert (3, 4) not in kept and kept[(1, 1)]["by"] == "model", "what was not locked is the model's to rewrite"
        assert kept[(2, 1)]["id"] == saved[2]["id"], "a locked section keeps its identity"
        # adding only: every section there is stays, unlocked ones too, and the padlocks are as they were
        now = get_doc(doc_id)["doc"]["outline"]["sections"]
        now.append({"title": "Solo mia", "level": 2, "page": 3, "line": 4, "locked": False, "by": "user"})
        now = cl.put(f"/api/docs/{doc_id}/outline", headers=H, json={"sections": now}).get_json()["doc"]["outline"]["sections"]
        st.bodies.clear()
        cl.post(f"/api/docs/{doc_id}/outline/build", headers=H, json={"keep": True})
        added = wait_for(lambda: (lambda d: d["doc"]["outline"] if d["summary"]["outline"] == "ready" and st.bodies else None)(get_doc(doc_id)), "the adding run")
        assert "3.4 level 2: Solo mia" in [b for b in st.bodies if "Work out the structure" in json.dumps(b)][-1]["messages"][-1]["content"][-1]["text"] and not added.get("keep")
        got = {(x["page"], x["line"]): x for x in added["sections"]}
        assert all((x["page"], x["line"]) in got and got[(x["page"], x["line"])]["title"] == x["title"] and bool(got[(x["page"], x["line"])]["locked"]) == bool(x["locked"]) for x in now), added["sections"]
        cl.put(f"/api/docs/{doc_id}/outline", headers=H, json={"sections": [x for x in added["sections"] if (x["page"], x["line"]) != (3, 4)]})
        # "Add summaries" puts each section's situations under it (one call a section), replacing the summaries
        # it made before; the grouping into parts is checked with the structure's own tests (this document is short)
        from app import outline as _ol
        short_min, _ol.SCENE_MIN = _ol.SCENE_MIN, 40
        before = len(get_doc(doc_id)["doc"]["outline"]["sections"])
        for _ in range(2):
            st.scene_calls = []
            cl.post(f"/api/docs/{doc_id}/outline/build", headers=H, json={"scenes": True})
            wait_for(lambda: (lambda d: d["summary"]["outline"] == "ready" and not d["doc"]["outline"].get("scenes") and getattr(st, "scene_calls", None))(get_doc(doc_id)), "the summaries")
        after = get_doc(doc_id)["doc"]["outline"]["sections"]
        made = [x for x in after if x.get("kind") == "scene"]
        assert len(after) - before == len(made) and (not made or all(x["title"] in ("The beans are sown", "Frost is expected") for x in made)), (before, len(after), made[:3])
        _ol.SCENE_MIN = short_min
        assert made and {x["level"] for x in made} <= {2, 3} and any(x["title"] == "The beans are sown" for x in made) and len(st.scene_calls) >= 1, made[:4]
        cl.put(f"/api/docs/{doc_id}/outline", headers=H, json={"sections": [x for x in after if x.get("kind") != "scene"]})

        md = cl.post(f"/api/docs/{doc_id}/export", headers=H, json={"format": "md", "layout": "reflow"}).get_data(as_text=True)
        assert "#### Sobre la helada\n\n<mark>Mrs. Allbright says frost is likely</mark>" in md, md[:600]
        early = cl.post("/api/docs", headers=H, data={"files": [(io.BytesIO(as_bytes(img, "PNG")), "early.png")]}, content_type="multipart/form-data").get_json()["doc"]["id"]
        cl.patch(f"/api/docs/{early}", headers=H, json={"paused": True})
        time.sleep(0.3)
        if not any(p["lines"] for p in get_doc(early)["doc"]["pages"]):
            assert cl.post(f"/api/docs/{early}/outline/build", headers=H).status_code == 400, "no structure before any page is read"
        cl.delete(f"/api/docs/{early}", headers=H)

        assert cl.patch(f"/api/docs/{doc_id}/pages/1", headers=H, json={"checked": True}).get_json()["summary"]["checked"] == 1
        app.doc_id = doc_id
        ok("app: library without setup, import, both passes, measured boxes, speed, decisions with history, exports, structure with locks")
        test_sharing(app, cl, H, doc_id)
        assert cl.delete(f"/api/docs/{doc_id}", headers=H).get_json()["ok"]
        assert cl.get(f"/api/docs/{doc_id}", headers=H).status_code == 404
    finally:
        app.engine.shutdown()
        srv.shutdown()


def test_sharing(app_a, a, HA, doc_id):
    """Ana shares a document, Beatriz reviews her copy, both keep working, and the file goes back: each side
    ends with both people's changes and one history."""
    from app.settings import Settings
    from app.store import Store
    home_b = tempfile.mkdtemp(prefix="traslado-b-")
    set_b = Settings(os.path.join(home_b, "settings.json"))
    set_b.update({"user_name": "Beatriz", "backend": {"mode": "remote", "url": "http://127.0.0.1:9"}})
    app_b = create_app(set_b, Store(os.path.join(home_b, "docs")))
    b, HB = app_b.test_client(), {"X-Traslado-Token": app_b.token}
    share = lambda cl, H, i: cl.post(f"/api/docs/{i}/export", headers=H, json={"format": "traslado"})
    send = lambda cl, H, data, name="Garden notebook.traslado": cl.post("/api/docs", headers=H, data={"files": [(io.BytesIO(data), name)]},
                                                                         content_type="multipart/form-data")
    # bookmarks: a name on a page; with no name it is "Page N"; they travel in the file and merge like other changes
    assert a.post(f"/api/docs/{doc_id}/pages/3/bookmark", headers=HA, json={}).get_json()["doc"]["pages"][2]["bookmark"] == "Page 3"
    assert a.post(f"/api/docs/{doc_id}/pages/3/bookmark", headers=HA, json={"name": "  La  helada "}).get_json()["doc"]["pages"][2]["bookmark"] == "La helada"
    assert a.post(f"/api/docs/{doc_id}/pages/1/bookmark", headers=HA, json={"name": "Quitar"}).get_json()["doc"]["pages"][0]["bookmark"] == "Quitar"
    assert a.post(f"/api/docs/{doc_id}/pages/1/bookmark", headers=HA, json={"on": False}).get_json()["doc"]["pages"][0].get("bookmark") == ""
    # one bookmark on several pages at once (the pages selected), and off them again; with no name each is its own "Page N"
    pp = a.post(f"/api/docs/{doc_id}/pages/1/bookmark", headers=HA, json={"name": "Juntas", "pages": [1, 2, 99]}).get_json()["doc"]["pages"]
    assert pp[0]["bookmark"] == "Juntas" and pp[1]["bookmark"] == "Juntas" and pp[2]["bookmark"] == "La helada"
    pp = a.post(f"/api/docs/{doc_id}/pages/1/bookmark", headers=HA, json={"pages": [1, 2]}).get_json()["doc"]["pages"]
    assert pp[0]["bookmark"] == "Page 1" and pp[1]["bookmark"] == "Page 2"
    pp = a.post(f"/api/docs/{doc_id}/pages/1/bookmark", headers=HA, json={"on": False, "pages": [1, 2]}).get_json()["doc"]["pages"]
    assert not pp[0].get("bookmark") and not pp[1].get("bookmark") and pp[2]["bookmark"] == "La helada"
    assert a.post(f"/api/docs/{doc_id}/pages/1/bookmark", headers=HA, json={"pages": ["x"]}).status_code == 400
    r = share(a, HA, doc_id)
    assert "Garden notebook.traslado" in r.headers["Content-Disposition"]
    file_1 = r.get_data()
    r = send(b, HB, file_1).get_json()
    assert r["shared"] and "opened, shared by Ana" in r["messages"][0], r
    bid = r["doc"]["id"]
    db = b.get(f"/api/docs/{bid}", headers=HB).get_json()["doc"]
    da = a.get(f"/api/docs/{doc_id}", headers=HA).get_json()["doc"]
    assert db["uid"] == da["uid"] and bid != doc_id
    assert [[(l["text"], l["status"]) for l in p["lines"]] for p in db["pages"]] == [[(l["text"], l["status"]) for l in p["lines"]] for p in da["pages"]]
    assert [s["title"] for s in db["outline"]["sections"]] == [s["title"] for s in da["outline"]["sections"]]
    assert b.get(f"/api/docs/{bid}/pages/2/image?t={app_b.token}").mimetype == "image/jpeg", "the scans travel with the file"
    assert [p.get("bookmark") or "" for p in db["pages"]][:3] == ["", "", "La helada"], "bookmarks travel with the file"
    b.post(f"/api/docs/{bid}/pages/2/bookmark", headers=HB, json={"name": "El cordel"})
    # Beatriz reviews: a line on page 1, a line on page 2, marks page 2 checked, renames a section
    b.post(f"/api/docs/{bid}/pages/1/lines/5", headers=HB, json={"action": "edit", "text": "Mrs. Albright says frost is likely"})
    b.post(f"/api/docs/{bid}/pages/2/lines/3", headers=HB, json={"action": "accept"})
    b.patch(f"/api/docs/{bid}/pages/2", headers=HB, json={"checked": True})
    # meanwhile Ana changes another line, and the same line 5 earlier than Beatriz does not happen: hers is later
    time.sleep(0.01)
    a.post(f"/api/docs/{doc_id}/pages/3/lines/7", headers=HA, json={"action": "keep"})
    a.post(f"/api/docs/{doc_id}/pages/1/lines/3", headers=HA, json={"action": "edit", "text": "spacing about six inches apart."})
    file_2 = share(b, HB, bid).get_data()
    r = send(a, HA, file_2).get_json()
    assert "merged" in r["messages"][0] and "Beatriz" in r["messages"][0] and r["doc"]["id"] == doc_id, r
    da = a.get(f"/api/docs/{doc_id}", headers=HA).get_json()["doc"]
    assert [p.get("bookmark") or "" for p in da["pages"]][:3] == ["", "El cordel", "La helada"], "a bookmark made on the other side comes back"
    line = lambda d, p, l: (d["pages"][p - 1]["lines"][l - 1]["text"], d["pages"][p - 1]["lines"][l - 1]["status"])
    assert line(da, 1, 5) == ("Mrs. Albright says frost is likely", "edited"), "her change arrives"
    assert line(da, 2, 3) == ("spacing about 6 inches apart.", "fixed") and da["pages"][1]["checked"] is True
    assert line(da, 3, 7)[1] == "kept" and line(da, 1, 3) == ("spacing about six inches apart.", "edited"), "and the local ones stay"
    assert len(a.get("/api/docs", headers=HA).get_json()["docs"]) == 1, "merged into the same document, not added as a second one"
    full = a.get(f"/api/docs/{doc_id}/history", headers=HA).get_json()["history"]
    assert {"Ana", "Beatriz"} <= {e["who"] for e in full} and len({e["id"] for e in full}) == len(full)
    assert [e["kind"] for e in full if e["kind"] in ("shared", "opened", "merge")] == ["shared", "opened", "shared", "merge"]
    assert "nothing new" in send(a, HA, file_2).get_json()["messages"][0], "opening the same file twice changes nothing"
    # and back again: Beatriz gets Ana's changes, and both copies now say the same thing
    r = send(b, HB, share(a, HA, doc_id).get_data()).get_json()
    assert "merged" in r["messages"][0] and "Ana" in r["messages"][0]
    db = b.get(f"/api/docs/{bid}", headers=HB).get_json()["doc"]
    da = a.get(f"/api/docs/{doc_id}", headers=HA).get_json()["doc"]
    same = lambda d: [[(l["text"], l["status"]) for l in p["lines"]] + [p["checked"]] for p in d["pages"]]
    assert same(da) == same(db)
    # a line's earlier text can be put back from its history
    was = [e for e in full if e["page"] == 1 and e["line"] == 3 and e["kind"] == "line"][0]["data"]["text"]
    a.post(f"/api/docs/{doc_id}/pages/1/lines/3", headers=HA, json={"action": "restore", "text": was})
    assert line(a.get(f"/api/docs/{doc_id}", headers=HA).get_json()["doc"], 1, 3)[0] == was
    # files that are not what they claim
    assert send(a, HA, b"PK\x03\x04 not a zip").status_code == 400
    import zipfile
    evil = io.BytesIO()
    with zipfile.ZipFile(evil, "w") as z:
        z.writestr("manifest.json", json.dumps({"format": "traslado-document", "version": 1}))
        z.writestr("doc.json", json.dumps({"uid": "u", "name": "x", "pages": [{"state": "ready", "lines": [{"text": "a"}]}]}))
        z.writestr("../../escape.txt", "x")
    r = send(a, HA, evil.getvalue())
    assert r.status_code == 400 and "image of page 1 is missing" in r.get_json()["error"]
    assert not os.path.exists(os.path.join(os.path.dirname(os.environ["TRASLADO_HOME"]), "escape.txt"))
    ok("sharing: a document goes back and forth, both sides keep every change and one history; bad files are refused")

    # -- the export with its source data: a Traslado file that also carries the export itself
    import zipfile
    r = a.post(f"/api/docs/{doc_id}/export", headers=HA, json={"format": "md", "source": True})
    assert r.headers["Content-Disposition"].count(".traslado"), r.headers
    z = zipfile.ZipFile(io.BytesIO(r.get_data()))
    assert "doc.json" in z.namelist() and any(x.startswith("export/") and x.endswith(".md") for x in z.namelist()), z.namelist()
    assert send(b, HB, r.get_data()).get_json()["shared"], "a file with an export inside still opens"

    # -- several lines at once (accept all), and putting them back exactly (undo)
    d = a.get(f"/api/docs/{doc_id}", headers=HA).get_json()["doc"]
    pg = next(p for p in d["pages"] if len(p["lines"]) >= 2)
    n, was = pg["n"], [(l["id"], l["text"], l["status"]) for l in pg["lines"][:2]]
    lines = lambda: {l["id"]: l for l in a.get(f"/api/docs/{doc_id}", headers=HA).get_json()["doc"]["pages"][n - 1]["lines"]}
    post = lambda body: a.post(f"/api/docs/{doc_id}/pages/{n}/lines", headers=HA, json=body)
    assert post({"rid": pg.get("rid") or "", "changes": [{"id": i, "action": "edit", "text": f"cambio {i}"} for i, _t, _s in was]}).status_code == 200
    assert all(lines()[i]["text"] == f"cambio {i}" and lines()[i]["status"] == "edited" for i, _t, _s in was)
    assert post({"rid": "another-reading", "changes": [{"id": was[0][0], "action": "keep"}]}).status_code == 409, "a step for an older reading is refused"
    assert post({"changes": [{"id": was[0][0], "action": "keep"}, {"id": 99999, "action": "keep"}]}).status_code == 409
    assert lines()[was[0][0]]["text"] == f"cambio {was[0][0]}", "all or nothing"
    assert post({"changes": [{"id": i, "action": "set", "text": t, "status": s} for i, t, s in was]}).status_code == 200
    assert all((lines()[i]["text"], lines()[i]["status"]) == (t, s) for i, t, s in was), "undo puts text and status back exactly"
    assert post({"changes": [{"id": was[0][0], "action": "set", "text": "x", "status": "nonsense"}]}).status_code == 200
    assert lines()[was[0][0]]["text"] == was[0][1], "an unknown status changes nothing"

    # -- the review alone, again: the check pass without a new transcription; decided lines keep their text
    assert a.post(f"/api/docs/{doc_id}/recheck", headers=HA, json={"pages": []}).status_code == 400
    keep_id = was[0][0]
    post({"changes": [{"id": keep_id, "action": "edit", "text": "decidido a mano"}]})
    rev = a.get(f"/api/docs/{doc_id}", headers=HA).get_json()["doc"]["pages"][n - 1].get("rid")
    r = a.post(f"/api/docs/{doc_id}/recheck", headers=HA, json={"pages": [n]}).get_json()
    pgn = r["doc"]["pages"][n - 1]
    assert r["rechecked"] == [n] and len(pgn["lines"]) == len(pg["lines"]) and pgn.get("rid") == rev, r.get("rechecked")
    wait_for(lambda: a.get(f"/api/docs/{doc_id}", headers=HA).get_json()["doc"]["pages"][n - 1]["state"] == "ready", "the review to be done again", 60)
    assert lines()[keep_id]["text"] == "decidido a mano" and lines()[keep_id]["status"] == "edited", "a line decided by hand keeps its text"
    post({"changes": [{"id": keep_id, "action": "set", "text": was[0][1], "status": was[0][2]}]})

    # -- lines taken off a page and put back (undo); a page of nothing but [unclear] is a page with no writing
    from app.pipeline import all_unclear
    assert all_unclear([{"text": "[unclear]"}, {"text": "[Unclear] . [unclear]"}]) and not all_unclear([{"text": "[unclear]"}, {"text": "Año de 1790"}])
    full = a.get(f"/api/docs/{doc_id}", headers=HA).get_json()["doc"]["pages"][n - 1]["lines"]
    gone = [full[0], full[1]]
    r = a.post(f"/api/docs/{doc_id}/pages/{n}/lines/remove", headers=HA, json={"ids": [x["id"] for x in gone]})
    now = r.get_json()["doc"]["pages"][n - 1]["lines"]
    assert r.status_code == 200 and [x["id"] for x in now] == [x["id"] for x in full[2:]]
    assert a.post(f"/api/docs/{doc_id}/pages/{n}/lines/remove", headers=HA, json={"ids": [gone[0]["id"]]}).status_code == 409
    packed = a.post(f"/api/docs/{doc_id}/export", headers=HA, json={"format": "traslado"}).get_data()
    got_b = send(b, HB, packed).get_json()
    b_lines = b.get(f"/api/docs/{got_b['doc']['id']}", headers=HB).get_json()["doc"]["pages"][n - 1]["lines"]
    assert [x["id"] for x in b_lines] == [x["id"] for x in full[2:]], "the removal travels in a shared file"
    r = a.post(f"/api/docs/{doc_id}/pages/{n}/lines/insert", headers=HA, json={"items": [{"at": 0, "line": gone[0]}, {"at": 1, "line": gone[1]}]})
    back = r.get_json()["doc"]["pages"][n - 1]["lines"]
    assert [(x["id"], x["text"], x["status"]) for x in back] == [(x["id"], x["text"], x["status"]) for x in full], "put back exactly"
    assert len(a.post(f"/api/docs/{doc_id}/pages/{n}/lines/insert", headers=HA, json={"items": [{"at": 0, "line": gone[0]}]}).get_json()["doc"]["pages"][n - 1]["lines"]) == len(full), "never twice"

    # -- layout: a new paragraph, an indentation, a line broken in two; indentation found from the lines' boxes
    from app.pipeline import indent_from_boxes
    mk = lambda left, right=950, role="text": {"role": role, "box_ok": True, "left": left, "right": right, "top": 0, "bottom": 10}
    found = indent_from_boxes([mk(100), mk(180), mk(102), mk(98), mk(300, 700), mk(101), mk(160, 950, "heading"), mk(99, 400)])
    assert [(x["role"], x.get("indent", 0)) for x in found] == [("text", 0), ("para", 1), ("text", 0), ("text", 0), ("text", 0), ("text", 0), ("heading", 0), ("text", 0)], found
    L = lambda: a.get(f"/api/docs/{doc_id}", headers=HA).get_json()["doc"]["pages"][n - 1]["lines"]
    tgt = L()[2]
    a.post(f"/api/docs/{doc_id}/pages/{n}/lines/{tgt['id']}", headers=HA, json={"action": "format", "role": "para", "indent": 2})
    got = next(x for x in L() if x["id"] == tgt["id"])
    assert got["role"] == "para" and got["indent"] == 2 and got["text"] == tgt["text"] and got["status"] == tgt["status"]
    txt = exporter.to_text(a.get(f"/api/docs/{doc_id}", headers=HA).get_json()["doc"], "reflow", False)
    assert ("\n        " + tgt["text"].split()[0]) in txt, "the indentation is written in the plain text export"
    words = tgt["text"].split(); cut = len(words) // 2
    r = a.post(f"/api/docs/{doc_id}/pages/{n}/lines/{tgt['id']}/split", headers=HA, json={"left": " ".join(words[:cut]), "right": " ".join(words[cut:])}).get_json()
    after = r["doc"]["pages"][n - 1]["lines"]; k = [x["id"] for x in after].index(tgt["id"])
    assert after[k]["text"] == " ".join(words[:cut]) and after[k + 1]["id"] == r["made"] and after[k + 1]["text"] == " ".join(words[cut:]) and after[k + 1]["role"] == "para"
    assert a.post(f"/api/docs/{doc_id}/pages/{n}/lines/{tgt['id']}/split", headers=HA, json={"left": "", "right": "x"}).status_code == 409
    a.post(f"/api/docs/{doc_id}/pages/{n}/lines/remove", headers=HA, json={"ids": [r["made"]]})
    a.post(f"/api/docs/{doc_id}/pages/{n}/lines", headers=HA, json={"changes": [{"id": tgt["id"], "action": "set", "text": tgt["text"], "status": tgt["status"], "role": tgt["role"], "indent": 0}]})
    assert [(x["id"], x["text"], x["role"], x.get("indent") or 0) for x in L()] == [(x["id"], x["text"], x["role"], 0) for x in full], "joined and put back as it was"

    # -- marginal notes: found from the boxes, kept out of the running text, written as footnotes
    from app.pipeline import margin_from_boxes
    mg = margin_from_boxes([mk(200, 900), mk(205, 905), mk(60, 180), mk(198, 902), mk(210, 600), mk(915, 990), mk(201, 899), mk(400, 520)])
    assert [x["role"] for x in mg] == ["text", "text", "margin", "text", "text", "margin", "text", "text"], [x["role"] for x in mg]
    # a single word left alone on the last line of a paragraph is no note: it begins where the text's lines begin,
    # whatever the model called it, also on a page of two columns; a note the model saw beside the column stays one
    def mk2(l, r, role="text"):
        return dict(mk(l, r), role=role)
    two = [mk2(15, 470), mk2(20, 472), mk2(15, 468), mk2(15, 40, "margin"), mk2(15, 471), mk2(490, 945), mk2(495, 947), mk2(490, 946), mk2(490, 515, "margin"), mk2(490, 944), mk2(15, 22), mk2(955, 995, "margin")]
    assert [x["role"] for x in margin_from_boxes(two)] == ["text"] * 11 + ["margin"], [x["role"] for x in two]
    note = L()[3]
    a.post(f"/api/docs/{doc_id}/pages/{n}/lines/{note['id']}", headers=HA, json={"action": "format", "role": "margin"})
    d_now = a.get(f"/api/docs/{doc_id}", headers=HA).get_json()["doc"]
    anchors = exporter.note_anchors(d_now["pages"][n - 1]["lines"])
    assert anchors[note["id"]] in (L()[2]["id"], L()[4]["id"]), anchors
    md, tx = exporter.to_markdown(d_now, "reflow", False), exporter.to_text(d_now, "lines", False)
    assert "[^1]" in md and f"[^1]: {note['text']}" in md, "a footnote in Markdown"
    assert "[1]" in tx and f"[1] {note['text']}" in tx
    assert exporter.to_docx(d_now, app_a.store, "reflow", True, False, False)[:2] == b"PK"
    a.post(f"/api/docs/{doc_id}/pages/{n}/lines/{note['id']}", headers=HA, json={"action": "format", "role": note["role"]})
    # several lines made a note together are one note; a note from a marked area cleans the transcription of itself
    three = L()[1:4]
    post({"changes": [{"id": x["id"], "action": "format", "role": "margin", "grp": "g1"} for x in three]})
    d_now = a.get(f"/api/docs/{doc_id}", headers=HA).get_json()["doc"]
    groups = exporter.note_groups(d_now["pages"][n - 1]["lines"])
    assert len(groups) == 1 and [x["id"] for x in groups[0]] == [x["id"] for x in three]
    md = exporter.to_markdown(d_now, "reflow", False)
    assert md.count("[^1]: ") == 1 and three[0]["text"].split()[0] in md.split("[^1]: ")[1].split("\n")[0] and three[2]["text"].split()[-1] in md.split("[^1]: ")[1].split("\n")[0]
    post({"changes": [{"id": x["id"], "action": "format", "role": x["role"]} for x in three]})
    base = L()
    tgt2 = next(x for x in base if x.get("top") is not None)
    box = {"x0": max(0, tgt2["left"] - 5), "y0": max(0, tgt2["top"] - 3), "x1": min(1000, tgt2["left"] + 120), "y1": min(1000, tgt2["bottom"] + 3)}
    r = a.post(f"/api/docs/{doc_id}/pages/{n}/region/apply", headers=HA, json={"box": box, "clean": True, "removed": [],
               "lines": [{"text": "nota al margen", "role": "margin"}, {"text": "de dos renglones", "role": "margin"}]}).get_json()
    pg2 = r["doc"]["pages"][n - 1]
    assert r["again"] is True and pg2["state"] == "waiting" and [x["text"] for x in pg2["lines"]] == ["nota al margen", "de dos renglones"] and all(x["pin"] for x in pg2["lines"])
    assert any(m["x0"] == box["x0"] and m["by"] == "user" for m in pg2["masks"]), "the note's area is masked"
    wait_for(lambda: a.get(f"/api/docs/{doc_id}", headers=HA).get_json()["doc"]["pages"][n - 1]["state"] == "ready", "the page to be transcribed again without the note", 60)
    after = L()
    kept = [x for x in after if x.get("pin")]
    assert [x["text"] for x in kept] == ["nota al margen", "de dos renglones"] and len(after) > 2 and len({x["id"] for x in after}) == len(after), "the note outlives the new transcription"
    assert len(exporter.note_groups(after)) == 1


def test_region_and_notes():
    """Reading a marked part of a page again, a note for the model on one page, and the saved notes."""
    from app import package
    srv, st, url = mock_llm.start()
    app = create_app()
    app.engine.start()
    cl = app.test_client()
    H = {"X-Traslado-Token": app.token}
    try:
        assert cl.post("/api/backend/test", headers=H, json={"mode": "remote", "url": url + "/v1"}).get_json()["ok"]
        s = cl.get("/api/state", headers=H).get_json()
        assert s["detector"] is True and s["advanced"]["confirm_boxes"] is True and s["saved_notes"] == []
        r = cl.post("/api/docs", headers=H, data={"files": [(io.BytesIO(as_bytes(page_image(), "PNG")), "Carta.png")]},
                    content_type="multipart/form-data")
        doc_id = r.get_json()["doc"]["id"]
        get_doc = lambda: cl.get(f"/api/docs/{doc_id}", headers=H).get_json()
        doc = wait_for(lambda: (lambda d: d["doc"] if d["summary"]["ready"] == 1 else None)(get_doc()), "the page to be read")
        p = doc["pages"][0]
        assert p["boxes"] == "image" and p["boxv"] == 2 and all(ln["box_ok"] and ln["left"] is not None for ln in p["lines"])
        assert st.confirms == 0, "a page whose lines and boxes clearly match costs no extra call"
        third, fourth = p["lines"][2], p["lines"][3]

        # the line positions alone can be found again: no model call, the text untouched
        page_calls = lambda: sum(1 for b in st.bodies if "image_url" in json.dumps(b) and "is said to begin on this page" not in json.dumps(b))      # calls that read the page (the structure pass, which may run meanwhile, sends the page only to check a title)
        calls = page_calls()
        app.store.mutate(doc_id, lambda d: [ln.update(top=5, bottom=9, left=1, right=2, box_ok=False) for ln in d["pages"][0]["lines"]])
        r = cl.post(f"/api/docs/{doc_id}/rebox", headers=H, json={"pages": [1, 7]}).get_json()
        again = r["doc"]["pages"][0]["lines"]
        assert r["reboxed"] == {"1": 8} and [ln["top"] for ln in again] == [ln["top"] for ln in p["lines"]] and all(ln["box_ok"] for ln in again) and page_calls() == calls
        assert [ln["text"] for ln in again] == [ln["text"] for ln in p["lines"]]
        # a note for the model on this page, kept in a list for other pages
        note = "The hand writes long s; names of nuns are abbreviated."
        r = cl.patch(f"/api/docs/{doc_id}/pages/1", headers=H, json={"note": note}).get_json()
        assert r["doc"]["pages"][0]["note"] == note and r["doc"]["pages"][0]["checked"] is False
        s = cl.post("/api/settings", headers=H, json={"saved_notes": [note, note, "  ", "Second  note"]}).get_json()
        assert s["saved_notes"] == [{"name": "THWL", "text": note}, {"name": "SN", "text": "Second note"}], s["saved_notes"]      # bare texts get a name from their first letters; one of a name
        s = cl.post("/api/settings", headers=H, json={"saved_notes": [{"name": "ls", "text": note}, {"name": "LS", "text": "other"}, {"name": "marg", "text": "Second  note"}]}).get_json()
        assert s["saved_notes"] == [{"name": "ls", "text": note}, {"name": "marg", "text": "Second note"}]
        s = cl.post("/api/settings", headers=H, json={"saved_notes": [{"name": "ls", "title": " Long  s ", "text": note}]}).get_json()
        assert s["saved_notes"] == [{"name": "ls", "text": note, "title": "Long s"}]
        r = cl.patch(f"/api/docs/{doc_id}/pages/1", headers=H, json={"parts": [{"name": "marg", "text": "Second note"}, {"name": "x", "text": ""}]}).get_json()
        assert r["doc"]["pages"][0]["parts"] == [{"name": "marg", "text": "Second note"}]
        assert cl.post("/api/notes/name", headers=H, json={"text": "long s everywhere"}).get_json() == {"abbr": "LSE", "name": "Long s everywhere"} and cl.post("/api/notes/name", headers=H, json={"text": " "}).status_code == 400
        cl.patch(f"/api/docs/{doc_id}/pages/1", headers=H, json={"parts": []})

        # mark an area over lines 3 and 4: it is read on its own, with the note, and nothing changes yet
        box = {"x0": 60, "y0": third["top"] - 8, "x1": 900, "y1": fourth["bottom"] + 8}
        assert cl.post(f"/api/docs/{doc_id}/pages/1/region", headers=H, json={"box": {"x0": 1, "y0": 1, "x1": 5, "y1": 3}}).status_code == 400
        r = cl.post(f"/api/docs/{doc_id}/pages/1/region", headers=H, json={"box": box, "note": "Read the date carefully."})
        got = r.get_json()
        assert r.status_code == 200 and [ln["text"] for ln in got["lines"]] == ["con licencia de los superiores", "en Madrid, año de 1689"], got
        assert got["removed"] == [third["id"], fourth["id"]], got
        assert len(st.regions) == 1 and "Read the date carefully." in st.regions[0] and "early modern Spanish" in st.regions[0]
        for ln in got["lines"]:
            assert box["y0"] <= ln["top"] < ln["bottom"] <= box["y1"] and box["x0"] <= ln["left"] < ln["right"] <= box["x1"], ln
        assert [ln["id"] for ln in get_doc()["doc"]["pages"][0]["lines"]] == list(range(1, 9))

        # put it on the page: the two old lines go, the new ones take their place, the rest keep their ids
        r = cl.post(f"/api/docs/{doc_id}/pages/1/region/apply", headers=H, json={"box": got["box"], "lines": got["lines"], "removed": got["removed"]})
        doc = r.get_json()["doc"]
        lines = doc["pages"][0]["lines"]
        assert [ln["id"] for ln in lines] == [1, 2, 9, 10, 5, 6, 7, 8] and lines[2]["text"] == "con licencia de los superiores"
        hist = cl.get(f"/api/docs/{doc_id}/history", headers=H).get_json()["history"]
        ev = next(e for e in hist if e["kind"] == "region")
        assert ev["who"] and ev["data"]["removed"] == [3, 4] and third["text"] in ev["data"]["from"]
        assert any(e["kind"] == "note" for e in hist)

        # the page without its note: a second reading of the page carries the note to the model
        st.bodies.clear()
        cl.post(f"/api/docs/{doc_id}/pages/1/reread", headers=H)
        wait_for(lambda: get_doc()["summary"]["ready"] == 1 and len(get_doc()["doc"]["pages"][0]["lines"]) == 8, "the page to be read again")
        heads = read_heads(st)
        assert len(heads) == 2 and all(note in t for t in heads), "the page's note goes with both passes"

        # a colleague's copy made before the region was applied takes it in on merge, once
        full = app.store.get(doc_id)
        mine = package.clean_document(json.loads(json.dumps(full)))
        assert mine["pages"][0]["note"] == note and mine["pages"][0]["boxv"] == 2
        base = {"uid": "u1", "name": "x", "pages": [{"n": 1, "rev": 1, "rid": "r", "state": "ready",
                "lines": [{"id": k, "text": f"l{k}", "draft": f"l{k}", "top": k * 100, "bottom": k * 100 + 50} for k in range(1, 6)]}], "history": []}
        a_copy, b_copy = package.clean_document(json.loads(json.dumps(base))), package.clean_document(json.loads(json.dumps(base)))
        from app.pipeline import replace_region
        from app.store import new_event
        fresh = replace_region(a_copy["pages"][0], [2, 3], [{"text": "nuevo", "draft": "nuevo", "status": "ok", "role": "text", "top": 200, "bottom": 350, "left": 0, "right": 900}])
        fresh = [dict(x) for x in fresh]
        e = new_event("Ana", "region", page=1, rev=1, data={"lines": fresh, "removed": [2, 3], "box": {"x0": 0, "y0": 190, "x1": 900, "y1": 360}, "rid": "r"})
        a_copy["pages"][0]["regions"] = [e["id"]]
        a_copy["history"].append(e)
        sent = package.clean_document(json.loads(json.dumps(a_copy)))
        package.merge(b_copy, sent, "Luz")
        assert [ln["id"] for ln in b_copy["pages"][0]["lines"]] == [1, 6, 4, 5] and b_copy["pages"][0]["lines"][1]["text"] == "nuevo"
        package.merge(b_copy, sent, "Luz")
        assert [ln["id"] for ln in b_copy["pages"][0]["lines"]] == [1, 6, 4, 5], "taking the same file in twice changes nothing"
        ok("review: a marked area is read on its own and replaces its lines; page notes reach the model; both travel in shared files")
    finally:
        app.engine.shutdown()
        srv.shutdown()


def test_reread_restarts():
    """Asking for a page again, or changing its note while it is being read, gives up the call in progress and
    starts over at once; a call for another page is left alone."""
    # The stand-in model takes SLOW seconds over a call. "At once" means well inside one call's length: had the app
    # waited for the call in progress, it would have taken at least SLOW. (With a 1.2 s call and a 1 s limit this
    # check left 0.2 s of room and failed on GitHub's slower Intel Mac, though the call had been given up.)
    SLOW = 4.0
    srv, st, url = mock_llm.start(delay=SLOW)
    app = create_app()
    cl = app.test_client()
    H = {"X-Traslado-Token": app.token}
    try:
        st.delay = 0
        assert cl.post("/api/backend/test", headers=H, json={"mode": "remote", "url": url + "/v1"}).get_json()["ok"]
        st.delay = SLOW
        st.bodies.clear()
        img = page_image()
        pdf = io.BytesIO()
        img.save(pdf, "PDF", save_all=True, append_images=[img])
        doc_id = cl.post("/api/docs", headers=H, data={"files": [(io.BytesIO(pdf.getvalue()), "Dos.pdf")]}, content_type="multipart/form-data").get_json()["doc"]["id"]
        app.engine.start()
        pages = lambda: cl.get(f"/api/docs/{doc_id}", headers=H).get_json()["doc"]["pages"]
        wait_for(lambda: pages()[0]["state"] == "reading" and len(read_heads(st)) == 1, "page 1 to be with the model")
        t0 = time.time()
        r = cl.patch(f"/api/docs/{doc_id}/pages/1", headers=H, json={"note": "Nota nueva."}).get_json()
        assert r["doc"]["pages"][0]["state"] == "waiting" and r["doc"]["pages"][0]["urgent"] is True
        wait_for(lambda: len(read_heads(st)) == 2, "the reading to start over")
        assert time.time() - t0 < SLOW - 1.0, ("the call in progress was given up, not waited for", round(time.time() - t0, 2))
        assert "Nota nueva." in read_heads(st)[1] and "Nota nueva." not in read_heads(st)[0]
        # while page 2 is with the model, page 1 is asked for again: page 1 goes first, page 2 goes back in line
        wait_for(lambda: pages()[1]["state"] == "reading", "page 2 to be with the model", 40)
        before, t0 = len(read_heads(st)), time.time()
        cl.post(f"/api/docs/{doc_id}/pages/1/reread", headers=H)
        wait_for(lambda: pages()[0]["state"] == "reading", "page 1 to be with the model")
        took, second = time.time() - t0, pages()[1]["state"]
        assert took < SLOW - 1.0 and second == "waiting", (round(took, 2), second)
        wait_for(lambda: all(p["state"] == "ready" for p in pages()), "both pages to be finished", 60)
        # (page 2's first read is given up unless it had only just finished: seven or eight calls in all)
        assert len(read_heads(st)) in (7, 8) and before in (3, 4), (before, [h[:9] for h in read_heads(st)]) or "page 1 read and checked, then page 2 (read again unless its read had just finished) checked"
        assert "urgent" not in pages()[0] and len(pages()[1]["lines"]) == 8
        ok("reading again: starts at once, ahead of the page in progress, and restarts when the page's note changes")
    finally:
        app.engine.shutdown()
        srv.shutdown()


def test_live_and_cover():
    """The transcription can be watched while it is written, the page's time is reported for the progress bar,
    and a document has a cover that can be another page or a picture of one's own."""
    full = '{"lines":[{"top":60,"bottom":90,"role":"heading","text":"Vida de la \\"madre\\" Ana"},{"top":100,"bottom":130,"role":"text","text":"en el a\\u00f1o de 16'
    assert schemas.lines_so_far(full[:20]) == [] and schemas.lines_so_far(full[:62]) == ["Vida"]
    assert schemas.lines_so_far(full) == ['Vida de la "madre" Ana', "en el año de 16"]
    assert schemas.lines_so_far('{l:[{t:60,b:90,r:heading,x:"Vida de la madre"},{t:1,b:2,r:text,x:"en el a') == ["Vida de la madre", "en el a"]
    assert schemas.lines_so_far('{"l":[{"t":6,"b":9,"r":"heading","x":"Vida"},{"t":1,"b":2,"r":"te') == ["Vida"], "short keys and roles are not text"
    srv, st, url = mock_llm.start()
    app = create_app()
    cl = app.test_client()
    H = {"X-Traslado-Token": app.token}
    try:
        assert cl.post("/api/backend/test", headers=H, json={"mode": "remote", "url": url + "/v1"}).get_json()["ok"]
        st.pace = 0.02
        img = page_image()
        pdf = io.BytesIO()
        img.save(pdf, "PDF", save_all=True, append_images=[Image.new("RGB", (600, 800), "#335577")])
        doc_id = cl.post("/api/docs", headers=H, data={"files": [(io.BytesIO(pdf.getvalue()), "Vivo.pdf")]}, content_type="multipart/form-data").get_json()["doc"]["id"]
        app.engine.start()
        get = lambda: cl.get(f"/api/docs/{doc_id}", headers=H).get_json()
        part = wait_for(lambda: (lambda e: e if e.get("live") and 0 < len(e["live"]["lines"]) < 8 and e.get("step") == "read" else None)(get()["engine"]), "lines to appear while the page is read")
        assert part["live"]["page"] == 1 and part["live"]["lines"][0].startswith("March 14"[:len(part["live"]["lines"][0])]) and part["page_elapsed"] >= 0
        st.pace = 0
        wait_for(lambda: get()["summary"]["ready"] == 2, "both pages to be finished", 60)
        # the cover: page 1 by default, another page, a picture of one's own, and back
        first = cl.get(f"/api/docs/{doc_id}/cover", headers=H).data
        assert first[:2] == b"\xff\xd8" and get()["summary"]["cover"] == {"page": 1, "custom": False, "v": 0}
        r = cl.put(f"/api/docs/{doc_id}/cover", headers=H, json={"page": 2}).get_json()
        assert r["doc"]["cover"]["page"] == 2 and r["summary"]["cover"]["v"] == 1
        second = cl.get(f"/api/docs/{doc_id}/cover", headers=H).data
        assert second != first and second == cl.get(f"/api/docs/{doc_id}/pages/2/image?thumb=1", headers=H).data
        r = cl.post(f"/api/docs/{doc_id}/cover", headers=H, data={"file": (io.BytesIO(as_bytes(Image.new("RGB", (900, 500), "#AA3322"), "PNG")), "mine.png")}, content_type="multipart/form-data")
        assert r.status_code == 200 and r.get_json()["doc"]["cover"]["custom"] is True
        own = Image.open(io.BytesIO(cl.get(f"/api/docs/{doc_id}/cover", headers=H).data))
        assert own.size == (640, 356) and own.getpixel((10, 10))[0] > 150
        assert cl.post(f"/api/docs/{doc_id}/cover", headers=H, data={"file": (io.BytesIO(b"nope"), "x.png")}, content_type="multipart/form-data").status_code == 400
        assert cl.put(f"/api/docs/{doc_id}/cover", headers=H, json={"page": 99}).get_json()["doc"]["cover"] == {"page": 2, "custom": False, "v": 3}
        assert next(d for d in cl.get("/api/docs", headers=H).get_json()["docs"] if d["id"] == doc_id)["cover"]["page"] == 2
        # several pages sent back at once
        assert cl.post(f"/api/docs/{doc_id}/reread", headers=H, json={"pages": []}).status_code == 400
        r = cl.post(f"/api/docs/{doc_id}/reread", headers=H, json={"pages": [2, 1, 99, "x", 2]}).get_json()
        assert r["reread"] == [1, 2] and all(p["state"] in ("waiting", "reading") and p["lines"] == [] for p in r["doc"]["pages"])
        wait_for(lambda: get()["summary"]["ready"] == 2, "both pages to be read again", 60)
        ok("progress: the text is visible while it is written and the page's time is reported; a document's cover can be changed")
    finally:
        app.engine.shutdown()
        srv.shutdown()


def test_keywords_and_tags():
    """A list of keywords and entities built from the text, edited, used to tag pages one at a time or several
    per call, and a search by meaning."""
    from app import tags
    # dividing the work: parts of whole pages, and how many pages fit in one tagging call
    pages = [(n, "palabra " * 300) for n in range(1, 11)]                     # about 2400 characters a page
    assert [len(x) for x in tags.parts(pages, 4096, 1000, 1500)] == [2, 2, 2, 2, 2] and len(tags.parts(pages, 32768, 1000)) == 1
    doc = {"pages": [{"n": n, "lines": [{"text": "palabra " * 100}], "tags": []} for n in range(1, 31)]}
    items = tags.clean_items([{"term": "Ana de San Bartolomé", "type": "person"}, {"term": "ana de san bartolome", "type": "x"}, {"term": " ", "type": "x"},
                              {"term": "Toledo", "type": "nowhere"}], tags.DEFAULT_TYPES)
    assert [(x["term"], x["type"]) for x in items] == [("Ana de San Bartolomé", "person"), ("Toledo", "keyword")], "no repeats, unknown types become the last type"
    small, large, single = tags.plan(doc, items, 4096), tags.plan(doc, items, 32768), tags.plan(doc, items, 32768, batch=False)
    assert small["per_call"] < large["per_call"] <= tags.MAX_GROUP and sum(len(g) for g in small["groups"]) == 30
    assert single["per_call"] == 1 and len(single["groups"]) == 30
    assert tags.plan(doc, items, 32768, only={3, 4, 9})["groups"] == [[3, 4, 9]]
    assert not tags.plan(doc, [{"term": "x" * 60, "type": "keyword", "id": str(k)} for k in range(400)], 4096)["fits"]

    srv, st, url = mock_llm.start()
    app = create_app()
    cl = app.test_client()
    H = {"X-Traslado-Token": app.token}
    try:
        assert cl.post("/api/backend/test", headers=H, json={"mode": "remote", "url": url + "/v1"}).get_json()["ok"]
        img = page_image()
        pdf = io.BytesIO()
        img.save(pdf, "PDF", save_all=True, append_images=[img] * 3)
        doc_id = cl.post("/api/docs", headers=H, data={"files": [(io.BytesIO(pdf.getvalue()), "Indice.pdf")]}, content_type="multipart/form-data").get_json()["doc"]["id"]
        get = lambda: cl.get(f"/api/docs/{doc_id}", headers=H).get_json()
        job = lambda kind: (get()["doc"]["jobs"].get(kind) or {})
        assert cl.post(f"/api/docs/{doc_id}/jobs", headers=H, json={"kind": "vocab"}).status_code == 400, "nothing is read yet"
        app.engine.start()
        wait_for(lambda: get()["summary"]["ready"] == 4 and get()["summary"]["outline"] == "ready", "the pages to be read", 60)

        # the list, from a description
        r = cl.post(f"/api/docs/{doc_id}/jobs", headers=H, json={"kind": "vocab", "prompt": "The people named and what is grown.", "types": ["Person", "date", "keyword"]})
        assert r.status_code == 200 and "todo" not in r.get_json()["doc"]["jobs"]["vocab"]
        wait_for(lambda: job("vocab").get("state") == "done", "the list to be built")
        v = get()["doc"]["vocab"]
        assert "The people named and what is grown." in st.vocab_calls[0] and "person, date, keyword" in st.vocab_calls[0]
        terms = {x["term"]: x for x in v["items"]}
        assert set(terms) >= {"Allbright", "beans", "April"} and terms["Allbright"]["type"] == "person" and terms["beans"]["count"] == 4
        assert v["types"] == ["person", "date", "keyword"] and v["items"][0]["count"] >= v["items"][-1]["count"], "most frequent first"
        # edited by hand: one removed, one renamed, one added
        keep = [x for x in v["items"] if x["term"] != "April"]
        next(x for x in keep if x["term"] == "beans")["term"] = "heirloom beans"
        r = cl.put(f"/api/docs/{doc_id}/vocab", headers=H, json={"items": keep + [{"term": "straw", "type": "keyword"}]}).get_json()
        items = r["doc"]["vocab"]["items"]
        assert "April" not in [x["term"] for x in items] and next(x for x in items if x["term"] == "straw")["by"] == "user"
        assert next(x for x in items if x["term"] == "heirloom beans")["by"] == "user" and r["summary"]["tagging"]["per_call"] == 4

        # tagging: all pages in one call, the page the model leaves out asked for on its own
        st.skip_page = 3
        assert cl.post(f"/api/docs/{doc_id}/jobs", headers=H, json={"kind": "tag", "batch": True}).status_code == 200
        wait_for(lambda: job("tag").get("state") == "done", "the pages to be tagged")
        assert len(st.tag_calls) == 2 and st.tag_calls[0].count("=== PAGE") == 5 and "PAGE 3:" in st.tag_calls[1]
        d = get()["doc"]
        by_id = {x["id"]: x["term"] for x in d["vocab"]["items"]}
        assert all({by_id[t] for t in p["tags"]} >= {"heirloom beans", "straw", "Allbright"} for p in d["pages"]), [p["tags"] for p in d["pages"]]
        assert next(x for x in d["vocab"]["items"] if x["term"] == "straw")["tagged"] == 4
        # only the chosen pages, one call each
        st.tag_calls.clear(); st.skip_page = None
        cl.post(f"/api/docs/{doc_id}/jobs", headers=H, json={"kind": "tag", "batch": False, "pages": [2, 4]})
        wait_for(lambda: job("tag").get("state") == "done", "two pages to be tagged")
        assert len(st.tag_calls) == 2 and all("=== PAGE" not in c for c in st.tag_calls)
        # removing an entry takes its tags off the pages
        gone = next(x for x in d["vocab"]["items"] if x["term"] == "straw")["id"]
        r = cl.put(f"/api/docs/{doc_id}/vocab", headers=H, json={"items": [x for x in d["vocab"]["items"] if x["id"] != gone]}).get_json()
        assert all(gone not in p["tags"] for p in r["doc"]["pages"])

        # search by meaning
        # a quote is "first words … last words", looked up in the page; what is not there is not a quote
        page_txt = "Doy àla España en estas Cartas lo mismo que me diò ella\nquando arrivé à esta Corte. Ella me las diò en lenguas es-\ntrangeras, y yo selas buelvo enla propia."
        assert tags.find_quote(page_txt, "Ella me las dio", "buelvo en la propia") == "Ella me las diò en lenguas estrangeras, y yo selas buelvo enla propia."
        assert tags.find_quote(page_txt, "Doy a la Espana ... esta Corte") == "Doy àla España en estas Cartas lo mismo que me diò ella quando arrivé à esta Corte."
        assert tags.find_quote(page_txt, "Ella me las dio", "que no existe") is None and tags.find_quote(page_txt, "nothing like this", "x") is None
        got, wrong = tags.check_summary({"kind": "answer", "answer": "Yes.", "points": [{"text": "a", "refs": [{"page": 1, "quote": 1}, {"page": 9, "quote": 0}]}, {"text": "b", "refs": [{"page": 1, "quote": 4}]}]},
                                        [{"page": 1, "why": "w", "quotes": ["q"]}])
        assert got["points"] == [{"text": "a", "refs": [{"page": 1, "quote": 1}]}] and "page 9 is not" in wrong and "no quote 4" in wrong
        # the search: each page's quotes are checked (and asked for again when invented), then one call writes the answer
        st.bad_quotes, st.bad_refs = 1, True
        cl.post(f"/api/docs/{doc_id}/jobs", headers=H, json={"kind": "search", "query": "when is it too cold to plant?"})
        wait_for(lambda: job("search").get("state") == "done", "the search")
        res = job("search")["result"]
        assert [h["page"] for h in res["hits"]] == [1, 3] and res["hits"][0]["why"] == "mentions the frost" and "too cold to plant" in st.search_calls[0]
        assert all(h["quotes"] and not h.get("unverified") for h in res["hits"]) and res["hits"][0].get("asked_again") and st.requotes >= 2, res["hits"]
        assert all(q in " ".join(l["text"] for l in get()["doc"]["pages"][h["page"] - 1]["lines"]) for h in res["hits"] for q in h["quotes"]), "every quote stands in its page"
        sm = res["summary"]
        assert sm["kind"] == "answer" and sm["answer"] and sm["corrected"] and sm["points"][0]["refs"] == [{"page": 1, "quote": 1}] and len(st.summary_calls) == 2, sm
        assert "quote 1: “" in st.summary_calls[0] and "page 999 is not one of the pages given" in st.summary_calls[1]
        assert get()["doc"]["searches"][0]["summary"]["answer"] == sm["answer"]
        # the types of entry, chosen by the model; entries of a type that goes wait under "other"
        cl.post(f"/api/docs/{doc_id}/jobs", headers=H, json={"kind": "types", "prompt": "the garden", "keep": True})
        wait_for(lambda: job("types").get("state") == "done", "the types")
        assert "plant" in get()["doc"]["vocab"]["types"] and "person" in get()["doc"]["vocab"]["types"] and job("types")["result"]["added"] == ["plant"]
        # the editor's notes lead the prompt as binding, without the stock examples, and are said again after the text
        tp = st.types_calls[-1]
        assert tp.index("THE EDITOR'S NOTES") < tp.index("THE TEXT:") < tp.index("THE EDITOR'S NOTES AGAIN") and tp.rstrip().endswith("the garden") and "four to eight" not in tp
        class Seen:
            def structured(self, name, schema, instruction, image, tail, *rest):
                self.said = instruction + "\n" + tail
                return {"types": ["person"]}, {}
        seen = Seen()
        # an entity is never named as its category is ("person" under person)
        class Named:
            def structured(self, *a, **k):
                return {"items": [{"term": "Person", "type": "person", "about": ""}, {"term": "Ana", "type": "person", "about": ""}, {"term": "PLACE", "type": "person", "about": ""}]}, {}
        assert [x["term"] for x in tags.vocab_step(Named(), [(1, "x")], "", ["person", "place"], [], 1)[0]] == ["Ana"]
        tags.types_step(seen, [(1, "x")], "", [], False)
        assert "four to eight" in seen.said and "EDITOR'S NOTES" not in seen.said
        # every entry has a definition, kept when the list is edited, and the export ends with an index
        its = get()["doc"]["vocab"]["items"]
        if its:
            assert all("about" in x for x in its)
            md = cl.post(f"/api/docs/{doc_id}/export", headers=H, json={"format": "md"}).get_data(as_text=True)
            assert "## Index" in md and f"**{sorted(its, key=lambda x: x['term'].lower())[0]['term']}**" in md
            assert "## Index" not in cl.post(f"/api/docs/{doc_id}/export", headers=H, json={"format": "md", "index": False}).get_data(as_text=True)
        # a conversation: a follow-up is answered from what was cited before when that is enough (no page is read again)
        first = get()["doc"]["searches"][0]
        calls = len(st.summary_calls)
        cl.post(f"/api/docs/{doc_id}/jobs", headers=H, json={"kind": "search", "query": "is that the same frost?", "chat": first["id"]})
        wait_for(lambda: job("search").get("state") == "done", "the follow-up")
        t1 = get()["doc"]["searches"][0]
        assert t1["chat"] == first["id"] and t1.get("direct") and t1["summary"]["answer"].startswith("Yes") and len(st.summary_calls) == calls, t1
        assert [h["page"] for h in t1["hits"]] == [1] and t1["summary"]["points"][0]["refs"] == [{"page": 1, "quote": 0}]
        assert "EDITOR: " + first["query"] in st.follow_calls[-1] and first["summary"]["answer"] in st.follow_calls[-1] and "quote 1: “" in st.follow_calls[-1]
        # ... and when it is not, the model writes the question to search the text with, and the answer is then forced
        cl.post(f"/api/docs/{doc_id}/jobs", headers=H, json={"kind": "search", "query": "and elsewhere?", "chat": first["id"]})
        wait_for(lambda: job("search").get("state") == "done", "the follow-up that searches")
        t2 = get()["doc"]["searches"][0]
        assert t2["asked"].startswith("Where else") and not t2.get("direct") and t2["summary"]["answer"] and len(st.summary_calls) > calls, t2
        assert "THE CONVERSATION SO FAR" in st.summary_calls[-1] and "is that the same frost?" in st.summary_calls[-1]
        turns = [x for x in get()["doc"]["searches"] if (x.get("chat") or x["id"]) == first["id"]]
        assert len(turns) == 3
        # the first question asked again on its own does not replace the one a conversation hangs on
        assert tags.chat_fits(turns, 8192, "x") and not tags.chat_fits(turns, 600, "x")
        assert cl.post(f"/api/docs/{doc_id}/jobs", headers=H, json={"kind": "search", "query": "x", "chat": "nosuchchat"}).status_code == 400
        # a conversation can be named: the name is kept on its first question
        nm = cl.patch(f"/api/docs/{doc_id}/searches/{first['id']}", headers=H, json={"title": "  Frost   dates "}).get_json()["doc"]["searches"]
        assert [x.get("title") for x in nm if x["id"] == first["id"]] == ["Frost dates"] and cl.patch(f"/api/docs/{doc_id}/searches/nosuch", headers=H, json={"title": "x"}).status_code == 404
        # a conversation is forgotten whole
        left = cl.delete(f"/api/docs/{doc_id}/searches/{first['id']}", headers=H).get_json()
        assert not any((x.get("chat") or x["id"]) == first["id"] for x in get()["doc"]["searches"])
        cl.delete(f"/api/docs/{doc_id}/jobs/search", headers=H)
        assert "search" not in get()["doc"]["jobs"]
        # a title from the text: applied as the document's name, and in the history as the model's
        assert tags.title_step.__doc__ and len(tags.parts([(n, "x" * 2400) for n in range(1, 9)], 4096, len(tags.TITLE_INSTRUCTION) + 900, 1500)) > 1
        cl.post(f"/api/docs/{doc_id}/jobs", headers=H, json={"kind": "title"})
        wait_for(lambda: job("title").get("state") == "done", "the title")
        assert get()["doc"]["name"] == "Cuaderno de la huerta, marzo y abril" and job("title")["result"]["was"] == "Indice" and len(st.title_calls) == 1
        # the list and the tags travel in a shared file
        from app import package
        copy = package.clean_document(json.loads(json.dumps(app.store.get(doc_id))))
        assert len(copy["vocab"]["items"]) == len(r["doc"]["vocab"]["items"]) and copy["pages"][0]["tags"] == r["doc"]["pages"][0]["tags"] and copy["jobs"] == {}
        kinds = [e["kind"] for e in cl.get(f"/api/docs/{doc_id}/history", headers=H).get_json()["history"]]
        assert kinds.count("vocab") >= 3 and kinds.count("tagged") == 2
        ok("keywords: a list built from the text and edited, pages tagged singly or several per call, search by meaning")
    finally:
        app.engine.shutdown()
        srv.shutdown()


def test_fold_masks():
    """A book photographed open: the fold is found, the facing page is masked before the page is read, and the
    editor can change the masks."""
    from app import layout
    hard, _truth = hard_page(tilt=1.0)
    f = layout.find_fold(hard)
    assert f and f["side"] == "right" and 880 <= f["cut"] <= 915, f
    assert layout.find_fold(page_image()) is None and layout.find_fold(hard_page(facing=False)[0]) is None, "a loose sheet has no fold"
    dbl = Image.new("RGB", (1600, 1100), "#EADFC6")
    ImageDraw.Draw(dbl).rectangle([790, 0, 812, 1100], fill="#6B6257")
    assert layout.find_fold(dbl) is None, "a true double page is not masked: neither side is the wrong one"
    assert layout.clean_masks([{"x0": 10, "y0": 0, "x1": 300.4, "y1": 1000, "by": "auto"}, {"x0": 5, "y0": 5, "x1": 6, "y1": 900}, "x"]) == [{"x0": 10, "y0": 0, "x1": 300, "y1": 1000, "by": "auto"}]
    path = os.path.join(os.environ["TRASLADO_HOME"], "fold-test.jpg")
    hard.convert("RGB").save(path, "JPEG")
    covered = ingest.masked(path, layout.fold_mask(path))
    w, h = covered.size
    strip = covered.crop((int(w * 0.93), int(h * 0.2), int(w * 0.99), int(h * 0.8))).convert("L")
    assert strip.getextrema()[1] - strip.getextrema()[0] < 40, "nothing of the facing page is left to read"

    srv, st, url = mock_llm.start()
    app = create_app()
    cl = app.test_client()
    H = {"X-Traslado-Token": app.token}
    try:
        assert cl.post("/api/backend/test", headers=H, json={"mode": "remote", "url": url + "/v1"}).get_json()["ok"]
        st.bodies.clear()
        st.book = True                                    # the model says: this is an open book
        pdf = io.BytesIO()
        hard.convert("RGB").save(pdf, "PDF", save_all=True, append_images=[page_image()])
        doc_id = cl.post("/api/docs", headers=H, data={"files": [(io.BytesIO(pdf.getvalue()), "Libro.pdf")]}, content_type="multipart/form-data").get_json()["doc"]["id"]
        assert cl.get(f"/api/docs/{doc_id}", headers=H).get_json()["doc"]["options"]["fold"] == "auto"
        app.engine.start()
        get = lambda: cl.get(f"/api/docs/{doc_id}", headers=H).get_json()
        wait_for(lambda: get()["summary"]["ready"] == 2, "both pages to be read", 60)
        p1, p2 = get()["doc"]["pages"]
        assert len(p1["masks"]) == 1 and p1["masks"][0]["by"] == "auto" and p1["masks"][0]["x1"] == 1000 and 880 <= p1["masks"][0]["x0"] <= 915, p1["masks"]
        assert p2["masks"] == [] and not p2.get("mask_keep"), "a page with no fold gets no mask, and is not asked about again"
        reads = [h for h in read_heads(st) if "Transcribe this page" in h]
        assert len(reads) == 2, "a fold plain to see is masked before the first transcription: each page is transcribed once"
        assert all(ln["right"] is None or ln["right"] < p1["masks"][0]["x0"] for ln in p1["lines"]) and len(p1["lines"]) == 8
        # the editor's own masks: added, kept through a new reading, and no automatic one comes back when removed
        mine = [{"x0": 0, "y0": 0, "x1": 1000, "y1": 80}]
        r = cl.put(f"/api/docs/{doc_id}/pages/1/masks", headers=H, json={"masks": p1["masks"] + mine}).get_json()
        assert [m["by"] for m in r["doc"]["pages"][0]["masks"]] == ["auto", "user"]
        r = cl.put(f"/api/docs/{doc_id}/pages/1/masks", headers=H, json={"masks": []}).get_json()
        assert r["doc"]["pages"][0]["masks"] == []
        cl.post(f"/api/docs/{doc_id}/pages/1/reread", headers=H)
        wait_for(lambda: get()["summary"]["ready"] == 2, "page 1 to be read again", 60)
        assert get()["doc"]["pages"][0]["masks"] == [], "removed by hand stays removed"
        # for the whole document: find the folds, and take the automatic masks off again
        r = cl.post(f"/api/docs/{doc_id}/masks", headers=H, json={"action": "find"}).get_json()
        assert r["masked"] == [1] and r["doc"]["pages"][0]["state"] == "waiting"
        wait_for(lambda: get()["summary"]["ready"] == 2, "page 1 to be read with its mask", 60)
        # a faint fold that leans: found, and the mask follows the lean as a four-cornered shape
        from PIL import Image as _I, ImageDraw as _D
        faint = _I.new("L", (900, 1200), 232); dr = _D.Draw(faint)
        for y in range(1200):
            x = 780 + y * 40 // 1200
            for k, v in enumerate((228, 222, 214, 204, 196)): dr.point((x - 4 + k, y), fill=v)
        f = layout.find_fold(faint)
        assert f and f["side"] == "right" and 855 <= f["top"] <= 880 and 895 <= f["bottom"] <= 925 and f["strips"] >= 8, f
        fm = layout.fold_mask(faint)[0]
        assert fm["pts"] == [[f["top"], 0], [1000, 0], [1000, 1000], [f["bottom"], 1000]] and fm["x0"] == f["top"] and fm["by"] == "auto", fm
        assert layout.find_fold(_I.new("L", (900, 1200), 232)) is None
        tri = layout.clean_masks([{"pts": [[900, 0], [1000.4, 0], [1000, 700]], "by": "user"}, {"pts": [[1, 1], [2, 2]]}, {"pts": [[0, 0], [3, 0], [0, 3]]}])
        assert tri == [{"x0": 900, "y0": 0, "x1": 1000, "y1": 700, "pts": [[900, 0], [1000, 0], [1000, 700]], "by": "user"}], tri
        import tempfile as _t
        fp = os.path.join(_t.mkdtemp(), "f.png"); _I.new("RGB", (200, 200), (240, 236, 220)).save(fp); im2 = _I.open(fp); _D.Draw(im2).rectangle([150, 10, 190, 60], fill=(20, 20, 20)); im2.save(fp)
        out = ingest.masked(fp, tri).convert("L")
        assert out.getpixel((190, 20)) > 200 and out.getpixel((155, 55)) < 60, "a shape covers what lies inside it and nothing else"
        # looking for the fold on one page: a hand-drawn mask stays, the result says what was found
        r = cl.put(f"/api/docs/{doc_id}/pages/1/masks", headers=H, json={"masks": tri}).get_json()
        assert r["doc"]["pages"][0]["masks"] == tri
        r = cl.post(f"/api/docs/{doc_id}/pages/1/masks/find", headers=H).get_json()
        got = r["doc"]["pages"][0]["masks"]
        assert r["fold"] and r["masked"] == [1] and got[0] == tri[0] and got[1]["by"] == "auto" and len(got[1]["pts"]) == 4, (r["fold"], got)
        assert cl.post(f"/api/docs/{doc_id}/pages/1/masks/find", headers=H).get_json()["masked"] == [], "found again: nothing changes"
        r = cl.post(f"/api/docs/{doc_id}/masks", headers=H, json={"action": "find"}).get_json()
        assert 1 in r["skipped"] and r["looked"] == len(r["doc"]["pages"]) - 1 and isinstance(r["folds"], list), (r["skipped"], r["looked"])
        cl.put(f"/api/docs/{doc_id}/pages/1/masks", headers=H, json={"masks": [got[1]]})
        r = cl.post(f"/api/docs/{doc_id}/masks", headers=H, json={"action": "clear"}).get_json()
        assert r["masked"] == [1] and r["doc"]["pages"][0]["masks"] == []
        wait_for(lambda: get()["summary"]["ready"] == 2, "page 1 to be read without it", 60)
        # switched off for the document: the model's "book" changes nothing; switched to always: masked before the first reading
        r = cl.patch(f"/api/docs/{doc_id}", headers=H, json={"options": {"fold": "on"}}).get_json()
        assert r["doc"]["options"]["fold"] == "on"
        app.store.mutate(doc_id, lambda d: d["pages"][0].update(mask_keep=False))
        n0 = len([h for h in read_heads(st) if "Transcribe this page" in h])
        cl.post(f"/api/docs/{doc_id}/pages/1/reread", headers=H)
        wait_for(lambda: get()["summary"]["ready"] == 2, "page 1 with the fold looked for first", 60)
        assert len(get()["doc"]["pages"][0]["masks"]) == 1 and len([h for h in read_heads(st) if "Transcribe this page" in h]) == n0 + 1, "one reading, already masked"
        assert any(e["kind"] == "masks" for e in cl.get(f"/api/docs/{doc_id}/history", headers=H).get_json()["history"])
        ok("book folds: the facing page is found and masked before reading; masks can be edited, removed, and set for a whole document")
    finally:
        app.engine.shutdown()
        srv.shutdown()


def test_confirm_boxes():
    """When lines and located boxes do not clearly match, the model is shown the numbered boxes and asked."""
    from app import settings as settings_mod, store as store_mod
    from app.pipeline import Engine
    srv, st, url = mock_llm.start()
    try:
        # the model transcribes eight lines but only seven can be located on the page (the fourth is not there)
        img = Image.new("RGB", (1240, 1754), "#FBF8EF")
        d = ImageDraw.Draw(img)
        for k, (top, _b, _r, text, _w) in enumerate(mock_llm.PAGE):
            if k != 3:
                d.text((110, 1754 * top / 1000 + 8), text, fill="#23314F", font=ImageFont.load_default(size=44))
        s = settings_mod.Settings()
        s.update({"backend": {"mode": "remote", "url": url + "/v1", "model": ""}})
        store = store_mod.Store()
        doc = store.create("Confirmar")
        store.add_page(doc["id"], img, ingest.thumbnail(img))
        st.confirm = [1, 2, 3, 0, 4, 5, 6, 7]
        eng = Engine(s, store)
        eng.start()
        try:
            p = wait_for(lambda: (lambda p: p if p["state"] == "ready" else None)(store.get(doc["id"])["pages"][0]), "the page to be read")
        finally:
            eng.shutdown()
        assert st.confirms == 1, "one extra call, with the numbered boxes"
        asked = next(b for b in st.bodies if "red boxes drawn around" in json.dumps(b))
        assert any(part.get("type") == "image_url" for part in asked["messages"][-1]["content"])
        tops = [ln["top"] for ln in p["lines"]]
        assert tops[3] is None and p["lines"][3]["box_ok"] is False, "the line the model says has no box gets none, not a neighbour's"
        rest = [t for t in tops if t is not None]
        assert len(rest) == 7 and rest == sorted(rest) and all(ln["box_ok"] for k, ln in enumerate(p["lines"]) if k != 3)
        assert p["stats"]["read"]["tokens"] > 0
        ok("line boxes: a doubtful match is settled by showing the model the numbered boxes")
    finally:
        srv.shutdown()


def test_runaway_recovery():
    srv, st, url = mock_llm.start(runaway_first=True)
    try:
        c = Client(url)
        c.probe()
        st.bodies.clear()
        data, info = c.structured("read", schemas.READ_SCHEMA, schemas.READ_INSTRUCTION.format(guess=schemas.GUESS_BEST),
                                  as_bytes(page_image()), None, schemas.SYSTEM)
        assert info["attempts"] == 2 and len(data["lines"]) == 8
        assert "dry_multiplier" not in st.bodies[0] and st.bodies[1]["dry_multiplier"] == sqz.DRY["dry_multiplier"]
        ok("a model stuck repeating itself is cut off and retried once with the DRY sampler")
    finally:
        srv.shutdown()


FAKE_SERVER = """#!{python}
# a stand-in llama-server: --help advertises draft-mtp; with FAKE_NO_MTP=1 it exits when asked for drafts,
# the way the real one does for a model without an MTP head
import os, sys, time
sys.path.insert(0, {tests!r})
a = sys.argv[1:]
if "--help" in a:
    print("--spec-type [none|draft-mtp|ngram-simple]  --mmproj FILE")
    sys.exit(0)
if "--spec-type" in a and os.environ.get("FAKE_NO_MTP") == "1":
    print("error: this model has no MTP head")
    sys.exit(1)
import mock_llm
mock_llm.start(int(a[a.index("--port") + 1]))
while True:
    time.sleep(60)
"""


def test_managed_server():
    """The server the app starts itself: drafts are tried first, the fallback is remembered per model, the
    process is stopped on shutdown, and the whole path works through 'Test connection'."""
    from app.llama_runtime import ManagedServer
    from app.settings import Settings
    tmp = tempfile.mkdtemp(prefix="traslado-fake-")
    exe = os.path.join(tmp, "llama-server")
    with open(exe, "w") as f:
        f.write(FAKE_SERVER.format(python=sys.executable, tests=os.path.dirname(os.path.abspath(__file__))))
    os.chmod(exe, 0o755)
    model = os.path.join(tmp, "model-q4_k_m.gguf")
    proj = os.path.join(tmp, "mmproj-model-f16.gguf")
    for p in (model, proj):
        open(p, "wb").write(b"GGUF")
    from app import models
    assert models.projector_for(model) == proj, "the projector next to the model is found"
    os.environ["TRASLADO_LLAMA_SERVER"] = exe
    try:
        st = Settings(os.path.join(tmp, "settings.json"))
        ms = ManagedServer(st)
        # a llama-server left running by an earlier run that crashed: its pid is on record, and the first start stops it
        old_dir = tempfile.mkdtemp(prefix="traslado-old-")
        old_exe = os.path.join(old_dir, "llama-server")
        with open(old_exe, "w") as f:
            f.write(f"#!{sys.executable}\nimport time\ntime.sleep(600)\n")
        os.chmod(old_exe, 0o755)
        import subprocess
        old = subprocess.Popen([old_exe])
        time.sleep(0.3)
        with open(ms.pidfile, "w") as f:
            f.write(str(old.pid))
        os.environ["FAKE_NO_MTP"] = "1"
        url = ms.ensure(model, proj, 8192)
        try:
            old.wait(timeout=3)
        except subprocess.TimeoutExpired:
            old.kill()
            raise AssertionError("the llama-server left over from a crashed run was not stopped")
        assert ms.mtp is False and st.get()["mtp_known"][os.path.realpath(model)] is False
        log = open(ms.logfile).read()
        assert log.count("$ llama-server") >= 2 and "--spec-type draft-mtp" in log and "--mmproj" in log
        assert Client(url).probe()["grammar"] is True
        pid = ms.proc.pid
        ms.stop()
        time.sleep(0.5)
        assert ms.status()["state"] == "stopped"
        try:
            os.kill(pid, 0)
            alive = open(f"/proc/{pid}/stat").read().split()[2] != "Z" if os.path.exists(f"/proc/{pid}/stat") else True
        except OSError:
            alive = False
        assert not alive, "the server process must be gone after stop()"
        os.environ["FAKE_NO_MTP"] = "0"
        st.update({"mtp_known": {}})
        ms.ensure(model, proj, 8192)
        assert ms.mtp is True and st.get()["mtp_known"][os.path.realpath(model)] is True
        ms.stop(final=True)
        try:
            ms.ensure(model, proj, 8192)
            raise AssertionError("no start after the app has begun to quit")
        except RuntimeError:
            pass
        # the same through the app
        app = create_app()
        cl, H = app.test_client(), {"X-Traslado-Token": app.token}
        r = cl.post("/api/backend/test", headers=H, json={"mode": "managed", "model_path": model}).get_json()
        assert r["ok"] is True and r["caps"]["mode"] == "grammar" and r["caps"]["mtp"] is True, r
        assert r["state"]["backend"]["mmproj_path"] == proj
        app.engine.shutdown()
        ok("managed server: MTP tried first, fallback remembered, projector passed, stopped on quit")
    finally:
        os.environ.pop("TRASLADO_LLAMA_SERVER", None)
        os.environ.pop("FAKE_NO_MTP", None)


def test_reflow_rules():
    page = {"lines": [{"text": "A quite extra-", "role": "para", "status": "ok"}, {"text": "ordinary day", "role": "text", "status": "ok"},
                      {"text": "eggs", "role": "item", "status": "ok"}, {"text": "milk -", "role": "item", "status": "ok"},
                      {"text": "two pints", "role": "text", "status": "flag"}]}
    b = exporter.page_blocks(page, "reflow")
    assert exporter._flat(b[0]["parts"]) == "A quite extraordinary day"
    assert [x["type"] for x in b] == ["para", "item", "item"] and exporter._flat(b[2]["parts"]) == "milk - two pints"
    assert len(exporter.page_blocks(page, "lines")) == 5
    old = {"id": "x", "name": "Carta", "pages": [{"n": 1, "lines": [
        {"text": "Digo q[ue] V[uestra] m[erce]d me a d[ic]ho", "role": "para", "status": "ok"},
        {"text": "la [unclear] de n[uest]ra madre", "role": "text", "status": "ok"}]}]}
    assert "Digo q[ue] V[uestra] m[erce]d me a d[ic]ho la [unclear] de n[uest]ra madre" in exporter.to_text(old, "reflow")
    assert "Digo que Vuestra merced me a dicho la [unclear] de nuestra madre" in exporter.to_text(old, "reflow", plain=True)
    ok("reflow: split words are rejoined, list entries keep their continuation lines; brackets can be dropped")


def test_structure_in_parts():
    """A document longer than the model's context is sent in parts of whole pages; every part is told the
    locked sections and what was found before it."""
    from app import outline

    class Fake:
        mode, calls = "grammar", []

        def structured(self, name, schema, instruction, image, tail, system, short_keys, max_tokens, stop, **more):
            self.calls.append(tail)
            pages = sorted({int(x) for x in __import__("re").findall(r"^(\d+)\.1: ", tail.split("THE TEXT", 1)[1], __import__("re").M)})
            return {"sections": [{"page": p, "line": 1, "level": 9, "title": f"Carta {p}"} for p in pages] +
                                [{"page": 999, "line": 1, "level": 1, "title": "not in this part"}]}, {"out_tokens": 50, "total_s": 1.0}
    doc = {"pages": [{"n": n, "lines": [{"id": i, "text": f"linea {i} de la pagina {n} " + "palabra " * 6} for i in range(1, 6)]} for n in range(1, 41)],
           "outline": {"sections": [{"id": "keep", "title": "Prologo de la autora", "level": 1, "page": 7, "line": 1, "locked": True, "by": "user"}]}}
    fake = Fake()
    secs, info = outline.build(fake, doc, n_ctx=4096)
    assert info["calls"] == len(fake.calls) >= 3, info
    assert all("LOCKED SECTIONS" in t and "7.1 level 1: Prologo de la autora" in t for t in fake.calls)
    assert "SECTIONS ALREADY FOUND" not in fake.calls[0] and "SECTIONS ALREADY FOUND" in fake.calls[1] and "1.1 level 3: Carta 1" not in fake.calls[0]
    seen = [int(x) for t in fake.calls for x in __import__("re").findall(r"^(\d+)\.1: ", t.split("THE TEXT", 1)[1], __import__("re").M)]
    assert seen == list(range(1, 41)), "every page is sent exactly once"
    assert len(secs) == 40 and [s["page"] for s in secs] == list(range(1, 41)) and all(1 <= s["level"] <= 3 for s in secs)
    seven = next(s for s in secs if s["page"] == 7)
    assert (seven["id"], seven["title"], seven["locked"]) == ("keep", "Prologo de la autora", True)
    # a later part is told it begins in the middle of a section, which one, and that an empty answer is right;
    # only the first part is told that the document's first line starts a section
    assert "THE DOCUMENT'S FIRST LINE" in fake.calls[0] and "THIS IS A LATER PART" not in fake.calls[0]
    assert all("THIS IS A LATER PART" in t and "THE DOCUMENT'S FIRST LINE" not in t and '{"sections": []}' in t for t in fake.calls[1:])
    last_before = max(int(x) for x in __import__("re").findall(r"^(\d+)\.1: ", fake.calls[0].split("THE TEXT", 1)[1], __import__("re").M))
    assert (f'carry on the section "Carta {last_before}" (begun at {last_before}.1)' in fake.calls[1]) or last_before + 1 == 7, fake.calls[1][:400]
    # ... and a model that gives the cut a section anyway ("Chapter One (continued)") has it dropped; a chapter
    # that simply runs over the cut gets nothing; a real new chapter is kept; a wrongly marked new one loses the mark
    class Carries:
        mode = "grammar"

        def structured(self, name, schema, instruction, image, tail, system, short_keys, max_tokens, stop, **more):
            if name == "group":
                return {"parts": [], "fold": [], "drop": []}, {"out_tokens": 5, "total_s": 0.1}
            pages = sorted({int(x) for x in __import__("re").findall(r"^(\d+)\.1: ", tail.split("THE TEXT", 1)[1], __import__("re").M)})
            if pages[0] == 1:
                return {"sections": [{"page": 1, "line": 1, "level": 1, "title": "Chapter One"}]}, {"out_tokens": 9, "total_s": 0.1}
            self.cut = getattr(self, "cut", None) or pages[0]
            if pages[0] == self.cut:
                return {"sections": [{"page": pages[0], "line": 1, "level": 1, "title": "Chapter One (continued)"}, {"page": pages[0] + 2, "line": 2, "level": 1, "title": "Chapter One cont."},
                                     {"page": pages[-1], "line": 1, "level": 1, "title": "Chapter Two"}]}, {"out_tokens": 9, "total_s": 0.1}
            return {"sections": [{"page": pages[0], "line": 1, "level": 1, "title": "Chapter Two"}, {"page": pages[0] + 1, "line": 1, "level": 1, "title": "Chapter Three (continued)"}]}, {"out_tokens": 9, "total_s": 0.1}
    plain = {"pages": doc["pages"], "outline": {"sections": []}}
    got = [(x["title"]) for x in outline.build(Carries(), plain, n_ctx=4096)[0]]
    assert got[:2] == ["Chapter One", "Chapter Two"] and "Chapter Three" in got and not any("ontinued" in t or "cont." in t for t in got) and got.count("Chapter Two") == 1, got
    kept = outline.continuations_dropped([{"page": 2, "line": 1, "level": 1, "title": "Carta primera (continuación)"}], [{"page": 1, "line": 1, "level": 1, "title": "Carta primera"}],
                                         {"pages": [{"n": 2, "lines": [{"id": 1, "text": "Continuación de la carta primera"}]}]}, part_start=2)
    assert len(kept) == 1, "a heading that says so in the document's own words stays"
    # the second step: from the whole list, the document's top level. Parts go over what was found (which moves a
    # level down), an epigraph is folded into its chapter, a "(continued)" entry dropped; a preview's chapters at
    # the end stay under the back matter; the editor's locked section is neither moved nor changed in level
    class Groups:
        mode, asked = "grammar", []

        def structured(self, name, schema, instruction, image, tail, system, short_keys, max_tokens, stop, **more):
            self.asked.append((name, instruction, tail))
            return {"parts": [{"first": 1, "title": "Front matter"}, {"first": 3, "title": "The Novel"}, {"first": 8, "title": "Back matter"}], "fold": [3], "drop": [6, 99]}, {"out_tokens": 30, "total_s": 0.5}
    book = {"pages": [{"n": n, "lines": [{"id": i, "text": f"line {i} of page {n}"} for i in range(1, 9)]} for n in range(1, 13)]}
    flat = [("Title Page", 1, 1), ("Dedication", 2, 1), ("Epigraph: The Codex", 3, 1), ("Chapter One", 3, 5), ("Chapter Two", 5, 1), ("Chapter Two (continued)", 6, 1), ("Chapter Three", 7, 1),
            ("Acknowledgments", 9, 1), ("Chapter One: Royo", 10, 1)]
    secs = [{"id": f"s{k}", "title": t, "level": 1, "page": pg, "line": ln, "locked": t == "Chapter Three", "by": "model"} for k, (t, pg, ln) in enumerate(flat)]
    secs.insert(5, {"id": "sub", "title": "A letter", "level": 2, "page": 5, "line": 4, "locked": False, "by": "model"})
    g = Groups()
    out, call = outline.group(g, [dict(x) for x in secs], book, 8192)
    out = outline.tidy([x for x in out if not x.get("locked")], [x for x in secs if x["locked"]], book, secs)
    shape = [(x["level"], x["title"], x["page"], x["line"]) for x in out]
    assert shape == [(1, "Front matter", 1, 1), (2, "Title Page", 1, 1), (2, "Dedication", 2, 1), (1, "The Novel", 3, 1), (2, "Chapter One", 3, 1), (2, "Chapter Two", 5, 1), (3, "A letter", 5, 4),
                     (1, "Chapter Three", 7, 1), (1, "Back matter", 9, 1), (2, "Acknowledgments", 9, 1), (2, "Chapter One: Royo", 10, 1)], shape
    assert "1. Title Page @ 1.1" in g.asked[0][2] and "7. Chapter Three @ 7.1 [fixed by the editor]" in g.asked[0][2] and "- A letter" in g.asked[0][2]
    assert outline.group(g, [dict(x) for x in secs[:4]], book, 8192)[1] is None, "a short list is not grouped (no call)"
    # the editor's own text of it, and the export, take two sections beginning at one line
    assert [(x["level"], x["title"]) for x in outline.clean_user_sections(out, book)][:2] == [(1, "Front matter"), (2, "Title Page")]
    # the third step: inside every long section that has none of its own, its situations with a summary each;
    # short sections (a dedication) get none; summaries made before are replaced, a locked one stays
    class Scenes:
        mode, asked = "grammar", []

        def structured(self, name, schema, instruction, image, tail, system, short_keys, max_tokens, stop, **more):
            self.asked.append(instruction.split('"')[1])
            first = __import__("re").findall(r"^(\d+)\.(\d+): ", tail, __import__("re").M)
            return {"scenes": [{"page": int(first[min(2, len(first) - 1)][0]), "line": int(first[min(2, len(first) - 1)][1]), "title": "She crosses the parapet."}, {"page": int(first[min(9, len(first) - 1)][0]), "line": int(first[min(9, len(first) - 1)][1]), "title": "The first night"},
                               {"page": 99, "line": 1, "title": "not here"}]}, {"out_tokens": 20, "total_s": 0.3}
    long_book = {"pages": [{"n": n, "lines": [{"id": i, "text": f"line {i} of page {n} " + "word " * 40} for i in range(1, 9)]} for n in range(1, 13)],
                 "outline": {"sections": out + [{"id": "old", "title": "An old summary", "level": 3, "page": 4, "line": 2, "locked": False, "by": "model", "kind": "scene"},
                                                {"id": "mine", "title": "My own summary", "level": 3, "page": 4, "line": 6, "locked": True, "by": "user", "kind": "scene"}]}}
    long_book["pages"][1]["lines"] = long_book["pages"][1]["lines"][:1]          # the dedication: one line
    long_book["pages"][1]["lines"][0]["text"] = "To Ana"
    sc = Scenes()
    new, info = outline.scenes(sc, long_book, 8192)
    assert "Dedication" not in sc.asked and "The Novel" not in sc.asked and "Chapter Two" not in sc.asked and {"Title Page", "Chapter One", "Chapter Three", "Acknowledgments", "Chapter One: Royo"} == set(sc.asked) and info["calls"] == len(sc.asked), sc.asked
    one = [x for x in new if x["page"] in (3, 4)]
    assert [(x["level"], x["title"], x["page"], x["line"], x["kind"]) for x in one] == [(3, "She crosses the parapet", 3, 1, "scene"), (3, "The first night", 4, 2, "scene")], one
    assert all(x["level"] == 2 for x in new if x["page"] >= 7 and x["page"] < 9), "under a main section the summaries are one level down"
    # work that takes many calls steps aside between calls when something newer is in line, and is taken up again
    # where it stopped: no page is sent twice, and what was found before the pause is kept
    fake2 = Fake(); fake2.calls = []
    asked = {"n": 0}
    def pause():
        asked["n"] += 1
        return asked["n"] == 1
    try:
        outline.build(fake2, doc, n_ctx=4096, hooks={"pause": pause})
        raise AssertionError("it should have been put down")
    except outline.Paused as e:
        state = e.state
    assert state["stage"] == "parts" and len(fake2.calls) == 1 and state["found"] and state["next"] > 1, state
    grown = []
    secs2, info2 = outline.build(fake2, doc, n_ctx=4096, hooks={"resume": state, "live": lambda f: grown.append(len(f))})
    seen2 = [int(x) for t in fake2.calls for x in __import__("re").findall(r"^(\d+)\.1: ", t.split("THE TEXT", 1)[1], __import__("re").M)]
    assert seen2 == list(range(1, 41)) and [x["title"] for x in secs2] == [f"Carta {p}" if p != 7 else "Prologo de la autora" for p in range(1, 41)] and info2["calls"] == len(fake2.calls), (seen2[:6], info2)
    assert grown == sorted(grown) and len(grown) == len(fake2.calls) - 1 and "SECTIONS ALREADY FOUND" in fake2.calls[1], "what is found is reported as it grows"
    # a title in doubt is looked at on its page. An epigraph listed as a section, with the chapter's heading listed
    # a few lines under it, becomes one section that begins at the epigraph under the heading's title; an entry
    # that is no section goes; a title that already stands at its line is not looked at
    class Looks:
        mode, shown = "grammar", []

        def structured(self, name, schema, instruction, image, tail, system, short_keys, max_tokens, stop, **more):
            self.shown.append((instruction, image, tail))
            if "Captain Ormerod" in instruction:
                return {"kind": "lead_in", "heading": 6, "title": "Chapter Two"}, {"out_tokens": 9, "total_s": 0.2}
            if "A stray line" in instruction:
                return {"kind": "none", "heading": 3, "title": ""}, {"out_tokens": 9, "total_s": 0.2}
            return {"kind": "section", "heading": 1, "title": "CHAPTER THREE"}, {"out_tokens": 9, "total_s": 0.2}
    novel = {"pages": [{"n": 1, "lines": [{"id": 1, "text": "A harbour is only ever lent to the ships that use it"}, {"id": 2, "text": "—CAPTAIN ORMEROD'S NOTES FOR THE PILOTS OF THE BAR"},
                                           {"id": 6, "text": "CHAPTER", "role": "heading"}, {"id": 7, "text": "TWO", "role": "heading"}, {"id": 8, "text": "I will not die today."}],
                        "figures": [{"after": 2}]},
                       {"n": 2, "lines": [{"id": 1, "text": "had they been successful."}, {"id": 3, "text": "Rhiannon is still ahead of me."}]},
                       {"n": 3, "lines": [{"id": 1, "text": "Chapter Three", "role": "heading"}, {"id": 2, "text": "The courtyard is full."}]}]}
    text = dict(outline.document_text(novel))
    assert "1.6: CHAPTER   [heading]" in text[1] and text[1].split("\n")[2] == "[a picture or ornament stands here]", text[1]
    listed = [{"page": 1, "line": 1, "level": 1, "title": "Captain Ormerod's Notes for the Pilots of the Bar"}, {"page": 1, "line": 6, "level": 1, "title": "Chapter Two"},
              {"page": 2, "line": 3, "level": 1, "title": "A stray line"}, {"page": 3, "line": 1, "level": 1, "title": "Chapter Three"}]
    look = Looks()
    got, more = outline.review_titles(look, [dict(x) for x in listed], novel, lambda n: b"jpeg-of-%d" % n)
    assert [(x["page"], x["line"], x["title"]) for x in got] == [(1, 1, "Chapter Two"), (3, 1, "Chapter Three")] and more["calls"] == 2, (got, more)
    assert look.shown[0][1] == b"jpeg-of-1" and "6: CHAPTER   [heading]" in look.shown[0][2] and '"Captain Ormerod\'s Notes for the Pilots of the Bar", at line 1' in look.shown[0][0]
    # the first pages are never left outside the structure: the model is asked what they are
    class Late:
        mode, asked, fail = "grammar", [], False

        def structured(self, name, schema, instruction, image, tail, system, short_keys, max_tokens, stop, **more):
            if name == "opening":
                self.asked.append(tail)
                if self.fail:
                    raise LLMError("no answer")
                return {"title": "Licencia y dedicatoria."}, {"out_tokens": 9, "total_s": 0.2}
            self.tails = getattr(self, "tails", []) + [tail]
            return {"sections": [{"page": 3, "line": 1, "level": 1, "title": "Capitulo primero"}]}, {"out_tokens": 20, "total_s": 1.0}
    short = {"pages": [{"n": n, "lines": [{"id": i, "text": f"linea {i} de la pagina {n}"} for i in range(1, 4)]} for n in range(1, 6)],
             "outline": {"sections": [], "prompt": "Una seccion por carta."}}
    late = Late()
    secs, info = outline.build(late, short, n_ctx=8192)
    assert [(s["page"], s["line"], s["title"]) for s in secs] == [(1, 1, "Licencia y dedicatoria"), (3, 1, "Capitulo primero")] and info["calls"] == 2
    assert "THE EDITOR'S NOTE" in late.tails[0] and "Una seccion por carta." in late.tails[0], "the editor's note for the model goes with the call"
    assert "pages 1 to 3" in late.asked[0] and "pagina 2" in late.asked[0] and "pagina 4" not in late.asked[0]
    late.fail = True
    secs, _ = outline.build(late, short, n_ctx=8192)
    assert (secs[0]["page"], secs[0]["line"]) == (1, 1) and secs[0]["title"].startswith("linea 1 de la pagina 1"), "and if that fails, its own first words, never a placeholder"
    # the model may not give sections of one branch the same title
    doc3 = {"pages": [{"n": n, "lines": [{"id": 1, "text": f"A la madre priora de {['Toledo', 'Avila', 'Toledo', 'Burgos'][n - 1]} salud"}]} for n in range(1, 5)]}
    got = outline.tidy([{"page": 2, "line": 1, "level": 2, "title": "Carta"}, {"page": 3, "line": 1, "level": 2, "title": "carta"}, {"page": 4, "line": 1, "level": 1, "title": "Cartas"}],
                       [{"id": "k", "page": 1, "line": 1, "level": 1, "title": "Cartas", "locked": True}], doc3)
    titles = [x["title"] for x in got]
    assert titles[:2] == ["Cartas", "Carta"] and titles[2].startswith("carta: A la madre priora de Toledo") and titles[3].startswith("Cartas: A la madre priora de Burgos"), titles
    same = outline.tidy([{"page": 1, "line": 1, "level": 1, "title": "Uno"}, {"page": 2, "line": 1, "level": 2, "title": "Nota"}, {"page": 3, "line": 1, "level": 1, "title": "Dos"}, {"page": 4, "line": 1, "level": 2, "title": "Nota"}], [], doc3)
    assert [x["title"] for x in same] == ["Uno", "Nota", "Dos", "Nota"], "the same title in different branches is fine"
    ok("structure: long documents go in parts; locked sections are kept exactly; the opening pages always get a section; no repeated titles in a branch")

    # one streamed call shows its sections one by one as the model writes them (ordinary keys and short ones)
    from app import llm
    srv, st, url = mock_llm.start()
    try:
        st.pace = 0.001
        live_doc = {"pages": [{"n": n, "lines": [{"id": 1, "text": f"Part {n}: March {n}", "role": "heading"}] + [{"id": i, "text": "Sowed beans and watched the frost.", "role": "text"} for i in range(2, 9)]}
                              for n in range(1, 7)], "outline": {"sections": []}}
        for sk in (False, True):
            sizes = []
            got, info = outline.build(llm.Client(url), live_doc, n_ctx=8192, grouping=False, short_keys=sk, hooks={"live": lambda f: sizes.append(len(f))})
            assert info["calls"] == 1 and sizes[:6] == [1, 2, 3, 4, 5, 6] and len(got) == 6, (sk, sizes)
        assert llm._so_far(llm.Client(url).squeezer("outline", outline.SCHEMA, False), '{"sections":[{"page":1,"line":1,"level":1,"title":"A"},{"page":2,"li')["sections"] == [{"page": 1, "line": 1, "level": 1, "title": "A"}]
    finally:
        srv.shutdown()
    # a request for everything: decided from the request alone; the full reply keeps every item, in its groups
    from app import tags as _tags
    srv, st, url = mock_llm.start()
    try:
        for sk in (False, True):
            c = llm.Client(url)
            assert _tags.intent_step(c, "find all instances of frost and organise them by time", sk)[0] is True and _tags.intent_step(c, "when is frost expected?", sk)[0] is False
            hits = [{"page": n, "why": "mentions the frost", "quotes": ["Mrs. Allbright says frost is likely"]} for n in range(1, 13)]
            got, _info = _tags.summary_step(c, "find all instances of frost and organise them by time", hits, 8192, sk, full=True)
            assert got["full"] and len(got["points"]) == 12 and [p["group"] for p in got["points"]] == ["Early in the notebook"] * 6 + ["Later"] * 6, got
        # more pages than one answer holds: the reply is written in parts, each told the groups so far; every page is
        # in it, filed under the same titles, and a last call writes the sentences that open it
        c = llm.Client(url)
        many = [{"page": n, "why": "mentions the frost", "quotes": ["Mrs. Allbright says frost is likely"] * 4} for n in range(1, 93)]
        parts, room = _tags.full_plan(many, 8192)
        assert len(parts) > 3 and sum(len(p) for p in parts) == 92 and room <= 8192 * 0.35 + 1, (len(parts), room)
        st.full_calls, st.lead_calls, seen = [], [], []
        got, _info = _tags.summary_step(c, "find all instances of frost and organise them by time", many, 8192, full=True, progress=lambda k, n: seen.append((k, n)))
        assert sorted({r["page"] for p in got["points"] for r in p["refs"]}) == list(range(1, 93)) and {p["group"] for p in got["points"]} == {"Early in the notebook", "Later"}, got["parts"]
        assert got["parts"] == len(parts) == len(st.full_calls) and len(st.lead_calls) == 1 and got["answer"] == "Frost is spoken of throughout the notebook.", (got["parts"], got["answer"])
        assert "THE GROUPS MADE SO FAR" not in st.full_calls[0] and "“Early in the notebook”; “Later”" in st.full_calls[1] and seen[0][0] == 1 and seen[-1] == (len(parts), len(parts))
        # a part whose answer still runs past its tokens is written in two halves, not given up
        st.full_cap, st.full_calls = 3, []
        got, _info = _tags.summary_step(c, "find all instances of frost and organise them by time", many[:10], 8192, full=True)
        assert sorted({r["page"] for p in got["points"] for r in p["refs"]}) == list(range(1, 11)) and got["parts"] >= 4, got["parts"]
        st.full_cap = 0
        # the pictures too: the page's picture goes with its text in the call, and the model is told how to use it
        st.search_seen = []
        _tags.search_step(c, [(1, "Mrs. Allbright says frost is likely")], "frost", image=b"\xff\xd8jpeg")
        _tags.search_step(c, [(1, "Mrs. Allbright says frost is likely")], "frost")
        assert ["<image" in x and "THE PICTURE of the page is attached" in x for x in st.search_seen[-2:]] == [True, False], st.search_seen[-2:]
        # everything asked for: a page may give many passages, and long ones
        assert _tags.SEARCH_FULL_SCHEMA["properties"]["hits"]["items"]["properties"]["quotes"]["maxItems"] == _tags.FULL_QUOTES == 24
        long_page = "Item one. " + "word " * 120 + "the end of it."
        assert _tags.check_quotes(long_page, [{"start": "Item one", "end": "the end of it"}], 24, _tags.FULL_QUOTE_LEN)[0] and not _tags.check_quotes(long_page, [{"start": "Item one", "end": "the end of it"}])[0]
    finally:
        srv.shutdown()
    # the editor's notes for a whole document go into the part of the prompt every page shares
    assert "Notes from the editor about this document (follow them where they apply): long s throughout" in schemas.doc_context({"notes": " long  s throughout "}) and "Notes from the editor" not in schemas.doc_context({})
    # abbreviations have a switch of their own; prompts from the library travel with the notes; old documents read as before
    assert schemas.abbr_on({"period": True, "abbrev": "expand"}) and not schemas.abbr_on({"period": True, "abbrev": "keep"}) and not schemas.abbr_on({"period": False}) and schemas.abbr_on({"period": False, "abbr": True})
    ctx = schemas.doc_context({"period": False, "abbr": True, "notes": "x", "parts": [{"name": "LS", "text": "long s is s"}, {"name": "LS", "text": "long s is s"}]})
    assert "Abbreviations: expand them" in ctx and ctx.endswith("(follow them where they apply): x long s is s") and "early modern Spanish" not in ctx
    assert "leave them exactly as written" in schemas.doc_context({"period": True, "abbr": False}) and schemas.page_note("", [{"name": "a", "text": "t"}]).endswith(": t")
    # a note keeps its lines: in what is stored, and in what the model is given
    assert schemas.note_text("  one  two \r\n\n\n three\n ") == "one two\n\nthree"
    ctx = schemas.doc_context({"notes": "First rule.\n- second  rule", "parts": [{"name": "A", "text": "x\ny"}]})
    assert ctx.endswith("(follow them where they apply):\nFirst rule.\n- second rule\nx\ny") and schemas.clean_parts([{"name": "A", "text": "x \n y"}]) == [{"name": "A", "text": "x\ny"}]
    assert schemas.page_note("a\nb") == "\n\nNote from the editor about this page (follow it where it applies):\na\nb"
    # nothing in the interface is lettered smaller than the least size (the one fitted to a line of handwriting apart)
    import re as _re
    web = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "app", "web")
    css, js = open(os.path.join(web, "app.css"), encoding="utf-8").read(), open(os.path.join(web, "app.js"), encoding="utf-8").read()
    small = [m for m in _re.findall(r"font-size:\s*([\d.]+)px", css + js) + _re.findall(r"font:\s*[^;{}]*?\s([\d.]+)px", css) if float(m) < 13]
    assert not small and "--min-font: 13px" in css, small
    # the table of contents of an export: the levels asked for, set in by their place among them
    toc_doc = {"name": "N", "pages": [{"n": 1, "lines": [{"id": 1, "text": "hello", "status": "ok"}]}], "outline": {"sections": [
        {"id": "a", "title": "Novel", "level": 1, "page": 1, "line": 1}, {"id": "b", "title": "Chapter One", "level": 2, "page": 1, "line": 1}, {"id": "c", "title": "A summary", "level": 3, "page": 1, "line": 1}]}}
    assert [(r["depth"], r["title"]) for r in exporter.contents(toc_doc, [1, 3])] == [(0, "Novel"), (1, "A summary")]
    assert "CONTENTS" in exporter.to_text(toc_doc, toc=[1, 2, 3]) and "    Chapter One" in exporter.to_text(toc_doc, toc=[1, 2, 3]) and "CONTENTS" not in exporter.to_text(toc_doc)
    assert "## Contents\n\n- Chapter One, 1\n" in exporter.to_markdown(toc_doc, toc=[2]) and "## Contents" not in exporter.to_markdown(toc_doc, toc=[])


def test_temperature_limit():
    """The limit: waiting between pages until the machine has cooled, and pausing the app's own model in place."""
    from app import thermal
    from app.pipeline import Engine
    from app.settings import Settings
    from app.store import Store
    assert thermal.over({"gpu": 84, "cpu": 60, "pressure": None}, 80, 0) and not thermal.over({"gpu": 79, "cpu": 99, "pressure": None}, 80, 0)
    assert thermal.over({"gpu": 76, "cpu": None, "pressure": None}, 80, 0, margin=5) and not thermal.over({"gpu": 74, "cpu": None, "pressure": None}, 80, 0, margin=5)
    assert thermal.over({"gpu": None, "cpu": None, "pressure": True}, 0, 90) and not thermal.over({"gpu": 95, "cpu": 95, "pressure": True}, 0, 0)
    assert set(thermal.read()) == {"gpu", "cpu", "pressure", "source"}
    tmp = tempfile.mkdtemp(prefix="traslado-heat-")
    st = Settings(os.path.join(tmp, "settings.json"))
    st.update({"advanced": {"temp_limit_gpu": 80}})
    eng = Engine(st, Store(os.path.join(tmp, "docs")))
    temps = iter([85, 83, 79, 76, 74])
    real = thermal.read
    seen = []
    thermal.read = lambda max_age=2.0: {"gpu": next(temps), "cpu": None, "pressure": None, "source": "test"}
    eng.stop.wait = lambda s: seen.append(eng.status["state"])           # no real sleeping in the test
    try:
        eng._cool()
        assert seen == ["cooling"] * 4, "it waits until five degrees below the limit, not just under it"
        assert "GPU at" in eng.status["message"]
        thermal.read = lambda max_age=2.0: {"gpu": None, "cpu": None, "pressure": None, "source": ""}
        eng._cool()
        assert "no effect" in eng.thermal_note
    finally:
        thermal.read = real
    if hasattr(__import__("signal"), "SIGSTOP") and os.path.exists("/proc"):
        import subprocess
        proc = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"])
        eng.managed.proc = proc
        state = lambda: open(f"/proc/{proc.pid}/stat").read().rsplit(")", 1)[1].split()[0]
        assert eng.managed.suspend(True) and wait_for(lambda: state() == "T", "the model process to stop") and eng.managed.suspended
        assert eng.managed.suspend(False) and wait_for(lambda: state() in "SR", "the model process to continue")
        eng.managed.suspend(True)
        eng.managed.stop()
        assert proc.wait(10) is not None, "a paused model is still shut down cleanly"
    ok("temperature limit: waits to cool between pages; the app's own model is paused in place and continued")


def test_no_model_yet():
    """With nothing set up, the app assumes it runs the model itself; when it cannot, it says so and waits."""
    from app.pipeline import Engine
    from app.settings import Settings
    from app.store import Store
    tmp = tempfile.mkdtemp(prefix="traslado-first-")
    st, store = Settings(os.path.join(tmp, "settings.json")), Store(os.path.join(tmp, "docs"))
    doc = store.create("Primer cuaderno")
    assert doc["options"]["period"] is True and doc["uid"] and doc["history"][0]["kind"] == "created"
    store.add_page(doc["id"], page_image(), ingest.thumbnail(page_image()))
    eng = Engine(st, store)
    eng.start()
    try:
        wait_for(lambda: eng.status["state"] == "nomodel", "the engine to report that there is no model")
        assert "Settings" in eng.status["message"] and store.get(doc["id"])["pages"][0]["state"] == "waiting"
    finally:
        eng.shutdown()
    ok("first run: no setup screen is needed; a missing model is reported and pages wait for it")


def test_default_model_download():
    """The default model: fetched on request into the data folder, picked up where an interrupted download
    stopped, and handed to the app when both files are there. The period rules know the x-shaped r."""
    import http.server, threading as _th
    from app import download
    assert download.DEFAULT_MODEL["files"][0]["name"] == "Qwen3.8-27B-Q4_K_M.gguf" and download.DEFAULT_MODEL["repo"]
    assert "looks like an x" in schemas.period_rules({"period": True}) and "hechar" in schemas.period_rules({"period": True})
    blobs = {"m.gguf": os.urandom(300000), "mmproj-m.gguf": os.urandom(50000)}
    seen = []

    class H(http.server.BaseHTTPRequestHandler):
        def log_message(self, *a): pass
        def do_GET(self):
            data = blobs[self.path.rsplit("/", 1)[-1].split("?")[0]]
            rng = self.headers.get("Range")
            seen.append(rng)
            start = int(rng.split("=")[1].rstrip("-")) if rng else 0
            self.send_response(206 if rng else 200)
            self.send_header("Content-Length", str(len(data) - start)); self.end_headers()
            self.wfile.write(data[start:])
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
    _th.Thread(target=srv.serve_forever, daemon=True).start()
    old = os.environ.get("TRASLADO_HOME")
    os.environ["TRASLADO_HOME"] = tempfile.mkdtemp(prefix="traslado-dl-")
    try:
        got = {}
        model = {"label": "Test", "repo": "r", "needs": "little", "files": [{"name": "m.gguf", "role": "model", "gb": 0.0003}, {"name": "mmproj-m.gguf", "role": "mmproj", "gb": 0.00005}]}
        d = download.Downloader(on_done=lambda paths, label: got.update(paths=paths, label=label), base=f"http://127.0.0.1:{srv.server_address[1]}/{{repo}}/{{name}}", model=model)
        assert d.state()["state"] == "idle" and not d.state()["present"]
        with open(d.paths()["model"] + ".part", "wb") as f:    # a download that was interrupted a third of the way
            f.write(blobs["m.gguf"][:100000])
        assert d.start() == ""
        wait_for(lambda: d.state()["state"] in ("done", "error"), "the download to finish", 20)
        st = d.state()
        assert st["state"] == "done" and st["present"] and st["got"] == st["total"] == 350000, st
        assert open(d.paths()["model"], "rb").read() == blobs["m.gguf"] and open(d.paths()["mmproj"], "rb").read() == blobs["mmproj-m.gguf"]
        assert seen[0] == "bytes=100000-" and seen[1] is None and got["label"] == "Test" and got["paths"]["mmproj"].endswith("mmproj-m.gguf"), seen
        # the app: offered in the state it reports, and used once it has arrived unless a model was chosen
        from app.settings import Settings
        from app.store import Store
        tmp = tempfile.mkdtemp(prefix="traslado-dl2-")
        sset = Settings(os.path.join(tmp, "settings.json"))
        app = create_app(sset, Store(os.path.join(tmp, "docs")))
        cl, H2 = app.test_client(), {"X-Traslado-Token": app.token}
        from app import hardware
        G = 1e9
        real_machine = hardware.machine
        hardware.machine = lambda exe=None, fresh=False: {"ram": 64 * G, "ram_free": 50 * G, "gpus": [], "gpu": 24 * G, "gpu_free": 23 * G, "gpu_name": "A 24 GB card", "unified": False, "kind": "gpu"}
        r = cl.get("/api/docs", headers=H2).get_json()["download"]
        hardware.machine = real_machine
        assert r["label"].startswith("Qwen3.8 27B") and r["gb"] > 17 and r["state"] == "idle" and r["wanted"], r
        app.downloader.on_done({"model": "/x/model.gguf", "mmproj": "/x/mmproj.gguf"}, "Qwen3.8 27B (4-bit)")
        assert sset.get()["backend"]["model_path"] == "/x/model.gguf" and sset.get()["backend"]["mmproj_path"] == "/x/mmproj.gguf"
        app.downloader.on_done({"model": "/y/other.gguf"}, "Other")
        assert sset.get()["backend"]["model_path"] == "/x/model.gguf", "a model already chosen is not replaced"
    finally:
        srv.shutdown()
        if old is None: os.environ.pop("TRASLADO_HOME", None)
        else: os.environ["TRASLADO_HOME"] = old
    ok("default model: Qwen3.8 27B 4-bit offered when there is none; the download resumes and the app then uses it")


def test_embedding_search():
    """Search by meaning with an embedding model: the document is prepared once, kept up to date page by page,
    and a question finds the pages that speak of it; without an embedding model the app says what to do."""
    from app import embed
    from app.settings import Settings
    from app.store import Store
    srv, st, url = mock_llm.start()
    tmp = tempfile.mkdtemp(prefix="traslado-find-")
    sset = Settings(os.path.join(tmp, "settings.json"))
    sset.update({"backend": {"mode": "remote", "url": url + "/v1", "model": "mock-vision-model"}})
    store = Store(os.path.join(tmp, "docs"))
    doc = store.create("Cartas")
    texts = [["Sali de la ciudad de Lima con mi madre", "y llegamos al puerto del Callao."],
             ["El navio zarpo con viento contrario", "y la tempestad duro tres dias en la mar."],
             ["Mi hermano enfermo de calenturas", "y el medico mando sangrarle dos veces."]]
    for lines in texts:
        store.add_page(doc["id"], page_image(), ingest.thumbnail(page_image()))
    def fill(d):
        for p, lines in zip(d["pages"], texts):
            p.update(state="ready", lines=[{"id": k + 1, "text": t, "draft": t, "status": "ok", "role": "text", "suggest": None} for k, t in enumerate(lines)])
    store.mutate(doc["id"], fill)
    assert [t for _i, t in embed.chunks(store.get(doc["id"])["pages"][0])] == [" ".join(texts[0])]
    app = create_app(sset, store)
    cl, H = app.test_client(), {"X-Traslado-Token": app.token}
    try:
        find = lambda q: cl.post(f"/api/docs/{doc['id']}/find", headers=H, json={"q": q}).get_json()
        assert cl.post(f"/api/docs/{doc['id']}/find", headers=H, json={"q": " "}).status_code == 400
        first = find("tempestad en la mar")
        assert first["state"] == "indexing", first
        wait_for(lambda: find("tempestad en la mar")["state"] == "ready", "the document to be prepared for searching", 30)
        r = find("tempestad en la mar")
        assert r["hits"] and r["hits"][0]["page"] == 2 and r["hits"][0]["line"] == 1 and "tempestad" in r["hits"][0]["why"], r
        assert find("medico calenturas hermano")["hits"][0]["page"] == 3
        calls = st.embed_calls
        find("Lima madre")
        assert st.embed_calls == calls + 1, "a prepared document costs one call a question"
        store.mutate(doc["id"], lambda d: d["pages"][0]["lines"][0].update(text="Sali de la villa de Potosi con mi madre"))
        again = find("Potosi")
        assert again["state"] == "indexing", again
        wait_for(lambda: find("Potosi")["state"] == "ready", "the changed page to be done again", 30)
        assert find("villa de Potosi")["hits"][0]["page"] == 1 and st.embed_calls <= calls + 6, "only the changed page is embedded again"
        st.embeddings = False                              # a server with no embedding model, and no engine of the app's own
        app.embedder.works.clear()
        store.mutate(doc["id"], lambda d: d["pages"][1]["lines"][0].update(text="El navio zarpo al alba"))
        wait_for(lambda: find("navio")["state"] in ("unavailable", "error"), "the app to say there is no embedding model", 30)
        r = find("navio")
        assert r["state"] == "unavailable" and ("--embedding" in r["error"] or r["error"] == "download"), r
        assert embed.EMBED_MODEL["repo"] == "Qwen/Qwen3-Embedding-0.6B-GGUF"
    finally:
        srv.shutdown()
    ok("search by meaning: an embedding index per document, updated page by page; a clear message when no embedding model is there")


def test_columns():
    """Two pages in one picture (or a page in columns): each column is transcribed on its own, left to right;
    a thin column of names beside the text does not split a page; the document can switch it off."""
    from PIL import Image as _I, ImageDraw as _D
    from app import detect
    one = page_image()
    two = _I.new("RGB", (one.width * 2 + 60, one.height), (244, 240, 228))
    two.paste(one, (0, 0)); two.paste(one, (one.width + 60, 0))
    cols = detect.columns(two)
    assert len(cols) == 2 and 440 <= cols[0][1] <= 560 and cols[0][0] == 0 and cols[1][1] == 1000, cols
    assert detect.columns(one) == [], "a single page is one column"
    srv, st, url = mock_llm.start()
    app = create_app()
    app.engine.start()
    cl = app.test_client()
    H = {"X-Traslado-Token": app.token}
    try:
        assert cl.post("/api/backend/test", headers=H, json={"mode": "remote", "url": url + "/v1"}).get_json()["ok"]
        r = cl.post("/api/docs", headers=H, data={"files": [(io.BytesIO(as_bytes(two, "PNG")), "spread.png")]}, content_type="multipart/form-data")
        doc_id = r.get_json()["doc"]["id"]
        get_doc = lambda: cl.get(f"/api/docs/{doc_id}", headers=H).get_json()
        doc = wait_for(lambda: (lambda d: d["doc"] if d["summary"]["ready"] == 1 else None)(get_doc()), "the spread to be transcribed")
        p = doc["pages"][0]
        reads = [b for b in st.bodies if "Transcribe this column only" in json.dumps(b)]
        assert len(reads) == 2 and "column 1 of 2" in json.dumps(reads[0]) and "column 2 of 2" in json.dumps(reads[1]), len(reads)
        assert p["columns"] == [list(c) for c in cols] and len(p["lines"]) == 16 and [l["id"] for l in p["lines"]] == list(range(1, 17))
        left, right = p["lines"][:8], p["lines"][8:]
        assert all(l["right"] <= cols[0][1] + 5 for l in left) and all(l["left"] >= cols[1][0] - 5 for l in right), "each column's lines lie in its own half"
        assert [l["text"] for l in left] == [l["text"] for l in right] and p["boxes"] == "image"
        # switched off for the document: the picture is transcribed in one go
        before = len(st.bodies)
        cl.patch(f"/api/docs/{doc_id}", headers=H, json={"options": dict(doc["options"], columns="off")})
        cl.post(f"/api/docs/{doc_id}/pages/1/reread", headers=H)
        doc = wait_for(lambda: (lambda d: d["doc"] if d["summary"]["ready"] == 1 and d["doc"]["pages"][0].get("columns") == [] else None)(get_doc()), "the spread to be transcribed whole")
        assert not any("Transcribe this column only" in json.dumps(b) for b in st.bodies[before:]) and len(doc["pages"][0]["lines"]) == 8
    finally:
        srv.shutdown()
    ok("columns: two pages in one picture are transcribed one after the other, each in its own half")


def test_updates():
    """The update check: versions compare as numbers, the installer for this computer is picked, a failure is a
    sentence and never an exception, nothing is asked without a repository, and a skipped version stays quiet."""
    import urllib.error
    from app import update, __version__ as mine
    assert update.newer("v99.0.0") and not update.newer("v" + mine) and not update.newer("v0.0.1") and not update.newer("nightly")
    assert update.newer("0.10.0", "0.9.9") and not update.newer("0.9.9", "0.10.0")
    assert update.valid_repo("ana/traslado") and not update.valid_repo("") and not update.valid_repo("ana/tras lado") and not update.valid_repo("../x/y")
    assets = [{"name": "Traslado-99.0.0-arm64.dmg", "browser_download_url": "https://github.com/a/t/releases/download/v99.0.0/Traslado-99.0.0-arm64.dmg", "size": 5},
              {"name": "Traslado-99.0.0-x64.dmg", "browser_download_url": "https://github.com/a/t/releases/download/v99.0.0/Traslado-99.0.0-x64.dmg", "size": 6},
              {"name": "Traslado-99.0.0-win-x64-Setup.exe", "browser_download_url": "https://github.com/a/t/releases/download/v99.0.0/Traslado-99.0.0-win-x64-Setup.exe", "size": 7},
              {"name": "Evil-arm64.dmg", "browser_download_url": "http://elsewhere.example/Evil-arm64.dmg", "size": 1}]
    assert update.pick_asset(assets, "Darwin", "arm64")["size"] == 5 and update.pick_asset(assets, "Darwin", "x64")["size"] == 6
    assert update.pick_asset(assets, "Windows", "x64")["size"] == 7 and update.pick_asset(assets, "Linux", "x64") is None
    assert update.pick_asset(assets[3:], "Darwin", "arm64") is None, "only GitHub's own addresses are offered"
    app = create_app()
    cl = app.test_client()
    H = {"X-Traslado-Token": app.token}
    up = app.updates
    asked = []
    release = {"tag_name": "v99.0.0", "html_url": "https://github.com/a/t/releases/tag/v99.0.0", "body": "New things.", "assets": assets}
    up.fetch = lambda url: (asked.append(url), release)[1]
    # no repository in this copy: nothing is asked, nothing is shown
    up.repo = ""
    assert not up.enabled() and cl.post("/api/update/check", headers=H).get_json()["update"]["found"] is None and not asked
    assert cl.get("/api/state", headers=H).get_json()["update"]["repo"] == ""
    up.repo = "a/t"
    st = cl.post("/api/update/check", headers=H).get_json()["update"]
    assert asked == ["https://api.github.com/repos/a/t/releases/latest"] and st["found"]["version"] == "99.0.0" and st["show"] and st["current"] == mine
    assert cl.get("/api/docs", headers=H).get_json()["update"]["show"]
    assert up.link("page") == release["html_url"] and (up.link("asset") or "").startswith("https://github.com/")
    # "Skip this version": quiet until a newer one
    assert cl.post("/api/update/skip", headers=H).get_json()["update"]["show"] is False
    release["tag_name"] = "v99.1.0"
    assert cl.post("/api/update/check", headers=H).get_json()["update"]["show"] is True
    # the same version, or an older one: nothing
    release["tag_name"] = "v" + mine
    st = cl.post("/api/update/check", headers=H).get_json()["update"]
    assert st["found"] is None and not st["show"] and not st["error"] and up.link("asset") is None
    assert cl.post("/api/update/open", headers=H, json={"what": "asset"}).status_code == 400
    # no release yet / private, and no network: a sentence
    def gone(url): raise urllib.error.HTTPError(url, 404, "Not Found", {}, None)
    up.fetch = gone
    assert "private" in cl.post("/api/update/check", headers=H).get_json()["update"]["error"]
    def offline(url): raise OSError("no route")
    up.fetch = offline
    assert "could not be reached" in cl.post("/api/update/check", headers=H).get_json()["update"]["error"]
    # the switch
    assert up.enabled()
    assert cl.post("/api/settings", headers=H, json={"check_updates": False}).get_json()["update"]["on"] is False and not up.enabled()
    from app import repo as _repo
    assert _repo.REPO == "" or update.valid_repo(_repo.REPO)
    ok("updates: a newer release is found, offered once per version, and failures are plain sentences")


def test_context_fit():
    """Calls over a document's text are sized by how many tokens the text really is for the model, not by a guess:
    measured with the server's tokenizer, and when a call is refused as longer than the context, the text is
    divided again and the call repeated."""
    import re as _re
    from app import llm, outline
    said = "The server returned an error: HTTP 400: request (16448 tokens) exceeds the available context size (16384 tokens), try increasing it"
    assert llm.overflow(LLMError(said)) == (16448, 16384) and llm.overflow(LLMError("The server refused the access key.")) is None
    assert llm.overflow(LLMError("This model's maximum context length is 8192 tokens. However, you requested 9000 tokens")) == (9000, 8192)
    assert llm.overflow(LLMError("HTTP 400: the prompt is too long for the context window")) == (0, 0)

    class Tight:
        """A model for which this text is 1.5 characters a token, and a server that refuses what does not fit."""
        mode = "grammar"

        def __init__(self, ctx):
            self.ctx, self.sent, self.refused = ctx, [], 0

        def structured(self, name, schema, instruction, image, tail, system, short_keys, max_tokens, stop, **more):
            asked = int((len(instruction) + len(tail) + len(system)) / 1.5)
            if asked > self.ctx:
                self.refused += 1
                raise LLMError(f"The server returned an error: HTTP 400: request ({asked} tokens) exceeds the available context size ({self.ctx} tokens), try increasing it")
            if name == "opening":
                return {"title": "Principio"}, {"out_tokens": 5, "total_s": 0.1}
            if name == "group":
                return {"parts": [], "fold": [], "drop": []}, {"out_tokens": 5, "total_s": 0.1}
            self.sent.append(tail)
            pages = sorted({int(x) for x in _re.findall(r"^(\d+)\.1: ", tail.split("THE TEXT", 1)[1], _re.M)})
            return {"sections": [{"page": p, "line": 1, "level": 1, "title": f"Carta {p}"} for p in pages]}, {"out_tokens": 50, "total_s": 1.0}
    doc = {"pages": [{"n": n, "lines": [{"id": i, "text": f"linea {i} de la pagina {n} " + "palabra " * 9} for i in range(1, 31)]} for n in range(1, 61)],
           "outline": {"sections": []}}
    llm.FIT["cpt"] = 3.0                                   # what the app assumed until 0.26.0
    tight = Tight(16384)
    secs, info = outline.build(tight, doc, n_ctx=16384)
    seen = [int(x) for t in tight.sent for x in _re.findall(r"^(\d+)\.1: ", t.split("THE TEXT", 1)[1], _re.M)]
    assert tight.refused >= 1 and seen == list(range(1, 61)), (tight.refused, seen[:5])
    assert [s["page"] for s in secs] == list(range(1, 61)) and info["calls"] == len(tight.sent) + 1 and llm.cpt() < 3.0, (info, len(tight.sent), llm.cpt(), len(secs))
    # one page that is longer than the context by itself: shown with shorter lines; never an endless loop
    llm.FIT["cpt"] = 3.0
    big = {"pages": [{"n": 1, "lines": [{"id": i, "text": "palabra " * 14} for i in range(1, 400)]}], "outline": {"sections": []}}
    one = Tight(9000)
    secs, info = outline.build(one, big, n_ctx=9000)
    assert one.refused >= 1 and len(one.sent) == 1 and secs and secs[0]["page"] == 1
    llm.FIT["cpt"] = 3.0
    try:
        outline.build(Tight(300), big, n_ctx=300)
        raise AssertionError("a context too small for the instructions has to end in a message")
    except LLMError as e:
        assert "context" in str(e) and "Settings" in str(e), str(e)
    # through the app: the tokenizer is asked first (here it says 4 characters a token while the server counts
    # 1.2), the search step that is refused is taken in halves, and the search still finishes
    llm.FIT["cpt"] = 2.4
    srv, st, url = mock_llm.start()
    app = create_app()
    app.engine.start()
    cl = app.test_client()
    H = {"X-Traslado-Token": app.token}
    try:
        assert cl.post("/api/backend/test", headers=H, json={"mode": "remote", "url": url + "/v1"}).get_json()["ok"]
        files = [(io.BytesIO(as_bytes(page_image(), "PNG")), f"p{k:02d}.png") for k in range(1, 13)]
        doc_id = cl.post("/api/docs", headers=H, data={"files": files}, content_type="multipart/form-data").get_json()["doc"]["id"]
        get = lambda: cl.get(f"/api/docs/{doc_id}", headers=H).get_json()
        wait_for(lambda: get()["summary"]["ready"] == 12 and get()["doc"]["outline"].get("state") in ("ready", "error"), "twelve pages to be transcribed", 120)
        chars = sum(len(l["text"]) for p in get()["doc"]["pages"] for l in p["lines"])
        st.ctx_limit, st.real_cpt = int(chars / 1.2 * 0.3) + 1200, 1.2      # the whole text at once cannot fit
        app.engine.client = None
        assert cl.post("/api/backend/test", headers=H, json={"mode": "remote", "url": url + "/v1"}).get_json()["ok"]
        cl.post(f"/api/docs/{doc_id}/jobs", headers=H, json={"kind": "search", "query": "when is it too cold to plant?"})
        job = wait_for(lambda: (lambda j: j if j.get("state") in ("done", "error") else None)(get()["doc"]["jobs"].get("search") or {}), "the search", 60)
        assert job["state"] == "done" and getattr(st, "refused", 0) >= 1 and job["total"] >= 2, (job.get("error"), getattr(st, "refused", 0), job.get("total"))
        assert llm.cpt() < 3.6, llm.cpt()
    finally:
        llm.FIT["cpt"] = 2.4
        srv.shutdown()
    ok("context: text calls are sized by real token counts; a call that does not fit is divided and repeated")


def test_call_given_up():
    """A call in progress is given up at once from another thread, by both ways of ending the connection: the
    ordinary one, and the one Windows needs (closing the socket itself), which is tried here on any system."""
    import threading as _th
    from app import llm
    srv, st, url = mock_llm.start(delay=6.0)
    try:
        st.delay = 0
        c = Client(url)
        c.probe()
        st.delay = 6.0
        # Shutting the connection down wakes the waiting read on macOS and Linux but not on Windows (that is the
        # bug this check was written for), so on Windows only the way the app uses there is expected to work.
        for hard in ((True,) if os.name == "nt" else (False, True)):
            was, llm.HARD_CLOSE = llm.HARD_CLOSE, hard
            try:
                stop, got = _th.Event(), {}
                th = _th.Thread(target=lambda: got.update(c.chat([{"role": "user", "content": "hola"}], stop=stop)))
                t0 = time.time()
                th.start()
                time.sleep(0.5)
                stop.set()
                th.join(4.0)
                took = time.time() - t0
                assert not th.is_alive() and took < 3.0 and got.get("error") == "stopped", (hard, took, got.get("error"))
            finally:
                llm.HARD_CLOSE = was
        # given up before it began (the page was asked for again while it was still being prepared): nothing is sent
        gone, n0, t0 = _th.Event(), len(st.bodies), time.time()
        gone.set()
        r = c.chat([{"role": "user", "content": "hola"}], stop=gone)
        assert r["error"] == "stopped" and time.time() - t0 < 1.0 and len(st.bodies) == n0, (r["error"], time.time() - t0)
        # and when the connection does not let go at all (a system where cutting it does not wake the read):
        # the caller still has its answer within about a second, and the call left behind is not waited for
        was_cut, llm._cut = llm._cut, lambda sk: None
        st.delay = 3.0
        try:
            stop, got = _th.Event(), {}
            th = _th.Thread(target=lambda: got.update(c.chat([{"role": "user", "content": "hola"}], stop=stop, on_text=lambda t: got.setdefault("late", t))))
            t0 = time.time()
            th.start()
            time.sleep(0.5)
            stop.set()
            th.join(5.0)
            took = time.time() - t0
            assert not th.is_alive() and took < 2.0 and got.get("error") == "stopped", (took, got.get("error"))
            time.sleep(max(0.0, 3.8 - (time.time() - t0)))        # by now the call left behind has had its answer
            assert "late" not in got, "text from a call left behind is not passed on"
        finally:
            llm._cut = was_cut
        st.delay = 0
        st.delay = 0
        r = c.chat([{"role": "user", "content": "hola"}], stop=_th.Event())      # and the client still works afterwards
        assert not r["error"], r["error"]
    finally:
        srv.shutdown()
    ok("a call in progress is given up at once, by shutting the connection down and by closing it (Windows)")


def test_fitting_and_models():
    """A model is started in a way that fits the computer: all on the graphics card, shared with ordinary memory, or on
    the processor; only the impossible is refused. The context has a floor. Of the models on offer, the one that suits
    the computer's memory is the one offered, and any of them can be fetched from the list."""
    import struct, http.server, json as _json, threading as _th
    from app import hardware as hw, download, llama_runtime
    from app.settings import Settings
    from app.store import Store
    G = 1e9
    # what llama.cpp says about the graphics devices
    devs = hw.parse_devices("Available devices:\n  Vulkan0: NVIDIA GeForce RTX 3070 (8192 MiB, 7300 MiB free)\n  MTL0: Apple M2 (10922 MiB, 10922 MiB free)\nnoise\n")
    assert [d["id"] for d in devs] == ["Vulkan0", "MTL0"] and devs[0]["free"] == 7300 << 20 and devs[0]["name"] == "NVIDIA GeForce RTX 3070"
    assert hw.parse_devices("") == [] and hw.ram()[0] > 0
    # a laptop: the graphics built into the processor report the ordinary memory as theirs (Vulkan). The card with its
    # own memory is the one to use, whatever its size; on Windows the integrated one was taken and its size shown.
    lap = "  Vulkan0: Intel(R) UHD Graphics (16263 MiB, 15800 MiB free)\n  Vulkan1: NVIDIA GeForce RTX 4060 Laptop GPU (8188 MiB, 7300 MiB free)\n"
    real_dev, real_mac = hw.devices, hw.IS_MAC
    try:
        hw.IS_MAC = False                     # a Windows laptop, on whatever system the check runs (on a Mac, memory is shared)
        hw.devices = lambda exe, fresh=False: hw.parse_devices(lap)
        m = hw.machine("x")
        assert m["kind"] == "gpu" and m["gpu_name"].startswith("NVIDIA") and m["gpu_id"] == "Vulkan1" and hw.gib(m["gpu"]) == "8.0 GB", m
        hw.devices = lambda exe, fresh=False: hw.parse_devices("  Vulkan0: AMD Radeon(TM) Graphics (12000 MiB, 11000 MiB free)\n")
        assert hw.machine("x")["kind"] == "cpu", "integrated graphics alone: planned as the processor"
    finally:
        hw.devices, hw.IS_MAC = real_dev, real_mac
    # the header of a model file: read without the weights, long lists stepped over
    def s8(t): b = t.encode(); return struct.pack("<Q", len(b)) + b
    kv = [("general.architecture", 8, s8("qwen")), ("tokenizer.tokens", 9, struct.pack("<IQ", 8, 3) + s8("a") + s8("bc") + s8("d")),
          ("tokenizer.scores", 9, struct.pack("<IQ", 6, 3) + struct.pack("<3f", 1, 2, 3)),
          ("qwen.block_count", 4, struct.pack("<I", 32)), ("qwen.embedding_length", 4, struct.pack("<I", 4096)),
          ("qwen.attention.head_count", 4, struct.pack("<I", 32)), ("qwen.attention.head_count_kv", 4, struct.pack("<I", 8))]
    path = os.path.join(tempfile.mkdtemp(prefix="traslado-gguf-"), "m.gguf")
    with open(path, "wb") as f:
        f.write(b"GGUF" + struct.pack("<IQQ", 3, 0, len(kv)) + b"".join(s8(k) + struct.pack("<I", t) + v for k, t, v in kv) + b"\0" * 64)
    info = hw.gguf_info(path)
    assert info["block_count"] == 32 and info["attention.head_count_kv"] == 8 and info["general.architecture"] == "qwen", info
    assert hw.kv_per_token(info, 40 * G) == 32 * 8 * 256 * 2, "32 layers x 8 heads x (128 + 128) x 2 bytes"
    assert hw.kv_per_token(info, 6 * G) == 50_000, "capped in proportion to the model's size"
    assert hw.gguf_info(__file__) == {} and hw.kv_per_token({}, 12 * G) == 100_000
    # the three ways to run, and the one refusal
    card8 = {"ram": 32 * G, "ram_free": 24 * G, "gpus": [], "gpu": 8.6 * G, "gpu_free": 7.6 * G, "unified": False, "kind": "gpu"}
    card24 = dict(card8, gpu=24 * G, gpu_free=23 * G)
    nocard = {"ram": 16 * G, "ram_free": 11 * G, "gpus": [], "gpu": 0, "gpu_free": 0, "unified": False, "kind": "cpu"}
    mac32 = {"ram": 32 * G, "ram_free": 24 * G, "gpus": [], "gpu": 32 * G * hw.MAC_SHARE, "gpu_free": 23 * G, "unified": True, "kind": "mac"}
    tiny = {"ram": 8 * G, "ram_free": 5 * G, "gpus": [], "gpu": 0, "gpu_free": 0, "unified": False, "kind": "cpu"}
    big = hw.needs(17.4 * G, 0.9 * G, 145_000, 16384, 64)
    small = hw.needs(3.0 * G, 0.7 * G, 25_000, 16384, 32)
    p = hw.plan(big, card24);  assert p["mode"] == "gpu" and p["fits"] and p["on_gpu"] == 1.0 and "graphics card" in p["text"], p
    p = hw.plan(big, card8);   assert p["mode"] == "shared" and p["fits"] and 0.1 < p["on_gpu"] < 0.5 and "slower" in p["text"], p
    p = hw.plan(small, card8); assert p["mode"] == "gpu" and p["max_ctx"] >= 32768 and p["good_ctx"] == 16384, p
    p = hw.plan(small, card8, "cpu"); assert p["mode"] == "cpu" and "kept off" in p["text"], p
    p = hw.plan(small, nocard); assert p["mode"] == "cpu" and p["fits"] and "slow" in p["text"], p
    p = hw.plan(big, nocard);  assert p["mode"] == "no" and not p["fits"] and p["hard"] and p["max_ctx"] == 0 and p["good_ctx"] == hw.MIN_CTX, p
    p = hw.plan(big, mac32);   assert p["mode"] == "gpu" and p["fits"] and not p["hard"], p
    p = hw.plan(hw.needs(17.4 * G, 0.9 * G, 145_000, 65536, 64), mac32)
    assert not p["fits"] and not p["hard"] and "smaller context" in p["text"] and hw.MIN_CTX <= p["good_ctx"] <= 16384 and p["max_ctx"] < 65536, p
    # which of the three models suits which computer
    pick = lambda m: download.recommend(m)[0]
    assert (pick(card24), pick(mac32), pick(card8), pick(nocard), pick(tiny)) == ("qwen3.8-27b", "qwen3.8-27b", "qwen3.5-4b", "qwen3.5-4b", "qwen3.5-4b"), \
        (pick(card24), pick(mac32), pick(card8), pick(nocard), pick(tiny))
    assert [m["id"] for m in download.CATALOG] == ["qwen3.8-27b", "qwen3.5-9b", "qwen3.5-4b"] and all(len(m["files"]) == 2 for m in download.CATALOG)
    # how the engine is told to place the model
    tmp = tempfile.mkdtemp(prefix="traslado-fit-")
    sset = Settings(os.path.join(tmp, "settings.json"))
    mg = llama_runtime.ManagedServer(sset)
    real = hw.machine
    try:
        hw.machine = lambda exe=None, fresh=False: card8
        mg._fit_known["new"] = "--fit-target MiB --device <dev1,dev2,..>"
        mg._fit_known["old"] = ""
        a = mg._placement("new", path, "", 16384)
        assert a[:2] == ["--fit", "on"] and a[2] == "--fit-target" and int(a[3]) >= 900 and "-ngl" not in a and mg.placed["by"] == "llama.cpp", a
        assert mg._placement("old", path, "", 16384) == ["-ngl", "99"], "an older llama-server and a model that fits: all on the card"
        laptop = dict(card8, gpu_id="Vulkan1", gpus=[{"id": "Vulkan0", "name": "Intel(R) UHD Graphics", "integrated": True},
                                                     {"id": "Vulkan1", "name": "NVIDIA GeForce RTX 4060 Laptop GPU", "integrated": False}])
        hw.machine = lambda exe=None, fresh=False: laptop
        a = mg._placement("new", path, "", 16384)
        assert a[:2] == ["--device", "Vulkan1"] and "--fit" in a, ("only the card with its own memory is given to llama.cpp", a)
        hw.machine = lambda exe=None, fresh=False: nocard
        assert mg._placement("new", path, "", 16384) == ["-ngl", "0"] and mg.placed["mode"] == "cpu"
        hw.machine = lambda exe=None, fresh=False: card8
        sset.update({"advanced": dict(sset.get()["advanced"], gpu="cpu")})
        assert mg._placement("new", path, "", 16384) == ["-ngl", "0"], "kept off the card when the settings say so"
        # the app: the context floor, the list with its advice, and a download from the list
        app = create_app(Settings(os.path.join(tmp, "s2.json")), Store(os.path.join(tmp, "docs")))
        cl, H = app.test_client(), {"X-Traslado-Token": app.token}
        assert cl.post("/api/settings", headers=H, json={"advanced": {"ctx": 2048, "gpu": "nonsense"}}).get_json()["advanced"]["ctx"] == hw.MIN_CTX
        assert cl.post("/api/settings", headers=H, json={"advanced": {"gpu": "cpu"}}).get_json()["advanced"]["gpu"] == "cpu"
        cl.post("/api/settings", headers=H, json={"advanced": {"gpu": "auto"}})
        cat = cl.get("/api/models/catalog", headers=H).get_json()
        assert cat["pick"] == "qwen3.5-4b" and [i["recommended"] for i in cat["items"]] == [False, False, True] and cat["min_ctx"] == 8192, cat["pick"]
        assert cat["items"][0]["plan"]["mode"] == "shared" and cat["machine"]["gpu"] == 8.0 and cat["now"] is None and not any(i["present"] for i in cat["items"])
        assert cl.get("/api/docs", headers=H).get_json()["download"]["id"] == "qwen3.5-4b", "with no model, the one offered is the one that suits this computer"
        assert cl.post("/api/model/download", headers=H, json={"id": "nope"}).status_code == 400
    finally:
        hw.machine = real
    # a file that is not under the name the list gives: found in the repository's listing, by what it is
    blobs = {"real-Q4_K_M.gguf": os.urandom(4000), "mmproj-F16.gguf": os.urandom(900)}
    class Hd(http.server.BaseHTTPRequestHandler):
        def log_message(self, *a): pass
        def do_GET(self):
            name = self.path.rsplit("/", 1)[-1].split("?")[0]
            if self.path.startswith("/api/"):
                repo = self.path.split("/api/", 1)[1]
                names = ["README.md", "real-Q8_0.gguf", "real-Q4_K_M.gguf"] + (["mmproj-Q8_0.gguf", "mmproj-F16.gguf"] if repo == "other/repo" else [])
                data = _json.dumps({"siblings": [{"rfilename": n} for n in names]}).encode()
            elif name in blobs and ("/other/repo/" in self.path or "mmproj" not in name):
                data = blobs[name]
            else:
                self.send_response(404); self.end_headers(); return
            self.send_response(200); self.send_header("Content-Length", str(len(data))); self.end_headers(); self.wfile.write(data)
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Hd)
    _th.Thread(target=srv.serve_forever, daemon=True).start()
    old = os.environ.get("TRASLADO_HOME")
    os.environ["TRASLADO_HOME"] = tempfile.mkdtemp(prefix="traslado-dl3-")
    try:
        base = f"http://127.0.0.1:{srv.server_address[1]}"
        model = {"id": "t", "label": "Test", "repo": "main/repo", "also": ["other/repo"], "needs": "little", "kv": 1, "about": "",
                 "files": [{"name": "listed-name.gguf", "role": "model", "gb": 0.000004}, {"name": "mmproj-listed.gguf", "role": "mmproj", "gb": 0.0000009}]}
        got = {}
        d = download.Downloader(on_done=lambda paths, label, use: got.update(paths=paths, use=use), base=base + "/{repo}/{name}", model=model, listing=base + "/api/{repo}")
        assert d.start(model, use=True) == ""
        wait_for(lambda: d.state()["state"] in ("done", "error"), "the download to finish", 20)
        assert d.state()["state"] == "done" and got["use"] is True, d.state()
        assert open(got["paths"]["model"], "rb").read() == blobs["real-Q4_K_M.gguf"] and open(got["paths"]["mmproj"], "rb").read() == blobs["mmproj-F16.gguf"]
        assert got["paths"]["model"].endswith("listed-name.gguf"), "kept under the name the list gives, wherever it came from"
    finally:
        srv.shutdown()
        if old is None: os.environ.pop("TRASLADO_HOME", None)
        else: os.environ["TRASLADO_HOME"] = old
    ok("fitting: card, shared or processor by the computer's memory; a context floor; the model offered suits the computer")


def test_manual_start_and_queue():
    """An imported document is left alone until it is asked for. What is asked for shows in the queue as the request
    that was made (one entry for "these pages", however many), the newest request is worked on first, and a request
    can be moved or called off."""
    from app.settings import Settings
    from app.store import Store
    srv, st, url = mock_llm.start(delay=0.0)
    tmp = tempfile.mkdtemp(prefix="traslado-queue-")
    app = create_app(Settings(os.path.join(tmp, "settings.json")), Store(os.path.join(tmp, "docs")), manual=True)
    app.engine.start()
    cl = app.test_client()
    H = {"X-Traslado-Token": app.token}
    try:
        assert cl.get("/api/state", headers=H).get_json()["advanced"]["auto_transcribe"] is False, "off as it ships"
        assert cl.post("/api/backend/test", headers=H, json={"mode": "remote", "url": url + "/v1"}).get_json()["ok"]
        files = lambda k: [(io.BytesIO(as_bytes(page_image(), "PNG")), f"p{i:02d}.png") for i in range(1, k + 1)]
        a = cl.post("/api/docs", headers=H, data={"files": files(6), "name": "A"}, content_type="multipart/form-data").get_json()["doc"]["id"]
        b = cl.post("/api/docs", headers=H, data={"files": files(3), "name": "B"}, content_type="multipart/form-data").get_json()["doc"]["id"]
        get = lambda d: cl.get(f"/api/docs/{d}", headers=H).get_json()
        calls = len(st.bodies)
        time.sleep(2.5)
        da = get(a)
        assert [p["state"] for p in da["doc"]["pages"]] == ["new"] * 6 and da["summary"]["fresh"] == 6 and da["summary"]["active"] == 0, da["summary"]
        assert len(st.bodies) == calls and cl.get("/api/queue", headers=H).get_json()["items"] == [], "nothing was sent to the model"
        # two requests, the model slow enough to look at the line
        st.delay = 1.2
        assert cl.post(f"/api/docs/{a}/reread", headers=H, json={"pages": [1, 2, 3, 4, 5, 6]}).status_code == 200
        time.sleep(0.4)
        assert cl.post(f"/api/docs/{b}/reread", headers=H, json={"pages": [1, 2]}).status_code == 200
        q = cl.get("/api/queue", headers=H).get_json()["items"]
        assert [(i["name"], i["kind"], i["left"]) for i in q] == [("B", "transcribe", 2), ("A", "transcribe", 6)], q
        # each request says how far it has come and, once a page's time is known, what it needs and when it is done:
        # a later request ends after the ones before it
        assert all(0.0 <= i["frac"] <= 1.0 and i["total"] >= i["left"] for i in q) and "work" not in q[0] and "started" not in q[0], q
        app.engine._measure(10.0)
        q2 = cl.get("/api/queue", headers=H).get_json()["items"]
        assert all(i["left_s"] is not None and i["eta_s"] is not None for i in q2) and q2[1]["eta_s"] >= q2[0]["eta_s"] + q2[1]["left_s"] - 0.2 and q2[0]["eta_s"] == q2[0]["left_s"], q2
        assert get(b)["doc"]["pages"][2]["state"] == "new", "the page of B that was not asked for stays as it was"
        wait_for(lambda: get(b)["doc"]["pages"][0]["state"] in ("reading", "checking", "ready"), "the newest request to be started", 30)
        assert get(a)["summary"]["ready"] <= 1, "A, asked for first, waits behind the request made after it"
        # "do it first" for A; then B is called off
        ia = next(i for i in cl.get("/api/queue", headers=H).get_json()["items"] if i["name"] == "A")
        q = cl.post("/api/queue", headers=H, json={"doc": a, "q": ia["q"], "action": "first"}).get_json()["items"]
        assert [i["name"] for i in q] == ["A", "B"], q
        q = cl.post("/api/queue", headers=H, json={"doc": a, "q": ia["q"], "action": "last"}).get_json()["items"]
        assert [i["name"] for i in q] == ["B", "A"], q
        ib = next(i for i in q if i["name"] == "B")
        q = cl.post("/api/queue", headers=H, json={"doc": b, "q": ib["q"], "action": "cancel"}).get_json()["items"]
        assert [i["name"] for i in q] == ["A"], q
        assert all(p["state"] in ("new", "ready") for p in get(b)["doc"]["pages"]), [p["state"] for p in get(b)["doc"]["pages"]]
        assert cl.post("/api/queue", headers=H, json={"doc": b, "q": ib["q"], "action": "cancel"}).status_code == 400
        st.delay = 0.0
        wait_for(lambda: get(a)["summary"]["ready"] == 6, "A to be transcribed", 90)
        assert all(i["kind"] == "outline" for i in cl.get("/api/queue", headers=H).get_json()["items"]), "nothing but the structure is left in line"
        # a keyword list asked for while pages are in line is the newest request, so it goes first
        st.delay = 1.0
        cl.post(f"/api/docs/{b}/reread", headers=H, json={"pages": [1, 2, 3]})
        time.sleep(0.3)
        cl.post(f"/api/docs/{a}/jobs", headers=H, json={"kind": "vocab"})
        q = cl.get("/api/queue", headers=H).get_json()["items"]
        assert [(i["name"], i["kind"]) for i in q if i["kind"] != "outline"][:2] == [("A", "vocab"), ("B", "transcribe")], q
        st.delay = 0.0
        wait_for(lambda: get(b)["summary"]["ready"] == 3 and (get(a)["doc"]["jobs"].get("vocab") or {}).get("state") == "done", "the rest to finish", 90)
        # with the setting on, a document is transcribed as it arrives, as before
        cl.post("/api/settings", headers=H, json={"advanced": {"auto_transcribe": True}})
        c = cl.post("/api/docs", headers=H, data={"files": files(2), "name": "C"}, content_type="multipart/form-data").get_json()["doc"]["id"]
        wait_for(lambda: get(c)["summary"]["ready"] == 2, "C to be transcribed without being asked", 60)
    finally:
        app.engine.shutdown()
        srv.shutdown()
    ok("queue: imports wait to be asked for; the newest request goes first; requests can be moved and called off")


def test_compare_models():
    """Compare models on checked pages: each model on this computer transcribes a few pages the person has checked and
    is scored against their text; afterwards the chosen model is the one in use again."""
    from app.settings import Settings
    from app.store import Store
    from app import pipeline
    assert pipeline.edit_distance("kitten", "sitting") == 3 and pipeline.edit_distance("", "abc") == 3 and pipeline.edit_distance("igual", "igual") == 0
    assert pipeline.page_reference({"lines": [{"text": " uno  dos "}, {"text": "nota", "role": "margin"}, {"text": "tres"}]}) == "uno dos tres"
    tmp = tempfile.mkdtemp(prefix="traslado-cmp-")
    exe = os.path.join(tmp, "llama-server")
    with open(exe, "w") as f:
        f.write(FAKE_SERVER.format(python=sys.executable, tests=os.path.dirname(os.path.abspath(__file__))))
    os.chmod(exe, 0o755)
    found = {}
    for name in ("alfa", "beta"):
        d = os.path.join(tmp, "models", name)
        os.makedirs(d)
        found[name] = os.path.join(d, f"{name}-q4_k_m.gguf")
        with open(found[name], "wb") as f:                     # files under 20 MB are not taken for models: these are
            f.write(b"GGUF" + b"\0" * 64)                      # sparse, so they take no room on the disk
            f.truncate(30 * 2 ** 20)
        open(os.path.join(d, f"mmproj-{name}-f16.gguf"), "wb").write(b"GGUF" + b"\0" * 64)
    os.environ["TRASLADO_LLAMA_SERVER"] = exe
    os.environ.pop("FAKE_NO_MTP", None)
    sset = Settings(os.path.join(tmp, "settings.json"))
    sset.update({"model_dirs": [os.path.join(tmp, "models")]})
    app = create_app(sset, Store(os.path.join(tmp, "docs")))
    app.engine.start()
    cl, H = app.test_client(), {"X-Traslado-Token": app.token}
    try:
        from app import models
        disk = [m for m in models.list_models(sset.get().get("model_dirs")) if m["mmproj"]]
        assert {os.path.basename(m["path"]) for m in disk} == {"alfa-q4_k_m.gguf", "beta-q4_k_m.gguf"}, disk
        sset.update({"backend": dict(sset.get()["backend"], mode="managed", model_path=found["alfa"], mmproj_path=os.path.join(tmp, "models", "alfa", "mmproj-alfa-f16.gguf"), model_label="alfa")})
        files = [(io.BytesIO(as_bytes(page_image(), "PNG")), f"p{i}.png") for i in range(1, 4)]
        doc_id = cl.post("/api/docs", headers=H, data={"files": files}, content_type="multipart/form-data").get_json()["doc"]["id"]
        get = lambda: cl.get(f"/api/docs/{doc_id}", headers=H).get_json()
        wait_for(lambda: get()["summary"]["ready"] == 3 and get()["doc"]["outline"].get("state") in ("ready", "error"), "three pages to be transcribed", 120)
        # nothing checked yet: there is nothing to measure against
        r = cl.post(f"/api/docs/{doc_id}/jobs", headers=H, json={"kind": "compare", "models": [found["alfa"], found["beta"]]})
        assert r.status_code == 400 and "checked" in r.get_json()["error"], r.get_json()
        # the person corrects a word on page 1 and marks pages 1 and 3 checked
        first = get()["doc"]["pages"][0]["lines"][0]
        cl.post(f"/api/docs/{doc_id}/pages/1/lines/{first['id']}", headers=H, json={"action": "edit", "text": first["text"] + " corregido"})
        for n in (1, 3):
            assert cl.patch(f"/api/docs/{doc_id}/pages/{n}", headers=H, json={"checked": True}).status_code == 200
        assert cl.post(f"/api/docs/{doc_id}/jobs", headers=H, json={"kind": "compare", "models": ["/not/a/model.gguf"]}).status_code == 400
        assert cl.post(f"/api/docs/{doc_id}/jobs", headers=H, json={"kind": "compare", "models": [found["alfa"], found["beta"]], "count": 5}).status_code == 200
        q = cl.get("/api/queue", headers=H).get_json()["items"]
        assert any(i["kind"] == "compare" for i in q), q
        job = wait_for(lambda: (lambda j: j if j.get("state") in ("done", "error") else None)(get()["doc"]["jobs"].get("compare") or {}), "the comparison", 120)
        assert job["state"] == "done" and job["total"] == 4, job
        res = get()["doc"]["compare"]
        assert res["pages"] == [1, 3] and [r["label"] for r in res["rows"]] == [m["name"] for m in disk if m["path"] in (found["alfa"], found["beta"])][:2] or len(res["rows"]) == 2, res
        for r in res["rows"]:
            assert r["pages"] == 2 and not r["error"] and 80 <= r["accuracy"] < 100 and r["cer"] > 0 and r["seconds"] is not None, r
        pages = get()["doc"]["pages"]
        assert pages[0]["checked"] and pages[0]["lines"][0]["text"].endswith("corregido"), "the comparison saves nothing on the pages"
        # the last model compared is not the chosen one: asking for a page brings the chosen one back
        assert app.engine.foreign is True
        cl.post(f"/api/docs/{doc_id}/pages/2/reread", headers=H)
        wait_for(lambda: get()["doc"]["pages"][1]["state"] == "ready", "page 2 to be transcribed again", 120)
        assert app.engine.foreign is False and os.path.basename(app.engine.managed.model) == "alfa-q4_k_m.gguf", app.engine.managed.model
    finally:
        app.engine.shutdown()
        os.environ.pop("TRASLADO_LLAMA_SERVER", None)
    ok("compare: models are scored against checked pages, nothing is saved, and the chosen model comes back")


def test_check_off_and_reject_all():
    """The checking pass can be turned off for a document: its pages are then done as transcribed, and nothing is
    sent to the model for a check. Turning it off also drops the checks still waiting. A check that went wrong is
    undone by rejecting its suggestions, which keeps what was first transcribed."""
    from app.settings import Settings
    from app.store import Store
    srv, st, url = mock_llm.start(delay=0.0)
    tmp = tempfile.mkdtemp(prefix="traslado-nocheck-")
    app = create_app(Settings(os.path.join(tmp, "settings.json")), Store(os.path.join(tmp, "docs")), manual=True)
    app.engine.start()
    cl, H = app.test_client(), {"X-Traslado-Token": app.token}
    try:
        assert cl.post("/api/backend/test", headers=H, json={"mode": "remote", "url": url + "/v1"}).get_json()["ok"]
        files = lambda k: [(io.BytesIO(as_bytes(page_image(), "PNG")), f"p{i}.png") for i in range(1, k + 1)]
        get = lambda d: cl.get(f"/api/docs/{d}", headers=H).get_json()
        new = lambda k: get(cl.post("/api/docs", headers=H, data={"files": files(k)}, content_type="multipart/form-data").get_json()["doc"]["id"])["doc"]
        # as it ships: checked, with suggestions to decide
        d1 = new(2)
        assert d1["options"]["check"] == "on"
        cl.post(f"/api/docs/{d1['id']}/reread", headers=H, json={"pages": [1, 2]})
        wait_for(lambda: get(d1["id"])["summary"]["ready"] == 2, "two pages to be transcribed and checked", 60)
        pages = get(d1["id"])["doc"]["pages"]
        sugg = [(p["n"], l["id"], l["text"]) for p in pages for l in p["lines"] if l.get("status") == "flag" and l.get("suggest")]
        assert len(sugg) >= 2 and all(p["stats"].get("check") for p in pages), "the stand-in model suggests corrections"
        # reject every suggestion on a page: the first transcription stands, and nothing is left to decide there
        n1 = sugg[0][0]
        mine = [x for x in sugg if x[0] == n1]
        r = cl.post(f"/api/docs/{d1['id']}/pages/{n1}/lines", headers=H, json={"rid": pages[n1 - 1].get("rid") or "", "changes": [{"id": i, "action": "keep"} for _n, i, _t in mine]})
        assert r.status_code == 200
        after = {l["id"]: l for l in get(d1["id"])["doc"]["pages"][n1 - 1]["lines"]}
        assert all(after[i]["text"] == t and after[i].get("status") != "flag" for _n, i, t in mine), "kept as first transcribed"
        # checking turned off: remembered for new documents, and their pages are done as transcribed
        r = cl.patch(f"/api/docs/{d1['id']}", headers=H, json={"options": {"check": "off"}}).get_json()
        assert r["doc"]["options"]["check"] == "off" and [p["state"] for p in r["doc"]["pages"]] == ["ready", "ready"], "nothing is transcribed again for it"
        d2 = new(3)
        assert d2["options"]["check"] == "off", "the choice is the starting point for the next document"
        cl.post(f"/api/docs/{d2['id']}/reread", headers=H, json={"pages": [1, 2, 3]})
        wait_for(lambda: get(d2["id"])["summary"]["ready"] == 3, "three pages to be transcribed without a check", 60)
        p2 = get(d2["id"])["doc"]["pages"]
        assert all(p["lines"] and not p["stats"].get("check") for p in p2) and not any(l.get("suggest") for p in p2 for l in p["lines"]), "no check ran"
        assert len([1 for p in p2 if p["stats"].get("read")]) == 3
        # a check can still be asked for by hand
        cl.post(f"/api/docs/{d2['id']}/recheck", headers=H, json={"pages": [2]})
        wait_for(lambda: get(d2["id"])["doc"]["pages"][1]["stats"].get("check") and get(d2["id"])["doc"]["pages"][1]["state"] == "ready", "page 2 to be checked on request", 60)
        # turning it off while pages wait for their check drops those checks
        cl.patch(f"/api/docs/{d2['id']}", headers=H, json={"options": {"check": "on"}})
        st.delay = 1.5
        d3 = new(3)
        cl.post(f"/api/docs/{d3['id']}/reread", headers=H, json={"pages": [1, 2, 3]})
        wait_for(lambda: any(p["state"] == "checking" for p in get(d3["id"])["doc"]["pages"]), "a page to be waiting for its check", 60)
        r = cl.patch(f"/api/docs/{d3['id']}", headers=H, json={"options": {"check": "off"}}).get_json()
        assert not any(p["state"] == "checking" for p in r["doc"]["pages"]), [p["state"] for p in r["doc"]["pages"]]
        st.delay = 0.0
        wait_for(lambda: get(d3["id"])["summary"]["ready"] == 3, "the rest to be transcribed", 60)
        assert not any(p["state"] == "checking" for p in get(d3["id"])["doc"]["pages"])
    finally:
        app.engine.shutdown()
        srv.shutdown()
    ok("checking pass: can be turned off for a document; a check gone wrong is undone by rejecting its suggestions")


def test_delete_models_and_uninstall():
    """A model Traslado downloaded can be deleted from Settings, never one from elsewhere or the one in use. Uninstall
    deletes what was chosen (models and settings by default, documents only when asked) and leaves the rest."""
    from app.settings import Settings
    from app.store import Store
    from app import download, uninstall, paths
    home = tempfile.mkdtemp(prefix="traslado-unin-")
    was = os.environ.get("TRASLADO_HOME")
    os.environ["TRASLADO_HOME"] = home
    try:
        app = create_app(Settings(os.path.join(home, "settings.json")), Store(os.path.join(home, "docs")), manual=True)
        app.config["TESTING"] = True
        cl, H = app.test_client(), {"X-Traslado-Token": app.token}
        own = download.models_dir()
        for n in ("Qwen_Qwen3.5-4B-Q4_K_M.gguf", "mmproj-Qwen_Qwen3.5-4B-f16.gguf", "Qwen_Qwen3.5-9B-Q4_K_M.gguf", "mmproj-Qwen_Qwen3.5-9B-f16.gguf"):
            with open(own / n, "wb") as f:
                f.write(b"GGUF" + b"\0" * 4000)
        other_dir = tempfile.mkdtemp(prefix="lmstudio-")
        with open(os.path.join(other_dir, "x.gguf"), "wb") as f:
            f.write(b"GGUF")
        app.settings_obj = None
        s = Settings(os.path.join(home, "settings.json"))
        cl.post("/api/settings", headers=H, json={})
        # the 9B is in use: it cannot be deleted; the 4B can, with its projector
        from app import settings as _s
        st = Settings(os.path.join(home, "settings.json"))
        st.update({"backend": {"mode": "managed", "model_path": str(own / "Qwen_Qwen3.5-9B-Q4_K_M.gguf"), "mmproj_path": str(own / "mmproj-Qwen_Qwen3.5-9B-f16.gguf")}})
        app2 = create_app(st, Store(os.path.join(home, "docs")), manual=True)
        app2.config["TESTING"] = True
        c2 = app2.test_client(); H2 = {"X-Traslado-Token": app2.token}
        r = c2.post("/api/models/delete", headers=H2, json={"path": str(own / "Qwen_Qwen3.5-9B-Q4_K_M.gguf")})
        assert r.status_code == 400 and "in use" in r.get_json()["error"]
        r = c2.post("/api/models/delete", headers=H2, json={"path": os.path.join(other_dir, "x.gguf")})
        assert r.status_code == 400 and os.path.isfile(os.path.join(other_dir, "x.gguf")), "a model from elsewhere is never deleted"
        r = c2.post("/api/models/delete", headers=H2, json={"path": str(own / "Qwen_Qwen3.5-4B-Q4_K_M.gguf")}).get_json()
        assert sorted(r["deleted"]) == ["Qwen_Qwen3.5-4B-Q4_K_M.gguf", "mmproj-Qwen_Qwen3.5-4B-f16.gguf"], r
        assert (own / "Qwen_Qwen3.5-9B-Q4_K_M.gguf").is_file() and (own / "mmproj-Qwen_Qwen3.5-9B-f16.gguf").is_file()
        # uninstall: a document, logs and settings exist
        d = c2.post("/api/docs", headers=H2, data={"files": [(io.BytesIO(as_bytes(page_image(), "PNG")), "p1.png")]}, content_type="multipart/form-data").get_json()["doc"]
        (paths.data_dir() / "logs").mkdir(exist_ok=True)
        (paths.data_dir() / "logs" / "traslado.log").write_text("x")
        inv = c2.get("/api/uninstall", headers=H2).get_json()
        assert inv["models"]["bytes"] > 0 and inv["documents"]["count"] == 1 and inv["other"]["bytes"] > 0 and inv["app"]["how"] == "source", inv
        assert c2.post("/api/uninstall", headers=H2, json={"models": True}).status_code == 400, "it must be confirmed"
        r = c2.post("/api/uninstall", headers=H2, json={"confirm": "uninstall", "models": True, "other": True, "documents": False}).get_json()
        assert r["ok"] and r["how"] == "source" and not r["left"], r
        left = sorted(p.name for p in paths.data_dir().iterdir())
        assert left == ["docs"] and (paths.data_dir() / "docs" / d["id"]).is_dir(), ("only the documents are kept", left)
        c2.post("/api/uninstall", headers=H2, json={"confirm": "uninstall", "models": True, "other": True, "documents": True})
        assert not os.path.exists(home), "with everything chosen, the data folder itself is gone"
    finally:
        os.chdir(_EMPTY)
        if was is None:
            os.environ.pop("TRASLADO_HOME", None)
        else:
            os.environ["TRASLADO_HOME"] = was
    ok("models: Traslado's own downloads can be deleted (never others, never the one in use); uninstall deletes what was chosen")


def test_regularise():
    """Before a page is first transcribed it is turned upright (the detector's line shapes and the direction
    classifier), and a picture page (a cover in colour) gets no fold mask and no columns. A page can be turned by
    hand; its masks turn with it. The model's look over the document settles pages the detector was unsure of."""
    from app import regularise
    from app.settings import Settings
    from app.store import Store
    # the check itself, all four ways round
    base = page_image()
    for deg, want in ((0, 0), (90, 270), (180, 180), (270, 90)):
        r = regularise.look(base.rotate(deg, expand=True))
        assert r["turn"] == want and r["sure"] and not r["picture"], (deg, r)
    # a cover: a coloured picture with a dark upright line and a little writing on it
    cover = Image.new("RGB", (900, 1300), (40, 70, 140))
    dr = ImageDraw.Draw(cover)
    for y in range(1300):
        dr.line([(0, y), (900, y)], fill=(40 + y // 10, 70, 140 - y // 20))
    dr.rectangle([620, 0, 632, 1300], fill=(10, 10, 10))
    dr.text((120, 160), "THE WAY OF THE GARDEN", fill=(255, 255, 255))
    assert regularise.look(cover)["picture"], "most of a cover is not paper"
    # in the app
    srv, st, url = mock_llm.start(delay=0.0)
    tmp = tempfile.mkdtemp(prefix="traslado-reg-")
    app = create_app(Settings(os.path.join(tmp, "settings.json")), Store(os.path.join(tmp, "docs")), manual=True)
    app.engine.start()
    cl, H = app.test_client(), {"X-Traslado-Token": app.token}
    try:
        assert cl.post("/api/backend/test", headers=H, json={"mode": "remote", "url": url + "/v1"}).get_json()["ok"]
        get = lambda d: cl.get(f"/api/docs/{d}", headers=H).get_json()
        files = [(io.BytesIO(as_bytes(cover, "PNG")), "p1.png"), (io.BytesIO(as_bytes(base.rotate(90, expand=True), "PNG")), "p2.png"),
                 (io.BytesIO(as_bytes(base, "PNG")), "p3.png")]
        d = cl.post("/api/docs", headers=H, data={"files": files}, content_type="multipart/form-data").get_json()["doc"]
        cl.patch(f"/api/docs/{d['id']}", headers=H, json={"options": {"fold": "on"}})
        cl.post(f"/api/docs/{d['id']}/reread", headers=H, json={"pages": [1, 2, 3]})
        wait_for(lambda: get(d["id"])["summary"]["ready"] == 3, "three pages to be transcribed", 90)
        pages = get(d["id"])["doc"]["pages"]
        p1, p2, p3 = pages
        assert p1["reg"]["picture"] and not p1.get("masks") and not p1.get("columns"), ("the cover: no fold mask, no columns", p1["reg"], p1.get("masks"))
        assert p2["reg"]["turn"] == 270 and p2["w"] < p2["h"], ("the page that came turned is upright now", p2["reg"], p2["w"], p2["h"])
        with Image.open(app.store.page_path(d["id"], 2)) as im:
            assert im.width < im.height, "the stored picture itself was turned"
        assert p3["reg"]["turn"] == 0 and p2["lines"], "an upright page is left as it is"
        # turned by hand, with a mask on it: the mask turns too; lines the person worked on keep their text and lose their places
        app.store.mutate(d["id"], lambda doc: [ln.update(status="edited") for ln in doc["pages"][2]["lines"]])
        cl.put(f"/api/docs/{d['id']}/pages/3/masks", headers=H, json={"masks": [{"x0": 800, "y0": 0, "x1": 1000, "y1": 200}]})
        r = cl.post(f"/api/docs/{d['id']}/pages/3/turn", headers=H, json={"deg": 90}).get_json()["doc"]["pages"][2]
        assert r["reg"]["by"] == "you" and r["reg"]["turn"] == 90 and r["w"] > r["h"], r["reg"]
        m = r["masks"][0]
        assert (m["x0"], m["y0"], m["x1"], m["y1"]) == (0, 0, 200, 200), ("the top right corner is at the top left after a quarter to the left", m)
        assert r["lines"] and all(ln.get("top") is None for ln in r["lines"]) and r["boxes"] is None
        assert cl.post(f"/api/docs/{d['id']}/pages/3/turn", headers=H, json={"deg": 45}).status_code == 400
        # the model's look over the document: a page the detector was unsure of is turned round as the model saw it
        app.store.mutate(d["id"], lambda doc: doc["pages"][2].update(reg=dict(doc["pages"][2]["reg"], sure=False, doubt=True, by="auto", turn=0)))
        st.way = "upside_down"
        assert cl.post(f"/api/docs/{d['id']}/jobs", headers=H, json={"kind": "survey", "count": 3}).status_code == 200
        wait_for(lambda: (get(d["id"])["doc"].get("survey") or {}).get("summary"), "the look over the document", 60)
        doc = get(d["id"])["doc"]
        assert doc["survey"]["summary"]["looked"] == 3 and doc["survey"]["summary"]["writing"] == "handwritten", doc["survey"]["summary"]
        assert doc["pages"][2]["reg"]["turn"] == 180 and doc["pages"][2]["reg"]["how"] == "model", doc["pages"][2]["reg"]
        assert doc["pages"][1]["reg"]["turn"] == 270, "a page the detector was sure of is not changed by the model"
    finally:
        app.engine.shutdown()
        srv.shutdown()
    ok("pages: turned upright before transcribing, by hand too (masks follow); picture pages get no fold mask; the model's look settles doubts")


def test_model_tasks():
    """The model test grades each task. A task the model did poorly at is turned off for that model; the person can
    turn it on again, and that choice stands through later tests of the same model. A task that is off is refused
    with a message saying where to turn it on. A proxy that refuses the model's JSON gets one more try without its
    response format."""
    from app.settings import Settings
    from app.store import Store
    from app import llm
    srv, st, url = mock_llm.start(delay=0.0)
    tmp = tempfile.mkdtemp(prefix="traslado-tasks-")
    sets = Settings(os.path.join(tmp, "settings.json"))
    app = create_app(sets, Store(os.path.join(tmp, "docs")), manual=True)
    cl, H = app.test_client(), {"X-Traslado-Token": app.token}
    try:
        r = cl.post("/api/backend/test", headers=H, json={"mode": "remote", "url": url + "/v1", "more": True}).get_json()
        assert r["ok"] and [x["key"] for x in r["steps"]] == ["read", "revise", "ask", "keywords"], r
        assert all(x["grade"] == "good" for x in r["steps"]), [(x["key"], x["grade"], x.get("got")) for x in r["steps"]]
        assert r["steps"][0]["image"].startswith("data:image/jpeg;base64,") and "new mill" in r["steps"][1]["sent"]
        assert all(t["on"] for t in r["state"]["tasks"].values())
        st.weak = True
        r = cl.post("/api/backend/test", headers=H, json={"mode": "remote", "url": url + "/v1", "more": True}).get_json()
        assert r["ok"] and {x["key"]: x["grade"] for x in r["steps"]} == {"read": "good", "revise": "poor", "ask": "poor", "keywords": "poor"}
        tasks = r["state"]["tasks"]
        assert not any(t["on"] for t in tasks.values()) and "did poorly at" in r["message"]
        d = cl.post("/api/docs", headers=H, data={"files": [(io.BytesIO(as_bytes(page_image(), "PNG")), "p1.png")]}, content_type="multipart/form-data").get_json()["doc"]
        j = cl.post(f"/api/docs/{d['id']}/jobs", headers=H, json={"kind": "search", "query": "frost"})
        assert j.status_code == 400 and "turned off for this model" in j.get_json()["error"]
        assert not app.engine.task_on("revise")
        # turned on by hand: kept through another test of the same model
        cl.post("/api/model/tasks", headers=H, json={"task": "ask", "on": True})
        r = cl.post("/api/backend/test", headers=H, json={"mode": "remote", "url": url + "/v1", "more": True}).get_json()
        assert r["state"]["tasks"]["ask"]["on"] and r["state"]["tasks"]["ask"]["by"] == "you" and not r["state"]["tasks"]["keywords"]["on"]
        j = cl.post(f"/api/docs/{d['id']}/jobs", headers=H, json={"kind": "search", "query": "frost"})
        assert "turned off for this model" not in (j.get_json() or {}).get("error", ""), j.get_json()
        saved = json.load(open(os.path.join(tmp, "settings.json")))["model_tasks"]
        assert list(saved.values())[0]["by"]["ask"] == "you"
    finally:
        srv.shutdown()
    # a proxy that checks the JSON itself and refuses it: once more without response_format, checked here
    c = llm.Client("http://x", caps={"kind": "openai-compatible", "json_schema": True, "grammar": False})
    sent = []

    def fake(messages, extra=None, max_tokens=1024, stop=None, guard=True, on_text=None):
        sent.append("response_format" in (extra or {}))
        if sent[-1]:
            return {"text": "", "error": "HTTP 400: litellm.BadRequestError: Model did not output valid JSON.", "finish": None, "runaway": ""}
        return {"text": '```json\n{"lines":["ok"]}\n```', "error": None, "finish": "stop", "runaway": ""}
    c.chat = fake
    data, info = c.structured("read", {"type": "object", "properties": {"lines": {"type": "array", "items": {"type": "string"}}}}, "x")
    assert data == {"lines": ["ok"]} and sent == [True, False] and info["mode"] == "free"
    ok("model test: tasks graded, poor ones off for that model, a choice by hand kept; a refused JSON answer tried again")


def engraving(img, box=(200, 1380, 1000, 1700)):
    """A dense cross-hatched block, like an engraving, drawn on a page picture."""
    d = ImageDraw.Draw(img)
    x0, y0, x1, y1 = box
    for k in range(x0 - (y1 - y0), x1, 7):
        d.line([(k, y1), (k + (y1 - y0), y0)], fill=(45, 38, 30), width=2)
    for k in range(x0, x1 + (y1 - y0), 11):
        d.line([(k, y0), (k - (y1 - y0), y1)], fill=(60, 50, 40), width=1)
    d.rectangle([x1 + 1, y0 - 4, img.width, y1 + 4], fill="#FBF8EF")
    d.rectangle([0, y0 - 4, x0 - 1, y1 + 4], fill="#FBF8EF")
    d.rectangle([x0, y0, x1, y1], outline=(30, 25, 20), width=4)
    return img


def test_figures_and_notes():
    """Pictures on a page are found as it is transcribed, framed with a caption: the one printed with it, else one
    the model writes from the picture and the text before it. The person can caption, remove (it stays removed) or
    mark a picture. Exports put the pictures inline or in an appendix; the pictures alone go out as files or a sheet,
    each with its caption and source in its metadata. Marginal notes: part of a line can be made a note, and a
    note's number can be put anywhere in a line. A turned page loses its automatic fold masks and is read again."""
    # pages on a flat dark ground (an e-book shown light on black): a coloured block is a picture, exactly its own
    # box; lines of light writing are none; a white panel holding a drawing gives the drawing, a bare panel nothing
    from app import figures as F
    from PIL import Image as _I, ImageDraw as _D
    import random as _r
    dark = _I.new("RGB", (1400, 800), (0, 0, 0)); dd = _D.Draw(dark); rr = _r.Random(3)
    for yy in range(100, 700, 20):
        for xx in range(200, 600, 20):
            dd.rectangle([xx, yy, xx + 19, yy + 19], fill=(rr.randint(120, 230), rr.randint(60, 160), rr.randint(20, 90)))
    for yy in range(60, 700, 26):
        dd.rectangle([760, yy, 1300, yy + 2], fill=(190, 190, 190))                 # "writing": thin light lines
    got = F.find(dark, frags=([], 1400, 800))
    assert len(got) == 1 and not got[0]["whole"] and abs(got[0]["x0"] - 143) < 8 and abs(got[0]["x1"] - 429) < 8 and abs(got[0]["y0"] - 125) < 8 and abs(got[0]["y1"] - 875) < 8, got
    panel = _I.new("RGB", (1400, 800), (0, 0, 0)); pd = _D.Draw(panel)
    pd.rectangle([300, 100, 700, 500], fill=(255, 255, 255)); pd.rectangle([900, 100, 1300, 500], fill=(255, 255, 255))
    pd.ellipse([400, 200, 600, 400], fill=(150, 150, 150))
    got = F.find(panel, frags=([], 1400, 800))
    assert len(got) == 1 and 214 <= got[0]["x0"] <= 300 and 400 <= got[0]["x1"] <= 500, got
    assert F.find(_I.new("RGB", (1400, 800), (0, 0, 0)), frags=([], 1400, 800)) == []

    from app import figures, export as exporter, figexport
    from app.settings import Settings
    from app.store import Store
    import zipfile
    # caption matching: a short block just under the picture, or a line starting "Fig." over it
    fig = {"x0": 200, "y0": 300, "x1": 800, "y1": 600}
    lines = [{"id": 1, "text": "Texto de arriba", "top": 200, "bottom": 230, "left": 100, "right": 900},
             {"id": 2, "text": "Vista de la ciudad", "top": 612, "bottom": 640, "left": 300, "right": 700},
             {"id": 3, "text": "Sigue el texto", "top": 700, "bottom": 730, "left": 100, "right": 900},
             {"id": 4, "text": "y continúa", "top": 740, "bottom": 770, "left": 100, "right": 900}]
    assert figures.match_caption(fig, lines) == ("Vista de la ciudad", [2])
    long_block = lines[:1] + [dict(l, top=612 + 38 * k, bottom=640 + 38 * k, id=10 + k, text=f"línea {k}") for k, l in enumerate([lines[1]] * 6)]
    assert figures.match_caption(fig, long_block) == ("", []), "a paragraph running on under a picture is not its caption"
    above = [{"id": 1, "text": "Lám. 3. Retrato del autor", "top": 260, "bottom": 290}, {"id": 2, "text": "Un párrafo", "top": 700, "bottom": 730}]
    assert figures.match_caption(fig, above)[0] == "Lám. 3. Retrato del autor"
    assert figures.after_line(fig, lines) == 1
    # the finder: one engraving, no false pictures in plain text
    img = engraving(page_image())
    found = figures.find(img)
    assert len(found) == 1 and abs(found[0]["y0"] - 787) < 40 and abs(found[0]["y1"] - 969) < 40, found
    assert figures.find(page_image()) == [], "a page of writing has no pictures"
    # a picture above the first line of a page, and that line one that continues a paragraph: it begins a paragraph
    pg = {"n": 1, "figures": [{"id": "f1", "x0": 0, "y0": 0, "x1": 900, "y1": 300, "after": None, "caption": "Mapa"}],
          "lines": [{"id": 1, "text": "sigue el texto", "role": "text", "status": "ok"}, {"id": 2, "text": "y acaba.", "role": "text", "status": "ok"}]}
    assert [b["type"] for b in exporter.page_blocks(pg, "reflow", figs="inline")] == ["figure", "para"]
    assert [b["type"] for b in exporter.page_blocks(pg, "reflow", figs="appendix")] == ["figref", "para"]
    # words read inside a picture (a map's names) are the picture's: marked, and not placed as lines across it
    from app.pipeline import figure_text
    FL = lambda i, top, l=None, r=None, okb=False: {"id": i, "text": "t", "top": top, "bottom": top + 20, "left": l, "right": r, "box_ok": okb, "role": "text"}
    fl = [FL(1, 100, 100, 900, True), FL(2, 400), FL(3, 520, 300, 500, True), FL(4, 700, 100, 900, True), FL(5, 650)]
    assert figure_text(fl, [{"id": "f1", "x0": 100, "y0": 350, "x1": 900, "y1": 640}]) == 2
    assert [(x.get("fig"), x["top"]) for x in fl] == [(None, 100), ("f1", None), ("f1", None), (None, 700), (None, 650)]
    # note numbers placed in a line
    assert exporter.with_marks("con licencia de los superiores", [(13, 1), (None, 2)]) == "con licencia [1]de los superiores[2]"

    # a contents page: page numbers given as lines of their own, or as "marginal notes", go back onto their entries
    from app.pipeline import table_rows, margin_from_boxes, stale_masks
    L = lambda t, top, role="text", l=None, r=None: {"id": 0, "text": t, "draft": t, "top": top, "bottom": top + 20 if top >= 0 else -1, "left": l, "right": r, "role": role, "box_ok": True}
    rows = [L("CONTENTS", 50, "heading")] + [x for k, (t, n) in enumerate([("Prelude", "1"), ("Prologue: To Kill", "9"), ("Part One", "19"), ("Interludes", "209"), ("Part Two", "225")])
                                             for x in (L(t, 100 + 40 * k, "item", 100, 500), L(n, 100 + 40 * k, "margin", 800, 830))] + [L("ix", 900)]
    assert [(x["role"], x["text"]) for x in table_rows(rows)] == [("heading", "CONTENTS"), ("item", "Prelude 1"), ("item", "Prologue: To Kill 9"), ("item", "Part One 19"),
                                                                 ("item", "Interludes 209"), ("item", "Part Two 225"), ("text", "ix")], "the page's own number stays a line"
    rows = [L("Entry number %d of the list" % k, 100 + 30 * k, "text", 100, 600) for k in range(8)] + [L("see p. %d" % k, 100 + 30 * k, "text", 800, 860) for k in range(6)]
    margin_from_boxes(rows)
    assert not any(x["role"] == "margin" for x in rows), "a column of short lines is not a column of marginal notes"
    q = {"reg": {"turn": 90}, "img": 1, "masks": [{"by": "auto"}, {"by": "user"}, {"by": "auto", "img": 1}, {"by": "auto", "img": 0}]}
    assert stale_masks(q) and q["masks"] == [{"by": "user"}, {"by": "auto", "img": 1}], "masks found on an earlier picture of the page are taken off"

    srv, st, url = mock_llm.start(delay=0.0)
    tmp = tempfile.mkdtemp(prefix="traslado-figs-")
    app = create_app(Settings(os.path.join(tmp, "settings.json")), Store(os.path.join(tmp, "docs")), manual=True)
    app.engine.start()
    cl, H = app.test_client(), {"X-Traslado-Token": app.token}
    get = lambda i: cl.get(f"/api/docs/{i}", headers=H).get_json()["doc"]
    try:
        assert cl.post("/api/backend/test", headers=H, json={"mode": "remote", "url": url + "/v1"}).get_json()["ok"]
        d = cl.post("/api/docs", headers=H, data={"files": [(io.BytesIO(as_bytes(engraving(page_image()))), "Grabado.jpg")]},
                    content_type="multipart/form-data").get_json()["doc"]
        assert cl.post(f"/api/docs/{d['id']}/reread", headers=H, json={"pages": [1]}).status_code == 200
        wait_for(lambda: get(d["id"])["pages"][0]["state"] == "ready" and all(f.get("caption") for f in get(d["id"])["pages"][0].get("figures") or [None]),
                 "the page, its figure and its caption", 60)
        p = get(d["id"])["pages"][0]
        f = p["figures"][0]
        assert len(p["figures"]) == 1 and f["caption_from"] == "model" and f["caption"] == "Una vista de la ciudad, grabada.", p["figures"]
        assert "Sowed 24 rows" in st.caption_calls[-1], "the model is given the page's text with the picture"
        assert f["after"] == p["lines"][-1]["id"], "it stands after the last line above it"
        r = cl.get(f"/api/docs/{d['id']}/pages/1/figures/{f['id']}.jpg?t={app.token}", headers=H)
        assert r.status_code == 200 and r.data[:2] == b"\xff\xd8"
        # the person's caption stands; a figure taken off is not found again
        cl.post(f"/api/docs/{d['id']}/pages/1/figures", headers=H, json={"action": "caption", "id": f["id"], "caption": "Vista de Toledo"})
        assert get(d["id"])["pages"][0]["figures"][0]["caption_from"] == "you"
        # exports: inline, appendix, off; pictures as files and as one sheet, with their metadata
        md = cl.post(f"/api/docs/{d['id']}/export", headers=H, json={"format": "md", "figs": "inline"}).get_data(as_text=True)
        assert "*[Figure 1: Vista de Toledo]*" in md and md.index("long-handled hoe") < md.index("Figure 1"), md
        md = cl.post(f"/api/docs/{d['id']}/export", headers=H, json={"format": "md", "figs": "appendix"}).get_data(as_text=True)
        assert "(see the appendix)" in md and "## Figures" in md and "**Figure 1** (page 1). Vista de Toledo" in md
        assert "Figure" not in cl.post(f"/api/docs/{d['id']}/export", headers=H, json={"format": "txt", "figs": "off"}).get_data(as_text=True)
        dx = cl.post(f"/api/docs/{d['id']}/export", headers=H, json={"format": "docx", "figs": "inline"}).data
        with zipfile.ZipFile(io.BytesIO(dx)) as z:
            assert any(n.startswith("word/media/") for n in z.namelist()) and "Vista de Toledo" in z.read("word/document.xml").decode()
        fz = cl.post(f"/api/docs/{d['id']}/export", headers=H, json={"format": "figzip"}).data
        with zipfile.ZipFile(io.BytesIO(fz)) as z:
            names = z.namelist()
            jpg = [n for n in names if n.endswith(".jpg")]
            assert len(jpg) == 1 and "figures.json" in names and "figures.csv" in names, names
            pic = Image.open(io.BytesIO(z.read(jpg[0])))
            xmp = pic.info.get("xmp") or b""
            xmp = xmp if isinstance(xmp, bytes) else xmp.encode()
            assert b"Vista de Toledo" in xmp and b"Grabado, page 1" in xmp and b"written by the editor" in xmp, xmp[:400]
            assert pic.getexif().get(0x010E).encode("latin-1").decode("utf-8") == "Vista de Toledo"
            assert json.loads(z.read("figures.json"))[0]["page"] == 1
        sheet = Image.open(io.BytesIO(cl.post(f"/api/docs/{d['id']}/export", headers=H, json={"format": "figgrid"}).data))
        sx = sheet.info.get("xmp") or b""
        assert sheet.format == "JPEG" and b"Vista de Toledo" in (sx if isinstance(sx, bytes) else sx.encode())
        pv = cl.get(f"/api/docs/{d['id']}/preview?all=1&figs=inline", headers=H).get_json()
        assert any(b["type"] == "figure" for b in pv["sheets"][0]["blocks"]) and pv["figures"][0]["caption"] == "Vista de Toledo"
        cl.post(f"/api/docs/{d['id']}/pages/1/figures", headers=H, json={"action": "remove", "id": f["id"]})
        cl.post(f"/api/docs/{d['id']}/jobs", headers=H, json={"kind": "figures"})
        wait_for(lambda: (get(d["id"]).get("jobs") or {}).get("figures", {}).get("state") == "done", "finding the figures again", 30)
        assert not get(d["id"])["pages"][0].get("figures"), "a picture taken off is not found again"
        # an area marked as a picture by the person: framed, and captioned by the model
        r = cl.post(f"/api/docs/{d['id']}/pages/1/figures", headers=H, json={"action": "add", "box": {"x0": 150, "y0": 780, "x1": 850, "y1": 975}})
        assert r.status_code == 200
        wait_for(lambda: (get(d["id"])["pages"][0].get("figures") or [{}])[0].get("caption"), "the marked figure's caption", 30)
        assert get(d["id"])["pages"][0]["figures"][0]["by"] == "you"
        # marginal notes: part of a line made a note, its number where the words were; then moved
        lid = p["lines"][1]["id"]                        # "Sowed 24 rows of the heirloom beans,"
        text = get(d["id"])["pages"][0]["lines"][1]["text"]
        a = text.index("of the heirloom")
        r = cl.post(f"/api/docs/{d['id']}/pages/1/lines/{lid}/carve", headers=H, json={"start": a, "end": len(text) - 1}).get_json()
        lines = r["doc"]["pages"][0]["lines"]
        note = next(l for l in lines if l["id"] == r["made"][0])
        assert note["role"] == "margin" and note["text"] == "of the heirloom beans" and note["anchor"] == {"line": lid, "at": a - 1}, note
        left = next(l for l in lines if l["id"] == lid)
        assert left["text"] == "Sowed 24 rows," and len(r["made"]) == 1, "the comma left over stays with its line"
        md = cl.post(f"/api/docs/{d['id']}/export", headers=H, json={"format": "md", "figs": "off"}).get_data(as_text=True)
        assert "Sowed 24 rows[^1]," in md and "[^1]: of the heirloom beans" in md, md
        target = lines[0]["id"]
        cl.post(f"/api/docs/{d['id']}/pages/1/lines/{note['id']}", headers=H, json={"action": "anchor", "line": target, "at": 5})
        md = cl.post(f"/api/docs/{d['id']}/export", headers=H, json={"format": "md", "figs": "off"}).get_data(as_text=True)
        assert "March[^1] 14" in md, md
        # Enter in a list: the line is broken into a new entry; at an entry's end, a new empty one to type in
        cl.post(f"/api/docs/{d['id']}/pages/1/lines", headers=H, json={"changes": [{"id": lines[-1]["id"], "action": "format", "role": "item"}]})
        r = cl.post(f"/api/docs/{d['id']}/pages/1/lines/{lines[-1]['id']}/split", headers=H, json={"left": "and the", "right": "long-handled hoe.", "role": "item"}).get_json()
        new = next(l for l in r["doc"]["pages"][0]["lines"] if l["id"] == r["made"])
        assert new["role"] == "item" and new["text"] == "long-handled hoe."
        r = cl.post(f"/api/docs/{d['id']}/pages/1/lines/{new['id']}/split", headers=H, json={"left": "long-handled hoe.", "right": "", "role": "item", "blank": True}).get_json()
        assert next(l for l in r["doc"]["pages"][0]["lines"] if l["id"] == r["made"])["text"] == "…"
        # a fault inside the program is reported as one, not as a missing document
        # several note lines back into the text at once
        two = [note["id"], lines[2]["id"]]
        cl.post(f"/api/docs/{d['id']}/pages/1/lines", headers=H, json={"changes": [{"id": two[1], "action": "format", "role": "margin", "grp": "g1"}]})
        cl.post(f"/api/docs/{d['id']}/pages/1/lines", headers=H, json={"changes": [{"id": i, "action": "format", "role": "text"} for i in two]})
        back = {l["id"]: l for l in get(d["id"])["pages"][0]["lines"]}
        assert all(back[i]["role"] == "text" and "anchor" not in back[i] for i in two)
        # turned: an automatic fold mask is dropped, the person's is turned with the page, and the page is read again
        app.store.mutate(d["id"], lambda doc: doc["pages"][0].update(masks=[{"x0": 0, "y0": 0, "x1": 80, "y1": 1000, "pts": [[0, 0], [80, 0], [80, 1000], [0, 1000]], "by": "auto"},
                                                                          {"x0": 900, "y0": 0, "x1": 1000, "y1": 100, "pts": [[900, 0], [1000, 0], [1000, 100], [900, 100]], "by": "user"}]))
        app.store.mutate(d["id"], lambda doc: [ln.update(status="ok") for ln in doc["pages"][0]["lines"]])
        r = cl.post(f"/api/docs/{d['id']}/pages/1/turn", headers=H, json={"deg": 180}).get_json()
        q = r["doc"]["pages"][0]
        assert [m["by"] for m in q["masks"]] == ["user"] and q["masks"][0]["x1"] <= 100 and q["masks"][0]["y0"] >= 900, q["masks"]
        assert q["state"] == "waiting" and not q.get("figures"), "transcribed the wrong way up: read again, pictures looked for again"
        ok("figures: found, captioned from the page or by the model, edited, exported inline or in an appendix, and as files with their metadata; "
           "notes cut from part of a line and placed anywhere; a turned page drops its automatic masks and is read again")
    finally:
        app.engine.shutdown()
        srv.shutdown()


def test_summaries_say_what_happened():
    """Add summaries: a section the model cannot answer for does not lose the others theirs; what came of it is counted."""
    from app import llm as _llm, outline as _outline
    srv, st, url = mock_llm.start()
    try:
        c = _llm.Client(url)
        pages = [{"n": n, "lines": [{"id": i + 1, "text": ("palabra " * 20)[:110]} for i in range(12)]} for n in range(1, 5)]
        secs = [{"id": "p", "title": "Part one", "level": 1, "page": 1, "line": 1}] + [{"id": f"c{n}", "title": f"Chapter {n}", "level": 2, "page": n, "line": 2 if n == 1 else 1} for n in range(1, 5)]
        doc = {"pages": pages, "outline": {"sections": secs}}
        found, info = _outline.scenes(c, doc, 8192)
        assert info["asked"] == 4 and info["failed"] == 0 and len(found) >= 4 and all(x["level"] == 3 and x["kind"] == "scene" for x in found), (info, len(found))
        real = c.structured
        calls = []

        def flaky(name, *a, **k):
            calls.append(name)
            if name == "scenes" and len(calls) == 2:
                raise _llm.LLMError("The model's answer could not be used: it was not valid JSON.")
            return real(name, *a, **k)
        c.structured = flaky
        found, info = _outline.scenes(c, doc, 8192)
        assert info["failed"] == 1 and "not valid JSON" in info["why"] and {x["page"] for x in found} == {1, 3, 4}, (info, sorted({x["page"] for x in found}))
        short = {"pages": [{"n": 1, "lines": [{"id": 1, "text": "A title page"}]}], "outline": {"sections": [{"id": "a", "title": "Title", "level": 1, "page": 1, "line": 1}]}}
        found, info = _outline.scenes(_llm.Client(url), short, 8192)
        assert found == [] and info["asked"] == 0 and info["short"] == 1
        # the top level: a model that lists most of the document as "drop" or "fold" takes nothing away
        many = [{"id": f"s{n}", "title": f"Carta {n}", "level": 1, "page": n, "line": 1, "locked": False} for n in range(1, 13)]
        book = {"pages": [{"n": n, "lines": [{"id": 1, "text": "x"}]} for n in range(1, 13)]}

        class Greedy:
            def __init__(self, data):
                self.data = data

            def structured(self, *a, **k):
                return self.data, {"out_tokens": 1, "total_s": 0.0}
        out, _c = _outline.group(Greedy({"parts": [], "fold": [], "drop": list(range(2, 12))}), [dict(x) for x in many], book)
        assert len(out) == 12, len(out)
        out, _c = _outline.group(Greedy({"parts": [{"first": 1, "title": "Preliminares"}, {"first": 3, "title": "Las cartas"}], "fold": list(range(1, 12)), "drop": []}), [dict(x) for x in many], book)
        assert len([x for x in out if x["level"] == 2]) == 12 and [x["title"] for x in out if x["level"] == 1] == ["Preliminares", "Las cartas"], [(x["level"], x["title"]) for x in out][:4]
        # a plate before a chapter is not that chapter's lead-in: an entry on a page with a picture is never folded away
        plates = {"pages": [{"n": n, "lines": [{"id": 1, "text": "x"}], **({"figures": [{"id": "f"}]} if n == 2 else {})} for n in range(1, 13)]}
        out, _c = _outline.group(Greedy({"parts": [], "fold": [2, 5], "drop": []}), [dict(x) for x in many], plates)
        assert len(out) == 11 and any(x["title"] == "Carta 2" for x in out) and not any(x["title"] == "Carta 5" for x in out), [x["title"] for x in out]
        cont = [dict(x) for x in many]
        cont[4]["title"] = "Carta 4 (continued)"
        out, _c = _outline.group(Greedy({"parts": [], "fold": [], "drop": [5, 7]}), cont, book)      # only the one that says it carries on goes
        assert len(out) == 11 and all("continued" not in x["title"] for x in out) and any(x["title"] == "Carta 7" for x in out)
    finally:
        srv.shutdown()
    print("  ok  summaries: one section's bad answer does not lose the others theirs; too-short sections and failures are counted; the top level cannot empty the index")


def test_shared_notes_stay_notes():
    """A Traslado file keeps the library notes as a list and the abbreviations' switch as it was; a document opened from
    one by an older version, which had turned both into text, is put right when it is loaded."""
    from app import package as _pkg, store as _store
    parts = [{"name": "GRAV", "title": "Grave accents", "text": "Keep the grave accents."}]
    raw = {"uid": "u1", "name": "x", "options": {"notes": "First line.\nSecond line.", "parts": parts, "abbr": None, "period": True},
           "pages": [{"n": 1, "state": "ready", "lines": [], "note": "p", "parts": parts}], "history": []}
    doc = _pkg.clean_document(raw)
    assert doc["options"]["parts"] == schemas.clean_parts(parts) and doc["options"]["abbr"] is None and doc["options"]["notes"] == "First line.\nSecond line.", doc["options"]
    assert doc["pages"][0]["parts"] == schemas.clean_parts(parts), doc["pages"][0].get("parts")
    old = {"options": {"parts": str(parts), "abbr": "None"}, "pages": [{"n": 1, "parts": "[]"}]}
    _store.upgrade(old)
    assert old["options"]["parts"] == parts and old["options"]["abbr"] is None and old["pages"][0]["parts"] == [], old["options"]
    print("  ok  shared files: library notes stay a list and are repaired in documents opened by an older version")


def test_anim_setting():
    """The marking of work in progress: only known styles and weights, a #rrggbb colour and a speed in range are kept."""
    from app import settings as sm
    assert sm.clean_anim(None) == sm.DEFAULTS["anim"]
    got = sm.clean_anim({"style": "comet", "color": "#0f766e", "speed": "2", "weight": "bold"})
    assert got == {"style": "comet", "color": "#0F766E", "speed": 2.0, "weight": "bold"}, got
    kept = sm.clean_anim({"style": "nope", "color": "red;x", "speed": 99, "weight": 3}, got)
    assert kept == {"style": "comet", "color": "#0F766E", "speed": 4.0, "weight": "bold"}, kept
    with open(os.path.join(ROOT, "app", "web", "app.css"), encoding="utf-8") as f:
        css = f.read()
    for k in sm.ANIM_STYLES:
        assert f'.orbit.orbit[data-anim="{k}"]::after' in css, k      # (each style has its sample, and so its picture)
    with open(os.path.join(ROOT, "app", "web", "app.js"), encoding="utf-8") as f:
        js = f.read()
    assert all(f"{k}:" in js.split("const ANIM_BASE = {")[1].split("}")[0] for k in sm.ANIM_STYLES)


def test_no_console_windows():
    """On Windows a console program started without CREATE_NO_WINDOW flashes a black window. Every program the app
    starts must carry the flag (or be one that only exists on a Mac or Linux, or a window program)."""
    import re as _re
    root = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "app")
    fine = ("sysctl", "security", "pmset", '"open"', '"ps"', "/bin/sh", "xdg-open", '"explorer"')
    bad = []
    for name in sorted(os.listdir(root)):
        if not name.endswith(".py"):
            continue
        src = open(os.path.join(root, name), encoding="utf-8").read()
        for m in _re.finditer(r"subprocess\.(?:run|Popen|check_output|call)\(", src):
            depth, k = 0, m.end() - 1
            while k < len(src):                              # the whole call, to its closing bracket
                depth += src[k] == "("
                depth -= src[k] == ")"
                if depth == 0:
                    break
                k += 1
            call = src[m.start():k + 1]
            if not any(w in call for w in ("creationflags", "**extra", "**_QUIET") + fine):
                bad.append(f"{name}: {call[:70]}")
    assert not bad, bad
    ok("windows: every console program the app starts is started without a console window")


if __name__ == "__main__":
    # Checks that cannot run on Windows as written. The code they cover is the same on every system and is
    # checked by the Mac builds; what is NOT checked on Windows is starting and stopping the real llama-server there.
    POSIX_ONLY = {test_managed_server: "its stand-in llama-server is a script started through '#!', which Windows cannot run",
                  test_compare_models: "it starts the same stand-in llama-server"}
    skipped = []
    for fn in (test_squeezer, test_client_modes, test_free_mode_parse, test_line_logic, test_line_boxes, test_reflow_rules,
               test_structure_in_parts, test_temperature_limit, test_no_model_yet, test_runaway_recovery, test_app_flow,
               test_region_and_notes, test_call_given_up, test_reread_restarts, test_live_and_cover, test_keywords_and_tags, test_fold_masks, test_confirm_boxes, test_managed_server, test_default_model_download, test_embedding_search, test_columns, test_updates, test_context_fit, test_fitting_and_models, test_manual_start_and_queue, test_compare_models, test_check_off_and_reject_all, test_delete_models_and_uninstall, test_regularise, test_model_tasks, test_figures_and_notes, test_summaries_say_what_happened, test_shared_notes_stay_notes, test_anim_setting, test_no_console_windows):
        if os.name == "nt" and fn in POSIX_ONLY:
            # said out loud, never silently: this check is not run on Windows, and the reason
            skipped.append(fn.__name__)
            print(f"  --  NOT RUN on Windows: {fn.__name__} ({POSIX_ONLY[fn]})")
            continue
        fn()
    print(f"\n{len(PASSED)} checks passed" + (f"; {len(skipped)} not run on Windows: {', '.join(skipped)}" if skipped else ""))
