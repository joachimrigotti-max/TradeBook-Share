from __future__ import annotations

import re
from typing import Any

from PySide6.QtCore import Qt
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from performance import perf_data, psych_bridge
from performance.modules.psych_report_ui import (
    PRIMARY_BTN_QSS,
    SECONDARY_BTN_QSS,
    clean_copy,
    fit_dialog_to_screen,
    make_bar,
    make_footer_divider,
    make_hero_verdict,
    make_pill,
    section_hdr,
)

_NUM_20_RE = re.compile(r"\((\d+)/20\)")
_PCT_RE = re.compile(r"\((\d+(?:\.\d+)?)%\)")


def _risk_color(score: float) -> str:
    if score >= 65:
        return "#FF453A"
    if score >= 45:
        return "#FF9F0A"
    return "#30D158"


def _fit_color(score: float) -> str:
    if score >= 70:
        return "#30D158"
    if score >= 52:
        return "#0A84FF"
    return "#FF9F0A"


def _prio_style(priority: str) -> tuple[str, str, str]:
    p = (priority or "").upper()
    if p == "CRITICAL":
        return ("rgba(255,69,58,0.14)", "#FF6961", "rgba(255,69,58,0.40)")
    if p == "HIGH":
        return ("rgba(255,159,10,0.14)", "#FFD60A", "rgba(255,159,10,0.38)")
    return ("rgba(10,132,255,0.14)", "#64D2FF", "rgba(10,132,255,0.36)")


def detect_spike_driver(score: float, drivers: list[str]) -> str | None:
    if score < 50.0 or score >= 66.0:
        return None
    for raw in drivers:
        d = clean_copy(raw)
        m20 = _NUM_20_RE.search(d)
        if m20 and int(m20.group(1)) >= 18:
            return d
        mp = _PCT_RE.search(d)
        if mp and float(mp.group(1)) >= 85.0:
            return d
    return None


