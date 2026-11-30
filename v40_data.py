from __future__ import annotations

import json
import sqlite3
from pathlib import Path

import database

_SCHEMA_READY = False


def _ensure_col(conn: sqlite3.Connection, table: str, col: str, col_def: str) -> None:
    cols = {r[1] for r in conn.execute(f"PRAGMA table_info({table})").fetchall()}
    if col not in cols:
        conn.execute(f"ALTER TABLE {table} ADD COLUMN {col} {col_def}")


def init_v40_schema() -> None:
    """Idempotent v4.0 migration: Perfect R, blank-slate Confluences, & Playbook promotion lineage."""
    global _SCHEMA_READY
    if _SCHEMA_READY:
        return
    try:
        if hasattr(database, "init_v35_schema"):
            database.init_v35_schema()
    except Exception:
        pass

    with database.get_conn() as conn:
        _ensure_col(conn, "trades", "perfect_r", "REAL DEFAULT NULL")
        _ensure_col(conn, "images", "origin_trade_id", "INTEGER DEFAULT NULL")
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS confluences (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT UNIQUE NOT NULL
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS trade_confluences (
                trade_id INTEGER NOT NULL,
                confluence_id INTEGER NOT NULL,
                PRIMARY KEY (trade_id, confluence_id)
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS image_confluences (
                image_id INTEGER NOT NULL,
                confluence_id INTEGER NOT NULL,
                PRIMARY KEY (image_id, confluence_id)
            )
            """
        )
    _SCHEMA_READY = True


# ── Perfect R & Execution Gap ────────────────────────────────────────────────

def get_max_trade_id() -> int:
    init_v40_schema()
    with database.get_conn() as conn:
        row = conn.execute("SELECT MAX(id) FROM trades").fetchone()
    return int(row[0] or 0) if row else 0


def get_trade_perfect_r(trade_id: int | None) -> float | None:
    init_v40_schema()
    if not trade_id:
        return None
    with database.get_conn() as conn:
        row = conn.execute("SELECT perfect_r FROM trades WHERE id = ?", (int(trade_id),)).fetchone()
    if not row or row["perfect_r"] is None:
        return None
    return float(row["perfect_r"])


def set_trade_perfect_r(trade_id: int, perfect_r: float | None) -> None:
    init_v40_schema()
    if not trade_id:
        return
    val = None if perfect_r is None else float(perfect_r)
    with database.get_conn() as conn:
        conn.execute("UPDATE trades SET perfect_r = ? WHERE id = ?", (val, int(trade_id)))


def compute_execution_gap(actual_r: float | None, perfect_r: float | None) -> float | None:
    if actual_r is None or perfect_r is None:
        return None
    return round(float(actual_r) - float(perfect_r), 3)


# ── Blank-Slate Multi-Select Confluences ─────────────────────────────────────

def get_all_confluences() -> list[dict]:
    init_v40_schema()
    with database.get_conn() as conn:
        rows = conn.execute("SELECT id, name FROM confluences ORDER BY LOWER(name) ASC").fetchall()
    return [{"id": int(r["id"]), "name": str(r["name"])} for r in rows]


def create_confluence_if_missing(name: str) -> int:
    init_v40_schema()
    clean = (name or "").strip()
    if not clean:
        return 0
    with database.get_conn() as conn:
        row = conn.execute("SELECT id FROM confluences WHERE LOWER(name) = LOWER(?)", (clean,)).fetchone()
        if row:
            return int(row["id"])
        cur = conn.execute("INSERT INTO confluences (name) VALUES (?)", (clean,))
        return int(cur.lastrowid)


def rename_confluence(conf_id: int, new_name: str) -> bool:
    init_v40_schema()
    clean = (new_name or "").strip()
    if not clean:
        return False
    with database.get_conn() as conn:
        dup = conn.execute(
            "SELECT id FROM confluences WHERE LOWER(name) = LOWER(?) AND id != ?",
            (clean, int(conf_id)),
        ).fetchone()
        if dup:
            return False
        conn.execute("UPDATE confluences SET name = ? WHERE id = ?", (clean, int(conf_id)))
    return True


def delete_confluence(conf_id: int) -> None:
    init_v40_schema()
    cid = int(conf_id)
    with database.get_conn() as conn:
        conn.execute("DELETE FROM trade_confluences WHERE confluence_id = ?", (cid,))
        conn.execute("DELETE FROM image_confluences WHERE confluence_id = ?", (cid,))
        conn.execute("DELETE FROM confluences WHERE id = ?", (cid,))


def get_trade_confluence_ids(trade_id: int | None) -> list[int]:
    init_v40_schema()
    if not trade_id:
        return []
    with database.get_conn() as conn:
        rows = conn.execute(
            "SELECT confluence_id FROM trade_confluences WHERE trade_id = ?",
            (int(trade_id),),
        ).fetchall()
    return [int(r[0]) for r in rows]


def get_trade_confluence_names(trade_id: int | None) -> list[str]:
    init_v40_schema()
    if not trade_id:
        return []
    with database.get_conn() as conn:
        rows = conn.execute(
            """
            SELECT c.name FROM confluences c
            JOIN trade_confluences tc ON tc.confluence_id = c.id
            WHERE tc.trade_id = ?
            ORDER BY LOWER(c.name) ASC
            """,
            (int(trade_id),),
        ).fetchall()
    return [str(r[0]) for r in rows]


def set_trade_confluences(trade_id: int, confluence_ids: list[int]) -> None:
    init_v40_schema()
    if not trade_id:
        return
    tid = int(trade_id)
    clean_ids = sorted({int(x) for x in confluence_ids if x})
    with database.get_conn() as conn:
        conn.execute("DELETE FROM trade_confluences WHERE trade_id = ?", (tid,))
        for cid in clean_ids:
            conn.execute(
                "INSERT OR IGNORE INTO trade_confluences (trade_id, confluence_id) VALUES (?, ?)",
                (tid, cid),
            )


def get_image_confluence_ids(image_id: int | None) -> list[int]:
    init_v40_schema()
    if not image_id:
        return []
    with database.get_conn() as conn:
        rows = conn.execute(
            "SELECT confluence_id FROM image_confluences WHERE image_id = ?",
            (int(image_id),),
        ).fetchall()
    return [int(r[0]) for r in rows]


def get_image_confluence_names(image_id: int | None) -> list[str]:
    init_v40_schema()
    if not image_id:
        return []
    with database.get_conn() as conn:
        rows = conn.execute(
            """
            SELECT c.name FROM confluences c
            JOIN image_confluences ic ON ic.confluence_id = c.id
            WHERE ic.image_id = ?
            ORDER BY LOWER(c.name) ASC
            """,
            (int(image_id),),
        ).fetchall()
    return [str(r[0]) for r in rows]


def set_image_confluences(image_id: int, confluence_ids: list[int]) -> None:
    init_v40_schema()
    if not image_id:
        return
    iid = int(image_id)
    clean_ids = sorted({int(x) for x in confluence_ids if x})
    with database.get_conn() as conn:
        conn.execute("DELETE FROM image_confluences WHERE image_id = ?", (iid,))
        for cid in clean_ids:
            conn.execute(
                "INSERT OR IGNORE INTO image_confluences (image_id, confluence_id) VALUES (?, ?)",
                (iid, cid),
            )


def get_effective_confluences_for_image(rec: dict) -> list[str]:
    """Combined confluence names for HUD display (image's own + linked trade's if a trade chart)."""
    init_v40_schema()
    names: list[str] = []
    seen: set[str] = set()
    iid = int(rec.get("id") or 0)
    if iid > 0:
        for n in get_image_confluence_names(iid):
            if n.lower() not in seen:
                seen.add(n.lower())
                names.append(n)
    if rec.get("linked_type") == "trade" and rec.get("linked_id"):
        for n in get_trade_confluence_names(int(rec["linked_id"])):
            if n.lower() not in seen:
                seen.add(n.lower())
                names.append(n)
    return names


# ── Promote Trade Chart to Playbook (Preserving Annotations & Confluences) ───

def promote_image_to_playbook(
    source_image_id: int,
    target_playbook_id: int,
    category: str = "Example",
    caption_override: str | None = None,
) -> tuple[int, bool]:
    """
    Copy a trade chart reference into Playbook as 'Example' or 'Trap', preserving vector
    annotations, date badge metadata, source URL, and all trade + image confluence tags.
    Returns (playbook_image_id, created_new).
    """
    init_v40_schema()
    cat = "Trap" if category == "Trap" else "Example"
    pb_id = int(target_playbook_id)

    with database.get_conn() as conn:
        src = conn.execute("SELECT * FROM images WHERE id = ?", (int(source_image_id),)).fetchone()
        if not src:
            raise ValueError("Source chart record not found in database.")
        src_d = dict(src)
        file_path = src_d["file_path"]
        timeframe = src_d.get("timeframe") or ""
        caption = (caption_override if caption_override is not None else (src_d.get("caption") or "")).strip()
        source_url = src_d.get("source_url") or ""
        annotations_json = src_d.get("annotations_json") or "[]"
        chart_date = src_d.get("chart_date") or ""
        show_badge = 1 if src_d.get("show_date_badge") is None else int(src_d.get("show_date_badge"))
        origin_tid = int(src_d["linked_id"]) if src_d.get("linked_type") == "trade" and src_d.get("linked_id") else None

        # Auto-populate chart_date from trade if image had no explicit date override
        if not chart_date and origin_tid:
            tr_row = conn.execute("SELECT date_time, symbol, direction, r_multiple, key_takeaway FROM trades WHERE id = ?", (origin_tid,)).fetchone()
            if tr_row:
                if tr_row["date_time"]:
                    chart_date = str(tr_row["date_time"])[:16]
                if not caption:
                    rv = float(tr_row["r_multiple"] or 0.0)
                    tk = (tr_row["key_takeaway"] or "").strip()
                    caption = f"{tr_row['symbol']} {tr_row['direction']} ({rv:+.2f}R)" + (f" — {tk}" if tk else "")

        existing = conn.execute(
            """
            SELECT id FROM images
            WHERE linked_type = 'playbook' AND linked_id = ? AND file_path = ? AND category = ?
            """,
            (pb_id, file_path, cat),
        ).fetchone()

        if existing:
            new_id = int(existing["id"])
            conn.execute(
                """
                UPDATE images
                SET timeframe = ?, caption = ?, source_url = ?, annotations_json = ?,
                    chart_date = ?, show_date_badge = ?, origin_trade_id = COALESCE(origin_trade_id, ?)
                WHERE id = ?
                """,
                (timeframe, caption, source_url, annotations_json, chart_date, show_badge, origin_tid, new_id),
            )
            created = False
        else:
            # Introspect columns so we support all schema variations cleanly
            cols = {r[1] for r in conn.execute("PRAGMA table_info(images)").fetchall()}
            fields = ["linked_type", "linked_id", "file_path", "timeframe", "caption", "category"]
            vals: list = ["playbook", pb_id, file_path, timeframe, caption, cat]
            for opt_col, opt_val in (
                ("source_url", source_url),
                ("annotations_json", annotations_json),
                ("chart_date", chart_date),
                ("show_date_badge", show_badge),
                ("origin_trade_id", origin_tid),
            ):
                if opt_col in cols:
                    fields.append(opt_col)
                    vals.append(opt_val)
            placeholders = ", ".join("?" for _ in fields)
            cur = conn.execute(f"INSERT INTO images ({', '.join(fields)}) VALUES ({placeholders})", vals)
            new_id = int(cur.lastrowid)
            created = True

    # Merge image + trade confluence IDs onto the new Playbook chart
    cids = set(get_image_confluence_ids(int(source_image_id)))
    if origin_tid:
        cids.update(get_trade_confluence_ids(origin_tid))
    if cids:
        existing_cids = set(get_image_confluence_ids(new_id))
        set_image_confluences(new_id, list(existing_cids | cids))

    return new_id, created


# ── Strategy vs Execution, Confluence Edge & Missed-Step Analytics ───────────

def _playbook_descendant_ids(conn: sqlite3.Connection, root_pb_id: int | None, include_subs: bool = True) -> set[int] | None:
    if root_pb_id is None:
        return None
    target = {int(root_pb_id)}
    if not include_subs:
        return target
    cols = {r[1] for r in conn.execute("PRAGMA table_info(playbooks)").fetchall()}
    if "parent_id" not in cols:
        return target
    rows = conn.execute("SELECT id, parent_id FROM playbooks").fetchall()
    changed = True
    while changed:
        changed = False
        for r in rows:
            pid = r["parent_id"]
            rid = int(r["id"])
            if pid is not None and int(pid) in target and rid not in target:
                target.add(rid)
                changed = True
    return target


def _load_filtered_trades(
    conn: sqlite3.Connection,
    playbook_id: int | None = None,
    include_subs: bool = True,
    confluence_ids: list[int] | None = None,
    match_all: bool = True,
) -> list[dict]:
    pb_ids = _playbook_descendant_ids(conn, playbook_id, include_subs)
    rows = conn.execute(
        """
        SELECT t.*, p.title AS playbook_title
        FROM trades t
        LEFT JOIN playbooks p ON p.id = t.playbook_id
        ORDER BY t.date_time DESC, t.id DESC
        """
    ).fetchall()
    trades = [dict(r) for r in rows]

    if pb_ids is not None:
        trades = [t for t in trades if t.get("playbook_id") is not None and int(t["playbook_id"]) in pb_ids]

    req_cids = {int(x) for x in (confluence_ids or []) if x}
    if req_cids:
        tc_rows = conn.execute("SELECT trade_id, confluence_id FROM trade_confluences").fetchall()
        by_trade: dict[int, set[int]] = {}
        for r in tc_rows:
            by_trade.setdefault(int(r[0]), set()).add(int(r[1]))
        filtered: list[dict] = []
        for t in trades:
            t_cids = by_trade.get(int(t["id"]), set())
            if (req_cids.issubset(t_cids) if match_all else bool(req_cids & t_cids)):
                filtered.append(t)
        trades = filtered

    return trades


def _stats_summary(trades: list[dict]) -> dict:
    n = len(trades)
    actuals = [float(t.get("r_multiple") or 0.0) for t in trades]
    perfects = [float(t["perfect_r"]) for t in trades if t.get("perfect_r") is not None]
    paired = [(float(t.get("r_multiple") or 0.0), float(t["perfect_r"])) for t in trades if t.get("perfect_r") is not None]

    act_wins = sum(1 for r in actuals if r > 0)
    perf_wins = sum(1 for r in perfects if r > 0)
    gaps = [a - p for a, p in paired]

    return {
        "n": n,
        "n_perfect": len(perfects),
        "actual_win_pct": (act_wins / n * 100.0) if n else 0.0,
        "actual_avg_r": (sum(actuals) / n) if n else 0.0,
        "actual_total_r": sum(actuals),
        "perfect_win_pct": (perf_wins / len(perfects) * 100.0) if perfects else None,
        "perfect_avg_r": (sum(perfects) / len(perfects)) if perfects else None,
        "perfect_total_r": sum(perfects) if perfects else None,
        "avg_gap_r": (sum(gaps) / len(gaps)) if gaps else None,
        "total_gap_r": sum(gaps) if gaps else None,
    }


def _extract_checklist_tables(conn: sqlite3.Connection) -> tuple[dict[int, list[dict]], dict[int, set[int]], dict[int, set[int]]]:
    """
    Dynamically introspect playbook checklist rules and per-trade ticked rules.
    Returns:
      rules_by_pb: {playbook_id: [{"id": rule_id, "text": str}, ...]}
      checked_by_trade: {trade_id: {rule_id, ...}}
      explicit_missed_by_trade: {trade_id: {rule_id, ...}}
    """
    rules_by_pb: dict[int, list[dict]] = {}
    checked_by_trade: dict[int, set[int]] = {}
    explicit_missed_by_trade: dict[int, set[int]] = {}

    tables = [
        r[0]
        for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
    ]

    # 1. Find playbook checklist rules table
    rule_tbl = None
    rule_cols: list[str] = []
    for tbl in tables:
        tl = tbl.lower()
        if "check" in tl and "trade" not in tl:
            cols = [r[1] for r in conn.execute(f"PRAGMA table_info({tbl})").fetchall()]
            if any(c in cols for c in ("playbook_id", "setup_id")) and any(
                c in cols for c in ("text", "rule_text", "title", "content", "label", "item_text")
            ):
                rule_tbl = tbl
                rule_cols = cols
                break

    if rule_tbl:
        pb_col = next(c for c in rule_cols if c in ("playbook_id", "setup_id"))
        txt_col = next(c for c in rule_cols if c in ("text", "rule_text", "title", "content", "label", "item_text"))
        order_col = "sort_order ASC, id ASC" if "sort_order" in rule_cols else "id ASC"
        for r in conn.execute(f"SELECT id, {pb_col}, {txt_col} FROM {rule_tbl} ORDER BY {order_col}").fetchall():
            if r[1] is None or not str(r[2] or "").strip():
                continue
            rules_by_pb.setdefault(int(r[1]), []).append({"id": int(r[0]), "text": str(r[2]).strip()})

    # 2. Find trade checklist state table
    tc_tbl = None
    tc_cols: list[str] = []
    for tbl in tables:
        tl = tbl.lower()
        if "trade" in tl and ("check" in tl or "rule" in tl):
            cols = [r[1] for r in conn.execute(f"PRAGMA table_info({tbl})").fetchall()]
            if "trade_id" in cols and any(c in cols for c in ("checklist_item_id", "checklist_id", "item_id", "rule_id")):
                tc_tbl = tbl
                tc_cols = cols
                break

    if tc_tbl:
        item_col = next(c for c in tc_cols if c in ("checklist_item_id", "checklist_id", "item_id", "rule_id"))
        flag_col = next((c for c in tc_cols if c in ("checked", "is_checked", "completed", "met")), None)
        if flag_col:
            for r in conn.execute(f"SELECT trade_id, {item_col}, {flag_col} FROM {tc_tbl}").fetchall():
                tid, rid = int(r[0]), int(r[1])
                if r[2]:
                    checked_by_trade.setdefault(tid, set()).add(rid)
                else:
                    explicit_missed_by_trade.setdefault(tid, set()).add(rid)
        else:
            for r in conn.execute(f"SELECT trade_id, {item_col} FROM {tc_tbl}").fetchall():
                checked_by_trade.setdefault(int(r[0]), set()).add(int(r[1]))

    # 3. Also inspect JSON column on trades if present (fallback)
    t_cols = {r[1] for r in conn.execute("PRAGMA table_info(trades)").fetchall()}
    for json_col in ("checklist_json", "checklist_state", "checked_rules_json"):
        if json_col in t_cols:
            for r in conn.execute(f"SELECT id, {json_col} FROM trades WHERE {json_col} IS NOT NULL AND {json_col} != ''").fetchall():
                tid = int(r[0])
                try:
                    parsed = json.loads(r[1])
                    if isinstance(parsed, dict):
                        for k, v in parsed.items():
                            if str(k).isdigit():
                                (checked_by_trade if v else explicit_missed_by_trade).setdefault(tid, set()).add(int(k))
                    elif isinstance(parsed, list):
                        for x in parsed:
                            if str(x).isdigit():
                                checked_by_trade.setdefault(tid, set()).add(int(x))
                except Exception:
                    pass

    return rules_by_pb, checked_by_trade, explicit_missed_by_trade


def get_strategy_analytics_bundle(
    playbook_id: int | None = None,
    include_subs: bool = True,
    confluence_ids: list[int] | None = None,
    match_all: bool = True,
) -> dict:
    """
    Single comprehensive analytics query powering the Strategy Edge, Confluences & Missed Steps panel.
    """
    init_v40_schema()
    with database.get_conn() as conn:
        trades = _load_filtered_trades(conn, playbook_id, include_subs, confluence_ids, match_all)
        overall = _stats_summary(trades)

        # 1. Per-Setup Strategy vs. Execution breakdown
        by_pb: dict[tuple[int | None, str], list[dict]] = {}
        for t in trades:
            pid = int(t["playbook_id"]) if t.get("playbook_id") is not None else None
            ptitle = t.get("playbook_title") or "Off-Playbook"
            by_pb.setdefault((pid, ptitle), []).append(t)

        setup_rows: list[dict] = []
        for (pid, ptitle), tlist in by_pb.items():
            st = _stats_summary(tlist)
            st["playbook_id"] = pid
            st["title"] = ptitle
            setup_rows.append(st)
        setup_rows.sort(key=lambda r: (r["n"], r["actual_avg_r"]), reverse=True)

        # 2. Confluence Edge Matrix (measured against the current setup/trade baseline!)
        all_confs = [{"id": int(r[0]), "name": str(r[1])} for r in conn.execute("SELECT id, name FROM confluences ORDER BY LOWER(name) ASC").fetchall()]
        tc_rows = conn.execute("SELECT trade_id, confluence_id FROM trade_confluences").fetchall()
        trades_by_conf: dict[int, set[int]] = {}
        for r in tc_rows:
            trades_by_conf.setdefault(int(r[1]), set()).add(int(r[0]))
        trade_map = {int(t["id"]): t for t in trades}

        base_perf = overall["perfect_avg_r"]
        base_act = overall["actual_avg_r"]
        conf_rows: list[dict] = []
        for c in all_confs:
            cid = c["id"]
            matched = [trade_map[tid] for tid in trades_by_conf.get(cid, set()) if tid in trade_map]
            if not matched:
                continue
            st = _stats_summary(matched)
            st["confluence_id"] = cid
            st["name"] = c["name"]
            st["low_sample"] = st["n"] < 10
            st["perfect_delta"] = (
                round(st["perfect_avg_r"] - base_perf, 3)
                if (st["perfect_avg_r"] is not None and base_perf is not None)
                else None
            )
            st["actual_delta"] = round(st["actual_avg_r"] - base_act, 3) if overall["n"] else None
            conf_rows.append(st)
        conf_rows.sort(
            key=lambda r: (
                r["perfect_delta"] if r["perfect_delta"] is not None else (r["actual_delta"] or -999.0)
            ),
            reverse=True,
        )

        # 3. Missed Checklist Step Impact Analytics
        rules_by_pb, checked_by_trade, _explicit_missed = _extract_checklist_tables(conn)
        full_comp_trades: list[dict] = []
        missed_any_trades: list[dict] = []

        # Aggregate per-rule stats
        rule_buckets: dict[int, dict] = {}
        for t in trades:
            pid = int(t["playbook_id"]) if t.get("playbook_id") is not None else None
            if pid is None or pid not in rules_by_pb or not rules_by_pb[pid]:
                continue
            tid = int(t["id"])
            pb_rules = rules_by_pb[pid]
            ticked = checked_by_trade.get(tid, set())
            all_met = True
            for rule in pb_rules:
                rid = rule["id"]
                b = rule_buckets.setdefault(
                    rid,
                    {
                        "rule_id": rid,
                        "playbook_id": pid,
                        "playbook_title": t.get("playbook_title") or "",
                        "text": rule["text"],
                        "met": [],
                        "missed": [],
                    },
                )
                if rid in ticked:
                    b["met"].append(t)
                else:
                    b["missed"].append(t)
                    all_met = False
            (full_comp_trades if all_met else missed_any_trades).append(t)

        step_rows: list[dict] = []
        for b in rule_buckets.values():
            ms = _stats_summary(b["met"])
            xs = _stats_summary(b["missed"])
            delta_act = (ms["actual_avg_r"] - xs["actual_avg_r"]) if (ms["n"] and xs["n"]) else None
            delta_perf = (
                (ms["perfect_avg_r"] - xs["perfect_avg_r"])
                if (ms["perfect_avg_r"] is not None and xs["perfect_avg_r"] is not None)
                else None
            )
            step_rows.append(
                {
                    "rule_id": b["rule_id"],
                    "playbook_title": b["playbook_title"],
                    "text": b["text"],
                    "met_n": ms["n"],
                    "met_win_pct": ms["actual_win_pct"],
                    "met_perfect_r": ms["perfect_avg_r"],
                    "met_actual_r": ms["actual_avg_r"],
                    "missed_n": xs["n"],
                    "missed_win_pct": xs["actual_win_pct"],
                    "missed_perfect_r": xs["perfect_avg_r"],
                    "missed_actual_r": xs["actual_avg_r"],
                    "delta_perfect_r": delta_perf,
                    "delta_actual_r": delta_act,
                }
            )
        step_rows.sort(key=lambda r: (r["missed_n"], r["met_n"]), reverse=True)

        return {
            "overall": overall,
            "compliance_full": _stats_summary(full_comp_trades),
            "compliance_missed": _stats_summary(missed_any_trades),
            "setup_rows": setup_rows,
            "confluence_rows": conf_rows,
            "step_rows": step_rows,
            "trade_ids": [int(t["id"]) for t in trades],
        }


def get_filtered_chart_deck(
    scope: str = "all",  # "all" | "playbook" | "journal" | "untraded" | "promoted"
    playbook_id: int | None = None,
    include_subs: bool = True,
    confluence_ids: list[int] | None = None,
    match_all: bool = True,
) -> list[dict]:
    """
    Build a Lightbox-ready chart deck across Playbook (untraded & promoted) and/or Journal trades,
    filtered by Playbook setup and multi-select Confluences.
    """
    init_v40_schema()
    req_cids = {int(x) for x in (confluence_ids or []) if x}

    with database.get_conn() as conn:
        pb_ids = _playbook_descendant_ids(conn, playbook_id, include_subs)
        pb_titles = {int(r[0]): str(r[1]) for r in conn.execute("SELECT id, title FROM playbooks").fetchall()}

        img_conf_map: dict[int, set[int]] = {}
        for r in conn.execute("SELECT image_id, confluence_id FROM image_confluences").fetchall():
            img_conf_map.setdefault(int(r[0]), set()).add(int(r[1]))

        trade_conf_map: dict[int, set[int]] = {}
        for r in conn.execute("SELECT trade_id, confluence_id FROM trade_confluences").fetchall():
            trade_conf_map.setdefault(int(r[0]), set()).add(int(r[1]))

        conf_name_map = {int(r[0]): str(r[1]) for r in conn.execute("SELECT id, name FROM confluences").fetchall()}

        trade_map: dict[int, dict] = {}
        for r in conn.execute(
            "SELECT t.*, p.title AS playbook_title FROM trades t LEFT JOIN playbooks p ON p.id = t.playbook_id"
        ).fetchall():
            trade_map[int(r["id"])] = dict(r)

        rows = conn.execute("SELECT * FROM images ORDER BY id DESC").fetchall()
        deck: list[dict] = []

        for r in rows:
            rec = dict(r)
            lt = rec.get("linked_type") or ""
            lid = int(rec["linked_id"]) if rec.get("linked_id") is not None else None
            origin_tid = rec.get("origin_trade_id")

            if scope == "journal" and lt != "trade":
                continue
            if scope == "playbook" and lt != "playbook":
                continue
            if scope == "untraded" and not (lt == "playbook" and origin_tid is None):
                continue
            if scope == "promoted" and not (lt == "playbook" and origin_tid is not None):
                continue

            # Resolve setup ID & trade
            rec_pb_id = None
            tr = None
            if lt == "trade" and lid in trade_map:
                tr = trade_map[lid]
                rec["trade"] = tr
                rec_pb_id = int(tr["playbook_id"]) if tr.get("playbook_id") is not None else None
            elif lt == "playbook" and lid is not None:
                rec_pb_id = lid
                rec["_setup_title"] = pb_titles.get(lid, "")

            if pb_ids is not None:
                if rec_pb_id is None or rec_pb_id not in pb_ids:
                    continue

            eff_cids = set(img_conf_map.get(int(rec["id"]), set()))
            if lt == "trade" and lid is not None:
                eff_cids.update(trade_conf_map.get(lid, set()))

            if req_cids:
                if match_all and not req_cids.issubset(eff_cids):
                    continue
                if not match_all and not (req_cids & eff_cids):
                    continue

            rec["_confluence_names"] = sorted([conf_name_map[c] for c in eff_cids if c in conf_name_map], key=str.lower)
            deck.append(rec)

    return deck
