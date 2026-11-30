from __future__ import annotations

import time
from typing import Any

from PySide6.QtCore import Qt
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from performance import psych_bridge
from performance.modules.psych_report_ui import PRIMARY_BTN_QSS, SECONDARY_BTN_QSS, fit_dialog_to_screen, make_footer_divider, render_instrument_report

_INSTRUMENT_INTRO: dict[str, dict[str, Any]] = {
    "kolbe_a": {
        "headline": "Map how you instinctively act under live market pressure.",
        "summary": "Measures conative wiring (Fact Finder, Follow Thru, Quick Start, Implementor) rather than IQ or mood — exposing whether your natural instinct pushes you to hesitate or jump early.",
        "how_to": "On each of the 36 items, pick ONE option MOST like you and ONE LEAST like you.",
        "outputs": "Feeds your Unified Blueprint Style Fit, System Drift index, and mechanical guardrails.",
        "duration": "36 items  ·  ~8 min",
    },
    "mini_ipip": {
        "headline": "Benchmark your core Big Five traits against population norms.",
        "summary": "Scores Openness, Conscientiousness, Extraversion, Agreeableness, and Neuroticism through a trading lens — flagging emotional volatility, rule discipline, and over-tinkering risk.",
        "how_to": "Rate all 20 statements 1 to 5 based on how you actually behave today, not how you wish to be.",
        "outputs": "Cross-references directly with Kolbe A to flag personality-vs-instinct collision points.",
        "duration": "20 items  ·  ~3 min",
    },
    "risk_impulsivity": {
        "headline": "Pinpoint your exact impulse and tail-risk failure pathways.",
        "summary": "Separates Negative Urgency (revenge trading after losses), Positive Urgency (oversizing after wins), Sensation Seeking (boredom trades), and Gambling vs. Investing risk.",
        "how_to": "Answer all 32 items strictly based on your real behavior with live capital at risk.",
        "outputs": "Drives your Tilt Velocity, Boredom Overtrading, and Automated Risk Lockout guardrails.",
        "duration": "32 items  ·  ~4 min",
    },
    "behavioral_task": {
        "headline": "Test how you actually react to winning and losing money — not what you say.",
        "summary": "Uses 12 capital-on-the-line trade choices to measure objective Disposition Effect (cutting winners early / holding losers) and Loss Aversion (λ).",
        "how_to": "Pick Option A or Option B on each scenario as if real account capital is on the line now.",
        "outputs": "Computes objective EV Alignment %, Early Winner Cut %, and bracket-target guardrails.",
        "duration": "12 scenarios  ·  ~3 min",
    },
}



def _esc(s: str) -> str:
    return str(s or "").replace("&", "&&")


def _band_colors(band: str) -> tuple[str, str, str]:
    b = (band or "").strip().lower()
    if any(k in b for k in ("high", "elevated", "critical", "severe", "strong friction")):
        return ("rgba(255,69,58,0.14)", "#FF6961", "rgba(255,69,58,0.38)")
    if any(k in b for k in ("moderate", "caution", "workable", "mixed")):
        return ("rgba(255,159,10,0.14)", "#FFD60A", "rgba(255,159,10,0.38)")
    if any(k in b for k in ("low", "clean", "sharp", "strong fit", "aligned", "optimal")):
        return ("rgba(48,209,88,0.14)", "#6EE794", "rgba(48,209,88,0.36)")
    return ("rgba(255,255,255,0.06)", "#A1A6B4", "rgba(255,255,255,0.12)")


def _make_pill(text: str, band: str = "") -> QLabel:
    bg, fg, bd = _band_colors(band)
    lbl = QLabel(text)
    lbl.setStyleSheet(
        f"QLabel {{ background: {bg}; color: {fg}; border: 1px solid {bd}; "
        "border-radius: 6px; padding: 2px 9px; font-size: 11px; font-weight: 700; }"
    )
    return lbl


