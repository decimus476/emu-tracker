# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 The Emu Tracker authors
"""Colours and themes, the stylesheet, icons, small widget helpers, the Banner."""
from __future__ import annotations

import re
from pathlib import Path

from PySide6.QtCore import QPointF, QRectF, Qt, QTimer, QVariantAnimation
from PySide6.QtGui import (QColor, QFont, QFontDatabase, QImage, QImageReader, QPainter, QPen,
                           QPixmap)
from PySide6.QtWidgets import QHBoxLayout, QLabel, QSizePolicy, QStatusBar, QWidget

HERE = Path(__file__).resolve().parent.parent  # src/emutracker
PROJECT = HERE.parent.parent                    # the folder with emutracker_gui.py and assets/


# --------------------------------------------------------------------------
# Colours (themes)
# --------------------------------------------------------------------------
# Every colour the app uses has a name here. A theme gives the main ones; the rest (darker
# borders, hover shades, muted text...) are worked out from those by build_theme().
#   body: window background     panel: cards and sections   shell: status bar, scroll bars
#   edge: borders               ink: text                   dpad: dark buttons
#   purple: accent (tabs, headings, selection)              lav: unselected tabs
#   field: text boxes           red / yellow / blue / green: face buttons and badges
#   on_yellow: text on yellow   bottom_accent: the Downloads / Activity log tabs
#   face_*: the coloured buttons - the same in every theme (BUTTONS), so Download is always
#           green and Update always purple, whichever theme is picked
SNES = {"body": "#d4d4db", "panel": "#e4e4ea", "shell": "#b8b8c2", "edge": "#8a8a96",
        "ink": "#2c2c35", "dpad": "#3d3d47", "purple": "#5a4fa6", "lav": "#b6b1e4",
        "red": "#cf3030", "yellow": "#efb425", "blue": "#2f5fb5", "green": "#2e9a4c",
        "field": "#f3f3f6",
        # worked out by hand for the original look
        "muted": "#5d5d6a", "tab_hover": "#cbc7ef", "btn_text": "#ececf2", "btn_border": "#22222a",
        "btn_hover": "#50505c", "disabled_bg": "#a4a4ae", "disabled_text": "#dcdce2",
        "red_dark": "#8a1c1c", "red_hover": "#e04040", "yellow_dark": "#a77808", "yellow_hover": "#f7c64a",
        "blue_dark": "#1c3a73", "blue_hover": "#3e70c9", "green_dark": "#1b6131", "green_hover": "#39ad5b",
        "card_body": "#d9d9e0", "row_line": "#c3c3cc", "placeholder": "#6e6e7a"}
# Colour schemes inspired by classic consoles (colours only: no logos or fonts of theirs).
THEMES = {
    "snes": ("Super Nintendo", SNES),
    "nes": ("NES", dict(
        body="#c9c7c2", panel="#dcdad6", shell="#a8a6a1", edge="#5c5b58", ink="#1e1e1f", dpad="#262627",
        purple="#b81f2a", lav="#dcb3b5", field="#f5f4f2",
        red="#c8202a", yellow="#e2b324", blue="#3a5bb3", green="#36964a")),
    "n64": ("Nintendo 64", dict(
        body="#c7c7cb", panel="#dbdbde", shell="#a6a6ac", edge="#76767e", ink="#24242a", dpad="#38383f",
        purple="#2350b8", lav="#b4c3ea", field="#f2f2f4",
        red="#d42a2a", yellow="#f4c21e", blue="#2a5bd7", green="#2f9e44")),
    "gamecube": ("GameCube", dict(
        body="#3a3474", panel="#4a4390", shell="#29245a", edge="#17143a", ink="#eeedfb", dpad="#1d1946",
        purple="#8b80e6", lav="#5a52a8", field="#2a2560",
        red="#d8342c", yellow="#f2c230", blue="#6f68c9", green="#22a85a", on_yellow="#2a2540")),
    "switch": ("Switch", dict(
        body="#2a2c2f", panel="#35383c", shell="#1e2023", edge="#4e5258", ink="#ededee", dpad="#17181a",
        purple="#0aa3d6", lav="#3e4146", field="#1b1c1f",
        red="#ff3c28", yellow="#f2c12e", blue="#0a9fd0", green="#3fae4f", on_yellow="#1b1c1f",
        bottom_accent="#ff3c28")),
    "genesis": ("Genesis", dict(
        body="#1e1e21", panel="#2b2b2f", shell="#141416", edge="#4a4a52", ink="#e8e8ea", dpad="#0c0c0d",
        purple="#d4232b", lav="#3b3b41", field="#121214",
        red="#d4232b", yellow="#e8b923", blue="#2c6fd1", green="#3fae4f", on_yellow="#1e1e21")),
    "playstation": ("PlayStation", dict(
        body="#d0cfcb", panel="#e3e2de", shell="#b2b1ac", edge="#86857f", ink="#2a2a2c", dpad="#4a4a4e",
        purple="#4b4f96", lav="#c3c5e0", field="#f5f5f3",
        red="#e0525a", yellow="#d36fb4", blue="#5f86d3", green="#36ad86", on_yellow="#ffffff")),
    "xbox": ("Xbox", dict(
        body="#141714", panel="#1d221d", shell="#0d0f0d", edge="#3c4a3b", ink="#e3eee2", dpad="#090a09",
        purple="#4f9a2a", lav="#2b392a", field="#0e110e",
        red="#e03a3a", yellow="#f2c12e", blue="#2f6fd6", green="#5dbb46", on_yellow="#141714")),
    "atari": ("Atari 2600", dict(
        body="#1d1b19", panel="#29251f", shell="#121110", edge="#5b4a38", ink="#f0e7da", dpad="#0c0b0a",
        purple="#9a6330", lav="#3b3229", field="#14120f",
        red="#d0312d", yellow="#e8862a", blue="#3d6fb0", green="#5c9a3c", on_yellow="#1d1b19")),
}
DEFAULT_THEME = "snes"

