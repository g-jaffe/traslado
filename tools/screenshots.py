"""Make the screenshots in docs/images again, after the screens have changed.

    python tools/screenshots.py  F11909.pdf  Comedia.pdf  [--out docs/images]

The two documents are not in the repository and must not be added to it: give their paths. They are
    1. F11909: a manuscript translation of Graffigny's "Cartas de una Peruana" (Valladolid, 1792), six pictures.
       Its page 5, the "Prologo dela Traductora", is the page shown in the review screenshot.
    2. the "Comedia El Eugenio / La sabia indiscreta" of the Marquesa de Fuerte Híjar: one picture (the binding).
       Blank pages are added to it here, so the library shows a long document that has not been started.

The pictures: first-launch, library, review (the index pinned, the page list, a line to review), controls (the
Transcription controls: note library, custom note, the notes as sent to the model), entities (Keyword and entity
extraction: the list, the switches, the chart), ask (a request for everything of a kind, answered in groups), and
export (the preview with its table of contents).

No language model runs here. The app runs as it ships, against a stand-in server (tests/mock_llm.py) that answers
with the transcriptions written out below, so the pictures do not depend on a model or a graphics card. Those
transcriptions were prepared by hand for the screenshots: they are NOT what a model produced. One line of page 5 is
given a wrong first reading on purpose, so that the review screen has a suggestion to show. The index, the entity list
and the answer in the Ask the model picture were likewise written by hand from the text of these pages, and the
model's request for them is played by the stand-in (see ASK below).

Needs: pip install playwright && playwright install chromium (not needed to run Traslado itself).
"""
import argparse
import io
import json
import os
import sys
import tempfile
import threading
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tests"))


def evenly(first, last, texts, start_role="para"):
    """Lines of one hand, evenly spaced down the page: [(top, bottom, role, text)] in per mille."""
    step = (last - first) / float(max(1, len(texts) - 1))
    out = []
    for k, t in enumerate(texts):
        role, text = (t if isinstance(t, tuple) else ("text", t))
        mid = first + k * step
        out.append((round(mid - 0.42 * step), round(mid + 0.42 * step), start_role if k == 0 and role == "text" else role, text))
    return out


PAGE5 = [(42, 76, "heading", "Prologo dela Traductora.")] + evenly(136, 922, [
    "Doy àla España en estas Cartas lo mismo que me diò ella",
    "quando arrivé à esta Corte. Ella me las diò en lenguas es-",
    "trangeras, y yo selas buelvo enla propia. Protexto que han",
    "divertido honestamente y con gusto los pensamientos y cuida-",
    "dos que me tenian quasi oprimida. Y fuese ò por creer que",
    "podian hacer à otros el mismo beneficio, y producir el mis-",
    "mo efecto: ò por que deje obrar en mi el amor dela Patria,",
    "que naturalmente hace siempre gustoso quanto es relativo à",
    "ella; emprendi traducirlas del Frances, persuadiendome à que",
    "serian bien recividas por que no pudiendoseme imputar à dis-",
    "late el mirar con ojos propicios, y aun apasionados, el nativo",
    "Domicilio; tampoco es negable, que lo curioso delos puntos histo-",
    "ricos, que tocan por incidencia y de vuelo; la nobleza delas",
    "expresiones justas y acomodadas àla variedad delos afectos;",
    "la fuerza delos pensamientos, y viveza delas imagenes; y el",
    "manejo expedito, y la propiedad delos similes, en quienes",
    "se trasluzca la simplicidad sublime de aquellas gentes,",
    "eruditas entonces, solo por razon y naturaleza: Todo contribu-",
    "ye à una recreacion amena y racional, y me atrebo à decir",
    "tambien interesante, por lo que recuerda las glorias y conquis-",
    "tas delas armas Catholicas. Ellas finalmente tienen à su fa-",
    "vor el Sufragio delas dos naciones Italiana y Francesa:",
    "en cuyos idiomas han corrido y corren dibulgadas por las",
    "manos de todos. ¿Y como seles puede defraudar sin injusticia",
]) + [(944, 972, "margin", "(*) Dª Maria Josefa de Rivadeneyra")]
# the first reading of these lines is wrong; the check against the scan then suggests the right one
WRONG5 = {"dos que me tenian quasi oprimida. Y fuese ò por creer que": ("dos que me tenian quasi dormida. Y fuese ò por creer que", "word"),
          "ye à una recreacion amena y racional, y me atrebo à decir": ("ye à una recreacion amena y racional, y me atrevo à decir", "word")}

