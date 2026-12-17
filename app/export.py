"""Exports: Markdown, plain text, Word, and a searchable PDF (the scan with the text behind it).

Two layouts. 'lines' keeps every line break as written. 'reflow' joins lines into paragraphs using the role each
line was given when it was read (heading / first line of a paragraph / list entry / continuation). Reflow changes
layout only: the words are the ones on the review screen, in the same order. A word split across two lines with
a hyphen is put back together.
"""
import io
import os
import re

MIME = {"md": "text/markdown", "txt": "text/plain", "traslado": "application/zip", "figzip": "application/zip", "figgrid": "image/jpeg",
        "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document", "pdf": "application/pdf"}
NAMES = {"md": "Markdown", "txt": "Plain text", "docx": "Word", "pdf": "Searchable PDF", "traslado": "Traslado file",
         "figzip": "Pictures, one file each", "figgrid": "Pictures on one sheet"}


_SUPPLIED = re.compile(r"\[(?!unclear\])([^\]\[\s]{1,14})\]", re.I)


def drop_brackets(text):
    """Expanded abbreviations without their brackets: q[ue] -> que, V[uestra] m[erce]d -> Vuestra merced.
    [unclear] is left alone."""
    return _SUPPLIED.sub(r"\1", text)


def _join(parts, text, unreviewed):
    """Add one line's text to a paragraph that is being built."""
    if parts:
        last = parts[-1]
        if re.search(r"[^\W\d_]-$", last["text"]) and re.match(r"[a-zß-ÿ]", text):
            last["text"] = last["text"][:-1]               # a word split across lines
            glue = ""
        else:
            glue = " "
    else:
        glue = ""
    parts.append({"text": text, "unreviewed": unreviewed, "glue": glue})


def sections_by_place(doc):
    """{page n: {line id: [the sections that begin there, the outermost first]}} from the document's structure."""
    out = {}
    for s in (doc.get("outline") or {}).get("sections") or []:
        out.setdefault(s["page"], {}).setdefault(s["line"], []).append(s)       # a part and its first chapter begin at one line
    return out


def note_anchors(lines):
    """Marginal notes -> {note line id: id of the line of the text it belongs to}: the line it is level with on
    the page, or, where positions are not known, the line of text before it (else the one after)."""
    main = [ln for ln in lines if ln.get("role") != "margin" and (ln.get("text") or "").strip()]
    ids = {m.get("id") for m in main}
    out = {}
    for k, ln in enumerate(lines):
        if ln.get("role") != "margin":
            continue
        if (ln.get("anchor") or {}).get("line") in ids:      # placed by the person
            out[ln["id"]] = ln["anchor"]["line"]
            continue
        placed = [m for m in main if m.get("top") is not None and m.get("bottom") is not None]
        if ln.get("top") is not None and ln.get("bottom") is not None and placed:
            mid = (ln["top"] + ln["bottom"]) / 2.0
            out[ln["id"]] = min(placed, key=lambda m: abs((m["top"] + m["bottom"]) / 2.0 - mid))["id"]
            continue
        before = [m for m in lines[:k] if m in main]
        after = [m for m in lines[k + 1:] if m in main]
        out[ln["id"]] = before[-1]["id"] if before else (after[0]["id"] if after else None)
    return out


def note_groups(lines):
    """Marginal notes -> [[its lines]]: lines that follow one another and belong together (made a note together,
    or transcribed from one marked area) are one note of several lines."""
    out, prev = [], None
    for ln in lines:
        if ln.get("role") == "margin" and (ln.get("text") or "").strip():
            if prev is not None and prev.get("role") == "margin" and (prev.get("grp") or "") == (ln.get("grp") or ""):
                out[-1].append(ln)
            else:
                out.append([ln])
        prev = ln
    return out


