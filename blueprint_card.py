from __future__ import annotations

from collections import OrderedDict
from pathlib import Path

from PySide6.QtCore import QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPixmap
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

import database

_RAW_PIXMAP_CACHE: OrderedDict[tuple[str, float], QPixmap] = OrderedDict()
_THUMB_PIXMAP_CACHE: OrderedDict[tuple[str, float], QPixmap] = OrderedDict()
_MAX_RAW_CACHE = 24
_MAX_THUMB_CACHE = 64


def load_lossless_pixmap(full_path: Path | str) -> QPixmap | None:
    """Load the 100% lossless full-resolution original QPixmap with zero downscaling."""
    p = Path(full_path)
    if not p.exists():
        return None
    try:
        mtime = p.stat().st_mtime
    except OSError:
        return None

    key = (str(p), mtime)
    if key in _RAW_PIXMAP_CACHE:
        _RAW_PIXMAP_CACHE.move_to_end(key)
        return _RAW_PIXMAP_CACHE[key]

    pix = QPixmap(str(p))
    if pix.isNull():
        return None

    _RAW_PIXMAP_CACHE[key] = pix
    while len(_RAW_PIXMAP_CACHE) > _MAX_RAW_CACHE:
        _RAW_PIXMAP_CACHE.popitem(last=False)
    return pix


def load_hidpi_thumb_pixmap(rel_path: str, max_w: int = 1280) -> QPixmap | None:
    """Load a crisp 2x HiDPI PNG thumbnail from assets/images/.thumbs/ (original remains untouched)."""
    thumb_path = database.get_thumbnail_path(rel_path, max_w=max_w)
    if not thumb_path.exists():
        return None
    try:
        mtime = thumb_path.stat().st_mtime
    except OSError:
        return None

    key = (str(thumb_path), mtime)
    if key in _THUMB_PIXMAP_CACHE:
        _THUMB_PIXMAP_CACHE.move_to_end(key)
        return _THUMB_PIXMAP_CACHE[key]

    pix = QPixmap(str(thumb_path))
    if pix.isNull():
        return None

    _THUMB_PIXMAP_CACHE[key] = pix
    while len(_THUMB_PIXMAP_CACHE) > _MAX_THUMB_CACHE:
        _THUMB_PIXMAP_CACHE.popitem(last=False)
    return pix


def load_cached_pixmap(full_path: Path | str, max_dim: int = 0) -> QPixmap | None:
    return load_lossless_pixmap(full_path)


