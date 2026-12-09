# SPDX-License-Identifier: GPL-3.0-or-later
"""Make the app icons from the logo artwork (assets/logo-source.jpeg).

    python3 packaging/make_icons.py      -> assets/emutracker.png (512 px), assets/emutracker.ico,
                                            assets/icons/<size>x<size>/emutracker.png

The artwork is a JPEG of a rounded tile on a checkerboard (JPEG has no transparency), so
the tile is found by its colour (everything darker than the checkerboard), cropped, and
given real transparent rounded corners. The macOS .icns is made from the PNG on a Mac
(packaging/macos/build.sh)."""
import sys
from pathlib import Path

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QGuiApplication, QImage, QPainter, QPainterPath

ASSETS = Path(__file__).resolve().parent.parent / "assets"
SOURCE = ASSETS / "logo-source.jpeg"
CHECKER_MIN = 210          # the checkerboard's squares are never darker than this
SIZES = (16, 22, 24, 32, 48, 64, 128, 256, 512)
RADIUS = 0.145             # corner radius, as a share of the tile's width


def tile_bounds(img):
    """(left, top, right, bottom) of the pixels darker than the checkerboard."""
    w, h = img.width(), img.height()
    small = img.scaled(w // 4, h // 4, Qt.IgnoreAspectRatio, Qt.FastTransformation)
    xs, ys = [], []
    for y in range(small.height()):
        for x in range(small.width()):
            c = QColor(small.pixel(x, y))
            if (c.red() + c.green() + c.blue()) / 3 < CHECKER_MIN:
                xs.append(x)
                ys.append(y)
    # refine each edge at full resolution around the coarse estimate
    l, t, r, b = min(xs) * 4, min(ys) * 4, max(xs) * 4 + 3, max(ys) * 4 + 3

    def dark(x, y):
        c = QColor(img.pixel(x, y))
        return (c.red() + c.green() + c.blue()) / 3 < CHECKER_MIN
    cx, cy = (l + r) // 2, (t + b) // 2
    while l > 0 and dark(l - 1, cy):
        l -= 1
    while l < cx and not dark(l, cy):
        l += 1
    while r < w - 1 and dark(r + 1, cy):
        r += 1
    while r > cx and not dark(r, cy):
        r -= 1
    while t > 0 and dark(cx, t - 1):
        t -= 1
    while t < cy and not dark(cx, t):
        t += 1
    while b < h - 1 and dark(cx, b + 1):
        b += 1
    while b > cy and not dark(cx, b):
        b -= 1
    return l, t, r, b


def make(size):
    src = QImage(str(SOURCE))
    l, t, r, b = tile_bounds(src)
    side = max(r - l, b - t) + 1
    tile = src.copy(l, t, side, side).scaled(size, size, Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
    out = QImage(size, size, QImage.Format_ARGB32)
    out.fill(Qt.transparent)
    p = QPainter(out)
    p.setRenderHint(QPainter.Antialiasing)
    p.setRenderHint(QPainter.SmoothPixmapTransform)
    path = QPainterPath()
    inset = size * 0.012           # trim the JPEG's soft edge so no checkerboard shows
    rect = QRectF(inset, inset, size - 2 * inset, size - 2 * inset)
    path.addRoundedRect(rect, size * RADIUS, size * RADIUS)
    p.setClipPath(path)
    p.drawImage(0, 0, tile)
    p.end()
    return out, (l, t, r, b)


if __name__ == "__main__":
    app = QGuiApplication(sys.argv)
    png, bounds = make(512)
    png.save(str(ASSETS / "emutracker.png"))
    make(256)[0].save(str(ASSETS / "emutracker.ico"))
    # standard sizes for Linux desktops (taskbars and menus use the small ones)
    for size in SIZES:
        out = ASSETS / "icons" / f"{size}x{size}" / "emutracker.png"
        out.parent.mkdir(parents=True, exist_ok=True)
        make(size)[0].save(str(out))
    print("tile found at", bounds, "->", ASSETS / "emutracker.png", ASSETS / "emutracker.ico",
          f"and assets/icons/ ({', '.join(map(str, SIZES))} px)")
