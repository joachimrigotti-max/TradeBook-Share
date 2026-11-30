from __future__ import annotations

import copy
import uuid

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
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
    QScrollArea,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

import annotations as ann_mod
import database
import v40_data

_FALLBACK_INSTRUMENTS = ["ES", "MES", "NQ", "MNQ", "GBPUSD", "USDJPY", "EURUSD", "XAUUSD"]
_FALLBACK_REGIMES = ["Trend", "Range", "Chop", "News"]


def _safe_get_setting(key: str, default: str = "") -> str:
    try:
        return str(database.get_setting(key, default) or default)
    except Exception:
        return default


def _safe_set_setting(key: str, val: str) -> None:
    try:
        database.set_setting(key, str(val))
    except Exception:
        pass


def _safe_get_dataset(key: str, defaults: list[str]) -> list[str]:
    try:
        if hasattr(database, "get_dataset_list"):
            return database.get_dataset_list(key, defaults)
    except Exception:
        pass
    return list(defaults)


def _safe_set_dataset(key: str, items: list[str]) -> None:
    try:
        if hasattr(database, "set_dataset_list"):
            database.set_dataset_list(key, items)
    except Exception:
        pass


def _safe_tags_by_cat(category: str) -> list[dict]:
    try:
        if hasattr(database, "get_tags_by_category"):
            return database.get_tags_by_category(category)
        with database.get_conn() as conn:
            cols = {r[1] for r in conn.execute("PRAGMA table_info(tags)").fetchall()}
            if "category" in cols:
                rows = conn.execute(
                    "SELECT id, name, category FROM tags WHERE category = ? ORDER BY LOWER(name) ASC",
                    (category,),
                ).fetchall()
            else:
                rows = conn.execute("SELECT id, name FROM tags ORDER BY LOWER(name) ASC").fetchall()
            return [dict(r) for r in rows]
    except Exception:
        return []


class _TagListEditor(QFrame):
    def __init__(self, title: str, category: str, accent_hex: str, parent=None):
        super().__init__(parent)
        self.category = category
        self.setObjectName("QuickSectionCard")
        vl = QVBoxLayout(self)
        vl.setContentsMargins(12, 10, 12, 10)
        vl.setSpacing(8)

        hdr = QLabel(title)
        hdr.setStyleSheet(f"color: {accent_hex}; font-size: 12px; font-weight: 700; background: transparent;")
        vl.addWidget(hdr)

        self.list_w = QListWidget()
        self.list_w.setMinimumHeight(180)
        vl.addWidget(self.list_w, 1)

        r1 = QHBoxLayout()
        r1.setSpacing(6)
        self.input_edit = QLineEdit()
        self.input_edit.setPlaceholderText("New tag name...")
        self.input_edit.returnPressed.connect(self._add_tag)
        b_add = QPushButton("+ Add")
        b_add.setObjectName("SecondaryButton")
        b_add.setCursor(Qt.CursorShape.PointingHandCursor)
        b_add.clicked.connect(self._add_tag)
        r1.addWidget(self.input_edit, 1)
        r1.addWidget(b_add)
        vl.addLayout(r1)

        r2 = QHBoxLayout()
        r2.setSpacing(6)
        self.rename_edit = QLineEdit()
        self.rename_edit.setPlaceholderText("Select tag above to rename...")
        self.rename_edit.returnPressed.connect(self._rename_selected)
        b_ren = QPushButton("Rename")
        b_ren.setObjectName("SubtleMiniBtn")
        b_ren.setCursor(Qt.CursorShape.PointingHandCursor)
        b_ren.clicked.connect(self._rename_selected)
        b_del = QPushButton("Delete")
        b_del.setObjectName("DangerButton")
        b_del.setCursor(Qt.CursorShape.PointingHandCursor)
        b_del.clicked.connect(self._delete_selected)
        r2.addWidget(self.rename_edit, 1)
        r2.addWidget(b_ren)
        r2.addWidget(b_del)
        vl.addLayout(r2)

        self.list_w.currentItemChanged.connect(lambda cur, _p: self.rename_edit.setText(cur.text() if cur else ""))
        self.reload()

    def reload(self):
        self.list_w.clear()
        for row in _safe_tags_by_cat(self.category):
            it = QListWidgetItem(row["name"])
            it.setData(Qt.ItemDataRole.UserRole, int(row["id"]))
            self.list_w.addItem(it)
        self.rename_edit.clear()

    def _add_tag(self):
        name = self.input_edit.text().strip()
        if not name:
            return
        if hasattr(database, "create_tag_if_missing"):
            database.create_tag_if_missing(name, self.category)
        self.input_edit.clear()
        self.reload()

    def _rename_selected(self):
        cur = self.list_w.currentItem()
        new_name = self.rename_edit.text().strip()
        if not cur or not new_name or new_name == cur.text():
            return
        if hasattr(database, "rename_tag"):
            if not database.rename_tag(int(cur.data(Qt.ItemDataRole.UserRole)), new_name):
                QMessageBox.warning(self, "Duplicate Tag", f"A tag named '{new_name}' already exists.")
                return
        self.reload()

    def _delete_selected(self):
        cur = self.list_w.currentItem()
        if cur and hasattr(database, "delete_tag"):
            database.delete_tag(int(cur.data(Qt.ItemDataRole.UserRole)))
            self.reload()


