#!/usr/bin/env python3
"""Draw the app icon and, on a Mac, turn it into packaging/build/Traslado.icns (with iconutil).

A blue rounded square, a sheet of paper, three lines of handwriting: the icon from the approved design.
"""
import math
import os
import shutil
import subprocess
import sys

from PIL import Image, ImageDraw

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "build")


def draw(size=1024):
    s = size / 128.0
    big = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    d = ImageDraw.Draw(big)
    d.rounded_rectangle([8 * s, 8 * s, 120 * s, 120 * s], radius=26 * s, fill="#1F5FD1")
    d.rounded_rectangle([34 * s, 28 * s, 94 * s, 104 * s], radius=6 * s, fill="#FBF8EF")
    for y, x_end in ((48, 84), (64, 84), (80, 64)):            # three wavy lines of "writing"
        pts = []
        x = 44.0
        while x <= x_end:
            pts.append((x * s, (y + 3.2 * math.sin((x - 44) / 20.0 * 2 * math.pi)) * s))
            x += 0.5
        d.line(pts, fill="#23314F", width=max(1, round(3 * s)), joint="curve")
    return big


def main():
    os.makedirs(OUT, exist_ok=True)
    icon = draw(1024)
    png = os.path.join(OUT, "Traslado.png")
    icon.save(png)
    ico = os.path.join(OUT, "Traslado.ico")                # Windows: the program and its installer
    icon.save(ico, sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
    if sys.platform != "darwin" or not shutil.which("iconutil"):
        print(f"wrote {png} (the .icns is made on a Mac)")
        return 0
    iconset = os.path.join(OUT, "Traslado.iconset")
    shutil.rmtree(iconset, ignore_errors=True)
    os.makedirs(iconset)
    for base in (16, 32, 128, 256, 512):
        icon.resize((base, base), Image.LANCZOS).save(os.path.join(iconset, f"icon_{base}x{base}.png"))
        icon.resize((base * 2, base * 2), Image.LANCZOS).save(os.path.join(iconset, f"icon_{base}x{base}@2x.png"))
    icns = os.path.join(OUT, "Traslado.icns")
    subprocess.run(["iconutil", "-c", "icns", iconset, "-o", icns], check=True)
    print(f"wrote {icns}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
