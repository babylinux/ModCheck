"""Fantasy-tech desktop interface for Mod Check.

The server scanning, update, install, backup and control logic remains in
modcheck.py and minecraft.py. This module is the presentation layer.
"""
import base64
import hashlib
import json
import os
import sys
import threading
import urllib.request
import webbrowser
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from PySide6.QtCore import QObject, QPointF, QRect, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QIcon, QImage, QKeySequence, QShortcut, QPainter, QPixmap, QLinearGradient, QPainterPath, QPen, QRadialGradient
from PySide6.QtWidgets import (
    QAbstractItemView, QApplication, QFrame, QGraphicsDropShadowEffect,
    QHBoxLayout, QHeaderView, QLabel, QLineEdit, QMessageBox, QPlainTextEdit,
    QProgressBar, QPushButton, QStackedWidget, QStyledItemDelegate, QStyle, QStyleOptionViewItem,
    QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget, QSizePolicy
)

import homestead
import local
import setup_dialog
import update
import minecraft
import modcheck

HERE = Path(__file__).resolve().parent
ASSETS = HERE / "assets"
MUTED = "#91A6D0"
CYAN = "#43DFFF"
GREEN = "#52E99A"
RED = "#FF668F"
GOLD = "#FFD36B"
VIOLET = "#B58CFF"
TEXT = "#F2F5FF"
ID, GROUP = Qt.UserRole, Qt.UserRole + 1

GROUPS = (
    ("failed", "Failed to start", True),
    ("updates", "Updates available", True),
    ("other", "Not checked automatically", True),
    ("current", "Up to date", True),
)
COLOURS = {"failed": RED, "updates": GOLD, "other": VIOLET, "current": GREEN}

STYLE = r"""
* { font-family: 'Inter', 'Noto Sans', 'DejaVu Sans', sans-serif; }
QWidget { background: #080E25; color: #F2F5FF; font-size: 13px; }
QLabel { background: transparent; }
#brandName { font-size: 19px; font-weight: 900; letter-spacing: 2px; }
#brandSub { color: #5EDFFF; font-size: 10px; font-weight: 800; letter-spacing: 2px; }
#sectionLabel { color: #8098C9; font-size: 10px; font-weight: 900; letter-spacing: 2px; padding: 8px 14px 4px; }
#nav { background: transparent; border: 1px solid transparent; border-left: 3px solid transparent;
       border-radius: 10px; text-align: left; padding: 12px 12px; color: #DDE7FF; font-weight: 600; }
#nav:hover { background: #121F43; border-color: #263F79; }
#nav:checked { background: #142A54; border: 1px solid #2868A9; border-left: 3px solid #43DFFF; color: #63E5FF; }
#navTitle { font-size: 13px; font-weight: 700; color: #DDE7FF; }
#navBadge { color: #E9F0FF; border: 1px solid #3C5C99; border-radius: 13px; background: #0D1838;
            font-size: 12px; font-weight: 800; padding: 0 6px; }
#navGroup { text-align: left; background: #111B40; border: none; border-left: 3px solid #43DFFF;
            border-radius: 6px; padding: 7px 10px; font-size: 14px; font-weight: 800; }
#navTool { text-align: left; background: transparent; border: 1px solid transparent; padding: 6px 12px;
           font-weight: 600; }
#navTool:hover { background: #121F43; border-color: #263F79; }
#hero { border: 1px solid #286BC1; border-radius: 18px; background-color: #142A55; }
#heroOverlay { background: rgba(5, 12, 35, 150); border-radius: 15px; }
#eyebrow { color: #55DFFF; font-size: 10px; font-weight: 900; letter-spacing: 2px; }
#heroTitle { font-size: 29px; font-weight: 900; }
#heroMeta { color: #D7E4FF; font-size: 12px; }
#heroStatus { color: #64F0A4; font-size: 12px; font-weight: 800; }
#gameVersion { color: #FFFFFF; font-size: 13px; font-weight: 800; }
#card { background: qlineargradient(x1:0,y1:0,x2:1,y2:1,stop:0 #172B55,stop:1 #111B3D);
        border: 1px solid #294477; border-radius: 15px; }
#cardUpdates { border: 1px solid #226DA8; }
#cardFailed { border: 1px solid #763D70; }
#cardCurrent { border: 1px solid #267B68; }
#number { font-size: 29px; font-weight: 900; }
#metricTitle { color: #E9F0FF; font-size: 12px; font-weight: 800; }
#metricHint { color: #8EA5D0; font-size: 10px; }
QPushButton { background: #172A53; border: 1px solid #34558D; border-radius: 10px;
              padding: 9px 15px; color: #EAF1FF; font-weight: 700; }
QPushButton:hover { background: #203C70; border-color: #48DFFF; }
QPushButton:pressed { background: #102346; }
QPushButton:disabled { color: #63749D; background: #111A35; border-color: #202E50; }
QPushButton#primary { color: #06152A; border: 1px solid #68E9FF;
    background: qlineargradient(x1:0,y1:0,x2:1,y2:0,stop:0 #38DDF2,stop:1 #438BFF); }
QPushButton#primary:hover { background: #7CEBFF; }
QPushButton#stop { background: #381B3B; border-color: #87466D; color: #FF9BB5; }
QPushButton#stop:hover { background: #54233F; border-color: #FF668F; }
QPushButton#secondaryGlow { background: #20204D; border-color: #6651A8; }
QLineEdit { background: #0D1733; border: 1px solid #2C477A; border-radius: 10px;
            padding: 10px 13px; color: #F2F5FF; selection-background-color: #2366A0; }
QLineEdit:focus { border: 1px solid #43DFFF; }
QTreeWidget { background: #0B1532; alternate-background-color: #0E1A3A;
              border: 1px solid #294477; border-radius: 14px; padding: 7px;
              outline: 0; selection-background-color: #1C3C70; }
QTreeWidget::item { height: 32px; padding-left: 5px; }
QTreeWidget::item:hover { background: #162A52; }
QTreeWidget::item:selected { background: #1B3B70; color: #FFFFFF; }
QTreeWidget::indicator, QCheckBox::indicator { width: 15px; height: 15px; border: 1px solid #6382B5; border-radius: 4px; }
QTreeWidget::indicator:checked, QCheckBox::indicator:checked { background: #43DFFF; border-color: #43DFFF; }
QHeaderView::section { background: #14264B; color: #AFC6F2; border: none;
                        border-bottom: 1px solid #31558C; padding: 10px 8px; font-weight: 900; }
QPlainTextEdit { background: #070E23; border: 1px solid #263D6B; border-radius: 12px;
                 padding: 9px; color: #F2F6FF; font-size: 13px; font-weight: 600; selection-background-color: #235D94; }
QProgressBar { background: #142449; border: none; border-radius: 3px; max-height: 5px; }
QProgressBar::chunk { background: #43DFFF; border-radius: 3px; }
QScrollBar:vertical { background: #0A1430; width: 10px; margin: 3px; }
QScrollBar::handle:vertical { background: #31558E; border-radius: 5px; min-height: 28px; }
QScrollBar::add-line, QScrollBar::sub-line, QScrollBar::add-page, QScrollBar::sub-page { background: none; height: 0; }
"""


