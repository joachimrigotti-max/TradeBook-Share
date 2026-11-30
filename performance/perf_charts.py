from __future__ import annotations

import math

from PySide6.QtCore import QEasingCurve, QPointF, QRectF, Qt, QVariantAnimation, Signal
from PySide6.QtGui import (
    QColor,
    QFont,
    QFontDatabase,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
    QRadialGradient,
)
from PySide6.QtWidgets import QFrame, QSizePolicy, QWidget

CHAMPAGNE = QColor("#D6B98C")
CHAMPAGNE_SOFT = QColor("#B99C72")
PLATINUM = QColor("#E4E4E7")
SILVER_MUTED = QColor("#8D92A0")
SAGE = QColor("#6EBF8B")
AMBER_MUTED = QColor("#D9A05B")
TERRACOTTA = QColor("#D46A6A")
ICE_PLATINUM = QColor("#9BBBD4")

_FONT_CACHE: dict[str, str] = {}


def pick_font_family(role: str) -> str:
    if role in _FONT_CACHE:
        return _FONT_CACHE[role]
    try:
        avail = set(QFontDatabase.families())
    except Exception:
        avail = set()
    if role == "serif":
        candidates = ("New York", "New York Large", "Iowan Old Style", "Baskerville", "Georgia")
    elif role == "mono":
        candidates = ("SF Mono", "Menlo", "Monaco", "Courier New")
    else:
        candidates = ("SF Pro Text", "SF Pro Display", "Helvetica Neue", "Arial")
    chosen = next((c for c in candidates if c in avail), "")
    _FONT_CACHE[role] = chosen
    return chosen


def make_font(role: str, px: int, weight: QFont.Weight = QFont.Weight.Normal, tracking: float = 0.0) -> QFont:
    fam = pick_font_family(role)
    f = QFont(fam) if fam else QFont()
    f.setPixelSize(px)
    f.setWeight(weight)
    if tracking != 0.0:
        f.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, tracking)
    return f


def _desat_tone_color(tone: str) -> QColor:
    return {
        "red": TERRACOTTA,
        "amber": AMBER_MUTED,
        "green": SAGE,
        "blue": CHAMPAGNE,
        "neutral": ICE_PLATINUM,
    }.get(str(tone or "").lower(), CHAMPAGNE)


class TopLitSlab(QFrame):
    def __init__(self, radius: int = 20, ambient_glow: bool = False, parent: QWidget | None = None):
        super().__init__(parent)
        self._radius = float(radius)
        self._ambient_glow = ambient_glow
        self.setObjectName("TopLitSlab")
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setStyleSheet("QFrame#TopLitSlab { background: transparent; border: none; }")

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        w, h = float(self.width()), float(self.height())
        rect = QRectF(0.75, 0.75, max(2.0, w - 1.5), max(2.0, h - 1.5))

        path = QPainterPath()
        path.addRoundedRect(rect, self._radius, self._radius)

        bg_grad = QLinearGradient(0.0, 0.0, 0.0, h)
        bg_grad.setColorAt(0.0, QColor("#151821"))
        bg_grad.setColorAt(0.45, QColor("#10131A"))
        bg_grad.setColorAt(1.0, QColor("#0D0F15"))
        p.fillPath(path, bg_grad)

        if self._ambient_glow:
            rad = QRadialGradient(w * 0.22, 0.0, max(w * 0.55, 280.0))
            rad.setColorAt(0.0, QColor(214, 185, 140, 18))
            rad.setColorAt(0.55, QColor(155, 187, 212, 7))
            rad.setColorAt(1.0, QColor(0, 0, 0, 0))
            p.fillPath(path, rad)

        bd_grad = QLinearGradient(0.0, 0.0, 0.0, h)
        bd_grad.setColorAt(0.0, QColor(255, 255, 255, 34))
        bd_grad.setColorAt(0.22, QColor(255, 255, 255, 15))
        bd_grad.setColorAt(1.0, QColor(255, 255, 255, 6))
        p.setPen(QPen(bd_grad, 1.0))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawPath(path)
        p.end()


