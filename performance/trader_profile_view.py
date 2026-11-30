from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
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
from performance.module_contract import BasePerformanceModule, ModuleRegistry
from performance.modules.psych_report_ui import (
    PRIMARY_BTN_QSS,
    SECONDARY_BTN_QSS,
    clean_copy,
    make_hero_verdict,
    make_pill,
)

_MOD_STATUS_MAP = {
    "kolbe_a": "kolbe",
    "mini_ipip": "mini_ipip",
    "risk_impulsivity": "risk_impulsivity",
    "behavioral_task": "behavioral_task",
    "abc_game_map": "abc_logs",
}


class _AssessmentCard(QFrame):
    open_requested = Signal(str)

    def __init__(
        self,
        module: BasePerformanceModule,
        is_saved: bool,
        summary_text: str = "",
        parent: QWidget | None = None,
    ):
        super().__init__(parent)
        sp = module.spec
        self._key = sp.module_key
        self._has_saved = bool(is_saved)
        self.setObjectName("AssessmentCalibCard")
        self.setStyleSheet(
            "QFrame#AssessmentCalibCard { background: #161920; border: 1px solid rgba(255,255,255,0.05); border-radius: 14px; }"
        )
        vl = QVBoxLayout(self)
        vl.setContentsMargins(18, 15, 18, 15)
        vl.setSpacing(8)

        top = QHBoxLayout()
        t_lbl = QLabel(clean_copy(sp.title))
        t_lbl.setWordWrap(True)
        t_lbl.setStyleSheet("color: #F5F5F7; font-size: 15px; font-weight: 700; background: transparent;")
        pill_txt = "Saved" if self._has_saved else (sp.est_duration or "Baseline")
        pill = make_pill(pill_txt, "green" if self._has_saved else "blue")
        top.addWidget(t_lbl, 1)
        top.addWidget(pill)
        vl.addLayout(top)

        sub = QLabel(clean_copy(sp.subtitle))
        sub.setWordWrap(True)
        sub.setStyleSheet("color: #9A9FA9; font-size: 12px; line-height: 1.38; background: transparent;")
        vl.addWidget(sub)

        if self._has_saved and summary_text:
            sl = QLabel(clean_copy(summary_text))
            sl.setWordWrap(True)
            sl.setStyleSheet("color: #6EE794; font-size: 12px; font-weight: 600; background: transparent;")
            vl.addWidget(sl)

        vl.addStretch(1)

        btn_row = QHBoxLayout()
        btn_row.addStretch(1)
        btn = QPushButton("View Report / Retake" if self._has_saved else "Start Assessment")
        btn.setEnabled(module.is_ready())
        btn.setCursor(Qt.CursorShape.PointingHandCursor)
        btn.setStyleSheet(SECONDARY_BTN_QSS if self._has_saved else PRIMARY_BTN_QSS)
        btn.clicked.connect(lambda _=False, k=self._key: self.open_requested.emit(k))
        btn_row.addWidget(btn)
        vl.addLayout(btn_row)


class TraderProfileView(QWidget):
    profile_changed = Signal()

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setObjectName("TraderProfileView")
        self.setStyleSheet("QWidget#TraderProfileView { background: transparent; }")
        self._build_ui()
        self.refresh_all()

    def _build_ui(self) -> None:
        vl = QVBoxLayout(self)
        vl.setContentsMargins(0, 0, 0, 0)
        vl.setSpacing(12)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setStyleSheet("QScrollArea { background: transparent; border: none; }")

        host = QWidget()
        host.setStyleSheet("background: transparent;")
        self.body = QVBoxLayout(host)
        self.body.setContentsMargins(0, 2, 6, 16)
        self.body.setSpacing(14)
        scroll.setWidget(host)
        vl.addWidget(scroll, 1)

    @staticmethod
    def _clear_layout(lay) -> None:
        while lay.count():
            it = lay.takeAt(0)
            w = it.widget()
            sub = it.layout()
            if w is not None:
                w.deleteLater()
            elif sub is not None:
                TraderProfileView._clear_layout(sub)

    def open_module(self, module_key: str) -> None:
        mod = ModuleRegistry.get(module_key)
        if mod is None or not mod.is_ready():
            return
        res = mod.launch(self)
        self.refresh_all()
        if res is not None:
            self.profile_changed.emit()

    def refresh_all(self) -> None:
        self._clear_layout(self.body)
        bp = psych_bridge.get_unified_blueprint(sync_eod=False) or {}
        done = int(bp.get("modules_completed") or 0)
        tot = int(bp.get("modules_total") or 5)
        mod_status = bp.get("module_status") or {}
        ready = psych_bridge.is_engine_installed()

        self.body.addWidget(
            make_hero_verdict(
                eyebrow="ASSESSMENTS & CALIBRATION LAB",
                headline=f"{done} of {tot} Baseline Layers Calibrated",
                subtitle="Saved responses stay stored in trader_psych.db. Open any completed instrument to review its report or retake when recalibrating.",
                badge_text="Engine Ready" if ready else "Offline",
                badge_tone="green" if ready else "red",
            )
        )

        grid = QGridLayout()
        grid.setSpacing(12)
        grid.setColumnStretch(0, 1)
        grid.setColumnStretch(1, 1)

        modules = ModuleRegistry.list_by_category("baseline")
        for idx, mod in enumerate(modules):
            mkey = mod.spec.module_key
            latest = perf_data.get_latest_assessment_run(mkey)
            status_flag = bool(mod_status.get(_MOD_STATUS_MAP.get(mkey, ""), False))
            is_saved = status_flag or (latest is not None)
            summary_txt = str((latest or {}).get("score_summary") or ("Completed" if status_flag else ""))
            card = _AssessmentCard(mod, is_saved, summary_txt, parent=self)
            card.open_requested.connect(self.open_module)
            grid.addWidget(card, idx // 2, idx % 2)

        self.body.addLayout(grid)
        self.body.addStretch(1)
