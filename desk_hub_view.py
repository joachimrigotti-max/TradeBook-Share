from __future__ import annotations

from PySide6.QtCore import QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QKeySequence, QShortcut, QColor, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import (
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

import database
import desk_data
from blueprint_card import load_lossless_pixmap
from evolution_widget import clear_layout
from setup_schematics import SchematicBuilderDialog, SetupSchematicCanvas, classify_setup_direction
from ui_widgets import FlowLayout
from live_session import (ENTRY_TIMING_OPTIONS, ENTRY_TIMING_TONES, HOLD_OUTCOME_OPTIONS, HOLD_OUTCOME_TONES, STOP_INTEGRITY_OPTIONS, STOP_INTEGRITY_TONES, GridPillSelector, TiltInterceptorDialog)
from playbook_cards import NoWheelComboBox
from trade_editor import DEFAULT_INSTRUMENTS
from ui_widgets import PillSelectorRow



def _esc_amp(text: str) -> str:
    return (text or "").replace("&", "&&")


class _LosslessChartCanvas(QWidget):
    def __init__(self, corner_radius: float = 10.0, parent=None):
        super().__init__(parent)
        self._pixmap: QPixmap | None = None
        self._radius = corner_radius
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent, False)

    def set_image_rel_path(self, rel_path: str):
        self._pixmap = None
        if rel_path:
            try:
                fp = database.resolve_image_path(rel_path)
                pix = load_lossless_pixmap(fp)
                if pix is not None and not pix.isNull():
                    self._pixmap = pix
            except Exception:
                self._pixmap = None
        self.update()

    def has_pixmap(self) -> bool:
        return self._pixmap is not None and not self._pixmap.isNull()

    def paintEvent(self, _event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)

        rect = QRectF(0.5, 0.5, max(1.0, self.width() - 1.0), max(1.0, self.height() - 1.0))
        clip = QPainterPath()
        clip.addRoundedRect(rect, self._radius, self._radius)
        p.save()
        p.setClipPath(clip)
        p.fillRect(rect, QColor("#090B0F"))

        if self._pixmap is not None and not self._pixmap.isNull():
            pw, ph = float(self._pixmap.width()), float(self._pixmap.height())
            if pw > 0.0 and ph > 0.0:
                avail_w = max(1.0, rect.width() - 4.0)
                avail_h = max(1.0, rect.height() - 4.0)
                scale = min(avail_w / pw, avail_h / ph)
                dw, dh = pw * scale, ph * scale
                dx = rect.left() + (rect.width() - dw) / 2.0
                dy = rect.top() + (rect.height() - dh) / 2.0
                p.drawPixmap(QRectF(dx, dy, dw, dh), self._pixmap, QRectF(0.0, 0.0, pw, ph))

        p.restore()
        p.setPen(QPen(QColor(255, 255, 255, 20), 1.0))
        p.drawPath(clip)
        p.end()


class QuoteVaultDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Quotes & Triggers")
        self.resize(840, 540)
        self.setModal(True)
        self.setStyleSheet("QDialog { background-color: #0E1015; }")
        self._editing_id: int | None = None

        vl = QVBoxLayout(self)
        vl.setContentsMargins(20, 18, 20, 18)
        vl.setSpacing(12)

        top = QHBoxLayout()
        top.setSpacing(12)
        hdr = QLabel("Custom Quotes & Triggers")
        hdr.setStyleSheet("color: #F5F5F7; font-size: 18px; font-weight: 700; background: transparent;")
        top.addWidget(hdr, 1)

        self.chk_show_quotes = QCheckBox("Show Quotes on Desk Hub")
        self.chk_show_quotes.setCursor(Qt.CursorShape.PointingHandCursor)
        self.chk_show_quotes.setChecked(database.get_setting("desk_quotes_enabled", "1") == "1")
        self.chk_show_quotes.setStyleSheet("QCheckBox { color: #E5E5EA; font-size: 13px; font-weight: 600; spacing: 7px; background: transparent; }")
        self.chk_show_quotes.toggled.connect(lambda v: database.set_setting("desk_quotes_enabled", "1" if v else "0"))
        top.addWidget(self.chk_show_quotes)

        rot_lbl = QLabel("Auto-Rotate:")
        rot_lbl.setStyleSheet("color: #8E8E93; font-size: 12px; font-weight: 600; background: transparent;")
        self.rot_combo = NoWheelComboBox()
        self.rot_combo.setFixedWidth(148)
        for lbl, mins in (("Manual Only", "0"), ("Every 5 min", "5"), ("Every 15 min", "15"), ("Every 30 min", "30")):
            self.rot_combo.addItem(lbl, mins)
        ri = self.rot_combo.findData(database.get_setting("desk_quotes_rotate_mins", "0"))
        if ri >= 0:
            self.rot_combo.setCurrentIndex(ri)
        self.rot_combo.currentIndexChanged.connect(lambda: database.set_setting("desk_quotes_rotate_mins", str(self.rot_combo.currentData() or "0")))
        top.addWidget(rot_lbl)
        top.addWidget(self.rot_combo)
        vl.addLayout(top)

        split = QHBoxLayout()
        split.setSpacing(14)

        left_col = QVBoxLayout()
        left_col.setSpacing(8)
        filt_row = QHBoxLayout()
        flbl = QLabel("Filter:")
        flbl.setStyleSheet("color: #8E8E93; font-size: 12px; font-weight: 600; background: transparent;")
        self.filter_combo = NoWheelComboBox()
        self.filter_combo.addItem("All Triggers", "all")
        for key, lbl in desk_data.QUOTE_TRIGGERS:
            self.filter_combo.addItem(lbl, key)
        self.filter_combo.currentIndexChanged.connect(self._reload)
        btn_new = QPushButton("+ New Quote")
        btn_new.setObjectName("PrimaryButton")
        btn_new.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_new.clicked.connect(self._start_new)
        filt_row.addWidget(flbl)
        filt_row.addWidget(self.filter_combo, 1)
        filt_row.addWidget(btn_new)
        left_col.addLayout(filt_row)

        self.list_w = QListWidget()
        self.list_w.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.list_w.setTextElideMode(Qt.TextElideMode.ElideRight)
        self.list_w.setStyleSheet(
            "QListWidget { background: #141720; border: 1px solid rgba(255,255,255,0.09); border-radius: 12px; padding: 6px; color: #F5F5F7; }"
            "QListWidget::item { padding: 9px 10px; border-bottom: 1px solid rgba(255,255,255,0.06); }"
            "QListWidget::item:selected { background: rgba(10,132,255,0.28); border-radius: 7px; }"
        )
        self.list_w.currentItemChanged.connect(self._on_select)
        left_col.addWidget(self.list_w, 1)
        split.addLayout(left_col, 52)

        ed_card = QFrame()
        ed_card.setStyleSheet(".QFrame { background: #161920; border: 1px solid rgba(255,255,255,0.09); border-radius: 14px; }")
        el = QVBoxLayout(ed_card)
        el.setContentsMargins(16, 16, 16, 16)
        el.setSpacing(10)

        self.ed_title = QLabel("EDIT QUOTE")
        self.ed_title.setStyleSheet("color: #64D2FF; font-size: 12px; font-weight: 800; letter-spacing: 0.8px; background: transparent;")
        el.addWidget(self.ed_title)

        l1 = QLabel("HEADLINE (BIG TEXT)")
        l1.setStyleSheet("color: #8E8E93; font-size: 10px; font-weight: 800; background: transparent;")
        self.txt_edit = QLineEdit()
        self.txt_edit.setPlaceholderText("e.g. Wait for the exact trigger.")
        el.addWidget(l1)
        el.addWidget(self.txt_edit)

        l2 = QLabel("SUB-LINE (OPTIONAL — LEAVE BLANK FOR NONE)")
        l2.setStyleSheet("color: #8E8E93; font-size: 10px; font-weight: 800; background: transparent;")
        self.sub_edit = QLineEdit()
        self.sub_edit.setPlaceholderText("Optional reminder or source...")
        el.addWidget(l2)
        el.addWidget(self.sub_edit)

        l3 = QLabel("WHEN SHOULD THIS APPEAR?")
        l3.setStyleSheet("color: #8E8E93; font-size: 10px; font-weight: 800; background: transparent;")
        self.trig_combo = NoWheelComboBox()
        for key, lbl in desk_data.QUOTE_TRIGGERS:
            self.trig_combo.addItem(lbl, key)
        el.addWidget(l3)
        el.addWidget(self.trig_combo)

        self.chk_active = QCheckBox("Active (include in this trigger)")
        self.chk_active.setChecked(True)
        self.chk_active.setCursor(Qt.CursorShape.PointingHandCursor)
        self.chk_active.setStyleSheet("QCheckBox { color: #E5E5EA; font-size: 13px; spacing: 7px; background: transparent; }")
        el.addWidget(self.chk_active)

        el.addStretch(1)

        ed_btns = QHBoxLayout()
        ed_btns.setSpacing(8)
        self.btn_del = QPushButton("Delete")
        self.btn_del.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_del.setStyleSheet(
            "QPushButton { background: rgba(255,69,58,0.16); color: #FF6961; border: 1px solid rgba(255,69,58,0.42); border-radius: 8px; padding: 7px 14px; font-size: 12px; font-weight: 700; }"
            "QPushButton:hover { background: rgba(255,69,58,0.30); color: #FFFFFF; }"
        )
        self.btn_del.clicked.connect(self._on_delete)
        self.btn_save = QPushButton("Save Quote")
        self.btn_save.setObjectName("PrimaryButton")
        self.btn_save.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_save.clicked.connect(self._on_save)
        ed_btns.addWidget(self.btn_del)
        ed_btns.addStretch()
        ed_btns.addWidget(self.btn_save)
        el.addLayout(ed_btns)

        split.addWidget(ed_card, 48)
        vl.addLayout(split, 1)

        bot = QHBoxLayout()
        btn_clear_all = QPushButton("Clear All Quotes")
        btn_clear_all.setObjectName("SecondaryButton")
        btn_clear_all.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_clear_all.clicked.connect(self._on_clear_all)
        btn_done = QPushButton("Done")
        btn_done.setObjectName("PrimaryButton")
        btn_done.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_done.clicked.connect(self.accept)
        bot.addWidget(btn_clear_all)
        bot.addStretch()
        bot.addWidget(btn_done)
        vl.addLayout(bot)

        self._reload()

    def _reload(self, select_id: int | None = None):
        filt = str(self.filter_combo.currentData() or "all")
        self.list_w.blockSignals(True)
        self.list_w.clear()
        sel_row = -1
        for q in desk_data.get_all_quotes(include_inactive=True):
            skey = q.get("state_key") or "state_1"
            if filt != "all" and skey != filt:
                continue
            tag = desk_data.QUOTE_TRIGGER_LABELS.get(skey, skey).split(" (")[0].upper()
            off = " (OFF) " if not q.get("is_active", 1) else " "
            sub = f"  —  {q['author']}" if (q.get("author") or "").strip() else ""
            it = QListWidgetItem(f"[{tag}]{off}{q['text']}{sub}")
            it.setData(Qt.ItemDataRole.UserRole, q)
            self.list_w.addItem(it)
            if select_id is not None and int(q["id"]) == int(select_id):
                sel_row = self.list_w.count() - 1
        self.list_w.blockSignals(False)
        if self.list_w.count() > 0:
            self.list_w.setCurrentRow(sel_row if sel_row >= 0 else 0)
            self._on_select(self.list_w.currentItem(), None)
        else:
            self._start_new()

    def _start_new(self):
        self._editing_id = None
        self.ed_title.setText("NEW QUOTE")
        self.txt_edit.clear()
        self.sub_edit.clear()
        filt = str(self.filter_combo.currentData() or "all")
        ti = self.trig_combo.findData(filt if filt != "all" else "state_1")
        self.trig_combo.setCurrentIndex(ti if ti >= 0 else 0)
        self.chk_active.setChecked(True)
        self.btn_del.setEnabled(False)
        self.btn_save.setText("Add Quote")
        self.txt_edit.setFocus()

    def _on_select(self, curr, _prev):
        if curr is None:
            return
        q = curr.data(Qt.ItemDataRole.UserRole)
        if not isinstance(q, dict):
            return
        self._editing_id = int(q["id"])
        self.ed_title.setText("EDIT QUOTE")
        self.txt_edit.setText(q.get("text") or "")
        self.sub_edit.setText(q.get("author") or "")
        ti = self.trig_combo.findData(q.get("state_key") or "state_1")
        self.trig_combo.setCurrentIndex(ti if ti >= 0 else 0)
        self.chk_active.setChecked(bool(q.get("is_active", 1)))
        self.btn_del.setEnabled(True)
        self.btn_save.setText("Save Changes")

    def _on_save(self):
        txt = self.txt_edit.text().strip()
        if not txt:
            return
        sub = self.sub_edit.text().strip()
        skey = str(self.trig_combo.currentData() or "state_1")
        active = self.chk_active.isChecked()
        if self._editing_id is None:
            new_id = desk_data.add_quote(txt, sub, "Discipline", skey, is_active=active)
            self._reload(select_id=new_id)
        else:
            desk_data.update_quote(self._editing_id, txt, sub, skey, is_active=active)
            self._reload(select_id=self._editing_id)

    def _on_delete(self):
        if self._editing_id is None:
            return
        desk_data.delete_quote(self._editing_id)
        self._editing_id = None
        self._reload()

    def _on_clear_all(self):
        ans = QMessageBox.question(
            self,
            "Clear All Quotes",
            "Delete all quotes (including starter defaults) so you can start with a blank slate?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
        )
        if ans == QMessageBox.StandardButton.Yes:
            desk_data.delete_all_quotes()
            self._editing_id = None
            self._reload()


