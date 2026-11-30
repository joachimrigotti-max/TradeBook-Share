from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QAction, QColor, QFont
from PySide6.QtWidgets import (
    QAbstractItemView,
    QDialog,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMenu,
    QMessageBox,
    QPushButton,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

import database
from playbook_cards import NoWheelComboBox
from ui_widgets import CenteredMaxWidthWidget
from trade_editor import TradeEditorDialog, build_hierarchical_playbooks
from trade_inspector import TradeInspectorPanel

_build_hierarchical_playbooks = build_hierarchical_playbooks


class JournalView(QWidget):
    data_changed = Signal()
    playbook_open_requested = Signal(int)
    quick_log_requested = Signal()

    def __init__(self):
        super().__init__()
        self._selected_trade_id: int | None = None
        self._build_ui()
        self.sync_hide_dollars_button()
        self.refresh_all()

    def _build_ui(self):
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        inner = QWidget()
        inner.setObjectName('TransparentWrap')
        layout = QVBoxLayout(inner)
        layout.setContentsMargins(28, 20, 28, 24)
        layout.setSpacing(12)
        outer.addWidget(CenteredMaxWidthWidget(inner, max_width=1760))

        # ── 1. TOP HEADER ROW ────────────────────────────────────────────────
        top_hdr = QHBoxLayout()
        top_hdr.setSpacing(8)

        t_lbl = QLabel("Trading Journal")
        t_lbl.setObjectName("BentoHeroTitle")
        top_hdr.addWidget(t_lbl)
        top_hdr.addSpacing(8)

        self.btn_review_queue = QPushButton("Needs Review (0)")
        self.btn_review_queue.setObjectName("NeedsReviewPillBtn")
        self.btn_review_queue.setToolTip("Step through all Quick-Punched draft trades to add prices, MFE/MAE & screenshots")
        self.btn_review_queue.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_review_queue.clicked.connect(self.launch_review_queue)
        self.btn_review_queue.hide()
        top_hdr.addWidget(self.btn_review_queue)

        self.streak_pill = QLabel("Stop Streak: 0")
        self.streak_pill.setObjectName("InspectorPillGreen")
        self.streak_pill.setToolTip("Consecutive Live trades without Moving Stop, Adding to Loser, or Freezing on Exit")
        top_hdr.addWidget(self.streak_pill)

        top_hdr.addStretch()

        self.btn_hide_dollars = QPushButton("Hide $ (R-Only)")
        self.btn_hide_dollars.setObjectName("SubVariantTogglePill")
        self.btn_hide_dollars.setCheckable(True)
        self.btn_hide_dollars.setToolTip("Mask all dollar P&L values so you review purely in R-multiples")
        self.btn_hide_dollars.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_hide_dollars.toggled.connect(self._on_hide_dollars_toggled)
        top_hdr.addWidget(self.btn_hide_dollars)


        btn_log = QPushButton("+ Log Trade")
        btn_log.setObjectName("PrimaryButton")
        btn_log.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_log.clicked.connect(lambda: self.open_trade_editor(None))
        top_hdr.addWidget(btn_log)
        layout.addLayout(top_hdr)

        # ── 2. INLINE FILTER BAR ─────────────────────────────────────────────
        filter_row = QHBoxLayout()
        filter_row.setSpacing(8)

        self.search_input = QLineEdit()
        self.search_input.setObjectName("TreeSearchInput")
        self.search_input.setPlaceholderText("Search symbol or takeaway...")
        self.search_input.setMinimumWidth(180)
        self.search_input.setMaximumWidth(280)
        self.search_input.textChanged.connect(self.reload_table)
        filter_row.addWidget(self.search_input)

        self.filter_status = NoWheelComboBox()
        self.filter_status.setObjectName("HeaderFilterCombo")
        self.filter_status.addItems(["All Statuses", "Needs Review", "Live Only", "Missed", "Sim"])
        self.filter_status.currentIndexChanged.connect(self.reload_table)
        filter_row.addWidget(self.filter_status)

        self.filter_pb = NoWheelComboBox()
        self.filter_pb.setObjectName("HeaderFilterCombo")
        self.filter_pb.setMinimumWidth(155)
        self.filter_pb.currentIndexChanged.connect(self.reload_table)
        filter_row.addWidget(self.filter_pb)

        self.filter_grade = NoWheelComboBox()
        self.filter_grade.setObjectName("HeaderFilterCombo")
        self.filter_grade.addItems(["All Grades", "A+", "A", "B", "C", "F"])
        self.filter_grade.currentIndexChanged.connect(self.reload_table)
        filter_row.addWidget(self.filter_grade)

        self.filter_regime = NoWheelComboBox()
        self.filter_regime.setObjectName("HeaderFilterCombo")
        self.filter_regime.addItems(["All Regimes"] + database.EXECUTION_PILL_OPTIONS["market_regime"])
        self.filter_regime.currentIndexChanged.connect(self.reload_table)
        filter_row.addWidget(self.filter_regime)

        self.filter_tag = NoWheelComboBox()
        self.filter_tag.setObjectName("HeaderFilterCombo")
        self.filter_tag.setMinimumWidth(130)
        self.filter_tag.currentIndexChanged.connect(self.reload_table)
        filter_row.addWidget(self.filter_tag)

        filter_row.addStretch()
        layout.addLayout(filter_row)

        # ── 3. 6 COMPACT BENTO KPI TILES ─────────────────────────────────────
        kpi_row = QHBoxLayout()
        kpi_row.setSpacing(10)
        self.lbl_pnl_t, self.val_pnl, self.sub_pnl = self._kpi_tile(kpi_row, "Net P&L:", "0.00", "Live executions")
        self.lbl_r_t, self.val_r, self.sub_r = self._kpi_tile(kpi_row, "Total R:", "+0.00R", "Avg +0.00R")
        self.lbl_wr_t, self.val_wr, self.sub_wr = self._kpi_tile(kpi_row, "Win Rate:", "—", "0W · 0L")
        self.lbl_pf_t, self.val_pf, self.sub_pf = self._kpi_tile(kpi_row, "Profit Factor:", "—", "Gross R W/L")
        self.lbl_mfe_t, self.val_mfe, self.sub_mfe = self._kpi_tile(kpi_row, "Avg MFE R:", "—", "Max potential")
        self.lbl_cnt_t, self.val_cnt, self.sub_cnt = self._kpi_tile(kpi_row, "Trades:", "0", "Live only")
        layout.addLayout(kpi_row)

        # ── 4. 65% / 35% MASTER-DETAIL SPLIT ─────────────────────────────────
        splitter = QSplitter(Qt.Orientation.Horizontal)
        splitter.setHandleWidth(10)
        splitter.setStyleSheet("QSplitter::handle { background: transparent; }")

        table_card = QFrame()
        table_card.setObjectName("BentoCard")
        tc_l = QVBoxLayout(table_card)
        tc_l.setContentsMargins(10, 10, 10, 10)
        tc_l.setSpacing(0)

        self.table = QTableWidget(0, 9)
        self.table.setObjectName("BentoTradeTable")
        self.table.setHorizontalHeaderLabels(
            ["Date / Time", "Symbol", "Side", "Setup", "Grade", "Rules", "R-Mult", "Net P&L", "Regime"]
        )
        self.table.verticalHeader().setVisible(False)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setAlternatingRowColors(False)
        self.table.setShowGrid(False)
        self.table.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.table.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.table.customContextMenuRequested.connect(self._show_table_menu)
        self.table.itemSelectionChanged.connect(self._on_selection_changed)
        self.table.cellDoubleClicked.connect(self._on_row_double_clicked)

        header = self.table.horizontalHeader()
        col_widths = {0: 162, 1: 72, 2: 88, 4: 84, 5: 72, 6: 86, 7: 112, 8: 84}
        for col in range(9):
            if col == 3:
                header.setSectionResizeMode(col, QHeaderView.ResizeMode.Stretch)
            else:
                header.setSectionResizeMode(col, QHeaderView.ResizeMode.Interactive)
                self.table.setColumnWidth(col, col_widths[col])
        header.setMinimumSectionSize(56)

        tc_l.addWidget(self.table, 1)
        splitter.addWidget(table_card)

        self.inspector = TradeInspectorPanel()
        self.inspector.edit_requested.connect(self.open_trade_editor)
        self.inspector.playbook_open_requested.connect(self.playbook_open_requested.emit)
        splitter.addWidget(self.inspector)

        splitter.setStretchFactor(0, 65)
        splitter.setStretchFactor(1, 35)
        splitter.setSizes([860, 460])
        layout.addWidget(splitter, 1)

    @staticmethod
    def _kpi_tile(parent_layout: QHBoxLayout, label: str, value: str, sub: str) -> tuple[QLabel, QLabel, QLabel]:
        card = QFrame()
        card.setObjectName("HeroKpiCard")
        v = QVBoxLayout(card)
        v.setContentsMargins(14, 10, 14, 10)
        v.setSpacing(2)

        lbl = QLabel(label)
        lbl.setStyleSheet("color: #8E929D; font-size: 11px; font-weight: 500; background: transparent;")
        val = QLabel(value)
        val.setStyleSheet("color: #F5F5F7; font-size: 20px; font-weight: 700; background: transparent;")
        sub_l = QLabel(sub)
        sub_l.setStyleSheet("color: #6E727D; font-size: 11px; background: transparent;")

        v.addWidget(lbl)
        v.addWidget(val)
        v.addWidget(sub_l)
        parent_layout.addWidget(card, 1)
        return lbl, val, sub_l

    @staticmethod
    def _make_badge_cell(text: str, obj_name: str, align_left: bool = False) -> QWidget:
        box = QWidget()
        box.setStyleSheet("background: transparent;")
        h = QHBoxLayout(box)
        h.setContentsMargins(6, 4, 6, 4)
        h.setSpacing(4)
        if not align_left:
            h.addStretch()
        lbl = QLabel(text)
        lbl.setObjectName(obj_name)
        h.addWidget(lbl)
        h.addStretch()
        return box

    def sync_hide_dollars_button(self):
        hide = database.get_setting("hide_dollars", "0") == "1"
        self.btn_hide_dollars.blockSignals(True)
        self.btn_hide_dollars.setChecked(hide)
        self.btn_hide_dollars.setText("R-Only Active" if hide else "Hide $ (R-Only)")
        self.btn_hide_dollars.blockSignals(False)

    def _on_hide_dollars_toggled(self, checked: bool):
        database.set_setting("hide_dollars", "1" if checked else "0")
        self.btn_hide_dollars.setText("R-Only Active" if checked else "Hide $ (R-Only)")
        self.reload_table()

    def _refresh_queue_and_streak_badges(self):
        pending_ids = database.get_pending_review_trade_ids()
        if pending_ids:
            self.btn_review_queue.setText(f"Needs Review ({len(pending_ids)})")
            self.btn_review_queue.show()
        else:
            self.btn_review_queue.hide()

        streak = database.get_stop_integrity_streak()
        self.streak_pill.setText(f"Stop Streak: {streak}")
        tone = "InspectorPillGreen" if streak >= 3 else ("InspectorPillNeutral" if streak > 0 else "InspectorPillRed")
        if self.streak_pill.objectName() != tone:
            self.streak_pill.setObjectName(tone)
            self.streak_pill.style().unpolish(self.streak_pill)
            self.streak_pill.style().polish(self.streak_pill)

    def launch_review_queue(self):
        pending_ids = database.get_pending_review_trade_ids()
        if not pending_ids:
            QMessageBox.information(self, "All Caught Up", "No Quick-Punched trades waiting for end-of-day review.")
            return

        total = len(pending_ids)
        for idx, tid in enumerate(pending_ids, 1):
            dlg = TradeEditorDialog(trade_id=tid, queue_position=(idx, total), parent=self)
            res = dlg.exec()
            self.refresh_all()
            self.data_changed.emit()
            if res != QDialog.DialogCode.Accepted:
                break

    def refresh_all(self):
        self.sync_hide_dollars_button()
        self._refresh_filter_dropdowns()
        self._refresh_queue_and_streak_badges()
        self.reload_table()

    def _refresh_filter_dropdowns(self):
        prev_pb = self.filter_pb.currentData()
        prev_tag = self.filter_tag.currentData()

        self.filter_pb.blockSignals(True)
        self.filter_pb.clear()
        self.filter_pb.addItem("All Setups", "All")
        self.filter_pb.addItem("Off-Playbook", "Off-Playbook")
        for pb_id, label in build_hierarchical_playbooks():
            self.filter_pb.addItem(label, str(pb_id))
        idx = self.filter_pb.findData(prev_pb)
        self.filter_pb.setCurrentIndex(idx if idx >= 0 else 0)
        self.filter_pb.blockSignals(False)

        self.filter_tag.blockSignals(True)
        self.filter_tag.clear()
        self.filter_tag.addItem("All Tags", "All")
        for tg in database.get_all_tags():
            self.filter_tag.addItem(tg["name"], tg["name"])
        idx_t = self.filter_tag.findData(prev_tag)
        self.filter_tag.setCurrentIndex(idx_t if idx_t >= 0 else 0)
        self.filter_tag.blockSignals(False)

    def reload_table(self):
        self._refresh_queue_and_streak_badges()
        hide_cash = self.btn_hide_dollars.isChecked()

        status_choice = self.filter_status.currentText()
        only_pending = status_choice == "Needs Review"
        status_map = {
            "All Statuses": "All",
            "Needs Review": "All",
            "Live Only": "Live",
            "Missed": "Missed",
            "Sim": "Sim",
        }
        status_val = status_map.get(status_choice, "All")
        regime_val = self.filter_regime.currentText()
        if regime_val == "All Regimes":
            regime_val = "All"
        grade_val = self.filter_grade.currentText()
        if grade_val == "All Grades":
            grade_val = "All"

        trades = database.get_trades(
            symbol_query=self.search_input.text(),
            direction="All",
            playbook_filter=self.filter_pb.currentData() or "All",
            tag_filter=self.filter_tag.currentData() or "All",
            outcome="All",
            status_filter=status_val,
            regime_filter=regime_val,
            grade_filter=grade_val,
        )
        if only_pending:
            trades = [t for t in trades if (t.get("review_status") or "Completed") == "Pending Review"]

        if status_val in ("Missed", "Sim"):
            kpi_trades = trades
            self.lbl_cnt_t.setText(f"{status_val} Trades:")
            self.sub_cnt.setText("Hypothetical sample")
            self.sub_pnl.setText("Not counted in Live")
        else:
            kpi_trades = [t for t in trades if (t.get("trade_status") or "Live") == "Live"]
            excluded = len(trades) - len(kpi_trades)
            self.lbl_cnt_t.setText("Trades:")
            self.sub_cnt.setText(f"+{excluded} Missed/Sim excl." if excluded else "Live executions")
            self.sub_pnl.setText("Hidden (R-Only mode)" if hide_cash else "Realized Live P&L")

        stats = database.compute_trade_stats(kpi_trades)

        if hide_cash:
            self.val_pnl.setText("••••")
            self.val_pnl.setStyleSheet("color: #7D818C; font-size: 20px; font-weight: 700; background: transparent;")
        else:
            pnl_col = "#30D158" if stats["net_pnl"] > 0 else ("#FF453A" if stats["net_pnl"] < 0 else "#F5F5F7")
            self.val_pnl.setText(f"{stats['net_pnl']:+.2f}")
            self.val_pnl.setStyleSheet(f"color: {pnl_col}; font-size: 20px; font-weight: 700; background: transparent;")

        r_col = "#30D158" if stats["net_r"] > 0 else ("#FF453A" if stats["net_r"] < 0 else "#F5F5F7")
        self.val_r.setText(f"{stats['net_r']:+.2f}R")
        self.val_r.setStyleSheet(f"color: {r_col}; font-size: 20px; font-weight: 700; background: transparent;")
        self.sub_r.setText(f"Avg {stats['avg_r']:+.2f}R / trade" if stats["total"] else "Avg +0.00R")

        self.val_wr.setText(f"{stats['win_rate']:.1f}%" if stats["total"] else "—")
        self.sub_wr.setText(f"{stats['wins']}W · {stats['losses']}L")

        pf = stats["profit_factor"]
        self.val_pf.setText("—" if pf is None else ("∞" if pf == float("inf") else f"{pf:.2f}"))

        mfe = stats.get("avg_mfe_r")
        if mfe is not None:
            self.val_mfe.setText(f"{mfe:+.2f}R")
            self.val_mfe.setStyleSheet("color: #30D158; font-size: 20px; font-weight: 700; background: transparent;")
            mae = stats.get("avg_mae_r")
            self.sub_mfe.setText(f"Avg MAE {mae:+.2f}R" if mae is not None else "Max potential")
        else:
            self.val_mfe.setText("—")
            self.val_mfe.setStyleSheet("color: #F5F5F7; font-size: 20px; font-weight: 700; background: transparent;")
            self.sub_mfe.setText("No excursion data")

        self.val_cnt.setText(str(stats["total"]))

        bold_font = QFont()
        bold_font.setWeight(QFont.Weight.DemiBold)

        self.table.setUpdatesEnabled(False)
        self.table.blockSignals(True)
        self.table.setRowCount(len(trades))
        selected_row_to_restore = -1

        for row_idx, t in enumerate(trades):
            self.table.setRowHeight(row_idx, 42)
            for col_c in (2, 3, 4, 5):
                self.table.removeCellWidget(row_idx, col_c)

            tid = int(t["id"])
            if tid == self._selected_trade_id:
                selected_row_to_restore = row_idx

            st = t.get("trade_status") or "Live"
            rev = t.get("review_status") or "Completed"
            tip = (t.get("key_takeaway") or t.get("notes") or "").strip()

            dt_prefix = "● " if rev == "Pending Review" else ("◌ " if st != "Live" else "")
            dt_item = QTableWidgetItem(f"{dt_prefix}{t['date_time']}")
            dt_item.setData(Qt.ItemDataRole.UserRole, tid)
            if rev == "Pending Review":
                dt_item.setForeground(QColor("#FFB340"))
            elif st == "Missed":
                dt_item.setForeground(QColor("#FF9F0A"))
            elif st == "Sim":
                dt_item.setForeground(QColor("#BF5AF2"))
            else:
                dt_item.setForeground(QColor("#B4B8C4"))

            sym_item = QTableWidgetItem(t["symbol"])
            sym_item.setFont(bold_font)
            sym_item.setForeground(QColor("#F5F5F7"))

            side_placeholder = QTableWidgetItem("")
            is_long = t["direction"] == "Long"
            self.table.setCellWidget(
                row_idx,
                2,
                self._make_badge_cell("LONG" if is_long else "SHORT", "MicroBadgeGreen" if is_long else "MicroBadgeRed"),
            )

            pb_placeholder = QTableWidgetItem("")
            pb_label = t.get("playbook_title") or "Off-Playbook"
            if t.get("playbook_id") is not None:
                cell_box = QWidget()
                cell_box.setStyleSheet("background: transparent;")
                cl = QHBoxLayout(cell_box)
                cl.setContentsMargins(6, 4, 6, 4)
                btn_pb = QPushButton(pb_label)
                btn_pb.setObjectName("PlaybookLinkPill")
                btn_pb.setToolTip("Jump to Playbook Setup")
                btn_pb.setCursor(Qt.CursorShape.PointingHandCursor)
                pid_val = int(t["playbook_id"])
                btn_pb.clicked.connect(lambda checked=False, pid=pid_val: self.playbook_open_requested.emit(pid))
                cl.addWidget(btn_pb)
                cl.addStretch()
                self.table.setCellWidget(row_idx, 3, cell_box)
            else:
                pb_placeholder.setText("Off-Playbook")
                pb_placeholder.setForeground(QColor("#6E727D"))

            grade_placeholder = QTableWidgetItem("")
            sg = t.get("setup_grade") or ""
            eg = t.get("execution_grade") or ""
            if sg or eg:
                self.table.setCellWidget(
                    row_idx,
                    4,
                    self._make_badge_cell(f"{sg or '—'} / {eg or '—'}", "MicroBadgeNeutral"),
                )
            else:
                grade_placeholder.setText("—")
                grade_placeholder.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                grade_placeholder.setForeground(QColor("#5C606B"))

            rules_placeholder = QTableWidgetItem("")
            passed, total_rules = database.parse_checklist_score(t.get("checklist_results_json"))
            if total_rules > 0:
                r_badge_name = (
                    "MicroBadgeGreen"
                    if passed == total_rules
                    else ("MicroBadgeRed" if passed == 0 else "MicroBadgeAmber")
                )
                self.table.setCellWidget(row_idx, 5, self._make_badge_cell(f"{passed}/{total_rules}", r_badge_name))
            else:
                rules_placeholder.setText("—")
                rules_placeholder.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                rules_placeholder.setForeground(QColor("#5C606B"))

            r_val = float(t.get("r_multiple") or 0.0)
            r_item = QTableWidgetItem(f"{r_val:+.2f}R")
            r_item.setFont(bold_font)
            r_item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            r_item.setForeground(QColor("#30D158") if r_val > 0 else (QColor("#FF453A") if r_val < 0 else QColor("#B4B8C4")))

            pnl_val = float(t.get("net_pnl") or 0.0)
            if hide_cash:
                pnl_item = QTableWidgetItem("••••")
                pnl_item.setForeground(QColor("#6E727D"))
            else:
                pnl_item = QTableWidgetItem(f"{pnl_val:+.2f}")
                pnl_item.setFont(bold_font)
                if st != "Live":
                    pnl_item.setForeground(QColor("#7D818C"))
                else:
                    pnl_item.setForeground(QColor("#30D158") if pnl_val > 0 else (QColor("#FF453A") if pnl_val < 0 else QColor("#B4B8C4")))
            pnl_item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)

            reg = t.get("market_regime") or "—"
            reg_item = QTableWidgetItem(reg)
            reg_item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            reg_item.setForeground(QColor("#9CA0AB") if reg != "—" else QColor("#5C606B"))

            for col_i, it in enumerate((dt_item, sym_item, side_placeholder, pb_placeholder, grade_placeholder, rules_placeholder, r_item, pnl_item, reg_item)):
                if tip:
                    it.setToolTip(tip)
                self.table.setItem(row_idx, col_i, it)

        self.table.blockSignals(False)
        self.table.setUpdatesEnabled(True)

        self.inspector.set_filtered_trade_ids([int(t['id']) for t in trades])
        if trades:
            target_row = selected_row_to_restore if selected_row_to_restore >= 0 else 0
            self.table.selectRow(target_row)
            self._preview_row(target_row, force=True)
        else:
            self._selected_trade_id = None
            self.inspector.clear_trade()

    def _preview_row(self, row: int, force: bool = False):
        if row < 0 or row >= self.table.rowCount():
            self._selected_trade_id = None
            self.inspector.clear_trade()
            return
        item = self.table.item(row, 0)
        if item:
            tid = int(item.data(Qt.ItemDataRole.UserRole))
            self._selected_trade_id = tid
            self.inspector.set_trade(tid, force=force)

    def _on_selection_changed(self):
        row = self.table.currentRow()
        if row >= 0:
            self._preview_row(row)

    def _on_row_double_clicked(self, row: int, _col: int):
        item = self.table.item(row, 0)
        if item:
            trade_id = int(item.data(Qt.ItemDataRole.UserRole))
            self.open_trade_editor(trade_id)

    def _show_table_menu(self, pos):
        row = self.table.rowAt(pos.y())
        if row < 0:
            return
        trade_id = int(self.table.item(row, 0).data(Qt.ItemDataRole.UserRole))
        menu = QMenu(self)
        act_edit = QAction("Review / Edit Trade", self)
        act_edit.triggered.connect(lambda: self.open_trade_editor(trade_id))
        menu.addAction(act_edit)
        trade_rec = database.get_trade(trade_id)
        if trade_rec and trade_rec.get("playbook_id") is not None:
            pid = int(trade_rec["playbook_id"])
            act_pb = QAction("Open Setup in Playbook", self)
            act_pb.triggered.connect(lambda: self.playbook_open_requested.emit(pid))
            menu.addAction(act_pb)
        act_del = QAction("Delete Trade", self)
        act_del.triggered.connect(lambda: self._confirm_delete(trade_id))
        menu.addSeparator()
        menu.addAction(act_del)
        menu.exec(self.table.viewport().mapToGlobal(pos))

    def _confirm_delete(self, trade_id: int):
        reply = QMessageBox.question(
            self,
            "Delete Trade",
            "Permanently delete this trade and its screenshots?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if reply == QMessageBox.StandardButton.Yes:
            database.delete_trade(trade_id)
            if self._selected_trade_id == trade_id:
                self._selected_trade_id = None
            self.refresh_all()
            self.data_changed.emit()

    def open_trade_editor(self, trade_id: int | None, default_playbook_id: int | None = None):
        dlg = TradeEditorDialog(trade_id=trade_id, default_playbook_id=default_playbook_id, parent=self)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            self.refresh_all()
            self.data_changed.emit()

    def filter_by_tag(self, tag_name: str):
        self._refresh_filter_dropdowns()
        for w in (self.search_input, self.filter_status, self.filter_pb, self.filter_grade, self.filter_regime, self.filter_tag):
            w.blockSignals(True)
        self.search_input.clear()
        self.filter_status.setCurrentIndex(0)
        self.filter_pb.setCurrentIndex(0)
        self.filter_grade.setCurrentIndex(0)
        self.filter_regime.setCurrentIndex(0)
        idx = self.filter_tag.findData(tag_name)
        self.filter_tag.setCurrentIndex(idx if idx >= 0 else 0)
        for w in (self.search_input, self.filter_status, self.filter_pb, self.filter_grade, self.filter_regime, self.filter_tag):
            w.blockSignals(False)
        self.reload_table()
