from __future__ import annotations

import copy

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

import desk_data

TONE_CHOICES = [
    ("Green", "green", "#248A3D", "#30D158"),
    ("Amber", "amber", "#B26A00", "#FF9F0A"),
    ("Red", "red", "#C9342B", "#FF6961"),
    ("Blue", "blue", "#0A84FF", "#5AC8FA"),
]

GUARDRAIL_CHOICES = [
    ("None", "none"),
    ("Post-Loss Timer (10m Reset)", "post_loss"),
    ("Hard Breach Lockout (10m + Reset Streak)", "hard_breach"),
]

TAG_CAT_CHOICES = [
    ("None", "None"),
    ("Execution Leak (Mistake)", "Mistake"),
    ("Execution Strength", "Strength"),
]

REVIEW_TAG_OPTIONS: dict[str, list[str]] = {
    "entry": ["", "Anticipated", "Textbook", "Late", "Chased"],
    "stop": ["", "Too Tight", "Structural", "Too Wide", "Moved/Ignored"],
    "outcome": ["", "Cut Early", "Target Hit", "Trailed Well", "Held Too Long"],
}


class QuickLogCustomizerDialog(QDialog):
    """Apple-style editor for Quick Log section titles, button labels, colors, guardrails, and auto-tags."""

    config_saved = Signal(dict)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._cfg = copy.deepcopy(desk_data.get_quick_log_config())
        self._sec_idx = 0
        self._opt_idx = -1
        self._loading = False

        self.setWindowTitle("Customize Quick Log")
        self.resize(940, 680)
        self.setMinimumSize(860, 640)
        self.setModal(True)
        self.setStyleSheet("QDialog { background-color: #0E1015; }")

        self._esc = QShortcut(QKeySequence(Qt.Key.Key_Escape), self)
        self._esc.activated.connect(self.reject)

        self._build_ui()
        self._select_section(0)

    def _build_ui(self):
        vl = QVBoxLayout(self)
        vl.setContentsMargins(20, 16, 20, 16)
        vl.setSpacing(12)

        top = QHBoxLayout()
        top.setSpacing(10)
        btn_back = QPushButton("‹ Back")
        btn_back.setObjectName("SecondaryButton")
        btn_back.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_back.setToolTip("Close without saving (Esc)")
        btn_back.clicked.connect(self.reject)

        hdr = QLabel("Customize Quick Log")
        hdr.setStyleSheet("color: #F5F5F7; font-size: 18px; font-weight: 700; background: transparent;")

        btn_reset = QPushButton("Reset Defaults")
        btn_reset.setObjectName("SecondaryButton")
        btn_reset.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_reset.clicked.connect(self._on_reset_defaults)

        top.addWidget(btn_back)
        top.addSpacing(4)
        top.addWidget(hdr, 1)
        top.addWidget(btn_reset)
        vl.addLayout(top)

        sub = QLabel(
            "Rename any section or button, add or remove options, and set which buttons trigger cooldowns or execution tags. "
            "Sections with 4+ options automatically switch to a 2-column grid."
        )
        sub.setWordWrap(True)
        sub.setStyleSheet("color: #8E8E93; font-size: 12px; background: transparent;")
        vl.addWidget(sub)

        sec_bar = QHBoxLayout()
        sec_bar.setSpacing(8)
        self._sec_grp = QButtonGroup(self)
        self._sec_grp.setExclusive(True)
        self._sec_btns: list[QPushButton] = []
        for idx in range(len(self._cfg["sections"])):
            b = QPushButton("")
            b.setCheckable(True)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.setFixedHeight(36)
            b.setStyleSheet(
                "QPushButton { background: rgba(255,255,255,0.05); color: #C7CAD4; border: 1px solid rgba(255,255,255,0.12); "
                "border-radius: 9px; padding: 0px 14px; font-size: 13px; font-weight: 600; }"
                "QPushButton:hover { background: rgba(255,255,255,0.10); color: #FFFFFF; }"
                "QPushButton:checked { background: #0A84FF; color: #FFFFFF; border: 1px solid #5AC8FA; font-weight: 700; }"
            )
            b.clicked.connect(lambda _=False, i=idx: self._select_section(i))
            self._sec_grp.addButton(b)
            self._sec_btns.append(b)
            sec_bar.addWidget(b, 1)
        vl.addLayout(sec_bar)

        sec_card = QFrame()
        sec_card.setObjectName("QuickLogSecMetaCard")
        sec_card.setStyleSheet(
            "QFrame#QuickLogSecMetaCard { background: #161920; border: 1px solid rgba(255,255,255,0.09); border-radius: 12px; }"
        )
        scl = QHBoxLayout(sec_card)
        scl.setContentsMargins(14, 10, 14, 10)
        scl.setSpacing(12)

        l_st = QLabel("SECTION TITLE")
        l_st.setStyleSheet("color: #A1A6B4; font-size: 11px; font-weight: 800; letter-spacing: 0.7px; background: transparent;")
        self.sec_title_edit = QLineEdit()
        self.sec_title_edit.setPlaceholderText("e.g. ENTRY TIMING")
        self.sec_title_edit.textEdited.connect(self._on_section_meta_changed)

        self.sec_enabled_chk = QCheckBox("Show this section in Quick Log")
        self.sec_enabled_chk.setCursor(Qt.CursorShape.PointingHandCursor)
        self.sec_enabled_chk.setStyleSheet("QCheckBox { color: #E5E5EA; font-size: 13px; font-weight: 600; spacing: 8px; background: transparent; }")
        self.sec_enabled_chk.toggled.connect(self._on_section_meta_changed)

        scl.addWidget(l_st)
        scl.addWidget(self.sec_title_edit, 1)
        scl.addWidget(self.sec_enabled_chk)
        vl.addWidget(sec_card)

        split = QHBoxLayout()
        split.setSpacing(14)

        left_col = QVBoxLayout()
        left_col.setSpacing(8)

        lh = QHBoxLayout()
        lh.setSpacing(6)
        opt_lbl = QLabel("OPTIONS IN THIS SECTION")
        opt_lbl.setStyleSheet("color: #A1A6B4; font-size: 11px; font-weight: 800; letter-spacing: 0.8px; background: transparent;")
        btn_add_opt = QPushButton("+ Add Option")
        btn_add_opt.setObjectName("PrimaryButton")
        btn_add_opt.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_add_opt.clicked.connect(self._on_add_option)
        lh.addWidget(opt_lbl, 1)
        lh.addWidget(btn_add_opt)
        left_col.addLayout(lh)

        self.opt_list = QListWidget()
        self.opt_list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.opt_list.setTextElideMode(Qt.TextElideMode.ElideRight)
        self.opt_list.setStyleSheet(
            "QListWidget { background: #141720; border: 1px solid rgba(255,255,255,0.09); border-radius: 12px; padding: 6px; color: #F5F5F7; }"
            "QListWidget::item { padding: 9px 10px; border-bottom: 1px solid rgba(255,255,255,0.06); }"
            "QListWidget::item:selected { background: rgba(10,132,255,0.28); border-radius: 7px; }"
        )
        self.opt_list.currentRowChanged.connect(self._on_option_row_selected)
        left_col.addWidget(self.opt_list, 1)

        order_row = QHBoxLayout()
        order_row.setSpacing(6)
        self.btn_up = QPushButton("Move Up")
        self.btn_up.setObjectName("SecondaryButton")
        self.btn_up.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_up.clicked.connect(lambda: self._move_option(-1))
        self.btn_down = QPushButton("Move Down")
        self.btn_down.setObjectName("SecondaryButton")
        self.btn_down.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_down.clicked.connect(lambda: self._move_option(1))
        self.btn_del_opt = QPushButton("Delete")
        self.btn_del_opt.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_del_opt.setStyleSheet(
            "QPushButton { background: rgba(255,69,58,0.16); color: #FF6961; border: 1px solid rgba(255,69,58,0.40); "
            "border-radius: 8px; padding: 6px 12px; font-size: 12px; font-weight: 700; }"
            "QPushButton:hover { background: rgba(255,69,58,0.30); color: #FFFFFF; }"
        )
        self.btn_del_opt.clicked.connect(self._on_delete_option)
        order_row.addWidget(self.btn_up)
        order_row.addWidget(self.btn_down)
        order_row.addStretch(1)
        order_row.addWidget(self.btn_del_opt)
        left_col.addLayout(order_row)
        split.addLayout(left_col, 46)

        self.ed_card = QFrame()
        self.ed_card.setObjectName("QuickLogOptEditorCard")
        self.ed_card.setStyleSheet(
            "QFrame#QuickLogOptEditorCard { background: #161920; border: 1px solid rgba(255,255,255,0.09); border-radius: 14px; }"
        )
        el = QVBoxLayout(self.ed_card)
        el.setContentsMargins(18, 16, 18, 16)
        el.setSpacing(10)

        ed_hdr = QLabel("OPTION DETAILS")
        ed_hdr.setStyleSheet("color: #64D2FF; font-size: 11px; font-weight: 800; letter-spacing: 0.9px; background: transparent;")
        el.addWidget(ed_hdr)

        el.addWidget(self._field_lbl("BUTTON LABEL"))
        self.opt_label_edit = QLineEdit()
        self.opt_label_edit.setPlaceholderText("e.g. Textbook, Waited for Close, Widened Stop")
        self.opt_label_edit.textEdited.connect(self._on_option_fields_edited)
        el.addWidget(self.opt_label_edit)

        el.addWidget(self._field_lbl("COLOR"))
        tone_row = QHBoxLayout()
        tone_row.setSpacing(6)
        self._tone_grp = QButtonGroup(self)
        self._tone_grp.setExclusive(True)
        self._tone_btns: dict[str, QPushButton] = {}
        for t_lbl, t_key, bg, bd in TONE_CHOICES:
            tb = QPushButton(t_lbl)
            tb.setCheckable(True)
            tb.setCursor(Qt.CursorShape.PointingHandCursor)
            tb.setFixedHeight(34)
            tb.setStyleSheet(
                "QPushButton { background: rgba(255,255,255,0.05); color: #C7CAD4; border: 1px solid rgba(255,255,255,0.12); "
                "border-radius: 8px; font-size: 12px; font-weight: 600; }"
                "QPushButton:hover { background: rgba(255,255,255,0.10); color: #FFFFFF; }"
                f"QPushButton:checked {{ background: {bg}; color: #FFFFFF; border: 1.5px solid {bd}; font-weight: 700; }}"
            )
            tb.clicked.connect(lambda _=False, k=t_key: self._on_option_fields_edited())
            self._tone_grp.addButton(tb)
            self._tone_btns[t_key] = tb
            tone_row.addWidget(tb, 1)
        el.addLayout(tone_row)

        el.addWidget(self._field_lbl("GUARDRAIL RULE (WHEN SELECTED LIVE)"))
        self.guard_combo = QComboBox()
        for g_lbl, g_key in GUARDRAIL_CHOICES:
            self.guard_combo.addItem(g_lbl, g_key)
        self.guard_combo.currentIndexChanged.connect(self._on_option_fields_edited)
        el.addWidget(self.guard_combo)

        tag_row = QHBoxLayout()
        tag_row.setSpacing(8)
        t_left = QVBoxLayout()
        t_left.setSpacing(4)
        t_left.addWidget(self._field_lbl("AUTO-TAG IN REVIEW (OPTIONAL)"))
        self.auto_tag_edit = QLineEdit()
        self.auto_tag_edit.setPlaceholderText("e.g. Chased, Moved Stop")
        self.auto_tag_edit.textEdited.connect(self._on_option_fields_edited)
        t_left.addWidget(self.auto_tag_edit)

        t_right = QVBoxLayout()
        t_right.setSpacing(4)
        t_right.addWidget(self._field_lbl("TAG TYPE"))
        self.tag_cat_combo = QComboBox()
        for c_lbl, c_key in TAG_CAT_CHOICES:
            self.tag_cat_combo.addItem(c_lbl, c_key)
        self.tag_cat_combo.currentIndexChanged.connect(self._on_option_fields_edited)
        t_right.addWidget(self.tag_cat_combo)

        tag_row.addLayout(t_left, 3)
        tag_row.addLayout(t_right, 2)
        el.addLayout(tag_row)

        el.addWidget(self._field_lbl("TRADE REVIEW PILL MAPPING (OPTIONAL)"))
        self.review_tag_combo = QComboBox()
        self.review_tag_combo.currentIndexChanged.connect(self._on_option_fields_edited)
        el.addWidget(self.review_tag_combo)

        el.addStretch(1)
        split.addWidget(self.ed_card, 54)
        vl.addLayout(split, 1)

        bot = QHBoxLayout()
        bot.setSpacing(10)
        self.layout_hint_lbl = QLabel("")
        self.layout_hint_lbl.setStyleSheet("color: #8E8E93; font-size: 12px; background: transparent;")
        btn_cancel = QPushButton("Cancel")
        btn_cancel.setObjectName("SecondaryButton")
        btn_cancel.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_cancel.clicked.connect(self.reject)
        btn_save = QPushButton("Save && Apply")
        btn_save.setObjectName("PrimaryButton")
        btn_save.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_save.clicked.connect(self._on_save_and_close)
        bot.addWidget(self.layout_hint_lbl, 1)
        bot.addWidget(btn_cancel)
        bot.addWidget(btn_save)
        vl.addLayout(bot)

    @staticmethod
    def _field_lbl(text: str) -> QLabel:
        l = QLabel(text)
        l.setStyleSheet("color: #A1A6B4; font-size: 10px; font-weight: 800; letter-spacing: 0.7px; background: transparent;")
        return l

    def _current_section(self) -> dict:
        return self._cfg["sections"][self._sec_idx]

    def _refresh_section_tabs(self):
        for idx, sec in enumerate(self._cfg["sections"]):
            title = (sec.get("title") or f"Section {idx + 1}").strip()
            off = " (Hidden)" if not sec.get("enabled", True) else ""
            self._sec_btns[idx].setText(f"{idx + 1}. {title}{off}".replace("&", "&&"))
            self._sec_btns[idx].setChecked(idx == self._sec_idx)

    def _select_section(self, idx: int):
        self._sec_idx = max(0, min(len(self._cfg["sections"]) - 1, idx))
        sec = self._current_section()
        self._loading = True
        self._refresh_section_tabs()
        self.sec_title_edit.setText(sec.get("title") or "")
        self.sec_enabled_chk.setChecked(bool(sec.get("enabled", True)))

        self.review_tag_combo.clear()
        self.review_tag_combo.addItem("None (leave unmapped)", "")
        for rt in REVIEW_TAG_OPTIONS.get(sec.get("key", ""), []):
            if rt:
                self.review_tag_combo.addItem(rt, rt)
        self._loading = False
        self._reload_option_list(select_row=0)

    def _on_section_meta_changed(self):
        if self._loading:
            return
        sec = self._current_section()
        sec["title"] = self.sec_title_edit.text().strip() or sec["title"]
        sec["enabled"] = self.sec_enabled_chk.isChecked()
        self._refresh_section_tabs()

    def _reload_option_list(self, select_row: int = 0):
        sec = self._current_section()
        opts = sec.get("options") or []
        self._loading = True
        self.opt_list.clear()
        for o in opts:
            g_tag = " [LOCKOUT]" if o.get("guardrail") == "hard_breach" else (" [10m RESET]" if o.get("guardrail") == "post_loss" else "")
            c_tag = (o.get("tone") or "blue").upper()
            it = QListWidgetItem(f"[{c_tag}]  {o.get('label') or 'Untitled'}{g_tag}")
            self.opt_list.addItem(it)
        self._loading = False

        n = len(opts)
        layout_mode = "2-column grid" if n >= 4 else "single horizontal row"
        self.layout_hint_lbl.setText(f"{n} option{'s' if n != 1 else ''} in this section — renders as {layout_mode}.")

        if n > 0:
            row = max(0, min(n - 1, select_row))
            self.opt_list.setCurrentRow(row)
            self._load_option_into_form(row)
        else:
            self._opt_idx = -1
            self.ed_card.setEnabled(False)
            self.btn_up.setEnabled(False)
            self.btn_down.setEnabled(False)
            self.btn_del_opt.setEnabled(False)

    def _on_option_row_selected(self, row: int):
        if self._loading:
            return
        self._load_option_into_form(row)

    def _load_option_into_form(self, row: int):
        opts = self._current_section().get("options") or []
        if not (0 <= row < len(opts)):
            self._opt_idx = -1
            self.ed_card.setEnabled(False)
            return
        self._opt_idx = row
        self.ed_card.setEnabled(True)
        self.btn_up.setEnabled(row > 0)
        self.btn_down.setEnabled(row < len(opts) - 1)
        self.btn_del_opt.setEnabled(True)

        o = opts[row]
        self._loading = True
        self.opt_label_edit.setText(o.get("label") or "")
        tone = o.get("tone") or "blue"
        if tone in self._tone_btns:
            self._tone_btns[tone].setChecked(True)
        gi = self.guard_combo.findData(o.get("guardrail") or "none")
        self.guard_combo.setCurrentIndex(gi if gi >= 0 else 0)
        self.auto_tag_edit.setText(o.get("auto_tag") or "")
        ci = self.tag_cat_combo.findData(o.get("tag_category") or "None")
        self.tag_cat_combo.setCurrentIndex(ci if ci >= 0 else 0)
        ri = self.review_tag_combo.findData(o.get("review_tag") or "")
        self.review_tag_combo.setCurrentIndex(ri if ri >= 0 else 0)
        self._loading = False

    def _on_option_fields_edited(self):
        if self._loading or self._opt_idx < 0:
            return
        opts = self._current_section().get("options") or []
        if not (0 <= self._opt_idx < len(opts)):
            return
        o = opts[self._opt_idx]
        o["label"] = self.opt_label_edit.text().strip()
        for k, btn in self._tone_btns.items():
            if btn.isChecked():
                o["tone"] = k
                break
        o["guardrail"] = str(self.guard_combo.currentData() or "none")
        o["auto_tag"] = self.auto_tag_edit.text().strip()
        o["tag_category"] = str(self.tag_cat_combo.currentData() or "None")
        o["review_tag"] = str(self.review_tag_combo.currentData() or "")

        it = self.opt_list.item(self._opt_idx)
        if it is not None:
            g_tag = " [LOCKOUT]" if o["guardrail"] == "hard_breach" else (" [10m RESET]" if o["guardrail"] == "post_loss" else "")
            it.setText(f"[{o['tone'].upper()}]  {o['label'] or 'Untitled'}{g_tag}")

    def _on_add_option(self):
        opts = self._current_section().setdefault("options", [])
        opts.append({
            "label": "New Option",
            "tone": "blue",
            "guardrail": "none",
            "auto_tag": "",
            "tag_category": "None",
            "review_tag": "",
        })
        self._reload_option_list(select_row=len(opts) - 1)
        self.opt_label_edit.setFocus()
        self.opt_label_edit.selectAll()

    def _move_option(self, delta: int):
        opts = self._current_section().get("options") or []
        i = self._opt_idx
        j = i + delta
        if 0 <= i < len(opts) and 0 <= j < len(opts):
            opts[i], opts[j] = opts[j], opts[i]
            self._reload_option_list(select_row=j)

    def _on_delete_option(self):
        opts = self._current_section().get("options") or []
        if 0 <= self._opt_idx < len(opts):
            opts.pop(self._opt_idx)
            self._reload_option_list(select_row=min(self._opt_idx, len(opts) - 1))

    def _on_reset_defaults(self):
        ans = QMessageBox.question(
            self,
            "Reset Quick Log Defaults",
            "Restore the default Quick Log section titles, buttons, and guardrail rules?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
        )
        if ans == QMessageBox.StandardButton.Yes:
            self._cfg = copy.deepcopy(desk_data.DEFAULT_QUICK_LOG_CONFIG)
            self._select_section(self._sec_idx)

    def _on_save_and_close(self):
        cleaned = desk_data.normalize_quick_log_config(self._cfg)
        if not any(s.get("enabled") and s.get("options") for s in cleaned["sections"]):
            QMessageBox.warning(self, "Empty Quick Log", "Keep at least one visible section with at least one option.")
            return
        saved = desk_data.save_quick_log_config(cleaned)
        self.config_saved.emit(saved)
        self.accept()
