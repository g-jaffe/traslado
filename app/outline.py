"""The structure pass: once a document is read (or when the user asks), the model reads the transcription and
proposes how it divides into sections, with titles and levels, like a table of contents.

A long document does not fit in the model's context, so it is sent in parts of whole pages. Each part is given
the sections found so far, for continuity.

The user can edit the structure and lock sections. A locked section is never changed by a rewrite: every call
is told which sections are locked, so the model fits its proposal around them, and the answer is then checked in
code, so a locked section keeps its place, level and title whatever the model returns.
"""
import uuid

import re

from . import llm

SCHEMA = {
    "type": "object",
    "properties": {
        "sections": {
            "type": "array",
            "maxItems": 40,
            "items": {
                "type": "object",
                "properties": {
                    "page": {"type": "integer"},
                    "line": {"type": "integer"},
                    "level": {"type": "integer"},
                    "title": {"type": "string", "maxLength": 120},
                },
                "required": ["page", "line", "level", "title"],
            },
        },
    },
    "required": ["sections"],
}

SYSTEM = "You work out the structure of documents and answer with one JSON object that follows the schema. No commentary."

INSTRUCTION = """Work out the structure of a document (handwritten, printed or both) from its transcription.

The text is given page by page. Each line starts with its place, written page.line (3.12 is line 12 of page 3).

Divide the document into sections the way an editor would for a table of contents: the parts, chapters, letters, poems, entries or other units it is really made of. For each section give:
- page, line: the place of its first line. A heading line is the first line of its own section.
- level: 1 for a main division, 2 for a division inside a main one, 3 for a division inside that
- title: the document's own heading where it has one, in its own spelling; otherwise a short descriptive title in the language of the document

Sections directly under the same section (and the main sections among themselves) must have different titles: when several would get the same one ("Carta", "Capítulo"), add what tells them apart (to whom, the date, a number, the first words).

Mark a section only where the text really begins something new. A short text may be a single section. Give the sections in order, and only those that start in the part of the text you are given.

Give the units as they stand, one after the other: do not try to gather them into larger parts (front matter, the main text, appendices) that have no heading of their own in the text; that is done afterwards, from the whole list. Use level 2 or 3 only for a division the text itself marks inside a unit.

Lines that are set as headings on the page end with "[heading]"; a line "[a picture or ornament stands here]" marks one. Use them as a reader uses the layout. A section's title is its heading: the heading line, or the heading lines joined when it is broken over several ("CHAPTER" and "TWO" make "Chapter Two"), in ordinary capitalisation.

An epigraph, motto or quotation that stands just before a heading (often with the name of its source under it, and an ornament between it and the heading) belongs to that heading's section: the section begins at the epigraph's first line and is titled by the heading, "Chapter Two". The words of the epigraph are never a title, and neither is the name of its source. Never give an epigraph a section of its own.

Most lines begin nothing. A page of running text has no section at all, and a line of the story is never a title.

AN EXAMPLE. This text
  7.1: No road is long with good company.
  7.2: —OLD PROVERB
  [a picture or ornament stands here]
  7.3: CHAPTER   [heading]
  7.4: NINE   [heading]
  7.5: The rain had not stopped for three days when the letter came, and
  7.6: nobody in the house wanted to be the one to open it.
  8.1: She turned it over twice before she broke the seal.
has ONE section, {"page": 7, "line": 1, "level": 1, "title": "Chapter Nine"}: it begins at the epigraph (7.1), its title is the heading joined (7.3 and 7.4), and the lines of running text (7.5, 7.6, 8.1) begin nothing. The marks in square brackets are notes to you about the layout: never copy them into a title.

A section runs on until the next one begins, over as many pages as it takes: pages that carry on a chapter belong to that chapter and get no section of their own. Never give a section for a continuation, and never write "(continued)", "cont." or the like in a title, unless those words stand in the document's own heading."""
# said only with the part that holds the document's first page
FIRST_PART = """THE DOCUMENT'S FIRST LINE always starts a section: if the text opens with something that has no heading of its own (a cover, a licence, a dedication, the end of an earlier text, loose notes), give that opening its own section at the first line, with a title that says what it is."""
# said with every later part: where it begins is not a beginning, and an empty answer is a right one
LATER_PART = """THIS IS A LATER PART of the document, cut at a page break only because the whole does not fit at once. Where it begins is NOT the beginning of anything: its first lines carry on the section "{open}" (begun at {at}), which is already listed. Do not give that section again, under its title, a variant of it or any other, and give no section for the place this part starts.
If nothing new begins in this part, the right answer is an empty list: {{"sections": []}}. That is common and correct; do not invent a section to have something to give."""
LATER_PART_BARE = """THIS IS A LATER PART of the document, cut at a page break only because the whole does not fit at once. Where it begins is NOT the beginning of anything, and gets no section for that reason alone.
If nothing new begins in this part, the right answer is an empty list: {{"sections": []}}. That is common and correct; do not invent a section to have something to give."""

OPENING_SCHEMA = {"type": "object", "properties": {"title": {"type": "string", "maxLength": 120}}, "required": ["title"]}
OPENING_INSTRUCTION = """The opening pages of a transcribed manuscript come before its first marked section. Read them and give them a title for the table of contents: the document's own heading if they have one, in its own spelling; otherwise a short title that says what these pages are (title page, licence, dedication, preliminary notes, end of an earlier text...), in the language of the document. No quotation marks, no full stop."""

LOCKED_HEAD = ("LOCKED SECTIONS. The editor fixed these. They must stay exactly as they are: same place, same level, "
               "same title. Fit your sections around them. Do not put another section at the place of a locked one, "
               "and do not repeat one under a different title.")
SO_FAR_HEAD = "SECTIONS ALREADY FOUND in earlier parts (for continuity; do not give them again):"
LINE_CHARS = 110                  # how much of each line the structure pass is shown
HEAD_MARK = "   [heading]"        # after a line that is set as a heading on the page