# The coloured buttons keep the Super Nintendo theme's colours in every theme. A face's name is
# its colour: face(btn, "green")...; "purple" is for Update / Update all, "green" for Download.
BUTTONS = {"red": SNES["red"], "yellow": SNES["yellow"], "blue": SNES["blue"],
           "green": SNES["green"], "purple": SNES["purple"]}


def _rgb(h):
    h = h.lstrip("#")
    return [int(h[i:i + 2], 16) for i in (0, 2, 4)]


def mix(a, b, t):
    """Colour a blended with b; t is b's share (0..1)."""
    return "#" + "".join(f"{round(x * (1 - t) + y * t):02x}" for x, y in zip(_rgb(a), _rgb(b)))


def build_theme(base):
    """A full colour set from a theme's main colours: missing ones are derived."""
    c = dict(base)
    d = {"muted": mix(c["ink"], c["body"], 0.42), "tab_hover": mix(c["lav"], c["purple"], 0.3),
         "btn_text": "#ececf2", "btn_border": mix(c["dpad"], "#000000", 0.5),
         "btn_hover": mix(c["dpad"], "#ffffff", 0.15), "disabled_bg": mix(c["body"], c["edge"], 0.5),
         "disabled_text": mix(c["body"], c["ink"], 0.25), "card_body": mix(c["panel"], c["shell"], 0.35),
         "row_line": mix(c["panel"], c["edge"], 0.45), "placeholder": mix(c["ink"], c["field"], 0.45),
         "log_bg": "#26262e", "log_text": "#c9f2c9", "on_yellow": c["ink"]}
    for k in ("red", "yellow", "blue", "green"):
        d[f"{k}_dark"] = mix(c[k], "#000000", 0.4)
        d[f"{k}_hover"] = mix(c[k], "#ffffff", 0.18)
    for k, v in d.items():
        c.setdefault(k, v)
    for k, v in BUTTONS.items():
        c[f"face_{k}"] = v
        c[f"face_{k}_dark"] = SNES.get(f"{k}_dark", mix(v, "#000000", 0.35))
        c[f"face_{k}_hover"] = SNES.get(f"{k}_hover", mix(v, "#ffffff", 0.15))
    c["face_on_yellow"] = SNES["ink"]
    c.setdefault("bottom_accent", c["purple"])
    c.setdefault("bottom_hover", mix(c["lav"], c["bottom_accent"], 0.3) if "bottom_accent" in base
                 else c["tab_hover"])
    return c


C = {}               # the current theme's colours (filled by apply_theme)
CURRENT_THEME = DEFAULT_THEME
OS_COLORS = {}       # badge colour per operating system
FACE_COLORS = []     # letter-tile colours for emulators without an icon