class ProfileSignatureEmblem(QWidget):
    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self._kolbe: list[int] = [5, 5, 5, 5]
        self._b5: list[float] = [50.0, 50.0, 50.0, 50.0, 50.0]
        self._mo_label: str = "—"
        self.setFixedSize(268, 214)
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)

    def set_profile_data(self, kolbe_scores: list[int], b5_pcts: list[float], mo_label: str = "") -> None:
        if len(kolbe_scores) == 4:
            self._kolbe = [max(1, min(10, int(v))) for v in kolbe_scores]
        if len(b5_pcts) == 5:
            self._b5 = [max(4.0, min(98.0, float(v))) for v in b5_pcts]
        self._mo_label = str(mo_label or "—")
        self.update()

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        w, h = float(self.width()), float(self.height())
        cx, cy = w / 2.0, h / 2.0
        max_r = min(w, h) * 0.40

        glow = QRadialGradient(cx, cy, max_r * 1.44)
        glow.setColorAt(0.0, QColor(214, 185, 140, 28))
        glow.setColorAt(0.55, QColor(214, 185, 140, 8))
        glow.setColorAt(1.0, QColor(0, 0, 0, 0))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(glow)
        p.drawEllipse(QPointF(cx, cy), max_r * 1.44, max_r * 1.44)

        for mult, alpha in ((1.0, 28), (0.68, 18), (0.36, 13)):
            r = max_r * mult
            p.setPen(QPen(QColor(255, 255, 255, alpha), 1.0))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawEllipse(QPointF(cx, cy), r, r)

        for idx in range(24):
            ang = math.radians(idx * 15.0)
            r0 = max_r * (0.93 if idx % 6 == 0 else 0.965)
            r1 = max_r
            alpha = 52 if idx % 6 == 0 else 20
            p.setPen(QPen(QColor(255, 255, 255, alpha), 1.0))
            p.drawLine(
                QPointF(cx + math.cos(ang) * r0, cy + math.sin(ang) * r0),
                QPointF(cx + math.cos(ang) * r1, cy + math.sin(ang) * r1),
            )

        b5_pts = []
        for i, pct in enumerate(self._b5):
            ang = math.radians(-90.0 + i * 72.0)
            r = max_r * (0.20 + 0.72 * (pct / 100.0))
            b5_pts.append(QPointF(cx + math.cos(ang) * r, cy + math.sin(ang) * r))
        if b5_pts:
            b5_path = QPainterPath()
            b5_path.moveTo(b5_pts[0])
            for pt in b5_pts[1:]:
                b5_path.lineTo(pt)
            b5_path.closeSubpath()
            p.setPen(QPen(QColor(228, 228, 231, 74), 1.1))
            p.setBrush(QColor(228, 228, 231, 12))
            p.drawPath(b5_path)

        k_labels = ("FF", "FT", "QS", "IM")
        k_angles = (-90.0, 0.0, 90.0, 180.0)
        k_pts = []
        for score, deg in zip(self._kolbe, k_angles):
            ang = math.radians(deg)
            r = max_r * (0.18 + 0.78 * (score / 10.0))
            k_pts.append(QPointF(cx + math.cos(ang) * r, cy + math.sin(ang) * r))

        if k_pts:
            k_path = QPainterPath()
            k_path.moveTo(k_pts[0])
            for pt in k_pts[1:]:
                k_path.lineTo(pt)
            k_path.closeSubpath()
            p.setPen(QPen(CHAMPAGNE, 1.6))
            p.setBrush(QColor(214, 185, 140, 30))
            p.drawPath(k_path)

            for pt, lbl, deg in zip(k_pts, k_labels, k_angles):
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(CHAMPAGNE)
                p.drawEllipse(pt, 3.6, 3.6)

                ang = math.radians(deg)
                lx = cx + math.cos(ang) * (max_r + 18.0)
                ly = cy + math.sin(ang) * (max_r + 18.0)
                p.setFont(make_font("mono", 10, QFont.Weight.DemiBold, tracking=0.9))
                p.setPen(QColor("#8D92A0"))
                p.drawText(QRectF(lx - 20.0, ly - 9.0, 40.0, 18.0), Qt.AlignmentFlag.AlignCenter, lbl)

        pill_rect = QRectF(cx - 38.0, cy - 12.0, 76.0, 24.0)
        p.setPen(QPen(QColor(214, 185, 140, 52), 0.9))
        p.setBrush(QColor(9, 10, 13, 232))
        p.drawRoundedRect(pill_rect, 11.0, 11.0)
        p.setFont(make_font("mono", 11, QFont.Weight.DemiBold, tracking=1.0))
        p.setPen(QColor("#F5F4F0"))
        p.drawText(pill_rect, Qt.AlignmentFlag.AlignCenter, self._mo_label)
        p.end()


