from __future__ import annotations

import copy
import json
import re
import shutil
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import database
from setup_schematics import default_schematic_for_title, normalize_schematic, paint_schematic

DEFAULT_QUICK_LOG_CONFIG: dict = {
    "sections": [
        {
            "key": "entry", "title": "ENTRY TIMING", "enabled": True,
            "options": [
                {"label": "Anticipated / Early", "tone": "amber", "guardrail": "none", "auto_tag": "Anticipated", "tag_category": "Mistake", "review_tag": "Anticipated"},
                {"label": "Textbook", "tone": "green", "guardrail": "none", "auto_tag": "Waited for Trigger", "tag_category": "Strength", "review_tag": "Textbook"},
                {"label": "Late / Chased", "tone": "red", "guardrail": "none", "auto_tag": "Chased", "tag_category": "Mistake", "review_tag": "Chased"},
            ],
        },
        {
            "key": "stop", "title": "STOP & RISK INTEGRITY", "enabled": True,
            "options": [
                {"label": "Clean Stop", "tone": "green", "guardrail": "none", "auto_tag": "", "tag_category": "None", "review_tag": "Structural"},
                {"label": "Moved Stop", "tone": "red", "guardrail": "hard_breach", "auto_tag": "Moved Stop", "tag_category": "Mistake", "review_tag": "Moved/Ignored"},
                {"label": "Added to Loser", "tone": "red", "guardrail": "hard_breach", "auto_tag": "Added to Loser", "tag_category": "Mistake", "review_tag": "Moved/Ignored"},
                {"label": "Froze / Late Exit", "tone": "red", "guardrail": "hard_breach", "auto_tag": "Froze / Late Exit", "tag_category": "Mistake", "review_tag": "Moved/Ignored"},
            ],
        },
        {
            "key": "outcome", "title": "HOLD / OUTCOME", "enabled": True,
            "options": [
                {"label": "Target / Plan Held", "tone": "green", "guardrail": "none", "auto_tag": "", "tag_category": "None", "review_tag": "Target Hit"},
                {"label": "Cut Winner Early", "tone": "amber", "guardrail": "none", "auto_tag": "Cut Winner Early", "tag_category": "Mistake", "review_tag": "Cut Early"},
                {"label": "Normal -1R Loss", "tone": "blue", "guardrail": "post_loss", "auto_tag": "", "tag_category": "None", "review_tag": ""},
                {"label": "Rule-Breach Loss", "tone": "red", "guardrail": "hard_breach", "auto_tag": "Rule-Breach Loss", "tag_category": "Mistake", "review_tag": "Held Too Long"},
            ],
        },
    ]
}

LONDON_TZ = ZoneInfo("Europe/London")

QUOTE_TRIGGERS: list[tuple[str, str]] = [
    ("state_1", "Hunting / Flat (Home)"),
    ("state_2", "Stalking a Setup"),
    ("state_3", "Post-Loss (10m Reset)"),
    ("state_4", "Stop / Rule Breach"),
    ("state_5", "Past Cutoff (17:00 UK)"),
    ("any", "Any State (Global)"),
]
QUOTE_TRIGGER_LABELS: dict[str, str] = dict(QUOTE_TRIGGERS)


DEFAULT_DESK_QUOTES: list[tuple[str, str, str, str]] = [
    ("Only take your setups.", "Pax · Wait for the exact trigger, right in, right out.", "Discipline", "state_1"),
    ("Process, not money — hide P&L.", "Right in, right out. Execute the plan, not the balance.", "Execution", "state_2"),
    ("Accept less money today, or risk losing it all getting it back.", "Post-Loss Guardrail · 10-minute dopamine reset.", "Post-Loss", "state_3"),
    ("Stop breached — protect mental capital first.", "1-Strike Risk Integrity · Step away from the charts.", "Risk Integrity", "state_4"),
    ("Trade when it's good and you're good.", "17:00 UK Cutoff · Session closed. Review today's execution.", "Curfew", "state_5"),
]

_OLD_CAPS_MIGRATION = {
    "ONLY TAKE YOUR SETUPS.": DEFAULT_DESK_QUOTES[0],
    "PROCESS, NOT MONEY — HIDE P&L.  RIGHT IN, RIGHT OUT.": DEFAULT_DESK_QUOTES[1],
    "ACCEPT LESS MONEY TODAY, OR RISK LOSING IT ALL GETTING IT BACK.": DEFAULT_DESK_QUOTES[2],
    "STOP BREACHED — PROTECT MENTAL CAPITAL BEFORE ANYTHING ELSE.": DEFAULT_DESK_QUOTES[3],
    "TRADE WHEN IT'S GOOD AND YOU'RE GOOD (5PM CUTOFF).": DEFAULT_DESK_QUOTES[4],
}