def with_marks(text, marks, note_mark="[{}]", plain=False):
    """A line's text with its notes' numbers put in: at the place given for each (a character place in the text),
    or at the end. plain: expanded abbreviations without their brackets (the numbers keep theirs)."""
    text = text or ""
    ends = [k for at, k in marks if at is None or at >= len(text.rstrip())]
    inside = sorted(((at, k) for at, k in marks if at is not None and at < len(text.rstrip())), reverse=True)
    for at, k in inside:                                  # from the end, so the earlier places stay right
        text = text[:at] + "\x00%d\x00" % k + text[at:]
    text = text.strip()
    if plain:
        text = drop_brackets(text)
    text = re.sub("\x00(\\d+)\x00", lambda m: note_mark.format(int(m.group(1))), text)
    return text + "".join(note_mark.format(k) for k in ends)


def note_count(page):
    return len(note_groups(page.get("lines") or []))


def page_blocks(page, layout="reflow", plain=False, sections=None, note_start=0, note_mark="[{}]", figs="off", fig_start=0):
    """One page -> [{type: section|heading|para|item|line, parts: [{text, unreviewed, glue}], level}].
    plain=True writes expanded abbreviations without their brackets. sections: {line id: section} for this
    page; a section's title is written above the line it starts at (or, when that line is the heading itself,
    the line becomes the section heading). figs: "inline" puts each picture ({"type": "figure"}) after the block
    of text it stands below on the page; "appendix" puts a reference to it ({"type": "figref"}) there instead;
    with either, the lines that are a picture's printed caption go with the picture, not in the text."""
    blocks = []
    sections = sections or {}
    fresh = False                      # the next line starts a new block: a section has just begun
    # Marginal notes are footnotes: numbered through the document, marked at the line they stand beside, and
    # written out after the page's text ({"type": "note", "n": number}).
    all_lines = page.get("lines") or []
    notes = note_groups(all_lines)
    number = {g[0]["id"]: note_start + k + 1 for k, g in enumerate(notes)}
    marks = {}                         # line id -> [(place in its text or None for its end, note number)]
    by_id = {ln.get("id"): ln for ln in all_lines}
    for nid, aid in note_anchors(all_lines).items():
        if nid in number and aid is not None:
            anc = by_id[nid].get("anchor") or {}
            marks.setdefault(aid, []).append((anc.get("at") if anc.get("line") == aid else None, number[nid]))
    figlist = sorted(page.get("figures") or [], key=lambda f: (f["y0"], f["x0"])) if figs in ("inline", "appendix") else []
    nums = {f["id"]: fig_start + k + 1 for k, f in enumerate(figlist)}
    ids = {ln.get("id") for ln in all_lines}
    waiting = {}                       # line id -> pictures that stand after it
    for f in figlist:
        waiting.setdefault(f.get("after") if f.get("after") in ids else ("end" if f.get("after") is not None else None), []).append(f)
    due = []

    def put(fs):
        for f in fs:
            blocks.append({"type": "figure" if figs == "inline" else "figref", "num": nums[f["id"]], "fig": f, "page": page.get("n"),
                           "caption": f.get("caption") or ""})
    put(waiting.get(None, []))
    for ln in all_lines:
        text = (ln.get("text") or "").strip()
        if not text or ln.get("role") == "margin" or (figlist and ln.get("cap") in nums):
            continue
        role0 = ln.get("role") or "text"
        if due and (layout != "reflow" or role0 in ("para", "item", "heading") or sections.get(ln.get("id"))):
            put(due)                   # the block the pictures stood after has ended
            due = []
        due += waiting.get(ln.get("id"), [])
        text = with_marks(ln.get("text") or "", marks.get(ln.get("id"), []), note_mark, plain)
        flagged = ln.get("status") == "flag"
        role = ln.get("role") or "text"
        here = sections.get(ln.get("id")) or []
        for over in here[:-1]:         # the sections this one stands in that begin here too: their titles first
            blocks.append({"type": "section", "level": over.get("level") or 1, "parts": [{"text": over.get("title") or "", "unreviewed": False, "glue": ""}]})
        sec = here[-1] if here else None
        if sec:
            same = " ".join(text.lower().split()) == " ".join((sec.get("title") or "").lower().split())
            if role == "heading" or same:
                blocks.append({"type": "section", "level": sec.get("level") or 1,
                               "parts": [{"text": text, "unreviewed": flagged, "glue": ""}]})
                fresh = True
                continue
            blocks.append({"type": "section", "level": sec.get("level") or 1,
                           "parts": [{"text": sec.get("title") or "", "unreviewed": False, "glue": ""}]})
            fresh = True
        if fresh and layout == "reflow" and role == "text":
            role = "para"
        fresh = False
        if layout != "reflow":
            blocks.append({"type": "heading" if role == "heading" else "line", "indent": int(ln.get("indent") or 0),
                           "parts": [{"text": text, "unreviewed": flagged, "glue": ""}]})
            continue
        if role == "heading":
            blocks.append({"type": "heading", "parts": [{"text": text, "unreviewed": flagged, "glue": ""}]})
        elif role in ("para", "item") or not blocks or blocks[-1]["type"] not in ("para", "item"):
            # a line that continues a paragraph joins it; after anything else (a heading, a picture, nothing) it begins one
            blocks.append({"type": "item" if role == "item" else "para", "parts": [], "indent": int(ln.get("indent") or 0)})
            _join(blocks[-1]["parts"], text, flagged)
        else:
            _join(blocks[-1]["parts"], text, flagged)
    put(due)
    put(waiting.get("end", []))
    for g in notes:
        parts = []
        for ln in g:
            text = (ln.get("text") or "").strip()
            _join(parts, drop_brackets(text) if plain else text, ln.get("status") == "flag")
        blocks.append({"type": "note", "n": number[g[0]["id"]], "mark": note_mark.format(number[g[0]["id"]]), "parts": parts})
    return blocks