class UnifiedBlueprintDialog(QDialog):
    """Master Executive Trader Blueprint — Apple 3-tier hierarchy + auto-fit + 2-column grid."""

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setWindowTitle("Unified Trader Blueprint")
        self.setMinimumSize(940, 640)
        self.setModal(True)
        self.setStyleSheet("QDialog { background-color: #0E1015; }")
        self.mutated_rules = False

        self._esc = QShortcut(QKeySequence(Qt.Key.Key_Escape), self)
        self._esc.activated.connect(self.accept)

        self._build_ui()
        self._load_blueprint()
        fit_dialog_to_screen(self, pref_w=1180, pref_h_ratio=0.86, max_h=1040)

    def _build_ui(self) -> None:
        vl = QVBoxLayout(self)
        vl.setContentsMargins(24, 18, 24, 18)
        vl.setSpacing(12)

        top = QHBoxLayout()
        top.setSpacing(10)
        title = QLabel("Unified Trader Blueprint")
        title.setStyleSheet("color: #F5F5F7; font-size: 18px; font-weight: 700; background: transparent;")

        self.comp_pill = QLabel("")
        self.comp_pill.setStyleSheet(
            "QLabel { background: rgba(10,132,255,0.15); color: #64D2FF; border: 1px solid rgba(10,132,255,0.34); "
            "border-radius: 8px; padding: 4px 11px; font-size: 11px; font-weight: 700; }"
        )

        top.addWidget(title, 1)
        top.addWidget(self.comp_pill)
        vl.addLayout(top)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setStyleSheet("QScrollArea { background: transparent; border: none; }")

        center_host = QWidget()
        center_host.setStyleSheet("background: transparent;")
        ch_lay = QHBoxLayout(center_host)
        ch_lay.setContentsMargins(0, 0, 0, 0)
        ch_lay.setSpacing(0)

        inner = QWidget()
        inner.setMaximumWidth(1140)
        inner.setStyleSheet("background: transparent;")
        self.body_layout = QVBoxLayout(inner)
        self.body_layout.setContentsMargins(0, 2, 6, 14)
        self.body_layout.setSpacing(14)

        ch_lay.addStretch(1)
        ch_lay.addWidget(inner, 100)
        ch_lay.addStretch(1)
        scroll.setWidget(center_host)
        vl.addWidget(scroll, 1)

        vl.addWidget(make_footer_divider())

        foot = QHBoxLayout()
        foot.setContentsMargins(0, 4, 0, 0)
        foot.setSpacing(10)
        self.status_lbl = QLabel("")
        self.status_lbl.setStyleSheet("color: #6EE794; font-size: 12px; font-weight: 600; background: transparent;")

        btn_seed = QPushButton("Auto-Seed A/B/C Map from Blueprint")
        btn_seed.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_seed.setStyleSheet(SECONDARY_BTN_QSS)
        btn_seed.clicked.connect(self._on_seed_abc)

        btn_close = QPushButton("Done")
        btn_close.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_close.setStyleSheet(PRIMARY_BTN_QSS)
        btn_close.clicked.connect(self.accept)

        foot.addWidget(self.status_lbl, 1)
        foot.addWidget(btn_seed)
        foot.addWidget(btn_close)
        vl.addLayout(foot)

    @staticmethod
    def _clear_layout(layout) -> None:
        while layout.count():
            item = layout.takeAt(0)
            w = item.widget()
            sub = item.layout()
            if w is not None:
                w.deleteLater()
            elif sub is not None:
                UnifiedBlueprintDialog._clear_layout(sub)

    def _load_blueprint(self) -> None:
        self._clear_layout(self.body_layout)
        bp = psych_bridge.get_unified_blueprint(sync_eod=True)
        if not bp:
            em = QLabel("Psychology engine is not installed yet.")
            em.setStyleSheet("color: #FF6961; font-size: 14px; background: transparent;")
            self.body_layout.addWidget(em)
            return

        done = int(bp.get("modules_completed") or 0)
        tot = int(bp.get("modules_total") or 5)
        self.comp_pill.setText(f"{done} / {tot} Layers Active")

        kolbe = bp.get("kolbe_summary") or {}
        fits = bp.get("style_fits") or []
        risks = bp.get("risk_indices") or []
        guards = bp.get("guardrails") or []
        crit_cnt = sum(1 for g in guards if str(g.get("priority") or "").upper() == "CRITICAL")

        mo_tag = f"KOLBE MO {kolbe['mo_string']} ({kolbe.get('natural_advantage') or ''})" if kolbe.get("mo_string") else "UNIFIED EXECUTION BLUEPRINT"
        top_fit = fits[0] if fits and fits[0].get("score") is not None else None
        top_risk = max((r for r in risks if r.get("score") is not None), key=lambda r: float(r["score"]), default=None)

        if top_fit is not None:
            hero_title = f"{top_fit['name']}"
            sub_parts = [f"Best structural fit ({top_fit['score']:.0f}/100 · {top_fit['band']})."]
            if top_risk is not None:
                sub_parts.append(f"Primary leak to guard: {top_risk['name']} ({top_risk['score']:.0f}/100).")
            if crit_cnt > 0:
                sub_parts.append(f"{crit_cnt} critical mechanical guardrail{'s' if crit_cnt > 1 else ''} ready to pin to Desk Hub.")
            hero_sub = " ".join(sub_parts)
        else:
            hero_title = "Complete Assessments to Build Your Blueprint"
            hero_sub = "Take the baseline assessments in Trader Profile to compute your style fit, risk indices, and desk guardrails."

        self.body_layout.addWidget(
            make_hero_verdict(
                eyebrow=f"EXECUTIVE VERDICT  ·  {mo_tag}",
                headline=hero_title,
                subtitle=hero_sub,
                badge_text=f"{crit_cnt} Critical Guardrail{'s' if crit_cnt != 1 else ''}" if crit_cnt > 0 else f"{done}/{tot} Layers",
                badge_tone="red" if crit_cnt > 0 else "blue",
                accent_color="#64D2FF",
            )
        )

        qflags = bp.get("quality_flags") or []
        if qflags:
            qc = QFrame()
            qc.setObjectName("BpQualityFlagCard")
            qc.setStyleSheet("QFrame#BpQualityFlagCard { background: rgba(255,159,10,0.07); border: 1px solid rgba(255,159,10,0.34); border-radius: 11px; }")
            qv = QVBoxLayout(qc)
            qv.setContentsMargins(14, 9, 14, 9)
            ql = QLabel("Data Quality Flags:  " + "  ·  ".join(clean_copy(x) for x in qflags))
            ql.setWordWrap(True)
            ql.setStyleSheet("color: #FFD60A; font-size: 12px; font-weight: 600; background: transparent;")
            qv.addWidget(ql)
            self.body_layout.addWidget(qc)

        if risks or fits:
            cols = QHBoxLayout()
            cols.setSpacing(16)

            left_col = QVBoxLayout()
            left_col.setSpacing(10)
            left_col.addWidget(section_hdr("COMPOSITE EXECUTION RISK INDICES  (LOWER = CLEANER)"))
            for r in risks:
                sc = float(r.get("score") or 0.0)
                drivers = [clean_copy(d) for d in (r.get("drivers") or [])]
                spike = detect_spike_driver(sc, drivers)
                left_col.addWidget(
                    self._make_meter_card(
                        title=str(r.get("name") or ""),
                        score=sc,
                        band=str(r.get("band") or ""),
                        bar_color=_risk_color(sc),
                        subtitle="",
                        drivers=drivers,
                        spike_driver=spike,
                    )
                )
            left_col.addStretch(1)

            right_col = QVBoxLayout()
            right_col.setSpacing(10)
            right_col.addWidget(section_hdr("TRADING STYLE FIT RANKING  (HIGHER = CLEANER FIT)"))
            for f in fits:
                sc = float(f.get("score") or 0.0)
                drivers = [clean_copy(d) for d in (f.get("drivers") or [])]
                right_col.addWidget(
                    self._make_meter_card(
                        title=str(f.get("name") or ""),
                        score=sc,
                        band=str(f.get("band") or ""),
                        bar_color=_fit_color(sc),
                        subtitle=clean_copy(f.get("description") or ""),
                        drivers=drivers,
                        spike_driver=None,
                    )
                )
            right_col.addStretch(1)

            cols.addLayout(left_col, 1)
            cols.addLayout(right_col, 1)
            self.body_layout.addLayout(cols)

        if guards:
            self.body_layout.addWidget(section_hdr("PRIORITIZED MECHANICAL GUARDRAILS  (PIN TOP 1–2 TO DESK HUB)"))
            pinned_titles = {str(r.get("title") or "").strip().lower() for r in perf_data.get_pinned_desk_rules()}
            g_grid = QGridLayout()
            g_grid.setSpacing(12)
            for idx, g in enumerate(guards):
                g_grid.addWidget(self._make_guardrail_card(g, pinned_titles), idx // 2, idx % 2)
            g_grid.setColumnStretch(0, 1)
            g_grid.setColumnStretch(1, 1)
            self.body_layout.addLayout(g_grid)

        audits = bp.get("audit_rows") or []
        if audits:
            self.body_layout.addWidget(section_hdr("PREDICTED VS. OBSERVED LEAK AUDIT  (SYNCED WITH EOD CLOSEOUT)"))
            acard = QFrame()
            acard.setObjectName("BpAuditCard")
            acard.setStyleSheet(
                "QFrame#BpAuditCard { background: #161920; border: 1px solid rgba(255,255,255,0.045); border-radius: 14px; }"
            )
            av = QVBoxLayout(acard)
            av.setContentsMargins(16, 12, 16, 12)
            av.setSpacing(9)
            for row in audits:
                rl = QHBoxLayout()
                rl.setSpacing(12)
                c_lbl = QLabel(clean_copy(row.get("category") or ""))
                c_lbl.setStyleSheet("color: #F5F5F7; font-size: 13px; font-weight: 600; background: transparent;")
                p_lbl = QLabel(clean_copy(row.get("predicted_by") or ""))
                p_lbl.setWordWrap(True)
                p_lbl.setStyleSheet("color: #9A9FA9; font-size: 12px; background: transparent;")
                st = str(row.get("status") or "")
                hits = int(row.get("observed_hits") or 0)
                st_tone = "red" if "Confirmed" in st else ("amber" if "Emerging" in st else ("green" if "Controlled" in st else "neutral"))
                rl.addWidget(c_lbl, 2)
                rl.addWidget(p_lbl, 3)
                rl.addWidget(make_pill(f"{st} ({hits})", st_tone), 0)
                av.addLayout(rl)
            self.body_layout.addWidget(acard)

        self.body_layout.addStretch(1)

    def _make_meter_card(
        self,
        title: str,
        score: float,
        band: str,
        bar_color: str,
        subtitle: str,
        drivers: list[str],
        spike_driver: str | None,
    ) -> QFrame:
        card = QFrame()
        card.setObjectName("BpMeterCard")
        bd = "rgba(255,69,58,0.34)" if spike_driver else "rgba(255,255,255,0.045)"
        card.setStyleSheet(f"QFrame#BpMeterCard {{ background: #161920; border: 1px solid {bd}; border-radius: 12px; }}")
        vl = QVBoxLayout(card)
        vl.setContentsMargins(15, 12, 15, 12)
        vl.setSpacing(6)

        top = QHBoxLayout()
        top.setSpacing(8)
        tl = QLabel(title)
        tl.setWordWrap(True)
        tl.setStyleSheet("color: #F5F5F7; font-size: 13px; font-weight: 700; background: transparent;")
        sl = QLabel(f"{score:.0f}/100 · {band}")
        sl.setStyleSheet(f"color: {bar_color}; font-size: 12px; font-weight: 800; background: transparent;")
        top.addWidget(tl, 1)
        if spike_driver:
            top.addWidget(make_pill("Spike Driver", "red"))
        top.addWidget(sl)
        vl.addLayout(top)

        vl.addWidget(make_bar(score, 100.0, bar_color, height=7))

        if spike_driver:
            sp = QLabel(f"Spike alert: {spike_driver} — follow guardrail despite moderate average.")
            sp.setWordWrap(True)
            sp.setStyleSheet("color: #D2D5DF; font-size: 11px; font-weight: 600; background: transparent;")
            vl.addWidget(sp)

        if subtitle:
            sub = QLabel(subtitle)
            sub.setWordWrap(True)
            sub.setStyleSheet("color: #B4B8C4; font-size: 12px; line-height: 1.35; background: transparent;")
            vl.addWidget(sub)

        if drivers:
            drv = QLabel("Drivers:  " + "  ·  ".join(drivers))
            drv.setWordWrap(True)
            drv.setStyleSheet("color: #8E93A1; font-size: 11px; font-weight: 500; background: transparent;")
            vl.addWidget(drv)
        return card

    def _make_guardrail_card(self, g: dict[str, Any], pinned_titles: set[str]) -> QFrame:
        bg, fg, bd = _prio_style(str(g.get("priority") or "STANDARD"))
        card = QFrame()
        card.setObjectName("BpGuardrailCard")
        card.setStyleSheet(
            f"QFrame#BpGuardrailCard {{ background: #161920; border: 1px solid {bd}; border-radius: 12px; }}"
        )
        vl = QVBoxLayout(card)
        vl.setContentsMargins(16, 13, 16, 13)
        vl.setSpacing(6)

        title = str(g.get("title") or "").strip()
        rule = str(g.get("rule") or "").strip()
        disp_low = (f"{title}: {rule}" if rule else title).lower()
        already_pinned = (title.lower() in pinned_titles) or (disp_low in pinned_titles)

        top = QHBoxLayout()
        top.setSpacing(8)
        pl = QLabel(str(g.get("priority") or "STANDARD"))
        pl.setStyleSheet(
            f"QLabel {{ background: {bg}; color: {fg}; border: 1px solid {bd}; "
            "border-radius: 6px; padding: 2px 8px; font-size: 10px; font-weight: 800; }"
        )
        tl = QLabel(title)
        tl.setWordWrap(True)
        tl.setStyleSheet("color: #F5F5F7; font-size: 13px; font-weight: 700; background: transparent;")

        btn_pin = QPushButton("Pinned to Desk" if already_pinned else "Pin to Desk")
        btn_pin.setEnabled(not already_pinned)
        btn_pin.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_pin.setStyleSheet(
            "QPushButton { background: rgba(10,132,255,0.16); color: #64D2FF; border: 1px solid rgba(10,132,255,0.40); "
            "border-radius: 7px; padding: 4px 10px; font-size: 11px; font-weight: 700; }"
            "QPushButton:hover { background: rgba(10,132,255,0.30); color: #FFFFFF; }"
            "QPushButton:disabled { background: rgba(48,209,88,0.14); color: #6EE794; border: 1px solid rgba(48,209,88,0.34); }"
        )
        btn_pin.clicked.connect(lambda _=False, gr=g, b=btn_pin: self._on_pin_guardrail(gr, b))

        top.addWidget(pl)
        top.addWidget(tl, 1)
        top.addWidget(btn_pin)
        vl.addLayout(top)

        if g.get("trigger"):
            tr = QLabel(f"Trigger: {clean_copy(g['trigger'])}")
            tr.setWordWrap(True)
            tr.setStyleSheet("color: #8E93A1; font-size: 11px; font-weight: 600; background: transparent;")
            vl.addWidget(tr)

        rl = QLabel(clean_copy(rule))
        rl.setWordWrap(True)
        rl.setStyleSheet("color: #D2D5DF; font-size: 12px; line-height: 1.4; background: transparent;")
        vl.addWidget(rl)
        vl.addStretch(1)
        return card

    def _on_pin_guardrail(self, guardrail: dict[str, Any], btn: QPushButton) -> None:
        if psych_bridge.pin_guardrail_to_desk(guardrail):
            self.mutated_rules = True
            btn.setText("Pinned to Desk")
            btn.setEnabled(False)
            self.status_lbl.setText(f"Pinned '{guardrail.get('title')}' to Desk Hub.")

    def _on_seed_abc(self) -> None:
        added = psych_bridge.seed_tradebook_abc_from_blueprint()
        self.mutated_rules = True
        tot = added["a"] + added["b"] + added["c"]
        if tot > 0:
            self.status_lbl.setText(
                f"Added {added['a']} A-Game, {added['b']} B-Game tells, and {added['c']} C-Game triggers to TradeBook."
            )
        else:
            self.status_lbl.setText("A/B/C Map already contains all personalized items from your current blueprint.")