def apply_theme(key):
    """Switch every colour to theme `key` (unknown names fall back to the default). Must run
    before the window is built: widgets take their colours when they're created."""
    global CURRENT_THEME
    key = key if key in THEMES else DEFAULT_THEME
    CURRENT_THEME = key
    C.clear()
    C.update(build_theme(THEMES[key][1]))
    OS_COLORS.clear()
    OS_COLORS.update({"Windows": C["blue"], "Linux": C["yellow"], "macOS": C["purple"],
                      "Android": C["green"], "iOS": C["red"], "Other": C["edge"]})
    FACE_COLORS[:] = [C["red"], C["yellow"], C["blue"], C["green"], C["purple"]]
    return key


apply_theme(DEFAULT_THEME)


def pick_font():
    fams = set(QFontDatabase.families())
    pixel = next((f for f in ("Press Start 2P", "VT323", "Silkscreen", "Pixelify Sans") if f in fams), None)
    mono = next((f for f in ("DejaVu Sans Mono", "Liberation Mono", "Noto Sans Mono", "Monospace") if f in fams),
                "Monospace")
    return pixel or mono, mono


def make_arrows():
    """Small arrow images for spin boxes and drop-downs (a styled QSpinBox / QComboBox
    loses Qt's default arrows, so they're drawn here). Returns {name: path}."""
    out = {}
    d = _config.CACHE_DIR / "ui"
    try:
        d.mkdir(parents=True, exist_ok=True)
    except OSError:
        return out
    for name, pts in (("up", [(2, 11), (8, 4), (14, 11)]), ("down", [(2, 5), (8, 12), (14, 5)])):
        for state, col in (("", C["ink"]), ("_off", C["edge"])):
            img = QImage(16, 16, QImage.Format_ARGB32)
            img.fill(Qt.transparent)
            p = QPainter(img)
            p.setRenderHint(QPainter.Antialiasing)
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(col))
            p.drawPolygon([QPointF(x, y) for x, y in pts])
            p.end()
            path = d / f"{name}{state}_{CURRENT_THEME}.png"     # per theme: Qt caches by name
            img.save(str(path))
            out[name + state] = path.as_posix()
    return out


