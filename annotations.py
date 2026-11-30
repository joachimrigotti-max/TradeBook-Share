from __future__ import annotations

import copy
import json
import math
import uuid
from datetime import datetime

from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import (
    QBrush,
    QColor,
    QFont,
    QFontMetricsF,
    QPainter,
    QPainterPath,
    QPen,
    QPolygonF,
)
from PySide6.QtWidgets import (
    QDialog,
    QGraphicsObject,
    QLabel,
    QVBoxLayout,
)

import database

APPLE_SWATCHES: dict[str, dict[str, str]] = {
    "blue":     {"label": "Blue",     "hex": "#0A84FF", "soft": "#5AC8FA", "bg": "#0A84FF", "text": "#FFFFFF"},
    "cyan":     {"label": "Cyan",     "hex": "#32ADE6", "soft": "#70D7FF", "bg": "#1B9FD4", "text": "#FFFFFF"},
    "indigo":   {"label": "Indigo",   "hex": "#5E5CE6", "soft": "#8684F7", "bg": "#5E5CE6", "text": "#FFFFFF"},
    "purple":   {"label": "Purple",   "hex": "#BF5AF2", "soft": "#D484FA", "bg": "#9B42CC", "text": "#FFFFFF"},
    "green":    {"label": "Green",    "hex": "#30D158", "soft": "#5CE07C", "bg": "#248A3D", "text": "#FFFFFF"},
    "mint":     {"label": "Mint",     "hex": "#63E6E2", "soft": "#92F0ED", "bg": "#1D9B97", "text": "#FFFFFF"},
    "amber":    {"label": "Amber",    "hex": "#FF9F0A", "soft": "#FFB340", "bg": "#C97A00", "text": "#FFFFFF"},
    "orange":   {"label": "Orange",   "hex": "#FF6B2C", "soft": "#FF8C5A", "bg": "#CC4F1B", "text": "#FFFFFF"},
    "red":      {"label": "Red",      "hex": "#FF453A", "soft": "#FF6961", "bg": "#D7372D", "text": "#FFFFFF"},
    "graphite": {"label": "Graphite", "hex": "#E5E5EA", "soft": "#C7C7CC", "bg": "#3A3D47", "text": "#FFFFFF"},
}

STAMP_SOURCE_OPTIONS: list[tuple[str, str]] = [
    ("custom", "Freehand / Custom Only"),
    ("strengths", "Entry/Target/Exit + Strengths DB"),
    ("leaks", "Stop + Leaks DB"),
]

DEFAULT_CHANNELS: list[dict] = [
    {
        "id": "ch_structure",
        "name": "Callout",
        "swatch": "blue",
        "visible": True,
        "stamp_source": "custom",
        "stamps": [],
    },
    {
        "id": "ch_execution",
        "name": "Execution",
        "swatch": "green",
        "visible": True,
        "stamp_source": "strengths",
        "stamps": [],
    },
    {
        "id": "ch_nuance",
        "name": "Nuance",
        "swatch": "amber",
        "visible": True,
        "stamp_source": "custom",
        "stamps": [],
    },
    {
        "id": "ch_risk",
        "name": "Risk & Leaks",
        "swatch": "red",
        "visible": True,
        "stamp_source": "leaks",
        "stamps": [],
    },
    {
        "id": "ch_neutral",
        "name": "Neutral",
        "swatch": "graphite",
        "visible": True,
        "stamp_source": "custom",
        "stamps": [],
    },
]

_LEGACY_GUESS_STAMPS = {
    "BOS Confirmed", "Fail to Rotate", "50% Trapped Shorts", "Fib Zone", "VP Box Edge", "Liquidity Sweep",
    "Stop-Limit Trigger", "Textbook Fill", "Target Hit", "Clean Trail", "Patient Wait",
    "Anticipated Entry", "Cut Winner Early", "Trap Clue", "Hesitation", "Playbook Tweak",
    "Stop Invalidation", "Chased Fill", "Moved Stop", "Impulse Entry", "Failure Point",
    "NY Open", "London Open", "Key Session High", "Key Session Low", "Note",
}


def _default_source_for_id(ch_id: str) -> str:
    if ch_id == "ch_execution":
        return "strengths"
    if ch_id == "ch_risk":
        return "leaks"
    return "custom"


