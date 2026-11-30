from __future__ import annotations

from PySide6.QtWidgets import QDialog, QWidget

from performance import psych_bridge
from performance.module_contract import BasePerformanceModule, PerformanceModuleSpec
from performance.modules.psych_quiz_dialog import PsychAssessmentDialog


class _EnginePsychModule(BasePerformanceModule):
    def __init__(self, spec: PerformanceModuleSpec):
        super().__init__(spec)

    def is_ready(self) -> bool:
        return psych_bridge.is_engine_installed()

    def launch(self, parent: QWidget | None = None) -> dict | None:
        if not psych_bridge.is_engine_installed():
            return None
        dlg = PsychAssessmentDialog(self.spec.module_key, self.spec.title, parent=parent)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            return dlg.result_payload()
        return None


def build_psych_modules() -> list[BasePerformanceModule]:
    return [
        _EnginePsychModule(
            PerformanceModuleSpec(
                module_key="kolbe_a",
                title="Kolbe A Conative Index",
                subtitle="36-item Most/Least forced-choice index (Thurstonian MLE scorer) mapping instinctive Fact Finder, Follow Thru, Quick Start & Implementor action modes.",
                category="baseline",
                est_duration="8 min",
                status="ready",
                order=20,
            )
        ),
        _EnginePsychModule(
            PerformanceModuleSpec(
                module_key="mini_ipip",
                title="Big Five Trader Profile (Normed Mini-IPIP)",
                subtitle="20-item population-normed personality baseline cross-referenced with Kolbe A to expose volatility, rule adherence, and over-tinkering risk.",
                category="baseline",
                est_duration="3 min",
                status="ready",
                order=30,
            )
        ),
        _EnginePsychModule(
            PerformanceModuleSpec(
                module_key="risk_impulsivity",
                title="Trader Risk & Impulsivity Screen",
                subtitle="32-item multi-anchor diagnostic measuring Negative/Positive Urgency, Sensation Seeking, Gambling vs. Investing gap, and Tail-Risk perception.",
                category="baseline",
                est_duration="4 min",
                status="ready",
                order=40,
            )
        ),
        _EnginePsychModule(
            PerformanceModuleSpec(
                module_key="behavioral_task",
                title="Loss Aversion & Disposition Micro-Task",
                subtitle="12 binary capital-on-the-line scenarios measuring objective Disposition Index, Loss Aversion (λ), early winner cuts, and +EV alignment.",
                category="baseline",
                est_duration="3 min",
                status="ready",
                order=50,
            )
        ),
    ]
