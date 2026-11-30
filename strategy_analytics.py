from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QPushButton,
    QScrollArea,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

import chart_scale
import database
import v40_data
from confluence_widgets import ConfluenceBankDialog, ConfluenceFilterBar


def _fmt_r(val: float | None) -> str:
    return "—" if val is None else f"{val:+.2f}R"


def _fmt_pct(val: float | None) -> str:
    return "—" if val is None else f"{val:.1f}%"


def _cell(text: str, align=Qt.AlignmentFlag.AlignCenter, color: str = "") -> QTableWidgetItem:
    it = QTableWidgetItem(text)
    it.setTextAlignment(align | Qt.AlignmentFlag.AlignVCenter)
    it.setFlags(it.flags() & ~Qt.ItemFlag.ItemIsEditable)
    if color:
        it.setForeground(QColor(color))
    return it


def _tone_for_r(val: float | None) -> str:
    if val is None:
        return "#8E929D"
    if val > 0.001:
        return "#30D158"
    if val < -0.001:
        return "#FF6961"
    return "#E5E5EA"


class _KpiTile(QFrame):
    def __init__(self, title: str, parent=None):
        super().__init__(parent)
        self.setObjectName("QuickSectionCard")
        vl = QVBoxLayout(self)
        vl.setContentsMargins(14, 11, 14, 11)
        vl.setSpacing(3)
        t = QLabel(title)
        t.setObjectName("MetricLabel")
        self.val_lbl = QLabel("—")
        self.val_lbl.setStyleSheet("color: #F5F5F7; font-size: 20px; font-weight: 700; background: transparent;")
        self.sub_lbl = QLabel("")
        self.sub_lbl.setObjectName("CardMeta")
        vl.addWidget(t)
        vl.addWidget(self.val_lbl)
        vl.addWidget(self.sub_lbl)

    def set_data(self, value_text: str, sub_text: str = "", color: str = "#F5F5F7"):
        self.val_lbl.setText(value_text)
        self.val_lbl.setStyleSheet(f"color: {color}; font-size: 20px; font-weight: 700; background: transparent;")
        self.sub_lbl.setText(sub_text)