def stylesheet(head, body):
    """The app's Qt stylesheet for the current theme's colours (C): how every kind of widget looks.
    head / body are the font families for titles and for everything else."""
    c = C
    a = make_arrows()
    arrows = ""
    if a:
        arrows = f"""
    QSpinBox {{ padding-right: 26px; padding-left: 8px; }}
    QSpinBox::up-button, QSpinBox::down-button {{ subcontrol-origin: border; width: 24px;
        background: {c['shell']}; border-left: 2px solid {c['edge']}; }}
    QSpinBox::up-button {{ subcontrol-position: top right; border-top-right-radius: 4px;
        border-bottom: 1px solid {c['edge']}; }}
    QSpinBox::down-button {{ subcontrol-position: bottom right; border-bottom-right-radius: 4px; }}
    QSpinBox::up-button:hover, QSpinBox::down-button:hover {{ background: {c['lav']}; }}
    QSpinBox::up-button:pressed, QSpinBox::down-button:pressed {{ background: {c['purple']}; }}
    QSpinBox::up-arrow {{ image: url({a['up']}); width: 10px; height: 10px; }}
    QSpinBox::down-arrow {{ image: url({a['down']}); width: 10px; height: 10px; }}
    QSpinBox::up-arrow:disabled, QSpinBox::up-arrow:off {{ image: url({a['up_off']}); }}
    QSpinBox::down-arrow:disabled, QSpinBox::down-arrow:off {{ image: url({a['down_off']}); }}
    QComboBox {{ padding-right: 28px; }}
    QComboBox::drop-down {{ subcontrol-origin: padding; subcontrol-position: top right; width: 24px;
        background: {c['shell']}; border-left: 2px solid {c['edge']};
        border-top-right-radius: 4px; border-bottom-right-radius: 4px; }}
    QComboBox::drop-down:hover {{ background: {c['lav']}; }}
    QComboBox::down-arrow {{ image: url({a['down']}); width: 10px; height: 10px; }}
    """
    return f"""
    * {{ font-family: "{body}"; font-size: 10pt; color: {c['ink']}; }}
    QMainWindow, QDialog, #page, #listInner, QStackedWidget {{ background: {c['body']}; }}
    QLabel, QCheckBox, QRadioButton {{ background: transparent; }}
    #title {{ font-family: "{head}"; font-size: 15pt; font-weight: bold; }}
    #h2 {{ font-family: "{head}"; font-size: 11pt; font-weight: bold; color: {c['purple']}; }}
    #muted {{ color: {c['muted']}; font-size: 9pt; }}
    #emuName {{ font-family: "{head}"; font-size: 11pt; font-weight: bold; }}
    QTabWidget::pane {{ border: 3px solid {c['edge']}; background: {c['body']}; top: -3px; }}
    QTabBar::tab {{ background: {c['lav']}; border: 3px solid {c['purple']}; border-bottom: none;
                    padding: 7px 18px; margin-right: 5px; font-family: "{head}"; font-weight: bold;
                    border-top-left-radius: 10px; border-top-right-radius: 10px; }}
    QTabBar::tab:selected {{ background: {c['purple']}; color: white; }}
    QTabBar::tab:hover:!selected {{ background: {c['tab_hover']}; }}
    QTabWidget#bottom QTabBar::tab {{ border-color: {c['bottom_accent']}; }}
    QTabWidget#bottom QTabBar::tab:selected {{ background: {c['bottom_accent']}; }}
    QTabWidget#bottom QTabBar::tab:hover:!selected {{ background: {c['bottom_hover']}; }}
    QPushButton {{ background: {c['dpad']}; color: {c['btn_text']}; border: 2px solid {c['btn_border']};
                   border-bottom: 4px solid {c['btn_border']}; border-radius: 11px; padding: 5px 13px;
                   font-weight: bold; }}
    QPushButton:hover {{ background: {c['btn_hover']}; }}
    QPushButton:pressed {{ border-bottom-width: 2px; padding-top: 7px; }}
    QPushButton:disabled {{ background: {c['disabled_bg']}; color: {c['disabled_text']}; border-color: {c['edge']}; }}
    QPushButton[face="red"] {{ background: {c['face_red']}; border-color: {c['face_red_dark']}; color: white; }}
    QPushButton[face="red"]:hover {{ background: {c['face_red_hover']}; }}
    QPushButton[face="yellow"] {{ background: {c['face_yellow']}; border-color: {c['face_yellow_dark']}; color: {c['face_on_yellow']}; }}
    QPushButton[face="yellow"]:hover {{ background: {c['face_yellow_hover']}; }}
    QPushButton[face="blue"] {{ background: {c['face_blue']}; border-color: {c['face_blue_dark']}; color: white; }}
    QPushButton[face="blue"]:hover {{ background: {c['face_blue_hover']}; }}
    QPushButton[face="green"] {{ background: {c['face_green']}; border-color: {c['face_green_dark']}; color: white; }}
    QPushButton[face="green"]:hover {{ background: {c['face_green_hover']}; }}
    QPushButton[face="purple"] {{ background: {c['face_purple']}; border-color: {c['face_purple_dark']}; color: white; }}
    QPushButton[face="purple"]:hover {{ background: {c['face_purple_hover']}; }}
    QPushButton[flat="true"] {{ background: {c['shell']}; color: {c['ink']}; border-color: {c['edge']}; }}
    QPushButton[flat="true"]:hover {{ background: {c['lav']}; }}
    QPushButton[flat="true"]:checked {{ background: {c['purple']}; color: white; border-color: {c['purple']}; }}
    QPushButton[danger="true"] {{ background: transparent; color: {c['face_red']}; border-color: {c['face_red']}; }}
    QPushButton[danger="true"]:hover {{ background: {c['face_red']}; color: white; }}
    QPushButton[danger="true"]:disabled {{ color: {c['disabled_text']}; border-color: {c['edge']}; }}
    QPushButton[small="true"] {{ padding: 2px 10px; font-size: 9pt; border-radius: 8px;
                                border-bottom-width: 3px; }}
    QPushButton[small="true"]:pressed {{ border-bottom-width: 1px; padding-top: 4px; }}
    QLineEdit, QSpinBox, QComboBox, QPlainTextEdit, QTableWidget, QTextBrowser {{
        background: {c['field']}; border: 2px solid {c['edge']}; border-radius: 6px; padding: 4px;
        selection-background-color: {c['purple']}; selection-color: white; }}
    QLineEdit:focus, QSpinBox:focus, QComboBox:focus, QPlainTextEdit:focus {{ border-color: {c['purple']}; }}
    QComboBox QAbstractItemView {{ background: {c['field']}; selection-background-color: {c['purple']}; }}
    QPlainTextEdit#log {{ font-family: "{body}"; font-size: 9pt; background: {c['log_bg']}; color: {c['log_text']};
                          border-color: {c['dpad']}; }}
    QCheckBox::indicator, QRadioButton::indicator {{ width: 14px; height: 14px; border: 2px solid {c['ink']};
                          background: {c['field']}; }}
    QRadioButton::indicator {{ border-radius: 9px; }}
    QCheckBox::indicator:checked, QRadioButton::indicator:checked {{ background: {c['purple']}; }}
    QTableWidget::indicator {{ width: 12px; height: 12px; border: 2px solid {c['ink']}; background: {c['field']}; }}
    QTableWidget::indicator:checked {{ background: {c['purple']}; }}
    #card {{ background: {c['panel']}; border: 3px solid {c['shell']}; border-radius: 14px; }}
    #card[open="true"] {{ border-color: {c['purple']}; }}
    #cardBody {{ background: {c['card_body']}; border-top: 2px dashed {c['edge']};
                 border-bottom-left-radius: 11px; border-bottom-right-radius: 11px; }}
    #assetRow {{ background: transparent; border-bottom: 1px solid {c['row_line']}; }}
    #section {{ background: {c['panel']}; border: 3px solid {c['shell']}; border-radius: 14px; }}
    #jobRow {{ background: {c['panel']}; border: 2px solid {c['shell']}; border-radius: 8px; }}
    QProgressBar {{ border: 2px solid {c['ink']}; border-radius: 3px; background: {c['field']};
                    min-height: 14px; max-height: 14px; text-align: center; font-size: 8pt; }}
    QProgressBar::chunk {{ background: {c['green']}; width: 7px; margin: 1px; }}
    QScrollBar:vertical {{ background: {c['shell']}; width: 14px; margin: 0; }}
    QScrollBar::handle:vertical {{ background: {c['purple']}; min-height: 30px; border-radius: 4px; margin: 2px; }}
    QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ height: 0; }}
    QScrollBar:horizontal {{ background: {c['shell']}; height: 14px; }}
    QScrollBar::handle:horizontal {{ background: {c['purple']}; min-width: 30px; border-radius: 4px; margin: 2px; }}
    QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {{ width: 0; }}
    QSplitter::handle {{ background: {c['shell']}; height: 6px; }}
    QStatusBar {{ background: {c['shell']}; border-top: 3px solid {c['edge']}; }}
    QToolTip {{ background: {c['dpad']}; color: {c['btn_text']}; border: 2px solid {c['purple']}; padding: 4px; }}
    QHeaderView::section {{ background: {c['shell']}; border: none; padding: 4px; font-weight: bold; }}
    """ + arrows