TV_SNAPSHOT_RE = re.compile(r"(?:https?://)?(?:www\.)?tradingview\.com/x/([A-Za-z0-9]+)/?", re.IGNORECASE)


def london_now() -> datetime:
    return datetime.now(LONDON_TZ)


def london_today_str() -> str:
    return london_now().strftime("%Y-%m-%d")


def _backup_db_once_before_v5() -> None:
    if not database.DB_PATH.exists():
        return
    backup_dir = database.BASE_DIR / "backups"
    backup_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    dest = backup_dir / f"tradebook_pre_v5_{stamp}.db"
    if not dest.exists():
        shutil.copy2(database.DB_PATH, dest)


def init_desk_schema() -> None:
    with database.get_conn() as conn:
        has_quotes = conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name='quotes'"
        ).fetchone()
        if not has_quotes:
            _backup_db_once_before_v5()

        conn.executescript(
            "CREATE TABLE IF NOT EXISTS quotes ("
            "id INTEGER PRIMARY KEY AUTOINCREMENT, "
            "text TEXT NOT NULL, "
            "author TEXT DEFAULT '', "
            "category TEXT DEFAULT 'Discipline', "
            "state_key TEXT DEFAULT 'state_1', "
            "is_active INTEGER DEFAULT 1, "
            "created_at TEXT DEFAULT CURRENT_TIMESTAMP);"
            "CREATE TABLE IF NOT EXISTS desk_sessions ("
            "session_date TEXT PRIMARY KEY, "
            "locked_in INTEGER DEFAULT 0, "
            "pnl_hidden_confirmed INTEGER DEFAULT 0, "
            "patience_reps INTEGER DEFAULT 0, "
            "cooldown_until_utc TEXT DEFAULT '', "
            "cooldown_type TEXT DEFAULT '', "
            "cooldown_reason TEXT DEFAULT '', "
            "updated_at TEXT DEFAULT CURRENT_TIMESTAMP);"
        )

        database._ensure_column(conn, "trades", "live_capture_json", "TEXT DEFAULT ''")
        database._ensure_column(conn, "trades", "live_captured_at", "TEXT DEFAULT ''")
        database._ensure_column(conn, "playbooks", "schematic_json", "TEXT DEFAULT ''")

        conn.execute("UPDATE quotes SET state_key = 'state_1' WHERE state_key = 'custom'")

        conn.execute("CREATE TABLE IF NOT EXISTS app_settings (key TEXT PRIMARY KEY, value TEXT DEFAULT '')")
        row_s = conn.execute("SELECT value FROM app_settings WHERE key = 'desk_quotes_seeded'").fetchone()
        seeded = row_s["value"] if row_s else "0"
        if seeded != "1":
            cnt = conn.execute("SELECT COUNT(*) FROM quotes").fetchone()[0]
            if cnt == 0:
                for txt, author, cat, skey in DEFAULT_DESK_QUOTES:
                    conn.execute(
                        "INSERT INTO quotes (text, author, category, state_key, is_active) VALUES (?, ?, ?, ?, 1)",
                        (txt, author, cat, skey),
                    )
            conn.execute("INSERT OR REPLACE INTO app_settings (key, value) VALUES ('desk_quotes_seeded', '1')")
        conn.execute("INSERT OR IGNORE INTO app_settings (key, value) VALUES ('desk_quotes_enabled', '1')")
        conn.execute("INSERT OR IGNORE INTO app_settings (key, value) VALUES ('desk_quotes_rotate_mins', '0')")


def get_playbook_schematic(playbook_id: int) -> dict | None:
    init_desk_schema()
    with database.get_conn() as conn:
        row = conn.execute("SELECT schematic_json FROM playbooks WHERE id = ?", (int(playbook_id),)).fetchone()
    if not row or not (row["schematic_json"] or "").strip():
        return None
    try:
        parsed = json.loads(row["schematic_json"])
        return parsed if isinstance(parsed, dict) else None
    except Exception:
        return None


def save_playbook_schematic(playbook_id: int, schematic: dict | None, pin_to_playbook: bool = True) -> int | None:
    init_desk_schema()
    payload = json.dumps(schematic, ensure_ascii=False) if isinstance(schematic, dict) else ""
    with database.get_conn() as conn:
        conn.execute("UPDATE playbooks SET schematic_json = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?", (payload, int(playbook_id)))
    return render_and_pin_schematic_blueprint(int(playbook_id), schematic) if (pin_to_playbook and isinstance(schematic, dict)) else None


