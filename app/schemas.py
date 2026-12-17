"""The two structured answers the app asks for, and the prompts that go with them.

Pass 1 (read): every line of text on a page (handwritten or printed), in order, with where it sits and what kind of line it is.
Pass 2 (check): the model sees the image and its own draft together and returns only the lines it would change.

The schemas are kept small on purpose: every key is written once per line of text, so a long key name or
an extra field costs tokens on every line. Limits (maxLength, maxItems) bound the worst-case answer; within the
Squeezer's bounds they become hard limits in the grammar.
"""
import json
import re


ROLES = ["text", "para", "heading", "item", "margin"]

READ_SCHEMA = {
    "type": "object",
    "properties": {
        "lines": {
            "type": "array",
            "maxItems": 120,
            "items": {
                "type": "object",
                "properties": {
                    "top": {"type": "integer"},
                    "bottom": {"type": "integer"},
                    "role": {"type": "string", "enum": ROLES},
                    "text": {"type": "string", "maxLength": 300},
                },
                "required": ["top", "bottom", "role", "text"],
            },
        },
        # is this a photograph or scan of an open book or bound volume, with the fold or part of the facing
        # page in the picture? (the app then looks for the fold and masks what is beyond it)
        "book": {"type": "boolean"},
    },
    "required": ["lines"],
}

FIX_KINDS = ["word", "name", "number", "missing", "extra", "unclear"]

CHECK_SCHEMA = {
    "type": "object",
    "properties": {
        "fixes": {
            "type": "array",
            "maxItems": 40,
            "items": {
                "type": "object",
                "properties": {
                    "line": {"type": "integer"},
                    "kind": {"type": "string", "enum": FIX_KINDS},
                    "text": {"type": "string", "maxLength": 300},
                },
                "required": ["line", "kind", "text"],
            },
        },
    },
    "required": ["fixes"],
}

# What the review card says for each kind of doubt.
FIX_REASONS = {
    "word": "The check against the scan gives a different word from the first transcription.",
    "name": "The check against the scan gives a different name. Names cannot be confirmed from context.",
    "number": "The check against the scan gives a different number from the first transcription.",
    "missing": "The check against the scan found words the first transcription left out.",
    "extra": "The check against the scan did not find some of the words in the first transcription.",
    "unclear": "A word on this line could not be read with confidence.",
}

DOC_KINDS = {
    "letters": "a letter (it may have a date, a greeting, a body and a sign-off)",
    "notebook": "a page from a notebook or journal",
    "form": "a form with entries filled in (give each entry on its own line, as 'label: entry' where a label is printed)",
    "lists": "lists or tables (give each row or entry on its own line)",
    "other": "a page of a document, handwritten or printed",
}

SYSTEM = "You transcribe documents, handwritten and printed, and answer with one JSON object that follows the schema. No commentary."

READ_INSTRUCTION = """Transcribe this page exactly as it is written.

Go from the top of the page to the bottom and give every line of text as one entry, in reading order. Transcribe ALL the text on the page, handwritten or printed: title pages, headings, printed text, indexes and tables of contents, page numbers and running heads, captions, stamps and notes. A printed page is transcribed just like a handwritten one.
- top, bottom: where the line sits on the page, on a scale from 0 (top edge) to 1000 (bottom edge)
- role: "heading" for a title or a date standing on its own, "para" for the first line of a new paragraph, "item" for an entry in a list, "margin" for a note written in the margin beside the text (give it where it stands, as its own entry, not inside the line it is next to; a note is outside the column of the text: a short line inside the column, even one word that ends a paragraph, is "text"), "text" for a line that continues the paragraph above it
- text: the words of that one line, exactly as written

In a table of contents, an index or any list with numbers at the end of its rows, give each entry and its page number together as ONE line (role "item"), the number last: the numbers are part of their entries, never lines of their own and never "margin".

Keep the writer's own spelling, punctuation, capitals and abbreviations. Do not correct, complete, translate or tidy anything, and do not join or split lines.
{guess}
Leave out ruled lines, decorations, pictures and marks that are not letters or numbers (a picture's caption is text: give it). If there is no text at all, give an empty list.

Transcribe one page only. If the picture is of an open book or bound volume and part of the facing page shows beyond the fold, leave that other page's words out, and set "book" to true. Set "book" to true as well whenever the picture is a photograph or scan of an open book with its fold or binding visible; false for a loose sheet."""