PAGE6 = evenly(49, 934, [
    "de aquella parte de aceptacion Española, à que sin duda tienen",
    "mas derecho?",
    ("para", "Hasta ahora ciertamente no la han merecido; y sea"),
    "de esto lo que fuere, no es presumible, que el no estar en nuestra",
    "lengua, haya provenido del furor de algunos rasgos y expre-",
    "siones, que lejos de agradar, parece deven probocar el enojo dela",
    "nacion. Motibo especioso, pero que en la realidad la venia",
    "mas à ofender, que à darle honor, pues por hacerla celosa de",
    "su veneracion y respeto, la acusaba de devilidad de espiritu",
    "y de menos grandeza de animo.",
    ("para", "No; no es asi. Saben bien los Españoles usar su in-"),
    "dignacion con oportunidad. Los ardores de su ira van siempre",
    "guiados dela razon, y no hay ninguna para darnos por ofendidos",
    "de unos clamores con que se desahoga la barbarie en los prime-",
    "ros impetus de su sujecion; Son estos meros alaridos con que prorrum-",
    "pe à ciegas la naturaleza; son gritos à que deve desentenderse la cir-",
    "cunspeccion, y que en vez dela indignacion, merecen nuestra las-",
    "tima; y seria un conspirar con ella al agravio, si quisiesemos",
    "resentirnos de sus quejas, pues no habla en ellas sino la deses-",
    "peracion en los mismos trabajos que comunica, y que se esfuer-",
    "za, por ponerlos en un aspecto que conmueba la ternura",
    "del objeto à quien dirige la suya: Lejos de poder infamar",
    "con esto la España, antes contribuye à su gloria; por que de",
    "cada expresion sele exige un monumento à sus conquis-",
    "tas, y se percive un eco sonoro que repite perpetuamente",
    "su valor.",
    ("para", "No obstante lo dicho, no ha faltado extrangero"),
], start_role="text")

PAGE2 = [(62, 82, "heading", "HESPERIA"), (84, 96, "text", "LIBROS HISPANICOS"), (98, 108, "text", "ZARAGOZA"), (109, 119, "text", "ESPAÑA")]
PAGE4 = evenly(120, 410, [
    "La traductora puede ser Dª",
    "Maria Romero Masegosa y Cancelada",
    "Ver Palau, pag 343, tomo 6º",
    "GRAFFIGNY, Cartas de una",
    "Peruana, escritas en frances...",
    "Valladolid. 1792.",
    "(Se nombra a AZA,",
])
PAGES = {1: [], 2: PAGE2, 3: [], 4: PAGE4, 5: PAGE5, 6: PAGE6}
CAPTIONS = {1: "Cubierta del cuaderno, de papel pintado con flores y círculos sobre fondo azul."}
NOW = {"n": 1}


# ---- the index: the front matter, the translator's note, and the prologue with three summaries
INDEX = [(1, 0, 1, "Cubierta y guardas", None), (4, 0, 1, "Nota sobre la traductora", None), (5, 0, 1, "Prologo dela Traductora", None),
         (5, 1, 2, "Por qué traduce las Cartas", "scene"), (5, 12, 2, "Lo que tienen de curioso y de noble", "scene"), (6, 2, 2, "Las Cartas no ofenden a la nación", "scene")]

