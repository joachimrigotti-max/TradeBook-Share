from __future__ import annotations

import random
import statistics
import time

from PySide6.QtCore import Qt, QRectF, QTimer
from PySide6.QtGui import QColor, QFont, QKeyEvent, QKeySequence, QPainter, QPen, QShortcut
from PySide6.QtWidgets import (
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QProgressBar,
    QPushButton,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from performance import perf_data
from performance.module_contract import BasePerformanceModule, PerformanceModuleSpec

TOTAL_TRIALS = 24
NOGO_TRIALS = 6
GO_TRIALS = TOTAL_TRIALS - NOGO_TRIALS

ISI_MIN_MS = 480
ISI_MAX_MS = 960
GO_TIMEOUT_MS = 950
NOGO_DURATION_MS = 780
FEEDBACK_MS = 230
MIN_VALID_RT_MS = 110


def generate_trial_sequence(total: int = TOTAL_TRIALS, nogo_count: int = NOGO_TRIALS) -> list[str]:
    """
    Build a randomized Go / No-Go sequence:
      - First 2 trials are always 'go' to establish prepotent motor momentum.
      - Never places more than 2 'nogo' trials consecutively.
    """
    go_rem = max(0, total - nogo_count - 2)
    tail = ["go"] * go_rem + ["nogo"] * nogo_count
    for _ in range(40):
        random.shuffle(tail)
        seq = ["go", "go"] + tail
        bad = any(seq[i] == seq[i + 1] == seq[i + 2] == "nogo" for i in range(len(seq) - 2))
        if not bad:
            return seq
    return ["go", "go"] + tail


def compute_personal_baseline(module_key: str = "go_nogo", limit: int = 20) -> dict:
    """Compute rolling personal median RT baseline from previous saved runs."""
    runs = perf_data.get_assessment_history(module_key, limit=limit)
    rts: list[float] = []
    for r in runs:
        m = r.get("metrics") or {}
        val = m.get("median_rt_ms")
        if isinstance(val, (int, float)) and val > 0:
            rts.append(float(val))
    return {
        "run_count": len(rts),
        "baseline_rt_ms": round(statistics.median(rts)) if len(rts) >= 2 else None,
    }


def evaluate_go_nogo_metrics(
    go_rts: list[int],
    false_alarms: int,
    omissions: int,
    anticipations: int,
    baseline_rt_ms: int | None,
) -> dict:
    """Compute objective alertness, impulse inhibition, and trading readiness status."""
    median_rt = round(statistics.median(go_rts)) if go_rts else 0
    mean_rt = round(statistics.mean(go_rts)) if go_rts else 0
    rt_std = round(statistics.stdev(go_rts)) if len(go_rts) >= 2 else 0
    rt_delta = (median_rt - int(baseline_rt_ms)) if (baseline_rt_ms and median_rt > 0) else None

    if false_alarms >= 2:
        status = "Elevated Impulsivity"
        verdict = (
            f"{false_alarms} impulse clicks on No-Go signals. Trigger finger is itchy — "
            "high risk of anticipating entries or chasing today. Consider Reduced Risk."
        )
    elif omissions >= 2 or (rt_delta is not None and rt_delta >= 55) or (median_rt >= 460 and median_rt > 0):
        status = "Sluggish"
        verdict = (
            "Reaction speed or focus is noticeably slower than normal. "
            "Avoid fast 15s scalps until fully alert or trade Reduced Risk."
        )
    elif false_alarms == 1 or anticipations >= 2 or omissions == 1 or (rt_delta is not None and rt_delta >= 30):
        status = "Caution"
        verdict = (
            "Minor friction detected (isolated impulse click or mild slowness). "
            "Slow down and require full candle-close confirmation before clicking."
        )
    else:
        status = "Sharp"
        verdict = (
            "Alertness and impulse control are clean. "
            "Baseline is sharp for disciplined playbook execution."
        )

    parts = []
    if median_rt > 0:
        if rt_delta is not None:
            sign = "+" if rt_delta >= 0 else ""
            parts.append(f"{median_rt}ms ({sign}{rt_delta}ms)")
        else:
            parts.append(f"{median_rt}ms")
    else:
        parts.append("No hits")
    parts.append(f"{false_alarms} false alarm{'s' if false_alarms != 1 else ''}")
    parts.append(status)
    summary = " · ".join(parts)

    return {
        "median_rt_ms": median_rt,
        "mean_rt_ms": mean_rt,
        "rt_std_ms": rt_std,
        "false_alarms": int(false_alarms),
        "nogo_total": NOGO_TRIALS,
        "omissions": int(omissions),
        "anticipations": int(anticipations),
        "go_hits": len(go_rts),
        "go_total": GO_TRIALS,
        "baseline_rt_ms": baseline_rt_ms,
        "rt_delta_ms": rt_delta,
        "readiness_flag": status,
        "verdict": verdict,
        "score_summary": summary,
    }


class GoNoGoArenaWidget(QWidget):
    """High-contrast, zero-lag QPainter canvas for Go / No-Go visual stimuli."""

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setMinimumSize(520, 290)
        self._state = "wait"
        self._msg = ""
        self._sub_msg = ""
        self._click_cb = None

    def set_click_callback(self, cb) -> None:
        self._click_cb = cb

    def set_visual(self, state: str, msg: str = "", sub_msg: str = "") -> None:
        self._state = state
        self._msg = msg
        self._sub_msg = sub_msg
        self.update()

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton and self._click_cb is not None:
            self._click_cb()
        super().mousePressEvent(event)

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        r = QRectF(self.rect()).adjusted(2, 2, -2, -2)

        border_col = QColor(255, 255, 255, 26)
        if self._state == "false_alarm":
            border_col = QColor("#FF453A")
        elif self._state == "early":
            border_col = QColor("#FF9F0A")
        elif self._state == "hit":
            border_col = QColor(48, 209, 88, 120)

        p.setBrush(QColor("#0F1218"))
        p.setPen(QPen(border_col, 1.5))
        p.drawRoundedRect(r, 16, 16)

        cx = r.center().x()
        cy = r.center().y()

        if self._state == "wait":
            p.setPen(QPen(QColor(255, 255, 255, 70), 2.0))
            p.drawLine(int(cx - 10), int(cy), int(cx + 10), int(cy))
            p.drawLine(int(cx), int(cy - 10), int(cx), int(cy + 10))

        elif self._state == "go":
            rad = 72.0
            glow = QRectF(cx - rad - 10, cy - rad - 10, (rad + 10) * 2, (rad + 10) * 2)
            p.setBrush(QColor(48, 209, 88, 36))
            p.setPen(Qt.PenStyle.NoPen)
            p.drawEllipse(glow)

            circ = QRectF(cx - rad, cy - rad, rad * 2, rad * 2)
            p.setBrush(QColor("#30D158"))
            p.setPen(QPen(QColor("#7BFF9E"), 2.5))
            p.drawEllipse(circ)

            p.setPen(QColor("#07210D"))
            f = QFont()
            f.setPixelSize(24)
            f.setWeight(QFont.Weight.ExtraBold)
            p.setFont(f)
            p.drawText(circ, Qt.AlignmentFlag.AlignCenter, "GO")

        elif self._state == "nogo":
            side = 140.0
            glow = QRectF(cx - side / 2 - 10, cy - side / 2 - 10, side + 20, side + 20)
            p.setBrush(QColor(255, 69, 58, 38))
            p.setPen(Qt.PenStyle.NoPen)
            p.drawRoundedRect(glow, 24, 24)

            sq = QRectF(cx - side / 2, cy - side / 2, side, side)
            p.setBrush(QColor("#FF453A"))
            p.setPen(QPen(QColor("#FF9E96"), 2.5))
            p.drawRoundedRect(sq, 18, 18)

            p.setPen(QColor("#FFFFFF"))
            f = QFont()
            f.setPixelSize(22)
            f.setWeight(QFont.Weight.ExtraBold)
            p.setFont(f)
            p.drawText(sq, Qt.AlignmentFlag.AlignCenter, "HOLD")

        else:
            col = "#6EE794"
            if self._state == "false_alarm":
                col = "#FF6961"
            elif self._state in ("early", "miss"):
                col = "#FFD60A"

            p.setPen(QColor(col))
            f = QFont()
            f.setPixelSize(24)
            f.setWeight(QFont.Weight.Bold)
            p.setFont(f)
            main_rect = QRectF(r.left() + 20, cy - 34, r.width() - 40, 36)
            p.drawText(main_rect, Qt.AlignmentFlag.AlignCenter, self._msg)

            if self._sub_msg:
                p.setPen(QColor("#9A9FA9"))
                f2 = QFont()
                f2.setPixelSize(13)
                f2.setWeight(QFont.Weight.Medium)
                p.setFont(f2)
                sub_rect = QRectF(r.left() + 20, cy + 8, r.width() - 40, 26)
                p.drawText(sub_rect, Qt.AlignmentFlag.AlignCenter, self._sub_msg)

        p.end()


class GoNoGoDialog(QDialog):
    """30-Second Go / No-Go Impulse & Reaction Test modal."""

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setWindowTitle("Go / No-Go Impulse & Reaction Test")
        self.resize(680, 520)
        self.setMinimumSize(620, 480)
        self.setModal(True)
        self.setStyleSheet("QDialog { background-color: #0E1015; }")

        self._baseline_info = compute_personal_baseline()
        self._sequence: list[str] = []
        self._trial_idx: int = -1
        self._phase: str = "intro"
        self._stim_kind: str = ""
        self._stim_start_t: float = 0.0
        self._go_rts: list[int] = []
        self._false_alarms: int = 0
        self._omissions: int = 0
        self._anticipations: int = 0
        self._saved_result: dict | None = None
        self._last_eval: dict | None = None

        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self._on_timer_fired)

        self._esc = QShortcut(QKeySequence(Qt.Key.Key_Escape), self)
        self._esc.activated.connect(self.reject)

        self._build_ui()

    def result_payload(self) -> dict | None:
        return self._saved_result

    def done(self, result):
        self._timer.stop()
        super().done(result)

    def _build_ui(self) -> None:
        vl = QVBoxLayout(self)
        vl.setContentsMargins(22, 18, 22, 18)
        vl.setSpacing(14)

        top = QHBoxLayout()
        top.setSpacing(10)
        btn_back = QPushButton("‹ Back")
        btn_back.setObjectName("SecondaryButton")
        btn_back.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_back.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        btn_back.setToolTip("Close test (Esc)")
        btn_back.clicked.connect(self.reject)

        title = QLabel("Go / No-Go Impulse & Reaction Test")
        title.setStyleSheet("color: #F5F5F7; font-size: 18px; font-weight: 700; background: transparent;")

        self.trial_pill = QLabel(f"{TOTAL_TRIALS} Trials  ·  ~30s")
        self.trial_pill.setStyleSheet(
            "QLabel { background: rgba(255,255,255,0.06); color: #A1A6B4; border: 1px solid rgba(255,255,255,0.10); "
            "border-radius: 8px; padding: 3px 10px; font-size: 11px; font-weight: 700; }"
        )

        top.addWidget(btn_back)
        top.addSpacing(4)
        top.addWidget(title, 1)
        top.addWidget(self.trial_pill)
        vl.addLayout(top)

        self.stack = QStackedWidget()
        self.stack.addWidget(self._build_intro_page())
        self.stack.addWidget(self._build_run_page())
        self.stack.addWidget(self._build_results_page())
        vl.addWidget(self.stack, 1)

    def _build_intro_page(self) -> QWidget:
        page = QWidget()
        page.setStyleSheet("background: transparent;")
        vl = QVBoxLayout(page)
        vl.setContentsMargins(0, 6, 0, 0)
        vl.setSpacing(14)

        card = QFrame()
        card.setObjectName("GoNoGoIntroCard")
        card.setStyleSheet(
            "QFrame#GoNoGoIntroCard { background: #161920; border: 1px solid rgba(255,255,255,0.09); border-radius: 16px; }"
        )
        cl = QVBoxLayout(card)
        cl.setContentsMargins(24, 22, 24, 22)
        cl.setSpacing(16)

        sub = QLabel(
            "Measures alertness (reaction speed) and impulse inhibition (trigger discipline) before you trade. "
            "Keep your hand resting on the Spacebar."
        )
        sub.setWordWrap(True)
        sub.setStyleSheet("color: #C7CAD4; font-size: 13px; background: transparent;")
        cl.addWidget(sub)

        rules_row = QHBoxLayout()
        rules_row.setSpacing(12)

        for obj_name, bg, bd, col, heading, desc in (
            (
                "GoRuleBox",
                "rgba(48,209,88,0.10)",
                "rgba(48,209,88,0.36)",
                "#6EE794",
                "GREEN CIRCLE  ·  GO",
                "Press Spacebar (or click) as fast as possible.",
            ),
            (
                "NoGoRuleBox",
                "rgba(255,69,58,0.10)",
                "rgba(255,69,58,0.36)",
                "#FF6961",
                "RED SQUARE  ·  HOLD",
                "Do NOT press. Wait until it disappears.",
            ),
        ):
            box = QFrame()
            box.setObjectName(obj_name)
            box.setStyleSheet(f"QFrame#{obj_name} {{ background: {bg}; border: 1px solid {bd}; border-radius: 12px; }}")
            bl = QVBoxLayout(box)
            bl.setContentsMargins(16, 14, 16, 14)
            bl.setSpacing(6)
            h = QLabel(heading)
            h.setStyleSheet(f"color: {col}; font-size: 12px; font-weight: 800; letter-spacing: 0.8px; background: transparent;")
            d = QLabel(desc)
            d.setWordWrap(True)
            d.setStyleSheet("color: #E5E5EA; font-size: 13px; font-weight: 500; background: transparent;")
            bl.addWidget(h)
            bl.addWidget(d)
            rules_row.addWidget(box, 1)
        cl.addLayout(rules_row)

        base_ms = self._baseline_info.get("baseline_rt_ms")
        rc = self._baseline_info.get("run_count") or 0
        base_txt = (
            f"Personal rolling baseline: {base_ms}ms median RT ({rc} previous run{'s' if rc != 1 else ''})."
            if base_ms is not None
            else "Personal rolling baseline calibrates automatically after your first 2 sessions."
        )
        base_lbl = QLabel(base_txt)
        base_lbl.setStyleSheet("color: #8E8E93; font-size: 12px; font-weight: 600; background: transparent;")
        cl.addWidget(base_lbl)

        vl.addWidget(card)
        vl.addStretch(1)

        btn_start = QPushButton("Start 30s Test  (Press Space)")
        btn_start.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_start.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        btn_start.setFixedHeight(46)
        btn_start.setStyleSheet(
            "QPushButton { background: #0A84FF; color: #FFFFFF; border: 1px solid #5AC8FA; "
            "border-radius: 10px; font-size: 15px; font-weight: 700; }"
            "QPushButton:hover { background: #2194FF; }"
        )
        btn_start.clicked.connect(self._start_test)
        vl.addWidget(btn_start)
        return page

    def _build_run_page(self) -> QWidget:
        page = QWidget()
        page.setStyleSheet("background: transparent;")
        vl = QVBoxLayout(page)
        vl.setContentsMargins(0, 0, 0, 0)
        vl.setSpacing(10)

        self.progress_bar = QProgressBar()
        self.progress_bar.setRange(0, TOTAL_TRIALS)
        self.progress_bar.setValue(0)
        self.progress_bar.setTextVisible(False)
        self.progress_bar.setFixedHeight(6)
        self.progress_bar.setStyleSheet(
            "QProgressBar { background: rgba(255,255,255,0.08); border: none; border-radius: 3px; }"
            "QProgressBar::chunk { background: #0A84FF; border-radius: 3px; }"
        )
        vl.addWidget(self.progress_bar)

        self.arena = GoNoGoArenaWidget(self)
        self.arena.set_click_callback(self._handle_response)
        vl.addWidget(self.arena, 1)

        hint = QLabel("Spacebar or click on GREEN GO  ·  Hands off on RED HOLD")
        hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        hint.setStyleSheet("color: #8E8E93; font-size: 12px; font-weight: 600; background: transparent;")
        vl.addWidget(hint)
        return page

    def _build_results_page(self) -> QWidget:
        page = QWidget()
        page.setStyleSheet("background: transparent;")
        vl = QVBoxLayout(page)
        vl.setContentsMargins(0, 6, 0, 0)
        vl.setSpacing(14)

        self.res_banner = QFrame()
        self.res_banner.setObjectName("GoNoGoVerdictCard")
        self.res_banner.setStyleSheet(
            "QFrame#GoNoGoVerdictCard { background: #161920; border: 1px solid rgba(255,255,255,0.10); border-radius: 14px; }"
        )
        rbl = QVBoxLayout(self.res_banner)
        rbl.setContentsMargins(20, 16, 20, 16)
        rbl.setSpacing(6)
        self.res_status_lbl = QLabel("SHARP")
        self.res_status_lbl.setStyleSheet("color: #6EE794; font-size: 13px; font-weight: 800; letter-spacing: 1px; background: transparent;")
        self.res_verdict_lbl = QLabel("")
        self.res_verdict_lbl.setWordWrap(True)
        self.res_verdict_lbl.setStyleSheet("color: #F5F5F7; font-size: 14px; font-weight: 600; background: transparent;")
        rbl.addWidget(self.res_status_lbl)
        rbl.addWidget(self.res_verdict_lbl)
        vl.addWidget(self.res_banner)

        kpi_row = QHBoxLayout()
        kpi_row.setSpacing(10)
        self._kpi_vals: dict[str, QLabel] = {}
        for key, lbl_txt in (
            ("rt", "MEDIAN RT"),
            ("delta", "VS BASELINE"),
            ("fa", "FALSE ALARMS"),
            ("std", "RT CONSISTENCY"),
        ):
            kc = QFrame()
            kc.setObjectName("GoNoGoKpiCard")
            kc.setStyleSheet(
                "QFrame#GoNoGoKpiCard { background: #161920; border: 1px solid rgba(255,255,255,0.09); border-radius: 12px; }"
            )
            kl = QVBoxLayout(kc)
            kl.setContentsMargins(14, 12, 14, 12)
            kl.setSpacing(4)
            kl_h = QLabel(lbl_txt)
            kl_h.setStyleSheet("color: #8E8E93; font-size: 10px; font-weight: 800; letter-spacing: 0.7px; background: transparent;")
            kl_v = QLabel("—")
            kl_v.setStyleSheet("color: #F5F5F7; font-size: 22px; font-weight: 800; background: transparent;")
            kl.addWidget(kl_h)
            kl.addWidget(kl_v)
            self._kpi_vals[key] = kl_v
            kpi_row.addWidget(kc, 1)
        vl.addLayout(kpi_row)

        self.res_detail_lbl = QLabel("")
        self.res_detail_lbl.setStyleSheet("color: #8E8E93; font-size: 12px; font-weight: 600; background: transparent;")
        vl.addWidget(self.res_detail_lbl)

        vl.addStretch(1)

        foot = QHBoxLayout()
        foot.setSpacing(10)
        btn_retake = QPushButton("Retake Test")
        btn_retake.setObjectName("SecondaryButton")
        btn_retake.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_retake.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        btn_retake.setFixedHeight(40)
        btn_retake.clicked.connect(self._start_test)

        btn_save = QPushButton("Save && Return to Readiness")
        btn_save.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_save.setFixedHeight(40)
        btn_save.setStyleSheet(
            "QPushButton { background: #0A84FF; color: #FFFFFF; border: 1px solid #5AC8FA; "
            "border-radius: 9px; padding: 0px 20px; font-size: 13px; font-weight: 700; }"
            "QPushButton:hover { background: #2194FF; }"
        )
        btn_save.clicked.connect(self._on_save_and_close)
        foot.addStretch(1)
        foot.addWidget(btn_retake)
        foot.addWidget(btn_save)
        vl.addLayout(foot)
        return page

    def keyPressEvent(self, event: QKeyEvent):
        if event.key() == Qt.Key.Key_Space:
            if event.isAutoRepeat():
                event.accept()
                return
            if self._phase == "intro":
                self._start_test()
            elif self._phase in ("wait", "stimulus"):
                self._handle_response()
            event.accept()
            return
        super().keyPressEvent(event)

    def _start_test(self) -> None:
        self._timer.stop()
        self._sequence = generate_trial_sequence(TOTAL_TRIALS, NOGO_TRIALS)
        self._trial_idx = -1
        self._go_rts = []
        self._false_alarms = 0
        self._omissions = 0
        self._anticipations = 0
        self._last_eval = None
        self.progress_bar.setValue(0)
        self.stack.setCurrentIndex(1)
        self.setFocus(Qt.FocusReason.OtherFocusReason)
        self._next_trial()

    def _next_trial(self) -> None:
        self._trial_idx += 1
        if self._trial_idx >= len(self._sequence):
            self._finish_test()
            return

        self._stim_kind = self._sequence[self._trial_idx]
        self._phase = "wait"
        self.trial_pill.setText(f"Trial {self._trial_idx + 1} of {TOTAL_TRIALS}")
        self.progress_bar.setValue(self._trial_idx)
        self.arena.set_visual("wait")
        self._timer.start(random.randint(ISI_MIN_MS, ISI_MAX_MS))

    def _on_timer_fired(self) -> None:
        if self._phase == "wait":
            self._phase = "stimulus"
            self._stim_start_t = time.perf_counter()
            self.arena.set_visual(self._stim_kind)
            timeout_ms = GO_TIMEOUT_MS if self._stim_kind == "go" else NOGO_DURATION_MS
            self._timer.start(timeout_ms)

        elif self._phase == "stimulus":
            if self._stim_kind == "go":
                self._omissions += 1
                self._enter_feedback("miss", "Missed Signal", "Stay locked on the center crosshair")
            else:
                self._enter_feedback("hit", "Clean Hold", "")

        elif self._phase == "feedback":
            self._next_trial()

    def _enter_feedback(self, state: str, msg: str, sub: str) -> None:
        self._phase = "feedback"
        self.progress_bar.setValue(min(TOTAL_TRIALS, self._trial_idx + 1))
        self.arena.set_visual(state, msg, sub)
        self._timer.start(FEEDBACK_MS)

    def _handle_response(self) -> None:
        if self._phase == "wait":
            self._timer.stop()
            self._anticipations += 1
            self.arena.set_visual("early", "Too Early", "Wait for the green circle")
            self._timer.start(650)
            return

        if self._phase != "stimulus":
            return

        self._timer.stop()
        rt_ms = round((time.perf_counter() - self._stim_start_t) * 1000)

        if self._stim_kind == "go":
            if rt_ms < MIN_VALID_RT_MS:
                self._anticipations += 1
                self._enter_feedback("early", f"{rt_ms} ms — Anticipated", "Wait for visual confirmation")
            else:
                self._go_rts.append(rt_ms)
                self._enter_feedback("hit", f"{rt_ms} ms", "")
        else:
            self._false_alarms += 1
            self._enter_feedback("false_alarm", "Impulse Click", "Red square = do not press")

    def _finish_test(self) -> None:
        self._timer.stop()
        self._phase = "results"
        self.progress_bar.setValue(TOTAL_TRIALS)
        self.trial_pill.setText("Complete")

        ev = evaluate_go_nogo_metrics(
            go_rts=self._go_rts,
            false_alarms=self._false_alarms,
            omissions=self._omissions,
            anticipations=self._anticipations,
            baseline_rt_ms=self._baseline_info.get("baseline_rt_ms"),
        )
        self._last_eval = ev

        flag = ev["readiness_flag"]
        if flag == "Sharp":
            col, bg, bd = "#6EE794", "rgba(48,209,88,0.10)", "rgba(48,209,88,0.34)"
        elif flag == "Caution":
            col, bg, bd = "#FFD60A", "rgba(255,159,10,0.10)", "rgba(255,159,10,0.36)"
        else:
            col, bg, bd = "#FF6961", "rgba(255,69,58,0.10)", "rgba(255,69,58,0.38)"

        self.res_banner.setStyleSheet(
            f"QFrame#GoNoGoVerdictCard {{ background: {bg}; border: 1px solid {bd}; border-radius: 14px; }}"
        )
        self.res_status_lbl.setText(flag.upper())
        self.res_status_lbl.setStyleSheet(
            f"color: {col}; font-size: 12px; font-weight: 800; letter-spacing: 1px; background: transparent;"
        )
        self.res_verdict_lbl.setText(ev["verdict"])

        self._kpi_vals["rt"].setText(f"{ev['median_rt_ms']} ms" if ev["median_rt_ms"] else "—")
        if ev["rt_delta_ms"] is not None:
            sign = "+" if ev["rt_delta_ms"] >= 0 else ""
            d_col = "#6EE794" if ev["rt_delta_ms"] <= 15 else ("#FFD60A" if ev["rt_delta_ms"] < 40 else "#FF6961")
            self._kpi_vals["delta"].setText(f"{sign}{ev['rt_delta_ms']} ms")
            self._kpi_vals["delta"].setStyleSheet(f"color: {d_col}; font-size: 22px; font-weight: 800; background: transparent;")
        else:
            self._kpi_vals["delta"].setText("Calibrating")
            self._kpi_vals["delta"].setStyleSheet("color: #9A9FA9; font-size: 16px; font-weight: 700; background: transparent;")

        fa = ev["false_alarms"]
        fa_col = "#6EE794" if fa == 0 else ("#FFD60A" if fa == 1 else "#FF6961")
        self._kpi_vals["fa"].setText(f"{fa} / {NOGO_TRIALS}")
        self._kpi_vals["fa"].setStyleSheet(f"color: {fa_col}; font-size: 22px; font-weight: 800; background: transparent;")

        self._kpi_vals["std"].setText(f"±{ev['rt_std_ms']} ms" if ev["rt_std_ms"] else "—")

        self.res_detail_lbl.setText(
            f"Go Hits: {ev['go_hits']}/{GO_TRIALS}  ·  Missed Go: {ev['omissions']}  ·  "
            f"Early Clicks: {ev['anticipations']}  ·  Mean RT: {ev['mean_rt_ms']} ms"
        )
        self.stack.setCurrentIndex(2)

    def _on_save_and_close(self) -> None:
        if not self._last_eval:
            self.reject()
            return
        ev = self._last_eval
        metrics = {k: v for k, v in ev.items() if k not in ("score_summary", "verdict")}
        run_id = perf_data.save_assessment_run(
            module_key="go_nogo",
            category="daily",
            score_summary=ev["score_summary"],
            metrics=metrics,
            notes=ev["verdict"],
        )
        self._saved_result = {"run_id": run_id, **ev}
        self.accept()


class GoNoGoModule(BasePerformanceModule):
    """Plug-in module for the 30-Second Go / No-Go Impulse & Reaction Test."""

    def __init__(self):
        super().__init__(
            PerformanceModuleSpec(
                module_key="go_nogo",
                title="Go / No-Go Impulse & Reaction Test",
                subtitle="30-second objective alertness (median ms) and impulse inhibition (false-alarm clicks) measured against your rolling personal baseline.",
                category="daily",
                est_duration="30 sec",
                phase_label="",
                status="ready",
                order=10,
            )
        )

    def launch(self, parent: QWidget | None = None) -> dict | None:
        dlg = GoNoGoDialog(parent=parent)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            return dlg.result_payload()
        return None
