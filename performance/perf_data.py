from __future__ import annotations

import json
from datetime import datetime

import database

RISK_MODES = ("Full Size", "Reduced Risk", "Observe Only")
RULE_TYPES = ("counter_rule", "a_game", "b_game_tell", "c_game_trigger", "reset_protocol")

DEFAULT_PROCESS_FOCI = [
    "Wait for 15s candle close — zero anticipated entries",
    "Respect structural stop — zero widening or adding",
    "Hold winners to planned target — no early cuts",
    "Only take clean A+ playbook setups",
]

DEFAULT_B_GAME_TELLS = [
    "Flipping Timeframes",
    "Leaning Forward / Tense",
    "Annoyed at Missed Move",
    "Watching P&L",
    "Urge to Make Back Loss",
    "Chasing Candle Wicks",
]

_LEAK_TO_FOCUS_MAP = {
    "anticipated": "Wait for candle close — zero anticipated entries",
    "chased": "Let extended moves go — never chase past trigger",
    "moved stop": "Hard stop stays locked — zero moving stops",
    "added to loser": "One entry per idea — never add to a loser",
    "froze / late exit": "Respect invalidation instantly — zero freezing",
    "cut winner early": "Hold winners to structural target — no early cuts",
    "revenge/tilt": "Mandatory pause after any loss — zero revenge trades",
    "overtraded": "Wait for clean A+ playbook triggers only",
    "no playbook/impulse": "Stalk before clicking — zero impulse trades",
    "chop/mid-range": "Hands off mid-range chop — wait for key levels",
}

_SCHEMA_READY = False


def _now_dt() -> datetime:
    try:
        import desk_data
        return desk_data.london_now()
    except Exception:
        return datetime.now()


def today_session_date() -> str:
    return _now_dt().strftime("%Y-%m-%d")


def _now_iso() -> str:
    return _now_dt().strftime("%Y-%m-%d %H:%M:%S")


def init_performance_schema() -> None:
    global _SCHEMA_READY
    if _SCHEMA_READY:
        return
    with database.get_conn() as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS daily_readiness (
                session_date TEXT PRIMARY KEY,
                sleep_state TEXT DEFAULT '',
                energy_state TEXT DEFAULT '',
                stress_state TEXT DEFAULT '',
                baggage_json TEXT DEFAULT '[]',
                risk_mode TEXT DEFAULT '',
                process_focus TEXT DEFAULT '',
                eod_focus_result TEXT DEFAULT '',
                eod_lowest_state TEXT DEFAULT '',
                eod_tells_json TEXT DEFAULT '[]',
                eod_note TEXT DEFAULT '',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS assessment_runs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                module_key TEXT NOT NULL,
                category TEXT NOT NULL,
                session_date TEXT NOT NULL,
                score_summary TEXT DEFAULT '',
                metrics_json TEXT DEFAULT '{}',
                notes TEXT DEFAULT '',
                created_at TEXT NOT NULL
            )
            """
        )
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_assessment_module_date "
            "ON assessment_runs (module_key, session_date, id)"
        )
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_assessment_date "
            "ON assessment_runs (session_date)"
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS trader_rules (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                source_module TEXT DEFAULT 'manual',
                rule_type TEXT DEFAULT 'counter_rule',
                title TEXT NOT NULL,
                detail TEXT DEFAULT '',
                pinned_to_desk INTEGER DEFAULT 0,
                active INTEGER DEFAULT 1,
                created_at TEXT NOT NULL
            )
            """
        )
    _SCHEMA_READY = True


def _decode_readiness_row(row) -> dict | None:
    if row is None:
        return None
    d = dict(row)
    for jcol, out_key in (("baggage_json", "baggage"), ("eod_tells_json", "eod_tells")):
        try:
            parsed = json.loads(d.get(jcol) or "[]")
            d[out_key] = parsed if isinstance(parsed, list) else []
        except Exception:
            d[out_key] = []
    return d


def get_daily_readiness(session_date: str | None = None) -> dict | None:
    init_performance_schema()
    sdate = (session_date or today_session_date()).strip()
    with database.get_conn() as conn:
        row = conn.execute(
            "SELECT * FROM daily_readiness WHERE session_date = ?",
            (sdate,),
        ).fetchone()
    return _decode_readiness_row(row)


