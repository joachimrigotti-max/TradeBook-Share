from __future__ import annotations

from PySide6.QtCore import Qt, Signal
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
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

import database


class _NoWheelCombo(QComboBox):
    def wheelEvent(self, event):
        event.ignore()


class _InlineTradesTable(QTableWidget):
    def wheelEvent(self, event):
        event.ignore()


class LinkedTradesSection(QFrame):
    trade_open_requested = Signal(int)
    log_trade_requested = Signal(int)

    def __init__(self):
        super().__init__()
        self.playbook_id: int | None = None
        self.setObjectName("Card")

        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 16, 18, 16)
        layout.setSpacing(12)

        hdr = QHBoxLayout()
        hdr.setSpacing(10)

        title_box = QVBoxLayout()
        title_box.setSpacing(2)
        title = QLabel("Linked Journal Trades")
        title.setObjectName("CardTitle")
        sub = QLabel("Double-click any trade to open it in the Journal.")
        sub.setObjectName("CardMeta")
        title_box.addWidget(title)
        title_box.addWidget(sub)

        self.status_combo = _NoWheelCombo()
        self.status_combo.addItems(["Live Only", "Missed", "Sim", "All Statuses"])
        self.status_combo.setMinimumWidth(115)
        self.status_combo.currentIndexChanged.connect(self.refresh)

        self.chk_sub = QCheckBox("Include Sub-Variants")
        self.chk_sub.setChecked(True)
        self.chk_sub.toggled.connect(self.refresh)

        self.btn_log = QPushButton("+ Log Trade")
        self.btn_log.setObjectName("SecondaryButton")
        self.btn_log.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_log.clicked.connect(self._emit_log_trade)

        hdr.addLayout(title_box)
        hdr.addStretch()
        self.status_combo.hide()
        self.chk_sub.hide()
        hdr.addWidget(self.btn_log)
        layout.addLayout(hdr)

        self._kpi_wrap = QFrame()
        self._kpi_wrap.hide()
        kpi_row = QHBoxLayout(self._kpi_wrap)
        self.v_count = self._mini_stat(kpi_row, "TRADES", "0")
        self.v_wr = self._mini_stat(kpi_row, "WIN RATE", "—")
        self.v_r = self._mini_stat(kpi_row, "NET R (AVG)", "—")
        self.v_pnl = self._mini_stat(kpi_row, "NET P&L", "—")
        self.v_pf = self._mini_stat(kpi_row, "PROFIT FACTOR", "—")
        self.v_mfe = self._mini_stat(kpi_row, "AVG MFE (R)", "—")

        self.empty_lbl = QLabel("No trades linked to this setup yet.")
        self.empty_lbl.setObjectName("CardMeta")
        layout.addWidget(self.empty_lbl)

        self.table = _InlineTradesTable(0, 9)
        self.table.setObjectName("BentoTradeTable")
        self.table.setHorizontalHeaderLabels(
            ["Date / Time", "Symbol", "Side", "Status", "Setup", "Setup / Exec", "Rules", "R (MFE)", "Net P&L"]
        )
        self.table.verticalHeader().setVisible(False)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setAlternatingRowColors(False)
        self.table.setShowGrid(False)
        self.table.cellDoubleClicked.connect(self._on_double_click)

        th = self.table.horizontalHeader()
        for c in range(9):
            mode = QHeaderView.ResizeMode.Stretch if c == 4 else QHeaderView.ResizeMode.ResizeToContents
            th.setSectionResizeMode(c, mode)
        layout.addWidget(self.table)

    @staticmethod
    def _mini_stat(parent_layout: QHBoxLayout, label: str, value: str) -> QLabel:
        box = QFrame()
        box.setStyleSheet("background-color: #141416; border: 1px solid #28282C; border-radius: 10px;")
        v = QVBoxLayout(box)
        v.setContentsMargins(11, 8, 11, 8)
        v.setSpacing(2)
        l = QLabel(label)
        l.setObjectName("MetricLabel")
        val = QLabel(value)
        val.setStyleSheet("font-size: 15px; font-weight: 600; color: #F5F5F7; background: transparent;")
        v.addWidget(l)
        v.addWidget(val)
        parent_layout.addWidget(box)
        return val

    @staticmethod
    def _fmt_pf(pf: float | None) -> str:
        if pf is None:
            return "—"
        if pf == float("inf"):
            return "∞"
        return f"{pf:.2f}"

    def sync_filters(self, status_text: str, include_sub: bool):
        self.status_combo.blockSignals(True)
        idx = self.status_combo.findText(status_text)
        if idx >= 0:
            self.status_combo.setCurrentIndex(idx)
        self.status_combo.blockSignals(False)
        self.chk_sub.blockSignals(True)
        self.chk_sub.setChecked(include_sub)
        self.chk_sub.blockSignals(False)

    def set_playbook(self, playbook_id: int | None):
        self.playbook_id = playbook_id
        self.refresh()

    def refresh(self):
        if self.playbook_id is None:
            return
        sub_ids = database.get_descendant_ids(self.playbook_id)
        if sub_ids:
            self.chk_sub.setText(f"Include Sub-Variants ({len(sub_ids)})")
            self.chk_sub.setVisible(False)
        else:
            self.chk_sub.setVisible(False)

        status_map = {
            "Live Only": "Live",
            "Missed": "Missed",
            "Sim": "Sim",
            "All Statuses": "All",
        }
        status_val = status_map.get(self.status_combo.currentText(), "Live")

        include_sub = self.chk_sub.isChecked() if sub_ids else False
        trades = database.get_trades_for_playbook(
            self.playbook_id,
            include_subvariants=include_sub,
            status_filter=status_val,
        )
        stats = database.compute_trade_stats(trades)

        self.v_count.setText(str(stats["total"]))
        self.v_wr.setText(f"{stats['win_rate']:.1f}%" if stats["total"] else "—")

        r_color = "#30D158" if stats["net_r"] >= 0 else "#FF453A"
        self.v_r.setText(f"{stats['net_r']:+.2f}R ({stats['avg_r']:+.2f}R)" if stats["total"] else "—")
        self.v_r.setStyleSheet(
            f"font-size: 15px; font-weight: 600; color: {r_color if stats['total'] else '#8E8E93'}; background: transparent;"
        )

        p_color = "#30D158" if stats["net_pnl"] >= 0 else "#FF453A"
        self.v_pnl.setText(f"{stats['net_pnl']:+.2f}" if stats["total"] else "—")
        self.v_pnl.setStyleSheet(
            f"font-size: 15px; font-weight: 600; color: {p_color if stats['total'] else '#8E8E93'}; background: transparent;"
        )

        pf_str = self._fmt_pf(stats["profit_factor"])
        pf_color = "#8E8E93"
        if stats["profit_factor"] is not None:
            pf_color = "#30D158" if stats["profit_factor"] >= 1.5 else ("#FF9F0A" if stats["profit_factor"] >= 1.0 else "#FF453A")
        self.v_pf.setText(pf_str)
        self.v_pf.setStyleSheet(f"font-size: 15px; font-weight: 600; color: {pf_color}; background: transparent;")

        avg_mfe = stats.get("avg_mfe_r")
        if avg_mfe is not None:
            self.v_mfe.setText(f"{avg_mfe:+.2f}R")
            self.v_mfe.setStyleSheet("font-size: 15px; font-weight: 600; color: #30D158; background: transparent;")
        else:
            self.v_mfe.setText("—")
            self.v_mfe.setStyleSheet("font-size: 15px; font-weight: 600; color: #8E8E93; background: transparent;")

        has_trades = len(trades) > 0
        self.empty_lbl.setVisible(not has_trades)
        if not has_trades:
            self.empty_lbl.setText(
                f"No {status_val.lower()} trades linked to this setup yet."
                if status_val != "All"
                else "No trades linked to this setup yet."
            )
        self.table.setVisible(has_trades)

        self.table.setRowCount(len(trades))
        for idx, t in enumerate(trades):
            self.table.setRowHeight(idx, 40)
            self.table.removeCellWidget(idx, 2)
            dt_item = QTableWidgetItem(t["date_time"])
            dt_item.setData(Qt.ItemDataRole.UserRole, t["id"])

            sym_item = QTableWidgetItem(t["symbol"])
            side_item = QTableWidgetItem("")
            _sb = QWidget()
            _sb.setObjectName("TransparentWrap")
            _sh = QHBoxLayout(_sb)
            _sh.setContentsMargins(6, 4, 6, 4)
            _sl = QLabel("LONG" if t["direction"] == "Long" else "SHORT")
            _sl.setObjectName("MicroBadgeGreen" if t["direction"] == "Long" else "MicroBadgeRed")
            _sh.addWidget(_sl)
            _sh.addStretch()
            self.table.setCellWidget(idx, 2, _sb)

            st = t.get("trade_status") or "Live"
            st_item = QTableWidgetItem(st)
            st_item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            if st == "Missed":
                st_item.setForeground(QColor("#FF9F0A"))
            elif st == "Sim":
                st_item.setForeground(QColor("#BF5AF2"))
            else:
                st_item.setForeground(QColor("#8E8E93"))

            setup_item = QTableWidgetItem(t.get("playbook_title") or "")

            sg = t.get("setup_grade") or "—"
            eg = t.get("execution_grade") or "—"
            grade_item = QTableWidgetItem("—" if (sg == "—" and eg == "—") else f"{sg} / {eg}")
            grade_item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)

            passed, total_rules = database.parse_checklist_score(t.get("checklist_results_json"))
            if total_rules > 0:
                rules_item = QTableWidgetItem(f"{passed}/{total_rules}")
                rules_item.setForeground(
                    QColor("#30D158") if passed == total_rules else (QColor("#FF453A") if passed == 0 else QColor("#FF9F0A"))
                )
            else:
                rules_item = QTableWidgetItem("—")
                rules_item.setForeground(QColor("#636366"))
            rules_item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)

            r_val = t["r_multiple"]
            mfe_r = t.get("mfe_r")
            r_str = f"{r_val:+.2f}R ({mfe_r:+.1f}R)" if mfe_r is not None else f"{r_val:+.2f}R"
            r_item = QTableWidgetItem(r_str)
            r_item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            r_item.setForeground(
                QColor("#30D158") if r_val > 0 else (QColor("#FF453A") if r_val < 0 else QColor("#C7C7CC"))
            )

            pnl_val = t["net_pnl"]
            pnl_item = QTableWidgetItem(f"{pnl_val:+.2f}")
            pnl_item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            if st != "Live":
                pnl_item.setForeground(QColor("#8E8E93"))
            else:
                pnl_item.setForeground(
                    QColor("#30D158") if pnl_val > 0 else (QColor("#FF453A") if pnl_val < 0 else QColor("#C7C7CC"))
                )

            for c, it in enumerate((dt_item, sym_item, side_item, st_item, setup_item, grade_item, rules_item, r_item, pnl_item)):
                self.table.setItem(idx, c, it)

        if has_trades:
            header_h = self.table.horizontalHeader().height() or 34
            target_h = min(320, header_h + len(trades) * 36 + 10)
            self.table.setFixedHeight(target_h)

    def _on_double_click(self, row: int, _col: int):
        item = self.table.item(row, 0)
        if item:
            self.trade_open_requested.emit(int(item.data(Qt.ItemDataRole.UserRole)))

    def _emit_log_trade(self):
        if self.playbook_id is not None:
            self.log_trade_requested.emit(self.playbook_id)
