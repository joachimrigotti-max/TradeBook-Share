from __future__ import annotations

from PySide6.QtCore import Qt, Signal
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
    QMessageBox,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

import database
import v40_data
from blueprint_card import load_lossless_pixmap
from evolution_widget import clear_layout
from ui_widgets import FlowLayout


def _pill_style(checked: bool, accent: str = "#0A84FF") -> str:
    if checked:
        return (
            f"QPushButton {{ background-color: {accent}; color: #FFFFFF; "
            f"border: 1px solid rgba(255,255,255,0.42); border-radius: 7px; "
            f"padding: 4px 10px; font-size: 11px; font-weight: 600; }}"
        )
    return (
        "QPushButton { background-color: rgba(255,255,255,0.05); color: #D8D8DF; "
        "border: 1px solid rgba(255,255,255,0.14); border-radius: 7px; "
        "padding: 4px 10px; font-size: 11px; font-weight: 600; }"
        "QPushButton:hover { background-color: rgba(255,255,255,0.12); color: #FFFFFF; }"
    )


class ConfluencePickerWidget(QWidget):
    """Blank-slate multi-select confluence picker with instant inline '+ Add'."""

    selection_changed = Signal(list)

    def __init__(self, selected_ids: list[int] | None = None, parent=None):
        super().__init__(parent)
        self.setObjectName("TransparentWrap")
        self._selected: set[int] = {int(x) for x in (selected_ids or []) if x}

        vl = QVBoxLayout(self)
        vl.setContentsMargins(0, 0, 0, 0)
        vl.setSpacing(7)

        add_row = QHBoxLayout()
        add_row.setSpacing(6)
        self.add_edit = QLineEdit()
        self.add_edit.setPlaceholderText("Add confluence (e.g. Weekly VAL, VWAP, HVR) & press Return...")
        self.add_edit.returnPressed.connect(self._on_add)
        btn_add = QPushButton("+ Add")
        btn_add.setObjectName("SecondaryButton")
        btn_add.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_add.clicked.connect(self._on_add)
        add_row.addWidget(self.add_edit, 1)
        add_row.addWidget(btn_add)
        vl.addLayout(add_row)

        self.chips_wrap = QWidget()
        self.chips_wrap.setObjectName("TransparentWrap")
        self.chips_layout = FlowLayout(self.chips_wrap, margin=0, h_spacing=6, v_spacing=6)
        vl.addWidget(self.chips_wrap)

        self.reload()

    def set_selected_ids(self, ids: list[int]):
        self._selected = {int(x) for x in (ids or []) if x}
        self.reload()

    def selected_ids(self) -> list[int]:
        return sorted(self._selected)

    def reload(self):
        clear_layout(self.chips_layout)
        items = v40_data.get_all_confluences()
        if not items:
            lbl = QLabel("No confluences yet — type one above as you review charts to build your own bank.")
            lbl.setObjectName("CardMeta")
            lbl.setWordWrap(True)
            self.chips_layout.addWidget(lbl)
            return

        for c in items:
            cid = c["id"]
            is_on = cid in self._selected
            btn = QPushButton(c["name"].replace("&", "&&"))
            btn.setCheckable(True)
            btn.setChecked(is_on)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.setStyleSheet(_pill_style(is_on))
            btn.clicked.connect(lambda _=False, _cid=cid: self._toggle(_cid))
            self.chips_layout.addWidget(btn)

    def _toggle(self, cid: int):
        if cid in self._selected:
            self._selected.remove(cid)
        else:
            self._selected.add(cid)
        self.reload()
        self.selection_changed.emit(self.selected_ids())

    def _on_add(self):
        name = self.add_edit.text().strip()
        if not name:
            return
        cid = v40_data.create_confluence_if_missing(name)
        if cid:
            self._selected.add(cid)
        self.add_edit.clear()
        self.reload()
        self.selection_changed.emit(self.selected_ids())