def document_blocks(doc, layout="reflow", plain=False, note_mark="[{}]", figs="off"):
    secs = sections_by_place(doc)
    out, seen, figs_seen = [], 0, 0
    for p in doc.get("pages") or []:
        out.append({"n": p["n"], "blocks": page_blocks(p, layout, plain, secs.get(p["n"]), seen, note_mark, figs, figs_seen)})
        seen += note_count(p)
        figs_seen += len(p.get("figures") or [])
    return out


def page_ranges(ns):
    """[3, 5, 6, 7, 12] -> "3, 5–7, 12" """
    out, ns = [], sorted(set(ns))
    i = 0
    while i < len(ns):
        j = i
        while j + 1 < len(ns) and ns[j + 1] == ns[j] + 1:
            j += 1
        out.append(str(ns[i]) if j == i else (f"{ns[i]}–{ns[j]}" if j > i + 1 else f"{ns[i]}, {ns[j]}"))
        i = j + 1
    return ", ".join(out)


def contents(doc, levels=(1, 2, 3)):
    """The table of contents from the document's sections -> [{level, title, page}], only the levels asked for, in
    reading order. `depth` is how far an entry is set in: its level among the levels that are shown."""
    want = sorted({int(x) for x in (levels or ()) if str(x).isdigit() and 1 <= int(x) <= 3}) if not isinstance(levels, bool) else [1, 2, 3]
    out = []
    for sx in sorted((doc.get("outline") or {}).get("sections") or [], key=lambda x: (x.get("page") or 0, 0)):
        lv = int(sx.get("level") or 1)
        if lv in want and str(sx.get("title") or "").strip():
            out.append({"level": lv, "depth": want.index(lv), "title": " ".join(str(sx["title"]).split()), "page": int(sx.get("page") or 1)})
    return out


