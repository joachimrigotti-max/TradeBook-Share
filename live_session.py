from __future__ import annotations

import re

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QCursor
from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

import database
from evolution_widget import clear_layout
from playbook_cards import NoWheelComboBox
from trade_editor import DEFAULT_INSTRUMENTS
from ui_widgets import FlowLayout, PillSelectorRow


ENTRY_TIMING_OPTIONS = ["Anticipated / Early", "Textbook", "Late / Chased"]
ENTRY_TIMING_TONES = {"Anticipated / Early": "amber", "Textbook": "green", "Late / Chased": "red"}
STOP_INTEGRITY_OPTIONS = ["Clean Stop", "Moved Stop", "Added to Loser", "Froze / Late Exit"]
STOP_INTEGRITY_TONES = {"Clean Stop": "green", "Moved Stop": "red", "Added to Loser": "red", "Froze / Late Exit": "red"}
HOLD_OUTCOME_OPTIONS = ["Target / Plan Held", "Cut Winner Early", "Normal -1R Loss", "Rule-Breach Loss"]
HOLD_OUTCOME_TONES = {"Target / Plan Held": "green", "Cut Winner Early": "amber", "Normal -1R Loss": "blue", "Rule-Breach Loss": "red"}


class GridPillSelector(QWidget):
    """Compact 2-column single-select pill grid with ID-scoped transparency."""

    value_changed = Signal(str)

    def __init__(
        self,
        options: list[str],
        tone_map: dict[str, str] | None = None,
        columns: int = 2,
        parent=None,
    ):
        super().__init__(parent)
        self.setObjectName("TransparentWrap")
        self._buttons: dict[str, QPushButton] = {}
        self._value: str = ""

        grid = QGridLayout(self)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setSpacing(6)

        tone_map = tone_map or {}
        for idx, opt in enumerate(options):
            btn = QPushButton(opt)
            btn.setCheckable(True)
            btn.setMinimumHeight(34)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            tone = tone_map.get(opt, "blue")
            if tone == "green":
                btn.setObjectName("RegimePillGreen")
            elif tone == "red":
                btn.setObjectName("RegimePillRed")
            elif tone == "amber":
                btn.setObjectName("RegimePillAmber")
            else:
                btn.setObjectName("RegimePillBlue")

            btn.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
            btn.clicked.connect(lambda checked=False, val=opt: self._on_clicked(val))
            self._buttons[opt] = btn
            grid.addWidget(btn, idx // columns, idx % columns)

        for c in range(columns):
            grid.setColumnStretch(c, 1)

    def _on_clicked(self, clicked_val: str):
        self._value = "" if self._value == clicked_val else clicked_val
        self._sync_checked()
        self.value_changed.emit(self._value)

    def _sync_checked(self):
        for opt, btn in self._buttons.items():
            btn.setChecked(opt == self._value)

    def set_value(self, value: str):
        val = (value or "").strip()
        self._value = val if val in self._buttons else ""
        self._sync_checked()

    def value(self) -> str:
        return self._value


class TiltInterceptorDialog(QDialog):
    """High-visibility Real-Time Pattern & Tilt Interceptor with scrollable alerts and scoped card borders."""

    hide_dollars_requested = Signal()

    def __init__(self, alerts: list[dict], parent=None):
        super().__init__(parent)
        self.alerts = alerts
        self._remaining = max((int(a.get("cooldown_seconds") or 0) for a in alerts), default=0)
        self._is_hard = any(a.get("severity") in ("hard", "lockout") for a in alerts)

        self.setObjectName("TiltDialog")
        self.setWindowTitle("Pattern & Tilt Interceptor")
        self.setWindowFlags(
            Qt.WindowType.Dialog
            | Qt.WindowType.CustomizeWindowHint
            | Qt.WindowType.WindowTitleHint
            | Qt.WindowType.WindowCloseButtonHint
            | Qt.WindowType.WindowStaysOnTopHint
        )
        self.setModal(True)

        border_col = "#FF453A" if self._is_hard else "#FF9F0A"
        self.setStyleSheet(
            f"QDialog#TiltDialog {{ background-color: #121013; border: 2px solid {border_col}; }}"
        )

        layout = QVBoxLayout(self)
        layout.setContentsMargins(22, 20, 22, 18)
        layout.setSpacing(12)

        banner_title = "CIRCUIT BREAKER TRIGGERED" if self._is_hard else "PATTERN INTERCEPTOR ALERT"
        hdr = QLabel(banner_title)
        hdr.setStyleSheet(
            f"color: {'#FF5A52' if self._is_hard else '#FFB340'}; "
            "font-size: 18px; font-weight: 800; letter-spacing: 0.4px; background: transparent; border: none;"
        )
        layout.addWidget(hdr)

        # Scrollable Alert Cards Container (never squishes even when 5+ alerts fire at once)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setObjectName("TransparentWrap")

        cards_host = QWidget()
        cards_host.setObjectName("TransparentWrap")
        cards_layout = QVBoxLayout(cards_host)
        cards_layout.setContentsMargins(0, 0, 4, 0)
        cards_layout.setSpacing(10)

        for alert in alerts:
            sev = alert.get("severity", "warning")
            is_red = sev in ("hard", "lockout")
            card = QFrame()
            card.setObjectName("AlertCard")
            card.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)
            card.setStyleSheet(
                f"QFrame#AlertCard {{ "
                f"background-color: {'rgba(255, 69, 58, 0.14)' if is_red else 'rgba(255, 159, 10, 0.13)'}; "
                f"border: 1px solid {'rgba(255, 69, 58, 0.48)' if is_red else 'rgba(255, 159, 10, 0.45)'}; "
                f"border-radius: 11px; }}"
            )
            cl = QVBoxLayout(card)
            cl.setContentsMargins(14, 11, 14, 11)
            cl.setSpacing(5)

            t_lbl = QLabel(alert.get("title", "ALERT"))
            t_lbl.setWordWrap(True)
            t_lbl.setStyleSheet(
                f"color: {'#FF6961' if is_red else '#FFB340'}; font-size: 12px; font-weight: 700; "
                "background: transparent; border: none;"
            )
            m_lbl = QLabel(alert.get("message", ""))
            m_lbl.setWordWrap(True)
            m_lbl.setStyleSheet("color: #F5F5F7; font-size: 13px; background: transparent; border: none;")
            cl.addWidget(t_lbl)
            cl.addWidget(m_lbl)
            cards_layout.addWidget(card)

        cards_layout.addStretch()
        scroll.setWidget(cards_host)

        est_cards_h = min(330, max(92, len(alerts) * 86))
        scroll.setMinimumHeight(min(est_cards_h, 240))
        scroll.setMaximumHeight(340)
        layout.addWidget(scroll, 1)

        # Pinned Cooldown Timer Box (fixed height so it never flattens)
        self.timer_box = QFrame()
        self.timer_box.setObjectName("CooldownBox")
        self.timer_box.setStyleSheet(
            "QFrame#CooldownBox { background-color: #1A1416; border: 1px solid rgba(255, 69, 58, 0.42); border-radius: 12px; }"
        )
        tl = QVBoxLayout(self.timer_box)
        tl.setContentsMargins(16, 12, 16, 12)
        tl.setSpacing(4)

        t_caption = QLabel("MANDATORY COOLDOWN TIMER")
        t_caption.setAlignment(Qt.AlignmentFlag.AlignCenter)
        t_caption.setStyleSheet(
            "color: #AEAEB2; font-size: 10px; font-weight: 700; letter-spacing: 0.8px; "
            "background: transparent; border: none;"
        )

        self.timer_lbl = QLabel(self._fmt_time(self._remaining))
        self.timer_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.timer_lbl.setStyleSheet(
            "color: #FF5A52; font-size: 36px; font-weight: 800; background: transparent; border: none;"
        )

        tl.addWidget(t_caption)
        tl.addWidget(self.timer_lbl)
        self.timer_box.setFixedHeight(88)
        layout.addWidget(self.timer_box)
        self.timer_box.setVisible(self._remaining > 0)

        btn_row = QHBoxLayout()
        btn_row.setSpacing(10)

        has_pnl_watch = any("P&L WATCHING" in (a.get("title") or "").upper() for a in alerts)
        if has_pnl_watch:
            btn_hide = QPushButton("Enable Hide $ (R-Only)")
            btn_hide.setObjectName("SecondaryButton")
            btn_hide.setCursor(Qt.CursorShape.PointingHandCursor)
            btn_hide.clicked.connect(self._enable_hide_dollars)
            btn_row.addWidget(btn_hide)

        if self._remaining > 0:
            self.btn_override = QPushButton("Override Early")
            self.btn_override.setStyleSheet(
                "background: transparent; color: #AEAEB2; border: 1px solid rgba(255, 255, 255, 0.16); "
                "border-radius: 8px; padding: 7px 12px; font-size: 12px; font-weight: 500;"
            )
            self.btn_override.setCursor(Qt.CursorShape.PointingHandCursor)
            self.btn_override.clicked.connect(self._override_and_clear_cooldown)
            btn_row.addWidget(self.btn_override)

        btn_row.addStretch()

        self.btn_ok = QPushButton("Acknowledge — Keep Lockout" if self._remaining > 0 else "I Acknowledge — Back to Charts")
        self.btn_ok.setObjectName("PrimaryButton")
        self.btn_ok.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_ok.setEnabled(self._remaining == 0)
        self.btn_ok.clicked.connect(self.accept)
        btn_row.addWidget(self.btn_ok)
        layout.addLayout(btn_row)

        total_h = 130 + est_cards_h + (100 if self._remaining > 0 else 0)
        self.setFixedSize(560, min(640, total_h))

        if self._remaining > 0:
            self._tick_timer = QTimer(self)
            self._tick_timer.setInterval(1000)
            self._tick_timer.timeout.connect(self._on_tick)
            self._tick_timer.start()

    @staticmethod
    def _fmt_time(seconds: int) -> str:
        s = max(0, int(seconds))
        return f"{s // 60:02d}:{s % 60:02d}"

    def _on_tick(self):
        self._remaining = max(0, self._remaining - 1)
        self.timer_lbl.setText(self._fmt_time(self._remaining))
        if self._remaining <= 0:
            self._tick_timer.stop()
            self.timer_lbl.setStyleSheet(
                "color: #30D158; font-size: 36px; font-weight: 800; background: transparent; border: none;"
            )
            self.btn_ok.setEnabled(True)
            self.btn_ok.setText("Cooldown Complete — Resume")

    def _enable_hide_dollars(self):
        database.set_setting("hide_dollars", "1")
        self.hide_dollars_requested.emit()
        self.accept()

    def _override_and_clear_cooldown(self):
        try:
            import desk_data
            desk_data.clear_cooldown()
        except Exception:
            pass
        self.accept()

    def done(self, result):
        for attr in ("_timer", "_cd_timer", "timer"):
            t = getattr(self, attr, None)
            if t is not None:
                try:
                    t.stop()
                except Exception:
                    pass
        super().done(result)