class SetupBentoCard(QFrame):
    stalk_requested = Signal(dict)
    edit_requested = Signal(int)
    design_requested = Signal(dict)

    CARD_W = 432
    COVER_H = 236

    def __init__(self, card_data: dict, dimmed: bool = False, parent=None):
        super().__init__(parent)
        self._data = card_data
        self._dimmed = dimmed
        self._direction = classify_setup_direction(card_data["title"], card_data.get("schematic"))
        self.setFixedWidth(self.CARD_W)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self._apply_card_style(dimmed)

        vl = QVBoxLayout(self)
        vl.setContentsMargins(1, 1, 1, 0)
        vl.setSpacing(0)

        self.schematic = SetupSchematicCanvas(
            title=card_data["title"],
            schematic=card_data.get("schematic"),
            rounded_top_only=True,
            corner_radius=15.0,
        )
        self.schematic.setFixedHeight(self.COVER_H)
        vl.addWidget(self.schematic)

        footer = QWidget()
        footer.setStyleSheet("background: transparent;")
        fl = QVBoxLayout(footer)
        fl.setContentsMargins(20, 15, 20, 17)
        fl.setSpacing(10)

        top_row = QHBoxLayout()
        top_row.setSpacing(6)
        title_lbl = QLabel(card_data["title"])
        title_lbl.setStyleSheet("color: #F5F5F7; font-size: 17px; font-weight: 700; background: transparent;")
        top_row.addWidget(title_lbl, 1)

        sub_n = int(card_data.get("sub_count") or 0)
        if sub_n > 0:
            sub_pill = QLabel(f"{sub_n}v")
            sub_pill.setToolTip(f"{sub_n} sub-variant{'s' if sub_n != 1 else ''}")
            sub_pill.setStyleSheet(
                "QLabel { background: rgba(10,132,255,0.16); color: #64D2FF; border: 1px solid rgba(10,132,255,0.34); "
                "border-radius: 7px; padding: 2px 7px; font-size: 11px; font-weight: 700; }"
            )
            top_row.addWidget(sub_pill)

        btn_design = QPushButton("Schematic")
        btn_design.setFixedHeight(24)
        btn_design.setToolTip("Design / edit this setup's vector schematic")
        btn_design.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_design.setStyleSheet(
            "QPushButton { background: rgba(255,255,255,0.05); color: #8E8E93; border: 1px solid rgba(255,255,255,0.09); "
            "border-radius: 7px; padding: 3px 9px; font-size: 11px; font-weight: 600; }"
            "QPushButton:hover { background: rgba(10,132,255,0.22); color: #FFFFFF; border: 1px solid rgba(10,132,255,0.50); }"
        )
        btn_design.clicked.connect(lambda: self.design_requested.emit(self._data))
        btn_design.hide()
        self._btn_design = btn_design
        top_row.addWidget(btn_design)

        btn_edit = QPushButton("Edit ↗")
        btn_edit.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_edit.setStyleSheet(
            "QPushButton { background: rgba(255,255,255,0.05); color: #8E8E93; border: 1px solid rgba(255,255,255,0.09); "
            "border-radius: 7px; padding: 3px 9px; font-size: 11px; font-weight: 600; }"
            "QPushButton:hover { background: rgba(255,255,255,0.12); color: #FFFFFF; }"
        )
        btn_edit.clicked.connect(lambda: self.edit_requested.emit(int(card_data["id"])))
        btn_edit.hide()
        self._btn_edit = btn_edit
        top_row.addWidget(btn_edit)
        fl.addLayout(top_row)

        tag_str = (card_data.get("tag") or "").strip()
        rules_n = len(card_data.get("checklist") or [])
        meta_parts = [p for p in (tag_str, f"{rules_n} rule{'s' if rules_n != 1 else ''}") if p]
        meta_lbl = QLabel("  ·  ".join(meta_parts))
        meta_lbl.setStyleSheet("color: #8E8E93; font-size: 12px; font-weight: 500; background: transparent;")
        fl.addWidget(meta_lbl)

        st = card_data["stats"]
        n = int(st.get("total") or 0)
        wr_s = f"{st['win_rate']:.0f}%" if n > 0 else "—"
        avg_r = float(st.get("avg_r") or 0.0)
        avgr_s = f"{avg_r:+.2f}R" if n > 0 else "—"
        r_col = "#30D158" if (n > 0 and avg_r > 0) else ("#FF6961" if (n > 0 and avg_r < 0) else "#D1D1D6")

        kpi_row = QHBoxLayout()
        kpi_row.setSpacing(18)
        for lbl_t, val_t, col in (
            ("WIN %", wr_s, "#F5F5F7"),
            ("AVG R", avgr_s, r_col),
            ("TRADES", str(n), "#F5F5F7"),
        ):
            box = QVBoxLayout()
            box.setContentsMargins(0, 0, 0, 0)
            box.setSpacing(2)
            kl = QLabel(lbl_t)
            kl.setStyleSheet("color: #6E727D; font-size: 10px; font-weight: 700; letter-spacing: 0.5px; background: transparent;")
            kv = QLabel(val_t)
            kv.setStyleSheet(f"color: {col}; font-size: 14px; font-weight: 700; background: transparent;")
            box.addWidget(kl)
            box.addWidget(kv)
            kpi_row.addLayout(box)
        kpi_row.addStretch()

        cta_col = "#30D158" if self._direction == "Long" else "#FF6961"
        cta = QLabel("Stalk →")
        cta.setStyleSheet(f"color: {cta_col}; font-size: 13px; font-weight: 700; background: transparent;")
        kpi_row.addWidget(cta, 0, Qt.AlignmentFlag.AlignBottom)
        fl.addLayout(kpi_row)

        vl.addWidget(footer)

    def _apply_card_style(self, dimmed: bool):
        hover_bd = "rgba(48,209,88,0.55)" if self._direction == "Long" else "rgba(255,105,97,0.55)"
        if dimmed:
            self.setStyleSheet(
                "SetupBentoCard { background-color: #111318; border: 1px solid rgba(255,255,255,0.05); border-radius: 16px; }"
            )
        else:
            self.setStyleSheet(
                "SetupBentoCard { background-color: #161920; border: 1px solid rgba(255,255,255,0.08); border-radius: 16px; }"
                f"SetupBentoCard:hover {{ background-color: #1B1F29; border: 1px solid {hover_bd}; }}"
            )

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.stalk_requested.emit(self._data)
            event.accept()
            return
        super().mousePressEvent(event)

    def enterEvent(self, event):
        if hasattr(self, "_btn_design"):
            self._btn_design.show()
        if hasattr(self, "_btn_edit"):
            self._btn_edit.show()
        super().enterEvent(event)

    def leaveEvent(self, event):
        if hasattr(self, "_btn_design"):
            self._btn_design.hide()
        if hasattr(self, "_btn_edit"):
            self._btn_edit.hide()
        super().leaveEvent(event)