class Paused(Exception):
    """The work was put down between two calls because something newer is in line. `state` is all that is needed
    to take it up again where it stopped."""
    def __init__(self, state):
        super().__init__("paused")
        self.state = state


def _fmt(s):
    return f"{s['page']}.{s['line']} level {s['level']}: {s['title']}"


def document_text(doc):
    """-> [(page n, text of that page as 'page.line: words' lines)] for pages that have lines."""
    out = []
    for p in doc.get("pages") or []:
        # what a reader sees in the layout and the words alone do not say: which lines are set as headings, and
        # where a picture or ornament stands (a chapter's epigraph is above its ornament, its heading under it)
        pics = {}
        for f in p.get("figures") or []:
            if "after" in f:                               # (None: it stands above the page's first line)
                pics.setdefault(f["after"], []).append(f)
        rows = ["[a picture or ornament stands here]"] * len(pics.get(None, []))
        for ln in p.get("lines") or []:
            if (ln.get("text") or "").strip():
                rows.append(f"{p['n']}.{ln['id']}: {(ln.get('text') or '')[:LINE_CHARS]}" + (HEAD_MARK if ln.get("role") == "heading" else ""))
            rows += ["[a picture or ornament stands here]"] * len(pics.get(ln.get("id"), []))
        if any(r[0] != "[" for r in rows):
            out.append((p["n"], "\n".join(rows)))
    return out


PICTURE_NOTE = """

THE PICTURE of the page is attached as well as its transcription. Look at it too: a heading shows in the picture by its size, its place and the space round it, and a title can be read from it where the transcription has it wrong. Page and line numbers are still those of the transcription."""


def chunks(pages, budget_chars):
    """Whole pages grouped into parts of at most budget_chars (a page larger than that goes alone)."""
    out, cur, size = [], [], 0
    for n, text in pages:
        if cur and size + len(text) > budget_chars:
            out.append(cur)
            cur, size = [], 0
        cur.append((n, text))
        size += len(text) + 1
    if cur:
        out.append(cur)
    return out


def budget(n_ctx, fixed_chars, answer_tokens=1800):
    """Characters of document text per call: the context, less the answer, the instruction and a margin, at the
    characters-per-token figure measured for this server (llm.cpt)."""
    per = llm.cpt()
    tokens = max(600, int(n_ctx or 8192) - answer_tokens - 600 - int(fixed_chars / per))
    return max(1200, int(tokens * per))


def prompt_parts(locked, so_far, part, total_pages, note="", first=True):
    """-> (the fixed instruction, the text that changes per call)."""
    tail = []
    if first:
        tail.append(FIRST_PART)
    else:
        # the section this part begins in the middle of: the last one found before it
        last = so_far[-1] if so_far else None
        tail.append(LATER_PART.format(open=last["title"], at=f"{last['page']}.{last['line']}") if last else LATER_PART_BARE.format())
    if note:
        tail.append("THE EDITOR'S NOTE on how to divide this document (follow it where it applies):\n" + note)
    if locked:
        tail.append(LOCKED_HEAD + "\n" + "\n".join(_fmt(s) for s in locked))
    if so_far:
        shown = [s for s in so_far if s["level"] == 1][-40:] if len(so_far) > 40 else so_far
        tail.append(SO_FAR_HEAD + "\n" + "\n".join(_fmt(s) for s in shown))
    tail.append(f"THE TEXT (pages {part[0][0]} to {part[-1][0]} of {total_pages}):\n" + "\n".join(t for _n, t in part))
    return INSTRUCTION, "\n\n".join(tail)


def tidy(found, locked, doc, previous=None):
    """The model's sections -> the document's structure: places that exist, levels 1 to 3, no duplicates, the
    locked sections exactly as they were, in reading order. Sections that did not move keep their ids."""
    lines = {p["n"]: [ln["id"] for ln in p.get("lines") or []] for p in doc.get("pages") or []}
    fixed = {(s["page"], s["line"], s["level"]) for s in locked}
    old = {(s["page"], s["line"], s["title"]): s["id"] for s in (previous or []) if s.get("id")}
    out, seen = [dict(s, locked=True) for s in locked], set(fixed)
    for s in found or []:
        try:
            page, line, level = int(s.get("page")), int(s.get("line")), int(s.get("level"))
        except (TypeError, ValueError):
            continue
        title = " ".join(str(s.get("title") or "").split())[:160]
        ids = lines.get(page)
        if not ids or not title:
            continue
        if line not in ids:
            line = min(ids, key=lambda i: abs(i - line))
        level = max(1, min(3, level))
        # at a line where the editor fixed a section, the model may only add one that stands over it (a part
        # beginning with a locked chapter), never another at its level or under it
        # (a summary is the exception: the first one of a chapter begins where the chapter does, a level down)
        scene = s.get("kind") == "scene"
        if (page, line, level) in seen or any(fp == page and fl == line and (level >= flv if not scene else level == flv) for fp, fl, flv in fixed):
            continue
        seen.add((page, line, level))
        out.append({"id": old.get((page, line, title)), "title": title, "level": level, "page": page,
                    "line": line, "locked": False, "by": "model", **({"kind": "scene"} if s.get("kind") == "scene" else {})})
    order = {p["n"]: {i: k for k, i in enumerate(ids)} for p, ids in ((p, lines.get(p["n"]) or []) for p in doc.get("pages") or [])}
    out.sort(key=lambda s: (s["page"], order.get(s["page"], {}).get(s["line"], s["line"]), s["level"]))
    distinct_titles(out, doc)
    for s in out:
        s["id"] = s.get("id") or uuid.uuid4().hex[:10]
    return out


