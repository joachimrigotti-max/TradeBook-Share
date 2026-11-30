from __future__ import annotations

import copy

from PySide6.QtCore import QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QFontMetrics, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import (
    QFrame,
    QGraphicsPixmapItem,
    QGraphicsScene,
    QGraphicsView,
    QLineEdit,
    QPushButton,
    QWidget,
)

import annotations as ann_mod
import chart_scale


class _InlineCanvasLineEdit(QLineEdit):
    """TradingView-style inline text input rendered directly over an annotation on the canvas."""

    commit_requested = Signal(str)
    cancel_requested = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self._committed = False
        self._anchor_center_vp = QPointF()
        self._min_w = 130
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.textChanged.connect(self._auto_resize)

    def open_at(self, center_vp: QPointF, text: str, placeholder: str, accent_hex: str, min_w: int = 130):
        self._committed = False
        self._anchor_center_vp = center_vp
        self._min_w = min_w
        self.setPlaceholderText(placeholder)
        self.setStyleSheet(
            f"QLineEdit {{ background-color: rgba(18, 20, 26, 248); color: #FFFFFF; "
            f"border: 2px solid {accent_hex}; border-radius: 7px; "
            "padding: 4px 10px; font-size: 13px; font-weight: 600; }"
        )
        self.blockSignals(True)
        self.setText(text)
        self.blockSignals(False)
        self._auto_resize(text)
        self.show()
        self.raise_()
        self.setFocus()
        self.selectAll()

    def _auto_resize(self, txt: str):
        fm = self.fontMetrics()
        sample = txt if txt else self.placeholderText()
        w = max(self._min_w, min(460, fm.horizontalAdvance(sample) + 34))
        h = max(32, fm.height() + 14)
        self.resize(w, h)
        if self.parentWidget():
            pw, ph = self.parentWidget().width(), self.parentWidget().height()
            x = int(max(8, min(pw - w - 8, self._anchor_center_vp.x() - w / 2.0)))
            y = int(max(8, min(ph - h - 8, self._anchor_center_vp.y() - h / 2.0)))
            self.move(x, y)

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self._finish_commit()
            event.accept()
            return
        if event.key() == Qt.Key.Key_Escape:
            self._committed = True
            self.hide()
            self.cancel_requested.emit()
            event.accept()
            return
        super().keyPressEvent(event)

    def focusOutEvent(self, event):
        super().focusOutEvent(event)
        if not self._committed and self.isVisible():
            self._finish_commit()

    def _finish_commit(self):
        if self._committed:
            return
        self._committed = True
        txt = self.text().strip()
        self.hide()
        self.commit_requested.emit(txt)