def index_entries(doc):
    """The index of a document from its list of keywords and entities -> [(type, [{term, about, pages: "3, 5–7"}])],
    the types in the list's order, the entries of each in alphabetical order. An entry's pages are the pages tagged
    with it; for an entry no page is tagged with, the pages where it stands in the text as written. Entries found on
    no page are left out; so is a type with none left."""
    from . import tags
    v = doc.get("vocab") or {}
    items = v.get("items") or []
    if not items:
        return []
    texts = {p["n"]: tags.norm(tags.page_text(p)) for p in doc.get("pages") or []}
    out = []
    for typ in list(v.get("types") or []) + sorted({x["type"] for x in items} - set(v.get("types") or [])):
        rows = []
        for x in sorted((x for x in items if x["type"] == typ), key=lambda x: tags.norm(x["term"])):
            pages = [p["n"] for p in doc.get("pages") or [] if x["id"] in (p.get("tags") or [])]
            if not pages:
                key = tags.norm(x["term"])
                pages = [n for n, t in texts.items() if key and key in t]
            if pages:
                rows.append({"term": x["term"], "about": x.get("about") or "", "pages": page_ranges(pages)})
        if rows:
            out.append((typ, rows))
    return out


def type_title(typ):
    """A type of entry as a heading of the index: "person" -> "Persons" (as given, with a capital, when already plural)."""
    t = str(typ or "").strip()
    if not t:
        return "Other"
    t = t[0].upper() + t[1:]
    return t if t.endswith("s") or " " in t or t.lower() in ("other",) else t + "s"


def fig_label(b):
    return f"Figure {b['num']}"


def appendix(doc):
    """The pictures for an appendix: [{num, page, fig}]."""
    from .figexport import doc_figures
    return doc_figures(doc)


def unreviewed_count(doc):
    return sum(1 for p in doc.get("pages") or [] for ln in p.get("lines") or [] if ln.get("status") == "flag")


def _flat(parts, mark=None):
    out = ""
    for pt in parts:
        t = pt["text"]
        if mark and pt["unreviewed"]:
            t = mark(t)
        out += pt["glue"] + t
    return out


# -- Markdown and plain text
def to_markdown(doc, layout="reflow", mark=True, plain=False, figs="off", index=False, toc=()):
    esc = lambda t: re.sub(r"^(\s*)([#>+*-]|\d+[.)])(\s)", r"\1\\\2\3", t)       # a line that would turn into a list or heading
    m = (lambda t: f"<mark>{t}</mark>") if mark else None
    structured = bool((doc.get("outline") or {}).get("sections"))
    out = [f"# {doc.get('name') or 'Untitled'}", ""]
    rows = contents(doc, toc) if toc else []
    if rows:                                               # the table of contents: the sections, set in by level, with their pages
        out += ["## Contents", ""] + [f"{'  ' * r['depth']}- {esc(r['title'])}, {r['page']}" for r in rows] + [""]
    for pg in document_blocks(doc, layout, plain, "[^{}]", figs):
        run = []
        for b in pg["blocks"]:
            if b["type"] in ("figure", "figref"):
                if run:
                    out += ["  \n".join(run), ""]
                    run = []
                cap = b["caption"]
                out += [f"*[{fig_label(b)}{': ' + cap if cap and b['type'] == 'figure' else ''}{' (see the appendix)' if b['type'] == 'figref' else ''}]*", ""]
                continue
            text = _flat(b["parts"], m)
            if b["type"] == "note":
                if run:
                    out += ["  \n".join(run), ""]
                    run = []
                out += [f"{b['mark']}: {text}", ""]
            elif b["type"] in ("heading", "section"):
                if run:
                    out += ["  \n".join(run), ""]
                    run = []
                marks = "#" * (1 + b["level"]) if b["type"] == "section" else ("#####" if structured else "##")
                out += [f"{marks} {text}", ""]
            elif b["type"] == "line":
                run.append(esc(text))
            elif b["type"] == "item":
                if out and not out[-1].startswith("- ") and out[-1] != "":
                    out.append("")
                out.append(f"- {text}")
            else:
                if out and out[-1].startswith("- "):
                    out.append("")
                out += [esc(text), ""]
        if run:
            out += ["  \n".join(run), ""]
        if out and out[-1] != "":
            out.append("")
    if figs == "appendix" and appendix(doc):
        out += ["## Figures", ""]
        for it in appendix(doc):
            out += [f"**Figure {it['num']}** (page {it['page']}). {it['fig'].get('caption') or ''}".rstrip(), ""]
    if index and index_entries(doc):
        out += ["## Index", "", "*The numbers are pages of this document.*", ""]
        for typ, rows in index_entries(doc):
            out += [f"### {type_title(typ)}", ""]
            for r in rows:
                out.append(f"- **{r['term']}**, {r['pages']}" + (f"  \n  *{r['about']}*" if r["about"] else ""))
            out.append("")
    return "\n".join(out).rstrip() + "\n"


