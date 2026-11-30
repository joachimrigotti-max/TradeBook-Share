from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

import database


def clear_layout(layout) -> None:
    while layout.count():
        item = layout.takeAt(0)
        w = item.widget()
        if w is not None:
            w.hide()
            w.setParent(None)
            w.deleteLater()
        elif item.layout() is not None:
            clear_layout(item.layout())


class ConvertToChangelogDialog(QDialog):
    def __init__(self, suggested_version: str, default_note: str, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Convert to Setup Changelog")
        self.resize(520, 220)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 18, 20, 18)
        layout.setSpacing(14)

        form = QFormLayout()
        form.setSpacing(10)

        self.ver_edit = QLineEdit(suggested_version)
        self.ver_edit.setPlaceholderText("e.g. v1.1")
        self.note_edit = QTextEdit()
        self.note_edit.setAcceptRichText(False)
        self.note_edit.setPlainText(default_note)
        self.note_edit.setFixedHeight(88)

        form.addRow("Version Label:", self.ver_edit)
        form.addRow("Rule Update:", self.note_edit)
        layout.addLayout(form)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Cancel | QDialogButtonBox.StandardButton.Save)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def get_values(self) -> tuple[str, str]:
        return self.ver_edit.text().strip(), self.note_edit.toPlainText().strip()