def light_palette():
    """The app's light colours as a full palette. The stylesheet only styles the app's own
    widgets; anything else (e.g. KDE's or Qt's file dialog, which run inside the app) would
    otherwise take its backgrounds from the system colour scheme, and a dark scheme gives
    dark text on black."""
    from PySide6.QtGui import QPalette
    c, R = C, QPalette.ColorRole
    pal = QPalette()
    for role, col in ((R.Window, c["body"]), (R.WindowText, c["ink"]), (R.Base, c["field"]),
                      (R.AlternateBase, c["panel"]), (R.Text, c["ink"]), (R.Button, c["shell"]),
                      (R.ButtonText, c["ink"]), (R.Highlight, c["purple"]), (R.HighlightedText, "#ffffff"),
                      (R.ToolTipBase, c["dpad"]), (R.ToolTipText, c["btn_text"]), (R.PlaceholderText, c["placeholder"]),
                      (R.Link, c["blue"]), (R.BrightText, "#ffffff"), (R.Light, "#ffffff"),
                      (R.Midlight, c["panel"]), (R.Mid, c["edge"]), (R.Dark, c["edge"]), (R.Shadow, c["dpad"])):
        pal.setColor(role, QColor(col))
    for role in (R.WindowText, R.Text, R.ButtonText):
        pal.setColor(QPalette.ColorGroup.Disabled, role, QColor(c["edge"]))
    return pal


def face(btn, which):
    """A coloured button: which is a colour from BUTTONS."""
    assert which in BUTTONS, which
    btn.setProperty("face", which)
    return btn