class ConfluenceFilterBar(QFrame):
    """Compact multi-select Confluence filter bar with Match ALL / Match ANY toggle."""

    filter_changed = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("QuickSectionCard")
        self._selected: set[int] = set()
        self._match_all: bool = True

        vl = QVBoxLayout(self)
        vl.setContentsMargins(10, 8, 10, 8)
        vl.setSpacing(6)

        top = QHBoxLayout()
        top.setSpacing(8)
        hdr = QLabel("CONFLUENCE FILTERS (MULTI-SELECT)")
        hdr.setObjectName("MetricLabel")

        self.btn_mode = QPushButton("Match: ALL")
        self.btn_mode.setObjectName("SubtleMiniBtn")
        self.btn_mode.setCheckable(True)
        self.btn_mode.setChecked(True)
        self.btn_mode.setToolTip("ALL = chart/trade must have every selected confluence. ANY = at least one.")
        self.btn_mode.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_mode.toggled.connect(self._on_mode_toggled)

        self.btn_clear = QPushButton("Clear")
        self.btn_clear.setObjectName("SubtleMiniBtn")
        self.btn_clear.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_clear.clicked.connect(self.clear_selection)

        top.addWidget(hdr)
        top.addStretch()
        top.addWidget(self.btn_mode)
        top.addWidget(self.btn_clear)
        vl.addLayout(top)

        self.chips_wrap = QWidget()
        self.chips_wrap.setObjectName("TransparentWrap")
        self.chips_layout = FlowLayout(self.chips_wrap, margin=0, h_spacing=6, v_spacing=5)
        vl.addWidget(self.chips_wrap)

        self.reload()

    def selected_ids(self) -> list[int]:
        return sorted(self._selected)

    def match_all(self) -> bool:
        return self._match_all

    def clear_selection(self):
        if self._selected:
            self._selected.clear()
            self.reload()
            self.filter_changed.emit()

    def _on_mode_toggled(self, checked: bool):
        self._match_all = checked
        self.btn_mode.setText("Match: ALL" if checked else "Match: ANY")
        if self._selected:
            self.filter_changed.emit()

    def reload(self):
        clear_layout(self.chips_layout)
        items = v40_data.get_all_confluences()
        valid_ids = {c["id"] for c in items}
        self._selected &= valid_ids
        self.btn_clear.setEnabled(bool(self._selected))

        if not items:
            lbl = QLabel("No confluences created yet — add them inside Trade Review, Lightbox (Confluences), or Settings.")
            lbl.setObjectName("CardMeta")
            self.chips_layout.addWidget(lbl)
            return

        for c in items:
            cid = c["id"]
            is_on = cid in self._selected
            btn = QPushButton(c["name"].replace("&", "&&"))
            btn.setCheckable(True)
            btn.setChecked(is_on)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.setStyleSheet(_pill_style(is_on, "#0A84FF"))
            btn.clicked.connect(lambda _=False, _cid=cid: self._toggle(_cid))
            self.chips_layout.addWidget(btn)

    def _toggle(self, cid: int):
        if cid in self._selected:
            self._selected.remove(cid)
        else:
            self._selected.add(cid)
        self.reload()
        self.filter_changed.emit()


class ConfluenceTagDialog(QDialog):
    """Fast popup from Lightbox to tag any Trade chart or untraded Playbook chart with Confluences."""

    def __init__(self, image_id: int, trade_id: int | None = None, parent=None):
        super().__init__(parent)
        self._image_id = int(image_id or 0)
        self._trade_id = int(trade_id) if trade_id else None
        self.setObjectName("ChannelManagerDialog")
        self.setWindowTitle("Tag Confluences")
        self.setModal(True)
        self.resize(520, 360)

        existing = set()
        if self._image_id > 0:
            existing.update(v40_data.get_image_confluence_ids(self._image_id))
        if self._trade_id:
            existing.update(v40_data.get_trade_confluence_ids(self._trade_id))

        vl = QVBoxLayout(self)
        vl.setContentsMargins(18, 16, 18, 16)
        vl.setSpacing(10)

        hdr = QLabel("Chart Confluences")
        hdr.setStyleSheet("color: #F5F5F7; font-size: 16px; font-weight: 700; background: transparent;")
        sub = QLabel(
            "Select all confluences present on this chart (or type a new one). "
            + ("Syncs directly to the trade & Analytics." if self._trade_id else "Saved to this untraded Playbook chart for filtered review.")
        )
        sub.setObjectName("CardMeta")
        sub.setWordWrap(True)
        vl.addWidget(hdr)
        vl.addWidget(sub)

        self.picker = ConfluencePickerWidget(list(existing))
        vl.addWidget(self.picker, 1)

        ft = QHBoxLayout()
        ft.addStretch()
        b_cancel = QPushButton("Cancel")
        b_cancel.setObjectName("SecondaryButton")
        b_cancel.setCursor(Qt.CursorShape.PointingHandCursor)
        b_cancel.clicked.connect(self.reject)
        b_save = QPushButton("Save Confluences")
        b_save.setObjectName("PrimaryButton")
        b_save.setCursor(Qt.CursorShape.PointingHandCursor)
        b_save.clicked.connect(self._save)
        ft.addWidget(b_cancel)
        ft.addWidget(b_save)
        vl.addLayout(ft)

    def _save(self):
        ids = self.picker.selected_ids()
        if self._image_id > 0:
            v40_data.set_image_confluences(self._image_id, ids)
        if self._trade_id:
            v40_data.set_trade_confluences(self._trade_id, ids)
        self.accept()