def get_today_readiness() -> dict | None:
    return get_daily_readiness(today_session_date())


def get_readiness_for_trade_date(date_time_str: str) -> dict | None:
    s = (date_time_str or "").strip()
    if len(s) < 10:
        return None
    return get_daily_readiness(s[:10])


def save_daily_readiness(payload: dict, session_date: str | None = None) -> dict:
    init_performance_schema()
    sdate = (session_date or payload.get("session_date") or today_session_date()).strip()
    existing = get_daily_readiness(sdate) or {}
    now_s = _now_iso()

    def _pick_str(key: str) -> str:
        if key in payload and payload[key] is not None:
            return str(payload[key]).strip()
        return str(existing.get(key) or "").strip()

    def _pick_list(key: str) -> list[str]:
        if key in payload and isinstance(payload[key], list):
            return [str(x).strip() for x in payload[key] if str(x).strip()]
        return list(existing.get(key) or [])

    sleep_s = _pick_str("sleep_state")
    energy_s = _pick_str("energy_state")
    stress_s = _pick_str("stress_state")
    baggage = _pick_list("baggage")
    risk_mode = _pick_str("risk_mode")
    focus = _pick_str("process_focus")
    eod_res = _pick_str("eod_focus_result")
    eod_low = _pick_str("eod_lowest_state")
    eod_tells = _pick_list("eod_tells")
    eod_note = _pick_str("eod_note")
    created = str(existing.get("created_at") or now_s)

    with database.get_conn() as conn:
        conn.execute(
            """
            INSERT INTO daily_readiness (
                session_date, sleep_state, energy_state, stress_state,
                baggage_json, risk_mode, process_focus,
                eod_focus_result, eod_lowest_state, eod_tells_json, eod_note,
                created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(session_date) DO UPDATE SET
                sleep_state = excluded.sleep_state,
                energy_state = excluded.energy_state,
                stress_state = excluded.stress_state,
                baggage_json = excluded.baggage_json,
                risk_mode = excluded.risk_mode,
                process_focus = excluded.process_focus,
                eod_focus_result = excluded.eod_focus_result,
                eod_lowest_state = excluded.eod_lowest_state,
                eod_tells_json = excluded.eod_tells_json,
                eod_note = excluded.eod_note,
                updated_at = excluded.updated_at
            """,
            (
                sdate,
                sleep_s,
                energy_s,
                stress_s,
                json.dumps(baggage, ensure_ascii=False),
                risk_mode,
                focus,
                eod_res,
                eod_low,
                json.dumps(eod_tells, ensure_ascii=False),
                eod_note,
                created,
                now_s,
            ),
        )
    return get_daily_readiness(sdate) or {}


def list_recent_readiness(limit: int = 14) -> list[dict]:
    init_performance_schema()
    with database.get_conn() as conn:
        rows = conn.execute(
            "SELECT * FROM daily_readiness ORDER BY session_date DESC LIMIT ?",
            (int(limit),),
        ).fetchall()
    return [d for r in rows if (d := _decode_readiness_row(r)) is not None]