def to_text(doc, layout="reflow", mark=True, plain=False, figs="off", index=False, toc=()):
    m = (lambda t: f"[?] {t}") if mark else None
    out = [doc.get("name") or "Untitled", ""]
    rows = contents(doc, toc) if toc else []
    if rows:
        wide = min(72, max(len("    " * r["depth"] + r["title"]) for r in rows) + 4)
        out += ["CONTENTS", ""]
        for r in rows:
            left = "    " * r["depth"] + r["title"]
            out.append(left + " " + "." * max(2, wide - len(left)) + " " + str(r["page"]))
        out += ["", ""]
    for pg in document_blocks(doc, layout, plain, "[{}]", figs):
        for b in pg["blocks"]:
            if b["type"] in ("figure", "figref"):
                if out and out[-1] != "":
                    out.append("")
                cap = b["caption"]
                out += [f"[{fig_label(b)}{': ' + cap if cap and b['type'] == 'figure' else ''}{' (see the appendix)' if b['type'] == 'figref' else ''}]", ""]
                continue
            text = _flat(b["parts"], m)
            if b["type"] in ("heading", "section"):
                if out and out[-1] != "":
                    out.append("")
                if b["type"] == "section" and b["level"] == 1:
                    out.append("")
                out += [text.upper() if b["type"] == "section" and b["level"] == 1 else text, ""]
            elif b["type"] == "note":
                if out and out[-1] != "" and not out[-1].startswith("["):
                    out.append("")
                out.append(f"{b['mark']} {text}")
            elif b["type"] == "line":
                out.append("    " * b.get("indent", 0) + text)
            elif b["type"] == "item":
                out.append(f"- {text}")
            else:
                out += ["    " * b.get("indent", 0) + text, ""]
        if out and out[-1] != "":
            out.append("")
    if figs == "appendix" and appendix(doc):
        out += ["FIGURES", ""]
        for it in appendix(doc):
            out += [f"Figure {it['num']} (page {it['page']}). {it['fig'].get('caption') or ''}".rstrip(), ""]
    if index and index_entries(doc):
        out += ["", "INDEX", "(the numbers are pages of this document)", ""]
        for typ, rows in index_entries(doc):
            out += [type_title(typ).upper(), ""]
            for r in rows:
                lead = max(2, 66 - len(r["term"]) - len(r["pages"]))
                out.append(f"{r['term']} {'.' * lead} {r['pages']}")
                if r["about"]:
                    out.append(f"    {r['about']}")
            out.append("")
    return "\n".join(out).rstrip() + "\n"