class SendToPlaybookDialog(QDialog):
    def __init__(self, image_id: int, default_playbook_id: int | None = None, default_caption: str = "", parent=None):
        super().__init__(parent)
        self._image_id = int(image_id)
        self.created_image_id: int = 0
        self.created_playbook_id: int = 0
        self.setObjectName("ChannelManagerDialog")
        self.setWindowTitle("Send Chart to Playbook")
        self.setModal(True)
        self.resize(560, 490)

        vl = QVBoxLayout(self)
        vl.setContentsMargins(20, 18, 20, 16)
        vl.setSpacing(10)

        hdr = QLabel("Send Chart to Playbook")
        hdr.setStyleSheet("color: #F5F5F7; font-size: 16px; font-weight: 700; background: transparent;")
        sub = QLabel("Copies the lossless chart, vector annotations, date stamp, and all selected confluences directly into Playbook.")
        sub.setObjectName("CardMeta"); sub.setWordWrap(True)
        vl.addWidget(hdr); vl.addWidget(sub)

        l_pb = QLabel("TARGET PLAYBOOK SETUP (OR PARENT FOR NEW SUB-VARIANT)"); l_pb.setObjectName("MetricLabel"); vl.addWidget(l_pb)
        self.pb_combo = QComboBox()
        try:
            from trade_editor import build_hierarchical_playbooks
            items = build_hierarchical_playbooks()
        except Exception:
            items = [(int(pb["id"]), pb["title"]) for pb in database.get_all_playbooks()]
        for pid, lbl in items:
            self.pb_combo.addItem(lbl, int(pid))
        if default_playbook_id is not None:
            idx = self.pb_combo.findData(int(default_playbook_id))
            if idx >= 0:
                self.pb_combo.setCurrentIndex(idx)
        vl.addWidget(self.pb_combo)

        l_cat = QLabel("DESTINATION IN PLAYBOOK"); l_cat.setObjectName("MetricLabel"); vl.addWidget(l_cat)
        cat_row = QHBoxLayout(); cat_row.setSpacing(8)
        self.cat_group = QButtonGroup(self); self.cat_group.setExclusive(True)
        self.btn_example = QPushButton("Textbook Example"); self.btn_example.setObjectName("AnnToolPill"); self.btn_example.setCheckable(True); self.btn_example.setChecked(True); self.btn_example.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_trap = QPushButton("Trap & Fakeout"); self.btn_trap.setObjectName("AnnToolPill"); self.btn_trap.setCheckable(True); self.btn_trap.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_variant = QPushButton("↳ New Sub-Variant"); self.btn_variant.setObjectName("AnnToolPill"); self.btn_variant.setCheckable(True); self.btn_variant.setCursor(Qt.CursorShape.PointingHandCursor)
        for b in (self.btn_example, self.btn_trap, self.btn_variant):
            self.cat_group.addButton(b); cat_row.addWidget(b, 1)
        vl.addLayout(cat_row)

        self.variant_box = QFrame()
        self.variant_box.setStyleSheet(".QFrame { background: rgba(10,132,255,0.08); border: 1px solid rgba(10,132,255,0.34); border-radius: 10px; }")
        vbl = QVBoxLayout(self.variant_box); vbl.setContentsMargins(12, 10, 12, 10); vbl.setSpacing(6)
        v_lbl = QLabel("NEW SUB-VARIANT NAME (CREATED UNDER SELECTED SETUP)"); v_lbl.setObjectName("MetricLabel")
        self.variant_name_edit = QLineEdit(); self.variant_name_edit.setPlaceholderText("e.g. Bullish BOS + VWAP Reclaim / NY Open Sweep")
        self.chk_variant_bp = QCheckBox("Also pin this chart as the new Sub-Variant's Master Blueprint")
        self.chk_variant_bp.setChecked(True); self.chk_variant_bp.setCursor(Qt.CursorShape.PointingHandCursor)
        self.chk_variant_bp.setStyleSheet("QCheckBox { color: #D8D8DF; font-size: 12px; spacing: 7px; background: transparent; }")
        vbl.addWidget(v_lbl); vbl.addWidget(self.variant_name_edit); vbl.addWidget(self.chk_variant_bp)
        self.variant_box.hide()
        vl.addWidget(self.variant_box)

        self.btn_variant.toggled.connect(self._on_dest_changed)

        l_conf = QLabel("CONFLUENCES CARRIED TO PLAYBOOK"); l_conf.setObjectName("MetricLabel"); vl.addWidget(l_conf)
        existing_cids = set(v40_data.get_image_confluence_ids(self._image_id))
        img_row = None
        with database.get_conn() as conn:
            r = conn.execute("SELECT linked_type, linked_id FROM images WHERE id = ?", (self._image_id,)).fetchone()
            img_row = dict(r) if r else None
        if img_row and img_row.get("linked_type") == "trade" and img_row.get("linked_id"):
            existing_cids.update(v40_data.get_trade_confluence_ids(int(img_row["linked_id"])))
        self.conf_picker = ConfluencePickerWidget(sorted(existing_cids))
        vl.addWidget(self.conf_picker)

        l_cap = QLabel("PLAYBOOK CAPTION (OPTIONAL)"); l_cap.setObjectName("MetricLabel"); vl.addWidget(l_cap)
        self.cap_edit = QLineEdit(default_caption or "")
        self.cap_edit.setPlaceholderText("Why is this a Textbook Example, Trap, or Sub-Variant?")
        vl.addWidget(self.cap_edit)

        vl.addStretch()
        ft = QHBoxLayout(); ft.addStretch()
        b_cancel = QPushButton("Cancel"); b_cancel.setObjectName("SecondaryButton"); b_cancel.setCursor(Qt.CursorShape.PointingHandCursor); b_cancel.clicked.connect(self.reject)
        b_send = QPushButton("Send to Playbook"); b_send.setObjectName("PrimaryButton"); b_send.setCursor(Qt.CursorShape.PointingHandCursor); b_send.clicked.connect(self._commit)
        ft.addWidget(b_cancel); ft.addWidget(b_send); vl.addLayout(ft)

    def _on_dest_changed(self, checked: bool):
        self.variant_box.setVisible(checked)
        try:
            import dialog_guard
            dialog_guard.AppDialogLayoutGuard.enforce_dialog(self, recenter=False)
        except Exception:
            pass
        if checked:
            self.variant_name_edit.setFocus()

    def _commit(self):
        pb_id = self.pb_combo.currentData()
        if pb_id is None:
            QMessageBox.warning(self, "No Playbook", "Create a Playbook setup first.")
            return
        target_pb_id = int(pb_id)
        if self.btn_variant.isChecked():
            vname = self.variant_name_edit.text().strip()
            if not vname:
                QMessageBox.warning(self, "Variant Name Required", "Enter a name for the new Sub-Variant.")
                self.variant_name_edit.setFocus()
                return
            target_pb_id = int(database.create_playbook(vname, parent_id=target_pb_id))
            self.created_playbook_id = target_pb_id
            try:
                import desk_data
                parent_sc = desk_data.get_playbook_schematic(int(pb_id))
                if parent_sc:
                    desk_data.save_playbook_schematic(target_pb_id, parent_sc, pin_to_playbook=(not self.chk_variant_bp.isChecked()))
            except Exception:
                pass

        cids = self.conf_picker.selected_ids()
        v40_data.set_image_confluences(self._image_id, cids)

        cat = "Trap" if self.btn_trap.isChecked() else "Example"
        cap = self.cap_edit.text().strip()
        try:
            new_id, _created = v40_data.promote_image_to_playbook(
                self._image_id,
                target_pb_id,
                category=cat,
                caption_override=(cap if cap else None),
            )
            if new_id:
                v40_data.set_image_confluences(int(new_id), cids)
                if self.btn_variant.isChecked() and self.chk_variant_bp.isChecked():
                    database.set_playbook_blueprint(target_pb_id, int(new_id))
            self.created_image_id = int(new_id or 0)
            self.accept()
        except Exception as exc:
            QMessageBox.warning(self, "Send Failed", str(exc))


