"""A stand-in model server for tests and for trying the interface without a model.

It speaks enough of llama-server's API for the app: /v1/models, /props, /tokenize, /health and a streamed
/v1/chat/completions that honours the app's grammar probe, its JSON-schema probe, and the two page passes
(it "reads" the fixed sample page below and "checks" it, returning the same doubts every time).

    python tests/mock_llm.py --port 8099            # behaves like llama-server (grammar honoured)
    python tests/mock_llm.py --port 8099 --plain    # behaves like a plain server: no grammar, fenced indented JSON
"""
import argparse
import json
import re
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

# (top, bottom, role, what is written, what the first read gets wrong)
PAGE = [
    (60, 120, "heading", "March 14 - Seed trial, bed 3", None),
    (160, 220, "para", "Sowed 24 rows of the heirloom beans,", None),
    (240, 300, "text", "spacing about 6 inches apart.", "spacing about 8 inches apart."),
    (320, 380, "text", "Soil was still cold; covered with straw.", None),
    (420, 480, "para", "Mrs. Albright says frost is likely", "Mrs. Allbright says frost is likely"),
    (500, 560, "text", "until the first week of April.", None),
    (600, 660, "para", "Check again Thursday - bring twine", "Check again Thursday - bring [unclear]"),
    (680, 740, "text", "and the long-handled hoe.", None),
]
SAMPLE_LINE = "Meet me at the old mill at 7"


class State:
    def __init__(self, plain=False, runaway_first=False, delay=0.0):
        self.plain, self.runaway_first, self.delay = plain, runaway_first, delay
        self.calls, self.bodies = 0, []
        self.pace = 0.0                    # seconds between pieces of an answer, to watch it being written
        self.confirm, self.confirms, self.regions = None, 0, []
        self.vocab_calls, self.tag_calls, self.search_calls, self.skip_page = [], [], [], None
        self.title_calls = []
        self.book, self.read_images = False, []      # the answer to give when asked to confirm boxes (None: in order)


def _schema_from(prompt):
    m = re.search(r"JSON SCHEMA:\n(\{.*\})", prompt)
    return json.loads(m.group(1)) if m else {}


def _text_of(messages):
    out, images = [], 0
    for m in messages:
        c = m.get("content")
        if isinstance(c, str):
            out.append(c)
        else:
            for part in c or []:
                if part.get("type") == "text":
                    out.append(part["text"])
                elif part.get("type") == "image_url":
                    images += 1
                    out.append(f"<image {len(part['image_url']['url'])}>")
    return "\n".join(out), images