def small(btn):
    """A compact button for rows inside a card."""
    btn.setProperty("small", "true")
    return btn


def flat(btn):
    btn.setProperty("flat", "true")
    return btn


def repolish(w):
    w.style().unpolish(w)
    w.style().polish(w)


def chip(text, color, fg="white"):
    lab = QLabel(text)
    lab.setStyleSheet(f"background:{color}; color:{fg}; border-radius:8px; padding:2px 8px;"
                      f" font-weight:bold; font-size:8pt;")
    lab.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
    return lab


def letter_icon(name, size=44):
    """A round coloured tile with the entry's first letter - used until (or instead of) a
    downloaded icon. The colour is picked from the name, so it stays the same."""
    pm = QPixmap(size, size)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    color = QColor(FACE_COLORS[sum(map(ord, name)) % len(FACE_COLORS)])
    p.setBrush(color)
    p.setPen(QPen(color.darker(150), 3))
    p.drawEllipse(QRectF(2, 2, size - 4, size - 4))
    p.setPen(QColor("white") if color != QColor(C["yellow"]) else QColor(C["on_yellow"]))
    f = QFont()
    f.setBold(True)
    f.setPixelSize(int(size * 0.42))
    p.setFont(f)
    p.drawText(QRectF(0, 0, size, size), Qt.AlignCenter, (name[:1] or "?").upper())
    p.end()
    return pm


def largest_frame(data):
    """The image in `data`; for .ico files with several sizes, the largest one."""
    from PySide6.QtCore import QBuffer, QByteArray
    buf = QBuffer()
    buf.setData(QByteArray(data))
    buf.open(QBuffer.ReadOnly)
    reader = QImageReader(buf)
    best = QImage()
    for i in range(max(1, reader.imageCount())):
        if i:
            reader.jumpToImage(i)
        img = reader.read()
        if not img.isNull() and img.width() * img.height() > best.width() * best.height():
            best = img
    return best if not best.isNull() else QImage.fromData(data)


# Your own icons (right-click an entry > Use my own icon...). Cards show icons at 44 x 44
# (88 x 88 pixels on a high-resolution screen), so a square image of OWN_ICON_SIZE is plenty;
# below OWN_ICON_MIN it looks blurry on such screens. The app saves them square, as PNG, at
# most OWN_ICON_SIZE, in <settings folder>/icons/<kind>_<key>.png.
OWN_ICON_SIZE, OWN_ICON_MIN = 256, 88
OWN_ICON_HELP = (f"A square image works best: {OWN_ICON_SIZE} x {OWN_ICON_SIZE} pixels is ideal, "
                 f"at least {OWN_ICON_MIN} x {OWN_ICON_MIN}. PNG with a transparent background looks "
                 f"best; JPG, ICO, BMP, GIF and WebP work too. Other shapes get transparent edges.")


def own_icon_path(entry):
    """Where an entry's own icon is kept (it always wins over downloaded ones)."""
    return _config.USER_ICON_DIR / (re.sub(r"[^\w.-]", "_", entry.id) + ".png")


def image_patterns():
    """File patterns for the image types this Qt build can read (bundled builds may have fewer)."""
    have = {bytes(f).decode().lower() for f in QImageReader.supportedImageFormats()}
    return [f"*.{ext}" for ext in ("png", "jpg", "jpeg", "ico", "bmp", "gif", "webp", "svg") if ext in have]


