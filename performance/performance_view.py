from __future__ import annotations

import html
from typing import Any

from PySide6.QtCore import QPointF, Qt, Signal
from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import (
    QButtonGroup,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from performance import perf_data, psych_bridge
from performance.daily_readiness_view import DailyReadinessView
from performance.modules.psych_report_ui import clean_copy
from performance.perf_charts import (
    InteractiveDivergingTraits,
    InteractiveKolbeChart,
    ProfileSignatureEmblem,
    ReadinessRingWidget,
    RiskArcGaugeWidget,
    TopLitSlab,
    pick_font_family,
)
from performance.psych_editorial import (
    big5_inspector_items,
    build_portrait,
    kolbe_inspector_items,
    risk_inspector_items,
)
from performance.trader_profile_view import TraderProfileView

_BONE_PILL_BTN_QSS = (
    "QPushButton { background: #ECECE8; color: #090A0D; border: none; border-radius: 18px; "
    "padding: 9px 20px; font-size: 13px; font-weight: 700; }"
    "QPushButton:hover { background: #FFFFFF; }"
    "QPushButton:pressed { background: #D8D8D2; }"
)

_GHOST_PILL_BTN_QSS = (
    "QPushButton { background: rgba(255,255,255,0.04); color: #D2D5DF; "
    "border: 1px solid rgba(255,255,255,0.11); border-radius: 16px; "
    "padding: 7px 16px; font-size: 12px; font-weight: 600; }"
    "QPushButton:hover { background: rgba(255,255,255,0.09); color: #F5F4F0; border: 1px solid rgba(255,255,255,0.20); }"
    "QPushButton:disabled { background: rgba(214,185,140,0.10); color: #D6B98C; border: 1px solid rgba(214,185,140,0.26); }"
)


def _font_qss(role: str, px: int, color: str, weight: int = 400, tracking: float = 0.0) -> str:
    fam = pick_font_family(role)
    fam_css = f"font-family: '{fam}'; " if fam else ""
    tr_css = f"letter-spacing: {tracking:.1f}px; " if tracking != 0.0 else ""
    return f"QLabel {{ {fam_css}font-size: {px}px; font-weight: {weight}; {tr_css}color: {color}; background: transparent; border: none; }}"


def _serif_heading(text: str, px: int = 28, color: str = "#F3F2EE", tracking: float = -0.4) -> QLabel:
    lbl = QLabel(text)
    lbl.setWordWrap(True)
    lbl.setStyleSheet(_font_qss("serif", px, color, weight=400, tracking=tracking))
    return lbl


def _eyebrow_label(text: str, color: str = "#D6B98C", px: int = 11) -> QLabel:
    lbl = QLabel(text)
    lbl.setStyleSheet(_font_qss("mono", px, color, weight=600, tracking=1.6))
    return lbl


def _hairline(vertical: bool = False) -> QFrame:
    line = QFrame()
    line.setObjectName("LuxuryHairline")
    if vertical:
        line.setFixedWidth(1)
        line.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Expanding)
    else:
        line.setFixedHeight(1)
        line.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
    line.setStyleSheet("QFrame#LuxuryHairline { background: rgba(255,255,255,0.07); border: none; }")
    return line


def _dot(color_hex: str, size: int = 7) -> QLabel:
    d = QLabel("")
    d.setFixedSize(size, size)
    d.setStyleSheet(f"QLabel {{ background: {color_hex}; border-radius: {size // 2}px; border: none; }}")
    return d


def _rich_prose(text: str, color: str = "#B6BAC6", px: int = 15, lh_pct: int = 164, weight: int = 400) -> str:
    fam = pick_font_family("sans") or "Helvetica Neue"
    esc = html.escape(str(text or ""))
    return (
        f"<div style=\"font-family:'{fam}'; font-size:{px}px; font-weight:{weight}; "
        f"color:{color}; line-height:{lh_pct}%;\">{esc}</div>"
    )


def _rich_bullet(text: str) -> str:
    fam = pick_font_family("sans") or "Helvetica Neue"
    raw = str(text or "")
    if " — " in raw:
        head, tail = raw.split(" — ", 1)
        return (
            f"<div style=\"font-family:'{fam}'; font-size:14px; line-height:158%;\">"
            f"<span style=\"color:#F0EFEA; font-weight:600;\">{html.escape(head.strip())}</span>"
            f"<span style=\"color:#8F95A4;\"> — {html.escape(tail.strip())}</span></div>"
        )
    return _rich_prose(raw, "#D2D5DF", 14, 158)


def _luxury_badge(text: str, tone: str = "neutral") -> QLabel:
    pal = {
        "red": ("rgba(212,106,106,0.13)", "#E28B8B", "rgba(212,106,106,0.30)"),
        "amber": ("rgba(217,160,91,0.13)", "#E5B67B", "rgba(217,160,91,0.30)"),
        "green": ("rgba(110,191,139,0.13)", "#8CD3A4", "rgba(110,191,139,0.30)"),
        "blue": ("rgba(214,185,140,0.13)", "#DEC49B", "rgba(214,185,140,0.30)"),
        "neutral": ("rgba(255,255,255,0.05)", "#B2B6C2", "rgba(255,255,255,0.12)"),
    }
    bg, fg, bd = pal.get(tone, pal["neutral"])
    fam = pick_font_family("mono")
    fam_css = f"font-family: '{fam}'; " if fam else ""
    lbl = QLabel(text)
    lbl.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
    lbl.setStyleSheet(
        f"QLabel {{ {fam_css}background: {bg}; color: {fg}; border: 1px solid {bd}; "
        "border-radius: 11px; padding: 4px 11px; font-size: 11px; font-weight: 600; letter-spacing: 0.4px; }"
    )
    return lbl


def _thin_progress_bar(value: float, accent_hex: str) -> QFrame:
    track = QFrame()
    track.setObjectName("LuxBarTrack")
    track.setFixedHeight(5)
    track.setStyleSheet("QFrame#LuxBarTrack { background: rgba(255,255,255,0.08); border-radius: 2px; border: none; }")
    hl = QHBoxLayout(track)
    hl.setContentsMargins(0, 0, 0, 0)
    hl.setSpacing(0)
    pct = max(2, min(100, int(round(value))))
    fill = QFrame()
    fill.setObjectName("LuxBarFill")
    fill.setStyleSheet(f"QFrame#LuxBarFill {{ background: {accent_hex}; border-radius: 2px; border: none; }}")
    hl.addWidget(fill, pct)
    if pct < 100:
        hl.addStretch(100 - pct)
    return track


def _centered_scroll(max_width: int = 1460) -> tuple[QScrollArea, QVBoxLayout]:
    scroll = QScrollArea()
    scroll.setWidgetResizable(True)
    scroll.setFrameShape(QFrame.Shape.NoFrame)
    scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
    scroll.setStyleSheet("QScrollArea { background: transparent; border: none; }")

    outer = QWidget()
    outer.setStyleSheet("background: transparent;")
    ol = QHBoxLayout(outer)
    ol.setContentsMargins(0, 0, 0, 0)
    ol.setSpacing(0)

    inner = QWidget()
    inner.setMaximumWidth(max_width)
    inner.setStyleSheet("background: transparent;")
    il = QVBoxLayout(inner)
    il.setContentsMargins(8, 8, 12, 48)
    il.setSpacing(0)

    ol.addStretch(1)
    ol.addWidget(inner, 100)
    ol.addStretch(1)
    scroll.setWidget(outer)
    return scroll, il