GUESS_NEVER = "If a word cannot be read, write [unclear] in its place. Never guess a word."
GUESS_BEST = "If a word is hard to read, give your best reading of it."

CHECK_INSTRUCTION = """Check a transcription of this page against the page image. The text may be handwritten, printed or both: all of it is transcribed.

The draft is at the end, one numbered line for each line of text. Compare every line with the image. Look hardest at names, numbers, dates and short words, which are the easiest to misread.

Give ONLY the lines that are wrong:
- line: the number of the draft line
- kind: "word" for a misread word, "name" for a misread name, "number" for a misread number or date, "missing" when words on the page are missing from the draft, "extra" when the draft has words that are not on the page, "unclear" when a word still cannot be read
- text: the whole line as it should read, exactly as written on the page

Leave out every line that is already right. If the whole draft is right, give an empty list. Do not fix the writer's own spelling or punctuation: the transcription must match the page, not correct it.
{guess}"""


PERIOD_RULES = """This is an early modern Spanish document, manuscript or printed (17th or 18th century). Transcribe it the way a palaeographer would:
- Keep the period spelling exactly as written: u and v, i, j and y, b and v, c, \u00e7 and z, x where modern Spanish has j, ss, ph, th, double letters, an h that is missing or added, missing or unusual accents. Words run together or split apart stay as they are. Never modernise or regularise.
- Write the long s as an ordinary s, and keep \u00e7 and \u00f1.
- The letter r is often written in a shape that looks like an x: two crossed strokes, most of all inside a word and at its end. Read that shape as r wherever r makes the Spanish word: what looks like "pox" is por, "hechax" is hechar, "mixa" is mira, "caxtas" is cartas, "histoxica" is historica. A true x is uncommon: expect it only where the period spelling has one (dixo, baxo, exemplo, execucion, Mexico).
- Keep capitals and punctuation as written, even where there are none.
{abbrev}
- Leave out words the writer struck through. Put a word added above the line where the writer marked it to go.
A period spelling or a period form of a word is never an error and must not be corrected."""

ABBREV_EXPAND = ("- Abbreviations: expand them, putting every letter you supply in square brackets and keeping the "
                 "writer's own letters: q with a mark above -> q[ue], dho -> d[ic]ho, V.m. or Vmd -> V[uestra] m[erce]d, "
                 "nro -> n[uest]ro, xpo -> [Christ]o, a superscript letter goes back on the line. If you are not sure "
                 "what an abbreviation stands for, leave it as written.")
ABBREV_KEEP = ("- Abbreviations: leave them exactly as written and do not expand them. A mark above a letter is "
               "dropped and a superscript letter is written on the line: q with a mark above -> q, dho -> dho.")


def abbr_on(options):
    """Are abbreviations expanded for this document? Its own switch ("abbr") since 0.48; a document from before has
    none, and then it is as it was: expanded when the early modern hand is on and they were not set to be kept."""
    options = options or {}
    if isinstance(options.get("abbr"), bool):
        return options["abbr"]
    return bool(options.get("period")) and options.get("abbrev") != "keep"


def period_rules(options):
    """The extra instructions for early modern Spanish hands, or '' when the document's switch is off."""
    options = options or {}
    if not options.get("period"):
        return ""
    return PERIOD_RULES.format(abbrev=ABBREV_EXPAND if abbr_on(options) else ABBREV_KEEP)


def note_text(text, limit=800):
    """A note as it is kept: its lines stay lines (a note is often a list of instructions), spaces inside a line are
    made single, more than one empty line becomes one, and the ends are trimmed."""
    rows = [" ".join(r.split()) for r in str(text or "").replace("\r\n", "\n").replace("\r", "\n").split("\n")]
    out = []
    for r in rows:
        if r or (out and out[-1]):
            out.append(r)
    return "\n".join(out).strip()[:limit].rstrip()


