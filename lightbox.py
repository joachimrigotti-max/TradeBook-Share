from __future__ import annotations

import copy
import os
import traceback
import webbrowser
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import QEvent, Qt, QTimer, Signal
from PySide6.QtGui import QAction, QCursor, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QApplication,
    QButtonGroup,
    QComboBox,
    QDialog,
    QFrame,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMenu,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSplitter,
    QVBoxLayout,
    QWidget,
)

import annotations as ann_mod
import chart_scale
import database
import tradingview_bridge
import v40_data
from blueprint_card import load_lossless_pixmap
from evolution_widget import clear_layout
from lightbox_canvas import ZoomableChartView
from lightbox_panels import (
    export_annotated_png_dialog,
    mk_btn,
    mk_frame,
    mk_lbl,
    mk_wrap,
    rebuild_notes_rail_ui,
    render_hud_bar,
)
from ui_widgets import FlowLayout


def _esc_amp(text: str) -> str:
    return (text or "").replace("&", "&&")


class ChartStudyLightbox(QDialog):
    """Ultrawide-first lossless Study & Annotation Lightbox with Left Annotate Rail, Y-Axis OCR & Spatial Confluences."""

    details_saved = Signal(int, str, str)
    settings_changed = Signal()

    def __init__(
        self,
        deck_items: list[dict],
        start_index: int = 0,
        blueprint_record: dict | None = None,
        initial_compare: bool = False,
        initial_annotate: bool = False,
        default_playbook_id: int | None = None,
        force_playbook_id: int | None = None,
        force_playbook_set: bool = False,
        active_trade_tags: dict[str, list[str]] | None = None,
        parent=None,
    ):
        super().__init__(parent)
        chart_scale.init_scale_schema()
        self._deck = list(deck_items)
        self._idx = max(0, min(start_index, len(self._deck) - 1)) if self._deck else 0
        self._default_blueprint = blueprint_record
        self._default_playbook_id = int(default_playbook_id) if default_playbook_id is not None else None
        self._force_playbook_set = bool(force_playbook_set)
        self._force_playbook_id = int(force_playbook_id) if force_playbook_id is not None else None
        self._active_trade_tags = active_trade_tags
        self._pinned_left_record: dict | None = None
        self._compare_on = False
        self._edit_open = False

        self._channels = ann_mod.load_channels()
        vis = [c for c in self._channels if c.get("visible", True)] or self._channels
        self._show_annotations = True
        self._annotate_mode = False
        self._stay_in_draw_mode = False
        self._active_tool = "select"
        self._active_channel_id = vis[0]["id"] if vis else "ch_execution"
        self._armed_stamp_label = ""
        self._armed_stamp_seq: int | None = None
        self._armed_conf_id: int | None = None
        self._armed_conf_name = ""
        self._selected_setup_pb_id: int | None = None
        self._current_trade_id: int | None = None
        self._channel_filter_id = ""
        self._notes_rail_open = False

        self._price_scale: dict | None = None
        self._calib_step = 0
        self._calib_p1: tuple[float, float] | None = None

        self._right_annotations: list[dict] = []
        self._left_annotations: list[dict] = []
        self._selected_ann_id = ""
        self._fresh_inline_ann_id = ""
        self._undo_stacks: dict[int, list[list[dict]]] = {}
        self._current_chart_date = ""
        self._current_show_date_badge = True
        self._syncing_floating_bar = False

        self.setObjectName("StudyLightboxDialog")
        self.setWindowTitle("Chart Study Lightbox")
        self.setModal(True)
        scr = QApplication.primaryScreen()
        geo = scr.availableGeometry() if scr else None
        if geo:
            self.setGeometry(geo)
        else:
            self.resize(1680, 980)

        self._build_ui()
        self._populate_setup_preset_combo()
        self._rebuild_channel_controls()
        self._load_current_item()

        self._undo_shortcut = QShortcut(QKeySequence.StandardKey.Undo, self)
        self._undo_shortcut.activated.connect(self._on_undo_shortcut)
        if initial_compare:
            self.btn_compare.setChecked(True)
            self._set_compare_mode(True)
        if initial_annotate:
            self.btn_annotate_mode.setChecked(True)
            self._set_annotate_mode(True)
        QApplication.instance().installEventFilter(self)
        QTimer.singleShot(0, self._maximize_and_fit)

    def _maximize_and_fit(self):
        try:
            self.showMaximized()
            QTimer.singleShot(35, self._reset_all_views)
        except Exception:
            pass

    def done(self, result):
        QApplication.instance().removeEventFilter(self)
        super().done(result)

    def _build_ui(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # ── 1. SLIM SINGLE-ROW TOP BAR (ZERO JITTER) ─────────────────────────
        top_bar = mk_frame("LightboxTopBar")
        tb = QHBoxLayout(top_bar)
        tb.setContentsMargins(12, 5, 12, 5)
        tb.setSpacing(6)

        self.btn_lb_back = mk_btn("‹ Back", "SecondaryButton", self.accept, tip="Close Lightbox (Esc)")
        tb.addWidget(self.btn_lb_back)
        tb.addSpacing(4)
        self.btn_prev = mk_btn("‹ Prev", cb=lambda: self._step_deck(-1), tip="Previous chart (←)")
        self.counter_lbl = mk_lbl("1 / 1", "InspectorPillNeutral")
        self.btn_next = mk_btn("Next ›", cb=lambda: self._step_deck(1), tip="Next chart (→)")
        self.res_lbl = mk_lbl("", "CardMeta")
        for w in (self.btn_prev, self.counter_lbl, self.btn_next):
            tb.addWidget(w)
        tb.addSpacing(4)
        tb.addWidget(self.res_lbl)
        tb.addStretch()

        self.btn_toggle_ann = mk_btn("On (A)", "SubVariantTogglePill", self._set_show_annotations, True, True, "Show/Hide annotations & date (A)")
        self.btn_annotate_mode = mk_btn("Annotate (E)", "SubVariantTogglePill", self._set_annotate_mode, True, False, "Toggle left annotation rail (E)")
        self.btn_compare = mk_btn("Split (B)", "SubVariantTogglePill", self._set_compare_mode, True, False, "50/50 Blueprint Split (B)")
        self.btn_notes_rail = mk_btn("Notes", "SubtleMiniBtn", self._set_notes_rail_open, True, False, "Toggle notes rail (N)")

        tb.addWidget(self.btn_toggle_ann)
        tb.addWidget(self.btn_annotate_mode)
        tb.addWidget(self.btn_compare)
        tb.addWidget(self.btn_notes_rail)
        tb.addSpacing(4)

        tb.addWidget(mk_btn("Fit", cb=self._reset_all_views, tip="Fit to screen (0)"))
        tb.addWidget(mk_btn("100%", cb=self.right_view_zoom_100, tip="1:1 native pixels"))
        self.zoom_badge = mk_lbl("Fit", "InspectorPillNeutral")
        self.zoom_badge.setFixedWidth(74)
        self.zoom_badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
        tb.addWidget(self.zoom_badge)

        self.btn_send_pb = mk_btn("→ Playbook", "SubVariantTogglePill", self._send_current_to_playbook, tip="Promote this trade chart to Playbook")
        self.btn_send_pb.hide()
        tb.addWidget(self.btn_send_pb)

        self.btn_scale = mk_btn("Scale", "SubtleMiniBtn", self._show_scale_menu, tip="Auto-detected Y-axis price scale (click to flip Log/Linear, re-scan OCR, or manual calibrate)")
        tb.addWidget(self.btn_scale)

        self.btn_more = mk_btn("•••", "SubtleMiniBtn", self._show_more_menu, w=34, tip="Confluences, Caption, Date Stamp, TradingView links, Export PNG & Settings")
        tb.addWidget(self.btn_more)

        btn_close = mk_btn("Done", "PrimaryButton", self.accept)
        tb.addWidget(btn_close)
        root.addWidget(top_bar)

        # ── 2. MAIN WORKSPACE: [LEFT ANNOTATE RAIL | CHART SPLITTER | RIGHT NOTES RAIL] ─
        body_row = QHBoxLayout()
        body_row.setContentsMargins(0, 0, 0, 0)
        body_row.setSpacing(0)

        # Left Collapsible Annotate Rail (sits inside unused ultrawide margin -> 0px chart height lost)
        self.ann_rail = QScrollArea()
        self.ann_rail.setWidgetResizable(True)
        self.ann_rail.setFrameShape(QFrame.Shape.NoFrame)
        self.ann_rail.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.ann_rail.setFixedWidth(232)
        self.ann_rail.setStyleSheet(
            "QScrollArea { background-color: #111318; border-right: 1px solid rgba(255,255,255,0.09); }"
        )

        self.ann_dock = mk_frame("AnnotationDockBar")
        self.ann_dock.setStyleSheet("QFrame#AnnotationDockBar { background-color: #111318; border: none; }")
        ad = QVBoxLayout(self.ann_dock)
        ad.setContentsMargins(10, 10, 10, 12)
        ad.setSpacing(10)

        # Rail Section 1: Tools
        ad.addWidget(mk_lbl("TOOLS  (KEYS 1–6 · ⌥H)", "MetricLabel"))
        tools_wrap = mk_wrap()
        tools_flow = FlowLayout(tools_wrap, margin=0, h_spacing=5, v_spacing=5)
        self.tool_group = QButtonGroup(self)
        self.tool_group.setExclusive(True)
        self._tool_btns: dict[str, QPushButton] = {}
        for k, lbl in (
            ("select", "Select"),
            ("callout", "Callout"),
            ("arrow", "↗ Arrow"),
            ("box", "Zone"),
            ("pin", "Pin"),
            ("hline", "Level"),
            ("date", "Date"),
        ):
            b = mk_btn(lbl, "AnnToolPill", checkable=True)
            b.clicked.connect(lambda _=False, tk=k: self._select_tool(tk, clear_stamp=True))
            self.tool_group.addButton(b)
            self._tool_btns[k] = b
            tools_flow.addWidget(b)
        self._tool_btns["select"].setChecked(True)
        ad.addWidget(tools_wrap)

        util_row = QHBoxLayout()
        util_row.setSpacing(5)
        self.btn_stay_draw = mk_btn("1-Shot", "SubtleMiniBtn", self._toggle_stay_draw, True, False, "Off: snap back to Select after each drawing")
        self.btn_undo = mk_btn("Undo", cb=self._undo_annotation, tip="Undo last annotation (⌘Z)")
        util_row.addWidget(self.btn_stay_draw, 1)
        util_row.addWidget(self.btn_undo, 1)
        ad.addLayout(util_row)

        # Rail Section 2: Channels & Filter Dots
        ad.addWidget(self._make_rail_divider())
        ad.addWidget(mk_lbl("CHANNEL", "MetricLabel"))
        self.channel_dots_wrap = mk_wrap()
        self.channel_dots_layout = FlowLayout(self.channel_dots_wrap, margin=0, h_spacing=5, v_spacing=5)
        ad.addWidget(self.channel_dots_wrap)

        filt_row = QHBoxLayout()
        filt_row.setSpacing(5)
        filt_row.addWidget(mk_lbl("FILTER", "MetricLabel"))
        self.filter_dots_wrap = mk_wrap()
        self.filter_dots_layout = QHBoxLayout(self.filter_dots_wrap)
        self.filter_dots_layout.setContentsMargins(0, 0, 0, 0)
        self.filter_dots_layout.setSpacing(4)
        filt_row.addWidget(self.filter_dots_wrap, 1)
        ad.addLayout(filt_row)

        # Rail Section 3: Confluences (Placeable Levels)
        ad.addWidget(self._make_rail_divider())
        ad.addWidget(mk_lbl("CONFLUENCE LEVELS", "MetricLabel"))
        self.conf_wrap = mk_wrap()
        self.conf_flow = FlowLayout(self.conf_wrap, margin=0, h_spacing=5, v_spacing=5)
        ad.addWidget(self.conf_wrap)

        # Rail Section 4: Channel Stamps
        self.channel_stamps_row, self.stamps_layout = self._make_rail_flow_section("STAMPS")
        ad.addWidget(self.channel_stamps_row)

        # Rail Section 5: Setup & Steps
        ad.addWidget(self._make_rail_divider())
        ad.addWidget(mk_lbl("SETUP & STEPS", "MetricLabel"))
        self.setup_preset_combo = QComboBox()
        self.setup_preset_combo.setObjectName("HeaderFilterCombo")
        self.setup_preset_combo.currentIndexChanged.connect(self._on_setup_preset_combo_changed)
        ad.addWidget(self.setup_preset_combo)

        self.setup_steps_row, self.steps_layout = self._make_rail_flow_section("STEPS")
        ad.addWidget(self.setup_steps_row)

        ad.addStretch(1)
        self.ann_rail.setWidget(self.ann_dock)
        self.ann_rail.hide()
        body_row.addWidget(self.ann_rail, 0)

        # Center Chart Splitter
        self.splitter = QSplitter(Qt.Orientation.Horizontal)
        self.splitter.setHandleWidth(2)
        self.splitter.setStyleSheet("QSplitter::handle { background-color: rgba(255, 255, 255, 0.14); }")
        self.splitter.splitterMoved.connect(lambda _p, _i: self._position_float_bar())

        self.left_pane = mk_frame("TransparentWrap")
        lp = QVBoxLayout(self.left_pane)
        lp.setContentsMargins(0, 0, 0, 0)
        lp.setSpacing(0)
        left_hdr = mk_frame("SplitPaneHeader")
        lh = QHBoxLayout(left_hdr)
        lh.setContentsMargins(14, 6, 14, 6)
        lh.setSpacing(8)
        self.left_badge = mk_lbl("MASTER BLUEPRINT", "BlueprintBadge")
        self.left_title_lbl = mk_lbl("", "CardMeta")
        self.btn_reset_bp = mk_btn("Master Blueprint", "SubVariantTogglePill", self._reset_left_to_blueprint)
        self.btn_reset_bp.hide()
        lh.addWidget(self.left_badge)
        lh.addWidget(self.left_title_lbl, 1)
        lh.addWidget(self.btn_reset_bp)
        lh.addWidget(mk_btn("Pin Right Chart Here", cb=self._pin_current_as_left))
        lh.addWidget(mk_btn("Fit", cb=lambda: self.left_view.fit_to_screen()))
        lp.addWidget(left_hdr)
        self.left_view = ZoomableChartView(editable=False)
        lp.addWidget(self.left_view, 1)
        self.left_pane.hide()
        self.splitter.addWidget(self.left_pane)

        self.right_pane = mk_frame("TransparentWrap")
        rp = QVBoxLayout(self.right_pane)
        rp.setContentsMargins(0, 0, 0, 0)
        rp.setSpacing(0)
        self.right_hdr = mk_frame("SplitPaneHeader")
        rh = QHBoxLayout(self.right_hdr)
        rh.setContentsMargins(14, 6, 14, 6)
        rh.addWidget(mk_lbl("ACTIVE STUDY CHART  (← / → to flip)", "BentoSectionLabel"))
        rh.addStretch()
        self.right_hdr.hide()
        rp.addWidget(self.right_hdr)

        self.right_view = ZoomableChartView(editable=True)
        self.right_view.zoom_changed.connect(self._on_right_zoom_changed)
        self.right_view.annotation_created.connect(self._on_annotation_created)
        self.right_view.annotation_selected.connect(self._on_annotation_selected)
        self.right_view.annotation_double_clicked.connect(self._on_annotation_double_clicked)
        self.right_view.annotation_modified.connect(self._on_annotation_modified)
        self.right_view.inline_text_committed.connect(self._on_inline_text_committed)
        self.right_view.inline_text_cancelled.connect(self._on_inline_text_cancelled)
        self.right_view.corner_date_clicked.connect(self._edit_corner_date)
        self.right_view.context_menu_requested.connect(self._on_canvas_context_menu)
        self.right_view.calib_point_clicked.connect(self._on_calib_point_clicked)
        rp.addWidget(self.right_view, 1)
        self.splitter.addWidget(self.right_pane)

        # Floating Object Toolbar (appears over chart when an annotation is selected)
        self.float_bar = mk_frame("TvFloatingObjectBar", self.right_view.viewport())
        fb = QHBoxLayout(self.float_bar)
        fb.setContentsMargins(10, 5, 10, 5)
        fb.setSpacing(6)
        self.float_colors_wrap = mk_wrap()
        self.float_colors_layout = QHBoxLayout(self.float_colors_wrap)
        self.float_colors_layout.setContentsMargins(0, 0, 0, 0)
        self.float_colors_layout.setSpacing(4)
        fb.addWidget(self.float_colors_wrap)

        self.float_seq_combo = QComboBox()
        self.float_seq_combo.setFixedWidth(62)
        self.float_seq_combo.addItem("No #", None)
        for n in range(1, 10):
            self.float_seq_combo.addItem(f"#{n}", n)
        self.float_seq_combo.currentIndexChanged.connect(self._on_float_seq_changed)
        fb.addWidget(self.float_seq_combo)

        self.float_date_fmt_combo = QComboBox()
        self.float_date_fmt_combo.setFixedWidth(136)
        for lbl, code in (("26 Nov 2026 · 14:42", "short_time"), ("26 Nov 26", "date_only"), ("26 Nov 2026", "date_full"), ("26 Nov · NY Open", "ny_open")):
            self.float_date_fmt_combo.addItem(lbl, code)
        self.float_date_fmt_combo.currentIndexChanged.connect(self._on_date_fmt_changed)
        self.float_date_fmt_combo.hide()
        fb.addWidget(self.float_date_fmt_combo)

        fb.addWidget(mk_btn("Text", cb=self._begin_inline_edit_selected))
        fb.addWidget(mk_btn("Price", cb=self._edit_selected_price, tip="Set or snap exact price for this level/callout"))
        fb.addWidget(mk_btn("+ Stamp", cb=self._save_selected_as_stamp, tip="Save this label into the active channel's quick stamps"))
        self.btn_fb_note = mk_btn("Note", cb=self._edit_deep_note_dialog)
        fb.addWidget(self.btn_fb_note)
        b_del = mk_btn("×", "DangerIconButton", self._delete_selected_annotation)
        b_del.setFixedSize(26, 26)
        fb.addWidget(b_del)
        self.float_bar.hide()

        body_row.addWidget(self.splitter, 1)

        # Right Notes Rail
        self.notes_rail = mk_frame("AnnotationNotesRail")
        self.notes_rail.setFixedWidth(290)
        nr = QVBoxLayout(self.notes_rail)
        nr.setContentsMargins(12, 10, 12, 10)
        nr.setSpacing(8)
        nr.addWidget(mk_lbl("ANNOTATION NOTES", "BentoSectionLabel"))
        nr_scroll = QScrollArea()
        nr_scroll.setObjectName("TransparentWrap")
        nr_scroll.setWidgetResizable(True)
        nr_scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        self.notes_rail_host = mk_wrap()
        self.notes_rail_layout = QVBoxLayout(self.notes_rail_host)
        self.notes_rail_layout.setContentsMargins(0, 0, 2, 0)
        self.notes_rail_layout.setSpacing(8)
        nr_scroll.setWidget(self.notes_rail_host)
        nr.addWidget(nr_scroll, 1)
        self.notes_rail.hide()
        body_row.addWidget(self.notes_rail)
        root.addLayout(body_row, 1)

        # ── 3. CAPTION DRAWER & COMPACT BOTTOM HUD ───────────────────────────
        self.edit_bar = mk_frame("LightboxEditBar")
        eb = QHBoxLayout(self.edit_bar)
        eb.setContentsMargins(14, 6, 14, 6)
        eb.setSpacing(10)
        self.tf_edit = QLineEdit()
        self.tf_edit.setPlaceholderText("e.g. 15S, 1m, 30m")
        self.tf_edit.setFixedWidth(120)
        self.cap_edit = QLineEdit()
        self.cap_edit.setPlaceholderText("Chart note or takeaway...")
        self.cap_edit.returnPressed.connect(self._save_current_details)
        eb.addWidget(mk_lbl("TIMEFRAME", "MetricLabel"))
        eb.addWidget(self.tf_edit)
        eb.addSpacing(8)
        eb.addWidget(mk_lbl("CAPTION", "MetricLabel"))
        eb.addWidget(self.cap_edit, 1)
        eb.addWidget(mk_btn("Save Caption", "PrimaryButton", self._save_current_details))
        self.edit_bar.hide()
        root.addWidget(self.edit_bar)

        self.hud_bar = mk_frame("LightboxHudBar")
        hud_outer = QVBoxLayout(self.hud_bar)
        hud_outer.setContentsMargins(14, 6, 14, 7)
        hud_outer.setSpacing(4)
        self.hud_pills_row = QHBoxLayout()
        self.hud_pills_row.setSpacing(7)
        hud_outer.addLayout(self.hud_pills_row)

        bot = QHBoxLayout()
        bot.setSpacing(12)
        self.hud_takeaway = QLabel("")
        self.hud_takeaway.setStyleSheet("color: #E5E5EA; font-size: 12px; background: transparent;")
        self.hud_takeaway.setWordWrap(True)
        hint = QLabel("Right-Click: Quick Place  ·  E: Annotate Rail  ·  1–6 / ⌥H: Tools  ·  ⌘Z: Undo  ·  A: Blind  ·  B: Split")
        hint.setStyleSheet("color: #6E727D; font-size: 11px; background: transparent;")
        bot.addWidget(self.hud_takeaway, 1)
        bot.addWidget(hint)
        hud_outer.addLayout(bot)
        root.addWidget(self.hud_bar)

    @staticmethod
    def _make_rail_divider() -> QFrame:
        line = QFrame()
        line.setFixedHeight(1)
        line.setStyleSheet(".QFrame { background-color: rgba(255,255,255,0.08); border: none; }")
        return line

    @staticmethod
    def _make_rail_flow_section(title: str) -> tuple[QWidget, FlowLayout]:
        box = mk_wrap()
        vl = QVBoxLayout(box)
        vl.setContentsMargins(0, 0, 0, 0)
        vl.setSpacing(5)
        vl.addWidget(mk_lbl(title, "MetricLabel"))
        wrap = mk_wrap()
        fl = FlowLayout(wrap, margin=0, h_spacing=5, v_spacing=5)
        vl.addWidget(wrap)
        return box, fl

    def _ask_text(self, title: str, label: str, text: str = "") -> tuple[str, bool]:
        dlg = QInputDialog(self)
        dlg.setWindowTitle(title)
        dlg.setLabelText(label)
        dlg.setTextValue(text)
        dlg.setWindowModality(Qt.WindowModality.ApplicationModal)
        QTimer.singleShot(0, lambda: (dlg.raise_(), dlg.activateWindow()))
        ok = dlg.exec() == QDialog.DialogCode.Accepted
        return dlg.textValue(), ok

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._position_float_bar()

    def _position_float_bar(self):
        if self.float_bar.isVisible():
            self.float_bar.adjustSize()
            self.float_bar.move(max(12, (self.right_view.viewport().width() - self.float_bar.width()) // 2), 12)
            self.float_bar.raise_()

    # ── Overflow Menu (•••) & Scale Menu ─────────────────────────────────────

    def _show_more_menu(self):
        menu = QMenu(self)
        iid = self._current_img_id()
        rec = self._deck[self._idx] if self._deck else None
        tr = self._resolve_trade_for_item(rec) if rec else None

        act_conf = menu.addAction("Tag Confluences...")
        act_conf.setEnabled(iid > 0)
        act_conf.triggered.connect(self._open_confluences_dialog)

        act_cap = menu.addAction("Edit Timeframe & Caption")
        act_cap.setCheckable(True)
        act_cap.setChecked(self._edit_open)
        act_cap.setEnabled(iid != 0)
        act_cap.triggered.connect(self._toggle_edit_drawer)

        menu.addSeparator()
        act_cdate = menu.addAction("Show Corner Date Badge")
        act_cdate.setCheckable(True)
        act_cdate.setChecked(self._current_show_date_badge)
        act_cdate.triggered.connect(self._toggle_corner_date_pref)

        menu.addAction("Edit Corner Date...").triggered.connect(self._edit_corner_date)

        if tr is not None:
            menu.addSeparator()
            menu.addAction("↗ Open Live TradingView").triggered.connect(self._open_live_tv_from_lightbox)
        if rec and (rec.get("source_url") or "").strip():
            menu.addAction("↗ Open Saved TV Snapshot Link").triggered.connect(self._open_tv_snapshot_link)

        menu.addSeparator()
        menu.addAction("Export Annotated PNG...").triggered.connect(self._export_annotated_png)
        menu.addAction("Settings & Stamps...").triggered.connect(lambda: self._open_settings(3))
        menu.exec(QCursor.pos())

    def _show_scale_menu(self):
        menu = QMenu(self)
        sc = self._price_scale
        if sc:
            other = "linear" if sc.get("mode", "log") == "log" else "log"
            menu.addAction(f"Switch Scale to {'Linear' if other == 'linear' else 'Logarithmic (Log)'}").triggered.connect(
                lambda: self._flip_scale_mode(other)
            )
            menu.addSeparator()
        menu.addAction("Auto-Detect Y-Axis (Apple Vision OCR)").triggered.connect(self._rescan_ocr_interactive)
        menu.addAction("Manual 2-Point Calibrate (Click 2 Levels)").triggered.connect(self._start_manual_calibration)
        if sc:
            menu.addSeparator()
            menu.addAction("Clear Scale for This Chart").triggered.connect(self._clear_scale)
        menu.exec(QCursor.pos())

    def _update_scale_badge(self):
        if self._calib_step == 1:
            self.btn_scale.setText("Click Point 1...")
            return
        if self._calib_step == 2:
            self.btn_scale.setText("Click Point 2...")
            return
        sc = self._price_scale
        if sc:
            dec = int(sc.get("decimals", 2))
            lo = chart_scale.format_price(sc.get("y_bot_price"), dec)
            hi = chart_scale.format_price(sc.get("y_top_price"), dec)
            m_lbl = "Log" if sc.get("mode", "log") == "log" else "Lin"
            src_mark = "OK" if sc.get("source") == "ocr" else "Edit"
            self.btn_scale.setText(f"{lo}–{hi} ({m_lbl}) {src_mark}")
        else:
            self.btn_scale.setText("Calibrate Y-Axis")

    def _load_or_detect_scale(self, allow_ocr: bool = True, force_rescan: bool = False):
        if not self._deck:
            self._price_scale = None
            self.right_view.set_price_scale(None, None)
            self._update_scale_badge()
            return
        rec = self._deck[self._idx]
        iid = int(rec.get("id") or 0)
        sc = None if force_rescan else (chart_scale.get_image_scale(iid) if iid > 0 else None)
        if sc is None and allow_ocr:
            fp = database.resolve_image_path(rec["file_path"])
            try:
                sc = chart_scale.auto_detect_chart_scale(fp)
                if sc is not None and iid > 0:
                    chart_scale.save_image_scale(iid, sc)
            except Exception as exc:
                print("[chart_scale] OCR skipped:", exc)
                sc = None
        self._price_scale = sc
        self.right_view.set_price_scale(sc, self._resolve_trade_for_item(rec))
        self._update_scale_badge()

    def _flip_scale_mode(self, new_mode: str):
        if not self._price_scale:
            return
        self._price_scale = chart_scale.convert_scale_mode(self._price_scale, new_mode)
        iid = self._current_img_id()
        if iid > 0:
            chart_scale.save_image_scale(iid, self._price_scale)
        rec = self._deck[self._idx] if self._deck else None
        self.right_view.set_price_scale(self._price_scale, self._resolve_trade_for_item(rec) if rec else None)
        self._update_scale_badge()
        self._reprice_auto_annotations()

    def _rescan_ocr_interactive(self):
        self._load_or_detect_scale(allow_ocr=True, force_rescan=True)
        if self._price_scale:
            self._reprice_auto_annotations()
            self.hud_takeaway.setText(
                f"Auto-detected Y-axis ({self._price_scale.get('inliers', 0)} ticks in {self._price_scale.get('mode', 'log').upper()} scale)."
            )
        else:
            self.hud_takeaway.setText("Could not detect right-edge Y-axis numbers. Use Scale → Manual 2-Point Calibrate.")

    def _start_manual_calibration(self):
        self._calib_step = 1
        self._calib_p1 = None
        self.right_view.set_calib_mode(True)
        self._update_scale_badge()
        self.hud_takeaway.setText("Manual Calibration (1/2): Click any known price level on the chart (Esc to cancel).")

    def _cancel_manual_calibration(self):
        self._calib_step = 0
        self._calib_p1 = None
        self.right_view.set_calib_mode(False)
        self._update_scale_badge()

    def _on_calib_point_clicked(self, y_norm: float):
        rec = self._deck[self._idx] if self._deck else None
        tr = self._resolve_trade_for_item(rec) if rec else None
        if self._calib_step == 1:
            dtxt = f"{tr['entry_price']:g}" if (tr and tr.get("entry_price") is not None) else ""
            val, ok = self._ask_text("Calibrate Scale (1/2)", "Enter exact price at Point 1:", dtxt)
            if not ok:
                self._cancel_manual_calibration()
                return
            p1, _d = chart_scale.parse_price_token(val)
            if p1 is None:
                QMessageBox.warning(self, "Invalid Price", "Enter a valid positive number (e.g. 7420.50).")
                return
            self._calib_p1 = (y_norm, p1)
            self._calib_step = 2
            self._update_scale_badge()
            self.hud_takeaway.setText(f"Point 1 locked at {p1:g}. Manual Calibration (2/2): Click a second level higher or lower.")
            return

        if self._calib_step == 2:
            dtxt = f"{tr['stop_price']:g}" if (tr and tr.get("stop_price") is not None) else ""
            val, ok = self._ask_text("Calibrate Scale (2/2)", "Enter exact price at Point 2:", dtxt)
            p1_pair = self._calib_p1
            self._cancel_manual_calibration()
            if not ok or p1_pair is None:
                return
            p2, _d = chart_scale.parse_price_token(val)
            if p2 is None:
                QMessageBox.warning(self, "Invalid Price", "Enter a valid positive number.")
                return
            try:
                sc = chart_scale.make_scale_from_two_points(
                    p1_pair[0], p1_pair[1], y_norm, p2, mode=chart_scale.get_default_scale_mode(), source="manual"
                )
                self._price_scale = sc
                if self._current_img_id() > 0:
                    chart_scale.save_image_scale(self._current_img_id(), sc)
                self.right_view.set_price_scale(sc, tr)
                self._update_scale_badge()
                self._reprice_auto_annotations()
                self.hud_takeaway.setText(f"Y-axis calibrated ({sc['mode'].upper()} scale). Levels now auto-price.")
            except Exception as exc:
                QMessageBox.warning(self, "Calibration Error", str(exc))

    def _clear_scale(self):
        if self._current_img_id() > 0:
            chart_scale.delete_image_scale(self._current_img_id())
        self._price_scale = None
        self.right_view.set_price_scale(None, None)
        self._update_scale_badge()

    def _reprice_auto_annotations(self):
        sc = self._price_scale
        if not sc or not self._deck:
            return
        tr = self._resolve_trade_for_item(self._deck[self._idx])
        dec = int(sc.get("decimals", 2))
        changed = False
        for ann in self._right_annotations:
            if ann.get("auto_priced") or (ann.get("confluence_id") and ann.get("price") is None):
                p = chart_scale.y_to_price(sc, float(ann.get("y1", 0.5)))
                if p is not None:
                    base = ann.get("base_label") or ann.get("confluence_name") or (ann.get("label") or "").split(" · ")[0].strip()
                    ann["base_label"] = base
                    ann["price"] = p
                    ann["auto_priced"] = True
                    ann["label"] = chart_scale.format_annotation_label_with_price(base, p, dec, tr)
                    changed = True
        if changed:
            self._persist_right_annotations()
            chart_scale.sync_spatial_confluences(self._current_img_id(), tr, self._right_annotations)
            self._sync_views_annotations()

    # ── Right-Click Quick-Place Context Menu ─────────────────────────────────

    def _on_canvas_context_menu(self, xn: float, yn: float):
        sc = self._price_scale
        price = chart_scale.y_to_price(sc, yn) if sc else None
        ptxt = chart_scale.format_price(price, int(sc.get("decimals", 2))) if (sc and price is not None) else ""
        at_s = f" @ {ptxt}" if ptxt else ""

        menu = QMenu(self)
        cm = menu.addMenu(f"Place Confluence Level{at_s}")
        confs = v40_data.get_all_confluences()
        for c in confs:
            cm.addAction(f"{_esc_amp(c['name'])}").triggered.connect(
                lambda _=False, cid=c["id"], nm=c["name"]: self._quick_place_level(yn, cid, nm)
            )
        if confs:
            cm.addSeparator()
        cm.addAction("+ New Confluence Here...").triggered.connect(lambda: self._quick_new_confluence_at_y(yn))

        menu.addAction(f"Drop Price Level{at_s}").triggered.connect(lambda: self._quick_place_level(yn))
        menu.addAction("Drop Callout Here (Type Inline)").triggered.connect(lambda: self._quick_place_callout(xn, yn))

        menu.addSeparator()
        sm = menu.addMenu("Y-Axis Scale")
        if sc:
            other = "linear" if sc.get("mode", "log") == "log" else "log"
            sm.addAction(f"Switch to {'Linear' if other == 'linear' else 'Logarithmic (Log)'}").triggered.connect(
                lambda: self._flip_scale_mode(other)
            )
        sm.addAction("Auto-Detect Y-Axis (Apple Vision OCR)").triggered.connect(self._rescan_ocr_interactive)
        sm.addAction("Manual 2-Point Calibrate").triggered.connect(self._start_manual_calibration)
        menu.exec(QCursor.pos())

    def _quick_place_level(self, yn: float, conf_id: int | None = None, conf_name: str = ""):
        if not self._show_annotations:
            self.btn_toggle_ann.setChecked(True)
        ann = ann_mod.make_annotation("hline", self._active_channel_id, 0.0, yn, 1.0, yn, label=conf_name)
        if conf_id and conf_name:
            self._armed_conf_id = int(conf_id)
            self._armed_conf_name = conf_name
        self._on_annotation_created(ann)

    def _quick_new_confluence_at_y(self, yn: float):
        val, ok = self._ask_text("New Confluence Level", "Confluence name (e.g. VWAP, Weekly VAL, PDH, TPO Singles):")
        if ok and val.strip():
            cname = val.strip()
            cid = v40_data.create_confluence_if_missing(cname)
            if cid:
                self._quick_place_level(yn, cid, cname)

    def _quick_place_callout(self, xn: float, yn: float):
        if not self._annotate_mode:
            self.btn_annotate_mode.setChecked(True)
        ox = 0.08 if xn < 0.80 else -0.08
        oy = -0.075 if yn > 0.16 else 0.075
        x2 = max(0.05, min(0.95, xn + ox))
        y2 = max(0.05, min(0.95, yn + oy))
        ann = ann_mod.make_annotation("callout", self._active_channel_id, xn, yn, x2, y2, label="")
        self._on_annotation_created(ann)

    # ── Rail Controls, Channels, Confluences & Stamps ────────────────────────

    def _visible_channels(self) -> list[dict]:
        return [c for c in self._channels if c.get("visible", True)] or self._channels

    def _populate_setup_preset_combo(self):
        self.setup_preset_combo.blockSignals(True)
        self.setup_preset_combo.clear()
        self.setup_preset_combo.addItem("— Off-Playbook (No Steps) —", None)
        try:
            from trade_editor import build_hierarchical_playbooks
            items = build_hierarchical_playbooks()
        except Exception:
            items = [(int(pb["id"]), pb["title"]) for pb in database.get_all_playbooks()]
        for pb_id, label in items:
            self.setup_preset_combo.addItem(label, int(pb_id))
        idx = self.setup_preset_combo.findData(self._selected_setup_pb_id)
        self.setup_preset_combo.setCurrentIndex(idx if idx >= 0 else 0)
        self.setup_preset_combo.blockSignals(False)

    def _auto_select_setup_for_current_chart(self, rec: dict, trade: dict | None):
        if self._force_playbook_set:
            pb_id = self._force_playbook_id
        elif trade is not None:
            pb_id = int(trade["playbook_id"]) if trade.get("playbook_id") is not None else None
        elif rec.get("linked_type") == "playbook" and rec.get("linked_id"):
            pb_id = int(rec["linked_id"])
        else:
            pb_id = self._default_playbook_id

        self._selected_setup_pb_id = pb_id
        self.setup_preset_combo.blockSignals(True)
        idx = self.setup_preset_combo.findData(pb_id)
        self.setup_preset_combo.setCurrentIndex(idx if idx >= 0 else 0)
        self.setup_preset_combo.blockSignals(False)
        self._rebuild_channel_controls()

    def _rebuild_channel_controls(self):
        vis = self._visible_channels()
        if not any(c["id"] == self._active_channel_id for c in vis) and vis:
            self._active_channel_id = vis[0]["id"]
        if self._channel_filter_id and not any(c["id"] == self._channel_filter_id for c in vis):
            self._channel_filter_id = ""

        # Filter dots inside left rail
        clear_layout(self.filter_dots_layout)
        b_all = mk_btn("All", "ChannelFilterAllBtn", checkable=True, checked=(self._channel_filter_id == ""))
        b_all.clicked.connect(lambda: self._set_channel_filter(""))
        self.filter_dots_layout.addWidget(b_all)
        for ch in vis:
            sw = ann_mod.get_swatch(ch["swatch"])
            act = self._channel_filter_id == ch["id"]
            d = mk_btn("●", checkable=True, checked=act, tip=f"Isolate channel: {ch['name']}")
            d.setFixedSize(20, 20)
            d.setStyleSheet(
                f"QPushButton {{ background: {'rgba(255,255,255,0.16)' if act else 'transparent'}; "
                f"color: {sw['hex']}; border: 1px solid {'#FFFFFF' if act else 'rgba(255,255,255,0.12)'}; "
                "border-radius: 10px; font-size: 11px; padding: 0px; }"
            )
            d.clicked.connect(lambda _=False, cid=ch["id"]: self._set_channel_filter("" if self._channel_filter_id == cid else cid))
            self.filter_dots_layout.addWidget(d)
        self.filter_dots_layout.addStretch()

        # Active channel selector pills
        clear_layout(self.channel_dots_layout)
        for ch in vis:
            sw = ann_mod.get_swatch(ch["swatch"])
            sel = ch["id"] == self._active_channel_id
            b = mk_btn(f"● {_esc_amp(ch['name'])}")
            b.setStyleSheet(
                f"QPushButton {{ background: {sw['bg'] if sel else 'rgba(255,255,255,0.06)'}; "
                f"color: {'#FFFFFF' if sel else '#D8D8DF'}; "
                f"border: 1px solid {'rgba(255,255,255,0.42)' if sel else 'rgba(255,255,255,0.15)'}; "
                "border-radius: 7px; padding: 3px 8px; font-size: 11px; font-weight: 600; }"
            )
            b.clicked.connect(lambda _=False, cid=ch["id"]: self._select_active_channel(cid))
            self.channel_dots_layout.addWidget(b)

        # Placeable Confluence pills
        clear_layout(self.conf_flow)
        placed_cids = {int(a["confluence_id"]) for a in self._right_annotations if a.get("confluence_id")}
        for c in v40_data.get_all_confluences():
            cid, cname = c["id"], c["name"]
            is_armed = self._armed_conf_id == cid
            is_placed = cid in placed_cids
            txt = f"{'' if is_placed and not is_armed else ''}{_esc_amp(cname)}"
            b = mk_btn(txt, tip=f"Click then click chart to place '{cname}' level (auto-prices & tags)")
            bg = "#0A84FF" if is_armed else ("rgba(10, 132, 255, 0.16)" if is_placed else "rgba(255,255,255,0.05)")
            fg = "#FFFFFF" if is_armed else ("#64D2FF" if is_placed else "#D8D8DF")
            bd = "#64D2FF" if is_armed else ("rgba(10, 132, 255, 0.45)" if is_placed else "rgba(255,255,255,0.14)")
            b.setStyleSheet(
                f"QPushButton {{ background: {bg}; color: {fg}; border: 1px solid {bd}; "
                "border-radius: 7px; padding: 3px 8px; font-size: 11px; font-weight: 600; }"
                "QPushButton:hover { background: rgba(10, 132, 255, 0.30); color: #FFFFFF; }"
            )
            b.clicked.connect(lambda _=False, _id=cid, _nm=cname: self._arm_confluence_stamp(_id, _nm))
            self.conf_flow.addWidget(b)

        btn_new = mk_btn("+ New", tip="Add a new Confluence and arm it to place on the chart")
        btn_new.setStyleSheet(
            "QPushButton { background: rgba(255,255,255,0.06); color: #5AC8FA; "
            "border: 1px dashed rgba(90, 200, 250, 0.45); border-radius: 7px; padding: 3px 8px; font-size: 11px; font-weight: 600; }"
            "QPushButton:hover { background: rgba(90, 200, 250, 0.22); color: #FFFFFF; }"
        )
        btn_new.clicked.connect(self._add_new_confluence_inline)
        self.conf_flow.addWidget(btn_new)

        # Stamps & Steps
        clear_layout(self.stamps_layout)
        clear_layout(self.steps_layout)
        act_ch = next((c for c in vis if c["id"] == self._active_channel_id), vis[0] if vis else None)
        sw = ann_mod.get_swatch(act_ch["swatch"]) if act_ch else ann_mod.APPLE_SWATCHES["green"]

        ov_tags = self._active_trade_tags if self._force_playbook_set else None
        stamps = ann_mod.resolve_channel_stamps(act_ch, trade_id=self._current_trade_id, override_trade_tags=ov_tags)
        self.channel_stamps_row.setVisible(bool(stamps))
        for st, on_trade in stamps:
            armed = self._armed_stamp_label == st and self._armed_stamp_seq is None and self._armed_conf_id is None
            sb = mk_btn(_esc_amp(f"{st}" if on_trade else st), tip=f"{act_ch['name']}: place '{st}' callout")
            bg = sw["bg"] if armed else ("rgba(255,255,255,0.12)" if on_trade else "rgba(255,255,255,0.05)")
            fg = "#FFFFFF" if (armed or on_trade) else sw["soft"]
            bd = sw["hex"] if (armed or on_trade) else "rgba(255,255,255,0.14)"
            sb.setStyleSheet(
                f"QPushButton {{ background: {bg}; color: {fg}; border: 1px solid {bd}; "
                "border-radius: 7px; padding: 3px 8px; font-size: 11px; font-weight: 600; }"
                "QPushButton:hover { background: rgba(255,255,255,0.16); color: #FFFFFF; }"
            )
            sb.clicked.connect(lambda _=False, lbl=st: self._on_stamp_clicked(lbl, None))
            self.stamps_layout.addWidget(sb)

        rules = ann_mod.get_playbook_checklist_texts(self._selected_setup_pb_id)
        self.setup_steps_row.setVisible(bool(rules))
        if rules:
            p_lbls = {(a.get("label") or "").strip().lower() for a in self._right_annotations}
            p_seqs = {int(a["seq"]) for a in self._right_annotations if a.get("seq") is not None and str(a.get("seq")).isdigit()}
            for idx, rtxt in enumerate(rules, 1):
                armed = self._armed_stamp_label == rtxt and self._armed_stamp_seq == idx
                placed = (rtxt.lower() in p_lbls) or (idx in p_seqs)
                short = rtxt if len(rtxt) <= 26 else (rtxt[:24] + "…")
                sb = mk_btn(_esc_amp(f"{'' if placed and not armed else ''}{idx}. {short}"), tip=f"Step #{idx}: {rtxt}")
                bd = sw["hex"] if armed else ("rgba(48, 209, 88, 0.38)" if placed else "rgba(255,255,255,0.14)")
                bg = sw["bg"] if armed else ("rgba(48, 209, 88, 0.10)" if placed else "rgba(255,255,255,0.05)")
                fg = "#FFFFFF" if armed else ("#6EE794" if placed else "#D8D8DF")
                sb.setStyleSheet(
                    f"QPushButton {{ background: {bg}; color: {fg}; border: 1px solid {bd}; "
                    "border-radius: 7px; padding: 3px 8px; font-size: 11px; font-weight: 600; }"
                    "QPushButton:hover { background: rgba(255,255,255,0.13); color: #FFFFFF; }"
                )
                sb.clicked.connect(lambda _=False, lbl=rtxt, sn=idx: self._on_stamp_clicked(lbl, sn))
                self.steps_layout.addWidget(sb)

        self._rebuild_float_bar_colors()

    def _rebuild_float_bar_colors(self):
        clear_layout(self.float_colors_layout)
        sel = self._find_right_ann(self._selected_ann_id) if self._selected_ann_id else None
        sel_cid = sel.get("channel_id") if sel else ""
        for ch in self._visible_channels():
            sw = ann_mod.get_swatch(ch["swatch"])
            cur = ch["id"] == sel_cid
            d = mk_btn("●", tip=f"Switch color to {ch['name']}")
            d.setFixedSize(22, 22)
            d.setStyleSheet(
                f"QPushButton {{ background: {'rgba(255,255,255,0.18)' if cur else 'transparent'}; "
                f"color: {sw['hex']}; border: 1.5px solid {'#FFFFFF' if cur else 'rgba(255,255,255,0.14)'}; "
                "border-radius: 11px; font-size: 13px; padding: 0px; }"
            )
            d.clicked.connect(lambda _=False, cid=ch["id"]: self._recolor_selected(cid))
            self.float_colors_layout.addWidget(d)

    def _add_new_confluence_inline(self):
        val, ok = self._ask_text("New Confluence", "Confluence name (e.g. VWAP, Weekly VAL, PDH, TPO Singles):")
        if ok and val.strip():
            cname = val.strip()
            cid = v40_data.create_confluence_if_missing(cname)
            if cid:
                self._arm_confluence_stamp(cid, cname)

    def _arm_confluence_stamp(self, conf_id: int, conf_name: str):
        self.right_view.cancel_inline_edit()
        if self._selected_ann_id:
            self._selected_ann_id = ""
            self.right_view.set_selected_annotation("")
            self.float_bar.hide()
        if self._armed_conf_id == conf_id:
            self._armed_conf_id, self._armed_conf_name = None, ""
            self._select_tool("select", clear_stamp=True)
        else:
            self._armed_conf_id, self._armed_conf_name = int(conf_id), conf_name
            self._armed_stamp_label, self._armed_stamp_seq = conf_name, None
            if self._active_tool in ("select", "date", "pin"):
                self._select_tool("hline", clear_stamp=False)
            else:
                self._sync_right_edit_state()
                self._rebuild_channel_controls()

    def _set_channel_filter(self, cid: str):
        self._channel_filter_id = cid
        self._rebuild_channel_controls()
        self._sync_views_annotations()

    def _on_setup_preset_combo_changed(self):
        pb_id = self.setup_preset_combo.currentData()
        self._selected_setup_pb_id = int(pb_id) if pb_id is not None else None
        if self._armed_stamp_seq is not None:
            self._armed_stamp_label, self._armed_stamp_seq = "", None
        self._rebuild_channel_controls()
        self._sync_right_edit_state()

    def _select_active_channel(self, cid: str):
        self._active_channel_id = cid
        if self._armed_stamp_seq is None and self._armed_conf_id is None:
            self._armed_stamp_label = ""
        self._rebuild_channel_controls()
        self._sync_right_edit_state()

    def _on_stamp_clicked(self, label: str, seq: int | None = None):
        self.right_view.cancel_inline_edit()
        self._armed_conf_id, self._armed_conf_name = None, ""
        if self._selected_ann_id:
            self._selected_ann_id = ""
            self.right_view.set_selected_annotation("")
            self.float_bar.hide()
        if self._armed_stamp_label == label and self._armed_stamp_seq == seq:
            self._armed_stamp_label, self._armed_stamp_seq = "", None
            self._select_tool("select", clear_stamp=True)
        else:
            self._armed_stamp_label, self._armed_stamp_seq = label, seq
            if self._active_tool in ("select", "date"):
                self._select_tool("callout", clear_stamp=False)
            else:
                self._sync_right_edit_state()
                self._rebuild_channel_controls()

    def _open_confluences_dialog(self):
        if not self._deck:
            return
        rec = self._deck[self._idx]
        iid = int(rec.get("id") or 0)
        if iid <= 0:
            return
        from confluence_widgets import ConfluenceTagDialog
        dlg = ConfluenceTagDialog(iid, trade_id=self._current_trade_id, parent=self)
        QTimer.singleShot(0, lambda: (dlg.raise_(), dlg.activateWindow()))
        if dlg.exec():
            render_hud_bar(self.hud_pills_row, self.hud_takeaway, rec, self._resolve_trade_for_item(rec))
            self._rebuild_channel_controls()

    def _send_current_to_playbook(self):
        if not self._deck:
            return
        rec = self._deck[self._idx]
        iid = int(rec.get("id") or 0)
        if iid <= 0:
            return
        from confluence_widgets import SendToPlaybookDialog
        dlg = SendToPlaybookDialog(
            iid,
            default_playbook_id=self._selected_setup_pb_id,
            default_caption=(rec.get("caption") or "").strip(),
            parent=self,
        )
        QTimer.singleShot(0, lambda: (dlg.raise_(), dlg.activateWindow()))
        if dlg.exec():
            self.hud_takeaway.setText("Sent chart, vector annotations, and confluences to Playbook cleanly.")

    def _open_settings(self, initial_tab: int = 3):
        try:
            from settings_dialog import SettingsDialog
            dlg = SettingsDialog(initial_tab=initial_tab, parent=self)
            dlg.settings_changed.connect(self._on_settings_saved)
            QTimer.singleShot(0, lambda: (dlg.raise_(), dlg.activateWindow()))
            dlg.exec()
        except Exception as exc:
            traceback.print_exc()
            QMessageBox.warning(self, "Settings Error", f"Could not open Settings:\n{exc}")

    def _on_settings_saved(self):
        self._channels = ann_mod.load_channels()
        self._rebuild_channel_controls()
        self._sync_views_annotations()
        self._sync_floating_bar()
        self.settings_changed.emit()

    def _toggle_stay_draw(self, stay: bool):
        self._stay_in_draw_mode = stay
        self.btn_stay_draw.setText("Lock" if stay else "1-Shot")

    def _set_show_annotations(self, show: bool):
        self._show_annotations = show
        self.btn_toggle_ann.setText("On (A)" if show else "Blind (A)")
        if not show:
            self.right_view.cancel_inline_edit()
            self.float_bar.hide()
        self._sync_views_annotations()

    def _set_annotate_mode(self, enabled: bool):
        self._annotate_mode = enabled
        self.ann_rail.setVisible(enabled)
        if enabled:
            if not self._show_annotations:
                self.btn_toggle_ann.setChecked(True)
            self._select_tool("select", clear_stamp=True)
        else:
            self.right_view.cancel_inline_edit()
            self._selected_ann_id = self._armed_stamp_label = self._armed_conf_name = ""
            self._armed_stamp_seq = self._armed_conf_id = None
            self.float_bar.hide()
        self._sync_right_edit_state()
        self._sync_views_annotations()
        self._update_undo_button()
        QTimer.singleShot(20, self._reset_all_views)

    def _select_tool(self, tool_key: str, clear_stamp: bool = False):
        self.right_view.cancel_inline_edit()
        self._active_tool = tool_key
        if clear_stamp:
            self._armed_stamp_label, self._armed_stamp_seq = "", None
            self._armed_conf_id, self._armed_conf_name = None, ""
        if tool_key in self._tool_btns:
            self._tool_btns[tool_key].setChecked(True)
        if tool_key != "select":
            self._selected_ann_id = ""
            self.float_bar.hide()
            self.right_view.set_selected_annotation("")
        self._rebuild_channel_controls()
        self._sync_right_edit_state()

    def _sync_right_edit_state(self):
        self.right_view.set_edit_state(
            self._annotate_mode, self._active_tool, self._active_channel_id,
            self._armed_stamp_label, self._armed_stamp_seq, self._current_chart_date,
        )

    def _set_notes_rail_open(self, open_rail: bool):
        self._notes_rail_open = open_rail
        self.notes_rail.setVisible(open_rail)
        if open_rail:
            self._rebuild_notes_rail()
        QTimer.singleShot(20, self._reset_all_views)

    # ── Annotations, Auto-Pricing, Spatial Sync & Undo ───────────────────────

    def _current_img_id(self) -> int:
        return int(self._deck[self._idx].get("id") or 0) if self._deck else 0

    def _find_right_ann(self, ann_id: str) -> dict | None:
        return next((a for a in self._right_annotations if a.get("id") == ann_id), None)

    def _push_undo(self):
        stack = self._undo_stacks.setdefault(self._current_img_id(), [])
        stack.append(copy.deepcopy(self._right_annotations))
        if len(stack) > 50:
            stack.pop(0)
        self._update_undo_button()

    def _update_undo_button(self):
        cnt = len(self._undo_stacks.get(self._current_img_id()) or [])
        self.btn_undo.setEnabled(cnt > 0)
        self.btn_undo.setText(f"Undo ({cnt})" if cnt > 0 else "Undo")

    def _on_undo_shortcut(self):
        fw = QApplication.focusWidget()
        fw.undo() if isinstance(fw, QLineEdit) else self._undo_annotation()

    def _undo_annotation(self):
        self.right_view.cancel_inline_edit()
        stack = self._undo_stacks.get(self._current_img_id())
        if not stack:
            return
        self._right_annotations = stack.pop()
        if self._selected_ann_id and not self._find_right_ann(self._selected_ann_id):
            self._selected_ann_id = ""
        self._persist_right_annotations()
        tr = self._resolve_trade_for_item(self._deck[self._idx]) if self._deck else None
        chart_scale.sync_spatial_confluences(self._current_img_id(), tr, self._right_annotations)
        self._sync_views_annotations()
        self._sync_floating_bar()
        self._update_undo_button()
        self._rebuild_channel_controls()

    def _persist_right_annotations(self):
        iid = self._current_img_id()
        if iid > 0:
            database.save_image_annotations(iid, self._right_annotations)
        if self._deck:
            self._deck[self._idx]["_annotations_cache"] = copy.deepcopy(self._right_annotations)

    def _on_annotation_created(self, new_ann: dict):
        rec = self._deck[self._idx] if self._deck else None
        tr = self._resolve_trade_for_item(rec) if rec else None
        sc = self._price_scale

        if self._armed_conf_id and self._armed_conf_name:
            new_ann["confluence_id"] = int(self._armed_conf_id)
            new_ann["confluence_name"] = self._armed_conf_name
            new_ann["base_label"] = self._armed_conf_name
            if sc:
                p = chart_scale.y_to_price(sc, float(new_ann.get("y1", 0.5)))
                if p is not None:
                    new_ann["price"] = p
                    new_ann["auto_priced"] = True
                    new_ann["label"] = chart_scale.format_annotation_label_with_price(
                        self._armed_conf_name, p, int(sc.get("decimals", 2)), tr
                    )
        elif new_ann.get("kind") == "hline" and sc:
            p = chart_scale.y_to_price(sc, float(new_ann.get("y1", 0.5)))
            if p is not None:
                base = (new_ann.get("label") or "").strip()
                new_ann["base_label"] = base
                new_ann["price"] = p
                new_ann["auto_priced"] = True
                new_ann["label"] = chart_scale.format_annotation_label_with_price(
                    base, p, int(sc.get("decimals", 2)), tr
                )

        self._push_undo()
        self._right_annotations.append(new_ann)
        self._selected_ann_id = new_ann["id"]
        was_stamped = bool((new_ann.get("label") or "").strip())
        self._persist_right_annotations()
        chart_scale.sync_spatial_confluences(self._current_img_id(), tr, self._right_annotations)

        if not self._stay_in_draw_mode:
            self._armed_stamp_label, self._armed_stamp_seq = "", None
            self._armed_conf_id, self._armed_conf_name = None, ""
            self._active_tool = "select"
            self._tool_btns["select"].setChecked(True)
            self._sync_right_edit_state()

        self._rebuild_channel_controls()
        self._sync_views_annotations()
        self._sync_floating_bar()
        if rec is not None:
            render_hud_bar(self.hud_pills_row, self.hud_takeaway, rec, tr)
        if new_ann["kind"] == "callout" and not was_stamped:
            self._fresh_inline_ann_id = new_ann["id"]
            QTimer.singleShot(0, lambda a=new_ann: self.right_view.begin_inline_edit(a))

    def _on_annotation_selected(self, ann_id: str):
        self._selected_ann_id = ann_id
        self._sync_floating_bar()

    def _on_annotation_double_clicked(self, ann_id: str):
        if not self._annotate_mode:
            self.btn_annotate_mode.setChecked(True)
        self._select_tool("select", clear_stamp=True)
        self._selected_ann_id = ann_id
        self.right_view.set_selected_annotation(ann_id)
        self._sync_floating_bar()
        ann = self._find_right_ann(ann_id)
        if ann:
            self._fresh_inline_ann_id = ""
            self.right_view.begin_inline_edit(ann)

    def _begin_inline_edit_selected(self):
        ann = self._find_right_ann(self._selected_ann_id) if self._selected_ann_id else None
        if ann:
            self._fresh_inline_ann_id = ""
            self.right_view.begin_inline_edit(ann)

    def _on_inline_text_committed(self, ann_id: str, new_text: str):
        ann = self._find_right_ann(ann_id)
        was_fresh, self._fresh_inline_ann_id = (self._fresh_inline_ann_id == ann_id), ""
        if not ann:
            return
        if not new_text and was_fresh and ann.get("kind") == "callout":
            ann["label"] = "Note"
        elif (ann.get("label") or "") != new_text:
            if not was_fresh:
                self._push_undo()
            ann["label"] = new_text
            if "base_label" in ann:
                ann["base_label"] = new_text.split(" · ")[0].strip()
        else:
            return
        self._persist_right_annotations()
        self._sync_views_annotations()

    def _on_inline_text_cancelled(self, ann_id: str):
        was_fresh, self._fresh_inline_ann_id = (self._fresh_inline_ann_id == ann_id), ""
        if was_fresh:
            ann = self._find_right_ann(ann_id)
            if ann and not (ann.get("label") or "").strip():
                self._right_annotations = [a for a in self._right_annotations if a.get("id") != ann_id]
                self._selected_ann_id = ""
                self._persist_right_annotations()
                self._sync_views_annotations()
                self._sync_floating_bar()

    def _on_annotation_modified(self, ann_id: str, updated_ann: dict):
        prev = self._find_right_ann(ann_id)
        if prev:
            for k in ("confluence_id", "confluence_name", "base_label", "auto_priced", "price"):
                if k in prev and k not in updated_ann:
                    updated_ann[k] = prev[k]

        sc = self._price_scale
        tr = self._resolve_trade_for_item(self._deck[self._idx]) if self._deck else None
        if sc and (updated_ann.get("auto_priced") or updated_ann.get("confluence_id") or updated_ann.get("kind") == "hline"):
            p = chart_scale.y_to_price(sc, float(updated_ann.get("y1", 0.5)))
            if p is not None:
                base = updated_ann.get("base_label") or updated_ann.get("confluence_name") or (updated_ann.get("label") or "").split(" · ")[0].strip()
                updated_ann["base_label"] = base
                updated_ann["price"] = p
                updated_ann["auto_priced"] = True
                updated_ann["label"] = chart_scale.format_annotation_label_with_price(
                    base, p, int(sc.get("decimals", 2)), tr
                )

        self._push_undo()
        for i, a in enumerate(self._right_annotations):
            if a.get("id") == ann_id:
                self._right_annotations[i] = copy.deepcopy(updated_ann)
                break
        self._persist_right_annotations()
        chart_scale.sync_spatial_confluences(self._current_img_id(), tr, self._right_annotations)
        self._sync_views_annotations()

    def _edit_selected_price(self):
        ann = self._find_right_ann(self._selected_ann_id) if self._selected_ann_id else None
        if not ann:
            return
        cur_p = ann.get("price")
        sc = self._price_scale
        if cur_p is None and sc:
            cur_p = chart_scale.y_to_price(sc, float(ann.get("y1", 0.5)))
        val, ok = self._ask_text(
            "Annotation Price",
            "Enter exact price for this level/callout (leave blank to clear):",
            "" if cur_p is None else f"{cur_p:g}",
        )
        if not ok:
            return
        self._push_undo()
        base = ann.get("base_label") or ann.get("confluence_name") or (ann.get("label") or "").split(" · ")[0].strip()
        ann["base_label"] = base
        cleaned = val.strip()
        tr = self._resolve_trade_for_item(self._deck[self._idx]) if self._deck else None
        if not cleaned:
            ann["price"] = None
            ann["auto_priced"] = False
            ann["label"] = base
        else:
            p, dec = chart_scale.parse_price_token(cleaned)
            if p is None:
                QMessageBox.warning(self, "Invalid Price", "Enter a valid number (e.g. 7421.25).")
                return
            if dec == 0 and sc:
                dec = int(sc.get("decimals", 2))
            ann["price"] = p
            ann["auto_priced"] = False
            ann["label"] = chart_scale.format_annotation_label_with_price(base, p, dec, tr)
            if sc and ann.get("kind") == "hline":
                yn = chart_scale.price_to_y(sc, p)
                if yn is not None and 0.0 <= yn <= 1.0:
                    ann["y1"] = ann["y2"] = yn
        self._persist_right_annotations()
        chart_scale.sync_spatial_confluences(self._current_img_id(), tr, self._right_annotations)
        self._sync_views_annotations()

    def _save_selected_as_stamp(self):
        ann = self._find_right_ann(self._selected_ann_id) if self._selected_ann_id else None
        if not ann:
            return
        raw_lbl = (ann.get("base_label") or ann.get("label") or "").split(" · ")[0].strip()
        if not raw_lbl:
            QMessageBox.information(self, "No Label", "Type a label on this annotation first, then click + Stamp.")
            return
        ch_id = ann.get("channel_id") or self._active_channel_id
        channels = ann_mod.load_channels()
        target = next((c for c in channels if c.get("id") == ch_id), None)
        if not target:
            return
        existing = [s.strip() for s in (target.get("stamps") or []) if s.strip()]
        if raw_lbl.lower() not in {x.lower() for x in existing}:
            existing.append(raw_lbl)
            target["stamps"] = existing
            ann_mod.save_channels(channels)
            self._channels = channels
            self._rebuild_channel_controls()
            self.hud_takeaway.setText(f"Saved '{raw_lbl}' as a quick stamp under {target['name']}.")
        else:
            self.hud_takeaway.setText(f"'{raw_lbl}' is already in {target['name']} stamps.")

    def _sync_floating_bar(self):
        ann = self._find_right_ann(self._selected_ann_id) if self._selected_ann_id else None
        if not ann or not self._annotate_mode or not self._show_annotations:
            self.float_bar.hide()
            return
        self._syncing_floating_bar = True
        self._rebuild_float_bar_colors()
        si = self.float_seq_combo.findData(ann.get("seq"))
        self.float_seq_combo.setCurrentIndex(si if si >= 0 else 0)
        is_date = ann.get("kind") == "date"
        self.float_date_fmt_combo.setVisible(is_date)
        if is_date:
            fi = self.float_date_fmt_combo.findData(ann.get("date_fmt", "short_time"))
            self.float_date_fmt_combo.setCurrentIndex(fi if fi >= 0 else 0)
        self.btn_fb_note.setText("Note ●" if (ann.get("note") or "").strip() else "Note")
        self._syncing_floating_bar = False
        self.float_bar.show()
        self._position_float_bar()

    def _recolor_selected(self, cid: str):
        ann = self._find_right_ann(self._selected_ann_id) if self._selected_ann_id else None
        if not ann or ann.get("channel_id") == cid:
            return
        self._push_undo()
        ann["channel_id"] = cid
        self._persist_right_annotations()
        self._sync_views_annotations()
        self._sync_floating_bar()

    def _on_float_seq_changed(self):
        if self._syncing_floating_bar or not self._selected_ann_id:
            return
        ann = self._find_right_ann(self._selected_ann_id)
        if not ann or ann.get("seq") == self.float_seq_combo.currentData():
            return
        self._push_undo()
        ann["seq"] = self.float_seq_combo.currentData()
        self._persist_right_annotations()
        self._sync_views_annotations()
        self._rebuild_channel_controls()

    def _edit_deep_note_dialog(self):
        ann = self._find_right_ann(self._selected_ann_id) if self._selected_ann_id else None
        if not ann:
            return
        val, ok = QInputDialog.getMultiLineText(
            self, "Expandable Deep Note",
            f"Deep note for '{ann.get('label') or ann.get('kind', '').title()}':",
            ann.get("note") or "",
        )
        if not ok or val.strip() == (ann.get("note") or "").strip():
            return
        self._push_undo()
        ann["note"] = val.strip()
        self._persist_right_annotations()
        self._sync_views_annotations()
        self._sync_floating_bar()

    def _on_date_fmt_changed(self):
        if self._syncing_floating_bar or not self._selected_ann_id:
            return
        ann = self._find_right_ann(self._selected_ann_id)
        if not ann or ann.get("kind") != "date":
            return
        fmt = self.float_date_fmt_combo.currentData() or "short_time"
        self._push_undo()
        ann["date_fmt"] = fmt
        ann["label"] = ann_mod.format_date_label(self._current_chart_date, fmt)
        self._persist_right_annotations()
        self._sync_views_annotations()

    def _delete_selected_annotation(self):
        if not self._selected_ann_id:
            return
        self.right_view.cancel_inline_edit()
        self._push_undo()
        self._right_annotations = [a for a in self._right_annotations if a.get("id") != self._selected_ann_id]
        self._selected_ann_id = ""
        self._persist_right_annotations()
        tr = self._resolve_trade_for_item(self._deck[self._idx]) if self._deck else None
        chart_scale.sync_spatial_confluences(self._current_img_id(), tr, self._right_annotations)
        self._sync_views_annotations()
        self._sync_floating_bar()
        self._rebuild_channel_controls()

    def _sync_views_annotations(self):
        self.right_view.set_annotations_state(
            self._right_annotations, self._channels, self._show_annotations, self._channel_filter_id, self._selected_ann_id
        )
        if self._compare_on:
            self.left_view.set_annotations_state(
                self._left_annotations, self._channels, self._show_annotations, self._channel_filter_id, ""
            )
        if self._notes_rail_open:
            self._rebuild_notes_rail()

    def _rebuild_notes_rail(self):
        rebuild_notes_rail_ui(
            self.notes_rail_layout, self._channels, self._channel_filter_id,
            self._compare_on, self._left_annotations, self._right_annotations,
            self._selected_ann_id, self._focus_ann_from_rail,
        )

    def _focus_ann_from_rail(self, ann_id: str):
        self._selected_ann_id = ann_id
        self.right_view.set_selected_annotation(ann_id)
        self._sync_floating_bar()
        self._rebuild_notes_rail()

    # ── Dates, Export, Deck Navigation & Blueprint Compare ───────────────────

    def _resolve_date_for_record(self, rec: dict, trade: dict | None, full_path: Path) -> tuple[str, bool]:
        if (rec.get("category") or "") == "Blueprint" or (rec.get("caption") or "") == "TradeBook Schematic Blueprint":
            return "", False
        iid = int(rec.get("id") or 0)
        saved_date, show_badge = database.get_image_date_meta(iid) if iid > 0 else ("", True)
        if saved_date:
            return saved_date, show_badge
        if trade and (trade.get("date_time") or "").strip():
            return str(trade["date_time"]).strip()[:16], show_badge
        if full_path.exists():
            try:
                return datetime.fromtimestamp(os.path.getmtime(full_path)).strftime("%Y-%m-%d %H:%M"), show_badge
            except Exception:
                pass
        return datetime.now().strftime("%Y-%m-%d %H:%M"), show_badge

    def _toggle_corner_date_pref(self, show: bool):
        self._current_show_date_badge = bool(show)
        if self._current_img_id() > 0:
            database.set_image_date_meta(self._current_img_id(), self._current_chart_date, self._current_show_date_badge)
        self.right_view.set_corner_date(
            ann_mod.format_date_label(self._current_chart_date, "short_time"), self._current_show_date_badge
        )

    def _edit_corner_date(self):
        if not self._deck:
            return
        val, ok = self._ask_text(
            "Chart Date Stamp",
            "Enter date/time (leave blank to reset to auto date):",
            self._current_chart_date,
        )
        if not ok:
            return
        if self._current_img_id() > 0:
            database.set_image_date_meta(self._current_img_id(), val.strip(), self._current_show_date_badge)
        rec = self._deck[self._idx]
        fp = database.resolve_image_path(rec["file_path"])
        self._current_chart_date, self._current_show_date_badge = self._resolve_date_for_record(
            rec, self._resolve_trade_for_item(rec), fp
        )
        self.right_view.set_corner_date(
            ann_mod.format_date_label(self._current_chart_date, "short_time"), self._current_show_date_badge
        )
        self._sync_right_edit_state()

    def _export_annotated_png(self):
        if not self._deck:
            return
        saved = export_annotated_png_dialog(
            self, self._deck[self._idx]["file_path"], self._right_annotations,
            self._channels, self._show_annotations, self._channel_filter_id,
            self._current_show_date_badge, self._current_chart_date,
        )
        if saved:
            self.hud_takeaway.setText(f"Exported lossless annotated PNG to {saved} (original untouched).")

    def right_view_zoom_100(self):
        self.right_view.zoom_to_100()

    def _reset_all_views(self):
        self.right_view.fit_to_screen()
        if self._compare_on:
            self.left_view.fit_to_screen()

    def _on_right_zoom_changed(self, scale: float, is_fit: bool):
        pct = int(round(scale * 100))
        self.zoom_badge.setText(f"Fit · {pct}%" if is_fit else f"{pct}%")

    def _toggle_edit_drawer(self, checked: bool):
        self._edit_open = bool(checked)
        self.edit_bar.setVisible(self._edit_open)
        if self._edit_open:
            self.cap_edit.setFocus()
        QTimer.singleShot(20, self._reset_all_views)

    def _step_deck(self, delta: int):
        if len(self._deck) <= 1:
            return
        self.right_view.cancel_inline_edit()
        self._cancel_manual_calibration()
        self._idx = (self._idx + delta) % len(self._deck)
        self._load_current_item()

    def _resolve_trade_for_item(self, rec: dict) -> dict | None:
        if rec.get("trade"):
            return rec["trade"]
        if rec.get("linked_type") == "trade" and rec.get("linked_id"):
            tr = database.get_trade(int(rec["linked_id"]))
            if tr:
                rec["trade"] = tr
                return tr
        return None

    def _resolve_blueprint_for_item(self, rec: dict, trade: dict | None) -> tuple[dict | None, str]:
        if self._pinned_left_record is not None:
            return self._pinned_left_record, self._pinned_left_record.get("_bp_label", "Pinned Reference")
        pb_id, pb_title = None, ""
        if self._force_playbook_set and self._force_playbook_id is not None:
            pb_id = self._force_playbook_id
            pb = database.get_playbook(pb_id)
            pb_title = pb["title"] if pb else ""
        elif trade and trade.get("playbook_id") is not None:
            pb_id, pb_title = int(trade["playbook_id"]), trade.get("playbook_title") or ""
        elif rec.get("linked_type") == "playbook" and rec.get("linked_id"):
            pb_id = int(rec["linked_id"])
            pb = database.get_playbook(pb_id)
            pb_title = pb["title"] if pb else ""
        if pb_id is not None:
            bp = database.get_playbook_blueprint(pb_id)
            if bp:
                return bp, pb_title or "Master Blueprint"
            exs = database.get_images("playbook", pb_id, category="Example")
            if exs:
                return exs[0], f"{pb_title} (Textbook Example)" if pb_title else "Textbook Example"
        return (self._default_blueprint, "Master Blueprint") if self._default_blueprint is not None else (None, "No Master Blueprint Pinned")

    def _pin_current_as_left(self):
        if not self._deck:
            return
        rec = dict(self._deck[self._idx])
        tr = self._resolve_trade_for_item(rec)
        rec["_bp_label"] = (
            f"Pinned: {tr['symbol']} {tr['direction']} ({float(tr.get('r_multiple') or 0.0):+.2f}R)"
            if tr else (rec.get("caption") or "Pinned Reference")
        )
        self._pinned_left_record = rec
        self._refresh_left_blueprint()

    def _reset_left_to_blueprint(self):
        self._pinned_left_record = None
        self._refresh_left_blueprint()

    def _set_compare_mode(self, enabled: bool):
        self._compare_on = enabled
        self.left_pane.setVisible(enabled)
        self.right_hdr.setVisible(enabled)
        if enabled:
            self._refresh_left_blueprint()
            half = max(300, self.width() // 2)
            self.splitter.setSizes([half, half])
            QTimer.singleShot(20, self._reset_all_views)
        else:
            QTimer.singleShot(20, self.right_view.fit_to_screen)
        QTimer.singleShot(30, self._position_float_bar)
        if self._notes_rail_open:
            self._rebuild_notes_rail()

    def _refresh_left_blueprint(self):
        if not self._compare_on or not self._deck:
            return
        rec = self._deck[self._idx]
        is_custom = self._pinned_left_record is not None
        self.btn_reset_bp.setVisible(is_custom)
        self.left_badge.setText("PINNED CHART" if is_custom else "MASTER BLUEPRINT")
        bp_rec, label = self._resolve_blueprint_for_item(rec, self._resolve_trade_for_item(rec))
        self.left_title_lbl.setText(label)
        if bp_rec is not None:
            fp = database.resolve_image_path(bp_rec["file_path"])
            self.left_view.set_pixmap(load_lossless_pixmap(fp), empty_text="Master Blueprint file missing")
            bp_iid = int(bp_rec.get("id") or 0)
            self._left_annotations = database.get_image_annotations(bp_iid) if bp_iid > 0 else []
            bp_date, bp_show = self._resolve_date_for_record(bp_rec, self._resolve_trade_for_item(bp_rec), fp)
            self.left_view.set_corner_date(ann_mod.format_date_label(bp_date, "short_time"), bp_show)
        else:
            self._left_annotations = []
            self.left_view.set_corner_date("", False)
            self.left_view.set_pixmap(
                None,
                empty_text="No Master Blueprint pinned.\nPin one in Playbook or click 'Pin Right Chart Here'.",
            )
        self._sync_views_annotations()

    def _load_current_item(self):
        total = len(self._deck)
        self.btn_prev.setEnabled(total > 1)
        self.btn_next.setEnabled(total > 1)
        self.counter_lbl.setText(f"{self._idx + 1} / {total}" if total else "0 / 0")
        self._selected_ann_id = ""
        self.float_bar.hide()

        if not self._deck:
            self._right_annotations, self._current_trade_id = [], None
            self.right_view.set_pixmap(None, empty_text="No charts in study deck.")
            self.res_lbl.setText("")
            self._load_or_detect_scale(allow_ocr=False)
            return

        rec = self._deck[self._idx]
        fp = database.resolve_image_path(rec["file_path"])
        w, h = self.right_view.set_pixmap(load_lossless_pixmap(fp), empty_text=f"Image Missing:\n{fp.name}")
        self.res_lbl.setText(f"{w} × {h} · {fp.suffix.lstrip('.').upper() or 'IMG'}" if w and h else "")

        iid = int(rec.get("id") or 0)
        self._right_annotations = (
            database.get_image_annotations(iid) if iid > 0 else copy.deepcopy(rec.get("_annotations_cache") or [])
        )
        tr = self._resolve_trade_for_item(rec)
        self._current_trade_id = int(tr["id"]) if tr and tr.get("id") else None
        self._current_chart_date, self._current_show_date_badge = self._resolve_date_for_record(rec, tr, fp)
        self.right_view.set_corner_date(
            ann_mod.format_date_label(self._current_chart_date, "short_time"), self._current_show_date_badge
        )

        self.tf_edit.setText(rec.get("timeframe", "") or "")
        self.cap_edit.setText(rec.get("caption", "") or "")
        self.btn_send_pb.setVisible(tr is not None and iid > 0)

        render_hud_bar(self.hud_pills_row, self.hud_takeaway, rec, tr)
        self._load_or_detect_scale(allow_ocr=True)
        self._auto_select_setup_for_current_chart(rec, tr)
        self._sync_right_edit_state()
        self._sync_views_annotations()
        self._update_undo_button()
        if self._compare_on:
            self._refresh_left_blueprint()

    def _save_current_details(self):
        if not self._deck:
            return
        rec = self._deck[self._idx]
        tf, cap = self.tf_edit.text().strip(), self.cap_edit.text().strip()
        rec["timeframe"], rec["caption"] = tf, cap
        iid = int(rec.get("id") or 0)
        if iid > 0:
            database.update_image(iid, tf, cap)
        self.details_saved.emit(iid, tf, cap)
        render_hud_bar(self.hud_pills_row, self.hud_takeaway, rec, self._resolve_trade_for_item(rec))
        self._toggle_edit_drawer(False)

    def _open_live_tv_from_lightbox(self):
        if not self._deck:
            return
        rec = self._deck[self._idx]
        tr = self._resolve_trade_for_item(rec)
        if not tr:
            return
        tf = (rec.get("timeframe") or tr.get("timeframe") or "15S").strip()
        ts, hint = tradingview_bridge.open_live_tv_chart(tr["symbol"], tf, tr["date_time"])
        QApplication.clipboard().setText(ts)
        self.hud_takeaway.setText(hint)

    def _open_tv_snapshot_link(self):
        if self._deck and (self._deck[self._idx].get("source_url") or "").strip():
            webbrowser.open(self._deck[self._idx]["source_url"].strip())

    def eventFilter(self, obj, event):
        if self.isActiveWindow() and event.type() == QEvent.Type.KeyPress:
            fw = QApplication.focusWidget()
            in_input = isinstance(fw, QLineEdit)
            key = event.key()
            mods = event.modifiers()

            if key == Qt.Key.Key_Escape:
                if in_input:
                    if fw is self.right_view.inline_editor:
                        return False
                    self._toggle_edit_drawer(False)
                    self.right_view.setFocus()
                elif self._calib_step in (1, 2):
                    self._cancel_manual_calibration()
                elif self._annotate_mode and self._active_tool != "select":
                    self._select_tool("select", clear_stamp=True)
                elif self._selected_ann_id:
                    self._selected_ann_id = ""
                    self.right_view.set_selected_annotation("")
                    self.float_bar.hide()
                else:
                    self.accept()
                return True

            if not in_input:
                # TradingView Alt+H shortcut -> Horizontal Level
                if key == Qt.Key.Key_H and (mods & Qt.KeyboardModifier.AltModifier):
                    if not self._annotate_mode:
                        self.btn_annotate_mode.setChecked(True)
                    self._select_tool("hline", clear_stamp=False)
                    return True

                if mods & (Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.MetaModifier | Qt.KeyboardModifier.AltModifier):
                    return super().eventFilter(obj, event)

                if key in (Qt.Key.Key_Delete, Qt.Key.Key_Backspace) and self._annotate_mode and self._selected_ann_id:
                    self._delete_selected_annotation()
                    return True

                # Single-key drawing tool shortcuts (1-6) when Annotate Rail is open
                if self._annotate_mode:
                    tool_keys = {
                        Qt.Key.Key_1: "select",
                        Qt.Key.Key_2: "callout",
                        Qt.Key.Key_3: "arrow",
                        Qt.Key.Key_4: "box",
                        Qt.Key.Key_5: "pin",
                        Qt.Key.Key_6: "hline",
                    }
                    if key in tool_keys:
                        self._select_tool(tool_keys[key], clear_stamp=(tool_keys[key] == "select"))
                        return True

                actions = {
                    Qt.Key.Key_Left: lambda: self._step_deck(-1),
                    Qt.Key.Key_Right: lambda: self._step_deck(1),
                    Qt.Key.Key_0: self._reset_all_views,
                    Qt.Key.Key_1: self.right_view_zoom_100,
                    Qt.Key.Key_A: self.btn_toggle_ann.toggle,
                    Qt.Key.Key_E: self.btn_annotate_mode.toggle,
                    Qt.Key.Key_N: self.btn_notes_rail.toggle,
                    Qt.Key.Key_B: self.btn_compare.toggle,
                    Qt.Key.Key_C: self.btn_compare.toggle,
                    Qt.Key.Key_Plus: lambda: self.right_view.step_zoom(1.25),
                    Qt.Key.Key_Equal: lambda: self.right_view.step_zoom(1.25),
                    Qt.Key.Key_Minus: lambda: self.right_view.step_zoom(1.0 / 1.25),
                }
                if key == Qt.Key.Key_D:
                    if not self._annotate_mode:
                        self.btn_annotate_mode.setChecked(True)
                    self._select_tool("date", clear_stamp=True)
                    return True
                if key in actions:
                    actions[key]()
                    return True
        return super().eventFilter(obj, event)


class ChartLightboxDialog(ChartStudyLightbox):
    def __init__(self, image_id: int, full_path: Path, timeframe: str = "", caption: str = "", parent=None):
        rec = {"id": image_id, "file_path": str(full_path), "timeframe": timeframe, "caption": caption, "category": "Example"}
        super().__init__([rec], start_index=0, blueprint_record=None, parent=parent)