def load_channels() -> list[dict]:
    raw = database.get_setting("annotation_channels_json", "")
    migrated_v2 = database.get_setting("annotation_channels_v2_cleaned", "0") == "1"

    if raw:
        try:
            parsed = json.loads(raw)
            if isinstance(parsed, list) and parsed:
                cleaned: list[dict] = []
                for ch in parsed:
                    if not isinstance(ch, dict) or not ch.get("id"):
                        continue
                    cid = str(ch["id"])
                    sw = ch.get("swatch", "blue")
                    if sw not in APPLE_SWATCHES:
                        sw = "blue"
                    name = str(ch.get("name") or "Channel").strip()
                    src = str(ch.get("stamp_source") or _default_source_for_id(cid))
                    if src not in ("custom", "strengths", "leaks"):
                        src = "custom"
                    stamps = ch.get("stamps") or []
                    if isinstance(stamps, str):
                        stamps = [s.strip() for s in stamps.split(",") if s.strip()]
                    stamps = [str(s).strip() for s in stamps if str(s).strip()]

                    if not migrated_v2:
                        if cid == "ch_structure" and name == "Structure & Context":
                            name = "Callout"
                        elif cid == "ch_execution" and name == "Trigger & Execution":
                            name = "Execution"
                        elif cid == "ch_nuance" and name == "Nuance & Caution":
                            name = "Nuance"
                        elif cid == "ch_neutral" and name == "Sequence & Neutral":
                            name = "Neutral"
                        stamps = [s for s in stamps if s not in _LEGACY_GUESS_STAMPS]

                    cleaned.append(
                        {
                            "id": cid,
                            "name": name,
                            "swatch": sw,
                            "visible": bool(ch.get("visible", True)),
                            "stamp_source": src,
                            "stamps": stamps,
                        }
                    )
                if cleaned:
                    if not migrated_v2:
                        save_channels(cleaned)
                        database.set_setting("annotation_channels_v2_cleaned", "1")
                    return cleaned
        except Exception:
            pass

    defaults = copy.deepcopy(DEFAULT_CHANNELS)
    if not migrated_v2:
        database.set_setting("annotation_channels_v2_cleaned", "1")
    return defaults


def save_channels(channels: list[dict]) -> None:
    database.set_setting("annotation_channels_json", json.dumps(channels, ensure_ascii=False))
    database.set_setting("annotation_channels_v2_cleaned", "1")


def get_swatch(swatch_key: str) -> dict[str, str]:
    return APPLE_SWATCHES.get(swatch_key, APPLE_SWATCHES["blue"])


def channel_lookup(channels: list[dict]) -> dict[str, dict]:
    return {ch["id"]: ch for ch in channels}


def channel_swatch_for(channel_id: str, channels: list[dict]) -> dict[str, str]:
    by_id = channel_lookup(channels)
    ch = by_id.get(channel_id)
    if ch:
        return get_swatch(ch.get("swatch", "blue"))
    return APPLE_SWATCHES["blue"]


def resolve_channel_stamps(
    channel: dict | None,
    trade_id: int | None = None,
    override_trade_tags: dict[str, list[str]] | None = None,
) -> list[tuple[str, bool]]:
    """
    Build the exact stamp list for a channel without random hardcoded filler.
    Returns [(label, is_logged_on_current_trade), ...].
    """
    if not channel:
        return []

    src = channel.get("stamp_source") or _default_source_for_id(channel.get("id", ""))
    custom_stamps = [str(s).strip() for s in (channel.get("stamps") or []) if str(s).strip()]

    result: list[tuple[str, bool]] = []
    seen: set[str] = set()

    def _add(label: str, highlighted: bool = False):
        key = label.strip().lower()
        if not key or key in seen:
            return
        seen.add(key)
        result.append((label.strip(), highlighted))

    if src == "strengths":
        for anchor in ("Entry", "Target", "Exit"):
            _add(anchor, False)

        trade_logged: list[str] = []
        if override_trade_tags is not None:
            trade_logged = [str(x).strip() for x in (override_trade_tags.get("Strength") or []) if str(x).strip()]
        elif trade_id:
            fn = getattr(database, "get_trade_tag_names", None)
            if callable(fn):
                trade_logged = fn(int(trade_id), "Strength")

        for t_name in trade_logged:
            _add(t_name, True)

        db_fn = getattr(database, "get_dataset_tags", None)
        if callable(db_fn):
            for row in db_fn("Strength"):
                _add(row["name"], False)

        for cs in custom_stamps:
            _add(cs, False)
        return result

    if src == "leaks":
        _add("Stop", False)

        trade_logged = []
        if override_trade_tags is not None:
            trade_logged = [str(x).strip() for x in (override_trade_tags.get("Mistake") or []) if str(x).strip()]
        elif trade_id:
            fn = getattr(database, "get_trade_tag_names", None)
            if callable(fn):
                trade_logged = fn(int(trade_id), "Mistake")

        for t_name in trade_logged:
            _add(t_name, True)

        db_fn = getattr(database, "get_dataset_tags", None)
        if callable(db_fn):
            for row in db_fn("Mistake"):
                _add(row["name"], False)

        for cs in custom_stamps:
            _add(cs, False)
        return result

    for cs in custom_stamps:
        _add(cs, False)
    return result


