"""Keywords and entities: a list made to order for one document, pages tagged with it, and search by meaning.

Three passes, all over the transcription (no images), all with structured answers:

  the list   The editor says what to look for ("the nuns named, the convents, devotional practices") and which
             types of entry there are. The model reads the whole transcription, in parts of whole pages when it
             does not fit in the context, and proposes entries; each part is told what is already on the list.
             The editor then edits the list freely.
  tagging    For each page the model says which entries of the list the page is about or mentions. One page per
             call, or several pages per call: how many fit is worked out from the context size, the length of
             the list, the length of the pages and the room the answer needs (plan).
  search     A question in plain words; the model reads the transcription in parts and names the pages that
             answer it, with a few words on why. There is no index: it reads the text each time.

The work is cut into steps (one part, one group of pages) so the engine can do other things between them, stop
at once, and wait for the machine to cool.
"""
import unicodedata
import uuid

from . import llm

DEFAULT_TYPES = ["person", "place", "institution", "work", "date", "keyword"]
MAX_ITEMS = 400                   # entries on a list
MAX_GROUP = 24                    # pages in one tagging call, at most

VOCAB_SCHEMA = {
    "type": "object",
    "properties": {"items": {"type": "array", "maxItems": 40, "items": {
        "type": "object",
        "properties": {"term": {"type": "string", "maxLength": 60}, "type": {"type": "string", "maxLength": 24}},
        "required": ["term", "type"]}}},
    "required": ["items"],
}
TAG_SCHEMA = {
    "type": "object",
    "properties": {"tags": {"type": "array", "maxItems": 40, "items": {"type": "integer"}}},
    "required": ["tags"],
}
TAG_BATCH_SCHEMA = {
    "type": "object",
    "properties": {"pages": {"type": "array", "maxItems": MAX_GROUP, "items": {
        "type": "object",
        "properties": {"page": {"type": "integer"}, "tags": {"type": "array", "maxItems": 40, "items": {"type": "integer"}}},
        "required": ["page", "tags"]}}},
    "required": ["pages"],
}
SEARCH_SCHEMA = {
    "type": "object",
    "properties": {"hits": {"type": "array", "maxItems": 40, "items": {
        "type": "object",
        "properties": {"page": {"type": "integer"}, "why": {"type": "string", "maxLength": 90}},
        "required": ["page", "why"]}}},
    "required": ["hits"],
}

SYSTEM = "You index documents for an editor and answer with one JSON object that follows the schema. No commentary."

VOCAB_INSTRUCTION = """Build a list of keywords and entities for the index of a transcribed manuscript.

WHAT THE EDITOR WANTS ON THE LIST:
{prompt}

TYPES OF ENTRY (give each entry exactly one of these as its type): {types}

Read the part of the transcription below and give the entries it calls for:
- term: the name or keyword in a short standard form (a person's name as the text gives it most fully; a keyword of one to three words). Keep the document's own language and spelling.
- type: one of the types above.
Give only entries the text really supports, and only what the editor asked for. Do not repeat an entry that is already on the list, also not under a slightly different spelling. An empty list is a good answer for a part that adds nothing."""

TAG_INSTRUCTION = """Tag {what} of a transcribed manuscript with entries from the editor's list.

THE LIST (number: entry (type)):
{listing}

{task} Use only numbers from the list. Give a number when the page names that entry or is clearly about it, in whatever spelling or abbreviation; do not give it for a passing resemblance. A page that matches nothing gets an empty list."""
TAG_ONE = "Read the page and give the numbers of the entries that apply to it."
TAG_MANY = "Several pages follow, each under a line '=== PAGE n ==='. For every one of them give its page number and the numbers of the entries that apply to it. Give every page exactly once."

SEARCH_INSTRUCTION = """Find the pages of a transcribed manuscript that answer the editor's search.

THE SEARCH: {query}

Several pages follow, each under a line '=== PAGE n ==='. Give the pages that match what the editor is looking for by meaning, not only by the same words: a page can match in other words, in period spelling or by clearly being about it. For each give its page number and, in a few words, why (in the editor's language). Give only real matches, best first. No match is a good answer."""


TITLE_SCHEMA = {
    "type": "object",
    "properties": {"title": {"type": "string", "maxLength": 90}, "about": {"type": "string", "maxLength": 400}},
    "required": ["title", "about"],
}
TITLE_INSTRUCTION = """Suggest a title for a transcribed manuscript, as a cataloguer would.

Read the text below. Give:
- title: a short, specific title for the whole document, in the language of the document: what it is (letter, life, account book, poems...), by or about whom, with a place or date when the text gives one. Use the document's own title if it has one. No quotation marks, no full stop.
- about: two or three sentences on what the document is and contains so far, for whoever reads the next part.
{more}"""
TITLE_MORE = """The document is long and comes in parts. This is not the first part. What is known from the earlier parts is given first; the title must fit the whole document, so keep the earlier title unless this part shows it was wrong or too narrow, and extend the summary."""