def render_and_pin_schematic_blueprint(playbook_id: int, schematic: dict | None = None, force_new: bool = False) -> int | None:
    pb = database.get_playbook(int(playbook_id))
    if not pb:
        return None
    from PySide6.QtCore import QRectF
    from PySide6.QtGui import QColor, QImage, QPainter
    from setup_schematics import normalize_schematic, paint_schematic
    sc = normalize_schematic(schematic or get_playbook_schematic(int(playbook_id)), pb["title"])
    img = QImage(1440, 810, QImage.Format.Format_ARGB32)
    img.fill(QColor("#0B0C0E"))
    qp = QPainter(img)
    paint_schematic(qp, QRectF(0.0, 0.0, 1440.0, 810.0), sc, rounded_top_only=False, radius=0.0)
    qp.end()
    cur_bp = database.get_playbook_blueprint(int(playbook_id))
    if cur_bp and not force_new and cur_bp.get("caption") == "TradeBook Schematic Blueprint":
        fp = database.resolve_image_path(cur_bp["file_path"])
        fp.parent.mkdir(parents=True, exist_ok=True)
        img.save(str(fp), "PNG", 100)
        database.remove_thumbnail_cache(cur_bp["file_path"])
        return int(cur_bp["id"])
    dest, rel_path = database.allocate_image_path("playbook", ".png")
    img.save(str(dest), "PNG", 100)
    img_id = database.add_image("playbook", int(playbook_id), rel_path, timeframe="Schematic", caption="TradeBook Schematic Blueprint", category="Blueprint")
    database.set_playbook_blueprint(int(playbook_id), img_id)
    return int(img_id)


def sync_all_playbook_schematics_to_blueprints(refresh_existing_schematics: bool = False) -> int:
    init_desk_schema()
    from setup_schematics import default_schematic_for_title
    count = 0
    for pb in database.get_all_playbooks():
        pid = int(pb["id"])
        cur_bp = database.get_playbook_blueprint(pid)
        if cur_bp is None or (refresh_existing_schematics and cur_bp.get("caption") == "TradeBook Schematic Blueprint"):
            sc = get_playbook_schematic(pid) or default_schematic_for_title(pb["title"])
            render_and_pin_schematic_blueprint(pid, sc, force_new=False)
            if cur_bp is None:
                count += 1
    return count


def get_all_quotes(include_inactive: bool = False) -> list[dict]:
    init_desk_schema()
    q = "SELECT * FROM quotes ORDER BY id ASC" if include_inactive else "SELECT * FROM quotes WHERE is_active = 1 ORDER BY id ASC"
    with database.get_conn() as conn:
        return [dict(r) for r in conn.execute(q).fetchall()]


def get_quote_entry_for_state(state_key: str, index: int = 0) -> tuple[str, str]:
    if database.get_setting("desk_quotes_enabled", "1") != "1":
        return "", ""
    items = get_quotes_for_state(state_key)
    if not items:
        return "", ""
    chosen = items[index % len(items)]
    return (chosen.get("text") or "").strip(), (chosen.get("author") or "").strip()


def get_quote_for_state(state_key: str) -> str:
    return get_quote_entry_for_state(state_key)[0]


def get_hunting_quotes() -> list[dict]:
    return get_quotes_for_state("state_1")


def add_quote(text: str, author: str = "", category: str = "Discipline", state_key: str = "state_1", is_active: bool = True) -> int:
    init_desk_schema()
    clean = text.strip()
    if not clean:
        return 0
    skey = state_key if state_key in QUOTE_TRIGGER_LABELS else "state_1"
    with database.get_conn() as conn:
        cur = conn.execute(
            "INSERT INTO quotes (text, author, category, state_key, is_active) VALUES (?, ?, ?, ?, ?)",
            (clean, author.strip(), category.strip() or "Discipline", skey, 1 if is_active else 0),
        )
        return int(cur.lastrowid)


def delete_quote(quote_id: int) -> None:
    init_desk_schema()
    with database.get_conn() as conn:
        conn.execute("DELETE FROM quotes WHERE id = ?", (int(quote_id),))


def get_today_session() -> dict:
    init_desk_schema()
    today = london_today_str()
    with database.get_conn() as conn:
        row = conn.execute("SELECT * FROM desk_sessions WHERE session_date = ?", (today,)).fetchone()
        if not row:
            conn.execute("INSERT OR IGNORE INTO desk_sessions (session_date) VALUES (?)", (today,))
            row = conn.execute("SELECT * FROM desk_sessions WHERE session_date = ?", (today,)).fetchone()
        return dict(row)


def set_session_locked_in(locked: bool) -> dict:
    sess = get_today_session()
    with database.get_conn() as conn:
        conn.execute(
            "UPDATE desk_sessions SET locked_in = ?, pnl_hidden_confirmed = ?, updated_at = CURRENT_TIMESTAMP WHERE session_date = ?",
            (1 if locked else 0, 1 if locked else 0, sess["session_date"]),
        )
    return get_today_session()


def increment_patience_reps() -> int:
    sess = get_today_session()
    new_val = int(sess.get("patience_reps") or 0) + 1
    with database.get_conn() as conn:
        conn.execute(
            "UPDATE desk_sessions SET patience_reps = ?, updated_at = CURRENT_TIMESTAMP WHERE session_date = ?",
            (new_val, sess["session_date"]),
        )
    return new_val


