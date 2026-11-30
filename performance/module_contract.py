from __future__ import annotations

from dataclasses import dataclass

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from performance import perf_data


@dataclass
class PerformanceModuleSpec:
    """Standard metadata contract for every plug-in assessment inside performance/modules/."""

    module_key: str
    title: str
    subtitle: str
    category: str  # "daily" | "baseline"
    est_duration: str
    phase_label: str = ""
    status: str = "planned"  # "ready" | "planned"
    order: int = 100


class BasePerformanceModule:
    """Base interface implemented by every standalone test module."""

    spec: PerformanceModuleSpec

    def __init__(self, spec: PerformanceModuleSpec):
        self.spec = spec

    def is_ready(self) -> bool:
        return self.spec.status == "ready"

    def launch(self, parent: QWidget | None = None) -> dict | None:
        return None


class ModuleRegistry:
    """Central registry so standalone test modules drop into Daily Readiness or Trader Profile automatically."""

    _modules: dict[str, BasePerformanceModule] = {}

    @classmethod
    def register(cls, module: BasePerformanceModule) -> None:
        cls._modules[module.spec.module_key] = module

    @classmethod
    def get(cls, module_key: str) -> BasePerformanceModule | None:
        return cls._modules.get(module_key)

    @classmethod
    def list_by_category(cls, category: str) -> list[BasePerformanceModule]:
        items = [m for m in cls._modules.values() if m.spec.category == category]
        items.sort(key=lambda m: (m.spec.order, m.spec.title.lower()))
        return items

    @classmethod
    def all_modules(cls) -> list[BasePerformanceModule]:
        return sorted(cls._modules.values(), key=lambda m: (m.spec.category, m.spec.order, m.spec.title.lower()))


class ModuleSlotCard(QFrame):
    """Uniform Apple-HIG card rendered automatically by the Performance shell for any registered module."""

    module_completed = Signal(str)

    def __init__(self, module: BasePerformanceModule, parent: QWidget | None = None):
        super().__init__(parent)
        self._module = module
        self.setObjectName("PerfModuleCard")
        self.setStyleSheet(
            "QFrame#PerfModuleCard { background: #161920; border: 1px solid rgba(255,255,255,0.09); border-radius: 14px; }"
        )
        self._build_ui()
        self.refresh_state()

    def _build_ui(self) -> None:
        sp = self._module.spec
        vl = QVBoxLayout(self)
        vl.setContentsMargins(18, 16, 18, 16)
        vl.setSpacing(10)

        top = QHBoxLayout()
        top.setSpacing(8)
        title_lbl = QLabel(sp.title)
        title_lbl.setStyleSheet("color: #F5F5F7; font-size: 16px; font-weight: 700; background: transparent;")
        dur_lbl = QLabel(sp.est_duration)
        dur_lbl.setStyleSheet(
            "QLabel { background: rgba(255,255,255,0.06); color: #A1A6B4; border: 1px solid rgba(255,255,255,0.10); "
            "border-radius: 7px; padding: 3px 9px; font-size: 11px; font-weight: 600; }"
        )
        top.addWidget(title_lbl, 1)
        top.addWidget(dur_lbl)
        vl.addLayout(top)

        sub_lbl = QLabel(sp.subtitle)
        sub_lbl.setWordWrap(True)
        sub_lbl.setStyleSheet("color: #9A9FA9; font-size: 13px; line-height: 1.35; background: transparent;")
        vl.addWidget(sub_lbl)

        bot = QHBoxLayout()
        bot.setContentsMargins(0, 4, 0, 0)
        bot.setSpacing(10)

        self.status_lbl = QLabel("")
        self.status_lbl.setStyleSheet("color: #8E8E93; font-size: 12px; font-weight: 600; background: transparent;")

        self.action_btn = QPushButton("")
        self.action_btn.setFixedHeight(34)
        self.action_btn.clicked.connect(self._on_action_clicked)

        bot.addWidget(self.status_lbl, 1)
        bot.addWidget(self.action_btn)
        vl.addLayout(bot)

    def refresh_state(self) -> None:
        sp = self._module.spec
        today = perf_data.today_session_date()
        latest = (
            perf_data.get_latest_assessment_run(sp.module_key, session_date=today)
            if sp.category == "daily"
            else perf_data.get_latest_assessment_run(sp.module_key)
        )

        if not self._module.is_ready():
            phase_txt = sp.phase_label or "Module Slot Ready"
            self.status_lbl.setText(f"Slot registered  ·  {phase_txt}")
            self.status_lbl.setStyleSheet("color: #6E727D; font-size: 12px; font-weight: 600; background: transparent;")
            self.action_btn.setText(sp.phase_label or "Queued")
            self.action_btn.setEnabled(False)
            self.action_btn.setCursor(Qt.CursorShape.ArrowCursor)
            self.action_btn.setStyleSheet(
                "QPushButton { background: rgba(255,255,255,0.03); color: #6E727D; border: 1px solid rgba(255,255,255,0.08); "
                "border-radius: 8px; padding: 0px 14px; font-size: 12px; font-weight: 600; }"
            )
            return

        self.action_btn.setEnabled(True)
        self.action_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        if latest is not None:
            summary = latest.get("score_summary") or "Completed"
            dt_tag = "Today" if latest.get("session_date") == today else str(latest.get("session_date") or "")
            self.status_lbl.setText(f"{summary}  ·  {dt_tag}")
            self.status_lbl.setStyleSheet("color: #6EE794; font-size: 12px; font-weight: 600; background: transparent;")
            self.action_btn.setText("Retake" if sp.category == "daily" else "Update")
            self.action_btn.setStyleSheet(
                "QPushButton { background: rgba(255,255,255,0.07); color: #F5F5F7; border: 1px solid rgba(255,255,255,0.16); "
                "border-radius: 8px; padding: 0px 14px; font-size: 12px; font-weight: 600; }"
                "QPushButton:hover { background: rgba(255,255,255,0.14); color: #FFFFFF; }"
            )
        else:
            self.status_lbl.setText("Not taken today" if sp.category == "daily" else "Not completed yet")
            self.status_lbl.setStyleSheet("color: #8E8E93; font-size: 12px; font-weight: 600; background: transparent;")
            self.action_btn.setText("Run Test")
            self.action_btn.setStyleSheet(
                "QPushButton { background: #0A84FF; color: #FFFFFF; border: 1px solid #5AC8FA; "
                "border-radius: 8px; padding: 0px 16px; font-size: 12px; font-weight: 700; }"
                "QPushButton:hover { background: #2194FF; }"
            )

    def _on_action_clicked(self) -> None:
        if not self._module.is_ready():
            return
        res = self._module.launch(self.window())
        if res is not None:
            self.refresh_state()
            self.module_completed.emit(self._module.spec.module_key)