def title_step(client, part, so_far, total_pages, short_keys=False, stop=None):
    """One part of the transcription -> ({title, about}, call info). so_far: the answer for the parts before."""
    instruction = TITLE_INSTRUCTION.format(more=TITLE_MORE if so_far else "")
    tail = []
    if so_far:
        tail.append(f"FROM THE EARLIER PARTS:\ntitle so far: {so_far.get('title') or ''}\nabout: {so_far.get('about') or ''}")
    tail.append(f"THE TEXT (pages {part[0][0]} to {part[-1][0]} of {total_pages}):\n" + "\n".join(f"=== PAGE {n} ===\n{t}" for n, t in part))
    data, info = client.structured("title", TITLE_SCHEMA, instruction, None, "\n\n".join(tail), SYSTEM, short_keys, 400, stop)
    title = " ".join(str(data.get("title") or "").split()).strip(" .\"“”«»")[:120]
    return {"title": title or (so_far or {}).get("title") or "", "about": " ".join(str(data.get("about") or "").split())[:400]}, info


def norm(text):
    """For comparing words: lower case, accents and marks removed."""
    return "".join(c for c in unicodedata.normalize("NFD", str(text or "").casefold()) if not unicodedata.combining(c))


def page_text(page, limit=6000):
    return "\n".join((ln.get("text") or "")[:300] for ln in page.get("lines") or [] if (ln.get("text") or "").strip())[:limit]


def read_pages(doc, only=None):
    """-> [(n, text)] for pages that have text (only: a set of page numbers)."""
    out = []
    for p in doc.get("pages") or []:
        if only is not None and p["n"] not in only:
            continue
        t = page_text(p)
        if t:
            out.append((p["n"], t))
    return out


def clean_types(raw):
    out = []
    for t in raw or []:
        t = " ".join(str(t or "").split())[:24].lower()
        if t and t not in out:
            out.append(t)
    return out[:12] or list(DEFAULT_TYPES)


def new_vocab():
    return {"prompt": "", "types": list(DEFAULT_TYPES), "items": []}


def clean_items(raw, types, old=None):
    """Entries as sent by the interface or a file -> valid ones: no empty or repeated terms, a known type, an id."""
    known = {x["id"]: x for x in (old or [])}
    out, seen = [], set()
    for x in (raw or [])[:MAX_ITEMS * 2]:
        if not isinstance(x, dict):
            continue
        term = " ".join(str(x.get("term") or "").split())[:60]
        key = norm(term)
        if not term or key in seen:
            continue
        seen.add(key)
        typ = " ".join(str(x.get("type") or "").split()).lower()
        xid = str(x.get("id") or "")[:12]
        before = known.get(xid)
        out.append({"id": xid if (xid and xid.isalnum()) else uuid.uuid4().hex[:8], "term": term,
                    "type": typ if typ in types else types[-1],
                    "by": "model" if (x.get("by") == "model" and (before is None or (before["term"], before["type"]) == (term, typ))) else "user",
                    "count": 0})
        if len(out) >= MAX_ITEMS:
            break
    return out


def count_terms(doc, items):
    """Set each entry's count: on how many pages its term stands in the text as written (0 for an entry that is
    a subject rather than a word), plus how many pages are tagged with it."""
    texts = [norm(page_text(p)) for p in doc.get("pages") or []]
    tagged = {}
    for p in doc.get("pages") or []:
        for t in p.get("tags") or []:
            tagged[t] = tagged.get(t, 0) + 1
    for it in items:
        key = norm(it["term"])
        it["count"] = sum(1 for t in texts if key and key in t)
        it["tagged"] = tagged.get(it["id"], 0)
    return items


def order(items):
    return sorted(items, key=lambda it: (-max(it.get("count") or 0, it.get("tagged") or 0), norm(it["term"])))


# --------------------------------------------------------------------------------------------------- budgets
def _room(n_ctx, fixed_chars, answer_tokens):
    """Characters of page text that fit in one call, at the characters-per-token figure for this server."""
    per = llm.cpt()
    tokens = int(n_ctx or 8192) - answer_tokens - 600 - int(fixed_chars / per)
    return int(tokens * per)


def parts(pages, n_ctx, fixed_chars, answer_tokens=1500):
    """Whole pages grouped into parts that fit in one call -> [[(n, text), ...], ...]."""
    room = max(1200, _room(n_ctx, fixed_chars, answer_tokens))
    out, cur, size = [], [], 0
    for n, text in pages:
        if cur and size + len(text) > room:
            out.append(cur)
            cur, size = [], 0
        cur.append((n, text))
        size += len(text) + 24
    if cur:
        out.append(cur)
    return out


def listing(items):
    return "\n".join(f"{k}: {it['term']} ({it['type']})" for k, it in enumerate(items, 1))