def start_cooldown(cooldown_type: str, seconds: int, reason: str) -> None:
    sess = get_today_session()
    until_dt = datetime.now(timezone.utc) + timedelta(seconds=max(0, int(seconds)))
    until_iso = until_dt.isoformat() if seconds > 0 else ""
    with database.get_conn() as conn:
        conn.execute(
            "UPDATE desk_sessions SET cooldown_until_utc = ?, cooldown_type = ?, cooldown_reason = ?, updated_at = CURRENT_TIMESTAMP WHERE session_date = ?",
            (until_iso, cooldown_type, reason.strip(), sess["session_date"]),
        )


def clear_cooldown() -> None:
    sess = get_today_session()
    with database.get_conn() as conn:
        conn.execute(
            "UPDATE desk_sessions SET cooldown_until_utc = '', cooldown_type = '', cooldown_reason = '', updated_at = CURRENT_TIMESTAMP WHERE session_date = ?",
            (sess["session_date"],),
        )


def get_active_cooldown() -> dict | None:
    sess = get_today_session()
    ctype = (sess.get("cooldown_type") or "").strip()
    until_str = (sess.get("cooldown_until_utc") or "").strip()
    reason = (sess.get("cooldown_reason") or "").strip()
    if not ctype:
        return None
    if ctype == "pattern_warning" and not until_str:
        return {"type": ctype, "remaining_seconds": 0, "total_seconds": 0, "reason": reason}
    if not until_str:
        return None
    try:
        until_dt = datetime.fromisoformat(until_str)
        if until_dt.tzinfo is None:
            until_dt = until_dt.replace(tzinfo=timezone.utc)
        rem = int((until_dt - datetime.now(timezone.utc)).total_seconds())
    except Exception:
        return None
    if rem <= 0:
        clear_cooldown()
        return None
    return {"type": ctype, "remaining_seconds": rem, "total_seconds": 600, "reason": reason}


def get_curfew_status() -> dict:
    now = london_now()
    curfew_str = (database.get_setting("curfew_time", "17:00") or "17:00").strip()
    try:
        hh, mm = [int(x) for x in curfew_str.split(":")[:2]]
    except Exception:
        hh, mm = 17, 0
    cutoff_dt = now.replace(hour=hh, minute=mm, second=0, microsecond=0)
    warn_dt = cutoff_dt - timedelta(minutes=30)
    secs_left = int((cutoff_dt - now).total_seconds())
    phase = "cutoff" if secs_left <= 0 else ("warning" if now >= warn_dt else "open")
    return {
        "phase": phase,
        "curfew_str": f"{hh:02d}:{mm:02d}",
        "seconds_left": max(0, secs_left),
        "london_time_str": now.strftime("%H:%M:%S %Z"),
    }


def get_live_trade_count() -> int:
    with database.get_conn() as conn:
        row = conn.execute("SELECT COUNT(*) FROM trades WHERE COALESCE(trade_status, 'Live') = 'Live'").fetchone()
        return int(row[0]) if row else 0


def get_pain_receipt_stats() -> dict:
    trades = database.get_filtered_trades_chronological(status_filter="Live")
    breaches = [t for t in trades if database._is_stop_breach(t)]
    total_r = sum(float(t.get("r_multiple") or 0.0) for t in breaches)
    total_pnl = sum(float(t.get("net_pnl") or 0.0) for t in breaches)
    cut_early = [t for t in trades if (t.get("exit_tag") or "") == "Cut Early"]
    return {"breach_count": len(breaches), "breach_r": total_r, "breach_pnl": total_pnl, "cut_early_count": len(cut_early)}