def answer(body, st):
    prompt, images = _text_of(body.get("messages") or [])
    grammar = body.get("grammar") if not st.plain else None
    rf = body.get("response_format") or {}
    if grammar and grammar.strip().startswith('root ::= "') and "{" not in grammar:
        return re.match(r'root ::= "([^"]*)"', grammar.strip()).group(1)
    if "Say hello" in prompt:
        return "Hello."
    if '{"ok": true}' in prompt:
        return '{"ok": true}' if rf.get("type") == "json_schema" else "Sure: ok is true."
    schema = _schema_from(prompt)
    props = schema.get("properties") or {}
    top_key = next(iter(props), None)
    item_keys = list(((props.get(top_key) or {}).get("items") or {}).get("properties") or {})
    weak_at = getattr(st, "weak", False)           # st.weak: the stand-in does poorly at the model test's extra tasks (True, or a set of them)
    weak = weak_at is True
    if "Write a caption for it" in prompt:
        st.caption_calls = getattr(st, "caption_calls", []) + [prompt]
        data = {top_key: "Una vista de la ciudad, grabada."}
    elif "Ágreda" in prompt and "Build a list of keywords and entities" in prompt:
        found = [] if weak or "keywords" in (weak_at or ()) else [("María de Jesús de Ágreda", "person"), ("Felipe IV", "person"), ("Ágreda", "place"), ("Cataluña", "place")]
        data = {top_key: [dict(zip(item_keys, list(f) + ["Nombrada en la carta."])) for f in found]}
    elif "The quotes you gave for it are not in the page" in prompt:
        # asked again for quotes that are really in the page: st.bad_quotes says how many more times to get it wrong
        st.requotes = getattr(st, "requotes", 0) + 1
        text = prompt.split("===\n", 1)[-1]
        qk = list(((props.get(top_key) or {}).get("items") or {}).get("properties") or {})
        words = text.split("\n")[0].split()
        if getattr(st, "bad_quotes", 0) > 0:
            st.bad_quotes -= 1
            data = {top_key: [dict(zip(qk, ["words that are", "not on the page"]))]}
        else:
            data = {top_key: [dict(zip(qk, [" ".join(words[:3]), " ".join(words[-2:])]))]}
    elif "Now the editor asks a follow-up" in prompt:
        # a follow-up: answered from the pages already cited, unless it asks to look further ("elsewhere")
        st.follow_calls = getattr(st, "follow_calls", []) + [prompt]
        ask = prompt.split("THE FOLLOW-UP:", 1)[1].split("\n", 1)[0]
        pages = [int(x) for x in re.findall(r"^PAGE (\d+):", prompt, re.M)]
        names = list(props)
        pk = list((props[names[4]].get("items") or {}).get("properties") or {})
        rk = list((((props[names[4]].get("items") or {}).get("properties") or {}).get(pk[1]) or {}).get("items", {}).get("properties") or {})
        if "elsewhere" in ask:
            data = dict(zip(names, ["search", "Where else in the notebook is the frost mentioned?", "answer", "", []]))
        else:
            data = dict(zip(names, ["answer", "", "answer", "Yes: it is the same frost the first answer speaks of.",
                                    [dict(zip(pk, ["The note of page %d says so." % pages[0], [dict(zip(rk, [pages[0], 0]))]]))]]))
    elif "keeps a note of instructions for transcribing documents" in prompt:
        note = prompt.split("THE NOTE:", 1)[1].strip()
        data = dict(zip(list(props), ["".join(w[0] for w in note.split()[:3]).upper() or "N", " ".join(note.split()[:3]).strip(".").capitalize()]))
    elif "Decide what kind of reply they want" in prompt:
        st.intent_calls = getattr(st, "intent_calls", 0) + 1
        asked = prompt.split("THE EDITOR'S REQUEST:", 1)[1].split("\n", 1)[0].lower()
        data = {list(props)[0]: "all instances" in asked or "every " in asked}
    elif "Write the one or two sentences that open the reply" in prompt:
        st.lead_calls = getattr(st, "lead_calls", []) + [prompt]
        data = {list(props)[0]: "Frost is spoken of throughout the notebook."}
    elif "From these alone, write the complete reply" in prompt:
        st.full_calls = getattr(st, "full_calls", []) + [prompt]
        pages = [int(x) for x in re.findall(r"^PAGE (\d+):", prompt, re.M)]
        if getattr(st, "full_cap", 0) and len(pages) > st.full_cap:
            st.cut = True                                  # more than one answer holds: the call ends at its token limit
        ak, gk = list(props)[:2]
        gp = (props[gk].get("items") or {}).get("properties") or {}
        tk, ik = list(gp)[:2]
        ip = (gp[ik].get("items") or {}).get("properties") or {}
        xk, fk = list(ip)[:2]
        rk = list((ip[fk].get("items") or {}).get("properties") or {})
        half = max(1, len(pages) // 2)
        mk = lambda ns: [{xk: "Frost is spoken of on page %d." % n, fk: [dict(zip(rk, [n, 1]))]} for n in ns]
        data = {ak: "Frost is mentioned on %d pages." % len(pages), gk: [{tk: "Early in the notebook", ik: mk(pages[:half])}, {tk: "Later", ik: mk(pages[half:])}]}
    elif "From these alone, write what the editor is given first" in prompt:
        st.summary_calls = getattr(st, "summary_calls", []) + [prompt]
        pages = [int(x) for x in re.findall(r"^PAGE (\d+):", prompt, re.M)]
        pk = list(((props.get("points") or props.get(list(props)[2])) .get("items") or {}).get("properties") or {})
        rk = list((((props.get(list(props)[2]).get("items") or {}).get("properties") or {}).get(pk[1]) or {}).get("items", {}).get("properties") or {})
        bad = getattr(st, "bad_refs", False) and "YOUR FIRST ANSWER HAD THESE FAULTS" not in prompt
        find = "where " in prompt.split("THE EDITOR'S REQUEST:", 1)[1].split("\n", 1)[0].lower()
        data = dict(zip(list(props), ["find" if find else "answer", "" if find else "The frost is expected until early April.",
                                      [] if find else [dict(zip(pk, ["Frost is likely until the first week of April.", [dict(zip(rk, [999 if bad else pages[0], 1]))]]))]]))
    elif "decide the TYPES OF ENTRY" in prompt:
        st.types_calls = getattr(st, "types_calls", []) + [prompt]
        have = prompt.split("Read the part", 1)[0]
        data = {top_key: [t for t in ["person", "plant", "date"] if t not in have.split("TYPES", 2)[-1] or "TYPES ALREADY" not in have and "TYPES FOUND" not in have]}
    elif "a vision or mystical experience" in prompt:
        qk = list((((props.get(top_key) or {}).get("items") or {}).get("properties") or {}).get(item_keys[2], {}).get("items", {}).get("properties") or {})
        data = {top_key: [dict(zip(item_keys, [1 if weak or "ask" in (weak_at or ()) else 2, "the vision of the Virgin",
                                               [dict(zip(qk, ["Cuentas del convento", "mes de marzo"] if weak or "ask" in (weak_at or ()) else ["vi a la Virgen", "no temiese."]))]]))]}
    elif "Check a transcription" in prompt and "the new mill" in prompt:
        data = {top_key: [] if weak else [dict(zip(item_keys, [1, "word", "Meet me at the old mill at 7"]))]}
    elif "Build a list of keywords and entities" in prompt:
        # every capitalised word of the part that is not on the list yet is a "person"; "beans" is a keyword
        st.vocab_calls.append(prompt)
        known = prompt.split("ALREADY ON THE LIST", 1)[1].split("THE TEXT", 1)[0] if "ALREADY ON THE LIST" in prompt else ""
        text = prompt.split("THE TEXT", 1)[1]
        found = []
        for w in re.findall(r"\b(Allbright|Albright|Thursday|April|March)\b", text):
            if w not in known and w not in [f[0] for f in found]:
                found.append((w, "person" if "bright" in w else "date"))
        if "beans" in text and "beans" not in known:
            found.append(("beans", "keyword"))
        data = {top_key: [dict(zip(item_keys, list(f) + [f"A {f[1]} named in the notebook."])) for f in found]}
    elif "with entries from the editor's list" in prompt:
        st.tag_calls.append(prompt)
        entries = {int(k): t for k, t in re.findall(r"^(\d+): (.+?) \(", prompt.split("THE LIST", 1)[1].split("Use only numbers", 1)[0], re.M)}
        hit = lambda text: [k for k, t in entries.items() if t.lower() in text.lower()]
        if "=== PAGE" in prompt:
            pages = re.findall(r"=== PAGE (\d+) ===\n(.*?)(?=\n\n=== PAGE|\Z)", prompt.split("Give every page exactly once.", 1)[1], re.S)
            rows = [(int(n), hit(t)) for n, t in pages]
            if st.skip_page:
                rows = [r for r in rows if r[0] != st.skip_page]
            data = {top_key: [dict(zip(item_keys, r)) for r in rows]}
        else:
            data = {top_key: hit(prompt.split("PAGE ", 1)[-1])}
    elif "describe its layout. Do not transcribe anything" in prompt:
        # the look over a document: the stand-in sees every page upside down unless told otherwise (st.way)
        st.survey_calls = getattr(st, "survey_calls", 0) + 1
        seen = {"writing": "handwritten", "way": getattr(st, "way", "upside_down"), "pages": 1, "facing_strip": False, "columns": 1,
                "margin_notes": False, "footnotes": False, "picture": False}
        data = {k: seen[k] for k in props}
    elif "Suggest a title for a transcribed manuscript" in prompt:
        st.title_calls.append(prompt)
        data = {"title": "Cuaderno de la huerta, marzo y abril.", "about": "A garden notebook: sowing beans and waiting for the frost to end."}
        data = dict(zip(list(props), [data["title"], data["about"]]))
    elif "answer the editor's search" in prompt:
        st.search_seen = getattr(st, "search_seen", []) + [prompt]
        st.search_calls.append(prompt)
        pages = re.findall(r"=== PAGE (\d+) ===\n(.*?)(?=\n\n=== PAGE|\Z)", prompt, re.S)
        qk = list((((props.get(top_key) or {}).get("items") or {}).get("properties") or {}).get(item_keys[2], {}).get("items", {}).get("properties") or {})

        def quote(text):
            # the page's line about the frost, as its first and last words (st.bad_quotes: invented ones, to be asked again)
            line = next((ln for ln in text.split("\n") if "frost" in ln), text.split("\n")[0]).split()
            if getattr(st, "bad_quotes", 0) > 0:
                return [dict(zip(qk, ["words that are", "not on the page"]))]
            return [dict(zip(qk, [" ".join(line[:3]), " ".join(line[-2:])]))]
        data = {top_key: [dict(zip(item_keys, [int(n), "mentions the frost", quote(t)])) for n, t in pages if int(n) % 2 == 1]}
    elif "red boxes drawn around" in prompt:
        n_boxes = int(re.search(r"There are (\d+) boxes", prompt).group(1))
        m = len(re.findall(r"^\d+: ", prompt.split("LINES:\n", 1)[-1], re.M))
        st.confirms += 1
        data = {top_key: st.confirm if st.confirm is not None else [min(i, n_boxes) for i in range(1, m + 1)]}
    elif "one part of the page" in prompt:
        st.regions.append(prompt)
        data = {top_key: [dict(zip(item_keys, [200, 450, "text", "con licencia de los superiores"])),
                          dict(zip(item_keys, [550, 800, "text", "en Madrid, año de 1689"]))]}
    elif "Transcribe this page" in prompt:
        if not images:
            data = {top_key: []}
        elif len(prompt) and re.search(r"<image (\d+)>", prompt) and int(re.search(r"<image (\d+)>", prompt).group(1)) < 40000:
            data = {top_key: [dict(zip(item_keys, [300, 700, "para", SAMPLE_LINE]))]}
        else:
            data = {top_key: [dict(zip(item_keys, [t, b, role, wrong or text])) for t, b, role, text, wrong in PAGE]}
    elif "one of its entries is said to begin on this page" in prompt:
        # the entry stands as it is: a section at its own line, under its own title
        st.review_calls = getattr(st, "review_calls", []) + [prompt]
        m = re.search(r'^  "(.*)", at line (\d+)$', prompt, re.M)
        data = dict(zip(list(props), ["section", int(m.group(2)), m.group(1)]))
    elif "give the document its top level" in prompt:
        # three parts over the list: the first section alone, the last alone, the rest between; nothing folded or dropped
        st.group_calls = getattr(st, "group_calls", []) + [prompt]
        nums = [int(x) for x in re.findall(r"^(\d+)\. ", prompt.split("THE SECTIONS", 1)[-1], re.M)]
        names = list(props)
        pk = list((props[names[0]].get("items") or {}).get("properties") or {})
        data = {names[0]: [dict(zip(pk, [1, "Front matter"])), dict(zip(pk, [2, "The notebook"])), dict(zip(pk, [nums[-1], "Back matter"]))] if getattr(st, "grouping", False) and len(nums) > 3 else [dict(zip(pk, [1, "All"]))],
                names[1]: [], names[2]: []}
    elif "as entries for a table of contents under this section" in prompt:
        # two situations in every section it is shown: at its first line and at its fourth
        st.scene_calls = getattr(st, "scene_calls", []) + [prompt]
        places = re.findall(r"^(\d+)\.(\d+): ", prompt.split("THE TEXT:", 1)[-1], re.M)
        data = {top_key: [dict(zip(item_keys, [int(places[k][0]), int(places[k][1]), t])) for k, t in ((0, "The beans are sown."), (3, "Frost is expected")) if k < len(places)]}
    elif "Work out the structure" in prompt:
        # one section at the first line of every page in the part it was given; never at a locked place
        body_text = prompt.split("THE TEXT", 1)[-1]
        locked = set(re.findall(r"^(\d+\.\d+) level", prompt.split("THE TEXT", 1)[0], re.M)) if "LOCKED SECTIONS" in prompt else set()
        firsts = {}
        for pg, ln, words in re.findall(r"^(\d+)\.(\d+): (.*)$", body_text, re.M):
            firsts.setdefault(int(pg), (int(ln), words))
        data = {top_key: [dict(zip(item_keys, [pg, ln, 1, f"Part {pg}: {words[:24]}"])) for pg, (ln, words) in sorted(firsts.items())
                          if f"{pg}.{ln}" not in locked]}
    elif "Check a transcription" in prompt:
        draft = re.findall(r"^(\d+): (.*)$", prompt.split("DRAFT:\n", 1)[-1], re.M)
        truth = {wrong: (text, kind) for (_t, _b, _r, text, wrong), kind in zip(PAGE, ["", "", "number", "", "name", "", "unclear", ""]) if wrong}
        data = {top_key: [dict(zip(item_keys, [int(i), truth[t][1], truth[t][0]])) for i, t in draft if t in truth]}
    else:
        return "I am a test server."
    if st.book and "Transcribe this page" in prompt and "one part of the page" not in prompt and len(props) > 1 and images:
        data[list(props)[1]] = True
        st.read_images.append(len(json.dumps(body)))
    if st.plain or not grammar:
        if rf.get("type") == "json_schema":
            return json.dumps(data, indent=2)
        return "Here you go:\n```json\n" + json.dumps(data, indent=2) + "\n```"
    return json.dumps(data, ensure_ascii=False, separators=(",", ":"))


class Handler(BaseHTTPRequestHandler):
    st = None

    def log_message(self, *a):
        pass

    def _send(self, code, obj):
        raw = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self):
        if self.path == "/health":
            return self._send(200, {"status": "ok"})
        if self.path == "/v1/models":
            return self._send(200, {"data": [{"id": "mock-vision-model"}]})
        if self.path == "/props" and not self.st.plain:
            return self._send(200, {"default_generation_settings": {"n_ctx": getattr(self.st, "ctx_limit", 0) or 16384}, "chat_template": "x"})
        self._send(404, {"error": "not found"})

    def do_POST(self):
        n = int(self.headers.get("Content-Length") or 0)
        body = json.loads(self.rfile.read(n) or b"{}")
        if self.path == "/tokenize" and not self.st.plain:
            return self._send(200, {"tokens": list(range(max(1, len(body.get("content", "")) // 4)))})
        if self.path == "/v1/embeddings":
            # a stand-in for an embedding model: words hashed into a vector, so texts sharing words lie close
            if not getattr(self.st, "embeddings", True):
                return self._send(501, {"error": "not an embedding model"})
            import hashlib, math, re as _re
            self.st.embed_calls = getattr(self.st, "embed_calls", 0) + 1
            out = []
            for i, t in enumerate(body.get("input") or []):
                v = [0.0] * 96
                for w in _re.findall(r"[a-záéíóúñ]{3,}", t.lower().split("query:")[-1]):
                    v[int(hashlib.md5(w[:6].encode()).hexdigest(), 16) % 96] += 1.0
                nrm = math.sqrt(sum(x * x for x in v)) or 1.0
                out.append({"index": i, "embedding": [x / nrm for x in v]})
            return self._send(200, {"data": out})
        if self.path != "/v1/chat/completions":
            return self._send(404, {"error": "not found"})
        st = self.st
        st.calls += 1
        st.bodies.append(body)
        if st.plain and "chat_template_kwargs" in body and body.get("strict_fields"):
            return self._send(400, {"error": {"message": "unknown field"}})
        limit = getattr(st, "ctx_limit", 0)
        if limit:
            # llama-server's own refusal of a text call longer than the context (real_cpt: characters per token)
            said, images = _text_of(body["messages"])
            asked = int(len(said) / getattr(st, "real_cpt", 4.0))
            if not images and asked > limit:
                st.refused = getattr(st, "refused", 0) + 1
                return self._send(400, {"error": {"code": 400, "type": "exceed_context_size_error", "message":
                                  f"request ({asked} tokens) exceeds the available context size ({limit} tokens), try increasing it"}})
        text = answer(body, st)
        if st.runaway_first and "Transcribe this page" in _text_of(body["messages"])[0] and not body.get("dry_multiplier"):
            text = '{"lines":[{"top":1,"bottom":2,"role":"text","text":"' + "la la " * 400
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.end_headers()
        if st.delay:
            time.sleep(st.delay)
        try:
            for i in range(0, len(text), 6):
                chunk = {"choices": [{"delta": {"content": text[i:i + 6]}}]}
                self.wfile.write(b"data: " + json.dumps(chunk).encode() + b"\n\n")
                self.wfile.flush()
                if st.pace:
                    time.sleep(st.pace)
            n_out = max(1, len(text) // 4)
            cut, st.cut = getattr(st, "cut", False), False
            last = {"choices": [{"delta": {}, "finish_reason": "length" if cut else "stop"}],
                    "usage": {"completion_tokens": n_out, "prompt_tokens": 900},
                    "timings": {"prompt_ms": 400.0, "predicted_ms": n_out * 12.0, "predicted_n": n_out, "prompt_n": 900}}
            self.wfile.write(b"data: " + json.dumps(last).encode() + b"\n\ndata: [DONE]\n\n")
        except (BrokenPipeError, ConnectionResetError):
            pass


def start(port=0, **kw):
    """-> (server, state, base url). Runs in a daemon thread."""
    st = State(**kw)
    handler = type("H", (Handler,), {"st": st})
    srv = ThreadingHTTPServer(("127.0.0.1", port), handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, st, f"http://127.0.0.1:{srv.server_port}"


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8099)
    ap.add_argument("--plain", action="store_true")
    ap.add_argument("--delay", type=float, default=0.0)
    a = ap.parse_args()
    srv, _st, url = start(a.port, plain=a.plain, delay=a.delay)
    print("mock model server at", url, flush=True)
    try:
        while True:
            time.sleep(3600)
    except KeyboardInterrupt:
        pass