CONTINUED = re.compile(r"[\s,;:.\-–—]*[\(\[]?\s*\b(continued|cont(?:inued|['’]d|d)?\.?|continuaci[oó]n|contin[uú]a|sigue|prosigue|suite|fortsetzung|continua[çc][aã]o|continuazione|segue)\b\.?\s*[\)\]]?\s*$", re.I)


def continuations_dropped(got, so_far, doc, part_start=None):
    """A part's sections without the ones that only carry on a section already listed. Asked for the sections of a
    later part, a model tends to give its first page one ("Chapter One (continued)"), though nothing begins there.
    Dropped: a section titled as one already open is, with or without a "(continued)"; and, at the very place a
    later part starts, a section that only repeats the open one. A heading that really says "continued" in the
    document's own text is kept."""
    text = {(p["n"], ln["id"]): (ln.get("text") or "") for p in doc.get("pages") or [] for ln in p.get("lines") or []}
    first_line = {p["n"]: (p["lines"][0]["id"] if p.get("lines") else 1) for p in doc.get("pages") or []}
    fold = lambda t: " ".join(CONTINUED.sub("", str(t)).casefold().split()).strip(" .:;,-–—")
    out, known = [], list(so_far)
    for s in got:
        marked = bool(CONTINUED.search(s["title"]))
        own = text.get((s["page"], s["line"]), "")
        said = marked and bool(CONTINUED.search(own) or re.search(r"\b(continued|continuaci[oó]n|contin[uú]a|suite|fortsetzung)\b", own, re.I))
        # the sections open where this one stands: the last of each level above or at its own
        open_now, depth = [], 99
        for k in reversed(known):
            if k["level"] < depth:
                open_now.append(k)
                depth = k["level"]
        if known and known[-1] not in open_now:
            open_now.append(known[-1])
        same = any(fold(k["title"]) == fold(s["title"]) for k in open_now)
        at_cut = part_start is not None and s["page"] == part_start and s["line"] == first_line.get(part_start, 1)
        # (the open section's own title given again further on, where no such heading stands in the text: it is the same section still)
        again = same and _flat(fold(s["title"])) not in _flat(own + " " + text.get((s["page"], s["line"] + 1), ""))
        if not said and ((marked and same) or (at_cut and same) or again):
            continue                                        # it carries on what is already listed
        if marked and not said:
            s = dict(s, title=CONTINUED.sub("", s["title"]).strip() or s["title"])      # a new section, wrongly marked
        out.append(s)
        known.append(s)
    return out


def running_text(title, line):
    """Is this "title" only a line of the running text, copied? A line that is not set as a heading, given back
    whole (or its beginning) as a long title, begins nothing: a sentence of the story is not a section."""
    if not line or line.get("role") == "heading":
        return False
    t, own = _flat(title), _flat(line.get("text") or "")
    return len(str(title).split()) >= 9 and len(t) >= 40 and (own.startswith(t[:60]) or t.startswith(own[:60]))


def distinct_titles(sections, doc):
    """Within one branch (the sections directly under the same section, or the main sections), no two of the
    model's sections may have the same title: a table of contents with "Carta" five times says nothing. A
    repeated title is told apart by the first words of its own first line, and failing that by its page.
    Locked sections are the editor's and are left as they are."""
    text = {(p["n"], ln["id"]): (ln.get("text") or "") for p in doc.get("pages") or [] for ln in p.get("lines") or []}
    fold = lambda t: " ".join(str(t).casefold().split())
    stack, seen = [], {}
    for s in sections:
        while stack and stack[-1]["level"] >= s["level"]:
            stack.pop()
        branch = id(stack[-1]) if stack else 0
        taken = seen.setdefault(branch, set())
        if fold(s["title"]) in taken and not s.get("locked"):
            words = " ".join(text.get((s["page"], s["line"]), "").split()[:7])
            options = ([f"{s['title']}: {words}"] if words and fold(words) != fold(s["title"]) else []) + [f"{s['title']} (p. {s['page']})", f"{s['title']} (p. {s['page']}, l. {s['line']})"]
            for candidate in options:
                if fold(candidate) not in taken:
                    s["title"] = candidate[:160]
                    break
        taken.add(fold(s["title"]))
        stack.append(s)
    return sections


def clean_user_sections(raw, doc):
    """Sections sent by the editor in the interface -> a valid structure."""
    lines = {p["n"]: [ln["id"] for ln in p.get("lines") or []] for p in doc.get("pages") or []}
    out, seen = [], set()
    for s in (raw or [])[:2000]:
        if not isinstance(s, dict):
            continue
        try:
            page, line = int(s.get("page")), int(s.get("line") or 1)
            level = max(1, min(3, int(s.get("level") or 1)))
        except (TypeError, ValueError):
            continue
        if page not in lines:
            continue
        ids = lines[page]
        if ids and line not in ids:
            line = min(ids, key=lambda i: abs(i - line))
        if (page, line, level) in seen:
            continue
        seen.add((page, line, level))
        out.append({"id": str(s.get("id") or uuid.uuid4().hex[:10])[:24], "title": " ".join(str(s.get("title") or "").split())[:160] or "Untitled section",
                    "level": level, "page": page, "line": line, "locked": bool(s.get("locked")),
                    "by": "user" if s.get("by") == "user" else "model", **({"kind": "scene"} if s.get("kind") == "scene" else {})})
    order = {n: {i: k for k, i in enumerate(ids)} for n, ids in lines.items()}
    out.sort(key=lambda s: (s["page"], order.get(s["page"], {}).get(s["line"], s["line"]), s["level"]))
    return out


REVIEW_MAX = 60           # at most this many entries are looked at on their pages
REVIEW_SCHEMA = {"type": "object", "properties": {"kind": {"type": "string", "enum": ["section", "lead_in", "none"]}, "heading": {"type": "integer"},
                                                  "title": {"type": "string", "maxLength": 120}}, "required": ["kind", "heading", "title"]}
