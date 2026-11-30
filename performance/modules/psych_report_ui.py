from __future__ import annotations

import ctypes
import re
import sys
from typing import Any

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import (
    QDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QProgressBar,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from performance import perf_data

_ORD_TYPO_RE = re.compile(r"\b(\d+)th\b")
_LAMBDA_RE = re.compile(r"\blambda\s*=\s*([0-9.]+)", re.IGNORECASE)

KOLBE_MODE_COLORS = {
    "FF": "#FF453A",
    "FT": "#0A84FF",
    "QS": "#30D158",
    "IM": "#FF9F0A",
}

KOLBE_TRADING_IMPACT = {
    ("FF", "Initiate"): "Thrives on strict pre-market data checklists; risk of hesitating on fast triggers unless entry criteria are binary.",
    ("FF", "ReAct"): "Gathers enough market context without stalling; pair with concise 3-point setup checklists.",
    ("FF", "CounterAct"): "Decides fast off clean price action; avoid cluttered indicators and rely on clear visual levels.",
    ("FT", "Initiate"): "Built for repeatable playbooks, structured review loops, and mechanical execution; high friction in improvised chop.",
    ("FT", "ReAct"): "Follows proven routines smoothly while adapting when market regime shifts.",
    ("FT", "CounterAct"): "Resists rigid multi-step checklists; keep live desk rules ultra-short and automate stops and targets.",
    ("QS", "Initiate"): "Fast trigger pull under volatility; high risk of premature entries or over-tinkering without hard rules.",
    ("QS", "ReAct"): "Balances calculated entries with patience; tests adjustments deliberately rather than mid-candle.",
    ("QS", "CounterAct"): "Protects capital and resists chasing random breakouts; performs best with pre-defined setups rather than improvising.",
    ("IM", "Initiate"): "Prefers tangible, direct execution tools and clean visual chart mechanics over abstract theory.",
    ("IM", "ReAct"): "Comfortable bridging conceptual market structure with practical order execution.",
    ("IM", "CounterAct"): "Strongest on conceptual analysis and screen-based pattern recognition rather than manual tinkering.",
}

PRIMARY_BTN_QSS = (
    "QPushButton { background: #0A84FF; color: #FFFFFF; border: 1px solid #5AC8FA; "
    "border-radius: 9px; padding: 0px 18px; font-size: 13px; font-weight: 700; min-height: 36px; }"
    "QPushButton:hover { background: #2194FF; }"
    "QPushButton:disabled { background: rgba(255,255,255,0.08); color: #6E727D; border: 1px solid rgba(255,255,255,0.10); }"
)

SECONDARY_BTN_QSS = (
    "QPushButton { background: rgba(255,255,255,0.06); color: #E5E5EA; border: 1px solid rgba(255,255,255,0.14); "
    "border-radius: 9px; padding: 0px 14px; font-size: 12px; font-weight: 600; min-height: 36px; }"
    "QPushButton:hover { background: rgba(255,255,255,0.13); color: #FFFFFF; }"
)

_TONE_PALETTE = {
    "red": ("rgba(255,69,58,0.14)", "#FF6961", "rgba(255,69,58,0.38)"),
    "amber": ("rgba(255,159,10,0.14)", "#FFD60A", "rgba(255,159,10,0.38)"),
    "green": ("rgba(48,209,88,0.13)", "#6EE794", "rgba(48,209,88,0.36)"),
    "blue": ("rgba(10,132,255,0.14)", "#64D2FF", "rgba(10,132,255,0.38)"),
    "neutral": ("rgba(255,255,255,0.06)", "#A1A6B4", "rgba(255,255,255,0.13)"),
}


def fit_dialog_to_screen(
    dlg: QDialog,
    pref_w: int = 960,
    pref_h_ratio: float = 0.76,
    max_h: int = 900,
) -> None:
    apply_dark_macos_titlebar(dlg)
    parent = dlg.parentWidget()
    screen = None
    if parent is not None and parent.window() is not None:
        screen = parent.window().screen()
    if screen is None:
        screen = QGuiApplication.primaryScreen()
    if screen is None:
        dlg.resize(pref_w, min(max_h, 780))
        return

    avail = screen.availableGeometry()
    w = min(pref_w, max(760, int(avail.width() * 0.88)))
    h = min(max_h, max(580, int(avail.height() * pref_h_ratio)))
    dlg.resize(w, h)

    center = parent.window().frameGeometry().center() if (parent is not None and parent.window() is not None) else avail.center()
    x = max(avail.left() + 16, min(center.x() - w // 2, avail.right() - w - 16))
    y = max(avail.top() + 16, min(center.y() - h // 2, avail.bottom() - h - 16))
    dlg.move(x, y)


def ordinal(n: float | int) -> str:
    v = int(round(float(n)))
    if 11 <= (v % 100) <= 13:
        suf = "th"
    else:
        suf = {1: "st", 2: "nd", 3: "rd"}.get(v % 10, "th")
    return f"{v}{suf}"


def clean_copy(text: str) -> str:
    s = str(text or "")
    s = _ORD_TYPO_RE.sub(lambda m: ordinal(int(m.group(1))), s)
    s = _LAMBDA_RE.sub(r"λ = \1", s)
    return s


def make_pill(text: str, tone: str = "neutral", fixed_width: int | None = None) -> QLabel:
    bg, fg, bd = _TONE_PALETTE.get(tone, _TONE_PALETTE["neutral"])
    lbl = QLabel(text)
    lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
    if fixed_width is not None:
        lbl.setFixedWidth(fixed_width)
    lbl.setStyleSheet(
        f"QLabel {{ background: {bg}; color: {fg}; border: 1px solid {bd}; "
        "border-radius: 6px; padding: 2px 8px; font-size: 11px; font-weight: 700; }"
    )
    return lbl


def make_bar(value: float, maximum: float, color: str, height: int = 7) -> QProgressBar:
    bar = QProgressBar()
    bar.setRange(0, max(1, int(round(maximum * 10))))
    bar.setValue(max(0, min(bar.maximum(), int(round(value * 10)))))
    bar.setTextVisible(False)
    bar.setFixedHeight(height)
    bar.setStyleSheet(
        "QProgressBar { background: rgba(255,255,255,0.08); border: none; border-radius: 3px; }"
        f"QProgressBar::chunk {{ background: {color}; border-radius: 3px; }}"
    )
    return bar


def section_hdr(text: str) -> QLabel:
    lbl = QLabel(text)
    lbl.setStyleSheet(
        "color: #8E93A1; font-size: 10px; font-weight: 800; letter-spacing: 0.9px; padding-top: 8px; background: transparent;"
    )
    return lbl


def make_hero_verdict(
    eyebrow: str,
    headline: str,
    subtitle: str,
    badge_text: str = "",
    badge_tone: str = "blue",
    accent_color: str = "#64D2FF",
) -> QFrame:
    card = QFrame()
    card.setObjectName("AppleHeroVerdict")
    card.setStyleSheet(
        "QFrame#AppleHeroVerdict { background: #171B24; border: 1px solid rgba(255,255,255,0.06); border-radius: 16px; }"
    )
    vl = QVBoxLayout(card)
    vl.setContentsMargins(22, 18, 22, 18)
    vl.setSpacing(6)

    top = QHBoxLayout()
    top.setSpacing(10)
    eb = QLabel(eyebrow.upper())
    eb.setStyleSheet(
        f"color: {accent_color}; font-size: 10px; font-weight: 800; letter-spacing: 1.1px; background: transparent;"
    )
    top.addWidget(eb, 1)
    if badge_text:
        top.addWidget(make_pill(badge_text, badge_tone))
    vl.addLayout(top)

    hl = QLabel(clean_copy(headline))
    hl.setWordWrap(True)
    hl.setStyleSheet("color: #F5F5F7; font-size: 23px; font-weight: 800; line-height: 1.2; background: transparent;")
    vl.addWidget(hl)

    if subtitle:
        sub = QLabel(clean_copy(subtitle))
        sub.setWordWrap(True)
        sub.setStyleSheet("color: #A1A6B4; font-size: 14px; font-weight: 500; line-height: 1.42; padding-top: 2px; background: transparent;")
        vl.addWidget(sub)
    return card


class CollapsibleDetailSection(QWidget):
    """Progressive-disclosure toggle so primary conclusions dominate and deep breakdowns open in 1 click."""

    def __init__(self, title: str, expanded: bool = False, parent: QWidget | None = None):
        super().__init__(parent)
        self._title = title
        self._expanded = expanded
        self.setStyleSheet("background: transparent;")

        vl = QVBoxLayout(self)
        vl.setContentsMargins(0, 4, 0, 0)
        vl.setSpacing(8)

        self.toggle_btn = QPushButton("")
        self.toggle_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.toggle_btn.setStyleSheet(
            "QPushButton { background: rgba(255,255,255,0.035); color: #C7CAD4; border: 1px solid rgba(255,255,255,0.05); "
            "border-radius: 10px; padding: 9px 14px; text-align: left; font-size: 12px; font-weight: 700; }"
            "QPushButton:hover { background: rgba(255,255,255,0.075); color: #FFFFFF; }"
        )
        self.toggle_btn.clicked.connect(self._toggle)
        vl.addWidget(self.toggle_btn)

        self.body_widget = QWidget()
        self.body_widget.setStyleSheet("background: transparent;")
        self.content_layout = QVBoxLayout(self.body_widget)
        self.content_layout.setContentsMargins(0, 2, 0, 0)
        self.content_layout.setSpacing(10)
        vl.addWidget(self.body_widget)

        self._sync_state()

    def _toggle(self) -> None:
        self._expanded = not self._expanded
        self._sync_state()

    def _sync_state(self) -> None:
        arrow = "▾" if self._expanded else "▸"
        action = "Hide" if self._expanded else "Show"
        self.toggle_btn.setText(f"{arrow}   {action} {self._title.replace('&', '&&')}")
        self.body_widget.setVisible(self._expanded)


def _make_card(obj_name: str = "PsychReportCard", border_rgba: str = "rgba(255,255,255,0.045)", bg: str = "#161920") -> tuple[QFrame, QVBoxLayout]:
    card = QFrame()
    card.setObjectName(obj_name)
    card.setStyleSheet(f"QFrame#{obj_name} {{ background: {bg}; border: 1px solid {border_rgba}; border-radius: 13px; }}")
    vl = QVBoxLayout(card)
    vl.setContentsMargins(16, 13, 16, 13)
    vl.setSpacing(7)
    return card, vl


def _make_kpi_tile(label: str, value: str, sub: str, accent: str) -> QFrame:
    tile, vl = _make_card("PsychKpiTile", border_rgba="rgba(255,255,255,0.045)", bg="#161920")
    vl.setContentsMargins(16, 13, 16, 13)
    vl.setSpacing(4)
    k = QLabel(label.upper())
    k.setStyleSheet("color: #8E93A1; font-size: 10px; font-weight: 800; letter-spacing: 0.7px; background: transparent;")
    v = QLabel(value)
    v.setStyleSheet(f"color: {accent}; font-size: 24px; font-weight: 800; background: transparent;")
    s = QLabel(sub)
    s.setWordWrap(True)
    s.setStyleSheet("color: #8E93A1; font-size: 11px; font-weight: 500; background: transparent;")
    vl.addWidget(k)
    vl.addWidget(v)
    vl.addWidget(s)
    return tile


def _detail_pair(label: str, body: str, tone_hex: str = "#A1A6B4") -> QLabel:
    lbl = QLabel(f"<span style='color:{tone_hex}; font-weight:700;'>{label}:</span>  <span style='color:#B4B8C4;'>{clean_copy(body)}</span>")
    lbl.setTextFormat(Qt.TextFormat.RichText)
    lbl.setWordWrap(True)
    lbl.setStyleSheet("font-size: 12px; line-height: 1.4; background: transparent;")
    return lbl


def _render_kolbe(layout: QVBoxLayout, sc: dict[str, Any], interp: dict[str, Any]) -> None:
    mo = sc.get("mo_string") or "—"
    adv = str(sc.get("natural_advantage") or "")
    is_tr = bool(sc.get("is_transition"))
    raw_title = str(interp.get("archetype_title") or adv or "Conative Profile")
    short_title = raw_title.split("(")[0].strip() if "(" in raw_title else raw_title

    layout.addWidget(
        make_hero_verdict(
            eyebrow=f"CONATIVE VERDICT  ·  MO {mo}",
            headline=f"{short_title}  ({mo})",
            subtitle=str(interp.get("archetype_summary") or ""),
            badge_text="Transition" if is_tr else (f"Lead: {adv}" if adv else "Saved"),
            badge_tone="amber" if is_tr else "blue",
            accent_color="#FFD60A" if is_tr else "#64D2FF",
        )
    )

    if interp.get("transition_notice"):
        nc, nv = _make_card("KolbeTransNotice", border_rgba="rgba(255,159,10,0.38)", bg="rgba(255,159,10,0.07)")
        nl = QLabel(f"Transition Notice: {clean_copy(interp['transition_notice'])}")
        nl.setWordWrap(True)
        nl.setStyleSheet("color: #FFE082; font-size: 12px; font-weight: 600; background: transparent;")
        nv.addWidget(nl)
        layout.addWidget(nc)

    modes = list(interp.get("mode_narratives") or [])
    if modes:
        chart_card, cl = _make_card("KolbeChartCard")
        ch_top = QHBoxLayout()
        ch_t = QLabel("CONATIVE ACTION SPECTRUM  (1–10)")
        ch_t.setStyleSheet("color: #8E93A1; font-size: 10px; font-weight: 800; letter-spacing: 0.9px; background: transparent;")
        ch_z = QLabel("1–3 CounterAct   ·   4–6 ReAct   ·   7–10 Initiate")
        ch_z.setStyleSheet("color: #6E727D; font-size: 11px; font-weight: 600; background: transparent;")
        ch_top.addWidget(ch_t)
        ch_top.addStretch(1)
        ch_top.addWidget(ch_z)
        cl.addLayout(ch_top)

        for mn in modes:
            code = str(mn.get("mode") or "")
            score = int(mn.get("score") or 0)
            col = KOLBE_MODE_COLORS.get(code, "#0A84FF")
            row = QHBoxLayout()
            row.setSpacing(12)
            n_lbl = QLabel(f"{mn.get('mode_name')}  ({score})")
            n_lbl.setFixedWidth(138)
            n_lbl.setStyleSheet("color: #F5F5F7; font-size: 13px; font-weight: 700; background: transparent;")
            bar = make_bar(score, 10.0, col, height=9)
            z_lbl = QLabel(f"{mn.get('strength')} · {mn.get('zone')} · {mn.get('erg', '')} ergs")
            z_lbl.setFixedWidth(190)
            z_lbl.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            z_lbl.setStyleSheet("color: #9A9FA9; font-size: 11px; font-weight: 600; background: transparent;")
            row.addWidget(n_lbl)
            row.addWidget(bar, 1)
            row.addWidget(z_lbl)
            cl.addLayout(row)
        layout.addWidget(chart_card)

    steps = list(interp.get("arrow_steps") or [])
    if steps:
        layout.addWidget(section_hdr("NATURAL EXECUTION SEQUENCE"))
        grid = QGridLayout()
        grid.setSpacing(10)
        for idx, pair in enumerate(steps[:4]):
            st_title = clean_copy(pair[0]) if len(pair) > 0 else ""
            st_desc = clean_copy(pair[1]) if len(pair) > 1 else ""
            scard, sv = _make_card("KolbeStepCard")
            sv.setContentsMargins(14, 11, 14, 11)
            sv.setSpacing(4)
            lt = QLabel(st_title)
            lt.setWordWrap(True)
            lt.setStyleSheet("color: #F5F5F7; font-size: 13px; font-weight: 700; background: transparent;")
            ld = QLabel(st_desc)
            ld.setWordWrap(True)
            ld.setStyleSheet("color: #9A9FA9; font-size: 12px; line-height: 1.35; background: transparent;")
            sv.addWidget(lt)
            sv.addWidget(ld)
            grid.addWidget(scard, idx // 2, idx % 2)
        layout.addLayout(grid)

    dos = [clean_copy(d) for d in (interp.get("dos") or [])]
    donts = [clean_copy(d) for d in (interp.get("donts") or [])]
    if dos or donts:
        row = QHBoxLayout()
        row.setSpacing(10)
        if dos:
            c1, v1 = _make_card("KolbeDoCard", border_rgba="rgba(48,209,88,0.24)")
            h1 = QHBoxLayout()
            l1 = QLabel("Operational Do's")
            l1.setStyleSheet("color: #F5F5F7; font-size: 13px; font-weight: 700; background: transparent;")
            h1.addWidget(l1, 1)
            h1.addWidget(make_pill("Leverage", "green"))
            v1.addLayout(h1)
            for d in dos:
                lb = QLabel(f"• {d}")
                lb.setWordWrap(True)
                lb.setStyleSheet("color: #B4B8C4; font-size: 12px; line-height: 1.38; background: transparent;")
                v1.addWidget(lb)
            v1.addStretch(1)
            row.addWidget(c1, 1)
        if donts:
            c2, v2 = _make_card("KolbeDontCard", border_rgba="rgba(255,69,58,0.24)")
            h2 = QHBoxLayout()
            l2 = QLabel("Operational Don'ts")
            l2.setStyleSheet("color: #F5F5F7; font-size: 13px; font-weight: 700; background: transparent;")
            h2.addWidget(l2, 1)
            h2.addWidget(make_pill("Friction", "red"))
            v2.addLayout(h2)
            for d in donts:
                lb = QLabel(f"• {d}")
                lb.setWordWrap(True)
                lb.setStyleSheet("color: #B4B8C4; font-size: 12px; line-height: 1.38; background: transparent;")
                v2.addWidget(lb)
            v2.addStretch(1)
            row.addWidget(c2, 1)
        layout.addLayout(row)

    if modes:
        sec = CollapsibleDetailSection("Full 4-Mode Breakdown & Trading Desk Impact", expanded=False)
        for mn in modes:
            code = str(mn.get("mode") or "")
            zone = str(mn.get("zone") or "")
            card, cv = _make_card("KolbeModeCard")
            top = QHBoxLayout()
            tl = QLabel(f"{mn.get('mode_name')} ({mn.get('score')}/10)  ·  {mn.get('strength')}")
            tl.setStyleSheet("color: #F5F5F7; font-size: 14px; font-weight: 700; background: transparent;")
            top.addWidget(tl, 1)
            z_tone = "green" if zone == "Initiate" else ("amber" if zone == "CounterAct" else "blue")
            top.addWidget(make_pill(f"{mn.get('erg', '')} ergs · {zone}", z_tone))
            cv.addLayout(top)

            if mn.get("natural_drive") or mn.get("headline"):
                dl = QLabel(clean_copy(mn.get("natural_drive") or mn.get("headline")))
                dl.setWordWrap(True)
                dl.setStyleSheet("color: #D2D5DF; font-size: 12px; line-height: 1.4; background: transparent;")
                cv.addWidget(dl)
            desk_line = KOLBE_TRADING_IMPACT.get((code, zone))
            if desk_line:
                cv.addWidget(_detail_pair("Desk Impact", desk_line, "#64D2FF"))
            if mn.get("friction_trigger"):
                cv.addWidget(_detail_pair("Friction", mn["friction_trigger"], "#D2D5DF"))
            if mn.get("actionable_tip"):
                cv.addWidget(_detail_pair("Leverage", mn["actionable_tip"], "#D2D5DF"))
            sec.content_layout.addWidget(card)
        layout.addWidget(sec)


def _big5_tone_and_color(trait: str, band: str) -> tuple[str, str, bool]:
    b = (band or "").strip().lower()
    if trait == "N":
        if b == "high":
            return "red", "#FF453A", True
        if b == "moderate":
            return "amber", "#FF9F0A", False
        return "green", "#30D158", False
    if trait == "C":
        if b == "low":
            return "amber", "#FF9F0A", True
        if b == "high":
            return "green", "#30D158", False
        return "blue", "#0A84FF", False
    return ("blue" if b == "high" else "neutral"), ("#0A84FF" if b == "high" else "#64D2FF"), False


def _synthesize_big5_verdict(cards: list[dict[str, Any]], inter: list[str]) -> tuple[str, str, str, str]:
    by_t = {str(c.get("trait") or ""): c for c in cards}
    risk_flags = []
    if (by_t.get("N") or {}).get("band") == "High":
        risk_flags.append("Stress")
    if (by_t.get("C") or {}).get("band") == "Low":
        risk_flags.append("Routine")

    style_bits = []
    if (by_t.get("O") or {}).get("band") == "High":
        style_bits.append("Curious")
    if (by_t.get("E") or {}).get("band") == "Low":
        style_bits.append("Independent")
    elif (by_t.get("E") or {}).get("band") == "High":
        style_bits.append("High-Energy")
    if (by_t.get("C") or {}).get("band") == "High":
        style_bits.append("Disciplined")

    left = " & ".join(style_bits[:2]) if style_bits else "Balanced Profile"
    if len(risk_flags) == 2:
        headline = f"{left} — Guard Stress & Routine"
        badge, tone = "2 Execution Watchouts", "amber"
    elif len(risk_flags) == 1:
        label = "Stress Reactivity" if risk_flags[0] == "Stress" else "Routine Friction"
        headline = f"{left} — Guard {label}"
        badge, tone = "1 Execution Watchout", "amber"
    else:
        headline = f"{left} — Clean Emotional Baseline"
        badge, tone = "Balanced", "green"

    if inter:
        sub = clean_copy(inter[0])
    else:
        top_c = max(cards, key=lambda x: abs(float(x.get("pct") or 50.0) - 50.0)) if cards else None
        sub = clean_copy(top_c.get("headline") or "") if top_c else ""
    return headline, sub, badge, tone


def _render_big5(layout: QVBoxLayout, sc: dict[str, Any], interp: dict[str, Any]) -> None:
    cards = list(interp.get("cards") or [])
    inter = list(interp.get("interactions") or [])
    headline, subtitle, badge, tone = _synthesize_big5_verdict(cards, inter)

    layout.addWidget(
        make_hero_verdict(
            eyebrow="PERSONALITY VERDICT  ·  NORMED BIG FIVE",
            headline=headline,
            subtitle=subtitle,
            badge_text=badge,
            badge_tone=tone,
            accent_color="#FFD60A" if tone == "amber" else "#64D2FF",
        )
    )

    if cards:
        chart, cv = _make_card("Big5SpectrumCard")
        ct = QHBoxLayout()
        cl = QLabel("POPULATION-NORMED TRAIT SPECTRUM  (50TH = AVERAGE)")
        cl.setStyleSheet("color: #8E93A1; font-size: 10px; font-weight: 800; letter-spacing: 0.9px; background: transparent;")
        ct.addWidget(cl, 1)
        cv.addLayout(ct)

        for c in cards:
            trait = str(c.get("trait") or "")
            band = str(c.get("band") or "Moderate")
            pct = float(c.get("pct") or 50.0)
            p_tone, bar_col, _ = _big5_tone_and_color(trait, band)

            row = QHBoxLayout()
            row.setSpacing(12)
            nl = QLabel(str(c.get("name") or trait))
            nl.setFixedWidth(165)
            nl.setStyleSheet("color: #F5F5F7; font-size: 13px; font-weight: 700; background: transparent;")
            bar = make_bar(pct, 100.0, bar_col, height=8)
            pl = QLabel(f"{ordinal(pct)}")
            pl.setFixedWidth(44)
            pl.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            pl.setStyleSheet("color: #D2D5DF; font-size: 12px; font-weight: 700; background: transparent;")
            row.addWidget(nl)
            row.addWidget(bar, 1)
            row.addWidget(pl)
            row.addWidget(make_pill(band, p_tone, fixed_width=78))
            cv.addLayout(row)
        layout.addWidget(chart)

    if len(inter) > 1:
        ic, iv = _make_card("Big5InterCard", border_rgba="rgba(10,132,255,0.30)")
        ih = QLabel("ADDITIONAL BIG FIVE × KOLBE INTERACTIONS")
        ih.setStyleSheet("color: #64D2FF; font-size: 10px; font-weight: 800; letter-spacing: 0.9px; background: transparent;")
        iv.addWidget(ih)
        for line in inter[1:]:
            lb = QLabel(f"• {clean_copy(line)}")
            lb.setWordWrap(True)
            lb.setStyleSheet("color: #C7CAD4; font-size: 12px; line-height: 1.38; background: transparent;")
            iv.addWidget(lb)
        layout.addWidget(ic)

    priority_cards = [c for c in cards if _big5_tone_and_color(str(c.get("trait") or ""), str(c.get("band") or ""))[2]]
    other_cards = [c for c in cards if c not in priority_cards]

    def _add_trait_card(target_lay: QVBoxLayout, c: dict[str, Any]) -> None:
        trait = str(c.get("trait") or "")
        band = str(c.get("band") or "Moderate")
        pct = float(c.get("pct") or 50.0)
        z = c.get("z_score")
        p_tone, _, is_risk = _big5_tone_and_color(trait, band)

        card, tv = _make_card("Big5TraitCard", border_rgba=("rgba(255,69,58,0.34)" if p_tone == "red" else ("rgba(255,159,10,0.30)" if is_risk else "rgba(255,255,255,0.045)")))
        top = QHBoxLayout()
        z_str = f"  ·  z = {z:+.2f}" if z is not None else ""
        tl = QLabel(f"{c.get('name')}  —  {ordinal(pct)} Percentile{z_str}")
        tl.setStyleSheet("color: #F5F5F7; font-size: 14px; font-weight: 700; background: transparent;")
        top.addWidget(tl, 1)
        top.addWidget(make_pill(band, p_tone))
        tv.addLayout(top)

        if c.get("headline"):
            hl = QLabel(clean_copy(c["headline"]))
            hl.setWordWrap(True)
            hl.setStyleSheet("color: #E5E5EA; font-size: 12px; font-weight: 600; background: transparent;")
            tv.addWidget(hl)
        if c.get("summary"):
            sl = QLabel(clean_copy(c["summary"]))
            sl.setWordWrap(True)
            sl.setStyleSheet("color: #9A9FA9; font-size: 12px; line-height: 1.38; background: transparent;")
            tv.addWidget(sl)
        if c.get("watchout"):
            tv.addWidget(_detail_pair("Watchout", c["watchout"], "#FF6961" if p_tone == "red" else ("#FFD60A" if is_risk else "#D2D5DF")))
        target_lay.addWidget(card)

    if priority_cards:
        layout.addWidget(section_hdr("PRIMARY EXECUTION WATCHOUTS"))
        for c in priority_cards:
            _add_trait_card(layout, c)

    if other_cards:
        sec = CollapsibleDetailSection(f"Full Breakdown for Remaining {len(other_cards)} Traits", expanded=(not priority_cards))
        for c in other_cards:
            _add_trait_card(sec.content_layout, c)
        layout.addWidget(sec)


def _risk_subscale_tone(sub: str, band: str) -> tuple[str, str, bool]:
    b = (band or "").strip().lower()
    if sub == "IR":
        if b == "high":
            return "green", "#30D158", False
        if b == "moderate":
            return "blue", "#0A84FF", False
        return "amber", "#FF9F0A", False
    if sub == "RP":
        if b == "high":
            return "green", "#30D158", False
        if b == "moderate":
            return "blue", "#0A84FF", False
        return "red", "#FF453A", True
    if b == "high":
        return "red", "#FF453A", True
    if b == "moderate":
        return "amber", "#FF9F0A", False
    return "green", "#30D158", False


def _render_risk(layout: QVBoxLayout, sc: dict[str, Any], interp: dict[str, Any]) -> None:
    der = sc.get("derived") or {}
    imp_avg = der.get("overall_impulsivity_avg")
    gap = der.get("gambling_investing_gap")
    blind = bool(der.get("tail_risk_blindspot"))
    all_cards = list(interp.get("cards") or [])
    alerts = list(interp.get("alerts") or [])

    high_flags = [c for c in all_cards if _risk_subscale_tone(str(c.get("subscale") or ""), str(c.get("band") or ""))[2]]
    if high_flags:
        names = " & ".join(str(c.get("name") or "") for c in high_flags[:2])
        hero_title = f"Elevated Risk in {names}"
        hero_badge, hero_tone, accent = f"{len(high_flags)} High Risk Flag{'s' if len(high_flags) > 1 else ''}", "red", "#FF6961"
    else:
        hero_title = "Disciplined Impulse & Risk Baseline"
        hero_badge, hero_tone, accent = "Clean Baseline", "green", "#6EE794"

    hero_sub = (
        clean_copy(alerts[0])
        if alerts
        else f"Impulsivity averages {imp_avg:.1f}/20 across 5 pathways with a {gap:+d} Gambling-vs-Investing spread."
        if (imp_avg is not None and gap is not None)
        else "Subscales scored across emotional urgency, premeditation, gambling appetite, and tail-risk awareness."
    )
    layout.addWidget(
        make_hero_verdict(
            eyebrow="IMPULSE & RISK VERDICT",
            headline=hero_title,
            subtitle=hero_sub,
            badge_text=hero_badge,
            badge_tone=hero_tone,
            accent_color=accent,
        )
    )

    kpi_row = QHBoxLayout()
    kpi_row.setSpacing(10)
    kpi_row.addWidget(_make_kpi_tile(
        "Impulsivity Avg",
        f"{imp_avg:.1f} / 20" if imp_avg is not None else "—",
        "Across 5 urgency & discipline scales",
        "#FF6961" if (imp_avg or 0) >= 13.5 else ("#FFD60A" if (imp_avg or 0) >= 10.5 else "#6EE794"),
    ), 1)
    kpi_row.addWidget(_make_kpi_tile(
        "Gambling vs. Investing",
        f"{gap:+d}" if gap is not None else "—",
        "Negative = disciplined +EV edge tilt" if (gap or 0) <= 0 else "Positive = speculative tilt warning",
        "#6EE794" if (gap or 0) <= 0 else ("#FFD60A" if (gap or 0) < 3 else "#FF6961"),
    ), 1)
    kpi_row.addWidget(_make_kpi_tile(
        "Tail-Risk Radar",
        "Blindspot Flag" if blind else "Clear",
        "Gambling risk vs. danger perception",
        "#FF6961" if blind else "#6EE794",
    ), 1)
    layout.addLayout(kpi_row)

    if all_cards:
        ov, ovl = _make_card("RiskOverviewCard")
        ov_hdr = QLabel("ALL 8 RISK SUBSCALES AT A GLANCE  (OUT OF 20)")
        ov_hdr.setStyleSheet("color: #8E93A1; font-size: 10px; font-weight: 800; letter-spacing: 0.9px; background: transparent;")
        ovl.addWidget(ov_hdr)
        for c in all_cards:
            sub = str(c.get("subscale") or "")
            band = str(c.get("band") or "Moderate")
            val = float(c.get("score") or 0)
            p_tone, bar_col, _ = _risk_subscale_tone(sub, band)

            row = QHBoxLayout()
            row.setSpacing(10)
            nl = QLabel(str(c.get("name") or sub))
            nl.setFixedWidth(185)
            nl.setStyleSheet("color: #E5E5EA; font-size: 12px; font-weight: 600; background: transparent;")
            bar = make_bar(val, 20.0, bar_col, height=7)
            vl_num = QLabel(f"{int(val)}/20")
            vl_num.setFixedWidth(42)
            vl_num.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            vl_num.setStyleSheet("color: #D2D5DF; font-size: 12px; font-weight: 700; background: transparent;")
            row.addWidget(nl)
            row.addWidget(bar, 1)
            row.addWidget(vl_num)
            row.addWidget(make_pill(band, p_tone, fixed_width=78))
            ovl.addLayout(row)
        layout.addWidget(ov)

    if len(alerts) > 1:
        ac, av = _make_card("RiskAlertCard", border_rgba="rgba(255,69,58,0.36)", bg="rgba(255,69,58,0.06)")
        ah = QLabel("ADDITIONAL COLLISION ALERTS")
        ah.setStyleSheet("color: #FF6961; font-size: 10px; font-weight: 800; letter-spacing: 0.9px; background: transparent;")
        av.addWidget(ah)
        for a in alerts[1:]:
            lb = QLabel(f"• {clean_copy(a)}")
            lb.setWordWrap(True)
            lb.setStyleSheet("color: #E5E5EA; font-size: 12px; line-height: 1.38; background: transparent;")
            av.addWidget(lb)
        layout.addWidget(ac)

    def _add_risk_card(target_lay: QVBoxLayout, c: dict[str, Any]) -> None:
        sub = str(c.get("subscale") or "")
        band = str(c.get("band") or "Moderate")
        val = float(c.get("score") or 0)
        p_tone, _, is_flag = _risk_subscale_tone(sub, band)

        card, cv = _make_card("RiskSubCard", border_rgba="rgba(255,69,58,0.30)" if is_flag else "rgba(255,255,255,0.08)")
        top = QHBoxLayout()
        tl = QLabel(f"{c.get('name')}  —  {int(val)}/20")
        tl.setStyleSheet("color: #F5F5F7; font-size: 14px; font-weight: 700; background: transparent;")
        top.addWidget(tl, 1)
        top.addWidget(make_pill(band, p_tone))
        cv.addLayout(top)

        if c.get("headline"):
            hl = QLabel(clean_copy(c["headline"]))
            hl.setWordWrap(True)
            hl.setStyleSheet("color: #C7CAD4; font-size: 12px; line-height: 1.38; background: transparent;")
            cv.addWidget(hl)
        if c.get("guardrail"):
            cv.addWidget(_detail_pair("Guardrail", c["guardrail"], "#64D2FF" if is_flag else "#D2D5DF"))
        target_lay.addWidget(card)

    if high_flags:
        layout.addWidget(section_hdr("PRIORITY RISK SUBSCALES & GUARDRAILS"))
        for c in high_flags:
            _add_risk_card(layout, c)

    clean_cards = [c for c in all_cards if c not in high_flags]
    if clean_cards:
        sec = CollapsibleDetailSection(f"Full Details for Remaining {len(clean_cards)} Subscales", expanded=(not high_flags))
        for c in clean_cards:
            _add_risk_card(sec.content_layout, c)
        layout.addWidget(sec)


def _render_behavioral(layout: QVBoxLayout, sc: dict[str, Any], interp: dict[str, Any], on_pin_cb) -> None:
    scores = sc.get("scores") or {}
    bands = sc.get("bands") or {}
    disp = float(scores.get("disposition_index") or 0.0)
    lam = float(scores.get("loss_aversion_lambda") or 1.0)
    ev = float(scores.get("ev_alignment_pct") or 0.0)
    cut_w = float(scores.get("gain_early_cut_pct") or 0.0)
    gam_l = float(scores.get("loss_gamble_pct") or 0.0)

    disp_band = str(bands.get("disposition") or "Moderate")
    hero_tone = "red" if disp >= 65 else ("amber" if disp >= 35 else "green")
    accent = "#FF6961" if hero_tone == "red" else ("#FFD60A" if hero_tone == "amber" else "#6EE794")

    layout.addWidget(
        make_hero_verdict(
            eyebrow="BEHAVIORAL EXECUTION VERDICT",
            headline=str(interp.get("profile_name") or sc.get("profile_name") or "Behavioral Profile"),
            subtitle=str(interp.get("profile_summary") or ""),
            badge_text=f"{disp_band} Disposition",
            badge_tone=hero_tone,
            accent_color=accent,
        )
    )

    if lam >= 2.2:
        lam_sub, lam_col = "High loss fear (hesitation risk; ~2.0 avg)", "#FF6961"
    elif lam <= 1.2:
        lam_sub, lam_col = "Low loss sensitivity (~1.0 neutral; ~2.0 avg)", "#FFD60A"
    else:
        lam_sub, lam_col = "Balanced sensitivity (~1.5–2.1 typical)", "#6EE794"

    kpi_row = QHBoxLayout()
    kpi_row.setSpacing(10)
    kpi_row.addWidget(_make_kpi_tile(
        "Disposition Index",
        f"{disp:.0f} / 100",
        "Lower = cleaner (0 = zero bias)",
        "#FF6961" if disp >= 65 else ("#FFD60A" if disp >= 35 else "#6EE794"),
    ), 1)
    kpi_row.addWidget(_make_kpi_tile("Loss Aversion (λ)", f"λ = {lam:.2f}", lam_sub, lam_col), 1)
    kpi_row.addWidget(_make_kpi_tile(
        "EV Alignment",
        f"{ev:.0f}%",
        "Target: 100% expected-value choices",
        "#6EE794" if ev >= 75 else ("#FFD60A" if ev >= 50 else "#FF6961"),
    ), 1)
    layout.addLayout(kpi_row)

    asym_card, av = _make_card("BehAsymCard")
    ah = QLabel("PROSPECT THEORY ASYMMETRY  (LOWER = CLEANER)")
    ah.setStyleSheet("color: #8E93A1; font-size: 10px; font-weight: 800; letter-spacing: 0.9px; background: transparent;")
    av.addWidget(ah)

    for lbl_txt, pct_val, desc_txt in (
        ("Winning Trades Cut Early (+EV Left on Table)", cut_w, "Cutting valid winners before structural target"),
        ("Losing Trades Gambled (Held Past Invalidation)", gam_l, "Refusing a defined stop in hope of breakeven"),
    ):
        col = "#FF453A" if pct_val >= 65 else ("#FF9F0A" if pct_val >= 35 else "#30D158")
        r_top = QHBoxLayout()
        rl = QLabel(lbl_txt)
        rl.setStyleSheet("color: #F5F5F7; font-size: 13px; font-weight: 700; background: transparent;")
        rv = QLabel(f"{pct_val:.0f}%")
        rv.setStyleSheet(f"color: {col}; font-size: 13px; font-weight: 800; background: transparent;")
        r_top.addWidget(rl, 1)
        r_top.addWidget(rv)
        av.addLayout(r_top)
        av.addWidget(make_bar(pct_val, 100.0, col, height=8))
        rd = QLabel(desc_txt)
        rd.setStyleSheet("color: #8E93A1; font-size: 11px; background: transparent;")
        av.addWidget(rd)
    layout.addWidget(asym_card)

    guards = list(interp.get("guardrails") or [])
    if guards:
        pinned_titles = {str(r.get("title") or "").strip().lower() for r in perf_data.get_pinned_desk_rules()}
        layout.addWidget(section_hdr("ACTIONABLE EXECUTION GUARDRAILS"))
        for g_raw in guards:
            g_clean = clean_copy(g_raw)
            if ":" in g_clean:
                g_title, g_rule = [p.strip() for p in g_clean.split(":", 1)]
            else:
                g_title, g_rule = "Execution Guardrail", g_clean
            disp_low = (f"{g_title}: {g_rule}" if g_rule else g_title).lower()
            is_pinned = (g_title.lower() in pinned_titles) or (disp_low in pinned_titles)

            gc, gv = _make_card("BehGuardCard", border_rgba="rgba(255,255,255,0.05)")
            gt = QHBoxLayout()
            gt.setSpacing(8)
            gtl = QLabel(g_title)
            gtl.setWordWrap(True)
            gtl.setStyleSheet("color: #F5F5F7; font-size: 14px; font-weight: 700; background: transparent;")
            bp = QPushButton("Pinned to Desk" if is_pinned else "Pin to Desk")
            bp.setEnabled(not is_pinned)
            bp.setCursor(Qt.CursorShape.PointingHandCursor)
            bp.setStyleSheet(
                "QPushButton { background: rgba(10,132,255,0.16); color: #64D2FF; border: 1px solid rgba(10,132,255,0.40); "
                "border-radius: 7px; padding: 4px 11px; font-size: 11px; font-weight: 700; }"
                "QPushButton:hover { background: rgba(10,132,255,0.30); color: #FFFFFF; }"
                "QPushButton:disabled { background: rgba(48,209,88,0.14); color: #6EE794; border: 1px solid rgba(48,209,88,0.34); }"
            )
            g_dict = {"title": g_title, "rule": g_rule, "trigger": "Loss Aversion & Disposition Task"}
            bp.clicked.connect(lambda _=False, gd=g_dict, b=bp: on_pin_cb(gd, b))
            gt.addWidget(gtl, 1)
            gt.addWidget(bp)
            gv.addLayout(gt)

            grl = QLabel(g_rule)
            grl.setWordWrap(True)
            grl.setStyleSheet("color: #B4B8C4; font-size: 12px; line-height: 1.4; background: transparent;")
            gv.addWidget(grl)
            layout.addWidget(gc)


def render_instrument_report(
    instrument_key: str,
    layout: QVBoxLayout,
    res: dict[str, Any],
    on_pin_cb,
) -> None:
    sc = res.get("scored") or {}
    interp = res.get("interpretation") or {}
    key = instrument_key.strip().lower()
    if key == "kolbe_a":
        _render_kolbe(layout, sc, interp)
    elif key == "mini_ipip":
        _render_big5(layout, sc, interp)
    elif key == "risk_impulsivity":
        _render_risk(layout, sc, interp)
    elif key == "behavioral_task":
        _render_behavioral(layout, sc, interp, on_pin_cb)
    layout.addStretch(1)


def apply_dark_macos_titlebar(dlg: QDialog) -> None:
    try:
        sh = QGuiApplication.styleHints()
        if hasattr(sh, "setColorScheme") and hasattr(Qt, "ColorScheme"):
            sh.setColorScheme(Qt.ColorScheme.Dark)
    except Exception:
        pass
    if sys.platform != "darwin":
        return

    def _apply() -> None:
        try:
            wid = int(dlg.winId())
            if not wid:
                return
            libobjc = ctypes.CDLL("/usr/lib/libobjc.dylib")
            objc_getClass = ctypes.CFUNCTYPE(ctypes.c_void_p, ctypes.c_char_p)(("objc_getClass", libobjc))
            sel_reg = ctypes.CFUNCTYPE(ctypes.c_void_p, ctypes.c_char_p)(("sel_registerName", libobjc))
            msg0 = ctypes.CFUNCTYPE(ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p)(("objc_msgSend", libobjc))
            msg1 = ctypes.CFUNCTYPE(ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p)(("objc_msgSend", libobjc))
            msg_cstr = ctypes.CFUNCTYPE(ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_char_p)(("objc_msgSend", libobjc))

            ns_win = msg0(wid, sel_reg(b"window"))
            if not ns_win:
                return
            ns_str = msg_cstr(objc_getClass(b"NSString"), sel_reg(b"stringWithUTF8String:"), b"NSAppearanceNameDarkAqua")
            ns_app = msg1(objc_getClass(b"NSAppearance"), sel_reg(b"appearanceNamed:"), ns_str)
            if ns_app:
                msg1(ns_win, sel_reg(b"setAppearance:"), ns_app)
        except Exception:
            pass

    _apply()
    QTimer.singleShot(0, _apply)

def make_footer_divider() -> QFrame:
    sep = QFrame()
    sep.setObjectName("AppleFooterDivider")
    sep.setFixedHeight(1)
    sep.setStyleSheet("QFrame#AppleFooterDivider { background: rgba(255,255,255,0.08); border: none; }")
    return sep