class _SelectableGaugeTile(QFrame):
    clicked = Signal(str)

    def __init__(self, key: str, item: dict[str, Any], parent: QWidget | None = None):
        super().__init__(parent)
        self._key = key
        self._selected = False
        self._hover = False
        self.setObjectName("LuxGaugeTile")
        self.setCursor(Qt.CursorShape.PointingHandCursor)

        vl = QVBoxLayout(self)
        vl.setContentsMargins(8, 10, 8, 8)
        vl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._gauge = RiskArcGaugeWidget(width=152, height=118)
        self._gauge.set_gauge(
            item.get("score"),
            str(item.get("short_title") or ""),
            str(item.get("tone") or "amber"),
            str(item.get("band") or ""),
            active=False,
        )
        vl.addWidget(self._gauge)
        self._sync_style()

    def set_selected(self, sel: bool) -> None:
        self._selected = sel
        self._gauge.set_active(sel)
        self._sync_style()

    def _sync_style(self) -> None:
        if self._selected:
            self.setStyleSheet(
                "QFrame#LuxGaugeTile { background: rgba(214,185,140,0.09); border: 1px solid rgba(214,185,140,0.30); border-radius: 15px; }"
            )
        elif self._hover:
            self.setStyleSheet(
                "QFrame#LuxGaugeTile { background: rgba(255,255,255,0.035); border: 1px solid rgba(255,255,255,0.09); border-radius: 15px; }"
            )
        else:
            self.setStyleSheet(
                "QFrame#LuxGaugeTile { background: transparent; border: 1px solid transparent; border-radius: 15px; }"
            )

    def enterEvent(self, event) -> None:
        self._hover = True
        self._sync_style()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:
        self._hover = False
        self._sync_style()
        super().leaveEvent(event)

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit(self._key)
            event.accept()
            return
        super().mousePressEvent(event)




class _ExplorerTabBtn(QPushButton):
    def __init__(self, text: str, parent: QWidget | None = None):
        super().__init__(text, parent)
        self._dot_color: QColor | None = None

    def set_watchout_dot(self, color_hex: str | None) -> None:
        self._dot_color = QColor(color_hex) if color_hex else None
        self.update()

    def paintEvent(self, event) -> None:
        super().paintEvent(event)
        if self._dot_color is not None:
            p = QPainter(self)
            p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(self._dot_color)
            p.drawEllipse(QPointF(self.width() - 9.0, 9.5), 2.8, 2.8)
            p.end()


def _compute_core_tension(k_list: list[dict[str, Any]], b5_list: list[dict[str, Any]], r_list: list[dict[str, Any]]) -> tuple[str, str]:
    k_by = {x["key"]: x for x in k_list}
    b5_by = {x["key"]: x for x in b5_list}
    disp = next((x for x in r_list if x.get("key") == "beh_disposition"), None)
    ft = int((k_by.get("FT") or {}).get("score") or 0)
    qs = int((k_by.get("QS") or {}).get("score") or 5)
    c_band = str((b5_by.get("C") or {}).get("band") or "")
    n_band = str((b5_by.get("N") or {}).get("band") or "")
    o_band = str((b5_by.get("O") or {}).get("band") or "")
    disp_sc = float((disp or {}).get("score") or 0.0)
    if ft >= 7 and c_band == "Low":
        return ("Structure × Low Compliance", f"Follow Thru ({ft}/10) craves clean rules while Conscientiousness (Low) resists willpower-driven routines. Automate stops and locks on the server side.")
    if qs <= 3 and disp_sc >= 65:
        return ("Flat Patience × Live Bias", f"Quick Start ({qs}/10) keeps you disciplined while flat, but live P&L swings trigger Disposition Bias ({disp_sc:.0f}/100) once in a trade. Use OCO brackets and hide open P&L.")
    if ft >= 7 and o_band == "High":
        return ("Systems × Tinkering Pull", "High Openness fuels constant strategy refinement that can interrupt Follow Thru execution. Freeze playbook rules Mon-Fri and tweak only on weekends.")
    if n_band == "High":
        return ("Reactivity × Volatility", "Elevated Neuroticism amplifies post-stop frustration. Use a mandatory 15-minute cooldown after every full loss.")
    return ("Aligned Baseline", "No severe cross-layer friction detected across your calibrated assessments.")


