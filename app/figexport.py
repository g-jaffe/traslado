"""The pictures of a document, as files: one JPEG for each picture in a zip, or a collage of them all on one
sheet. Each file carries what it shows and where it comes from in its own metadata, so it can be used on its own:

    XMP (read by most image tools):  dc:title "Figure 3", dc:description its caption, dc:source the document and
                                     the page, xmp:CreatorTool Traslado, and in Traslado's own namespace the page,
                                     the area on the page (per mille), where the caption came from (printed on
                                     the page, written by the model, written by you) and the document's name.
    EXIF:                            ImageDescription (the caption), DocumentName, Software, and a UserComment
                                     with the same provenance in one line.

The collage's metadata lists every picture on it, in order.
"""
import io
import json
import re
import zipfile
from xml.sax.saxutils import escape

from PIL import Image, ImageDraw, ImageFont

from . import __version__, figures

NS = "https://github.com/g-jaffe/traslado/ns/figure/1.0/"


def doc_figures(doc):
    """-> [{num, page, fig}] for every picture of the document, numbered in page order."""
    out = []
    for p in doc.get("pages") or []:
        for f in sorted(p.get("figures") or [], key=lambda f: (f["y0"], f["x0"])):
            out.append({"num": len(out) + 1, "page": p["n"], "fig": f})
    return out


FROM = {"page": "printed on the page", "model": "written by the language model", "you": "written by the editor", "": "none"}


def label(num, lang_es=False):
    return f"Figura {num}" if lang_es else f"Figure {num}"


def provenance(doc, item):
    f = item["fig"]
    return {"document": doc.get("name") or "Untitled", "page": item["page"], "figure": item["num"],
            "box_per_mille": [f["x0"], f["y0"], f["x1"], f["y1"]], "caption": f.get("caption") or "",
            "caption_from": FROM.get(f.get("caption_from") or "", f.get("caption_from") or ""),
            "found_by": "the editor" if f.get("by") == "you" else "Traslado's picture finder", "software": f"Traslado {__version__}"}


def _xmp(title, description, source, extra):
    """An XMP packet (UTF-8)."""
    fields = "".join(f"<traslado:{k}>{escape(str(v))}</traslado:{k}>" for k, v in extra.items())
    return ('<?xpacket begin="\ufeff" id="W5M0MpCehiHzreSzNTczkc9d"?>'
            '<x:xmpmeta xmlns:x="adobe:ns:meta/"><rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#">'
            '<rdf:Description rdf:about="" xmlns:dc="http://purl.org/dc/elements/1.1/" xmlns:xmp="http://ns.adobe.com/xap/1.0/" '
            f'xmlns:traslado="{NS}">'
            f'<dc:title><rdf:Alt><rdf:li xml:lang="x-default">{escape(title)}</rdf:li></rdf:Alt></dc:title>'
            f'<dc:description><rdf:Alt><rdf:li xml:lang="x-default">{escape(description)}</rdf:li></rdf:Alt></dc:description>'
            f'<dc:source>{escape(source)}</dc:source><xmp:CreatorTool>Traslado {escape(__version__)}</xmp:CreatorTool>'
            f'{fields}</rdf:Description></rdf:RDF></x:xmpmeta><?xpacket end="w"?>').encode("utf-8")


def _exif(description, document, comment):
    ex = Image.Exif()
    # ImageDescription and DocumentName in UTF-8 (what current tools read; the field was once ASCII only)
    ex[0x010E] = (description or "").encode("utf-8")
    ex[0x010D] = (document or "").encode("utf-8")
    ex[0x0131] = f"Traslado {__version__}"
    ex[0x9C9B] = ((title_of(comment) or document) + "\x00").encode("utf-16-le")      # XPTitle: shown by Windows
    ex[0x9C9C] = (comment + "\x00").encode("utf-16-le")                             # XPComment
    ex.get_ifd(0x8769)[0x9286] = b"UNICODE\x00" + comment.encode("utf-16-be")    # UserComment
    return ex.tobytes()


def title_of(comment):
    return comment.split(". ", 1)[1].split(":", 1)[0] if ". " in comment else ""


def _save(img, title, description, source, extra, document):
    buf = io.BytesIO()
    comment = f"{source}. {title}" + (f": {description}" if description else "") + f". Provenance: {json.dumps(extra, ensure_ascii=False)}"
    img.convert("RGB").save(buf, "JPEG", quality=92, exif=_exif(description, document, comment),
                            xmp=_xmp(title, description, source, extra))
    return buf.getvalue()


def _slug(text, n=40):
    return re.sub(r"[^\w]+", "-", text or "", flags=re.UNICODE).strip("-")[:n] or "picture"