REVIEW_INSTRUCTION = """You are shown one page of a document. A table of contents is being made for the document, and one of its entries is said to begin on this page:

  "{title}", at line {line}

Below are the lines of the page from there on, each with its number. Look at the page itself and judge by its layout, as a reader does. A heading is set apart: larger or heavier letters, capitals, centred, with space or an ornament around it. A quotation with the name of its source, set small above a heading, is that chapter's epigraph, not its heading. Running text is neither.

Answer:
- "kind": "section" if a section of the document really begins at line {line}; "lead_in" if what stands at line {line} is only an epigraph, motto or quotation placed before a heading further down the page (it belongs to that heading's section); "none" if nothing begins here (running text, a page number, a running head).
- "heading": the number of the line that is the section's heading (for "lead_in", the heading further down). If the section has no heading line, {line}.
- "title": the section's title for the table of contents: the heading as it is printed, in ordinary capitalisation, a heading broken over several lines joined ("CHAPTER" and "TWO" make "Chapter Two"). Never the words of an epigraph or the name of its source. If there is no heading at all, the entry's title as it is."""


def _flat(t):
    return "".join(ch for ch in str(t).casefold() if ch.isalnum())


def doubtful(e, found, page):
    """Is this entry worth a look at its page? When its title is not what stands at its line, when a line set as a
    heading follows a start that is not one, or when another entry begins a few lines further down the same page:
    the signs of an epigraph taken for a heading, or of a title made up."""
    lines = [ln for ln in page.get("lines") or [] if (ln.get("text") or "").strip()]
    at = next((k for k, ln in enumerate(lines) if ln["id"] == e["line"]), None)
    if at is None:
        return False
    after = lines[at:at + 14]
    near = {ln["id"] for ln in after[1:]}
    if any(o is not e and o["page"] == e["page"] and o["line"] in near for o in found):
        return True
    if after[0].get("role") != "heading" and any(ln.get("role") == "heading" for ln in after[1:]):
        return True
    return _flat(e["title"]) not in _flat(" ".join(ln.get("text") or "" for ln in after[:3]))


