from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QFont, QFontMetricsF, QImage, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QFileDialog, QFrame, QLabel, QPushButton, QVBoxLayout, QWidget

import annotations as ann_mod
import database
import v40_data
from blueprint_card import load_lossless_pixmap
from evolution_widget import clear_layout


def mk_btn(text: str, obj: str = "SubtleMiniBtn", cb=None, checkable: bool = False, checked: bool = False, tip: str = "", w: int = 0) -> QPushButton:
    b = QPushButton(text)
    b.setObjectName(obj)
    b.setCursor(Qt.CursorShape.PointingHandCursor)
    if checkable:
        b.setCheckable(True)
        b.setChecked(checked)
    if tip:
        b.setToolTip(tip)
    if w:
        b.setFixedWidth(w)
    if cb:
        (b.toggled if checkable else b.clicked).connect(cb)
    return b


def mk_lbl(text: str, obj: str = "") -> QLabel:
    l = QLabel(text)
    if obj:
        l.setObjectName(obj)
    return l


def mk_frame(obj: str, parent=None) -> QFrame:
    f = QFrame(parent)
    f.setObjectName(obj)
    return f


def mk_wrap() -> QWidget:
    w = QWidget()
    w.setObjectName("TransparentWrap")
    return w


def render_hud_bar(pills_layout, takeaway_lbl: QLabel, rec: dict, trade: dict | None):
    clear_layout(pills_layout)
    if trade:
        sym = QLabel(f"{trade['symbol']}")
        sym.setStyleSheet("color: #F5F5F7; font-size: 15px; font-weight: 700; background: transparent;")
        pills_layout.addWidget(sym)
        is_long = trade["direction"] == "Long"
        pills_layout.addWidget(mk_lbl("LONG" if is_long else "SHORT", "MicroBadgeGreen" if is_long else "MicroBadgeRed"))
        pills_layout.addWidget(mk_lbl(trade["playbook_title"], "InspectorPillBlue") if trade.get("playbook_title") else mk_lbl("Off-Playbook", "InspectorPillNeutral"))
        rv = float(trade.get("r_multiple") or 0.0)
        pills_layout.addWidget(mk_lbl(f"Outcome: {rv:+.2f}R", "InspectorPillGreen" if rv > 0 else ("InspectorPillRed" if rv < 0 else "InspectorPillNeutral")))
        if trade.get("mfe_r") is not None:
            pills_layout.addWidget(mk_lbl(f"MFE: {float(trade['mfe_r']):+.2f}R", "InspectorPillGreen"))
        pr = v40_data.get_trade_perfect_r(trade.get("id"))
        if pr is not None:
            pills_layout.addWidget(mk_lbl(f"Perfect: {pr:+.2f}R", "InspectorPillBlue"))
            gap = v40_data.compute_execution_gap(rv, pr)
            if gap is not None:
                pills_layout.addWidget(mk_lbl(f"Gap: {gap:+.2f}R", "InspectorPillGreen" if gap >= 0 else "InspectorPillRed"))
        for lbl, val, tones in (
            ("Entry", trade.get("entry_tag") or "", {"Textbook": "Green", "Chased": "Red"}),
            ("Stop", trade.get("stop_tag") or "", {"Structural": "Green", "Moved/Ignored": "Red"}),
            ("Exit", trade.get("exit_tag") or "", {"Target Hit": "Green", "Trailed Well": "Green", "Held Too Long": "Red"}),
            ("Size", trade.get("size_tag") or "", {"Right-Sized": "Green", "Oversized": "Red"}),
        ):
            if val:
                pills_layout.addWidget(mk_lbl(f"{lbl}: {val}", f"InspectorPill{tones.get(val, 'Amber')}"))
        if (rec.get("timeframe") or "").strip():
            pills_layout.addWidget(mk_lbl(rec["timeframe"].strip(), "InspectorPillNeutral"))
        for cname in v40_data.get_effective_confluences_for_image(rec):
            pills_layout.addWidget(mk_lbl(f"{cname}", "InspectorPillBlue"))
        pills_layout.addStretch()
        pills_layout.addWidget(mk_lbl(trade.get("date_time") or "", "CardMeta"))
        tk = (rec.get("caption") or "").strip() or (trade.get("key_takeaway") or trade.get("notes") or "").strip()
        takeaway_lbl.setText(tk or "No takeaway or caption logged for this trade.")
    else:
        cat = rec.get("category") or "Example"
        badge = ("MASTER BLUEPRINT", "InspectorPillAmber") if cat == "Blueprint" else (("TRAP & FAKEOUT", "InspectorPillRed") if cat == "Trap" else ("TEXTBOOK EXAMPLE", "InspectorPillGreen"))
        pills_layout.addWidget(mk_lbl(badge[0], badge[1]))
        if rec.get("_setup_title"):
            pills_layout.addWidget(mk_lbl(rec["_setup_title"], "InspectorPillBlue"))
        if (rec.get("timeframe") or "").strip():
            pills_layout.addWidget(mk_lbl(rec["timeframe"].strip(), "InspectorPillNeutral"))
        for cname in v40_data.get_effective_confluences_for_image(rec):
            pills_layout.addWidget(mk_lbl(f"{cname}", "InspectorPillBlue"))
        pills_layout.addStretch()
        takeaway_lbl.setText((rec.get("caption") or "").strip() or "Playbook reference chart (press E to annotate, double-click any box to type).")