def figure_file(doc, store, item):
    """One picture -> (JPEG bytes with its metadata, file name)."""
    with Image.open(store.page_path(doc["id"], item["page"])) as im:
        cut = figures.crop(im, item["fig"])
    pv = provenance(doc, item)
    title = label(item["num"])
    source = f"{pv['document']}, page {item['page']}"
    extra = {"page": item["page"], "figure": item["num"], "box": ",".join(map(str, pv["box_per_mille"])),
             "captionFrom": pv["caption_from"], "foundBy": pv["found_by"], "document": pv["document"]}
    data = _save(cut, title, pv["caption"], source, extra, pv["document"])
    return data, f"figure-{item['num']:03d}-p{item['page']}-{_slug(pv['caption'])}.jpg"


def to_zip(doc, store):
    """Every picture as its own JPEG, and a list of them all (figures.json and figures.csv), in one zip."""
    items = doc_figures(doc)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        rows = []
        for it in items:
            data, name = figure_file(doc, store, it)
            z.writestr(name, data)
            rows.append(dict(provenance(doc, it), file=name))
        z.writestr("figures.json", json.dumps(rows, ensure_ascii=False, indent=1))
        import csv
        s = io.StringIO()
        w = csv.writer(s)
        w.writerow(["file", "figure", "page", "caption", "caption_from", "box_per_mille", "document"])
        for r in rows:
            w.writerow([r["file"], r["figure"], r["page"], r["caption"], r["caption_from"], " ".join(map(str, r["box_per_mille"])), r["document"]])
        z.writestr("figures.csv", "\ufeff" + s.getvalue())
    return buf.getvalue()


def _font(size):
    for name in ("DejaVuSans.ttf", "Arial.ttf", "arial.ttf", "Helvetica.ttc", "/System/Library/Fonts/Supplemental/Arial.ttf",
                 "/System/Library/Fonts/Helvetica.ttc", "C:/Windows/Fonts/arial.ttf"):
        try:
            return ImageFont.truetype(name, size)
        except OSError:
            continue
    try:
        return ImageFont.load_default(size=size)
    except TypeError:
        return ImageFont.load_default()


def _wrap(draw, text, font, width, most=3):
    words, lines, cur = (text or "").split(), [], ""
    for w in words:
        t = (cur + " " + w).strip()
        if draw.textlength(t, font=font) <= width or not cur:
            cur = t
        else:
            lines.append(cur)
            cur = w
            if len(lines) == most:
                break
    if cur and len(lines) < most:
        lines.append(cur)
    if len(lines) == most and len(" ".join(lines)) < len(text or ""):
        lines[-1] = lines[-1].rstrip(".,;: ") + "…"
    return lines


def to_grid(doc, store, tile=360):
    """All the pictures on one sheet, a grid of tiles each with its number, page and caption."""
    items = doc_figures(doc)
    cols = max(1, min(4, round(len(items) ** 0.5 + 0.49))) if items else 1
    rows = max(1, (len(items) + cols - 1) // cols)
    pad, cap_h, head = 24, 92, 70
    W = cols * tile + (cols + 1) * pad
    H = head + rows * (tile + cap_h) + (rows + 1) * pad
    sheet = Image.new("RGB", (W, H), "white")
    d = ImageDraw.Draw(sheet)
    d.text((pad, 22), doc.get("name") or "Untitled", fill="#1d1d1f", font=_font(26))
    small, bold = _font(15), _font(16)
    for k, it in enumerate(items):
        r, c = divmod(k, cols)
        x, y = pad + c * (tile + pad), head + pad + r * (tile + cap_h + pad)
        with Image.open(store.page_path(doc["id"], it["page"])) as im:
            cut = figures.crop(im, it["fig"])
        cut.thumbnail((tile, tile))
        sheet.paste(cut, (x + (tile - cut.width) // 2, y + (tile - cut.height) // 2))
        d.rectangle([x - 1, y - 1, x + tile, y + tile], outline="#d6d6dc")
        d.text((x, y + tile + 8), f"{label(it['num'])} · page {it['page']}", fill="#1d1d1f", font=bold)
        for i, line in enumerate(_wrap(d, it["fig"].get("caption") or "", small, tile)):
            d.text((x, y + tile + 30 + i * 19), line, fill="#44444f", font=small)
    listing = [provenance(doc, it) for it in items]
    source = f"{doc.get('name') or 'Untitled'}: {len(items)} pictures"
    desc = " | ".join(f"{label(it['num'])} (page {it['page']}): {it['fig'].get('caption') or ''}" for it in items)
    return _save(sheet, f"Pictures of {doc.get('name') or 'Untitled'}", desc, source,
                 {"figures": json.dumps(listing, ensure_ascii=False)}, doc.get("name") or "Untitled")