# -- Word
def to_docx(doc, store, layout="reflow", mark=True, images=False, plain=False, figs="off", index=False, toc=()):
    import docx
    from docx.enum.text import WD_BREAK, WD_COLOR_INDEX
    from docx.shared import Inches, Pt
    d = docx.Document()
    d.core_properties.title = doc.get("name") or "Untitled"
    d.add_heading(doc.get("name") or "Untitled", level=1)
    toc_rows = contents(doc, toc) if toc else []
    if toc_rows:
        # The table of contents, as in a printed book: each section set in by its level, its page at the right margin
        # after a row of dots; then the text begins on a new page.
        from docx.enum.text import WD_TAB_ALIGNMENT, WD_TAB_LEADER
        d.add_heading("Contents", level=2)
        note = d.add_paragraph()
        nr = note.add_run("The numbers are pages of the original document.")
        nr.italic = True
        nr.font.size = Pt(9)
        sec0 = d.sections[-1]
        right0 = sec0.page_width - sec0.left_margin - sec0.right_margin
        for r in toc_rows:
            par = d.add_paragraph()
            par.paragraph_format.left_indent = Inches(0.28 * r["depth"])
            par.paragraph_format.space_after = Pt(2 if r["depth"] else 4)
            par.paragraph_format.space_before = Pt(6 if r["depth"] == 0 else 0)
            par.paragraph_format.tab_stops.add_tab_stop(right0 - Inches(0.28 * r["depth"]), WD_TAB_ALIGNMENT.RIGHT, WD_TAB_LEADER.DOTS)
            run = par.add_run(r["title"])
            run.bold = r["depth"] == 0
            if r["depth"] >= 2:
                run.font.size = Pt(9.5)
            par.add_run("\t" + str(r["page"])).font.size = Pt(9.5 if r["depth"] >= 2 else 11)
        d.add_paragraph().add_run().add_break(WD_BREAK.PAGE)

    def write(par, parts):
        for pt in parts:
            run = par.add_run(pt["glue"] + pt["text"])
            if mark and pt["unreviewed"]:
                run.font.highlight_color = WD_COLOR_INDEX.YELLOW
    structured = bool((doc.get("outline") or {}).get("sections"))
    pages = document_blocks(doc, layout, plain, "[{}]", figs)

    def picture(page_n, fig, num, cap, width=5.5):
        from . import figures as _figures
        from PIL import Image
        with Image.open(store.page_path(doc["id"], page_n)) as im:
            cut = _figures.crop(im, fig)
        cut.thumbnail((1800, 1800))
        b = io.BytesIO()
        cut.save(b, "JPEG", quality=88)
        b.seek(0)
        w = min(width, 5.5 * cut.width / max(1.0, cut.height) * 1.2)
        d.add_picture(b, width=Inches(max(1.5, w)))
        par = d.add_paragraph()
        par.paragraph_format.space_after = Pt(10)
        r = par.add_run(f"Figure {num}. ")
        r.bold = True
        r.font.size = Pt(9)
        if cap:
            r2 = par.add_run(cap)
            r2.italic = True
            r2.font.size = Pt(9)
    for i, pg in enumerate(pages):
        if images:
            path = store.page_path(doc["id"], pg["n"])
            if os.path.isfile(path):
                d.add_picture(str(path), width=Inches(6.0))
        for b in pg["blocks"]:
            if b["type"] == "figure":
                picture(b["page"], b["fig"], b["num"], b["caption"])
                continue
            if b["type"] == "figref":
                par = d.add_paragraph()
                r = par.add_run(f"[Figure {b['num']}, see the appendix]")
                r.italic = True
                r.font.size = Pt(9)
                continue
            if b["type"] == "section":
                write(d.add_heading(level=1 + b["level"]), b["parts"])
            elif b["type"] == "heading":
                write(d.add_heading(level=5 if structured else 2), b["parts"])
            elif b["type"] == "note":
                par = d.add_paragraph()
                par.paragraph_format.space_after = Pt(2)
                par.paragraph_format.left_indent = Pt(18)
                lead = par.add_run(b["mark"] + " ")
                lead.font.size = Pt(9)
                write(par, b["parts"])
                for r in par.runs:
                    r.font.size = Pt(9)
            elif b["type"] == "item":
                write(d.add_paragraph(style="List Bullet"), b["parts"])
            elif b["type"] == "line":
                par = d.add_paragraph()
                par.paragraph_format.space_after = Pt(0)
                if b.get("indent"):
                    par.paragraph_format.first_line_indent = Pt(24 * b["indent"])
                write(par, b["parts"])
            else:
                par = d.add_paragraph()
                if b.get("indent"):
                    par.paragraph_format.first_line_indent = Pt(24 * b["indent"])
                write(par, b["parts"])
        if images and i < len(pages) - 1:
            d.add_paragraph().add_run().add_break(WD_BREAK.PAGE)
        elif layout != "reflow" and i < len(pages) - 1:
            d.add_paragraph()
    if figs == "appendix" and appendix(doc):
        d.add_paragraph().add_run().add_break(WD_BREAK.PAGE)
        d.add_heading("Figures", level=2)
        for it in appendix(doc):
            picture(it["page"], it["fig"], it["num"], (it["fig"].get("caption") or "") + f" (page {it['page']})")
    if index and index_entries(doc):
        # The index, set as in a printed book: under each type its entries in alphabetical order, the pages at the
        # right margin after a row of dots, the definition beneath in small italics.
        from docx.enum.text import WD_TAB_ALIGNMENT, WD_TAB_LEADER
        from docx.shared import RGBColor
        d.add_paragraph().add_run().add_break(WD_BREAK.PAGE)
        d.add_heading("Index", level=2)
        note = d.add_paragraph()
        r = note.add_run("The numbers are pages of this document.")
        r.italic = True
        r.font.size = Pt(9)
        sec = d.sections[-1]
        right = sec.page_width - sec.left_margin - sec.right_margin
        for typ, rows in index_entries(doc):
            head = d.add_paragraph()
            head.paragraph_format.space_before = Pt(14)
            head.paragraph_format.space_after = Pt(4)
            head.paragraph_format.keep_with_next = True
            hr = head.add_run(type_title(typ).upper())
            hr.bold = True
            hr.font.size = Pt(9)
            hr.font.color.rgb = RGBColor(0x55, 0x55, 0x60)
            for row in rows:
                par = d.add_paragraph()
                par.paragraph_format.space_after = Pt(0 if row["about"] else 4)
                par.paragraph_format.keep_with_next = bool(row["about"])
                par.paragraph_format.tab_stops.add_tab_stop(right, WD_TAB_ALIGNMENT.RIGHT, WD_TAB_LEADER.DOTS)
                t = par.add_run(row["term"])
                t.bold = True
                t.font.size = Pt(10.5)
                pg = par.add_run("\t" + row["pages"])
                pg.font.size = Pt(10)
                if row["about"]:
                    about = d.add_paragraph()
                    about.paragraph_format.left_indent = Pt(14)
                    about.paragraph_format.right_indent = Pt(60)
                    about.paragraph_format.space_after = Pt(5)
                    ar = about.add_run(row["about"])
                    ar.italic = True
                    ar.font.size = Pt(9)
                    ar.font.color.rgb = RGBColor(0x44, 0x44, 0x4F)
    buf = io.BytesIO()
    d.save(buf)
    return buf.getvalue()