class StrategyAnalyticsPanel(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("TransparentWrap")
        self._last_bundle: dict = {}
        self._build_ui()
        self._reload_setups()
        self.refresh()

    def _build_ui(self):
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setObjectName("TransparentWrap")

        host = QWidget()
        host.setObjectName("TransparentWrap")
        vl = QVBoxLayout(host)
        vl.setContentsMargins(18, 16, 18, 22)
        vl.setSpacing(14)

        hdr_row = QHBoxLayout()
        hdr_row.setSpacing(10)
        title = QLabel("Strategy Edge vs. Execution & Checklist Compliance")
        title.setStyleSheet("color: #F5F5F7; font-size: 18px; font-weight: 700; background: transparent;")

        self.pb_combo = QComboBox()
        self.pb_combo.setObjectName("HeaderFilterCombo")
        self.pb_combo.setMinimumWidth(220)
        self.pb_combo.currentIndexChanged.connect(self.refresh)

        self.chk_subs = QCheckBox("Include Sub-Variants")
        self.chk_subs.setChecked(True)
        self.chk_subs.toggled.connect(self.refresh)

        btn_charts = QPushButton("Study Matching Charts")
        btn_charts.setObjectName("PrimaryButton")
        btn_charts.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_charts.clicked.connect(self._open_matching_charts)

        btn_ref = QPushButton("↻")
        btn_ref.setObjectName("SubtleMiniBtn")
        btn_ref.setFixedWidth(30)
        btn_ref.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_ref.clicked.connect(self.refresh)

        hdr_row.addWidget(title)
        hdr_row.addStretch()
        hdr_row.addWidget(self.pb_combo)
        hdr_row.addWidget(self.chk_subs)
        hdr_row.addWidget(btn_charts)
        hdr_row.addWidget(btn_ref)
        vl.addLayout(hdr_row)

        self.conf_filter = ConfluenceFilterBar()
        self.conf_filter.filter_changed.connect(self.refresh)
        vl.addWidget(self.conf_filter)

        kpi_row = QHBoxLayout()
        kpi_row.setSpacing(10)
        self.kpi_n = _KpiTile("TRADES (REAL)")
        self.kpi_perf = _KpiTile("STRATEGY EDGE (PERFECT R)")
        self.kpi_act = _KpiTile("YOUR EXECUTION (ACTUAL R)")
        self.kpi_gap = _KpiTile("EXECUTION GAP (ACT − PERF)")
        self.kpi_comp = _KpiTile("FULL STEPS VS MISSED")
        for k in (self.kpi_n, self.kpi_perf, self.kpi_act, self.kpi_gap, self.kpi_comp):
            kpi_row.addWidget(k, 1)
        vl.addLayout(kpi_row)

        vl.addWidget(self._sec_hdr("SETUP BREAKDOWN: STRATEGY QUALITY (PERFECT R) VS. YOUR EXECUTION (ACTUAL R)"))
        self.setup_tbl = self._make_table(
            ["Setup", "Trades", "Perfect Win %", "Perfect Avg R", "Actual Win %", "Actual Avg R", "Execution Gap"]
        )
        self.setup_tbl.cellDoubleClicked.connect(self._on_setup_row_dblclick)
        vl.addWidget(self.setup_tbl)

        vl.addWidget(self._sec_hdr("MISSED CHECKLIST STEP IMPACT (WHEN MET VS. WHEN MISSED)"))
        self.steps_tbl = self._make_table(
            ["Setup · Checklist Step", "Met (n)", "Met Perfect R", "Met Actual R", "Missed (n)", "Missed Perfect R", "Missed Actual R", "Impact Δ (Actual)"]
        )
        vl.addWidget(self.steps_tbl)

        vl.addWidget(self._sec_hdr("CONFLUENCE EDGE MATRIX (DOUBLE-CLICK ANY ROW TO STUDY MATCHING CHARTS)"))
        self.conf_tbl = self._make_table(
            ["Confluence", "Sample (n)", "Actual Win %", "Perfect Avg R", "Actual Avg R", "Perfect Δ vs Base", "Actual Δ vs Base"]
        )
        self.conf_tbl.cellDoubleClicked.connect(self._on_conf_row_dblclick)
        vl.addWidget(self.conf_tbl)

        vl.addWidget(self._sec_hdr("SPATIAL CONFLUENCE POSITION & DISTANCE (AT ENTRY / AHEAD / BEHIND STOP)"))
        self.spatial_tbl = self._make_table(
            ["Confluence", "Position vs. Entry", "Sample (n)", "Avg Dist (pts)", "Avg Room (R)", "Perfect Avg R", "Actual Avg R"]
        )
        vl.addWidget(self.spatial_tbl)

        vl.addStretch()
        scroll.setWidget(host)
        outer.addWidget(scroll)

    @staticmethod
    def _sec_hdr(text: str) -> QLabel:
        l = QLabel(text)
        l.setObjectName("BentoSectionLabel")
        return l

    @staticmethod
    def _make_table(headers: list[str]) -> QTableWidget:
        t = QTableWidget(0, len(headers))
        t.setHorizontalHeaderLabels(headers)
        t.verticalHeader().setVisible(False)
        t.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        t.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        t.setAlternatingRowColors(False)
        t.setMinimumHeight(140)
        t.setMaximumHeight(270)
        hdr = t.horizontalHeader()
        hdr.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        for i in range(1, len(headers)):
            hdr.setSectionResizeMode(i, QHeaderView.ResizeMode.ResizeToContents)
        return t

    def _reload_setups(self):
        cur = self.pb_combo.currentData()
        self.pb_combo.blockSignals(True)
        self.pb_combo.clear()
        self.pb_combo.addItem("All Setups", None)
        try:
            from trade_editor import build_hierarchical_playbooks
            items = build_hierarchical_playbooks()
        except Exception:
            items = [(int(pb["id"]), pb["title"]) for pb in database.get_all_playbooks()]
        for pid, lbl in items:
            self.pb_combo.addItem(lbl, int(pid))
        idx = self.pb_combo.findData(cur)
        self.pb_combo.setCurrentIndex(idx if idx >= 0 else 0)
        self.pb_combo.blockSignals(False)

    def refresh(self):
        self._reload_setups()
        self.conf_filter.reload()
        pb_id = self.pb_combo.currentData()
        pb_int = int(pb_id) if pb_id is not None else None
        bundle = v40_data.get_strategy_analytics_bundle(
            playbook_id=pb_int,
            include_subs=self.chk_subs.isChecked(),
            confluence_ids=self.conf_filter.selected_ids(),
            match_all=self.conf_filter.match_all(),
        )
        self._last_bundle = bundle
        ov, cf, cm = bundle["overall"], bundle["compliance_full"], bundle["compliance_missed"]

        self.kpi_n.set_data(str(ov["n"]), f"{ov['n_perfect']} with Perfect R logged")
        self.kpi_perf.set_data(
            _fmt_r(ov["perfect_avg_r"]),
            f"Win {_fmt_pct(ov['perfect_win_pct'])} · Total {_fmt_r(ov['perfect_total_r'])}" if ov["n_perfect"] else "Log Perfect R in Trade Review",
            _tone_for_r(ov["perfect_avg_r"]),
        )
        self.kpi_act.set_data(
            _fmt_r(ov["actual_avg_r"]) if ov["n"] else "—",
            f"Win {_fmt_pct(ov['actual_win_pct'])} · Total {_fmt_r(ov['actual_total_r'])}" if ov["n"] else "No trades",
            _tone_for_r(ov["actual_avg_r"] if ov["n"] else None),
        )
        self.kpi_gap.set_data(
            _fmt_r(ov["avg_gap_r"]),
            f"Total gap: {_fmt_r(ov['total_gap_r'])}" if ov["n_perfect"] else "Log Perfect R to measure leak",
            _tone_for_r(ov["avg_gap_r"]),
        )
        if cf["n"] or cm["n"]:
            self.kpi_comp.set_data(
                f"{_fmt_r(cf['actual_avg_r']) if cf['n'] else '—'}  vs  {_fmt_r(cm['actual_avg_r']) if cm['n'] else '—'}",
                f"All Met ({cf['n']}): {_fmt_pct(cf['actual_win_pct']) if cf['n'] else '—'}  ·  Missed ({cm['n']}): {_fmt_pct(cm['actual_win_pct']) if cm['n'] else '—'}",
                "#5AC8FA",
            )
        else:
            self.kpi_comp.set_data("—", "Tick Playbook steps in Trade Review", "#8E929D")

        s_rows = bundle["setup_rows"]
        self.setup_tbl.setRowCount(len(s_rows))
        for i, row in enumerate(s_rows):
            it = _cell(row["title"], Qt.AlignmentFlag.AlignLeft, "#F5F5F7")
            it.setData(Qt.ItemDataRole.UserRole, row["playbook_id"])
            self.setup_tbl.setItem(i, 0, it)
            self.setup_tbl.setItem(i, 1, _cell(str(row["n"])))
            self.setup_tbl.setItem(i, 2, _cell(_fmt_pct(row["perfect_win_pct"])))
            self.setup_tbl.setItem(i, 3, _cell(_fmt_r(row["perfect_avg_r"]), color=_tone_for_r(row["perfect_avg_r"])))
            self.setup_tbl.setItem(i, 4, _cell(_fmt_pct(row["actual_win_pct"])))
            self.setup_tbl.setItem(i, 5, _cell(_fmt_r(row["actual_avg_r"]), color=_tone_for_r(row["actual_avg_r"])))
            self.setup_tbl.setItem(i, 6, _cell(_fmt_r(row["avg_gap_r"]), color=_tone_for_r(row["avg_gap_r"])))

        st_rows = bundle["step_rows"]
        self.steps_tbl.setRowCount(len(st_rows))
        for i, row in enumerate(st_rows):
            lbl = f"{row['playbook_title']} · {row['text']}" if (pb_int is None and row["playbook_title"]) else row["text"]
            self.steps_tbl.setItem(i, 0, _cell(lbl, Qt.AlignmentFlag.AlignLeft, "#F5F5F7"))
            self.steps_tbl.setItem(i, 1, _cell(str(row["met_n"])))
            self.steps_tbl.setItem(i, 2, _cell(_fmt_r(row["met_perfect_r"]), color=_tone_for_r(row["met_perfect_r"])))
            self.steps_tbl.setItem(i, 3, _cell(_fmt_r(row["met_actual_r"]) if row["met_n"] else "—", color=_tone_for_r(row["met_actual_r"] if row["met_n"] else None)))
            self.steps_tbl.setItem(i, 4, _cell(str(row["missed_n"]), color="#FF9F0A" if row["missed_n"] else "#8E929D"))
            self.steps_tbl.setItem(i, 5, _cell(_fmt_r(row["missed_perfect_r"]), color=_tone_for_r(row["missed_perfect_r"])))
            self.steps_tbl.setItem(i, 6, _cell(_fmt_r(row["missed_actual_r"]) if row["missed_n"] else "—", color=_tone_for_r(row["missed_actual_r"] if row["missed_n"] else None)))
            self.steps_tbl.setItem(i, 7, _cell(_fmt_r(row["delta_actual_r"]), color=_tone_for_r(row["delta_actual_r"])))

        c_rows = bundle["confluence_rows"]
        self.conf_tbl.setRowCount(len(c_rows))
        for i, row in enumerate(c_rows):
            cit = _cell(row["name"], Qt.AlignmentFlag.AlignLeft, "#F5F5F7")
            cit.setData(Qt.ItemDataRole.UserRole, row["confluence_id"])
            self.conf_tbl.setItem(i, 0, cit)
            self.conf_tbl.setItem(i, 1, _cell(f"{row['n']} " if row["low_sample"] else str(row["n"]), color="#FF9F0A" if row["low_sample"] else "#E5E5EA"))
            self.conf_tbl.setItem(i, 2, _cell(_fmt_pct(row["actual_win_pct"])))
            self.conf_tbl.setItem(i, 3, _cell(_fmt_r(row["perfect_avg_r"]), color=_tone_for_r(row["perfect_avg_r"])))
            self.conf_tbl.setItem(i, 4, _cell(_fmt_r(row["actual_avg_r"]), color=_tone_for_r(row["actual_avg_r"])))
            self.conf_tbl.setItem(i, 5, _cell(_fmt_r(row["perfect_delta"]), color=_tone_for_r(row["perfect_delta"])))
            self.conf_tbl.setItem(i, 6, _cell(_fmt_r(row["actual_delta"]), color=_tone_for_r(row["actual_delta"])))

        sp_rows = chart_scale.get_spatial_analytics_rows(playbook_id=pb_int, include_subs=self.chk_subs.isChecked())
        self.spatial_tbl.setRowCount(len(sp_rows))
        for i, row in enumerate(sp_rows):
            role_col = "#30D158" if row["role"] == "Behind Stop" else ("#FF9F0A" if row["role"] == "Ahead of Entry" else "#5AC8FA")
            self.spatial_tbl.setItem(i, 0, _cell(row["name"], Qt.AlignmentFlag.AlignLeft, "#F5F5F7"))
            self.spatial_tbl.setItem(i, 1, _cell(row["role"], color=role_col))
            self.spatial_tbl.setItem(i, 2, _cell(str(row["n"])))
            self.spatial_tbl.setItem(i, 3, _cell("—" if row["avg_pts"] is None else f"{row['avg_pts']:.2f} pts"))
            self.spatial_tbl.setItem(i, 4, _cell("—" if row["avg_room_r"] is None else f"{row['avg_room_r']:.2f}R"))
            self.spatial_tbl.setItem(i, 5, _cell(_fmt_r(row["perfect_avg_r"]), color=_tone_for_r(row["perfect_avg_r"])))
            self.spatial_tbl.setItem(i, 6, _cell(_fmt_r(row["actual_avg_r"]), color=_tone_for_r(row["actual_avg_r"])))

    def _on_setup_row_dblclick(self, row: int, _col: int):
        it = self.setup_tbl.item(row, 0)
        if it:
            idx = self.pb_combo.findData(it.data(Qt.ItemDataRole.UserRole))
            if idx >= 0:
                self.pb_combo.setCurrentIndex(idx)

    def _on_conf_row_dblclick(self, row: int, _col: int):
        it = self.conf_tbl.item(row, 0)
        if not it or it.data(Qt.ItemDataRole.UserRole) is None:
            return
        pb_id = self.pb_combo.currentData()
        ConfluenceBankDialog(
            initial_scope="all",
            initial_playbook_id=(int(pb_id) if pb_id is not None else None),
            initial_confluence_ids=[int(it.data(Qt.ItemDataRole.UserRole))],
            parent=self,
        ).exec()

    def _open_matching_charts(self):
        pb_id = self.pb_combo.currentData()
        ConfluenceBankDialog(
            initial_scope="all",
            initial_playbook_id=(int(pb_id) if pb_id is not None else None),
            initial_confluence_ids=self.conf_filter.selected_ids(),
            parent=self,
        ).exec()