def recommend_risk_mode(
    sleep_state: str,
    energy_state: str,
    stress_state: str,
    baggage: list[str] | None = None,
    go_nogo_metrics: dict | None = None,
) -> tuple[str, str]:
    flags = [str(x).strip() for x in (baggage or []) if str(x).strip() and str(x).strip() != "Clear & Detached"]
    has_gng = isinstance(go_nogo_metrics, dict) and bool(go_nogo_metrics)
    if not (sleep_state or energy_state or stress_state or flags or ("Clear & Detached" in (baggage or [])) or has_gng):
        return "", "Select your physiological baseline and mental carryover to calculate a suggested risk tier."

    score = 0.0
    reasons: list[str] = []

    if sleep_state == "Compromised":
        score += 2.5
        reasons.append("compromised sleep")
    elif sleep_state == "Neutral":
        score += 0.5

    if energy_state == "Low":
        score += 2.0
        reasons.append("low energy")
    elif energy_state == "Steady":
        score += 0.5

    if stress_state == "Heavy":
        score += 2.5
        reasons.append("heavy external stress")
    elif stress_state == "Mild":
        score += 1.0
        reasons.append("mild distraction")

    high_risk_flags = {"Urgency to Make Money", "Fatigued"}
    for f in flags:
        score += 2.0 if f in high_risk_flags else 1.5
    if flags:
        reasons.append(f"{len(flags)} emotional carryover flag{'s' if len(flags) != 1 else ''}")

    if has_gng:
        fa = int(go_nogo_metrics.get("false_alarms") or 0)
        om = int(go_nogo_metrics.get("omissions") or 0)
        rt_delta = go_nogo_metrics.get("rt_delta_ms")
        if fa >= 2:
            score += 2.5
            reasons.append(f"{fa} Go/No-Go impulse clicks")
        elif fa == 1:
            score += 1.5
            reasons.append("1 Go/No-Go impulse click")
        if om >= 2 or (isinstance(rt_delta, (int, float)) and rt_delta >= 55):
            score += 2.0
            reasons.append("sluggish Go/No-Go RT")
        elif om == 1 or (isinstance(rt_delta, (int, float)) and rt_delta >= 30):
            score += 1.0
            reasons.append("slower Go/No-Go RT")

    if score >= 5.0:
        why = ", ".join(reasons[:3]) or "multiple compromised inputs"
        return "Observe Only", f"Suggested: Observe Only ({why}). Protect capital and read tape."
    if score >= 2.0:
        why = ", ".join(reasons[:3]) or "minor friction detected"
        return "Reduced Risk", f"Suggested: Reduced Risk ({why}). Trade A+ setups only at reduced size."
    return "Full Size", "Suggested: Full Size. Baseline and impulse control are sharp for standard playbook execution." 


def get_recent_leak_suggestions(limit: int = 4) -> list[tuple[str, str]]:
    init_performance_schema()
    out: list[tuple[str, str]] = []
    seen_focus: set[str] = set()

    try:
        with database.get_conn() as conn:
            rows = conn.execute(
                """
                SELECT tg.name AS tag_name, COUNT(*) AS cnt
                FROM trade_tags tt
                JOIN tags tg ON tg.id = tt.tag_id
                JOIN trades tr ON tr.id = tt.trade_id
                WHERE LOWER(COALESCE(tg.category, '')) IN ('mistake', 'leak')
                  AND COALESCE(tr.trade_status, 'Live') = 'Live'
                GROUP BY tg.id
                ORDER BY cnt DESC, tg.name ASC
                LIMIT ?
                """,
                (int(limit),),
            ).fetchall()
            for r in rows:
                name = str(r["tag_name"] or "").strip()
                cnt = int(r["cnt"] or 0)
                if not name:
                    continue
                focus = _LEAK_TO_FOCUS_MAP.get(name.lower(), f"Eliminate '{name}' on every trade today")
                if focus.lower() not in seen_focus:
                    seen_focus.add(focus.lower())
                    out.append((f"{name} ({cnt}x)", focus))
    except Exception:
        pass

    for fallback in DEFAULT_PROCESS_FOCI:
        if len(out) >= limit:
            break
        if fallback.lower() not in seen_focus:
            seen_focus.add(fallback.lower())
            short_lbl = fallback.split("—")[0].strip()
            out.append((short_lbl, fallback))
    return out[:limit]


def get_b_game_tell_options() -> list[str]:
    """Uses user-defined B-Game tells from A/B/C-Game Map when configured; falls back to defaults."""
    init_performance_schema()
    custom: list[str] = []
    seen: set[str] = set()
    try:
        for r in get_trader_rules(rule_type="b_game_tell", active_only=True):
            t = str(r.get("title") or "").strip()
            if t and t.lower() not in seen:
                seen.add(t.lower())
                custom.append(t)
    except Exception:
        pass
    return custom if custom else list(DEFAULT_B_GAME_TELLS)