# ---- Keyword and entity extraction: categories, entities (with what the model would write of each) and the pages they are on
CATEGORIES = ["Personas", "Lugares", "Naciones y pueblos", "Obras y autores"]
ENTITIES = [
    ("Dª Maria Josefa de Rivadeneyra", "Personas", "Nombrada en la nota al pie del prólogo, señalada con (*).", [5]),
    ("Dª Maria Romero Masegosa y Cancelada", "Personas", "Posible traductora, según la nota a lápiz de la guarda.", [4]),
    ("Aza", "Personas", "El príncipe inca a quien Zilia escribe las cartas.", [4]),
    ("España", "Lugares", "La patria de la traductora, a la que dedica la traducción.", [5, 6]),
    ("la Corte", "Lugares", "Madrid, adonde llegó la traductora cuando leyó las cartas.", [5]),
    ("Valladolid", "Lugares", "Lugar de la edición de 1792.", [4]),
    ("Zaragoza", "Lugares", "Ciudad del librero cuya etiqueta lleva la guarda.", [2]),
    ("Nación Italiana", "Naciones y pueblos", "Una de las dos naciones en cuya lengua ya corrían las cartas.", [5]),
    ("Nación Francesa", "Naciones y pueblos", "La lengua original de las cartas.", [5]),
    ("Españoles", "Naciones y pueblos", "La nación que la obra podría parecer ofender.", [6]),
    ("Graffigny", "Obras y autores", "Autora de las Lettres d'une Péruvienne.", [4]),
    ("Cartas de una Peruana", "Obras y autores", "La obra traducida.", [4, 5]),
    ("Palau", "Obras y autores", "El repertorio bibliográfico citado en la nota de la guarda.", [4]),
]
ENTITIES_ON = ["España", "Nación Francesa", "Cartas de una Peruana"]

# ---- Transcription controls: a library of notes, two of them added to the document's notes, and a note of its own
LIBRARY = [{"name": "GRAV", "title": "Grave accents kept", "text": "Keep à, è and ò with the grave accent exactly as written (àla España, diò); do not add or remove accents."},
           {"name": "JOIN", "title": "Words run together", "text": "Keep words run together as written (àla, dela, selas): do not split them."},
           {"name": "LS", "title": "Long s", "text": "The hand writes long s; transcribe it as an ordinary s."},
           {"name": "MARG", "title": "Note at the foot", "text": "A note at the foot of the page marked (*) is a marginal note, not part of the text."}]
DOC_NOTE = "The translator's prologue, in her own hand: she writes in the first person."

# ---- Ask the model: what the editor asks, the passages each page gives, and the grouped answer
ASK = "Encuentra todas las razones que da la traductora para publicar las Cartas, y agrúpalas"
ASK_HITS = {
    5: ("La traductora explica por qué traduce y publica las Cartas.", [
        ("Protexto que han", "pensamientos y cuida"), ("Y fuese ò por creer que", "mo efecto"),
        ("ò por que deje obrar en mi el amor dela Patria", "relativo à"), ("lo curioso delos puntos histo", "de vuelo"),
        ("Todo contribu", "y racional"), ("Ellas finalmente tienen", "Italiana y Francesa")]),
    6: ("Responde a quien vea en las Cartas una ofensa a la nación.", [
        ("Hasta ahora ciertamente no la han merecido", "Hasta ahora ciertamente no la han merecido"), ("Lejos de poder infamar", "contribuye à su gloria")]),
}
ASK_GROUPS = [
    ("Lo que le dieron a ella", [("Las Cartas la distrajeron y le dieron gusto al llegar a la Corte.", 5, 1)]),
    ("El provecho de otros lectores", [("Pueden hacer a otros el mismo bien que a ella.", 5, 2)]),
    ("El amor a la patria", [("El amor de la Patria hace gustoso cuanto toca a España.", 5, 3),
                             ("Recuerdan las glorias y conquistas de las armas católicas.", 5, 5)]),
    ("El mérito de la obra", [("Lo curioso de los puntos históricos que tocan de paso.", 5, 4),
                              ("Son una recreación amena y racional.", 5, 5),
                              ("Ya corren en italiano y en francés, en manos de todos.", 5, 6)]),
    ("No ofenden a la nación", [("Hasta ahora no han tenido en España la acogida que merecen.", 6, 1),
                                ("Las quejas de Zilia no infaman a España: contribuyen a su gloria.", 6, 2)]),
]
ASK_LEAD = "La traductora da nueve razones en el prólogo (páginas 5 y 6), que caben en cinco grupos."