class _ConfluenceListEditor(QFrame):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("QuickSectionCard")
        vl = QVBoxLayout(self)
        vl.setContentsMargins(12, 10, 12, 10)
        vl.setSpacing(8)

        hdr = QLabel("CONFLUENCE BANK (MULTI-SELECT & CHART-PLACEABLE LEVELS)")
        hdr.setStyleSheet("color: #5AC8FA; font-size: 12px; font-weight: 700; background: transparent;")
        vl.addWidget(hdr)

        sub = QLabel("Starts blank — add confluences here or directly in the Lightbox dock. Renaming updates all linked trades & charts by ID.")
        sub.setObjectName("CardMeta")
        sub.setWordWrap(True)
        vl.addWidget(sub)

        self.list_w = QListWidget()
        self.list_w.setMinimumHeight(200)
        vl.addWidget(self.list_w, 1)

        r1 = QHBoxLayout()
        r1.setSpacing(6)
        self.input_edit = QLineEdit()
        self.input_edit.setPlaceholderText("New confluence (e.g. VWAP, Weekly VAL, PDH, HVR)...")
        self.input_edit.returnPressed.connect(self._add)
        b_add = QPushButton("+ Add")
        b_add.setObjectName("SecondaryButton")
        b_add.setCursor(Qt.CursorShape.PointingHandCursor)
        b_add.clicked.connect(self._add)
        r1.addWidget(self.input_edit, 1)
        r1.addWidget(b_add)
        vl.addLayout(r1)

        r2 = QHBoxLayout()
        r2.setSpacing(6)
        self.rename_edit = QLineEdit()
        self.rename_edit.setPlaceholderText("Select confluence above to rename...")
        self.rename_edit.returnPressed.connect(self._rename)
        b_ren = QPushButton("Rename")
        b_ren.setObjectName("SubtleMiniBtn")
        b_ren.setCursor(Qt.CursorShape.PointingHandCursor)
        b_ren.clicked.connect(self._rename)
        b_del = QPushButton("Delete")
        b_del.setObjectName("DangerButton")
        b_del.setCursor(Qt.CursorShape.PointingHandCursor)
        b_del.clicked.connect(self._delete)
        r2.addWidget(self.rename_edit, 1)
        r2.addWidget(b_ren)
        r2.addWidget(b_del)
        vl.addLayout(r2)

        self.list_w.currentItemChanged.connect(lambda cur, _p: self.rename_edit.setText(cur.text() if cur else ""))
        self.reload()

    def reload(self):
        self.list_w.clear()
        for row in v40_data.get_all_confluences():
            it = QListWidgetItem(row["name"])
            it.setData(Qt.ItemDataRole.UserRole, int(row["id"]))
            self.list_w.addItem(it)
        self.rename_edit.clear()

    def _add(self):
        name = self.input_edit.text().strip()
        if name:
            v40_data.create_confluence_if_missing(name)
            self.input_edit.clear()
            self.reload()

    def _rename(self):
        cur = self.list_w.currentItem()
        new_name = self.rename_edit.text().strip()
        if not cur or not new_name or new_name == cur.text():
            return
        if not v40_data.rename_confluence(int(cur.data(Qt.ItemDataRole.UserRole)), new_name):
            QMessageBox.warning(self, "Duplicate Confluence", f"'{new_name}' already exists.")
            return
        self.reload()

    def _delete(self):
        cur = self.list_w.currentItem()
        if cur:
            v40_data.delete_confluence(int(cur.data(Qt.ItemDataRole.UserRole)))
            self.reload()