class _AxisCrosshairOverlay(QWidget):
    """
    Transparent, mouse-pass-through TradingView-style crosshair painted over the chart image rect.
    The dashed line spans the actual chart width, and the blue price pill hugs the right edge
    of the chart image (directly over TradingView's Y-axis column) with zero top-bar jitter.
    """

    def __init__(self, view: "ZoomableChartView"):
        super().__init__(view.viewport())
        self._view = view
        self._y_vp: float | None = None
        self._price_text = ""
        self._dist_text = ""
        self._dist_tone = "#5AC8FA"
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setGeometry(view.viewport().rect())
        self.show()

    def clear_cursor(self):
        if self._y_vp is not None or self._price_text:
            self._y_vp = None
            self._price_text = ""
            self._dist_text = ""
            self.update()

    def set_cursor_readout(self, y_vp: float, price_text: str, dist_text: str = "", dist_tone: str = "#5AC8FA"):
        self._y_vp = float(y_vp)
        self._price_text = price_text
        self._dist_text = dist_text
        self._dist_tone = dist_tone
        self.update()

    def paintEvent(self, _event):
        if self._y_vp is None or not self._price_text:
            return
        img_rect = self._view.visible_image_vp_rect()
        if img_rect is None or img_rect.width() < 60 or img_rect.height() < 60:
            return
        if self._y_vp < img_rect.top() or self._y_vp > img_rect.bottom():
            return

        y = float(self._y_vp)
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        # 1. Crisp dashed horizontal crosshair spanning ONLY the chart image width
        pen = QPen(QColor(120, 195, 255, 118), 1.0, Qt.PenStyle.DashLine)
        pen.setDashPattern([4.0, 4.0])
        p.setPen(pen)
        p.drawLine(QPointF(img_rect.left(), y), QPointF(img_rect.right(), y))

        # 2. Blue TradingView-style price tag pinned directly on the chart's right Y-axis edge
        font = QFont()
        font.setPointSize(11)
        font.setBold(True)
        p.setFont(font)
        fm = QFontMetrics(font)
        pw = fm.horizontalAdvance(self._price_text) + 14
        ph = fm.height() + 6
        px = img_rect.right() - pw - 2.0
        py = max(img_rect.top() + 3.0, min(img_rect.bottom() - ph - 3.0, y - ph / 2.0))
        pill_rect = QRectF(px, py, float(pw), float(ph))

        path = QPainterPath()
        path.addRoundedRect(pill_rect, 4.0, 4.0)
        p.fillPath(path, QColor(10, 132, 255, 242))
        p.setPen(QPen(QColor(185, 225, 255, 185), 1.0))
        p.drawPath(path)
        p.setPen(QColor(255, 255, 255))
        p.drawText(pill_rect, Qt.AlignmentFlag.AlignCenter, self._price_text)

        # 3. Fixed-corner trade-relative distance pill (pts & R) inside bottom-right of chart image
        if self._dist_text:
            dw = fm.horizontalAdvance(self._dist_text) + 18
            dh = fm.height() + 8
            drect = QRectF(img_rect.right() - dw - 10.0, img_rect.bottom() - dh - 10.0, float(dw), float(dh))
            dpath = QPainterPath()
            dpath.addRoundedRect(drect, 6.0, 6.0)
            p.fillPath(dpath, QColor(18, 21, 28, 232))
            p.setPen(QPen(QColor(self._dist_tone), 1.2))
            p.drawPath(dpath)
            p.setPen(QColor(245, 245, 247))
            p.drawText(drect, Qt.AlignmentFlag.AlignCenter, self._dist_text)

        p.end()