def get_top_consistency_insight() -> dict | None:
    init_desk_schema()
    with database.get_conn() as conn:
        rows = conn.execute(
            "SELECT t.playbook_id, t.r_multiple, t.checklist_results_json "
            "FROM trades t "
            "WHERE COALESCE(t.trade_status, 'Live') = 'Live' "
            "AND COALESCE(t.review_status, '') != 'Pending Review' "
            "AND TRIM(COALESCE(t.checklist_results_json, '')) != ''"
        ).fetchall()
    if len(rows) < 5:
        return None
    rule_lookup: dict[str, tuple[str, str]] = {}
    for pb in database.get_all_playbooks():
        pid = int(pb["id"])
        pb_title = pb.get("title") or ""
        for item in (database.get_checklist(pid) or []):
            rt = (item.get("rule_text") or "").strip()
            rule_lookup[str(item["id"])] = (rt, pb_title)
            if rt:
                rule_lookup[rt] = (rt, pb_title)
    buckets: dict[str, dict] = {}
    for row in rows:
        try:
            chk = json.loads(row["checklist_results_json"])
        except Exception:
            continue
        if not isinstance(chk, dict) or not chk:
            continue
        rm = float(row["r_multiple"] or 0.0)
        for rid, passed in chk.items():
            key = str(rid)
            if key not in rule_lookup:
                continue
            b = buckets.setdefault(key, {"met": [], "missed": []})
            (b["met"] if passed else b["missed"]).append(rm)
    cands = []
    for key, b in buckets.items():
        if len(b["missed"]) >= 2:
            r_txt, pb_title = rule_lookup[key]
            if not r_txt:
                continue
            miss_avg = sum(b["missed"]) / len(b["missed"])
            met_avg = (sum(b["met"]) / len(b["met"])) if b["met"] else None
            if miss_avg < 0.0 or (met_avg is not None and miss_avg < met_avg):
                cands.append((len(b["missed"]), miss_avg, met_avg, r_txt, pb_title))
    if not cands:
        return None
    cands.sort(key=lambda x: (-x[0], x[1]))
    miss_n, miss_avg, met_avg, r_txt, pb_title = cands[0]
    met_s = f"{met_avg:+.2f}R" if met_avg is not None else "—"
    prefix = f"[{pb_title}] " if pb_title else ""
    return {"text": f'Consistency Coach: {prefix}Missed "{r_txt}" {miss_n}x — {miss_avg:+.2f}R avg when missed vs. {met_s} when compliant.', "missed_n": miss_n}


def _resolve_blueprint_record(pb_id: int, fallback_parent_id: int | None = None) -> dict | None:
    bp = database.get_playbook_blueprint(pb_id)
    if bp is None:
        exs = database.get_images("playbook", pb_id, category="Example")
        bp = exs[0] if exs else None
    if bp is None and fallback_parent_id is not None:
        return _resolve_blueprint_record(fallback_parent_id, None)
    return bp


def get_setup_stalk_payload(playbook_id: int, fallback_parent_id: int | None = None) -> dict | None:
    pb = database.get_playbook(playbook_id)
    if not pb:
        return None
    pid = int(pb["id"])
    bp = _resolve_blueprint_record(pid, fallback_parent_id)
    sc = get_playbook_schematic(pid)
    if sc is None and fallback_parent_id is not None:
        sc = get_playbook_schematic(fallback_parent_id)
    checklist = database.get_checklist(pid) or (database.get_checklist(fallback_parent_id) if fallback_parent_id is not None else [])
    sections = database.get_sections(pid) or (database.get_sections(fallback_parent_id) if fallback_parent_id is not None else [])
    return {
        "id": pid,
        "parent_id": pb.get("parent_id"),
        "title": pb["title"],
        "tag": pb.get("associated_tag") or "",
        "schematic": sc,
        "blueprint_rel_path": bp["file_path"] if bp else "",
        "blueprint_image_id": int(bp["id"]) if bp and bp.get("id") else 0,
        "blueprint_record": bp,
        "checklist": checklist,
        "sections": sections,
    }


def get_desk_setup_cards() -> list[dict]:
    init_desk_schema()
    all_pbs = database.get_all_playbooks()
    masters = [pb for pb in all_pbs if pb.get("parent_id") is None]
    cards: list[dict] = []
    for pb in masters:
        pid = int(pb["id"])
        desc_ids = database.get_descendant_ids(pid)
        sub_variants = [{"id": int(p["id"]), "title": p["title"]} for p in all_pbs if int(p["id"]) in desc_ids]
        bp = _resolve_blueprint_record(pid)
        trades = database.get_trades_for_playbook(pid, include_subvariants=True, status_filter="Live")
        cards.append(
            {
                "id": pid,
                "title": pb["title"],
                "tag": pb.get("associated_tag") or "",
                "schematic": get_playbook_schematic(pid),
                "sub_count": len(desc_ids),
                "sub_variants": sub_variants,
                "blueprint_rel_path": bp["file_path"] if bp else "",
                "blueprint_image_id": int(bp["id"]) if bp and bp.get("id") else 0,
                "blueprint_record": bp,
                "checklist": database.get_checklist(pid),
                "sections": database.get_sections(pid),
                "stats": database.compute_trade_stats(trades),
            }
        )
    return cards


def extract_tv_snapshot_url(text: str) -> tuple[str, str] | None:
    m = TV_SNAPSHOT_RE.search(text or "")
    if not m:
        return None
    snap_id = m.group(1)
    return f"https://www.tradingview.com/x/{snap_id}/", f"https://s3.tradingview.com/snapshots/{snap_id[0].lower()}/{snap_id}.png"


def _download_png_bytes(url: str, timeout: float = 5.0) -> bytes | None:
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7)"})
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = resp.read()
        if data and (data.startswith(b"\x89PNG\r\n\x1a\n") or data.startswith(b"\xff\xd8\xff")):
            return data
    except Exception:
        pass
    return None


