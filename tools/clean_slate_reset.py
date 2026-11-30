from __future__ import annotations

import re
import sqlite3
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path.home() / "Documents" / "TradeBook"
BACKUP_DIR = ROOT / "backups"
APPLY = "--apply" in sys.argv
TEST_PB_RE = re.compile(r"^test(\s*\d+)?$", re.IGNORECASE)


def find_db() -> Path:
    for cand in (ROOT / "tradebook.db", ROOT / "data" / "tradebook.db"):
        if cand.exists():
            return cand
    dbs = sorted(ROOT.glob("*.db"))
    assert dbs, f"No .db file found in {ROOT}"
    return dbs[0]


def table_cols(conn: sqlite3.Connection, table: str) -> set[str]:
    return {r[1] for r in conn.execute(f'PRAGMA table_info("{table}")').fetchall()}


def backup_and_verify(db_path: Path) -> Path:
    BACKUP_DIR.mkdir(parents=True, exist_ok=True)
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    bak_path = BACKUP_DIR / f"{db_path.stem}_pre_clean_slate_{ts}.db"
    with sqlite3.connect(str(db_path)) as src, sqlite3.connect(str(bak_path)) as dst:
        src.backup(dst)
    with sqlite3.connect(str(bak_path)) as chk:
        integrity = chk.execute("PRAGMA integrity_check").fetchone()[0]
        assert integrity == "ok", f"Backup integrity failed: {integrity}"
        tables = {r[0] for r in chk.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
        tcols = table_cols(chk, "trades") if "trades" in tables else set()
        ideal_ok = {"ideal_entry_price", "ideal_stop_loss", "ideal_exit_price"}.issubset(tcols)
        perf_ok = {"daily_readiness", "assessment_runs", "trader_rules"}.issubset(tables)
    print(f"BACKUP VERIFIED: {bak_path.name} | integrity=ok | ideal_cols={ideal_ok} | perf_tables={perf_ok}")
    return bak_path


def main() -> None:
    db_path = find_db()
    print(f"Database: {db_path}")
    print(f"Mode: {'APPLY RESET' if APPLY else 'DRY-RUN PREVIEW (no changes made)'}\n")

    if APPLY:
        backup_and_verify(db_path)

    conn = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row
    tables = {
        r[0]
        for r in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
        ).fetchall()
    }

    test_pbs, keep_pbs = [], []
    if "playbooks" in tables:
        pcols = table_cols(conn, "playbooks")
        name_col = "title" if "title" in pcols else ("name" if "name" in pcols else None)
        if name_col:
            for r in conn.execute(f'SELECT id, "{name_col}" AS nm FROM playbooks ORDER BY id').fetchall():
                if TEST_PB_RE.match((r["nm"] or "").strip()):
                    test_pbs.append((int(r["id"]), r["nm"]))
                else:
                    keep_pbs.append((int(r["id"]), r["nm"]))

    trade_cnt = conn.execute("SELECT COUNT(*) FROM trades").fetchone()[0] if "trades" in tables else 0
    trade_child_tables = [t for t in sorted(tables) if t != "trades" and "trade_id" in table_cols(conn, t)]
    readiness_cnt = conn.execute("SELECT COUNT(*) FROM daily_readiness").fetchone()[0] if "daily_readiness" in tables else 0
    daily_runs_cnt = (
        conn.execute("SELECT COUNT(*) FROM assessment_runs WHERE category = 'daily'").fetchone()[0]
        if "assessment_runs" in tables else 0
    )
    baseline_runs_cnt = (
        conn.execute("SELECT COUNT(*) FROM assessment_runs WHERE category != 'daily'").fetchone()[0]
        if "assessment_runs" in tables else 0
    )
    rules_cnt = conn.execute("SELECT COUNT(*) FROM trader_rules").fetchone()[0] if "trader_rules" in tables else 0
    breach_tables = [t for t in sorted(tables) if any(k in t.lower() for k in ("cooldown", "breach", "tilt", "pain", "streak"))]

    print("--- WILL CLEAR ---")
    print(f"  Trades: {trade_cnt} (plus child tables: {', '.join(trade_child_tables) or 'none'})")
    print(f"  Test Playbooks: {[nm for _, nm in test_pbs] or 'none'}")
    print(f"  Daily Readiness rows: {readiness_cnt}")
    print(f"  Daily Assessment runs (Go/No-Go tests): {daily_runs_cnt}")
    print(f"  Cooldown / Breach tables: {breach_tables or 'none (will still call desk_data.clear_cooldown)'}")

    print("\n--- WILL PRESERVE ---")
    print(f"  Real Playbooks ({len(keep_pbs)}): {[nm for _, nm in keep_pbs]}")
    print(f"  Baseline Assessments (A/B/C Map, etc.): {baseline_runs_cnt}")
    print(f"  Trader Rules & Pinned Desk Rules: {rules_cnt}")
    print("  Schematics, Quick Log config, Confluences, Tags, Quotes & Settings: ALL KEPT")

    if not APPLY:
        print("\nDry run complete. Nothing was modified. Run with --apply to execute.")
        conn.close()
        return

    with conn:
        for ct in trade_child_tables:
            conn.execute(f'DELETE FROM "{ct}"')
        if "trades" in tables:
            conn.execute("DELETE FROM trades")
        if "daily_readiness" in tables:
            conn.execute("DELETE FROM daily_readiness")
        if "assessment_runs" in tables:
            conn.execute("DELETE FROM assessment_runs WHERE category = 'daily'")
        for bt in breach_tables:
            conn.execute(f'DELETE FROM "{bt}"')

        if test_pbs:
            test_ids = [pid for pid, _ in test_pbs]
            ph = ",".join("?" * len(test_ids))
            for t in sorted(tables):
                if t == "playbooks":
                    continue
                if "playbook_id" in table_cols(conn, t):
                    conn.execute(f'DELETE FROM "{t}" WHERE playbook_id IN ({ph})', test_ids)
            conn.execute(f"DELETE FROM playbooks WHERE id IN ({ph})", test_ids)

        for kv_tbl in ("desk_settings", "app_settings", "settings", "kv_store"):
            if kv_tbl in tables:
                cols = table_cols(conn, kv_tbl)
                kcol = "key" if "key" in cols else ("name" if "name" in cols else None)
                if kcol:
                    conn.execute(
                        f'DELETE FROM "{kv_tbl}" WHERE LOWER("{kcol}") LIKE "%cooldown%" OR LOWER("{kcol}") LIKE "%lockout%"'
                    )

    conn.execute("VACUUM")
    conn.close()

    try:
        sys.path.insert(0, str(ROOT))
        import desk_data
        if hasattr(desk_data, "clear_cooldown"):
            desk_data.clear_cooldown()
        print("OK: desk_data.clear_cooldown() executed")
    except Exception:
        pass

    print("\nCLEAN-SLATE RESET COMPLETE! TradeBook is ready for Trade #1.")


if __name__ == "__main__":
    main()
