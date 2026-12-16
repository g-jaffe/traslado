"""The structure pass: once a document is read (or when the user asks), the model reads the transcription and
proposes how it divides into sections, with titles and levels, like a table of contents.

A long document does not fit in the model's context, so it is sent in parts of whole pages. Each part is given
the sections found so far, for continuity.

The user can edit the structure and lock sections. A locked section is never changed by a rewrite: every call
is told which sections are locked, so the model fits its proposal around them, and the answer is then checked in
code, so a locked section keeps its place, level and title whatever the model returns.
"""
import uuid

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

Every page belongs to a section. The document's first line always starts one: if the text opens with something that has no heading of its own (a cover, a licence, a dedication, the end of an earlier text, loose notes), give that opening its own section at the first line, with a title that says what it is."""

OPENING_SCHEMA = {"type": "object", "properties": {"title": {"type": "string", "maxLength": 120}}, "required": ["title"]}
OPENING_INSTRUCTION = """The opening pages of a transcribed manuscript come before its first marked section. Read them and give them a title for the table of contents: the document's own heading if they have one, in its own spelling; otherwise a short title that says what these pages are (title page, licence, dedication, preliminary notes, end of an earlier text...), in the language of the document. No quotation marks, no full stop."""

LOCKED_HEAD = ("LOCKED SECTIONS. The editor fixed these. They must stay exactly as they are: same place, same level, "
               "same title. Fit your sections around them. Do not put another section at the place of a locked one, "
               "and do not repeat one under a different title.")
SO_FAR_HEAD = "SECTIONS ALREADY FOUND in earlier parts (for continuity; do not give them again):"
LINE_CHARS = 110                  # how much of each line the structure pass is shown


def _fmt(s):
    return f"{s['page']}.{s['line']} level {s['level']}: {s['title']}"


def document_text(doc):
    """-> [(page n, text of that page as 'page.line: words' lines)] for pages that have lines."""
    out = []
    for p in doc.get("pages") or []:
        rows = [f"{p['n']}.{ln['id']}: {(ln.get('text') or '')[:LINE_CHARS]}" for ln in p.get("lines") or [] if (ln.get("text") or "").strip()]
        if rows:
            out.append((p["n"], "\n".join(rows)))
    return out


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


def prompt_parts(locked, so_far, part, total_pages, note=""):
    """-> (the fixed instruction, the text that changes per call)."""
    tail = []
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
    fixed = {(s["page"], s["line"]) for s in locked}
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
        if (page, line) in seen:
            continue
        seen.add((page, line))
        out.append({"id": old.get((page, line, title)), "title": title, "level": max(1, min(3, level)), "page": page,
                    "line": line, "locked": False, "by": "model"})
    out.sort(key=lambda s: (s["page"], s["line"]))
    distinct_titles(out, doc)
    for s in out:
        s["id"] = s.get("id") or uuid.uuid4().hex[:10]
    return out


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
        if (page, line) in seen:
            continue
        seen.add((page, line))
        out.append({"id": str(s.get("id") or uuid.uuid4().hex[:10])[:24], "title": " ".join(str(s.get("title") or "").split())[:160] or "Untitled section",
                    "level": level, "page": page, "line": line, "locked": bool(s.get("locked")),
                    "by": "user" if s.get("by") == "user" else "model"})
    out.sort(key=lambda s: (s["page"], s["line"]))
    return out


def build(client, doc, n_ctx=None, short_keys=False, stop=None, progress=None):
    """Run the structure pass over the whole document. -> (sections, info). Raises LLMError."""
    pages = document_text(doc)
    previous = (doc.get("outline") or {}).get("sections") or []
    locked = [dict(s) for s in previous if s.get("locked")]
    if not pages:
        return tidy([], locked, doc, previous), {"calls": 0, "tokens": 0, "seconds": 0.0}
    # The instruction, the system text, the locked sections, the editor's note and up to 40 earlier sections
    # travel with every part.
    fixed = len(INSTRUCTION) + len(SYSTEM) + sum(len(_fmt(s)) + 1 for s in locked) + 600 + 40 * 60 + 400
    if hasattr(client, "measure"):
        client.measure("\n".join(t for _n, t in pages[:6]))
    parts = chunks(pages, budget(n_ctx, fixed))
    found, info = [], {"calls": 0, "tokens": 0, "seconds": 0.0, "parts": len(parts)}
    total = len(doc.get("pages") or [])
    k, tries = 0, 0
    while parts:
        part = parts[0]
        k += 1
        if progress:
            progress(k, k + len(parts) - 1)
        so_far = sorted(found + locked, key=lambda s: (s["page"], s["line"]))
        so_far = [s for s in so_far if s["page"] < part[0][0]]
        instruction, tail = prompt_parts(locked, so_far, part, total, " ".join(str((doc.get("outline") or {}).get("prompt") or "").split())[:600])
        try:
            data, call = client.structured("outline", SCHEMA, instruction, None, tail, SYSTEM, short_keys, 1800, stop)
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
        for s in data.get("sections") or []:
            try:
                if lo <= int(s.get("page")) <= hi:
                    found.append({"page": int(s["page"]), "line": int(s.get("line") or 1), "level": int(s.get("level") or 1),
                                  "title": str(s.get("title") or "")})
            except (TypeError, ValueError):
                continue
        info["calls"] += 1
        info["tokens"] += int(call["out_tokens"])
        info["seconds"] += call["total_s"]
    # No page may be left outside the structure. If nothing starts at the document's first line, the model is
    # asked what those opening pages are; only if that fails too is a title taken from their first words.
    first_page = next(p for p in doc["pages"] if p["n"] == pages[0][0])
    start = (first_page["n"], first_page["lines"][0]["id"])
    everything = found + locked
    if not any((s["page"], s["line"]) == start for s in everything):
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
    return tidy(found, locked, doc, previous), info


def opening_title(page):
    """A title for pages with no section of their own, from their own first words (never a placeholder)."""
    words = " ".join((ln.get("text") or "") for ln in (page.get("lines") or [])[:2]).split()
    return (" ".join(words[:8]) + ("…" if len(words) > 8 else ""))[:120] or f"Page {page['n']}"
