"""The model test in Settings: a few small tasks of the kinds Traslado gives a model, each kept with what was sent
and what came back, so the settings screen can show them.

    read      a printed sample line: the model must take an image and answer in the expected form (decides the test)
    revise    the check pass: the same line with one word wrong in the draft; the model should give the line right
    ask       (optional) searching by meaning: two short pages, a question that only one of them answers
    keywords  (optional) the index: a short passage whose people and places should be found

Only "read" decides whether the model can be used; the others say how well it does the rest of the work. Each
step is graded "good", "fair" or "poor"; a task graded poor is turned off for that model until the person turns
it on (see pipeline: tasks_on).
"""
import base64
import difflib
import json
import time
import unicodedata

from . import ingest, schemas, tags
from .llm import LLMError

REVISE_DRAFT = "Meet me at the new mill at 7"          # one word wrong: the page says "old"

ASK_PAGES = [(1, "Cuentas del convento para el mes de marzo: harina, aceite, velas y la limosna del señor obispo."),
             (2, "Estando en la oración de la noche vi a la Virgen rodeada de luz, y me dijo que no temiese.")]
ASK_QUERY = "a vision or mystical experience"
ASK_WANT = 2

KEYWORD_TEXT = ("Carta de sor María de Jesús de Ágreda al rey Felipe IV, escrita en el convento de Ágreda "
                "a 4 de junio de 1645, sobre la guerra en Cataluña.")
KEYWORD_WANT = ["María de Jesús de Ágreda", "Felipe IV", "Ágreda", "Cataluña"]
KEYWORD_TYPES = ["person", "place", "subject"]


def _plain(s):
    s = unicodedata.normalize("NFKD", str(s or "")).encode("ascii", "ignore").decode().lower()
    return " ".join(s.split())


def _same(a, b):
    return difflib.SequenceMatcher(None, _plain(a), _plain(b)).ratio()


def _jpeg_url(jpeg):
    return "data:image/jpeg;base64," + base64.b64encode(jpeg).decode("ascii")


def _call(step, fn):
    """Run one task, timing it; the step records what came back, or the error."""
    t0 = time.perf_counter()
    try:
        data, info = fn()
        step["raw"] = json.dumps(data, ensure_ascii=False)
        step["tokens"] = int(info.get("out_tokens") or 0)
        step["mode"] = info.get("mode")
        return data
    except LLMError as e:
        step.update(ok=False, error=str(e))
        return None
    finally:
        step["seconds"] = round(time.perf_counter() - t0, 2)


def read(c):
    jpeg = ingest.sample_image()
    step = {"key": "read", "label": "Transcribe", "image": _jpeg_url(jpeg), "sent": "The sample page, with the transcription instruction.",
            "want": ingest.SAMPLE_TEXT}
    data = _call(step, lambda: c.structured("read", schemas.READ_SCHEMA, schemas.READ_INSTRUCTION.format(guess=schemas.GUESS_BEST),
                                             jpeg, None, schemas.SYSTEM, False, 400))
    if data is None:
        if "error" in step and step["error"]:
            raise LLMError(step["error"])
        return step
    got = " ".join(ln.get("text", "") for ln in data.get("lines") or [])
    score = _same(got, ingest.SAMPLE_TEXT)
    step.update(got=got, score=round(score, 2), ok=score >= 0.6,
                say="Read the sample line." if score >= 0.9 else "Read the sample, with differences." if score >= 0.6
                else "Did not read the sample image.")
    return step


def revise(c):
    jpeg = ingest.sample_image()
    step = {"key": "revise", "label": "Revise", "image": _jpeg_url(jpeg), "sent": "The sample page and a draft with one word wrong:\n1. " + REVISE_DRAFT,
            "want": ingest.SAMPLE_TEXT}
    data = _call(step, lambda: c.structured("check", schemas.CHECK_SCHEMA, schemas.CHECK_INSTRUCTION.format(guess=schemas.GUESS_BEST),
                                             jpeg, "DRAFT:\n" + schemas.draft_listing([REVISE_DRAFT]), schemas.SYSTEM, False, 400))
    if data is None:
        return step
    fixes = [f for f in data.get("fixes") or [] if int(f.get("line") or 0) == 1]
    got = fixes[0].get("text", "") if fixes else ""
    score = _same(got, ingest.SAMPLE_TEXT) if got else 0.0
    step.update(got=got or "(no change suggested)", score=round(score, 2), ok=score >= 0.9,
                say="Found the wrong word and gave the line right." if score >= 0.9
                else "Saw the line was wrong, but did not give it right." if fixes
                else "Missed the wrong word: revising with this model will let errors through.")
    return step


