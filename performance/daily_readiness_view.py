from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QButtonGroup,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from performance import perf_data
from performance.module_contract import ModuleRegistry, ModuleSlotCard

PHYSIO_SPECS = [
    (
        "sleep_state",
        "SLEEP / RECOVERY",
        [
            ("Sharp", "#248A3D", "#30D158"),
            ("Neutral", "#B26A00", "#FF9F0A"),
            ("Compromised", "#C9342B", "#FF6961"),
        ],
    ),
    (
        "energy_state",
        "PHYSICAL ENERGY",
        [
            ("High", "#248A3D", "#30D158"),
            ("Steady", "#0A84FF", "#5AC8FA"),
            ("Low", "#C9342B", "#FF6961"),
        ],
    ),
    (
        "stress_state",
        "STRESS / DISTRACTIONS",
        [
            ("Clear", "#248A3D", "#30D158"),
            ("Mild", "#B26A00", "#FF9F0A"),
            ("Heavy", "#C9342B", "#FF6961"),
        ],
    ),
]

BAGGAGE_OPTIONS = [
    ("Clear & Detached", "#248A3D", "#30D158"),
    ("Carrying Yesterday's P&L", "#B26A00", "#FF9F0A"),
    ("Urgency to Make Money", "#C9342B", "#FF6961"),
    ("Overconfident After Win", "#B26A00", "#FF9F0A"),
    ("Impatient / Restless", "#B26A00", "#FF9F0A"),
    ("Fatigued", "#C9342B", "#FF6961"),
]

RISK_MODE_SPECS = [
    ("Full Size", "Standard playbook risk", "#248A3D", "#30D158"),
    ("Reduced Risk", "Half size · A+ setups only", "#B26A00", "#FF9F0A"),
    ("Observe Only", "Sim / tape reading · zero live risk", "#0A84FF", "#5AC8FA"),
]

EOD_FOCUS_OPTIONS = [
    ("Yes", "#248A3D", "#30D158"),
    ("Partial", "#B26A00", "#FF9F0A"),
    ("No", "#C9342B", "#FF6961"),
]

EOD_GAME_OPTIONS = [
    ("A-Game", "#248A3D", "#30D158"),
    ("B-Game", "#B26A00", "#FF9F0A"),
    ("C-Game", "#C9342B", "#FF6961"),
]


def _pill_qss(bg: str, bd: str, height_pad: str = "6px 10px", font_px: int = 12) -> str:
    return (
        f"QPushButton {{ background: rgba(255,255,255,0.04); color: #C7CAD4; border: 1px solid rgba(255,255,255,0.12); "
        f"border-radius: 8px; padding: {height_pad}; font-size: {font_px}px; font-weight: 600; }}"
        "QPushButton:hover { background: rgba(255,255,255,0.09); color: #FFFFFF; border: 1px solid rgba(255,255,255,0.22); }"
        f"QPushButton:checked {{ background: {bg}; color: #FFFFFF; border: 1.5px solid {bd}; font-weight: 700; }}"
    )


def _esc_btn(text: str) -> str:
    return text.replace("&", "&&")