def build_hidpi_pixmap(
    src: QPixmap,
    logical_w: int,
    logical_h: int,
    dpr: float = 1.0,
    mode: str = "contain",
    radius: int = 10,
    bg_hex: str = "#0E1014",
) -> QPixmap:
    """
    Scale QPixmap to exact physical pixels (logical_size * devicePixelRatioF()) using SmoothTransformation,
    apply crisp rounded corners, and setDevicePixelRatio(dpr) so text & price labels stay razor-sharp.
    """
    dpr = max(1.0, float(dpr or 1.0))
    lw = max(16, int(logical_w))
    lh = max(16, int(logical_h))
    pw = max(16, int(round(lw * dpr)))
    ph = max(16, int(round(lh * dpr)))
    pr = float(radius) * dpr

    out = QPixmap(pw, ph)
    out.fill(Qt.GlobalColor.transparent)

    painter = QPainter(out)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)

    clip = QPainterPath()
    clip.addRoundedRect(QRectF(0.0, 0.0, float(pw), float(ph)), pr, pr)
    painter.setClipPath(clip)
    painter.fillRect(QRectF(0.0, 0.0, float(pw), float(ph)), QColor(bg_hex))

    if mode == "cover":
        scaled = src.scaled(
            pw,
            ph,
            Qt.AspectRatioMode.KeepAspectRatioByExpanding,
            Qt.TransformationMode.SmoothTransformation,
        )
        sx = max(0, (scaled.width() - pw) // 2)
        sy = max(0, (scaled.height() - ph) // 2)
        cropped = scaled.copy(sx, sy, min(pw, scaled.width()), min(ph, scaled.height()))
        painter.drawPixmap(0, 0, cropped)
    else:
        scaled = src.scaled(
            pw,
            ph,
            Qt.AspectRatioMode.KeepAspectRatio,
            Qt.TransformationMode.SmoothTransformation,
        )
        dx = (pw - scaled.width()) // 2
        dy = (ph - scaled.height()) // 2
        painter.drawPixmap(dx, dy, scaled)

    painter.end()
    out.setDevicePixelRatio(dpr)
    return out


class CoverChartThumb(QWidget):
    """
    HiDPI-aware chart thumbnail widget rendered via paintEvent (zero resize loops).
    - use_lossless=True + mode='contain': renders untouched full-res original (Trade Inspector).
    - use_lossless=False + mode='cover': renders 2x .thumbs/ PNG with 16:9 crop (3-col Gallery).
    """

    clicked = Signal()
    context_menu_requested = Signal(object)

    def __init__(
        self,
        min_h: int = 160,
        max_h: int = 245,
        radius: int = 9,
        mode: str = "cover",
        use_lossless: bool = False,
        parent=None,
    ):
        super().__init__(parent)
        self._fixed_h = min_h + 25
        self._radius = radius
        self._mode = mode
        self._use_lossless = use_lossless
        self._src_pixmap: QPixmap | None = None
        self._rendered: QPixmap | None = None
        self._rendered_key: tuple[int, int, float] = (0, 0, 1.0)
        self._placeholder: str = ""

        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setFixedHeight(self._fixed_h)
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.customContextMenuRequested.connect(self.context_menu_requested.emit)

    def minimumSizeHint(self) -> QSize:
        return QSize(120, self._fixed_h)

    def sizeHint(self) -> QSize:
        return QSize(320, self._fixed_h)

    def set_image_record(self, rel_path: str) -> bool:
        if self._use_lossless:
            pix = load_lossless_pixmap(database.resolve_image_path(rel_path))
        else:
            pix = load_hidpi_thumb_pixmap(rel_path, max_w=1280)
        return self._apply_pixmap(pix)

    def set_image_path(self, full_path) -> bool:
        p = Path(full_path)
        if self._use_lossless:
            pix = load_lossless_pixmap(p)
        else:
            try:
                rel = str(p.resolve().relative_to(database.BASE_DIR.resolve()))
                pix = load_hidpi_thumb_pixmap(rel, max_w=1280)
            except Exception:
                pix = load_lossless_pixmap(p)
        return self._apply_pixmap(pix)

    def _apply_pixmap(self, pix: QPixmap | None) -> bool:
        self._rendered = None
        self._rendered_key = (0, 0, 1.0)
        if pix is not None and not pix.isNull():
            self._src_pixmap = pix
            self._placeholder = ""
            self.update()
            return True
        self._src_pixmap = None
        self._placeholder = "Image Missing"
        self.update()
        return False

    def clear_image(self, placeholder: str = ""):
        self._src_pixmap = None
        self._rendered = None
        self._rendered_key = (0, 0, 1.0)
        self._placeholder = placeholder
        self.update()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._rendered = None

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)

        rect = self.rect()
        w, h = rect.width(), rect.height()
        if w <= 2 or h <= 2:
            return

        if self._src_pixmap is not None and not self._src_pixmap.isNull():
            dpr = max(1.0, float(self.devicePixelRatioF()))
            key = (w, h, round(dpr, 2))
            if self._rendered is None or self._rendered_key != key:
                self._rendered = build_hidpi_pixmap(
                    self._src_pixmap,
                    w,
                    h,
                    dpr=dpr,
                    mode=self._mode,
                    radius=self._radius,
                )
                self._rendered_key = key
            painter.drawPixmap(0, 0, self._rendered)
        else:
            path = QPainterPath()
            path.addRoundedRect(QRectF(0, 0, w, h), float(self._radius), float(self._radius))
            painter.fillPath(path, QColor("#0E1014"))
            if self._placeholder:
                painter.setPen(QColor("#6E727D"))
                painter.drawText(rect, Qt.AlignmentFlag.AlignCenter | Qt.TextFlag.TextWordWrap, self._placeholder)

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit()
            return
        super().mousePressEvent(event)


class _BlueprintCanvas(QWidget):
    """HiDPI lossless canvas for MasterBlueprintCard (raw original + KeepAspectRatio + DPR)."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._src_pixmap: QPixmap | None = None
        self._rendered: QPixmap | None = None
        self._rendered_key: tuple[int, int, float] = (0, 0, 1.0)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.setMinimumHeight(388)

    def minimumSizeHint(self) -> QSize:
        return QSize(260, 388)

    def set_source_pixmap(self, pix: QPixmap | None):
        self._src_pixmap = pix
        self._rendered = None
        self._rendered_key = (0, 0, 1.0)
        self.update()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._rendered = None

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)

        w, h = self.width(), self.height()
        if w <= 2 or h <= 2:
            return

        if self._src_pixmap is not None and not self._src_pixmap.isNull():
            dpr = max(1.0, float(self.devicePixelRatioF()))
            key = (w, h, round(dpr, 2))
            if self._rendered is None or self._rendered_key != key:
                self._rendered = build_hidpi_pixmap(
                    self._src_pixmap,
                    w,
                    h,
                    dpr=dpr,
                    mode="contain",
                    radius=10,
                )
                self._rendered_key = key
            painter.drawPixmap(0, 0, self._rendered)
        else:
            path = QPainterPath()
            path.addRoundedRect(QRectF(0, 0, w, h), 10.0, 10.0)
            painter.fillPath(path, QColor("#0E1014"))


class MasterBlueprintCard(QFrame):
    open_requested = Signal(dict)
    edit_schematic_requested = Signal()
    paste_requested = Signal()
    upload_requested = Signal()
    tv_link_requested = Signal()
    clear_requested = Signal()
    files_dropped = Signal(list)
    qimage_dropped = Signal(object)

    def __init__(self, mime_checker, url_extractor, parent=None):
        super().__init__(parent)
        self._mime_checker = mime_checker
        self._url_extractor = url_extractor
        self._img_record: dict | None = None
        self._has_img = False

        self.setObjectName("BlueprintCard")
        self.setAcceptDrops(True)
        self.setMinimumHeight(400)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(6, 6, 6, 6)
        layout.setSpacing(0)

        self.canvas = _BlueprintCanvas()
        layout.addWidget(self.canvas)

        self.empty_box = QWidget(self.canvas)
        self.empty_box.setObjectName("TransparentWrap")
        eb = QVBoxLayout(self.empty_box)
        eb.setAlignment(Qt.AlignmentFlag.AlignCenter)
        eb.setSpacing(10)

        e_title = QLabel("No Master Blueprint Pinned")
        e_title.setStyleSheet("color: #D1D1D6; font-size: 14px; font-weight: 600; background: transparent;")
        e_title.setAlignment(Qt.AlignmentFlag.AlignCenter)

        e_sub = QLabel("Drop a lossless chart here, paste with ⌘V, upload, or click on any gallery chart.")
        e_sub.setStyleSheet("color: #7D818C; font-size: 12px; background: transparent;")
        e_sub.setAlignment(Qt.AlignmentFlag.AlignCenter)
        e_sub.setWordWrap(True)

        btn_row = QHBoxLayout()
        btn_row.setSpacing(8)
        btn_row.setAlignment(Qt.AlignmentFlag.AlignCenter)

        btn_e_design = QPushButton("Design Schematic")
        btn_e_design.setObjectName("PrimaryButton")
        btn_e_design.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_e_design.clicked.connect(self.edit_schematic_requested.emit)
        btn_row.addWidget(btn_e_design)

        btn_e_paste = QPushButton("Paste Blueprint (⌘V)")
        btn_e_paste.setObjectName("SecondaryButton")
        btn_e_paste.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_e_paste.clicked.connect(self.paste_requested.emit)

        btn_e_upload = QPushButton("Upload Image")
        btn_e_upload.setObjectName("SecondaryButton")
        btn_e_upload.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_e_upload.clicked.connect(self.upload_requested.emit)

        btn_e_tv = QPushButton("Paste TV Link")
        btn_e_tv.setObjectName("SecondaryButton")
        btn_e_tv.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_e_tv.clicked.connect(self.tv_link_requested.emit)
        btn_row.addWidget(btn_e_paste)
        btn_row.addWidget(btn_e_upload)
        btn_row.addWidget(btn_e_tv)

        eb.addWidget(e_title)
        eb.addWidget(e_sub)
        eb.addSpacing(4)
        eb.addLayout(btn_row)

        self.badge = QLabel("Master Blueprint", self)
        self.badge.setObjectName("BlueprintBadge")
        self.badge.adjustSize()

        self.hover_bar = QFrame(self)
        self.hover_bar.setObjectName("BlueprintHoverBar")
        hb = QHBoxLayout(self.hover_bar)
        hb.setContentsMargins(6, 4, 6, 4)
        hb.setSpacing(5)

        btn_h_design = QPushButton("Schematic")
        btn_h_design.setObjectName("HoverMiniButton")
        btn_h_design.setToolTip("Open Candle Schematic Builder")
        btn_h_design.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_h_design.clicked.connect(self.edit_schematic_requested.emit)
        hb.addWidget(btn_h_design)

        btn_paste = QPushButton("Paste ⌘V")
        btn_paste.setObjectName("HoverMiniButton")
        btn_paste.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_paste.clicked.connect(self.paste_requested.emit)

        btn_replace = QPushButton("Replace")
        btn_replace.setObjectName("HoverMiniButton")
        btn_replace.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_replace.clicked.connect(self.upload_requested.emit)

        self.btn_zoom = QPushButton("Zoom")
        self.btn_zoom.setObjectName("HoverMiniButton")
        self.btn_zoom.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_zoom.clicked.connect(self._emit_open)

        self.btn_clear = QPushButton("×")
        self.btn_clear.setObjectName("HoverMiniDangerButton")
        self.btn_clear.setToolTip("Unpin Master Blueprint")
        self.btn_clear.setFixedWidth(24)
        self.btn_clear.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_clear.clicked.connect(self.clear_requested.emit)

        btn_tv_l = QPushButton("TV Link")
        btn_tv_l.setObjectName("HoverMiniButton")
        btn_tv_l.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_tv_l.clicked.connect(self.tv_link_requested.emit)
        hb.addWidget(btn_paste)
        hb.addWidget(btn_tv_l)
        hb.addWidget(btn_replace)
        hb.addWidget(self.btn_zoom)
        hb.addWidget(self.btn_clear)
        self.hover_bar.adjustSize()
        self.hover_bar.hide()

        self.caption_pill = QLabel("", self)
        self.caption_pill.setObjectName("BlueprintCaptionPill")
        self.caption_pill.hide()

        self._position_overlays()

    def set_blueprint(self, img_record: dict | None):
        self._img_record = img_record
        pix = None
        if img_record is not None:
            full_path = database.resolve_image_path(img_record["file_path"])
            pix = load_lossless_pixmap(full_path)

        self._has_img = pix is not None
        self.canvas.set_source_pixmap(pix)
        self.empty_box.setVisible(not self._has_img)
        self.btn_zoom.setVisible(self._has_img)
        self.btn_clear.setVisible(self._has_img)

        if self._has_img and img_record:
            tf = (img_record.get("timeframe") or "").strip()
            cap = (img_record.get("caption") or "").strip()
            parts = [p for p in (tf, cap) if p]
            if parts:
                self.caption_pill.setText("  ·  ".join(parts))
                self.caption_pill.adjustSize()
                self.caption_pill.show()
            else:
                self.caption_pill.hide()
        else:
            self.caption_pill.hide()

        self._position_overlays()

    def _position_overlays(self):
        self.empty_box.setGeometry(self.canvas.rect())
        self.badge.adjustSize()
        is_schematic = bool(self._img_record and (self._img_record.get("caption") or "") == "TradeBook Schematic Blueprint")
        if is_schematic and self._has_img:
            self.badge.move(max(18, self.width() - self.badge.width() - 18), max(50, self.height() - self.badge.height() - 16))
        else:
            self.badge.move(18, 18)
        self.badge.raise_()

        self.hover_bar.adjustSize()
        self.hover_bar.move(max(18, self.width() - self.hover_bar.width() - 18), 16)
        self.hover_bar.raise_()

        if self.caption_pill.isVisible():
            self.caption_pill.adjustSize()
            max_w = max(120, self.width() - (self.badge.width() + 56 if is_schematic else 36))
            if self.caption_pill.width() > max_w:
                self.caption_pill.setFixedWidth(max_w)
            self.caption_pill.move(18, max(50, self.height() - self.caption_pill.height() - 16))
            self.caption_pill.raise_()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._position_overlays()

    def enterEvent(self, event):
        if self._has_img:
            self.hover_bar.show()
            self._position_overlays()
        super().enterEvent(event)

    def leaveEvent(self, event):
        self.hover_bar.hide()
        super().leaveEvent(event)

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton and self._img_record is not None and self._has_img:
            self._emit_open()
            return
        super().mousePressEvent(event)

    def _emit_open(self):
        if self._img_record is not None:
            self.open_requested.emit(self._img_record)

    def dragEnterEvent(self, event):
        if self._mime_checker(event.mimeData()):
            self.setProperty("dragging", True)
            self.style().unpolish(self)
            self.style().polish(self)
            event.acceptProposedAction()
            return
        event.ignore()

    def dragMoveEvent(self, event):
        if self._mime_checker(event.mimeData()):
            event.acceptProposedAction()
            return
        event.ignore()

    def dragLeaveEvent(self, event):
        self.setProperty("dragging", False)
        self.style().unpolish(self)
        self.style().polish(self)
        super().dragLeaveEvent(event)

    def dropEvent(self, event):
        self.setProperty("dragging", False)
        self.style().unpolish(self)
        self.style().polish(self)
        mime = event.mimeData()
        if mime.hasUrls():
            paths = self._url_extractor(mime.urls())
            if paths:
                self.files_dropped.emit(paths)
                event.acceptProposedAction()
                return
        if mime.hasImage():
            qimg = mime.imageData()
            if qimg is not None and not qimg.isNull():
                self.qimage_dropped.emit(qimg)
                event.acceptProposedAction()
                return
        event.ignore()