def review_titles(client, found, doc, image, short_keys=False, stop=None, each=None, looks=None):
    """The entries whose titles are in doubt, each looked at on its page (one call with the picture): the title is
    made the heading's, an epigraph taken for a section is joined to the section it stands before, and what is no
    section goes. `each(k, total)` is called before every look and may raise Paused. -> (found, calls info)."""
    pages = {p["n"]: p for p in doc.get("pages") or []}
    info = {"calls": 0, "tokens": 0, "seconds": 0.0}
    todo = [e for e in found if not e.get("seen") and e["page"] in pages and doubtful(e, found, pages[e["page"]])][:REVIEW_MAX]
    first = min(((e["page"], e["line"]) for e in found), default=None)
    gone = []
    for k, e in enumerate(todo):
        if not any(e is x for x in found):
            continue                                        # it went with an earlier look (the heading under an epigraph)
        if looks is not None:
            looks[:] = [x["page"] for x in todo]
        if each:
            each(k, len(todo))
        picture = image(e["page"])
        if not picture:
            break
        page = pages[e["page"]]
        lines = [ln for ln in page.get("lines") or [] if (ln.get("text") or "").strip()]
        at = next(i for i, ln in enumerate(lines) if ln["id"] == e["line"])
        shown = lines[at:at + 14]
        tail = "THE LINES:\n" + "\n".join(f"{ln['id']}: {(ln.get('text') or '')[:LINE_CHARS]}" + (HEAD_MARK if ln.get("role") == "heading" else "") for ln in shown)
        try:
            data, call = client.structured("review", REVIEW_SCHEMA, REVIEW_INSTRUCTION.format(title=e["title"], line=e["line"]), picture, tail, SYSTEM, short_keys, 200, stop)
        except llm.LLMError as err:
            if str(err) == "stopped":
                raise
            break                                           # a model that cannot be shown pictures: the titles stay as they are
        info["calls"] += 1
        info["tokens"] += int(call.get("out_tokens") or 0)
        info["seconds"] += float(call.get("total_s") or 0)
        e["seen"] = True
        kind = data.get("kind")
        ids = [ln["id"] for ln in shown]
        try:
            head = int(data.get("heading"))
        except (TypeError, ValueError):
            head = e["line"]
        head = head if head in ids else e["line"]
        title = " ".join(str(data.get("title") or "").split()).strip(" .")[:120]
        if kind == "none" and (e["page"], e["line"]) != first:
            found[:] = [x for x in found if x is not e]
            gone.append(e)
            continue
        if kind in ("section", "lead_in") and title and not (kind == "lead_in" and head == e["line"]):
            e["title"] = title
        if head != e["line"]:
            # the heading stands further down: entries between here and it (the heading listed by itself) are this section
            span = set(ids[:ids.index(head) + 1]) - {e["line"]}
            lost = [x for x in found if x is not e and x["page"] == e["page"] and x["line"] in span]
            e["level"] = min([e["level"]] + [x["level"] for x in lost])
            found[:] = [x for x in found if not any(x is y for y in lost)]
    # a model that calls most of what it was shown "no section" is not reading the pictures: those entries stay
    if len(gone) > max(2, info["calls"] // 2):
        found.extend(gone)
        found.sort(key=lambda x: (x["page"], x["line"], x["level"]))
    return found, info


GROUP_MIN = 6             # fewer main sections than this are not gathered into parts
GROUP_SCHEMA = {
    "type": "object",
    "properties": {
        "parts": {"type": "array", "maxItems": 6, "items": {"type": "object", "properties": {
            "first": {"type": "integer"}, "title": {"type": "string", "maxLength": 80}}, "required": ["first", "title"]}},
        "fold": {"type": "array", "maxItems": 300, "items": {"type": "integer"}},
        "drop": {"type": "array", "maxItems": 300, "items": {"type": "integer"}},
    },
    "required": ["parts", "fold", "drop"],
}
GROUP_INSTRUCTION = """Below is the list of sections found in a document, in order, each with a number. They were found a few pages at a time, so they are all on one level. Now look at the whole list and give the document its top level, the way the first level of a table of contents would.

"parts": the document's largest divisions, usually two to five. Typically: what comes before the main text (title pages, contents, licences, dedication, maps, notes to the reader), the main text itself (all its chapters, letters, acts, entries), and what comes after it (acknowledgments, about the author, notes, indexes, previews of other books, publisher's pages). Where the document has its own Parts or Books, those are the divisions. Each part is a run of sections that follow one another: give "first", the number of its first section, and "title", a short name in the language of the document (for the main text, the work's own title if the list shows it; otherwise what it is: "Novel", "Cartas"). The first part begins at section 1; every section belongs to the part that begins at or before it. Chapters of another book printed at the end as a preview belong to what comes after, not to the main text. If the document has no larger divisions (its sections are all of one kind and nothing stands before or after them), give one part.

"fold": numbers of entries that are only the lead-in to the section right after them (an epigraph, motto or quotation before a chapter). The chapter will begin there, and the entry goes.

"drop": numbers of entries that are not sections at all: a continuation of the section before ("... (continued)"), a running head, a stray line."""


def group(client, sections, doc, n_ctx=None, short_keys=False, stop=None):
    """The second step: from the whole list of sections, the document's top level. -> (sections, call info | None).
    Parts become level-1 sections at the place of their first section, and what the model found moves one level
    down; lead-ins are folded into the section after them and entries that are no sections are dropped. Locked
    sections are the editor's: never moved, dropped or changed in level."""
    main = [x for x in sections if x["level"] == 1]
    if len(main) < GROUP_MIN:
        return sections, None
    lines = []
    for x in sections:
        if x["level"] == 1:
            lines.append(f"{main.index(x) + 1}. {x['title']} @ {x['page']}.{x['line']}" + (" [fixed by the editor]" if x.get("locked") else ""))
        else:
            lines.append(f"     {'  ' * (x['level'] - 2)}- {x['title']}")
    room = budget(n_ctx, len(GROUP_INSTRUCTION) + len(SYSTEM) + 300, 1200)
    listing = "\n".join(lines)
    if len(listing) > room:                                 # a very long list: the main sections alone, then cut short titles
        listing = "\n".join(l for l in lines if not l.startswith("     "))
    if len(listing) > room:
        listing = "\n".join(l[:60] for l in listing.split("\n"))[:room]
    data, call = client.structured("group", GROUP_SCHEMA, GROUP_INSTRUCTION, None, f"THE SECTIONS ({len(main)}):\n" + listing, SYSTEM, short_keys, 1200, stop)

    def numbers(key):
        out = set()
        for v in data.get(key) or []:
            try:
                if 1 <= int(v) <= len(main):
                    out.add(int(v))
            except (TypeError, ValueError):
                pass
        return out
    # What the model may take away is held to what can be seen to be no section. Asked to name the entries to drop,
    # a weaker model lists most of the document, and the index came back nearly empty with no top level to show
    # for it. So: an entry is dropped only if its title says it carries on ("... (continued)") or repeats the title
    # of the entry before it (a running head); and if the model wants more than a quarter of the list gone, by
    # dropping and folding together, it has misread the task and nothing is taken away (the parts are still used).
    fold_t = lambda t: " ".join(CONTINUED.sub("", str(t)).casefold().split()).strip(" .:;,-–—")
    plain = lambda k: bool(CONTINUED.search(main[k - 1]["title"])) or (k > 1 and fold_t(main[k - 1]["title"]) == fold_t(main[k - 2]["title"]))
    drop = {k for k in numbers("drop") if not main[k - 1].get("locked") and k != 1 and plain(k)}
    # a lead-in is short and is text: an entry is folded into the next only if at most a dozen written lines lie
    # between the two, and it does not stand on a page with a picture (a plate or a map is its own entry, not the
    # epigraph of the chapter after it)
    order = [(p["n"], ln["id"]) for p in doc.get("pages") or [] for ln in p.get("lines") or [] if (ln.get("text") or "").strip()]
    pos = {pl: i for i, pl in enumerate(order)}
    has_pic = {p["n"] for p in doc.get("pages") or [] if p.get("figures")}
    span = lambda k: pos.get((main[k]["page"], main[k]["line"]), 10 ** 6) - pos.get((main[k - 1]["page"], main[k - 1]["line"]), -10 ** 6)
    fold = {k for k in numbers("fold") if k not in drop and k < len(main) and not main[k - 1].get("locked") and not main[k].get("locked")
            and main[k]["page"] - main[k - 1]["page"] <= 1 and span(k) <= 12 and main[k - 1]["page"] not in has_pic}
    if len(drop | fold) > max(2, len(main) // 4):
        drop, fold = set(), set()
    for k in sorted(fold):                                  # the section after a lead-in begins at the lead-in
        main[k].update(page=main[k - 1]["page"], line=main[k - 1]["line"])
    gone = {id(main[k - 1]) for k in drop | fold}
    # what stood inside a folded or dropped entry stays, under whatever comes to stand over it
    kept = [x for x in sections if id(x) not in gone]
    left = [x for x in main if id(x) not in gone]
    starts = []
    for pt in data.get("parts") or []:
        try:
            k = int(pt.get("first"))
        except (TypeError, ValueError):
            continue
        title = " ".join(str(pt.get("title") or "").split())[:80]
        if not title or not 1 <= k <= len(main):
            continue
        at = next((x for x in main[k - 1:] if id(x) not in gone), None)      # its first section that is still there
        if at is not None and all(id(at) != id(a) for a, _t in starts):
            starts.append((at, title))
    ix = {id(x): k for k, x in enumerate(left)}
    starts.sort(key=lambda a: ix[id(a[0])])
    if len(starts) < 2:
        return kept, call                                   # one kind of section throughout: no top level to add
    if id(starts[0][0]) != id(left[0]):
        starts[0] = (left[0], starts[0][1])                 # the first part begins with the document
    starts = [(a, t) for k, (a, t) in enumerate(starts) if all(id(a) != id(b) for b, _t in starts[:k])]
    fold_title = lambda t: " ".join(str(t).casefold().split())
    out, bounds = [], [ix[id(a)] for a, _t in starts] + [len(left)]
    wrapped = set()
    for (at, title), lo, hi in zip(starts, bounds, bounds[1:]):
        if (hi - lo == 1 and fold_title(left[lo]["title"]) == fold_title(title)) or (at.get("locked") and at["level"] == 1):
            continue                                        # a part of one section with the same name: the section is the part
                                                            # (and a part cannot stand over a main section the editor locked at its start)
        out.append({"page": at["page"], "line": at["line"], "level": 1, "title": title, "locked": False, "by": "model"})
        wrapped.update(id(x) for x in left[lo:hi])
    under = None
    for x in kept:                                          # everything inside a part moves one level down (the editor's stay)
        if x["level"] == 1:
            under = id(x) in wrapped
        if under and not x.get("locked"):
            x["level"] = min(3, x["level"] + 1)
    return out + kept, call


SCENE_MIN = 1000          # a section shorter than this (characters) gets no summaries: a title page, a dedication (it was 2500 before 0.59.1, which left out short letters and chapters without a word)
SCENE_SCHEMA = {"type": "object", "properties": {"scenes": {"type": "array", "maxItems": 8, "items": {"type": "object", "properties": {
    "page": {"type": "integer"}, "line": {"type": "integer"}, "title": {"type": "string", "maxLength": 90}}, "required": ["page", "line", "title"]}}}, "required": ["scenes"]}
SCENE_INSTRUCTION = """Below is the text of one section of a document, "{title}". Each line starts with its place, written page.line.

Say what it is made of, as entries for a table of contents under this section's title. If the section is one situation or one matter from beginning to end, give a single entry. If it moves through several (the place changes, time passes, another matter or another speaker takes over), give one entry for each, in order: usually two to five, never one for every paragraph.

For each entry: "page" and "line", the place where it begins (the first entry begins at the section's first line), and "title": a short summary of what happens or is said there, a phrase of at most twelve words, in the language of the document, without the section's own title in it and without a full stop."""


def scenes(client, doc, n_ctx=None, short_keys=False, stop=None, progress=None, hooks=None):
    """The third step: inside each section that has no sections of its own and is long enough, the situations it
    is made of, each with a short summary for a title. -> (the new sections, info). Earlier summaries the model
    made are left for the caller to replace; locked ones stay."""
    # (summaries, the editor's locked ones too, are not sections of their own for this: a chapter with one is still a chapter)
    secs = sorted((x for x in (doc.get("outline") or {}).get("sections") or [] if x.get("kind") != "scene"), key=lambda x: (x["page"], x["line"], x["level"]))
    rows = [(p["n"], ln["id"], (ln.get("text") or "")) for p in doc.get("pages") or [] for ln in p.get("lines") or [] if (ln.get("text") or "").strip()]
    where = {(n, i): k for k, (n, i, _t) in enumerate(rows)}
    place = lambda x: where.get((x["page"], x["line"]), min((k for k, (n, i, _t) in enumerate(rows) if (n, i) >= (x["page"], x["line"])), default=len(rows)))
    todo, short = [], 0
    for k, x in enumerate(secs):
        nxt = secs[k + 1] if k + 1 < len(secs) else None
        if x["level"] >= 3 or (nxt is not None and nxt["level"] > x["level"]):
            continue                                        # no room under it, or it has sections of its own
        lo, hi = place(x), place(nxt) if nxt is not None else len(rows)
        if sum(len(t) for _n, _i, t in rows[lo:hi]) >= SCENE_MIN:
            todo.append((x, lo, hi))
        else:
            short += 1
    hooks = hooks or {}
    resume = hooks.get("resume") or {}
    found, info = list(resume.get("found") or []), dict(resume.get("info") or {"calls": 0, "tokens": 0, "seconds": 0.0}, parts=len(todo))
    begun = int(resume.get("done") or 0) if resume.get("stage") == "scenes" else 0
    info.update(asked=len(todo), short=short, failed=int(info.get("failed") or 0), empty=int(info.get("empty") or 0), why=info.get("why") or "")
    for k, (x, lo, hi) in enumerate(todo):
        if k < begun:
            continue
        if k > begun and hooks.get("pause") and hooks["pause"]():
            raise Paused({"stage": "scenes", "found": found, "done": k, "info": info})
        if progress:
            progress(k + 1, len(todo))
        if hooks.get("reading") and hi > lo:               # which pages this call reads, and whose summaries they are
            hooks["reading"](rows[lo][0], rows[hi - 1][0], x.get("id"))
        instruction = SCENE_INSTRUCTION.format(title=x["title"])
        room = budget(n_ctx, len(instruction) + len(SYSTEM) + 300, 700)
        text = "\n".join(f"{n}.{i}: {t[:LINE_CHARS]}" for n, i, t in rows[lo:hi])
        if len(text) > room:                                # longer than the context: every line cut shorter, then the end left out
            cut = max(30, int(LINE_CHARS * room / len(text)))
            text = "\n".join(f"{n}.{i}: {t[:cut]}" for n, i, t in rows[lo:hi])[:room]
        shown = None
        if hooks.get("live"):                              # this section's summaries as the model writes them
            def shown(d, x=x):
                part = []
                for sc in (d or {}).get("scenes") or []:
                    try:
                        at = where.get((int(sc.get("page")), int(sc.get("line"))))
                    except (TypeError, ValueError):
                        continue
                    title = " ".join(str(sc.get("title") or "").split()).rstrip(" .")[:90]
                    if at is not None and lo <= at < hi and title:
                        part.append({"page": rows[at][0], "line": rows[at][1], "level": x["level"] + 1, "title": title, "kind": "scene"})
                hooks["live"](found + part)
        try:
            data, call = client.structured("scenes", SCENE_SCHEMA, instruction, None, "THE TEXT:\n" + text, SYSTEM, short_keys, 700, stop, on_part=shown)
        except llm.LLMError as e:
            # one section the model could not answer for (an answer that cannot be read, a refusal) does not lose the
            # others their summaries: it is counted and said at the end. Being stopped, or a server that is gone, still ends it.
            if str(e) == "stopped" or getattr(e, "retryable", False) or llm.overflow(e):
                raise
            info["failed"] += 1
            info["why"] = str(e)[:200]
            continue
        info["calls"] += 1
        info["tokens"] += int(call["out_tokens"])
        info["seconds"] += call["total_s"]
        got, seen = [], set()
        for sc in data.get("scenes") or []:
            try:
                at = where.get((int(sc.get("page")), int(sc.get("line"))))
            except (TypeError, ValueError):
                continue
            title = " ".join(str(sc.get("title") or "").split()).rstrip(" .")[:90]
            if at is None or not lo <= at < hi or at in seen or not title:
                continue
            seen.add(at)
            got.append((at, title))
        got.sort()
        if not got:
            info["empty"] += 1                              # the model answered, with nothing usable (no summary, or places not in the section)
        if got:
            got[0] = (lo, got[0][1])                        # the first begins with the section
        for at, title in got:
            found.append({"page": rows[at][0], "line": rows[at][1], "level": x["level"] + 1, "title": title, "kind": "scene"})
        if hooks.get("live"):
            hooks["live"](found)
    return found, info


def build(client, doc, n_ctx=None, short_keys=False, stop=None, progress=None, grouping=True, hooks=None):
    """Run the structure pass over the whole document. -> (sections, info). Raises LLMError.
    hooks (all optional): "pause" () -> bool, asked between calls: True puts the work down (Paused is raised with
    what is needed to go on); "resume": that state, to go on from; "live" (found): what has been found so far;
    "image" (page n) -> JPEG bytes of the page, for the titles checked against the page."""
    hooks = hooks or {}
    resume = hooks.get("resume") or {}
    stage = resume.get("stage") if resume.get("stage") in ("parts", "review", "group") else None
    pages = document_text(doc)
    previous = (doc.get("outline") or {}).get("sections") or []
    locked = [dict(s) for s in previous if s.get("locked")]
    if not pages:
        return tidy([], locked, doc, previous), {"calls": 0, "tokens": 0, "seconds": 0.0}
    # The instruction, the system text, the locked sections, the editor's note and up to 40 earlier sections
    # travel with every part.
    fixed = len(INSTRUCTION) + len(LATER_PART) + 160 + len(SYSTEM) + sum(len(_fmt(s)) + 1 for s in locked) + 600 + 40 * 60 + 400
    if hasattr(client, "measure"):
        client.measure("\n".join(t for _n, t in pages[:6]))
    parts = chunks(pages, budget(n_ctx, fixed))
    found, info = [], {"calls": 0, "tokens": 0, "seconds": 0.0, "parts": len(parts)}
    total = len(doc.get("pages") or [])
    k, tries = 0, 0
    if stage:                                               # taken up again where it was put down
        found, info = list(resume.get("found") or []), dict(resume.get("info") or info)
        k = int(resume.get("k") or 0)
        parts = chunks([pg for pg in pages if pg[0] >= int(resume.get("next") or 0)], budget(n_ctx, fixed)) if stage == "parts" else []
        info["parts"] = k + len(parts)
    by_place = {(p["n"], ln["id"]): ln for p in doc.get("pages") or [] for ln in p.get("lines") or []}
    def entries(data, lo, hi):
        """One answer's sections, as entries: on the pages asked about, titled, and no line of running text."""
        got = []
        for s in (data or {}).get("sections") or []:
            try:
                # (the layout marks are notes to the model: one copied into a title is taken out, and a title that was nothing else goes)
                title = re.sub(r"\[\s*(heading|a picture or ornament stands here)\s*\]\s*:?", " ", str(s.get("title") or ""), flags=re.I)
                title = " ".join(title.split()).strip(" :")
                if lo <= int(s.get("page")) <= hi and title and not running_text(title, by_place.get((int(s["page"]), int(s.get("line") or 1)))):
                    got.append({"page": int(s["page"]), "line": int(s.get("line") or 1), "level": int(s.get("level") or 1), "title": title})
            except (TypeError, ValueError):
                continue
        return got


    if hooks.get("pictures"):                               # the pictures are looked at too: a call takes one, so a page a call
        parts = [[pg] for part in parts for pg in part]
        info["parts"] = k + len(parts)
    later = (1 if hooks.get("image") else 0) + (1 if grouping else 0)      # the titles checked on the scans (one step, however many looks); the top level
    begun = k
    while parts:
        part = parts[0]
        if k > begun and hooks.get("pause") and hooks["pause"]():
            raise Paused({"stage": "parts", "found": found, "next": part[0][0], "k": k, "info": info})
        k += 1
        if progress:
            progress(k, k + len(parts) - 1 + later)             # the steps after the reading are counted from the start, so the count does not grow
        so_far = sorted(found + locked, key=lambda s: (s["page"], s["line"]))
        so_far = [s for s in so_far if s["page"] < part[0][0]]
        instruction, tail = prompt_parts(locked, so_far, part, total, " ".join(str((doc.get("outline") or {}).get("prompt") or "").split())[:600],
                                         first=part[0][0] == pages[0][0])
        try:
            lo, hi = part[0][0], part[-1][0]
            if hooks.get("reading"):
                hooks["reading"](lo, hi, None)
            shown = None
            if hooks.get("live"):                          # the sections of this part as the model writes them
                def shown(d, lo=lo, hi=hi, so_far=so_far):
                    hooks["live"](found + entries(d, lo, hi))
            picture = None
            if hooks.get("pictures") and lo == hi:
                try:
                    picture = hooks["pictures"](lo)
                except Exception:
                    picture = None
            data, call = client.structured("outline", SCHEMA, instruction + (PICTURE_NOTE if picture else ""), picture, tail, SYSTEM, short_keys, 1800, stop, on_part=shown)
        except llm.LLMError as e:
            over = llm.overflow(e)
            if over is None:
                raise
            # Longer than the model's context after all: count fewer characters per token and divide what is left
            # again. A single page that still does not fit is shown with shorter lines, then cut.
            tries += 1
            llm.tighten(over)
            room = budget(n_ctx, fixed)
            rest = [pg for pt in parts for pg in pt]
            if len(part) == 1 and (len(part[0][1]) > room or tries > 2):
                n, text = part[0]
                short = "\n".join(row[:max(24, int(60 / tries))] for row in text.split("\n"))[:max(600, room)]
                if short == text or tries > 6:
                    raise llm.LLMError(f"Page {n} alone is longer than the model's context ({int(n_ctx or 0)} tokens). "
                                       "Raise the context size in Settings, under Advanced.")
                rest[0] = (n, short)
            elif tries > 12:
                raise llm.LLMError("The text could not be divided to fit the model's context. Raise the context size in Settings, under Advanced.")
            parts = chunks(rest, room)
            info["parts"] = k - 1 + len(parts)
            k -= 1
            continue
        parts = parts[1:]
        lo, hi = part[0][0], part[-1][0]
        got = entries(data, lo, hi)
        found += continuations_dropped(got, so_far, doc, part_start=None if lo == pages[0][0] else lo)
        if hooks.get("live"):
            hooks["live"](found)
        info["calls"] += 1
        info["tokens"] += int(call["out_tokens"])
        info["seconds"] += call["total_s"]
    # No page may be left outside the structure. If nothing starts at the document's first line, the model is
    # asked what those opening pages are; only if that fails too is a title taken from their first words.
    first_page = next(p for p in doc["pages"] if p["n"] == pages[0][0])
    start = (first_page["n"], first_page["lines"][0]["id"])
    everything = found + locked
    if stage not in ("review", "group") and not any((s["page"], s["line"]) == start for s in everything):
        nxt = min(((s["page"], s["line"]) for s in everything), default=None)
        upto = nxt[0] if nxt else pages[-1][0]
        text = "\n".join(t for n, t in pages if n <= upto)[:max(1200, budget(n_ctx, len(OPENING_INSTRUCTION) + len(SYSTEM) + 400, 200))]
        title = ""
        try:
            data, call = client.structured("opening", OPENING_SCHEMA, OPENING_INSTRUCTION, None,
                                           f"THE OPENING (pages {start[0]} to {upto}, up to the first section):\n{text}", SYSTEM, short_keys, 200, stop)
            title = " ".join(str(data.get("title") or "").split()).strip(" .\"“”«»")[:120]
            info["calls"] += 1
            info["tokens"] += int(call["out_tokens"])
            info["seconds"] += call["total_s"]
        except Exception as e:
            if str(e) == "stopped":
                raise
        found.append({"page": start[0], "line": start[1], "level": 1, "title": title or opening_title(first_page)})
    # The titles in doubt are looked at on their pages: the layout tells a heading from the epigraph above it.
    steps = info["parts"]                                   # the calls that read the text
    if hooks.get("image") and stage != "group":
        base = info["parts"]

        def each(i, n):
            if (i or stage != "review") and hooks.get("pause") and hooks["pause"]():
                raise Paused({"stage": "review", "found": found, "k": k, "info": info})
            if progress:
                progress(base + 1, base + later, i + 1, n)      # one step of the count, with the looks inside it
            if hooks.get("reading") and i < len(looks):
                hooks["reading"](looks[i], looks[i], None)
        looks = []                                          # the page of each look, in order (review_titles says where it is)
        found, more = review_titles(client, found, doc, hooks["image"], short_keys, stop, each, looks)
        for key in ("calls", "tokens", "seconds"):
            info[key] += more[key]
        info["parts"] = base + more["calls"]
        if hooks.get("live"):
            hooks["live"](found)
    flat = tidy(found, locked, doc, previous)
    if not grouping:
        return flat, info
    if stage != "group" and hooks.get("pause") and len([x for x in flat if x["level"] == 1]) >= GROUP_MIN and hooks["pause"]():
        raise Paused({"stage": "group", "found": found, "k": k, "info": info})
    # the second step: with every section found, the document's top level is worked out from the whole list
    if progress and len([x for x in flat if x["level"] == 1]) >= GROUP_MIN:
        progress(steps + later, steps + later)
    try:
        grouped, call = group(client, flat, doc, n_ctx, short_keys, stop)
    except llm.LLMError as e:
        if str(e) == "stopped":
            raise
        return flat, info                                   # the flat list stands if the grouping could not be had
    if call:
        info["calls"] += 1
        info["tokens"] += int(call["out_tokens"])
        info["seconds"] += call["total_s"]
    return tidy([x for x in grouped if not x.get("locked")], locked, doc, previous), info


def opening_title(page):
    """A title for pages with no section of their own, from their own first words (never a placeholder)."""
    words = " ".join((ln.get("text") or "") for ln in (page.get("lines") or [])[:2]).split()
    return (" ".join(words[:8]) + ("…" if len(words) > 8 else ""))[:120] or f"Page {page['n']}"