def save_assessment_run(
    module_key: str,
    category: str,
    score_summary: str,
    metrics: dict | None = None,
    notes: str = "",
    session_date: str | None = None,
) -> int:
    init_performance_schema()
    sdate = (session_date or today_session_date()).strip()
    now_s = _now_iso()
    with database.get_conn() as conn:
        cur = conn.execute(
            """
            INSERT INTO assessment_runs (
                module_key, category, session_date, score_summary,
                metrics_json, notes, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                str(module_key).strip(),
                str(category).strip(),
                sdate,
                str(score_summary or "").strip(),
                json.dumps(metrics or {}, ensure_ascii=False),
                str(notes or "").strip(),
                now_s,
            ),
        )
        return int(cur.lastrowid)


def _decode_run_row(row) -> dict | None:
    if row is None:
        return None
    d = dict(row)
    try:
        parsed = json.loads(d.get("metrics_json") or "{}")
        d["metrics"] = parsed if isinstance(parsed, dict) else {}
    except Exception:
        d["metrics"] = {}
    return d


def get_latest_assessment_run(module_key: str, session_date: str | None = None) -> dict | None:
    init_performance_schema()
    with database.get_conn() as conn:
        if session_date:
            row = conn.execute(
                "SELECT * FROM assessment_runs WHERE module_key = ? AND session_date = ? ORDER BY id DESC LIMIT 1",
                (str(module_key).strip(), str(session_date).strip()),
            ).fetchone()
        else:
            row = conn.execute(
                "SELECT * FROM assessment_runs WHERE module_key = ? ORDER BY id DESC LIMIT 1",
                (str(module_key).strip(),),
            ).fetchone()
    return _decode_run_row(row)


def get_assessment_history(module_key: str, limit: int = 30) -> list[dict]:
    init_performance_schema()
    with database.get_conn() as conn:
        rows = conn.execute(
            "SELECT * FROM assessment_runs WHERE module_key = ? ORDER BY id DESC LIMIT ?",
            (str(module_key).strip(), int(limit)),
        ).fetchall()
    return [d for r in rows if (d := _decode_run_row(r)) is not None]


def get_trader_rules(rule_type: str | None = None, active_only: bool = True) -> list[dict]:
    init_performance_schema()
    clauses: list[str] = []
    params: list = []
    if active_only:
        clauses.append("active = 1")
    if rule_type:
        clauses.append("rule_type = ?")
        params.append(str(rule_type).strip())
    where = (" WHERE " + " AND ".join(clauses)) if clauses else ""
    with database.get_conn() as conn:
        rows = conn.execute(
            f"SELECT * FROM trader_rules{where} ORDER BY pinned_to_desk DESC, id DESC",
            tuple(params),
        ).fetchall()
    return [dict(r) for r in rows]


def save_trader_rule(
    title: str,
    detail: str = "",
    rule_type: str = "counter_rule",
    source_module: str = "manual",
    pinned_to_desk: bool = False,
) -> int:
    init_performance_schema()
    t = str(title or "").strip()
    if not t:
        raise ValueError("Rule title cannot be empty")
    rt = rule_type if rule_type in RULE_TYPES else "counter_rule"
    with database.get_conn() as conn:
        cur = conn.execute(
            """
            INSERT INTO trader_rules (
                source_module, rule_type, title, detail, pinned_to_desk, active, created_at
            ) VALUES (?, ?, ?, ?, ?, 1, ?)
            """,
            (
                str(source_module or "manual").strip(),
                rt,
                t,
                str(detail or "").strip(),
                1 if pinned_to_desk else 0,
                _now_iso(),
            ),
        )
        return int(cur.lastrowid)


def delete_trader_rule(rule_id: int) -> None:
    init_performance_schema()
    with database.get_conn() as conn:
        conn.execute("DELETE FROM trader_rules WHERE id = ?", (int(rule_id),))


def toggle_rule_pin(rule_id: int, pinned: bool) -> None:
    init_performance_schema()
    with database.get_conn() as conn:
        conn.execute(
            "UPDATE trader_rules SET pinned_to_desk = ? WHERE id = ?",
            (1 if pinned else 0, int(rule_id)),
        )

def replace_module_rules(source_module: str, items: list[dict]) -> None:
    """Atomically replace all trader_rules owned by a specific module (e.g. abc_game_map)."""
    init_performance_schema()
    mod = str(source_module or "").strip()
    if not mod:
        raise ValueError("source_module cannot be empty")
    now_s = _now_iso()
    with database.get_conn() as conn:
        conn.execute("DELETE FROM trader_rules WHERE source_module = ?", (mod,))
        for it in items:
            title = str(it.get("title") or "").strip()
            if not title:
                continue
            rt = str(it.get("rule_type") or "counter_rule").strip()
            if rt not in RULE_TYPES:
                rt = "counter_rule"
            detail = str(it.get("detail") or "").strip()
            pinned = 1 if it.get("pinned_to_desk") else 0
            conn.execute(
                """
                INSERT INTO trader_rules (
                    source_module, rule_type, title, detail, pinned_to_desk, active, created_at
                ) VALUES (?, ?, ?, ?, ?, 1, ?)
                """,
                (mod, rt, title, detail, pinned, now_s),
            )

def get_pinned_desk_rules() -> list[dict]:
    """Return all active rules pinned to Desk Hub with formatted display_text."""
    init_performance_schema()
    with database.get_conn() as conn:
        rows = conn.execute(
            "SELECT * FROM trader_rules WHERE active = 1 AND pinned_to_desk = 1 ORDER BY id DESC"
        ).fetchall()
    out: list[dict] = []
    for r in rows:
        d = dict(r)
        title = str(d.get("title") or "").strip()
        detail = str(d.get("detail") or "").strip()
        if d.get("rule_type") == "c_game_trigger" and detail:
            d["display_text"] = f"{title}  ->  {detail}"
        else:
            d["display_text"] = title
        out.append(d)
    return out


def get_readiness_pulse_14d(days: int = 14) -> dict:
    init_performance_schema()
    recent = list_recent_readiness(limit=max(1, int(days)))
    focus_yes = 0
    focus_total = 0
    a_game_cnt = 0
    eod_total = 0
    tell_counts: dict[str, int] = {}

    for r in recent:
        fres = str(r.get("eod_focus_result") or "").strip()
        if fres:
            focus_total += 1
            if fres.lower() == "yes":
                focus_yes += 1
        lstate = str(r.get("eod_lowest_state") or "").strip()
        if lstate:
            eod_total += 1
            if lstate == "A-Game":
                a_game_cnt += 1
        for t in (r.get("eod_tells") or []):
            clean = str(t or "").strip()
            if clean:
                tell_counts[clean] = tell_counts.get(clean, 0) + 1

    top_tell = ""
    top_tell_count = 0
    if tell_counts:
        top_tell, top_tell_count = max(tell_counts.items(), key=lambda kv: kv[1])

    gng_runs = get_assessment_history("go_nogo", limit=max(1, int(days)))
    rts = [
        float((r.get("metrics") or {}).get("median_rt_ms"))
        for r in gng_runs
        if (r.get("metrics") or {}).get("median_rt_ms") is not None
    ]
    gng_latest_rt = round(rts[0]) if rts else None
    gng_avg_rt = round(sum(rts) / len(rts)) if rts else None
    gng_delta = (gng_latest_rt - gng_avg_rt) if (gng_latest_rt is not None and gng_avg_rt is not None and len(rts) >= 2) else None

    today_rec = get_today_readiness()
    today_eod_done = bool(today_rec and (today_rec.get("eod_focus_result") or today_rec.get("eod_lowest_state")))

    return {
        "sessions_logged": len(recent),
        "eod_completed": max(eod_total, focus_total),
        "focus_yes": focus_yes,
        "focus_total": focus_total,
        "focus_pct": round(100.0 * focus_yes / focus_total) if focus_total > 0 else None,
        "a_game_pct": round(100.0 * a_game_cnt / eod_total) if eod_total > 0 else None,
        "top_tell": top_tell,
        "top_tell_count": top_tell_count,
        "gng_runs": len(rts),
        "gng_latest_rt": gng_latest_rt,
        "gng_avg_rt": gng_avg_rt,
        "gng_delta_ms": gng_delta,
        "today_eod_done": today_eod_done,
        "today_risk_mode": str((today_rec or {}).get("risk_mode") or ""),
    }
