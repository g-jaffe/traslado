"""A drawn page with the things that mislead line finding on real scans: the dark scanner bed above and beside
the page, a shadow in the gutter, writing showing through from the other side, the facing page curling into the
picture at the right edge, and a slight tilt. hard_page() -> (image, [(text, left, top, right, bottom)] of the
page's own lines in per mille of the image, measured from what was drawn)."""
from PIL import Image, ImageDraw, ImageFont, ImageOps

import mock_llm

W, H = 1400, 1900


def hard_page(tilt=1.0, show_through=True, facing=True):
    font = ImageFont.load_default(size=46)
    page = Image.new("RGB", (W, H), "#2A2622")                    # the scanner bed
    d = ImageDraw.Draw(page)
    px0, py0, px1, py1 = 70, 110, W - 150, H - 40                 # the leaf itself
    d.rectangle([px0, py0, px1, py1], fill="#EADFC6")
    for i in range(60):                                           # gutter shadow down the left of the leaf
        shade = 150 + int(i * 1.4)
        d.line([(px0 + i, py0), (px0 + i, py1)], fill=(shade, shade - 8, shade - 28))
    if show_through:                                              # the other side's writing, faint and mirrored
        ghost = Image.new("RGB", (W, H), "#EADFC6")
        gd = ImageDraw.Draw(ghost)
        for k in range(9):
            gd.text((px0 + 150, py0 + 60 + k * 190), "quien bien te quiere te hara llorar", fill="#D2C6AA", font=font)
        ghost = ImageOps.mirror(ghost.crop((px0 + 70, py0, px1, py1)))
        page.paste(ghost, (px0 + 70, py0))
        d = ImageDraw.Draw(page)
    truth = []
    for top, _bottom, _role, text, _wrong in mock_llm.PAGE:
        x, y = px0 + 130, py0 + int((py1 - py0) * top / 1000.0)
        d.text((x, y), text, fill="#2E2318", font=font)
        l, t, r, b = d.textbbox((x, y), text, font=font)
        truth.append((text, l, t, r, b))
    if facing:                                                    # the next leaf curling in at the right edge
        d.rectangle([px1 + 26, py0 + 30, W, py1 - 60], fill="#E4D8BC")
        for k in range(7):
            d.text((px1 + 44, py0 + 200 + k * 170), "y assi me", fill="#2E2318", font=font)
    if tilt:
        page = page.rotate(tilt, resample=Image.BICUBIC, fillcolor="#2A2622")
    out = [(text, 1000.0 * l / W, 1000.0 * t / H, 1000.0 * r / W, 1000.0 * b / H) for text, l, t, r, b in truth]
    return page, out


if __name__ == "__main__":
    img, _ = hard_page()
    img.save("/tmp/hard_page.png")
    print("wrote /tmp/hard_page.png")