ICONS = Path.home() / ".cache/modcheck"


def cached_icon(url):
    """Local copy of a mod's picture, or "" if it cannot be had. Icons are only decoration."""
    if not url.startswith("https://"):
        return ""
    path = ICONS / hashlib.sha1(url.encode()).hexdigest()
    try:
        if not path.exists():
            ICONS.mkdir(parents=True, exist_ok=True)
            with urllib.request.urlopen(urllib.request.Request(url, headers=modcheck.AGENT), timeout=15) as r:
                path.write_bytes(r.read(2_000_000))
        return str(path)
    except (OSError, ValueError):
        return ""


def hytale_icon(mod_id):
    """CFWidget lists each project's picture; remember the address so it is asked only once."""
    note = ICONS / f"hytale-{mod_id}.url"
    try:
        if not note.exists():
            url = modcheck.get_json(f"https://api.cfwidget.com/{mod_id}").get("thumbnail") or ""
            ICONS.mkdir(parents=True, exist_ok=True)
            note.write_text(url)
        return cached_icon(note.read_text())
    except (modcheck.Problem, OSError, ValueError):
        return ""


def jar_icon(data):
    """The icon.png a mod carries inside its own file, as a local copy, or ""."""
    if not data:
        return ""
    raw = base64.b64decode(data)
    path = ICONS / (hashlib.sha1(raw).hexdigest() + ".png")
    ICONS.mkdir(parents=True, exist_ok=True)
    path.write_bytes(raw)
    return str(path)


def mod_downloads():
    """The mod files waiting in the download folders, to notice when that changes."""
    found = set()
    for folder in (modcheck.DOWNLOADS, modcheck.DOWNLOADS / modcheck.UPDATES):
        for path in [*folder.glob("*.jar"), *folder.glob("*.zip")]:
            try:
                info = path.stat()
            except OSError:  # renamed or removed while looking
                continue
            found.add((str(path), info.st_size, info.st_mtime_ns))
    return found


def load_hytale():
    state, rows = modcheck.check()
    ready = {c["row"]["key"]: c for c in modcheck.candidates(rows)}
    failed = modcheck.failed_mods(state["loglines"])
    items = []
    for r in rows:
        cand = ready.get(r["key"])
        wrong = r["result"] == "Wrong version"
        new = cand["version"] if cand else r["online"] if wrong or r["result"] == "Update" else ""
        group = "updates" if new else "current" if r["result"] == "Current" else "other"
        status = ("Wrong version" + (" (fix ready)" if cand else "") if wrong
                  else "Ready to install" if cand else "Download first" if new else r["result"])
        if r["key"] in failed:
            group, status = "failed", "Failed to start" + (" (fix ready)" if cand else "")
        items.append({"id": r["key"], "name": r["Name"], "have": r["Version"], "new": new,
                      "group": group, "status": status, "page": r["page"], "pick": cand, "pre": r["pre"]})
    known = modcheck.known_mods()
    with ThreadPoolExecutor(8) as pool:
        ids = [known.get(i["id"], {}).get("id") for i in items]
        for item in items:
            item["own"] = known.get(item["id"], {}).get("own", False)
        for item, path in zip(items, pool.map(lambda m: hytale_icon(m) if m else "", ids)):
            item["icon"] = path
    own_art = {m["key"]: jar_icon(m.get("icon")) for m in state["mods"]}
    for item in items:
        item["icon"] = own_art.get(item["id"]) or item["icon"]
    players = len(modcheck.players_online(state["loglines"])) if state["running"] == "yes" else 0
    return f"Hytale {state['server']}", state["running"], players, items, ""


def newest_homestead():
    """The release Update pack would install; empty if the download page cannot be read."""
    try:
        return homestead.newest_pack(homestead.fetch(homestead.PAGE).read().decode())[0]
    except (OSError, ValueError, modcheck.Problem):
        return ""


def backend(key):
    return local if key in local.INSTANCES else minecraft


def art_key(key):
    """An instance borrows the artwork of the server it plays on; others use the plain Minecraft art."""
    if key in local.INSTANCES:
        name = local.INSTANCES[key]["name"].lower().replace(" ", "")
        key = local.server_of(local.INSTANCES[key]) or ("homestead" if name.startswith("homestead") else None)
    if minecraft.SERVERS.get(key, {}).get("install"):
        key = "modded"  # every mod-install server shares this art
    return key if key and (ASSETS / f"nav_{key}.png").exists() else None


def load_minecraft(server):
    mine = server in local.INSTANCES
    state, rows, note = backend(server).check(server)
    install = mine or minecraft.SERVERS[server]["install"]
    items = []
    for r in rows:
        new = r["online"] if r["new"] else ""
        group = "updates" if new else "current" if r["result"] == "Current" else "other"
        status = "Information only" if new and not install else "Ready to install" if r["result"] == "Update" else r["result"]
        items.append({"id": r["file"], "name": r["name"], "have": r["version"], "new": new,
                      "group": group, "status": status, "page": r["page"],
                      "pick": r if install and r["result"] == "Update" else None})
    with ThreadPoolExecutor(8) as pool:
        for item, path in zip(items, pool.map(cached_icon, [r.get("icon", "") for r in rows])):
            item["icon"] = path
    return f"Minecraft {state['game']}", state["running"], len(state.get("players", ())), items, note, state["pack"], newest_homestead() if state["pack"] and not mine else ""


class StatusPill(QStyledItemDelegate):
    def paint(self, painter, option, index):
        group, text = index.data(GROUP), index.data(Qt.DisplayRole)
        if not group or not text:
            return super().paint(painter, option, index)
        row = QStyleOptionViewItem(option)
        self.initStyleOption(row, index)
        row.text = ""
        row.widget.style().drawControl(QStyle.CE_ItemViewItem, row, painter, row.widget)
        painter.save()
        painter.setRenderHint(QPainter.Antialiasing)
        colour = QColor(COLOURS.get(group, MUTED))
        width = min(option.fontMetrics.horizontalAdvance(text) + 24, option.rect.width() - 8)
        box = QRectF(option.rect.x() + 3, option.rect.center().y() - 10, width, 21)
        fill = QColor(colour)
        fill.setAlpha(35)
        painter.setPen(Qt.NoPen)
        painter.setBrush(fill)
        painter.drawPath(cut_shape(box, 6))
        painter.setPen(colour)
        painter.drawText(box, Qt.AlignCenter, option.fontMetrics.elidedText(text, Qt.ElideRight, int(width) - 12))
        painter.restore()


