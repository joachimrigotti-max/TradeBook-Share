from __future__ import annotations

import pyqtgraph as pg
from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor, QFont
from PySide6.QtWidgets import (
    QAbstractItemView,
    QButtonGroup,
    QCheckBox,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

import database
from analytics_charts import ExecutionDistributionCard, MentalStateCard, SmbRadarChartWidget
from playbook_cards import NoWheelComboBox
from trade_editor import build_hierarchical_playbooks
from ui_widgets import CenteredMaxWidthWidget


class ScrollFriendlyPlotWidget(pg.PlotWidget):
    def wheelEvent(self, event):
        event.ignore()


class ScrollFriendlyTable(QTableWidget):
    def wheelEvent(self, event):
        event.ignore()

    def fit_height_to_rows(self, min_rows: int = 2, max_height: int = 380):
        header_h = self.horizontalHeader().height() or 36
        rows_h = sum(self.rowHeight(r) or 38 for r in range(self.rowCount()))
        if self.rowCount() < min_rows:
            rows_h += (min_rows - self.rowCount()) * 38
        self.setFixedHeight(min(max_height, header_h + rows_h + 12))


class AnalyticsView(QWidget):
    playbook_open_requested = Signal(int)
    tag_filter_requested = Signal(str)

    def __init__(self):
        super().__init__()
        self._radar_category = "Mistake"
        self._radar_metric = "count"
        self._current_trades: list[dict] = []
        self._build_ui()
        self.refresh_all()

    def _build_ui(self):
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)

        content = QWidget()
        content.setObjectName("TransparentWrap")
        content.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.MinimumExpanding)
        layout = QVBoxLayout(content)
        layout.setContentsMargins(30, 22, 30, 38)
        layout.setSpacing(18)

        # ── 1. HEADER & GLOBAL FILTER BAR ────────────────────────────────────
        hdr_top = QHBoxLayout()
        hdr_top.setSpacing(10)

        title_box = QVBoxLayout()
        title_box.setSpacing(2)
        t_lbl = QLabel("Analytics Hub")
        t_lbl.setObjectName("BentoHeroTitle")
        s_lbl = QLabel("Clean vs. actual equity, setup & regime expectancy, execution habits, and behavioral edge radar.")
        s_lbl.setObjectName("PageSubtitle")
        title_box.addWidget(t_lbl)
        title_box.addWidget(s_lbl)
        hdr_top.addLayout(title_box)
        hdr_top.addStretch()

        self.btn_clean_toggle = QPushButton("Compare: Clean Execution (No Leaks)")
        self.btn_clean_toggle.setObjectName("SubVariantTogglePill")
        self.btn_clean_toggle.setCheckable(True)
        self.btn_clean_toggle.setChecked(True)
        self.btn_clean_toggle.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_clean_toggle.toggled.connect(self.refresh_all_panels)
        hdr_top.addWidget(self.btn_clean_toggle)
        layout.addLayout(hdr_top)

        filter_card = QFrame()
        filter_card.setObjectName("BentoCard")
        fl = QHBoxLayout(filter_card)
        fl.setContentsMargins(14, 10, 14, 10)
        fl.setSpacing(10)

        self.filter_date = NoWheelComboBox()
        self.filter_date.setObjectName("HeaderFilterCombo")
        self.filter_date.addItems(["All Time", "Last 7 Days", "Last 30 Days", "Last 90 Days", "This Month", "YTD"])
        self.filter_date.currentIndexChanged.connect(self.refresh_all_panels)

        self.filter_status = NoWheelComboBox()
        self.filter_status.setObjectName("HeaderFilterCombo")
        self.filter_status.addItems(["Live Only", "All Statuses", "Missed", "Sim"])
        self.filter_status.currentIndexChanged.connect(self.refresh_all_panels)

        self.filter_pb = NoWheelComboBox()
        self.filter_pb.setObjectName("HeaderFilterCombo")
        self.filter_pb.setMinimumWidth(180)
        self.filter_pb.currentIndexChanged.connect(self.refresh_all_panels)

        self.btn_sub_toggle = QPushButton("+ Sub-Variants")
        self.btn_sub_toggle.setObjectName("SubVariantTogglePill")
        self.btn_sub_toggle.setCheckable(True)
        self.btn_sub_toggle.setChecked(True)
        self.btn_sub_toggle.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_sub_toggle.toggled.connect(self.refresh_all_panels)

        self.filter_regime = NoWheelComboBox()
        self.filter_regime.setObjectName("HeaderFilterCombo")
        self.filter_regime.addItems(["All Regimes"] + database.EXECUTION_PILL_OPTIONS["market_regime"])
        self.filter_regime.currentIndexChanged.connect(self.refresh_all_panels)

        self.metric_combo = NoWheelComboBox()
        self.metric_combo.setObjectName("HeaderFilterCombo")
        self.metric_combo.addItems(["Cumulative R", "Cumulative Net P&L"])
        self.metric_combo.currentIndexChanged.connect(self.refresh_curve_and_kpis)

        fl.addWidget(self._filter_wrap("DATE", self.filter_date), 1)
        fl.addWidget(self._filter_wrap("STATUS", self.filter_status), 1)
        fl.addWidget(self._filter_wrap("PLAYBOOK SETUP", self.filter_pb), 2)
        fl.addWidget(self.btn_sub_toggle, 0, alignment=Qt.AlignmentFlag.AlignBottom)
        fl.addWidget(self._filter_wrap("MARKET REGIME", self.filter_regime), 1)
        fl.addWidget(self._filter_wrap("CURVE", self.metric_combo), 1)
        layout.addWidget(filter_card)

        # ── 2. 6 COMPACT BENTO KPI TILES ─────────────────────────────────────
        kpi_row = QHBoxLayout()
        kpi_row.setSpacing(10)
        self.val_pnl, self.sub_pnl = self._kpi_card(kpi_row, "Net P&L:", "0.00", "Avg 0.00")
        self.val_net_r, self.sub_net_r = self._kpi_card(kpi_row, "Total R:", "+0.00R", "Avg +0.00R")
        self.val_wr, self.sub_wr = self._kpi_card(kpi_row, "Win Rate:", "—", "0W · 0L")
        self.val_pf, self.sub_pf = self._kpi_card(kpi_row, "Profit Factor:", "—", "Gross R W/L")
        self.val_mfe, self.sub_mfe = self._kpi_card(kpi_row, "Avg MFE R:", "—", "Avg MAE —")
        self.val_chk, self.sub_chk = self._kpi_card(kpi_row, "Checklist Score:", "—", "0 trades")
        layout.addLayout(kpi_row)

        # ── 3. EQUITY CURVE + CLEAN EXECUTION LEAK COST BANNER ───────────────
        chart_card = QFrame()
        chart_card.setObjectName("BentoCard")
        cc = QVBoxLayout(chart_card)
        cc.setContentsMargins(18, 15, 18, 16)
        cc.setSpacing(10)

        ch_hdr = QHBoxLayout()
        self.curve_title = QLabel("Equity Curve (Cumulative R)")
        self.curve_title.setObjectName("CardTitle")
        self.curve_legend_lbl = QLabel("")
        self.curve_legend_lbl.setObjectName("CardMeta")
        ch_hdr.addWidget(self.curve_title)
        ch_hdr.addStretch()
        ch_hdr.addWidget(self.curve_legend_lbl)
        cc.addLayout(ch_hdr)

        self.leak_callout = QLabel("")
        self.leak_callout.setObjectName("LeakCalloutBanner")
        self.leak_callout.setWordWrap(True)
        self.leak_callout.hide()
        cc.addWidget(self.leak_callout)

        self.plot_widget = ScrollFriendlyPlotWidget()
        self.plot_widget.setBackground("#101218")
        self.plot_widget.setMinimumHeight(290)
        self.plot_widget.setMaximumHeight(320)
        self.plot_widget.showGrid(x=True, y=True, alpha=0.14)
        self.plot_widget.setMouseEnabled(x=False, y=False)
        self.plot_widget.hideButtons()
        self.plot_widget.setMenuEnabled(False)

        axis_pen = pg.mkPen(color="#2D313D", width=1)
        for side in ("bottom", "left"):
            ax = self.plot_widget.getAxis(side)
            ax.setPen(axis_pen)
            ax.setTextPen("#8E929D")
        self.plot_widget.getAxis("bottom").setLabel("Trade #", color="#8E929D")
        self.plot_widget.getAxis("left").setLabel("Cumulative R", color="#8E929D")
        cc.addWidget(self.plot_widget)
        layout.addWidget(chart_card)

        # ── 4. SETUP & REGIME BREAKDOWN TABLES ───────────────────────────────
        pb_card = QFrame()
        pb_card.setObjectName("BentoCard")
        pbc = QVBoxLayout(pb_card)
        pbc.setContentsMargins(18, 15, 18, 16)
        pbc.setSpacing(10)

        pb_hdr = QHBoxLayout()
        pb_tbox = QVBoxLayout()
        pb_tbox.setSpacing(2)
        pb_title = QLabel("Performance by Playbook Setup")
        pb_title.setObjectName("CardTitle")
        pb_hint = QLabel("Double-click any setup row to jump straight to its Playbook page.")
        pb_hint.setObjectName("CardMeta")
        pb_tbox.addWidget(pb_title)
        pb_tbox.addWidget(pb_hint)

        self.chk_table_rollup = QCheckBox("Roll Up Sub-Variants")
        self.chk_table_rollup.setChecked(True)
        self.chk_table_rollup.toggled.connect(self.refresh_playbook_table)

        pb_hdr.addLayout(pb_tbox)
        pb_hdr.addStretch()
        pb_hdr.addWidget(self.chk_table_rollup)
        pbc.addLayout(pb_hdr)

        self.pb_table = ScrollFriendlyTable(0, 8)
        self.pb_table.setObjectName("BentoTradeTable")
        self.pb_table.setHorizontalHeaderLabels(
            ["Setup", "Trades", "Win %", "Profit Factor", "Avg R", "Avg MFE R", "Checklist %", "Net P&L"]
        )
        self._configure_table(self.pb_table, stretch_col=0)
        self.pb_table.cellDoubleClicked.connect(self._on_pb_row_double_clicked)
        pbc.addWidget(self.pb_table)
        layout.addWidget(pb_card)

        reg_card = QFrame()
        reg_card.setObjectName("BentoCard")
        rgc = QVBoxLayout(reg_card)
        rgc.setContentsMargins(18, 15, 18, 16)
        rgc.setSpacing(10)

        rg_title = QLabel("Performance by Market Regime")
        rg_title.setObjectName("CardTitle")
        rg_hint = QLabel("See whether your edge lives in Trend, Range, Chop, or News sessions.")
        rg_hint.setObjectName("CardMeta")
        rgc.addWidget(rg_title)
        rgc.addWidget(rg_hint)

        self.regime_table = ScrollFriendlyTable(0, 8)
        self.regime_table.setObjectName("BentoTradeTable")
        self.regime_table.setHorizontalHeaderLabels(
            ["Market Regime", "Trades", "Win %", "Profit Factor", "Avg R", "Avg MFE R", "Checklist %", "Net P&L"]
        )
        self._configure_table(self.regime_table, stretch_col=0)
        rgc.addWidget(self.regime_table)
        layout.addWidget(reg_card)

        # ── 5. EXECUTION DISTRIBUTION BARS + A/B/C-GAME MENTAL STATE ─────────
        exec_row = QHBoxLayout()
        exec_row.setSpacing(14)

        self.exec_dist_card = ExecutionDistributionCard()
        self.mental_card = MentalStateCard()
        exec_row.addWidget(self.exec_dist_card, 3)
        exec_row.addWidget(self.mental_card, 2)
        layout.addLayout(exec_row)

        # ── 6. SMB PSYCHOLOGY RADAR CHART + CHIP COST TABLE ──────────────────
        smb_card = QFrame()
        smb_card.setObjectName("BentoCard")
        sc = QVBoxLayout(smb_card)
        sc.setContentsMargins(18, 16, 18, 18)
        sc.setSpacing(12)

        smb_hdr = QHBoxLayout()
        smb_hdr.setSpacing(8)
        smb_tbox = QVBoxLayout()
        smb_tbox.setSpacing(2)
        smb_title = QLabel("Behavioral Radar & Tag Impact")
        smb_title.setObjectName("CardTitle")
        smb_hint = QLabel("Double-click any row to inspect those exact trades in the Journal.")
        smb_hint.setObjectName("CardMeta")
        smb_tbox.addWidget(smb_title)
        smb_tbox.addWidget(smb_hint)
        smb_hdr.addLayout(smb_tbox)
        smb_hdr.addStretch()

        self.cat_group = QButtonGroup(self)
        self.cat_group.setExclusive(True)
        self.btn_radar_leaks = QPushButton("Execution Leaks")
        self.btn_radar_leaks.setObjectName("GallerySegTabTrap")
        self.btn_radar_leaks.setCheckable(True)
        self.btn_radar_leaks.setChecked(True)
        self.btn_radar_leaks.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_radar_leaks.clicked.connect(lambda: self._set_radar_category("Mistake"))

        self.btn_radar_strengths = QPushButton("Execution Strengths")
        self.btn_radar_strengths.setObjectName("GallerySegTab")
        self.btn_radar_strengths.setCheckable(True)
        self.btn_radar_strengths.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_radar_strengths.clicked.connect(lambda: self._set_radar_category("Strength"))

        self.cat_group.addButton(self.btn_radar_leaks)
        self.cat_group.addButton(self.btn_radar_strengths)

        self.radar_metric_combo = NoWheelComboBox()
        self.radar_metric_combo.setObjectName("HeaderFilterCombo")
        self.radar_metric_combo.addItems(["Trade Count", "Total R Impact"])
        self.radar_metric_combo.setMinimumWidth(135)
        self.radar_metric_combo.currentIndexChanged.connect(self._on_radar_metric_changed)

        smb_hdr.addWidget(self.btn_radar_leaks)
        smb_hdr.addWidget(self.btn_radar_strengths)
        smb_hdr.addSpacing(8)
        smb_hdr.addWidget(self.radar_metric_combo)
        sc.addLayout(smb_hdr)

        smb_body = QHBoxLayout()
        smb_body.setSpacing(16)

        self.radar_widget = SmbRadarChartWidget()
        smb_body.addWidget(self.radar_widget, 45)

        self.tag_table = ScrollFriendlyTable(0, 6)
        self.tag_table.setObjectName("BentoTradeTable")
        self.tag_table.setHorizontalHeaderLabels(["Habit / Leak", "Trades", "Win %", "Avg R", "Total R", "Net P&L"])
        self._configure_table(self.tag_table, stretch_col=0)
        self.tag_table.cellDoubleClicked.connect(self._on_tag_row_double_clicked)
        smb_body.addWidget(self.tag_table, 55)

        sc.addLayout(smb_body)
        layout.addWidget(smb_card)

        layout.addStretch()
        self._centered_host = CenteredMaxWidthWidget(content, max_width=1720)
        self.scroll.setWidget(self._centered_host)
        outer.addWidget(self.scroll)

    @staticmethod
    def _filter_wrap(label_text: str, widget: QWidget) -> QWidget:
        w = QWidget()
        w.setObjectName("TransparentWrap")
        v = QVBoxLayout(w)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(4)
        lbl = QLabel(label_text)
        lbl.setObjectName("MetricLabel")
        v.addWidget(lbl)
        v.addWidget(widget)
        return w

    @staticmethod
    def _configure_table(table: QTableWidget, stretch_col: int = 0):
        table.verticalHeader().setVisible(False)
        table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        table.setAlternatingRowColors(False)
        table.setShowGrid(False)
        header = table.horizontalHeader()
        for c in range(table.columnCount()):
            mode = QHeaderView.ResizeMode.Stretch if c == stretch_col else QHeaderView.ResizeMode.ResizeToContents
            header.setSectionResizeMode(c, mode)

    @staticmethod
    def _kpi_card(parent_layout: QHBoxLayout, label: str, val: str, sub: str) -> tuple[QLabel, QLabel]:
        card = QFrame()
        card.setObjectName("HeroKpiCard")
        v = QVBoxLayout(card)
        v.setContentsMargins(14, 10, 14, 10)
        v.setSpacing(2)
        lbl = QLabel(label)
        lbl.setStyleSheet("color: #8E929D; font-size: 11px; font-weight: 500; background: transparent;")
        val_lbl = QLabel(val)
        val_lbl.setStyleSheet("color: #F5F5F7; font-size: 20px; font-weight: 700; background: transparent;")
        sub_lbl = QLabel(sub)
        sub_lbl.setStyleSheet("color: #6E727D; font-size: 11px; background: transparent;")
        v.addWidget(lbl)
        v.addWidget(val_lbl)
        v.addWidget(sub_lbl)
        parent_layout.addWidget(card, 1)
        return val_lbl, sub_lbl

    @staticmethod
    def _fmt_pf(pf: float | None) -> str:
        if pf is None:
            return "—"
        if pf == float("inf"):
            return "∞"
        return f"{pf:.2f}"

    def _current_status_filter(self) -> str:
        return {
            "Live Only": "Live",
            "All Statuses": "All",
            "Missed": "Missed",
            "Sim": "Sim",
        }.get(self.filter_status.currentText(), "Live")

    def _current_regime_filter(self) -> str:
        val = self.filter_regime.currentText()
        return "All" if val == "All Regimes" else val

    def _set_radar_category(self, category: str):
        self._radar_category = category
        self.refresh_smb_section()

    def _on_radar_metric_changed(self, idx: int):
        self._radar_metric = "count" if idx == 0 else "r_impact"
        self.refresh_smb_section()

    def refresh_all(self):
        self._refresh_setup_dropdown()
        self.refresh_all_panels()

    def _refresh_setup_dropdown(self):
        prev_pb = self.filter_pb.currentData()
        self.filter_pb.blockSignals(True)
        self.filter_pb.clear()
        self.filter_pb.addItem("All Setups", "All")
        self.filter_pb.addItem("Off-Playbook", "Off-Playbook")
        for pb_id, label in build_hierarchical_playbooks():
            self.filter_pb.addItem(label, str(pb_id))
        idx = self.filter_pb.findData(prev_pb)
        self.filter_pb.setCurrentIndex(idx if idx >= 0 else 0)
        self.filter_pb.blockSignals(False)

    def refresh_all_panels(self):
        pb_val = self.filter_pb.currentData() or "All"
        inc_sub = self.btn_sub_toggle.isChecked()
        self.btn_sub_toggle.setEnabled(pb_val not in ("All", "Off-Playbook"))

        self._current_trades = database.get_filtered_trades_chronological(
            playbook_filter=pb_val,
            include_subvariants=inc_sub,
            tag_filter="All",
            status_filter=self._current_status_filter(),
            date_range=self.filter_date.currentText(),
            regime_filter=self._current_regime_filter(),
        )

        self.refresh_curve_and_kpis()
        self.refresh_playbook_table()
        self.refresh_regime_table()
        self.exec_dist_card.set_distributions(database.get_execution_pill_distributions(self._current_trades))
        self.mental_card.set_data(database.get_mental_state_breakdown(self._current_trades))
        self.refresh_smb_section()

    def refresh_curve_and_kpis(self):
        trades = self._current_trades
        stats = database.compute_trade_stats(trades)
        hide_cash = database.get_setting("hide_dollars", "0") == "1"

        if hide_cash:
            self.val_pnl.setText("••••")
            self.val_pnl.setStyleSheet("color: #7D818C; font-size: 20px; font-weight: 700; background: transparent;")
            self.sub_pnl.setText("R-Only mode active")
        else:
            pnl_color = "#30D158" if stats["net_pnl"] > 0 else ("#FF453A" if stats["net_pnl"] < 0 else "#F5F5F7")
            self.val_pnl.setText(f"{stats['net_pnl']:+.2f}")
            self.val_pnl.setStyleSheet(f"color: {pnl_color}; font-size: 20px; font-weight: 700; background: transparent;")
            self.sub_pnl.setText(f"Avg {stats['avg_pnl']:+.2f} / trade" if stats["total"] else "Avg 0.00")

        r_color = "#30D158" if stats["net_r"] > 0 else ("#FF453A" if stats["net_r"] < 0 else "#F5F5F7")
        self.val_net_r.setText(f"{stats['net_r']:+.2f}R")
        self.val_net_r.setStyleSheet(f"color: {r_color}; font-size: 20px; font-weight: 700; background: transparent;")
        self.sub_net_r.setText(f"Avg {stats['avg_r']:+.2f}R / trade" if stats["total"] else "Avg +0.00R")

        self.val_wr.setText(f"{stats['win_rate']:.1f}%" if stats["total"] else "—")
        self.sub_wr.setText(f"{stats['wins']}W · {stats['losses']}L · {stats['breakeven']}BE")

        self.val_pf.setText(self._fmt_pf(stats["profit_factor"]))

        avg_mfe = stats.get("avg_mfe_r")
        avg_mae = stats.get("avg_mae_r")
        if avg_mfe is not None:
            self.val_mfe.setText(f"{avg_mfe:+.2f}R")
            self.val_mfe.setStyleSheet("color: #30D158; font-size: 20px; font-weight: 700; background: transparent;")
        else:
            self.val_mfe.setText("—")
            self.val_mfe.setStyleSheet("color: #F5F5F7; font-size: 20px; font-weight: 700; background: transparent;")
        self.sub_mfe.setText(f"Avg MAE {avg_mae:+.2f}R" if avg_mae is not None else "No excursion data")

        chk_pct = stats.get("avg_checklist_pct")
        if chk_pct is not None:
            chk_col = "#30D158" if chk_pct >= 80 else ("#FF9F0A" if chk_pct >= 60 else "#FF453A")
            self.val_chk.setText(f"{chk_pct:.0f}%")
            self.val_chk.setStyleSheet(f"color: {chk_col}; font-size: 20px; font-weight: 700; background: transparent;")
        else:
            self.val_chk.setText("—")
            self.val_chk.setStyleSheet("color: #F5F5F7; font-size: 20px; font-weight: 700; background: transparent;")
        self.sub_chk.setText(f"{stats['total']} {'trade' if stats['total'] == 1 else 'trades'} in sample")

        self.plot_widget.clear()
        use_pnl = self.metric_combo.currentIndex() == 1 and not hide_cash
        y_label = "Cumulative Net P&L" if use_pnl else "Cumulative R"
        self.curve_title.setText(f"Equity Curve ({y_label})")
        self.plot_widget.getAxis("left").setLabel(y_label, color="#8E929D")

        zero_line = pg.InfiniteLine(pos=0, angle=0, pen=pg.mkPen("#323643", width=1, style=Qt.PenStyle.DashLine))
        self.plot_widget.addItem(zero_line)

        if not trades:
            self.curve_legend_lbl.setText("Log trades to plot equity curves.")
            self.leak_callout.hide()
            return

        xs = [0]
        ys_actual = [0.0]
        ys_clean = [0.0]
        run_actual = 0.0
        run_clean = 0.0
        leak_count = 0
        leak_r_sum = 0.0
        leak_pnl_sum = 0.0

        for idx, t in enumerate(trades, 1):
            val = float(t["net_pnl"] if use_pnl else t["r_multiple"])
            run_actual += val
            xs.append(idx)
            ys_actual.append(run_actual)

            if t.get("has_red_leak"):
                leak_count += 1
                leak_r_sum += float(t.get("r_multiple") or 0.0)
                leak_pnl_sum += float(t.get("net_pnl") or 0.0)
            else:
                run_clean += val
            ys_clean.append(run_clean)

        actual_hex = "#30D158" if ys_actual[-1] > 0 else ("#FF453A" if ys_actual[-1] < 0 else "#0A84FF")
        actual_fill = (48, 209, 88, 28) if ys_actual[-1] > 0 else ((255, 69, 58, 28) if ys_actual[-1] < 0 else (10, 132, 255, 28))

        self.plot_widget.plot(
            xs,
            ys_actual,
            pen=pg.mkPen(color=actual_hex, width=2.4),
            symbol="o",
            symbolSize=5,
            symbolBrush=actual_hex,
            symbolPen=pg.mkPen("#0E1014", width=1),
            fillLevel=0,
            brush=pg.mkBrush(*actual_fill),
        )

        if self.btn_clean_toggle.isChecked():
            self.plot_widget.plot(
                xs,
                ys_clean,
                pen=pg.mkPen(color="#64D2FF", width=2.2, style=Qt.PenStyle.DashLine),
            )
            self.curve_legend_lbl.setText(
                f"<span style='color:{actual_hex}; font-weight:700;'></span> Actual  &nbsp;&nbsp;"
                "<span style='color:#64D2FF; font-weight:700;'>╍╍</span> Clean Execution (No Red Leaks)"
            )
            if leak_count > 0:
                clean_r = sum(float(t.get("r_multiple") or 0.0) for t in trades if not t.get("has_red_leak"))
                actual_r = stats["net_r"]
                pnl_part = "" if hide_cash else f"  ({leak_pnl_sum:+.2f} P&L)"
                self.leak_callout.setText(
                    f"Leak Impact: {leak_count} trade{'s' if leak_count != 1 else ''} with leak tags "
                    f"accounted for {leak_r_sum:+.2f}R{pnl_part}  ·  "
                    f"Clean Execution: {clean_r:+.2f}R vs. Actual: {actual_r:+.2f}R"
                )
                self.leak_callout.show()
            else:
                self.leak_callout.setText("Zero leak-tagged trades in this filtered sample — Actual and Clean Execution curves match.")
                self.leak_callout.show()
        else:
            self.curve_legend_lbl.setText(f"<span style='color:{actual_hex}; font-weight:700;'></span> Actual")
            self.leak_callout.hide()

        self.plot_widget.autoRange()

    def _populate_breakdown_row(self, table: QTableWidget, r_idx: int, name_item: QTableWidgetItem, row: dict, hide_cash: bool):
        table.setRowHeight(r_idx, 38)
        bold = QFont()
        bold.setWeight(QFont.Weight.DemiBold)

        cnt_item = QTableWidgetItem(str(row["total"]))
        cnt_item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)

        wr_item = QTableWidgetItem(f"{row['win_rate']:.1f}%" if row["total"] else "—")
        wr_item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)

        pf_item = QTableWidgetItem(self._fmt_pf(row["profit_factor"]))
        pf_item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)

        avg_r_item = QTableWidgetItem(f"{row['avg_r']:+.2f}R" if row["total"] else "—")
        avg_r_item.setFont(bold)
        avg_r_item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        if row["total"]:
            avg_r_item.setForeground(QColor("#30D158") if row["avg_r"] > 0 else (QColor("#FF453A") if row["avg_r"] < 0 else QColor("#C7C7CC")))

        mfe_val = row.get("avg_mfe_r")
        mfe_item = QTableWidgetItem(f"{mfe_val:+.2f}R" if mfe_val is not None else "—")
        mfe_item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        mfe_item.setForeground(QColor("#30D158") if mfe_val is not None else QColor("#636366"))

        chk_val = row.get("avg_checklist_pct")
        chk_item = QTableWidgetItem(f"{chk_val:.0f}%" if chk_val is not None else "—")
        chk_item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        if chk_val is not None:
            chk_item.setForeground(QColor("#30D158") if chk_val >= 80 else (QColor("#FF9F0A") if chk_val >= 60 else QColor("#FF453A")))
        else:
            chk_item.setForeground(QColor("#636366"))

        if hide_cash:
            pnl_item = QTableWidgetItem("••••")
            pnl_item.setForeground(QColor("#6E727D"))
        else:
            pnl_item = QTableWidgetItem(f"{row['net_pnl']:+.2f}" if row["total"] else "—")
            pnl_item.setFont(bold)
            if row["total"]:
                pnl_item.setForeground(QColor("#30D158") if row["net_pnl"] > 0 else (QColor("#FF453A") if row["net_pnl"] < 0 else QColor("#C7C7CC")))
        pnl_item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)

        for c_idx, it in enumerate((name_item, cnt_item, wr_item, pf_item, avg_r_item, mfe_item, chk_item, pnl_item)):
            table.setItem(r_idx, c_idx, it)

    def refresh_playbook_table(self):
        roll_up = self.chk_table_rollup.isChecked()
        hide_cash = database.get_setting("hide_dollars", "0") == "1"
        rows = database.get_playbook_breakdown(
            include_subvariants=roll_up,
            status_filter=self._current_status_filter(),
            date_range=self.filter_date.currentText(),
            regime_filter=self._current_regime_filter(),
        )
        self.pb_table.setRowCount(len(rows))
        for r_idx, row in enumerate(rows):
            indent = ("    " * row["depth"] + "↳ ") if row["depth"] > 0 else ""
            suffix = f"  (+{row['sub_count']} sub)" if (roll_up and row["sub_count"] > 0) else ""
            name_item = QTableWidgetItem(f"{indent}{row['title']}{suffix}")
            name_item.setData(Qt.ItemDataRole.UserRole, row["playbook_id"])
            if row["playbook_id"] is None:
                name_item.setForeground(QColor("#8E929D"))
            elif row["depth"] == 0:
                name_item.setForeground(QColor("#F5F5F7"))
            else:
                name_item.setForeground(QColor("#D1D1D6"))
            self._populate_breakdown_row(self.pb_table, r_idx, name_item, row, hide_cash)

        self.pb_table.fit_height_to_rows(min_rows=2, max_height=340)

    def refresh_regime_table(self):
        hide_cash = database.get_setting("hide_dollars", "0") == "1"
        rows = database.get_regime_breakdown(self._current_trades)
        rows.sort(key=lambda r: (-r["total"], -r["net_r"]))
        self.regime_table.setRowCount(len(rows))
        for r_idx, row in enumerate(rows):
            name_item = QTableWidgetItem(row["regime"])
            name_item.setForeground(QColor("#8E929D") if row["regime"] == "Unassigned" else QColor("#F5F5F7"))
            self._populate_breakdown_row(self.regime_table, r_idx, name_item, row, hide_cash)

        self.regime_table.fit_height_to_rows(min_rows=2, max_height=260)

    def refresh_smb_section(self):
        hide_cash = database.get_setting("hide_dollars", "0") == "1"
        all_rows = database.get_tag_breakdown(
            status_filter=self._current_status_filter(),
            trades_override=self._current_trades,
        )
        cat = self._radar_category
        rows = [r for r in all_rows if r.get("category") == cat]

        if self._radar_metric == "r_impact":
            rows.sort(key=lambda r: (-abs(r["net_r"]), -r["total"], r["name"].lower()))
        else:
            rows.sort(key=lambda r: (-r["total"], -abs(r["net_r"]), r["name"].lower()))

        radar_rows = rows[:8]
        radar_items: list[tuple[str, float, str]] = []
        for r in radar_rows:
            if self._radar_metric == "r_impact":
                mag = abs(float(r["net_r"]))
                fmt = f"{r['net_r']:+.2f}R" if r["total"] else "0.00R"
            else:
                mag = float(r["total"])
                fmt = f"{r['total']}x"
            radar_items.append((r["name"], mag, fmt))

        tone = "green" if cat == "Strength" else "red"
        empty_msg = (
            "No strength tags logged in this filtered sample yet."
            if cat == "Strength"
            else "No leak tags logged in this filtered sample yet."
        )
        self.radar_widget.set_radar_data(radar_items, tone=tone, empty_msg=empty_msg)

        bold = QFont()
        bold.setWeight(QFont.Weight.DemiBold)
        self.tag_table.setRowCount(len(rows))
        for r_idx, row in enumerate(rows):
            self.tag_table.setRowHeight(r_idx, 36)
            name_item = QTableWidgetItem(row["name"])
            name_item.setForeground(QColor("#30D158") if cat == "Strength" else QColor("#FF6961"))

            cnt_item = QTableWidgetItem(str(row["total"]))
            cnt_item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)

            wr_item = QTableWidgetItem(f"{row['win_rate']:.1f}%" if row["total"] else "—")
            wr_item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)

            avg_r_item = QTableWidgetItem(f"{row['avg_r']:+.2f}R" if row["total"] else "—")
            avg_r_item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            if row["total"]:
                avg_r_item.setForeground(QColor("#30D158") if row["avg_r"] > 0 else (QColor("#FF453A") if row["avg_r"] < 0 else QColor("#C7C7CC")))

            net_r_item = QTableWidgetItem(f"{row['net_r']:+.2f}R" if row["total"] else "—")
            net_r_item.setFont(bold)
            net_r_item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            if row["total"]:
                net_r_item.setForeground(QColor("#30D158") if row["net_r"] > 0 else (QColor("#FF453A") if row["net_r"] < 0 else QColor("#C7C7CC")))

            if hide_cash:
                pnl_item = QTableWidgetItem("••••")
                pnl_item.setForeground(QColor("#6E727D"))
            else:
                pnl_item = QTableWidgetItem(f"{row['net_pnl']:+.2f}" if row["total"] else "—")
                if row["total"]:
                    pnl_item.setForeground(QColor("#30D158") if row["net_pnl"] > 0 else (QColor("#FF453A") if row["net_pnl"] < 0 else QColor("#C7C7CC")))
            pnl_item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)

            for c_idx, it in enumerate((name_item, cnt_item, wr_item, avg_r_item, net_r_item, pnl_item)):
                self.tag_table.setItem(r_idx, c_idx, it)

        self.tag_table.fit_height_to_rows(min_rows=5, max_height=360)

    def _on_pb_row_double_clicked(self, row: int, _col: int):
        item = self.pb_table.item(row, 0)
        if item:
            pb_id = item.data(Qt.ItemDataRole.UserRole)
            if pb_id is not None:
                self.playbook_open_requested.emit(int(pb_id))

    def _on_tag_row_double_clicked(self, row: int, _col: int):
        item = self.tag_table.item(row, 0)
        if item:
            self.tag_filter_requested.emit(item.text())