def rebuild_notes_rail_ui(
    layout: QVBoxLayout,
    channels: list[dict],
    channel_filter_id: str,
    compare_on: bool,
    left_anns: list[dict],
    right_anns: list[dict],
    selected_ann_id: str,
    on_select_cb,
):
    clear_layout(layout)
    ch_map = ann_mod.channel_lookup(channels)

    def _add_group(title: str, items: list[dict], clickable: bool):
        hdr = QLabel(title)
        hdr.setStyleSheet("color: #8E929D; font-size: 10px; font-weight: 700; letter-spacing: 0.7px; background: transparent;")
        layout.addWidget(hdr)
        flt = [a for a in items if not channel_filter_id or a.get("channel_id") == channel_filter_id]
        flt.sort(key=lambda a: (a.get("seq") is None, int(a["seq"]) if a.get("seq") is not None else 999))
        if not flt:
            layout.addWidget(mk_lbl("No annotations yet.", "CardMeta"))
            return
        for a in flt:
            sw = ann_mod.get_swatch(ch_map.get(a.get("channel_id", ""), {}).get("swatch", "blue"))
            card = mk_frame("NoteRailCard")
            sel = clickable and a.get("id") == selected_ann_id
            card.setStyleSheet(
                f"QFrame#NoteRailCard {{ background-color: {'rgba(255,255,255,0.10)' if sel else '#141720'}; "
                f"border: 1px solid {'#FFFFFF' if sel else 'rgba(255,255,255,0.09)'}; "
                f"border-left: 3px solid {sw['hex']}; border-radius: 8px; }}"
            )
            cl = QVBoxLayout(card)
            cl.setContentsMargins(10, 8, 10, 8)
            cl.setSpacing(3)
            seq_p = f"#{a['seq']} · " if a.get("seq") is not None else ""
            tl = QLabel(f"{seq_p}{a.get('label') or a.get('kind', '').title()}")
            tl.setWordWrap(True)
            tl.setStyleSheet(f"color: {sw['soft']}; font-size: 12px; font-weight: 700; background: transparent;")
            cl.addWidget(tl)
            if (a.get("note") or "").strip():
                nl = QLabel(a["note"].strip())
                nl.setWordWrap(True)
                nl.setStyleSheet("color: #E5E5EA; font-size: 12px; background: transparent;")
                cl.addWidget(nl)
            if clickable:
                card.setCursor(Qt.CursorShape.PointingHandCursor)
                card.mousePressEvent = lambda _e, _id=a["id"]: on_select_cb(_id)
            layout.addWidget(card)

    if compare_on:
        _add_group("LEFT: MASTER BLUEPRINT / PINNED", left_anns, False)
        layout.addSpacing(8)
        _add_group("RIGHT: ACTIVE STUDY CHART", right_anns, True)
    else:
        _add_group("CHART ANNOTATIONS", right_anns, True)
    layout.addStretch()


def export_annotated_png_dialog(
    parent,
    rel_file_path: str,
    annotations_list: list[dict],
    channels: list[dict],
    show_annotations: bool,
    channel_filter_id: str,
    show_date_badge: bool,
    chart_date: str,
) -> str | None:
    fp = database.resolve_image_path(rel_file_path)
    pix = load_lossless_pixmap(fp)
    if pix is None or pix.isNull():
        return None
    out_path, _ = QFileDialog.getSaveFileName(
        parent,
        "Export Annotated PNG",
        str(Path.home() / "Desktop" / f"{fp.stem}_annotated.png"),
        "PNG Image (*.png)",
    )
    if not out_path:
        return None
    img = pix.toImage().convertToFormat(QImage.Format.Format_ARGB32)
    p = QPainter(img)
    p.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform)
    if show_annotations:
        for a in annotations_list:
            if not channel_filter_id or a.get("channel_id") == channel_filter_id:
                ann_mod.draw_annotation_painter(p, a, float(img.width()), float(img.height()), channels)
        if show_date_badge and chart_date:
            u = max(0.85, min(2.35, img.width() / 1550.0))
            txt = f"{ann_mod.format_date_label(chart_date, 'short_time')}"
            f = QFont()
            f.setPixelSize(max(11, int(round(13.0 * u))))
            f.setWeight(QFont.Weight.DemiBold)
            fm = QFontMetricsF(f)
            bw, bh = fm.horizontalAdvance(txt) + 22.0 * u, fm.height() + 12.0 * u
            rect = QRectF(img.width() - bw - 16.0 * u, 14.0 * u, bw, bh)
            path = QPainterPath()
            path.addRoundedRect(rect, 8.0 * u, 8.0 * u)
            p.fillPath(path, QColor(16, 18, 24, 224))
            p.setPen(QPen(QColor(255, 255, 255, 55), 1.2 * u))
            p.drawPath(path)
            p.setFont(f)
            p.setPen(QColor("#F5F5F7"))
            p.drawText(rect, Qt.AlignmentFlag.AlignCenter, txt)
    p.end()
    img.save(out_path, "PNG", 100)
    return Path(out_path).name