DOC_LEAD = "Notes from the editor about this document (follow them where they apply):"
PAGE_LEAD = "Note from the editor about this page (follow it where it applies):"


def _said(pieces, lead):
    """The notes given to the model: on the line of their lead-in when all are single lines, else under it."""
    pieces = [x for x in pieces if x]
    if not pieces:
        return ""
    return lead + ((" " + " ".join(pieces)) if not any("\n" in x for x in pieces) else ("\n" + "\n".join(pieces)))


def clean_parts(parts):
    """Prompts added to a notes box from the library -> [{name, text}], each once, at most 8."""
    out = []
    for x in parts if isinstance(parts, list) else []:
        if not isinstance(x, dict):
            continue
        name, text = " ".join(str(x.get("name") or "").split())[:24], note_text(x.get("text"), 1200)
        title = " ".join(str(x.get("title") or "").split())[:60]
        if text and not any(y["text"] == text for y in out):
            out.append(dict({"name": name, "text": text}, **({"title": title} if title else {})))
    return out[:8]


def preset_texts():
    """The two prompts Traslado comes with, as they are given to the model (shown in the notes box when switched on)."""
    return {"esp": PERIOD_RULES.format(abbrev="").replace("\n\n", "\n").strip(), "abbr": ABBREV_EXPAND.lstrip("- ")}


NOTE_NAME_SCHEMA = {"type": "object", "properties": {"abbr": {"type": "string", "minLength": 1, "maxLength": 4}, "name": {"type": "string", "minLength": 2, "maxLength": 40}},
                    "required": ["abbr", "name"]}
NOTE_NAME_INSTRUCTION = """An editor keeps a note of instructions for transcribing documents, to use again. Give it two things to find it by:
- "abbr": ONE to FOUR capital letters, an abbreviation of what the note is about (for example LS for a note about the long s, MARG for one about marginal notes). Letters only.
- "name": a short name in plain words, two to five words, saying what the note is about (for example "Long s as s", "Marginal notes by another hand"). No full stop."""

CONFIRM_SCHEMA = {
    "type": "object",
    "properties": {"boxes": {"type": "array", "maxItems": 120, "items": {"type": "integer"}}},
    "required": ["boxes"],
}

CONFIRM_INSTRUCTION = """The page image has red boxes drawn around its lines of writing. Each box has a number in a red tag at its left end.

Below the image is a transcription of the page, one numbered line per line of writing. For each transcribed line, in order, give the number of the box that is drawn around that line on the page. Give 0 for a line that has no box around it. Give exactly one number for every transcribed line, and no others. A box with no transcribed line is simply not used."""


_STRING = re.compile(r'"((?:[^"\\]|\\.)*)("?)')
_NOT_TEXT = set(ROLES) | {"lines", "top", "bottom", "role", "text", "book", "true", "false"}


def lines_so_far(partial):
    """The lines of text in an answer that is still being written (the read schema, in any of the forms the
    model may be writing it in: plain, compact, short keys). Only for showing progress: the finished answer is
    parsed properly. The last line may be cut off mid-word."""
    out = []
    for m in _STRING.finditer(partial or ""):
        body, closed = m.group(1), m.group(2)
        if closed and (partial[m.end():m.end() + 2].lstrip()[:1] == ":" or body in _NOT_TEXT or len(body) < 2):
            continue                                   # a field name, a role, a one-letter short key
        if not closed and (len(body) < 2 or any(k.startswith(body) for k in _NOT_TEXT)):
            continue
        try:
            text = json.loads('"' + (body if closed else body.rstrip("\\")) + '"')
        except ValueError:
            text = body
        text = " ".join(str(text).split())
        if text:
            out.append(text[:300])
    return out[:200]