class ReadinessRingWidget(QWidget):
    def __init__(self, size: int = 44, stroke: int = 4, parent: QWidget | None = None):
        super().__init__(parent)
        self._pct: float | None = None
        self._center_text: str = "—"
        self._sub_text: str = ""
        self._accent = CHAMPAGNE
        self._stroke = stroke
        self.setFixedSize(size, size)
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)

    def set_data(self, pct: float | None, center_text: str, sub_text: str = "", accent: str = "#D6B98C") -> None:
        self._pct = None if pct is None else max(0.0, min(100.0, float(pct)))
        self._center_text = str(center_text or "—")
        self._sub_text = str(sub_text or "")
        self._accent = QColor(accent)
        self.update()

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        w, h = float(self.width()), float(self.height())
        pad = self._stroke / 2.0 + 2.0
        rect = QRectF(pad, pad, max(8.0, w - 2.0 * pad), max(8.0, h - 2.0 * pad))

        p.setPen(QPen(QColor(255, 255, 255, 22), self._stroke, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        p.drawArc(rect, 0, 360 * 16)

        if self._pct is not None and self._pct > 0.0:
            p.setPen(QPen(self._accent, self._stroke, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            span = int(round(-(self._pct / 100.0) * 360.0 * 16.0))
            p.drawArc(rect, 90 * 16, span)

        p.setFont(make_font("mono", 12 if w < 60 else 15, QFont.Weight.DemiBold))
        p.setPen(QColor("#ECECE8"))
        p.drawText(QRectF(0, 0, w, h), Qt.AlignmentFlag.AlignCenter, self._center_text)
        p.end()


class RiskArcGaugeWidget(QWidget):
    def __init__(self, width: int = 152, height: int = 118, parent: QWidget | None = None):
        super().__init__(parent)
        self._score: float | None = None
        self._title: str = "RISK"
        self._sub: str = ""
        self._accent = CHAMPAGNE
        self._active = False
        self.setFixedSize(width, height)
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)

    def set_gauge(self, score: float | None, title: str, tone: str = "amber", sub: str = "", active: bool = False) -> None:
        self._score = None if score is None else max(0.0, min(100.0, float(score)))
        self._title = str(title or "").upper()
        self._sub = str(sub or "")
        self._accent = _desat_tone_color(tone)
        self._active = active
        self.update()

    def set_active(self, active: bool) -> None:
        if self._active != active:
            self._active = active
            self.update()

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        w, h = float(self.width()), float(self.height())
        stroke = 6.0 if self._active else 5.0
        diam = min(w - 32.0, h * 1.04)
        cx, cy = w / 2.0, h * 0.47
        rect = QRectF(cx - diam / 2.0, cy - diam / 2.0, diam, diam)

        if self._active:
            glow = QRadialGradient(cx, cy, diam * 0.72)
            glow.setColorAt(0.0, QColor(self._accent.red(), self._accent.green(), self._accent.blue(), 36))
            glow.setColorAt(1.0, QColor(0, 0, 0, 0))
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(glow)
            p.drawEllipse(QPointF(cx, cy), diam * 0.72, diam * 0.72)

        p.setPen(QPen(QColor(255, 255, 255, 20), stroke, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        p.drawArc(rect, int(210 * 16), int(-240 * 16))

        if self._score is not None and self._score > 0.0:
            arc_col = self._accent if self._active else QColor(255, 255, 255, 76)
            p.setPen(QPen(arc_col, stroke, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            val_span = int(round(-(self._score / 100.0) * 240.0 * 16.0))
            p.drawArc(rect, int(210 * 16), val_span)

        p.setFont(make_font("mono", 21, QFont.Weight.DemiBold))
        p.setPen(QColor("#F3F2EE") if self._active else QColor("#B8BCC7"))
        txt = f"{self._score:.0f}" if self._score is not None else "—"
        p.drawText(QRectF(0, cy - 17.0, w, 26.0), Qt.AlignmentFlag.AlignCenter, txt)

        if self._sub:
            p.setFont(make_font("sans", 10, QFont.Weight.DemiBold))
            p.setPen(self._accent if self._active else QColor("#747A8A"))
            p.drawText(QRectF(0, cy + 9.0, w, 15.0), Qt.AlignmentFlag.AlignCenter, self._sub)

        p.setFont(make_font("mono", 10, QFont.Weight.DemiBold, tracking=0.9))
        p.setPen(QColor("#ECECE8") if self._active else QColor("#858A99"))
        p.drawText(QRectF(2.0, h - 19.0, w - 4.0, 17.0), Qt.AlignmentFlag.AlignCenter, self._title)
        p.end()


class InteractiveKolbeChart(QWidget):
    item_selected = Signal(str)

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self._modes: list[dict] = []
        self._selected_key: str = ""
        self._hover_key: str = ""
        self._hit_rects: list[tuple[str, QRectF]] = []
        self._spot_idx: float = 0.0
        self._anim = QVariantAnimation(self)
        self._anim.setDuration(210)
        self._anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._anim.valueChanged.connect(self._on_spot_step)
        self.setMouseTracking(True)
        self.setMinimumHeight(278)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)

    def _on_spot_step(self, val) -> None:
        self._spot_idx = float(val)
        self.update()

    def _animate_to(self, key: str) -> None:
        idx = next((i for i, m in enumerate(self._modes) if str(m.get("key") or "") == key), 0)
        self._anim.stop()
        self._anim.setStartValue(self._spot_idx)
        self._anim.setEndValue(float(idx))
        self._anim.start()

    def set_modes(self, modes: list[dict], selected_key: str = "") -> None:
        self._modes = list(modes or [])[:4]
        if selected_key:
            self._selected_key = selected_key
        elif self._modes and self._selected_key not in {m.get("key") for m in self._modes}:
            self._selected_key = str(self._modes[0].get("key") or "")
        idx = next((i for i, m in enumerate(self._modes) if str(m.get("key") or "") == self._selected_key), 0)
        self._spot_idx = float(idx)
        self.update()

    def set_selected(self, key: str) -> None:
        if key != self._selected_key:
            self._selected_key = key
            self._animate_to(key)

    def mouseMoveEvent(self, event) -> None:
        pos = event.position()
        hit = next((k for k, r in self._hit_rects if r.contains(pos)), "")
        if hit != self._hover_key:
            self._hover_key = hit
            self.setCursor(Qt.CursorShape.PointingHandCursor if hit else Qt.CursorShape.ArrowCursor)
            self.update()
        super().mouseMoveEvent(event)

    def leaveEvent(self, event) -> None:
        self._hover_key = ""
        self.setCursor(Qt.CursorShape.ArrowCursor)
        self.update()
        super().leaveEvent(event)

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            pos = event.position()
            for k, rect in self._hit_rects:
                if rect.contains(pos):
                    self._selected_key = k
                    self._animate_to(k)
                    self.item_selected.emit(k)
                    event.accept()
                    return
        super().mousePressEvent(event)

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        w, h = float(self.width()), float(self.height())
        top_pad = 34.0
        bot_pad = 58.0
        plot_h = max(110.0, h - top_pad - bot_pad)

        for z_val, z_name in ((6.5, "INITIATE"), (3.5, "REACT")):
            y = top_pad + plot_h * (1.0 - (z_val / 10.0))
            p.setPen(QPen(QColor(255, 255, 255, 16), 1.0, Qt.PenStyle.DashLine))
            p.drawLine(QPointF(4.0, y), QPointF(w - 8.0, y))
            p.setFont(make_font("mono", 9, QFont.Weight.DemiBold, tracking=1.1))
            p.setPen(QColor(255, 255, 255, 64))
            p.drawText(QRectF(4.0, y - 14.0, 82.0, 13.0), Qt.AlignmentFlag.AlignLeft, z_name)

        self._hit_rects = []
        if not self._modes:
            p.end()
            return

        left_m = 74.0
        usable_w = max(200.0, w - left_m - 12.0)
        slot_w = usable_w / len(self._modes)
        bar_w = min(50.0, slot_w * 0.42)

        spot_x = left_m + self._spot_idx * slot_w
        spot_rect = QRectF(spot_x + 6.0, 4.0, slot_w - 12.0, h - 8.0)
        spot_grad = QLinearGradient(spot_rect.left(), spot_rect.top(), spot_rect.left(), spot_rect.bottom())
        spot_grad.setColorAt(0.0, QColor(214, 185, 140, 22))
        spot_grad.setColorAt(0.75, QColor(214, 185, 140, 8))
        spot_grad.setColorAt(1.0, QColor(214, 185, 140, 2))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(spot_grad)
        p.drawRoundedRect(spot_rect, 15.0, 15.0)

        p.setBrush(QColor(214, 185, 140, 155))
        p.drawRoundedRect(QRectF(spot_rect.center().x() - 16.0, spot_rect.top(), 32.0, 2.5), 1.2, 1.2)

        for i, m in enumerate(self._modes):
            key = str(m.get("key") or m.get("mode") or "")
            val = max(0.0, min(10.0, float(m.get("score") or 0.0)))
            is_sel = (key == self._selected_key)
            is_hov = (key == self._hover_key)

            sx = left_m + i * slot_w
            self._hit_rects.append((key, QRectF(sx + 4.0, 4.0, slot_w - 8.0, h - 8.0)))

            if is_hov and not is_sel:
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(QColor(255, 255, 255, 10))
                p.drawRoundedRect(QRectF(sx + 6.0, 4.0, slot_w - 12.0, h - 8.0), 15.0, 15.0)

            cx = sx + slot_w / 2.0
            bh = max(12.0, (val / 10.0) * plot_h)
            bx = cx - bar_w / 2.0
            by = top_pad + plot_h - bh

            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(255, 255, 255, 11))
            p.drawRoundedRect(QRectF(bx, top_pad, bar_w, plot_h), 8.0, 8.0)

            if is_sel:
                bar_grad = QLinearGradient(bx, by, bx, top_pad + plot_h)
                bar_grad.setColorAt(0.0, QColor("#E7CCA2"))
                bar_grad.setColorAt(0.65, QColor("#C6A678"))
                bar_grad.setColorAt(1.0, QColor(175, 145, 102, 170))
                p.setBrush(bar_grad)
            else:
                bar_grad = QLinearGradient(bx, by, bx, top_pad + plot_h)
                bar_grad.setColorAt(0.0, QColor(255, 255, 255, 66 if is_hov else 46))
                bar_grad.setColorAt(1.0, QColor(255, 255, 255, 26 if is_hov else 18))
                p.setBrush(bar_grad)
            p.drawRoundedRect(QRectF(bx, by, bar_w, bh), 8.0, 8.0)

            p.setFont(make_font("mono", 14, QFont.Weight.DemiBold))
            p.setPen(QColor("#F3F2EE") if is_sel else QColor("#858A99"))
            p.drawText(QRectF(cx - 26.0, max(6.0, by - 23.0), 52.0, 18.0), Qt.AlignmentFlag.AlignCenter, f"{int(val)}")

            p.setFont(make_font("sans", 13, QFont.Weight.DemiBold if is_sel else QFont.Weight.Medium))
            p.setPen(QColor("#F3F2EE") if is_sel else QColor("#969BA8"))
            p.drawText(QRectF(sx, top_pad + plot_h + 11.0, slot_w, 18.0), Qt.AlignmentFlag.AlignCenter, str(m.get("name") or key))

            p.setFont(make_font("mono", 10, QFont.Weight.Medium, tracking=0.7))
            p.setPen(CHAMPAGNE if is_sel else QColor("#676C7A"))
            p.drawText(QRectF(sx, top_pad + plot_h + 31.0, slot_w, 15.0), Qt.AlignmentFlag.AlignCenter, str(m.get("strength") or "").upper())

        p.end()


class InteractiveDivergingTraits(QWidget):
    item_selected = Signal(str)

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self._rows: list[dict] = []
        self._selected_key: str = ""
        self._hover_key: str = ""
        self._hit_rects: list[tuple[str, QRectF]] = []
        self._spot_idx: float = 0.0
        self._anim = QVariantAnimation(self)
        self._anim.setDuration(200)
        self._anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._anim.valueChanged.connect(self._on_spot_step)
        self.setMouseTracking(True)
        self.setMinimumHeight(278)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)

    def _on_spot_step(self, val) -> None:
        self._spot_idx = float(val)
        self.update()

    def _animate_to(self, key: str) -> None:
        idx = next((i for i, r in enumerate(self._rows) if str(r.get("key") or "") == key), 0)
        self._anim.stop()
        self._anim.setStartValue(self._spot_idx)
        self._anim.setEndValue(float(idx))
        self._anim.start()

    def set_traits(self, rows: list[dict], selected_key: str = "") -> None:
        self._rows = list(rows or [])
        if selected_key:
            self._selected_key = selected_key
        elif self._rows and self._selected_key not in {r.get("key") for r in self._rows}:
            self._selected_key = str(self._rows[0].get("key") or "")
        idx = next((i for i, r in enumerate(self._rows) if str(r.get("key") or "") == self._selected_key), 0)
        self._spot_idx = float(idx)
        self.setMinimumHeight(max(276, len(self._rows) * 54 + 8))
        self.update()

    def set_selected(self, key: str) -> None:
        if key != self._selected_key:
            self._selected_key = key
            self._animate_to(key)

    def mouseMoveEvent(self, event) -> None:
        pos = event.position()
        hit = next((k for k, r in self._hit_rects if r.contains(pos)), "")
        if hit != self._hover_key:
            self._hover_key = hit
            self.setCursor(Qt.CursorShape.PointingHandCursor if hit else Qt.CursorShape.ArrowCursor)
            self.update()
        super().mouseMoveEvent(event)

    def leaveEvent(self, event) -> None:
        self._hover_key = ""
        self.setCursor(Qt.CursorShape.ArrowCursor)
        self.update()
        super().leaveEvent(event)

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            pos = event.position()
            for k, rect in self._hit_rects:
                if rect.contains(pos):
                    self._selected_key = k
                    self._animate_to(k)
                    self.item_selected.emit(k)
                    event.accept()
                    return
        super().mousePressEvent(event)

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        w, h = float(self.width()), float(self.height())
        self._hit_rects = []
        if not self._rows:
            p.end()
            return

        label_w = 148.0
        right_w = 98.0
        bar_x = label_w + 12.0
        bar_w = max(140.0, w - bar_x - right_w - 16.0)
        mid_x = bar_x + bar_w / 2.0
        half_w = bar_w / 2.0
        row_h = h / len(self._rows)

        sy = self._spot_idx * row_h
        srect = QRectF(2.0, sy + 2.0, w - 4.0, row_h - 4.0)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(214, 185, 140, 18))
        p.drawRoundedRect(srect, 12.0, 12.0)
        p.setBrush(QColor(214, 185, 140, 155))
        p.drawRoundedRect(QRectF(2.0, sy + 13.0, 3.0, row_h - 26.0), 1.5, 1.5)

        p.setPen(QPen(QColor(255, 255, 255, 36), 1.0, Qt.PenStyle.DashLine))
        p.drawLine(QPointF(mid_x, 8.0), QPointF(mid_x, h - 8.0))

        for i, r in enumerate(self._rows):
            key = str(r.get("key") or "")
            is_sel = (key == self._selected_key)
            is_hov = (key == self._hover_key)
            y_top = i * row_h
            self._hit_rects.append((key, QRectF(2.0, y_top + 2.0, w - 4.0, row_h - 4.0)))

            if is_hov and not is_sel:
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(QColor(255, 255, 255, 10))
                p.drawRoundedRect(QRectF(2.0, y_top + 2.0, w - 4.0, row_h - 4.0), 12.0, 12.0)

            y_bar = y_top + row_h * 0.44
            pct = max(0.0, min(100.0, float(r.get("pct") or 50.0)))
            ord_txt = str(r.get("ord_label") or f"{pct:.0f}%")
            band = str(r.get("band") or "")
            accent = _desat_tone_color(str(r.get("tone") or "blue"))

            p.setFont(make_font("sans", 14, QFont.Weight.DemiBold if is_sel else QFont.Weight.Medium))
            p.setPen(QColor("#F3F2EE") if is_sel else QColor("#A2A7B5"))
            p.drawText(QRectF(16.0, y_top, label_w - 14.0, row_h), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, str(r.get("name") or ""))

            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(255, 255, 255, 13))
            p.drawRoundedRect(QRectF(bar_x, y_bar - 4.0, bar_w, 8.0), 4.0, 4.0)

            delta = (pct - 50.0) / 50.0
            span_w = max(6.0, abs(delta) * half_w)
            p.setBrush(accent if is_sel else QColor(255, 255, 255, 66 if is_hov else 46))
            if delta >= 0:
                p.drawRoundedRect(QRectF(mid_x, y_bar - 4.0, span_w, 8.0), 4.0, 4.0)
            else:
                p.drawRoundedRect(QRectF(mid_x - span_w, y_bar - 4.0, span_w, 8.0), 4.0, 4.0)

            p.setFont(make_font("mono", 9, QFont.Weight.Medium, tracking=0.5))
            p.setPen(QColor("#787D8B") if is_sel else QColor("#565B6A"))
            p.drawText(QRectF(bar_x, y_bar + 8.0, half_w - 4.0, 14.0), Qt.AlignmentFlag.AlignLeft, str(r.get("left_pole") or "").upper())
            p.drawText(QRectF(mid_x + 4.0, y_bar + 8.0, half_w - 4.0, 14.0), Qt.AlignmentFlag.AlignRight, str(r.get("right_pole") or "").upper())

            p.setFont(make_font("mono", 12, QFont.Weight.DemiBold))
            p.setPen(accent if is_sel else QColor("#858A99"))
            p.drawText(QRectF(bar_x + bar_w + 10.0, y_top, right_w - 12.0, row_h), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight, f"{ord_txt} · {band}")

        p.end()