class PerformanceView(QWidget):
    readiness_updated = Signal()

    TAB_PROFILE = 0
    TAB_DAILY = 1
    TAB_GUARDRAILS = 2
    TAB_ASSESSMENTS = 3

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setObjectName("PerformanceLuxuryView")
        self.setStyleSheet("QWidget#PerformanceLuxuryView { background-color: #090A0D; }")
        self._explorer_mode = "kolbe"
        self._selected_keys = {"kolbe": "FT", "big5": "O", "risk": "risk_0"}
        self._inspector_items: dict[str, dict[str, Any]] = {}
        self._gauge_tiles: dict[str, _SelectableGaugeTile] = {}
        self._active_module_key: str = "kolbe_a"
        self._narrative_expanded: bool = False
        self._inspector_deep: bool = True
        self._build_ui()
        self.refresh_all()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(28, 18, 28, 14)
        root.setSpacing(14)

        nav_wrap = QHBoxLayout()
        nav_shell = QFrame()
        nav_shell.setObjectName("LuxuryNavCapsule")
        nav_shell.setStyleSheet(
            "QFrame#LuxuryNavCapsule { background: #111319; border: 1px solid rgba(255,255,255,0.08); border-radius: 20px; }"
        )
        nl = QHBoxLayout(nav_shell)
        nl.setContentsMargins(4, 4, 4, 4)
        nl.setSpacing(2)

        self._tab_grp = QButtonGroup(self)
        self._tab_grp.setExclusive(True)
        self._tab_btns: dict[int, QPushButton] = {}
        tab_qss = (
            "QPushButton { background: transparent; color: #8A909E; border: none; border-radius: 16px; "
            "padding: 8px 20px; font-size: 13px; font-weight: 600; }"
            "QPushButton:hover { color: #ECECE8; }"
            "QPushButton:checked { background: #1E222D; color: #F5F4F0; }"
        )
        for idx, label in (
            (self.TAB_PROFILE, "Your Profile"),
            (self.TAB_DAILY, "Daily Readiness"),
            (self.TAB_GUARDRAILS, "Guardrails && Map"),
            (self.TAB_ASSESSMENTS, "Assessments"),
        ):
            b = QPushButton(label)
            b.setCheckable(True)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.setStyleSheet(tab_qss)
            b.clicked.connect(lambda _=False, i=idx: self._switch_tab(i))
            self._tab_grp.addButton(b, idx)
            self._tab_btns[idx] = b
            nl.addWidget(b)
        self._tab_btns[self.TAB_PROFILE].setChecked(True)

        nav_wrap.addStretch(1)
        nav_wrap.addWidget(nav_shell)
        nav_wrap.addStretch(1)
        root.addLayout(nav_wrap)

        self.stack = QStackedWidget()
        self.stack.setStyleSheet("background: transparent;")
        root.addWidget(self.stack, 1)

        self._page_profile = self._build_profile_page()

        self.daily_view = DailyReadinessView(parent=self)
        self.daily_view.readiness_changed.connect(self._on_child_updated)

        self._page_guardrails = self._build_guardrails_page()

        self.profile_view = TraderProfileView(parent=self)
        self.profile_view.profile_changed.connect(self._on_child_updated)

        self.stack.addWidget(self._page_profile)
        self.stack.addWidget(self.daily_view)
        self.stack.addWidget(self._page_guardrails)
        self.stack.addWidget(self.profile_view)

    @staticmethod
    def _clear_layout(lay) -> None:
        while lay.count():
            it = lay.takeAt(0)
            w = it.widget()
            sub = it.layout()
            if w is not None:
                w.deleteLater()
            elif sub is not None:
                PerformanceView._clear_layout(sub)

    def _build_profile_page(self) -> QWidget:
        scroll, body = _centered_scroll(max_width=1460)

        ribbon = TopLitSlab(radius=17, ambient_glow=False)
        rl = QHBoxLayout(ribbon)
        rl.setContentsMargins(20, 12, 16, 12)
        rl.setSpacing(14)

        self.rib_dot_slot = QHBoxLayout()
        self.rib_dot_slot.setContentsMargins(0, 0, 0, 0)
        self.rib_status = QLabel("Morning Work-Up Pending")
        self.rib_status.setStyleSheet(_font_qss("sans", 14, "#F0EFEA", weight=600))
        self.rib_meta = QLabel("")
        self.rib_meta.setStyleSheet(_font_qss("mono", 12, "#858A99", weight=400))

        self.rib_ring = ReadinessRingWidget(size=42, stroke=3)
        self.rib_cta = QPushButton("Begin Work-Up  →")
        self.rib_cta.setCursor(Qt.CursorShape.PointingHandCursor)
        self.rib_cta.setStyleSheet(_BONE_PILL_BTN_QSS)
        self.rib_cta.clicked.connect(self.show_daily)

        rl.addLayout(self.rib_dot_slot)
        rl.addWidget(self.rib_status)
        rl.addWidget(self.rib_meta, 1)
        self.rib_focus_lbl = _eyebrow_label("14D FOCUS", "#787D8B", px=9)
        rl.addWidget(self.rib_focus_lbl)
        rl.addWidget(self.rib_ring)
        rl.addWidget(self.rib_cta)
        body.addWidget(ribbon)
        body.addSpacing(22)

        dossier = QHBoxLayout()
        dossier.setContentsMargins(6, 0, 6, 0)
        dossier.setSpacing(52)

        left = QVBoxLayout()
        left.setSpacing(12)

        self.p_eyebrow = _eyebrow_label("TRADER PORTRAIT", "#D6B98C", px=11)
        self.p_title = _serif_heading("The Structured Architect", px=46, color="#F5F4F0", tracking=-0.8)

        self.p_subtitle = QLabel("")
        self.p_subtitle.setWordWrap(True)
        self.p_subtitle.setTextFormat(Qt.TextFormat.RichText)
        self.p_subtitle.setStyleSheet("background: transparent; border: none;")

        self.glance_row = QHBoxLayout()
        self.glance_row.setContentsMargins(0, 8, 0, 6)
        self.glance_row.setSpacing(28)

        self.narrative_wrap = QWidget()
        self.narrative_wrap.setStyleSheet("background: transparent;")
        nvl = QVBoxLayout(self.narrative_wrap)
        nvl.setContentsMargins(0, 8, 0, 4)
        nvl.setSpacing(12)

        self.p_para1 = QLabel("")
        self.p_para1.setWordWrap(True)
        self.p_para1.setTextFormat(Qt.TextFormat.RichText)
        self.p_para1.setStyleSheet("background: transparent; border: none;")

        self.p_para2 = QLabel("")
        self.p_para2.setWordWrap(True)
        self.p_para2.setTextFormat(Qt.TextFormat.RichText)
        self.p_para2.setStyleSheet("background: transparent; border: none;")
        nvl.addWidget(self.p_para1)
        nvl.addWidget(self.p_para2)
        self.narrative_wrap.setVisible(self._narrative_expanded)

        narr_btn_row = QHBoxLayout()
        narr_btn_row.setContentsMargins(0, 4, 0, 0)
        self.btn_toggle_narr = QPushButton("Read Full Portrait Narrative  ↓")
        self.btn_toggle_narr.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_toggle_narr.setStyleSheet(_GHOST_PILL_BTN_QSS)
        self.btn_toggle_narr.clicked.connect(self._toggle_narrative)
        narr_btn_row.addWidget(self.btn_toggle_narr)
        narr_btn_row.addStretch(1)

        left.addWidget(self.p_eyebrow)
        left.addWidget(self.p_title)
        left.addWidget(self.p_subtitle)
        left.addLayout(self.glance_row)
        left.addWidget(self.narrative_wrap)
        left.addLayout(narr_btn_row)
        left.addStretch(1)

        right = QVBoxLayout()
        right.setSpacing(8)
        right.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignHCenter)

        self.emblem = ProfileSignatureEmblem()
        right.addWidget(self.emblem, 0, Qt.AlignmentFlag.AlignHCenter)

        leg_row = QHBoxLayout()
        leg_row.setSpacing(14)
        leg_row.setAlignment(Qt.AlignmentFlag.AlignCenter)
        l1 = QHBoxLayout()
        l1.setSpacing(5)
        l1.addWidget(_dot("#D6B98C", 6))
        l1.addWidget(_eyebrow_label("ACTION STYLE", "#8D92A0", px=9))
        l2 = QHBoxLayout()
        l2.setSpacing(5)
        l2.addWidget(_dot("#B8BCC7", 6))
        l2.addWidget(_eyebrow_label("PERSONALITY", "#8D92A0", px=9))
        leg_row.addLayout(l1)
        leg_row.addLayout(l2)
        right.addLayout(leg_row)

        sig_meta_wrap = QWidget()
        sig_meta_wrap.setFixedWidth(288)
        sig_meta_wrap.setStyleSheet("background: transparent;")
        self.sig_meta_lay = QVBoxLayout(sig_meta_wrap)
        self.sig_meta_lay.setContentsMargins(0, 6, 0, 0)
        self.sig_meta_lay.setSpacing(7)
        right.addWidget(sig_meta_wrap, 0, Qt.AlignmentFlag.AlignHCenter)
        right.addStretch(1)

        dossier.addLayout(left, 65)
        dossier.addLayout(right, 35)
        body.addLayout(dossier)
        body.addSpacing(22)
        body.addWidget(_hairline(vertical=False))
        body.addSpacing(18)

        ep_row = QHBoxLayout()
        ep_row.setContentsMargins(6, 0, 6, 0)
        ep_row.setSpacing(48)

        edge_col = QVBoxLayout()
        edge_col.setSpacing(14)
        edge_col.addWidget(_eyebrow_label("WHERE YOUR EDGE LIVES", "#8CD3A4", px=11))
        self.edge_list_lay = QVBoxLayout()
        self.edge_list_lay.setSpacing(12)
        edge_col.addLayout(self.edge_list_lay)
        edge_col.addStretch(1)

        pres_col = QVBoxLayout()
        pres_col.setSpacing(14)
        pres_col.addWidget(_eyebrow_label("WHERE PRESSURE CATCHES YOU", "#E5B67B", px=11))
        self.pressure_list_lay = QVBoxLayout()
        self.pressure_list_lay.setSpacing(12)
        pres_col.addLayout(self.pressure_list_lay)
        pres_col.addStretch(1)

        ep_row.addLayout(edge_col, 1)
        ep_row.addWidget(_hairline(vertical=True))
        ep_row.addLayout(pres_col, 1)
        body.addLayout(ep_row)
        body.addSpacing(26)
        exp_slab = TopLitSlab(radius=22, ambient_glow=True)
        exl = QVBoxLayout(exp_slab)
        exl.setContentsMargins(30, 22, 30, 22)
        exl.setSpacing(16)

        exp_top = QHBoxLayout()
        exp_top.setSpacing(16)
        exp_tcol = QVBoxLayout()
        exp_tcol.setSpacing(4)
        exp_tcol.addWidget(_eyebrow_label("INTERACTIVE DOSSIER", "#8D92A0", px=11))
        exp_tcol.addWidget(_serif_heading("Explore Your Wiring", px=30, color="#F5F4F0", tracking=-0.4))
        exp_top.addLayout(exp_tcol, 1)

        seg_box = QFrame()
        seg_box.setObjectName("LuxExplorerSwitch")
        seg_box.setStyleSheet(
            "QFrame#LuxExplorerSwitch { background: rgba(255,255,255,0.035); border: 1px solid rgba(255,255,255,0.08); border-radius: 17px; }"
        )
        sgl = QHBoxLayout(seg_box)
        sgl.setContentsMargins(4, 4, 4, 4)
        sgl.setSpacing(2)
        self._exp_grp = QButtonGroup(self)
        self._exp_grp.setExclusive(True)
        self._exp_btns: dict[str, _ExplorerTabBtn] = {}
        seg_qss = (
            "QPushButton { background: transparent; color: #8A909E; border: none; border-radius: 13px; "
            "padding: 7px 18px 7px 15px; font-size: 13px; font-weight: 600; }"
            "QPushButton:hover { color: #ECECE8; }"
            "QPushButton:checked { background: #222734; color: #F5F4F0; }"
        )
        for mkey, mlabel in (
            ("kolbe", "Action Style"),
            ("big5", "Personality Poles"),
            ("risk", "Risk && Bias"),
        ):
            mb = _ExplorerTabBtn(mlabel)
            mb.setCheckable(True)
            mb.setCursor(Qt.CursorShape.PointingHandCursor)
            mb.setStyleSheet(seg_qss)
            mb.clicked.connect(lambda _=False, mk=mkey: self._set_explorer_mode(mk))
            self._exp_grp.addButton(mb)
            self._exp_btns[mkey] = mb
            sgl.addWidget(mb)
        self._exp_btns["kolbe"].setChecked(True)
        exp_top.addWidget(seg_box, 0, Qt.AlignmentFlag.AlignBottom)
        exl.addLayout(exp_top)

        exl.addWidget(_hairline(vertical=False))

        stage_row = QHBoxLayout()
        stage_row.setSpacing(32)

        self.visual_stack = QStackedWidget()
        self.visual_stack.setStyleSheet("background: transparent;")

        self.kolbe_chart = InteractiveKolbeChart()
        self.kolbe_chart.item_selected.connect(lambda k: self._select_inspector_item("kolbe", k))

        self.big5_chart = InteractiveDivergingTraits()
        self.big5_chart.item_selected.connect(lambda k: self._select_inspector_item("big5", k))

        self.risk_stage_host = QWidget()
        self.risk_stage_host.setStyleSheet("background: transparent;")
        self.risk_stage_grid = QGridLayout(self.risk_stage_host)
        self.risk_stage_grid.setContentsMargins(0, 4, 0, 4)
        self.risk_stage_grid.setSpacing(12)

        self.visual_stack.addWidget(self.kolbe_chart)
        self.visual_stack.addWidget(self.big5_chart)
        self.visual_stack.addWidget(self.risk_stage_host)

        insp_col = QVBoxLayout()
        insp_col.setContentsMargins(2, 4, 2, 2)
        insp_col.setSpacing(12)

        ih = QHBoxLayout()
        ih.setSpacing(12)
        self.insp_title = _serif_heading("Follow Thru", px=28, color="#F5F4F0", tracking=-0.3)
        self.insp_badge_slot = QHBoxLayout()
        ih.addWidget(self.insp_title, 1)
        ih.addLayout(self.insp_badge_slot)
        insp_col.addLayout(ih)

        self.insp_meaning = QLabel("")
        self.insp_meaning.setWordWrap(True)
        self.insp_meaning.setTextFormat(Qt.TextFormat.RichText)
        self.insp_meaning.setStyleSheet("background: transparent; border: none;")
        insp_col.addWidget(self.insp_meaning)
        insp_col.addSpacing(4)

        insp_col.addWidget(_eyebrow_label("TRADING IMPACT", "#7E8494", px=10))
        self.insp_impact = QLabel("")
        self.insp_impact.setWordWrap(True)
        self.insp_impact.setTextFormat(Qt.TextFormat.RichText)
        self.insp_impact.setStyleSheet("background: transparent; border: none;")
        insp_col.addWidget(self.insp_impact)
        insp_col.addSpacing(4)

        insp_col.addWidget(_eyebrow_label("DESK PROTOCOL", "#D6B98C", px=10))
        self.insp_work = QLabel("")
        self.insp_work.setWordWrap(True)
        self.insp_work.setTextFormat(Qt.TextFormat.RichText)
        self.insp_work.setStyleSheet("background: transparent; border: none;")
        insp_col.addWidget(self.insp_work)
        insp_col.addStretch(1)

        ifoot = QHBoxLayout()
        ifoot.addStretch(1)
        self.btn_open_raw = QPushButton("Open Full Report  →")
        self.btn_open_raw.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_open_raw.setStyleSheet(_GHOST_PILL_BTN_QSS)
        self.btn_open_raw.clicked.connect(lambda _=False: self.profile_view.open_module(self._active_module_key))
        ifoot.addWidget(self.btn_open_raw)
        insp_col.addLayout(ifoot)

        stage_row.addWidget(self.visual_stack, 54)
        stage_row.addWidget(_hairline(vertical=True))
        stage_row.addLayout(insp_col, 46)
        exl.addLayout(stage_row)
        body.addWidget(exp_slab)
        body.addSpacing(30)

        bot_row = QHBoxLayout()
        bot_row.setContentsMargins(6, 0, 6, 0)
        bot_row.setSpacing(48)

        style_col = QVBoxLayout()
        style_col.setSpacing(12)
        style_col.addWidget(_eyebrow_label("TRADING STYLE ALIGNMENT", "#8D92A0", px=11))
        style_col.addWidget(_serif_heading("Where You Fit Best", px=28, color="#F5F4F0", tracking=-0.3))
        self.style_sub = QLabel("")
        self.style_sub.setWordWrap(True)
        self.style_sub.setTextFormat(Qt.TextFormat.RichText)
        self.style_sub.setStyleSheet("background: transparent; border: none;")
        style_col.addWidget(self.style_sub)
        style_col.addSpacing(8)
        self.style_bars_lay = QVBoxLayout()
        self.style_bars_lay.setSpacing(18)
        style_col.addLayout(self.style_bars_lay)
        style_col.addStretch(1)

        guard_col = QVBoxLayout()
        guard_col.setSpacing(12)
        gh_top = QHBoxLayout()
        gh_top.addWidget(_eyebrow_label("NON-NEGOTIABLE GUARDRAILS", "#8D92A0", px=11), 1)
        btn_all_g = QPushButton("Manage All  →")
        btn_all_g.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_all_g.setStyleSheet(_GHOST_PILL_BTN_QSS)
        btn_all_g.clicked.connect(self.show_guardrails)
        gh_top.addWidget(btn_all_g)
        guard_col.addLayout(gh_top)
        guard_col.addWidget(_serif_heading("Protect the Edge", px=28, color="#F5F4F0", tracking=-0.3))
        guard_col.addSpacing(4)
        self.profile_guards_lay = QVBoxLayout()
        self.profile_guards_lay.setSpacing(0)
        guard_col.addLayout(self.profile_guards_lay)
        guard_col.addStretch(1)

        bot_row.addLayout(style_col, 48)
        bot_row.addWidget(_hairline(vertical=True))
        bot_row.addLayout(guard_col, 52)
        body.addLayout(bot_row)

        body.addStretch(1)
        return scroll

    def _build_guardrails_page(self) -> QWidget:
        scroll, self.gr_body = _centered_scroll(max_width=1360)
        return scroll

    def _toggle_narrative(self) -> None:
        self._narrative_expanded = not self._narrative_expanded
        self.narrative_wrap.setVisible(self._narrative_expanded)
        self.btn_toggle_narr.setText(
            "Hide Full Narrative  ↑" if self._narrative_expanded else "Read Full Portrait Narrative  ↓"
        )

    def _switch_tab(self, idx: int) -> None:
        if idx in self._tab_btns:
            self._tab_btns[idx].setChecked(True)
        if idx == self.TAB_PROFILE:
            self.refresh_all()
        elif idx == self.TAB_DAILY:
            self.daily_view.refresh_all()
        elif idx == self.TAB_GUARDRAILS:
            self._rebuild_guardrails_page()
        elif idx == self.TAB_ASSESSMENTS:
            self.profile_view.refresh_all()
        self.stack.setCurrentIndex(idx)

    def show_overview(self) -> None:
        self._switch_tab(self.TAB_PROFILE)

    def show_profile(self) -> None:
        self._switch_tab(self.TAB_PROFILE)

    def show_blueprint(self) -> None:
        self._switch_tab(self.TAB_PROFILE)

    def show_daily(self) -> None:
        self._switch_tab(self.TAB_DAILY)

    def show_guardrails(self) -> None:
        self._switch_tab(self.TAB_GUARDRAILS)

    def show_assessments(self) -> None:
        self._switch_tab(self.TAB_ASSESSMENTS)

    def _on_child_updated(self) -> None:
        self.refresh_all()
        if self.stack.currentIndex() == self.TAB_GUARDRAILS:
            self._rebuild_guardrails_page()
        self.readiness_updated.emit()

    def _set_explorer_mode(self, mode: str) -> None:
        self._explorer_mode = mode
        if mode in self._exp_btns:
            self._exp_btns[mode].setChecked(True)
        idx_map = {"kolbe": 0, "big5": 1, "risk": 2}
        self.visual_stack.setCurrentIndex(idx_map.get(mode, 0))
        self._select_inspector_item(mode, self._selected_keys.get(mode, ""))

    def _select_inspector_item(self, mode: str, key: str) -> None:
        items = self._inspector_items.get(mode) or {}
        if not items:
            self.insp_title.setText("Not Yet Calibrated")
            self._clear_layout(self.insp_badge_slot)
            self.insp_meaning.setText(_rich_prose("Complete this instrument in the Assessments tab to unlock your editorial breakdown.", "#D8D8D2", 15, 158, 500))
            self.insp_impact.setText(_rich_prose("Your trading impact notes appear automatically once scored.", "#969BA8", 14, 160))
            self.insp_work.setText(_rich_prose("Open Assessments to calibrate this layer.", "#DEC49B", 14, 160))
            self._active_module_key = {"kolbe": "kolbe_a", "big5": "mini_ipip", "risk": "risk_impulsivity"}.get(mode, "kolbe_a")
            return

        if key not in items:
            key = next(iter(items.keys()))
        self._selected_keys[mode] = key
        it = items[key]

        if mode == "kolbe":
            self.kolbe_chart.set_selected(key)
            self._active_module_key = "kolbe_a"
        elif mode == "big5":
            self.big5_chart.set_selected(key)
            self._active_module_key = "mini_ipip"
        elif mode == "risk":
            for tk, tile in self._gauge_tiles.items():
                tile.set_selected(tk == key)
            self._active_module_key = str(it.get("module_key") or "risk_impulsivity")

        self.insp_title.setText(str(it.get("title") or it.get("name") or ""))
        self._clear_layout(self.insp_badge_slot)
        badge_tone = "blue" if mode == "kolbe" else str(it.get("tone") or "blue")
        self.insp_badge_slot.addWidget(_luxury_badge(str(it.get("badge") or ""), badge_tone))
        self.insp_meaning.setText(_rich_prose(clean_copy(it.get("meaning") or ""), "#F0EFEA", 15, 156, 500))
        self.insp_impact.setText(_rich_prose(clean_copy(it.get("trading_impact") or ""), "#A6AAB7", 14, 160))
        self.insp_work.setText(_rich_prose(clean_copy(it.get("how_to_work") or ""), "#DEC49B", 14, 160, 500))

    def refresh_all(self) -> None:
        rec = perf_data.get_today_readiness() or {}
        pulse = perf_data.get_readiness_pulse_14d(days=14)
        bp = psych_bridge.get_unified_blueprint(sync_eod=True) or {}

        rm = str(rec.get("risk_mode") or "")
        fpct = pulse.get("focus_pct")
        self.rib_ring.set_data(fpct, f"{fpct}%" if fpct is not None else "—", "", "#8CD3A4" if (fpct or 0) >= 75 else "#D6B98C")

        self._clear_layout(self.rib_dot_slot)
        gng = perf_data.get_latest_assessment_run("go_nogo", session_date=perf_data.today_session_date())
        gng_txt = f"Go/No-Go {gng['metrics']['median_rt_ms']}ms" if (gng and (gng.get("metrics") or {}).get("median_rt_ms")) else "Go/No-Go optional"

        if not rm:
            self.rib_dot_slot.addWidget(_dot("#D9A05B", 8))
            self.rib_status.setText("Morning Work-Up Pending")
            self.rib_meta.setText(f"·  Lock today's risk tier before the bell  ·  {gng_txt}")
            self.rib_cta.setText("Begin Work-Up  →")
            self._tab_btns[self.TAB_DAILY].setText("Daily Readiness  •")
        elif not pulse.get("today_eod_done"):
            dot_col = "#6EBF8B" if rm == "Full Size" else ("#D9A05B" if rm == "Reduced Risk" else "#9BBBD4")
            self.rib_dot_slot.addWidget(_dot(dot_col, 8))
            self.rib_status.setText(f"{rm} Active")
            self.rib_meta.setText(f"·  Focus: {rec.get('process_focus') or 'Execute A+ setups'}  ·  {gng_txt}")
            self.rib_cta.setText("20s EOD Closeout  →")
            self._tab_btns[self.TAB_DAILY].setText("Daily Readiness")
        else:
            self.rib_dot_slot.addWidget(_dot("#6EBF8B", 8))
            self.rib_status.setText(f"Session Closed  ({rm})")
            self.rib_meta.setText(f"·  EOD State: {rec.get('eod_lowest_state') or 'Logged'}  ·  14d Focus {fpct or 0}%")
            self.rib_cta.setText("Daily Readiness  →")
            self._tab_btns[self.TAB_DAILY].setText("Daily Readiness")

        portrait = build_portrait(bp)
        self.p_eyebrow.setText(portrait["eyebrow"])
        self.p_title.setText(portrait["title"])
        self.p_subtitle.setText(_rich_prose(portrait["subtitle"], "#DDDCD6", 17, 152, 400))
        self.p_para1.setText(_rich_prose(portrait.get("narrative_p1") or portrait.get("narrative") or "", "#A4A9B7", 15, 166))
        p2_txt = portrait.get("narrative_p2") or ""
        if p2_txt:
            self.p_para2.setText(_rich_prose(p2_txt, "#A4A9B7", 15, 166))
            self.p_para2.show()
        else:
            self.p_para2.hide()

        k_list = kolbe_inspector_items(bp)
        b5_list = big5_inspector_items(bp)
        r_list = risk_inspector_items(bp)

        ks = bp.get("kolbe_summary") or {}
        mo_str = str(ks.get("mo_string") or "—")
        k_scores = [int(x["score"]) for x in k_list] if len(k_list) == 4 else [5, 5, 5, 5]
        b5_pcts = [float(x["pct"]) for x in b5_list] if len(b5_list) == 5 else [50.0] * 5
        self.emblem.set_profile_data(k_scores, b5_pcts, mo_str)

        fits = bp.get("style_fits") or []
        top_fit = fits[0] if fits and fits[0].get("score") is not None else None
        top_risk = max(r_list, key=lambda x: float(x.get("score") or 0.0), default=None)
        lead_mode = max(k_list, key=lambda x: int(x.get("score") or 0), default=None)
        self._clear_layout(self.glance_row)
        glance_items = []
        if lead_mode:
            glance_items.append(("CORE STRENGTH", f"{lead_mode['strength']}", f"{lead_mode['name']} {lead_mode['score']}/10", "#DEC49B"))
        if top_fit:
            glance_items.append(("BEST STYLE FIT", top_fit["name"].split("/")[0].strip(), f"{top_fit['score']:.0f}/100 Alignment", "#F0EFEA"))
        if top_risk:
            glance_items.append(("MAIN WATCHOUT", str(top_risk["title"]), f"{top_risk['score']:.0f}/100 · {top_risk['band']}", "#E5B67B"))
        for g_k, g_v, g_s, g_col in glance_items:
            col = QVBoxLayout()
            col.setSpacing(3)
            col.addWidget(_eyebrow_label(g_k, "#707584", px=10))
            vl = QLabel(g_v)
            vl.setStyleSheet(_font_qss("sans", 16, g_col, weight=600))
            sl = QLabel(g_s)
            sl.setStyleSheet(_font_qss("mono", 11, "#858A99", weight=400))
            col.addWidget(vl)
            col.addWidget(sl)
            self.glance_row.addLayout(col)
        self.glance_row.addStretch(1)

        self._clear_layout(self.sig_meta_lay)
        done_cnt = int(bp.get("modules_completed") or 0)
        tot_cnt = int(bp.get("modules_total") or 5)
        tension_lbl, tension_tip = _compute_core_tension(k_list, b5_list, r_list)
        audits_all = bp.get("audit_rows") or []
        conf_cnt = sum(1 for a in audits_all if "Confirmed" in str(a.get("status") or ""))
        link_qss = (
            "QPushButton { background: transparent; color: #DEC49B; border: none; padding: 0px; "
            "font-size: 11px; font-weight: 600; text-align: right; }"
            "QPushButton:hover { color: #FFFFFF; }"
        )
        def _add_sig_row(k_txt: str, v_txt: str, on_click=None, tip: str = "", val_col: str = "#DDDCD6") -> None:
            rw = QHBoxLayout()
            rw.setSpacing(8)
            kl = QLabel(k_txt)
            kl.setStyleSheet(_font_qss("mono", 9, "#6E7382", weight=600, tracking=1.0))
            rw.addWidget(kl)
            if on_click is not None:
                vb = QPushButton(v_txt)
                vb.setCursor(Qt.CursorShape.PointingHandCursor)
                vb.setStyleSheet(link_qss)
                if tip: vb.setToolTip(tip)
                vb.clicked.connect(on_click)
                rw.addWidget(vb, 1, Qt.AlignmentFlag.AlignRight)
            else:
                vl = QLabel(v_txt)
                vl.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                vl.setStyleSheet(_font_qss("mono", 10, val_col, weight=500))
                if tip: vl.setToolTip(tip)
                rw.addWidget(vl, 1)
            self.sig_meta_lay.addLayout(rw)

        _add_sig_row("CALIBRATION", f"{done_cnt} / {tot_cnt} Active  ›", on_click=self.show_assessments, tip="Open Assessments to calibrate remaining layers")
        _add_sig_row("CORE TENSION", tension_lbl, tip=tension_tip, val_col="#E5B67B" if "×" in tension_lbl else "#DDDCD6")
        _add_sig_row("LIVE LEAKS", f"{conf_cnt} Confirmed · {len(audits_all)} Tracked  ›", on_click=self.show_guardrails, tip="View Predicted vs. Observed Leak Audit")

        has_b5_watch = any(x.get("tone") in ("red", "amber") for x in b5_list)
        has_risk_watch = any(x.get("tone") == "red" for x in r_list)
        has_risk_amber = any(x.get("tone") == "amber" for x in r_list)
        if "kolbe" in self._exp_btns: self._exp_btns["kolbe"].set_watchout_dot(None)
        if "big5" in self._exp_btns: self._exp_btns["big5"].set_watchout_dot("#D9A05B" if has_b5_watch else None)
        if "risk" in self._exp_btns: self._exp_btns["risk"].set_watchout_dot("#D46A6A" if has_risk_watch else ("#D9A05B" if has_risk_amber else None))

        def _fill_bullets(lay: QVBoxLayout, lines: list[str], dot_col: str) -> None:
            self._clear_layout(lay)
            for line in lines:
                rw = QHBoxLayout()
                rw.setSpacing(12)
                rw.setAlignment(Qt.AlignmentFlag.AlignTop)
                dw = QVBoxLayout()
                dw.setContentsMargins(0, 8, 0, 0)
                dw.addWidget(_dot(dot_col, 6))
                lbl = QLabel(_rich_bullet(line))
                lbl.setWordWrap(True)
                lbl.setTextFormat(Qt.TextFormat.RichText)
                lbl.setStyleSheet("background: transparent; border: none;")
                rw.addLayout(dw)
                rw.addWidget(lbl, 1)
                lay.addLayout(rw)

        _fill_bullets(self.edge_list_lay, portrait["edges"], "#6EBF8B")
        _fill_bullets(self.pressure_list_lay, portrait["pressures"], "#D9A05B")

        self._inspector_items = {
            "kolbe": {x["key"]: x for x in k_list},
            "big5": {x["key"]: x for x in b5_list},
            "risk": {x["key"]: x for x in r_list},
        }
        self.kolbe_chart.set_modes(k_list, self._selected_keys.get("kolbe", ""))
        self.big5_chart.set_traits(b5_list, self._selected_keys.get("big5", ""))

        self._clear_layout(self.risk_stage_grid)
        self._gauge_tiles = {}
        for idx, item in enumerate(r_list[:6]):
            tile = _SelectableGaugeTile(item["key"], item, parent=self.risk_stage_host)
            tile.clicked.connect(lambda k: self._select_inspector_item("risk", k))
            self._gauge_tiles[item["key"]] = tile
            self.risk_stage_grid.addWidget(tile, idx // 3, idx % 3)

        self._set_explorer_mode(self._explorer_mode)

        self._clear_layout(self.style_bars_lay)
        if fits and fits[0].get("score") is not None:
            self.style_sub.setText(_rich_prose(clean_copy(fits[0].get("description") or ""), "#969BA8", 14, 158))
            for idx, f in enumerate(fits):
                sc = float(f.get("score") or 0.0)
                is_top = (idx == 0)
                col_hex = "#D6B98C" if is_top else "rgba(255,255,255,0.28)"
                item_box = QVBoxLayout()
                item_box.setSpacing(8)
                top_l = QHBoxLayout()
                nl = QLabel(str(f.get("name") or ""))
                nl.setStyleSheet(_font_qss("sans", 14, "#F5F4F0" if is_top else "#A6AAB7", weight=600 if is_top else 500))
                sl_n = QLabel(f"{sc:.0f} / 100")
                sl_n.setStyleSheet(_font_qss("mono", 12, "#D6B98C" if is_top else "#7E8392", weight=600))
                top_l.addWidget(nl, 1)
                top_l.addWidget(sl_n)
                item_box.addLayout(top_l)
                item_box.addWidget(_thin_progress_bar(sc, col_hex))
                self.style_bars_lay.addLayout(item_box)
        else:
            self.style_sub.setText(_rich_prose("Complete your assessments to rank your natural trading style fit.", "#969BA8", 14, 158))

        self._clear_layout(self.profile_guards_lay)
        guards = bp.get("guardrails") or []
        pinned_titles = {str(x.get("title") or "").strip().lower() for x in perf_data.get_pinned_desk_rules()}
        for idx, g in enumerate(guards[:3]):
            if idx > 0:
                self.profile_guards_lay.addWidget(_hairline(vertical=False))
            row_w = QWidget()
            row_w.setStyleSheet("background: transparent;")
            rv = QVBoxLayout(row_w)
            rv.setContentsMargins(0, 15, 0, 15)
            rv.setSpacing(6)

            gt = QHBoxLayout()
            gt.setSpacing(10)
            prio = str(g.get("priority") or "HIGH")
            dcol = "#D46A6A" if prio == "CRITICAL" else ("#D9A05B" if prio == "HIGH" else "#D6B98C")
            gt.addWidget(_dot(dcol, 7))
            title = str(g.get("title") or "")
            tl = QLabel(clean_copy(title))
            tl.setWordWrap(True)
            tl.setStyleSheet(_font_qss("sans", 14, "#F0EFEA", weight=600))
            gt.addWidget(tl, 1)
            already = title.strip().lower() in pinned_titles
            pb = QPushButton("Pinned" if already else "Pin to Desk")
            pb.setEnabled(not already)
            pb.setCursor(Qt.CursorShape.PointingHandCursor)
            pb.setStyleSheet(_GHOST_PILL_BTN_QSS)
            pb.clicked.connect(lambda _=False, gr=g: self._pin_guardrail_and_refresh(gr))
            gt.addWidget(pb)
            rv.addLayout(gt)

            rl_lbl = QLabel(_rich_prose(clean_copy(g.get("rule") or ""), "#969BA8", 13, 158))
            rl_lbl.setWordWrap(True)
            rl_lbl.setTextFormat(Qt.TextFormat.RichText)
            rl_lbl.setStyleSheet("padding-left: 17px; background: transparent; border: none;")
            rv.addWidget(rl_lbl)
            self.profile_guards_lay.addWidget(row_w)

    def _rebuild_guardrails_page(self) -> None:
        self._clear_layout(self.gr_body)
        bp = psych_bridge.get_unified_blueprint(sync_eod=True) or {}
        pinned = perf_data.get_pinned_desk_rules()
        guards = bp.get("guardrails") or []
        audits = bp.get("audit_rows") or []

        hdr = QHBoxLayout()
        hdr.setSpacing(12)
        hcol = QVBoxLayout()
        hcol.setSpacing(4)
        hcol.addWidget(_eyebrow_label("EXECUTION ARCHITECTURE", "#D6B98C", px=11))
        hcol.addWidget(_serif_heading("Guardrails & Leak Audit", px=36, color="#F5F4F0", tracking=-0.5))
        hdr.addLayout(hcol, 1)

        btn_abc = QPushButton("Edit A/B/C Map")
        btn_abc.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_abc.setStyleSheet(_GHOST_PILL_BTN_QSS)
        btn_abc.clicked.connect(lambda _=False: self.profile_view.open_module("abc_game_map"))
        btn_seed = QPushButton("Auto-Seed A/B/C Map")
        btn_seed.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_seed.setStyleSheet(_GHOST_PILL_BTN_QSS)
        btn_seed.clicked.connect(self._on_seed_abc_click)
        hdr.addWidget(btn_abc, 0, Qt.AlignmentFlag.AlignBottom)
        hdr.addWidget(btn_seed, 0, Qt.AlignmentFlag.AlignBottom)
        self.gr_body.addLayout(hdr)
        self.gr_body.addSpacing(26)

        p_slab = TopLitSlab(radius=18, ambient_glow=False)
        pl = QVBoxLayout(p_slab)
        pl.setContentsMargins(26, 22, 26, 22)
        pl.setSpacing(14)

        ph = QHBoxLayout()
        ph.setSpacing(12)
        ph.addWidget(_eyebrow_label(f"PINNED TO DESK HUB  ({len(pinned)})", "#D6B98C", px=11))
        self.gr_rule_input = QLineEdit()
        self.gr_rule_input.setPlaceholderText("Add a custom non-negotiable desk rule...")
        self.gr_rule_input.setMinimumHeight(36)
        self.gr_rule_input.setStyleSheet(
            "QLineEdit { background: rgba(255,255,255,0.035); color: #ECECE8; border: 1px solid rgba(255,255,255,0.11); "
            "border-radius: 18px; padding: 0 16px; font-size: 13px; }"
        )
        btn_add = QPushButton("Pin Rule")
        btn_add.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_add.setStyleSheet(_BONE_PILL_BTN_QSS)
        btn_add.clicked.connect(self._on_add_custom_rule)
        ph.addWidget(self.gr_rule_input, 1)
        ph.addWidget(btn_add)
        pl.addLayout(ph)

        if not pinned:
            el = QLabel(_rich_prose("No desk rules pinned yet. Pin any guardrail below or write your own rule above.", "#8A909E", 14, 155))
            el.setTextFormat(Qt.TextFormat.RichText)
            el.setStyleSheet("background: transparent; border: none;")
            pl.addWidget(el)
        else:
            for r in pinned:
                rw = QHBoxLayout()
                rw.setSpacing(10)
                rw.addWidget(_dot("#D6B98C", 6))
                rl = QLabel(clean_copy(r.get("title") or ""))
                rl.setWordWrap(True)
                rl.setStyleSheet(_font_qss("sans", 14, "#F0EFEA", weight=500))
                rw.addWidget(rl, 1)
                pl.addLayout(rw)
        self.gr_body.addWidget(p_slab)
        self.gr_body.addSpacing(32)

        if guards:
            self.gr_body.addWidget(_eyebrow_label("PRIORITIZED MECHANICAL GUARDRAILS", "#8D92A0", px=11))
            self.gr_body.addSpacing(10)
            pinned_titles = {str(x.get("title") or "").strip().lower() for x in pinned}
            for idx, g in enumerate(guards):
                if idx > 0:
                    self.gr_body.addWidget(_hairline(vertical=False))
                rw = QWidget()
                rw.setStyleSheet("background: transparent;")
                gv = QVBoxLayout(rw)
                gv.setContentsMargins(4, 15, 4, 15)
                gv.setSpacing(6)
                gt = QHBoxLayout()
                gt.setSpacing(10)
                prio = str(g.get("priority") or "STANDARD")
                dcol = "#D46A6A" if prio == "CRITICAL" else ("#D9A05B" if prio == "HIGH" else "#D6B98C")
                gt.addWidget(_dot(dcol, 7))
                gtitle = str(g.get("title") or "")
                glbl = QLabel(clean_copy(gtitle))
                glbl.setWordWrap(True)
                glbl.setStyleSheet(_font_qss("sans", 15, "#F5F4F0", weight=600))
                gt.addWidget(glbl, 1)
                already = gtitle.strip().lower() in pinned_titles
                bp_btn = QPushButton("Pinned" if already else "Pin to Desk")
                bp_btn.setEnabled(not already)
                bp_btn.setCursor(Qt.CursorShape.PointingHandCursor)
                bp_btn.setStyleSheet(_GHOST_PILL_BTN_QSS)
                bp_btn.clicked.connect(lambda _=False, gr=g: self._pin_guardrail_and_refresh(gr))
                gt.addWidget(bp_btn)
                gv.addLayout(gt)
                gbody = QLabel(_rich_prose(clean_copy(g.get("rule") or ""), "#A4A9B7", 14, 158))
                gbody.setWordWrap(True)
                gbody.setTextFormat(Qt.TextFormat.RichText)
                gbody.setStyleSheet("padding-left: 17px; background: transparent; border: none;")
                gv.addWidget(gbody)
                self.gr_body.addWidget(rw)
            self.gr_body.addSpacing(30)

        if audits:
            self.gr_body.addWidget(_eyebrow_label("PREDICTED VS. OBSERVED LEAK AUDIT", "#8D92A0", px=11))
            self.gr_body.addSpacing(10)
            a_slab = TopLitSlab(radius=18, ambient_glow=False)
            av = QVBoxLayout(a_slab)
            av.setContentsMargins(24, 18, 24, 18)
            av.setSpacing(10)
            for idx, row in enumerate(audits):
                if idx > 0:
                    av.addWidget(_hairline(vertical=False))
                rl = QHBoxLayout()
                rl.setContentsMargins(0, 7, 0, 7)
                rl.setSpacing(14)
                c1 = QLabel(clean_copy(row.get("category") or ""))
                c1.setStyleSheet(_font_qss("sans", 14, "#F0EFEA", weight=600))
                c2 = QLabel(clean_copy(row.get("predicted_by") or ""))
                c2.setWordWrap(True)
                c2.setStyleSheet(_font_qss("sans", 13, "#969BA8", weight=400))
                st = str(row.get("status") or "")
                hits = int(row.get("observed_hits") or 0)
                tone = "red" if "Confirmed" in st else ("amber" if "Emerging" in st else ("green" if "Controlled" in st else "neutral"))
                rl.addWidget(c1, 2)
                rl.addWidget(c2, 3)
                rl.addWidget(_luxury_badge(f"{st} ({hits})", tone), 0)
                av.addLayout(rl)
            self.gr_body.addWidget(a_slab)

        self.gr_body.addStretch(1)

    def _on_seed_abc_click(self) -> None:
        psych_bridge.seed_tradebook_abc_from_blueprint()
        self._rebuild_guardrails_page()
        self.refresh_all()
        self.readiness_updated.emit()

    def _on_add_custom_rule(self) -> None:
        if not hasattr(self, "gr_rule_input"):
            return
        txt = self.gr_rule_input.text().strip()
        if not txt:
            return
        perf_data.save_trader_rule(title=txt, rule_type="counter_rule", source_module="manual", pinned_to_desk=True)
        self._rebuild_guardrails_page()
        self.refresh_all()
        self.readiness_updated.emit()

    def _pin_guardrail_and_refresh(self, guardrail: dict[str, Any]) -> None:
        if psych_bridge.pin_guardrail_to_desk(guardrail):
            self._rebuild_guardrails_page()
            self.refresh_all()
            self.readiness_updated.emit()