class _StringListEditor(QFrame):
    def __init__(self, title: str, setting_key: str, defaults: list[str], uppercase: bool = False, parent=None):
        super().__init__(parent)
        self.setting_key = setting_key
        self.uppercase = uppercase
        self.setObjectName("QuickSectionCard")
        vl = QVBoxLayout(self)
        vl.setContentsMargins(12, 10, 12, 10)
        vl.setSpacing(8)

        hdr = QLabel(title)
        hdr.setStyleSheet("color: #F5F5F7; font-size: 12px; font-weight: 700; background: transparent;")
        vl.addWidget(hdr)

        self.list_w = QListWidget()
        self.list_w.setMinimumHeight(180)
        vl.addWidget(self.list_w, 1)

        r = QHBoxLayout()
        r.setSpacing(6)
        self.input_edit = QLineEdit()
        self.input_edit.setPlaceholderText("Add item...")
        self.input_edit.returnPressed.connect(self._add)
        b_add = QPushButton("+ Add")
        b_add.setObjectName("SecondaryButton")
        b_add.setCursor(Qt.CursorShape.PointingHandCursor)
        b_add.clicked.connect(self._add)
        b_del = QPushButton("Remove")
        b_del.setObjectName("DangerButton")
        b_del.setCursor(Qt.CursorShape.PointingHandCursor)
        b_del.clicked.connect(self._remove)
        r.addWidget(self.input_edit, 1)
        r.addWidget(b_add)
        r.addWidget(b_del)
        vl.addLayout(r)

        for item in _safe_get_dataset(setting_key, defaults):
            self.list_w.addItem(item)

    def current_items(self) -> list[str]:
        out, seen = [], set()
        for i in range(self.list_w.count()):
            v = self.list_w.item(i).text().strip()
            if v and v.lower() not in seen:
                seen.add(v.lower())
                out.append(v)
        return out

    def _add(self):
        v = self.input_edit.text().strip()
        if not v:
            return
        if self.uppercase:
            v = v.upper()
        if v.lower() not in {x.lower() for x in self.current_items()}:
            self.list_w.addItem(v)
        self.input_edit.clear()

    def _remove(self):
        row = self.list_w.currentRow()
        if row >= 0:
            self.list_w.takeItem(row)