def stand_in():
    """The checks' stand-in model, answering with the pages above."""
    import mock_llm
    plain = mock_llm.answer

    def out(body, st, data):
        grammar = body.get("grammar") if not st.plain else None
        if st.plain or not grammar:
            return json.dumps(data, indent=2) if (body.get("response_format") or {}).get("type") == "json_schema" else "```json\n" + json.dumps(data) + "\n```"
        return json.dumps(data, ensure_ascii=False, separators=(",", ":"))

    def answer(body, st):
        prompt, images = mock_llm._text_of(body.get("messages") or [])
        props = mock_llm._schema_from(prompt).get("properties") or {}
        top = next(iter(props), None)
        keys = list(((props.get(top) or {}).get("items") or {}).get("properties") or {})
        page = PAGES.get(NOW["n"], [])
        wrong = WRONG5 if NOW["n"] == 5 else {}
        if "Decide what kind of reply they want" in prompt:
            return out(body, st, {top: True})
        if "answer the editor's search" in prompt:
            pages = [int(x) for x in __import__("re").findall(r"=== PAGE (\d+) ===", prompt)]
            return out(body, st, {"hits": [{"page": n, "why": ASK_HITS[n][0], "quotes": [{"start": a, "end": b} for a, b in ASK_HITS[n][1]]} for n in pages if n in ASK_HITS]})
        if "From these alone, write the complete reply" in prompt:
            return out(body, st, {"answer": ASK_LEAD, "groups": [{"title": t, "items": [{"text": x, "refs": [{"page": n, "quote": k}]} for x, n, k in items]} for t, items in ASK_GROUPS]})
        if "Write a caption for it" in prompt:
            return out(body, st, {top: CAPTIONS.get(NOW["n"], "Detalle de la página.")})
        if "Transcribe this page" in prompt and images and "<image" not in prompt[:0]:
            if "Meet me" in prompt or len(json.dumps(body)) < 60000:
                return plain(body, st)                 # the connection test's sample image
            data = {top: [dict(zip(keys, [t, b, role, wrong.get(text, (text,))[0]])) for t, b, role, text in page]}
            if len(props) > 1:
                data[list(props)[1]] = False
            return out(body, st, data)
        if "Work out the structure" in prompt:
            text = prompt.split("THE TEXT", 1)[-1]
            want = [(4, 1, 1, "Nota sobre la traductora"), (5, 1, 1, "Prologo dela Traductora")]
            return out(body, st, {top: [dict(zip(keys, w)) for w in want if f"\n{w[0]}.{w[1]}: " in text]})
        if "Check a transcription" in prompt and "the new mill" not in prompt:
            back = {w: (text, kind) for text, (w, kind) in wrong.items()}
            import re
            draft = re.findall(r"^(\d+): (.*)$", prompt.split("DRAFT:\n", 1)[-1], re.M)
            return out(body, st, {top: [dict(zip(keys, [int(i), back[t][1], back[t][0]])) for i, t in draft if t in back]})
        return plain(body, st)
    mock_llm.answer = answer
    return mock_llm.start(delay=0.0)


