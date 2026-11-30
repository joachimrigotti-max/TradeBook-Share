from __future__ import annotations

import json
from pathlib import Path

from PySide6.QtCore import QDateTime, QEvent, Qt, QTimer, Signal
from PySide6.QtGui import QAction, QIcon, QKeySequence
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QDateTimeEdit,
    QDialog,
    QFileDialog,
    QInputDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMenu,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSplitter,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

import database
import desk_data
import tradingview_bridge
from blueprint_card import CoverChartThumb
from evolution_widget import clear_layout
from lightbox import ChartStudyLightbox
from playbook_cards import (
    GalleryDropZone,
    NoWheelComboBox,
    extract_image_paths_from_urls,
    mime_might_contain_image,
)
from ui_widgets import FlowLayout, PillSelectorRow, ScrollFriendlyTextEdit

DEFAULT_INSTRUMENTS = [
    "ES",
    "MES",
    "NQ",
    "MNQ",
    "GBPUSD",
    "USDJPY",
    "EURUSD",
    "YM",
    "MYM",
    "GC",
    "MGC",
    "CL",
    "MCL",
]


DEFAULT_CONFLUENCE_SEEDS = ["VWAP", "9 EMA", "HVR", "Daily VAH / VAL", "Weekly VP", "TPO Singles", "Key Level", "50–78.6% Fib", "BOS"]

def _seed_default_confluences_once() -> None:
    try:
        if database.get_setting("default_confluences_seeded_v2", "0") == "1": return
        import v40_data
        for nm in DEFAULT_CONFLUENCE_SEEDS: v40_data.create_confluence_if_missing(nm)
        database.set_setting("default_confluences_seeded_v2", "1")
    except Exception:
        pass


class NoWheelDateTimeEdit(QDateTimeEdit):
    """Prevents accidental mouse-wheel scrolling from changing the trade date/year."""

    def wheelEvent(self, event):
        event.ignore()


def parse_float(text: str) -> float | None:
    cleaned = text.strip().replace(",", "")
    if not cleaned:
        return None
    try:
        return float(cleaned)
    except ValueError:
        return None


def build_hierarchical_playbooks() -> list[tuple[int, str]]:
    all_pbs = database.get_all_playbooks()
    by_parent: dict[int | None, list[dict]] = {}
    for pb in all_pbs:
        by_parent.setdefault(pb["parent_id"], []).append(pb)

    ordered: list[tuple[int, str]] = []

    def walk(parent_id: int | None, depth: int):
        for pb in by_parent.get(parent_id, []):
            prefix = ("    " * depth + "↳ ") if depth > 0 else ""
            ordered.append((pb["id"], f"{prefix}{pb['title']}"))
            walk(pb["id"], depth + 1)

    walk(None, 0)
    return ordered


def _get_instrument_choices() -> list[str]:
    choices = list(DEFAULT_INSTRUMENTS)
    seen = {c.upper() for c in choices}
    try:
        with database.get_conn() as conn:
            rows = conn.execute(
                "SELECT DISTINCT UPPER(TRIM(symbol)) AS sym FROM trades WHERE TRIM(COALESCE(symbol, '')) != '' ORDER BY sym ASC"
            ).fetchall()
            for r in rows:
                s = r["sym"]
                if s and s not in seen:
                    choices.append(s)
                    seen.add(s)
    except Exception:
        pass
    return choices


class TradeImageCard(QFrame):
    open_requested = Signal(dict)
    annotate_requested = Signal(dict)
    compare_requested = Signal(dict)
    delete_requested = Signal(int)
    promote_requested = Signal(dict, str)
    send_full_playbook_requested = Signal(dict)

    def __init__(self, img_record: dict, takeaway_hint: str = "", hero_size: bool = False):
        super().__init__()
        self.img_record = img_record
        self.setObjectName("GalleryCard")

        layout = QVBoxLayout(self)
        layout.setContentsMargins(10, 10, 10, 10)
        layout.setSpacing(8)

        min_h, max_h = (260, 380) if hero_size else (178, 248)
        self.thumb_btn = CoverChartThumb(min_h=min_h, max_h=max_h, radius=8, mode="cover", use_lossless=hero_size)
        if takeaway_hint:
            self.thumb_btn.setToolTip(f"Key Takeaway: {takeaway_hint}")
        self.thumb_btn.clicked.connect(lambda: self.open_requested.emit(self.img_record))
        self.thumb_btn.set_image_record(img_record["file_path"])
        layout.addWidget(self.thumb_btn)

        footer = QHBoxLayout(); footer.setSpacing(6)
        tf = (img_record.get("timeframe") or "").strip()
        if tf:
            tf_badge = QLabel(tf); tf_badge.setObjectName("PillBlue"); footer.addWidget(tf_badge)

        cap_text = (img_record.get("caption") or "").strip() or takeaway_hint or "Click chart to zoom"
        cap_lbl = QLabel(cap_text); cap_lbl.setObjectName("CardMeta"); cap_lbl.setWordWrap(False)
        footer.addWidget(cap_lbl, 1)

        btn_ann = QPushButton("Annotate"); btn_ann.setObjectName("SubtleMiniBtn"); btn_ann.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_ann.setToolTip("Open Lightbox directly in Annotate mode")
        btn_ann.clicked.connect(lambda: self.annotate_requested.emit(self.img_record)); footer.addWidget(btn_ann)

        btn_cmp = QPushButton("Split"); btn_cmp.setObjectName("SubtleMiniBtn"); btn_cmp.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_cmp.setToolTip("Compare 50/50 against this setup's Master Blueprint")
        btn_cmp.clicked.connect(lambda: self.compare_requested.emit(self.img_record)); footer.addWidget(btn_cmp)

        self.btn_promote = QPushButton("↗ Playbook"); self.btn_promote.setObjectName("PromoteButton"); self.btn_promote.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_promote.setToolTip("Promote chart + annotations + confluences to Playbook")
        self.btn_promote.clicked.connect(self._show_promote_menu); footer.addWidget(self.btn_promote)

        btn_del = QPushButton("×"); btn_del.setObjectName("DangerIconButton"); btn_del.setFixedSize(24, 24); btn_del.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_del.clicked.connect(lambda: self.delete_requested.emit(img_record["id"])); footer.addWidget(btn_del)
        layout.addLayout(footer)

    def _show_promote_menu(self):
        menu = QMenu(self)
        if int(self.img_record.get("id") or 0) > 0:
            act_full = QAction("Send with Annotations & Confluences...", self)
            act_full.triggered.connect(lambda: self.send_full_playbook_requested.emit(self.img_record))
            menu.addAction(act_full); menu.addSeparator()
        act_ex = QAction("Quick Copy → Textbook Example", self)
        act_ex.triggered.connect(lambda: self.promote_requested.emit(self.img_record, "Example"))
        act_trap = QAction("Quick Copy → Trap & Fakeout", self)
        act_trap.triggered.connect(lambda: self.promote_requested.emit(self.img_record, "Trap"))
        menu.addAction(act_ex); menu.addAction(act_trap)
        menu.exec(self.btn_promote.mapToGlobal(self.btn_promote.rect().bottomLeft()))


