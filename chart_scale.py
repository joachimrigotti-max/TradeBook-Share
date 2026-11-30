from __future__ import annotations

import json
import math
import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QImage

import database
import v40_data

_SCALE_SCHEMA_READY = False


def init_scale_schema() -> None:
    global _SCALE_SCHEMA_READY
    if _SCALE_SCHEMA_READY:
        return
    v40_data.init_v40_schema()
    with database.get_conn() as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS image_scales (
                image_id INTEGER PRIMARY KEY,
                mode TEXT NOT NULL DEFAULT 'log',
                slope REAL NOT NULL,
                intercept REAL NOT NULL,
                y_top_price REAL,
                y_bot_price REAL,
                decimals INTEGER NOT NULL DEFAULT 2,
                source TEXT NOT NULL DEFAULT 'ocr',
                inliers INTEGER NOT NULL DEFAULT 0,
                x_meta_json TEXT DEFAULT '{}'
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS spatial_confluences (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                image_id INTEGER NOT NULL,
                trade_id INTEGER DEFAULT NULL,
                annotation_id TEXT NOT NULL,
                confluence_id INTEGER DEFAULT NULL,
                confluence_name TEXT NOT NULL,
                price REAL DEFAULT NULL,
                entry_price REAL DEFAULT NULL,
                stop_price REAL DEFAULT NULL,
                direction TEXT DEFAULT '',
                position_raw TEXT DEFAULT '',
                trade_role TEXT DEFAULT '',
                dist_pts REAL DEFAULT NULL,
                dist_r REAL DEFAULT NULL
            )
            """
        )
    _SCALE_SCHEMA_READY = True


def get_default_scale_mode() -> str:
    m = (database.get_setting("default_chart_scale", "log") or "log").strip().lower()
    return "linear" if m == "linear" else "log"


def get_at_entry_tolerance() -> float:
    try:
        v = float(database.get_setting("confluence_at_tol_pts", "1.5") or "1.5")
        return max(0.0, v)
    except Exception:
        return 1.5


# ── Scale Math (Log & Linear) ────────────────────────────────────────────────

def _val_transform(price: float, mode: str) -> float:
    if mode == "log":
        if price <= 0:
            raise ValueError("Log scale requires positive prices.")
        return math.log(price)
    return float(price)


def _val_inverse(val: float, mode: str) -> float:
    if mode == "log":
        return math.exp(val)
    return float(val)


def make_scale_from_two_points(
    y1_norm: float,
    p1: float,
    y2_norm: float,
    p2: float,
    mode: str = "log",
    decimals: int | None = None,
    source: str = "manual",
) -> dict:
    if abs(y2_norm - y1_norm) < 1e-6:
        raise ValueError("Calibration points must be at different vertical heights.")
    if abs(p2 - p1) < 1e-9:
        raise ValueError("Calibration prices must be different.")
    if mode == "log" and (p1 <= 0 or p2 <= 0):
        mode = "linear"
    v1 = _val_transform(p1, mode)
    v2 = _val_transform(p2, mode)
    slope = (v2 - v1) / (y2_norm - y1_norm)
    intercept = v1 - slope * y1_norm
    if decimals is None:
        decimals = infer_decimals_from_prices([p1, p2])
    top_p = _val_inverse(intercept, mode)
    bot_p = _val_inverse(slope * 1.0 + intercept, mode)
    return {
        "mode": mode,
        "slope": float(slope),
        "intercept": float(intercept),
        "y_top_price": float(top_p),
        "y_bot_price": float(bot_p),
        "decimals": int(decimals),
        "source": source,
        "inliers": 2,
    }


def y_to_price(scale: dict | None, y_norm: float) -> float | None:
    if not scale:
        return None
    try:
        mode = scale.get("mode", "log")
        val = float(scale["slope"]) * float(y_norm) + float(scale["intercept"])
        p = _val_inverse(val, mode)
        if not math.isfinite(p):
            return None
        return round(p, int(scale.get("decimals", 2)))
    except Exception:
        return None


def price_to_y(scale: dict | None, price: float) -> float | None:
    if not scale:
        return None
    try:
        slope = float(scale["slope"])
        if abs(slope) < 1e-12:
            return None
        v = _val_transform(float(price), scale.get("mode", "log"))
        return (v - float(scale["intercept"])) / slope
    except Exception:
        return None


def convert_scale_mode(scale: dict, new_mode: str) -> dict:
    """Switch an existing calibrated scale cleanly between Log and Linear preserving top & bottom prices."""
    new_mode = "linear" if new_mode == "linear" else "log"
    p_top = y_to_price(scale, 0.1)
    p_bot = y_to_price(scale, 0.9)
    if p_top is None or p_bot is None or abs(p_top - p_bot) < 1e-9:
        return dict(scale)
    out = make_scale_from_two_points(
        0.1, p_top, 0.9, p_bot, mode=new_mode, decimals=scale.get("decimals", 2), source=scale.get("source", "manual")
    )
    out["inliers"] = scale.get("inliers", 2)
    return out


def infer_decimals_from_prices(prices: list[float]) -> int:
    max_d = 0
    for p in prices:
        s = f"{p:.6f}".rstrip("0").rstrip(".")
        if "." in s:
            max_d = max(max_d, len(s.split(".")[1]))
    if max_d > 0:
        return min(max_d, 5)
    if prices and max(abs(x) for x in prices) < 10.0:
        return 5
    return 2


def format_price(price: float | None, decimals: int = 2) -> str:
    if price is None:
        return ""
    d = max(0, min(5, int(decimals)))
    if abs(price) >= 1000.0:
        return f"{price:,.{d}f}"
    return f"{price:.{d}f}"


def parse_price_token(raw: str) -> tuple[float | None, int]:
    """Parse a TradingView Y-axis tick like '7,187.25' or '1.26450', rejecting times/percentages/text."""
    s = (raw or "").strip()
    if not s or ":" in s or "%" in s or "/" in s:
        return None, 0
    if re.search(r"[A-Za-z]", s):
        return None, 0
    cleaned = s.replace(",", "").replace(" ", "").replace("\u00a0", "")
    cleaned = re.sub(r"^[^\d\-\+\.]+|[^\d\.]+$", "", cleaned)
    if not cleaned or cleaned.count(".") > 1 or cleaned in ("-", "+", "."):
        return None, 0
    try:
        val = float(cleaned)
    except ValueError:
        return None, 0
    if not math.isfinite(val) or val <= 0:
        return None, 0
    dec = len(cleaned.split(".")[1]) if "." in cleaned else 0
    return val, dec


def fit_axis_ticks(
    ticks: list[dict],
    default_mode: str = "log",
    y_tol: float = 0.011,
) -> dict | None:
    """
    Robust RANSAC + Least-Squares fit over OCR-detected ticks [{'price': float, 'y': float, 'x': float, 'dec': int}].
    Automatically rejects colored last-price pills, countdowns, and lower indicator pane scales.
    """
    pts = [t for t in ticks if t.get("price") and t["price"] > 0 and 0.0 <= t["y"] <= 1.0]
    if len(pts) < 2:
        return None

    pts.sort(key=lambda t: t["y"])

    def _solve_mode(mode: str):
        best_inliers: list[dict] = []
        best_score = -1.0
        n = len(pts)
        for i in range(n):
            for j in range(i + 1, n):
                dy = pts[j]["y"] - pts[i]["y"]
                if dy < 0.04:
                    continue
                pi, pj = pts[i]["price"], pts[j]["price"]
                if pi <= pj:
                    continue
                if pi / pj > 50.0:
                    continue
                vi, vj = _val_transform(pi, mode), _val_transform(pj, mode)
                slope = (vj - vi) / dy
                intercept = vi - slope * pts[i]["y"]
                if slope >= 0:
                    continue

                inliers = []
                for k in range(n):
                    pk = pts[k]["price"]
                    if pk <= 0:
                        continue
                    vk = _val_transform(pk, mode)
                    y_pred = (vk - intercept) / slope
                    if abs(y_pred - pts[k]["y"]) <= y_tol:
                        inliers.append(pts[k])

                if len(inliers) < 2:
                    continue
                inliers.sort(key=lambda t: t["y"])
                dedup: list[dict] = []
                for item in inliers:
                    if not dedup or (abs(item["y"] - dedup[-1]["y"]) > 0.01 and item["price"] < dedup[-1]["price"]):
                        dedup.append(item)
                if len(dedup) < 2:
                    continue

                y_span = dedup[-1]["y"] - dedup[0]["y"]
                top_bonus = 0.6 if dedup[0]["y"] < 0.35 else 0.0
                score = len(dedup) * 2.0 + y_span * 3.0 + top_bonus
                if score > best_score:
                    best_score = score
                    best_inliers = dedup

        if len(best_inliers) < 2:
            return None

        ys = [t["y"] for t in best_inliers]
        vs = [_val_transform(t["price"], mode) for t in best_inliers]
        mean_y = sum(ys) / len(ys)
        mean_v = sum(vs) / len(vs)
        denom = sum((y - mean_y) ** 2 for y in ys)
        if denom < 1e-12:
            return None
        slope = sum((y - mean_y) * (v - mean_v) for y, v in zip(ys, vs)) / denom
        intercept = mean_v - slope * mean_y
        if slope >= 0:
            return None

        errs = [((v - intercept) / slope - y) ** 2 for y, v in zip(ys, vs)]
        rmse = math.sqrt(sum(errs) / len(errs))
        p_max = max(t["price"] for t in best_inliers)
        p_min = min(t["price"] for t in best_inliers)
        decs = [int(t.get("dec", 0)) for t in best_inliers]
        decimals = max(decs) if any(decs) else infer_decimals_from_prices([p_min, p_max])
        top_p = _val_inverse(intercept, mode)
        bot_p = _val_inverse(slope * 1.0 + intercept, mode)
        return {
            "mode": mode,
            "slope": float(slope),
            "intercept": float(intercept),
            "y_top_price": float(top_p),
            "y_bot_price": float(bot_p),
            "decimals": int(decimals),
            "source": "ocr",
            "inliers": len(best_inliers),
            "rmse": float(rmse),
            "ratio": p_max / max(1e-9, p_min),
        }

    fit_log = _solve_mode("log")
    fit_lin = _solve_mode("linear")
    if not fit_log and not fit_lin:
        return None
    if fit_log and not fit_lin:
        return fit_log
    if fit_lin and not fit_log:
        return fit_lin

    if fit_log["inliers"] >= 4 and fit_log["ratio"] >= 1.03:
        chosen = fit_log if fit_log["rmse"] <= fit_lin["rmse"] * 0.92 else (
            fit_lin if fit_lin["rmse"] <= fit_log["rmse"] * 0.92 else (fit_log if default_mode == "log" else fit_lin)
        )
    else:
        chosen = fit_log if default_mode == "log" else fit_lin
    return chosen


# ── Native macOS Apple Vision OCR Runner (Zero pip / Zero Xcode) ─────────────

_JXA_VISION_SCRIPT = """
ObjC.import('Foundation');
ObjC.import('Vision');

function run(argv) {
    if (!argv || argv.length < 1) return "[]";
    var url = $.NSURL.fileURLWithPath($(argv[0]));
    var req = $.VNRecognizeTextRequest.alloc.init;
    req.recognitionLevel = 0;
    req.usesLanguageCorrection = false;
    var handler = $.VNImageRequestHandler.alloc.initWithURLOptions(url, $({}));
    var err = Ref();
    var ok = handler.performRequestsError($([req]), err);
    if (!ok) return "[]";
    var results = req.results;
    var out = [];
    if (results) {
        var cnt = results.count;
        for (var i = 0; i < cnt; i++) {
            var obs = results.objectAtIndex(i);
            var cands = obs.topCandidates(1);
            if (!cands || cands.count === 0) continue;
            var str = ObjC.unwrap(cands.objectAtIndex(0).string);
            var bb = obs.boundingBox;
            out.push({
                text: str,
                x: bb.origin.x,
                y: bb.origin.y,
                w: bb.size.width,
                h: bb.size.height
            });
        }
    }
    return JSON.stringify(out);
}
"""


def _run_macos_vision_ocr(image_path: Path) -> list[dict]:
    if not shutil.which("osascript"):
        return []
    try:
        proc = subprocess.run(
            ["osascript", "-l", "JavaScript", "-e", _JXA_VISION_SCRIPT, str(image_path)],
            capture_output=True,
            text=True,
            timeout=10,
        )
        if proc.returncode != 0:
            return []
        raw = (proc.stdout or "").strip()
        if not raw:
            return []
        parsed = json.loads(raw)
        return parsed if isinstance(parsed, list) else []
    except Exception:
        return []


def auto_detect_chart_scale(full_image_path: Path, default_mode: str | None = None) -> dict | None:
    """
    Crops the right-hand Y-axis price strip from a lossless PNG, upscales 2x for crisp digit reading,
    runs Apple's native Vision OCR, and fits a Log/Linear price model.
    """
    if not full_image_path or not full_image_path.exists():
        return None
    img = QImage(str(full_image_path))
    if img.isNull() or img.width() < 200 or img.height() < 150:
        return None

    mode_pref = default_mode or get_default_scale_mode()
    w, h = img.width(), img.height()

    for strip_frac in (0.10, 0.14):
        strip_w = max(75, min(220, int(w * strip_frac)))
        crop_x = max(0, w - strip_w)
        crop = img.copy(crop_x, 0, w - crop_x, h)
        up = crop.scaled(
            crop.width() * 2,
            crop.height() * 2,
            Qt.AspectRatioMode.IgnoreAspectRatio,
            Qt.TransformationMode.SmoothTransformation,
        )
        tmp_path = None
        try:
            fd, tmp_name = tempfile.mkstemp(prefix="tb_axis_", suffix=".png")
            os.close(fd)
            tmp_path = Path(tmp_name)
            up.save(str(tmp_path), "PNG")
            obs_list = _run_macos_vision_ocr(tmp_path)
        finally:
            if tmp_path and tmp_path.exists():
                try:
                    tmp_path.unlink()
                except Exception:
                    pass

        ticks: list[dict] = []
        for o in obs_list:
            txt = str(o.get("text") or "").strip()
            price, dec = parse_price_token(txt)
            if price is None:
                continue
            y_center_top = 1.0 - (float(o.get("y", 0.0)) + float(o.get("h", 0.0)) / 2.0)
            x_center = float(o.get("x", 0.0)) + float(o.get("w", 0.0)) / 2.0
            ticks.append({"price": price, "y": y_center_top, "x": x_center, "dec": dec, "raw": txt})

        scale = fit_axis_ticks(ticks, default_mode=mode_pref)
        if scale is not None:
            return scale
    return None


# ── Persistence for Scales & Spatial Confluences ─────────────────────────────

def get_image_scale(image_id: int) -> dict | None:
    init_scale_schema()
    if not image_id or image_id <= 0:
        return None
    with database.get_conn() as conn:
        row = conn.execute("SELECT * FROM image_scales WHERE image_id = ?", (int(image_id),)).fetchone()
    return dict(row) if row else None


def save_image_scale(image_id: int, scale: dict) -> None:
    init_scale_schema()
    if not image_id or image_id <= 0 or not scale:
        return
    with database.get_conn() as conn:
        conn.execute(
            """
            INSERT INTO image_scales (image_id, mode, slope, intercept, y_top_price, y_bot_price, decimals, source, inliers, x_meta_json)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(image_id) DO UPDATE SET
                mode=excluded.mode, slope=excluded.slope, intercept=excluded.intercept,
                y_top_price=excluded.y_top_price, y_bot_price=excluded.y_bot_price,
                decimals=excluded.decimals, source=excluded.source,
                inliers=excluded.inliers, x_meta_json=excluded.x_meta_json
            """,
            (
                int(image_id),
                scale.get("mode", "log"),
                float(scale["slope"]),
                float(scale["intercept"]),
                scale.get("y_top_price"),
                scale.get("y_bot_price"),
                int(scale.get("decimals", 2)),
                scale.get("source", "ocr"),
                int(scale.get("inliers", 2)),
                json.dumps(scale.get("x_meta") or {}),
            ),
        )


def delete_image_scale(image_id: int) -> None:
    init_scale_schema()
    if image_id and image_id > 0:
        with database.get_conn() as conn:
            conn.execute("DELETE FROM image_scales WHERE image_id = ?", (int(image_id),))


# ── Trade-Relative Distance & Directional Role Math ──────────────────────────

def compute_spatial_metrics(
    level_price: float | None,
    trade: dict | None,
    at_tol_pts: float | None = None,
) -> dict:
    if level_price is None or not trade:
        return {
            "entry_price": None,
            "stop_price": None,
            "direction": "",
            "position_raw": "",
            "trade_role": "Unlinked",
            "dist_pts": None,
            "dist_r": None,
            "summary": "",
        }

    entry = trade.get("entry_price")
    stop = trade.get("stop_price")
    direction = (trade.get("direction") or "").strip()
    if entry is None:
        return {
            "entry_price": None,
            "stop_price": stop,
            "direction": direction,
            "position_raw": "",
            "trade_role": "Unlinked",
            "dist_pts": None,
            "dist_r": None,
            "summary": "",
        }

    entry_f = float(entry)
    stop_f = float(stop) if stop is not None else None
    lp = float(level_price)
    tol = get_at_entry_tolerance() if at_tol_pts is None else float(at_tol_pts)

    diff = lp - entry_f
    abs_diff = abs(diff)
    pos_raw = "At" if abs_diff <= tol else ("Above" if diff > 0 else "Below")

    is_short = direction.lower() == "short"
    signed_dir = (-diff) if is_short else diff

    if abs_diff <= tol:
        role = "At Entry"
    elif signed_dir > 0:
        role = "Ahead of Entry"
    else:
        role = "Behind Stop"

    dist_r = None
    if stop_f is not None and abs(entry_f - stop_f) > 1e-9:
        risk_pts = abs(entry_f - stop_f)
        dist_r = round(signed_dir / risk_pts, 2)

    pts_str = f"{abs_diff:.2f} pts"
    if role == "At Entry":
        summary = f"At Entry ({pts_str})"
    else:
        side_word = "ahead" if role == "Ahead of Entry" else "behind"
        r_part = f" · {abs(dist_r):.1f}R" if dist_r is not None else ""
        summary = f"{pts_str} {side_word}{r_part}"

    return {
        "entry_price": entry_f,
        "stop_price": stop_f,
        "direction": direction,
        "position_raw": pos_raw,
        "trade_role": role,
        "dist_pts": round(signed_dir, 4),
        "dist_r": dist_r,
        "summary": summary,
    }


def format_annotation_label_with_price(
    base_label: str,
    price: float | None,
    decimals: int = 2,
    trade: dict | None = None,
) -> str:
    clean_base = (base_label or "").strip()
    if price is None:
        return clean_base
    p_txt = format_price(price, decimals)
    m = compute_spatial_metrics(price, trade)
    if m["summary"]:
        return f"{clean_base} · {p_txt} ({m['summary']})" if clean_base else f"{p_txt} ({m['summary']})"
    return f"{clean_base} · {p_txt}" if clean_base else p_txt


def sync_spatial_confluences(image_id: int, trade: dict | None, annotations_list: list[dict]) -> None:
    init_scale_schema()
    if not image_id or image_id <= 0:
        return
    iid = int(image_id)
    tid = int(trade["id"]) if trade and trade.get("id") else None

    linked_cids: set[int] = set()
    rows_to_insert: list[tuple] = []

    for ann in annotations_list:
        cid = ann.get("confluence_id")
        cname = (ann.get("confluence_name") or "").strip()
        price = ann.get("price")
        if not cid and not cname:
            continue
        if cid:
            linked_cids.add(int(cid))
        m = compute_spatial_metrics(price, trade)
        rows_to_insert.append(
            (
                iid,
                tid,
                str(ann.get("id") or ""),
                int(cid) if cid else None,
                cname or (ann.get("base_label") or ann.get("label") or ""),
                float(price) if price is not None else None,
                m["entry_price"],
                m["stop_price"],
                m["direction"],
                m["position_raw"],
                m["trade_role"],
                m["dist_pts"],
                m["dist_r"],
            )
        )

    with database.get_conn() as conn:
        conn.execute("DELETE FROM spatial_confluences WHERE image_id = ?", (iid,))
        for r in rows_to_insert:
            conn.execute(
                """
                INSERT INTO spatial_confluences
                (image_id, trade_id, annotation_id, confluence_id, confluence_name, price,
                 entry_price, stop_price, direction, position_raw, trade_role, dist_pts, dist_r)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                r,
            )

    if linked_cids:
        cur_img = set(v40_data.get_image_confluence_ids(iid))
        if not linked_cids.issubset(cur_img):
            v40_data.set_image_confluences(iid, list(cur_img | linked_cids))
        if tid:
            cur_tr = set(v40_data.get_trade_confluence_ids(tid))
            if not linked_cids.issubset(cur_tr):
                v40_data.set_trade_confluences(tid, list(cur_tr | linked_cids))