def get_playbook_checklist_texts(playbook_id: int | None) -> list[str]:
    """Fetch ordered Execution Checklist rule texts for any Playbook setup."""
    if not playbook_id:
        return []
    for fn_name in ("get_checklist_items", "get_playbook_checklist", "get_checklist_rules", "get_playbook_rules"):
        fn = getattr(database, fn_name, None)
        if callable(fn):
            try:
                rows = fn(int(playbook_id))
                if rows:
                    out: list[str] = []
                    for r in rows:
                        if isinstance(r, str):
                            txt = r.strip()
                        elif isinstance(r, dict):
                            txt = str(
                                r.get("text")
                                or r.get("rule_text")
                                or r.get("title")
                                or r.get("content")
                                or r.get("label")
                                or ""
                            ).strip()
                        else:
                            keys = r.keys() if hasattr(r, "keys") else []
                            txt = ""
                            for k in ("text", "rule_text", "title", "content", "label"):
                                if k in keys and r[k]:
                                    txt = str(r[k]).strip()
                                    break
                        if txt:
                            out.append(txt)
                    if out:
                        return out
            except Exception:
                pass

    try:
        with database.get_conn() as conn:
            tables = [
                r[0]
                for r in conn.execute(
                    "SELECT name FROM sqlite_master WHERE type='table' AND LOWER(name) LIKE '%check%'"
                ).fetchall()
            ]
            for tbl in tables:
                cols = [r[1] for r in conn.execute(f"PRAGMA table_info({tbl})").fetchall()]
                pb_col = next((c for c in cols if c in ("playbook_id", "setup_id")), None)
                txt_col = next(
                    (c for c in cols if c in ("text", "rule_text", "title", "content", "label", "item_text")),
                    None,
                )
                if not pb_col or not txt_col:
                    continue
                order_col = "sort_order ASC, id ASC" if "sort_order" in cols else "id ASC"
                rows = conn.execute(
                    f"SELECT {txt_col} FROM {tbl} WHERE {pb_col} = ? ORDER BY {order_col}",
                    (int(playbook_id),),
                ).fetchall()
                out = [str(r[0]).strip() for r in rows if r[0] and str(r[0]).strip()]
                if out:
                    return out
    except Exception:
        pass
    return []


def format_date_label(raw_dt: str, fmt_mode: str = "short_time") -> str:
    raw = (raw_dt or "").strip()
    if not raw:
        dt = datetime.now()
    else:
        dt = None
        for fmt in ("%Y-%m-%d %H:%M", "%Y-%m-%d %H:%M:%S", "%Y-%m-%d", "%d %b %Y %H:%M", "%d %b %Y"):
            try:
                dt = datetime.strptime(raw, fmt)
                break
            except ValueError:
                continue
        if dt is None:
            return raw

    if fmt_mode == "date_only":
        return dt.strftime("%d %b %y")
    if fmt_mode == "date_full":
        return dt.strftime("%d %b %Y")
    if fmt_mode == "ny_open":
        return dt.strftime("%d %b · NY Open")
    return dt.strftime("%d %b %Y · %H:%M")


def make_annotation(
    kind: str,
    channel_id: str,
    x1: float,
    y1: float,
    x2: float | None = None,
    y2: float | None = None,
    label: str = "",
    note: str = "",
    seq: int | None = None,
    date_fmt: str = "short_time",
) -> dict:
    return {
        "id": uuid.uuid4().hex[:10],
        "kind": kind,
        "channel_id": channel_id,
        "label": label,
        "note": note,
        "seq": seq,
        "x1": max(0.0, min(1.0, float(x1))),
        "y1": max(0.0, min(1.0, float(y1))),
        "x2": max(0.0, min(1.0, float(x1 if x2 is None else x2))),
        "y2": max(0.0, min(1.0, float(y1 if y2 is None else y2))),
        "date_fmt": date_fmt,
    }


def next_sequence_number(annotations: list[dict]) -> int:
    used = {int(a["seq"]) for a in annotations if a.get("seq") is not None and str(a.get("seq")).isdigit()}
    for n in range(1, 10):
        if n not in used:
            return n
    return (max(used) + 1) if used else 1


def _callout_box_rect(ann: dict, img_w: float, img_h: float, unit: float, fm: QFontMetricsF) -> QRectF:
    text = (ann.get("label") or "").strip() or "Type note..."
    seq = ann.get("seq")
    has_note = bool((ann.get("note") or "").strip())

    pad_x = 11.0 * unit
    pad_y = 6.0 * unit
    seq_w = (18.0 * unit + 6.0 * unit) if seq is not None else 0.0
    dot_w = (10.0 * unit) if has_note else 0.0
    tw = fm.horizontalAdvance(text)
    th = fm.height()
    bw = max(56.0 * unit, pad_x * 2 + seq_w + tw + dot_w)
    bh = th + pad_y * 2

    cx = float(ann.get("x2", 0.5)) * img_w
    cy = float(ann.get("y2", 0.5)) * img_h
    rx = max(4.0, min(img_w - bw - 4.0, cx - bw / 2.0))
    ry = max(4.0, min(img_h - bh - 4.0, cy - bh / 2.0))
    return QRectF(rx, ry, bw, bh)


def get_inline_edit_anchor(ann: dict, img_w: float, img_h: float) -> QPointF:
    unit = max(0.85, min(2.35, img_w / 1550.0))
    kind = ann.get("kind", "callout")
    x1, y1 = float(ann.get("x1", 0.5)) * img_w, float(ann.get("y1", 0.5)) * img_h
    x2, y2 = float(ann.get("x2", 0.5)) * img_w, float(ann.get("y2", 0.5)) * img_h

    if kind == "callout":
        return QPointF(x2, y2)
    if kind == "box":
        r = QRectF(QPointF(x1, y1), QPointF(x2, y2)).normalized()
        return QPointF(r.left() + min(r.width() / 2.0, 95.0 * unit), max(22.0 * unit, r.top() - 16.0 * unit))
    if kind == "arrow":
        return QPointF((x1 + x2) / 2.0, (y1 + y2) / 2.0 - 18.0 * unit)
    if kind == "hline":
        lx, rx = min(x1, x2), max(x1, x2)
        cx = (img_w * 0.78) if (rx - lx >= img_w * 0.90) else ((lx + rx) / 2.0)
        return QPointF(cx, max(20.0 * unit, y1 - 16.0 * unit))
    if kind == "pin":
        return QPointF(x1 + 90.0 * unit, y1)
    if kind == "date":
        return QPointF(x1, y1)
    return QPointF(x2, y2)