class DailyReadinessView(QWidget):
    """
    Phase 2 — Complete Daily Readiness Core:
      1. 60-Second Morning Work-Up (Physiological Baseline, Mental Baggage, Smart Risk Recommendation,
         Session Risk Commitment, and Process Focus with auto-suggested recent leaks).
      2. Daily Cognitive Module Slot (mounts Phase 3 Go / No-Go Test automatically).
      3. 20-Second End-of-Day Closeout (Focus Executed, Lowest State Hit, B-Game Drift Tells, 1-line Note).
      4. Recent Daily Sessions Log (click any day to inspect or finish EOD closeout).
    """

    readiness_changed = Signal()

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self._active_date: str = perf_data.today_session_date()
        self._module_cards: list[ModuleSlotCard] = []
        self._physio_groups: dict[str, QButtonGroup] = {}
        self._physio_btns: dict[str, dict[str, QPushButton]] = {}
        self._baggage_btns: dict[str, QPushButton] = {}
        self._tell_btns: dict[str, QPushButton] = {}
        self._recommended_mode: str = ""
        self._build_ui()
        self.refresh_all()

    def _build_ui(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setStyleSheet("QScrollArea { background: transparent; border: none; }")

        body = QWidget()
        body.setStyleSheet("background: transparent;")
        bl = QVBoxLayout(body)
        bl.setContentsMargins(0, 6, 4, 24)
        bl.setSpacing(16)

        # 1. 60-SECOND MORNING WORK-UP & SESSION RISK GATE
        gate_card = QFrame()
        gate_card.setObjectName("PerfGateCard")
        gate_card.setStyleSheet(
            "QFrame#PerfGateCard { background: #161920; border: 1px solid rgba(10,132,255,0.28); border-radius: 16px; }"
        )
        gl = QVBoxLayout(gate_card)
        gl.setContentsMargins(20, 18, 20, 18)
        gl.setSpacing(14)

        gh = QHBoxLayout()
        gh.setSpacing(10)
        self.date_title_lbl = QLabel("MORNING WORK-UP")
        self.date_title_lbl.setStyleSheet("color: #64D2FF; font-size: 11px; font-weight: 800; letter-spacing: 1px; background: transparent;")
        self.btn_back_today = QPushButton("Back to Today")
        self.btn_back_today.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_back_today.setStyleSheet(
            "QPushButton { background: transparent; color: #64D2FF; border: none; font-size: 12px; font-weight: 600; }"
            "QPushButton:hover { color: #FFFFFF; }"
        )
        self.btn_back_today.clicked.connect(self._select_today)
        self.btn_back_today.hide()
        self.gate_state_pill = QLabel("Not Logged Today")
        gh.addWidget(self.date_title_lbl)
        gh.addWidget(self.btn_back_today)
        gh.addStretch(1)
        gh.addWidget(self.gate_state_pill)
        gl.addLayout(gh)

        phys_row = QHBoxLayout()
        phys_row.setSpacing(12)
        for field_key, title_txt, opts in PHYSIO_SPECS:
            sub_card = QFrame()
            sub_card.setObjectName("PerfPhysioCard")
            sub_card.setStyleSheet(
                "QFrame#PerfPhysioCard { background: rgba(255,255,255,0.025); border: 1px solid rgba(255,255,255,0.07); border-radius: 11px; }"
            )
            sv = QVBoxLayout(sub_card)
            sv.setContentsMargins(12, 10, 12, 10)
            sv.setSpacing(8)

            sl = QLabel(title_txt)
            sl.setStyleSheet("color: #A1A6B4; font-size: 10px; font-weight: 800; letter-spacing: 0.8px; background: transparent;")
            sv.addWidget(sl)

            br = QHBoxLayout()
            br.setSpacing(6)
            grp = QButtonGroup(self)
            grp.setExclusive(True)
            self._physio_groups[field_key] = grp
            self._physio_btns[field_key] = {}
            for opt_lbl, bg, bd in opts:
                b = QPushButton(_esc_btn(opt_lbl))
                b.setCheckable(True)
                b.setCursor(Qt.CursorShape.PointingHandCursor)
                b.setFixedHeight(34)
                b.setStyleSheet(_pill_qss(bg, bd, "4px 6px", 12))
                b.clicked.connect(self._update_recommendation)
                grp.addButton(b)
                self._physio_btns[field_key][opt_lbl] = b
                br.addWidget(b, 1)
            sv.addLayout(br)
            phys_row.addWidget(sub_card, 1)
        gl.addLayout(phys_row)

        bag_lbl = QLabel("PRE-SESSION MENTAL CARRYOVER  (SELECT ALL THAT APPLY)")
        bag_lbl.setStyleSheet("color: #A1A6B4; font-size: 10px; font-weight: 800; letter-spacing: 0.8px; background: transparent;")
        gl.addWidget(bag_lbl)

        bag_grid = QGridLayout()
        bag_grid.setSpacing(8)
        for idx, (flag_txt, bg, bd) in enumerate(BAGGAGE_OPTIONS):
            cb = QPushButton(_esc_btn(flag_txt))
            cb.setCheckable(True)
            cb.setCursor(Qt.CursorShape.PointingHandCursor)
            cb.setFixedHeight(34)
            cb.setStyleSheet(_pill_qss(bg, bd, "4px 10px", 12))
            cb.clicked.connect(lambda _=False, ft=flag_txt: self._on_baggage_toggled(ft))
            self._baggage_btns[flag_txt] = cb
            r, c = divmod(idx, 3)
            bag_grid.addWidget(cb, r, c)
        gl.addLayout(bag_grid)

        self.rec_bar = QFrame()
        self.rec_bar.setObjectName("PerfRecBar")
        self.rec_bar.setStyleSheet(
            "QFrame#PerfRecBar { background: rgba(255,255,255,0.03); border: 1px solid rgba(255,255,255,0.08); border-radius: 10px; }"
        )
        rbl = QHBoxLayout(self.rec_bar)
        rbl.setContentsMargins(14, 9, 12, 9)
        rbl.setSpacing(10)
        self.rec_lbl = QLabel("Select your physiological baseline and mental carryover to calculate a suggested risk tier.")
        self.rec_lbl.setWordWrap(True)
        self.rec_lbl.setStyleSheet("color: #9A9FA9; font-size: 12px; font-weight: 600; background: transparent;")
        self.btn_apply_rec = QPushButton("Apply Suggestion")
        self.btn_apply_rec.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_apply_rec.setFixedHeight(28)
        self.btn_apply_rec.setStyleSheet(
            "QPushButton { background: rgba(255,255,255,0.07); color: #F5F5F7; border: 1px solid rgba(255,255,255,0.16); "
            "border-radius: 7px; padding: 0px 12px; font-size: 11px; font-weight: 700; }"
            "QPushButton:hover { background: rgba(255,255,255,0.15); color: #FFFFFF; }"
        )
        self.btn_apply_rec.clicked.connect(self._apply_recommended_mode)
        self.btn_apply_rec.hide()
        rbl.addWidget(self.rec_lbl, 1)
        rbl.addWidget(self.btn_apply_rec)
        gl.addWidget(self.rec_bar)

        rm_lbl = QLabel("SESSION RISK COMMITMENT")
        rm_lbl.setStyleSheet("color: #A1A6B4; font-size: 10px; font-weight: 800; letter-spacing: 0.8px; background: transparent;")
        gl.addWidget(rm_lbl)

        rm_row = QHBoxLayout()
        rm_row.setSpacing(10)
        self._risk_grp = QButtonGroup(self)
        self._risk_grp.setExclusive(True)
        self._risk_btns: dict[str, QPushButton] = {}
        for mode_name, mode_sub, bg, bd in RISK_MODE_SPECS:
            btn = QPushButton(f"{mode_name}\n{mode_sub}")
            btn.setCheckable(True)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.setFixedHeight(54)
            btn.setStyleSheet(_pill_qss(bg, bd, "6px 12px", 13))
            self._risk_grp.addButton(btn)
            self._risk_btns[mode_name] = btn
            rm_row.addWidget(btn, 1)
        gl.addLayout(rm_row)

        pf_lbl = QLabel("TODAY'S SINGLE PROCESS FOCUS  (SHOWN IN STALKING SHIELD)")
        pf_lbl.setStyleSheet("color: #A1A6B4; font-size: 10px; font-weight: 800; letter-spacing: 0.8px; background: transparent;")
        gl.addWidget(pf_lbl)

        pf_row = QHBoxLayout()
        pf_row.setSpacing(10)
        self.focus_edit = QLineEdit()
        self.focus_edit.setPlaceholderText("e.g. Zero anticipated entries — wait for 15s candle close")
        self.focus_edit.setMinimumHeight(38)
        self.focus_edit.setStyleSheet(
            "QLineEdit { background: #10131A; color: #F5F5F7; border: 1px solid rgba(255,255,255,0.12); "
            "border-radius: 9px; padding: 6px 12px; font-size: 13px; }"
            "QLineEdit:focus { border: 1px solid #0A84FF; }"
        )
        self.btn_save_gate = QPushButton("Lock In Morning Readiness")
        self.btn_save_gate.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_save_gate.setFixedHeight(38)
        self.btn_save_gate.setStyleSheet(
            "QPushButton { background: #0A84FF; color: #FFFFFF; border: 1px solid #5AC8FA; "
            "border-radius: 9px; padding: 0px 18px; font-size: 13px; font-weight: 700; }"
            "QPushButton:hover { background: #2194FF; }"
        )
        self.btn_save_gate.clicked.connect(self._on_save_morning)
        pf_row.addWidget(self.focus_edit, 1)
        pf_row.addWidget(self.btn_save_gate)
        gl.addLayout(pf_row)

        self.focus_sugg_row = QHBoxLayout()
        self.focus_sugg_row.setSpacing(6)
        gl.addLayout(self.focus_sugg_row)

        self.saved_hint_lbl = QLabel("")
        self.saved_hint_lbl.setStyleSheet("color: #6EE794; font-size: 12px; font-weight: 600; background: transparent;")
        self.saved_hint_lbl.hide()
        gl.addWidget(self.saved_hint_lbl)

        bl.addWidget(gate_card)

        # 2. DAILY COGNITIVE CHECKS (Phase 3 Go / No-Go Plug-In Slot)
        mod_hdr = QLabel("DAILY COGNITIVE CHECKS")
        mod_hdr.setStyleSheet("color: #A1A6B4; font-size: 11px; font-weight: 800; letter-spacing: 0.9px; padding-top: 2px; background: transparent;")
        bl.addWidget(mod_hdr)

        self.daily_modules_layout = QVBoxLayout()
        self.daily_modules_layout.setSpacing(10)
        bl.addLayout(self.daily_modules_layout)

        # 3. 20-SECOND END-OF-DAY CLOSEOUT
        eod_card = QFrame()
        eod_card.setObjectName("PerfEodCard")
        eod_card.setStyleSheet(
            "QFrame#PerfEodCard { background: #161920; border: 1px solid rgba(255,255,255,0.09); border-radius: 16px; }"
        )
        el = QVBoxLayout(eod_card)
        el.setContentsMargins(20, 16, 20, 16)
        el.setSpacing(12)

        eh = QHBoxLayout()
        eh.setSpacing(10)
        self.eod_title_lbl = QLabel("END-OF-DAY CLOSEOUT  (20 SECONDS)")
        self.eod_title_lbl.setStyleSheet("color: #E5E5EA; font-size: 11px; font-weight: 800; letter-spacing: 0.9px; background: transparent;")
        self.eod_status_pill = QLabel("Pending")
        eh.addWidget(self.eod_title_lbl)
        eh.addStretch(1)
        eh.addWidget(self.eod_status_pill)
        el.addLayout(eh)

        eod_top = QHBoxLayout()
        eod_top.setSpacing(14)

        ef_col = QVBoxLayout()
        ef_col.setSpacing(6)
        ef_lbl = QLabel("PROCESS FOCUS EXECUTED?")
        ef_lbl.setStyleSheet("color: #A1A6B4; font-size: 10px; font-weight: 800; letter-spacing: 0.8px; background: transparent;")
        ef_col.addWidget(ef_lbl)
        ef_row = QHBoxLayout()
        ef_row.setSpacing(6)
        self._eod_focus_grp = QButtonGroup(self)
        self._eod_focus_grp.setExclusive(True)
        self._eod_focus_btns: dict[str, QPushButton] = {}
        for opt_lbl, bg, bd in EOD_FOCUS_OPTIONS:
            b = QPushButton(opt_lbl)
            b.setCheckable(True)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.setFixedHeight(34)
            b.setStyleSheet(_pill_qss(bg, bd, "4px 10px", 12))
            self._eod_focus_grp.addButton(b)
            self._eod_focus_btns[opt_lbl] = b
            ef_row.addWidget(b, 1)
        ef_col.addLayout(ef_row)

        eg_col = QVBoxLayout()
        eg_col.setSpacing(6)
        eg_lbl = QLabel("LOWEST PERFORMANCE STATE HIT TODAY")
        eg_lbl.setStyleSheet("color: #A1A6B4; font-size: 10px; font-weight: 800; letter-spacing: 0.8px; background: transparent;")
        eg_col.addWidget(eg_lbl)
        eg_row = QHBoxLayout()
        eg_row.setSpacing(6)
        self._eod_game_grp = QButtonGroup(self)
        self._eod_game_grp.setExclusive(True)
        self._eod_game_btns: dict[str, QPushButton] = {}
        for opt_lbl, bg, bd in EOD_GAME_OPTIONS:
            b = QPushButton(opt_lbl)
            b.setCheckable(True)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.setFixedHeight(34)
            b.setStyleSheet(_pill_qss(bg, bd, "4px 10px", 12))
            self._eod_game_grp.addButton(b)
            self._eod_game_btns[opt_lbl] = b
            eg_row.addWidget(b, 1)
        eg_col.addLayout(eg_row)

        eod_top.addLayout(ef_col, 1)
        eod_top.addLayout(eg_col, 1)
        el.addLayout(eod_top)

        tells_lbl = QLabel("EARLY DRIFT / B-GAME TELLS NOTICED  (OPTIONAL)")
        tells_lbl.setStyleSheet("color: #A1A6B4; font-size: 10px; font-weight: 800; letter-spacing: 0.8px; background: transparent;")
        el.addWidget(tells_lbl)

        self.eod_tells_grid = QGridLayout()
        self.eod_tells_grid.setSpacing(7)
        el.addLayout(self.eod_tells_grid)

        eod_bot = QHBoxLayout()
        eod_bot.setSpacing(10)
        self.eod_note_edit = QLineEdit()
        self.eod_note_edit.setPlaceholderText("Optional 1-line note: What triggered any drift into B-Game or C-Game?")
        self.eod_note_edit.setMinimumHeight(36)
        self.eod_note_edit.setStyleSheet(
            "QLineEdit { background: #10131A; color: #F5F5F7; border: 1px solid rgba(255,255,255,0.12); "
            "border-radius: 9px; padding: 6px 12px; font-size: 13px; }"
            "QLineEdit:focus { border: 1px solid #0A84FF; }"
        )
        btn_save_eod = QPushButton("Save Closeout")
        btn_save_eod.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_save_eod.setFixedHeight(36)
        btn_save_eod.setStyleSheet(
            "QPushButton { background: rgba(255,255,255,0.08); color: #F5F5F7; border: 1px solid rgba(255,255,255,0.18); "
            "border-radius: 9px; padding: 0px 18px; font-size: 13px; font-weight: 700; }"
            "QPushButton:hover { background: rgba(255,255,255,0.16); color: #FFFFFF; }"
        )
        btn_save_eod.clicked.connect(self._on_save_eod)
        eod_bot.addWidget(self.eod_note_edit, 1)
        eod_bot.addWidget(btn_save_eod)
        el.addLayout(eod_bot)

        self.eod_hint_lbl = QLabel("")
        self.eod_hint_lbl.setStyleSheet("color: #6EE794; font-size: 12px; font-weight: 600; background: transparent;")
        self.eod_hint_lbl.hide()
        el.addWidget(self.eod_hint_lbl)

        bl.addWidget(eod_card)

        # 3B. 14-DAY PERFORMANCE PULSE
        pulse_hdr = QLabel("14-DAY PERFORMANCE PULSE")
        pulse_hdr.setStyleSheet("color: #A1A6B4; font-size: 11px; font-weight: 800; letter-spacing: 0.9px; padding-top: 2px; background: transparent;")
        bl.addWidget(pulse_hdr)

        self.pulse_card = QFrame()
        self.pulse_card.setObjectName("PerfPulseCard")
        self.pulse_card.setStyleSheet(
            "QFrame#PerfPulseCard { background: #161920; border: 1px solid rgba(255,255,255,0.06); border-radius: 14px; }"
        )
        pl = QHBoxLayout(self.pulse_card)
        pl.setContentsMargins(16, 12, 16, 12)
        pl.setSpacing(14)

        def _make_pulse_col(title_txt: str):
            col = QVBoxLayout()
            col.setSpacing(3)
            k = QLabel(title_txt)
            k.setStyleSheet("color: #8E93A1; font-size: 10px; font-weight: 800; letter-spacing: 0.7px; background: transparent;")
            v = QLabel("—")
            v.setStyleSheet("color: #F5F5F7; font-size: 17px; font-weight: 800; background: transparent;")
            s = QLabel("Log EOD closeouts to populate")
            s.setWordWrap(True)
            s.setStyleSheet("color: #8E93A1; font-size: 11px; background: transparent;")
            col.addWidget(k)
            col.addWidget(v)
            col.addWidget(s)
            pl.addLayout(col, 1)
            return v, s

        self.pulse_focus_val, self.pulse_focus_sub = _make_pulse_col("PROCESS FOCUS COMPLIANCE")
        self.pulse_tell_val, self.pulse_tell_sub = _make_pulse_col("TOP B-GAME DRIFT TELL")
        self.pulse_gng_val, self.pulse_gng_sub = _make_pulse_col("GO / NO-GO RT TREND")
        bl.addWidget(self.pulse_card)

        # 4. RECENT DAILY SESSIONS LOG
        hist_hdr = QLabel("RECENT DAILY SESSIONS  (CLICK ANY DAY TO VIEW OR COMPLETE CLOSEOUT)")
        hist_hdr.setStyleSheet("color: #A1A6B4; font-size: 11px; font-weight: 800; letter-spacing: 0.9px; padding-top: 2px; background: transparent;")
        bl.addWidget(hist_hdr)

        self.history_card = QFrame()
        self.history_card.setObjectName("PerfHistoryCard")
        self.history_card.setStyleSheet(
            "QFrame#PerfHistoryCard { background: #161920; border: 1px solid rgba(255,255,255,0.08); border-radius: 14px; }"
        )
        self.history_layout = QVBoxLayout(self.history_card)
        self.history_layout.setContentsMargins(16, 12, 16, 12)
        self.history_layout.setSpacing(6)
        bl.addWidget(self.history_card)

        bl.addStretch(1)
        scroll.setWidget(body)
        outer.addWidget(scroll)

    @staticmethod
    def _clear_layout(layout) -> None:
        while layout.count():
            item = layout.takeAt(0)
            w = item.widget()
            if w is not None:
                w.deleteLater()

    def _select_today(self) -> None:
        self._active_date = perf_data.today_session_date()
        self.saved_hint_lbl.hide()
        self.eod_hint_lbl.hide()
        self.refresh_all()

    def _select_date(self, session_date: str) -> None:
        self._active_date = session_date
        self.saved_hint_lbl.hide()
        self.eod_hint_lbl.hide()
        self.refresh_all()

    def _rebuild_focus_suggestions(self) -> None:
        self._clear_layout(self.focus_sugg_row)
        lbl = QLabel("Quick pick:")
        lbl.setStyleSheet("color: #6E727D; font-size: 11px; font-weight: 600; background: transparent;")
        self.focus_sugg_row.addWidget(lbl)

        for chip_lbl, focus_txt in perf_data.get_recent_leak_suggestions(limit=4):
            b = QPushButton(_esc_btn(chip_lbl))
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.setToolTip(focus_txt)
            b.setStyleSheet(
                "QPushButton { background: rgba(255,255,255,0.04); color: #9A9FA9; border: 1px solid rgba(255,255,255,0.10); "
                "border-radius: 7px; padding: 3px 9px; font-size: 11px; font-weight: 600; }"
                "QPushButton:hover { background: rgba(10,132,255,0.18); color: #FFFFFF; border: 1px solid rgba(10,132,255,0.40); }"
            )
            b.clicked.connect(lambda _=False, ft=focus_txt: self.focus_edit.setText(ft))
            self.focus_sugg_row.addWidget(b)
        self.focus_sugg_row.addStretch(1)

    def _rebuild_eod_tells(self, selected_tells: list[str]) -> None:
        self._clear_layout(self.eod_tells_grid)
        self._tell_btns = {}
        selected_lower = {s.lower() for s in selected_tells}
        tells = perf_data.get_b_game_tell_options()
        for t in selected_tells:
            if t.lower() not in {x.lower() for x in tells}:
                tells.append(t)

        for idx, tell in enumerate(tells):
            b = QPushButton(_esc_btn(tell))
            b.setCheckable(True)
            b.setChecked(tell.lower() in selected_lower)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.setFixedHeight(32)
            b.setStyleSheet(_pill_qss("#B26A00", "#FF9F0A", "4px 10px", 12))
            self._tell_btns[tell] = b
            r, c = divmod(idx, 3)
            self.eod_tells_grid.addWidget(b, r, c)

    def refresh_all(self) -> None:
        today = perf_data.today_session_date()
        is_today = self._active_date == today
        self.date_title_lbl.setText(
            f"MORNING WORK-UP  ·  {self._active_date}" + ("" if is_today else "  (PAST SESSION)")
        )
        self.btn_back_today.setVisible(not is_today)
        self.btn_save_gate.setText("Lock In Morning Readiness" if is_today else f"Update {self._active_date}")
        self.eod_title_lbl.setText(f"END-OF-DAY CLOSEOUT  ·  {self._active_date}")

        rec = perf_data.get_daily_readiness(self._active_date) or {}

        for field_key, grp in self._physio_groups.items():
            val = str(rec.get(field_key) or "")
            grp.setExclusive(False)
            for opt_lbl, btn in self._physio_btns[field_key].items():
                btn.setChecked(opt_lbl == val)
            grp.setExclusive(True)

        saved_baggage = set(rec.get("baggage") or [])
        for flag_txt, btn in self._baggage_btns.items():
            btn.setChecked(flag_txt in saved_baggage)

        rm = str(rec.get("risk_mode") or "")
        self._risk_grp.setExclusive(False)
        for name, btn in self._risk_btns.items():
            btn.setChecked(name == rm)
        self._risk_grp.setExclusive(True)
        self.focus_edit.setText(str(rec.get("process_focus") or ""))
        self._update_gate_pill(rm)
        self._update_recommendation()
        self._rebuild_focus_suggestions()

        eod_res = str(rec.get("eod_focus_result") or "")
        self._eod_focus_grp.setExclusive(False)
        for k, btn in self._eod_focus_btns.items():
            btn.setChecked(k == eod_res)
        self._eod_focus_grp.setExclusive(True)

        eod_game = str(rec.get("eod_lowest_state") or "")
        self._eod_game_grp.setExclusive(False)
        for k, btn in self._eod_game_btns.items():
            btn.setChecked(k == eod_game)
        self._eod_game_grp.setExclusive(True)

        self._rebuild_eod_tells(list(rec.get("eod_tells") or []))
        self.eod_note_edit.setText(str(rec.get("eod_note") or ""))
        self._update_eod_pill(eod_res, eod_game)

        self._clear_layout(self.daily_modules_layout)
        self._module_cards = []
        for mod in ModuleRegistry.list_by_category("daily"):
            card = ModuleSlotCard(mod, parent=self)
            card.module_completed.connect(lambda _k: self.refresh_all())
            self.daily_modules_layout.addWidget(card)
            self._module_cards.append(card)

        self._refresh_pulse_14d()
        self._clear_layout(self.history_layout)
        recent = perf_data.list_recent_readiness(limit=10)
        if not recent:
            empty = QLabel("No daily readiness sessions logged yet. Complete your first Morning Work-Up above.")
            empty.setStyleSheet("color: #8E8E93; font-size: 13px; background: transparent;")
            self.history_layout.addWidget(empty)
            return

        for r in recent:
            sdate = str(r.get("session_date") or "")
            is_sel = sdate == self._active_date
            row_btn = QPushButton()
            row_btn.setCursor(Qt.CursorShape.PointingHandCursor)
            row_btn.setFixedHeight(38)
            row_btn.setStyleSheet(
                (
                    "QPushButton { background: rgba(10,132,255,0.14); border: 1px solid rgba(10,132,255,0.38); border-radius: 9px; text-align: left; }"
                    if is_sel
                    else "QPushButton { background: rgba(255,255,255,0.025); border: 1px solid rgba(255,255,255,0.06); border-radius: 9px; text-align: left; }"
                    "QPushButton:hover { background: rgba(255,255,255,0.06); border: 1px solid rgba(255,255,255,0.14); }"
                )
            )
            row_btn.clicked.connect(lambda _=False, sd=sdate: self._select_date(sd))

            rl = QHBoxLayout(row_btn)
            rl.setContentsMargins(12, 0, 12, 0)
            rl.setSpacing(12)

            d_lbl = QLabel(sdate)
            d_lbl.setFixedWidth(88)
            d_lbl.setStyleSheet("color: #E5E5EA; font-size: 12px; font-weight: 700; background: transparent;")

            m_txt = r.get("risk_mode") or "Unset"
            m_col = "#6EE794" if m_txt == "Full Size" else ("#FFD60A" if m_txt == "Reduced Risk" else ("#64D2FF" if m_txt == "Observe Only" else "#8E8E93"))
            m_lbl = QLabel(m_txt)
            m_lbl.setFixedWidth(96)
            m_lbl.setStyleSheet(f"color: {m_col}; font-size: 12px; font-weight: 700; background: transparent;")

            phys_parts = [x for x in (r.get("sleep_state"), r.get("energy_state"), r.get("stress_state")) if x]
            p_lbl = QLabel(" · ".join(phys_parts) if phys_parts else "—")
            p_lbl.setFixedWidth(180)
            p_lbl.setStyleSheet("color: #9A9FA9; font-size: 12px; background: transparent;")

            f_lbl = QLabel(r.get("process_focus") or "—")
            f_lbl.setStyleSheet("color: #C7CAD4; font-size: 12px; background: transparent;")

            eod_parts = []
            if r.get("eod_lowest_state"):
                eod_parts.append(str(r["eod_lowest_state"]))
            if r.get("eod_focus_result"):
                eod_parts.append(f"Focus: {r['eod_focus_result']}")
            eod_txt = " · ".join(eod_parts) if eod_parts else "EOD Pending"
            eod_col = "#6EE794" if (r.get("eod_lowest_state") == "A-Game" and r.get("eod_focus_result") == "Yes") else ("#FF6961" if r.get("eod_lowest_state") == "C-Game" else "#8E8E93")
            e_lbl = QLabel(eod_txt)
            e_lbl.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            e_lbl.setStyleSheet(f"color: {eod_col}; font-size: 11px; font-weight: 700; background: transparent;")

            for _w in (d_lbl, m_lbl, p_lbl, f_lbl, e_lbl):
                _w.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
            rl.addWidget(d_lbl)
            rl.addWidget(m_lbl)
            rl.addWidget(p_lbl)
            rl.addWidget(f_lbl, 1)
            rl.addWidget(e_lbl)
            self.history_layout.addWidget(row_btn)

    def _on_baggage_toggled(self, clicked_flag: str) -> None:
        if clicked_flag == "Clear & Detached":
            if self._baggage_btns["Clear & Detached"].isChecked():
                for k, btn in self._baggage_btns.items():
                    if k != "Clear & Detached":
                        btn.setChecked(False)
        else:
            if self._baggage_btns[clicked_flag].isChecked():
                self._baggage_btns["Clear & Detached"].setChecked(False)
        self._update_recommendation()

    def _current_physio(self) -> tuple[str, str, str]:
        vals = {}
        for field_key, btns in self._physio_btns.items():
            vals[field_key] = next((k for k, b in btns.items() if b.isChecked()), "")
        return vals.get("sleep_state", ""), vals.get("energy_state", ""), vals.get("stress_state", "")

    def _current_baggage(self) -> list[str]:
        return [k for k, b in self._baggage_btns.items() if b.isChecked()]

    def _update_recommendation(self) -> None:
        sl, en, st = self._current_physio()
        bag = self._current_baggage()
        gng_run = perf_data.get_latest_assessment_run("go_nogo", session_date=self._active_date)
        gng_metrics = (gng_run.get("metrics") or None) if gng_run else None
        rec_mode, reason = perf_data.recommend_risk_mode(sl, en, st, bag, go_nogo_metrics=gng_metrics)
        self._recommended_mode = rec_mode
        self.rec_lbl.setText(reason)

        if rec_mode == "Full Size":
            self.rec_bar.setStyleSheet("QFrame#PerfRecBar { background: rgba(48,209,88,0.08); border: 1px solid rgba(48,209,88,0.28); border-radius: 10px; }")
            self.rec_lbl.setStyleSheet("color: #6EE794; font-size: 12px; font-weight: 600; background: transparent;")
            self.btn_apply_rec.setText("Apply Full Size")
            self.btn_apply_rec.show()
        elif rec_mode == "Reduced Risk":
            self.rec_bar.setStyleSheet("QFrame#PerfRecBar { background: rgba(255,159,10,0.09); border: 1px solid rgba(255,159,10,0.32); border-radius: 10px; }")
            self.rec_lbl.setStyleSheet("color: #FFD60A; font-size: 12px; font-weight: 600; background: transparent;")
            self.btn_apply_rec.setText("Apply Reduced Risk")
            self.btn_apply_rec.show()
        elif rec_mode == "Observe Only":
            self.rec_bar.setStyleSheet("QFrame#PerfRecBar { background: rgba(255,69,58,0.09); border: 1px solid rgba(255,69,58,0.34); border-radius: 10px; }")
            self.rec_lbl.setStyleSheet("color: #FF6961; font-size: 12px; font-weight: 600; background: transparent;")
            self.btn_apply_rec.setText("Apply Observe Only")
            self.btn_apply_rec.show()
        else:
            self.rec_bar.setStyleSheet("QFrame#PerfRecBar { background: rgba(255,255,255,0.03); border: 1px solid rgba(255,255,255,0.08); border-radius: 10px; }")
            self.rec_lbl.setStyleSheet("color: #9A9FA9; font-size: 12px; font-weight: 600; background: transparent;")
            self.btn_apply_rec.hide()

    def _apply_recommended_mode(self) -> None:
        if self._recommended_mode in self._risk_btns:
            self._risk_btns[self._recommended_mode].setChecked(True)

    def _update_gate_pill(self, risk_mode: str) -> None:
        if risk_mode == "Full Size":
            self.gate_state_pill.setText("Active: Full Size")
            self.gate_state_pill.setStyleSheet(
                "QLabel { background: rgba(48,209,88,0.16); color: #6EE794; border: 1px solid rgba(48,209,88,0.42); "
                "border-radius: 8px; padding: 3px 10px; font-size: 11px; font-weight: 700; }"
            )
        elif risk_mode == "Reduced Risk":
            self.gate_state_pill.setText("Active: Reduced Risk · A+ Only")
            self.gate_state_pill.setStyleSheet(
                "QLabel { background: rgba(255,159,10,0.16); color: #FFD60A; border: 1px solid rgba(255,159,10,0.42); "
                "border-radius: 8px; padding: 3px 10px; font-size: 11px; font-weight: 700; }"
            )
        elif risk_mode == "Observe Only":
            self.gate_state_pill.setText("Active: Observe Only")
            self.gate_state_pill.setStyleSheet(
                "QLabel { background: rgba(10,132,255,0.16); color: #64D2FF; border: 1px solid rgba(10,132,255,0.42); "
                "border-radius: 8px; padding: 3px 10px; font-size: 11px; font-weight: 700; }"
            )
        else:
            self.gate_state_pill.setText("Not Logged")
            self.gate_state_pill.setStyleSheet(
                "QLabel { background: rgba(255,255,255,0.06); color: #A1A6B4; border: 1px solid rgba(255,255,255,0.12); "
                "border-radius: 8px; padding: 3px 10px; font-size: 11px; font-weight: 700; }"
            )

    def _update_eod_pill(self, focus_res: str, lowest_state: str) -> None:
        if focus_res or lowest_state:
            parts = [p for p in (lowest_state, f"Focus: {focus_res}" if focus_res else "") if p]
            self.eod_status_pill.setText(" · ".join(parts))
            col, bg, bd = (
                ("#6EE794", "rgba(48,209,88,0.15)", "rgba(48,209,88,0.38)")
                if lowest_state == "A-Game"
                else (
                    ("#FF6961", "rgba(255,69,58,0.15)", "rgba(255,69,58,0.38)")
                    if lowest_state == "C-Game"
                    else ("#FFD60A", "rgba(255,159,10,0.15)", "rgba(255,159,10,0.38)")
                )
            )
            self.eod_status_pill.setStyleSheet(
                f"QLabel {{ background: {bg}; color: {col}; border: 1px solid {bd}; border-radius: 8px; padding: 3px 10px; font-size: 11px; font-weight: 700; }}"
            )
        else:
            self.eod_status_pill.setText("Pending")
            self.eod_status_pill.setStyleSheet(
                "QLabel { background: rgba(255,255,255,0.06); color: #A1A6B4; border: 1px solid rgba(255,255,255,0.12); "
                "border-radius: 8px; padding: 3px 10px; font-size: 11px; font-weight: 700; }"
            )

    def _on_save_morning(self) -> None:
        sl, en, st = self._current_physio()
        bag = self._current_baggage()
        selected_mode = next((k for k, b in self._risk_btns.items() if b.isChecked()), "")
        if not selected_mode and self._recommended_mode:
            selected_mode = self._recommended_mode
            self._risk_btns[selected_mode].setChecked(True)
        if not selected_mode:
            self.saved_hint_lbl.setText("Select your physiological baseline or a Session Risk Commitment before saving.")
            self.saved_hint_lbl.setStyleSheet("color: #FFD60A; font-size: 12px; font-weight: 600; background: transparent;")
            self.saved_hint_lbl.show()
            return

        perf_data.save_daily_readiness(
            {
                "sleep_state": sl,
                "energy_state": en,
                "stress_state": st,
                "baggage": bag,
                "risk_mode": selected_mode,
                "process_focus": self.focus_edit.text().strip(),
            },
            session_date=self._active_date,
        )
        self.saved_hint_lbl.setText(f"Morning Work-Up locked for {self._active_date} — synced to Desk Hub.")
        self.saved_hint_lbl.setStyleSheet("color: #6EE794; font-size: 12px; font-weight: 600; background: transparent;")
        self.saved_hint_lbl.show()
        self.refresh_all()
        self.readiness_changed.emit()

    def _on_save_eod(self) -> None:
        focus_res = next((k for k, b in self._eod_focus_btns.items() if b.isChecked()), "")
        lowest_state = next((k for k, b in self._eod_game_btns.items() if b.isChecked()), "")
        tells = [k for k, b in self._tell_btns.items() if b.isChecked()]
        note = self.eod_note_edit.text().strip()

        if not (focus_res or lowest_state or tells or note):
            self.eod_hint_lbl.setText("Select Process Focus Executed or Lowest Performance State before saving.")
            self.eod_hint_lbl.setStyleSheet("color: #FFD60A; font-size: 12px; font-weight: 600; background: transparent;")
            self.eod_hint_lbl.show()
            return

        perf_data.save_daily_readiness(
            {
                "eod_focus_result": focus_res,
                "eod_lowest_state": lowest_state,
                "eod_tells": tells,
                "eod_note": note,
            },
            session_date=self._active_date,
        )
        self.eod_hint_lbl.setText(f"End-of-Day Closeout saved for {self._active_date}.")
        self.eod_hint_lbl.setStyleSheet("color: #6EE794; font-size: 12px; font-weight: 600; background: transparent;")
        self.eod_hint_lbl.show()
        self.refresh_all()
        self.readiness_changed.emit()

    def _refresh_pulse_14d(self) -> None:
        if not hasattr(self, "pulse_focus_val"):
            return
        p = perf_data.get_readiness_pulse_14d(days=14)
        fpct = p.get("focus_pct")
        if fpct is not None:
            fcol = "#6EE794" if fpct >= 75 else ("#FFD60A" if fpct >= 50 else "#FF6961")
            self.pulse_focus_val.setText(f"{fpct}%")
            self.pulse_focus_val.setStyleSheet(f"color: {fcol}; font-size: 17px; font-weight: 800; background: transparent;")
            self.pulse_focus_sub.setText(f"{p['focus_yes']}/{p['focus_total']} sessions executed")
        else:
            self.pulse_focus_val.setText("—")
            self.pulse_focus_val.setStyleSheet("color: #A1A6B4; font-size: 17px; font-weight: 800; background: transparent;")
            self.pulse_focus_sub.setText("Complete EOD Closeout to track")

        if p.get("top_tell"):
            self.pulse_tell_val.setText(str(p["top_tell"]))
            self.pulse_tell_val.setStyleSheet("color: #FFD60A; font-size: 15px; font-weight: 700; background: transparent;")
            cnt = int(p.get("top_tell_count") or 0)
            self.pulse_tell_sub.setText(f"Logged {cnt} time{'s' if cnt != 1 else ''} in last 14 days")
        else:
            self.pulse_tell_val.setText("None Logged")
            self.pulse_tell_val.setStyleSheet("color: #6EE794; font-size: 15px; font-weight: 700; background: transparent;")
            self.pulse_tell_sub.setText("Zero drift tells flagged")

        lrt = p.get("gng_latest_rt")
        if lrt is not None:
            delta = p.get("gng_delta_ms")
            d_txt = f" ({delta:+d}ms vs 14d avg)" if delta is not None else f" ({p['gng_runs']} run{'s' if p['gng_runs'] != 1 else ''})"
            gcol = "#FF6961" if (delta is not None and delta >= 35) else ("#6EE794" if (delta is None or delta <= 10) else "#FFD60A")
            self.pulse_gng_val.setText(f"{lrt} ms")
            self.pulse_gng_val.setStyleSheet(f"color: {gcol}; font-size: 17px; font-weight: 800; background: transparent;")
            self.pulse_gng_sub.setText(f"Avg: {p['gng_avg_rt']} ms{d_txt}")
        else:
            self.pulse_gng_val.setText("—")
            self.pulse_gng_val.setStyleSheet("color: #A1A6B4; font-size: 17px; font-weight: 800; background: transparent;")
            self.pulse_gng_sub.setText("Run 30s Go/No-Go to baseline")
