"""Turning what the user drops in (PDFs, scans, phone photos) into page images."""
import io
import os

from PIL import Image, ImageDraw, ImageFont, ImageOps

try:                                   # iPhone photos (HEIC); optional
    # pi-heif is the reading-only build of the HEIC library. pillow-heif (the same code, with encoders the app
    # never uses) also works for someone who has it installed already.
    try:
        import pi_heif as pillow_heif
    except ImportError:
        import pillow_heif
    pillow_heif.register_heif_opener()
except Exception:
    pillow_heif = None

STORE_SIDE = 2600                      # longest side kept on disk
THUMB_SIDE = 320
PDF_EXT = (".pdf",)
IMAGE_EXT = (".jpg", ".jpeg", ".png", ".tif", ".tiff", ".bmp", ".gif", ".webp", ".heic", ".heif")


def _fit(img, side):
    img = img.convert("RGB")
    if max(img.size) > side:
        img.thumbnail((side, side), Image.LANCZOS)
    return img


def pages_from_file(name, data):
    """One uploaded file -> a list of RGB page images. Raises ValueError with a message for the user."""
    ext = os.path.splitext(name or "")[1].lower()
    if ext in PDF_EXT or data[:5] == b"%PDF-":
        try:
            import pypdfium2 as pdfium
            pdf = pdfium.PdfDocument(data)
        except Exception:
            raise ValueError(f"{name}: this PDF could not be opened (it may be damaged or password-protected).")
        out = []
        try:
            for i in range(len(pdf)):
                page = pdf[i]
                w, h = page.get_size()                             # points
                scale = min(STORE_SIDE / max(w, h), 300 / 72)      # up to 300 dpi, within the stored size
                out.append(_fit(page.render(scale=max(scale, 1.0)).to_pil(), STORE_SIDE))
        finally:
            pdf.close()
        if not out:
            raise ValueError(f"{name}: this PDF has no pages.")
        return out
    try:
        img = Image.open(io.BytesIO(data))
        frames = []
        n = getattr(img, "n_frames", 1)
        for i in range(min(n, 500)):                               # multi-page TIFFs
            img.seek(i)
            frames.append(_fit(ImageOps.exif_transpose(img.copy()), STORE_SIDE))
        return frames
    except Exception:
        if ext in (".heic", ".heif") and pillow_heif is None:
            raise ValueError(f"{name}: HEIC photos are not supported in this build. Export it as JPEG first.")
        raise ValueError(f"{name}: this file is not a PDF or an image the app can read.")


def thumbnail(img):
    t = img.copy()
    t.thumbnail((THUMB_SIDE, THUMB_SIDE), Image.LANCZOS)
    return t


def masked(path, masks):
    """The page image with its masked areas painted over in the colour of its paper, so that nothing in them
    can be read or located. -> a PIL image (the image as it is when there are no masks)."""
    img = Image.open(path).convert("RGB")
    if not masks:
        return img
    from PIL import ImageDraw
    small = img.resize((32, 32), Image.BILINEAR).convert("L")
    level = sorted(small.tobytes())[int(32 * 32 * 0.7)]          # greyscale: its bytes are its pixel values
    paper = img.resize((1, 1), Image.BILINEAR).getpixel((0, 0))
    scale = level / max(1.0, 0.299 * paper[0] + 0.587 * paper[1] + 0.114 * paper[2])
    fill = tuple(max(0, min(255, int(c * scale))) for c in paper)
    d = ImageDraw.Draw(img)
    w, h = img.size
    for m in masks:
        if m.get("pts"):
            d.polygon([(w * x / 1000.0, h * y / 1000.0) for x, y in m["pts"]], fill=fill)
        else:
            d.rectangle([w * m["x0"] / 1000.0, h * m["y0"] / 1000.0, w * m["x1"] / 1000.0, h * m["y1"] / 1000.0], fill=fill)
    return img


def jpeg_for_model(path, side, masks=None):
    """The page as the model gets it: longest side `side` pixels, JPEG bytes, masked areas painted over."""
    with (masked(path, masks) if masks else Image.open(path)) as img:
        img = _fit(img, max(512, int(side)))
        buf = io.BytesIO()
        img.save(buf, "JPEG", quality=88)
        return buf.getvalue()


SAMPLE_TEXT = "Meet me at the old mill at 7"


def sample_image():
    """A one-line test page for 'Test connection' -> JPEG bytes. Drawn, not handwritten: it only has to show
    that the model takes an image and answers in the expected form."""
    img = Image.new("RGB", (900, 220), "#FBF8EF")
    d = ImageDraw.Draw(img)
    try:
        font = ImageFont.load_default(size=46)
    except TypeError:                  # older Pillow: small built-in font only
        font = ImageFont.load_default()
    d.text((48, 78), SAMPLE_TEXT, fill="#23314F", font=font)
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=90)
    return buf.getvalue()