class ConfluenceBankDialog(QDialog):
    """Filtered Chart Browser across Playbook (Untraded + Promoted) & Journal Trades."""

    def __init__(
        self,
        initial_scope: str = "playbook",
        initial_playbook_id: int | None = None,
        initial_confluence_ids: list[int] | None = None,
        parent=None,
    ):
        super().__init__(parent)
        self._deck: list[dict] = []
        self.setObjectName("ChannelManagerDialog")
        self.setWindowTitle("Confluence Chart Filter & Study Deck")
        self.setModal(True)
        self.resize(1160, 740)

        vl = QVBoxLayout(self)
        vl.setContentsMargins(18, 16, 18, 16)
        vl.setSpacing(10)

        top = QHBoxLayout()
        top.setSpacing(10)
        hdr = QLabel("Filtered Chart Bank")
        hdr.setStyleSheet("color: #F5F5F7; font-size: 18px; font-weight: 700; background: transparent;")
        self.count_lbl = QLabel("0 charts")
        self.count_lbl.setObjectName("InspectorPillNeutral")

        self.scope_combo = QComboBox()
        self.scope_combo.setObjectName("HeaderFilterCombo")
        for lbl, code in (
            ("Playbook (All)", "playbook"),
            ("Playbook: Untraded Studies", "untraded"),
            ("Playbook: Promoted Trades", "promoted"),
            ("Journal Trades Only", "journal"),
            ("Everything (Playbook + Journal)", "all"),
        ):
            self.scope_combo.addItem(lbl, code)
        si = self.scope_combo.findData(initial_scope)
        if si >= 0:
            self.scope_combo.setCurrentIndex(si)
        self.scope_combo.currentIndexChanged.connect(self.refresh)

        self.pb_combo = QComboBox()
        self.pb_combo.setObjectName("HeaderFilterCombo")
        self.pb_combo.setMinimumWidth(210)
        self.pb_combo.addItem("All Setups", None)
        try:
            from trade_editor import build_hierarchical_playbooks
            items = build_hierarchical_playbooks()
        except Exception:
            items = [(int(pb["id"]), pb["title"]) for pb in database.get_all_playbooks()]
        for pid, lbl in items:
            self.pb_combo.addItem(lbl, int(pid))
        if initial_playbook_id is not None:
            pi = self.pb_combo.findData(int(initial_playbook_id))
            if pi >= 0:
                self.pb_combo.setCurrentIndex(pi)
        self.pb_combo.currentIndexChanged.connect(self.refresh)

        self.chk_subs = QCheckBox("Include Sub-Variants")
        self.chk_subs.setChecked(True)
        self.chk_subs.toggled.connect(self.refresh)

        self.btn_open_deck = QPushButton("Open Filtered Deck in Lightbox")
        self.btn_open_deck.setObjectName("PrimaryButton")
        self.btn_open_deck.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_open_deck.clicked.connect(lambda: self._open_in_lightbox(0))

        top.addWidget(hdr)
        top.addWidget(self.count_lbl)
        top.addStretch()
        top.addWidget(self.scope_combo)
        top.addWidget(self.pb_combo)
        top.addWidget(self.chk_subs)
        top.addWidget(self.btn_open_deck)
        vl.addLayout(top)

        self.filter_bar = ConfluenceFilterBar()
        if initial_confluence_ids:
            self.filter_bar._selected = {int(x) for x in initial_confluence_ids if x}
            self.filter_bar.reload()
        self.filter_bar.filter_changed.connect(self.refresh)
        vl.addWidget(self.filter_bar)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setObjectName("TransparentWrap")
        self.grid_host = QWidget()
        self.grid_host.setObjectName("TransparentWrap")
        self.grid_layout = QGridLayout(self.grid_host)
        self.grid_layout.setContentsMargins(0, 4, 6, 4)
        self.grid_layout.setSpacing(12)
        scroll.setWidget(self.grid_host)
        vl.addWidget(scroll, 1)

        self.refresh()

    def refresh(self):
        clear_layout(self.grid_layout)
        scope = self.scope_combo.currentData() or "playbook"
        pb_id = self.pb_combo.currentData()
        self._deck = v40_data.get_filtered_chart_deck(
            scope=scope,
            playbook_id=(int(pb_id) if pb_id is not None else None),
            include_subs=self.chk_subs.isChecked(),
            confluence_ids=self.filter_bar.selected_ids(),
            match_all=self.filter_bar.match_all(),
        )
        self.count_lbl.setText(f"{len(self._deck)} chart{'s' if len(self._deck) != 1 else ''}")
        self.btn_open_deck.setEnabled(bool(self._deck))

        if not self._deck:
            empty = QLabel("No charts match these filters yet.")
            empty.setObjectName("CardMeta")
            empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
            self.grid_layout.addWidget(empty, 0, 0)
            return

        cols = 3
        for idx, rec in enumerate(self._deck):
            card = QFrame()
            card.setObjectName("QuickSectionCard")
            card.setCursor(Qt.CursorShape.PointingHandCursor)
            cl = QVBoxLayout(card)
            cl.setContentsMargins(10, 10, 10, 10)
            cl.setSpacing(6)

            thumb = QLabel()
            thumb.setFixedHeight(175)
            thumb.setAlignment(Qt.AlignmentFlag.AlignCenter)
            thumb.setStyleSheet("background-color: #090A0D; border-radius: 6px;")
            fp = database.resolve_image_path(rec["file_path"])
            pix = load_lossless_pixmap(fp)
            if pix and not pix.isNull():
                thumb.setPixmap(pix.scaled(340, 172, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation))
            else:
                thumb.setText("Missing image")
            cl.addWidget(thumb)

            # Meta line
            meta_row = QHBoxLayout()
            meta_row.setSpacing(6)
            if rec.get("linked_type") == "trade" and rec.get("trade"):
                tr = rec["trade"]
                rv = float(tr.get("r_multiple") or 0.0)
                badge = QLabel(f"{tr['symbol']} {tr['direction']} · {rv:+.2f}R")
                badge.setObjectName("InspectorPillGreen" if rv > 0 else "InspectorPillRed")
                meta_row.addWidget(badge)
            else:
                cat = rec.get("category") or "Example"
                origin = "Promoted" if rec.get("origin_trade_id") else "Untraded"
                badge = QLabel(f"{cat} · {origin}")
                badge.setObjectName("InspectorPillRed" if cat == "Trap" else ("InspectorPillAmber" if cat == "Blueprint" else "InspectorPillBlue"))
                meta_row.addWidget(badge)

            tf = (rec.get("timeframe") or "").strip()
            if tf:
                tfl = QLabel(tf)
                tfl.setObjectName("InspectorPillNeutral")
                meta_row.addWidget(tfl)
            meta_row.addStretch()

            btn_tag = QPushButton("Tags")
            btn_tag.setObjectName("SubtleMiniBtn")
            btn_tag.setFixedHeight(24)
            btn_tag.setToolTip("Edit confluences on this chart")
            btn_tag.clicked.connect(lambda _=False, r=rec: self._tag_chart(r))
            meta_row.addWidget(btn_tag)
            cl.addLayout(meta_row)

            confs = rec.get("_confluence_names") or []
            conf_lbl = QLabel(" · ".join(confs) if confs else "No confluences tagged")
            conf_lbl.setObjectName("CardMeta")
            conf_lbl.setWordWrap(True)
            cl.addWidget(conf_lbl)

            cap = (rec.get("caption") or "").strip()
            if cap:
                cap_lbl = QLabel(cap if len(cap) <= 72 else cap[:70] + "…")
                cap_lbl.setStyleSheet("color: #E5E5EA; font-size: 11px; background: transparent;")
                cap_lbl.setWordWrap(True)
                cl.addWidget(cap_lbl)

            card.mousePressEvent = lambda _e, i=idx: self._open_in_lightbox(i)
            self.grid_layout.addWidget(card, idx // cols, idx % cols)

    def _tag_chart(self, rec: dict):
        tid = int(rec["linked_id"]) if rec.get("linked_type") == "trade" and rec.get("linked_id") else None
        dlg = ConfluenceTagDialog(int(rec.get("id") or 0), trade_id=tid, parent=self)
        if dlg.exec():
            self.filter_bar.reload()
            self.refresh()

    def _open_in_lightbox(self, start_index: int):
        if not self._deck:
            return
        from lightbox import ChartStudyLightbox
        pb_id = self.pb_combo.currentData()
        dlg = ChartStudyLightbox(
            self._deck,
            start_index=start_index,
            default_playbook_id=(int(pb_id) if pb_id is not None else None),
            parent=self,
        )
        dlg.exec()
        self.filter_bar.reload()
        self.refresh()