# -- searchable PDF
UNICODE_FONTS = ["/System/Library/Fonts/Supplemental/Arial Unicode.ttf", "/Library/Fonts/Arial Unicode.ttf",
                 "/System/Library/Fonts/Supplemental/Arial.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"]


def text_layer(page, plain=False):
    """Where the searchable PDF puts each line's hidden text: [{text, l, t, r, b}] in per mille of the page. The
    export preview draws the same, so that what is shown there is what the PDF holds."""
    lines = [ln for ln in page.get("lines") or [] if (ln.get("text") or "").strip()]
    out = []
    for i, ln in enumerate(lines):
        if ln.get("top") is not None and ln.get("bottom") is not None:
            t, b = float(ln["top"]), float(ln["bottom"])
        else:                                              # no positions for this page: spread the lines evenly
            step = 900.0 / len(lines)
            t, b = 50.0 + i * step, 50.0 + (i + 1) * step
        l = float(ln["left"]) if ln.get("left") is not None else 50.0
        r = float(ln["right"]) if ln.get("right") is not None else 950.0
        out.append({"text": drop_brackets(ln["text"]) if plain else ln["text"], "l": l, "t": t, "r": r, "b": b, "placed": ln.get("top") is not None})
    return out


def to_pdf(doc, store, plain=False):
    """Each page is its scan, with the reviewed text laid invisibly over the lines it came from, so the PDF can
    be searched and its text selected and copied."""
    from fpdf import FPDF
    from fpdf.enums import TextMode
    pdf = FPDF(unit="pt")
    pdf.set_auto_page_break(False)
    pdf.set_title(doc.get("name") or "Untitled")
    font, uni = "Helvetica", False
    for path in UNICODE_FONTS:
        if os.path.isfile(path):
            try:
                pdf.add_font("body", "", path)
                font, uni = "body", True
                break
            except Exception:
                continue
    for p in doc.get("pages") or []:
        path = store.page_path(doc["id"], p["n"])
        if not os.path.isfile(path):
            continue
        w = 595.0
        h = w * (p.get("h") or 842) / max(1, p.get("w") or 595)
        pdf.add_page(format=(w, h))
        pdf.image(str(path), x=0, y=0, w=w, h=h)
        layer = text_layer(p, plain)
        if not layer:
            continue
        with pdf.local_context(text_mode=TextMode.INVISIBLE):
            for ln in layer:
                top, bottom, left, right = h * ln["t"] / 1000.0, h * ln["b"] / 1000.0, w * ln["l"] / 1000.0, w * ln["r"] / 1000.0
                size = max(4.0, min(40.0, (bottom - top) * 0.8))
                text = ln["text"] if uni else ln["text"].encode("latin-1", "replace").decode("latin-1")
                pdf.set_font(font, size=size)
                try:
                    tw = pdf.get_string_width(text)
                    if tw > 0 and right > left:            # stretch the hidden text to the width of the written line,
                        pdf.set_stretching(max(20.0, min(400.0, 100.0 * (right - left) / tw)))   # so a selection covers it
                    pdf.text(left, top + (bottom - top) * 0.8, text)
                except Exception:
                    continue
                finally:
                    pdf.set_stretching(100)
    return bytes(pdf.output())