class DeskHubView(QWidget):
    open_playbook_requested = Signal(int)
    create_setup_requested = Signal()
    open_review_requested = Signal(int)
    trade_logged = Signal(int)
    hide_dollars_changed = Signal(bool)

    def __init__(self, parent=None):
        super().__init__(parent)
        desk_data.init_desk_schema()
        try:
            rf = database.get_setting("schematic_hig_v6_synced", "0") != "1"
            desk_data.sync_all_playbook_schematics_to_blueprints(refresh_existing_schematics=rf)
            if rf:
                database.set_setting("schematic_hig_v6_synced", "1")
        except Exception:
            pass
        self._active_stalk_master: dict | None = None
        self._active_stalk_payload: dict | None = None
        self._study_override_after_cutoff = False
        self._quote_idx = 0
        self._rotate_elapsed_secs = 0
        self._current_visual_state = "state_1"
        self._stalk_checks: list[tuple[str, QCheckBox]] = []

        self._build_ui()
        self.refresh_all()

        self._esc_shortcut = QShortcut(QKeySequence(Qt.Key.Key_Escape), self)
        self._esc_shortcut.activated.connect(self._on_escape_pressed)

        self._tick_timer = QTimer(self)
        self._tick_timer.timeout.connect(self._on_second_tick)
        self._tick_timer.start(1000)

    @staticmethod
    def _make_capsule_sep() -> QFrame:
        sep = QFrame()
        sep.setFixedSize(1, 16)
        sep.setStyleSheet(".QFrame { background-color: rgba(255,255,255,0.12); border: none; }")
        return sep

    def _build_ui(self):
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        self.shell = QFrame()
        self.shell.setObjectName("DeskHubShell")
        shell_vl = QVBoxLayout(self.shell)
        shell_vl.setContentsMargins(20, 18, 20, 16)
        shell_vl.setSpacing(0)

        cap_row = QHBoxLayout()
        cap_row.setContentsMargins(0, 0, 0, 0)
        cap_row.addStretch(1)

        self.island = QFrame()
        self.island.setObjectName("DynamicIslandCapsule")
        self.island.setStyleSheet(
            "QFrame#DynamicIslandCapsule { background-color: #161920; border: 1px solid #262A34; border-radius: 21px; }"
        )
        il = QHBoxLayout(self.island)
        il.setContentsMargins(16, 6, 10, 6)
        il.setSpacing(12)

        self.lbl_curfew = QLabel("17:00 UK")
        self.lbl_curfew.setStyleSheet("color: #E5E5EA; font-size: 13px; font-weight: 600; background: transparent;")

        self.lbl_streak = QLabel("Clean Stops: —")
        self.lbl_streak.setStyleSheet("color: #8E8E93; font-size: 13px; font-weight: 600; background: transparent;")

        self.lbl_patience = QLabel("Patience: 0")
        self.lbl_patience.setStyleSheet("color: #64D2FF; font-size: 13px; font-weight: 600; background: transparent;")

        self.btn_needs_review = QPushButton("Review (0)")
        self.btn_needs_review.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_needs_review.clicked.connect(self._on_open_pending_review)

        self.btn_r_only = QPushButton("R-Only")
        self.btn_r_only.setCheckable(True)
        self.btn_r_only.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_r_only.setToolTip("Mask all £/$ currency figures globally and display strictly in R")
        self.btn_r_only.toggled.connect(self._on_r_only_toggled)

        self.btn_quotes = QPushButton("Quotes")
        self.btn_quotes.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_quotes.setStyleSheet(
            "QPushButton { background: transparent; color: #8E8E93; border: none; padding: 4px 8px; font-size: 12px; font-weight: 600; border-radius: 12px; }"
            "QPushButton:hover { background: rgba(255,255,255,0.08); color: #F5F5F7; }"
        )
        self.btn_quotes.clicked.connect(self._open_quote_vault)

        self.btn_lock_session = QPushButton("Lock In")
        self.btn_lock_session.setCheckable(True)
        self.btn_lock_session.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_lock_session.setToolTip("Pre-flight check: confirm broker P&L is hidden")
        self.btn_lock_session.clicked.connect(self._on_lock_session_clicked)

        il.addWidget(self.lbl_curfew)
        il.addWidget(self._make_capsule_sep())
        il.addWidget(self.lbl_streak)
        il.addWidget(self._make_capsule_sep())
        il.addWidget(self.lbl_patience)
        il.addWidget(self._make_capsule_sep())
        il.addWidget(self.btn_needs_review)
        il.addWidget(self._make_capsule_sep())
        il.addWidget(self.btn_r_only)
        il.addWidget(self.btn_quotes)
        il.addWidget(self.btn_lock_session)

        cap_row.addWidget(self.island)
        cap_row.addStretch(1)
        shell_vl.addLayout(cap_row)

        self.body_stack = QStackedWidget()
        self.body_stack.addWidget(self._build_hunting_page())
        self.body_stack.addWidget(self._build_stalking_page())
        shell_vl.addWidget(self.body_stack, 1)

        outer.addWidget(self.shell)

    def _build_hunting_page(self) -> QWidget:
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setStyleSheet("QScrollArea { background: transparent; border: none; }")

        canvas = QWidget()
        canvas.setStyleSheet("background: transparent;")
        canvas_hl = QHBoxLayout(canvas)
        canvas_hl.setContentsMargins(0, 0, 0, 0)
        canvas_hl.addStretch(1)

        center_col = QWidget()
        center_col.setMaximumWidth(1360)
        center_col.setStyleSheet("background: transparent;")
        cl = QVBoxLayout(center_col)
        cl.setContentsMargins(8, 32, 8, 32)
        cl.setSpacing(0)

        self.eyebrow_lbl = QLabel("HUNTING  ·  FLAT")
        self.eyebrow_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.eyebrow_lbl.setStyleSheet(
            "color: #64D2FF; font-size: 11px; font-weight: 800; letter-spacing: 1.6px; background: transparent;"
        )
        cl.addWidget(self.eyebrow_lbl)
        cl.addSpacing(8)

        self.hero_lbl = QLabel("Only take your setups.")
        self.hero_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.hero_lbl.setWordWrap(True)
        self.hero_lbl.setStyleSheet(
            "color: #F5F5F7; font-size: 40px; font-weight: 700; letter-spacing: -0.6px; background: transparent;"
        )
        cl.addWidget(self.hero_lbl)
        cl.addSpacing(8)

        sub_row = QHBoxLayout()
        sub_row.setSpacing(8)
        sub_row.addStretch(1)
        self.hero_sub_lbl = QLabel("— Pax · Wait for the exact trigger, right in, right out.")
        self.hero_sub_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.hero_sub_lbl.setWordWrap(True)
        self.hero_sub_lbl.setMinimumWidth(460)
        self.hero_sub_lbl.setStyleSheet("color: #8E8E93; font-size: 15px; font-weight: 500; background: transparent;")
        sub_row.addWidget(self.hero_sub_lbl)

        self.btn_shuffle_quote = QPushButton("↻")
        self.btn_shuffle_quote.setFixedSize(26, 26)
        self.btn_shuffle_quote.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_shuffle_quote.setToolTip("Next quote from vault")
        self.btn_shuffle_quote.setStyleSheet(
            "QPushButton { background: transparent; color: #6E727D; border: 1px solid transparent; border-radius: 13px; font-size: 14px; }"
            "QPushButton:hover { background: rgba(255,255,255,0.08); color: #F5F5F7; border: 1px solid rgba(255,255,255,0.12); }"
        )
        self.btn_shuffle_quote.clicked.connect(self._shuffle_hunting_quote)
        sub_row.addWidget(self.btn_shuffle_quote)
        sub_row.addStretch(1)
        cl.addLayout(sub_row)

        self.guardrail_box = QFrame()
        self.guardrail_box.setObjectName("DeskGuardrailBox")
        self.guardrail_box.setMinimumWidth(520)
        self.guardrail_box.setMaximumWidth(680)
        gbl = QVBoxLayout(self.guardrail_box)
        gbl.setContentsMargins(24, 18, 24, 16)
        gbl.setSpacing(10)

        self.guardrail_reason_lbl = QLabel("")
        self.guardrail_reason_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.guardrail_reason_lbl.setWordWrap(True)
        self.guardrail_reason_lbl.setStyleSheet("color: #F5F5F7; font-size: 14px; font-weight: 700; border: none; background: transparent;")
        gbl.addWidget(self.guardrail_reason_lbl)

        self.guardrail_detail_lbl = QLabel("")
        self.guardrail_detail_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.guardrail_detail_lbl.setWordWrap(True)
        self.guardrail_detail_lbl.setStyleSheet("color: #A1A6B4; font-size: 12px; font-weight: 500; border: none; background: transparent;")
        gbl.addWidget(self.guardrail_detail_lbl)

        self.cooldown_time_lbl = QLabel("")
        self.cooldown_time_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.cooldown_time_lbl.setStyleSheet("color: #FFFFFF; font-size: 34px; font-weight: 800; letter-spacing: 1.5px; border: none; background: transparent;")
        self.cooldown_time_lbl.hide()
        gbl.addWidget(self.cooldown_time_lbl)

        self.cooldown_bar = QProgressBar()
        self.cooldown_bar.setRange(0, 600)
        self.cooldown_bar.setValue(0)
        self.cooldown_bar.setTextVisible(False)
        self.cooldown_bar.setFixedHeight(8)
        self.cooldown_bar.hide()
        gbl.addWidget(self.cooldown_bar)

        g_btns = QHBoxLayout()
        g_btns.setContentsMargins(0, 4, 0, 0)
        g_btns.setSpacing(10)
        g_btns.addStretch(1)
        self.btn_start_eod = QPushButton("Start End-of-Day Review")
        self.btn_start_eod.setObjectName("PrimaryButton")
        self.btn_start_eod.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_start_eod.clicked.connect(self._on_open_pending_review)
        self.btn_study_override = QPushButton("Unlock Grid (Study Only)")
        self.btn_study_override.setObjectName("SecondaryButton")
        self.btn_study_override.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_study_override.clicked.connect(self._toggle_study_override)
        self.btn_override_banner = QPushButton("Reset Cooldown")
        self.btn_override_banner.setObjectName("SecondaryButton")
        self.btn_override_banner.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_override_banner.clicked.connect(self._on_banner_action_clicked)
        g_btns.addWidget(self.btn_start_eod)
        g_btns.addWidget(self.btn_study_override)
        g_btns.addWidget(self.btn_override_banner)
        g_btns.addStretch(1)
        gbl.addLayout(g_btns)

        self.guardrail_box.hide()
        cl.addSpacing(12)
        cl.addWidget(self.guardrail_box, 0, Qt.AlignmentFlag.AlignHCenter)

        self.coach_lbl = QLabel("")
        self.coach_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.coach_lbl.setStyleSheet(
            "QLabel { background: rgba(255,159,10,0.10); color: #FFD60A; border: 1px solid rgba(255,159,10,0.32); "
            "border-radius: 10px; padding: 7px 16px; font-size: 12px; font-weight: 600; }"
        )
        self.coach_lbl.hide()
        cl.addWidget(self.coach_lbl, 0, Qt.AlignmentFlag.AlignHCenter)

        self.toast_lbl = QLabel("")
        self.toast_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.toast_lbl.setStyleSheet(
            "QLabel { background: rgba(48,209,88,0.14); color: #6EE794; border: 1px solid rgba(48,209,88,0.38); "
            "border-radius: 10px; padding: 7px 16px; font-size: 12px; font-weight: 600; }"
        )
        self.toast_lbl.hide()
        cl.addWidget(self.toast_lbl, 0, Qt.AlignmentFlag.AlignHCenter)

        cl.addSpacing(24)

        gal_hdr = QHBoxLayout()
        gal_hdr.setContentsMargins(4, 0, 4, 12)
        gal_title = QLabel("PLAYBOOK SETUPS")
        gal_title.setStyleSheet("color: #6E727D; font-size: 11px; font-weight: 800; letter-spacing: 1.2px; background: transparent;")

        btn_pin_all = QPushButton("Pin All Schematics to Playbook")
        btn_pin_all.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_pin_all.setToolTip("Render & pin uniform schematic blueprints into Playbook for any setup missing one")
        btn_pin_all.setStyleSheet(
            "QPushButton { background: rgba(255,255,255,0.04); color: #8E8E93; border: 1px solid rgba(255,255,255,0.09); "
            "border-radius: 8px; padding: 4px 11px; font-size: 12px; font-weight: 600; }"
            "QPushButton:hover { background: rgba(255,255,255,0.10); color: #F5F5F7; }"
        )
        btn_pin_all.clicked.connect(self._on_pin_all_schematics)

        btn_new_setup = QPushButton("+ New Setup")
        btn_new_setup.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_new_setup.setStyleSheet(
            "QPushButton { background: rgba(255,255,255,0.05); color: #C5C8D3; border: 1px solid rgba(255,255,255,0.10); "
            "border-radius: 8px; padding: 4px 12px; font-size: 12px; font-weight: 600; }"
            "QPushButton:hover { background: rgba(10,132,255,0.22); color: #FFFFFF; border: 1px solid rgba(10,132,255,0.50); }"
        )
        btn_new_setup.clicked.connect(self.create_setup_requested.emit)
        gal_hdr.addWidget(gal_title)
        gal_hdr.addStretch(1)
        btn_pin_all.hide()
        gal_hdr.addWidget(btn_new_setup)
        cl.addLayout(gal_hdr)

        self.grid_host = QWidget()
        self.grid_host.setStyleSheet("background: transparent;")
        self.grid_layout = QGridLayout(self.grid_host)
        self.grid_layout.setContentsMargins(0, 0, 0, 0)
        self.grid_layout.setHorizontalSpacing(22)
        self.grid_layout.setVerticalSpacing(22)
        self.grid_layout.setAlignment(Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop)
        cl.addWidget(self.grid_host, 0, Qt.AlignmentFlag.AlignHCenter)
        cl.addStretch(1)

        canvas_hl.addWidget(center_col)
        canvas_hl.addStretch(1)
        scroll.setWidget(canvas)
        return scroll

    def _build_stalking_page(self) -> QWidget:
        page = QWidget(); page.setStyleSheet("background: transparent;")
        vl = QVBoxLayout(page); vl.setContentsMargins(0, 10, 0, 0); vl.setSpacing(12)

        nav_row = QHBoxLayout(); nav_row.setContentsMargins(2, 0, 2, 2); nav_row.setSpacing(12)
        btn_back_top = QPushButton("‹  Back to Setups"); btn_back_top.setToolTip("Return to Desk Hub setups (Esc)")
        btn_back_top.setCursor(Qt.CursorShape.PointingHandCursor); btn_back_top.setFixedHeight(36)
        btn_back_top.setStyleSheet("QPushButton { background: rgba(255,255,255,0.07); color: #F5F5F7; border: 1px solid rgba(255,255,255,0.16); border-radius: 9px; padding: 0px 16px; font-size: 13px; font-weight: 600; } QPushButton:hover { background: rgba(255,255,255,0.14); color: #FFFFFF; border: 1px solid rgba(255,255,255,0.32); }")
        btn_back_top.clicked.connect(self._exit_stalking_mode)

        mh = QVBoxLayout(); mh.setSpacing(2)
        self.stalk_mantra_lbl = QLabel("Process, not money — hide P&L."); self.stalk_mantra_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.stalk_mantra_lbl.setStyleSheet("color: #F5F5F7; font-size: 24px; font-weight: 700; letter-spacing: -0.4px; background: transparent;")
        self.stalk_mantra_sub = QLabel("Right in, right out. Execute the plan, not the balance."); self.stalk_mantra_sub.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.stalk_mantra_sub.setStyleSheet("color: #8E8E93; font-size: 13px; font-weight: 500; background: transparent;")
        mh.addWidget(self.stalk_mantra_lbl); mh.addWidget(self.stalk_mantra_sub)
        nav_spacer = QWidget(); nav_spacer.setFixedWidth(148); nav_spacer.setStyleSheet("background: transparent;")
        nav_row.addWidget(btn_back_top, 0, Qt.AlignmentFlag.AlignVCenter); nav_row.addLayout(mh, 1); nav_row.addWidget(nav_spacer, 0, Qt.AlignmentFlag.AlignVCenter)
        vl.addLayout(nav_row)

        split = QHBoxLayout(); split.setSpacing(18)

        bp_card = QFrame(); bp_card.setObjectName("StalkBlueprintCard")
        bp_card.setStyleSheet("QFrame#StalkBlueprintCard { background: #12151C; border: 1px solid rgba(10,132,255,0.34); border-radius: 16px; }")
        bvl = QVBoxLayout(bp_card); bvl.setContentsMargins(16, 12, 16, 14); bvl.setSpacing(10)
        bh = QHBoxLayout(); bh.setSpacing(8)
        self.stalk_title_lbl = QLabel("Setup Title"); self.stalk_title_lbl.setStyleSheet("color: #F5F5F7; font-size: 20px; font-weight: 700; border: none; background: transparent;")
        bh.addWidget(self.stalk_title_lbl, 1)
        for attr, lbl, cb, hide_init in ((None, "Edit Schematic", self._open_stalk_schematic_builder, False), ("btn_stalk_mode", "View Real Chart", self._toggle_stalk_visual_mode, True), ("btn_stalk_lightbox", "Full Lightbox", self._open_stalk_blueprint_lightbox, True)):
            bt = QPushButton(lbl); bt.setObjectName("SubtleMiniBtn"); bt.setCursor(Qt.CursorShape.PointingHandCursor); bt.clicked.connect(cb)
            if hide_init: bt.hide()
            if attr: setattr(self, attr, bt)
            bh.addWidget(bt)
        bvl.addLayout(bh)
        self.stalk_visual_stack = QStackedWidget()
        self.stalk_schematic_canvas = SetupSchematicCanvas(rounded_top_only=False, corner_radius=10.0)
        self.stalk_bp_canvas = _LosslessChartCanvas(corner_radius=10.0)
        self.stalk_visual_stack.addWidget(self.stalk_schematic_canvas); self.stalk_visual_stack.addWidget(self.stalk_bp_canvas)
        bvl.addWidget(self.stalk_visual_stack, 1); split.addWidget(bp_card, 62)

        rcol = QVBoxLayout(); rcol.setContentsMargins(0, 0, 0, 0); rcol.setSpacing(14)

        chk_card = QFrame(); chk_card.setObjectName("StalkChecklistCard")
        chk_card.setStyleSheet("QFrame#StalkChecklistCard { background: #161920; border: 1px solid rgba(255,255,255,0.09); border-radius: 16px; }")
        cvl = QVBoxLayout(chk_card); cvl.setContentsMargins(18, 15, 18, 15); cvl.setSpacing(10)
        self.variant_box = QWidget(); self.variant_box.setStyleSheet("background: transparent;")
        vbl = QVBoxLayout(self.variant_box); vbl.setContentsMargins(0, 0, 0, 2); vbl.setSpacing(5)
        vh = QLabel("VARIANT"); vh.setStyleSheet("color: #A1A6B4; font-size: 11px; font-weight: 800; letter-spacing: 0.8px; border: none; background: transparent;")
        vbl.addWidget(vh); self.variant_pills_wrap = QWidget(); self.variant_pills_wrap.setStyleSheet("background: transparent;")
        self.variant_pills_flow = FlowLayout(self.variant_pills_wrap, margin=0, h_spacing=6, v_spacing=6)
        vbl.addWidget(self.variant_pills_wrap); self.variant_box.hide(); cvl.addWidget(self.variant_box)

        ch_row = QHBoxLayout()
        ch_lbl = QLabel("EXECUTION CHECKLIST"); ch_lbl.setStyleSheet("color: #A1A6B4; font-size: 11px; font-weight: 800; letter-spacing: 0.9px; border: none; background: transparent;")
        b_pb = QPushButton("Edit Rules"); b_pb.setCursor(Qt.CursorShape.PointingHandCursor)
        b_pb.setStyleSheet("QPushButton { background: transparent; color: #64D2FF; border: none; font-size: 12px; font-weight: 600; } QPushButton:hover { color: #FFFFFF; }")
        b_pb.clicked.connect(self._open_active_setup_in_playbook)
        ch_row.addWidget(ch_lbl); ch_row.addStretch(); ch_row.addWidget(b_pb); cvl.addLayout(ch_row)

        cs = QScrollArea(); cs.setWidgetResizable(True); cs.setFrameShape(QFrame.Shape.NoFrame); cs.setStyleSheet("QScrollArea { background: transparent; border: none; }")
        ci = QWidget(); ci.setStyleSheet("background: transparent;"); cil = QVBoxLayout(ci); cil.setContentsMargins(0, 0, 2, 0); cil.setSpacing(9)
        self.stalk_chk_layout = QVBoxLayout(); self.stalk_chk_layout.setSpacing(8); cil.addLayout(self.stalk_chk_layout)
        self.rules_section_wrap = QWidget(); self.rules_section_wrap.setStyleSheet("background: transparent;")
        rsl = QVBoxLayout(self.rules_section_wrap); rsl.setContentsMargins(0, 6, 0, 0); rsl.setSpacing(6)
        rh = QLabel("PLAYBOOK RULES & CONTEXT"); rh.setStyleSheet("color: #A1A6B4; font-size: 11px; font-weight: 800; letter-spacing: 0.8px; border: none; background: transparent;")
        rsl.addWidget(rh); self.stalk_rules_layout = QVBoxLayout(); self.stalk_rules_layout.setSpacing(6); rsl.addLayout(self.stalk_rules_layout)
        self.rules_section_wrap.hide(); cil.addWidget(self.rules_section_wrap); cil.addStretch(1)
        cs.setWidget(ci); cvl.addWidget(cs, 1); rcol.addWidget(chk_card, 38)

        ql_card = QFrame(); ql_card.setObjectName("StalkQuickLogCard")
        ql_card.setStyleSheet("QFrame#StalkQuickLogCard { background: #161920; border: 1px solid rgba(255,255,255,0.10); border-radius: 16px; }")
        qvl = QVBoxLayout(ql_card); qvl.setContentsMargins(18, 16, 18, 16); qvl.setSpacing(10)

        qt = QHBoxLayout(); qt.setSpacing(10)
        q_lbl = QLabel("QUICK LOG"); q_lbl.setStyleSheet("color: #64D2FF; font-size: 12px; font-weight: 800; letter-spacing: 1px; border: none; background: transparent;")
        btn_cust_ql = QPushButton("Customize"); btn_cust_ql.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_cust_ql.setStyleSheet("QPushButton { background: transparent; color: #8E8E93; border: none; font-size: 12px; font-weight: 600; } QPushButton:hover { color: #FFFFFF; }")
        btn_cust_ql.clicked.connect(self._open_quick_log_customizer)
        qt.addWidget(q_lbl); qt.addWidget(btn_cust_ql); qt.addStretch()

        self.ql_symbol = NoWheelComboBox(); self.ql_symbol.setEditable(True); self.ql_symbol.setFixedWidth(104); self.ql_symbol.setObjectName("HeaderFilterCombo")
        for sym in DEFAULT_INSTRUMENTS: self.ql_symbol.addItem(sym)
        self.ql_side_pills = PillSelectorRow(["Long", "Short"], tone_map={"Long": "green", "Short": "red"}, compact=True)
        self.ql_side_pills.set_value("Long"); self.ql_side_pills.setFixedWidth(156)
        self._style_stalk_pills(self.ql_side_pills, {"Long": "green", "Short": "red"}, min_h=34, font_px=13)
        qt.addWidget(self.ql_symbol); qt.addWidget(self.ql_side_pills); qvl.addLayout(qt)

        ql_scroll = QScrollArea(); ql_scroll.setWidgetResizable(True); ql_scroll.setFrameShape(QFrame.Shape.NoFrame)
        ql_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        ql_scroll.setStyleSheet("QScrollArea { background: transparent; border: none; }")
        ql_inner = QWidget(); ql_inner.setStyleSheet("background: transparent;")
        self.ql_sections_layout = QVBoxLayout(ql_inner); self.ql_sections_layout.setContentsMargins(0, 0, 2, 0); self.ql_sections_layout.setSpacing(10)
        ql_scroll.setWidget(ql_inner); qvl.addWidget(ql_scroll, 1)

        self.stalk_streak_lbl = QLabel("Streak: —"); self.stalk_streak_lbl.setObjectName("InspectorPillGreen")
        self._ql_section_widgets: dict[str, tuple[dict, QWidget]] = {}
        self.ql_entry_pills = self.ql_stop_pills = self.ql_outcome_pills = None

        self.stalk_note_edit = QLineEdit(); self.stalk_note_edit.setPlaceholderText("Optional 1-line live note (or leave blank for EOD review)...")
        self.stalk_note_edit.setStyleSheet("QLineEdit { background: #10131A; color: #F5F5F7; border: 1px solid rgba(255,255,255,0.10); border-radius: 9px; padding: 9px 12px; font-size: 13px; } QLineEdit:focus { border: 1px solid #0A84FF; }")
        qvl.addWidget(self.stalk_note_edit)

        self.stalk_clip_lbl = QLabel("Checking clipboard..."); self.stalk_clip_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter); qvl.addWidget(self.stalk_clip_lbl)

        self.stalk_warn_lbl = QLabel(""); self.stalk_warn_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.stalk_warn_lbl.setStyleSheet("QLabel { background: rgba(255,159,10,0.15); color: #FFD60A; border: 1px solid rgba(255,159,10,0.45); border-radius: 8px; padding: 6px 10px; font-size: 12px; font-weight: 700; }")
        self.stalk_warn_lbl.hide(); qvl.addWidget(self.stalk_warn_lbl)

        b_save = QPushButton("Log Trade"); b_save.setObjectName("QuickPunchSubmitBtn"); b_save.setCursor(Qt.CursorShape.PointingHandCursor); b_save.setFixedHeight(48)
        b_save.setStyleSheet("QPushButton { background: #0A84FF; color: #FFFFFF; border: 1px solid #5AC8FA; border-radius: 10px; font-size: 15px; font-weight: 700; } QPushButton:hover { background: #2194FF; }")
        b_save.clicked.connect(self._on_save_inline_quick_log); qvl.addWidget(b_save)

        er = QHBoxLayout(); er.setSpacing(10)
        for txt, sty, cb in (
            ("No Setup — Stand Down (+1)", "QPushButton { background: rgba(48,209,88,0.14); color: #6EE794; border: 1px solid rgba(48,209,88,0.40); border-radius: 10px; font-size: 13px; font-weight: 700; } QPushButton:hover { background: rgba(48,209,88,0.26); color: #FFFFFF; }", self._on_stood_down),
            ("Missed Setup", "QPushButton { background: rgba(255,255,255,0.06); color: #D8D8DF; border: 1px solid rgba(255,255,255,0.14); border-radius: 10px; font-size: 13px; font-weight: 600; } QPushButton:hover { background: rgba(255,255,255,0.14); color: #FFFFFF; }", self._on_log_missed),
        ):
            bt = QPushButton(txt); bt.setCursor(Qt.CursorShape.PointingHandCursor); bt.setFixedHeight(40); bt.setStyleSheet(sty); bt.clicked.connect(cb); er.addWidget(bt, 1)
        qvl.addLayout(er); rcol.addWidget(ql_card, 62)

        split.addLayout(rcol, 38); vl.addLayout(split, 1)
        self._rebuild_quick_log_sections(preserve_values=False)
        return page

    @staticmethod
    def _lbl_mini(text: str) -> QLabel:
        l = QLabel(text)
        l.setStyleSheet("color: #9DA1AD; font-size: 11px; font-weight: 800; letter-spacing: 0.6px; background: transparent;")
        return l

    def _make_pill_group(
        self,
        values: list[str],
        short_labels: list[str] | None = None,
        default: str = "",
        accent: str = "#0A84FF",
        danger_vals: set[str] | None = None,
    ) -> tuple[QButtonGroup, QWidget]:
        wrap = QWidget()
        wrap.setStyleSheet("background: transparent;")
        hl = QHBoxLayout(wrap)
        hl.setContentsMargins(0, 0, 0, 0)
        hl.setSpacing(5)
        grp = QButtonGroup(self)
        grp.setExclusive(True)
        labels = short_labels or values
        dset = danger_vals or set()
        for val, lbl in zip(values, labels):
            b = QPushButton(_esc_amp(lbl))
            b.setCheckable(True)
            b.setProperty("pill_val", val)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            sel_bg = "#FF453A" if val in dset else accent
            b.setStyleSheet(
                "QPushButton { background: rgba(255,255,255,0.06); color: #D8D8DF; border: 1px solid rgba(255,255,255,0.14); "
                "border-radius: 8px; padding: 6px 12px; font-size: 13px; font-weight: 600; }"
                f"QPushButton:checked {{ background: {sel_bg}; color: #FFFFFF; border: 1px solid {sel_bg}; }}"
            )
            if val == default:
                b.setChecked(True)
            grp.addButton(b)
            hl.addWidget(b)
        return grp, wrap

    @staticmethod
    def _selected_pill_val(grp: QButtonGroup, fallback: str) -> str:
        btn = grp.checkedButton()
        return str(btn.property("pill_val")) if btn is not None else fallback

    @staticmethod
    def _set_pill_val(grp: QButtonGroup, target_val: str):
        for b in grp.buttons():
            if str(b.property("pill_val")) == target_val:
                b.setChecked(True)
                return

    def refresh_all(self):
        self._sync_r_only_button()
        self._sync_lock_session_button()
        self._update_status_capsule()
        self._update_consistency_coach()
        self._apply_adaptive_state()
        self._rebuild_setup_grid()

    def _sync_r_only_button(self):
        hide_d = database.get_setting("hide_dollars", "0") == "1"
        self.btn_r_only.blockSignals(True)
        self.btn_r_only.setChecked(hide_d)
        self.btn_r_only.blockSignals(False)
        if hide_d:
            self.btn_r_only.setText("R-Only: ON")
            self.btn_r_only.setStyleSheet(
                "QPushButton { background: rgba(10,132,255,0.22); color: #64D2FF; border: 1px solid rgba(10,132,255,0.55); "
                "border-radius: 13px; padding: 4px 10px; font-size: 12px; font-weight: 700; }"
            )
        else:
            self.btn_r_only.setText("R-Only")
            self.btn_r_only.setStyleSheet(
                "QPushButton { background: transparent; color: #8E8E93; border: 1px solid transparent; "
                "border-radius: 13px; padding: 4px 9px; font-size: 12px; font-weight: 600; }"
                "QPushButton:hover { background: rgba(255,255,255,0.08); color: #F5F5F7; }"
            )

    def _sync_lock_session_button(self):
        sess = desk_data.get_today_session()
        locked = bool(sess.get("locked_in"))
        self.btn_lock_session.blockSignals(True)
        self.btn_lock_session.setChecked(locked)
        self.btn_lock_session.blockSignals(False)
        if locked:
            self.btn_lock_session.setText("Locked In")
            self.btn_lock_session.setStyleSheet(
                "QPushButton { background: rgba(48,209,88,0.20); color: #6EE794; border: 1px solid rgba(48,209,88,0.48); "
                "border-radius: 14px; padding: 4px 12px; font-size: 12px; font-weight: 700; }"
            )
        else:
            self.btn_lock_session.setText("Lock In")
            self.btn_lock_session.setStyleSheet(
                "QPushButton { background: #0A84FF; color: #FFFFFF; border: 1px solid #5AC8FA; "
                "border-radius: 14px; padding: 4px 13px; font-size: 12px; font-weight: 700; }"
                "QPushButton:hover { background: #2194FF; }"
            )

    def _update_status_capsule(self):
        curf = desk_data.get_curfew_status()
        secs = curf["seconds_left"]
        if curf["phase"] == "cutoff":
            self.lbl_curfew.setText(f"{curf['curfew_str']} UK Cutoff")
            self.lbl_curfew.setStyleSheet("color: #FF6961; font-size: 13px; font-weight: 700; background: transparent;")
        elif curf["phase"] == "warning":
            m, s = divmod(secs, 60)
            self.lbl_curfew.setText(f"{curf['curfew_str']} ({m:02d}:{s:02d})")
            self.lbl_curfew.setStyleSheet("color: #FFD60A; font-size: 13px; font-weight: 700; background: transparent;")
        else:
            h, rem = divmod(secs, 3600)
            m, _s = divmod(rem, 60)
            self.lbl_curfew.setText(f"{curf['curfew_str']} UK ({h}h {m:02d}m)")
            self.lbl_curfew.setStyleSheet("color: #E5E5EA; font-size: 13px; font-weight: 600; background: transparent;")

        live_n = desk_data.get_live_trade_count()
        streak = database.get_stop_integrity_streak()
        if live_n == 0:
            self.lbl_streak.setText("Clean Stops: —")
            self.lbl_streak.setStyleSheet("color: #8E8E93; font-size: 13px; font-weight: 600; background: transparent;")
        elif streak == 0:
            self.lbl_streak.setText("Clean Stops: 0")
            self.lbl_streak.setStyleSheet("color: #FF6961; font-size: 13px; font-weight: 700; background: transparent;")
        else:
            self.lbl_streak.setText(f"{streak} Clean Stops")
            self.lbl_streak.setStyleSheet("color: #6EE794; font-size: 13px; font-weight: 700; background: transparent;")

        sess = desk_data.get_today_session()
        self.lbl_patience.setText(f"Patience: {int(sess.get('patience_reps') or 0)}")

        pending = database.get_pending_review_trade_ids()
        n_pend = len(pending)
        if n_pend > 0:
            self.btn_needs_review.setText(f"{n_pend} To Review")
            self.btn_needs_review.setStyleSheet(
                "QPushButton { background: rgba(255,214,10,0.16); color: #FFD60A; border: 1px solid rgba(255,214,10,0.45); "
                "border-radius: 13px; padding: 4px 10px; font-size: 12px; font-weight: 700; }"
                "QPushButton:hover { background: rgba(255,214,10,0.28); color: #FFFFFF; }"
            )
        else:
            self.btn_needs_review.setText("Review (0)")
            self.btn_needs_review.setStyleSheet(
                "QPushButton { background: transparent; color: #8E8E93; border: none; "
                "border-radius: 13px; padding: 4px 8px; font-size: 12px; font-weight: 600; }"
                "QPushButton:hover { background: rgba(255,255,255,0.08); color: #F5F5F7; }"
            )
        self.btn_start_eod.setText(f"Start End-of-Day Review ({n_pend})" if n_pend else "Open Journal for Review")
        if hasattr(self, "stalk_streak_lbl"):
            self.stalk_streak_lbl.setText("Streak: —" if live_n == 0 else f"Streak: {streak}")

    def _update_consistency_coach(self):
        insight = desk_data.get_top_consistency_insight()
        if insight and insight.get("text"):
            self.coach_lbl.setText(insight["text"])
            self.coach_lbl.show()
        else:
            self.coach_lbl.hide()

    def _apply_adaptive_state(self):
        curf = desk_data.get_curfew_status()
        cd = desk_data.get_active_cooldown()
        hide_d = database.get_setting("hide_dollars", "0") == "1"
        quotes_on = database.get_setting("desk_quotes_enabled", "1") == "1"

        if curf["phase"] == "cutoff" and not self._study_override_after_cutoff:
            state = "state_5"
        elif cd and cd["type"] in ("hard_breach", "pattern_warning"):
            state = "state_4"
        elif cd and cd["type"] == "post_loss":
            state = "state_3"
        elif self._active_stalk_payload is not None:
            state = "state_2"
        else:
            state = "state_1"

        prev_state = self._current_visual_state
        self._current_visual_state = state

        state_quotes = desk_data.get_quotes_for_state(state) if quotes_on else []
        q_txt, q_sub = desk_data.get_quote_entry_for_state(state, self._quote_idx) if quotes_on else ("", "")

        self.btn_shuffle_quote.setVisible(quotes_on and len(state_quotes) > 1 and state != "state_2")
        self.guardrail_box.hide()
        self.guardrail_reason_lbl.hide()
        self.guardrail_detail_lbl.hide()
        self.cooldown_time_lbl.hide()
        self.cooldown_bar.hide()
        self.btn_start_eod.hide()
        self.btn_study_override.hide()
        self.btn_override_banner.hide()

        def _set_hero(headline: str, sub: str):
            self.hero_lbl.setVisible(bool(headline))
            self.hero_lbl.setText(headline)
            self.hero_sub_lbl.setVisible(bool(sub))
            self.hero_sub_lbl.setText(sub)

        if state == "state_5":
            self._set_shell_border("#FF453A", 2)
            self.eyebrow_lbl.setText("STATE 5  ·  17:00 UK CUTOFF")
            self.eyebrow_lbl.setStyleSheet("color: #FF6961; font-size: 11px; font-weight: 800; letter-spacing: 1.6px; background: transparent;")
            _set_hero(q_txt, q_sub)
            self.guardrail_box.setStyleSheet("QFrame#DeskGuardrailBox { background: rgba(255,69,58,0.09); border: 1px solid rgba(255,69,58,0.34); border-radius: 14px; }")
            self.guardrail_reason_lbl.setText("Session window closed.")
            self.guardrail_reason_lbl.show()
            self.guardrail_detail_lbl.setText("Setup cards are dimmed to protect your A-Game.")
            self.guardrail_detail_lbl.show()
            self.btn_start_eod.show()
            self.btn_study_override.setText("Unlock Grid (Study Only)")
            self.btn_study_override.show()
            self.guardrail_box.show()
            self.body_stack.setCurrentIndex(0)

        elif state == "state_4":
            self._set_shell_border("#FF453A", 2)
            pain = desk_data.get_pain_receipt_stats()
            pnl_part = "" if hide_d else f"  ·  £{pain['breach_pnl']:+,.0f}"
            receipt = f"Pain Receipt ({pain['breach_count']} stop breaches all-time):  {pain['breach_r']:+.2f}R{pnl_part}"
            self.eyebrow_lbl.setStyleSheet("color: #FF6961; font-size: 11px; font-weight: 800; letter-spacing: 1.6px; background: transparent;")
            self.guardrail_box.setStyleSheet("QFrame#DeskGuardrailBox { background: rgba(255,69,58,0.09); border: 1px solid rgba(255,69,58,0.36); border-radius: 14px; }")
            if cd["type"] == "hard_breach":
                self.eyebrow_lbl.setText("STATE 4  ·  HARD RULE BREACH LOCKOUT")
                _set_hero(q_txt, q_sub)
                rem = cd["remaining_seconds"]
                m, s = divmod(rem, 60)
                self.guardrail_reason_lbl.setText(cd["reason"])
                self.guardrail_reason_lbl.show()
                self.guardrail_detail_lbl.setText(receipt)
                self.guardrail_detail_lbl.show()
                self.cooldown_time_lbl.setText(f"{m:02d}:{s:02d}")
                self.cooldown_time_lbl.setStyleSheet("color: #FF6961; font-size: 34px; font-weight: 800; letter-spacing: 1.5px; border: none; background: transparent;")
                self.cooldown_time_lbl.show()
                self.cooldown_bar.setRange(0, max(1, cd["total_seconds"]))
                self.cooldown_bar.setValue(rem)
                self.cooldown_bar.setStyleSheet(
                    "QProgressBar { background: rgba(255,255,255,0.08); border: none; border-radius: 4px; }"
                    "QProgressBar::chunk { background: #FF453A; border-radius: 4px; }"
                )
                self.cooldown_bar.show()
                self.btn_override_banner.setText("Reset Cooldown")
            else:
                self.eyebrow_lbl.setText("STATE 4  ·  PATTERN INTERCEPTOR")
                _set_hero(q_txt or "Pause — repeated execution leak detected.", q_sub or cd["reason"])
                self.guardrail_reason_lbl.setText(cd["reason"])
                self.guardrail_reason_lbl.show()
                self.guardrail_detail_lbl.setText(receipt)
                self.guardrail_detail_lbl.show()
                self.btn_override_banner.setText("Acknowledge && Clear")
            self.btn_override_banner.show()
            self.guardrail_box.show()
            self.body_stack.setCurrentIndex(0)

        elif state == "state_3":
            self._set_shell_border("#FF9F0A", 2)
            self.eyebrow_lbl.setText("STATE 3  ·  POST-LOSS DOPAMINE GUARDRAIL")
            self.eyebrow_lbl.setStyleSheet("color: #FFD60A; font-size: 11px; font-weight: 800; letter-spacing: 1.6px; background: transparent;")
            _set_hero(q_txt, q_sub)
            rem = cd["remaining_seconds"]
            m, s = divmod(rem, 60)
            self.guardrail_box.setStyleSheet("QFrame#DeskGuardrailBox { background: rgba(255,159,10,0.09); border: 1px solid rgba(255,159,10,0.36); border-radius: 14px; }")
            self.guardrail_reason_lbl.setText("Post-Loss Recovery Timer")
            self.guardrail_reason_lbl.show()
            self.guardrail_detail_lbl.setText("Let adrenaline clear before stalking another setup.")
            self.guardrail_detail_lbl.show()
            self.cooldown_time_lbl.setText(f"{m:02d}:{s:02d}")
            self.cooldown_time_lbl.setStyleSheet("color: #FFD60A; font-size: 34px; font-weight: 800; letter-spacing: 1.5px; border: none; background: transparent;")
            self.cooldown_time_lbl.show()
            self.cooldown_bar.setRange(0, max(1, cd["total_seconds"]))
            self.cooldown_bar.setValue(rem)
            self.cooldown_bar.setStyleSheet(
                "QProgressBar { background: rgba(255,255,255,0.08); border: none; border-radius: 4px; }"
                "QProgressBar::chunk { background: #FF9F0A; border-radius: 4px; }"
            )
            self.cooldown_bar.show()
            self.btn_override_banner.setText("Reset Timer")
            self.btn_override_banner.show()
            self.guardrail_box.show()
            self.body_stack.setCurrentIndex(0)

        elif state == "state_2":
            self._set_shell_border("#0A84FF", 2)
            self.stalk_mantra_lbl.setVisible(bool(q_txt))
            self.stalk_mantra_lbl.setText(q_txt)
            if hasattr(self, "stalk_mantra_sub"):
                self.stalk_mantra_sub.setVisible(bool(q_sub))
                self.stalk_mantra_sub.setText(q_sub)
            self.body_stack.setCurrentIndex(1)

        else:
            if curf["phase"] == "warning":
                self._set_shell_border("#FF9F0A", 2)
                self.eyebrow_lbl.setText("HUNTING  ·  16:30 PRE-CUTOFF WARNING")
                self.eyebrow_lbl.setStyleSheet("color: #FFD60A; font-size: 11px; font-weight: 800; letter-spacing: 1.6px; background: transparent;")
            else:
                self._set_shell_border("transparent", 0)
                self.eyebrow_lbl.setText("HUNTING  ·  FLAT")
                self.eyebrow_lbl.setStyleSheet("color: #64D2FF; font-size: 11px; font-weight: 800; letter-spacing: 1.6px; background: transparent;")

            _set_hero(q_txt, q_sub)

            if curf["phase"] == "cutoff" and self._study_override_after_cutoff:
                self.guardrail_box.setStyleSheet("QFrame#DeskGuardrailBox { background: rgba(255,255,255,0.04); border: 1px solid rgba(255,255,255,0.10); border-radius: 14px; }")
                self.guardrail_detail_lbl.setText("Study Override active (past 17:00 UK cutoff).")
                self.guardrail_detail_lbl.show()
                self.btn_study_override.setText("Re-Lock 5PM Cutoff")
                self.btn_study_override.show()
                self.guardrail_box.show()

            self.body_stack.setCurrentIndex(0)

        if prev_state != state and state in ("state_5", "state_1"):
            self._rebuild_setup_grid()

    def _set_shell_border(self, color: str, width: int):
        if width <= 0:
            self.shell.setStyleSheet("QFrame#DeskHubShell { background-color: #0B0C0E; border: none; }")
        else:
            self.shell.setStyleSheet(
                f"QFrame#DeskHubShell {{ background-color: #0B0C0E; border: {width}px solid {color}; }}"
            )

    def _on_second_tick(self):
        from PySide6.QtWidgets import QApplication
        if (not self.isVisible()) or (QApplication.activeModalWidget() is not None):
            return
        self._update_status_capsule()
        if self._current_visual_state == "state_2":
            self._update_stalk_clipboard_badge()
        rot_mins = int(database.get_setting("desk_quotes_rotate_mins", "0") or "0")
        if rot_mins > 0:
            self._rotate_elapsed_secs += 1
            if self._rotate_elapsed_secs >= rot_mins * 60:
                self._rotate_elapsed_secs = 0
                self._quote_idx += 1
        self._apply_adaptive_state()

    def _rebuild_setup_grid(self):
        clear_layout(self.grid_layout)
        for c in range(4):
            self.grid_layout.setColumnStretch(c, 0)

        raw_cards = desk_data.get_desk_setup_cards()
        dimmed = self._current_visual_state == "state_5"

        if not raw_cards:
            empty = QLabel("No Playbook Setups yet. Click '+ New Setup' above to create your first setup.")
            empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
            empty.setStyleSheet("color: #8E8E93; font-size: 14px; padding: 60px; background: transparent;")
            self.grid_layout.addWidget(empty, 0, 0)
            return

        longs = [c for c in raw_cards if classify_setup_direction(c["title"], c.get("schematic")) == "Long"]
        shorts = [c for c in raw_cards if classify_setup_direction(c["title"], c.get("schematic")) == "Short"]

        cur_row = 0
        for label_txt, dot_col, group in (("LONG SETUPS", "#30D158", longs), ("SHORT SETUPS", "#FF6961", shorts)):
            if not group:
                continue
            hdr = QLabel(f"●  {label_txt}")
            hdr.setStyleSheet(
                f"color: {dot_col}; font-size: 11px; font-weight: 800; letter-spacing: 1.2px; "
                f"padding-top: {'14px' if cur_row > 0 else '2px'}; padding-bottom: 2px; background: transparent;"
            )
            self.grid_layout.addWidget(hdr, cur_row, 0, 1, 3, Qt.AlignmentFlag.AlignLeft)
            cur_row += 1

            for idx, cdata in enumerate(group):
                r, c = divmod(idx, 3)
                card = SetupBentoCard(cdata, dimmed=dimmed)
                card.stalk_requested.connect(self._enter_stalking_mode)
                card.edit_requested.connect(self.open_playbook_requested.emit)
                card.design_requested.connect(self._open_schematic_builder_for_card)
                self.grid_layout.addWidget(card, cur_row + r, c, Qt.AlignmentFlag.AlignTop)
            cur_row += (len(group) + 2) // 3

    def _on_pin_all_schematics(self):
        pinned = desk_data.sync_all_playbook_schematics_to_blueprints(refresh_existing_schematics=True)
        self._flash_toast(f"Synced uniform schematic blueprints to {pinned} Playbook setup(s)." if pinned > 0 else "Refreshed & synced all TradeBook schematic blueprints to Playbook.")

    def _open_schematic_builder_for_card(self, card_data: dict):
        pb_id = int(card_data["id"])
        dlg = SchematicBuilderDialog(card_data["title"], card_data.get("schematic"), parent=self)
        if dlg.exec() == QDialog.DialogCode.Accepted and dlg.result_schematic() is not None:
            desk_data.save_playbook_schematic(pb_id, dlg.result_schematic(), pin_to_playbook=True)
            self._flash_toast(f"Saved & synced blueprint for '{card_data['title']}' in Desk Hub and Playbook.")
            self.refresh_all()

    def _open_stalk_schematic_builder(self):
        if not self._active_stalk_payload:
            return
        pb_id = int(self._active_stalk_payload["id"])
        dlg = SchematicBuilderDialog(self._active_stalk_payload["title"], self._active_stalk_payload.get("schematic"), parent=self)
        if dlg.exec() == QDialog.DialogCode.Accepted and dlg.result_schematic() is not None:
            desk_data.save_playbook_schematic(pb_id, dlg.result_schematic(), pin_to_playbook=True)
            self._load_stalk_variant(pb_id); self._rebuild_setup_grid()

    def _enter_stalking_mode(self, master_card_data: dict):
        if self._current_visual_state == "state_5":
            self._flash_toast("17:00 UK Cutoff reached. Click 'Unlock Grid (Study Only)' if you are reviewing.", warn=True); return
        if self._current_visual_state == "state_4":
            cd = desk_data.get_active_cooldown()
            if cd and cd["type"] == "hard_breach":
                self._flash_toast("Hard Rule Breach cooldown active. Step away until the timer completes.", warn=True); return
        self._active_stalk_master = master_card_data
        last_sym = database.get_setting("last_symbol", "ES") or "ES"
        idx = self.ql_symbol.findText(last_sym, Qt.MatchFlag.MatchFixedString)
        self.ql_symbol.setCurrentIndex(idx) if idx >= 0 else self.ql_symbol.setEditText(last_sym)
        self.ql_side_pills.set_value(classify_setup_direction(master_card_data["title"], master_card_data.get("schematic")))
        self._rebuild_quick_log_sections(preserve_values=False)
        for _sec, w in self._ql_section_widgets.values(): w.set_value("")
        if hasattr(self, "stalk_warn_lbl"): self.stalk_warn_lbl.hide()
        if hasattr(self, "stalk_note_edit"): self.stalk_note_edit.clear()
        self._update_status_capsule(); self._update_stalk_clipboard_badge()
        self._load_stalk_variant(int(master_card_data["id"]))

    def _load_stalk_variant(self, target_pb_id: int):
        if not self._active_stalk_master:
            return
        master_id = int(self._active_stalk_master["id"])
        fallback_pid = master_id if target_pb_id != master_id else None
        payload = desk_data.get_setup_stalk_payload(target_pb_id, fallback_parent_id=fallback_pid)
        if not payload:
            return
        self._active_stalk_payload = payload

        self.stalk_title_lbl.setText(payload["title"])
        self.stalk_schematic_canvas.set_setup(payload["title"], payload.get("schematic"))
        self.stalk_bp_canvas.set_image_rel_path(payload.get("blueprint_rel_path") or "")

        self.stalk_visual_stack.setCurrentIndex(0)
        if self.stalk_bp_canvas.has_pixmap():
            self.btn_stalk_mode.setText("View Real Chart")
            self.btn_stalk_mode.show()
            self.btn_stalk_lightbox.show()
        else:
            self.btn_stalk_mode.hide()
            self.btn_stalk_lightbox.hide()

        subs = self._active_stalk_master.get("sub_variants") or []
        clear_layout(self.variant_pills_flow)
        if subs:
            self.variant_box.show()
            opts = [(master_id, f"{self._active_stalk_master['title']} (Master)")] + [
                (int(s["id"]), f"↳ {s['title']}") for s in subs
            ]
            for pid, lbl in opts:
                sel = pid == target_pb_id
                b = QPushButton(_esc_amp(lbl))
                b.setCursor(Qt.CursorShape.PointingHandCursor)
                b.setStyleSheet(
                    f"QPushButton {{ background: {'#0A84FF' if sel else 'rgba(255,255,255,0.06)'}; "
                    f"color: {'#FFFFFF' if sel else '#D0D3DC'}; "
                    f"border: 1px solid {'#5AC8FA' if sel else 'rgba(255,255,255,0.12)'}; "
                    "border-radius: 8px; padding: 5px 10px; font-size: 12px; font-weight: 600; }"
                    "QPushButton:hover { background: rgba(10,132,255,0.35); color: #FFFFFF; }"
                )
                b.clicked.connect(lambda _=False, _id=pid: self._load_stalk_variant(_id))
                self.variant_pills_flow.addWidget(b)
        else:
            self.variant_box.hide()

        clear_layout(self.stalk_chk_layout)
        self._stalk_checks = []
        rules = payload.get("checklist") or []
        if not rules:
            lbl = QLabel("No execution checklist rules added yet. Add them in Playbook to display here.")
            lbl.setStyleSheet("color: #7D8291; font-size: 13px; background: transparent;")
            lbl.setWordWrap(True)
            self.stalk_chk_layout.addWidget(lbl)
        else:
            for idx, r in enumerate(rules, 1):
                rtxt = (r.get("rule_text") or "").strip()
                if not rtxt:
                    continue
                cb = QCheckBox(f"{idx}.  {_esc_amp(rtxt)}")
                cb.setCursor(Qt.CursorShape.PointingHandCursor)
                cb.setStyleSheet('QCheckBox { color: #F5F5F7; font-size: 15px; font-weight: 600; spacing: 12px; background: rgba(255,255,255,0.045); border: 1px solid rgba(255,255,255,0.11); border-radius: 10px; padding: 12px 14px; }QCheckBox:hover { background: rgba(255,255,255,0.08); border: 1px solid rgba(255,255,255,0.22); }QCheckBox:checked { color: #8FF0A4; border: 1.5px solid #30D158; background: rgba(48,209,88,0.14); }QCheckBox::indicator { width: 20px; height: 20px; border-radius: 10px; border: 2px solid rgba(255,255,255,0.34); background: rgba(0,0,0,0.35); }QCheckBox::indicator:checked { background: #30D158; border: 2px solid #8FF0A4; }')
                self._stalk_checks.append((rtxt, cb))
                self.stalk_chk_layout.addWidget(cb)

        clear_layout(self.stalk_rules_layout)
        sections = [s for s in (payload.get("sections") or []) if (s.get("content") or "").strip()]
        if sections:
            self.rules_section_wrap.show()
            for sec in sections:
                box = QFrame()
                box.setStyleSheet(
                    ".QFrame { background: rgba(255,255,255,0.03); border: 1px solid rgba(255,255,255,0.07); border-radius: 9px; }"
                )
                svl = QVBoxLayout(box)
                svl.setContentsMargins(12, 9, 12, 9)
                svl.setSpacing(4)
                st = QLabel(sec["title"])
                st.setStyleSheet("color: #64D2FF; font-size: 12px; font-weight: 700; background: transparent;")
                sc = QLabel(sec["content"].strip())
                sc.setWordWrap(True)
                sc.setStyleSheet("color: #D8D8DF; font-size: 12px; background: transparent;")
                svl.addWidget(st)
                svl.addWidget(sc)
                self.stalk_rules_layout.addWidget(box)
        else:
            self.rules_section_wrap.hide()

        self._apply_adaptive_state()

    def _toggle_stalk_visual_mode(self):
        if self.stalk_visual_stack.currentIndex() == 0:
            self.stalk_visual_stack.setCurrentIndex(1)
            self.btn_stalk_mode.setText("View Schematic")
        else:
            self.stalk_visual_stack.setCurrentIndex(0)
            self.btn_stalk_mode.setText("View Real Chart")

    def _exit_stalking_mode(self):
        self._active_stalk_master = None
        self._active_stalk_payload = None
        self._apply_adaptive_state()

    def _collect_stalk_checklist(self) -> dict[str, bool]:
        return {rid: cb.isChecked() for rid, cb in self._stalk_checks}

    def _on_stood_down(self):
        reps = desk_data.increment_patience_reps()
        self._active_stalk_master = None
        self._active_stalk_payload = None
        self._flash_toast(f"Disciplined stand-down logged. Patience Reps today: {reps}.")
        self.refresh_all()

    def _on_log_missed(self):
        if not self._active_stalk_payload:
            return
        note = self.stalk_note_edit.text().strip() if hasattr(self, "stalk_note_edit") else ""
        res = desk_data.save_desk_missed_setup(int(self._active_stalk_payload["id"]), self.ql_symbol.currentText().strip().upper() or "ES", self.ql_side_pills.value() or "Long", checklist_results=self._collect_stalk_checklist(), quick_note=note)
        self._active_stalk_master = self._active_stalk_payload = None
        self._flash_toast(f"Saved Missed Setup draft (#{res['trade_id']}){' · ' + res['chart_msg'] if res['chart_msg'] else ''}.")
        self.trade_logged.emit(int(res["trade_id"])); self.refresh_all()

    def _on_save_inline_quick_log(self):
        if not self._active_stalk_payload: return
        vals: dict[str, str] = {}; missing: list[str] = []
        for skey, (sec, w) in self._ql_section_widgets.items():
            v = (w.value() or "").strip(); vals[skey] = v
            if not v: missing.append(sec.get("title") or skey)
        if missing:
            if hasattr(self, "stalk_warn_lbl"):
                self.stalk_warn_lbl.setText(f"Select {', '.join(missing)} before logging."); self.stalk_warn_lbl.show()
            return
        if hasattr(self, "stalk_warn_lbl"): self.stalk_warn_lbl.hide()
        note = self.stalk_note_edit.text().strip() if hasattr(self, "stalk_note_edit") else ""
        res = desk_data.save_desk_quick_log(
            playbook_id=int(self._active_stalk_payload["id"]),
            symbol=self.ql_symbol.currentText().strip().upper() or "ES",
            direction=self.ql_side_pills.value() or "Long",
            entry_timing=vals.get("entry", ""), stop_integrity=vals.get("stop", ""), hold_outcome=vals.get("outcome", ""),
            checklist_results=self._collect_stalk_checklist(), quick_note=note,
        )
        self._active_stalk_master = self._active_stalk_payload = None
        self._flash_toast(f"Live Capture saved as Needs Review draft (#{res['trade_id']}){' · ' + res['chart_msg'] if res['chart_msg'] else ''}.")
        self.trade_logged.emit(int(res["trade_id"])); self.refresh_all()
        alerts = res.get("alerts") or []
        if alerts:
            dlg = TiltInterceptorDialog(alerts, parent=self)
            dlg.hide_dollars_requested.connect(lambda: self._on_r_only_toggled(True))
            dlg.exec(); self.refresh_all()

    def _open_stalk_blueprint_lightbox(self):
        if not self._active_stalk_payload:
            return
        bp = self._active_stalk_payload.get("blueprint_record")
        if not bp:
            return
        from lightbox import ChartStudyLightbox
        dlg = ChartStudyLightbox(
            [bp],
            start_index=0,
            blueprint_record=bp,
            default_playbook_id=int(self._active_stalk_payload["id"]),
            parent=self,
        )
        dlg.exec()

    def _on_r_only_toggled(self, checked: bool):
        database.set_setting("hide_dollars", "1" if checked else "0")
        self._sync_r_only_button()
        self._apply_adaptive_state()
        self.hide_dollars_changed.emit(checked)

    def _on_lock_session_clicked(self):
        sess = desk_data.get_today_session()
        currently_locked = bool(sess.get("locked_in"))
        if not currently_locked:
            ans = QMessageBox.question(
                self,
                "Pre-Flight Session Lock",
                "Confirm Pre-Flight Check:\n\n"
                "• Broker & TradingView P&L column is hidden\n"
                "• Trading ONLY Playbook setups with hard stops\n"
                "• Hard 17:00 UK session cutoff active\n\n"
                "Lock in today's session?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
            )
            if ans == QMessageBox.StandardButton.Yes:
                desk_data.set_session_locked_in(True)
                self._flash_toast("Session locked in. Stay patient — wait for your exact trigger.")
        else:
            desk_data.set_session_locked_in(False)
        self._sync_lock_session_button()

    def _on_open_pending_review(self):
        pending = database.get_pending_review_trade_ids()
        self.open_review_requested.emit(pending[0] if pending else 0)

    def _toggle_study_override(self):
        self._study_override_after_cutoff = not self._study_override_after_cutoff
        self._apply_adaptive_state()
        self._rebuild_setup_grid()

    def _shuffle_hunting_quote(self):
        self._quote_idx += 1
        self._rotate_elapsed_secs = 0
        self._apply_adaptive_state()

    def _open_quote_vault(self):
        dlg = QuoteVaultDialog(self)
        dlg.exec()
        self._apply_adaptive_state()

    def _on_banner_action_clicked(self):
        cd = desk_data.get_active_cooldown()
        if not cd:
            return
        if cd["type"] == "pattern_warning":
            desk_data.clear_cooldown()
            self.refresh_all()
            return
        ans = QMessageBox.question(
            self,
            "Reset Cooldown",
            "Only reset this cooldown if you were testing TradeBook.\nNever bypass a live tilt or post-loss guardrail.\n\nClear active cooldown?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
        )
        if ans == QMessageBox.StandardButton.Yes:
            desk_data.clear_cooldown()
            self.refresh_all()

    def _flash_toast(self, message: str, warn: bool = False):
        if warn:
            self.toast_lbl.setStyleSheet(
                "QLabel { background: rgba(255,159,10,0.16); color: #FFD60A; border: 1px solid rgba(255,159,10,0.45); "
                "border-radius: 10px; padding: 7px 16px; font-size: 12px; font-weight: 600; }"
            )
        else:
            self.toast_lbl.setStyleSheet(
                "QLabel { background: rgba(48,209,88,0.14); color: #6EE794; border: 1px solid rgba(48,209,88,0.38); "
                "border-radius: 10px; padding: 7px 16px; font-size: 12px; font-weight: 600; }"
            )
        self.toast_lbl.setText(message)
        self.toast_lbl.show()
        QTimer.singleShot(5500, self.toast_lbl.hide)

    def _open_active_setup_in_playbook(self):
        if not self._active_stalk_payload:
            return
        pid = int(self._active_stalk_payload["id"])
        self._exit_stalking_mode()
        self.open_playbook_requested.emit(pid)

    @staticmethod
    def _style_stalk_pills(container: QWidget, tone_map: dict[str, str], min_h: int = 42, font_px: int = 14):
        palette = {"green": ("#248A3D", "#30D158"), "red": ("#C9342B", "#FF6961"), "amber": ("#B26A00", "#FF9F0A"), "blue": ("#0A84FF", "#5AC8FA")}
        for btn in container.findChildren(QPushButton):
            txt = (btn.text() or "").replace("&&", "&").strip()
            bg, bd = palette.get(tone_map.get(txt, "blue"), palette["blue"])
            btn.setMinimumHeight(min_h)
            btn.setStyleSheet(
                f"QPushButton {{ background: rgba(255,255,255,0.05); color: #D2D5DF; border: 1px solid rgba(255,255,255,0.13); border-radius: 9px; padding: 6px 12px; font-size: {font_px}px; font-weight: 600; }}"
                "QPushButton:hover { background: rgba(255,255,255,0.11); color: #FFFFFF; border: 1px solid rgba(255,255,255,0.26); }"
                f"QPushButton:checked {{ background: {bg}; color: #FFFFFF; border: 1.5px solid {bd}; font-weight: 700; }}"
            )

    def _update_stalk_clipboard_badge(self):
        if not hasattr(self, "stalk_clip_lbl"):
            return
        ready, msg = desk_data.get_clipboard_chart_status()
        self.stalk_clip_lbl.setText(msg)
        self.stalk_clip_lbl.setStyleSheet(
            "QLabel { background: rgba(48,209,88,0.12); color: #6EE794; border: 1px solid rgba(48,209,88,0.38); border-radius: 8px; padding: 6px 10px; font-size: 12px; font-weight: 600; }"
            if ready else
            "QLabel { background: rgba(255,255,255,0.03); color: #8E8E93; border: 1px solid rgba(255,255,255,0.08); border-radius: 8px; padding: 6px 10px; font-size: 12px; font-weight: 500; }"
        )

    def _on_escape_pressed(self):
        if self._active_stalk_payload is not None:
            self._exit_stalking_mode()

    def _rebuild_quick_log_sections(self, preserve_values: bool = True):
        prev_vals = {k: w.value() for k, (_s, w) in (getattr(self, "_ql_section_widgets", None) or {}).items()} if preserve_values else {}
        if hasattr(self, "stalk_streak_lbl") and self.stalk_streak_lbl is not None:
            self.stalk_streak_lbl.hide(); self.stalk_streak_lbl.setParent(self)
        clear_layout(self.ql_sections_layout)
        self._ql_section_widgets = {}; self.ql_entry_pills = self.ql_stop_pills = self.ql_outcome_pills = None
        streak_mounted = False

        for sec in desk_data.get_quick_log_config().get("sections") or []:
            if not sec.get("enabled", True): continue
            opts = sec.get("options") or []
            if not opts: continue
            skey = sec["key"]; labels = [o["label"] for o in opts]; tones = {o["label"]: o.get("tone", "blue") for o in opts}
            card = QFrame(); card.setObjectName("QuickSectionCard")
            fl = QVBoxLayout(card); fl.setContentsMargins(12, 10, 12, 11); fl.setSpacing(8)
            hl = QHBoxLayout()
            lbl = QLabel((sec.get("title") or skey).upper()); lbl.setStyleSheet("color: #A1A6B4; font-size: 11px; font-weight: 800; letter-spacing: 0.8px; border: none; background: transparent;")
            hl.addWidget(lbl); hl.addStretch()
            if skey == "stop" and hasattr(self, "stalk_streak_lbl"):
                hl.addWidget(self.stalk_streak_lbl); self.stalk_streak_lbl.show(); streak_mounted = True
            fl.addLayout(hl)
            w = PillSelectorRow(labels, tone_map=tones, compact=True) if len(labels) <= 3 else GridPillSelector(labels, tone_map=tones, columns=2)
            w.set_value(prev_vals.get(skey, ""))
            w.value_changed.connect(lambda _v: self.stalk_warn_lbl.hide() if hasattr(self, "stalk_warn_lbl") else None)
            self._style_stalk_pills(w, tones, min_h=40, font_px=14)
            fl.addWidget(w); self.ql_sections_layout.addWidget(card); self._ql_section_widgets[skey] = (sec, w)
            if skey == "entry": self.ql_entry_pills = w
            elif skey == "stop": self.ql_stop_pills = w
            elif skey == "outcome": self.ql_outcome_pills = w

        self.ql_sections_layout.addStretch(1)
        if not streak_mounted and hasattr(self, "stalk_streak_lbl"):
            self.stalk_streak_lbl.hide()

    def _open_quick_log_customizer(self):
        from quick_log_editor import QuickLogCustomizerDialog
        if QuickLogCustomizerDialog(parent=self).exec() == QDialog.DialogCode.Accepted:
            self._rebuild_quick_log_sections(preserve_values=True)
            self._update_status_capsule()