def make_own_icon(data):
    """Image data -> (PNG bytes, square, at most OWN_ICON_SIZE; too_small). Raises ValueError
    if it isn't an image Qt can read."""
    img = largest_frame(data)
    if img.isNull():
        raise ValueError("it isn't an image Emu Tracker can read")
    too_small = min(img.width(), img.height()) < OWN_ICON_MIN
    if max(img.width(), img.height()) > OWN_ICON_SIZE:
        img = img.scaled(OWN_ICON_SIZE, OWN_ICON_SIZE, Qt.KeepAspectRatio, Qt.SmoothTransformation)
    side = max(img.width(), img.height())
    out = QImage(side, side, QImage.Format_ARGB32)
    out.fill(Qt.transparent)
    p = QPainter(out)
    p.drawImage((side - img.width()) // 2, (side - img.height()) // 2, img)
    p.end()
    from PySide6.QtCore import QBuffer, QByteArray, QIODevice
    raw = QByteArray()
    buf = QBuffer(raw)
    buf.open(QIODevice.WriteOnly)
    out.save(buf, "PNG")
    buf.close()
    return bytes(raw), too_small


def scaled_icon(data, size=44):
    """An icon's image data as a square pixmap of the given size, centred and smoothly scaled
    (None if the data isn't an image)."""
    img = largest_frame(data)
    if img.isNull():
        return None
    pm = QPixmap.fromImage(img).scaled(size, size, Qt.KeepAspectRatio, Qt.SmoothTransformation)
    out = QPixmap(size, size)
    out.fill(Qt.transparent)
    p = QPainter(out)
    p.setRenderHint(QPainter.Antialiasing)
    p.drawPixmap((size - pm.width()) // 2, (size - pm.height()) // 2, pm)
    p.end()
    return out


TITLE_FONT = "assets/fonts/RussoOne-Regular.ttf"   # SIL Open Font License, see assets/fonts/OFL.txt


def load_title_font(fallback):
    """The banner title's font (Russo One, bundled), or `fallback` if it can't be loaded."""
    path = _base.resource("fonts/RussoOne-Regular.ttf")
    if path:
        families = QFontDatabase.applicationFontFamilies(QFontDatabase.addApplicationFont(str(path)))
        if families:
            f = QFont(families[0])
            f.setItalic(True)                    # slanted, like the lettering on the console
            return f
    f = QFont(fallback)
    f.setBold(True)
    return f


TRIVIA_EVERY = 10_000                               # ms between trivia facts in the banner


def load_trivia():
    """Facts from assets/trivia.txt (one per line; # lines are comments), shuffled."""
    import random
    path = _base.resource("trivia.txt")
    try:
        lines = path.read_text(encoding="utf-8").splitlines() if path else []
    except OSError:
        lines = []
    facts = [l.strip() for l in lines if l.strip() and not l.lstrip().startswith("#")]
    random.shuffle(facts)
    return facts


class Banner(QWidget):
    """Top strip: the logo, the title and (optionally) retro trivia that changes every
    10 seconds. Click the trivia for the next fact; hovering pauses it."""

    def __init__(self, head_font, show_trivia=True):
        super().__init__()
        self.head_font = head_font
        self.title_font = load_title_font(head_font)
        self.setFixedHeight(78)
        path = _base.resource("emutracker.png")
        self.logo = QPixmap(str(path)) if path else QPixmap()
        self.facts, self.index, self.alpha = load_trivia(), 0, 1.0
        self.trivia_rect = QRectF()
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.next_fact)
        self.fade = QVariantAnimation(self)
        self.fade.setDuration(350)
        self.fade.valueChanged.connect(self._fade_step)
        self.fade.finished.connect(self._fade_done)
        self._fading_out = False
        self.setMouseTracking(True)
        self.set_trivia(show_trivia)

    # -- trivia --
    def set_trivia(self, on):
        self.show_trivia = bool(on) and bool(self.facts)
        if self.show_trivia:
            self.timer.start(TRIVIA_EVERY)
        else:
            self.timer.stop()
        self.update()

    def next_fact(self):
        if not self.show_trivia or self.fade.state() == QVariantAnimation.Running:
            return
        self._fading_out = True
        self.fade.setStartValue(1.0)
        self.fade.setEndValue(0.0)
        self.fade.start()

    def _fade_step(self, value):
        self.alpha = float(value)
        self.update()

    def _fade_done(self):
        if self._fading_out:                     # swap the text, then fade back in
            self._fading_out = False
            self.index = (self.index + 1) % len(self.facts)
            if self.index == 0:                  # all shown: a new order, no repeats until then
                import random
                random.shuffle(self.facts)
            self.fade.setStartValue(0.0)
            self.fade.setEndValue(1.0)
            self.fade.start()

    def mousePressEvent(self, ev):
        if self.show_trivia and self.trivia_rect.contains(ev.position()):
            self.timer.start(TRIVIA_EVERY)       # a full 10 s for the fact you skipped to
            self.next_fact()

    def mouseMoveEvent(self, ev):
        over = self.show_trivia and self.trivia_rect.contains(ev.position())
        self.setCursor(Qt.PointingHandCursor if over else Qt.ArrowCursor)
        self.setToolTip("Click for another fact" if over else "")

    def enterEvent(self, ev):
        if self.show_trivia:
            self.timer.stop()                    # pause while you read
        super().enterEvent(ev)

    def leaveEvent(self, ev):
        if self.show_trivia:
            self.timer.start(TRIVIA_EVERY)
        super().leaveEvent(ev)

    def paintEvent(self, _):
        """Draw the banner: logo, EMU TRACKER title, subtitle and (if on) the trivia line."""
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        w, h = self.width(), self.height()
        p.fillRect(0, 0, w, h, QColor(C["shell"]))
        p.fillRect(0, h - 5, w, 5, QColor(C["edge"]))
        x = 18
        if not self.logo.isNull():
            side = h - 18
            p.setRenderHint(QPainter.SmoothPixmapTransform)
            p.drawPixmap(QRectF(16, 6, side, side).toRect(),
                         self.logo.scaled(side * 2, side * 2, Qt.KeepAspectRatio, Qt.SmoothTransformation))
            x = 16 + side + 14
        f = QFont(self.title_font)
        f.setPixelSize(30)
        p.setFont(f)
        p.setPen(QColor(C["ink"]))
        p.drawText(QRectF(x, 0, w, h - 18), Qt.AlignVCenter | Qt.AlignLeft, "EMU TRACKER")
        title_end = x + p.fontMetrics().horizontalAdvance("EMU TRACKER")
        f = QFont(self.head_font)
        f.setPixelSize(11)
        p.setFont(f)
        p.setPen(QColor(C["muted"]))
        p.drawText(QRectF(x + 2, 46, w, 22), Qt.AlignLeft, "SUPER EMULATOR DOWNLOAD SYSTEM")
        sub_end = x + 2 + p.fontMetrics().horizontalAdvance("SUPER EMULATOR DOWNLOAD SYSTEM")

        # trivia, right of the title
        left, right = max(title_end, sub_end) + 34, w - 22
        self.trivia_rect = QRectF()
        if self.show_trivia and right - left >= 260:
            self.trivia_rect = QRectF(left - 14, 6, right - left + 14, h - 16)
            p.setPen(QPen(QColor(C["edge"]), 2))
            p.drawLine(int(left - 14), 14, int(left - 14), h - 18)
            head = QColor(C["purple"])
            head.setAlphaF(self.alpha)
            f = QFont(self.title_font)
            f.setPixelSize(11)
            p.setFont(f)
            p.setPen(head)
            p.drawText(QRectF(left, 9, right - left, 16), Qt.AlignLeft | Qt.AlignVCenter, "DID YOU KNOW?")
            ink = QColor(C["ink"])
            ink.setAlphaF(self.alpha)
            f = QFont(self.head_font)
            f.setPixelSize(12)
            p.setFont(f)
            p.setPen(ink)
            p.drawText(QRectF(left, 27, right - left, h - 35), Qt.AlignLeft | Qt.AlignTop | Qt.TextWordWrap,
                       self.facts[self.index])
        p.end()


class StatusBar(QStatusBar):
    """The bottom bar: notices first, far left (e.g. "New version"; add_notice), then the
    passing messages, then the permanent part (token, folder) on the right. Qt's own bar shows
    a message over anything on its left, so messages here go into a label of their own
    (showMessage / currentMessage / clearMessage work as before) and a notice stays in view."""

    def __init__(self):
        super().__init__()
        box = QWidget()
        self.row = QHBoxLayout(box)
        self.row.setContentsMargins(0, 0, 0, 0)
        self.row.setSpacing(8)
        self.message = QLabel()
        self.message.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)   # a long one is cut, not widening the window
        self.row.addWidget(self.message, 1)
        self.addPermanentWidget(box, 1)
        self._clear = QTimer(self)
        self._clear.setSingleShot(True)
        self._clear.timeout.connect(self.clearMessage)

    def add_notice(self, widget):
        self.row.insertWidget(self.row.indexOf(self.message), widget)

    def showMessage(self, text, timeout=0):
        self.message.setText(text)
        self.message.setToolTip(text)
        self._clear.stop()
        if timeout:
            self._clear.start(timeout)

    def currentMessage(self):
        return self.message.text()

    def clearMessage(self):
        self.message.setText("")
        self.message.setToolTip("")


def clear_layout(lay):
    while lay.count():
        item = lay.takeAt(0)
        w = item.widget()
        if w:
            w.hide()
            w.setParent(None)
            w.deleteLater()
        elif item.layout():
            clear_layout(item.layout())


from . import base as _base, config as _config  # noqa: E402,F401  (used inside functions; imported last)