def get_spatial_analytics_rows(playbook_id: int | None = None, include_subs: bool = True) -> list[dict]:
    init_scale_schema()
    with database.get_conn() as conn:
        pb_ids = v40_data._playbook_descendant_ids(conn, playbook_id, include_subs)
        rows = conn.execute(
            """
            SELECT sc.confluence_name, sc.trade_role, sc.dist_pts, sc.dist_r,
                   t.id AS tid, t.playbook_id, t.r_multiple, t.perfect_r
            FROM spatial_confluences sc
            JOIN trades t ON t.id = sc.trade_id
            WHERE sc.trade_role != '' AND sc.trade_role != 'Unlinked'
            """
        ).fetchall()

    buckets: dict[tuple[str, str], dict] = {}
    seen_trade_per_bucket: dict[tuple[str, str], set[int]] = {}
    for r in rows:
        if pb_ids is not None:
            pid = r["playbook_id"]
            if pid is None or int(pid) not in pb_ids:
                continue
        key = (str(r["confluence_name"]), str(r["trade_role"]))
        tid = int(r["tid"])
        seen = seen_trade_per_bucket.setdefault(key, set())
        if tid in seen:
            continue
        seen.add(tid)
        b = buckets.setdefault(key, {"name": key[0], "role": key[1], "actuals": [], "perfects": [], "pts": [], "rs": []})
        b["actuals"].append(float(r["r_multiple"] or 0.0))
        if r["perfect_r"] is not None:
            b["perfects"].append(float(r["perfect_r"]))
        if r["dist_pts"] is not None:
            b["pts"].append(abs(float(r["dist_pts"])))
        if r["dist_r"] is not None:
            b["rs"].append(abs(float(r["dist_r"])))

    out: list[dict] = []
    for b in buckets.values():
        n = len(b["actuals"])
        out.append(
            {
                "name": b["name"],
                "role": b["role"],
                "n": n,
                "avg_pts": (sum(b["pts"]) / len(b["pts"])) if b["pts"] else None,
                "avg_room_r": (sum(b["rs"]) / len(b["rs"])) if b["rs"] else None,
                "perfect_avg_r": (sum(b["perfects"]) / len(b["perfects"])) if b["perfects"] else None,
                "actual_avg_r": (sum(b["actuals"]) / n) if n else 0.0,
            }
        )
    out.sort(key=lambda r: (r["name"].lower(), r["role"]))
    return out