def export(doc, store, fmt, layout="reflow", mark=True, images=False, plain=False, who="", source=False, figs="inline", index=True, toc=()):
    """-> (bytes, file name, mime type). With source, the export is put inside a Traslado file, which also
    holds the scans, the transcription and its history."""
    fmt = fmt if fmt in MIME else "md"
    base = re.sub(r'[\\/:*?"<>|\x00-\x1f]+', " ", doc.get("name") or "Untitled").strip()[:80] or "Untitled"
    if source and fmt != "traslado":
        from . import package
        data, name, _mime = export(doc, store, fmt, layout, mark, images, plain, who, figs=figs, index=index, toc=toc)
        return package.pack(doc, store, who, extra=(name, data)), base + package.EXT, MIME["traslado"]
    if fmt == "traslado":
        from . import package
        return package.pack(doc, store, who), base + package.EXT, MIME[fmt]
    figs = figs if figs in ("inline", "appendix", "off") else "inline"
    if fmt == "figzip":
        from . import figexport
        return figexport.to_zip(doc, store), f"{base} - figures.zip", MIME[fmt]
    if fmt == "figgrid":
        from . import figexport
        return figexport.to_grid(doc, store), f"{base} - figures.jpg", MIME[fmt]
    if fmt == "md":
        data = to_markdown(doc, layout, mark, plain, figs, index, toc).encode("utf-8")
    elif fmt == "txt":
        data = to_text(doc, layout, mark, plain, figs, index, toc).encode("utf-8")
    elif fmt == "docx":
        data = to_docx(doc, store, layout, mark, images, plain, figs, index, toc)
    else:
        data = to_pdf(doc, store, plain)
    return data, f"{base}.{fmt}", MIME[fmt]