def ask(c):
    step = {"key": "ask", "label": "Ask", "sent": f"Question: {ASK_QUERY}\n" + "\n".join(f"Page {n}: {t}" for n, t in ASK_PAGES),
            "want": f"page {ASK_WANT}"}
    hits = None

    def go():
        nonlocal hits
        hits, info = tags.search_step(c, ASK_PAGES, ASK_QUERY)
        return {"hits": hits}, info
    data = _call(step, go)
    if data is None:
        return step
    pages = [h["page"] for h in hits]
    step["pages"] = pages
    step["unquoted"] = any(h.get("unverified") for h in hits)        # it could not give a quote that is in the page
    step.update(got=("; ".join(f"page {h['page']}: {h.get('why', '')}" + "".join(f" “{q}”" for q in h.get("quotes") or []) for h in hits) or "(no page)"),
                ok=bool(pages) and pages[0] == ASK_WANT and 1 not in pages,
                say="Found the right page, but gave no quote that stands in it." if pages == [ASK_WANT] and step["unquoted"]
                else "Found the right page, and only that one, with a quote from it." if pages == [ASK_WANT]
                else "Found the right page first, and another as well." if pages and pages[0] == ASK_WANT
                else "Did not find the page that answers the question.")
    return step


def keywords(c):
    step = {"key": "keywords", "label": "Keywords", "sent": KEYWORD_TEXT, "want": ", ".join(KEYWORD_WANT)}
    found = None

    def go():
        nonlocal found
        found, info = tags.vocab_step(c, [(1, KEYWORD_TEXT)], "People and places named in the text.", KEYWORD_TYPES, [], 1)
        return {"items": found}, info
    data = _call(step, go)
    if data is None:
        return step
    terms = [x["term"] for x in found]
    hit = [w for w in KEYWORD_WANT if any(_same(w, t) >= 0.8 or _plain(w) in _plain(t) for t in terms)]
    step.update(got=", ".join(f"{x['term']} ({x['type']})" for x in found) or "(nothing)", score=round(len(hit) / len(KEYWORD_WANT), 2),
                ok=len(hit) >= len(KEYWORD_WANT) - 1,
                say=f"Found {len(hit)} of the {len(KEYWORD_WANT)} names." + ("" if len(hit) == len(KEYWORD_WANT) else " Missed: " + ", ".join(w for w in KEYWORD_WANT if w not in hit) + "."))
    return step


TASKS = {"revise": "Check each page against the scan", "ask": "Ask the model", "keywords": "Keywords and tagging"}


def grade(step):
    """-> "good" | "fair" | "poor" """
    if step.get("error") or not step.get("got"):
        return "poor"
    k, sc = step["key"], step.get("score")
    if k == "read":
        return "good" if sc >= 0.9 else "fair" if sc >= 0.6 else "poor"
    if k == "revise":
        return "good" if sc >= 0.9 else "fair" if not step["got"].startswith("(") else "poor"
    if k == "ask":
        return "good" if step.get("pages") == [ASK_WANT] and not step.get("unquoted") else "fair" if step.get("pages") and step["pages"][0] == ASK_WANT else "poor"
    if k == "keywords":
        return "good" if sc >= 1 else "fair" if sc >= 0.5 else "poor"
    return "fair"


def run(c, more=False):
    """-> steps. Raises LLMError when the model cannot even be asked (the read step fails at the server)."""
    steps = [read(c)]
    if steps[0].get("ok"):
        steps.append(revise(c))
        if more:
            steps += [ask(c), keywords(c)]
    for st in steps:
        st["grade"] = grade(st)
    return steps
