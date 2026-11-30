from __future__ import annotations

import math

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QBrush, QColor, QFont, QPainter, QPainterPath, QPen, QPolygonF
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

SEGMENT_COLORS: dict[str, str] = {
    "Textbook": "#30D158",
    "Structural": "#30D158",
    "Target Hit": "#30D158",
    "Trailed Well": "#34C759",
    "Right-Sized": "#30D158",
    "Anticipated": "#FF9F0A",
    "Late": "#FFB340",
    "Too Tight": "#FF9F0A",
    "Too Wide": "#FFD60A",
    "Cut Early": "#FF9F0A",
    "Undersized": "#FF9F0A",
    "Failed to Add": "#FFD60A",
    "Chased": "#FF453A",
    "Moved/Ignored": "#FF453A",
    "Held Too Long": "#FF453A",
    "Oversized": "#FF453A",
}


class _StackedBarCanvas(QWidget):
    """Smooth rounded horizontal stacked bar rendered with QPainter."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._segments: list[tuple[str, int, float, QColor]] = []
        self.setFixedHeight(22)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

    def set_segments(self, segments: list[tuple[str, int, float]]):
        self._segments = [
            (label, cnt, pct, QColor(SEGMENT_COLORS.get(label, "#64B5F6")))
            for label, cnt, pct in segments
            if cnt > 0
        ]
        self.update()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        w, h = float(self.width()), float(self.height())
        if w <= 4 or h <= 4:
            return

        clip = QPainterPath()
        clip.addRoundedRect(QRectF(0.0, 0.0, w, h), 6.0, 6.0)
        painter.setClipPath(clip)
        painter.fillRect(QRectF(0.0, 0.0, w, h), QColor("#1E212A"))

        if not self._segments:
            painter.setPen(QColor("#6E727D"))
            font = QFont()
            font.setPointSize(10)
            painter.setFont(font)
            painter.drawText(QRectF(0.0, 0.0, w, h), Qt.AlignmentFlag.AlignCenter, "No execution pills logged yet")
            return

        x = 0.0
        gap = 2.0
        usable_w = max(1.0, w - gap * max(0, len(self._segments) - 1))

        font = QFont()
        font.setPointSize(10)
        font.setWeight(QFont.Weight.DemiBold)
        painter.setFont(font)

        for idx, (label, cnt, pct, color) in enumerate(self._segments):
            seg_w = usable_w * (pct / 100.0)
            if idx == len(self._segments) - 1:
                seg_w = max(0.0, w - x)
            rect = QRectF(x, 0.0, seg_w, h)
            painter.fillRect(rect, color)

            if seg_w >= 46:
                painter.setPen(QColor("#0D0E12") if color.lightness() > 145 else QColor("#FFFFFF"))
                painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, f"{pct:.0f}%")

            x += seg_w + gap


class ExecutionDistributionCard(QFrame):
    ROW_META = [
        ("entry_tag", "ENTRY"),
        ("stop_tag", "STOP LOSS"),
        ("exit_tag", "EXIT"),
        ("size_tag", "SIZING"),
    ]

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("BentoCard")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 16, 18, 16)
        layout.setSpacing(14)

        hdr = QLabel("Execution Pill Distribution")
        hdr.setObjectName("CardTitle")
        sub = QLabel("Percentage breakdown of your Entry, Stop, Exit, and Sizing execution tags.")
        sub.setObjectName("CardMeta")
        layout.addWidget(hdr)
        layout.addWidget(sub)

        self._bars: dict[str, _StackedBarCanvas] = {}
        self._legends: dict[str, QLabel] = {}

        for key, label in self.ROW_META:
            row_wrap = QVBoxLayout()
            row_wrap.setSpacing(5)

            top = QHBoxLayout()
            lbl = QLabel(label)
            lbl.setObjectName("BentoSectionLabel")
            leg = QLabel("—")
            leg.setObjectName("CardMeta")
            leg.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            top.addWidget(lbl)
            top.addStretch()
            top.addWidget(leg)
            row_wrap.addLayout(top)

            bar = _StackedBarCanvas()
            row_wrap.addWidget(bar)

            self._bars[key] = bar
            self._legends[key] = leg
            layout.addLayout(row_wrap)

        layout.addStretch()

    def set_distributions(self, dist: dict[str, list[tuple[str, int, float]]]):
        for key, _label in self.ROW_META:
            items = dist.get(key, [])
            self._bars[key].set_segments(items)

            parts = []
            for opt, cnt, pct in items:
                if cnt > 0:
                    col = SEGMENT_COLORS.get(opt, "#C7C7CC")
                    parts.append(f"<span style='color:{col}; font-weight:600;'>●</span> {opt} {pct:.0f}% ({cnt})")
            self._legends[key].setText("   ".join(parts) if parts else "No tags logged")


class MentalStateCard(QFrame):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("BentoCard")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 16, 18, 16)
        layout.setSpacing(12)

        hdr = QLabel("Mental State Performance (A / B / C-Game)")
        hdr.setObjectName("CardTitle")
        sub = QLabel("Compare expectancy across focus levels to see where you generate or leak edge.")
        sub.setObjectName("CardMeta")
        layout.addWidget(hdr)
        layout.addWidget(sub)

        self._rows: dict[str, tuple[QLabel, QLabel, QLabel, QLabel]] = {}
        tones = {
            "A-Game": ("#30D158", "rgba(48, 209, 88, 0.14)", "rgba(48, 209, 88, 0.36)"),
            "B-Game": ("#FF9F0A", "rgba(255, 159, 10, 0.14)", "rgba(255, 159, 10, 0.36)"),
            "C-Game": ("#FF453A", "rgba(255, 69, 58, 0.14)", "rgba(255, 69, 58, 0.36)"),
        }

        for state in ("A-Game", "B-Game", "C-Game"):
            fg, bg, bd = tones[state]
            card = QFrame()
            card.setObjectName("MentalRowCard")
            card.setStyleSheet(
                "QFrame#MentalRowCard { background-color: #111319; border: 1px solid rgba(255,255,255,0.08); border-radius: 10px; }"
            )
            hl = QHBoxLayout(card)
            hl.setContentsMargins(14, 11, 14, 11)
            hl.setSpacing(12)

            badge = QLabel(state)
            badge.setFixedWidth(74)
            badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
            badge.setStyleSheet(
                f"background-color: {bg}; color: {fg}; border: 1px solid {bd}; "
                "border-radius: 7px; padding: 4px 8px; font-size: 12px; font-weight: 700;"
            )

            cnt_lbl = QLabel("0 trades")
            cnt_lbl.setStyleSheet("color: #AEAEB2; font-size: 12px; background: transparent; border: none;")

            wr_lbl = QLabel("WR: —")
            wr_lbl.setStyleSheet("color: #D8D8DF; font-size: 12px; font-weight: 600; background: transparent; border: none;")

            avg_r_lbl = QLabel("Avg: —")
            avg_r_lbl.setStyleSheet("color: #AEAEB2; font-size: 12px; background: transparent; border: none;")

            net_r_lbl = QLabel("—")
            net_r_lbl.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            net_r_lbl.setStyleSheet("color: #F5F5F7; font-size: 15px; font-weight: 700; background: transparent; border: none;")

            hl.addWidget(badge)
            hl.addWidget(cnt_lbl)
            hl.addSpacing(6)
            hl.addWidget(wr_lbl)
            hl.addSpacing(6)
            hl.addWidget(avg_r_lbl)
            hl.addStretch()
            hl.addWidget(net_r_lbl)

            self._rows[state] = (cnt_lbl, wr_lbl, avg_r_lbl, net_r_lbl)
            layout.addWidget(card)

        layout.addStretch()

    def set_data(self, rows: list[dict]):
        by_state = {r["state"]: r for r in rows}
        for state, (cnt_lbl, wr_lbl, avg_r_lbl, net_r_lbl) in self._rows.items():
            d = by_state.get(state)
            if not d or d["total"] == 0:
                cnt_lbl.setText("0 trades")
                wr_lbl.setText("WR: —")
                avg_r_lbl.setText("Avg: —")
                net_r_lbl.setText("—")
                net_r_lbl.setStyleSheet("color: #6E727D; font-size: 15px; font-weight: 700; background: transparent; border: none;")
                continue

            cnt_lbl.setText(f"{d['total']} {'trade' if d['total'] == 1 else 'trades'}")
            wr_lbl.setText(f"WR: {d['win_rate']:.0f}%")
            avg_r_lbl.setText(f"Avg: {d['avg_r']:+.2f}R")
            col = "#30D158" if d["net_r"] > 0 else ("#FF453A" if d["net_r"] < 0 else "#C7C7CC")
            net_r_lbl.setText(f"{d['net_r']:+.2f}R")
            net_r_lbl.setStyleSheet(f"color: {col}; font-size: 15px; font-weight: 700; background: transparent; border: none;")


class SmbRadarChartWidget(QWidget):
    """Dark-mode antialiased Radar / Spider Chart for SMB Red Leak & Green Strength chips."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._items: list[tuple[str, float, str]] = []
        self._accent = QColor("#FF453A")
        self._fill = QColor(255, 69, 58, 56)
        self._empty_msg = "Tag execution strengths or leaks on your trades to populate the radar."
        self.setMinimumHeight(320)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)

    def set_radar_data(
        self,
        items: list[tuple[str, float, str]],
        tone: str = "red",
        empty_msg: str = "Tag execution strengths or leaks on your trades to populate the radar.",
    ):
        self._items = items
        self._empty_msg = empty_msg
        if tone == "green":
            self._accent = QColor("#30D158")
            self._fill = QColor(48, 209, 88, 56)
        else:
            self._accent = QColor("#FF453A")
            self._fill = QColor(255, 69, 58, 56)
        self.update()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        w, h = float(self.width()), float(self.height())
        if w < 100 or h < 100:
            return

        bg_path = QPainterPath()
        bg_path.addRoundedRect(QRectF(0, 0, w, h), 10.0, 10.0)
        painter.fillPath(bg_path, QColor("#101218"))

        n = len(self._items)
        max_val = max((v for _, v, _ in self._items), default=0.0)
        if n < 3 or max_val <= 0.0:
            painter.setPen(QColor("#7D818C"))
            font = QFont()
            font.setPointSize(12)
            painter.setFont(font)
            msg = self._empty_msg if max_val <= 0 else "Need at least 3 chips to render radar."
            painter.drawText(QRectF(20, 0, w - 40, h), Qt.AlignmentFlag.AlignCenter | Qt.TextFlag.TextWordWrap, msg)
            return

        cx, cy = w / 2.0, h / 2.0
        radius = max(48.0, min(w * 0.31, h * 0.35))
        rings = 4

        painter.setPen(QPen(QColor(255, 255, 255, 22), 1.0))
        for r_idx in range(1, rings + 1):
            r = radius * (r_idx / rings)
            poly = QPolygonF()
            for i in range(n):
                angle = -math.pi / 2.0 + (2.0 * math.pi * i / n)
                poly.append(QPointF(cx + r * math.cos(angle), cy + r * math.sin(angle)))
            painter.drawPolygon(poly)

        painter.setPen(QPen(QColor(255, 255, 255, 28), 1.0))
        for i in range(n):
            angle = -math.pi / 2.0 + (2.0 * math.pi * i / n)
            painter.drawLine(
                QPointF(cx, cy),
                QPointF(cx + radius * math.cos(angle), cy + radius * math.sin(angle)),
            )

        data_poly = QPolygonF()
        data_points: list[QPointF] = []
        for i, (_lbl, mag, _fmt) in enumerate(self._items):
            frac = max(0.05, min(1.0, mag / max_val)) if mag > 0 else 0.0
            angle = -math.pi / 2.0 + (2.0 * math.pi * i / n)
            pt = QPointF(cx + radius * frac * math.cos(angle), cy + radius * frac * math.sin(angle))
            data_poly.append(pt)
            data_points.append(pt)

        painter.setBrush(QBrush(self._fill))
        painter.setPen(QPen(self._accent, 2.2))
        painter.drawPolygon(data_poly)

        painter.setBrush(QBrush(self._accent))
        painter.setPen(QPen(QColor("#0E1014"), 1.5))
        for i, pt in enumerate(data_points):
            if self._items[i][1] > 0:
                painter.drawEllipse(pt, 4.2, 4.2)

        lbl_font = QFont()
        lbl_font.setPointSize(11)
        lbl_font.setWeight(QFont.Weight.DemiBold)
        val_font = QFont()
        val_font.setPointSize(10)

        label_r = radius + 22.0
        for i, (name, mag, fmt_val) in enumerate(self._items):
            angle = -math.pi / 2.0 + (2.0 * math.pi * i / n)
            cos_a = math.cos(angle)
            sin_a = math.sin(angle)
            lx = cx + label_r * cos_a
            ly = cy + label_r * sin_a

            short_name = name if len(name) <= 18 else (name[:17] + "…")
            box_w = 134.0
            box_h = 34.0

            if cos_a > 0.25:
                rx = lx - 4.0
                align = Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
            elif cos_a < -0.25:
                rx = lx - box_w + 4.0
                align = Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
            else:
                rx = lx - box_w / 2.0
                align = Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignVCenter

            ry = ly - box_h / 2.0
            if sin_a < -0.7:
                ry -= 6.0
            elif sin_a > 0.7:
                ry += 6.0

            painter.setFont(lbl_font)
            painter.setPen(QColor("#E5E5EA") if mag > 0 else QColor("#6E727D"))
            painter.drawText(QRectF(rx, ry, box_w, 17.0), align, short_name)

            painter.setFont(val_font)
            painter.setPen(self._accent if mag > 0 else QColor("#5C606B"))
            painter.drawText(QRectF(rx, ry + 16.0, box_w, 16.0), align, fmt_val)
