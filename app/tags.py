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
import json
import re
import unicodedata
import uuid

from . import llm

DEFAULT_TYPES = ["person", "place", "institution", "work", "date", "keyword"]
MAX_ITEMS = 400                   # entries on a list
MAX_GROUP = 24                    # pages in one tagging call, at most

ABOUT_LEN = 160                   # characters of an entry's definition
VOCAB_SCHEMA = {
    "type": "object",
    "properties": {"items": {"type": "array", "maxItems": 40, "items": {
        "type": "object",
        "properties": {"term": {"type": "string", "maxLength": 60}, "type": {"type": "string", "maxLength": 24},
                       "about": {"type": "string", "maxLength": ABOUT_LEN}},
        "required": ["term", "type", "about"]}}},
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
WHY_LEN = 180                     # characters of the model's note on a page (doubled in 0.38: 90 cut notes short)
QUOTE = {"type": "object",
         "properties": {"start": {"type": "string", "maxLength": 60}, "end": {"type": "string", "maxLength": 60}},
         "required": ["start", "end"]}
SEARCH_SCHEMA = {
    "type": "object",
    "properties": {"hits": {"type": "array", "maxItems": 40, "items": {
        "type": "object",
        "properties": {"page": {"type": "integer"}, "why": {"type": "string", "maxLength": WHY_LEN},
                       "quotes": {"type": "array", "minItems": 1, "maxItems": 3, "items": QUOTE}},
        "required": ["page", "why", "quotes"]}}},
    "required": ["hits"],
}
SEARCH_FULL_SCHEMA = json.loads(json.dumps(SEARCH_SCHEMA))
FULL_QUOTES = 24                  # passages a page may give when everything of a kind is asked for (3 otherwise)
FULL_QUOTE_LEN = 900              # ... and how long one may be, in characters (420 otherwise): a whole entry of a list, not a few words of it
FULL_WHY_LEN = 360                # ... and the note on the page
SEARCH_FULL_SCHEMA["properties"]["hits"]["items"]["properties"]["quotes"]["maxItems"] = FULL_QUOTES
SEARCH_FULL_SCHEMA["properties"]["hits"]["items"]["properties"]["why"]["maxLength"] = FULL_WHY_LEN
REQUOTE_SCHEMA = {
    "type": "object",
    "properties": {"quotes": {"type": "array", "minItems": 1, "maxItems": 3, "items": QUOTE}},
    "required": ["quotes"],
}
SUMMARY_SCHEMA = {
    "type": "object",
    "properties": {
        "kind": {"type": "string", "enum": ["answer", "find"]},
        "answer": {"type": "string", "maxLength": 700},
        "points": {"type": "array", "maxItems": 8, "items": {
            "type": "object",
            "properties": {"text": {"type": "string", "maxLength": 260},
                           "refs": {"type": "array", "minItems": 1, "maxItems": 6, "items": {
                               "type": "object",
                               "properties": {"page": {"type": "integer"}, "quote": {"type": "integer"}},
                               "required": ["page", "quote"]}}},
            "required": ["text", "refs"]}},
    },
    "required": ["kind", "answer", "points"],
}

SYSTEM = "You index documents for an editor and answer with one JSON object that follows the schema. No commentary."

VOCAB_INSTRUCTION = """Build a list of keywords and entities for the index of a transcribed manuscript.

THE EDITOR'S NOTES. These come before everything else below: they decide what goes on the list and what stays off it. Where they name what to include, list only that; where they say what to leave out, leave it out; where they ask for a form or a language for the entries, use it.
{prompt}

TYPES OF ENTRY (give each entry exactly one of these as its type): {types}

Read the part of the transcription below and give the entries it calls for:
- term: the name or keyword in a short standard form (a person's name as the text gives it most fully; a keyword of one to three words). Keep the document's own language and spelling.
- type: one of the types above.
- about: a definition of the entry in one short sentence, as an index or glossary would give it: who or what it is in THIS document (for a person their role or relation to the writer, for a place what happens there, for a subject what the text says of it), in the editor's language. Say only what the text supports.
Give only entries the text really supports, and only what the editor asked for. Do not repeat an entry that is already on the list, also not under a slightly different spelling. An empty list is a good answer for a part that adds nothing."""

TAG_INSTRUCTION = """Tag {what} of a transcribed manuscript with entries from the editor's list.

THE LIST (number: entry (type)):
{listing}

{task} Use only numbers from the list. Give a number when the page names that entry or is clearly about it, in whatever spelling or abbreviation; do not give it for a passing resemblance. A page that matches nothing gets an empty list."""
TAG_ONE = "Read the page and give the numbers of the entries that apply to it."
TAG_MANY = "Several pages follow, each under a line '=== PAGE n ==='. For every one of them give its page number and the numbers of the entries that apply to it. Give every page exactly once."

SEARCH_INSTRUCTION = """Find the pages of a transcribed manuscript that answer the editor's search.

THE SEARCH: {query}

Several pages follow, each under a line '=== PAGE n ==='. Give the pages that match what the editor is looking for by meaning, not only by the same words: a page can match in other words, in period spelling or by clearly being about it. For each give:
- page: its page number
- why: in a sentence or two, what the page says that answers the search (in the editor's language)
- quotes: one to three sentences or phrases of the page that support it. Do not copy a quote out in full: give only its first few words as "start" and its last few words as "end", each copied EXACTLY from the page, letter for letter, in the page's own spelling. The words between are taken from the page.
Give only real matches, best first. No match is a good answer."""

REQUOTE_INSTRUCTION = """An editor searched a transcribed manuscript, and you said this page matches. The quotes you gave for it are not in the page's text, so they cannot be shown.

THE SEARCH: {query}
WHAT YOU SAID OF THE PAGE: {why}
{bad}
Give one to three quotes that really stand in the page below and support what you said. For each, "start" is its first few words and "end" its last few words, copied EXACTLY from the page, letter for letter, with the page's own spelling and line breaks ignored. Do not correct or modernise anything."""

SUMMARY_INSTRUCTION = """An editor asked something of a transcribed manuscript. The pages that match were found one by one; each has a note on what it says and numbered quotes from its text. From these alone, write what the editor is given first.

THE EDITOR'S REQUEST: {query}

First decide what kind of request it is:
- "answer": a question, or a request to explain, compare or sum something up. Then "answer" is a direct, concise reply to it (one to four sentences, in the editor's language), and "points" are the few things from the pages that the reply rests on.
- "find": a request to find or list pages or passages (for example "where she mentions her sister", "letters about money"). No summary is wanted then: "answer" is one short sentence saying what was found, or empty, and "points" lifts out only what is really important, often nothing at all. The pages themselves are listed for the editor anyway.

Each point is one short statement with "refs" to where it comes from: {{"page": n, "quote": k}} for quote k of page n, or {{"page": n, "quote": 0}} for the page's note as a whole. Use only pages and quote numbers given below. Say nothing that the notes and quotes do not support, and do not repeat a page's note as a point unless it matters to the reply."""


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
                    "about": " ".join(str(x.get("about") if x.get("about") is not None else (before or {}).get("about") or "").split())[:ABOUT_LEN],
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
def vocab_step(client, part, prompt, types, so_far, total_pages, short_keys=False, stop=None, on_part=None, image=None):
    """One part of the transcription -> (new entries [{term, type}], call info). `on_part(entries)` is given the
    entries so far while the model is still writing."""
    instruction = VOCAB_INSTRUCTION.format(prompt=(prompt or "Names of people, places and institutions, and the main subjects of the text.")[:1200],
                                           types=", ".join(types))
    tail = []
    if so_far:
        known = "; ".join(so_far)
        tail.append("ALREADY ON THE LIST (do not give these again):\n" + (known if len(known) <= 3000 else "… " + known[-3000:]))
    tail.append(f"THE TEXT (pages {part[0][0]} to {part[-1][0]} of {total_pages}):\n" + "\n".join(f"=== PAGE {n} ===\n{t}" for n, t in part))
    if (prompt or "").strip():
        # said again after the text: by the end of several pages a model has let go of what stood before them
        tail.append("BEFORE YOU ANSWER, THE EDITOR'S NOTES AGAIN. Every entry you give must be one they ask for:\n" + prompt.strip()[:1200])
    def made(data):
        have = {norm(t) for t in so_far}
        cats = {norm(t) for t in types}                    # a category's own name is never an entity ("person" under person)
        out = []
        for x in (data or {}).get("items") or []:
            if not isinstance(x, dict):
                continue
            term = " ".join(str(x.get("term") or "").split())[:60]
            typ = " ".join(str(x.get("type") or "").split()).lower()
            if term and norm(term) not in have and norm(term) not in cats:
                have.add(norm(term))
                out.append({"term": term, "type": typ if typ in types else types[-1], "about": " ".join(str(x.get("about") or "").split())[:ABOUT_LEN]})
        return out
    more = {"on_part": lambda d: on_part(made(d))} if on_part else {}
    data, info = client.structured("vocab", VOCAB_SCHEMA, instruction + (PICTURE_NOTE if image else ""), image, "\n\n".join(tail), SYSTEM, short_keys, 1500, stop, **more)
    return made(data), info


def tag_step(client, doc, group, items, short_keys=False, stop=None, picture=None):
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
        pic = picture(n) if picture else None             # (picture: page number -> its JPEG, when the pictures are looked at too)
        data, info = client.structured("tag", TAG_SCHEMA, instruction + (PICTURE_NOTE if pic else ""), pic, f"PAGE {n}:\n{page_text(by_n[n])}", SYSTEM, short_keys, 400, stop)
        add(info)
        return ids(data.get("tags"))

    group = [n for n in group if n in by_n and page_text(by_n[n])]
    if len(group) <= 1 or picture:                         # (a call takes one picture: with pictures, a page a call)
        return {n: one(n) for n in group}, info_sum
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


def _letters(text):
    """Text for finding a quote in: letters and digits only, lower case, no accents -> (that text, for each of its
    characters its place in the original)."""
    out, at = [], []
    for i, ch in enumerate(text):
        for c in unicodedata.normalize("NFD", ch.casefold()):
            if c.isalnum():
                out.append(c)
                at.append(i)
    return "".join(out), at


def find_quote(text, start, end="", most=420):
    """The passage of the page that begins with the words of start and ends with the words of end, as it stands in the
    page -> that passage, or None when it is not there. Spaces, line breaks, punctuation, capitals and accents do
    not have to agree; the letters do. A model may also give the whole quote, or "first words ... last words", as
    start alone."""
    start, end = str(start or ""), str(end or "")
    if not end.strip():
        for dots in ("...", "…", "[…]"):
            if dots in start:
                start, end = start.split(dots, 1)[0], start.rsplit(dots, 1)[1]
                break
    flat, at = _letters(text)
    a, _ = _letters(start)
    b, _ = _letters(end)
    if len(a) < 4:
        return None
    i = flat.find(a)
    if i < 0:
        return None
    j = i + len(a)
    if b and not a.endswith(b):
        k = flat.find(b, max(i, j - len(b)))
        if k < 0 or at[k + len(b) - 1] - at[i] > most:
            return None                                # its end is not there, or far off: not one passage of the page
        j = k + len(b)
    first, last = at[i], at[j - 1] + 1
    while last < len(text) and text[last] in ".,;:!?)»”’\"'":      # the closing punctuation belongs to it
        last += 1
    return " ".join(re.sub(r"(?<=\w)-[ \t]*\n[ \t]*(?=\w)", "", text[first:last]).split())     # a word split over two lines is one word


def check_quotes(text, quotes, most=3, longest=420):
    """The model's quotes for a page -> (the passages found in the page, those that are not there as "start … end")."""
    good, bad = [], []
    for q in (quotes or [])[:most]:
        if not isinstance(q, dict):
            continue
        got = find_quote(text, q.get("start"), q.get("end"), longest)
        if got and got not in good:
            good.append(got)
        elif not got:
            bad.append(f"{str(q.get('start') or '').strip()} … {str(q.get('end') or '').strip()}".strip(" …"))
    return good, bad


def too_long(e):
    """Was the call given up because the answer did not fit the tokens it was allowed?"""
    return "longer than the limit" in str(e)


def _sum_info(a, b):
    return dict(a, **{k: (a.get(k) or 0) + (b.get(k) or 0) for k in ("out_tokens", "total_s", "write_s", "read_s")})


REQUOTES = 2                      # times a page's quotes are asked for again when none of them is in the page


SEARCH_IMAGE = """

THE PICTURE of the page is attached as well as its transcription. Look at it: a page also matches by what only the picture shows (a drawing, a diagram, a stamp, the layout, a word the transcription has wrong or left out). Quotes still come from the transcription, copied exactly. When the match is in the picture alone, say in "why" what the picture shows and give as the quote the line of the transcription nearest to it."""


PICTURE_NOTE = """

THE PICTURE of the page is attached as well as its transcription. Look at it too: take into account what only the picture shows (a heading's size and place, a drawing, a stamp, the layout, a word the transcription has wrong or left out). Names, titles and words you give are still written as the transcription has them, where it has them."""


def search_step(client, part, query, short_keys=False, stop=None, full=False, image=None):
    """One part of the transcription -> ([{page, why, quotes: [passages of the page], unverified?}], call info).
    Every quote is looked up in the page. A page none of whose quotes is there is asked about again, on its own,
    until the model gives one that is (REQUOTES times at most; then the page is kept, marked as without a quote)."""
    query = " ".join(str(query or "").split())[:400]
    # (image: the JPEG of the page, when the editor asked for the pictures to be looked at too; the part is then one page)
    instruction = SEARCH_INSTRUCTION.format(query=query) + (SEARCH_FULL if full else "") + (SEARCH_IMAGE if image else "")
    tail = "\n\n".join(f"=== PAGE {n} ===\n{t}" for n, t in part)
    if full:                                               # everything asked for: more quotes a page, and room to write them
        try:
            data, info = client.structured("searchfull", SEARCH_FULL_SCHEMA, instruction, image, tail, SYSTEM, short_keys, 800 + 900 * min(len(part), 8), stop)
        except llm.LLMError as e:
            if not too_long(e):
                raise
            if len(part) > 1:                              # more was found than one answer holds: the pages are read in two halves
                half = len(part) // 2
                a, ia = search_step(client, part[:half], query, short_keys, stop, True)
                b, ib = search_step(client, part[half:], query, short_keys, stop, True)
                return a + b, _sum_info(ia, ib)
            return search_step(client, part, query, short_keys, stop, False, image)      # one page, still too much: its best passages
    else:
        data, info = client.structured("search", SEARCH_SCHEMA, instruction, image, tail, SYSTEM, short_keys, 400 + 260 * min(len(part), 8), stop)
    texts = dict(part)
    out, seen = [], set()
    for x in data.get("hits") or []:
        try:
            n = int(x.get("page"))
        except (TypeError, ValueError):
            continue
        if n not in texts or n in seen:
            continue
        seen.add(n)
        hit = {"page": n, "why": " ".join(str(x.get("why") or "").split())[:FULL_WHY_LEN if full else WHY_LEN]}
        good, bad = check_quotes(texts[n], x.get("quotes"), FULL_QUOTES if full else 3, FULL_QUOTE_LEN if full else 420)
        tries = 0
        while not good and tries < REQUOTES:
            tries += 1
            said = ("QUOTES YOU GAVE THAT ARE NOT IN THE PAGE: " + "; ".join(f"“{b}”" for b in bad[:3]) + "\n") if bad else ""
            again, more = client.structured("requote", REQUOTE_SCHEMA, REQUOTE_INSTRUCTION.format(query=query, why=hit["why"], bad=said), None,
                                            f"=== PAGE {n} ===\n{texts[n]}", SYSTEM, short_keys, 300, stop)
            for k in ("out_tokens", "total_s", "write_s", "read_s"):
                info[k] = (info.get(k) or 0) + (more.get(k) or 0)
            good, bad = check_quotes(texts[n], again.get("quotes"))
        hit["quotes"] = good
        if not good:
            hit["unverified"] = True
        if tries:
            hit["asked_again"] = tries
        out.append(hit)
    return out, info


def summary_listing(hits, room):
    """The matching pages for the closing call, as much as fits: each page's note and its numbered quotes."""
    out, used, left = [], 0, 0
    for h in hits:
        piece = f"PAGE {h['page']}: {h['why']}" + "".join(f"\n  quote {k + 1}: “{q}”" for k, q in enumerate(h.get("quotes") or []))
        if out and used + len(piece) > room:
            left += 1
            continue
        out.append(piece)
        used += len(piece) + 2
    return "\n\n".join(out) + (f"\n\n({left} more matching pages are not listed here for want of room.)" if left else "")


def check_summary(data, hits, limit=8, text_len=260):
    """The model's closing answer -> (it, cleaned: only points whose references exist; what was wrong, as text for the
    model, or "")."""
    quotes = {h["page"]: len(h.get("quotes") or []) for h in hits}
    wrong, points = [], []
    for pt in (data.get("points") or [])[:limit]:
        text = " ".join(str((pt or {}).get("text") or "").split())[:text_len]
        refs = []
        for r in (pt or {}).get("refs") or []:
            try:
                n, k = int(r.get("page")), int(r.get("quote") or 0)
            except (TypeError, ValueError, AttributeError):
                continue
            if n not in quotes:
                wrong.append(f"page {n} is not one of the pages given")
            elif not 0 <= k <= quotes[n]:
                wrong.append(f"page {n} has no quote {k} (it has {quotes[n]})")
            elif {"page": n, "quote": k} not in refs:
                refs.append({"page": n, "quote": k})
        if text and refs:
            points.append(dict({"text": text, "refs": refs}, **({"group": pt["group"]} if isinstance(pt, dict) and pt.get("group") else {})))
        elif text:
            wrong.append(f"the point “{text[:60]}” has no reference that exists")
    kind = data.get("kind") if data.get("kind") in ("answer", "find") else "answer"
    answer = " ".join(str(data.get("answer") or "").split())[:700]
    if kind == "answer" and not answer:
        wrong.append("the request is a question, but \"answer\" is empty")
    return {"kind": kind, "answer": answer, "points": points}, "; ".join(dict.fromkeys(wrong))


# ---- a short reply, or everything: decided from the request before any page is read
INTENT_SCHEMA = {"type": "object", "properties": {"full": {"type": "boolean"}}, "required": ["full"]}
INTENT_INSTRUCTION = """An editor asks something of a transcribed manuscript. Decide what kind of reply they want.

THE EDITOR'S REQUEST: {query}

"full": true when they ask for EVERYTHING of a kind: all instances, every mention, each occurrence, a complete list or catalogue, or to have what is found sorted, organised or grouped (for example "find all instances of X and organise them into groups Y", "list every letter that mentions money", "all the places named, by region", "every time she writes of her sister"). The reply must then leave nothing out and may be long.
"full": false for a question, a request to explain, compare or sum up, or to find where something is said: a short, direct reply is wanted."""
SEARCH_FULL = """

THE EDITOR WANTS EVERYTHING, NOT THE BEST EXAMPLES. Give EVERY page that matches, however slightly, and for each page EVERY passage in it that matches, each as its own quote (up to twenty-four a page). A quote may be long here: give the WHOLE of each instance (the whole entry of a list, the whole sentence or passage), its first words as "start" and its last as "end". In "why", say what the page has of it and how much. Leave nothing out because it resembles something already given."""
_REFS = SUMMARY_SCHEMA["properties"]["points"]["items"]["properties"]["refs"]
SUMMARY_FULL_SCHEMA = {
    "type": "object",
    "properties": {
        "answer": {"type": "string", "maxLength": 500},
        "groups": {"type": "array", "maxItems": 30, "items": {
            "type": "object",
            "properties": {"title": {"type": "string", "maxLength": 120},
                           "items": {"type": "array", "maxItems": 120, "items": {
                               "type": "object",
                               "properties": {"text": {"type": "string", "maxLength": 320}, "refs": _REFS},
                               "required": ["text", "refs"]}}},
            "required": ["title", "items"]}},
    },
    "required": ["answer", "groups"],
}
SUMMARY_FULL_INSTRUCTION = """An editor asked for everything of a kind in a transcribed manuscript. The pages that match were found one by one; each has a note on what it says and numbered quotes from its text. From these alone, write the complete reply.

THE EDITOR'S REQUEST: {query}

The reply is a full list, organised:
- "groups": the groups the editor asked for, each with a short "title". If they named how to group (by person, by kind, by place, by date ...), group that way. If they named none, make the groups that best order what was found. If no grouping makes sense, give one group with an empty title.
- each group's "items": ONE item for EACH instance found: a short statement of that instance (who, what, where: enough to tell it from the others), with "refs" to where it stands: {{"page": n, "quote": k}} for quote k of page n, or {{"page": n, "quote": 0}} for the page's note as a whole.
- "answer": one or two sentences in the editor's language saying what was found and how much of it, before the list.

Be exhaustive. Go through EVERY page below and EVERY quote: each instance in them belongs in the list, once, in the group it fits. Do not stop at the most important ones, do not merge different instances into one item, and do not sum several up as "and others". The reply may be long. Use only pages and quote numbers given below, and say nothing the notes and quotes do not support."""


def intent_step(client, query, short_keys=False, stop=None):
    """Does the request ask for everything (a full, grouped list) or for a short reply? -> (full: bool, call info).
    One small call with the request alone; when it cannot be had, the short reply is assumed."""
    query = " ".join(str(query or "").split())[:400]
    data, info = client.structured("intent", INTENT_SCHEMA, INTENT_INSTRUCTION.format(query=query), None, None, SYSTEM, short_keys, 24, stop)
    return bool(data.get("full")), info


SUMMARY_PART = """

THIS IS ONE PART OF THE REPLY: the pages below are some of those that match, and the others are written up in other parts. Give every instance in THESE pages.
{groups}Leave "answer" empty."""
SUMMARY_LEAD_SCHEMA = {"type": "object", "properties": {"answer": {"type": "string", "maxLength": 500}}, "required": ["answer"]}
SUMMARY_LEAD_INSTRUCTION = """An editor asked for everything of a kind in a transcribed manuscript, and the full list has been made. Write the one or two sentences that open the reply, in the editor's language: what was found and how much of it. Say nothing the list does not support.

THE EDITOR'S REQUEST: {query}

THE LIST, BY GROUP (the number of entries, and the first few):
{groups}"""
PER_INSTANCE = 95                 # tokens one entry of the full reply takes, roughly: its statement, its reference, the keys round them


def full_plan(hits, n_ctx):
    """The matching pages -> (the parts the full reply is written in, the tokens each answer may take). A part holds as
    many pages as one answer has room to list every instance of (a page counts for as many as it has quotes), and no
    more than its listing fits the context beside that answer."""
    room_out = int(min(6000, max(1200, (n_ctx or 8192) * 0.35)))
    most = max(6, int(room_out * 0.75 / PER_INSTANCE))
    chars = max(1500, _room(n_ctx, len(SUMMARY_FULL_INSTRUCTION) + 1400, room_out))
    parts, cur, n, used = [], [], 0, 0
    for h in hits:
        k = max(1, len(h.get("quotes") or []))
        size = len(h.get("why") or "") + sum(len(q) + 14 for q in h.get("quotes") or []) + 14
        if cur and (n + k > most or used + size > chars):
            parts.append(cur)
            cur, n, used = [], 0, 0
        cur.append(h)
        n, used = n + k, used + size
    if cur:
        parts.append(cur)
    return parts, room_out


def summary_full(client, query, hits, n_ctx, short_keys=False, stop=None, turns=None, progress=None):
    """Everything of a kind, in groups -> ({kind, answer, points (each with its group), full}, call info).
    However many pages match, the reply is complete: it is written a part of the pages at a time, each part told the
    groups made so far so that it files its instances under the same titles, and a last small call writes the
    sentences that open it. A part whose answer still does not fit is written in two halves."""
    queue, room_out = full_plan(hits, n_ctx)
    before = ("THE CONVERSATION SO FAR:\n" + history_text(turns)[:1500] + "\n\n") if turns else ""
    groups, order, info, lead, done, wrote, corrected = {}, [], {}, "", 0, 0, False
    while queue:
        part = queue.pop(0)
        if progress:
            progress(done + 1, done + 1 + len(queue))
        alone = not groups and not queue
        said = ("THE GROUPS MADE SO FAR: " + "; ".join(f"“{t}”" for t in order if t)[:900] + ". Put an instance under one of these, with EXACTLY that title, wherever it fits; make a new group only for what fits none.\n") if any(order) else ""
        instruction = SUMMARY_FULL_INSTRUCTION.format(query=query) + ("" if alone else SUMMARY_PART.format(groups=said))
        tail = before + "THE MATCHING PAGES:\n\n" + summary_listing(part, 10 ** 9)

        def flat(d):
            pts = [dict(it, group=" ".join(str(g.get("title") or "").split())[:120]) for g in (d.get("groups") or []) if isinstance(g, dict)
                   for it in (g.get("items") or []) if isinstance(it, dict)]
            return check_summary({"kind": "answer", "answer": d.get("answer") or "", "points": pts}, part, limit=None, text_len=320)
        try:
            data, more = client.structured("summaryfull", SUMMARY_FULL_SCHEMA, instruction, None, tail, SYSTEM, short_keys, room_out, stop)
        except llm.LLMError as e:
            if not too_long(e) or len(part) < 2:
                raise
            half = len(part) // 2                          # more instances than one answer holds: this part, in two
            queue[:0] = [part[:half], part[half:]]
            continue
        info = _sum_info(info, more) if info else dict(more)
        got, wrong = flat(data)
        if wrong and not got["points"]:
            again, more = client.structured("summaryfull", SUMMARY_FULL_SCHEMA, instruction, None,
                                            tail + "\n\nYOUR FIRST ANSWER HAD THESE FAULTS, WHICH MUST BE PUT RIGHT: " + wrong[:600], SYSTEM, short_keys, room_out, stop)
            info = _sum_info(info, more)
            better, _still = flat(again)
            if len(better["points"]) >= len(got["points"]):
                got = better
            corrected = True
        for pt in got["points"]:
            t = pt.get("group") or ""
            if t not in groups:
                groups[t] = []
                order.append(t)
            groups[t].append(pt)
        lead = lead or (got.get("answer") or "")
        done, wrote = done + 1, wrote + 1
    points = [pt for t in order for pt in groups[t]]
    if wrote > 1 and points:
        # written in parts: the opening sentences come last, from the whole list
        listing = "\n".join(f"- {t or '(no title)'}: {len(groups[t])} — " + "; ".join(p["text"][:90] for p in groups[t][:3]) for t in order)[:6000]
        try:
            d, more = client.structured("summarylead", SUMMARY_LEAD_SCHEMA, SUMMARY_LEAD_INSTRUCTION.format(query=query, groups=listing), None, None, SYSTEM, short_keys, 220, stop)
            info = _sum_info(info, more)
            lead = " ".join(str(d.get("answer") or "").split())[:500] or lead
        except llm.LLMError as e:
            if str(e) == "stopped" or getattr(e, "retryable", False):
                raise
    out = {"kind": "answer", "answer": lead, "points": points, "full": True, "parts": wrote}
    if corrected:
        out["corrected"] = True
    return out, info


def summary_step(client, query, hits, n_ctx, short_keys=False, stop=None, turns=None, full=False, progress=None):
    """The closing call of a search: the request, every matching page's note and quotes -> ({kind, answer, points},
    call info). References to pages or quotes that do not exist are sent back to be corrected, once; what is still
    wrong after that is left out."""
    query = " ".join(str(query or "").split())[:400]
    if full:
        return summary_full(client, query, hits, n_ctx, short_keys, stop, turns, progress)
    instruction = SUMMARY_INSTRUCTION.format(query=query) + (SUMMARY_FOLLOW if turns else "")
    before = ("THE CONVERSATION SO FAR:\n" + history_text(turns) + "\n\n") if turns else ""
    tail = before + "THE MATCHING PAGES:\n\n" + summary_listing(hits, max(1500, _room(n_ctx, len(instruction) + len(before) + 600, 900)))
    data, info = client.structured("summary", SUMMARY_SCHEMA, instruction, None, tail, SYSTEM, short_keys, 900, stop)
    got, wrong = check_summary(data, hits)
    if wrong:
        again, more = client.structured("summary", SUMMARY_SCHEMA, instruction, None,
                                        tail + "\n\nYOUR FIRST ANSWER HAD THESE FAULTS, WHICH MUST BE PUT RIGHT: " + wrong[:600], SYSTEM, short_keys, 900, stop)
        for k in ("out_tokens", "total_s", "write_s", "read_s"):
            info[k] = (info.get(k) or 0) + (more.get(k) or 0)
        better, still = check_summary(again, hits)
        if len(still) <= len(wrong):
            got = better
        got["corrected"] = True
    return got, info


# ---- a conversation: follow-up questions use what was asked, answered and cited before
FOLLOW_SCHEMA = {
    "type": "object",
    "properties": dict({"action": {"type": "string", "enum": ["answer", "search"]}, "search": {"type": "string", "maxLength": 300}},
                       **SUMMARY_SCHEMA["properties"]),
    "required": ["action", "search", "kind", "answer", "points"],
}
FOLLOW_INSTRUCTION = """An editor is talking with you about a transcribed manuscript. Below is the conversation so far, and the pages cited in it: for each page a note on what it says and numbered quotes from its text. Now the editor asks a follow-up.

THE FOLLOW-UP: {query}

Choose one:
- "action": "answer" when the pages and quotes below are enough to answer the follow-up. Then give "answer" (a direct, concise reply, one to four sentences, in the editor's language) and "points", each one short statement with "refs" to where it comes from: {{"page": n, "quote": k}} for quote k of page n, or {{"page": n, "quote": 0}} for the page's note. Use only pages and quote numbers given below, and say nothing they do not support. Leave "search" empty.
- "action": "search" when answering needs parts of the manuscript that are not below. Then write in "search" ONE question to ask of the whole manuscript: complete in itself, with the names and subjects spelled out (whoever reads it has not seen this conversation). Leave "answer" empty and "points" an empty list.
Set "kind" to "answer". Do not answer from general knowledge: only from the manuscript."""

SUMMARY_FOLLOW = """

This is a follow-up in a conversation. The conversation so far comes first below; the pages found for the follow-up, and the pages cited earlier, come after it. Answer THE EDITOR'S REQUEST above, a direct answer ("kind": "answer"), in the light of the conversation."""


def merged_hits(turns, extra=None):
    """Every page cited or found in a conversation, each once, the latest account of it: [{page, why, quotes}]."""
    by = {}
    for t in list(turns or []) + ([{"hits": extra}] if extra else []):
        for h in t.get("hits") or []:
            by[h["page"]] = h
    return [by[k] for k in sorted(by)]


def history_text(turns):
    """The conversation so far, as the model is given it: each question and its answer with its points."""
    out = []
    for t in turns or []:
        s = (t.get("summary") or {})
        pts = "".join(f"\n  - {p['text']} [" + ", ".join(f"p. {r['page']}" + (f" quote {r['quote']}" if r.get("quote") else "") for r in p.get("refs") or []) + "]" for p in s.get("points") or [])
        found = "" if s.get("answer") or pts else f" ({len(t.get('hits') or [])} pages were found.)"
        out.append(f"EDITOR: {t.get('query') or ''}\nYOU: {s.get('answer') or ''}{found}{pts}")
    return "\n\n".join(out)


def chat_size(turns, query=""):
    """Characters a follow-up's first call needs: the conversation, its cited pages, the instruction."""
    return len(FOLLOW_INSTRUCTION) + len(query or "") + len(history_text(turns)) + len(summary_listing(merged_hits(turns), 10 ** 9)) + 900


def chat_fits(turns, n_ctx, query=""):
    return chat_size(turns, query) <= max(1500, _room(n_ctx, 0, 900))


def follow_step(client, query, turns, n_ctx, short_keys=False, stop=None):
    """The first call of a follow-up: answer from what the conversation already holds, or ask for a search.
    -> ({"action": "answer", "summary": {...}, "hits": the pages it cites} | {"action": "search", "search": question}, info)"""
    query = " ".join(str(query or "").split())[:400]
    have = merged_hits(turns)
    tail = "THE CONVERSATION SO FAR:\n" + history_text(turns) + "\n\nTHE PAGES CITED IN IT:\n\n" + summary_listing(have, 10 ** 9)
    instruction = FOLLOW_INSTRUCTION.format(query=query)
    data, info = client.structured("follow", FOLLOW_SCHEMA, instruction, None, tail, SYSTEM, short_keys, 900, stop)
    asked = " ".join(str(data.get("search") or "").split())[:300]
    if data.get("action") == "search" and asked:
        return {"action": "search", "search": asked}, info
    got, wrong = check_summary(dict(data, kind="answer"), have)
    if wrong or not got["answer"]:
        again, more = client.structured("follow", FOLLOW_SCHEMA, instruction, None,
                                        tail + "\n\nYOUR FIRST ANSWER HAD THESE FAULTS, WHICH MUST BE PUT RIGHT (or choose \"search\"): " + (wrong or "no answer was given")[:600],
                                        SYSTEM, short_keys, 900, stop)
        for k in ("out_tokens", "total_s", "write_s", "read_s"):
            info[k] = (info.get(k) or 0) + (more.get(k) or 0)
        asked = " ".join(str(again.get("search") or "").split())[:300]
        if again.get("action") == "search" and asked:
            return {"action": "search", "search": asked}, info
        better, still = check_summary(dict(again, kind="answer"), have)
        if len(still) <= len(wrong) and better["answer"]:
            got = better
        got["corrected"] = True
    if not got["answer"]:
        return {"action": "search", "search": query}, info      # it would neither answer nor ask: the follow-up itself is searched for
    cited = {r["page"] for p in got["points"] for r in p["refs"]}
    return {"action": "answer", "summary": got, "hits": [h for h in have if h["page"] in cited]}, info


# ---- the types of entry (the categories everything on the list falls under)
TYPES_SCHEMA = {
    "type": "object",
    "properties": {"types": {"type": "array", "maxItems": 10, "items": {"type": "string", "maxLength": 24}}},
    "required": ["types"],
}
TYPES_INSTRUCTION = """An editor is building an index of keywords and entities for a transcribed manuscript. Before any entry is listed, decide the TYPES OF ENTRY the index will have: the few broad categories every entry falls under.

{notes}{have}Read the part of the transcription below and give the categories. Each is a single common noun or a very short phrase, in lower case, none overlapping another. They are categories, not entries: "person", never a person's name."""
# with notes from the editor: they decide, and the usual advice (how many, which kinds) is not given at all
TYPES_NOTES = """THE EDITOR'S NOTES. These come before everything else below. They say what the categories are to be:
{prompt}

Follow them to the letter. If they name the categories, give exactly those: the same ones, in the editor's words and order, no more and no fewer, also when the text below seems to call for others. If they say how many, give that many. If they describe what the index is for, give only categories that serve that purpose. Do not add the usual ones (person, place, date...) unless the notes ask for them.

"""
TYPES_FREE = """The editor gave no notes, so this is a general index: four to eight categories as a rule, in the language of the document (for example: person, place, institution, work, date, subject).

"""


def types_step(client, part, prompt, so_far, keep, short_keys=False, stop=None, on_part=None, image=None):
    """One part of the text -> (types to add to so_far, call info)."""
    prompt = " ".join(str(prompt or "").split())[:1200]
    have = ""
    if so_far:
        have = ("CATEGORIES ALREADY CHOSEN (keep them; give only ones that are missing, or none):\n" if keep else
                "CATEGORIES FOUND SO FAR IN EARLIER PARTS (give only what is still missing" + (" and the editor's notes ask for" if prompt else "") + ", or none):\n") + ", ".join(so_far) + "\n\n"
    instruction = TYPES_INSTRUCTION.format(notes=TYPES_NOTES.format(prompt=prompt) if prompt else TYPES_FREE, have=have)
    tail = "THE TEXT:\n" + "\n".join(f"=== PAGE {n} ===\n{t}" for n, t in part)
    if prompt:                                             # said again after the text, where a model weighs it most
        tail += "\n\nBEFORE YOU ANSWER, THE EDITOR'S NOTES AGAIN. The categories you give must be the ones they ask for:\n" + prompt
    more = {"on_part": lambda d: on_part([t for t in clean_types(d.get("types")) if t not in so_far] if d.get("types") else [])} if on_part else {}
    data, info = client.structured("types", TYPES_SCHEMA, instruction + (PICTURE_NOTE if image else ""), image, tail, SYSTEM, short_keys, 200, stop, **more)
    got = [t for t in clean_types(data.get("types")) if t not in so_far] if data.get("types") else []
    return got, info