class PsychAssessmentDialog(QDialog):
    def __init__(self, instrument_key: str, title: str, parent: QWidget | None = None):
        super().__init__(parent)
        self._key = instrument_key.strip().lower()
        self._title = title
        self._quiz = psych_bridge.get_engine().get_quiz(self._key)
        self._items: list[dict[str, Any]] = list(self._quiz.get("questions") or self._quiz.get("trials") or [])
        self._idx: int = 0
        self._answers: dict[int, dict[str, Any]] = {}
        self._item_t0: float = time.perf_counter()
        self._saved_result: dict[str, Any] | None = None
        self._did_submit: bool = False

        self.setWindowTitle(title)
        fit_dialog_to_screen(self, pref_w=960, pref_h_ratio=0.74, max_h=880)
        self.setMinimumSize(760, 560)
        self.setModal(True)
        self.setStyleSheet("QDialog { background-color: #0E1015; }")

        self._esc_sc = QShortcut(QKeySequence(Qt.Key.Key_Escape), self)
        self._esc_sc.activated.connect(self._on_close)

        self._build_ui()

        existing = psych_bridge.get_latest_instrument_report(self._key)
        if existing is not None:
            self._render_report(existing)
            self.stack.setCurrentIndex(2)
        else:
            self._show_intro()

    def result_payload(self) -> dict[str, Any] | None:
        return self._saved_result if self._did_submit else None

    def _on_close(self) -> None:
        if self._did_submit:
            self.accept()
        else:
            self.reject()

    def _build_ui(self) -> None:
        vl = QVBoxLayout(self)
        vl.setContentsMargins(22, 18, 22, 18)
        vl.setSpacing(14)

        top = QHBoxLayout()
        top.setSpacing(10)
        self.btn_back = QPushButton("‹ Back")
        self.btn_back.setObjectName("SecondaryButton")
        self.btn_back.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_back.clicked.connect(self._on_close)

        hdr = QLabel(self._title)
        hdr.setStyleSheet("color: #F5F5F7; font-size: 18px; font-weight: 700; background: transparent;")

        self.progress_pill = QLabel("")
        self.progress_pill.setStyleSheet(
            "QLabel { background: rgba(255,255,255,0.06); color: #A1A6B4; border: 1px solid rgba(255,255,255,0.10); "
            "border-radius: 8px; padding: 3px 10px; font-size: 11px; font-weight: 700; }"
        )

        top.addWidget(self.btn_back)
        top.addSpacing(4)
        top.addWidget(hdr, 1)
        top.addWidget(self.progress_pill)
        vl.addLayout(top)

        self.stack = QStackedWidget()
        self.stack.addWidget(self._build_intro_page())
        self.stack.addWidget(self._build_quiz_page())
        self.stack.addWidget(self._build_report_page())
        vl.addWidget(self.stack, 1)

    def _build_quiz_page(self) -> QWidget:
        page = QWidget()
        page.setStyleSheet("background: transparent;")
        vl = QVBoxLayout(page)
        vl.setContentsMargins(0, 2, 0, 0)
        vl.setSpacing(12)

        self.pbar = QProgressBar()
        self.pbar.setRange(0, max(1, len(self._items)))
        self.pbar.setTextVisible(False)
        self.pbar.setFixedHeight(6)
        self.pbar.setStyleSheet(
            "QProgressBar { background: rgba(255,255,255,0.08); border: none; border-radius: 3px; }"
            "QProgressBar::chunk { background: #0A84FF; border-radius: 3px; }"
        )
        vl.addWidget(self.pbar)

        framing = QLabel(str(self._quiz.get("framing") or ""))
        framing.setWordWrap(True)
        framing.setStyleSheet("color: #8E8E93; font-size: 12px; font-weight: 600; background: transparent;")
        vl.addWidget(framing)

        q_card = QFrame()
        q_card.setObjectName("PsychQuestionCard")
        q_card.setStyleSheet(
            "QFrame#PsychQuestionCard { background: #161920; border: 1px solid rgba(255,255,255,0.09); border-radius: 16px; }"
        )
        ql = QVBoxLayout(q_card)
        ql.setContentsMargins(24, 22, 24, 22)
        ql.setSpacing(14)

        self.q_section_lbl = QLabel("")
        self.q_section_lbl.setStyleSheet("color: #64D2FF; font-size: 11px; font-weight: 800; letter-spacing: 0.9px; background: transparent;")
        ql.addWidget(self.q_section_lbl)

        self.q_prompt_lbl = QLabel("")
        self.q_prompt_lbl.setWordWrap(True)
        self.q_prompt_lbl.setStyleSheet("color: #F5F5F7; font-size: 17px; font-weight: 700; line-height: 1.35; background: transparent;")
        ql.addWidget(self.q_prompt_lbl)

        self.options_layout = QVBoxLayout()
        self.options_layout.setSpacing(9)
        ql.addLayout(self.options_layout)
        ql.addStretch(1)

        vl.addWidget(q_card, 1)

        foot = QHBoxLayout()
        foot.setSpacing(10)
        self.btn_prev = QPushButton("‹ Previous")
        self.btn_prev.setObjectName("SecondaryButton")
        self.btn_prev.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_prev.clicked.connect(self._go_prev)

        self.q_hint_lbl = QLabel("")
        self.q_hint_lbl.setStyleSheet("color: #FFD60A; font-size: 12px; font-weight: 600; background: transparent;")

        self.btn_next = QPushButton("Next ›")
        self.btn_next.setObjectName("PrimaryButton")
        self.btn_next.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_next.clicked.connect(self._go_next)

        foot.addWidget(self.btn_prev)
        foot.addWidget(self.q_hint_lbl, 1)
        foot.addWidget(self.btn_next)
        vl.addLayout(foot)
        return page

    def _build_report_page(self) -> QWidget:
        page = QWidget()
        page.setStyleSheet("background: transparent;")
        vl = QVBoxLayout(page)
        vl.setContentsMargins(0, 2, 0, 0)
        vl.setSpacing(12)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setStyleSheet("QScrollArea { background: transparent; border: none; }")

        inner = QWidget()
        inner.setStyleSheet("background: transparent;")
        self.report_layout = QVBoxLayout(inner)
        self.report_layout.setContentsMargins(0, 2, 6, 10)
        self.report_layout.setSpacing(11)
        scroll.setWidget(inner)
        vl.addWidget(scroll, 1)
        vl.addWidget(make_footer_divider())

        foot = QHBoxLayout()
        foot.setSpacing(10)
        btn_retake = QPushButton("Retake Assessment")
        btn_retake.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_retake.setStyleSheet(SECONDARY_BTN_QSS)
        btn_retake.clicked.connect(self._show_intro)

        self.report_status_lbl = QLabel("")
        self.report_status_lbl.setStyleSheet("color: #6EE794; font-size: 12px; font-weight: 600; background: transparent;")

        btn_bp = QPushButton("Open Unified Blueprint ›")
        btn_bp.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_bp.setStyleSheet(SECONDARY_BTN_QSS)
        btn_bp.clicked.connect(self._on_open_blueprint)

        btn_done = QPushButton("Done")
        btn_done.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_done.setStyleSheet(PRIMARY_BTN_QSS)
        btn_done.clicked.connect(self._on_close)

        foot.addWidget(btn_retake)
        foot.addWidget(self.report_status_lbl, 1)
        foot.addWidget(btn_bp)
        foot.addWidget(btn_done)
        vl.addLayout(foot)
        return page

    @staticmethod
    def _clear_layout(layout) -> None:
        while layout.count():
            item = layout.takeAt(0)
            w = item.widget()
            sub = item.layout()
            if w is not None:
                w.deleteLater()
            elif sub is not None:
                PsychAssessmentDialog._clear_layout(sub)

    def _start_fresh_quiz(self) -> None:
        self._answers = {}
        self._idx = 0
        if hasattr(self, "btn_back"):
            self.btn_back.show()
        self.stack.setCurrentIndex(1)
        self._render_current_item()

    def _elapsed_ms(self) -> int:
        return max(100, round((time.perf_counter() - self._item_t0) * 1000))

    def _render_current_item(self) -> None:
        self._clear_layout(self.options_layout)
        self.q_hint_lbl.setText("")
        self._item_t0 = time.perf_counter()

        total = len(self._items)
        it = self._items[self._idx]
        item_id = int(it["id"])
        saved = self._answers.get(item_id, {})

        self.progress_pill.setText(f"Item {self._idx + 1} of {total}")
        self.pbar.setValue(self._idx)
        self.btn_prev.setEnabled(self._idx > 0)
        self.btn_next.setText("Submit && Score" if self._idx == total - 1 else "Next ›")

        if self._key == "kolbe_a":
            self.q_section_lbl.setText("SELECT ONE 'MOST' AND ONE 'LEAST' LIKE YOU")
            self.q_prompt_lbl.setText(str(it.get("prompt") or ""))
            opts = it.get("options") or {}
            cur_most = saved.get("most")
            cur_least = saved.get("least")

            for letter in ("A", "B", "C", "D"):
                if letter not in opts:
                    continue
                row = QFrame()
                row.setObjectName("KolbeOptRow")
                row.setStyleSheet(
                    "QFrame#KolbeOptRow { background: rgba(255,255,255,0.03); border: 1px solid rgba(255,255,255,0.08); border-radius: 10px; }"
                )
                hl = QHBoxLayout(row)
                hl.setContentsMargins(14, 10, 12, 10)
                hl.setSpacing(10)

                lbl = QLabel(f"{letter}.  {opts[letter]}")
                lbl.setWordWrap(True)
                lbl.setStyleSheet("color: #F5F5F7; font-size: 14px; font-weight: 600; background: transparent;")

                bm = QPushButton("MOST")
                bm.setCheckable(True)
                bm.setChecked(cur_most == letter)
                bm.setCursor(Qt.CursorShape.PointingHandCursor)
                bm.setFixedSize(78, 34)
                bm.setStyleSheet(
                    "QPushButton { background: rgba(255,255,255,0.05); color: #A1A6B4; border: 1px solid rgba(255,255,255,0.14); border-radius: 8px; font-size: 11px; font-weight: 700; }"
                    "QPushButton:hover { background: rgba(48,209,88,0.16); color: #FFFFFF; }"
                    "QPushButton:checked { background: #248A3D; color: #FFFFFF; border: 1.5px solid #30D158; }"
                )
                bm.clicked.connect(lambda _=False, l=letter: self._pick_kolbe(item_id, "most", l))

                bl_btn = QPushButton("LEAST")
                bl_btn.setCheckable(True)
                bl_btn.setChecked(cur_least == letter)
                bl_btn.setCursor(Qt.CursorShape.PointingHandCursor)
                bl_btn.setFixedSize(78, 34)
                bl_btn.setStyleSheet(
                    "QPushButton { background: rgba(255,255,255,0.05); color: #A1A6B4; border: 1px solid rgba(255,255,255,0.14); border-radius: 8px; font-size: 11px; font-weight: 700; }"
                    "QPushButton:hover { background: rgba(255,69,58,0.16); color: #FFFFFF; }"
                    "QPushButton:checked { background: #C9342B; color: #FFFFFF; border: 1.5px solid #FF6961; }"
                )
                bl_btn.clicked.connect(lambda _=False, l=letter: self._pick_kolbe(item_id, "least", l))

                hl.addWidget(lbl, 1)
                hl.addWidget(bm)
                hl.addWidget(bl_btn)
                self.options_layout.addWidget(row)

        elif self._key in ("mini_ipip", "risk_impulsivity"):
            sec = str(it.get("section") or ("BIG FIVE TRAIT STATEMENT" if self._key == "mini_ipip" else ""))
            stem = str(it.get("stem") or "")
            self.q_section_lbl.setText(f"{sec.upper()}" + (f"  ·  {stem}" if stem else ""))
            self.q_prompt_lbl.setText(str(it.get("text") or ""))

            labels = list(it.get("scale_labels") or self._quiz.get("scale_labels") or ["1", "2", "3", "4", "5"])
            cur_val = saved.get("value")
            for idx_v, lbl_txt in enumerate(labels, 1):
                b = QPushButton(f"{idx_v}   —   {_esc(lbl_txt)}")
                b.setCheckable(True)
                b.setChecked(cur_val == idx_v)
                b.setCursor(Qt.CursorShape.PointingHandCursor)
                b.setFixedHeight(44)
                b.setStyleSheet(
                    "QPushButton { background: rgba(255,255,255,0.035); color: #D2D5DF; border: 1px solid rgba(255,255,255,0.11); "
                    "border-radius: 10px; padding: 0px 16px; text-align: left; font-size: 13px; font-weight: 600; }"
                    "QPushButton:hover { background: rgba(255,255,255,0.08); color: #FFFFFF; border: 1px solid rgba(255,255,255,0.22); }"
                    "QPushButton:checked { background: #0A84FF; color: #FFFFFF; border: 1.5px solid #5AC8FA; font-weight: 700; }"
                )
                b.clicked.connect(lambda _=False, v=idx_v: self._pick_likert(item_id, v))
                self.options_layout.addWidget(b)

        elif self._key == "behavioral_task":
            self.q_section_lbl.setText(str(it.get("section") or "DECISION SCENARIO").upper())
            self.q_prompt_lbl.setText(str(it.get("scenario") or ""))
            opts = it.get("options") or {}
            cur_ch = saved.get("choice")
            for letter in ("A", "B"):
                if letter not in opts:
                    continue
                olbl = str(opts[letter].get("label") or "")
                b = QPushButton(f"Option {letter}:   {_esc(olbl)}")
                b.setCheckable(True)
                b.setChecked(cur_ch == letter)
                b.setCursor(Qt.CursorShape.PointingHandCursor)
                b.setMinimumHeight(58)
                b.setStyleSheet(
                    "QPushButton { background: rgba(255,255,255,0.04); color: #E5E5EA; border: 1px solid rgba(255,255,255,0.12); "
                    "border-radius: 12px; padding: 12px 18px; text-align: left; font-size: 14px; font-weight: 600; }"
                    "QPushButton:hover { background: rgba(255,255,255,0.09); color: #FFFFFF; border: 1px solid rgba(255,255,255,0.24); }"
                    "QPushButton:checked { background: #0A84FF; color: #FFFFFF; border: 1.5px solid #5AC8FA; font-weight: 700; }"
                )
                b.clicked.connect(lambda _=False, ch=letter: self._pick_binary(item_id, ch))
                self.options_layout.addWidget(b)

    def _pick_kolbe(self, item_id: int, slot: str, letter: str) -> None:
        cur = dict(self._answers.get(item_id) or {"question_id": item_id})
        other = "least" if slot == "most" else "most"
        cur[slot] = letter
        if cur.get(other) == letter:
            cur.pop(other, None)
        cur["duration_ms"] = cur.get("duration_ms", 0) + self._elapsed_ms()
        self._answers[item_id] = cur
        self._render_current_item()

    def _pick_likert(self, item_id: int, val: int) -> None:
        self._answers[item_id] = {"question_id": item_id, "value": val, "duration_ms": self._elapsed_ms()}
        if self._idx < len(self._items) - 1:
            self._idx += 1
        self._render_current_item()

    def _pick_binary(self, item_id: int, choice: str) -> None:
        self._answers[item_id] = {"trial_id": item_id, "choice": choice, "duration_ms": self._elapsed_ms()}
        if self._idx < len(self._items) - 1:
            self._idx += 1
        self._render_current_item()

    def _is_current_complete(self) -> bool:
        item_id = int(self._items[self._idx]["id"])
        ans = self._answers.get(item_id) or {}
        if self._key == "kolbe_a":
            return bool(ans.get("most")) and bool(ans.get("least")) and ans.get("most") != ans.get("least")
        if self._key in ("mini_ipip", "risk_impulsivity"):
            return "value" in ans
        if self._key == "behavioral_task":
            return "choice" in ans
        return False

    def _go_prev(self) -> None:
        if self._idx > 0:
            self._idx -= 1
            self._render_current_item()

    def _go_next(self) -> None:
        if not self._is_current_complete():
            self.q_hint_lbl.setText(
                "Select both MOST and LEAST before continuing." if self._key == "kolbe_a" else "Select an option to continue."
            )
            return
        if self._idx < len(self._items) - 1:
            self._idx += 1
            self._render_current_item()
            return
        self._submit_all()

    def _submit_all(self) -> None:
        ordered = [self._answers[int(it["id"])] for it in self._items if int(it["id"]) in self._answers]
        res = psych_bridge.submit_assessment(self._key, ordered)
        self._saved_result = res
        self._did_submit = True
        self._render_report(res)
        self.stack.setCurrentIndex(2)

    def _add_card(self, title: str, lines: list[str], badge: tuple[str, str] | None = None) -> None:
        card = QFrame()
        card.setObjectName("PsychReportCard")
        card.setStyleSheet(
            "QFrame#PsychReportCard { background: #161920; border: 1px solid rgba(255,255,255,0.09); border-radius: 13px; }"
        )
        cl = QVBoxLayout(card)
        cl.setContentsMargins(16, 13, 16, 13)
        cl.setSpacing(6)

        hdr = QHBoxLayout()
        tl = QLabel(title)
        tl.setWordWrap(True)
        tl.setStyleSheet("color: #F5F5F7; font-size: 14px; font-weight: 700; background: transparent;")
        hdr.addWidget(tl, 1)
        if badge:
            hdr.addWidget(_make_pill(badge[0], badge[1]))
        cl.addLayout(hdr)

        for ln in lines:
            if not ln:
                continue
            ll = QLabel(ln)
            ll.setWordWrap(True)
            ll.setStyleSheet("color: #C7CAD4; font-size: 12px; line-height: 1.35; background: transparent;")
            cl.addWidget(ll)
        self.report_layout.addWidget(card)

    def _render_report(self, res: dict[str, Any]) -> None:
        self._clear_layout(self.report_layout)
        self.progress_pill.setText("Saved Report")
        if hasattr(self, "btn_back"):
            self.btn_back.hide()
        render_instrument_report(self._key, self.report_layout, res, self._on_pin_report_guardrail)

    def _build_intro_page(self) -> QWidget:
        info = _INSTRUMENT_INTRO.get(self._key, {
            "headline": "Baseline trader psychology assessment.",
            "summary": str(self._quiz.get("framing") or ""),
            "how_to": "Answer honestly based on real execution under pressure.",
            "outputs": "Feeds directly into your Unified Trader Blueprint.",
            "duration": f"{len(self._items)} items",
        })
        page = QWidget(); page.setStyleSheet("background: transparent;")
        vl = QVBoxLayout(page); vl.setContentsMargins(0, 6, 0, 0); vl.setSpacing(14)

        hero = QFrame(); hero.setObjectName("PsychIntroCard")
        hero.setStyleSheet("QFrame#PsychIntroCard { background: #161920; border: 1px solid rgba(10,132,255,0.28); border-radius: 16px; }")
        hl = QVBoxLayout(hero); hl.setContentsMargins(24, 22, 24, 22); hl.setSpacing(10)
        tag = QLabel("WHAT THIS ASSESSMENT IS FOR")
        tag.setStyleSheet("color: #64D2FF; font-size: 11px; font-weight: 800; letter-spacing: 1px; background: transparent;")
        h_lbl = QLabel(str(info["headline"])); h_lbl.setWordWrap(True)
        h_lbl.setStyleSheet("color: #F5F5F7; font-size: 18px; font-weight: 700; background: transparent;")
        s_lbl = QLabel(str(info["summary"])); s_lbl.setWordWrap(True)
        s_lbl.setStyleSheet("color: #B4B8C4; font-size: 13px; line-height: 1.42; background: transparent;")
        hl.addWidget(tag); hl.addWidget(h_lbl); hl.addWidget(s_lbl)
        vl.addWidget(hero)

        row = QHBoxLayout(); row.setSpacing(12)
        for obj_n, lbl_k, txt in (("PsychIntroHow", "HOW TO ANSWER", str(info["how_to"])), ("PsychIntroOut", "WHERE THE DATA GOES", str(info["outputs"]))):
            box = QFrame(); box.setObjectName(obj_n)
            box.setStyleSheet(f"QFrame#{obj_n} {{ background: rgba(255,255,255,0.03); border: 1px solid rgba(255,255,255,0.09); border-radius: 12px; }}")
            bl = QVBoxLayout(box); bl.setContentsMargins(16, 14, 16, 14); bl.setSpacing(6)
            k = QLabel(lbl_k); k.setStyleSheet("color: #A1A6B4; font-size: 10px; font-weight: 800; letter-spacing: 0.8px; background: transparent;")
            v = QLabel(txt); v.setWordWrap(True); v.setStyleSheet("color: #E5E5EA; font-size: 13px; line-height: 1.38; background: transparent;")
            bl.addWidget(k); bl.addWidget(v, 1); row.addWidget(box, 1)
        vl.addLayout(row); vl.addStretch(1)

        foot = QHBoxLayout(); foot.setSpacing(10)
        bc = QPushButton("Cancel"); bc.setObjectName("SecondaryButton"); bc.setCursor(Qt.CursorShape.PointingHandCursor); bc.clicked.connect(self._on_close)
        bs = QPushButton("Start Assessment ›"); bs.setCursor(Qt.CursorShape.PointingHandCursor); bs.setFixedHeight(42)
        bs.setStyleSheet("QPushButton { background: #0A84FF; color: #FFFFFF; border: 1px solid #5AC8FA; border-radius: 10px; padding: 0px 22px; font-size: 14px; font-weight: 700; } QPushButton:hover { background: #2194FF; }")
        bs.clicked.connect(self._start_fresh_quiz)
        foot.addStretch(1); foot.addWidget(bc); foot.addWidget(bs)
        vl.addLayout(foot)
        return page

    def _show_intro(self) -> None:
        info = _INSTRUMENT_INTRO.get(self._key, {})
        self.progress_pill.setText(str(info.get("duration") or f"{len(self._items)} items"))
        if hasattr(self, "btn_back"):
            self.btn_back.show()
        self.stack.setCurrentIndex(0)

    def _on_pin_report_guardrail(self, guardrail: dict[str, Any], btn: QPushButton) -> None:
        if psych_bridge.pin_guardrail_to_desk(guardrail):
            self._did_submit = True
            btn.setText("Pinned to Desk")
            btn.setEnabled(False)
            if hasattr(self, "report_status_lbl"):
                self.report_status_lbl.setText(f"Pinned '{guardrail.get('title')}' to Desk Hub.")

    def _on_open_blueprint(self) -> None:
        from performance.modules.psych_blueprint_dialog import UnifiedBlueprintDialog

        dlg = UnifiedBlueprintDialog(parent=self)
        dlg.exec()
        if dlg.mutated_rules:
            self._did_submit = True