class ArtFrame(QFrame):
    """A lightweight artwork panel that scales/crops its image to the panel."""
    def __init__(self, image_path=None, parent=None):
        super().__init__(parent)
        self.art = QPixmap(str(image_path)) if image_path and Path(image_path).exists() else QPixmap()
        self.setAttribute(Qt.WA_StyledBackground, True)

    def set_image(self, image_path):
        """Swap the decorative artwork when the selected game profile changes."""
        path = Path(image_path) if image_path else None
        self.art = QPixmap(str(path)) if path and path.exists() else QPixmap()
        self.update()

    def paintEvent(self, event):
        painter = QPainter(self)  # no stylesheet frame: it would draw a second, mismatched outline
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setRenderHint(QPainter.SmoothPixmapTransform)
        rect = self.rect()
        edge = QRectF(rect).adjusted(0.5, 0.5, -0.5, -0.5)
        clip = cut_shape(edge, 13)
        painter.setClipPath(clip)
        if not self.art.isNull() and rect.width() and rect.height():
            scaled = self.art.scaled(rect.size(), Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation)
            x = max(0, (scaled.width() - rect.width()) // 2)
            y = max(0, (scaled.height() - rect.height()) // 4)  # keep heads in view
            painter.drawPixmap(rect, scaled, QRectF(x, y, rect.width(), rect.height()).toRect())
        else:
            gradient = QLinearGradient(0, 0, rect.width(), rect.height())
            gradient.setColorAt(0, QColor("#142C50"))
            gradient.setColorAt(0.55, QColor("#1D2855"))
            gradient.setColorAt(1, QColor("#351D59"))
            painter.fillRect(rect, gradient)
        wash = QLinearGradient(0, 0, rect.width(), 0)
        wash.setColorAt(0, QColor(4, 11, 31, 190))
        wash.setColorAt(0.43, QColor(4, 11, 31, 85))
        wash.setColorAt(1, QColor(4, 11, 31, 15))
        painter.fillRect(rect, wash)
        painter.setClipping(False)
        painter.setPen(QColor("#286BC1"))
        painter.setBrush(Qt.NoBrush)
        painter.drawPath(clip)
        painter.end()


class NavRow(QPushButton):
    """A sidebar server row: picture, name, running state, and a round update count."""
    def __init__(self, key, title):
        super().__init__()
        self.mine = key in local.INSTANCES
        self.setObjectName("nav")
        self.setCheckable(True)
        self.setAutoExclusive(True)
        self.setCursor(Qt.PointingHandCursor)
        self.setMinimumHeight(62)
        row = QHBoxLayout(self)
        row.setContentsMargins(10, 4, 10, 4)
        row.setSpacing(10)
        picture = make_label("")
        art = art_key(key)
        picture.setPixmap(QPixmap(str(ASSETS / (f"nav_{art}.png" if art else "mc_updates.png"))).scaled(46, 46, Qt.KeepAspectRatio, Qt.SmoothTransformation))
        text = QVBoxLayout()
        text.setSpacing(1)
        self.title = make_label(title, "navTitle")
        self.state = make_label("", "navState")
        text.addStretch(1)
        text.addWidget(self.title)
        text.addWidget(self.state)
        text.addStretch(1)
        self.badge = make_label("", "navBadge")
        self.badge.setAlignment(Qt.AlignCenter)
        self.badge.setFixedHeight(26)
        self.badge.setMinimumWidth(34)
        row.addWidget(picture)
        row.addLayout(text, 1)
        row.addWidget(self.badge)
        for child in (picture, self.title, self.state, self.badge):
            child.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.running = None
        self.badge.hide()
        self.state.hide()
        self.toggled.connect(lambda _: self.show_state(self.running))

    def show_state(self, running):
        self.running = running
        if self.mine:  # a game on this computer is open or closed, not running or stopped
            text, colour = ("● Game open", GREEN) if running == "yes" else ("● Game closed", GOLD)
        else:
          text, colour = {"yes": ("● Running", GREEN), "no": ("● Stopped", RED)}.get(running, ("● Unknown", GOLD))
        self.state.setText(text)
        self.state.setStyleSheet(f"color:{colour};font-size:11px;font-weight:800;")
        self.state.setVisible(self.isChecked() and running is not None)


class SidePanel(QWidget):
    """The left panel, painted on its own picture: stars on top, the wolf at the foot."""
    def __init__(self):
        super().__init__()
        self.art = QPixmap(str(ASSETS / "panel.png"))

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.SmoothPixmapTransform)
        painter.translate(20, 16)  # in line with the banner and the activity log
        w, h = self.width() - 20, self.height() - 32
        art_w, art_h = self.art.width(), self.art.height()
        # both ends keep their proportions; only the plain middle stretches with the window
        top, bottom = art_h * 26 // 100, art_h * 30 // 100
        top_h, bottom_h = top * w // art_w, bottom * w // art_w
        painter.drawPixmap(QRect(0, 0, w, top_h), self.art, QRect(0, 0, art_w, top))
        painter.drawPixmap(QRect(0, top_h, w, h - top_h - bottom_h), self.art,
                           QRect(0, top, art_w, art_h - top - bottom))
        painter.drawPixmap(QRect(0, h - bottom_h, w, bottom_h), self.art, QRect(0, art_h - bottom, art_w, bottom))
        painter.end()


def symbol_icon(symbol, colour):
    tile = QPixmap(64, 64)
    tile.fill(Qt.transparent)
    painter = QPainter(tile)
    painter.setRenderHint(QPainter.Antialiasing)
    painter.setPen(Qt.NoPen)
    painter.setBrush(QColor(colour))
    painter.drawEllipse(4, 4, 56, 56)
    font = painter.font()
    font.setPixelSize(38)
    font.setBold(True)
    painter.setFont(font)
    painter.setPen(QColor("#0B1532"))
    painter.drawText(tile.rect(), Qt.AlignCenter, symbol)
    painter.end()
    return QIcon(tile)


class StatCard(QFrame):
    """A status card: glowing symbol on the left, count in the middle, a character on the right."""
    LOOK = {"updates": "#5FE6FF", "failed": "#FF5C66", "current": "#5CF5A0"}

    def __init__(self, group, heading, theme):
        super().__init__()
        self.group = group
        self.colour = self.LOOK[group]
        self.art = QPixmap(str(ASSETS / f"card_bg_{theme}{group}.png"))
        self.setFixedHeight(105)
        column = QVBoxLayout(self)
        column.setContentsMargins(88, 10, 96, 10)
        column.setSpacing(0)
        self.number = make_label("–", "number")
        self.number.setStyleSheet(f"color:{self.colour};")
        self.hint = make_label("Checking…")
        self.hint.setStyleSheet(f"color:{self.colour};font-size:11px;font-weight:700;")
        title = make_label(heading, "metricTitle")
        for widget in (self.number, title, self.hint):
            column.addWidget(widget)

    def show_count(self, counts):
        count = counts[self.group]
        self.number.setText(str(count))
        if self.group == "updates":
            text = "New releases found" if count else "All mods are up to date!"
        elif self.group == "failed":
            text = "See the server log" if count else "No issues detected."
        else:
            text = "All good!" if not counts["updates"] and not counts["failed"] else "Checked and current"
        self.hint.setText(text)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setRenderHint(QPainter.SmoothPixmapTransform)
        w, h, cut = self.width(), self.height(), 13
        shape = QPainterPath()
        shape.moveTo(cut, 0)
        for x, y in ((w - cut, 0), (w, cut), (w, h - cut), (w - cut, h), (cut, h), (0, h - cut), (0, cut)):
            shape.lineTo(x, y)
        shape.closeSubpath()
        painter.setClipPath(shape)
        # both ends keep their proportions; only the dark middle stretches with the window
        art_w, art_h = self.art.width(), self.art.height()
        left, right = int(art_w * 0.06), int(art_w * 0.40)
        left_w, right_w = left * h // art_h, right * h // art_h
        painter.drawPixmap(QRect(0, 0, left_w, h), self.art, QRect(0, 0, left, art_h))
        painter.drawPixmap(QRect(left_w, 0, w - left_w - right_w, h), self.art,
                           QRect(left, 0, art_w - left - right, art_h))
        painter.drawPixmap(QRect(w - right_w, 0, right_w, h), self.art, QRect(art_w - right, 0, right, art_h))
        painter.setClipping(False)
        colour = QColor(self.colour)
        soft = QColor(colour)
        soft.setAlpha(60)

        centre = QPointF(46, self.height() / 2)
        glow = QRadialGradient(centre, 34)
        inner = QColor(colour)
        inner.setAlpha(90)
        glow.setColorAt(0, inner)
        inner.setAlpha(20)
        glow.setColorAt(1, inner)
        painter.setBrush(glow)
        painter.setPen(QPen(soft, 1.5))
        painter.drawEllipse(centre, 33, 33)

        painter.translate(centre)
        painter.setBrush(Qt.NoBrush)
        painter.setPen(QPen(colour, 5, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        symbol = QPainterPath()
        if self.group == "updates":
            for a, b in (((0, -20), (0, 8)), ((-11, -2), (0, 9)), ((0, 9), (11, -2))):
                symbol.moveTo(*a)
                symbol.lineTo(*b)
            symbol.moveTo(-18, 13)
            symbol.quadTo(0, 27, 18, 13)
        elif self.group == "failed":
            symbol.moveTo(0, -20)
            symbol.lineTo(21, 17)
            symbol.lineTo(-21, 17)
            symbol.closeSubpath()
            symbol.moveTo(0, -7)
            symbol.lineTo(0, 4)
            symbol.moveTo(0, 11)
            symbol.lineTo(0, 11.5)
        else:
            symbol.moveTo(0, -22)
            symbol.lineTo(18, -14)
            symbol.quadTo(19, 12, 0, 23)
            symbol.quadTo(-19, 12, -18, -14)
            symbol.closeSubpath()
            symbol.moveTo(-8, 0)
            symbol.lineTo(-2, 7)
            symbol.lineTo(10, -6)
        painter.drawPath(symbol)
        painter.end()


class Bridge(QObject):
    run = Signal(object)

    def __init__(self):
        super().__init__()
        self.run.connect(lambda fn: fn())


def cut_shape(rect, cut):
    """A box with its corners cut off."""
    r = QRectF(rect)
    shape = QPainterPath()
    shape.moveTo(r.left() + cut, r.top())
    for x, y in ((r.right() - cut, r.top()), (r.right(), r.top() + cut), (r.right(), r.bottom() - cut),
                 (r.right() - cut, r.bottom()), (r.left() + cut, r.bottom()), (r.left(), r.bottom() - cut),
                 (r.left(), r.top() + cut)):
        shape.lineTo(x, y)
    shape.closeSubpath()
    return shape


def cut_css(fill, line, cut=8, accent=None):
    """Stylesheet rules that give a widget cut corners. Stylesheets cannot draw them, so paint a
    small picture of the box and let Qt stretch its middle. fill may be two colours, left to right."""
    fills = fill if isinstance(fill, tuple) else (fill,)
    name = hashlib.sha1(repr((fills, line, cut, accent)).encode()).hexdigest()
    path = ICONS / f"box-{name}.png"
    if not path.exists():
        ICONS.mkdir(parents=True, exist_ok=True)
        image = QImage(48, 48, QImage.Format_ARGB32)
        image.fill(Qt.transparent)
        painter = QPainter(image)
        painter.setRenderHint(QPainter.Antialiasing)
        shape = cut_shape(QRectF(0.5, 0.5, 47, 47), cut)
        brush = QLinearGradient(0, 0, 48, 0)
        for stop, colour in enumerate(fills):
            brush.setColorAt(stop / max(1, len(fills) - 1), QColor(colour))
        painter.fillPath(shape, brush)
        if accent:
            painter.setClipPath(shape)
            painter.fillRect(0, 0, 3, 48, QColor(accent))
            painter.setClipping(False)
        painter.setPen(QPen(QColor(line), 1))
        painter.drawPath(shape)
        painter.end()
        image.save(str(path))
    edge = cut + 1
    return f"background: transparent; border-radius: 0; border-width: {edge}px; border-image: url({path}) {edge} {edge} {edge} {edge} stretch stretch;"


def corner_style():
    """Rules added after STYLE; paddings are smaller because the cut border takes up room."""
    rule = lambda selector, padding, *box, **more: f"{selector} {{ {cut_css(*box, **more)} padding: {padding}; }}\n"
    clear = "#00000000"
    return ("#hero, #card { border: none; border-radius: 0; background: transparent; }\n"
            + rule("QPushButton", "0px 7px", "#172A53", "#34558D")
            + rule("QPushButton:hover", "0px 7px", "#203C70", "#48DFFF")
            + rule("QPushButton:pressed", "0px 7px", "#102346", "#48DFFF")
            + rule("QPushButton:disabled", "0px 7px", "#111A35", "#202E50")
            + rule("QPushButton#primary", "0px 7px", ("#38DDF2", "#438BFF"), "#68E9FF")
            + rule("QPushButton#primary:hover", "0px 7px", "#7CEBFF", "#68E9FF")
            + rule("QPushButton#stop", "0px 7px", "#381B3B", "#87466D")
            + rule("QPushButton#stop:hover", "0px 7px", "#54233F", "#FF668F")
            + rule("QPushButton#secondaryGlow", "0px 7px", "#20204D", "#6651A8")
            + rule("#nav", "0px", clear, clear)
            + rule("#nav:hover", "0px", "#121F43", "#263F79")
            + rule("#nav:checked", "0px", "#142A54", "#2868A9", accent="#43DFFF")
            + rule("#navGroup", "0px 2px", "#111B40", "#111B40", accent="#43DFFF")
            + rule("#navTool", "0px 3px", clear, clear)
            + rule("#navTool:hover", "0px 3px", "#121F43", "#263F79")
            + rule("#navBadge", "0px 1px", "#0D1838", "#3C5C99", cut=5)
            + rule("QLineEdit", "1px 4px", "#0D1733", "#2C477A")
            + rule("QLineEdit:focus", "1px 4px", "#0D1733", "#43DFFF")
            + rule("QTreeWidget", "0px", "#0B1532", "#294477", cut=9)
            + rule("QPlainTextEdit", "0px", "#D2070E23", "#263D6B")
            + "QTreeWidget::indicator, QCheckBox::indicator { border-radius: 0; }\n"
            + "QScrollBar::handle:vertical { border-radius: 0; }\n")


def badge(colour):
    c = QColor(colour)
    line = f"#AA{c.red():02X}{c.green():02X}{c.blue():02X}"
    return f"color:{colour};font-weight:800;padding:0 4px;" + cut_css("#D7050A1C", line, cut=5)


def make_label(text, name=""):
    widget = QLabel(text)
    if name:
        widget.setObjectName(name)
    return widget


class Page(QWidget):
    def __init__(self, app, key, title):
        super().__init__()
        self.app, self.key, self.title = app, key, title
        self.items, self.buttons = {}, []
        self.asking = False
        self.live = QTimer(self)
        self.live.timeout.connect(self.poll_players)
        self.live.start(10000)
        if key == "hytale":  # only Hytale installs files the user downloaded
            self.seen = self.last = mod_downloads()
            self.watch = QTimer(self)
            self.watch.timeout.connect(self.look_for_downloads)
            self.watch.start(2000)
        self.mine = key in local.INSTANCES
        self.info = minecraft.SERVERS.get(key)
        self.can_install = not self.info or self.info["install"]
        self.pack_note = None
        outer = QVBoxLayout(self)
        outer.setContentsMargins(20, 16, 20, 16)
        outer.setSpacing(10)

        # Each game family gets its own artwork: Hytale never displays Minecraft
        # mobs or Minecraft scenery, and Minecraft profiles use their own voxel art.
        hero_art = f"{art_key(key) or 'minecraft'}_hero.jpg"
        self.hero = ArtFrame(ASSETS / hero_art)
        self.hero.setObjectName("hero")
        self.hero.setFixedHeight(175)
        hero_layout = QHBoxLayout(self.hero)
        hero_layout.setContentsMargins(20, 13, 11, 13)
        hero_layout.setSpacing(10)
        left = QVBoxLayout()
        left.setSpacing(3)
        left.addWidget(make_label("THIS COMPUTER" if self.mine else "GAME SERVER PROFILE", "eyebrow"))
        self.hero_title = make_label(title, "heroTitle")
        left.addWidget(self.hero_title)
        state_row = QHBoxLayout()
        self.hero_status = make_label("", "heroStatus")
        self.hero_status.setFixedSize(170, 34)
        self.hero_status.setAlignment(Qt.AlignCenter)
        self.set_status("unknown", "Checking…")
        state_row.addWidget(self.hero_status)
        self.hero_players = make_label("", "heroMeta")
        self.hero_players.setFixedSize(170, 34)
        self.hero_players.setAlignment(Qt.AlignCenter)
        self.hero_players.setStyleSheet(f"#heroMeta {{ padding-left: 24px; font-weight: 800; border-image: url({(ASSETS / 'players_frame.png').as_posix()}) 0 0 0 0 stretch stretch; }}")
        state_row.addWidget(self.hero_players)
        self.hero_players.setVisible(not self.mine)
        state_row.addStretch(1)
        left.addLayout(state_row)
        hero_layout.addLayout(left, 1)
        self.game_version = make_label("GAME VERSION  ·  —", "gameVersion")
        self.game_version.setFixedSize(183, 42)
        self.game_version.setAlignment(Qt.AlignCenter)
        self.game_version.setStyleSheet(f"#gameVersion {{ border-image: url({(ASSETS / 'version_frame.png').as_posix()}) 0 0 0 0 stretch stretch; }}")
        self.pack_version = make_label("", "gameVersion")
        self.pack_version.setFixedSize(183, 42)
        self.pack_version.setAlignment(Qt.AlignCenter)
        self.pack_version.setStyleSheet(self.game_version.styleSheet())
        self.pack_version.hide()  # shown once a modpack server reports its release
        hero_layout.addWidget(self.pack_version, 0, Qt.AlignVCenter)
        hero_layout.addWidget(self.game_version, 0, Qt.AlignVCenter)
        self.picture_button(hero_layout, "check", lambda: self.work(self.refresh))
        if self.can_install and not self.mine:
            self.picture_button(hero_layout, "start", lambda: self.power("start"))
            self.picture_button(hero_layout, "stop", lambda: self.power("stop"))
        outer.addWidget(self.hero)

        cards = QHBoxLayout()
        cards.setSpacing(10)
        self.cards = {}
        for group, heading in (("updates", "Updates Available"), ("failed", "Failed to Start"),
                               ("current", "Up to Date")):
            self.cards[group] = StatCard(group, heading, "hytale_" if key == "hytale" else "")
            cards.addWidget(self.cards[group], 1)
        outer.addLayout(cards)

        actions = QHBoxLayout()
        actions.setSpacing(9)
        self.go = None
        if self.can_install:
            self.go = go = self.button(actions, "⬇  Install", self.install, "primary")
            self.framed(go)
            if key == "hytale":
                self.framed(self.button(actions, "↻  Get updates", self.get_updates))
            else:
                self.framed(self.button(actions, "↶  Undo last install", self.undo))
        else:
            if key == "homestead":
                self.framed(self.button(actions, "⬇  Update pack", self.update_pack, "primary"))
                self.framed(self.button(actions, "↶  Undo pack update", self.undo_pack))
            self.pack_note = make_label("" if key == "homestead" else "Modpack: report only")
            actions.addWidget(self.pack_note)
        actions.addStretch(1)
        self.search = QLineEdit(placeholderText="Search server mods…", clearButtonEnabled=True)
        self.search.setFixedWidth(245)
        self.search.textChanged.connect(self.filter)
        actions.addWidget(self.search)
        outer.addLayout(actions)

        self.progress = QProgressBar(textVisible=False)
        self.progress.setRange(0, 0)
        self.progress.hide()
        outer.addWidget(self.progress)

        self.tree = QTreeWidget()
        self.tree.itemChanged.connect(lambda *_: self.label_install())
        self.tree.setHeaderLabels(["MOD", "INSTALLED / AVAILABLE VERSION", "CHECK STATUS", "SOURCE", "PRE-RELEASE VERSION"])
        self.tree.header().moveSection(4, 2)
        self.tree.setColumnHidden(4, self.key != "hytale")  # only Hytale has pre-release builds listed
        self.tree.setColumnWidth(4, 170)
        self.tree.setAlternatingRowColors(True)
        self.tree.setIconSize(QSize(22, 22))
        self.tree.setRootIsDecorated(True)
        self.tree.setSelectionMode(QAbstractItemView.SingleSelection)
        self.tree.setUniformRowHeights(True)
        self.tree.header().setStretchLastSection(False)
        self.tree.header().setSectionResizeMode(0, QHeaderView.Stretch)
        self.tree.header().setSectionResizeMode(1, QHeaderView.ResizeToContents)
        self.tree.setColumnWidth(1, 245)
        self.tree.setColumnWidth(2, 190)
        self.tree.setColumnWidth(3, 90)
        self.tree.setItemDelegateForColumn(2, StatusPill(self.tree))
        self.tree.itemClicked.connect(self.click)
        outer.addWidget(self.tree, 1)

        log_panel = ArtFrame(ASSETS / "log_cottage.jpg")
        log_panel.setObjectName("card")
        log_layout = QVBoxLayout(log_panel)
        log_layout.setContentsMargins(12, 7, 12, 9)
        log_layout.setSpacing(6)
        log_head = QHBoxLayout()
        log_head.addWidget(make_label("▤  ACTIVITY LOG", "eyebrow"))
        log_head.addStretch(1)
        live = make_label("LIVE", "live")
        live.setFixedSize(92, 30)
        live.setAlignment(Qt.AlignCenter)
        live.setStyleSheet(f"#live {{ color: {GREEN}; font-size: 13px; font-weight: 900; letter-spacing: 1px; padding-left: 14px; "
                           f"border-image: url({(ASSETS / 'live_frame.png').as_posix()}) 0 0 0 0 stretch stretch; }}")
        log_head.addWidget(live)
        clear = QPushButton("Clear")
        self.framed(clear)
        clear.setFixedSize(92, 30)
        clear.clicked.connect(lambda: self.log.clear())
        log_head.addWidget(clear)
        log_layout.addLayout(log_head)
        self.log = QPlainTextEdit(readOnly=True)
        self.log.setMinimumHeight(76)
        self.log.setMaximumHeight(112)
        log_layout.addWidget(self.log)
        outer.addWidget(log_panel)

    def picture_button(self, layout, name, command):
        """A button that is one of the drawn pictures, label included."""
        button = self.button(layout, "", command)
        button.setAccessibleName(name.title())
        button.setToolTip(name.title())
        art = QPixmap(str(ASSETS / f"btn_{name}.png"))
        button.setFixedSize(art.width() * 46 // art.height(), 46)
        rule = lambda state, file: (f"QPushButton{state} {{ border: none; border-radius: 0; padding: 0; background: transparent; "
                                    f"border-image: url({(ASSETS / file).as_posix()}) 0 0 0 0 stretch stretch; }}")
        button.setStyleSheet(rule("", f"btn_{name}.png") + rule(":hover", f"btn_{name}_hover.png")
                             + rule(":disabled", f"btn_{name}_off.png"))
        return button

    def framed(self, button):
        """Same drawn frame and lettering as the banner art."""
        button.setFixedSize(170 if "Undo" not in button.text() else 190, 38)
        rule = lambda state, name: (f"QPushButton{state} {{ color: #FFFFFF; font-size: 14px; font-weight: 600; "
                                    f"border: none; border-radius: 0; padding: 0; background: transparent; "
                                    f"border-image: url({(ASSETS / name).as_posix()}) 0 0 0 0 stretch stretch; }}")
        button.setStyleSheet(rule("", "version_frame.png") + rule(":hover", "version_frame_hover.png")
                             + rule(":disabled", "version_frame_off.png"))

    def button(self, layout, text, command, name=""):
        button = QPushButton(text)
        if name:
            button.setObjectName(name)
        button.setCursor(Qt.PointingHandCursor)
        button.clicked.connect(lambda _=False: command())
        layout.addWidget(button)
        self.buttons.append(button)
        return button

    def later(self, function):
        self.app.bridge.run.emit(function)

    def write(self, text):
        self.log.appendPlainText(str(text))
        self.log.verticalScrollBar().setValue(self.log.verticalScrollBar().maximum())

    def say(self, text):
        self.later(lambda: self.write(text))

    def ask(self, question):
        return QMessageBox.question(self, self.title, question) == QMessageBox.Yes

    def confirm(self, question):
        answer, done = [False], threading.Event()
        def show():
            answer[0] = self.ask(question)
            done.set()
        self.later(show)
        done.wait()
        return answer[0]

    def busy(self, on):
        for button in self.buttons:
            button.setEnabled(not on)
        self.progress.setVisible(on)

    def set_status(self, kind, text):
        """The server state, on the frame whose orb matches it."""
        colour = {"running": GREEN, "stopped": RED, "unknown": GOLD}[kind]
        art = (ASSETS / f"status_{kind}.png").as_posix()
        self.hero_status.setText(text)
        self.hero_status.setStyleSheet(f"#heroStatus {{ color: {colour}; padding-left: 18px; "
                                       f"border-image: url({art}) 0 0 0 0 stretch stretch; }}")

    def work(self, job):
        def failed(error):
            self.write(f"Problem: {error}")
            self.set_status("stopped", "See activity log")
        def body():
            try:
                job()
            except Exception as error:
                self.later(lambda e=error: failed(e))
            finally:
                self.later(lambda: self.busy(False))
        self.busy(True)
        threading.Thread(target=body, daemon=True).start()

    def refresh(self):
        data = load_hytale() if self.key == "hytale" else load_minecraft(self.key)
        self.later(lambda: self.show_data(*data))

    def poll_players(self):
        # Only the page on screen asks, and not while other work is talking to the server.
        if self.asking or not self.isVisible() or self.progress.isVisibleTo(self):
            return
        self.asking = True
        def body():
            try:
                found = modcheck.live() if self.key == "hytale" else backend(self.key).live(self.key)
                self.later(lambda: self.show_live(*found))
            except Exception:  # unreachable for a moment: keep the last numbers, Check reports errors
                pass
            finally:
                self.asking = False
        threading.Thread(target=body, daemon=True).start()

    def state_text(self, running):
        if self.mine:
            return ("running", "Game open") if running == "yes" else ("unknown", "Game closed")
        return {"yes": ("running", "Running"), "no": ("stopped", "Stopped")}.get(running, ("unknown", "Unknown"))

    def show_live(self, running, players):
        self.set_status(*self.state_text(running))
        self.app.nav[self.key].show_state(running)
        self.hero_players.setText(f"{players} player(s) online")

    def look_for_downloads(self):
        now = mod_downloads()
        settled, self.last = now == self.last, now
        # Wait until the files stop growing and nothing else is running or asking.
        if not settled or now == self.seen or self.progress.isVisibleTo(self) or QApplication.activeModalWidget():
            return
        self.seen = now
        self.write("Downloads changed, checking again.")
        self.work(self.refresh)

    def show_data(self, version, running, players, items, note, pack="", newest=""):
        ticked = set(self.ticked)
        self.tree.clear()
        self.label_install()
        self.items = {item["id"]: item for item in items}
        self.set_status(*self.state_text(running))
        self.app.nav[self.key].show_state(running)
        self.hero_players.setText(f"{players} player(s) online")
        game_version = version.split(" ", 1)[1] if " " in version else version
        self.game_version.setText(f"GAME VERSION  ·  {game_version}")
        self.pack_version.setText(f"HOMESTEAD  ·  {pack}")
        self.pack_version.setVisible(bool(pack))
        if pack:
            newer = bool(newest) and modcheck.newer(newest, pack)
            if self.pack_note and self.key == "homestead":
             self.pack_note.setText(f"★ Homestead {newest} is available — press Update pack" if newer
                                   else "Homestead is up to date" if newest
                                   else "Could not check for a newer Homestead")
            if self.pack_note and self.key == "homestead":
             self.pack_note.setStyleSheet(f"color:{GOLD if newer or not newest else GREEN};font-weight:700;")
        counts = {group: sum(item["group"] == group for item in items) for group, _, _ in GROUPS}
        for card in self.cards.values():
            card.show_count(counts)
        for group, heading, opened in GROUPS:
            if not counts[group]:
                continue
            parent = QTreeWidgetItem(self.tree, [f"{heading}   ({counts[group]})"])
            parent.setForeground(0, QColor(COLOURS[group]))
            parent.setFirstColumnSpanned(True)
            parent.setFlags(parent.flags() & ~Qt.ItemIsSelectable)
            for item in (entry for entry in items if entry["group"] == group):
                versions = f"{item['have']}  →  {item['new']}" if item["new"] else item["have"]
                row = QTreeWidgetItem(parent, [item["name"], versions, item["status"], "Open ↗" if item["page"] else "—", item.get("pre") or "—"])
                row.setData(0, ID, item["id"])
                if item.get("own") and not item["icon"]:
                    art = ASSETS / f"plugin_{item['name']}.png"  # plugins with their own icon, such as CrossroadsLogin
                    row.setIcon(0, QIcon(str(art if art.exists() else HERE / "icon.png")))
                elif item["icon"]:
                    row.setIcon(0, QIcon(item["icon"]))
                row.setData(2, GROUP, group)
                row.setForeground(3, QColor(CYAN))
                row.setToolTip(1, versions)
                if item["pick"]:
                    row.setCheckState(0, Qt.Checked if item["id"] in ticked else Qt.Unchecked)
            parent.setExpanded(opened)
        if not counts["updates"]:
            self.write("No updates listed.")
        if note:
            self.write(note)
        self.filter(self.search.text())
        self.app.count(self.key, counts["updates"], counts["failed"], len(items))

    def rows(self):
        for index in range(self.tree.topLevelItemCount()):
            group = self.tree.topLevelItem(index)
            for child in range(group.childCount()):
                yield group.child(child)

    def filter(self, text):
        query = text.casefold().strip()
        for index in range(self.tree.topLevelItemCount()):
            group = self.tree.topLevelItem(index)
            visible = 0
            for child in range(group.childCount()):
                row = group.child(child)
                match = not query or query in row.text(0).casefold() or query in row.text(1).casefold()
                row.setHidden(not match)
                visible += int(match)
            group.setHidden(bool(query) and visible == 0)
            if query and visible:
                group.setExpanded(True)

    @property
    def ticked(self):
        return [row.data(0, ID) for row in self.rows() if row.checkState(0) == Qt.Checked]

    def label_install(self):
        if self.go:
            count = len(self.ticked)
            self.go.setText("⬇  Install" + ("" if not count else " Update" if count == 1 else " Updates"))

    def click(self, row, column):
        item = self.items.get(row.data(0, ID))
        if item and column == 3 and item["page"]:
            webbrowser.open(item["page"])

    def install(self):
        picks = [dict(self.items[key]["pick"]) for key in self.ticked]
        if not picks:
            self.write("Nothing ticked. Tick a mod's box first.")
            return
        warning = "" if self.key == "hytale" else (" Back up the world in Crafty first: this only backs up "
                                                       "the mods. Players may need the same updates.")
        question = f"Install {len(picks)} mod update(s)? The server is stopped while files change." + warning
        if self.mine:
            question = f"Install {len(picks)} mod update(s) on this computer? Keep Minecraft closed."
            if local.INSTANCES[self.key]["pack"]:
                question += (" This is a modpack: newer mods may not work with it, and the server will "
                             "still have the old versions.")
        if not self.ask(question):
            return
        def job():
            if self.key == "hytale":
                modcheck.install(picks, self.confirm, self.say)
            else:
                backend(self.key).install(self.key, picks, self.confirm, self.say)
            self.refresh()
        self.work(job)

    def get_updates(self):
        pages = [item["page"] for item in self.items.values() if item["new"] and not item["pick"] and item["page"]]
        if not pages:
            self.write("Nothing to download: every listed update is already in your Downloads, or there are none.")
        elif self.ask(f"Open {len(pages)} download page(s) in your browser?"):
            for page in pages:
                webbrowser.open(page)
            self.write("Click Download on each page, then press Check here and tick the updates.")

    def undo(self):
        if not self.ask("Put the mod files from before the last install back?"):
            return
        def job():
            backend(self.key).restore(self.key, self.say)
            self.refresh()
        self.work(job)

    def update_pack(self):
        if not self.ask("Update Homestead to the newest server pack? The server is stopped, and mods, config, "
                        "scripts and the world are backed up first. Players need the same version."):
            return
        def job():
            homestead.update(self.confirm, self.say)
            self.refresh()
        self.work(job)

    def undo_pack(self):
        if not self.ask("Put the old pack AND world back? Anything built since the update is lost."):
            return
        def job():
            homestead.undo(self.say)
            self.refresh()
        self.work(job)

    def power(self, action):
        if not self.ask(f"{action.title()} {self.title}?"):
            return
        def job():
            if self.key == "hytale":
                modcheck.control(action, self.say)
            else:
                minecraft.control(self.key, action, self.say)
            self.say("Done.")
            self.refresh()
        self.work(job)


class Window(QWidget):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Mod Check")
        self.resize(1360, 900)
        self.setMinimumSize(1270, 700)  # narrower and the banner items overlap
        self.bridge = Bridge()
        icon_path = str(HERE / "icon.png")
        self.setWindowIcon(QIcon(icon_path))
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        side = SidePanel()
        side.setFixedWidth(262)
        column = QVBoxLayout(side)
        column.setContentsMargins(32, 30, 12, 38)
        column.setSpacing(5)
        logo = QLabel(alignment=Qt.AlignCenter)
        logo.setPixmap(QPixmap(icon_path).scaled(160, 160, Qt.KeepAspectRatio, Qt.SmoothTransformation))
        column.addWidget(logo)

        self.stack = QStackedWidget()
        self.pages, self.nav = {}, {}
        profile_keys = [("hytale", "Hytale")] * bool(modcheck.REAL_DIR) + [(key, value["name"]) for key, value in minecraft.SERVERS.items()]
        profile_keys += [(key, value["name"]) for key, value in local.INSTANCES.items()]
        for key, title in profile_keys:
            page = self.pages[key] = Page(self, key, title)
            self.stack.addWidget(page)
            self.nav[key] = NavRow(key, title)
            self.nav[key].clicked.connect(lambda _=False, selected=key: self.select(selected))

        group = QPushButton("  Minecraft   ⌄")
        group.setObjectName("navGroup")
        group.setCheckable(True)
        group.setChecked(True)
        group.setCursor(Qt.PointingHandCursor)
        group.setIcon(QIcon(str(ASSETS / "mc_updates.png")))
        group.setIconSize(QSize(34, 34))

        def fold(open_):
            group.setText(f"  Minecraft   {'⌄' if open_ else '›'}")
            for key in minecraft.SERVERS:
                self.nav[key].setVisible(open_)

        group.toggled.connect(fold)
        mine = QPushButton("  Minecraft   ›")
        mine.setObjectName("navGroup")
        mine.setCheckable(True)
        mine.setCursor(Qt.PointingHandCursor)
        mine.setIcon(QIcon(str(ASSETS / "mc_updates.png")))
        mine.setIconSize(QSize(34, 34))

        def fold_mine(open_):
            mine.setText(f"  Minecraft   {'⌄' if open_ else '›'}")
            if open_:  # only room for one open group
                group.setChecked(False)
            for key in local.INSTANCES:
                self.nav[key].setVisible(open_)

        mine.toggled.connect(fold_mine)
        group.toggled.connect(lambda open_: open_ and mine.setChecked(False))
        def heading(text):
            label = make_label(text)
            label.setStyleSheet("color:#8FA6D8;font-size:11px;font-weight:800;letter-spacing:1px;padding:4px 6px 0 6px;")
            column.addWidget(label)

        if modcheck.REAL_DIR or minecraft.SERVERS:
            heading("SERVERS")
        if "hytale" in self.nav:
            column.addWidget(self.nav["hytale"])
        if minecraft.SERVERS:
            column.addWidget(group)
        for key in minecraft.SERVERS:
            column.addWidget(self.nav[key])
        if local.INSTANCES:
            heading("CLIENTS · THIS COMPUTER")
            column.addWidget(mine)
        for key in local.INSTANCES:
            column.addWidget(self.nav[key])
            self.nav[key].setVisible(False)

        line = QFrame()
        line.setFixedHeight(1)
        line.setStyleSheet("background:#23376B;")
        column.addWidget(line)
        for name, symbol, colour, action in (("Servers", "⚙", "#B9B4FF", self.servers),
                                             ("Reload", "↻", "#B9B4FF", self.reload),
                                             ("About", "i", "#B9B4FF", self.about),
                                             ("Help", "?", "#B9B4FF", self.help)):
            button = QPushButton(f"  {name}")
            button.setObjectName("navTool")
            button.setIcon(symbol_icon(symbol, colour))
            button.setIconSize(QSize(26, 26))
            button.setCursor(Qt.PointingHandCursor)
            button.clicked.connect(action)
            column.addWidget(button)

        self.update_button = QPushButton("  Update available")
        self.update_button.setObjectName("navTool")
        self.update_button.setIcon(symbol_icon("⬆", "#43DFFF"))
        self.update_button.setIconSize(QSize(26, 26))
        self.update_button.setCursor(Qt.PointingHandCursor)
        self.update_button.clicked.connect(self.install_update)
        self.update_button.hide()
        column.addWidget(self.update_button)
        threading.Thread(target=self.look_for_update, daemon=True).start()

        column.addStretch(1)
        slogan = make_label("")
        slogan.setAccessibleName("Check. Play. Enjoy!")
        slogan.setPixmap(QPixmap(str(ASSETS / "slogan.png")).scaledToWidth(196, Qt.SmoothTransformation))
        slogan.setAlignment(Qt.AlignCenter)
        column.addWidget(slogan)

        QShortcut(QKeySequence("F5"), self, self.reload)
        layout.addWidget(side)
        layout.addWidget(self.stack, 1)
        for key, title in profile_keys:
            self.count(key, 0, 0, 0)
        if not (modcheck.REAL_DIR or minecraft.SERVERS):
            mine.setChecked(True)  # nothing but this computer: show its games
        if profile_keys:
            self.select(profile_keys[0][0] if modcheck.REAL_DIR or minecraft.SERVERS else next(iter(local.INSTANCES)))
        else:
            empty = make_label("No Minecraft instances found in Prism Launcher on this computer.\n"
                               "Press Servers to add a private server of your own.")
            empty.setAlignment(Qt.AlignCenter)
            self.stack.addWidget(empty)

    def look_for_update(self):
        try:
            found = update.check()
        except Exception:  # offline or GitHub busy: ask again at the next start
            return
        if found:
            self.bridge.run.emit(lambda: self.offer_update(found))

    def offer_update(self, found):
        self.found = found
        self.update_button.setToolTip(f"Version {found['version']}; you have {update.VERSION}")
        self.update_button.show()

    def install_update(self):
        if any(page.progress.isVisibleTo(page) for page in self.pages.values()):
            QMessageBox.information(self, "Update", "Still working. Try again when it has finished.")
            return
        question = f"Install version {self.found['version']} and restart? Your settings and backups stay."
        if QMessageBox.question(self, "Update", question) != QMessageBox.Yes:
            return
        self.setEnabled(False)  # nothing else may start while the program is being replaced
        self.update_button.setText("  Updating...")

        def body():
            try:
                update.install(self.found)
            except Exception as error:
                self.bridge.run.emit(lambda e=error: self.update_failed(e))
            else:
                self.bridge.run.emit(self.reload)

        threading.Thread(target=body, daemon=True).start()

    def update_failed(self, error):
        self.setEnabled(True)
        self.update_button.setText("  Update available")
        QMessageBox.warning(self, "Update", f"Not updated:\n{error}")

    def servers(self):
        if any(page.progress.isVisibleTo(page) for page in self.pages.values()):
            QMessageBox.information(self, "Servers", "Still working. Try again when it has finished.")
        elif setup_dialog.ServersDialog(self).exec():
            self.reload()

    def select(self, key):
        self.nav[key].setChecked(True)
        self.stack.setCurrentWidget(self.pages[key])

    def count(self, key, updates, failed, total=0):
        badge_label = self.nav[key].badge
        badge_label.setText(f"⚠ {failed}" if failed else str(updates))
        badge_label.setStyleSheet(f"color:{RED};" + cut_css("#0D1838", RED, cut=5) if failed else "")
        badge_label.setVisible(bool(failed or updates))

    def reload(self):
        """Start the app again in place, picking up new code and artwork."""
        if any(page.progress.isVisibleTo(page) for page in self.pages.values()):
            QMessageBox.information(self, "Reload", "Still working. Reload when it has finished.")
            return
        try:
            for file in HERE.glob("*.py"):
                compile(file.read_bytes(), str(file), "exec")
        except SyntaxError as error:
            QMessageBox.warning(self, "Reload", f"Not reloaded, the code has an error:\n{error}")
            return
        os.environ["PYINSTALLER_RESET_ENVIRONMENT"] = "1"  # the packaged app restarts from scratch
        os.execv(sys.executable, sys.orig_argv)

    def about(self):
        QMessageBox.about(self, "About Mod Check",
                          f"Mod Check {update.VERSION}\n\n"
                          "Mod Check compares the mods on your game servers with the newest versions online "
                          "and installs the ones you pick.")

    def help(self):
        QMessageBox.information(self, "Help", "1. Pick a game or server on the left.\n2. Press Check.\n"
                                "3. Tick the updates you want, then Install.\n\n"
                                "The mods folder is backed up before anything changes. "
                                "Undo last install (Minecraft) or ./modcheck.py restore (Hytale) puts it back.\n"
                                "Servers: add a private server of your own.")


def build():
    app = QApplication.instance() or QApplication(["modcheck"])
    app.setDesktopFileName("modcheck")
    app.setStyle("Fusion")
    app.setStyleSheet(STYLE + corner_style())
    window = Window()
    window.show()
    for page in window.pages.values():
        page.work(page.refresh)
    return app, window


def run():
    app, window = build()
    app.exec()