def grab_clipboard_chart_for_trade(trade_id: int, timeframe: str = "15S") -> tuple[bool, str]:
    from PySide6.QtWidgets import QApplication
    cb = QApplication.clipboard()
    if cb is None:
        return False, ""
    clip_text = (cb.text() or "").strip()
    snap = extract_tv_snapshot_url(clip_text)
    if snap is not None:
        tv_url, s3_url = snap
        database.set_trade_tv_url(trade_id, tv_url)
        png_bytes = _download_png_bytes(s3_url)
        if png_bytes:
            dest, rel_path = database.allocate_image_path("trade", ".png")
            dest.write_bytes(png_bytes)
            img_id = database.add_image("trade", trade_id, rel_path, timeframe=timeframe, caption="Live TradingView Capture")
            database.set_image_source_url(img_id, tv_url)
            return True, "Auto-grabbed lossless TradingView Option+S chart + link"
        return False, "Saved TradingView snapshot link (PNG download unavailable offline)"
    qimg = cb.image()
    if qimg is not None and not qimg.isNull():
        rel_path = database.save_qimage_lossless(qimg, "trade")
        database.add_image("trade", trade_id, rel_path, timeframe=timeframe, caption="Live Clipboard Chart")
        return True, "Auto-grabbed lossless PNG from clipboard"
    return False, ""


def save_desk_quick_log(playbook_id: int | None, symbol: str, direction: str, entry_timing: str, stop_integrity: str, hold_outcome: str, checklist_results: dict[str, bool] | None = None, quick_note: str = "", timeframe: str = "15S") -> dict:
    init_desk_schema()
    now_str = london_now().strftime("%Y-%m-%d %H:%M")
    trade_id = database.create_quick_trade(symbol=symbol, direction=direction, playbook_id=playbook_id, entry_timing=entry_timing, stop_integrity=stop_integrity, hold_outcome=hold_outcome, trade_status="Live", date_time_override=now_str)
    database.set_trade_timeframe(trade_id, timeframe)
    attached_mistakes = _apply_custom_quick_log_metadata(trade_id, entry_timing, stop_integrity, hold_outcome)
    locked = {"captured_at": london_now().isoformat(), "symbol": symbol.strip().upper(), "direction": direction, "entry_timing": entry_timing, "stop_integrity": stop_integrity, "hold_outcome": hold_outcome, "note": quick_note.strip()}
    has_live_chk = isinstance(checklist_results, dict) and any(bool(v) for v in checklist_results.values())
    chk_json = json.dumps(checklist_results, ensure_ascii=False) if has_live_chk else ""
    with database.get_conn() as conn:
        conn.execute(
            "UPDATE trades SET checklist_results_json = ?, live_capture_json = ?, live_captured_at = ?, "
            "key_takeaway = CASE WHEN TRIM(COALESCE(key_takeaway, '')) = '' THEN ? ELSE key_takeaway END WHERE id = ?",
            (chk_json, json.dumps(locked, ensure_ascii=False), now_str, quick_note.strip(), trade_id),
        )
    chart_ok, chart_msg = grab_clipboard_chart_for_trade(trade_id, timeframe=timeframe)
    triggered_state, alerts = apply_trade_guardrails(trade_id, stop_integrity, hold_outcome, entry_timing=entry_timing, extra_mistakes=attached_mistakes)
    return {"trade_id": trade_id, "chart_attached": chart_ok, "chart_msg": chart_msg, "triggered_state": triggered_state, "alerts": alerts}


def save_desk_missed_setup(playbook_id: int, symbol: str, direction: str, checklist_results: dict[str, bool] | None = None, quick_note: str = "", timeframe: str = "15S") -> dict:
    init_desk_schema()
    now_str = london_now().strftime("%Y-%m-%d %H:%M")
    clean_sym = (symbol or database.get_setting("last_symbol", "ES") or "ES").strip().upper()
    database.set_setting("last_symbol", clean_sym)
    has_live_chk = isinstance(checklist_results, dict) and any(bool(v) for v in checklist_results.values())
    chk_json = json.dumps(checklist_results, ensure_ascii=False) if has_live_chk else ""
    trade_id = database.create_trade(
        {"date_time": now_str, "symbol": clean_sym, "direction": direction, "trade_status": "Missed", "playbook_id": playbook_id, "r_multiple": 0.0, "net_pnl": 0.0, "checklist_results_json": chk_json, "key_takeaway": quick_note.strip() or "Logged as Missed Setup from Desk Hub"},
        {"Strength": [], "Mistake": [], "Context": []},
    )
    database.set_trade_timeframe(trade_id, timeframe)
    with database.get_conn() as conn:
        conn.execute("UPDATE trades SET review_status = 'Pending Review', live_captured_at = ? WHERE id = ?", (now_str, trade_id))
    chart_ok, chart_msg = grab_clipboard_chart_for_trade(trade_id, timeframe=timeframe)
    return {"trade_id": trade_id, "chart_attached": chart_ok, "chart_msg": chart_msg}