class TradeEditorDialog(QDialog):
    """Streamlined Trade Review modal ordered around actual post-trade review flow."""

    def __init__(self, trade_id: int | None = None, default_playbook_id: int | None = None, queue_position: tuple[int, int] | None = None, parent=None):
        super().__init__(parent)
        _seed_default_confluences_once()
        self.trade_id = trade_id
        self._default_playbook_id = default_playbook_id
        self._queue_position = queue_position
        self.skipped = False
        self._existing_trade = database.get_trade(trade_id) if trade_id is not None else None
        self._pending_images: list[dict] = []
        self._checklist_boxes: dict[str, QCheckBox] = {}
        self._strength_chip_btns: dict[str, QPushButton] = {}
        self._leak_chip_btns: dict[str, QPushButton] = {}
        self._preserved_context_tags: list[str] = []
        self._pnl_user_edited = trade_id is not None
        self._current_mfe_r: float | None = None
        self._current_mae_r: float | None = None
        self._stats_expanded = False
        self._custom_chip_open = False
        self._tweak_expanded = False
        self._clip_connected = False

        self.setWindowTitle("Trade Review" if trade_id else "Log & Review Trade")
        scr = QApplication.primaryScreen()
        if scr:
            g = scr.availableGeometry()
            self.resize(min(1720, int(g.width() * 0.90)), min(980, int(g.height() * 0.90)))
        else:
            self.resize(1540, 880)
        self.setMinimumSize(1100, 680)
        self.setAcceptDrops(True)

        self._build_ui()
        self._populate_initial_data()

        cb = QApplication.clipboard()
        if cb is not None:
            cb.dataChanged.connect(self._update_clipboard_indicator)
            self._clip_connected = True
        self._update_clipboard_indicator()

        QTimer.singleShot(0, self._rehome_v40_strategy_card)
        QApplication.instance().installEventFilter(self)

    def done(self, result):
        if getattr(self, "_clip_connected", False):
            try:
                cb = QApplication.clipboard()
                if cb is not None:
                    cb.dataChanged.disconnect(self._update_clipboard_indicator)
            except Exception:
                pass
            self._clip_connected = False
        QApplication.instance().removeEventFilter(self)
        super().done(result)

    def _build_ui(self):
        root = QVBoxLayout(self); root.setContentsMargins(0, 0, 0, 0); root.setSpacing(0)
        splitter = QSplitter(Qt.Orientation.Horizontal); splitter.setHandleWidth(2)
        splitter.setStyleSheet("QSplitter::handle { background-color: rgba(255, 255, 255, 0.10); }")

        # LEFT PANE: STREAMLINED INPUTS -> OUTPUTS DRAWER -> STRENGTHS/LEAKS -> NOTES
        left_scroll = QScrollArea(); left_scroll.setWidgetResizable(True); left_scroll.setFrameShape(QFrame.Shape.NoFrame)
        left_scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded); left_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        left_widget = QWidget(); left_widget.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.MinimumExpanding)
        lf = QVBoxLayout(left_widget); lf.setContentsMargins(22, 16, 20, 22); lf.setSpacing(12)

        hdr_row = QHBoxLayout()
        hdr_txt = f"Review Queue  ·  Trade {self._queue_position[0]} of {self._queue_position[1]}" if self._queue_position else ("Trade Review" if self.trade_id else "Log Trade")
        btn_back_review = QPushButton("‹ Back"); btn_back_review.setObjectName("SecondaryButton"); btn_back_review.setCursor(Qt.CursorShape.PointingHandCursor); btn_back_review.setToolTip("Close without saving (Esc)"); btn_back_review.clicked.connect(self.reject)
        hdr = QLabel(hdr_txt); hdr.setObjectName("PageTitle")
        hdr_row.addWidget(btn_back_review); hdr_row.addSpacing(6); hdr_row.addWidget(hdr); hdr_row.addStretch()
        self.status_banner = QLabel("Missed / Sim — Excluded from Live P&L"); self.status_banner.setObjectName("StatusWarnPill"); self.status_banner.hide(); hdr_row.addWidget(self.status_banner)
        self.btn_tv_live = QPushButton("Live TV Chart"); self.btn_tv_live.setObjectName("SubVariantTogglePill"); self.btn_tv_live.setCursor(Qt.CursorShape.PointingHandCursor); self.btn_tv_live.clicked.connect(self._open_live_tv_chart)
        self.btn_tv_layout = QPushButton("Default Layout"); self.btn_tv_layout.setObjectName("SubtleMiniBtn"); self.btn_tv_layout.setCursor(Qt.CursorShape.PointingHandCursor); self.btn_tv_layout.clicked.connect(self._configure_tv_layout)
        hdr_row.addWidget(self.btn_tv_live); hdr_row.addWidget(self.btn_tv_layout); lf.addLayout(hdr_row)

        self.tv_toast_lbl = QLabel(""); self.tv_toast_lbl.setObjectName("LeakCalloutBanner"); self.tv_toast_lbl.setWordWrap(True); self.tv_toast_lbl.hide(); lf.addWidget(self.tv_toast_lbl)

        # 1. Trade Identity & Setup Card
        top_card = QFrame(); top_card.setObjectName("BentoCard"); tc = QVBoxLayout(top_card); tc.setContentsMargins(14, 12, 14, 12); tc.setSpacing(10)
        r1 = QHBoxLayout(); r1.setSpacing(10)
        self.dt_edit = NoWheelDateTimeEdit(QDateTime.currentDateTime()); self.dt_edit.setDisplayFormat("yyyy-MM-dd HH:mm"); self.dt_edit.setCalendarPopup(True)
        if self.dt_edit.lineEdit():
            self.dt_edit.lineEdit().setAlignment(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft)
            self.dt_edit.lineEdit().setStyleSheet("QLineEdit { background: transparent; border: none; padding: 0px 2px; margin: 0px; min-height: 0px; }")
        self.symbol_combo = NoWheelComboBox(); self.symbol_combo.setEditable(True); self.symbol_combo.setInsertPolicy(NoWheelComboBox.InsertPolicy.NoInsert); self.symbol_combo.addItem("")
        for sym in _get_instrument_choices(): self.symbol_combo.addItem(sym)
        if self.symbol_combo.lineEdit():
            self.symbol_combo.lineEdit().setPlaceholderText("Select instrument...")
            self.symbol_combo.lineEdit().setAlignment(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft)
            self.symbol_combo.lineEdit().setStyleSheet("QLineEdit { background: transparent; border: none; padding: 0px 2px; margin: 0px; min-height: 0px; }")
        self.symbol_combo.currentTextChanged.connect(self._on_math_inputs_changed)
        self.dir_combo = NoWheelComboBox(); self.dir_combo.addItems(["Long", "Short"]); self.dir_combo.currentTextChanged.connect(self._on_math_inputs_changed)
        self.status_combo = NoWheelComboBox(); self.status_combo.addItems(["Live", "Missed", "Sim"]); self.status_combo.currentTextChanged.connect(self._on_status_changed)
        r1.addWidget(self._labeled("LOGGED DATE & TIME", self.dt_edit), 2); r1.addWidget(self._labeled("INSTRUMENT", self.symbol_combo), 2)
        r1.addWidget(self._labeled("DIRECTION", self.dir_combo), 1); r1.addWidget(self._labeled("STATUS", self.status_combo), 1); tc.addLayout(r1)

        r2 = QHBoxLayout(); r2.setSpacing(10)
        self.playbook_combo = NoWheelComboBox(); self.playbook_combo.addItem("None / Off-Playbook", None)
        for pb_id, label in build_hierarchical_playbooks(): self.playbook_combo.addItem(label, pb_id)
        self.playbook_combo.currentIndexChanged.connect(self._refresh_playbook_sidebar)
        self.tf_pills = PillSelectorRow(tradingview_bridge.TIMEFRAME_OPTIONS, tone_map={"15S": "blue", "1m": "blue", "5m": "blue", "15m": "blue", "30m": "blue"}, compact=True)
        self.tf_pills.set_value("15S")
        r2.addWidget(self._labeled("TRADE SETUP", self.playbook_combo), 3); r2.addWidget(self._labeled("EXECUTION TIMEFRAME", self.tf_pills), 2); tc.addLayout(r2)
        lf.addWidget(top_card)
        try:
            from performance.telemetry_bridge import DayReadinessContextStrip
            self.day_telemetry_strip = DayReadinessContextStrip(self)
            lf.addWidget(self.day_telemetry_strip)
            self.dt_edit.dateTimeChanged.connect(lambda _dt: self._refresh_day_telemetry())
            self._refresh_day_telemetry()
        except Exception:
            self.day_telemetry_strip = None

        # Hidden compatibility widgets (preserve legacy DB fields without cluttering UI)
        self.setup_grade_combo = NoWheelComboBox(); self.setup_grade_combo.addItems(["", "A+", "A", "B", "C", "Invalid"]); self.setup_grade_combo.hide()
        self.exec_grade_combo = NoWheelComboBox(); self.exec_grade_combo.addItems(["", "A+", "A", "B", "C", "F"]); self.exec_grade_combo.hide()
        self.exec_grade_pills = PillSelectorRow(["A+", "A", "B", "C", "F"], compact=True); self.exec_grade_pills.hide()
        self.mental_pills = PillSelectorRow(database.EXECUTION_PILL_OPTIONS["mental_state"], compact=True); self.mental_pills.hide()

        # 2. THE CHART · SETUP QUALITY (Setup Grade + Market Regime + Collapsible Confluences)
        chart_card = QFrame(); chart_card.setObjectName("BentoCard"); chart_card.setStyleSheet("QFrame#BentoCard { border: 1px solid rgba(100, 210, 255, 0.22); }")
        ch_l = QVBoxLayout(chart_card); ch_l.setContentsMargins(14, 12, 14, 12); ch_l.setSpacing(10)
        ch_hdr = QLabel("THE CHART  ·  SETUP QUALITY"); ch_hdr.setStyleSheet("color: #64D2FF; font-size: 11px; font-weight: 800; letter-spacing: 0.9px; background: transparent;"); ch_l.addWidget(ch_hdr)
        self.setup_grade_pills = PillSelectorRow(["A+", "A", "B", "C", "Invalid"], tone_map={"A+": "green", "A": "green", "B": "blue", "C": "amber", "Invalid": "red"}, compact=True)
        self.setup_grade_pills.value_changed.connect(lambda v: self.setup_grade_combo.setCurrentText(v))
        ch_l.addWidget(self._labeled("SETUP GRADE (WAS THE SETUP CLEAN?)", self.setup_grade_pills))
        self.regime_pills = PillSelectorRow(database.EXECUTION_PILL_OPTIONS["market_regime"], tone_map={"Trend": "green", "Range": "blue", "Chop": "amber", "News": "red"}, compact=True)
        ch_l.addWidget(self._labeled("MARKET REGIME", self.regime_pills))

        self._confluences_expanded = False
        conf_hdr_row = QHBoxLayout(); conf_hdr_row.setContentsMargins(0, 2, 0, 0); conf_hdr_row.setSpacing(8)
        self.btn_conf_toggle = QPushButton("▸  Confluences")
        self.btn_conf_toggle.setObjectName("CollapseToggleButton")
        self.btn_conf_toggle.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_conf_toggle.clicked.connect(self._toggle_confluences_drawer)
        self.conf_summary_pill = QLabel("None selected")
        self.conf_summary_pill.setObjectName("InspectorPillNeutral")
        conf_hdr_row.addWidget(self.btn_conf_toggle); conf_hdr_row.addStretch(); conf_hdr_row.addWidget(self.conf_summary_pill)
        ch_l.addLayout(conf_hdr_row)

        self.chart_eval_host = QWidget(); self.chart_eval_host.setObjectName("TransparentWrap")
        self.chart_eval_host_layout = QVBoxLayout(self.chart_eval_host); self.chart_eval_host_layout.setContentsMargins(0, 4, 0, 0); self.chart_eval_host_layout.setSpacing(6)
        self.chart_eval_host.hide()
        ch_l.addWidget(self.chart_eval_host)
        lf.addWidget(chart_card)

        # 3. ENTRY, STOP LOSS, EXIT (My vs. Ideal Side-by-Side) & SIZING
        exec_grid = QGridLayout(); exec_grid.setSpacing(10)
        self.entry_edit = QLineEdit(); self.entry_edit.setPlaceholderText("My entry"); self.entry_edit.textChanged.connect(self._on_math_inputs_changed)
        self.ideal_entry_edit = QLineEdit(); self.ideal_entry_edit.setPlaceholderText("Ideal entry"); self.ideal_entry_edit.textChanged.connect(self._recalc_ideal_comparison)
        self.entry_delta_lbl = QLabel(""); self.entry_delta_lbl.setStyleSheet("color: #8E8E93; font-size: 11px; font-weight: 700; background: transparent;")
        self.entry_pills = PillSelectorRow(database.EXECUTION_PILL_OPTIONS["entry_tag"], tone_map={"Anticipated": "amber", "Textbook": "green", "Late": "amber", "Chased": "red"})

        self.stop_edit = QLineEdit(); self.stop_edit.setPlaceholderText("My stop"); self.stop_edit.textChanged.connect(self._on_math_inputs_changed)
        self.ideal_stop_edit = QLineEdit(); self.ideal_stop_edit.setPlaceholderText("Ideal stop"); self.ideal_stop_edit.textChanged.connect(self._recalc_ideal_comparison)
        self.stop_delta_lbl = QLabel(""); self.stop_delta_lbl.setStyleSheet("color: #8E8E93; font-size: 11px; font-weight: 700; background: transparent;")
        self.stop_pills = PillSelectorRow(database.EXECUTION_PILL_OPTIONS["stop_tag"], tone_map={"Too Tight": "amber", "Structural": "green", "Too Wide": "amber", "Moved/Ignored": "red"})

        self.exit_edit = QLineEdit(); self.exit_edit.setPlaceholderText("My exit"); self.exit_edit.textChanged.connect(self._on_math_inputs_changed)
        self.ideal_exit_edit = QLineEdit(); self.ideal_exit_edit.setPlaceholderText("Ideal exit"); self.ideal_exit_edit.textChanged.connect(self._recalc_ideal_comparison)
        self.exit_delta_lbl = QLabel(""); self.exit_delta_lbl.setStyleSheet("color: #8E8E93; font-size: 11px; font-weight: 700; background: transparent;")
        self.exit_pills = PillSelectorRow(database.EXECUTION_PILL_OPTIONS["exit_tag"], tone_map={"Cut Early": "amber", "Target Hit": "green", "Trailed Well": "green", "Held Too Long": "red"})

        self.size_edit = QLineEdit(); self.size_edit.setPlaceholderText("Contracts / Lots"); self.size_edit.textChanged.connect(self._on_math_inputs_changed)
        self.size_pills = PillSelectorRow(database.EXECUTION_PILL_OPTIONS["size_tag"], tone_map={"Undersized": "amber", "Right-Sized": "green", "Oversized": "red", "Failed to Add": "amber"})

        exec_grid.addWidget(self._exec_compare_cell("ENTRY", "MY ENTRY", self.entry_edit, "IDEAL ENTRY", self.ideal_entry_edit, self.entry_delta_lbl, self.entry_pills), 0, 0)
        exec_grid.addWidget(self._exec_compare_cell("STOP LOSS", "MY STOP", self.stop_edit, "IDEAL STOP", self.ideal_stop_edit, self.stop_delta_lbl, self.stop_pills), 0, 1)
        exec_grid.addWidget(self._exec_compare_cell("EXIT", "MY EXIT", self.exit_edit, "IDEAL EXIT", self.ideal_exit_edit, self.exit_delta_lbl, self.exit_pills), 1, 0)
        exec_grid.addWidget(self._exec_cell("SIZING", self.size_edit, self.size_pills), 1, 1)
        lf.addLayout(exec_grid)

        # 4. Collapsible OUTPUTS, EXCURSIONS & CONTEXT Drawer (Calculated R, P&L, MFE/MAE, Account, Session)
        stats_card = QFrame(); stats_card.setObjectName("BentoCard"); sc = QVBoxLayout(stats_card); sc.setContentsMargins(14, 10, 14, 10); sc.setSpacing(8)
        st_hdr = QHBoxLayout(); st_hdr.setSpacing(8)
        self.btn_stats_toggle = QPushButton("▸  Trade Outputs, Excursions && Context")
        self.btn_stats_toggle.setObjectName("CollapseToggleButton"); self.btn_stats_toggle.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_stats_toggle.clicked.connect(self._toggle_stats_drawer)
        self.stats_summary_pill = QLabel("0.00R  ·  0.00"); self.stats_summary_pill.setObjectName("InspectorPillNeutral")
        st_hdr.addWidget(self.btn_stats_toggle); st_hdr.addStretch(); st_hdr.addWidget(self.stats_summary_pill)
        sc.addLayout(st_hdr)

        self.stats_body = QWidget(); self.stats_body.setStyleSheet("background: transparent;"); sb = QVBoxLayout(self.stats_body); sb.setContentsMargins(0, 6, 0, 2); sb.setSpacing(10)

        res_row = QHBoxLayout(); res_row.setSpacing(10)
        r_box = QWidget(); r_box.setObjectName("TransparentWrap"); rv = QVBoxLayout(r_box); rv.setContentsMargins(0, 0, 0, 0); rv.setSpacing(4)
        rt = QHBoxLayout(); rt.setContentsMargins(0, 0, 0, 0); rl = QLabel("CALCULATED R-MULTIPLE"); rl.setObjectName("MetricLabel")
        self.manual_r_chk = QCheckBox("Manual Override"); self.manual_r_chk.toggled.connect(self._toggle_manual_r)
        rt.addWidget(rl); rt.addStretch(); rt.addWidget(self.manual_r_chk)
        self.r_edit = QLineEdit(); self.r_edit.setPlaceholderText("Auto-calculated from Entry/Stop/Exit"); self.r_edit.setReadOnly(True); self.r_edit.textChanged.connect(self._update_stats_summary_pill)
        rv.addLayout(rt); rv.addWidget(self.r_edit)

        pnl_box = QWidget(); pnl_box.setObjectName("TransparentWrap"); pv = QVBoxLayout(pnl_box); pv.setContentsMargins(0, 0, 0, 0); pv.setSpacing(4)
        pt = QHBoxLayout(); pt.setContentsMargins(0, 0, 0, 0); pl = QLabel("NET P&L"); pl.setObjectName("MetricLabel")
        self.pnl_mode_lbl = QLabel("Manual"); self.pnl_mode_lbl.setStyleSheet("color: #8E8E93; font-size: 11px; background: transparent;")
        pt.addWidget(pl); pt.addStretch(); pt.addWidget(self.pnl_mode_lbl); pv.addLayout(pt)
        pi = QHBoxLayout(); pi.setSpacing(6)
        self.pnl_edit = QLineEdit(); self.pnl_edit.setPlaceholderText("Auto futures or manual"); self.pnl_edit.textEdited.connect(self._on_pnl_manual_edit)
        self.btn_pnl_auto = QPushButton("Auto"); self.btn_pnl_auto.setObjectName("SecondaryButton"); self.btn_pnl_auto.setFixedWidth(64); self.btn_pnl_auto.setCursor(Qt.CursorShape.PointingHandCursor); self.btn_pnl_auto.clicked.connect(self._force_recalc_pnl); self.btn_pnl_auto.hide()
        pi.addWidget(self.pnl_edit, 1); pi.addWidget(self.btn_pnl_auto); pv.addLayout(pi)
        res_row.addWidget(r_box, 1); res_row.addWidget(pnl_box, 1); sb.addLayout(res_row)

        r_mfe = QHBoxLayout(); r_mfe.setSpacing(10)
        self.mfe_price_edit = QLineEdit(); self.mfe_price_edit.setPlaceholderText("Best price"); self.mfe_price_edit.textChanged.connect(self._recalc_excursions)
        self.mae_price_edit = QLineEdit(); self.mae_price_edit.setPlaceholderText("Worst price"); self.mae_price_edit.textChanged.connect(self._recalc_excursions)
        self.mfe_r_display = QLineEdit("—"); self.mfe_r_display.setReadOnly(True); self.mae_r_display = QLineEdit("—"); self.mae_r_display.setReadOnly(True)
        for t, w in (("MFE PRICE", self.mfe_price_edit), ("MAE PRICE", self.mae_price_edit), ("MFE (R)", self.mfe_r_display), ("MAE (R)", self.mae_r_display)): r_mfe.addWidget(self._labeled(t, w))
        sb.addLayout(r_mfe)

        r_acct = QHBoxLayout(); r_acct.setSpacing(10)
        self.account_edit = QLineEdit(); self.account_edit.setPlaceholderText("Optional (e.g. Live, Eval)")
        self.session_edit = QLineEdit(); self.session_edit.setPlaceholderText("Optional (e.g. NY AM, London)")
        r_acct.addWidget(self._labeled("ACCOUNT", self.account_edit)); r_acct.addWidget(self._labeled("SESSION", self.session_edit)); sb.addLayout(r_acct)

        self.stats_body.hide(); sc.addWidget(self.stats_body); lf.addWidget(stats_card)

        # 5. Execution Strengths & Leaks Chips
        chip_card = QFrame(); chip_card.setObjectName("BentoCard"); cc = QVBoxLayout(chip_card); cc.setContentsMargins(14, 12, 14, 12); cc.setSpacing(8)
        ch_hdr2 = QHBoxLayout()
        lbl_g = QLabel("EXECUTION STRENGTHS"); lbl_g.setStyleSheet("color: #30D158; font-size: 11px; font-weight: 700; letter-spacing: 0.6px; background: transparent;")
        self.btn_custom_toggle = QPushButton("+ Custom Tag"); self.btn_custom_toggle.setObjectName("SubtleMiniBtn"); self.btn_custom_toggle.setCursor(Qt.CursorShape.PointingHandCursor); self.btn_custom_toggle.clicked.connect(self._toggle_custom_chip_bar)
        ch_hdr2.addWidget(lbl_g); ch_hdr2.addStretch(); ch_hdr2.addWidget(self.btn_custom_toggle); cc.addLayout(ch_hdr2)
        self.green_chips_wrap = QWidget(); self.green_chips_wrap.setObjectName("TransparentWrap"); self.green_flow = FlowLayout(self.green_chips_wrap, margin=0, h_spacing=6, v_spacing=6); cc.addWidget(self.green_chips_wrap)
        lbl_r = QLabel("EXECUTION LEAKS"); lbl_r.setStyleSheet("color: #FF453A; font-size: 11px; font-weight: 700; letter-spacing: 0.6px; background: transparent;"); cc.addWidget(lbl_r)
        self.red_chips_wrap = QWidget(); self.red_chips_wrap.setObjectName("TransparentWrap"); self.red_flow = FlowLayout(self.red_chips_wrap, margin=0, h_spacing=6, v_spacing=6); cc.addWidget(self.red_chips_wrap)
        self.custom_chip_bar = QWidget(); self.custom_chip_bar.setStyleSheet("background: transparent;"); cr = QHBoxLayout(self.custom_chip_bar); cr.setContentsMargins(0, 6, 0, 0); cr.setSpacing(8)
        self.custom_chip_input = QLineEdit(); self.custom_chip_input.setPlaceholderText("New tag label (saved permanently)..."); self.custom_chip_input.returnPressed.connect(self._add_custom_chip)
        self.custom_chip_cat = NoWheelComboBox(); self.custom_chip_cat.addItems(["Strength", "Leak"]); self.custom_chip_cat.setFixedWidth(130)
        b_ac = QPushButton("Add"); b_ac.setObjectName("SecondaryButton"); b_ac.setCursor(Qt.CursorShape.PointingHandCursor); b_ac.clicked.connect(self._add_custom_chip)
        cr.addWidget(self.custom_chip_input, 1); cr.addWidget(self.custom_chip_cat); cr.addWidget(b_ac); self.custom_chip_bar.hide(); cc.addWidget(self.custom_chip_bar); lf.addWidget(chip_card)

        # 6. Notes & Playbook Rule Tweak
        notes_card = QFrame(); notes_card.setObjectName("BentoCard"); nc = QVBoxLayout(notes_card); nc.setContentsMargins(14, 12, 14, 12); nc.setSpacing(8)
        nh = QHBoxLayout(); ktl = QLabel("NOTES / KEY TAKEAWAY"); ktl.setObjectName("BentoSectionLabel")
        self.btn_tweak_toggle = QPushButton("+ Playbook Update"); self.btn_tweak_toggle.setObjectName("TweakExpanderButton"); self.btn_tweak_toggle.setCursor(Qt.CursorShape.PointingHandCursor); self.btn_tweak_toggle.clicked.connect(self._toggle_tweak_box)
        nh.addWidget(ktl); nh.addStretch(); nh.addWidget(self.btn_tweak_toggle); nc.addLayout(nh)
        self.key_takeaway_edit = ScrollFriendlyTextEdit(); self.key_takeaway_edit.setAcceptRichText(False); self.key_takeaway_edit.setAcceptDrops(False)
        self.key_takeaway_edit.setPlaceholderText("What stood out on this trade? (Chart behavior vs. your execution)"); self.key_takeaway_edit.setFixedHeight(60); nc.addWidget(self.key_takeaway_edit)
        self.tweak_body = QWidget(); self.tweak_body.setStyleSheet("background: transparent;"); tbl = QVBoxLayout(self.tweak_body); tbl.setContentsMargins(0, 4, 0, 0); tbl.setSpacing(4)
        tbh = QLabel("Playbook rule tweak (queues in linked Playbook's Changelog):"); tbh.setStyleSheet("color: #F0B469; font-size: 11px; font-weight: 600; background: transparent;"); tbl.addWidget(tbh)
        self.rule_tweak_edit = ScrollFriendlyTextEdit(); self.rule_tweak_edit.setAcceptRichText(False); self.rule_tweak_edit.setAcceptDrops(False); self.rule_tweak_edit.setPlaceholderText("e.g. Only take 50–78.6% pullbacks when 15s VWAP agrees..."); self.rule_tweak_edit.setFixedHeight(56); tbl.addWidget(self.rule_tweak_edit)
        self.tweak_body.hide(); nc.addWidget(self.tweak_body); lf.addWidget(notes_card)

        lf.addStretch(); left_scroll.setWidget(left_widget); splitter.addWidget(left_scroll)

        # RIGHT PANE: HERO CHART STUDIO (TOP) + EXECUTION CHECKLIST (BOTTOM)
        right_pane = QFrame(); right_pane.setObjectName("TreePane"); rp_l = QVBoxLayout(right_pane); rp_l.setContentsMargins(0, 0, 0, 0)
        right_scroll = QScrollArea(); right_scroll.setWidgetResizable(True); right_scroll.setFrameShape(QFrame.Shape.NoFrame); right_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        r_host = QWidget(); r_host.setStyleSheet("background-color: #111216;"); rh_vl = QVBoxLayout(r_host); rh_vl.setContentsMargins(18, 16, 18, 20); rh_vl.setSpacing(14)

        studio_card = QFrame(); studio_card.setObjectName("BentoCard"); stl = QVBoxLayout(studio_card); stl.setContentsMargins(14, 12, 14, 14); stl.setSpacing(10)
        sth = QHBoxLayout(); sth.setSpacing(8)
        it = QLabel("CHARTS  &  ANNOTATION"); it.setStyleSheet("color: #F5F5F7; font-size: 12px; font-weight: 800; letter-spacing: 0.9px; background: transparent;")
        self.clip_ready_lbl = QLabel("Press ⌥S in TV or ⌘V to paste"); self.clip_ready_lbl.setStyleSheet("color: #8E8E93; font-size: 11px; background: transparent;")
        sth.addWidget(it); sth.addStretch(); sth.addWidget(self.clip_ready_lbl); stl.addLayout(sth)

        cap_row = QHBoxLayout(); cap_row.setSpacing(8)
        self.shot_tf_combo = NoWheelComboBox(); self.shot_tf_combo.addItems(["30m", "1m", "15S", "5m", "15m", "None"]); self.shot_tf_combo.setCurrentText("15S"); self.shot_tf_combo.hide()
        self.shot_tf_pills = PillSelectorRow(["30m", "1m", "15S", "5m", "15m"], tone_map={"30m": "blue", "1m": "blue", "15S": "blue", "5m": "blue", "15m": "blue"}, compact=True)
        self.shot_tf_pills.set_value("15S"); self.shot_tf_pills.value_changed.connect(lambda v: self.shot_tf_combo.setCurrentText(v or "None"))
        b_pst = QPushButton("Paste Chart (⌘V)"); b_pst.setObjectName("PrimaryButton"); b_pst.setCursor(Qt.CursorShape.PointingHandCursor); b_pst.clicked.connect(self.paste_from_clipboard)
        b_up = QPushButton("Upload"); b_up.setObjectName("SecondaryButton"); b_up.setCursor(Qt.CursorShape.PointingHandCursor); b_up.clicked.connect(self._upload_images)
        cap_row.addWidget(self.shot_tf_pills, 1); cap_row.addWidget(b_pst); cap_row.addWidget(b_up); stl.addLayout(cap_row)

        tv_bar = QHBoxLayout(); tv_bar.setSpacing(8)
        self.tv_link_input = QLineEdit(); self.tv_link_input.setPlaceholderText("Paste TradingView ⌥S link (https://www.tradingview.com/x/...) and press Return..."); self.tv_link_input.returnPressed.connect(self._import_from_tv_input)
        b_tvi = QPushButton("Import TV Chart"); b_tvi.setObjectName("SecondaryButton"); b_tvi.setCursor(Qt.CursorShape.PointingHandCursor); b_tvi.clicked.connect(self._import_from_tv_input)
        tv_bar.addWidget(self.tv_link_input, 1); tv_bar.addWidget(b_tvi); stl.addLayout(tv_bar)

        self.gallery_zone = GalleryDropZone(); self.gallery_zone.setObjectName("ModalDropZone"); self.gallery_zone.setMinimumHeight(210)
        self.gallery_zone.files_dropped.connect(self._add_image_files); self.gallery_zone.qimage_dropped.connect(self._add_qimage)
        gz = QVBoxLayout(self.gallery_zone); gz.setContentsMargins(12, 12, 12, 12); gz.setSpacing(10)
        self.gallery_empty = QLabel("Drop 30m / 1m / 15S charts here, press ⌘V to paste, or import a TradingView ⌥S link.\nClick any chart to annotate or compare 50/50 against your Master Blueprint.")
        self.gallery_empty.setObjectName("CardMeta"); self.gallery_empty.setWordWrap(True); self.gallery_empty.setAlignment(Qt.AlignmentFlag.AlignCenter); gz.addWidget(self.gallery_empty)
        self.gallery_grid = QGridLayout(); self.gallery_grid.setSpacing(10); gz.addLayout(self.gallery_grid)
        stl.addWidget(self.gallery_zone); rh_vl.addWidget(studio_card)

        self.ref_container = QWidget(); self.ref_container.setStyleSheet("background: transparent;")
        self.ref_layout = QVBoxLayout(self.ref_container); self.ref_layout.setContentsMargins(2, 4, 2, 8); self.ref_layout.setSpacing(10)
        rh_vl.addWidget(self.ref_container); rh_vl.addStretch(1)
        right_scroll.setWidget(r_host); rp_l.addWidget(right_scroll); splitter.addWidget(right_pane)
        splitter.setSizes([780, 780]); root.addWidget(splitter, 1)

        bottom = QFrame(); bottom.setObjectName("ModalFooterBar"); bb = QHBoxLayout(bottom); bb.setContentsMargins(20, 12, 20, 12); bb.setSpacing(10)
        if self.trade_id is not None:
            b_del = QPushButton("Delete Trade"); b_del.setObjectName("DangerButton"); b_del.setCursor(Qt.CursorShape.PointingHandCursor); b_del.clicked.connect(self._delete_this_trade); bb.addWidget(b_del)
        bb.addStretch()
        b_can = QPushButton("Cancel"); b_can.setObjectName("SecondaryButton"); b_can.setCursor(Qt.CursorShape.PointingHandCursor); b_can.clicked.connect(self.reject)
        if self._queue_position is not None:
            b_sk = QPushButton("Skip →"); b_sk.setObjectName("SecondaryButton"); b_sk.setCursor(Qt.CursorShape.PointingHandCursor); b_sk.clicked.connect(self._skip_queue_item); bb.addWidget(b_sk)
        save_lbl = ("Complete & Next →" if self._queue_position[0] < self._queue_position[1] else "Complete Final Review") if self._queue_position else "Save Review"
        b_sav = QPushButton(save_lbl); b_sav.setObjectName("PrimaryButton"); b_sav.setCursor(Qt.CursorShape.PointingHandCursor); b_sav.clicked.connect(self._save_trade)
        bb.addWidget(b_can); bb.addWidget(b_sav); root.addWidget(bottom)

    @staticmethod
    def _exec_cell(label_text: str, line_edit: QLineEdit, pills: PillSelectorRow) -> QFrame:
        card = QFrame()
        card.setObjectName("BentoCard")
        v = QVBoxLayout(card)
        v.setContentsMargins(12, 10, 12, 10)
        v.setSpacing(7)
        lbl = QLabel(label_text)
        lbl.setObjectName("MetricLabel")
        v.addWidget(lbl)
        v.addWidget(line_edit)
        v.addWidget(pills)
        return card

    @staticmethod
    def _labeled(label_text: str, widget: QWidget) -> QWidget:
        box = QWidget()
        box.setObjectName("TransparentWrap")
        v = QVBoxLayout(box)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(4)
        lbl = QLabel(label_text)
        lbl.setObjectName("MetricLabel")
        v.addWidget(lbl)
        v.addWidget(widget)
        return box

    def _toggle_stats_drawer(self):
        self._stats_expanded = not self._stats_expanded
        self.stats_body.setVisible(self._stats_expanded)
        self.btn_stats_toggle.setText(f"{'▾' if self._stats_expanded else '▸'}  Trade Outputs, Excursions && Context")

    def _toggle_custom_chip_bar(self):
        self._custom_chip_open = not self._custom_chip_open
        self.custom_chip_bar.setVisible(self._custom_chip_open)
        self.btn_custom_toggle.setText("Done" if self._custom_chip_open else "+ Custom Tag")
        if self._custom_chip_open:
            self.custom_chip_input.setFocus()

    def _set_tweak_expanded(self, expanded: bool):
        self._tweak_expanded = expanded
        self.tweak_body.setVisible(expanded)
        self.btn_tweak_toggle.setText("▾  Playbook Update" if expanded else "+ Playbook Update")

    def _toggle_tweak_box(self):
        self._set_tweak_expanded(not self._tweak_expanded)
        if self._tweak_expanded:
            self.rule_tweak_edit.setFocus()

    def _update_stats_summary_pill(self):
        r_val = parse_float(self.r_edit.text()) or 0.0
        pnl_val = parse_float(self.pnl_edit.text()) or 0.0
        parts = [f"{r_val:+.2f}R", f"{pnl_val:+.2f}"]
        if self._current_mfe_r is not None:
            parts.append(f"MFE {self._current_mfe_r:+.1f}R")
        self.stats_summary_pill.setText("  ·  ".join(parts))

        tone = "InspectorPillGreen" if r_val > 0 else ("InspectorPillRed" if r_val < 0 else "InspectorPillNeutral")
        if self.stats_summary_pill.objectName() != tone:
            self.stats_summary_pill.setObjectName(tone)
            self.stats_summary_pill.style().unpolish(self.stats_summary_pill)
            self.stats_summary_pill.style().polish(self.stats_summary_pill)

    def _rebuild_smb_chips(self, selected_names: set[str]):
        clear_layout(self.green_flow)
        clear_layout(self.red_flow)
        self._strength_chip_btns.clear()
        self._leak_chip_btns.clear()

        sel_lower = {s.lower() for s in selected_names}

        for tg in database.get_all_tags("Strength"):
            name = tg["name"]
            btn = QPushButton(name)
            btn.setObjectName("SmbChipGreen")
            btn.setCheckable(True)
            btn.setChecked(name.lower() in sel_lower)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            self._strength_chip_btns[name] = btn
            self.green_flow.addWidget(btn)

        for tg in database.get_all_tags("Mistake"):
            name = tg["name"]
            btn = QPushButton(name)
            btn.setObjectName("SmbChipRed")
            btn.setCheckable(True)
            btn.setChecked(name.lower() in sel_lower)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            self._leak_chip_btns[name] = btn
            self.red_flow.addWidget(btn)

    def _selected_chip_names(self) -> tuple[list[str], list[str]]:
        strengths = [name for name, btn in self._strength_chip_btns.items() if btn.isChecked()]
        leaks = [name for name, btn in self._leak_chip_btns.items() if btn.isChecked()]
        return strengths, leaks

    def _add_custom_chip(self):
        raw = self.custom_chip_input.text().strip()
        if not raw:
            return
        cat = "Strength" if self.custom_chip_cat.currentIndex() == 0 else "Mistake"
        ok, chip_name, _err = database.create_custom_chip(raw, cat)
        if not ok:
            return
        cur_s, cur_m = self._selected_chip_names()
        selected = set(cur_s + cur_m)
        selected.add(chip_name)
        self._rebuild_smb_chips(selected)
        self.custom_chip_input.clear()

    def _populate_initial_data(self):
        self.playbook_combo.blockSignals(True)
        selected_chips: set[str] = set()

        if self._existing_trade:
            t = self._existing_trade
            dt = QDateTime.fromString(t["date_time"], "yyyy-MM-dd HH:mm")
            if dt.isValid():
                self.dt_edit.setDateTime(dt)

            sym = (t.get("symbol") or "").strip().upper()
            idx_s = self.symbol_combo.findText(sym, Qt.MatchFlag.MatchFixedString)
            if idx_s >= 0:
                self.symbol_combo.setCurrentIndex(idx_s)
            else:
                self.symbol_combo.setEditText(sym)

            self.dir_combo.setCurrentText(t["direction"])
            self.status_combo.setCurrentText(t.get("trade_status") or "Live")
            self.account_edit.setText(t.get("account", "") or "")
            self.session_edit.setText(t.get("session", "") or "")
            sg = (t.get("setup_grade") or "").strip(); eg = (t.get("execution_grade") or "").strip(); tfv = t.get("timeframe") or "15S"
            self.setup_grade_combo.setCurrentText(sg); self.setup_grade_pills.set_value(sg)
            self.exec_grade_combo.setCurrentText(eg); self.exec_grade_pills.set_value(eg)
            self.tf_pills.set_value(tfv); self.shot_tf_pills.set_value(tfv); self.shot_tf_combo.setCurrentText(tfv)

            self.regime_pills.set_value(t.get("market_regime", ""))
            self.mental_pills.set_value(t.get("mental_state", ""))
            self.entry_pills.set_value(t.get("entry_tag", ""))
            self.stop_pills.set_value(t.get("stop_tag", ""))
            self.exit_pills.set_value(t.get("exit_tag", ""))
            self.size_pills.set_value(t.get("size_tag", ""))

            if t.get("entry_price") is not None:
                self.entry_edit.setText(str(t["entry_price"]))
            if t.get("stop_loss") is not None:
                self.stop_edit.setText(str(t["stop_loss"]))
            if t.get("exit_price") is not None:
                self.exit_edit.setText(str(t["exit_price"]))
            if t.get("position_size") is not None:
                self.size_edit.setText(str(t["position_size"]))
            if t.get("mfe_price") is not None:
                self.mfe_price_edit.setText(str(t["mfe_price"]))
            if t.get("mae_price") is not None:
                self.mae_price_edit.setText(str(t["mae_price"]))
            _ip = _load_ideal_prices(int(t["id"]))
            if _ip["ideal_entry_price"] is not None: self.ideal_entry_edit.setText(str(_ip["ideal_entry_price"]))
            if _ip["ideal_stop_loss"] is not None: self.ideal_stop_edit.setText(str(_ip["ideal_stop_loss"]))
            if _ip["ideal_exit_price"] is not None: self.ideal_exit_edit.setText(str(_ip["ideal_exit_price"]))

            self._pnl_user_edited = True
            self.pnl_edit.setText(f"{t.get('net_pnl', 0.0):.2f}")

            is_manual = bool(t.get("r_manual_override"))
            self.manual_r_chk.setChecked(is_manual)
            self.r_edit.setReadOnly(not is_manual)
            self.r_edit.setText(f"{t.get('r_multiple', 0.0):.2f}")

            pb_idx = self.playbook_combo.findData(t.get("playbook_id"))
            self.playbook_combo.setCurrentIndex(pb_idx if pb_idx >= 0 else 0)

            takeaway = (t.get("key_takeaway") or "").strip()
            if not takeaway:
                takeaway = (t.get("notes") or t.get("notes_well") or "").strip()
            self.key_takeaway_edit.setPlainText(takeaway)

            tweak = (t.get("rule_tweak_note") or "").strip()
            self.rule_tweak_edit.setPlainText(tweak)
            self._set_tweak_expanded(bool(tweak))

            for tg in t.get("tags_detailed") or []:
                if tg.get("category") in ("Strength", "Mistake"):
                    selected_chips.add(tg["name"])
                else:
                    self._preserved_context_tags.append(tg["name"])
        elif self._default_playbook_id is not None:
            pb_idx = self.playbook_combo.findData(self._default_playbook_id)
            if pb_idx >= 0:
                self.playbook_combo.setCurrentIndex(pb_idx)

        self.playbook_combo.blockSignals(False)
        self._rebuild_smb_chips(selected_chips)
        self._on_status_changed(self.status_combo.currentText())
        self._update_futures_indicator()
        self._recalc_excursions()
        self._update_stats_summary_pill()
        self._recalc_ideal_comparison()
        self._refresh_day_telemetry()
        self._refresh_playbook_sidebar()
        self._reload_gallery()

    def _on_status_changed(self, status: str):
        self.status_banner.setVisible(status in ("Missed", "Sim"))

    def _toggle_manual_r(self, checked: bool):
        self.r_edit.setReadOnly(not checked)
        if not checked:
            self._recalc_r()

    def _on_pnl_manual_edit(self, _text: str):
        self._pnl_user_edited = True
        self._update_futures_indicator()
        self._update_stats_summary_pill()

    def _force_recalc_pnl(self):
        self._pnl_user_edited = False
        self._recalc_pnl()
        self._update_futures_indicator()
        self._update_stats_summary_pill()

    def _update_futures_indicator(self):
        match = database.resolve_futures_multiplier(self.symbol_combo.currentText())
        if match:
            root, mult = match
            mult_str = f"${mult:g}/pt"
            if self._pnl_user_edited:
                self.pnl_mode_lbl.setText(f"{root} ({mult_str}) · Manual")
                self.pnl_mode_lbl.setStyleSheet("color: #8E8E93; font-size: 11px; background: transparent;")
                self.btn_pnl_auto.show()
            else:
                self.pnl_mode_lbl.setText(f"Auto · {root} {mult_str}")
                self.pnl_mode_lbl.setStyleSheet("color: #64B5F6; font-size: 11px; background: transparent;")
                self.btn_pnl_auto.hide()
        else:
            self.pnl_mode_lbl.setText("Manual")
            self.pnl_mode_lbl.setStyleSheet("color: #8E8E93; font-size: 11px; background: transparent;")
            self.btn_pnl_auto.hide()

    def _on_math_inputs_changed(self):
        self._recalc_r()
        self._recalc_excursions()
        self._recalc_pnl()
        self._update_futures_indicator()
        self._update_stats_summary_pill()
        self._recalc_ideal_comparison()

    def _recalc_pnl(self):
        if self._pnl_user_edited:
            return
        match = database.resolve_futures_multiplier(self.symbol_combo.currentText())
        if not match:
            return
        entry = parse_float(self.entry_edit.text())
        exit_p = parse_float(self.exit_edit.text())
        size = parse_float(self.size_edit.text())
        if entry is None or exit_p is None or size is None:
            return
        _, mult = match
        pts = (exit_p - entry) if self.dir_combo.currentText() == "Long" else (entry - exit_p)
        pnl = pts * mult * size
        self.pnl_edit.setText(f"{pnl:.2f}")

    def _recalc_r(self):
        if self.manual_r_chk.isChecked():
            return
        entry = parse_float(self.entry_edit.text())
        stop = parse_float(self.stop_edit.text())
        exit_p = parse_float(self.exit_edit.text())
        if entry is None or stop is None or exit_p is None:
            self.r_edit.setText("0.00")
            return
        direction = self.dir_combo.currentText()
        risk = (entry - stop) if direction == "Long" else (stop - entry)
        if risk <= 0:
            self.r_edit.setText("0.00")
            return
        reward = (exit_p - entry) if direction == "Long" else (entry - exit_p)
        self.r_edit.setText(f"{reward / risk:.2f}")

    def _recalc_excursions(self):
        entry = parse_float(self.entry_edit.text())
        stop = parse_float(self.stop_edit.text())
        mfe_p = parse_float(self.mfe_price_edit.text())
        mae_p = parse_float(self.mae_price_edit.text())
        direction = self.dir_combo.currentText()

        risk = None
        if entry is not None and stop is not None:
            r_raw = (entry - stop) if direction == "Long" else (stop - entry)
            if r_raw > 0:
                risk = r_raw

        if risk is not None and mfe_p is not None:
            mfe_r = ((mfe_p - entry) if direction == "Long" else (entry - mfe_p)) / risk
            self._current_mfe_r = mfe_r
            self.mfe_r_display.setText(f"{mfe_r:+.2f}R")
            self.mfe_r_display.setStyleSheet("color: #30D158; font-weight: 600;")
        else:
            self._current_mfe_r = None
            self.mfe_r_display.setText("—")
            self.mfe_r_display.setStyleSheet("color: #8E8E93;")

        if risk is not None and mae_p is not None:
            mae_r = ((mae_p - entry) if direction == "Long" else (entry - mae_p)) / risk
            self._current_mae_r = mae_r
            self.mae_r_display.setText(f"{mae_r:+.2f}R")
            self.mae_r_display.setStyleSheet("color: #FF453A; font-weight: 600;")
        else:
            self._current_mae_r = None
            self.mae_r_display.setText("—")
            self.mae_r_display.setStyleSheet("color: #8E8E93;")

        self._update_stats_summary_pill()

    def _refresh_playbook_sidebar(self):
        clear_layout(self.ref_layout); self._checklist_boxes.clear(); self._chk_score_lbl = None
        pb_id = self.playbook_combo.currentData()
        if pb_id is None:
            t = QLabel("Playbook Reference"); t.setObjectName("CardTitle")
            m = QLabel("Choose a Trade Setup on the left to verify its Execution Checklist directly beneath your chart."); m.setObjectName("CardMeta"); m.setWordWrap(True)
            self.ref_layout.addWidget(t); self.ref_layout.addWidget(m); return
        pb = database.get_playbook(pb_id)
        if not pb: return
        hr = QHBoxLayout(); t = QLabel(pb["title"]); t.setObjectName("CardTitle"); hr.addWidget(t)
        if pb.get("associated_tag"):
            p = QLabel(pb["associated_tag"]); p.setObjectName("PillBlue"); hr.addWidget(p)
        hr.addStretch(); self._chk_score_lbl = QLabel(""); hr.addWidget(self._chk_score_lbl); self.ref_layout.addLayout(hr)

        saved_results = {}
        if self._existing_trade and self._existing_trade.get("playbook_id") == pb_id:
            try: saved_results = json.loads(self._existing_trade.get("checklist_results_json") or "{}")
            except Exception: saved_results = {}
        checklist = database.get_checklist(pb_id)
        if checklist:
            chk_card = QFrame(); chk_card.setObjectName("BentoCard"); cl = QVBoxLayout(chk_card); cl.setContentsMargins(14, 12, 14, 12); cl.setSpacing(7)
            ch = QLabel("EXECUTION CHECKLIST"); ch.setObjectName("MetricLabel"); cl.addWidget(ch)
            for idx, item in enumerate(checklist, 1):
                txt = item["rule_text"].strip()
                if not txt: continue
                cb = QCheckBox(f"{idx}.  {txt}"); cb.setCursor(Qt.CursorShape.PointingHandCursor)
                cb.setChecked(bool(saved_results.get(txt, saved_results.get(str(item["id"]), False))))
                cb.toggled.connect(lambda _v: self._update_checklist_score_badge())
                self._checklist_boxes[txt] = cb; cl.addWidget(cb)
            self.ref_layout.addWidget(chk_card); self._update_checklist_score_badge()
        sections = [s for s in database.get_sections(pb_id) if (s.get("content") or "").strip()]
        if sections:
            sh = QLabel("PLAYBOOK RULES"); sh.setObjectName("MetricLabel"); self.ref_layout.addWidget(sh)
            for sec in sections:
                card = QFrame(); card.setObjectName("BentoCard"); sl = QVBoxLayout(card); sl.setContentsMargins(14, 10, 14, 10); sl.setSpacing(5)
                st = QLabel(sec["title"]); st.setStyleSheet("font-weight: 600; color: #F5F5F7; background: transparent;"); st.setWordWrap(True)
                sb = QLabel(sec["content"]); sb.setObjectName("CardMeta"); sb.setWordWrap(True)
                sl.addWidget(st); sl.addWidget(sb); self.ref_layout.addWidget(card)

    def dragEnterEvent(self, event):
        if mime_might_contain_image(event.mimeData()):
            event.acceptProposedAction()
            return
        event.ignore()

    def dragMoveEvent(self, event):
        if mime_might_contain_image(event.mimeData()):
            event.acceptProposedAction()
            return
        event.ignore()

    def dropEvent(self, event):
        mime = event.mimeData()
        if mime.hasUrls():
            paths = extract_image_paths_from_urls(mime.urls())
            if paths:
                self._add_image_files(paths)
                event.acceptProposedAction()
                return
        if mime.hasImage():
            qimg = mime.imageData()
            if qimg is not None and not qimg.isNull():
                self._add_qimage(qimg)
                event.acceptProposedAction()
                return
        event.ignore()

    def eventFilter(self, obj, event):
        if (
            self.isActiveWindow()
            and event.type() == QEvent.Type.KeyPress
            and event.matches(QKeySequence.StandardKey.Paste)
        ):
            clipboard = QApplication.clipboard()
            mime = clipboard.mimeData()
            focus_w = QApplication.focusWidget()
            in_text = isinstance(focus_w, (QLineEdit, QTextEdit))
            if mime.hasUrls():
                paths = extract_image_paths_from_urls(mime.urls())
                if paths:
                    self._add_image_files(paths)
                    return True
            if mime.hasText() and not in_text and tradingview_bridge.extract_tv_snapshot_url(mime.text()):
                self.paste_from_clipboard()
                return True
            if mime.hasImage() and (not in_text or not mime.hasText()):
                self.paste_from_clipboard()
                return True
        return super().eventFilter(obj, event)

    def _upload_images(self):
        files, _ = QFileDialog.getOpenFileNames(
            self,
            "Select Trade Screenshots",
            str(Path.home() / "Desktop"),
            "Images (*.png *.jpg *.jpeg *.webp *.bmp *.gif *.tif *.tiff)",
        )
        if files:
            self._add_image_files(files)

    def _add_image_files(self, paths: list[str]):
        tf = self._active_shot_tf()
        for path in paths:
            rel_path = database.save_image_file(path, "trade")
            if self.trade_id is not None:
                database.add_image("trade", self.trade_id, rel_path, tf, "")
            else:
                self._pending_images.append({"id": -(len(self._pending_images) + 1), "file_path": rel_path, "timeframe": tf, "caption": "", "source_url": ""})
        self._reload_gallery()

    def _add_qimage(self, qimg):
        if qimg is None or qimg.isNull():
            return
        tf = self._active_shot_tf()
        rel_path = database.save_qimage_lossless(qimg, "trade")
        if self.trade_id is not None:
            database.add_image("trade", self.trade_id, rel_path, tf, "")
        else:
            self._pending_images.append({"id": -(len(self._pending_images) + 1), "file_path": rel_path, "timeframe": tf, "caption": "", "source_url": ""})
        self._reload_gallery()

    def _configure_tv_layout(self):
        cur = database.get_setting("tv_layout_url", "")
        val, ok = QInputDialog.getText(
            self,
            "Global Default TradingView Layout",
            "Optional: paste your TradingView chart layout URL (https://www.tradingview.com/chart/XXXXXXXX/).\n"
            "This is shared across all trades. Leave blank to clear.\n"
            "(For an individual trade's Option+S snapshot, use the TradingView link box under SCREENSHOTS instead.)",
            text=cur,
        )
        if ok:
            cleaned = val.strip()
            if cleaned and tradingview_bridge.extract_tv_snapshot_url(cleaned):
                QMessageBox.information(
                    self,
                    "Imported Into This Trade",
                    "You pasted a TradingView snapshot link (/x/...).\n"
                    "Importing it directly into THIS trade's Screenshots instead of saving it globally!",
                )
                self._import_tv_snapshot_url(cleaned)
                return
            database.set_setting("tv_layout_url", cleaned)
            self._show_tv_toast("Cleared global layout URL." if not cleaned else "Saved global default TradingView layout.")

    def _import_from_tv_input(self):
        raw = self.tv_link_input.text().strip()
        if not raw:
            return
        if tradingview_bridge.extract_tv_snapshot_url(raw):
            self._import_tv_snapshot_url(raw)
            self.tv_link_input.clear()
        else:
            QMessageBox.information(
                self,
                "Expected TradingView Snapshot Link",
                "Paste an Option+S snapshot link from TradingView (https://www.tradingview.com/x/...).\n"
                "Tip: In TradingView on Mac, press Option + S to copy the link automatically.",
            )

    def _open_live_tv_chart(self):
        sym = self.symbol_combo.currentText().strip().upper() or "ES"
        tf = self.tf_pills.value() or "15S"
        dt_str = self.dt_edit.dateTime().toString("yyyy-MM-dd HH:mm")
        ts, hint = tradingview_bridge.open_live_tv_chart(sym, tf, dt_str)
        QApplication.clipboard().setText(ts)
        self._show_tv_toast(hint)

    def _show_tv_toast(self, message: str):
        self.tv_toast_lbl.setText(message)
        self.tv_toast_lbl.show()

    def _import_tv_snapshot_url(self, url_text: str):
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            rel_path, share_url, err = tradingview_bridge.download_tv_snapshot_png(url_text, "trade")
        finally:
            QApplication.restoreOverrideCursor()
        if not rel_path:
            QMessageBox.warning(self, "TradingView Snapshot Failed", err)
            return
        tf = "" if self.shot_tf_combo.currentText() == "None" else self.shot_tf_combo.currentText()
        if self.trade_id is not None:
            img_id = database.add_image("trade", self.trade_id, rel_path, tf, "")
            database.set_image_source_url(img_id, share_url)
        else:
            self._pending_images.append(
                {
                    "id": -(len(self._pending_images) + 1),
                    "file_path": rel_path,
                    "timeframe": tf,
                    "caption": "",
                    "source_url": share_url,
                }
            )
        self._reload_gallery()
        self._show_tv_toast(f"Downloaded lossless PNG from TradingView ({tf or 'Chart'}) & saved permanent Alt+S link.")

    def paste_from_clipboard(self):
        clipboard = QApplication.clipboard()
        mime = clipboard.mimeData()
        if mime.hasUrls():
            paths = extract_image_paths_from_urls(mime.urls())
            if paths:
                self._add_image_files(paths)
                return
        if mime.hasImage():
            qimg = clipboard.image()
            if not qimg.isNull():
                self._add_qimage(qimg)
                return
        if mime.hasText():
            tv_url = tradingview_bridge.extract_tv_snapshot_url(mime.text())
            if tv_url:
                self._import_tv_snapshot_url(tv_url)
                return
        QMessageBox.information(
            self,
            "Clipboard Empty",
            "Copy a chart screenshot, image file, or TradingView Alt+S link (tradingview.com/x/...) first, then press ⌘V.",
        )

    def _reload_gallery(self):
        clear_layout(self.gallery_grid)
        imgs = database.get_images("trade", self.trade_id) if self.trade_id is not None else self._pending_images
        self.gallery_empty.setVisible(len(imgs) == 0)
        takeaway = self.key_takeaway_edit.toPlainText().strip()
        single = len(imgs) == 1
        for idx, rec in enumerate(imgs):
            card = TradeImageCard(rec, takeaway_hint=takeaway, hero_size=single)
            card.open_requested.connect(lambda r: self._open_lightbox(r, False, False))
            card.annotate_requested.connect(lambda r: self._open_lightbox(r, True, False))
            card.compare_requested.connect(lambda r: self._open_lightbox(r, False, True))
            card.delete_requested.connect(self._delete_image)
            card.promote_requested.connect(self._promote_image)
            card.send_full_playbook_requested.connect(self._send_full_to_playbook)
            if single: self.gallery_grid.addWidget(card, 0, 0, 1, 2)
            else: self.gallery_grid.addWidget(card, idx // 2, idx % 2)

    def _promote_image(self, img_record: dict, category: str):
        pb_id = self.playbook_combo.currentData()
        if pb_id is None:
            QMessageBox.information(
                self,
                "Select a Playbook Setup",
                "Choose a Trade Setup on this trade before promoting a chart.",
            )
            return

        pb = database.get_playbook(pb_id)
        if not pb:
            return

        takeaway = self.key_takeaway_edit.toPlainText().strip()
        caption = img_record.get("caption", "").strip()
        if not caption:
            sym = self.symbol_combo.currentText().strip().upper() or "Trade"
            side = self.dir_combo.currentText()
            r_txt = self.r_edit.text().strip()
            prefix = f"{sym} {side} ({r_txt}R)" if r_txt else f"{sym} {side}"
            caption = f"{prefix} — {takeaway}" if takeaway else f"{prefix} — {self.dt_edit.dateTime().toString('yyyy-MM-dd')}"

        new_id = database.promote_image_to_playbook(
            img_record["file_path"],
            int(pb_id),
            category=category,
            timeframe=img_record.get("timeframe", ""),
            caption=caption,
        )
        if new_id is not None:
            cat_label = "Textbook Examples" if category == "Example" else "Traps & Fakeouts"
            QMessageBox.information(
                self,
                "Promoted to Playbook",
                f"Copied chart into '{pb['title']}' under {cat_label}.",
            )

    def _open_lightbox(self, img_record: dict, initial_annotate: bool = False, initial_compare: bool = False):
        full_path = database.resolve_image_path(img_record["file_path"])
        if not full_path.exists(): return
        imgs = database.get_images("trade", self.trade_id) if self.trade_id is not None else list(self._pending_images)
        start_idx = next((i for i, r in enumerate(imgs) if r.get("id") == img_record.get("id")), 0)
        pb_id = self.playbook_combo.currentData()
        bp = database.get_playbook_blueprint(int(pb_id)) if pb_id is not None else None
        strengths, leaks = self._selected_chip_names()
        dlg = ChartStudyLightbox(
            imgs, start_index=start_idx, blueprint_record=bp,
            initial_compare=initial_compare, initial_annotate=initial_annotate,
            default_playbook_id=int(pb_id) if pb_id is not None else None,
            force_playbook_id=int(pb_id) if pb_id is not None else None,
            force_playbook_set=(pb_id is not None),
            active_trade_tags={"Strength": strengths, "Mistake": leaks},
            parent=self,
        )
        dlg.details_saved.connect(self._on_lightbox_saved)
        dlg.exec()

    def _on_lightbox_saved(self, image_id: int, timeframe: str, caption: str):
        if image_id > 0:
            database.update_image(image_id, timeframe, caption)
        else:
            for item in self._pending_images:
                if item["id"] == image_id:
                    item["timeframe"] = timeframe
                    item["caption"] = caption
        self._reload_gallery()

    def _delete_image(self, image_id: int):
        if image_id > 0:
            database.delete_image(image_id)
        else:
            remaining = []
            for item in self._pending_images:
                if item["id"] == image_id:
                    fp = database.resolve_image_path(item["file_path"])
                    if fp.exists():
                        fp.unlink()
                else:
                    remaining.append(item)
            self._pending_images = remaining
        self._reload_gallery()

    def _save_trade(self):
        symbol = self.symbol_combo.currentText().strip().upper()
        if not symbol:
            QMessageBox.warning(self, "Missing Instrument", "Please select or type an instrument (e.g. ES, MES, NQ, GBPUSD).")
            self.symbol_combo.setFocus()
            return

        checklist_results = {txt: cb.isChecked() for txt, cb in self._checklist_boxes.items()}
        takeaway = self.key_takeaway_edit.toPlainText().strip()
        tweak_txt = self.rule_tweak_edit.toPlainText().strip()
        strengths, leaks = self._selected_chip_names()

        data = {
            "date_time": self.dt_edit.dateTime().toString("yyyy-MM-dd HH:mm"),
            "symbol": symbol,
            "direction": self.dir_combo.currentText(),
            "trade_status": self.status_combo.currentText(),
            "account": self.account_edit.text().strip(),
            "session": self.session_edit.text().strip(),
            "playbook_id": self.playbook_combo.currentData(),
            "market_regime": self.regime_pills.value(),
            "mental_state": self.mental_pills.value(),
            "entry_tag": self.entry_pills.value(),
            "stop_tag": self.stop_pills.value(),
            "exit_tag": self.exit_pills.value(),
            "size_tag": self.size_pills.value(),
            "entry_price": parse_float(self.entry_edit.text()),
            "stop_loss": parse_float(self.stop_edit.text()),
            "exit_price": parse_float(self.exit_edit.text()),
            "position_size": parse_float(self.size_edit.text()),
            "mfe_price": parse_float(self.mfe_price_edit.text()),
            "mae_price": parse_float(self.mae_price_edit.text()),
            "mfe_r": self._current_mfe_r,
            "mae_r": self._current_mae_r,
            "net_pnl": parse_float(self.pnl_edit.text()) or 0.0,
            "r_multiple": parse_float(self.r_edit.text()) or 0.0,
            "r_manual_override": self.manual_r_chk.isChecked(),
            "setup_grade": self.setup_grade_pills.value() or self.setup_grade_combo.currentText(),
            "execution_grade": self.exec_grade_pills.value() or self.exec_grade_combo.currentText(),
            "checklist_results_json": json.dumps(checklist_results),
            "notes": takeaway,
            "key_takeaway": takeaway,
            "rule_tweak_note": tweak_txt,
        }

        tag_groups = {
            "Strength": strengths,
            "Mistake": leaks,
            "Context": self._preserved_context_tags,
        }

        if self.trade_id is None:
            saved_id = database.create_trade(data, tag_groups)
            for img in self._pending_images:
                _iid = database.add_image("trade", saved_id, img["file_path"], img["timeframe"], img["caption"])
                if img.get("source_url"):
                    database.set_image_source_url(_iid, img["source_url"])
                if img.get("_annotations_cache"):
                    database.save_image_annotations(_iid, img["_annotations_cache"])
            self._pending_images.clear()
            database.set_trade_timeframe(saved_id, self.tf_pills.value() or "15S")
            _save_ideal_prices(saved_id, parse_float(self.ideal_entry_edit.text()), parse_float(self.ideal_stop_edit.text()), parse_float(self.ideal_exit_edit.text()))
            database.set_trade_review_status(saved_id, "Completed")
            alerts = database.evaluate_tilt_triggers(saved_id)
            if alerts:
                from live_session import TiltInterceptorDialog
                TiltInterceptorDialog(alerts, parent=self).exec()
        else:
            database.update_trade(self.trade_id, data, tag_groups)
            database.set_trade_timeframe(self.trade_id, self.tf_pills.value() or "15S")
            _save_ideal_prices(self.trade_id, parse_float(self.ideal_entry_edit.text()), parse_float(self.ideal_stop_edit.text()), parse_float(self.ideal_exit_edit.text()))
            database.set_trade_review_status(self.trade_id, "Completed")

        try:
            from performance.telemetry_bridge import notify_telemetry_changed
            notify_telemetry_changed()
        except Exception:
            pass
        self.accept()

    def _skip_queue_item(self):
        self.skipped = True
        self.accept()

    def _delete_this_trade(self):
        if self.trade_id is None:
            return
        reply = QMessageBox.question(
            self,
            "Delete Trade",
            "Permanently delete this trade and its screenshots?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if reply == QMessageBox.StandardButton.Yes:
            database.delete_trade(self.trade_id)
            self.accept()

    def _rehome_v40_strategy_card(self):
        self._v40_perfect_r_edit = None
        self._v40_conf_picker = None
        try:
            from confluence_widgets import ConfluencePickerWidget
            for lbl in self.findChildren(QLabel):
                if "STRATEGY EVALUATION" not in (lbl.text() or "").upper():
                    continue
                fr = lbl.parentWidget()
                hops = 0
                while fr is not None and type(fr) is not QFrame and hops < 3:
                    fr = fr.parentWidget()
                    hops += 1
                if (
                    fr is not None
                    and type(fr) is QFrame
                    and fr is not self.chart_eval_host
                    and fr.parentWidget() is not self.chart_eval_host
                    and not fr.isAncestorOf(self.chart_eval_host)
                    and not self.chart_eval_host.isAncestorOf(fr)
                ):
                    lbl.hide()
                    for child_lbl in fr.findChildren(QLabel):
                        ut = (child_lbl.text() or "").upper()
                        if "PERFECT" in ut or "SYSTEM R" in ut or "EXECUTION GAP" in ut or "CONFLUENCES" in ut:
                            child_lbl.hide()
                    for child_btn in fr.findChildren(QPushButton):
                        if "SEND CHART TO PLAYBOOK" in (child_btn.text() or "").upper():
                            child_btn.hide()
                    for child_ed in fr.findChildren(QLineEdit):
                        ph = (child_ed.placeholderText() or "").lower()
                        if "2.5" in ph or "traded" in ph or "perfect" in ph or "system" in ph:
                            self._v40_perfect_r_edit = child_ed
                            child_ed.hide()
                    pickers = fr.findChildren(ConfluencePickerWidget)
                    if pickers:
                        self._v40_conf_picker = pickers[0]
                        self._v40_conf_picker.selection_changed.connect(self._update_conf_summary_pill)
                    fr.setStyleSheet(".QFrame { background: transparent; border: none; }")
                    if fr.layout() is not None:
                        fr.layout().setContentsMargins(0, 0, 0, 0)
                    self.chart_eval_host_layout.addWidget(fr)
                    self._update_conf_summary_pill()
                self._recalc_ideal_comparison()
                return
        except Exception:
            pass

    def _update_clipboard_indicator(self):
        try:
            ready, msg = desk_data.get_clipboard_chart_status()
            if ready:
                self.clip_ready_lbl.setText(msg)
                self.clip_ready_lbl.setStyleSheet("QLabel { background: rgba(48,209,88,0.14); color: #6EE794; border: 1px solid rgba(48,209,88,0.38); border-radius: 7px; padding: 3px 9px; font-size: 11px; font-weight: 600; }")
            else:
                self.clip_ready_lbl.setText("Press ⌥S in TV or ⌘V to paste")
                self.clip_ready_lbl.setStyleSheet("color: #8E8E93; font-size: 11px; background: transparent;")
        except Exception:
            pass

    def _active_shot_tf(self) -> str:
        tf = (self.shot_tf_pills.value() or self.shot_tf_combo.currentText() or "").strip()
        return "" if tf == "None" else tf

    def _update_checklist_score_badge(self):
        if not hasattr(self, "_chk_score_lbl") or self._chk_score_lbl is None:
            return
        total = len(self._checklist_boxes)
        met = sum(1 for cb in self._checklist_boxes.values() if cb.isChecked())
        self._chk_score_lbl.setText(f"{met}/{total} Rules Met")
        col = "#30D158" if (total > 0 and met == total) else ("#FFD60A" if met > 0 else "#8E8E93")
        self._chk_score_lbl.setStyleSheet(f"color: {col}; font-size: 11px; font-weight: 700; background: transparent;")

    def _send_full_to_playbook(self, img_record: dict):
        iid = int(img_record.get("id") or 0)
        if iid <= 0: return
        pb_id = self.playbook_combo.currentData()
        from confluence_widgets import SendToPlaybookDialog
        dlg = SendToPlaybookDialog(iid, default_playbook_id=int(pb_id) if pb_id is not None else None, default_caption=(img_record.get("caption") or self.key_takeaway_edit.toPlainText()).strip(), parent=self)
        if dlg.exec():
            self._show_tv_toast("Sent chart, vector annotations & confluences to Playbook cleanly.")

    @staticmethod
    def _exec_compare_cell(title: str, my_lbl: str, my_edit: QLineEdit, ideal_lbl: str, ideal_edit: QLineEdit, delta_lbl: QLabel, pills: PillSelectorRow) -> QFrame:
        card = QFrame()
        card.setObjectName("BentoCard")
        v = QVBoxLayout(card)
        v.setContentsMargins(12, 10, 12, 10)
        v.setSpacing(7)

        hdr = QHBoxLayout()
        hdr.setContentsMargins(0, 0, 0, 0)
        lbl = QLabel(title)
        lbl.setObjectName("MetricLabel")
        hdr.addWidget(lbl)
        hdr.addStretch()
        hdr.addWidget(delta_lbl)
        v.addLayout(hdr)

        row = QHBoxLayout()
        row.setSpacing(8)
        for sub_txt, edit_w, col_hex in ((my_lbl, my_edit, "#8E8E93"), (ideal_lbl, ideal_edit, "#64D2FF")):
            col = QVBoxLayout()
            col.setContentsMargins(0, 0, 0, 0)
            col.setSpacing(3)
            sl = QLabel(sub_txt)
            sl.setStyleSheet(f"color: {col_hex}; font-size: 9px; font-weight: 800; letter-spacing: 0.6px; background: transparent;")
            col.addWidget(sl)
            col.addWidget(edit_w)
            row.addLayout(col, 1)
        v.addLayout(row)
        v.addWidget(pills)
        return card

    def _recalc_ideal_comparison(self):
        if not hasattr(self, "ideal_entry_edit"):
            return
        sym = self.symbol_combo.currentText()
        is_long = self.dir_combo.currentText() == "Long"

        my_e = parse_float(self.entry_edit.text())
        id_e = parse_float(self.ideal_entry_edit.text())
        my_s = parse_float(self.stop_edit.text())
        id_s = parse_float(self.ideal_stop_edit.text())
        my_x = parse_float(self.exit_edit.text())
        id_x = parse_float(self.ideal_exit_edit.text())

        def _set_badge(lbl: QLabel, text: str, col: str):
            lbl.setText(text)
            lbl.setStyleSheet(f"color: {col}; font-size: 11px; font-weight: 700; background: transparent;")

        if my_e is not None and id_e is not None:
            edge = (id_e - my_e) if is_long else (my_e - id_e)
            if abs(edge) < 1e-9:
                _set_badge(self.entry_delta_lbl, "Exact vs Ideal", "#30D158")
            elif edge > 0:
                _set_badge(self.entry_delta_lbl, f"+{_format_price_delta(sym, edge)} better", "#30D158")
            else:
                _set_badge(self.entry_delta_lbl, f"-{_format_price_delta(sym, edge)} worse", "#FF9F0A")
        else:
            _set_badge(self.entry_delta_lbl, "", "#8E8E93")

        if my_s is not None and id_s is not None:
            wider = (id_s - my_s) if is_long else (my_s - id_s)
            if abs(wider) < 1e-9:
                _set_badge(self.stop_delta_lbl, "Exact vs Ideal", "#30D158")
            elif wider > 0:
                _set_badge(self.stop_delta_lbl, f"+{_format_price_delta(sym, wider)} wider", "#FF6961")
            else:
                _set_badge(self.stop_delta_lbl, f"-{_format_price_delta(sym, wider)} tighter", "#FF9F0A")
        else:
            _set_badge(self.stop_delta_lbl, "", "#8E8E93")

        if my_x is not None and id_x is not None:
            edge = (my_x - id_x) if is_long else (id_x - my_x)
            if abs(edge) < 1e-9:
                _set_badge(self.exit_delta_lbl, "Exact vs Ideal", "#30D158")
            elif edge > 0:
                _set_badge(self.exit_delta_lbl, f"+{_format_price_delta(sym, edge)} beyond", "#30D158")
            else:
                _set_badge(self.exit_delta_lbl, f"-{_format_price_delta(sym, edge)} left", "#FF9F0A")
        else:
            _set_badge(self.exit_delta_lbl, "", "#8E8E93")

        pr_ed = getattr(self, "_v40_perfect_r_edit", None)
        if pr_ed is not None and id_e is not None and id_s is not None and id_x is not None:
            id_risk = (id_e - id_s) if is_long else (id_s - id_e)
            if id_risk > 0:
                id_rew = (id_x - id_e) if is_long else (id_e - id_x)
                pr_ed.setText(f"{id_rew / id_risk:.2f}")

    def _toggle_confluences_drawer(self):
        self._confluences_expanded = not getattr(self, "_confluences_expanded", False)
        self.chart_eval_host.setVisible(self._confluences_expanded)
        arrow = "▾" if self._confluences_expanded else "▸"
        self.btn_conf_toggle.setText(f"{arrow}  Confluences")

    def _update_conf_summary_pill(self, ids: list | None = None):
        if not hasattr(self, "conf_summary_pill"):
            return
        try:
            import v40_data
            sel_ids = set(int(x) for x in (ids if ids is not None else (self._v40_conf_picker.selected_ids() if getattr(self, "_v40_conf_picker", None) is not None else [])))
            if not sel_ids:
                self.conf_summary_pill.setText("None selected")
                self.conf_summary_pill.setObjectName("InspectorPillNeutral")
            else:
                names = [c["name"] for c in v40_data.get_all_confluences() if int(c["id"]) in sel_ids]
                preview = " · ".join(names[:3]) + (f" +{len(names) - 3}" if len(names) > 3 else "")
                self.conf_summary_pill.setText(preview or f"{len(sel_ids)} selected")
                self.conf_summary_pill.setObjectName("InspectorPillBlue")
            self.conf_summary_pill.style().unpolish(self.conf_summary_pill)
            self.conf_summary_pill.style().polish(self.conf_summary_pill)
        except Exception:
            pass

    def _refresh_day_telemetry(self):
        strip = getattr(self, "day_telemetry_strip", None)
        if strip is None or not hasattr(self, "dt_edit"):
            return
        try:
            strip.load_for_date(self.dt_edit.dateTime().toString("yyyy-MM-dd"))
        except Exception:
            pass

def _ensure_ideal_price_columns() -> None:
    try:
        with database.get_conn() as conn:
            cols = {r[1] for r in conn.execute("PRAGMA table_info(trades)").fetchall()}
            for cname in ("ideal_entry_price", "ideal_stop_loss", "ideal_exit_price"):
                if cname not in cols:
                    conn.execute(f"ALTER TABLE trades ADD COLUMN {cname} REAL")
    except Exception:
        pass

def _load_ideal_prices(trade_id: int) -> dict[str, float | None]:
    _ensure_ideal_price_columns()
    try:
        with database.get_conn() as conn:
            row = conn.execute(
                "SELECT ideal_entry_price, ideal_stop_loss, ideal_exit_price FROM trades WHERE id = ?",
                (int(trade_id),),
            ).fetchone()
            if row is not None:
                return {
                    "ideal_entry_price": row["ideal_entry_price"],
                    "ideal_stop_loss": row["ideal_stop_loss"],
                    "ideal_exit_price": row["ideal_exit_price"],
                }
    except Exception:
        pass
    return {"ideal_entry_price": None, "ideal_stop_loss": None, "ideal_exit_price": None}

def _save_ideal_prices(trade_id: int, ideal_entry: float | None, ideal_stop: float | None, ideal_exit: float | None) -> None:
    _ensure_ideal_price_columns()
    try:
        with database.get_conn() as conn:
            conn.execute(
                "UPDATE trades SET ideal_entry_price = ?, ideal_stop_loss = ?, ideal_exit_price = ? WHERE id = ?",
                (ideal_entry, ideal_stop, ideal_exit, int(trade_id)),
            )
    except Exception:
        pass

def _format_price_delta(symbol: str, diff: float) -> str:
    sym = (symbol or "").strip().upper()
    mag = abs(diff)
    fx_quotes = ("USD", "GBP", "EUR", "AUD", "NZD", "CAD", "CHF")
    if len(sym) == 6 and sym.endswith("JPY"):
        val = mag * 100.0
        unit = "pips"
    elif len(sym) == 6 and sym[:3] in fx_quotes and sym[3:] in fx_quotes:
        val = mag * 10000.0
        unit = "pips"
    else:
        val = mag
        unit = "pts"
    s = f"{val:.2f}".rstrip("0").rstrip(".")
    return f"{s} {unit}" 