class QuickPunchWindow(QDialog):
    """Apple-polished compact 5-Second Live Logger with solid active fills & zero clutter."""

    trade_logged = Signal(int)
    hide_dollars_requested = Signal()

    POPUP_W, POPUP_H = 560, 620
    STRIP_W, STRIP_H = 472, 620

    def __init__(self, parent=None):
        super().__init__(parent)
        self._floating = False
        self._selected_playbook_id: int | None = None
        self._impulse_selected: bool = False
        self._setup_btns: list[tuple[int | None, QPushButton]] = []

        self.setObjectName("QuickPunchDialog")
        self.setWindowTitle("Quick Log")
        self.setModal(False)
        self.setWindowFlags(
            Qt.WindowType.Dialog
            | Qt.WindowType.CustomizeWindowHint
            | Qt.WindowType.WindowTitleHint
            | Qt.WindowType.WindowCloseButtonHint
        )
        self.setFixedWidth(self.POPUP_W)

        self._build_ui()
        self.refresh_setups_and_meta()

    def _build_ui(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(16, 14, 16, 16)
        root.setSpacing(10)

        meta_row = QHBoxLayout()
        meta_row.setSpacing(6)

        self.symbol_combo = NoWheelComboBox()
        self.symbol_combo.setEditable(True)
        self.symbol_combo.setFixedWidth(92)
        self.symbol_combo.setObjectName("HeaderFilterCombo")
        for sym in DEFAULT_INSTRUMENTS:
            self.symbol_combo.addItem(sym)
        meta_row.addWidget(self.symbol_combo)

        self.side_pills = PillSelectorRow(
            ["Long", "Short"],
            tone_map={"Long": "green", "Short": "red"},
            compact=True,
        )
        self.side_pills.set_value("Long")
        self.side_pills.setFixedWidth(128)
        meta_row.addWidget(self.side_pills)

        self.status_pills = PillSelectorRow(
            ["Live", "Sim"],
            tone_map={"Live": "green", "Sim": "blue"},
            compact=True,
        )
        self.status_pills.set_value("Live")
        self.status_pills.setFixedWidth(106)
        self.status_pills.value_changed.connect(self._sync_readiness_guard_banner)
        meta_row.addWidget(self.status_pills)

        meta_row.addStretch()

        curfew_lbl = QLabel("Cutoff")
        curfew_lbl.setObjectName("CardMeta")
        self.curfew_input = QLineEdit()
        self.curfew_input.setObjectName('CompactTimeInput')
        self.curfew_input.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.curfew_input.setFixedWidth(74)
        self.curfew_input.setPlaceholderText("17:00")
        self.curfew_input.setToolTip("Session Curfew Time (24h HH:MM)")
        self.curfew_input.editingFinished.connect(self._save_curfew)
        meta_row.addWidget(curfew_lbl)
        meta_row.addWidget(self.curfew_input)

        self.btn_float = QPushButton("Float")
        self.btn_float.setObjectName("SubVariantTogglePill")
        self.btn_float.setCheckable(True)
        self.btn_float.setToolTip("Snap as an always-on-top strip on the right edge of your screen")
        self.btn_float.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_float.toggled.connect(self._set_floating_mode)
        meta_row.addWidget(self.btn_float)
        root.addLayout(meta_row)

        self.readiness_guard_lbl = QLabel("")
        self.readiness_guard_lbl.setWordWrap(True)
        self.readiness_guard_lbl.hide()
        root.addWidget(self.readiness_guard_lbl)

        bl = root

        # 1. Setup Pills
        c1 = QFrame()
        c1.setObjectName("QuickSectionCard")
        c1_l = QVBoxLayout(c1)
        c1_l.setContentsMargins(12, 10, 12, 10)
        c1_l.setSpacing(7)
        r1_lbl = QLabel("1. SETUP")
        r1_lbl.setObjectName("BentoSectionLabel")
        c1_l.addWidget(r1_lbl)

        self.setups_wrap = QWidget()
        self.setups_wrap.setObjectName("TransparentWrap")
        self.setups_flow = FlowLayout(self.setups_wrap, margin=0, h_spacing=6, v_spacing=6)
        c1_l.addWidget(self.setups_wrap)
        bl.addWidget(c1)

        # 2. Entry Timing
        c2 = QFrame()
        c2.setObjectName("QuickSectionCard")
        c2_l = QVBoxLayout(c2)
        c2_l.setContentsMargins(12, 10, 12, 10)
        c2_l.setSpacing(6)
        c2_lbl = QLabel("2. ENTRY TIMING")
        c2_lbl.setObjectName("BentoSectionLabel")
        self.entry_pills = PillSelectorRow(
            ["Anticipated / Early", "Textbook", "Late / Chased"],
            tone_map={"Anticipated / Early": "amber", "Textbook": "green", "Late / Chased": "red"},
            compact=True,
        )
        self.entry_pills.set_value("Textbook")
        c2_l.addWidget(c2_lbl)
        c2_l.addWidget(self.entry_pills)
        bl.addWidget(c2)

        # 3. Stop & Risk Integrity (with contextual Stop Streak badge)
        c3 = QFrame()
        c3.setObjectName("QuickSectionCard")
        c3_l = QVBoxLayout(c3)
        c3_l.setContentsMargins(12, 10, 12, 10)
        c3_l.setSpacing(6)

        c3_hdr = QHBoxLayout()
        c3_lbl = QLabel("3. STOP & RISK INTEGRITY")
        c3_lbl.setObjectName("BentoSectionLabel")
        self.streak_lbl = QLabel("Streak: 0")
        self.streak_lbl.setObjectName("InspectorPillGreen")
        self.streak_lbl.setToolTip("Consecutive Live trades without Moving Stop, Adding to Loser, or Freezing")
        c3_hdr.addWidget(c3_lbl)
        c3_hdr.addStretch()
        c3_hdr.addWidget(self.streak_lbl)
        c3_l.addLayout(c3_hdr)

        self.stop_pills = GridPillSelector(
            ["Clean Stop", "Moved Stop", "Added to Loser", "Froze / Late Exit"],
            tone_map={
                "Clean Stop": "green",
                "Moved Stop": "red",
                "Added to Loser": "red",
                "Froze / Late Exit": "red",
            },
            columns=2,
        )
        self.stop_pills.set_value("Clean Stop")
        c3_l.addWidget(self.stop_pills)
        bl.addWidget(c3)

        # 4. Hold / Outcome
        c4 = QFrame()
        c4.setObjectName("QuickSectionCard")
        c4_l = QVBoxLayout(c4)
        c4_l.setContentsMargins(12, 10, 12, 10)
        c4_l.setSpacing(6)
        c4_lbl = QLabel("4. HOLD / OUTCOME")
        c4_lbl.setObjectName("BentoSectionLabel")
        self.outcome_pills = GridPillSelector(
            ["Target / Plan Held", "Cut Winner Early", "Normal -1R Loss", "Rule-Breach Loss"],
            tone_map={
                "Target / Plan Held": "green",
                "Cut Winner Early": "amber",
                "Normal -1R Loss": "blue",
                "Rule-Breach Loss": "red",
            },
            columns=2,
        )
        self.outcome_pills.set_value("Target / Plan Held")
        c4_l.addWidget(c4_lbl)
        c4_l.addWidget(self.outcome_pills)
        bl.addWidget(c4)


        self.toast_lbl = QLabel("")
        self.toast_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.toast_lbl.setStyleSheet("color: #30D158; font-size: 12px; font-weight: 600; background: transparent;")
        self.toast_lbl.hide()
        root.addWidget(self.toast_lbl)

        self.btn_log = QPushButton("Log && Back to Charts")
        self.btn_log.setObjectName("QuickPunchSubmitBtn")
        self.btn_log.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_log.setFixedHeight(40)
        self.btn_log.clicked.connect(self._submit_quick_trade)
        root.addWidget(self.btn_log)

    def position_smart(self):
        self._fit_without_scroll()
        scr = QApplication.screenAt(QCursor.pos()) or QApplication.primaryScreen()
        if not scr:
            return
        g = scr.availableGeometry()
        self.move((g.right() - self.width() - 14, g.top() + 56) if self._floating else (g.center().x() - self.width() // 2, g.center().y() - self.height() // 2))

    def showEvent(self, event):
        super().showEvent(event)
        QTimer.singleShot(0, self.position_smart)

    def refresh_setups_and_meta(self):
        last_sym = database.get_setting("last_symbol", "ES") or "ES"
        idx = self.symbol_combo.findText(last_sym, Qt.MatchFlag.MatchFixedString)
        if idx >= 0:
            self.symbol_combo.setCurrentIndex(idx)
        else:
            self.symbol_combo.setEditText(last_sym)

        self.curfew_input.setText(database.get_setting("curfew_time", "17:00"))
        self._update_streak_badge()
        self._apply_readiness_teeth()

        clear_layout(self.setups_flow)
        self._setup_btns.clear()

        playbooks = database.get_all_playbooks()
        for pb in playbooks:
            tag = (pb.get("associated_tag") or "").strip()
            label = pb["title"] if len(pb["title"]) <= 28 else (tag or pb["title"][:26] + "…")
            btn = QPushButton(label)
            btn.setObjectName("QuickSetupPill")
            btn.setCheckable(True)
            btn.setToolTip(f"{pb['title']} ({tag})" if tag else pb["title"])
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            pid = int(pb["id"])
            btn.clicked.connect(lambda checked=False, p_id=pid: self._select_setup(p_id, impulse=False))
            self._setup_btns.append((pid, btn))
            self.setups_flow.addWidget(btn)

        btn_imp = QPushButton("No Playbook / Impulse")
        btn_imp.setObjectName("QuickImpulsePill")
        btn_imp.setCheckable(True)
        btn_imp.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_imp.clicked.connect(lambda: self._select_setup(None, impulse=True))
        self._setup_btns.append((None, btn_imp))
        self.setups_flow.addWidget(btn_imp)

        if self._impulse_selected:
            self._select_setup(None, impulse=True)
        elif self._selected_playbook_id is not None and any(pid == self._selected_playbook_id for pid, _ in self._setup_btns):
            self._select_setup(self._selected_playbook_id, impulse=False)
        elif playbooks:
            self._select_setup(int(playbooks[0]["id"]), impulse=False)
        else:
            self._select_setup(None, impulse=True)
        QTimer.singleShot(0, self._fit_without_scroll)
        self.reload_quick_log_config()

    def _select_setup(self, playbook_id: int | None, impulse: bool):
        self._selected_playbook_id = None if impulse else playbook_id
        self._impulse_selected = impulse
        for pid, btn in self._setup_btns:
            btn.setChecked((pid is None and impulse) or (not impulse and pid == playbook_id))

    def _save_curfew(self):
        raw = self.curfew_input.text().strip()
        if re.fullmatch(r"\d{2}:\d{2}", raw):
            database.set_setting("curfew_time", raw)
        else:
            self.curfew_input.setText(database.get_setting("curfew_time", "17:00"))

    def _update_streak_badge(self):
        streak = database.get_stop_integrity_streak()
        self.streak_lbl.setText(f"Streak: {streak}")

    def _set_floating_mode(self, floating: bool):
        self._floating = floating
        base_flags = (
            Qt.WindowType.Dialog
            | Qt.WindowType.CustomizeWindowHint
            | Qt.WindowType.WindowTitleHint
            | Qt.WindowType.WindowCloseButtonHint
        )
        if floating:
            self.setWindowFlags(base_flags | Qt.WindowType.WindowStaysOnTopHint)
            self.btn_float.setText("Floating")
            self.setWindowTitle("Live Strip")
        else:
            self.setWindowFlags(base_flags)
            self.btn_float.setText("Float")
            self.setWindowTitle("Quick Log")

        self.position_smart()
        self.show()
        self.raise_()

    def _apply_readiness_teeth(self):
        rm = ""
        try:
            from performance import perf_data
            rec = perf_data.get_today_readiness()
            rm = str((rec or {}).get("risk_mode") or "")
        except Exception:
            rm = ""
        self._today_risk_mode = rm
        if hasattr(self, "status_pills"):
            self.status_pills.set_value("Sim" if rm == "Observe Only" else "Live")
        self._sync_readiness_guard_banner()

    def _sync_readiness_guard_banner(self, *_args):
        if not hasattr(self, "readiness_guard_lbl"):
            return
        rm = getattr(self, "_today_risk_mode", "")
        cur_status = self.status_pills.value() if hasattr(self, "status_pills") else "Live"
        if rm == "Observe Only":
            if cur_status == "Live":
                self.readiness_guard_lbl.setText("OVERRIDE WARNING: Today's Readiness is Observe Only — logging Live breaks your morning gate.")
                self.readiness_guard_lbl.setStyleSheet(
                    "QLabel { background: rgba(255,69,58,0.16); color: #FF6961; border: 1px solid rgba(255,69,58,0.44); "
                    "border-radius: 8px; padding: 6px 10px; font-size: 11px; font-weight: 700; }"
                )
            else:
                self.readiness_guard_lbl.setText("OBSERVE ONLY ACTIVE  ·  Defaulted to Sim mode to protect capital.")
                self.readiness_guard_lbl.setStyleSheet(
                    "QLabel { background: rgba(10,132,255,0.14); color: #64D2FF; border: 1px solid rgba(10,132,255,0.38); "
                    "border-radius: 8px; padding: 6px 10px; font-size: 11px; font-weight: 700; }"
                )
            self.readiness_guard_lbl.show()
        elif rm == "Reduced Risk":
            self.readiness_guard_lbl.setText("REDUCED RISK ACTIVE  ·  Half Size · A+ Setups Only.")
            self.readiness_guard_lbl.setStyleSheet(
                "QLabel { background: rgba(255,159,10,0.14); color: #FFD60A; border: 1px solid rgba(255,159,10,0.38); "
                "border-radius: 8px; padding: 6px 10px; font-size: 11px; font-weight: 700; }"
            )
            self.readiness_guard_lbl.show()
        else:
            self.readiness_guard_lbl.hide()

    def _submit_quick_trade(self):
        self._save_curfew()
        vals = {}; missing = []
        for skey, (sec, w) in (getattr(self, "_ql_dyn_widgets", None) or {}).items():
            v = (w.value() or "").strip(); vals[skey] = v
            if not v: missing.append(sec.get("title") or skey)
        if missing:
            self.toast_lbl.setText(f"Select {', '.join(missing)} first.")
            self.toast_lbl.show(); QTimer.singleShot(2400, self.toast_lbl.hide); return
        sym = self.symbol_combo.currentText().strip().upper() or "ES"
        side = self.side_pills.value() or "Long"
        import desk_data
        res = desk_data.save_desk_quick_log(
            playbook_id=None if self._impulse_selected else self._selected_playbook_id,
            symbol=sym, direction=side,
            entry_timing=vals.get("entry", (self.entry_pills.value() if self.entry_pills else "")),
            stop_integrity=vals.get("stop", (self.stop_pills.value() if self.stop_pills else "")),
            hold_outcome=vals.get("outcome", (self.outcome_pills.value() if self.outcome_pills else "")),
        )
        tid = int(res["trade_id"])
        if hasattr(self, "status_pills") and (self.status_pills.value() or "Live") == "Sim":
            try:
                with database.get_conn() as _c:
                    _c.execute("UPDATE trades SET trade_status = 'Sim' WHERE id = ?", (tid,))
            except Exception:
                pass
        self._update_streak_badge(); self.trade_logged.emit(tid)
        alerts = res.get("alerts") or database.evaluate_tilt_triggers(tid)
        if alerts:
            dlg = TiltInterceptorDialog(alerts, parent=self)
            dlg.hide_dollars_requested.connect(self.hide_dollars_requested.emit); dlg.exec()
        for w in (self.entry_pills, self.stop_pills, self.outcome_pills):
            if w is not None: w.set_value("")
        if self._floating:
            self.toast_lbl.setText(f"Logged {sym} {side}  ·  {len(database.get_pending_review_trade_ids())} in Review Queue")
            self.toast_lbl.show(); QTimer.singleShot(2600, self.toast_lbl.hide)
        else:
            self.hide()

    def _fit_without_scroll(self):
        self.setFixedWidth(self.STRIP_W if self._floating else self.POPUP_W)
        if self.layout():
            self.layout().activate()
        scr = QApplication.screenAt(QCursor.pos()) or QApplication.primaryScreen()
        max_h = int(scr.availableGeometry().height() * 0.92) if scr else 860
        self.setFixedHeight(max(460, min(max_h, self.sizeHint().height() + 12)))

    def _ensure_dynamic_ql_host(self):
        if hasattr(self, "_dyn_ql_host") and self._dyn_ql_host is not None: return
        old_cards = []
        for attr in ("entry_pills", "stop_pills", "outcome_pills"):
            w = getattr(self, attr, None)
            if w is not None and w.parentWidget() is not None and w.parentWidget() is not self:
                p = w.parentWidget()
                if p not in old_cards: old_cards.append(p)
        if not old_cards: return
        container = old_cards[0].parentWidget()
        parent_layout = container.layout() if (container is not None and container.layout() is not None) else self.layout()
        insert_idx = -1
        if parent_layout is not None:
            for i in range(parent_layout.count()):
                if parent_layout.itemAt(i).widget() is old_cards[0]:
                    insert_idx = i; break
        if hasattr(self, "streak_lbl") and self.streak_lbl is not None:
            self.streak_lbl.hide(); self.streak_lbl.setParent(self)
        for card in old_cards:
            card.hide(); card.setParent(None); card.deleteLater()
        self._dyn_ql_host = QWidget(container or self); self._dyn_ql_host.setObjectName("TransparentWrap")
        self._dyn_ql_layout = QVBoxLayout(self._dyn_ql_host); self._dyn_ql_layout.setContentsMargins(0, 0, 0, 0); self._dyn_ql_layout.setSpacing(8)
        if parent_layout is not None:
            parent_layout.insertWidget(insert_idx, self._dyn_ql_host) if insert_idx >= 0 else parent_layout.addWidget(self._dyn_ql_host)

    def reload_quick_log_config(self):
        import desk_data
        self._ensure_dynamic_ql_host()
        if not hasattr(self, "_dyn_ql_layout"): return
        if hasattr(self, "streak_lbl") and self.streak_lbl is not None:
            self.streak_lbl.hide(); self.streak_lbl.setParent(self)
        clear_layout(self._dyn_ql_layout)

        hdr_row = QHBoxLayout(); hdr_row.setContentsMargins(2, 0, 2, 0); hdr_row.addStretch(1)
        b_cust = QPushButton("Customize Quick Log"); b_cust.setCursor(Qt.CursorShape.PointingHandCursor)
        b_cust.setStyleSheet("QPushButton { background: transparent; color: #64D2FF; border: none; font-size: 11px; font-weight: 600; } QPushButton:hover { color: #FFFFFF; }")
        b_cust.clicked.connect(self._open_quick_log_customizer); hdr_row.addWidget(b_cust)
        self._dyn_ql_layout.addLayout(hdr_row)

        self._ql_dyn_widgets = {}; self.entry_pills = self.stop_pills = self.outcome_pills = None
        streak_mounted = False
        for sec in desk_data.get_quick_log_config().get("sections") or []:
            if not sec.get("enabled", True): continue
            opts = sec.get("options") or []
            if not opts: continue
            skey = sec["key"]; labels = [o["label"] for o in opts]; tones = {o["label"]: o.get("tone", "blue") for o in opts}
            card = QFrame(); card.setObjectName("QuickSectionCard")
            fl = QVBoxLayout(card); fl.setContentsMargins(10, 8, 10, 9); fl.setSpacing(6)
            hl = QHBoxLayout(); l = QLabel((sec.get("title") or skey).upper()); l.setObjectName("BentoSectionLabel")
            hl.addWidget(l); hl.addStretch()
            if skey == "stop" and hasattr(self, "streak_lbl") and self.streak_lbl is not None:
                hl.addWidget(self.streak_lbl); self.streak_lbl.show(); streak_mounted = True
            fl.addLayout(hl)
            if len(labels) <= 3:
                w = PillSelectorRow(labels, tone_map=tones, compact=True)
                for b in w.findChildren(QPushButton): b.setMinimumHeight(34)
            else:
                w = GridPillSelector(labels, tone_map=tones, columns=2)
            w.set_value("")
            fl.addWidget(w); self._dyn_ql_layout.addWidget(card); self._ql_dyn_widgets[skey] = (sec, w)
            if skey == "entry": self.entry_pills = w
            elif skey == "stop": self.stop_pills = w
            elif skey == "outcome": self.outcome_pills = w
        if not streak_mounted and hasattr(self, "streak_lbl") and self.streak_lbl is not None:
            self.streak_lbl.hide()
        QTimer.singleShot(0, self._fit_without_scroll)

    def _open_quick_log_customizer(self):
        from quick_log_editor import QuickLogCustomizerDialog
        if QuickLogCustomizerDialog(parent=self).exec() == QDialog.DialogCode.Accepted:
            self.reload_quick_log_config(); self._update_streak_badge()