def with_blank_pages(src, count=42):
    """The PDF with blank leaves added -> path of a new file in a temporary folder."""
    import pypdfium2 as pdfium
    from PIL import Image
    first = pdfium.PdfDocument(src)[0].render(scale=1.0).to_pil().convert("RGB")
    blank = Image.new("RGB", (int(first.height * 0.72), first.height), (243, 236, 219))
    path = os.path.join(tempfile.mkdtemp(prefix="traslado-shots-"), "Comedia El Eugenio - La sabia indiscreta.pdf")
    first.save(path, "PDF", save_all=True, append_images=[blank] * count)
    return path


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("f11909")
    ap.add_argument("comedia")
    ap.add_argument("--out", default=os.path.join(ROOT, "docs", "images"))
    ap.add_argument("--blank", type=int, default=42)
    args = ap.parse_args()
    home = tempfile.mkdtemp(prefix="traslado-shots-home-")
    os.environ["TRASLADO_HOME"] = home
    srv, st, url = stand_in()
    from werkzeug.serving import make_server
    from playwright.sync_api import sync_playwright
    from app.server import create_app
    app = create_app()
    app.engine.start()
    web = make_server("127.0.0.1", 0, app, threaded=True)
    threading.Thread(target=web.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{web.server_port}/?t={app.token}"
    cl, H = app.test_client(), {"X-Traslado-Token": app.token}
    get = lambda i: cl.get(f"/api/docs/{i}", headers=H).get_json()

    def wait(fn, what, limit=180):
        t0 = time.time()
        while time.time() - t0 < limit:
            if fn():
                return
            time.sleep(0.3)
        raise SystemExit("timed out waiting for " + what)
    os.makedirs(args.out, exist_ok=True)
    shot = lambda pg, name: (pg.screenshot(path=os.path.join(args.out, name + ".png")), print("  wrote", name + ".png"))
    try:
        with sync_playwright() as pw:
            br = pw.chromium.launch()
            pg = br.new_page(viewport={"width": 1600, "height": 1000}, device_scale_factor=1.2)
            errors = []
            pg.on("pageerror", lambda e: errors.append(str(e)))
            pg.goto(base)
            pg.wait_for_selector("text=Drop scans, photos or PDFs here")
            time.sleep(0.8)
            shot(pg, "first-launch")
            # the model, then the two documents
            assert cl.post("/api/backend/test", headers=H, json={"mode": "remote", "url": url + "/v1", "model_label": "Qwen3.5 4B (4-bit)"}).get_json()["ok"]
            up = lambda path, name: cl.post("/api/docs", headers=H, data={"files": [(io.BytesIO(open(path, "rb").read()), name)]},
                                            content_type="multipart/form-data").get_json()["doc"]["id"]
            app.settings.update({"advanced": dict(app.settings.get()["advanced"], auto_outline=False)})
            f = up(args.f11909, "F11909.pdf")
            for n in range(1, len(get(f)["doc"]["pages"]) + 1):          # one page at a time, so the stand-in knows which
                NOW["n"] = n
                cl.post(f"/api/docs/{f}/reread", headers=H, json={"pages": [n]})
                wait(lambda: get(f)["doc"]["pages"][n - 1]["state"] == "ready" and not (get(f)["doc"].get("jobs") or {}).get("figures", {}).get("state") in ("queued", "working"),
                     f"page {n}")
                time.sleep(0.5)
            cl.patch(f"/api/docs/{f}", headers=H, json={"name": "Cartas de una Peruana (F11909)"})
            # the stand-in answers at once: give the time estimates a speed like a real model's
            app.settings.update({"speed": {"model": "Qwen3.5 4B (4-bit)", "sec_per_page": 41.0, "n": 6}})
            c = up(with_blank_pages(args.comedia, args.blank), "Comedia El Eugenio - La sabia indiscreta.pdf")
            p5 = get(f)["doc"]["pages"][4]
            print("  page 5:", len(p5["lines"]), "lines,", sum(1 for ln in p5["lines"] if ln.get("status") == "flag"), "to review; masks", [m.get("by") for m in p5.get("masks") or []],
                  "columns", len(p5.get("columns") or []), "figures", len(p5.get("figures") or []))
            def made(d):
                ids = {p["n"]: [ln["id"] for ln in p.get("lines") or [] if ln.get("role") != "margin"] for p in d["pages"]}
                d["outline"]["sections"] = [dict({"id": "s%d" % k, "title": t, "level": lv, "page": n, "line": (ids[n][at] if ids[n] else 1), "locked": False, "by": "model"},
                                                  **({"kind": "scene"} if kind else {})) for k, (n, at, lv, t, kind) in enumerate(INDEX)]
                d["outline"].update(state="ready", error="")
                d["vocab"]["types"] = list(CATEGORIES)
                d["vocab"]["items"] = [{"id": "e%d" % k, "term": t, "type": c, "about": a, "by": "model"} for k, (t, c, a, _p) in enumerate(ENTITIES)]
                for p in d["pages"]:
                    p["tags"] = ["e%d" % k for k, x in enumerate(ENTITIES) if p["n"] in x[3]]
                    p["tagged"] = int(p.get("rev") or 0)
                from app import tags as tags_mod
                tags_mod.count_terms(d, d["vocab"]["items"])          # (each entity's page counts, as after a real tagging)
            app.store.mutate(f, made)
            pg.evaluate("localStorage.setItem('traslado.pin', '1'); localStorage.setItem('traslado.pw', '360'); localStorage.setItem('traslado.tw', '560')")
            pg.goto(base + "#/library")
            pg.reload()
            pg.wait_for_selector(".shelf")
            time.sleep(1.5)
            shot(pg, "library")
            pg.goto(base + f"#/review/{f}/5")
            pg.wait_for_selector(".flow [data-line]")
            time.sleep(1.5)
            flagged = next((ln["id"] for ln in p5["lines"] if ln.get("status") == "flag"), None)
            if flagged:
                pg.click(f'.flow [data-line="{flagged}"]')
                time.sleep(0.8)
            shot(pg, "review")
            # ---- Transcription controls
            app.settings.update({"saved_notes": LIBRARY})
            cl.patch(f"/api/docs/{f}", headers=H, json={"options": {"notes": DOC_NOTE, "parts": [{"name": x["name"], "title": x["title"], "text": x["text"]} for x in LIBRARY[:2]]}})
            pg.goto(base + f"#/review/{f}/5")
            pg.reload()
            pg.wait_for_selector(".flow [data-line]")
            pg.click('[data-ctl="config"]')
            pg.wait_for_selector(".nbsheet")
            time.sleep(1.2)
            shot(pg, "controls")
            # ---- Keyword and entity extraction
            pg.click('[data-ctl="keywords"]')
            pg.wait_for_selector(".erow")
            time.sleep(0.8)
            for term in ENTITIES_ON:
                pg.locator(".erow", has_text=term).first.locator(".etog").click()
                time.sleep(0.3)
            pg.evaluate("document.querySelectorAll('.lines.doctab').forEach(e => e.scrollTop = 0)")
            pg.mouse.move(5, 1150)
            time.sleep(1.0)
            shot(pg, "entities")
            for term in ENTITIES_ON:                       # (switched off again: the pictures after this show no filter)
                pg.locator(".erow", has_text=term).first.locator(".etog").click()
                time.sleep(0.2)
            # ---- Ask the model: a request for everything of a kind, answered in groups
            pg.click('[data-ctl="ask"]')
            pg.wait_for_selector(".composer textarea")
            pg.fill(".composer textarea", ASK)
            pg.locator(".composer button", has_text="Ask").click()
            wait(lambda: (get(f)["doc"].get("jobs") or {}).get("search", {}).get("state") not in ("queued", "working"), "the answer")
            pg.wait_for_selector(".apgroup")
            time.sleep(1.2)
            shot(pg, "ask")
            pg.goto(base + f"#/export/{f}")
            pg.wait_for_selector(".panel.exp")
            time.sleep(1.0)
            pg.fill("#pjump", "5")
            pg.press("#pjump", "Enter")
            time.sleep(1.5)
            shot(pg, "export")
            br.close()
            if errors:
                print("  page errors:", errors[:3])
    finally:
        web.shutdown()
        app.engine.shutdown()
        srv.shutdown()


if __name__ == "__main__":
    main()
