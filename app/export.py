"""Exports: Markdown, plain text, Word, and a searchable PDF (the scan with the text behind it).

Two layouts. 'lines' keeps every line break as written. 'reflow' joins lines into paragraphs using the role each
line was given when it was read (heading / first line of a paragraph / list entry / continuation). Reflow changes
layout only: the words are the ones on the review screen, in the same order. A word split across two lines with
a hyphen is put back together.
"""
import io
import os
import re

MIME = {"md": "text/markdown", "txt": "text/plain", "traslado": "application/zip",
        "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document", "pdf": "application/pdf"}
NAMES = {"md": "Markdown", "txt": "Plain text", "docx": "Word", "pdf": "Searchable PDF", "traslado": "Traslado file"}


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
    """{page n: {line id: section}} from the document's structure."""
    out = {}
    for s in (doc.get("outline") or {}).get("sections") or []:
        out.setdefault(s["page"], {})[s["line"]] = s
    return out


def note_anchors(lines):
    """Marginal notes -> {note line id: id of the line of the text it belongs to}: the line it is level with on
    the page, or, where positions are not known, the line of text before it (else the one after)."""
    main = [ln for ln in lines if ln.get("role") != "margin" and (ln.get("text") or "").strip()]
    out = {}
    for k, ln in enumerate(lines):
        if ln.get("role") != "margin":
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


def note_count(page):
    return len(note_groups(page.get("lines") or []))


def page_blocks(page, layout="reflow", plain=False, sections=None, note_start=0, note_mark="[{}]"):
    """One page -> [{type: section|heading|para|item|line, parts: [{text, unreviewed, glue}], level}].
    plain=True writes expanded abbreviations without their brackets. sections: {line id: section} for this
    page; a section's title is written above the line it starts at (or, when that line is the heading itself,
    the line becomes the section heading)."""
    blocks = []
    sections = sections or {}
    fresh = False                      # the next line starts a new block: a section has just begun
    # Marginal notes are footnotes: numbered through the document, marked at the line they stand beside, and
    # written out after the page's text ({"type": "note", "n": number}).
    all_lines = page.get("lines") or []
    notes = note_groups(all_lines)
    number = {g[0]["id"]: note_start + k + 1 for k, g in enumerate(notes)}
    marks = {}
    for nid, aid in note_anchors(all_lines).items():
        if nid in number and aid is not None:
            marks.setdefault(aid, []).append(number[nid])
    for ln in all_lines:
        text = (ln.get("text") or "").strip()
        if plain:
            text = drop_brackets(text)
        if not text or ln.get("role") == "margin":
            continue
        text += "".join(note_mark.format(k) for k in marks.get(ln.get("id"), []))
        flagged = ln.get("status") == "flag"
        role = ln.get("role") or "text"
        sec = sections.get(ln.get("id"))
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
        elif role in ("para", "item") or not blocks or blocks[-1]["type"] in ("heading", "section"):
            blocks.append({"type": "item" if role == "item" else "para", "parts": [], "indent": int(ln.get("indent") or 0)})
            _join(blocks[-1]["parts"], text, flagged)
        else:
            _join(blocks[-1]["parts"], text, flagged)
    for g in notes:
        parts = []
        for ln in g:
            text = (ln.get("text") or "").strip()
            _join(parts, drop_brackets(text) if plain else text, ln.get("status") == "flag")
        blocks.append({"type": "note", "n": number[g[0]["id"]], "mark": note_mark.format(number[g[0]["id"]]), "parts": parts})
    return blocks


def document_blocks(doc, layout="reflow", plain=False, note_mark="[{}]"):
    secs = sections_by_place(doc)
    out, seen = [], 0
    for p in doc.get("pages") or []:
        out.append({"n": p["n"], "blocks": page_blocks(p, layout, plain, secs.get(p["n"]), seen, note_mark)})
        seen += note_count(p)
    return out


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
def to_markdown(doc, layout="reflow", mark=True, plain=False):
    esc = lambda t: re.sub(r"^(\s*)([#>+*-]|\d+[.)])(\s)", r"\1\\\2\3", t)       # a line that would turn into a list or heading
    m = (lambda t: f"<mark>{t}</mark>") if mark else None
    structured = bool((doc.get("outline") or {}).get("sections"))
    out = [f"# {doc.get('name') or 'Untitled'}", ""]
    for pg in document_blocks(doc, layout, plain, "[^{}]"):
        run = []
        for b in pg["blocks"]:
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
    return "\n".join(out).rstrip() + "\n"


def to_text(doc, layout="reflow", mark=True, plain=False):
    m = (lambda t: f"[?] {t}") if mark else None
    out = [doc.get("name") or "Untitled", ""]
    for pg in document_blocks(doc, layout, plain):
        for b in pg["blocks"]:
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
    return "\n".join(out).rstrip() + "\n"


# -- Word
def to_docx(doc, store, layout="reflow", mark=True, images=False, plain=False):
    import docx
    from docx.enum.text import WD_BREAK, WD_COLOR_INDEX
    from docx.shared import Inches, Pt
    d = docx.Document()
    d.core_properties.title = doc.get("name") or "Untitled"
    d.add_heading(doc.get("name") or "Untitled", level=1)

    def write(par, parts):
        for pt in parts:
            run = par.add_run(pt["glue"] + pt["text"])
            if mark and pt["unreviewed"]:
                run.font.highlight_color = WD_COLOR_INDEX.YELLOW
    structured = bool((doc.get("outline") or {}).get("sections"))
    pages = document_blocks(doc, layout, plain)
    for i, pg in enumerate(pages):
        if images:
            path = store.page_path(doc["id"], pg["n"])
            if os.path.isfile(path):
                d.add_picture(str(path), width=Inches(6.0))
        for b in pg["blocks"]:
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


def export(doc, store, fmt, layout="reflow", mark=True, images=False, plain=False, who="", source=False):
    """-> (bytes, file name, mime type). With source, the export is put inside a Traslado file, which also
    holds the scans, the transcription and its history."""
    fmt = fmt if fmt in MIME else "md"
    base = re.sub(r'[\\/:*?"<>|\x00-\x1f]+', " ", doc.get("name") or "Untitled").strip()[:80] or "Untitled"
    if source and fmt != "traslado":
        from . import package
        data, name, _mime = export(doc, store, fmt, layout, mark, images, plain, who)
        return package.pack(doc, store, who, extra=(name, data)), base + package.EXT, MIME["traslado"]
    if fmt == "traslado":
        from . import package
        return package.pack(doc, store, who), base + package.EXT, MIME[fmt]
    if fmt == "md":
        data = to_markdown(doc, layout, mark, plain).encode("utf-8")
    elif fmt == "txt":
        data = to_text(doc, layout, mark, plain).encode("utf-8")
    elif fmt == "docx":
        data = to_docx(doc, store, layout, mark, images, plain)
    else:
        data = to_pdf(doc, store, plain)
    return data, f"{base}.{fmt}", MIME[fmt]
