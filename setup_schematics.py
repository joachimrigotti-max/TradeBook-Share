from __future__ import annotations

import copy
import math
import re
import statistics
from PySide6.QtCore import QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QGuiApplication, QFont, QFontMetricsF, QLinearGradient, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (
    QButtonGroup,
    QComboBox,
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QSizePolicy,
    QSpinBox,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

COLOR_MAP: dict[str, tuple[QColor, QColor]] = {
    "gold": (QColor("#E5B84B"), QColor(229, 184, 75, 24)),
    "cyan": (QColor("#64D2FF"), QColor(100, 210, 255, 20)),
    "orange": (QColor("#FF9F0A"), QColor(255, 159, 10, 22)),
    "purple": (QColor("#BF5AF2"), QColor(191, 90, 242, 22)),
    "white": (QColor("#E5E7EB"), QColor(229, 231, 235, 18)),
    "green": (QColor("#089981"), QColor(8, 153, 129, 24)),
    "red": (QColor("#F23645"), QColor(242, 54, 69, 24)),
}

LEVEL_PRESETS: list[tuple[str, str, str]] = [
    ("BOS", "cyan", "dashed"),
    ("VWAP", "purple", "solid"),
    ("Key Level", "white", "solid"),
    ("50% Level", "gold", "dashed"),
    ("VAH / VAL", "gold", "dashed"),
    ("POC", "orange", "dashed"),
    ("PDH / PDL", "cyan", "dashed"),
]

MARKER_STYLES: dict[str, tuple[str, QColor, QColor, QColor]] = {
    "entry": ("ENTRY", QColor("#38BDF8"), QColor("#0E2A3F"), QColor("#BAE6FD")),
    "stop": ("STOP", QColor("#F23645"), QColor("#3F1417"), QColor("#FFC1BC")),
    "target": ("TARGET", QColor("#089981"), QColor("#0B2E28"), QColor("#A7F3D0")),
}

# TradingView-style bar density across normalized [0.05..0.93] width
DENSITY_PITCH_PX: dict[str, float] = {
    "dense": 9.5,
    "medium": 12.5,
    "coarse": 16.5,
}

DENSITY_MAX_BARS: dict[str, int] = {
    "dense": 220,
    "medium": 160,
    "coarse": 110,
}

DENSITY_PITCH: dict[str, float] = {
    "dense": 0.0046,
    "medium": 0.0068,
    "coarse": 0.0102,
}

VALID_MOVE_STYLES = ("regular", "overlap", "clean")
LEG_STYLE_SHORT = {"regular": "", "overlap": "50% Ov", "clean": "No PBs"}

HVR_VOL_THRESHOLD = 0.65

SEQUENCE_HELP_TEXT = (
    "Offline Sequence Grammar — separate steps with commas or 'then':\n\n"
    "• Moves:  down move, up move, drop, rally, flush, continuation\n• Move Styles (per leg!):  no pullbacks / clean / sharp,  50% overlap / choppy / grinding,  regular / small pullbacks\n"
    "• Structure:  BOS / break of structure, breakout, sweep low, sweep high, failed breakout, double top, double bottom\n"
    "• Pullbacks / Fibs:  50% retracement, 50-78.6% retracement, 61.8-78.6% pullback, 38.2% retest, shallow pullback, deep pullback\n"
    "• Ranges & Zones:  box / consolidation / range, FVG / gap / imbalance\n"
    "• Volume & Overlays:  high volume / HVR / volume spike, VWAP, 9 EMA / 20 EMA, PDH / PDL, POC\n\n"
    "Example:\n"
    "down move, 50% retracement then move up with BOS and high volume then 50-78.6% retracement, 9 EMA"
)


def _hash_unit(seed: int) -> float:
    v = math.sin(seed * 12.9898 + 78.233) * 43758.5453
    return v - math.floor(v)


def _baseline_vol(o: float, h: float, l: float, c: float, idx: int = 0) -> float:
    rng, body = max(0.002, abs(l - h)), abs(c - o)
    u = _hash_unit(idx * 17 + 3)
    tail = (u ** 2.4) * 0.24
    act = min(0.42, (rng * 6.2 + body * 5.0) ** 1.15)
    raw = 0.055 + act * (0.65 + 0.55 * _hash_unit(idx * 41 + 11)) + tail
    return round(max(0.05, min(0.62, raw)), 4)


def _hv_vol(o: float, h: float, l: float, c: float, idx: int = 0) -> float:
    rng = max(0.008, abs(l - h))
    raw = 0.84 + min(0.11, rng * 1.4) + _hash_unit(idx * 29 + 7) * 0.05
    return round(max(0.83, min(0.99, raw)), 4)


def classify_setup_direction(title: str, schematic: dict | None = None) -> str:
    if isinstance(schematic, dict) and schematic.get("direction") in ("Long", "Short"):
        return str(schematic["direction"])
    t = (title or "").lower()
    if any(k in t for k in ("bearish", "short ", "sell", "breakdown", "distribution")) and "short squeeze" not in t:
        return "Short"
    return "Long"


def classify_schematic_kind(title: str) -> str:
    t = (title or "").lower()
    if "squeeze" in t:
        return "short_squeeze_50"
    if "box" in t and "bear" in t:
        return "bearish_box_bos"
    if "box" in t:
        return "bullish_box_bos"
    if "bear" in t and ("61.8" in t or "78.6" in t):
        return "bearish_bos_618_786"
    if "bear" in t:
        return "bearish_bos_50"
    return "bullish_bos_fib"


def compute_adaptive_candle_count(span_norm: float, canvas_px: float, density: str = "dense") -> int:
    span = max(0.03, min(0.96, float(span_norm)))
    max_b = DENSITY_MAX_BARS.get(density, 220)
    if canvas_px > 120.0:
        pitch_px = DENSITY_PITCH_PX.get(density, 9.5)
        return max(16, min(max_b, int(round((span * canvas_px) / pitch_px))))
    pitch_n = DENSITY_PITCH.get(density, 0.0046)
    return max(24, min(max_b, int(round(span / pitch_n))))


def _simplify_path_pivots(pts: list[list[float]], eps: float = 0.026) -> list[list[float]]:
    if len(pts) <= 3:
        return pts
    def _pdist(p, a, b):
        dx, dy = b[0] - a[0], b[1] - a[1]
        if dx * dx + dy * dy < 1e-10:
            return math.hypot(p[0] - a[0], p[1] - a[1])
        t = max(0.0, min(1.0, ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / (dx * dx + dy * dy)))
        return math.hypot(p[0] - (a[0] + t * dx), p[1] - (a[1] + t * dy))
    def _rdp(arr):
        if len(arr) <= 2:
            return arr
        bi, bd = 0, -1.0
        for i in range(1, len(arr) - 1):
            d = _pdist(arr[i], arr[0], arr[-1])
            if d > bd:
                bd, bi = d, i
        if bd > eps:
            return _rdp(arr[: bi + 1])[:-1] + _rdp(arr[bi:])
        return [arr[0], arr[-1]]
    return _rdp(pts)


def _ensure_leg_arrays(sc: dict) -> int:
    n_legs = max(0, len(sc.get("path") or []) - 1)
    def_st = str(sc.get("move_style") or "regular")
    if def_st not in VALID_MOVE_STYLES:
        def_st = "regular"
    ls = [s if s in VALID_MOVE_STYLES else def_st for s in list(sc.get("leg_styles") or [])[:n_legs]]
    while len(ls) < n_legs:
        ls.append(def_st)
    ll = [str(x or "") for x in list(sc.get("leg_labels") or [])[:n_legs]]
    while len(ll) < n_legs:
        ll.append("")
    lh = [bool(x) for x in list(sc.get("leg_hv") or [])[:n_legs]]
    while len(lh) < n_legs:
        lh.append(False)
    sc["leg_styles"], sc["leg_labels"], sc["leg_hv"] = ls, ll, lh
    return n_legs


def _apply_hv_marks(candles: list[dict], hv_spans: list[list[float]] | None = None, hv_xs: list[float] | None = None) -> None:
    if not candles:
        return
    if hv_spans:
        for sp in hv_spans:
            if not isinstance(sp, (list, tuple)) or len(sp) < 2:
                continue
            xa, xb = min(float(sp[0]), float(sp[1])), max(float(sp[0]), float(sp[1]))
            seg = [ci for ci, c in enumerate(candles) if xa <= c["x"] <= xb]
            if seg:
                ranked = sorted(seg, key=lambda ci: abs(candles[ci]["c"] - candles[ci]["o"]), reverse=True)
                for ci in ranked[: max(2, min(6, len(ranked) // 6 or 2))]:
                    cd = candles[ci]
                    cd["hv"] = True
                    cd["vol"] = _hv_vol(cd["o"], cd["h"], cd["l"], cd["c"], ci)
    if hv_xs:
        for hx in hv_xs:
            bi = min(range(len(candles)), key=lambda i: abs(candles[i]["x"] - float(hx)))
            if abs(candles[bi]["x"] - float(hx)) <= 0.03:
                cd = candles[bi]
                cd["hv"] = True
                cd["vol"] = _hv_vol(cd["o"], cd["h"], cd["l"], cd["c"], bi)


def _build_leg_closes(y0: float, y1: float, n: int, style: str, seed_base: int) -> list[float]:
    dy, dist = y1 - y0, abs(y1 - y0)
    sign = 1.0 if dy >= 0 else -1.0
    closes = [y0] * (n + 1)
    closes[0], closes[n] = y0, y1

    if dist < 0.032 and n >= 4:
        shelf_amp = max(0.012, min(0.024, 0.011 + 0.00035 * n))
        cur = y0
        regime = 1.0 if _hash_unit(seed_base + 5) > 0.5 else -1.0
        run_left = 2 + int(_hash_unit(seed_base + 9) * 3)
        for k in range(1, n):
            t = k / float(n)
            env = math.sin(math.pi * t)
            if run_left <= 0:
                regime = -regime
                run_left = 1 + int(_hash_unit(seed_base + k * 47 + 3) * 4)
            run_left -= 1
            r = _hash_unit(seed_base + k * 61 + 11)
            nxt = (cur + regime * shelf_amp * (0.28 + 0.72 * (r ** 1.3)) * (0.45 + 0.55 * env)) * 0.78 + (y0 + dy * t) * 0.22
            cur = max(0.04, min(0.96, max(min(y0, y1) - shelf_amp * env, min(max(y0, y1) + shelf_amp * env, nxt))))
            closes[k] = cur
        return closes

    if style == "clean":
        ws = []
        for k in range(n):
            u, r, ro = (k + 0.5) / float(n), _hash_unit(seed_base + k * 31 + 1), _hash_unit(seed_base + k * 89 + 7)
            w = 0.55 + 0.65 * math.sin(math.pi * u) + 0.65 * (r ** 1.5)
            if n >= 6 and ro > 0.87: w *= 2.15
            elif n >= 8 and ro < 0.14: w *= 0.24
            ws.append(w)
        wsum, acc = sum(ws) or 1.0, 0.0
        for k in range(n):
            acc += ws[k] / wsum
            closes[k + 1] = max(0.04, min(0.96, y0 + dy * acc))
        closes[n] = y1
        return closes

    if style == "overlap":
        bar_amp = max(0.018, min(0.048, max(max(0.013, dist / n) * 2.5, dist * 0.16)))
        cur = y0
        for k in range(1, n):
            t = k / float(n)
            r, r2 = _hash_unit(seed_base + k * 41 + 7), _hash_unit(seed_base + k * 67 + 13)
            clust = 0.55 + 0.90 * abs(math.sin(k * 0.42 + seed_base * 0.01))
            if k % 2 == 1:
                delta = sign * bar_amp * clust * (0.55 + 0.80 * (r ** 1.2))
            else:
                prev_m = abs(closes[k - 1] - closes[k - 2]) if k >= 2 else bar_amp
                delta = -sign * max(bar_amp * 0.40, prev_m * (0.46 + 0.28 * r2))
            nxt = (cur + delta) * 0.72 + ((y0 + dy * t) + delta * 0.40) * 0.28
            env = math.sin(math.pi * t)
            cur = max(0.04, min(0.96, max(min(y0, y1) - 0.008 * env, min(max(y0, y1) + 0.008 * env, nxt))))
            closes[k] = cur
        return closes

    n_pbs = 0 if n < 9 else (1 if n < 19 else (2 if n < 36 else 3))
    sub_a: list[tuple[int, float]] = [(0, y0)]
    prog = 0.0
    for pi in range(n_pbs):
        slot = (pi + 0.14) / float(n_pbs + 0.58)
        pk_t = max(0.15, min(0.84, slot + 0.30 / float(n_pbs + 0.5) + (_hash_unit(seed_base + pi * 59 + 3) - 0.5) * 0.12))
        pb_t = (0.08 + 0.07 * _hash_unit(seed_base + pi * 83 + 11)) * (2.0 / float(n_pbs + 1))
        pk_i = max(sub_a[-1][0] + 3, min(n - 5, int(round(pk_t * n))))
        pb_i = max(pk_i + 2, min(n - 3, int(round((pk_t + pb_t) * n))))
        if pb_i >= n - 2: break
        next_p = min(0.89, prog + (1.0 - prog) * (0.42 + 0.22 * _hash_unit(seed_base + pi * 29)))
        pb_d = (next_p - prog) * (0.24 + 0.22 * _hash_unit(seed_base + pi * 97 + 17))
        sub_a.append((pk_i, y0 + dy * next_p))
        prog = max(prog + 0.03, next_p - pb_d)
        sub_a.append((pb_i, y0 + dy * prog))
    sub_a.append((n, y1))
    for si in range(len(sub_a) - 1):
        i0, sy0 = sub_a[si]
        i1, sy1 = sub_a[si + 1]
        slen, sdy = max(1, i1 - i0), sy1 - sy0
        ssign = 1.0 if sdy >= 0 else -1.0
        ws = []
        for k in range(slen):
            r = _hash_unit(seed_base + (i0 + k) * 37 + si * 13)
            clust = 0.45 + 0.95 * (0.5 + 0.5 * math.sin((i0 + k) * 0.55 + si * 1.7))
            w = (0.35 + 1.15 * (r ** 1.4)) * clust
            if slen >= 5 and _hash_unit(seed_base + (i0 + k) * 97 + si * 23) > 0.88:
                w *= 2.25
            ws.append(w)
        wsum, acc = sum(ws) or 1.0, 0.0
        for k in range(slen):
            acc += ws[k] / wsum
            base = sy0 + sdy * acc
            if 0 < k < slen - 1 and slen >= 4 and _hash_unit(seed_base + (i0 + k) * 71 + si * 19) > 0.74:
                base = closes[i0 + k] - ssign * max(0.006, abs(sdy / slen) * (0.45 + 0.75 * _hash_unit(seed_base + k * 17)))
            closes[i0 + k + 1] = max(0.04, min(0.96, base))
        closes[i0], closes[i1] = sy0, sy1
    return closes


def _generate_leg_candles(x0: float, y0: float, x1: float, y1: float, n_bars: int, style: str, seed_base: int) -> list[dict]:
    n = max(2, int(n_bars))
    step_x = (x1 - x0) / float(n)
    closes = _build_leg_closes(y0, y1, n, style, seed_base)
    out: list[dict] = []
    for k in range(n):
        xa, xb, o, c = x0 + k * step_x, x0 + (k + 1) * step_x, closes[k], closes[k + 1]
        body, ru, rd = abs(c - o), _hash_unit(seed_base + k * 29 + 3), _hash_unit(seed_base + k * 53 + 7)
        if style == "clean":
            wk = max(0.0025, min(0.013, body * 0.28 + 0.0022))
            uw, dw = wk * (0.12 + (1.55 if ru > 0.88 else 0.72) * ru), wk * (0.12 + (1.55 if rd > 0.88 else 0.72) * rd)
        elif style == "overlap":
            wk = max(0.006, min(0.028, body * 0.68 + 0.007))
            uw, dw = wk * (0.20 + (1.95 if ru > 0.80 else 0.85) * ru), wk * (0.20 + (1.95 if rd > 0.80 else 0.85) * rd)
        else:
            wk = max(0.004, min(0.024, body * 0.56 + 0.005))
            uw, dw = wk * (0.14 + (2.15 if ru > 0.86 else 0.78) * ru), wk * (0.14 + (2.15 if rd > 0.86 else 0.78) * rd)
        h, l = max(0.03, min(o, c) - uw), min(0.97, max(o, c) + dw)
        out.append({"x": round((xa + xb) * 0.5, 5), "o": round(o, 4), "h": round(h, 4), "l": round(l, 4), "c": round(c, 4), "vol": _baseline_vol(o, h, l, c, seed_base + k), "hv": False})
    return out


def swing_points_to_candles(points: list[list[float]], target_count: int = 0, density: str = "dense", hv_indices: set[int] | None = None, canvas_px: float = 0.0, move_style: str = "regular", leg_styles: list[str] | None = None) -> list[dict]:
    if len(points) < 2: return []
    raw_pts = [(max(0.02, min(0.98, float(p[0]))), max(0.04, min(0.96, float(p[1])))) for p in points]
    if raw_pts[-1][0] < raw_pts[0][0]: raw_pts.reverse()
    pts: list[tuple[float, float]] = [raw_pts[0]]
    for px, py in raw_pts[1:]:
        if px > pts[-1][0] + 0.0008: pts.append((px, py))
        else: pts[-1] = (pts[-1][0], py)
    if len(pts) < 2: return []
    if len(pts) > 12 and not leg_styles:
        pts = [(p[0], p[1]) for p in _simplify_path_pivots([[a, b] for a, b in pts], eps=0.024)]
    span = max(0.03, pts[-1][0] - pts[0][0])
    total_n = max(14, min(280, int(target_count))) if target_count > 0 else compute_adaptive_candle_count(span, canvas_px, density)
    n_segs = len(pts) - 1
    seg_spans = [max(0.005, pts[i + 1][0] - pts[i][0]) for i in range(n_segs)]
    sum_s = sum(seg_spans) or 1.0
    seg_counts = [max(2, int(round(total_n * (s / sum_s)))) for s in seg_spans]
    diff = total_n - sum(seg_counts)
    while diff != 0:
        ib = max(range(n_segs), key=lambda i: seg_counts[i] if diff < 0 else seg_spans[i])
        if diff < 0 and seg_counts[ib] <= 2: break
        seg_counts[ib] += 1 if diff > 0 else -1
        diff += -1 if diff > 0 else 1
    def_st = move_style if move_style in VALID_MOVE_STYLES else "regular"
    out: list[dict] = []
    for i in range(n_segs):
        st = leg_styles[i] if (leg_styles and i < len(leg_styles) and leg_styles[i] in VALID_MOVE_STYLES) else def_st
        seg_c = _generate_leg_candles(pts[i][0], pts[i][1], pts[i + 1][0], pts[i + 1][1], seg_counts[i], st, seed_base=(i + 1) * 1009)
        if out and seg_c:
            seg_c[0]["o"] = out[-1]["c"]
            seg_c[0]["h"], seg_c[0]["l"] = min(seg_c[0]["h"], seg_c[0]["o"], seg_c[0]["c"]), max(seg_c[0]["l"], seg_c[0]["o"], seg_c[0]["c"])
        out.extend(seg_c)
    if out:
        scores = [abs(c["l"] - c["h"]) * 0.55 + abs(c["c"] - c["o"]) * 0.95 for c in out]
        s_max = max(scores) or 0.02
        hv_set = set(hv_indices or ())
        for idx, cd in enumerate(out):
            if idx in hv_set:
                cd["hv"], cd["vol"] = True, _hv_vol(cd["o"], cd["h"], cd["l"], cd["c"], idx)
            else:
                rel = min(1.0, scores[idx] / s_max)
                u = _hash_unit(idx * 37 + 13)
                v = 0.075 + 0.42 * (rel ** 0.92) * (0.58 + 0.68 * u) + (0.15 if u > 0.89 else 0.0)
                cd["vol"] = round(max(0.05, min(0.62, v)), 4)
    return out


def _tpl(
    direction: str,
    pivots: list[list[float]],
    leg_styles: list[str],
    hv_spans: list[list[float]] | None = None,
    bos_snap: tuple[float, float, float, str] | None = None,
    fib_zone_snap: tuple[float, float, float, float, float, float, str] | None = None,
    fib_lvl_snap: tuple[float, float, float, float, float, str] | None = None,
    box_snap: tuple[float, float, float, str] | None = None,
    breakout_snap: tuple[float, float, float, str] | None = None,
) -> dict:
    n_legs = max(0, len(pivots) - 1)
    eff_styles = ["regular"] * n_legs
    candles = swing_points_to_candles(
        pivots, target_count=0, density="dense", canvas_px=1650.0,
        move_style="regular", leg_styles=eff_styles,
    )
    _apply_hv_marks(candles, hv_spans=hv_spans)
    levels: list[dict] = []
    zones: list[dict] = []

    if bos_snap is not None and candles:
        wx1, wx2, ext_x2, lbl = bos_snap
        wcs = [c for c in candles if wx1 <= c["x"] <= wx2]
        if wcs:
            ext_c = min(wcs, key=lambda c: c["h"]) if direction == "Long" else max(wcs, key=lambda c: c["l"])
            y_bos = round(ext_c["h"] if direction == "Long" else ext_c["l"], 4)
            levels.append({"x1": round(ext_c["x"], 4), "x2": ext_x2, "y": y_bos, "label": lbl, "color": "cyan", "style": "dashed"})

    if box_snap is not None and candles:
        bx1, bx2, ext_x2, bos_lbl = box_snap
        bcs = [c for c in candles if bx1 <= c["x"] <= bx2]
        if bcs:
            b_top, b_bot = round(min(c["h"] for c in bcs), 4), round(max(c["l"] for c in bcs), 4)
            zones.append({"x1": bx1, "y1": b_top, "x2": bx2, "y2": b_bot, "label": "BOX", "color": "cyan"})
            levels.append({"x1": bx1, "x2": ext_x2, "y": b_top if direction == "Long" else b_bot, "label": bos_lbl, "color": "gold", "style": "dashed"})

    if fib_zone_snap is not None and candles:
        ix1, ix2, zx1, zx2, lo_f, hi_f, zlbl = fib_zone_snap
        ics = [c for c in candles if ix1 <= c["x"] <= ix2]
        if ics:
            ih, il = min(c["h"] for c in ics), max(c["l"] for c in ics)
            rng = il - ih
            y1, y2 = (ih + rng * lo_f, ih + rng * hi_f) if direction == "Long" else (il - rng * hi_f, il - rng * lo_f)
            zones.append({"x1": zx1, "y1": round(min(y1, y2), 4), "x2": zx2, "y2": round(max(y1, y2), 4), "label": zlbl, "color": "gold"})

    if fib_lvl_snap is not None and candles:
        ix1, ix2, lx1, lx2, frac, llbl = fib_lvl_snap
        ics = [c for c in candles if ix1 <= c["x"] <= ix2]
        if ics:
            ih, il = min(c["h"] for c in ics), max(c["l"] for c in ics)
            rng = il - ih
            yf = round((ih + rng * frac) if direction == "Long" else (il - rng * frac), 4)
            levels.append({"x1": lx1, "x2": lx2, "y": yf, "label": llbl, "color": "gold", "style": "dashed"})

    if breakout_snap is not None and candles:
        bx1, bx2, ext_x2, blbl = breakout_snap
        bcs = [c for c in candles if bx1 <= c["x"] <= bx2]
        if bcs:
            ext_c = min(bcs, key=lambda c: c["h"]) if direction == "Long" else max(bcs, key=lambda c: c["l"])
            yb = round(ext_c["h"] if direction == "Long" else ext_c["l"], 4)
            levels.append({"x1": round(ext_c["x"], 4), "x2": ext_x2, "y": yb, "label": blbl, "color": "white", "style": "dashed"})

    return {
        "direction": direction,
        "density": "dense",
        "move_style": "regular",
        "leg_styles": eff_styles,
        "leg_labels": [""] * n_legs,
        "leg_hv": [False] * n_legs,
        "path": copy.deepcopy(pivots),
        "hv_xs": [],
        "hv_spans": copy.deepcopy(hv_spans or []),
        "manual_candles": False,
        "candles": candles,
        "levels": levels,
        "zones": zones,
        "markers": [],
        "emas": [],
    }


SCHEMATIC_TEMPLATES: dict[str, dict] = {
    "Bullish BOS 50–78.6%": _tpl(
        "Long",
        [[0.04, 0.30], [0.16, 0.66], [0.27, 0.46], [0.39, 0.80], [0.56, 0.20], [0.74, 0.59], [0.92, 0.14]],
        ["overlap", "regular", "regular", "clean", "overlap", "regular"],
        bos_snap=(0.21, 0.33, 0.64, "BOS"),
        fib_zone_snap=(0.38, 0.58, 0.56, 0.83, 0.50, 0.786, "50–78.6%"),
    ),
    "Bullish Box BOS": _tpl(
        "Long",
        [[0.04, 0.72], [0.13, 0.50], [0.23, 0.71], [0.33, 0.50], [0.43, 0.72], [0.59, 0.26], [0.74, 0.465], [0.92, 0.14]],
        ["regular", "overlap", "overlap", "overlap", "clean", "overlap", "regular"],
        box_snap=(0.11, 0.41, 0.82, "BOS · Box High"),
    ),
    "50% Short Squeeze": _tpl(
        "Long",
        [[0.04, 0.48], [0.15, 0.75], [0.25, 0.53], [0.36, 0.81], [0.53, 0.28], [0.65, 0.48], [0.75, 0.44], [0.92, 0.12]],
        ["overlap", "regular", "regular", "clean", "overlap", "overlap", "clean"],
        bos_snap=(0.20, 0.30, 0.62, "BOS"),
        fib_lvl_snap=(0.35, 0.55, 0.53, 0.82, 0.50, "50% Hold"),
        breakout_snap=(0.48, 0.57, 0.86, "Breakout High"),
    ),
    "Bearish BOS 61.8–78.6%": _tpl(
        "Short",
        [[0.04, 0.70], [0.16, 0.34], [0.27, 0.54], [0.39, 0.20], [0.56, 0.80], [0.74, 0.38], [0.92, 0.86]],
        ["overlap", "regular", "regular", "clean", "overlap", "regular"],
        bos_snap=(0.21, 0.33, 0.64, "BOS"),
        fib_zone_snap=(0.38, 0.58, 0.56, 0.83, 0.618, 0.786, "61.8–78.6%"),
    ),
    "Bearish BOS 50%": _tpl(
        "Short",
        [[0.04, 0.68], [0.16, 0.34], [0.27, 0.54], [0.39, 0.19], [0.56, 0.79], [0.73, 0.53], [0.92, 0.86]],
        ["overlap", "regular", "regular", "clean", "overlap", "regular"],
        bos_snap=(0.21, 0.33, 0.64, "BOS"),
        fib_lvl_snap=(0.38, 0.58, 0.56, 0.82, 0.50, "50% Level"),
    ),
    "Bearish Box BOS": _tpl(
        "Short",
        [[0.04, 0.28], [0.13, 0.50], [0.23, 0.29], [0.33, 0.50], [0.43, 0.28], [0.59, 0.74], [0.74, 0.595], [0.92, 0.86]],
        ["regular", "overlap", "overlap", "overlap", "clean", "overlap", "regular"],
        box_snap=(0.11, 0.41, 0.82, "BOS · Box Low"),
    ),
}


_KIND_TO_TEMPLATE = {
    "bullish_bos_fib": "Bullish BOS 50–78.6%",
    "bullish_box_bos": "Bullish Box BOS",
    "short_squeeze_50": "50% Short Squeeze",
    "bearish_bos_618_786": "Bearish BOS 61.8–78.6%",
    "bearish_bos_50": "Bearish BOS 50%",
    "bearish_box_bos": "Bearish Box BOS",
}


def default_schematic_for_title(title: str) -> dict:
    return copy.deepcopy(
        SCHEMATIC_TEMPLATES.get(
            _KIND_TO_TEMPLATE.get(classify_schematic_kind(title), "Bullish BOS 50–78.6%")
        )
    )


def normalize_schematic(raw: dict | None, title: str = "") -> dict:
    if not isinstance(raw, dict):
        return default_schematic_for_title(title)
    direction = raw.get("direction") if raw.get("direction") in ("Long", "Short") else classify_setup_direction(title)
    density = str(raw.get("density") or "dense")
    if density not in DENSITY_PITCH_PX:
        density = "dense"
    path = [[max(0.02, min(0.98, float(p[0]))), max(0.04, min(0.96, float(p[1])))] for p in (raw.get("path") or []) if isinstance(p, (list, tuple)) and len(p) >= 2]
    hv_xs = [max(0.02, min(0.98, float(x))) for x in (raw.get("hv_xs") or []) if isinstance(x, (int, float))]
    hv_spans = [[max(0.02, min(0.98, float(s[0]))), max(0.02, min(0.98, float(s[1])))] for s in (raw.get("hv_spans") or []) if isinstance(s, (list, tuple)) and len(s) >= 2]
    manual_candles = bool(raw.get("manual_candles", False))

    candles = []
    for idx, c in enumerate(raw.get("candles") or []):
        if isinstance(c, dict) and all(k in c for k in ("x", "o", "h", "l", "c")):
            o, cl = max(0.04, min(0.96, float(c["o"]))), max(0.04, min(0.96, float(c["c"])))
            h, l = max(0.03, min(min(o, cl), float(c["h"]))), min(0.97, max(max(o, cl), float(c["l"])))
            is_hv = bool(c.get("hv", False))
            vol = round(max(0.08, min(1.0, float(c["vol"]))), 4) if c.get("vol") is not None else (_hv_vol(o, h, l, cl, idx) if is_hv else _baseline_vol(o, h, l, cl, idx))
            candles.append({"x": max(0.02, min(0.98, float(c["x"]))), "o": o, "h": h, "l": l, "c": cl, "vol": vol, "hv": is_hv})
    if not candles and raw.get("points"):
        path = [[max(0.02, min(0.98, float(p[0]))), max(0.04, min(0.96, float(p[1])))] for p in raw["points"] if isinstance(p, (list, tuple)) and len(p) >= 2]
        candles = swing_points_to_candles(path, target_count=0, density=density, canvas_px=1500.0)
    if not path and len(candles) >= 2 and not manual_candles:
        ordered = sorted(candles, key=lambda c: c["x"])
        raw_p = [[ordered[0]["x"], ordered[0]["o"]]] + [[c["x"], c["c"]] for c in ordered]
        path = _simplify_path_pivots(raw_p, eps=0.028)
        if not hv_xs:
            hv_xs = [c["x"] for c in ordered if c.get("hv")]

    levels = []
    for lv in (raw.get("levels") or []):
        if isinstance(lv, dict) and "y" in lv:
            x1, x2 = sorted((max(0.0, min(1.0, float(lv.get("x1", 0.1)))), max(0.0, min(1.0, float(lv.get("x2", 0.9))))))
            levels.append({"x1": x1, "x2": max(x1 + 0.04, x2), "y": max(0.04, min(0.96, float(lv.get("y", 0.5)))), "label": str(lv.get("label") or ""), "color": str(lv.get("color") or "gold"), "style": str(lv.get("style") or "dashed")})
    zones = []
    for zn in (raw.get("zones") or []):
        if isinstance(zn, dict) and "y1" in zn and "y2" in zn:
            x1, x2 = sorted((float(zn.get("x1", 0.2)), float(zn.get("x2", 0.8))))
            y1, y2 = sorted((float(zn.get("y1", 0.4)), float(zn.get("y2", 0.6))))
            zones.append({"x1": max(0.0, min(1.0, x1)), "y1": max(0.04, min(0.96, y1)), "x2": max(0.0, min(1.0, x2)), "y2": max(0.04, min(0.96, y2)), "label": str(zn.get("label") or ""), "color": str(zn.get("color") or "gold")})
    markers = [{"kind": str(m["kind"]), "x": max(0.02, min(0.98, float(m.get("x", 0.5)))), "y": max(0.05, min(0.95, float(m.get("y", 0.5)))), "lx": max(0.04, min(0.94, float(m.get("lx", 0.75)))), "ly": max(0.06, min(0.94, float(m.get("ly", 0.5)))), "label": str(m.get("label") or "")} for m in (raw.get("markers") or []) if isinstance(m, dict) and m.get("kind") in MARKER_STYLES]
    emas = [{"period": max(2, min(100, int(e.get("period", 9)))), "label": str(e.get("label") or f"{e.get('period', 9)} EMA"), "color": str(e.get("color") or "orange")} for e in (raw.get("emas") or []) if isinstance(e, dict)]
    move_style = str(raw.get("move_style") or "regular")
    if move_style not in VALID_MOVE_STYLES:
        move_style = "regular"
    leg_styles = [str(s) if str(s) in VALID_MOVE_STYLES else move_style for s in (raw.get("leg_styles") or [])]
    n_legs = max(0, len(path) - 1)
    leg_labels = [str(x or "") for x in (raw.get("leg_labels") or [])[:n_legs]]
    while len(leg_labels) < n_legs: leg_labels.append("")
    leg_hv = [bool(x) for x in (raw.get("leg_hv") or [])[:n_legs]]
    while len(leg_hv) < n_legs: leg_hv.append(False)
    return {"direction": direction, "density": density, "move_style": move_style, "leg_styles": leg_styles, "leg_labels": leg_labels, "leg_hv": leg_hv, "path": path, "hv_xs": hv_xs, "hv_spans": hv_spans, "manual_candles": manual_candles, "candles": candles, "levels": levels, "zones": zones, "markers": markers, "emas": emas}


def adapt_schematic_candles(sc: dict, canvas_px: float, density: str | None = None, force: bool = False, move_style: str | None = None) -> bool:
    if canvas_px <= 120.0 or (sc.get("manual_candles") and not force):
        return False
    path = sc.get("path") or []
    if len(path) < 2:
        return False
    dens = density or str(sc.get("density") or "dense")
    if dens not in DENSITY_PITCH_PX:
        dens = "dense"
    sc["density"] = dens
    old_def = str(sc.get("move_style") or "regular")
    mst = move_style or old_def
    if mst not in VALID_MOVE_STYLES:
        mst = "regular"
    sc["move_style"] = mst
    n_legs = _ensure_leg_arrays(sc)
    if move_style is not None:
        sc["leg_styles"] = [mst if s == old_def else s for s in sc["leg_styles"]]
    xs = [float(p[0]) for p in path]
    want_n = compute_adaptive_candle_count(max(0.03, max(xs) - min(xs)), canvas_px, dens)
    cur = sc.get("candles") or []
    if not force and cur and abs(len(cur) - want_n) <= max(4, int(want_n * 0.05)):
        return False
    candles = swing_points_to_candles(
        path, target_count=want_n, density=dens, canvas_px=canvas_px,
        move_style=mst, leg_styles=sc["leg_styles"],
    )
    leg_hv_spans = [[path[i][0], path[i + 1][0]] for i in range(n_legs) if sc["leg_hv"][i]]
    all_spans = list(sc.get("hv_spans") or []) + leg_hv_spans
    _apply_hv_marks(candles, hv_spans=all_spans, hv_xs=sc.get("hv_xs"))
    sc["candles"] = candles
    if force:
        sc["manual_candles"] = False
    return True


def _compute_panes(rect: QRectF) -> tuple[QRectF, QRectF, bool]:
    compact = rect.width() < 520.0
    outer = rect.adjusted(16.0, 22.0, -18.0, -10.0) if compact else rect.adjusted(26.0, 38.0, -76.0, -16.0)
    gap = 6.0 if compact else 10.0
    vol_h = max(24.0 if compact else 56.0, outer.height() * (0.20 if compact else 0.21))
    price_h = max(60.0, outer.height() - vol_h - gap)
    price_rect = QRectF(outer.left(), outer.top(), outer.width(), price_h)
    vol_rect = QRectF(outer.left(), price_rect.bottom() + gap, outer.width(), max(16.0, outer.bottom() - (price_rect.bottom() + gap)))
    return price_rect, vol_rect, compact


def _aggregate_compact_candles(candles: list[dict], price_rect: QRectF) -> list[dict]:
    if len(candles) < 80:
        return candles
    xs = sorted(float(c["x"]) for c in candles)
    diffs = [xs[i + 1] - xs[i] for i in range(len(xs) - 1) if xs[i + 1] - xs[i] > 1e-4]
    if not diffs:
        return candles
    dx_px = statistics.median(diffs) * price_rect.width()
    if dx_px >= 2.6:
        return candles
    stride = max(2, int(math.ceil(3.0 / max(0.3, dx_px))))
    out: list[dict] = []
    for i in range(0, len(candles), stride):
        grp = candles[i : i + stride]
        out.append({
            "x": sum(float(c["x"]) for c in grp) / len(grp),
            "o": float(grp[0]["o"]),
            "h": min(float(c["h"]) for c in grp),
            "l": max(float(c["l"]) for c in grp),
            "c": float(grp[-1]["c"]),
            "vol": max(float(c.get("vol", 0.25)) for c in grp),
            "hv": any(bool(c.get("hv", False)) for c in grp),
        })
    return out


def _candle_body_width(candles: list[dict], price_rect: QRectF, compact: bool) -> float:
    if len(candles) >= 2:
        xs = sorted(float(c["x"]) for c in candles)
        diffs = [xs[i + 1] - xs[i] for i in range(len(xs) - 1) if xs[i + 1] - xs[i] > 1e-4]
        if diffs:
            dx_px = statistics.median(diffs) * price_rect.width()
            hair_gap = 1.5 if not compact else 0.8
            max_bw = 14.0 if compact else 28.0
            return max(2.0 if compact else 2.6, min(max_bw, dx_px - hair_gap))
    return 3.0 if compact else 4.0


def _pill_rect_for_marker(inner: QRectF, mk: dict, compact: bool, font: QFont) -> tuple[QRectF, str]:
    pref = MARKER_STYLES[mk["kind"]][0]
    custom = (mk.get("label") or "").strip()
    text = pref if compact else (f"{pref} · {custom}" if custom else pref)
    tw = QFontMetricsF(font).horizontalAdvance(text) + (14.0 if compact else 24.0)
    th = 18.0 if compact else 28.0
    cx, cy = inner.left() + mk["lx"] * inner.width(), inner.top() + mk["ly"] * inner.height()
    left = max(inner.left() + 4.0, min(inner.right() + (26.0 if compact else 60.0) - tw, cx - tw * 0.5))
    top = max(inner.top() + 4.0, min(inner.bottom() - th, cy - th * 0.5))
    return QRectF(left, top, tw, th), text


def paint_schematic(
    p: QPainter,
    rect: QRectF,
    schematic: dict,
    rounded_top_only: bool = True,
    radius: float = 15.0,
    interactive_handles: bool = False,
    selected: tuple[str, int] | None = None,
    preview_zone: tuple[float, float, float, float, str] | None = None,
    preview_candle: dict | None = None,
    preview_path_candles: list[dict] | None = None,
    sketch_points: list[list[float]] | None = None,
    show_waves: bool = False,
) -> QRectF:
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    if rounded_top_only:
        x, y, w, h = rect.x(), rect.y(), rect.width(), rect.height()
        r = min(radius, w / 2.0, h / 2.0)
        clip = QPainterPath()
        clip.moveTo(x, y + h)
        clip.lineTo(x, y + r)
        clip.quadTo(x, y, x + r, y)
        clip.lineTo(x + w - r, y)
        clip.quadTo(x + w, y, x + w, y + r)
        clip.lineTo(x + w, y + h)
        clip.closeSubpath()
    else:
        clip = QPainterPath()
        clip.addRoundedRect(rect.adjusted(0.5, 0.5, -0.5, -0.5), radius, radius)

    p.save()
    p.setClipPath(clip)
    grad = QLinearGradient(0.0, 0.0, 0.0, rect.height())
    grad.setColorAt(0.0, QColor("#121417"))
    grad.setColorAt(1.0, QColor("#0E1013"))
    p.fillRect(rect, grad)

    inner, vol_rect, compact = _compute_panes(rect)

    # Subtle TradingView-like grid
    p.setPen(QPen(QColor(255, 255, 255, 6 if interactive_handles else 4), 1.0))
    sx = max(48.0, rect.width() / 12.0)
    sy = max(32.0, inner.height() / 5.0)
    gx = sx
    while gx < rect.width():
        p.drawLine(QPointF(gx, 0.0), QPointF(gx, rect.height()))
        gx += sx
    gy = inner.top() + sy
    while gy < inner.bottom():
        p.drawLine(QPointF(0.0, gy), QPointF(rect.width(), gy))
        gy += sy

    # Price / Volume pane divider
    sep_y = (inner.bottom() + vol_rect.top()) * 0.5
    p.setPen(QPen(QColor(255, 255, 255, 22), 1.0))
    p.drawLine(QPointF(0.0, sep_y), QPointF(rect.width(), sep_y))

    # High-Volume reference line in Volume pane
    thresh_y = vol_rect.bottom() - HVR_VOL_THRESHOLD * vol_rect.height()
    tpen = QPen(QColor(245, 184, 65, 42 if interactive_handles else 28), 1.0, Qt.PenStyle.DashLine)
    tpen.setDashPattern([4.0, 4.0])
    p.setPen(tpen)
    p.drawLine(QPointF(vol_rect.left(), thresh_y), QPointF(vol_rect.right(), thresh_y))

    if not compact:
        vf = QFont()
        vf.setPointSize(9)
        vf.setBold(True)
        p.setFont(vf)
        p.setPen(QColor(255, 255, 255, 68))
        p.drawText(QRectF(14.0, vol_rect.top() + 1.0, 60.0, 14.0), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop, "VOL")
        p.setPen(QColor(245, 184, 65, 130))
        p.drawText(QRectF(vol_rect.right() + 8.0, thresh_y - 7.0, 58.0, 14.0), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, "HIGH VOL")

    pt = lambda nx, ny: QPointF(inner.left() + nx * inner.width(), inner.top() + ny * inner.height())
    is_long = schematic.get("direction", "Long") == "Long"
    lbl_pt = 12 if rect.width() >= 900.0 else 11

    # 1. Zones
    for idx, zn in enumerate(schematic.get("zones") or []):
        lc, fc = COLOR_MAP.get(zn.get("color", "gold"), COLOR_MAP["gold"])
        zr = QRectF(pt(zn["x1"], zn["y1"]), pt(zn["x2"], zn["y2"]))
        p.fillRect(zr, fc)
        sel = selected == ("zone", idx)
        pen = QPen(QColor("#FFFFFF") if sel else lc, 2.0 if sel else (1.0 if compact else 1.3), Qt.PenStyle.DashLine)
        pen.setDashPattern([4.0, 3.0])
        p.setPen(pen)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRect(zr)
        if (not compact) and (lbl := (zn.get("label") or "").strip()):
            f = QFont()
            f.setPointSize(lbl_pt)
            f.setBold(True)
            p.setFont(f)
            p.setPen(lc)
            p.drawText(
                QRectF(zr.left() + 8.0, zr.top() + 4.0, max(140.0, zr.width() - 12.0), 22.0),
                Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                lbl,
            )

    if preview_zone is not None:
        px1, py1, px2, py2, pcol = preview_zone
        lc, fc = COLOR_MAP.get(pcol, COLOR_MAP["gold"])
        zr = QRectF(pt(min(px1, px2), min(py1, py2)), pt(max(px1, px2), max(py1, py2)))
        p.fillRect(zr, fc)
        p.setPen(QPen(lc, 1.5, Qt.PenStyle.DashLine))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRect(zr)

    # 2. Horizontal Levels
    for idx, lv in enumerate(schematic.get("levels") or []):
        lc, _ = COLOR_MAP.get(lv.get("color", "cyan"), COLOR_MAP["cyan"])
        a, b = pt(lv["x1"], lv["y"]), pt(lv["x2"], lv["y"])
        sel = selected == ("level", idx)
        solid = (lv.get("style") or "dashed") == "solid"
        pen = QPen(
            QColor("#FFFFFF") if sel else lc,
            2.4 if sel else (1.2 if compact else (1.7 if solid else 1.4)),
            Qt.PenStyle.SolidLine if solid else Qt.PenStyle.DashLine,
        )
        if not solid:
            pen.setDashPattern([5.0, 4.0])
        p.setPen(pen)
        p.drawLine(a, b)
        if interactive_handles and sel:
            p.setBrush(QColor("#0A84FF"))
            p.setPen(QPen(QColor("#FFFFFF"), 1.3))
            p.drawEllipse(a, 4.8, 4.8)
            p.drawEllipse(b, 4.8, 4.8)
        if (not compact) and (lbl := (lv.get("label") or "").strip()):
            f = QFont()
            f.setPointSize(lbl_pt)
            f.setBold(True)
            p.setFont(f)
            p.setPen(lc)
            p.drawText(
                QRectF(a.x() + 2.0, a.y() - 22.0, 240.0, 20.0),
                Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                lbl,
            )

    # 3. TradingView-Proportioned Candles + Linked Volume Histogram
    is_drawing_live = bool(sketch_points and len(sketch_points) >= 2)
    candles = list(preview_path_candles) if preview_path_candles else list(schematic.get("candles") or [])
    if preview_candle is not None:
        candles.append(preview_candle)

    if compact and preview_path_candles is None:
        candles = _aggregate_compact_candles(candles, inner)
    bw = _candle_body_width(candles, inner, compact)
    bw_px = max(2.0 if compact else 3.0, float(round(bw)))
    dim_existing = is_drawing_live and preview_path_candles is None

    p.setRenderHint(QPainter.RenderHint.Antialiasing, False)
    for idx, cd in enumerate(candles):
        is_prev = (preview_path_candles is not None) or (preview_candle is not None and idx == len(candles) - 1)
        cx_raw = inner.left() + cd["x"] * inner.width()
        bx = math.floor(cx_raw - bw_px * 0.5)
        wx = bx + math.floor(bw_px * 0.5)
        oy, hy, ly, cy = inner.top() + cd["o"] * inner.height(), inner.top() + cd["h"] * inner.height(), inner.top() + cd["l"] * inner.height(), inner.top() + cd["c"] * inner.height()
        bull = cy < oy
        is_hv = bool(cd.get("hv", False))
        vol = max(0.08, min(1.0, float(cd.get("vol", _hv_vol(cd["o"], cd["h"], cd["l"], cd["c"], idx) if is_hv else _baseline_vol(cd["o"], cd["h"], cd["l"], cd["c"], idx)))))
        sel = (not is_prev) and selected == ("candle", idx)

        vh = max(2.0, vol * (vol_rect.height() - 4.0))
        vr = QRectF(bx, math.floor(vol_rect.bottom() - vh), bw_px, math.ceil(vh))
        if is_hv:
            p.setBrush(QColor(245, 192, 74, 70 if dim_existing else 230))
        else:
            vcol = QColor("#089981" if bull else "#F23645")
            vcol.setAlpha(35 if dim_existing else (185 if sel else 118))
            p.setBrush(vcol)
        p.setPen(QPen(QColor("#FFFFFF"), 1.0) if sel else Qt.PenStyle.NoPen)
        p.drawRect(vr)

        fc = QColor("#18C9A9" if bull else "#FF5263") if is_hv else QColor("#089981" if bull else "#F23645")
        ec = QColor("#F5B841") if is_hv else fc
        if dim_existing:
            fc.setAlpha(45); ec.setAlpha(60)
        elif is_prev:
            fc.setAlpha(185)
        p.setPen(QPen(QColor("#FFFFFF") if sel else ec, 1.0))
        p.drawLine(QPointF(wx, math.floor(hy)), QPointF(wx, math.ceil(ly)))

        ty, by_c = math.floor(min(oy, cy)), math.ceil(max(oy, cy))
        p.setBrush(fc)
        p.setPen(QPen(QColor("#FFFFFF"), 1.0) if sel else (QPen(QColor("#F5B841"), 1.0) if is_hv else Qt.PenStyle.NoPen))
        p.drawRect(QRectF(bx, ty, bw_px, max(1.0, by_c - ty)))
        if is_hv and not compact and not dim_existing:
            p.setPen(Qt.PenStyle.NoPen); p.setBrush(QColor("#F5B841"))
            p.drawRect(QRectF(wx - 1.0, max(inner.top() + 2.0, math.floor(hy) - 5.0), 3.0, 3.0))

    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    if interactive_handles and selected and selected[0] == "candle" and 0 <= selected[1] < len(candles):
        scd = candles[selected[1]]
        scx = inner.left() + scd["x"] * inner.width()
        p.setBrush(QColor("#0A84FF")); p.setPen(QPen(QColor("#FFFFFF"), 1.2))
        p.drawEllipse(QPointF(scx, inner.top() + scd["h"] * inner.height()), 4.0, 4.0)
        p.drawEllipse(QPointF(scx, inner.top() + scd["l"] * inner.height()), 4.0, 4.0)

    # 4. Live Freehand Line Overlay while dragging Draw Line
    if is_drawing_live and sketch_points:
        sp = QPainterPath()
        sp.moveTo(pt(sketch_points[0][0], sketch_points[0][1]))
        for sx_n, sy_n in sketch_points[1:]:
            sp.lineTo(pt(sx_n, sy_n))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(QColor(100, 210, 255, 65), 6.0, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
        p.drawPath(sp)
        p.setPen(QPen(QColor("#7CD6FF"), 2.2, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
        p.drawPath(sp)
        pend = pt(sketch_points[-1][0], sketch_points[-1][1])
        p.setBrush(QColor("#FFFFFF"))
        p.setPen(QPen(QColor("#38BDF8"), 1.8))
        p.drawEllipse(pend, 4.2, 4.2)

    # 5. EMAs
    for idx, em in enumerate(schematic.get("emas") or []):
        epts = compute_ema_points(candles, int(em.get("period", 9)))
        if len(epts) < 2:
            continue
        ec, _ = COLOR_MAP.get(em.get("color", "orange"), COLOR_MAP["orange"])
        sel = selected == ("ema", idx)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(
            QPen(
                QColor("#FFFFFF") if sel else ec,
                2.6 if sel else (1.3 if compact else 1.8),
                Qt.PenStyle.SolidLine,
                Qt.PenCapStyle.RoundCap,
                Qt.PenJoinStyle.RoundJoin,
            )
        )
        qpts = [pt(ex, ey) for ex, ey in epts]
        ep = QPainterPath()
        ep.moveTo(qpts[0])
        for i in range(1, len(qpts) - 1):
            ep.quadTo(
                qpts[i],
                QPointF((qpts[i].x() + qpts[i + 1].x()) * 0.5, (qpts[i].y() + qpts[i + 1].y()) * 0.5),
            )
        ep.lineTo(qpts[-1])
        p.drawPath(ep)
        if (not compact) and (elbl := (em.get("label") or f"{em.get('period', 9)} EMA").strip()):
            f = QFont()
            f.setPointSize(lbl_pt)
            f.setBold(True)
            p.setFont(f)
            p.setPen(ec)
            p.drawText(
                QRectF(qpts[-1].x() + 8.0, qpts[-1].y() - 11.0, 120.0, 22.0),
                Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                elbl,
            )

    # 6. Entry / Stop / Target Markers
    mf = QFont()
    mf.setPointSize(12 if rect.width() >= 900.0 else 11)
    mf.setBold(True)
    p.setFont(mf)
    for idx, mk in enumerate(schematic.get("markers") or []):
        if (kind := mk.get("kind", "entry")) not in MARKER_STYLES:
            continue
        _p, acc, bg, txt_c = MARKER_STYLES[kind]
        anc = pt(mk["x"], mk["y"])
        if compact:
            tw = 12.0
            p.setPen(QPen(acc, 1.5))
            p.drawLine(QPointF(anc.x() - tw * 0.5, anc.y()), QPointF(anc.x() + tw * 0.5, anc.y()))
            hl = QColor(acc)
            hl.setAlpha(72)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(hl)
            p.drawEllipse(anc, 6.0, 6.0)
            p.setBrush(acc)
            p.setPen(QPen(QColor("#FFFFFF"), 0.9))
            p.drawEllipse(anc, 3.2, 3.2)
            continue

        pr, ptxt = _pill_rect_for_marker(inner, mk, False, mf)
        s_dot, s_tag = selected == ("marker_dot", idx), selected == ("marker_tag", idx)
        le = QPointF(max(pr.left(), min(pr.right(), anc.x())), max(pr.top(), min(pr.bottom(), anc.y())))
        tw = 20.0
        p.setPen(QPen(acc, 1.8))
        p.drawLine(QPointF(anc.x() - tw * 0.5, anc.y()), QPointF(anc.x() + tw * 0.5, anc.y()))
        lp = QPen(QColor("#FFFFFF") if (s_dot or s_tag) else acc, 1.8 if (s_dot or s_tag) else 1.4, Qt.PenStyle.DashLine)
        lp.setDashPattern([4.0, 3.0])
        p.setPen(lp)
        p.drawLine(anc, le)
        hl = QColor(acc)
        hl.setAlpha(78)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(hl)
        p.drawEllipse(anc, 9.5, 9.5)
        p.setBrush(acc)
        p.setPen(QPen(QColor("#FFFFFF"), 1.6 if s_dot else 1.0))
        p.drawEllipse(anc, 5.2, 5.2)
        pp = QPainterPath()
        pp.addRoundedRect(pr, 7.5, 7.5)
        p.fillPath(pp, bg)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(QColor("#FFFFFF") if s_tag else acc, 2.0 if s_tag else 1.4))
        p.drawPath(pp)
        p.setPen(txt_c)
        p.drawText(pr, Qt.AlignmentFlag.AlignCenter, ptxt)


    # 6b. Optional Elliott Wave Labels & Interactive Start/Finish Leg Overlay
    wpath = schematic.get("path") or []
    wstyles = schematic.get("leg_styles") or []
    wlabels = schematic.get("leg_labels") or []
    whv = schematic.get("leg_hv") or []
    if len(wpath) >= 2:
        if not compact:
            wf_lbl = QFont()
            wf_lbl.setPointSize(11)
            wf_lbl.setBold(True)
            p.setFont(wf_lbl)
            for li in range(len(wpath) - 1):
                custom_lbl = (wlabels[li] if li < len(wlabels) else "").strip()
                if not custom_lbl:
                    continue
                p0_w, p1_w = pt(wpath[li][0], wpath[li][1]), pt(wpath[li + 1][0], wpath[li + 1][1])
                went_up = p1_w.y() < p0_w.y()
                ly_off = -22.0 if went_up else 6.0
                p.setPen(QColor("#E5E7EB"))
                p.drawText(QRectF(p1_w.x() - 48.0, p1_w.y() + ly_off, 96.0, 18.0), Qt.AlignmentFlag.AlignCenter, custom_lbl)

        if show_waves and not compact:
            if selected and selected[0] == "leg" and 0 <= selected[1] < len(wpath) - 1:
                si = selected[1]
                sx0 = inner.left() + min(wpath[si][0], wpath[si + 1][0]) * inner.width()
                sx1 = inner.left() + max(wpath[si][0], wpath[si + 1][0]) * inner.width()
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(QColor(56, 189, 248, 22))
                p.drawRect(QRectF(sx0, inner.top(), max(4.0, sx1 - sx0), vol_rect.bottom() - inner.top()))

            pf = QFont()
            pf.setPointSize(10)
            pf.setBold(True)
            p.setFont(pf)
            for li in range(len(wpath) - 1):
                a, b = pt(wpath[li][0], wpath[li][1]), pt(wpath[li + 1][0], wpath[li + 1][1])
                st = wstyles[li] if li < len(wstyles) else "regular"
                is_sel = selected == ("leg", li)
                lcol = QColor("#38BDF8") if is_sel else (QColor("#34D399") if st == "clean" else (QColor("#F5B841") if st == "overlap" else QColor(148, 163, 184, 155)))
                lpen = QPen(lcol, 2.4 if is_sel else 1.5, Qt.PenStyle.SolidLine if is_sel else Qt.PenStyle.DashLine)
                if not is_sel:
                    lpen.setDashPattern([5.0, 4.0])
                p.setPen(lpen)
                p.drawLine(a, b)

                mx, my = (a.x() + b.x()) * 0.5, (a.y() + b.y()) * 0.5
                tag = LEG_STYLE_SHORT.get(st, "")
                clbl = (wlabels[li] if li < len(wlabels) else "").strip()
                hv_mark = " · HV" if (li < len(whv) and whv[li]) else ""
                base_t = clbl if clbl else f"Leg {li + 1}"
                pill_txt = f"{base_t} · {tag}{hv_mark}" if tag else f"{base_t}{hv_mark}"
                tw = QFontMetricsF(pf).horizontalAdvance(pill_txt) + 14.0
                pr = QRectF(mx - tw * 0.5, my - 10.5, tw, 21.0)
                pp = QPainterPath()
                pp.addRoundedRect(pr, 6.0, 6.0)
                p.fillPath(pp, QColor("#0B2A3E") if is_sel else QColor(15, 18, 24, 215))
                p.setPen(QPen(QColor("#FFFFFF") if is_sel else lcol, 1.5 if is_sel else 1.0))
                p.drawPath(pp)
                p.setPen(QColor("#FFFFFF") if is_sel else lcol)
                p.drawText(pr, Qt.AlignmentFlag.AlignCenter, pill_txt)

            sel_leg = selected[1] if (selected and selected[0] == "leg") else -1
            for pi, pv in enumerate(wpath):
                q = pt(pv[0], pv[1])
                is_psel = selected == ("wave_pivot", pi)
                is_end = (sel_leg >= 0 and pi in (sel_leg, sel_leg + 1))
                rad = 6.5 if (is_psel or is_end) else 4.8
                p.setBrush(QColor("#38BDF8") if (is_psel or is_end) else QColor("#1E2430"))
                p.setPen(QPen(QColor("#FFFFFF") if (is_psel or is_end) else QColor("#94A3B8"), 1.8 if (is_psel or is_end) else 1.2))
                p.drawEllipse(q, rad, rad)
                if is_end:
                    sf = "START" if pi == sel_leg else "END"
                    p.setPen(QColor("#7DD3FC"))
                    p.drawText(QRectF(q.x() - 24.0, q.y() - 22.0, 48.0, 14.0), Qt.AlignmentFlag.AlignCenter, sf)
    elif show_waves and len(wpath) == 1 and not compact:
        q = pt(wpath[0][0], wpath[0][1])
        p.setBrush(QColor("#38BDF8"))
        p.setPen(QPen(QColor("#FFFFFF"), 1.8))
        p.drawEllipse(q, 6.0, 6.0)

    # 7. Direction Badge
    p.setBrush(Qt.BrushStyle.NoBrush)
    bf = QFont()
    bf.setPointSize(9 if compact else 11)
    bf.setBold(True)
    p.setFont(bf)
    br = QRectF(14.0, 10.0, 56.0 if compact else 68.0, 21.0 if compact else 25.0)
    bp = QPainterPath()
    bp.addRoundedRect(br, 6.5, 6.5)
    p.fillPath(bp, QColor("#0B2E28") if is_long else QColor("#4A1818"))
    p.setPen(QPen(QColor("#089981") if is_long else QColor("#F23645"), 1.4))
    p.drawPath(bp)
    p.setPen(QColor("#A7F3D0") if is_long else QColor("#FFB4B0"))
    p.drawText(br, Qt.AlignmentFlag.AlignCenter, "LONG" if is_long else "SHORT")

    p.restore()
    p.setBrush(Qt.BrushStyle.NoBrush)
    if rounded_top_only:
        p.setPen(QPen(QColor(255, 255, 255, 18), 1.0))
        p.drawLine(0, int(rect.height()) - 1, int(rect.width()), int(rect.height()) - 1)
    else:
        p.setPen(QPen(QColor(255, 255, 255, 22), 1.0))
        p.drawPath(clip)
    return inner


class SetupSchematicCanvas(QWidget):
    def __init__(
        self,
        title: str = "",
        schematic: dict | None = None,
        rounded_top_only: bool = True,
        corner_radius: float = 15.0,
        parent=None,
    ):
        super().__init__(parent)
        self._title = title
        self._schematic = normalize_schematic(schematic, title)
        self._rounded_top_only = rounded_top_only
        self._radius = corner_radius
        self._last_adapt_w = 0.0
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent, False)

    def set_setup(self, title: str, schematic: dict | None = None):
        self._title = title
        self._schematic = normalize_schematic(schematic, title)
        self._last_adapt_w = 0.0
        self.update()

    def paintEvent(self, _event):
        rect = QRectF(0.0, 0.0, float(self.width()), float(self.height()))
        inner, _, compact = _compute_panes(rect)
        if not compact and abs(inner.width() - self._last_adapt_w) > 32.0:
            self._last_adapt_w = inner.width()
            adapt_schematic_candles(self._schematic, inner.width())
        p = QPainter(self)
        paint_schematic(
            p,
            rect,
            self._schematic,
            rounded_top_only=self._rounded_top_only,
            radius=self._radius,
        )
        p.end()


class SchematicEditorCanvas(QWidget):
    selection_changed = Signal(str, int)
    schematic_changed = Signal()
    tool_completed = Signal()

    def __init__(self, schematic: dict, parent=None):
        super().__init__(parent)
        self._schematic = copy.deepcopy(schematic)
        self._stage = "price"
        self._tool = "move"
        self._active_color = "gold"
        self._active_label = ""
        self._active_line_style = "dashed"
        self._density = str(self._schematic.get("density") or "dense")
        self._move_style = str(self._schematic.get("move_style") or "regular")
        self._selected: tuple[str, int] | None = None
        self._drag_subpart = "body"
        self._dragging = False
        self._drag_offset = (0.0, 0.0)
        self._zone_start = None
        self._zone_curr = None
        self._candle_start = None
        self._preview_candle = None
        self._drawing_path = False
        self._draw_stroke: list[list[float]] = []
        self._preview_path_candles: list[dict] | None = None
        self._hv_painting = False
        self._hv_paint_state = True
        self._hover_cidx: int = -1
        self._inner = QRectF(26, 38, 600, 280)
        self._vol_rect = QRectF(26, 328, 600, 80)
        self._undo_stack: list[dict] = []
        self._resize_timer = QTimer(self)
        self._resize_timer.setSingleShot(True)
        self._resize_timer.setInterval(55)
        self._resize_timer.timeout.connect(self._on_resize_adapt)
        self.setMinimumSize(720, 430)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)

    def _current_price_width(self) -> float:
        inner, _, _ = _compute_panes(QRectF(0.0, 0.0, float(self.width()), float(self.height())))
        return max(300.0, inner.width())

    def showEvent(self, event):
        super().showEvent(event)
        self._on_resize_adapt()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._resize_timer.start()

    def _on_resize_adapt(self):
        if self._drawing_path or self._dragging:
            return
        if adapt_schematic_candles(self._schematic, self._current_price_width(), density=self._density, force=False):
            self._selected = None
            self.selection_changed.emit('', -1)
            self.update()

    def _sync_hv_xs_from_candles(self):
        self._schematic['hv_xs'] = [round(float(c['x']), 4) for c in (self._schematic.get('candles') or []) if c.get('hv')]
        self._schematic['hv_spans'] = []

    def schematic(self) -> dict:
        return copy.deepcopy(self._schematic)

    def set_schematic(self, sc: dict, push_undo: bool = True):
        if push_undo:
            self._push_undo()
        self._schematic = copy.deepcopy(sc)
        self._density = str(self._schematic.get('density') or self._density)
        adapt_schematic_candles(self._schematic, self._current_price_width(), density=self._density, force=False)
        self._selected = None
        self.selection_changed.emit("", -1)
        self._drawing_path = False
        self._draw_stroke = []
        self._preview_path_candles = None
        self.update()
        self.schematic_changed.emit()

    def set_density(self, density: str):
        if density not in DENSITY_PITCH_PX:
            return
        self._density = density
        self._schematic['density'] = density
        if not (self._schematic.get('path') or []) and len(self._schematic.get('candles') or []) >= 2:
            ordered = sorted(self._schematic['candles'], key=lambda c: c['x'])
            self._schematic['path'] = [[ordered[0]['x'], ordered[0]['o']]] + [[c['x'], c['c']] for c in ordered]
            self._schematic['hv_xs'] = [c['x'] for c in ordered if c.get('hv')]
        if self._schematic.get('path'):
            self._push_undo()
            adapt_schematic_candles(self._schematic, self._current_price_width(), density=density, force=True)
            self._selected = None
            self.selection_changed.emit('', -1)
            self.update()

    def _regen_from_waves(self):
        if len(self._schematic.get("path") or []) >= 2:
            adapt_schematic_candles(self._schematic, self._current_price_width(), density=self._density, force=True)
        else:
            self._schematic["candles"] = []
        self.update()

    def set_move_style(self, style: str):
        if style not in VALID_MOVE_STYLES:
            return
        if not (self._schematic.get("path") or []) and len(self._schematic.get("candles") or []) >= 2:
            ordered = sorted(self._schematic["candles"], key=lambda c: c["x"])
            raw_p = [[ordered[0]["x"], ordered[0]["o"]]] + [[c["x"], c["c"]] for c in ordered]
            self._schematic["path"] = _simplify_path_pivots(raw_p, eps=0.028)
            self._schematic["hv_xs"] = [c["x"] for c in ordered if c.get("hv")]
        n_legs = _ensure_leg_arrays(self._schematic)
        if self._selected and self._selected[0] == "leg" and 0 <= self._selected[1] < n_legs:
            li = self._selected[1]
            self._push_undo()
            self._schematic["leg_styles"][li] = style
            self._regen_from_waves()
            self.selection_changed.emit("leg", li)
            return
        self._move_style = style
        if self._schematic.get("path"):
            self._push_undo()
            adapt_schematic_candles(self._schematic, self._current_price_width(), density=self._density, force=True, move_style=style)
            self.update()

    def toggle_selected_leg_hv(self):
        if not (self._selected and self._selected[0] == "leg"):
            return
        li = self._selected[1]
        if 0 <= li < _ensure_leg_arrays(self._schematic):
            self._push_undo()
            self._schematic["leg_hv"][li] = not bool(self._schematic["leg_hv"][li])
            self._regen_from_waves()
            self.selection_changed.emit("leg", li)

    def split_selected_leg(self, nx: float | None = None, ny: float | None = None):
        if not (self._selected and self._selected[0] == "leg"):
            return
        li = self._selected[1]
        path = self._schematic.get("path") or []
        if not (0 <= li < _ensure_leg_arrays(self._schematic)):
            return
        p0, p1 = path[li], path[li + 1]
        lo_x, hi_x = min(p0[0], p1[0]) + 0.018, max(p0[0], p1[0]) - 0.018
        if hi_x <= lo_x:
            return
        mx = round((p0[0] + p1[0]) * 0.5 if nx is None else max(lo_x, min(hi_x, nx)), 4)
        my = round((p0[1] + p1[1]) * 0.5 if ny is None else max(0.05, min(0.95, ny)), 4)
        self._push_undo()
        path.insert(li + 1, [mx, my])
        self._schematic["leg_styles"].insert(li + 1, self._schematic["leg_styles"][li])
        self._schematic["leg_labels"].insert(li + 1, "")
        self._schematic["leg_hv"].insert(li + 1, self._schematic["leg_hv"][li])
        self._regen_from_waves()
        self._selected = ("wave_pivot", li + 1)
        self.selection_changed.emit("wave_pivot", li + 1)

    def remove_wave_pivot(self, pidx: int):
        path = self._schematic.get("path") or []
        n_legs = _ensure_leg_arrays(self._schematic)
        if len(path) <= 2 or not (0 <= pidx < len(path)):
            return
        self._push_undo()
        path.pop(pidx)
        dl = min(pidx, n_legs - 1)
        self._schematic["leg_styles"].pop(dl)
        self._schematic["leg_labels"].pop(dl)
        self._schematic["leg_hv"].pop(dl)
        self._regen_from_waves()
        self._selected = None
        self.selection_changed.emit("", -1)

    def set_stage(self, stage: str):
        if stage not in ('price', 'levels', 'details'): return
        self._stage = stage; self._selected = None
        self.selection_changed.emit('', -1); self.set_tool('move')

    def set_tool(self, tool: str):
        self._tool = tool
        if tool != "move":
            self._selected = None
            self.selection_changed.emit("", -1)
        self._zone_start = self._zone_curr = self._candle_start = self._preview_candle = None
        self._drawing_path = False
        self._draw_stroke = []
        self._preview_path_candles = None
        self._hv_painting = False
        if tool == "waves":
            if not (self._schematic.get("path") or []) and len(self._schematic.get("candles") or []) >= 2:
                ordered = sorted(self._schematic["candles"], key=lambda c: c["x"])
                self._schematic["path"] = _simplify_path_pivots([[ordered[0]["x"], ordered[0]["o"]]] + [[c["x"], c["c"]] for c in ordered], eps=0.028)
                _ensure_leg_arrays(self._schematic)
            self.setCursor(Qt.CursorShape.PointingHandCursor)
        elif tool == "high_vol":
            self.setCursor(Qt.CursorShape.PointingHandCursor)
        elif tool != "move":
            self.setCursor(Qt.CursorShape.CrossCursor)
        else:
            self.setCursor(Qt.CursorShape.ArrowCursor)
        self.update()

    def set_active_color(self, color: str):
        self._active_color = color
        if self._tool == "move" and self._selected:
            k, i = self._selected
            for key, arr in (("level", "levels"), ("zone", "zones"), ("ema", "emas")):
                if k == key and 0 <= i < len(self._schematic[arr]):
                    self._push_undo()
                    self._schematic[arr][i]["color"] = color
                    self.update()

    def set_active_label(self, label: str):
        self._active_label = label.strip()
        if self._selected and self._selected[0] == "leg":
            idx = self._selected[1]
            _ensure_leg_arrays(self._schematic)
            if 0 <= idx < len(self._schematic["leg_labels"]):
                self._schematic["leg_labels"][idx] = self._active_label
                self.update()
                return
        if self._tool == "move" and self._selected:
            k, i = self._selected
            arr = (
                "markers"
                if k in ("marker_dot", "marker_tag")
                else ("levels" if k == "level" else ("zones" if k == "zone" else ("emas" if k == "ema" else "")))
            )
            if arr and 0 <= i < len(self._schematic[arr]):
                self._schematic[arr][i]["label"] = self._active_label
                self.update()

    def set_direction(self, direction: str):
        if self._schematic.get("direction") != direction:
            self._push_undo()
            self._schematic["direction"] = direction
            self.update()

    def toggle_selected_high_vol(self):
        if self._selected and self._selected[0] == "candle":
            idx = self._selected[1]
            candles = self._schematic.get("candles") or []
            if 0 <= idx < len(candles):
                self._push_undo()
                self._set_candle_hv(idx, not bool(candles[idx].get("hv", False)))
                self.selection_changed.emit("candle", idx)
                self.update()

    def _set_candle_hv(self, idx: int, state: bool):
        candles = self._schematic.get("candles") or []
        if not (0 <= idx < len(candles)):
            return
        cd = candles[idx]
        cd["hv"] = bool(state)
        cd["vol"] = _hv_vol(cd["o"], cd["h"], cd["l"], cd["c"], idx) if state else _baseline_vol(cd["o"], cd["h"], cd["l"], cd["c"], idx)

    def clear_candles(self):
        self._push_undo()
        self._schematic["candles"] = []
        self._schematic["path"] = []
        self._schematic["hv_xs"] = []
        self._schematic["hv_spans"] = []
        self._schematic["leg_styles"] = []
        self._schematic["leg_labels"] = []
        self._schematic["leg_hv"] = []
        self._schematic["manual_candles"] = False
        self._draw_stroke = []
        self._preview_path_candles = None
        self._selected = None
        self.selection_changed.emit("", -1)
        self.update()

    def clear_all(self):
        self._push_undo()
        self._schematic["candles"] = []
        self._schematic["path"] = []
        self._schematic["hv_xs"] = []
        self._schematic["hv_spans"] = []
        self._schematic["leg_styles"] = []
        self._schematic["leg_labels"] = []
        self._schematic["leg_hv"] = []
        self._schematic["manual_candles"] = False
        self._schematic["levels"] = []
        self._schematic["zones"] = []
        self._schematic["markers"] = []
        self._schematic["emas"] = []
        self._draw_stroke = []
        self._preview_path_candles = None
        self._selected = None
        self.selection_changed.emit("", -1)
        self.update()

    def undo(self):
        if self._undo_stack:
            self._schematic = self._undo_stack.pop()
            self._selected = None
            self._draw_stroke = []
            self._preview_path_candles = None
            self.selection_changed.emit("", -1)
            self.update()

    def delete_selected(self):
        if not self._selected:
            return
        k, i = self._selected
        if k == "wave_pivot":
            self.remove_wave_pivot(i)
            return
        self._push_undo()
        arr = (
            "markers"
            if k in ("marker_dot", "marker_tag")
            else ("candles" if k == "candle" else ("levels" if k == "level" else ("zones" if k == "zone" else ("emas" if k == "ema" else ""))))
        )
        if arr and 0 <= i < len(self._schematic[arr]):
            self._schematic[arr].pop(i)
        self._selected = None
        self.selection_changed.emit("", -1)
        self.update()

    def _push_undo(self):
        self._undo_stack.append(copy.deepcopy(self._schematic))
        if len(self._undo_stack) > 40:
            self._undo_stack.pop(0)

    def _to_norm(self, pos: QPointF, snap: bool = True) -> tuple[float, float]:
        nx = (pos.x() - self._inner.left()) / max(1.0, self._inner.width())
        ny = (pos.y() - self._inner.top()) / max(1.0, self._inner.height())
        if snap:
            nx = round(nx * 100.0) / 100.0
            ny = round(ny * 50.0) / 50.0
        return max(0.02, min(0.98, nx)), max(0.04, min(0.96, ny))

    def _nearest_candle_index(self, pos: QPointF) -> int:
        candles = self._schematic.get("candles") or []
        if not candles:
            return -1
        bw = _candle_body_width(candles, self._inner, False)
        tol = max(6.0, bw * 0.65)
        if not (self._inner.top() - 8.0 <= pos.y() <= self._vol_rect.bottom() + 6.0):
            return -1
        best_idx, best_d = -1, tol + 1.0
        for idx, cd in enumerate(candles):
            cx = self._inner.left() + cd["x"] * self._inner.width()
            d = abs(pos.x() - cx)
            if d < best_d:
                best_d = d
                best_idx = idx
        return best_idx if best_d <= tol else -1

    def _hit_wave(self, pos: QPointF) -> tuple[str, int] | None:
        path = self._schematic.get("path") or []
        if not path:
            return None
        pt = lambda p: QPointF(self._inner.left() + p[0] * self._inner.width(), self._inner.top() + p[1] * self._inner.height())
        for pi, pv in enumerate(path):
            q = pt(pv)
            if math.hypot(pos.x() - q.x(), pos.y() - q.y()) <= 12.0:
                return ("wave_pivot", pi)
        best_l, best_d = -1, 16.0
        for li in range(len(path) - 1):
            a, b = pt(path[li]), pt(path[li + 1])
            mx, my = (a.x() + b.x()) * 0.5, (a.y() + b.y()) * 0.5
            if abs(pos.x() - mx) <= 44.0 and abs(pos.y() - my) <= 13.0:
                return ("leg", li)
            dx, dy = b.x() - a.x(), b.y() - a.y()
            t = max(0.0, min(1.0, ((pos.x() - a.x()) * dx + (pos.y() - a.y()) * dy) / max(1.0, dx * dx + dy * dy)))
            d = math.hypot(pos.x() - (a.x() + t * dx), pos.y() - (a.y() + t * dy))
            if d < best_d:
                best_d, best_l = d, li
        if best_l >= 0:
            return ("leg", best_l)
        nx = (pos.x() - self._inner.left()) / max(1.0, self._inner.width())
        if self._inner.top() <= pos.y() <= self._vol_rect.bottom():
            for li in range(len(path) - 1):
                if min(path[li][0], path[li + 1][0]) <= nx <= max(path[li][0], path[li + 1][0]):
                    return ("leg", li)
        return None

    def _hit_test(self, pos: QPointF) -> tuple[str, int, str] | None:
        st = getattr(self, "_stage", "price")
        candles = self._schematic.get("candles") or []
        ix, iy, iw, ih = self._inner.left(), self._inner.top(), self._inner.width(), self._inner.height()
        if st == "details":
            mf = QFont(); mf.setPointSize(12 if self.width() >= 900 else 11); mf.setBold(True)
            for idx, mk in enumerate(self._schematic.get("markers") or []):
                if math.hypot(pos.x() - (ix + mk["x"] * iw), pos.y() - (iy + mk["y"] * ih)) <= 12.0: return ("marker_dot", idx, "dot")
                if _pill_rect_for_marker(self._inner, mk, False, mf)[0].adjusted(-3, -3, 3, 3).contains(pos): return ("marker_tag", idx, "tag")
            if self._vol_rect.top() - 4.0 <= pos.y() <= self._vol_rect.bottom() + 4.0:
                if (ci := self._nearest_candle_index(pos)) >= 0: return ("candle", ci, "vol")
            if (ci := self._nearest_candle_index(pos)) >= 0:
                cd = candles[ci]
                if iy + cd["h"] * ih - 6.0 <= pos.y() <= iy + cd["l"] * ih + 6.0: return ("candle", ci, "hv_only")
            return None

        if st == "levels":
            for idx, lv in enumerate(self._schematic.get("levels") or []):
                py, x1, x2 = iy + lv["y"] * ih, ix + lv["x1"] * iw, ix + lv["x2"] * iw
                if math.hypot(pos.x() - x1, pos.y() - py) <= 10.0: return ("level", idx, "x1")
                if math.hypot(pos.x() - x2, pos.y() - py) <= 10.0: return ("level", idx, "x2")
                if abs(pos.y() - py) <= 8.0 and (x1 - 6.0 <= pos.x() <= x2 + 24.0): return ("level", idx, "line")
            for idx, em in enumerate(self._schematic.get("emas") or []):
                epts = compute_ema_points(candles, int(em.get("period", 9)))
                if not epts: continue
                if QRectF(ix + epts[-1][0] * iw, iy + epts[-1][1] * ih - 12.0, 96.0, 24.0).contains(pos): return ("ema", idx, "ema")
                for ex, ey in epts:
                    if math.hypot(pos.x() - (ix + ex * iw), pos.y() - (iy + ey * ih)) <= 8.0: return ("ema", idx, "ema")
            for idx, zn in enumerate(self._schematic.get("zones") or []):
                if QRectF(ix + zn["x1"] * iw, iy + zn["y1"] * ih, (zn["x2"] - zn["x1"]) * iw, (zn["y2"] - zn["y1"]) * ih).contains(pos):
                    return ("zone", idx, "zone")
            return None

        if (ci := self._nearest_candle_index(pos)) >= 0:
            cd = candles[ci]
            hy, ly = iy + cd["h"] * ih, iy + cd["l"] * ih
            if abs(pos.y() - hy) <= 8.0: return ("candle", ci, "high")
            if abs(pos.y() - ly) <= 8.0: return ("candle", ci, "low")
            if hy - 6.0 <= pos.y() <= ly + 6.0: return ("candle", ci, "body")
        return None

    def paintEvent(self, _event):
        p = QPainter(self)
        rect = QRectF(0.0, 0.0, float(self.width()), float(self.height()))
        self._inner, self._vol_rect, _ = _compute_panes(rect)
        pz = (
            (self._zone_start[0], self._zone_start[1], self._zone_curr[0], self._zone_curr[1], self._active_color)
            if (self._zone_start and self._zone_curr)
            else None
        )
        paint_schematic(
            p,
            rect,
            self._schematic,
            rounded_top_only=False,
            radius=12.0,
            interactive_handles=True,
            selected=self._selected,
            preview_zone=pz,
            preview_candle=self._preview_candle,
            preview_path_candles=self._preview_path_candles,
            sketch_points=self._draw_stroke if self._drawing_path else None,
            show_waves=(self._tool == "waves"),
        )
        p.end()

    def mousePressEvent(self, event):
        pos = event.position()
        if event.button() == Qt.MouseButton.RightButton:
            if self._tool == "waves":
                wh = self._hit_wave(pos)
                if wh and wh[0] == "wave_pivot": self.remove_wave_pivot(wh[1])
                return
            if (hit := self._hit_test(pos)):
                if self._stage == "details" and hit[0] == "candle": return
                self._selected = (hit[0], hit[1])
                self.delete_selected()
            return
        if event.button() != Qt.MouseButton.LeftButton:
            return

        if self._tool == "waves":
            nx_w, ny_w = self._to_norm(pos, snap=False)
            path = self._schematic.setdefault("path", [])
            if (len(path) < 2) or (event.modifiers() & Qt.KeyboardModifier.ShiftModifier):
                if not path or nx_w > path[-1][0] + 0.015:
                    self._push_undo()
                    path.append([round(nx_w, 4), round(ny_w, 4)])
                    if len(path) >= 2:
                        _ensure_leg_arrays(self._schematic)
                        self._schematic["leg_styles"][-1] = self._move_style
                        self._regen_from_waves()
                        self._selected = ("leg", len(path) - 2)
                        self.selection_changed.emit("leg", len(path) - 2)
                    else:
                        self.update()
                return
            wh = self._hit_wave(pos)
            self._selected = wh
            if wh and wh[0] == "wave_pivot":
                self._push_undo()
                self._dragging = True
            self.selection_changed.emit(wh[0], wh[1]) if wh else self.selection_changed.emit("", -1)
            self.update()
            return

        if self._tool == "high_vol":
            cidx = self._nearest_candle_index(pos)
            if cidx >= 0:
                self._push_undo()
                cur_hv = bool(self._schematic["candles"][cidx].get("hv", False))
                self._hv_paint_state = not cur_hv
                self._hv_painting = True
                self._set_candle_hv(cidx, self._hv_paint_state)
                self._sync_hv_xs_from_candles()
                self._selected = ("candle", cidx)
                self.selection_changed.emit("candle", cidx)
                self.update()
            return

        nx, ny = self._to_norm(pos, snap=(self._tool != "draw_path"))
        if self._tool == "draw_path":
            self._drawing_path = True
            self._draw_stroke = [[nx, ny]]
            self._preview_path_candles = None
            self.update()
            return

        if self._tool in ("entry", "stop", "target"):
            self._push_undo()
            lx = min(0.88, nx + 0.11) if nx < 0.72 else max(0.14, nx - 0.14)
            ly = max(0.08, ny - 0.06) if self._tool == "target" else (min(0.92, ny + 0.06) if self._tool == "stop" else ny)
            self._schematic["markers"].append({"kind": self._tool, "x": nx, "y": ny, "lx": lx, "ly": ly, "label": self._active_label})
            idx = len(self._schematic["markers"]) - 1
            self._selected = ("marker_tag", idx)
            self.selection_changed.emit("marker_tag", idx)
            self.update()
            self.tool_completed.emit()
            return

        if self._tool == "candle":
            self._candle_start = (nx, ny)
            c_def = max(0.05, ny - 0.06)
            h_def = max(0.03, ny - 0.075)
            l_def = min(0.97, ny + 0.025)
            self._preview_candle = {
                "x": nx,
                "o": ny,
                "h": h_def,
                "l": l_def,
                "c": c_def,
                "vol": _baseline_vol(ny, h_def, l_def, c_def, len(self._schematic["candles"])),
                "hv": False,
            }
            self.update()
            return

        if self._tool == "level":
            self._push_undo()
            self._schematic["levels"].append({
                "x1": max(0.04, nx - 0.22),
                "x2": min(0.94, nx + 0.34),
                "y": ny,
                "label": self._active_label or "Key Level",
                "color": self._active_color,
                "style": self._active_line_style,
            })
            idx = len(self._schematic["levels"]) - 1
            self._selected = ("level", idx)
            self.selection_changed.emit("level", idx)
            self.update()
            self.tool_completed.emit()
            return

        if self._tool == "zone":
            self._zone_start = self._zone_curr = (nx, ny)
            self.update()
            return

        if (hit := self._hit_test(pos)):
            k, i, sub = hit
            self._selected = (k, i)
            self._drag_subpart = sub
            self._push_undo()
            self._dragging = True
            if k == "zone":
                zn = self._schematic["zones"][i]
                self._drag_offset = (nx - zn["x1"], ny - zn["y1"])
            elif k == "candle" and sub == "hv_only":
                self._dragging = False
            elif k == "candle" and sub != "vol":
                cd = self._schematic["candles"][i]
                self._drag_offset = (nx - cd["x"], ny - ((cd["o"] + cd["c"]) * 0.5))
            elif k == "candle" and sub == "vol":
                v_frac = max(0.08, min(1.0, (self._vol_rect.bottom() - pos.y()) / max(1.0, self._vol_rect.height() - 4.0)))
                cd = self._schematic["candles"][i]
                cd["vol"] = round(v_frac, 4)
                cd["hv"] = v_frac >= HVR_VOL_THRESHOLD
            self.selection_changed.emit(k, i)
        else:
            self._selected = None
            self.selection_changed.emit("", -1)
        self.update()

    def mouseMoveEvent(self, event):
        pos = event.position()
        if self._tool == "waves" and self._dragging and self._selected and self._selected[0] == "wave_pivot":
            pi, path = self._selected[1], self._schematic.get("path") or []
            if 0 <= pi < len(path):
                nx_w, ny_w = self._to_norm(pos, snap=False)
                lo_x = (path[pi - 1][0] + 0.02) if pi > 0 else 0.02
                hi_x = (path[pi + 1][0] - 0.02) if pi < len(path) - 1 else 0.98
                path[pi][0], path[pi][1] = round(max(lo_x, min(hi_x, nx_w)), 4), round(max(0.05, min(0.95, ny_w)), 4)
                self._regen_from_waves()
            return

        if self._tool == "high_vol":
            hidx = self._nearest_candle_index(pos)
            if hidx != self._hover_cidx:
                self._hover_cidx = hidx
                self.update()
        elif self._hover_cidx != -1:
            self._hover_cidx = -1
            self.update()
        if self._tool == "high_vol" and self._hv_painting:
            cidx = self._nearest_candle_index(pos)
            if cidx >= 0 and bool(self._schematic["candles"][cidx].get("hv", False)) != self._hv_paint_state:
                self._set_candle_hv(cidx, self._hv_paint_state)
                self._sync_hv_xs_from_candles()
                self._selected = ("candle", cidx)
                self.selection_changed.emit("candle", cidx)
                self.update()
            return

        nx, ny = self._to_norm(pos, snap=(self._tool != "draw_path"))
        if self._tool == "draw_path" and self._drawing_path:
            if not self._draw_stroke or math.hypot(nx - self._draw_stroke[-1][0], ny - self._draw_stroke[-1][1]) >= 0.004:
                self._draw_stroke.append([nx, ny])
                self.update()
            return

        if self._tool == "zone" and self._zone_start is not None:
            self._zone_curr = (nx, ny)
            self.update()
            return

        if self._tool == "candle" and self._candle_start is not None:
            sx, sy = self._candle_start
            cv = ny if abs(ny - sy) >= 0.015 else max(0.05, sy - 0.06)
            hv_y = max(0.03, min(sy, cv) - 0.02)
            lv_y = min(0.97, max(sy, cv) + 0.02)
            self._preview_candle = {
                "x": sx,
                "o": sy,
                "h": hv_y,
                "l": lv_y,
                "c": cv,
                "vol": _baseline_vol(sy, hv_y, lv_y, cv, len(self._schematic["candles"])),
                "hv": False,
            }
            self.update()
            return

        if self._dragging and self._selected:
            k, i = self._selected
            if k == "marker_dot" and 0 <= i < len(self._schematic["markers"]):
                self._schematic["markers"][i]["x"], self._schematic["markers"][i]["y"] = nx, ny
            elif k == "marker_tag" and 0 <= i < len(self._schematic["markers"]):
                self._schematic["markers"][i]["lx"], self._schematic["markers"][i]["ly"] = nx, ny
            elif k == "candle" and 0 <= i < len(self._schematic["candles"]):
                cd = self._schematic["candles"][i]
                if self._drag_subpart == "vol":
                    v_frac = max(0.08, min(1.0, (self._vol_rect.bottom() - pos.y()) / max(1.0, self._vol_rect.height() - 4.0)))
                    cd["vol"] = round(v_frac, 4)
                    cd["hv"] = v_frac >= HVR_VOL_THRESHOLD
                elif self._drag_subpart == "high":
                    cd["h"] = min(min(cd["o"], cd["c"]), ny)
                elif self._drag_subpart == "low":
                    cd["l"] = max(max(cd["o"], cd["c"]), ny)
                elif self._drag_subpart == "body":
                    dy = (ny - self._drag_offset[1]) - (cd["o"] + cd["c"]) * 0.5
                    if 0.03 <= cd["h"] + dy and cd["l"] + dy <= 0.97:
                        cd["o"] += dy
                        cd["c"] += dy
                        cd["h"] += dy
                        cd["l"] += dy
                    cd["x"] = max(0.02, min(0.98, nx - self._drag_offset[0]))
            elif k == "level" and 0 <= i < len(self._schematic["levels"]):
                lv = self._schematic["levels"][i]
                if self._drag_subpart == "x1":
                    lv["x1"] = max(0.02, min(lv["x2"] - 0.05, nx))
                elif self._drag_subpart == "x2":
                    lv["x2"] = min(0.98, max(lv["x1"] + 0.05, nx))
                else:
                    lv["y"] = ny
            elif k == "zone" and 0 <= i < len(self._schematic["zones"]):
                zn = self._schematic["zones"][i]
                w, h = zn["x2"] - zn["x1"], zn["y2"] - zn["y1"]
                x1 = max(0.02, min(0.96 - w, nx - self._drag_offset[0]))
                y1 = max(0.04, min(0.96 - h, ny - self._drag_offset[1]))
                zn["x1"], zn["y1"], zn["x2"], zn["y2"] = x1, y1, x1 + w, y1 + h
            self.update()

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            if self._tool == "high_vol":
                self._hv_painting = False
                return
            if self._tool == "draw_path" and self._drawing_path:
                self._drawing_path = False
                if len(self._draw_stroke) >= 2 and abs(self._draw_stroke[-1][0] - self._draw_stroke[0][0]) >= 0.03:
                    simp = _simplify_path_pivots(self._draw_stroke, eps=0.022)
                    generated = swing_points_to_candles(simp, target_count=0, density=self._density, canvas_px=self._current_price_width(), move_style=self._move_style)
                    if len(generated) >= 2:
                        self._push_undo()
                        self._schematic['path'] = copy.deepcopy(simp)
                        self._schematic['move_style'] = self._move_style
                        self._schematic['leg_styles'] = []
                        self._schematic['density'] = self._density
                        self._schematic['hv_xs'] = []
                        self._schematic['hv_spans'] = []
                        self._schematic['manual_candles'] = False
                        self._schematic['candles'] = generated
                        self._selected = None
                        self._draw_stroke = []
                        self._preview_path_candles = None
                        self.selection_changed.emit("", -1)
                        self.update()
                        self.tool_completed.emit()
                        return
                self._draw_stroke = []
                self._preview_path_candles = None
                self.update()
                return
            if self._tool == "candle" and self._preview_candle is not None:
                self._push_undo()
                nc = dict(self._preview_candle)
                self._schematic["candles"].append(nc)
                self._schematic["candles"].sort(key=lambda c: c["x"])
                idx = self._schematic["candles"].index(nc)
                self._candle_start = self._preview_candle = None
                self._selected = ("candle", idx)
                self.selection_changed.emit("candle", idx)
                self.update()
                self.tool_completed.emit()
                return
            if self._tool == "zone" and self._zone_start is not None and self._zone_curr is not None:
                x1, y1 = self._zone_start
                x2, y2 = self._zone_curr
                self._zone_start = self._zone_curr = None
                if abs(x2 - x1) >= 0.04 and abs(y2 - y1) >= 0.04:
                    self._push_undo()
                    self._schematic["zones"].append({
                        "x1": min(x1, x2),
                        "y1": min(y1, y2),
                        "x2": max(x1, x2),
                        "y2": max(y1, y2),
                        "label": self._active_label or "50–78.6%",
                        "color": self._active_color,
                    })
                    idx = len(self._schematic["zones"]) - 1
                    self._selected = ("zone", idx)
                    self.selection_changed.emit("zone", idx)
                    self.update()
                    self.tool_completed.emit()
                    return
                self.update()
                return
            self._dragging = False

    def mouseDoubleClickEvent(self, event):
        if self._tool == 'waves' and event.button() == Qt.MouseButton.LeftButton:
            wh = self._hit_wave(event.position())
            if wh and wh[0] == 'leg':
                nx_w, ny_w = self._to_norm(event.position(), snap=False)
                self._selected = wh
                self.split_selected_leg(nx_w, ny_w)
                return
        super().mouseDoubleClickEvent(event)

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key.Key_Delete, Qt.Key.Key_Backspace):
            self.delete_selected()
            return
        if event.key() == Qt.Key.Key_V:
            self.toggle_selected_leg_hv() if (self._selected and self._selected[0] == 'leg') else self.toggle_selected_high_vol()
            return
        if event.key() == Qt.Key.Key_Escape and self._tool != 'move':
            self.tool_completed.emit()
            return
        super().keyPressEvent(event)

    def set_active_line_style(self, style: str):
        self._active_line_style = style
        if self._tool == "move" and self._selected and self._selected[0] == "level" and 0 <= self._selected[1] < len(self._schematic["levels"]):
            self._push_undo()
            self._schematic["levels"][self._selected[1]]["style"] = style
            self.update()

    def set_selected_ema_period(self, period: int):
        if self._selected and self._selected[0] == "ema" and 0 <= self._selected[1] < len(self._schematic["emas"]):
            self._schematic["emas"][self._selected[1]]["period"] = max(2, min(100, int(period)))
            self.update()

    def add_ema(self, period: int = 9, label: str = "9 EMA", color: str = "orange"):
        self._push_undo()
        self._schematic.setdefault("emas", []).append({
            "period": max(2, min(100, int(period))),
            "label": label.strip() or f"{period} EMA",
            "color": color,
        })
        idx = len(self._schematic["emas"]) - 1
        self._selected = ("ema", idx)
        self.selection_changed.emit("ema", idx)
        self.update()


class SchematicBuilderDialog(QDialog):
    def __init__(self, setup_title: str, initial_schematic: dict | None = None, parent=None):
        super().__init__(parent)
        self._result_schematic: dict | None = None
        base = normalize_schematic(initial_schematic, setup_title)
        self.setWindowTitle(f"Schematic Builder — {setup_title}")
        scr = (parent.screen() if parent is not None and hasattr(parent, "screen") else None) or QGuiApplication.primaryScreen()
        if scr is not None:
            ag = scr.availableGeometry()
            dw, dh = max(1240, int(ag.width() * 0.86)), max(800, int(ag.height() * 0.86))
            self.resize(dw, dh); self.move(ag.left() + (ag.width() - dw) // 2, ag.top() + (ag.height() - dh) // 2)
        else:
            self.resize(1500, 920)
        self.setModal(True); self.setStyleSheet("QDialog { background-color: #0E1015; }")
        vl = QVBoxLayout(self); vl.setContentsMargins(18, 14, 18, 14); vl.setSpacing(10)

        vl.addLayout(self._build_top_bar(setup_title, base))

        tb = QFrame(); tb.setObjectName("SchematicToolbarFrame")
        tb.setStyleSheet("QFrame#SchematicToolbarFrame { background: #161920; border: 1px solid rgba(255,255,255,0.08); border-radius: 10px; }")
        tbo = QVBoxLayout(tb); tbo.setContentsMargins(10, 9, 10, 9); tbo.setSpacing(9)
        st_row = QHBoxLayout(); st_row.setSpacing(8)
        self.stage_grp = QButtonGroup(self); self.stage_grp.setExclusive(True); self._stage_btns: dict[str, QPushButton] = {}
        stage_specs = (
            ("price",   "1.  PRICE   ·   Candles & Waves",      "#38BDF8", "56,189,248"),
            ("levels",  "2.  LEVELS   ·   BOS, Zones & EMAs",   "#E5B84B", "229,184,75"),
            ("details", "3.  DETAILS   ·   Entry, Stop & Vol",  "#34D399", "52,211,153"),
        )
        for skey, slbl, acc_hex, acc_rgb in stage_specs:
            sb = self._no_auto(QPushButton(slbl.replace("&", "&&")))
            sb.setCheckable(True); sb.setMinimumHeight(40); sb.setCursor(Qt.CursorShape.PointingHandCursor)
            sb.setStyleSheet(
                "QPushButton { background: #1D222D; color: #D5D9E4; border: 1px solid rgba(255,255,255,0.14); "
                "border-radius: 9px; padding: 8px 18px; font-size: 13px; font-weight: 700; }"
                "QPushButton:hover { background: #252B39; color: #FFFFFF; border: 1px solid rgba(255,255,255,0.28); }"
                f"QPushButton:checked {{ background: rgba({acc_rgb},0.22); color: #FFFFFF; border: 2px solid {acc_hex}; font-weight: 800; }}"
            )
            sb.clicked.connect(lambda _=False, k=skey: self._switch_stage(k))
            self.stage_grp.addButton(sb); self._stage_btns[skey] = sb; st_row.addWidget(sb, 1)
        self._stage_btns["price"].setChecked(True)
        tbo.addLayout(st_row)
        div = QFrame(); div.setObjectName("StageBarDivider"); div.setFixedHeight(1)
        div.setStyleSheet("QFrame#StageBarDivider { background: rgba(255,255,255,0.08); border: none; }")
        tbo.addWidget(div)
        self.stage_stack = QStackedWidget(); self.stage_stack.setStyleSheet("QStackedWidget { background: transparent; }")
        self._stage_tool_grps: dict[str, QButtonGroup] = {}
        self._stage_tool_btns: dict[str, dict[str, QPushButton]] = {"price": {}, "levels": {}, "details": {}}
        self._tool_btns: dict[str, QPushButton] = {}
        self.stage_stack.addWidget(self._build_price_page(base))
        self.stage_stack.addWidget(self._build_levels_page())
        self.stage_stack.addWidget(self._build_details_page())
        tbo.addWidget(self.stage_stack); vl.addWidget(tb)

        self._active_stage = "price"; self.label_edit = self.wave_label_edit
        self.canvas = SchematicEditorCanvas(base)
        self.canvas.selection_changed.connect(self._on_selection_changed); self.canvas.tool_completed.connect(self._return_to_move)
        vl.addWidget(self.canvas, 1)

        bot = QHBoxLayout()
        self.hint_lbl = QLabel("Price layer: Use 'Waves' to pick any leg (set style or drag Start/End), 'Draw Line' to trace price, or type a structure in SEQUENCE.")
        self.hint_lbl.setStyleSheet("color: #8E8E93; font-size: 12px; background: transparent;")
        bc = self._no_auto(QPushButton("Cancel")); bc.setObjectName("SecondaryButton"); bc.setCursor(Qt.CursorShape.PointingHandCursor); bc.clicked.connect(self.reject)
        bs = self._no_auto(QPushButton("Save Blueprint")); bs.setObjectName("PrimaryButton"); bs.setCursor(Qt.CursorShape.PointingHandCursor); bs.clicked.connect(self._on_save)
        bot.addWidget(self.hint_lbl, 1); bot.addWidget(bc); bot.addWidget(bs); vl.addLayout(bot)

    def _no_auto(self, btn: QPushButton) -> QPushButton:
        btn.setAutoDefault(False); btn.setDefault(False); return btn

    def _btn_qss(self, rgb: str, txt: str, pad: str = "4px 10px", sz: int = 11) -> str:
        return (
            f"QPushButton {{ background: rgba({rgb},0.16); color: {txt}; border: 1px solid rgba({rgb},0.45); border-radius: 7px; padding: {pad}; font-size: {sz}px; font-weight: 700; }}"
            f"QPushButton:hover {{ background: rgba({rgb},0.30); color: #FFFFFF; }}"
        )

    def _reg_tool(self, stage: str, key: str, lbl: str, col: str, accent: str = "") -> QPushButton:
        grp = self._stage_tool_grps.setdefault(stage, QButtonGroup(self)); grp.setExclusive(True)
        b = self._no_auto(QPushButton(lbl)); b.setCheckable(True); b.setCursor(Qt.CursorShape.PointingHandCursor)
        extra = accent if accent else "color: #D1D5DB; border: 1px solid rgba(255,255,255,0.12);"
        b.setStyleSheet(f"QPushButton {{ background: rgba(255,255,255,0.05); {extra} border-radius: 7px; padding: 4px 10px; font-size: 11px; font-weight: 600; }} QPushButton:checked {{ background: {col}; color: #FFFFFF; border: 1px solid #FFFFFF; font-weight: 700; }}")
        b.clicked.connect(lambda _=False, k=key: self._select_tool(k))
        grp.addButton(b); self._stage_tool_btns[stage][key] = b; self._tool_btns[key] = b; return b

    def _build_top_bar(self, setup_title: str, base: dict) -> QHBoxLayout:
        top = QHBoxLayout(); top.setSpacing(10)
        btn_back = self._no_auto(QPushButton("‹ Back")); btn_back.setObjectName("SecondaryButton"); btn_back.setCursor(Qt.CursorShape.PointingHandCursor); btn_back.clicked.connect(self.reject)
        t_lbl = QLabel(setup_title); t_lbl.setStyleSheet("color: #F5F5F7; font-size: 16px; font-weight: 700; background: transparent;")
        top.addWidget(btn_back); top.addWidget(t_lbl); top.addStretch(1)

        self.btn_long = self._no_auto(QPushButton("LONG")); self.btn_long.setCheckable(True); self.btn_long.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_long.setStyleSheet("QPushButton { background: rgba(255,255,255,0.06); color: #9DA1AD; border: 1px solid rgba(255,255,255,0.12); border-radius: 7px; padding: 4px 11px; font-size: 11px; font-weight: 700; } QPushButton:checked { background: rgba(8,153,129,0.28); color: #6EE7D2; border: 1px solid #089981; }")
        self.btn_short = self._no_auto(QPushButton("SHORT")); self.btn_short.setCheckable(True); self.btn_short.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_short.setStyleSheet("QPushButton { background: rgba(255,255,255,0.06); color: #9DA1AD; border: 1px solid rgba(255,255,255,0.12); border-radius: 7px; padding: 4px 11px; font-size: 11px; font-weight: 700; } QPushButton:checked { background: rgba(242,54,69,0.24); color: #FF7A85; border: 1px solid #F23645; }")
        dg = QButtonGroup(self); dg.setExclusive(True); dg.addButton(self.btn_long); dg.addButton(self.btn_short)
        (self.btn_long if base["direction"] == "Long" else self.btn_short).setChecked(True)
        self.btn_long.clicked.connect(lambda: self.canvas.set_direction("Long")); self.btn_short.clicked.connect(lambda: self.canvas.set_direction("Short"))
        top.addWidget(self.btn_long); top.addWidget(self.btn_short)
        for lbl, cb in (("Undo", lambda: self.canvas.undo()), ("Clear All", lambda: self.canvas.clear_all())):
            b = self._no_auto(QPushButton(lbl)); b.setObjectName("SubtleMiniBtn"); b.setCursor(Qt.CursorShape.PointingHandCursor); b.clicked.connect(cb); top.addWidget(b)
        self.btn_delete_sel = self._no_auto(QPushButton("Delete Item")); self.btn_delete_sel.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_delete_sel.setStyleSheet(self._btn_qss("255,69,58", "#FF8A80") + "QPushButton:disabled { background: rgba(255,255,255,0.03); color: #5C6070; border: 1px solid rgba(255,255,255,0.07); }")
        self.btn_delete_sel.setEnabled(False); self.btn_delete_sel.clicked.connect(lambda: self.canvas.delete_selected()); top.addWidget(self.btn_delete_sel)
        return top

    def _build_price_page(self, base: dict) -> QWidget:
        pg = QWidget(); pg.setStyleSheet("background: transparent;")
        pv = QVBoxLayout(pg); pv.setContentsMargins(0, 0, 0, 0); pv.setSpacing(7)
        lbl_qss = "color: #8E8E93; font-size: 10px; font-weight: 800; background: transparent;"

        r1 = QHBoxLayout(); r1.setSpacing(6)
        r1.addWidget(self._reg_tool("price", "move", "Move", "#0A84FF"))
        r1.addWidget(self._reg_tool("price", "waves", "Waves", "#0284C7", "color: #7DD3FC; border: 1px solid rgba(56,189,248,0.42);"))
        r1.addWidget(self._reg_tool("price", "draw_path", "Draw Line", "#0A84FF"))
        r1.addWidget(self._reg_tool("price", "candle", "+1 Candle", "#0A84FF"))
        self._stage_tool_btns["price"]["move"].setChecked(True)

        self.wave_lbl_hdr = QLabel("WAVE TAG:"); self.wave_lbl_hdr.setStyleSheet("color: #38BDF8; font-size: 10px; font-weight: 800; background: transparent;")
        self.wave_label_edit = QLineEdit(); self.wave_label_edit.setFixedWidth(116); self.wave_label_edit.setPlaceholderText("e.g. W1, W3, A...")
        self.wave_label_edit.textChanged.connect(lambda t: self.canvas.set_active_label(t))
        self.wave_lbl_hdr.hide(); self.wave_label_edit.hide()

        self.btn_leg_hv = self._no_auto(QPushButton("Leg High Vol (V)")); self.btn_leg_hv.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_leg_hv.setStyleSheet(self._btn_qss("245,184,65", "#F5C76B")); self.btn_leg_hv.clicked.connect(lambda: self.canvas.toggle_selected_leg_hv()); self.btn_leg_hv.hide()

        self.btn_split_leg = self._no_auto(QPushButton("Split Leg")); self.btn_split_leg.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_split_leg.setStyleSheet(self._btn_qss("56,189,248", "#7DD3FC")); self.btn_split_leg.clicked.connect(lambda: self.canvas.split_selected_leg()); self.btn_split_leg.hide()

        self.move_lbl = QLabel("DEFAULT MOVE:"); self.move_lbl.setStyleSheet(lbl_qss)
        self.style_combo = QComboBox(); self.style_combo.setFixedWidth(156)
        self.style_combo.addItem("Regular + PBs", "regular"); self.style_combo.addItem("50% Overlap", "overlap"); self.style_combo.addItem("No Pullbacks", "clean")
        if (si := self.style_combo.findData(base.get("move_style", "regular"))) >= 0: self.style_combo.setCurrentIndex(si)
        self.style_combo.currentIndexChanged.connect(lambda: self.canvas.set_move_style(str(self.style_combo.currentData() or "regular")))

        dlbl = QLabel("CANDLES:"); dlbl.setStyleSheet(lbl_qss)
        self.density_combo = QComboBox(); self.density_combo.setFixedWidth(112)
        self.density_combo.addItem("15s (TV)", "dense"); self.density_combo.addItem("1m", "medium"); self.density_combo.addItem("5m", "coarse")
        if (di := self.density_combo.findData(base.get("density", "dense"))) >= 0: self.density_combo.setCurrentIndex(di)
        self.density_combo.currentIndexChanged.connect(lambda: self.canvas.set_density(str(self.density_combo.currentData() or "dense")))

        btn_clr_c = self._no_auto(QPushButton("Clear Candles")); btn_clr_c.setObjectName("SubtleMiniBtn"); btn_clr_c.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_clr_c.clicked.connect(lambda: self.canvas.clear_candles())

        self.tpl_combo = QComboBox(); self.tpl_combo.setMinimumWidth(196); self.tpl_combo.addItem("Load Starter Template...", "")
        for k in SCHEMATIC_TEMPLATES: self.tpl_combo.addItem(k, k)
        self.tpl_combo.currentIndexChanged.connect(self._on_load_template)

        r1.addSpacing(4); r1.addWidget(self.wave_lbl_hdr); r1.addWidget(self.wave_label_edit); r1.addWidget(self.btn_leg_hv); r1.addWidget(self.btn_split_leg)
        r1.addStretch(1); r1.addWidget(self.move_lbl); r1.addWidget(self.style_combo); r1.addWidget(dlbl); r1.addWidget(self.density_combo); r1.addWidget(btn_clr_c); r1.addWidget(self.tpl_combo)
        pv.addLayout(r1)

        r2 = QHBoxLayout(); r2.setSpacing(8)
        slbl = QLabel("SEQUENCE:"); slbl.setStyleSheet("color: #64D2FF; font-size: 10px; font-weight: 800; background: transparent;")
        self.seq_edit = QLineEdit(); self.seq_edit.setPlaceholderText("e.g. down move, 50% retracement, move up with BOS, 50-78.6% retracement")
        self.seq_edit.returnPressed.connect(self._on_build_from_sequence)
        btn_gen = self._no_auto(QPushButton("Build Diagram")); btn_gen.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_gen.setStyleSheet(self._btn_qss("100,210,255", "#8CE0FF", "5px 12px", 12)); btn_gen.clicked.connect(self._on_build_from_sequence)
        btn_help = self._no_auto(QPushButton("?")); btn_help.setFixedWidth(28); btn_help.setCursor(Qt.CursorShape.PointingHandCursor); btn_help.setToolTip(SEQUENCE_HELP_TEXT)
        btn_help.setStyleSheet("QPushButton { background: rgba(255,255,255,0.06); color: #A1A6B4; border: 1px solid rgba(255,255,255,0.14); border-radius: 7px; padding: 4px 0px; font-size: 12px; font-weight: 800; } QPushButton:hover { color: #FFFFFF; background: rgba(255,255,255,0.14); }")
        btn_help.clicked.connect(lambda: QMessageBox.information(self, "Sequence Keywords", SEQUENCE_HELP_TEXT))
        r2.addWidget(slbl); r2.addWidget(self.seq_edit, 1); r2.addWidget(btn_gen); r2.addWidget(btn_help)
        pv.addLayout(r2)
        return pg

    def _build_levels_page(self) -> QWidget:
        pg = QWidget(); pg.setStyleSheet("background: transparent;")
        lv = QVBoxLayout(pg); lv.setContentsMargins(0, 0, 0, 0); lv.setSpacing(6)

        r1 = QHBoxLayout(); r1.setSpacing(6)
        r1.addWidget(self._reg_tool("levels", "move", "Move", "#0A84FF"))
        r1.addWidget(self._reg_tool("levels", "level", "Level", "#0A84FF"))
        r1.addWidget(self._reg_tool("levels", "zone", "Zone", "#0A84FF"))
        self._stage_tool_btns["levels"]["move"].setChecked(True)

        btn_ema = self._no_auto(QPushButton("+9 EMA")); btn_ema.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_ema.setStyleSheet(self._btn_qss("255,159,10", "#FFB340", "5px 10px", 12))
        btn_ema.clicked.connect(self._on_add_ema)
        r1.addWidget(btn_ema)

        self.lvl_preset_combo = QComboBox(); self.lvl_preset_combo.setFixedWidth(174); self.lvl_preset_combo.addItem("+ Level Preset...", "")
        for p_lbl, p_col, p_sty in LEVEL_PRESETS: self.lvl_preset_combo.addItem(f"{p_lbl}", (p_lbl, p_col, p_sty))
        self.lvl_preset_combo.currentIndexChanged.connect(self._on_level_preset_picked)
        r1.addWidget(self.lvl_preset_combo); r1.addSpacing(8)

        ll = QLabel("LABEL:"); ll.setStyleSheet("color: #8E8E93; font-size: 10px; font-weight: 800; background: transparent;")
        self.lvl_label_edit = QLineEdit(); self.lvl_label_edit.setPlaceholderText("Edit selected Level / Zone / EMA label...")
        self.lvl_label_edit.textChanged.connect(lambda t: self.canvas.set_active_label(t))

        self.ema_period_lbl = QLabel("EMA:"); self.ema_period_lbl.setStyleSheet("color: #8E8E93; font-size: 10px; font-weight: 800; background: transparent;")
        self.ema_period_spin = QSpinBox(); self.ema_period_spin.setRange(2, 100); self.ema_period_spin.setValue(9); self.ema_period_spin.setFixedWidth(58)
        self.ema_period_spin.valueChanged.connect(lambda v: self.canvas.set_selected_ema_period(v))
        self.ema_period_lbl.hide(); self.ema_period_spin.hide()

        self.color_combo = QComboBox(); self.color_combo.setFixedWidth(102)
        for cn in ("gold", "cyan", "orange", "purple", "white", "green", "red"): self.color_combo.addItem(cn.title(), cn)
        self.color_combo.currentIndexChanged.connect(lambda: self.canvas.set_active_color(self.color_combo.currentData()))

        r1.addWidget(ll); r1.addWidget(self.lvl_label_edit, 1); r1.addWidget(self.ema_period_lbl); r1.addWidget(self.ema_period_spin); r1.addWidget(self.color_combo)
        lv.addLayout(r1)

        note = QLabel("Levels layer active — base candles & execution markers are locked so you can align BOS lines, Fib zones, and EMAs cleanly.")
        note.setStyleSheet("color: #6B7280; font-size: 11px; padding-left: 2px; background: transparent;")
        lv.addWidget(note)
        return pg

    def _build_details_page(self) -> QWidget:
        pg = QWidget(); pg.setStyleSheet("background: transparent;")
        dv = QVBoxLayout(pg); dv.setContentsMargins(0, 0, 0, 0); dv.setSpacing(6)

        r1 = QHBoxLayout(); r1.setSpacing(6)
        r1.addWidget(self._reg_tool("details", "move", "Move", "#0A84FF"))
        r1.addWidget(self._reg_tool("details", "entry", "● Entry", "#0284C7"))
        r1.addWidget(self._reg_tool("details", "stop", "Stop", "#DC2626"))
        r1.addWidget(self._reg_tool("details", "target", "Target", "#089981"))
        r1.addWidget(self._reg_tool("details", "high_vol", "High Vol", "#D99B26", "color: #F5C76B; border: 1px solid rgba(245,184,65,0.40);"))
        self._stage_tool_btns["details"]["move"].setChecked(True)

        r1.addSpacing(8)
        dl = QLabel("LABEL:"); dl.setStyleSheet("color: #8E8E93; font-size: 10px; font-weight: 800; background: transparent;")
        self.det_label_edit = QLineEdit(); self.det_label_edit.setPlaceholderText("Edit selected Entry / Stop / Target label...")
        self.det_label_edit.textChanged.connect(lambda t: self.canvas.set_active_label(t))

        self.btn_toggle_hv = self._no_auto(QPushButton("Mark High Vol (V)")); self.btn_toggle_hv.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_toggle_hv.setStyleSheet(self._btn_qss("245,184,65", "#F5C76B"))
        self.btn_toggle_hv.clicked.connect(lambda: self.canvas.toggle_selected_high_vol()); self.btn_toggle_hv.hide()

        r1.addWidget(dl); r1.addWidget(self.det_label_edit, 1); r1.addWidget(self.btn_toggle_hv)
        dv.addLayout(r1)

        note = QLabel("Details layer active — price candles & levels are locked. Place Entry/Stop/Target tags, paint HVR spikes with High Vol, or drag volume bars up/down.")
        note.setStyleSheet("color: #6B7280; font-size: 11px; padding-left: 2px; background: transparent;")
        dv.addWidget(note)
        return pg

    def _set_edit(self, ed: QLineEdit, val: str):
        ed.blockSignals(True); ed.setText(val); ed.blockSignals(False)

    def _set_combo(self, cb: QComboBox, data):
        if (i := cb.findData(data)) >= 0: cb.blockSignals(True); cb.setCurrentIndex(i); cb.blockSignals(False)

    def _switch_stage(self, stage: str):
        idx_map = {"price": 0, "levels": 1, "details": 2}
        if stage not in idx_map: return
        self._active_stage = stage
        self.stage_stack.setCurrentIndex(idx_map[stage])
        self._stage_btns[stage].setChecked(True)
        self.label_edit = self.wave_label_edit if stage == "price" else (self.lvl_label_edit if stage == "levels" else self.det_label_edit)
        self._stage_tool_btns[stage]["move"].setChecked(True)
        self.canvas.set_stage(stage)
        hints = {
            "price": "Price layer: Use 'Waves' to pick any leg (set style or drag Start/End), 'Draw Line' to trace price, or type a structure in SEQUENCE.",
            "levels": "Levels layer: Click to drop a Level or drag a Zone. Drag level endpoints or right-click any level, zone, or EMA to remove.",
            "details": "Details layer: Place Entry/Stop/Target markers, click/sweep candles with 'High Vol' for HVR spikes, or drag volume bars up/down in Move mode.",
        }
        self.hint_lbl.setText(hints[stage])

    def _select_tool(self, key: str):
        self.canvas.set_tool(key)
        defaults = {"entry": "Trigger close", "stop": "Below invalidation", "target": "Prior swing high", "level": "Key Level", "zone": "50–78.6%"}
        if key in defaults:
            ed = self.lvl_label_edit if key in ("level", "zone") else self.det_label_edit
            self._set_edit(ed, defaults[key]); self.canvas.set_active_label(defaults[key])
            if key == "level": self.canvas.set_active_line_style("dashed")

    def _on_load_template(self):
        tname = self.tpl_combo.currentData()
        if not tname or tname not in SCHEMATIC_TEMPLATES: return
        sc = copy.deepcopy(SCHEMATIC_TEMPLATES[tname])
        sc["density"] = str(self.density_combo.currentData() or "dense")
        self.canvas.set_schematic(sc, push_undo=True)
        (self.btn_long if sc["direction"] == "Long" else self.btn_short).setChecked(True)
        self.tpl_combo.blockSignals(True); self.tpl_combo.setCurrentIndex(0); self.tpl_combo.blockSignals(False)
        self._return_to_move()

    def _on_selection_changed(self, kind: str, idx: int):
        sc = self.canvas.schematic()
        is_ema = kind == "ema" and 0 <= idx < len(sc["emas"])
        is_candle = kind == "candle" and 0 <= idx < len(sc["candles"])
        is_leg = kind == "leg" and 0 <= idx < max(0, len(sc.get("path") or []) - 1)
        self.ema_period_lbl.setVisible(is_ema); self.ema_period_spin.setVisible(is_ema)
        self.btn_toggle_hv.setVisible(is_candle and self._active_stage == "details")
        self.wave_lbl_hdr.setVisible(is_leg); self.wave_label_edit.setVisible(is_leg)
        self.btn_leg_hv.setVisible(is_leg); self.btn_split_leg.setVisible(is_leg)

        if is_leg:
            self.move_lbl.setText(f"LEG {idx + 1} MOVE:"); self.move_lbl.setStyleSheet("color: #38BDF8; font-size: 10px; font-weight: 800; background: transparent;")
            st = (sc.get("leg_styles") or [])[idx] if idx < len(sc.get("leg_styles") or []) else sc.get("move_style", "regular")
            self._set_combo(self.style_combo, st)
            lhv = bool((sc.get("leg_hv") or [])[idx]) if idx < len(sc.get("leg_hv") or []) else False
            self.btn_leg_hv.setText("Unmark Leg HV (V)" if lhv else "Leg High Vol (V)")
            self._set_edit(self.wave_label_edit, (sc.get("leg_labels") or [])[idx] if idx < len(sc.get("leg_labels") or []) else "")
        else:
            self.move_lbl.setText("DEFAULT MOVE:"); self.move_lbl.setStyleSheet("color: #8E8E93; font-size: 10px; font-weight: 800; background: transparent;")
            self._set_combo(self.style_combo, sc.get("move_style", "regular"))

        can_del = bool(kind) and idx >= 0 and kind != "leg" and not (self._active_stage == "details" and kind == "candle")
        self.btn_delete_sel.setEnabled(can_del)
        nice = {"candle": "Candle", "level": "Level", "zone": "Zone", "ema": "EMA", "marker_dot": "Marker", "marker_tag": "Marker", "wave_pivot": "Pivot"}.get(kind, "Item")
        self.btn_delete_sel.setText(f"Delete {nice}" if can_del else "Delete Item")

        if is_candle:
            self.btn_toggle_hv.setText("Unmark High Vol (V)" if sc["candles"][idx].get("hv", False) else "Mark High Vol (V)")
        if kind in ("marker_dot", "marker_tag") and 0 <= idx < len(sc["markers"]):
            self._set_edit(self.det_label_edit, sc["markers"][idx].get("label", ""))
        elif is_ema:
            em = sc["emas"][idx]; self._set_edit(self.lvl_label_edit, em.get("label", ""))
            self.ema_period_spin.blockSignals(True); self.ema_period_spin.setValue(int(em.get("period", 9))); self.ema_period_spin.blockSignals(False)
            self._set_combo(self.color_combo, em.get("color", "orange"))
        elif kind in ("level", "zone"):
            arr = "levels" if kind == "level" else "zones"
            if 0 <= idx < len(sc[arr]):
                self._set_edit(self.lvl_label_edit, sc[arr][idx].get("label", ""))
                self._set_combo(self.color_combo, sc[arr][idx].get("color", "gold"))

    def _on_build_from_sequence(self):
        txt = self.seq_edit.text().strip()
        if not txt: return
        sc = build_schematic_from_description(txt, default_direction=("Long" if self.btn_long.isChecked() else "Short"), density=str(self.density_combo.currentData() or "dense"), canvas_px=self.canvas._current_price_width(), default_style=str(self.style_combo.currentData() or "regular"))
        self.canvas.set_schematic(sc, push_undo=True)
        (self.btn_long if sc["direction"] == "Long" else self.btn_short).setChecked(True)
        self._return_to_move()

    def _on_save(self):
        self._result_schematic = self.canvas.schematic(); self.accept()

    def result_schematic(self) -> dict | None:
        return self._result_schematic

    def _return_to_move(self):
        self._stage_tool_btns[self._active_stage]["move"].setChecked(True); self.canvas.set_tool("move")

    def _on_add_ema(self):
        self._return_to_move(); self.canvas.add_ema(9, "9 EMA", "orange")

    def _on_level_preset_picked(self):
        data = self.lvl_preset_combo.currentData()
        if not isinstance(data, tuple) or len(data) != 3: return
        p_lbl, p_col, p_sty = data
        self._stage_tool_btns["levels"]["level"].setChecked(True); self.canvas.set_tool("level")
        self.lvl_label_edit.blockSignals(True); self.lvl_label_edit.setText(p_lbl); self.lvl_label_edit.blockSignals(False); self.canvas.set_active_label(p_lbl)
        if (ci := self.color_combo.findData(p_col)) >= 0: self.color_combo.blockSignals(True); self.color_combo.setCurrentIndex(ci); self.color_combo.blockSignals(False)
        self.canvas.set_active_color(p_col); self.canvas.set_active_line_style(p_sty)
        self.lvl_preset_combo.blockSignals(True); self.lvl_preset_combo.setCurrentIndex(0); self.lvl_preset_combo.blockSignals(False)

def compute_ema_points(candles: list[dict], period: int = 9) -> list[tuple[float, float]]:
    if len(candles) < 2:
        return []
    ordered = sorted(candles, key=lambda c: float(c["x"]))
    k = 2.0 / (float(max(2, min(100, int(period)))) + 1.0)
    ema = float(ordered[0]["c"])
    pts = [(float(ordered[0]["x"]), ema)]
    for cd in ordered[1:]:
        ema = float(cd["c"]) * k + ema * (1.0 - k)
        pts.append((float(cd["x"]), ema))
    return pts


def _detect_leg_style(cl: str, default_style: str = "regular") -> str:
    if any(k in cl for k in ("no pullback", "no pullbacks", "without pullback", "straight", "clean", "impulsive", "impulse", "displacement", "vertical", "one-way", "aggressive", "sharp", "fast")):
        return "clean"
    if any(k in cl for k in ("overlap", "choppy", "grind", "grinding", "sloppy", "corrective", "staircase", "two-sided", "messy", "channel", "slow")):
        return "overlap"
    if any(k in cl for k in ("regular", "normal", "small pullback", "occasional pullback", "healthy", "organic")):
        return "regular"
    return default_style


def _parse_fib_spec(clause: str) -> tuple[float, float, str] | None:
    clause = re.sub(r"\d+(?:\.\d+)?\s*%?\s*overlap\w*", "", clause)
    m = re.search(r"(\d+(?:\.\d+)?)\s*(?:-|–|to)\s*(\d+(?:\.\d+)?)\s*%?", clause)
    if m:
        a, b = float(m.group(1)), float(m.group(2))
        if 5.0 <= a <= 120.0 and 5.0 <= b <= 120.0:
            lo, hi = sorted((a, b))
            return lo / 100.0, hi / 100.0, f"{m.group(1)}–{m.group(2)}%"
    m1 = re.search(r"(\d+(?:\.\d+)?)\s*%", clause)
    if m1:
        v = float(m1.group(1))
        if 5.0 <= v <= 120.0:
            return v / 100.0, v / 100.0, f"{m1.group(1)}%"
    if any(k in clause for k in ("deep retrace", "deep pullback", "deep dip")):
        return 0.618, 0.786, "61.8–78.6%"
    if any(k in clause for k in ("shallow retrace", "shallow pullback", "fail to rotate", "weak bounce", "weak pullback")):
        return 0.30, 0.42, "38.2%"
    return None


def _split_sequence_clauses(text: str) -> list[str]:
    cleaned = re.sub(r"[→=>]+", ",", text.strip())
    cleaned = re.sub(r"\band\s+then\b|\bthen\b|\bfollowed\s+by\b|\binto\s+a\b|\binto\b|;", ",", cleaned, flags=re.IGNORECASE)
    parts = [p.strip() for p in re.split(r"[,.\n]+", cleaned) if p.strip()]
    merged: list[str] = []
    for part in parts:
        if merged and re.search(r"\d$", merged[-1]) and re.match(r"^\d", part):
            merged[-1] = f"{merged[-1]}.{part}"
        else:
            merged.append(part)
    return merged


def build_schematic_from_description(text: str, default_direction: str = "Long", density: str = "dense", canvas_px: float = 1500.0, default_style: str = "regular") -> dict:
    clauses = _split_sequence_clauses(text)
    if not clauses:
        return default_schematic_for_title("")

    raw_steps: list[dict] = [{"x": 0.0, "p": 100.0, "hv": False, "style": default_style}]
    cur_x, cur_p = 0.0, 100.0
    swing_highs: list[tuple[float, float]] = [(0.0, 100.0)]
    swing_lows: list[tuple[float, float]] = [(0.0, 100.0)]
    last_leg: dict = {"dir": None, "start_x": 0.0, "start_p": 100.0, "end_x": 0.0, "end_p": 100.0}
    impulse_leg: dict | None = None
    bos_events: list[dict] = []
    zone_events: list[dict] = []
    level_events: list[dict] = []
    last_retrace_info: dict | None = None
    inferred_dir: str | None = None

    def _add_leg(dx: float, target_p: float, hv: bool = False, mark_impulse: bool = False, style: str | None = None) -> None:
        nonlocal cur_x, cur_p, last_leg, impulse_leg
        st = style if style in VALID_MOVE_STYLES else default_style
        vel_mult = 0.65 if st == "clean" else (1.28 if st == "overlap" else 1.0)
        sx, sp = cur_x, cur_p
        cur_x += dx * vel_mult
        cur_p = target_p
        raw_steps.append({"x": cur_x, "p": cur_p, "hv": hv, "style": st})
        d = "up" if cur_p > sp else ("down" if cur_p < sp else last_leg["dir"])
        last_leg = {"dir": d, "start_x": sx, "start_p": sp, "end_x": cur_x, "end_p": cur_p}
        if d == "up":
            swing_highs.append((cur_x, cur_p))
        elif d == "down":
            swing_lows.append((cur_x, cur_p))
        if mark_impulse:
            impulse_leg = dict(last_leg)

    for idx, raw_cl in enumerate(clauses):
        cl = raw_cl.lower()
        is_hv = any(k in cl for k in ("high vol", "hvr", "heavy vol", "volume spike", "climax", "strong vol", "big vol", "absorption"))
        has_bos = any(k in cl for k in ("bos", "break of structure", "choch", "mss", "breakout", "breaks prior", "breaks above", "breaks below", "break above", "break below"))
        is_retrace = any(k in cl for k in ("retrace", "pullback", "pull back", "pb", "retest", "correction", "dip", "bounce", "fvg", "imbalance", "gap"))
        is_box = any(k in cl for k in ("box", "range", "consolidat", "chop", "sideways", "base", "flag"))
        is_sweep = any(k in cl for k in ("sweep", "stop hunt", "liquidity grab", "fakeout", "failed break", "trap"))
        is_dbl_top = any(k in cl for k in ("double top", "m top", "m-top"))
        is_dbl_bot = any(k in cl for k in ("double bottom", "w bottom", "w-bottom"))
        explicit_up = any(k in cl for k in ("up", "rally", "bull", "higher high", "pump", "squeeze", "break above", "breaks above"))
        explicit_dn = any(k in cl for k in ("down", "drop", "sell", "bear", "lower low", "dump", "flush", "break below", "breaks below"))
        is_cont = any(k in cl for k in ("continuation", "expand", "expansion", "target", "run"))
        leg_st = _detect_leg_style(cl, default_style)
        fib = _parse_fib_spec(cl)

        # Standalone indicator-only clauses (e.g. '9 EMA', 'VWAP') don't add price legs
        if re.fullmatch(r"(\d+\s*ema|ema|vwap|pdh|pdl|poc|vah|val|high\s*vol\w*)", cl.strip()):
            if is_hv and raw_steps:
                raw_steps[-1]["hv"] = True
            continue

        if is_dbl_top:
            ref_x, ref_p = max(swing_highs[-3:], key=lambda t: t[1])
            _add_leg(0.9, ref_p - 16.0); _add_leg(0.9, ref_p - 1.0, hv=is_hv)
            level_events.append({"x1": ref_x, "x2": cur_x + 0.8, "p": ref_p, "label": "Double Top", "color": "red", "style": "dashed"})
            continue

        if is_dbl_bot:
            ref_x, ref_p = min(swing_lows[-3:], key=lambda t: t[1])
            _add_leg(0.9, ref_p + 16.0); _add_leg(0.9, ref_p + 1.0, hv=is_hv)
            level_events.append({"x1": ref_x, "x2": cur_x + 0.8, "p": ref_p, "label": "Double Bottom", "color": "green", "style": "dashed"})
            continue

        if is_box and not has_bos:
            box_h = max(14.0, abs(last_leg["end_p"] - last_leg["start_p"]) * 0.42 if last_leg["dir"] else 18.0)
            top_p, bot_p = cur_p + box_h * 0.5, cur_p - box_h * 0.5
            bx0 = cur_x
            if last_leg["dir"] == "down":
                _add_leg(0.7, top_p); _add_leg(0.7, bot_p); _add_leg(0.7, top_p - box_h * 0.06); _add_leg(0.7, bot_p + box_h * 0.06, hv=is_hv)
            else:
                _add_leg(0.7, bot_p); _add_leg(0.7, top_p); _add_leg(0.7, bot_p + box_h * 0.06); _add_leg(0.7, top_p - box_h * 0.06, hv=is_hv)
            zone_events.append({"x1": bx0, "x2": cur_x, "p1": top_p, "p2": bot_p, "label": "BOX", "color": "cyan"})
            continue

        if is_sweep:
            cl_nv = re.sub(r"high\s+vol\w*", "", cl)
            sweep_dn = any(k in cl_nv for k in ("low", "bottom", "down", "sell", "ssl", "pdl"))
            sweep_up = any(k in cl_nv for k in ("high", "top", "up", "buy", "bsl", "pdh", "longs"))
            go_up = sweep_up and not sweep_dn if (sweep_up or sweep_dn) else (last_leg["dir"] == "up")
            if go_up:
                ref_x, ref_p = max(swing_highs[-3:], key=lambda t: t[1])
                _add_leg(0.75, ref_p + 10.0, hv=is_hv); _add_leg(0.65, ref_p - 12.0)
                level_events.append({"x1": ref_x, "x2": cur_x + 0.6, "p": ref_p, "label": "Sweep High", "color": "cyan", "style": "dashed"})
            else:
                ref_x, ref_p = min(swing_lows[-3:], key=lambda t: t[1])
                _add_leg(0.75, ref_p - 10.0, hv=is_hv); _add_leg(0.65, ref_p + 12.0)
                level_events.append({"x1": ref_x, "x2": cur_x + 0.6, "p": ref_p, "label": "Sweep Low", "color": "cyan", "style": "dashed"})
            continue

        if (is_retrace or fib is not None) and not has_bos and not (explicit_up and explicit_dn):
            ref = impulse_leg if (impulse_leg is not None and idx >= 2 and (fib is not None or "fvg" in cl)) else last_leg
            if ref["dir"] is None:
                _add_leg(1.4, cur_p - 32.0, hv=is_hv)
                continue
            leg_span = max(8.0, abs(ref["end_p"] - ref["start_p"]))
            is_fvg = any(k in cl for k in ("fvg", "imbalance", "gap")) and fib is None
            lo_f, hi_f, fib_lbl = (0.42, 0.58, "FVG") if is_fvg else (fib if fib is not None else (0.50, 0.50, "50%"))
            hit_f = 0.63 if (abs(lo_f - 0.50) < 0.03 and abs(hi_f - 0.786) < 0.03) else (lo_f + hi_f) * 0.5
            if ref["dir"] == "up":
                target_p = ref["end_p"] - leg_span * hit_f
                z_top, z_bot = ref["end_p"] - leg_span * lo_f, ref["end_p"] - leg_span * hi_f
            else:
                target_p = ref["end_p"] + leg_span * hit_f
                z_bot, z_top = ref["end_p"] + leg_span * lo_f, ref["end_p"] + leg_span * hi_f
            rx0 = cur_x
            _add_leg(1.35, target_p, hv=is_hv, style=leg_st)
            if hi_f - lo_f > 0.02:
                zone_events.append({
                    "x1": max(ref["end_x"] - 0.3, rx0 - 0.2),
                    "x2": cur_x + 0.75,
                    "p1": max(z_top, z_bot),
                    "p2": min(z_top, z_bot),
                    "label": fib_lbl,
                    "color": "purple" if is_fvg else "gold",
                })
            elif idx == len(clauses) - 1 or "retest" in cl:
                level_events.append({"x1": max(ref["start_x"], rx0 - 0.4), "x2": cur_x + 0.65, "p": target_p, "label": fib_lbl, "color": "gold", "style": "dashed"})
            last_retrace_info = {"x": cur_x, "p": target_p, "label": f"Trigger in {fib_lbl}" if hi_f - lo_f > 0.02 else f"{fib_lbl} retest", "impulse": dict(ref)}
            continue

        if explicit_up and not explicit_dn:
            move_dir = "up"
        elif explicit_dn and not explicit_up:
            move_dir = "down"
        elif has_bos:
            move_dir = "up" if last_leg["dir"] == "down" else ("down" if last_leg["dir"] == "up" else ("up" if default_direction == "Long" else "down"))
        elif is_cont and impulse_leg is not None:
            move_dir = str(impulse_leg["dir"] or "up")
        else:
            move_dir = "up" if (last_leg["dir"] == "down" or default_direction == "Long") else "down"

        if has_bos and len(raw_steps) == 1:
            if move_dir == "up":
                _add_leg(0.9, cur_p + 18.0); _add_leg(0.8, cur_p - 26.0)
            else:
                _add_leg(0.9, cur_p - 18.0); _add_leg(0.8, cur_p + 26.0)

        if last_leg["dir"] == move_dir and len(raw_steps) >= 3:
            dip = max(10.0, abs(last_leg["end_p"] - last_leg["start_p"]) * 0.48)
            _add_leg(0.85, cur_p - dip if move_dir == "up" else cur_p + dip)

        if has_bos:
            if move_dir == "up":
                inferred_dir = "Long"
                bos_x, bos_p = max(swing_highs, key=lambda t: t[1])
                target_p = bos_p + max(18.0, abs(bos_p - cur_p) * 0.48)
                _add_leg(1.75, target_p, hv=is_hv, mark_impulse=True, style=leg_st)
                bos_events.append({"x1": bos_x, "x2": cur_x + 1.5, "p": bos_p, "label": "BOS"})
            else:
                inferred_dir = "Short"
                bos_x, bos_p = min(swing_lows, key=lambda t: t[1])
                target_p = bos_p - max(18.0, abs(cur_p - bos_p) * 0.48)
                _add_leg(1.75, target_p, hv=is_hv, mark_impulse=True, style=leg_st)
                bos_events.append({"x1": bos_x, "x2": cur_x + 1.5, "p": bos_p, "label": "BOS"})
        else:
            step_mag = 36.0 if len(raw_steps) <= 1 else max(26.0, abs(last_leg["end_p"] - last_leg["start_p"]) * 1.15)
            if is_cont and impulse_leg is not None:
                imp_span = max(28.0, abs(impulse_leg["end_p"] - impulse_leg["start_p"]))
                target_p = (impulse_leg["end_p"] + imp_span * 0.25) if move_dir == "up" else (impulse_leg["end_p"] - imp_span * 0.25)
            elif "lower low" in cl:
                target_p = min(swing_lows, key=lambda t: t[1])[1] - 12.0
            elif "higher high" in cl:
                target_p = max(swing_highs, key=lambda t: t[1])[1] + 12.0
            else:
                target_p = cur_p + step_mag if move_dir == "up" else cur_p - step_mag
            _add_leg(1.5, target_p, hv=is_hv, mark_impulse=(impulse_leg is None and len(raw_steps) >= 2), style=leg_st)

    if last_retrace_info is not None and last_retrace_info["x"] == cur_x:
        imp = last_retrace_info["impulse"]
        imp_dir = imp.get("dir")
        inferred_dir = "Long" if imp_dir == "up" else ("Short" if imp_dir == "down" else inferred_dir)
        bounce = max(8.0, abs(imp["end_p"] - imp["start_p"]) * 0.16)
        _add_leg(0.45, cur_p + bounce if imp_dir == "up" else cur_p - bounce)

    if inferred_dir is None:
        d_src = (impulse_leg or last_leg).get("dir")
        inferred_dir = "Long" if d_src == "up" else ("Short" if d_src == "down" else default_direction)

    max_x = max(1.0, cur_x)
    all_ps = [s["p"] for s in raw_steps] + [b["p"] for b in bos_events] + [lv["p"] for lv in level_events]
    for z in zone_events:
        all_ps.extend([z["p1"], z["p2"]])
    p_min, p_max = min(all_ps), max(all_ps)
    p_span = max(10.0, p_max - p_min)
    map_x = lambda xv: round(0.04 + (max(0.0, min(max_x, xv)) / max_x) * 0.88, 4)
    map_y = lambda pv: round(0.84 - ((pv - p_min) / p_span) * 0.68, 4)

    pivots = [[map_x(s["x"]), map_y(s["p"])] for s in raw_steps]
    hv_spans = [[map_x(raw_steps[i - 1]["x"]), map_x(raw_steps[i]["x"])] for i in range(1, len(raw_steps)) if raw_steps[i]["hv"]]
    leg_styles = [str(s.get("style") or default_style) for s in raw_steps[1:]]
    candles = swing_points_to_candles(pivots, target_count=0, density=density, canvas_px=canvas_px, move_style=default_style, leg_styles=leg_styles)
    if candles:
        for i in range(1, len(raw_steps)):
            if raw_steps[i]["hv"]:
                xa, xb = map_x(raw_steps[i - 1]["x"]), map_x(raw_steps[i]["x"])
                seg = [ci for ci, c in enumerate(candles) if xa <= c["x"] <= xb]
                if seg:
                    ranked = sorted(seg, key=lambda ci: abs(candles[ci]["c"] - candles[ci]["o"]), reverse=True)
                    for ci in ranked[: max(3, min(7, len(ranked) // 6 or 3))]:
                        cd = candles[ci]
                        cd["hv"] = True
                        cd["vol"] = _hv_vol(cd["o"], cd["h"], cd["l"], cd["c"], ci)

    levels = [{"x1": map_x(b["x1"]), "x2": min(0.94, map_x(min(max_x, b["x2"]))), "y": map_y(b["p"]), "label": b["label"], "color": "cyan", "style": "dashed"} for b in bos_events]
    for lv in level_events:
        levels.append({"x1": map_x(lv["x1"]), "x2": min(0.94, map_x(min(max_x, lv["x2"]))), "y": map_y(lv["p"]), "label": lv["label"], "color": lv["color"], "style": lv["style"]})
    low_t = text.lower()
    if "vwap" in low_t:
        levels.append({"x1": 0.06, "x2": 0.92, "y": 0.50, "label": "VWAP", "color": "purple", "style": "solid"})
    if "pdh" in low_t:
        levels.append({"x1": 0.06, "x2": 0.92, "y": 0.22, "label": "PDH", "color": "cyan", "style": "dashed"})
    if "pdl" in low_t:
        levels.append({"x1": 0.06, "x2": 0.92, "y": 0.78, "label": "PDL", "color": "cyan", "style": "dashed"})
    if "poc" in low_t:
        levels.append({"x1": 0.06, "x2": 0.92, "y": 0.52, "label": "POC", "color": "orange", "style": "dashed"})

    zones = []
    for z in zone_events:
        y1, y2 = sorted((map_y(z["p1"]), map_y(z["p2"])))
        zones.append({"x1": map_x(z["x1"]), "y1": y1, "x2": min(0.94, map_x(min(max_x, z["x2"]))), "y2": max(y1 + 0.04, y2), "label": z["label"], "color": z["color"]})

    markers = []
    if last_retrace_info is not None:
        imp = last_retrace_info["impulse"]
        ex, ey = map_x(last_retrace_info["x"]), map_y(last_retrace_info["p"])
        sx, sy = map_x(imp["start_x"]), map_y(imp["start_p"])
        tx, ty = map_x(imp["end_x"]), map_y(imp["end_p"])
        is_long = inferred_dir == "Long"
        markers.extend([
            {"kind": "entry", "x": ex, "y": ey, "lx": min(0.88, ex + 0.08) if ex < 0.78 else max(0.14, ex - 0.14), "ly": max(0.10, min(0.90, ey)), "label": last_retrace_info["label"]},
            {"kind": "stop", "x": sx, "y": min(0.93, sy + 0.03) if is_long else max(0.07, sy - 0.03), "lx": min(0.86, sx + 0.14), "ly": min(0.92, sy + 0.08) if is_long else max(0.08, sy - 0.08), "label": "Below BOS origin" if is_long else "Above BOS origin"},
            {"kind": "target", "x": tx, "y": ty, "lx": min(0.86, tx + 0.12) if tx < 0.72 else max(0.14, tx - 0.14), "ly": max(0.08, ty - 0.05) if is_long else min(0.92, ty + 0.05), "label": "Prior swing high" if is_long else "Prior swing low"},
        ])

    emas = []
    if (em := re.search(r"(\d+)\s*ema", low_t)):
        per = max(2, min(100, int(em.group(1))))
        emas.append({"period": per, "label": f"{per} EMA", "color": "orange"})
    elif "ema" in low_t:
        emas.append({"period": 9, "label": "9 EMA", "color": "orange"})

    return {"direction": inferred_dir, "density": density, "move_style": default_style, "leg_styles": leg_styles, "path": pivots, "hv_xs": [], "hv_spans": hv_spans, "manual_candles": False, "candles": candles, "levels": levels, "zones": zones, "markers": markers, "emas": emas}
