from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication
import database
import tradingview_bridge
from blueprint_card import CoverChartThumb
from evolution_widget import clear_layout
from lightbox import ChartStudyLightbox
from ui_widgets import FlowLayout


class TradeInspectorPanel(QFrame):
    """Right-hand 35% Live Trade Tear-Sheet Preview for the Master-Detail Trading Journal."""

    edit_requested = Signal(int)
    playbook_open_requested = Signal(int)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._trade: dict | None = None
        self._images: list[dict] = []
        self._img_idx: int = 0
        self._filtered_trade_ids: list[int] = []

        self.setObjectName("BentoCard")
        self.setMinimumWidth(340)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        # Empty State
        self.empty_widget = QWidget()
        self.empty_widget.setStyleSheet("background: transparent;")
        el = QVBoxLayout(self.empty_widget)
        el.setAlignment(Qt.AlignmentFlag.AlignCenter)
        el.setContentsMargins(24, 24, 24, 24)
        el.setSpacing(8)

        e_title = QLabel("Trade Tear-Sheet")
        e_title.setStyleSheet("color: #E5E5EA; font-size: 16px; font-weight: 600; background: transparent;")
        e_title.setAlignment(Qt.AlignmentFlag.AlignCenter)

        e_sub = QLabel("Click any trade on the left to preview its chart, execution tags, strengths & leaks, and takeaway here.")
        e_sub.setObjectName("CardMeta")
        e_sub.setWordWrap(True)
        e_sub.setAlignment(Qt.AlignmentFlag.AlignCenter)

        el.addWidget(e_title)
        el.addWidget(e_sub)
        outer.addWidget(self.empty_widget, 1)

        # Active Scrollable Tear-Sheet Body
        self.content_wrap = QWidget()
        self.content_wrap.setStyleSheet("background: transparent;")
        cw_layout = QVBoxLayout(self.content_wrap)
        cw_layout.setContentsMargins(0, 0, 0, 0)
        cw_layout.setSpacing(0)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setStyleSheet("background: transparent;")

        body = QWidget()
        body.setStyleSheet("background: transparent;")
        body.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.MinimumExpanding)
        bl = QVBoxLayout(body)
        bl.setContentsMargins(18, 16, 18, 18)
        bl.setSpacing(14)

        # 1. Header
        hdr = QHBoxLayout()
        hdr.setSpacing(8)

        self.sym_lbl = QLabel("ES")
        self.sym_lbl.setStyleSheet("color: #F5F5F7; font-size: 20px; font-weight: 700; background: transparent;")
        hdr.addWidget(self.sym_lbl)

        self.side_badge = QLabel("LONG")
        self.side_badge.setObjectName("MicroBadgeGreen")
        hdr.addWidget(self.side_badge)

        self.status_badge = QLabel("Missed")
        self.status_badge.setObjectName("StatusWarnPill")
        self.status_badge.hide()
        hdr.addWidget(self.status_badge)

        hdr.addStretch()

        self.r_lbl = QLabel("+0.00R")
        self.r_lbl.setStyleSheet("color: #30D158; font-size: 18px; font-weight: 700; background: transparent;")
        hdr.addWidget(self.r_lbl)
        bl.addLayout(hdr)

        sub_hdr = QHBoxLayout()
        sub_hdr.setSpacing(8)
        self.meta_lbl = QLabel("2026-11-26 15:50")
        self.meta_lbl.setObjectName("CardMeta")
        sub_hdr.addWidget(self.meta_lbl)
        sub_hdr.addStretch()
        self.pnl_lbl = QLabel("+0.00")
        self.pnl_lbl.setStyleSheet("color: #AEAEB2; font-size: 13px; font-weight: 600; background: transparent;")
        sub_hdr.addWidget(self.pnl_lbl)
        bl.addLayout(sub_hdr)

        # 2. 16:9 Trade Chart Preview (click to open lightbox)
        self.chart_frame = QFrame()
        self.chart_frame.setStyleSheet("background-color: #0E1014; border: 1px solid #252832; border-radius: 11px;")
        cf_l = QVBoxLayout(self.chart_frame)
        cf_l.setContentsMargins(4, 4, 4, 4)
        cf_l.setSpacing(6)

        self.chart_thumb = CoverChartThumb(min_h=190, max_h=275, radius=8, mode='contain', use_lossless=True)
        self.chart_thumb.clicked.connect(self._open_current_chart)
        cf_l.addWidget(self.chart_thumb)

        self.chart_nav_row = QWidget()
        self.chart_nav_row.setStyleSheet("background: transparent;")
        cn = QHBoxLayout(self.chart_nav_row)
        cn.setContentsMargins(6, 0, 6, 4)
        cn.setSpacing(6)

        self.btn_prev_img = QPushButton("‹")
        self.btn_prev_img.setObjectName("SubtleIconButton")
        self.btn_prev_img.setFixedSize(22, 22)
        self.btn_prev_img.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_prev_img.clicked.connect(lambda: self._step_image(-1))

        self.img_cap_lbl = QLabel("Click chart to zoom")
        self.img_cap_lbl.setObjectName("CardMeta")
        self.img_cap_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)

        self.btn_next_img = QPushButton("›")
        self.btn_next_img.setObjectName("SubtleIconButton")
        self.btn_next_img.setFixedSize(22, 22)
        self.btn_next_img.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_next_img.clicked.connect(lambda: self._step_image(1))

        cn.addWidget(self.btn_prev_img)
        cn.addWidget(self.img_cap_lbl, 1)
        cn.addWidget(self.btn_next_img)
        cf_l.addWidget(self.chart_nav_row)
        bl.addWidget(self.chart_frame)

        # 3. Context Strip
        ctx_card = QFrame()
        ctx_card.setStyleSheet("background-color: #101217; border: 1px solid #22252F; border-radius: 10px;")
        cc = QVBoxLayout(ctx_card)
        cc.setContentsMargins(12, 10, 12, 10)
        cc.setSpacing(8)

        self.ctx_pills_wrap = QWidget()
        self.ctx_pills_wrap.setObjectName("TransparentWrap")
        self.ctx_flow = FlowLayout(self.ctx_pills_wrap, margin=0, h_spacing=6, v_spacing=6)
        cc.addWidget(self.ctx_pills_wrap)
        bl.addWidget(ctx_card)

        # 4. Mini Execution Strip
        exec_hdr = QLabel("EXECUTION PILLS")
        exec_hdr.setObjectName("BentoSectionLabel")
        bl.addWidget(exec_hdr)

        self.exec_strip_card = QFrame()
        self.exec_strip_card.setStyleSheet("background-color: #101217; border: 1px solid #22252F; border-radius: 10px;")
        es_l = QVBoxLayout(self.exec_strip_card)
        es_l.setContentsMargins(12, 10, 12, 10)
        es_l.setSpacing(6)

        self.exec_pills_wrap = QWidget()
        self.exec_pills_wrap.setObjectName("TransparentWrap")
        self.exec_flow = FlowLayout(self.exec_pills_wrap, margin=0, h_spacing=6, v_spacing=6)
        es_l.addWidget(self.exec_pills_wrap)
        bl.addWidget(self.exec_strip_card)

        # 5. Active SMB Chips
        chips_hdr = QLabel("STRENGTHS & LEAKS")
        chips_hdr.setObjectName("BentoSectionLabel")
        bl.addWidget(chips_hdr)

        self.chips_wrap = QWidget()
        self.chips_wrap.setObjectName("TransparentWrap")
        self.chips_flow = FlowLayout(self.chips_wrap, margin=0, h_spacing=6, v_spacing=6)
        bl.addWidget(self.chips_wrap)

        # 6. 1-Line Key Takeaway
        kt_hdr = QLabel("KEY TAKEAWAY")
        kt_hdr.setObjectName("BentoSectionLabel")
        bl.addWidget(kt_hdr)

        self.takeaway_box = QFrame()
        self.takeaway_box.setStyleSheet("background-color: #101217; border: 1px solid #22252F; border-radius: 10px;")
        tl = QVBoxLayout(self.takeaway_box)
        tl.setContentsMargins(12, 10, 12, 10)
        tl.setSpacing(6)

        self.takeaway_lbl = QLabel("—")
        self.takeaway_lbl.setWordWrap(True)
        self.takeaway_lbl.setStyleSheet("color: #E5E5EA; font-size: 13px; background: transparent;")
        tl.addWidget(self.takeaway_lbl)

        self.tweak_lbl = QLabel("")
        self.tweak_lbl.setWordWrap(True)
        self.tweak_lbl.setStyleSheet("color: #F0B469; font-size: 12px; background: transparent;")
        self.tweak_lbl.hide()
        tl.addWidget(self.tweak_lbl)
        bl.addWidget(self.takeaway_box)

        bl.addStretch()
        scroll.setWidget(body)
        cw_layout.addWidget(scroll, 1)

        # 7. Bottom Quick Actions
        footer = QFrame()
        footer.setObjectName("InspectorFooterBar")
        fl = QHBoxLayout(footer)
        fl.setContentsMargins(16, 12, 16, 12)
        fl.setSpacing(8)

        self.btn_edit = QPushButton("Edit Trade")
        self.btn_edit.setObjectName("PrimaryButton")
        self.btn_edit.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_edit.clicked.connect(self._emit_edit)

        self.btn_open_pb = QPushButton("Open Playbook")
        self.btn_open_pb.setObjectName("SecondaryButton")
        self.btn_open_pb.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_open_pb.clicked.connect(self._emit_open_playbook)

        self.btn_live_tv = QPushButton("↗ Live TV")
        self.btn_live_tv.setObjectName("SubVariantTogglePill")
        self.btn_live_tv.setToolTip("Open TradingView on this trade's interval & copy timestamp to clipboard")
        self.btn_live_tv.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_live_tv.clicked.connect(self._open_live_tv)
        fl.addWidget(self.btn_edit, 1)
        fl.addWidget(self.btn_open_pb, 1)
        fl.addWidget(self.btn_live_tv)
        cw_layout.addWidget(footer)

        self.content_wrap.hide()
        outer.addWidget(self.content_wrap, 1)

    @staticmethod
    def _make_pill(text: str, obj_name: str) -> QLabel:
        lbl = QLabel(text)
        lbl.setObjectName(obj_name)
        return lbl

    def clear_trade(self):
        self._trade = None
        self._images = []
        self._img_idx = 0
        self.content_wrap.hide()
        self.empty_widget.show()

    def set_trade(self, trade_id: int | None, force: bool = False):
        if trade_id is None:
            self.clear_trade()
            return
        if not force and self._trade is not None and int(self._trade['id']) == int(trade_id):
            return
        t = database.get_trade(trade_id)
        if not t:
            self.clear_trade()
            return

        self._trade = t
        self.empty_widget.hide()
        self.content_wrap.show()

        self.sym_lbl.setText(t["symbol"])
        is_long = t["direction"] == "Long"
        self.side_badge.setText("LONG" if is_long else "SHORT")
        self.side_badge.setObjectName("MicroBadgeGreen" if is_long else "MicroBadgeRed")
        self.side_badge.style().unpolish(self.side_badge)
        self.side_badge.style().polish(self.side_badge)

        st = t.get("trade_status") or "Live"
        rev = t.get("review_status") or "Completed"
        if rev == "Pending Review":
            self.status_badge.setText("NEEDS REVIEW")
            self.status_badge.show()
        elif st != "Live":
            self.status_badge.setText(st)
            self.status_badge.show()
        else:
            self.status_badge.hide()

        meta_parts = [t["date_time"]]
        if t.get("session"):
            meta_parts.append(t["session"])
        if t.get("account"):
            meta_parts.append(t["account"])
        self.meta_lbl.setText("  ·  ".join(meta_parts))

        r_val = float(t.get("r_multiple") or 0.0)
        r_col = "#30D158" if r_val > 0 else ("#FF453A" if r_val < 0 else "#C7C7CC")
        self.r_lbl.setText(f"{r_val:+.2f}R")
        self.r_lbl.setStyleSheet(f"color: {r_col}; font-size: 18px; font-weight: 700; background: transparent;")

        pnl_val = float(t.get("net_pnl") or 0.0)
        pnl_col = "#8E8E93" if st != "Live" else ("#30D158" if pnl_val > 0 else ("#FF453A" if pnl_val < 0 else "#C7C7CC"))
        hide_cash = database.get_setting("hide_dollars", "0") == "1"
        self.pnl_lbl.setText("Net P&L: •••• (R-Only)" if hide_cash else f"Net P&L: {pnl_val:+.2f}")
        self.pnl_lbl.setStyleSheet(f"color: {pnl_col}; font-size: 13px; font-weight: 600; background: transparent;")

        self._images = database.get_images("trade", int(t["id"]))
        self._img_idx = 0
        self._render_current_image()

        clear_layout(self.ctx_flow)
        pb_title = t.get("playbook_title") or "Off-Playbook"
        self.ctx_flow.addWidget(self._make_pill(pb_title, "InspectorPillBlue" if t.get("playbook_id") else "InspectorPillNeutral"))

        sg = t.get("setup_grade") or ""
        eg = t.get("execution_grade") or ""
        if sg or eg:
            self.ctx_flow.addWidget(self._make_pill(f"Grade: {sg or '—'} / {eg or '—'}", "InspectorPillNeutral"))

        passed, total_rules = database.parse_checklist_score(t.get("checklist_results_json"))
        if total_rules > 0:
            tone = "InspectorPillGreen" if passed == total_rules else ("InspectorPillRed" if passed == 0 else "InspectorPillAmber")
            self.ctx_flow.addWidget(self._make_pill(f"Rules: {passed}/{total_rules}", tone))

        if t.get("mfe_r") is not None or t.get("mae_r") is not None:
            mfe_s = f"{t['mfe_r']:+.1f}R" if t.get("mfe_r") is not None else "—"
            mae_s = f"{t['mae_r']:+.1f}R" if t.get("mae_r") is not None else "—"
            self.ctx_flow.addWidget(self._make_pill(f"MFE {mfe_s} / MAE {mae_s}", "InspectorPillNeutral"))

        if t.get("market_regime"):
            self.ctx_flow.addWidget(self._make_pill(f"Regime: {t['market_regime']}", "InspectorPillNeutral"))
        if t.get("mental_state"):
            ms = t["mental_state"]
            m_tone = "InspectorPillGreen" if ms == "A-Game" else ("InspectorPillRed" if ms == "C-Game" else "InspectorPillAmber")
            self.ctx_flow.addWidget(self._make_pill(ms, m_tone))

        clear_layout(self.exec_flow)
        exec_specs = [
            ("Entry", t.get("entry_tag") or "", {"Textbook": "Green", "Chased": "Red"}),
            ("Stop", t.get("stop_tag") or "", {"Structural": "Green", "Moved/Ignored": "Red"}),
            ("Exit", t.get("exit_tag") or "", {"Target Hit": "Green", "Trailed Well": "Green", "Held Too Long": "Red"}),
            ("Size", t.get("size_tag") or "", {"Right-Sized": "Green", "Oversized": "Red"}),
        ]
        any_exec = False
        for lbl, val, tones in exec_specs:
            if val:
                any_exec = True
                tone = tones.get(val, "Amber")
                self.exec_flow.addWidget(self._make_pill(f"{lbl}: {val}", f"InspectorPill{tone}"))
        if not any_exec:
            none_lbl = QLabel("No execution pills tagged yet.")
            none_lbl.setObjectName("CardMeta")
            self.exec_flow.addWidget(none_lbl)

        clear_layout(self.chips_flow)
        detailed = t.get("tags_detailed") or []
        if not detailed:
            none_c = QLabel("No strength or leak tags logged.")
            none_c.setObjectName("CardMeta")
            self.chips_flow.addWidget(none_c)
        else:
            for tg in detailed:
                cat = tg.get("category") or "Context"
                style_name = "InspectorPillGreen" if cat == "Strength" else ("InspectorPillRed" if cat == "Mistake" else "InspectorPillBlue")
                self.chips_flow.addWidget(self._make_pill(tg["name"], style_name))

        takeaway = (t.get("key_takeaway") or t.get("notes") or t.get("notes_well") or "").strip()
        self.takeaway_lbl.setText(takeaway if takeaway else "No takeaway logged yet.")
        self.takeaway_lbl.setStyleSheet(
            f"color: {'#E5E5EA' if takeaway else '#6E727D'}; font-size: 13px; background: transparent;"
        )

        tweak = (t.get("rule_tweak_note") or "").strip()
        if tweak:
            self.tweak_lbl.setText(f"⚑ Playbook Tweak ({t.get('rule_tweak_status') or 'Pending'}): {tweak}")
            self.tweak_lbl.show()
        else:
            self.tweak_lbl.hide()

        has_pb = t.get("playbook_id") is not None
        self.btn_open_pb.setEnabled(has_pb)
        self.btn_open_pb.setText("Open Playbook" if has_pb else "Off-Playbook")

    def _render_current_image(self):
        if not self._images:
            self.chart_thumb.clear_image("No trade screenshot attached\n(Click Edit Trade to paste ⌘V)")
            self.chart_nav_row.hide()
            return

        rec = self._images[self._img_idx]
        full_path = database.resolve_image_path(rec["file_path"])
        self.chart_thumb.set_image_path(full_path)

        total = len(self._images)
        tf = (rec.get("timeframe") or "").strip()
        cap = (rec.get("caption") or "").strip()
        label_parts = [f"{self._img_idx + 1}/{total}"]
        if tf:
            label_parts.append(tf)
        label_parts.append(cap if cap else "Click chart to zoom")

        self.img_cap_lbl.setText("  ·  ".join(label_parts))
        self.btn_prev_img.setVisible(total > 1)
        self.btn_next_img.setVisible(total > 1)
        self.chart_nav_row.show()

    def _step_image(self, delta: int):
        if not self._images:
            return
        self._img_idx = (self._img_idx + delta) % len(self._images)
        self._render_current_image()

    def set_filtered_trade_ids(self, trade_ids: list[int]):
        self._filtered_trade_ids = list(trade_ids)

    def _open_current_chart(self):
        if not self._images:
            if self._trade:
                self.edit_requested.emit(int(self._trade["id"]))
            return
        rec = self._images[self._img_idx]
        full_path = database.resolve_image_path(rec["file_path"])
        if not full_path.exists():
            return

        deck = database.get_images_for_trades(self._filtered_trade_ids) if self._filtered_trade_ids else list(self._images)
        start_idx = next((i for i, r in enumerate(deck) if r.get("id") == rec.get("id")), -1)
        if start_idx < 0:
            deck = list(self._images)
            start_idx = self._img_idx

        dlg = ChartStudyLightbox(deck, start_index=start_idx, blueprint_record=None, parent=self)
        dlg.details_saved.connect(self._on_lightbox_saved)
        dlg.exec()

    def _on_lightbox_saved(self, image_id: int, timeframe: str, caption: str):
        database.update_image(image_id, timeframe, caption)
        if self._trade:
            self._images = database.get_images("trade", int(self._trade["id"]))
            self._render_current_image()

    def _emit_edit(self):
        if self._trade:
            self.edit_requested.emit(int(self._trade["id"]))

    def _open_live_tv(self):
        if not self._trade:
            return
        tf = (self._trade.get("timeframe") or "15S").strip()
        if self._images and (self._images[self._img_idx].get('timeframe') or '').strip():
            tf = self._images[self._img_idx]['timeframe'].strip()
        ts, hint = tradingview_bridge.open_live_tv_chart(self._trade["symbol"], tf, self._trade["date_time"])
        QApplication.clipboard().setText(ts)
        self.btn_live_tv.setText("Copied TS")
        self.btn_live_tv.setToolTip(hint)
        QTimer.singleShot(2500, lambda: self.btn_live_tv.setText("↗ Live TV"))

    def _emit_open_playbook(self):
        if self._trade and self._trade.get("playbook_id") is not None:
            self.playbook_open_requested.emit(int(self._trade["playbook_id"]))