class SettingsDialog(QDialog):
    settings_changed = Signal()

    def __init__(self, initial_tab: int = 0, parent=None):
        super().__init__(parent)
        self._channels = ann_mod.load_channels()
        self._ch_rows: list[dict] = []
        self.setObjectName("ChannelManagerDialog")
        self.setWindowTitle("TradeBook Settings & Dataset")
        self.setModal(True)
        self.resize(840, 620)
        self._build_ui()
        self.tabs.setCurrentIndex(max(0, min(int(initial_tab or 0), self.tabs.count() - 1)))

    def _build_ui(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(20, 18, 20, 16)
        root.setSpacing(12)

        hdr = QLabel("Settings & Dataset Manager")
        hdr.setStyleSheet("color: #F5F5F7; font-size: 18px; font-weight: 700; background: transparent;")
        sub = QLabel("Manage Strengths & Leaks, Confluences, Instruments, Market Regimes, Annotation Channel Stamps, and Chart Scale defaults.")
        sub.setObjectName("CardMeta")
        sub.setWordWrap(True)
        root.addWidget(hdr)
        root.addWidget(sub)

        self.tabs = QTabWidget()
        self.tabs.addTab(self._build_tags_tab(), "Strengths & Leaks")
        self.tabs.addTab(self._build_confluences_tab(), "Confluences")
        self.tabs.addTab(self._build_dataset_tab(), "Instruments & Regimes")
        self.tabs.addTab(self._build_channels_tab(), "Annotation Channels")
        self.tabs.addTab(self._build_tv_tab(), "TradingView & Chart Scale")
        root.addWidget(self.tabs, 1)

        ft = QHBoxLayout()
        ft.setSpacing(8)
        b_close = QPushButton("Cancel")
        b_close.setObjectName("SecondaryButton")
        b_close.setCursor(Qt.CursorShape.PointingHandCursor)
        b_close.clicked.connect(self.reject)
        b_save = QPushButton("Save & Apply")
        b_save.setObjectName("PrimaryButton")
        b_save.setCursor(Qt.CursorShape.PointingHandCursor)
        b_save.clicked.connect(self._save_all)
        ft.addStretch()
        ft.addWidget(b_close)
        ft.addWidget(b_save)
        root.addLayout(ft)

    def _build_tags_tab(self) -> QWidget:
        w = QWidget()
        w.setObjectName("TransparentWrap")
        hl = QHBoxLayout(w)
        hl.setContentsMargins(6, 10, 6, 6)
        hl.setSpacing(12)
        self.strength_editor = _TagListEditor("EXECUTION STRENGTHS (GREEN)", "Strength", "#30D158")
        self.leak_editor = _TagListEditor("EXECUTION LEAKS (RED)", "Mistake", "#FF6961")
        hl.addWidget(self.strength_editor, 1)
        hl.addWidget(self.leak_editor, 1)
        return w

    def _build_confluences_tab(self) -> QWidget:
        w = QWidget()
        w.setObjectName("TransparentWrap")
        vl = QVBoxLayout(w)
        vl.setContentsMargins(6, 10, 6, 6)
        self.conf_editor = _ConfluenceListEditor()
        vl.addWidget(self.conf_editor, 1)
        return w

    def _build_dataset_tab(self) -> QWidget:
        w = QWidget()
        w.setObjectName("TransparentWrap")
        hl = QHBoxLayout(w)
        hl.setContentsMargins(6, 10, 6, 6)
        hl.setSpacing(12)
        inst_def = getattr(database, "DEFAULT_INSTRUMENTS", _FALLBACK_INSTRUMENTS)
        reg_def = getattr(database, "DEFAULT_REGIMES", _FALLBACK_REGIMES)
        self.inst_editor = _StringListEditor("TRACKED INSTRUMENTS", "custom_instruments_json", inst_def, uppercase=True)
        self.regime_editor = _StringListEditor("MARKET REGIMES", "custom_regimes_json", reg_def)
        hl.addWidget(self.inst_editor, 1)
        hl.addWidget(self.regime_editor, 1)
        return w

    def _build_channels_tab(self) -> QWidget:
        w = QWidget()
        w.setObjectName("TransparentWrap")
        vl = QVBoxLayout(w)
        vl.setContentsMargins(6, 10, 6, 6)
        vl.setSpacing(8)

        note = QLabel(
            "Add comma-separated quick stamps to Nuance & Caution or Sequence & Neutral below (or click '+ Stamp' on any callout in the Lightbox). "
            "Trigger & Execution auto-loads Entry/Target/Exit + Strengths; Risk & Leaks auto-loads Stop + Leaks."
        )
        note.setObjectName("CardMeta")
        note.setWordWrap(True)
        vl.addWidget(note)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setObjectName("TransparentWrap")
        self._ch_host = QWidget()
        self._ch_host.setObjectName("TransparentWrap")
        self._ch_layout = QVBoxLayout(self._ch_host)
        self._ch_layout.setContentsMargins(0, 0, 4, 0)
        self._ch_layout.setSpacing(8)
        scroll.setWidget(self._ch_host)
        vl.addWidget(scroll, 1)

        bar = QHBoxLayout()
        b_add = QPushButton("+ Add Channel")
        b_add.setObjectName("SecondaryButton")
        b_add.setCursor(Qt.CursorShape.PointingHandCursor)
        b_add.clicked.connect(self._add_channel)
        b_rst = QPushButton("Reset Defaults")
        b_rst.setObjectName("SubtleMiniBtn")
        b_rst.setCursor(Qt.CursorShape.PointingHandCursor)
        b_rst.clicked.connect(self._reset_channels)
        bar.addWidget(b_add)
        bar.addWidget(b_rst)
        bar.addStretch()
        vl.addLayout(bar)
        self._rebuild_channel_rows()
        return w

    def _build_tv_tab(self) -> QWidget:
        w = QWidget()
        w.setObjectName("TransparentWrap")
        vl = QVBoxLayout(w)
        vl.setContentsMargins(10, 14, 10, 10)
        card = QFrame()
        card.setObjectName("QuickSectionCard")
        cl = QVBoxLayout(card)
        cl.setContentsMargins(14, 14, 14, 14)
        cl.setSpacing(10)

        l_sc = QLabel("DEFAULT CHART Y-AXIS SCALE (AUTO-OCR & CALIBRATION)")
        l_sc.setObjectName("MetricLabel")
        self.scale_mode_combo = QComboBox()
        self.scale_mode_combo.setFixedWidth(220)
        self.scale_mode_combo.addItem("Logarithmic (Log Scale)", "log")
        self.scale_mode_combo.addItem("Linear (Regular Scale)", "linear")
        cur_mode = _safe_get_setting("default_chart_scale", "log")
        si = self.scale_mode_combo.findData(cur_mode)
        self.scale_mode_combo.setCurrentIndex(si if si >= 0 else 0)

        l_tol = QLabel("'AT ENTRY' PROXIMITY TOLERANCE (POINTS)")
        l_tol.setObjectName("MetricLabel")
        self.at_tol_edit = QLineEdit(_safe_get_setting("confluence_at_tol_pts", "1.5"))
        self.at_tol_edit.setFixedWidth(120)
        self.at_tol_edit.setToolTip("Levels within this many points of Entry classify as 'At Entry' instead of Ahead/Behind")

        l1 = QLabel("DEFAULT TRADINGVIEW LAYOUT URL (OPTIONAL)")
        l1.setObjectName("MetricLabel")
        self.tv_layout_edit = QLineEdit(_safe_get_setting("tv_layout_url", ""))
        self.tv_layout_edit.setPlaceholderText("e.g. https://www.tradingview.com/chart/XXXXXXXX/")

        l2 = QLabel("DAILY TRADING CURFEW TIME (24H HH:MM)")
        l2.setObjectName("MetricLabel")
        self.curfew_edit = QLineEdit(_safe_get_setting("curfew_time", "17:00"))
        self.curfew_edit.setFixedWidth(120)

        self.hide_cash_chk = QCheckBox("Enable Hide $ (R-Only Mode) across Journal & Analytics")
        self.hide_cash_chk.setChecked(_safe_get_setting("hide_dollars", "0") == "1")

        for wid in (l_sc, self.scale_mode_combo, l_tol, self.at_tol_edit, l1, self.tv_layout_edit, l2, self.curfew_edit, self.hide_cash_chk):
            cl.addWidget(wid)
        vl.addWidget(card)
        vl.addStretch()
        return w

    def _collect_channels(self):
        out = []
        for e in self._ch_rows:
            out.append({
                "id": e["id"],
                "name": e["name"].text().strip() or "Channel",
                "swatch": e["swatch"].currentData() or "blue",
                "visible": e["visible"].isChecked(),
                "source": e["source"],
                "stamps": [s.strip() for s in e["stamps"].text().split(",") if s.strip()],
            })
        if out:
            self._channels = out

    def _rebuild_channel_rows(self):
        while self._ch_layout.count():
            it = self._ch_layout.takeAt(0)
            if it.widget():
                it.widget().deleteLater()
        self._ch_rows.clear()

        for idx, ch in enumerate(self._channels):
            card = QFrame()
            card.setObjectName("QuickSectionCard")
            cl = QVBoxLayout(card)
            cl.setContentsMargins(10, 8, 10, 8)
            cl.setSpacing(6)

            top = QHBoxLayout()
            top.setSpacing(8)
            dot = QLabel("●")
            dot.setStyleSheet(f"color: {ann_mod.get_swatch(ch.get('swatch', 'blue'))['hex']}; font-size: 16px; background: transparent;")
            dot.setFixedWidth(18)

            name_edit = QLineEdit(ch.get("name", ""))
            sw_cb = QComboBox()
            sw_cb.setFixedWidth(112)
            for k, info in ann_mod.APPLE_SWATCHES.items():
                sw_cb.addItem(info["label"], k)
            si = sw_cb.findData(ch.get("swatch", "blue"))
            sw_cb.setCurrentIndex(si if si >= 0 else 0)
            sw_cb.currentIndexChanged.connect(
                lambda _i, d=dot, cb=sw_cb: d.setStyleSheet(f"color: {ann_mod.get_swatch(cb.currentData())['hex']}; font-size: 16px; background: transparent;")
            )

            vis_chk = QCheckBox("Show")
            vis_chk.setChecked(bool(ch.get("visible", True)))
            b_del = QPushButton("×")
            b_del.setObjectName("DangerIconButton")
            b_del.setFixedSize(24, 24)
            b_del.setEnabled(len(self._channels) > 1)
            b_del.clicked.connect(lambda _=False, i=idx: self._del_channel(i))

            top.addWidget(dot)
            top.addWidget(name_edit, 1)
            top.addWidget(sw_cb)
            top.addWidget(vis_chk)
            top.addWidget(b_del)
            cl.addLayout(top)

            bot = QHBoxLayout()
            bot.setSpacing(8)
            src = ch.get("source", "custom")
            sl = QLabel("EXTRA" if src in ("execution", "risk") else "STAMPS")
            sl.setObjectName("MetricLabel")
            sl.setFixedWidth(52)
            st_edit = QLineEdit(", ".join(ch.get("stamps") or []))
            st_edit.setPlaceholderText(
                "Optional extra stamps (DB tags & Entry/Target/Exit/Stop load automatically)"
                if src in ("execution", "risk")
                else "Type comma-separated stamps (e.g. Chop, News, Exhaustion, Slow Tape)..."
            )
            bot.addWidget(sl)
            bot.addWidget(st_edit, 1)
            cl.addLayout(bot)

            self._ch_rows.append({"id": ch["id"], "name": name_edit, "swatch": sw_cb, "visible": vis_chk, "source": src, "stamps": st_edit})
            self._ch_layout.addWidget(card)
        self._ch_layout.addStretch()

    def _add_channel(self):
        self._collect_channels()
        used = {c["swatch"] for c in self._channels}
        nxt = next((k for k in ann_mod.APPLE_SWATCHES if k not in used), "purple")
        self._channels.append({"id": f"ch_{uuid.uuid4().hex[:6]}", "name": f"Channel {len(self._channels) + 1}", "swatch": nxt, "visible": True, "source": "custom", "stamps": []})
        self._rebuild_channel_rows()

    def _del_channel(self, idx: int):
        self._collect_channels()
        if len(self._channels) > 1:
            self._channels.pop(idx)
            self._rebuild_channel_rows()

    def _reset_channels(self):
        self._channels = copy.deepcopy(ann_mod.DEFAULT_CHANNELS)
        self._rebuild_channel_rows()

    def _save_all(self):
        self._collect_channels()
        ann_mod.save_channels(self._channels)
        _safe_set_dataset("custom_instruments_json", self.inst_editor.current_items())
        _safe_set_dataset("custom_regimes_json", self.regime_editor.current_items())
        _safe_set_setting("default_chart_scale", self.scale_mode_combo.currentData() or "log")
        try:
            tol_v = max(0.0, float(self.at_tol_edit.text().strip() or "1.5"))
        except ValueError:
            tol_v = 1.5
        _safe_set_setting("confluence_at_tol_pts", f"{tol_v:g}")
        _safe_set_setting("tv_layout_url", self.tv_layout_edit.text().strip())
        _safe_set_setting("curfew_time", self.curfew_edit.text().strip() or "17:00")
        _safe_set_setting("hide_dollars", "1" if self.hide_cash_chk.isChecked() else "0")
        if hasattr(database, "sync_runtime_dataset_lists"):
            database.sync_runtime_dataset_lists()
        self.settings_changed.emit()
        self.accept()