def plan(doc, items, n_ctx, batch=True, only=None):
    """How the pages would be tagged -> {"groups": [[page numbers], ...], "per_call": the most pages in one call,
    "fits": does the list itself fit in the context}.

    A page costs its text plus its share of the answer (its page number and up to a dozen entry numbers, about
    45 tokens). The list and the instruction are paid once per call. Pages are taken in order until the next one
    would not fit."""
    pages = read_pages(doc, only)
    fixed = len(TAG_INSTRUCTION) + len(TAG_MANY) + len(listing(items)) + 200
    ctx = int(n_ctx or 8192)
    per = llm.cpt()
    fits = int(fixed / per) + 900 < ctx
    if not batch or not fits:
        groups = [[n] for n, _t in pages]
        return {"groups": groups, "per_call": 1 if groups else 0, "fits": fits}
    room_tokens = ctx - 600 - int(fixed / per)
    groups, cur, used = [], [], 0
    for n, text in pages:
        cost = int(len(text) / per) + 12 + 45
        if cur and (used + cost > room_tokens or len(cur) >= MAX_GROUP):
            groups.append(cur)
            cur, used = [], 0
        cur.append(n)
        used += cost
    if cur:
        groups.append(cur)
    return {"groups": groups, "per_call": max((len(g) for g in groups), default=0), "fits": fits}


# ----------------------------------------------------------------------------------------------------- steps
def vocab_step(client, part, prompt, types, so_far, total_pages, short_keys=False, stop=None):
    """One part of the transcription -> (new entries [{term, type}], call info)."""
    instruction = VOCAB_INSTRUCTION.format(prompt=(prompt or "Names of people, places and institutions, and the main subjects of the text.")[:1200],
                                           types=", ".join(types))
    tail = []
    if so_far:
        known = "; ".join(so_far)
        tail.append("ALREADY ON THE LIST (do not give these again):\n" + (known if len(known) <= 3000 else "… " + known[-3000:]))
    tail.append(f"THE TEXT (pages {part[0][0]} to {part[-1][0]} of {total_pages}):\n" + "\n".join(f"=== PAGE {n} ===\n{t}" for n, t in part))
    data, info = client.structured("vocab", VOCAB_SCHEMA, instruction, None, "\n\n".join(tail), SYSTEM, short_keys, 1500, stop)
    have = {norm(t) for t in so_far}
    out = []
    for x in data.get("items") or []:
        term = " ".join(str(x.get("term") or "").split())[:60]
        typ = " ".join(str(x.get("type") or "").split()).lower()
        if term and norm(term) not in have:
            have.add(norm(term))
            out.append({"term": term, "type": typ if typ in types else types[-1]})
    return out, info


def tag_step(client, doc, group, items, short_keys=False, stop=None):
    """Tag one page, or several in one call -> ({page n: [entry ids]}, call info). A page the model left out of
    a several-page answer is asked for again on its own."""
    by_n = {p["n"]: p for p in doc.get("pages") or []}
    lst = listing(items)
    info_sum = {"out_tokens": 0, "total_s": 0.0, "calls": 0}

    def ids(nums):
        out = []
        for v in nums or []:
            try:
                k = int(v)
            except (TypeError, ValueError):
                continue
            if 1 <= k <= len(items) and items[k - 1]["id"] not in out:
                out.append(items[k - 1]["id"])
        return out

    def add(info):
        info_sum["out_tokens"] += int(info.get("out_tokens") or 0)
        info_sum["total_s"] += float(info.get("total_s") or 0)
        info_sum["calls"] += 1

    def one(n):
        instruction = TAG_INSTRUCTION.format(what="a page", listing=lst, task=TAG_ONE)
        data, info = client.structured("tag", TAG_SCHEMA, instruction, None, f"PAGE {n}:\n{page_text(by_n[n])}", SYSTEM, short_keys, 400, stop)
        add(info)
        return ids(data.get("tags"))

    group = [n for n in group if n in by_n and page_text(by_n[n])]
    if len(group) <= 1:
        return ({group[0]: one(group[0])} if group else {}), info_sum
    instruction = TAG_INSTRUCTION.format(what="pages", listing=lst, task=TAG_MANY)
    tail = "\n\n".join(f"=== PAGE {n} ===\n{page_text(by_n[n])}" for n in group)
    data, info = client.structured("tagmany", TAG_BATCH_SCHEMA, instruction, None, tail, SYSTEM, short_keys, 120 + 110 * len(group), stop)
    add(info)
    out = {}
    for x in data.get("pages") or []:
        try:
            n = int(x.get("page"))
        except (TypeError, ValueError):
            continue
        if n in group and n not in out:
            out[n] = ids(x.get("tags"))
    for n in group:
        if n not in out:
            out[n] = one(n)
    return out, info_sum


def search_step(client, part, query, short_keys=False, stop=None):
    """One part of the transcription -> ([{page, why}], call info)."""
    instruction = SEARCH_INSTRUCTION.format(query=" ".join(str(query or "").split())[:400])
    tail = "\n\n".join(f"=== PAGE {n} ===\n{t}" for n, t in part)
    data, info = client.structured("search", SEARCH_SCHEMA, instruction, None, tail, SYSTEM, short_keys, 900, stop)
    inside = {n for n, _t in part}
    out, seen = [], set()
    for x in data.get("hits") or []:
        try:
            n = int(x.get("page"))
        except (TypeError, ValueError):
            continue
        if n in inside and n not in seen:
            seen.add(n)
            out.append({"page": n, "why": " ".join(str(x.get("why") or "").split())[:90]})
    return out, info