def page_note(note, parts=None):
    """The editor's own notes for one page, as a paragraph added to the prompt ('' when there are none): what was
    typed, then the prompts added from the library."""
    said = _said([note_text(note)] + [x["text"] for x in clean_parts(parts)], PAGE_LEAD)
    return ("\n\n" + said) if said else ""


def doc_context(options):
    """The lines of the prompt that depend on the document's settings (the same for every page of a document, so
    they sit before the image and stay in the server's prompt cache): the early modern hand's rules and the rule
    for abbreviations when those two are switched on, then the editor's notes and the prompts added to them."""
    options = options or {}
    out = ["The page is " + DOC_KINDS["other"] + "."]
    period = period_rules(options)
    if period:
        out.append(period)
    elif abbr_on(options):
        out.append(ABBREV_EXPAND.lstrip("- "))
    # (documents made before 0.48 could name a language and words to expect: they are still given, until the notes are next saved)
    lang = (options.get("language") or "").strip()
    if lang and not (period and lang.lower() in ("spanish", "espa\u00f1ol", "castellano")):
        out.append(f"It is written in {lang[:60]}.")
    hints = " ".join((options.get("hints") or "").split())
    if hints:
        out.append("Names and words that may appear (use them only where the writing matches): " + hints[:600])
    said = _said([note_text(options.get("notes"), 1400)] + [x["text"] for x in clean_parts(options.get("parts"))], DOC_LEAD)
    if said:
        out.append(said)
    return "\n".join(out)


def guess_line(options):
    return GUESS_NEVER            # always: an unreadable word is marked [unclear], never guessed (the choice was taken out in 0.38)


def draft_listing(lines):
    """The draft as the check pass sees it: '1: text' per line."""
    return "\n".join(f"{i + 1}: {ln}" for i, ln in enumerate(lines))


# -- looking over a document: one small picture at a time, so it works with any context and any vision model
SURVEY_SCHEMA = {
    "type": "object",
    "properties": {
        "writing": {"type": "string", "enum": ["handwritten", "printed", "both", "none"]},
        "way": {"type": "string", "enum": ["upright", "upside_down", "turned_left", "turned_right"]},
        "pages": {"type": "integer", "minimum": 0, "maximum": 2},
        "facing_strip": {"type": "boolean"},
        "columns": {"type": "integer", "minimum": 1, "maximum": 3},
        "margin_notes": {"type": "boolean"},
        "footnotes": {"type": "boolean"},
        "picture": {"type": "boolean"},
    },
    "required": ["writing", "way", "pages", "facing_strip", "columns", "margin_notes", "footnotes", "picture"],
}
SURVEY_INSTRUCTION = """Look at this picture of a document page and describe its layout. Do not transcribe anything.

- writing: is the writing on it handwritten, printed, both, or is there none.
- way: which way the writing lies. "upright" if it reads normally; "upside_down" if it is turned round;
  "turned_left" if the tops of the letters point to the left; "turned_right" if they point to the right.
- pages: how many pages of a book, or sheets, the picture shows (2 for a book photographed open at both pages;
  0 if it is not a page at all).
- facing_strip: true if, beside the page, a narrow strip of another page shows at one edge (a book photographed open
  at one page, with a little of the facing page beyond the fold).
- columns: how many columns of text the page is set in (count one page only).
- margin_notes: true if there are notes written or printed in the margins.
- footnotes: true if there are footnotes at the foot of the page.
- picture: true if the picture is mostly an illustration, map, photograph or cover rather than a page of text."""


CAPTION_SCHEMA = {
    "type": "object",
    "properties": {"caption": {"type": "string", "maxLength": 300}},
    "required": ["caption"],
}

CAPTION_INSTRUCTION = """The image is a picture cut out of a page of a document: an engraving, a woodcut, a map, a drawing, a photograph or an ornament.
Write a caption for it, of one or two short sentences, the way an editor would under a figure in an edition of the document.
Say what it shows. Where the text of the document (given below, when there is any) names what the picture is or what it illustrates, use those names. Do not invent names, dates or places that are neither in the picture nor in the text.
Write the caption in the language of the document's text (in English if there is no text)."""