def get_quotes_for_state(state_key: str) -> list[dict]:
    init_desk_schema()
    with database.get_conn() as conn:
        rows = conn.execute(
            "SELECT * FROM quotes WHERE is_active = 1 AND state_key IN (?, 'any') ORDER BY CASE WHEN state_key = ? THEN 0 ELSE 1 END, id ASC",
            (state_key, state_key),
        ).fetchall()
        return [dict(r) for r in rows]

def update_quote(quote_id: int, text: str, author: str, state_key: str, is_active: bool = True) -> None:
    init_desk_schema()
    skey = state_key if state_key in QUOTE_TRIGGER_LABELS else "state_1"
    with database.get_conn() as conn:
        conn.execute(
            "UPDATE quotes SET text = ?, author = ?, state_key = ?, is_active = ? WHERE id = ?",
            (text.strip(), author.strip(), skey, 1 if is_active else 0, int(quote_id)),
        )

def delete_all_quotes() -> None:
    init_desk_schema()
    with database.get_conn() as conn:
        conn.execute("DELETE FROM quotes")

def get_clipboard_chart_status() -> tuple[bool, str]:
    try:
        from PySide6.QtWidgets import QApplication
        cb = QApplication.clipboard()
        if cb is None:
            return False, "No chart in clipboard — press ⌥S in TradingView"
        txt = (cb.text() or "").strip()
        if extract_tv_snapshot_url(txt) is not None:
            return True, "TradingView ⌥S chart link ready to attach"
        md = cb.mimeData()
        if md is not None and md.hasImage():
            return True, "Lossless PNG screenshot in clipboard — ready to attach"
    except Exception:
        pass
    return False, "No chart in clipboard — press ⌥S in TradingView to auto-attach" 

def apply_trade_guardrails(trade_id: int, stop_integrity: str, hold_outcome: str, entry_timing: str = "", extra_mistakes: list[str] | None = None) -> tuple[str, list[dict]]:
    alerts = list(database.evaluate_tilt_triggers(trade_id) or [])
    if extra_mistakes:
        today_prefix = london_now().strftime("%Y-%m-%d")
        try:
            with database.get_conn() as conn:
                prev = conn.execute(
                    "SELECT id FROM trades WHERE id < ? AND COALESCE(trade_status, 'Live') = 'Live' AND date_time LIKE ? ORDER BY id DESC LIMIT 1",
                    (int(trade_id), f"{today_prefix}%"),
                ).fetchone()
                if prev is not None:
                    prev_tags = {(r["name"] or "").strip().lower() for r in conn.execute("SELECT tg.name FROM trade_tags tt JOIN tags tg ON tg.id = tt.tag_id WHERE tt.trade_id = ?", (int(prev["id"]),)).fetchall()}
                    existing = {(a.get("title") or "").lower() for a in alerts}
                    for mn in extra_mistakes:
                        if mn.lower() in prev_tags and f"recurring leak: {mn}".lower() not in existing:
                            alerts.append({"severity": "warning", "title": f"Recurring Leak: {mn}", "message": f"You logged '{mn}' on 2 consecutive trades today. Pause and reset before taking the next trade.", "cooldown_seconds": 0})
        except Exception: pass

    breaches: list[str] = []; post_losses: list[str] = []
    for skey, val in (("entry", entry_timing), ("stop", stop_integrity), ("outcome", hold_outcome)):
        if not (val or "").strip(): continue
        opt = resolve_quick_log_option(skey, val)
        if opt is not None:
            g = opt.get("guardrail", "none")
            if g == "hard_breach": breaches.append(opt["label"])
            elif g == "post_loss": post_losses.append(opt["label"])
        else:
            if val in ("Moved Stop", "Added to Loser", "Froze / Late Exit", "Rule-Breach Loss"): breaches.append(val)
            elif val == "Normal -1R Loss": post_losses.append(val)

    triggered = "state_1"
    if breaches:
        start_cooldown("hard_breach", 600, f"1-Strike Rule Breach ({', '.join(breaches)})"); triggered = "state_4"
    elif any(a.get("severity") in ("hard", "lockout") for a in alerts):
        top_a = next(a for a in alerts if a.get("severity") in ("hard", "lockout"))
        start_cooldown("hard_breach", int(top_a.get("cooldown_seconds") or 600), top_a["title"]); triggered = "state_4"
    elif post_losses:
        start_cooldown("post_loss", 600, f"Post-Loss Recovery ({', '.join(post_losses)})"); triggered = "state_3"
    elif any(a.get("severity") == "warning" for a in alerts):
        top_w = next(a for a in alerts if a.get("severity") == "warning")
        start_cooldown("pattern_warning", 0, top_w["message"]); triggered = "state_4"
    return triggered, alerts

