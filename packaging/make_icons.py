"""Draw the app icon (the X/A/B/Y button cluster on an SNES-grey tile) into assets/.

    python3 packaging/make_icons.py          -> assets/emu-tracker.png (512 px), emu-tracker.ico
The macOS .icns is made from the PNG on a Mac (packaging/macos/build.sh)."""
import sys
from pathlib import Path

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QGuiApplication, QImage, QPainter, QPen

OUT = Path(__file__).resolve().parent.parent / "assets"
BUTTONS = [("X", "#2f5fb5", 0, -1), ("A", "#cf3030", 1, 0), ("B", "#efb425", 0, 1), ("Y", "#2e9a4c", -1, 0)]


def draw(size):
    img = QImage(size, size, QImage.Format_ARGB32)
    img.fill(Qt.transparent)
    p = QPainter(img)
    p.setRenderHint(QPainter.Antialiasing)
    s = size / 512
    # tile: light grey body with a darker rim, like the console shell
    p.setPen(QPen(QColor("#8a8a96"), 14 * s))
    p.setBrush(QColor("#d4d4db"))
    p.drawRoundedRect(QRectF(16 * s, 16 * s, 480 * s, 480 * s), 96 * s, 96 * s)
    # recessed dish behind the buttons
    p.setPen(Qt.NoPen)
    p.setBrush(QColor("#b8b8c2"))
    p.drawEllipse(QPointF(256 * s, 256 * s), 196 * s, 196 * s)
    gap, r = 114 * s, 64 * s
    f = QFont("DejaVu Sans")
    f.setBold(True)
    f.setPixelSize(int(74 * s))
    p.setFont(f)
    for label, col, dx, dy in BUTTONS:
        c = QColor(col)
        centre = QPointF(256 * s + dx * gap, 256 * s + dy * gap)
        p.setPen(Qt.NoPen)
        p.setBrush(c.darker(160))                       # shadow
        p.drawEllipse(centre + QPointF(0, 8 * s), r, r)
        p.setBrush(c)
        p.setPen(QPen(c.darker(140), 6 * s))
        p.drawEllipse(centre, r, r)
        if size >= 64:
            p.setPen(QColor("#2c2c35") if label == "B" else QColor("white"))
            p.drawText(QRectF(centre.x() - r, centre.y() - r, 2 * r, 2 * r), Qt.AlignCenter, label)
    p.end()
    return img


if __name__ == "__main__":
    app = QGuiApplication(sys.argv)
    OUT.mkdir(exist_ok=True)
    draw(512).save(str(OUT / "emu-tracker.png"))
    draw(256).save(str(OUT / "emu-tracker.ico"))
    print("wrote", OUT / "emu-tracker.png", OUT / "emu-tracker.ico")