def draw_annotation_painter(
    painter: QPainter,
    ann: dict,
    img_w: float,
    img_h: float,
    channels: list[dict],
    selected: bool = False,
    hovered: bool = False,
    handle_radius_px: float = 0.0,
    hide_label_for_inline_edit: bool = False,
) -> dict[str, QRectF | QPointF]:
    """TradingView-inspired vector renderer (tapered callouts, clean levels, zero text-blocking dots)."""
    sw = channel_swatch_for(ann.get("channel_id", "ch_structure"), channels)
    accent = QColor(sw["hex"])
    soft = QColor(sw["soft"])
    pill_bg = QColor(18, 20, 26, 236)
    pill_tint = QColor(accent.red(), accent.green(), accent.blue(), 54)

    unit = max(0.85, min(2.35, img_w / 1550.0))
    kind = ann.get("kind", "callout")
    x1, y1 = float(ann.get("x1", 0.5)) * img_w, float(ann.get("y1", 0.5)) * img_h
    x2, y2 = float(ann.get("x2", x1 / max(1.0, img_w))) * img_w, float(ann.get("y2", y1 / max(1.0, img_h))) * img_h

    label = (ann.get("label") or "").strip()
    note = (ann.get("note") or "").strip()
    seq = ann.get("seq")
    has_note = bool(note)

    font = QFont()
    font.setPixelSize(max(11, int(round(13.0 * unit))))
    font.setWeight(QFont.Weight.DemiBold)
    fm = QFontMetricsF(font)

    meta: dict[str, QRectF | QPointF] = {
        "p1": QPointF(x1, y1),
        "p2": QPointF(x2, y2),
    }

    def _draw_pill(
        center_or_tl: QPointF,
        text: str,
        centered: bool = True,
        seq_num=None,
        draw_note_dot: bool = False,
        dim_placeholder: bool = False,
    ) -> QRectF:
        pad_x = 11.0 * unit
        pad_y = 6.0 * unit
        seq_w = (18.0 * unit + 6.0 * unit) if seq_num is not None else 0.0
        dot_w = (10.0 * unit) if draw_note_dot else 0.0
        tw = fm.horizontalAdvance(text) if text else 0.0
        th = fm.height()
        bw = max(36.0 * unit, pad_x * 2 + seq_w + tw + dot_w)
        bh = th + pad_y * 2

        if centered:
            rx = center_or_tl.x() - bw / 2.0
            ry = center_or_tl.y() - bh / 2.0
        else:
            rx = center_or_tl.x()
            ry = center_or_tl.y()

        rx = max(4.0, min(img_w - bw - 4.0, rx))
        ry = max(4.0, min(img_h - bh - 4.0, ry))
        rect = QRectF(rx, ry, bw, bh)
        rad = 7.0 * unit

        shadow_path = QPainterPath()
        shadow_path.addRoundedRect(rect.translated(0, 2.0 * unit), rad, rad)
        painter.fillPath(shadow_path, QColor(0, 0, 0, 125))

        path = QPainterPath()
        path.addRoundedRect(rect, rad, rad)
        painter.fillPath(path, pill_bg)
        painter.fillPath(path, pill_tint)

        border_col = QColor("#FFFFFF") if selected else (soft if hovered else QColor(accent.red(), accent.green(), accent.blue(), 220))
        border_w = (2.0 if selected else 1.35) * unit
        painter.setPen(QPen(border_col, border_w))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawPath(path)

        cur_x = rect.left() + pad_x
        if seq_num is not None:
            badge_d = 18.0 * unit
            badge_r = QRectF(cur_x, rect.center().y() - badge_d / 2.0, badge_d, badge_d)
            painter.setBrush(QBrush(accent))
            painter.setPen(Qt.PenStyle.NoPen)
            painter.drawEllipse(badge_r)

            s_font = QFont(font)
            s_font.setPixelSize(max(10, int(round(11.0 * unit))))
            s_font.setWeight(QFont.Weight.Bold)
            painter.setFont(s_font)
            painter.setPen(QColor("#0B0C10") if accent.lightness() > 165 else QColor("#FFFFFF"))
            painter.drawText(badge_r, Qt.AlignmentFlag.AlignCenter, str(seq_num))
            cur_x += badge_d + 6.0 * unit

        if text and not hide_label_for_inline_edit:
            painter.setFont(font)
            painter.setPen(QColor("#8E929D") if dim_placeholder else QColor("#F5F5F7"))
            text_rect = QRectF(cur_x, rect.top(), tw + 4.0, rect.height())
            painter.drawText(text_rect, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, text)

        if draw_note_dot:
            dot_r = 3.0 * unit
            dot_cx = rect.right() - pad_x + 2.0 * unit
            dot_cy = rect.center().y()
            painter.setBrush(QBrush(soft))
            painter.setPen(Qt.PenStyle.NoPen)
            painter.drawEllipse(QPointF(dot_cx, dot_cy), dot_r, dot_r)

        return rect

    def _draw_handle(pt: QPointF):
        if handle_radius_px <= 0:
            return
        painter.setBrush(QBrush(QColor("#141720")))
        painter.setPen(QPen(QColor("#FFFFFF"), max(1.4, 1.8 * unit)))
        painter.drawEllipse(pt, handle_radius_px, handle_radius_px)

    if kind == "callout":
        p1 = QPointF(x1, y1)
        box_rect = _callout_box_rect(ann, img_w, img_h, unit, fm)
        bc = box_rect.center()
        dx, dy = p1.x() - bc.x(), p1.y() - bc.y()
        dist = math.hypot(dx, dy)

        if dist > 8.0 * unit and not box_rect.contains(p1):
            ux, uy = dx / dist, dy / dist
            px, py = -uy, ux
            base_half = 5.5 * unit
            b_left = QPointF(bc.x() + px * base_half, bc.y() + py * base_half)
            b_right = QPointF(bc.x() - px * base_half, bc.y() - py * base_half)
            tail_poly = QPolygonF([b_left, b_right, p1])

            tail_fill = QColor(accent.red(), accent.green(), accent.blue(), 225)
            painter.setBrush(QBrush(tail_fill))
            painter.setPen(QPen(QColor("#FFFFFF") if selected else accent, 1.0 * unit))
            painter.drawPolygon(tail_poly)

        disp_txt = label if label else "Type note..."
        meta["pill"] = _draw_pill(
            bc,
            disp_txt,
            centered=True,
            seq_num=seq,
            draw_note_dot=has_note,
            dim_placeholder=(not bool(label)),
        )
        if selected:
            _draw_handle(p1)

    elif kind == "box":
        rect = QRectF(QPointF(x1, y1), QPointF(x2, y2)).normalized()
        fill_col = QColor(accent.red(), accent.green(), accent.blue(), 36 if not hovered else 52)
        border_col = QColor("#FFFFFF") if selected else QColor(accent.red(), accent.green(), accent.blue(), 220)
        path = QPainterPath()
        path.addRoundedRect(rect, 4.0 * unit, 4.0 * unit)
        painter.fillPath(path, fill_col)
        painter.setPen(QPen(border_col, (2.0 if selected else 1.4) * unit))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawPath(path)

        if (label or seq is not None) and not hide_label_for_inline_edit:
            meta["pill"] = _draw_pill(
                QPointF(rect.left() + 4.0 * unit, max(6.0, rect.top() - 28.0 * unit)),
                label,
                centered=False,
                seq_num=seq,
                draw_note_dot=has_note,
            )
        meta["body"] = rect
        if selected:
            for corner in (rect.topLeft(), rect.topRight(), rect.bottomLeft(), rect.bottomRight()):
                _draw_handle(corner)

    elif kind == "arrow":
        p1, p2 = QPointF(x1, y1), QPointF(x2, y2)
        pen_col = QColor("#FFFFFF") if selected else accent
        pen = QPen(pen_col, (2.4 if selected else 2.0) * unit, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
        painter.setPen(pen)
        painter.drawLine(p1, p2)

        dx, dy = p2.x() - p1.x(), p2.y() - p1.y()
        if math.hypot(dx, dy) > 4.0:
            angle = math.atan2(dy, dx)
            head_len = 13.0 * unit
            spread = math.radians(25.0)
            left_pt = QPointF(p2.x() - head_len * math.cos(angle - spread), p2.y() - head_len * math.sin(angle - spread))
            right_pt = QPointF(p2.x() - head_len * math.cos(angle + spread), p2.y() - head_len * math.sin(angle + spread))
            painter.setBrush(QBrush(pen_col))
            painter.setPen(Qt.PenStyle.NoPen)
            painter.drawPolygon(QPolygonF([p2, left_pt, right_pt]))

        if (label or seq is not None) and not hide_label_for_inline_edit:
            mid = QPointF((p1.x() + p2.x()) / 2.0, (p1.y() + p2.y()) / 2.0 - 18.0 * unit)
            meta["pill"] = _draw_pill(mid, label, centered=True, seq_num=seq, draw_note_dot=has_note)
        if selected:
            _draw_handle(p1)
            _draw_handle(p2)

    elif kind == "hline":
        y_px = y1
        lx, rx = min(x1, x2), max(x1, x2)
        is_full = (rx - lx) < 28.0 * unit or (rx - lx) >= img_w * 0.96
        if is_full:
            lx, rx = 0.0, img_w

        if hovered or selected:
            glow_pen = QPen(QColor(accent.red(), accent.green(), accent.blue(), 65), 6.0 * unit)
            painter.setPen(glow_pen)
            painter.drawLine(QPointF(lx, y_px), QPointF(rx, y_px))

        pen_col = QColor("#FFFFFF") if selected else accent
        painter.setPen(QPen(pen_col, (2.0 if selected else 1.5) * unit, Qt.PenStyle.SolidLine))
        painter.drawLine(QPointF(lx, y_px), QPointF(rx, y_px))

        if (label or seq is not None) and not hide_label_for_inline_edit:
            lbl_x = (img_w * 0.78) if is_full else ((lx + rx) / 2.0)
            lbl_y = max(20.0 * unit, y_px - 17.0 * unit)
            meta["pill"] = _draw_pill(QPointF(lbl_x, lbl_y), label, centered=True, seq_num=seq, draw_note_dot=has_note)

        if selected:
            if is_full:
                _draw_handle(QPointF(img_w * 0.5, y_px))
            else:
                _draw_handle(QPointF(lx, y_px))
                _draw_handle(QPointF(rx, y_px))

    elif kind == "pin":
        d = 28.0 * unit
        center = QPointF(x1, y1)
        r = QRectF(center.x() - d / 2.0, center.y() - d / 2.0, d, d)

        painter.setBrush(QBrush(QColor(0, 0, 0, 140)))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.drawEllipse(r.translated(0, 2.0 * unit))

        painter.setBrush(QBrush(accent))
        rim_col = QColor("#FFFFFF") if selected else QColor(255, 255, 255, 200)
        painter.setPen(QPen(rim_col, (2.4 if selected else 1.5) * unit))
        painter.drawEllipse(r)

        p_font = QFont(font)
        p_font.setPixelSize(max(12, int(round(14.5 * unit))))
        p_font.setWeight(QFont.Weight.Bold)
        painter.setFont(p_font)
        painter.setPen(QColor("#0B0C10") if accent.lightness() > 165 else QColor("#FFFFFF"))
        painter.drawText(r, Qt.AlignmentFlag.AlignCenter, str(seq) if seq is not None else "•")

        if label and not hide_label_for_inline_edit:
            meta["pill"] = _draw_pill(
                QPointF(r.right() + 6.0 * unit, r.center().y() - 13.0 * unit),
                label,
                centered=False,
                seq_num=None,
                draw_note_dot=has_note,
            )
        elif has_note:
            dot_r = 4.0 * unit
            painter.setBrush(QBrush(QColor("#FFFFFF")))
            painter.setPen(QPen(accent, 1.2 * unit))
            painter.drawEllipse(QPointF(r.right() - 2.0 * unit, r.top() + 2.0 * unit), dot_r, dot_r)
        meta["body"] = r

    elif kind == "date":
        date_txt = f"{label or format_date_label('', ann.get('date_fmt', 'short_time'))}"
        meta["pill"] = _draw_pill(QPointF(x1, y1), date_txt, centered=True, seq_num=seq, draw_note_dot=has_note)

    return meta


def annotation_bounding_rect(ann: dict, img_w: float, img_h: float) -> QRectF:
    unit = max(0.85, min(2.35, img_w / 1550.0))
    x1, y1 = float(ann.get("x1", 0.5)) * img_w, float(ann.get("y1", 0.5)) * img_h
    x2, y2 = float(ann.get("x2", 0.5)) * img_w, float(ann.get("y2", 0.5)) * img_h
    pad_x = 260.0 * unit
    pad_y = 75.0 * unit
    if ann.get("kind") == "hline":
        return QRectF(0.0, max(0.0, y1 - pad_y), img_w, pad_y * 2)
    r = QRectF(QPointF(x1, y1), QPointF(x2, y2)).normalized()
    return r.adjusted(-pad_x, -pad_y, pad_x, pad_y)


class VectorAnnotationItem(QGraphicsObject):
    """TradingView-smooth interactive vector QGraphicsObject."""

    selected_requested = Signal(str)
    double_clicked = Signal(str)
    changed = Signal(str, dict)

    def __init__(self, ann: dict, img_w: float, img_h: float, channels: list[dict], editable: bool = False):
        super().__init__()
        self._ann = copy.deepcopy(ann)
        self._img_w = max(1.0, float(img_w))
        self._img_h = max(1.0, float(img_h))
        self._channels = channels
        self._editable = editable
        self._is_selected = False
        self._hovered = False
        self._inline_editing = False
        self._drag_mode: str | None = None
        self._drag_start_scene = QPointF()
        self._drag_orig = (0.0, 0.0, 0.0, 0.0)
        self._drag_moved = False

        self.setAcceptHoverEvents(True)
        self.setZValue(20.0)
        self._sync_tooltip()

    def ann_id(self) -> str:
        return self._ann["id"]

    def ann_data(self) -> dict:
        return copy.deepcopy(self._ann)

    def set_channels(self, channels: list[dict]):
        self._channels = channels
        self._sync_tooltip()
        self.update()

    def set_editable(self, editable: bool):
        self._editable = editable
        self.setCursor(Qt.CursorShape.OpenHandCursor if editable else Qt.CursorShape.PointingHandCursor)
        self.update()

    def set_selected_state(self, is_sel: bool):
        if self._is_selected != is_sel:
            self._is_selected = is_sel
            self.setZValue(30.0 if is_sel else 20.0)
            self.update()

    def set_inline_editing(self, editing: bool):
        if self._inline_editing != editing:
            self._inline_editing = editing
            self.update()

    def update_ann(self, ann: dict):
        self.prepareGeometryChange()
        self._ann = copy.deepcopy(ann)
        self._sync_tooltip()
        self.update()

    def _sync_tooltip(self):
        ch_map = channel_lookup(self._channels)
        ch = ch_map.get(self._ann.get("channel_id", ""), {})
        ch_name = ch.get("name", "")
        lbl = (self._ann.get("label") or "").strip()
        note = (self._ann.get("note") or "").strip()
        seq = self._ann.get("seq")
        head = f"#{seq} · {lbl}" if (seq is not None and lbl) else (lbl or (f"#{seq}" if seq is not None else ch_name))
        lines = []
        if ch_name:
            lines.append(f"<span style='color:#9CA0AB;font-size:11px;'>{ch_name}</span>")
        if head:
            lines.append(f"<b>{head}</b>")
        if note:
            lines.append(f"<div style='margin-top:4px;color:#E5E5EA;'>{note}</div>")
        elif self._editable:
            lines.append("<span style='color:#7D818C;font-size:11px;'>Double-click to type directly on chart</span>")
        self.setToolTip("<br>".join(lines))

    def boundingRect(self) -> QRectF:
        return annotation_bounding_rect(self._ann, self._img_w, self._img_h)

    def _unit(self) -> float:
        return max(0.85, min(2.35, self._img_w / 1550.0))

    def _hit_part(self, pos: QPointF) -> str | None:
        u = self._unit()
        kind = self._ann.get("kind", "callout")
        p1 = QPointF(self._ann["x1"] * self._img_w, self._ann["y1"] * self._img_h)
        p2 = QPointF(self._ann["x2"] * self._img_w, self._ann["y2"] * self._img_h)
        hr = 15.0 * u

        if kind == "callout":
            font = QFont()
            font.setPixelSize(max(11, int(round(13.0 * u))))
            font.setWeight(QFont.Weight.DemiBold)
            box_r = _callout_box_rect(self._ann, self._img_w, self._img_h, u, QFontMetricsF(font))
            if math.hypot(pos.x() - p1.x(), pos.y() - p1.y()) <= hr:
                return "p1"
            if box_r.adjusted(-6 * u, -6 * u, 6 * u, 6 * u).contains(pos):
                return "p2"
            if self._dist_to_segment(pos, p1, box_r.center()) <= 12.0 * u:
                return "move"
            return None

        if kind == "box":
            rect = QRectF(p1, p2).normalized()
            if self._is_selected:
                if math.hypot(pos.x() - rect.left(), pos.y() - rect.top()) <= hr:
                    return "tl"
                if math.hypot(pos.x() - rect.right(), pos.y() - rect.top()) <= hr:
                    return "tr"
                if math.hypot(pos.x() - rect.left(), pos.y() - rect.bottom()) <= hr:
                    return "bl"
                if math.hypot(pos.x() - rect.right(), pos.y() - rect.bottom()) <= hr:
                    return "br"
            if rect.adjusted(-8 * u, -34 * u, 8 * u, 8 * u).contains(pos):
                return "move"
            return None

        if kind == "arrow":
            if self._is_selected:
                if math.hypot(pos.x() - p1.x(), pos.y() - p1.y()) <= hr:
                    return "p1"
                if math.hypot(pos.x() - p2.x(), pos.y() - p2.y()) <= hr:
                    return "p2"
            if self._dist_to_segment(pos, p1, p2) <= 14.0 * u:
                return "move"
            mid = QPointF((p1.x() + p2.x()) / 2.0, (p1.y() + p2.y()) / 2.0 - 18.0 * u)
            if self._ann.get("label") and QRectF(mid.x() - 110 * u, mid.y() - 22 * u, 220 * u, 44 * u).contains(pos):
                return "move"
            return None

        if kind == "hline":
            lx, rx = min(p1.x(), p2.x()), max(p1.x(), p2.x())
            is_full = (rx - lx) < 28.0 * u or (rx - lx) >= self._img_w * 0.96
            if not is_full and self._is_selected:
                if math.hypot(pos.x() - p1.x(), pos.y() - p1.y()) <= hr:
                    return "p1_x"
                if math.hypot(pos.x() - p2.x(), pos.y() - p1.y()) <= hr:
                    return "p2_x"
            if self._ann.get("label"):
                lbl_x = (self._img_w * 0.78) if is_full else ((lx + rx) / 2.0)
                lbl_r = QRectF(lbl_x - 120 * u, p1.y() - 36 * u, 240 * u, 36 * u)
                if lbl_r.contains(pos):
                    return "hline_y"
            if abs(pos.y() - p1.y()) <= 16.0 * u:
                if is_full or (lx - 12 * u <= pos.x() <= rx + 12 * u):
                    return "hline_y"
            return None

        if kind == "pin":
            if math.hypot(pos.x() - p1.x(), pos.y() - p1.y()) <= 24.0 * u:
                return "move"
            if self._ann.get("label") and QRectF(p1.x() + 10 * u, p1.y() - 20 * u, 220 * u, 40 * u).contains(pos):
                return "move"
            return None

        if kind == "date":
            return "move" if QRectF(p1.x() - 130 * u, p1.y() - 22 * u, 260 * u, 44 * u).contains(pos) else None

        return None

    @staticmethod
    def _dist_to_segment(p: QPointF, a: QPointF, b: QPointF) -> float:
        vx, vy = b.x() - a.x(), b.y() - a.y()
        wx, wy = p.x() - a.x(), p.y() - a.y()
        c1 = vx * wx + vy * wy
        if c1 <= 0:
            return math.hypot(p.x() - a.x(), p.y() - a.y())
        c2 = vx * vx + vy * vy
        if c2 <= c1:
            return math.hypot(p.x() - b.x(), p.y() - b.y())
        t = c1 / c2
        proj = QPointF(a.x() + t * vx, a.y() + t * vy)
        return math.hypot(p.x() - proj.x(), p.y() - proj.y())

    def contains(self, point: QPointF) -> bool:
        return self._hit_part(point) is not None

    def paint(self, painter: QPainter, option, widget=None):
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        hr = 5.2 * self._unit() if (self._is_selected and self._editable) else 0.0
        draw_annotation_painter(
            painter,
            self._ann,
            self._img_w,
            self._img_h,
            self._channels,
            selected=self._is_selected,
            hovered=self._hovered,
            handle_radius_px=hr,
            hide_label_for_inline_edit=self._inline_editing,
        )

    def hoverEnterEvent(self, event):
        self._hovered = True
        self.update()
        super().hoverEnterEvent(event)

    def hoverLeaveEvent(self, event):
        self._hovered = False
        self.update()
        super().hoverLeaveEvent(event)

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            hit = self._hit_part(event.pos())
            if hit is not None:
                self.selected_requested.emit(self._ann["id"])
                if self._editable:
                    self._drag_mode = hit
                    self._drag_start_scene = event.scenePos()
                    self._drag_orig = (self._ann["x1"], self._ann["y1"], self._ann["x2"], self._ann["y2"])
                    self._drag_moved = False
                    if hit == "hline_y":
                        self.setCursor(Qt.CursorShape.SizeVerCursor)
                    else:
                        self.setCursor(Qt.CursorShape.ClosedHandCursor)
                event.accept()
                return
        event.ignore()

    def mouseMoveEvent(self, event):
        if self._editable and self._drag_mode:
            dx = (event.scenePos().x() - self._drag_start_scene.x()) / self._img_w
            dy = (event.scenePos().y() - self._drag_start_scene.y()) / self._img_h
            if abs(dx) > 1e-4 or abs(dy) > 1e-4:
                self._drag_moved = True
            ox1, oy1, ox2, oy2 = self._drag_orig
            self.prepareGeometryChange()

            if self._drag_mode == "p1":
                self._ann["x1"] = max(0.0, min(1.0, ox1 + dx))
                self._ann["y1"] = max(0.0, min(1.0, oy1 + dy))
            elif self._drag_mode == "p2":
                self._ann["x2"] = max(0.0, min(1.0, ox2 + dx))
                self._ann["y2"] = max(0.0, min(1.0, oy2 + dy))
            elif self._drag_mode == "hline_y":
                ny = max(0.01, min(0.99, oy1 + dy))
                self._ann["y1"] = ny
                self._ann["y2"] = ny
            elif self._drag_mode == "p1_x":
                self._ann["x1"] = max(0.0, min(1.0, ox1 + dx))
                ny = max(0.01, min(0.99, oy1 + dy))
                self._ann["y1"] = ny
                self._ann["y2"] = ny
            elif self._drag_mode == "p2_x":
                self._ann["x2"] = max(0.0, min(1.0, ox2 + dx))
                ny = max(0.01, min(0.99, oy1 + dy))
                self._ann["y1"] = ny
                self._ann["y2"] = ny
            elif self._drag_mode in ("tl", "tr", "bl", "br"):
                lx, rx = min(ox1, ox2), max(ox1, ox2)
                ty, by = min(oy1, oy2), max(oy1, oy2)
                if "l" in self._drag_mode:
                    lx = max(0.0, min(1.0, lx + dx))
                if "r" in self._drag_mode:
                    rx = max(0.0, min(1.0, rx + dx))
                if "t" in self._drag_mode:
                    ty = max(0.0, min(1.0, ty + dy))
                if "b" in self._drag_mode:
                    by = max(0.0, min(1.0, by + dy))
                self._ann["x1"], self._ann["y1"] = lx, ty
                self._ann["x2"], self._ann["y2"] = rx, by
            else:
                self._ann["x1"] = max(0.0, min(1.0, ox1 + dx))
                self._ann["y1"] = max(0.0, min(1.0, oy1 + dy))
                self._ann["x2"] = max(0.0, min(1.0, ox2 + dx))
                self._ann["y2"] = max(0.0, min(1.0, oy2 + dy))

            self.update()
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        if self._editable and self._drag_mode:
            moved = self._drag_moved
            self._drag_mode = None
            self._drag_moved = False
            self.setCursor(Qt.CursorShape.OpenHandCursor)
            if moved:
                self.changed.emit(self._ann["id"], self.ann_data())
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def mouseDoubleClickEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.double_clicked.emit(self._ann["id"])
            event.accept()
            return
        super().mouseDoubleClickEvent(event)


class ChannelManagerDialog(QDialog):
    channels_updated = Signal(list)

    def __init__(self, channels: list[dict], parent=None):
        super().__init__(parent)
        self.setObjectName("ChannelManagerDialog")
        self.setWindowTitle("Semantic Annotation Channels")
        lay = QVBoxLayout(self)
        lay.addWidget(QLabel("Open Settings → Annotation Channels."))