def normalize_quick_log_config(raw: dict | None) -> dict:
    base_by_key = {s["key"]: copy.deepcopy(s) for s in DEFAULT_QUICK_LOG_CONFIG["sections"]}
    raw_secs = (raw.get("sections") or []) if isinstance(raw, dict) else []
    raw_by_key = {str(s.get("key") or ""): s for s in raw_secs if isinstance(s, dict) and s.get("key")}
    out_secs: list[dict] = []
    for key in ("entry", "stop", "outcome"):
        default_sec = base_by_key[key]
        src = raw_by_key.get(key)
        if not isinstance(src, dict):
            out_secs.append(default_sec); continue
        title = str(src.get("title") or default_sec["title"]).strip() or default_sec["title"]
        enabled = bool(src.get("enabled", True))
        opts: list[dict] = []; seen: set[str] = set()
        for o in (src.get("options") or []):
            if not isinstance(o, dict): continue
            lbl = str(o.get("label") or "").strip()
            if not lbl or lbl.lower() in seen: continue
            seen.add(lbl.lower())
            tone = str(o.get("tone") or "blue").lower()
            guard = str(o.get("guardrail") or "none").lower()
            tcat = str(o.get("tag_category") or "None")
            opts.append({
                "label": lbl,
                "tone": tone if tone in ("green", "amber", "red", "blue") else "blue",
                "guardrail": guard if guard in ("none", "post_loss", "hard_breach") else "none",
                "auto_tag": str(o.get("auto_tag") or "").strip(),
                "tag_category": tcat if tcat in ("None", "Strength", "Mistake") else "None",
                "review_tag": str(o.get("review_tag") or "").strip(),
            })
        out_secs.append({"key": key, "title": title, "enabled": enabled, "options": opts})
    return {"sections": out_secs}

def get_quick_log_config() -> dict:
    raw_s = database.get_setting("quick_log_config_json", "")
    if raw_s:
        try: return normalize_quick_log_config(json.loads(raw_s))
        except Exception: pass
    return copy.deepcopy(DEFAULT_QUICK_LOG_CONFIG)

def save_quick_log_config(cfg: dict) -> dict:
    clean = normalize_quick_log_config(cfg)
    database.set_setting("quick_log_config_json", json.dumps(clean, ensure_ascii=False))
    return clean

def reset_quick_log_config() -> dict:
    return save_quick_log_config(copy.deepcopy(DEFAULT_QUICK_LOG_CONFIG))

def resolve_quick_log_option(section_key: str, label: str) -> dict | None:
    target = (label or "").strip().lower()
    if not target: return None
    for sec in get_quick_log_config().get("sections") or []:
        if sec.get("key") == section_key:
            for o in sec.get("options") or []:
                if (o.get("label") or "").strip().lower() == target:
                    return o
    return None

def _apply_custom_quick_log_metadata(trade_id: int, entry_timing: str, stop_integrity: str, hold_outcome: str) -> list[str]:
    attached_mistakes: list[str] = []
    col_map = {"entry": "entry_tag", "stop": "stop_tag", "outcome": "exit_tag"}
    updates: dict[str, str] = {}; tags_to_attach: list[tuple[str, str]] = []
    for skey, val in (("entry", entry_timing), ("stop", stop_integrity), ("outcome", hold_outcome)):
        opt = resolve_quick_log_option(skey, val)
        if not opt: continue
        rtag = (opt.get("review_tag") or "").strip()
        if rtag: updates[col_map[skey]] = rtag
        elif skey == "stop" and opt.get("guardrail") == "hard_breach": updates["stop_tag"] = "Moved/Ignored"
        atag = (opt.get("auto_tag") or "").strip(); acat = (opt.get("tag_category") or "None").strip()
        if atag and acat in ("Strength", "Mistake"):
            tags_to_attach.append((atag, acat))
            if acat == "Mistake": attached_mistakes.append(atag)
    if updates:
        with database.get_conn() as conn:
            for col, v in updates.items():
                conn.execute(f"UPDATE trades SET {col} = ? WHERE id = ?", (v, int(trade_id)))
    for tname, tcat in tags_to_attach:
        try: database.create_custom_chip(tname, tcat)
        except Exception: pass
        try:
            with database.get_conn() as conn:
                row = conn.execute("SELECT id FROM tags WHERE LOWER(name) = LOWER(?) LIMIT 1", (tname,)).fetchone()
                if row is not None:
                    conn.execute("INSERT OR IGNORE INTO trade_tags (trade_id, tag_id) VALUES (?, ?)", (int(trade_id), int(row["id"])))
        except Exception: pass
    return attached_mistakes