class ZoomableChartView(QGraphicsView):
    """Lossless pan-and-zoom canvas with inline typing, vector annotations, axis crosshair & image-edge date badge."""

    zoom_changed = Signal(float, bool)
    annotation_created = Signal(dict)
    annotation_selected = Signal(str)
    annotation_double_clicked = Signal(str)
    annotation_modified = Signal(str, dict)
    inline_text_committed = Signal(str, str)
    inline_text_cancelled = Signal(str)
    corner_date_clicked = Signal()
    context_menu_requested = Signal(float, float)
    calib_point_clicked = Signal(float)

    MAX_SCALE = 4.0

    def __init__(self, editable: bool = True, parent=None):
        super().__init__(parent)
        self._scene = QGraphicsScene(self)
        self.setScene(self._scene)

        self._can_edit_canvas = editable
        self._edit_mode = False
        self._calib_mode = False
        self._active_tool = "select"
        self._active_channel_id = "ch_execution"
        self._armed_stamp_label = ""
        self._armed_stamp_seq: int | None = None
        self._default_date_text = ""

        self._pixmap_item: QGraphicsPixmapItem | None = None
        self._img_w = 0.0
        self._img_h = 0.0
        self._fit_scale = 1.0
        self._is_fit = True

        self._price_scale: dict | None = None
        self._trade_context: dict | None = None

        self._channels: list[dict] = []
        self._annotations: list[dict] = []
        self._ann_items: dict[str, ann_mod.VectorAnnotationItem] = {}
        self._selected_ann_id = ""
        self._inline_ann_id = ""
        self._show_annotations = True
        self._channel_filter_id = ""

        self._drawing_preview_item: ann_mod.VectorAnnotationItem | None = None
        self._draw_start_scene: QPointF | None = None
        self._draw_temp_ann: dict | None = None

        self.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform)
        self.setTransformationAnchor(QGraphicsView.ViewportAnchor.AnchorUnderMouse)
        self.setResizeAnchor(QGraphicsView.ViewportAnchor.AnchorViewCenter)
        self.setDragMode(QGraphicsView.DragMode.ScrollHandDrag)
        self.setViewportUpdateMode(QGraphicsView.ViewportUpdateMode.FullViewportUpdate)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.setBackgroundBrush(QColor("#090A0D"))
        self.setMouseTracking(True)
        self.viewport().setMouseTracking(True)

        self._crosshair = _AxisCrosshairOverlay(self)

        self.inline_editor = _InlineCanvasLineEdit(self.viewport())
        self.inline_editor.hide()
        self.inline_editor.commit_requested.connect(self._on_inline_committed)
        self.inline_editor.cancel_requested.connect(self._on_inline_cancelled)

        self.date_badge_btn = QPushButton("", self.viewport())
        self.date_badge_btn.setObjectName("ChartCornerDateBadge")
        self.date_badge_btn.setCursor(Qt.CursorShape.PointingHandCursor if editable else Qt.CursorShape.ArrowCursor)
        self.date_badge_btn.setToolTip(
            "Click to edit chart date (hidden in Blind Quiz [A])" if editable else "Chart date (hidden in Blind Quiz [A])"
        )
        if editable:
            self.date_badge_btn.clicked.connect(self.corner_date_clicked.emit)
        self.date_badge_btn.hide()
        self._corner_date_visible_pref = True
        self._corner_date_text = ""

    def current_scale(self) -> float:
        return float(self.transform().m11())

    def visible_image_vp_rect(self) -> QRectF | None:
        """Returns the chart image's bounding rectangle clamped inside the viewport."""
        if self._pixmap_item is None or self._img_w <= 1.0 or self._img_h <= 1.0:
            return None
        tl = self.mapFromScene(QPointF(0.0, 0.0))
        br = self.mapFromScene(QPointF(self._img_w, self._img_h))
        vp = self.viewport().rect()
        left = max(0.0, float(tl.x()))
        top = max(0.0, float(tl.y()))
        right = min(float(vp.width()), float(br.x()))
        bottom = min(float(vp.height()), float(br.y()))
        if right <= left + 4.0 or bottom <= top + 4.0:
            return None
        return QRectF(left, top, right - left, bottom - top)

    def set_price_scale(self, scale: dict | None, trade: dict | None = None):
        self._price_scale = scale
        self._trade_context = trade
        if not scale:
            self._crosshair.clear_cursor()

    def set_calib_mode(self, active: bool):
        self._calib_mode = bool(active and self._can_edit_canvas)
        if self._calib_mode:
            self.setDragMode(QGraphicsView.DragMode.NoDrag)
            self.viewport().setCursor(Qt.CursorShape.CrossCursor)
        else:
            self._apply_cursor_mode()

    def _apply_cursor_mode(self):
        if self._calib_mode or (self._edit_mode and self._active_tool != "select"):
            self.setDragMode(QGraphicsView.DragMode.NoDrag)
            self.viewport().setCursor(Qt.CursorShape.CrossCursor)
        else:
            self.setDragMode(QGraphicsView.DragMode.ScrollHandDrag)
            self.viewport().unsetCursor()

    def begin_inline_edit(self, ann: dict):
        if not self._can_edit_canvas or self._pixmap_item is None:
            return
        self._inline_ann_id = ann["id"]
        if self._inline_ann_id in self._ann_items:
            self._ann_items[self._inline_ann_id].set_inline_editing(True)
        anchor_vp = QPointF(self.mapFromScene(ann_mod.get_inline_edit_anchor(ann, self._img_w, self._img_h)))
        sw = ann_mod.channel_swatch_for(ann.get("channel_id", "ch_execution"), self._channels)
        ph = {
            "callout": "Type note & press Return...",
            "hline": "Level label (e.g. PDH, Invalidation)...",
            "box": "Zone label...",
            "arrow": "Arrow label...",
            "pin": "Pin label...",
            "date": "Date label...",
        }.get(ann.get("kind", "callout"), "Type label...")
        self.inline_editor.open_at(anchor_vp, ann.get("label") or "", ph, sw["hex"])

    def cancel_inline_edit(self):
        if self.inline_editor.isVisible():
            self.inline_editor._committed = True
            self.inline_editor.hide()
        if self._inline_ann_id and self._inline_ann_id in self._ann_items:
            self._ann_items[self._inline_ann_id].set_inline_editing(False)
        self._inline_ann_id = ""

    def _on_inline_committed(self, text: str):
        aid, self._inline_ann_id = self._inline_ann_id, ""
        if aid and aid in self._ann_items:
            self._ann_items[aid].set_inline_editing(False)
        if aid:
            self.inline_text_committed.emit(aid, text)

    def _on_inline_cancelled(self):
        aid, self._inline_ann_id = self._inline_ann_id, ""
        if aid and aid in self._ann_items:
            self._ann_items[aid].set_inline_editing(False)
        if aid:
            self.inline_text_cancelled.emit(aid)

    def set_edit_state(
        self,
        edit_mode: bool,
        tool: str = "select",
        channel_id: str = "ch_execution",
        armed_label: str = "",
        armed_seq: int | None = None,
        default_date_text: str = "",
    ):
        self._edit_mode = bool(edit_mode and self._can_edit_canvas)
        self._active_tool = tool if self._edit_mode else "select"
        self._active_channel_id = channel_id
        self._armed_stamp_label = armed_label
        self._armed_stamp_seq = armed_seq
        self._default_date_text = default_date_text
        self._apply_cursor_mode()
        for item in self._ann_items.values():
            item.set_editable(self._edit_mode and self._active_tool == "select" and not self._calib_mode)

    def set_corner_date(self, text: str, show_pref: bool):
        self._corner_date_text = (text or "").strip()
        self._corner_date_visible_pref = bool(show_pref)
        self._sync_corner_date_badge()

    def _sync_corner_date_badge(self):
        vis = bool(self._pixmap_item is not None and self._show_annotations and self._corner_date_visible_pref and self._corner_date_text)
        if vis:
            self.date_badge_btn.setText(f"{self._corner_date_text}")
            self.date_badge_btn.adjustSize()
            self._reposition_date_badge()
            self.date_badge_btn.show()
            self.date_badge_btn.raise_()
        else:
            self.date_badge_btn.hide()

    def _reposition_date_badge(self):
        if not self.date_badge_btn.text():
            return
        img_rect = self.visible_image_vp_rect()
        if img_rect is not None:
            x = int(max(img_rect.left() + 8.0, img_rect.right() - self.date_badge_btn.width() - 10.0))
            y = int(img_rect.top() + 10.0)
        else:
            x = max(12, self.viewport().width() - self.date_badge_btn.width() - 14)
            y = 12
        self.date_badge_btn.move(x, y)

    def set_pixmap(self, pix: QPixmap | None, empty_text: str = "No chart available") -> tuple[int, int]:
        self.cancel_inline_edit()
        self._crosshair.clear_cursor()
        self._clear_annotation_items()
        self._scene.clear()
        self._pixmap_item = None
        self._img_w = self._img_h = 0.0
        self.resetTransform()

        if pix is None or pix.isNull():
            self._scene.setSceneRect(QRectF(0, 0, 800, 450))
            txt = self._scene.addText(empty_text)
            txt.setDefaultTextColor(QColor("#7D818C"))
            txt.setPos(220, 200)
            self._fit_scale, self._is_fit = 1.0, True
            self.zoom_changed.emit(1.0, True)
            self._sync_corner_date_badge()
            return 0, 0

        item = QGraphicsPixmapItem(pix)
        item.setTransformationMode(Qt.TransformationMode.SmoothTransformation)
        item.setZValue(0.0)
        self._scene.addItem(item)
        self._pixmap_item = item
        self._img_w, self._img_h = float(pix.width()), float(pix.height())
        self._scene.setSceneRect(QRectF(pix.rect()))
        self._is_fit = True
        self._rebuild_annotation_items()
        self._sync_corner_date_badge()
        QTimer.singleShot(0, self.fit_to_screen)
        return pix.width(), pix.height()

    def set_annotations_state(
        self,
        annotations_list: list[dict],
        channels: list[dict],
        show_annotations: bool = True,
        channel_filter_id: str = "",
        selected_ann_id: str = "",
    ):
        self._annotations = copy.deepcopy(annotations_list)
        self._channels = copy.deepcopy(channels)
        self._show_annotations = bool(show_annotations)
        self._channel_filter_id = channel_filter_id or ""
        self._selected_ann_id = selected_ann_id or ""
        self._rebuild_annotation_items()
        self._sync_corner_date_badge()

    def set_selected_annotation(self, ann_id: str):
        self._selected_ann_id = ann_id or ""
        for aid, item in self._ann_items.items():
            item.set_selected_state(aid == self._selected_ann_id)

    def _clear_annotation_items(self):
        for item in list(self._ann_items.values()):
            if item.scene() is self._scene:
                self._scene.removeItem(item)
        self._ann_items.clear()
        if self._drawing_preview_item is not None:
            if self._drawing_preview_item.scene() is self._scene:
                self._scene.removeItem(self._drawing_preview_item)
            self._drawing_preview_item = None

    def _rebuild_annotation_items(self):
        self._clear_annotation_items()
        if self._pixmap_item is None or self._img_w <= 1 or self._img_h <= 1 or not self._show_annotations:
            return
        can_drag = self._edit_mode and self._active_tool == "select" and not self._calib_mode
        for ann in self._annotations:
            if self._channel_filter_id and ann.get("channel_id", "") != self._channel_filter_id:
                continue
            item = ann_mod.VectorAnnotationItem(ann, self._img_w, self._img_h, self._channels, editable=can_drag)
            item.set_selected_state(ann.get("id") == self._selected_ann_id)
            if ann.get("id") == self._inline_ann_id:
                item.set_inline_editing(True)
            item.selected_requested.connect(self._on_item_selected)
            item.double_clicked.connect(self.annotation_double_clicked.emit)
            item.changed.connect(self.annotation_modified.emit)
            self._scene.addItem(item)
            self._ann_items[ann["id"]] = item

    def _on_item_selected(self, ann_id: str):
        self.set_selected_annotation(ann_id)
        self.annotation_selected.emit(ann_id)

    def fit_to_screen(self):
        if self._pixmap_item is None:
            return
        vp = self.viewport().rect()
        if vp.width() <= 10 or vp.height() <= 10:
            return
        self.resetTransform()
        self.fitInView(self._pixmap_item, Qt.AspectRatioMode.KeepAspectRatio)
        self._fit_scale = max(0.05, self.current_scale())
        self._is_fit = True
        self._reposition_date_badge()
        self._crosshair.setGeometry(self.viewport().rect())
        self.zoom_changed.emit(self._fit_scale, True)

    def zoom_to_100(self):
        if self._pixmap_item is None:
            return
        self.resetTransform()
        self.scale(1.0, 1.0)
        self.centerOn(self._pixmap_item)
        self._is_fit = False
        self._reposition_date_badge()
        self.zoom_changed.emit(1.0, False)

    def step_zoom(self, factor: float):
        if self._pixmap_item is None:
            return
        cur = self.current_scale()
        target = max(min(self._fit_scale, 0.25), min(self.MAX_SCALE, cur * factor))
        if abs(target - cur) < 1e-4:
            return
        self.scale(target / cur, target / cur)
        self._is_fit = abs(target - self._fit_scale) < 0.015
        if self._is_fit and factor < 1.0 and target <= self._fit_scale + 0.01:
            self.fit_to_screen()
            return
        self._reposition_date_badge()
        self.zoom_changed.emit(self.current_scale(), self._is_fit)

    def scrollContentsBy(self, dx: int, dy: int):
        super().scrollContentsBy(dx, dy)
        self._reposition_date_badge()

    def wheelEvent(self, event):
        if self._pixmap_item is None:
            event.ignore()
            return
        if self.inline_editor.isVisible():
            self.inline_editor._finish_commit()
        delta = event.angleDelta().y() or event.pixelDelta().y()
        if delta:
            self.step_zoom(1.18 if delta > 0 else (1.0 / 1.18))
            event.accept()

    def _scene_to_norm(self, pt: QPointF) -> tuple[float, float]:
        return max(0.0, min(1.0, pt.x() / max(1.0, self._img_w))), max(0.0, min(1.0, pt.y() / max(1.0, self._img_h)))

    def _update_crosshair_from_vp(self, vp_pt: QPointF):
        if not self._can_edit_canvas or self._pixmap_item is None or not self._price_scale:
            self._crosshair.clear_cursor()
            return
        img_rect = self.visible_image_vp_rect()
        if img_rect is None or not img_rect.contains(vp_pt):
            self._crosshair.clear_cursor()
            return
        sc_pt = self.mapToScene(vp_pt.toPoint())
        if sc_pt.y() < 0.0 or sc_pt.y() > self._img_h:
            self._crosshair.clear_cursor()
            return
        yn = sc_pt.y() / max(1.0, self._img_h)
        price = chart_scale.y_to_price(self._price_scale, yn)
        if price is None:
            self._crosshair.clear_cursor()
            return
        ptxt = chart_scale.format_price(price, int(self._price_scale.get("decimals", 2)))
        m = chart_scale.compute_spatial_metrics(price, self._trade_context)
        role = m.get("trade_role", "")
        tone = "#30D158" if role == "Behind Stop" else ("#FF9F0A" if role == "Ahead of Entry" else "#5AC8FA")
        self._crosshair.set_cursor_readout(vp_pt.y(), ptxt, m.get("summary", ""), tone)
        self._crosshair.raise_()
        if self.date_badge_btn.isVisible():
            self.date_badge_btn.raise_()

    def leaveEvent(self, event):
        self._crosshair.clear_cursor()
        super().leaveEvent(event)

    def mousePressEvent(self, event):
        if self.inline_editor.isVisible():
            self.inline_editor._finish_commit()

        if event.button() == Qt.MouseButton.RightButton and self._can_edit_canvas and self._pixmap_item is not None:
            sc_pos = self.mapToScene(event.position().toPoint())
            nx, ny = self._scene_to_norm(sc_pos)
            self.context_menu_requested.emit(nx, ny)
            event.accept()
            return

        if event.button() == Qt.MouseButton.LeftButton and self._calib_mode and self._pixmap_item is not None:
            sc_pos = self.mapToScene(event.position().toPoint())
            _nx, ny = self._scene_to_norm(sc_pos)
            self.calib_point_clicked.emit(ny)
            event.accept()
            return

        if event.button() == Qt.MouseButton.LeftButton and self._edit_mode and self._pixmap_item is not None and self._active_tool != "select":
            sc_pos = self.mapToScene(event.position().toPoint())
            nx, ny = self._scene_to_norm(sc_pos)

            if self._active_tool == "pin":
                seq = self._armed_stamp_seq if self._armed_stamp_seq is not None else ann_mod.next_sequence_number(self._annotations)
                self.annotation_created.emit(ann_mod.make_annotation("pin", self._active_channel_id, nx, ny, label=self._armed_stamp_label, seq=seq))
                event.accept()
                return

            if self._active_tool == "date":
                lbl = ann_mod.format_date_label(self._default_date_text, "short_time")
                self.annotation_created.emit(ann_mod.make_annotation("date", self._active_channel_id, nx, ny, label=lbl, date_fmt="short_time"))
                event.accept()
                return

            self._draw_start_scene = sc_pos
            self._draw_temp_ann = ann_mod.make_annotation(
                self._active_tool, self._active_channel_id, nx, ny, nx, ny, label=self._armed_stamp_label, seq=self._armed_stamp_seq
            )
            self._drawing_preview_item = ann_mod.VectorAnnotationItem(self._draw_temp_ann, self._img_w, self._img_h, self._channels, editable=False)
            self._drawing_preview_item.set_selected_state(True)
            self._scene.addItem(self._drawing_preview_item)
            event.accept()
            return

        if event.button() == Qt.MouseButton.LeftButton and self._edit_mode and self._active_tool == "select":
            if not isinstance(self.itemAt(event.position().toPoint()), ann_mod.VectorAnnotationItem) and self._selected_ann_id:
                self.set_selected_annotation("")
                self.annotation_selected.emit("")

        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        self._update_crosshair_from_vp(event.position())
        if self._draw_start_scene is not None and self._draw_temp_ann is not None and self._drawing_preview_item is not None:
            nx, ny = self._scene_to_norm(self.mapToScene(event.position().toPoint()))
            self._draw_temp_ann["x2"] = nx
            self._draw_temp_ann["y2"] = self._draw_temp_ann["y1"] if self._draw_temp_ann["kind"] == "hline" else ny
            self._drawing_preview_item.update_ann(self._draw_temp_ann)
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton and self._draw_start_scene is not None and self._draw_temp_ann is not None:
            sc_pos = self.mapToScene(event.position().toPoint())
            dist_px = ((sc_pos.x() - self._draw_start_scene.x()) ** 2 + (sc_pos.y() - self._draw_start_scene.y()) ** 2) ** 0.5
            nx, ny = self._scene_to_norm(sc_pos)
            kind = self._draw_temp_ann["kind"]

            if self._drawing_preview_item is not None:
                if self._drawing_preview_item.scene() is self._scene:
                    self._scene.removeItem(self._drawing_preview_item)
                self._drawing_preview_item = None

            final_ann = self._draw_temp_ann
            self._draw_start_scene = self._draw_temp_ann = None

            if kind == "callout":
                if dist_px < 14.0:
                    ox = 0.08 if final_ann["x1"] < 0.80 else -0.08
                    oy = -0.075 if final_ann["y1"] > 0.16 else 0.075
                    final_ann["x2"] = max(0.05, min(0.95, final_ann["x1"] + ox))
                    final_ann["y2"] = max(0.05, min(0.95, final_ann["y1"] + oy))
                else:
                    final_ann["x2"], final_ann["y2"] = nx, ny
            elif kind == "hline":
                if dist_px < 18.0:
                    final_ann["x1"], final_ann["x2"], final_ann["y2"] = 0.0, 1.0, final_ann["y1"]
                else:
                    final_ann["x2"], final_ann["y2"] = nx, final_ann["y1"]
            elif kind in ("arrow", "box"):
                if dist_px < 12.0:
                    final_ann["x2"] = min(0.96, final_ann["x1"] + 0.09)
                    final_ann["y2"] = min(0.96, final_ann["y1"] + (0.06 if kind == "box" else -0.06))
                else:
                    final_ann["x2"], final_ann["y2"] = nx, ny

            self.annotation_created.emit(final_ann)
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def mouseDoubleClickEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            if isinstance(self.itemAt(event.position().toPoint()), ann_mod.VectorAnnotationItem):
                super().mouseDoubleClickEvent(event)
                return
            if not self._edit_mode or self._active_tool == "select":
                self.fit_to_screen()
                event.accept()
                return
        super().mouseDoubleClickEvent(event)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._crosshair.setGeometry(self.viewport().rect())
        self._reposition_date_badge()
        if self._is_fit and self._pixmap_item is not None:
            self.fit_to_screen()