class EvolutionLogCard(QFrame):
    trade_open_requested = Signal(int)
    updated = Signal()

    def __init__(self):
        super().__init__()
        self.playbook_id: int | None = None
        self._expanded = False
        self.setObjectName("Card")

        outer = QVBoxLayout(self)
        outer.setContentsMargins(16, 12, 16, 12)
        outer.setSpacing(10)

        hdr = QHBoxLayout()
        hdr.setSpacing(10)

        self.btn_toggle = QPushButton("▸  Setup Evolution Log & Pending Notes")
        self.btn_toggle.setObjectName("CollapseToggleButton")
        self.btn_toggle.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_toggle.clicked.connect(self._toggle_expanded)
        hdr.addWidget(self.btn_toggle)

        self.pending_badge = QLabel("0 Pending")
        self.pending_badge.setObjectName("StatusWarnPill")
        self.pending_badge.hide()
        hdr.addWidget(self.pending_badge)

        self.count_lbl = QLabel("0 Entries")
        self.count_lbl.setObjectName("CardMeta")
        hdr.addStretch()
        hdr.addWidget(self.count_lbl)
        outer.addLayout(hdr)

        self.body = QWidget()
        self.body.setStyleSheet("background: transparent;")
        bl = QVBoxLayout(self.body)
        bl.setContentsMargins(0, 6, 0, 2)
        bl.setSpacing(12)

        self.pending_hdr = QLabel("PENDING REVIEW NOTES FROM TRADES")
        self.pending_hdr.setStyleSheet(
            "color: #FF9F0A; font-size: 11px; font-weight: 700; letter-spacing: 0.5px; background: transparent;"
        )
        bl.addWidget(self.pending_hdr)

        self.pending_layout = QVBoxLayout()
        self.pending_layout.setSpacing(8)
        bl.addLayout(self.pending_layout)

        div = QFrame()
        div.setObjectName("Divider")
        div.setFrameShape(QFrame.Shape.HLine)
        bl.addWidget(div)

        cl_hdr = QLabel("TIMESTAMPED RULE CHANGELOG")
        cl_hdr.setObjectName("MetricLabel")
        bl.addWidget(cl_hdr)

        add_row = QHBoxLayout()
        add_row.setSpacing(8)
        self.ver_input = QLineEdit()
        self.ver_input.setPlaceholderText("Version (e.g. v1.1)")
        self.ver_input.setFixedWidth(120)

        self.note_input = QLineEdit()
        self.note_input.setPlaceholderText("Log a rule tweak (e.g. Only take 50-78.6% pullbacks aligned with VWAP)...")
        self.note_input.returnPressed.connect(self._add_manual_entry)

        btn_add = QPushButton("+ Add Entry")
        btn_add.setObjectName("SecondaryButton")
        btn_add.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_add.clicked.connect(self._add_manual_entry)

        add_row.addWidget(self.ver_input)
        add_row.addWidget(self.note_input, 1)
        add_row.addWidget(btn_add)
        bl.addLayout(add_row)

        self.changelog_layout = QVBoxLayout()
        self.changelog_layout.setSpacing(6)
        bl.addLayout(self.changelog_layout)

        self.body.hide()
        outer.addWidget(self.body)

    def _set_expanded(self, expanded: bool):
        self._expanded = expanded
        self.body.setVisible(self._expanded)
        arrow = "▾" if self._expanded else "▸"
        self.btn_toggle.setText(f"{arrow}  Setup Evolution Log & Pending Notes")

    def _toggle_expanded(self):
        self._set_expanded(not self._expanded)

    def set_playbook(self, playbook_id: int | None):
        self.playbook_id = playbook_id
        self.refresh(auto_expand_if_pending=True)

    def refresh(self, auto_expand_if_pending: bool = False):
        clear_layout(self.pending_layout)
        clear_layout(self.changelog_layout)

        if self.playbook_id is None:
            return

        pending = database.get_pending_rule_tweak_notes(self.playbook_id, include_subvariants=True)
        entries = database.get_changelog_entries(self.playbook_id)

        if pending:
            self.pending_badge.setText(f"{len(pending)} Pending")
            self.pending_badge.show()
            if auto_expand_if_pending:
                self._set_expanded(True)
        else:
            self.pending_badge.hide()

        self.count_lbl.setText(f"{len(entries)} {'Entry' if len(entries) == 1 else 'Entries'}")
        self.ver_input.setPlaceholderText(f"v1.{len(entries) + 1}")

        if not pending:
            empty_p = QLabel("No pending rule tweak notes from trades.")
            empty_p.setObjectName("CardMeta")
            self.pending_layout.addWidget(empty_p)
        else:
            for item in pending:
                row_card = QFrame()
                row_card.setStyleSheet(
                    "background-color: #141416; border: 1px solid rgba(255, 159, 10, 0.28); border-radius: 10px;"
                )
                rl = QVBoxLayout(row_card)
                rl.setContentsMargins(12, 10, 12, 10)
                rl.setSpacing(6)

                top = QHBoxLayout()
                top.setSpacing(8)
                meta_txt = f"{item['date_time']}  ·  {item['symbol']} {item['direction']} ({item['r_multiple']:+.2f}R)"
                if item.get("playbook_title"):
                    meta_txt += f"  ·  {item['playbook_title']}"
                meta_lbl = QLabel(meta_txt)
                meta_lbl.setStyleSheet("color: #AEAEB2; font-size: 11px; font-weight: 600; background: transparent;")
                top.addWidget(meta_lbl)
                top.addStretch()

                tid = int(item["id"])
                note_txt = item["rule_tweak_note"]

                btn_trade = QPushButton("Open Trade")
                btn_trade.setObjectName("TagChipButton")
                btn_trade.setCursor(Qt.CursorShape.PointingHandCursor)
                btn_trade.clicked.connect(lambda checked=False, trade_id=tid: self.trade_open_requested.emit(trade_id))

                btn_convert = QPushButton("Convert to Changelog")
                btn_convert.setObjectName("TagChipGreen")
                btn_convert.setCursor(Qt.CursorShape.PointingHandCursor)
                btn_convert.clicked.connect(
                    lambda checked=False, trade_id=tid, txt=note_txt: self._convert_note(trade_id, txt)
                )

                btn_dismiss = QPushButton("Mark Reviewed")
                btn_dismiss.setObjectName("SecondaryButton")
                btn_dismiss.setStyleSheet("padding: 3px 9px; font-size: 11px;")
                btn_dismiss.setCursor(Qt.CursorShape.PointingHandCursor)
                btn_dismiss.clicked.connect(lambda checked=False, trade_id=tid: self._mark_reviewed(trade_id))

                top.addWidget(btn_trade)
                top.addWidget(btn_convert)
                top.addWidget(btn_dismiss)
                rl.addLayout(top)

                body_lbl = QLabel(note_txt)
                body_lbl.setWordWrap(True)
                body_lbl.setStyleSheet("color: #F5F5F7; font-size: 13px; background: transparent;")
                rl.addWidget(body_lbl)

                self.pending_layout.addWidget(row_card)

        if not entries:
            empty_c = QLabel("No changelog entries yet. Log rule evolutions here or convert pending trade notes above.")
            empty_c.setObjectName("CardMeta")
            self.changelog_layout.addWidget(empty_c)
        else:
            for ent in entries:
                row = QFrame()
                row.setStyleSheet("background-color: #141416; border: 1px solid #28282C; border-radius: 9px;")
                rl = QHBoxLayout(row)
                rl.setContentsMargins(12, 8, 10, 8)
                rl.setSpacing(10)

                ver = (ent.get("version_label") or "").strip()
                if ver:
                    v_pill = QLabel(ver)
                    v_pill.setObjectName("PillBlue")
                    rl.addWidget(v_pill)

                dt_lbl = QLabel((ent.get("created_at") or "")[:10])
                dt_lbl.setObjectName("CardMeta")
                rl.addWidget(dt_lbl)

                n_lbl = QLabel(ent["note"])
                n_lbl.setWordWrap(True)
                n_lbl.setStyleSheet("color: #F5F5F7; font-size: 13px; background: transparent;")
                rl.addWidget(n_lbl, 1)

                src_tid = ent.get("source_trade_id")
                if src_tid is not None:
                    btn_src = QPushButton("Source Trade")
                    btn_src.setObjectName("TagChipButton")
                    btn_src.setCursor(Qt.CursorShape.PointingHandCursor)
                    btn_src.clicked.connect(
                        lambda checked=False, trade_id=int(src_tid): self.trade_open_requested.emit(trade_id)
                    )
                    rl.addWidget(btn_src)

                eid = int(ent["id"])
                btn_del = QPushButton("×")
                btn_del.setObjectName("DangerIconButton")
                btn_del.setFixedSize(24, 24)
                btn_del.setCursor(Qt.CursorShape.PointingHandCursor)
                btn_del.clicked.connect(lambda checked=False, entry_id=eid: self._delete_entry(entry_id))
                rl.addWidget(btn_del)

                self.changelog_layout.addWidget(row)

    def _add_manual_entry(self):
        if self.playbook_id is None:
            return
        note = self.note_input.text().strip()
        if not note:
            return
        ver = self.ver_input.text().strip()
        database.add_changelog_entry(self.playbook_id, note, version_label=ver)
        self.ver_input.clear()
        self.note_input.clear()
        self.refresh()
        self.updated.emit()

    def _convert_note(self, trade_id: int, note_text: str):
        if self.playbook_id is None:
            return
        entries = database.get_changelog_entries(self.playbook_id)
        suggested_ver = f"v1.{len(entries) + 1}"
        dlg = ConvertToChangelogDialog(suggested_ver, note_text, self)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            ver, final_note = dlg.get_values()
            if final_note:
                database.add_changelog_entry(
                    self.playbook_id,
                    final_note,
                    version_label=ver,
                    source_trade_id=trade_id,
                )
                database.update_rule_tweak_status(trade_id, "Converted")
                self.refresh()
                self.updated.emit()

    def _mark_reviewed(self, trade_id: int):
        database.update_rule_tweak_status(trade_id, "Reviewed")
        self.refresh()
        self.updated.emit()

    def _delete_entry(self, entry_id: int):
        database.delete_changelog_entry(entry_id)
        self.refresh()
        self.updated.emit()
