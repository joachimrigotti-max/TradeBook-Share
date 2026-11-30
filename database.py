from __future__ import annotations

import json
import os
import re
import shutil
import sqlite3
import uuid
import zipfile
from datetime import datetime, timedelta
from pathlib import Path

# _TRADEBOOK_FROZEN_PATCH
import os as _tb_os, sys as _tb_sys, shutil as _tb_shutil
BUNDLE_DIR = Path(getattr(_tb_sys, "_MEIPASS", Path(__file__).resolve().parent))
if getattr(_tb_sys, "frozen", False):
    BASE_DIR = Path.home() / "Documents" / "TradeBookData"
    BASE_DIR.mkdir(parents=True, exist_ok=True)
    _seed_db = BUNDLE_DIR / "tradebook.db"
    if _seed_db.exists() and not (BASE_DIR / "tradebook.db").exists():
        _tb_shutil.copy2(_seed_db, BASE_DIR / "tradebook.db")
    _seed_assets = BUNDLE_DIR / "assets"
    if _seed_assets.exists() and not (BASE_DIR / "assets").exists():
        _tb_shutil.copytree(_seed_assets, BASE_DIR / "assets", dirs_exist_ok=True)
    _tb_os.chdir(str(BASE_DIR))
else:
    BASE_DIR = Path(__file__).resolve().parent
DB_PATH = BASE_DIR / "tradebook.db"
ASSETS_DIR = BASE_DIR / "assets"
IMAGES_DIR = ASSETS_DIR / "images"
PLAYBOOK_IMAGES_DIR = IMAGES_DIR / "playbooks"
TRADE_IMAGES_DIR = IMAGES_DIR / "trades"

FUTURES_POINT_VALUES: dict[str, float] = {
    "ES": 50.0,
    "MES": 5.0,
    "NQ": 20.0,
    "MNQ": 2.0,
    "YM": 5.0,
    "MYM": 0.5,
    "GC": 100.0,
    "MGC": 10.0,
    "CL": 1000.0,
    "MCL": 100.0,
}

DEFAULT_STRENGTH_CHIPS: list[str] = [
    "A+ Confluence",
    "Waited for Trigger",
    "Pressed Winner",
    "Instant Scratch/Stop",
    "Clean Re-Entry",
]

DEFAULT_LEAK_CHIPS: list[str] = [
    "No Playbook/Impulse",
    "Married to Bias",
    "Chop/Mid-Range",
    "Revenge/Tilt",
    "Scared Money",
    "Overtraded",
    "Ignored Context",
]

EXECUTION_PILL_OPTIONS: dict[str, list[str]] = {
    "entry_tag": ["Anticipated", "Textbook", "Late", "Chased"],
    "stop_tag": ["Too Tight", "Structural", "Too Wide", "Moved/Ignored"],
    "exit_tag": ["Cut Early", "Target Hit", "Trailed Well", "Held Too Long"],
    "size_tag": ["Undersized", "Right-Sized", "Oversized", "Failed to Add"],
    "market_regime": ["Trend", "Range", "Chop", "News"],
    "mental_state": ["A-Game", "B-Game", "C-Game"],
}


def resolve_futures_multiplier(symbol: str) -> tuple[str, float] | None:
    clean = symbol.strip().upper().lstrip("/")
    if not clean:
        return None
    if clean in FUTURES_POINT_VALUES:
        return clean, FUTURES_POINT_VALUES[clean]

    for root in sorted(FUTURES_POINT_VALUES.keys(), key=len, reverse=True):
        if clean.startswith(root):
            suffix = clean[len(root):]
            if re.fullmatch(r"([12]!|[FGHJKMNQUVXZ]\d{1,4})", suffix):
                return root, FUTURES_POINT_VALUES[root]
    return None


def get_conn() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    return conn


def _ensure_column(conn: sqlite3.Connection, table: str, col_name: str, col_def: str) -> None:
    existing = {row["name"] for row in conn.execute(f"PRAGMA table_info({table})").fetchall()}
    if col_name not in existing:
        conn.execute(f"ALTER TABLE {table} ADD COLUMN {col_name} {col_def}")


def _seed_default_smb_chips(conn: sqlite3.Connection) -> None:
    for chip in DEFAULT_STRENGTH_CHIPS:
        row = conn.execute("SELECT id FROM tags WHERE LOWER(name) = LOWER(?)", (chip,)).fetchone()
        if not row:
            conn.execute("INSERT INTO tags (name, category) VALUES (?, 'Strength')", (chip,))
    for chip in DEFAULT_LEAK_CHIPS:
        row = conn.execute("SELECT id FROM tags WHERE LOWER(name) = LOWER(?)", (chip,)).fetchone()
        if not row:
            conn.execute("INSERT INTO tags (name, category) VALUES (?, 'Mistake')", (chip,))


def init_db() -> None:
    PLAYBOOK_IMAGES_DIR.mkdir(parents=True, exist_ok=True)
    TRADE_IMAGES_DIR.mkdir(parents=True, exist_ok=True)

    with get_conn() as conn:
        conn.execute("PRAGMA journal_mode = WAL;")
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS playbooks (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                parent_id INTEGER DEFAULT NULL,
                title TEXT NOT NULL,
                associated_tag TEXT UNIQUE,
                created_at TEXT DEFAULT CURRENT_TIMESTAMP,
                updated_at TEXT DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (parent_id) REFERENCES playbooks(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS playbook_sections (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                playbook_id INTEGER NOT NULL,
                title TEXT NOT NULL,
                content TEXT DEFAULT '',
                sort_order INTEGER DEFAULT 0,
                FOREIGN KEY (playbook_id) REFERENCES playbooks(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS playbook_checklists (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                playbook_id INTEGER NOT NULL,
                rule_text TEXT NOT NULL,
                sort_order INTEGER DEFAULT 0,
                FOREIGN KEY (playbook_id) REFERENCES playbooks(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS playbook_changelog (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                playbook_id INTEGER NOT NULL,
                version_label TEXT DEFAULT '',
                note TEXT NOT NULL,
                source_trade_id INTEGER DEFAULT NULL,
                created_at TEXT DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (playbook_id) REFERENCES playbooks(id) ON DELETE CASCADE,
                FOREIGN KEY (source_trade_id) REFERENCES trades(id) ON DELETE SET NULL
            );

            CREATE TABLE IF NOT EXISTS trades (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                date_time TEXT NOT NULL,
                symbol TEXT NOT NULL,
                direction TEXT NOT NULL CHECK(direction IN ('Long', 'Short')),
                account TEXT DEFAULT '',
                session TEXT DEFAULT '',
                playbook_id INTEGER DEFAULT NULL,
                entry_price REAL DEFAULT NULL,
                stop_loss REAL DEFAULT NULL,
                exit_price REAL DEFAULT NULL,
                position_size REAL DEFAULT NULL,
                net_pnl REAL DEFAULT 0.0,
                r_multiple REAL DEFAULT 0.0,
                r_manual_override INTEGER DEFAULT 0,
                execution_grade TEXT DEFAULT '',
                checklist_results_json TEXT DEFAULT '{}',
                notes TEXT DEFAULT '',
                created_at TEXT DEFAULT CURRENT_TIMESTAMP,
                updated_at TEXT DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (playbook_id) REFERENCES playbooks(id) ON DELETE SET NULL
            );

            CREATE TABLE IF NOT EXISTS tags (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL UNIQUE,
                category TEXT DEFAULT 'Context'
            );

            CREATE TABLE IF NOT EXISTS trade_tags (
                trade_id INTEGER NOT NULL,
                tag_id INTEGER NOT NULL,
                PRIMARY KEY (trade_id, tag_id),
                FOREIGN KEY (trade_id) REFERENCES trades(id) ON DELETE CASCADE,
                FOREIGN KEY (tag_id) REFERENCES tags(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS images (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                linked_type TEXT NOT NULL CHECK(linked_type IN ('playbook', 'trade')),
                linked_id INTEGER NOT NULL,
                file_path TEXT NOT NULL,
                timeframe TEXT DEFAULT '',
                caption TEXT DEFAULT '',
                sort_order INTEGER DEFAULT 0,
                created_at TEXT DEFAULT CURRENT_TIMESTAMP
            );

            CREATE INDEX IF NOT EXISTS idx_playbooks_parent ON playbooks(parent_id);
            CREATE INDEX IF NOT EXISTS idx_sections_playbook ON playbook_sections(playbook_id);
            CREATE INDEX IF NOT EXISTS idx_changelog_playbook ON playbook_changelog(playbook_id);
            CREATE INDEX IF NOT EXISTS idx_trades_playbook ON trades(playbook_id);
            CREATE INDEX IF NOT EXISTS idx_trades_datetime ON trades(date_time);
            CREATE INDEX IF NOT EXISTS idx_images_link ON images(linked_type, linked_id);
            """
        )

        _ensure_column(conn, "trades", "trade_status", "TEXT DEFAULT 'Live'")
        _ensure_column(conn, "trades", "setup_grade", "TEXT DEFAULT ''")
        _ensure_column(conn, "trades", "mfe_price", "REAL DEFAULT NULL")
        _ensure_column(conn, "trades", "mae_price", "REAL DEFAULT NULL")
        _ensure_column(conn, "trades", "mfe_r", "REAL DEFAULT NULL")
        _ensure_column(conn, "trades", "mae_r", "REAL DEFAULT NULL")
        _ensure_column(conn, "trades", "notes_well", "TEXT DEFAULT ''")
        _ensure_column(conn, "trades", "notes_bad", "TEXT DEFAULT ''")
        _ensure_column(conn, "trades", "rule_tweak_note", "TEXT DEFAULT ''")
        _ensure_column(conn, "trades", "rule_tweak_status", "TEXT DEFAULT 'Pending'")
        _ensure_column(conn, "images", "category", "TEXT DEFAULT 'Example'")

        _ensure_column(conn, "trades", "market_regime", "TEXT DEFAULT ''")
        _ensure_column(conn, "trades", "mental_state", "TEXT DEFAULT ''")
        _ensure_column(conn, "trades", "entry_tag", "TEXT DEFAULT ''")
        _ensure_column(conn, "trades", "stop_tag", "TEXT DEFAULT ''")
        _ensure_column(conn, "trades", "exit_tag", "TEXT DEFAULT ''")
        _ensure_column(conn, "trades", "size_tag", "TEXT DEFAULT ''")
        _ensure_column(conn, "trades", "key_takeaway", "TEXT DEFAULT ''")
        _ensure_column(conn, "playbooks", "blueprint_image_id", "INTEGER DEFAULT NULL")

        _seed_default_smb_chips(conn)
    init_v35_schema()


def slugify_tag(text: str) -> str:
    cleaned = re.sub(r"[^a-zA-Z0-9_-]+", "_", text.strip().lower()).strip("_")
    return f"#{cleaned}" if cleaned else "#setup"


def _unique_tag(conn: sqlite3.Connection, base_tag: str, exclude_id: int | None = None) -> str:
    candidate = base_tag
    counter = 2
    while True:
        if exclude_id is None:
            row = conn.execute("SELECT id FROM playbooks WHERE associated_tag = ?", (candidate,)).fetchone()
        else:
            row = conn.execute(
                "SELECT id FROM playbooks WHERE associated_tag = ? AND id != ?",
                (candidate, exclude_id),
            ).fetchone()
        if not row:
            return candidate
        candidate = f"{base_tag}_{counter}"
        counter += 1


def normalize_tag_input(raw: str) -> str | None:
    stripped = raw.strip()
    if not stripped:
        return None
    stripped = re.sub(r"\s+", "_", stripped)
    return stripped if stripped.startswith("#") else f"#{stripped}"


def normalize_context_tag(raw: str) -> str:
    cleaned = re.sub(r"[^a-zA-Z0-9_-]+", "", raw.strip().lstrip("#"))
    return f"#{cleaned}" if cleaned else ""


def normalize_chip_name(raw: str) -> str:
    return re.sub(r"\s+", " ", raw.strip())


def parse_checklist_score(checklist_json: str | None) -> tuple[int, int]:
    if not checklist_json:
        return 0, 0
    try:
        data = json.loads(checklist_json)
        if not isinstance(data, dict) or not data:
            return 0, 0
        total = len(data)
        passed = sum(1 for v in data.values() if bool(v))
        return passed, total
    except Exception:
        return 0, 0


def _date_cutoff_str(date_range: str) -> str | None:
    now = datetime.now()
    if date_range == "Last 7 Days":
        return (now - timedelta(days=7)).strftime("%Y-%m-%d 00:00")
    if date_range == "Last 30 Days":
        return (now - timedelta(days=30)).strftime("%Y-%m-%d 00:00")
    if date_range == "Last 90 Days":
        return (now - timedelta(days=90)).strftime("%Y-%m-%d 00:00")
    if date_range == "This Month":
        return now.strftime("%Y-%m-01 00:00")
    if date_range == "YTD":
        return now.strftime("%Y-01-01 00:00")
    return None


def get_all_playbooks() -> list[dict]:
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT * FROM playbooks ORDER BY COALESCE(parent_id, 0) ASC, id ASC"
        ).fetchall()
        return [dict(r) for r in rows]


def get_playbook(playbook_id: int) -> dict | None:
    with get_conn() as conn:
        row = conn.execute("SELECT * FROM playbooks WHERE id = ?", (playbook_id,)).fetchone()
        return dict(row) if row else None


def get_descendant_ids(playbook_id: int) -> set[int]:
    with get_conn() as conn:
        rows = conn.execute(
            """
            WITH RECURSIVE sub(id) AS (
                SELECT id FROM playbooks WHERE parent_id = ?
                UNION ALL
                SELECT p.id FROM playbooks p JOIN sub s ON p.parent_id = s.id
            )
            SELECT id FROM sub
            """,
            (playbook_id,),
        ).fetchall()
        return {r["id"] for r in rows}


def create_playbook(title: str = "Untitled Setup", parent_id: int | None = None) -> int:
    with get_conn() as conn:
        tag = _unique_tag(conn, slugify_tag(title))
        cur = conn.execute(
            "INSERT INTO playbooks (parent_id, title, associated_tag) VALUES (?, ?, ?)",
            (parent_id, title.strip() or "Untitled Setup", tag),
        )
        return cur.lastrowid


def update_playbook(
    playbook_id: int,
    title: str,
    parent_id: int | None,
    raw_tag: str,
) -> tuple[bool, str]:
    clean_title = title.strip() or "Untitled Setup"
    if parent_id == playbook_id:
        return False, "A setup cannot be its own parent."
    if parent_id is not None and parent_id in get_descendant_ids(playbook_id):
        return False, "Cannot move a setup inside one of its own sub-variants."

    tag = normalize_tag_input(raw_tag)
    try:
        with get_conn() as conn:
            conn.execute(
                """
                UPDATE playbooks
                SET title = ?, parent_id = ?, associated_tag = ?, updated_at = CURRENT_TIMESTAMP
                WHERE id = ?
                """,
                (clean_title, parent_id, tag, playbook_id),
            )
        return True, ""
    except sqlite3.IntegrityError:
        return False, f"Tag '{tag}' is already used by another setup."


def delete_playbook(playbook_id: int) -> None:
    all_ids = {playbook_id} | get_descendant_ids(playbook_id)
    placeholders = ",".join("?" for _ in all_ids)
    id_list = list(all_ids)

    with get_conn() as conn:
        img_rows = conn.execute(
            f"SELECT file_path FROM images WHERE linked_type = 'playbook' AND linked_id IN ({placeholders})",
            id_list,
        ).fetchall()
        for row in img_rows:
            fp = resolve_image_path(row["file_path"])
            if fp.exists():
                fp.unlink()
            remove_thumbnail_cache(row["file_path"])

        conn.execute(
            f"DELETE FROM images WHERE linked_type = 'playbook' AND linked_id IN ({placeholders})",
            id_list,
        )
        conn.execute("DELETE FROM playbooks WHERE id = ?", (playbook_id,))


def get_sections(playbook_id: int) -> list[dict]:
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT * FROM playbook_sections WHERE playbook_id = ? ORDER BY sort_order ASC, id ASC",
            (playbook_id,),
        ).fetchall()
        return [dict(r) for r in rows]


def add_section(playbook_id: int, title: str = "New Section", content: str = "") -> int:
    with get_conn() as conn:
        max_order = conn.execute(
            "SELECT COALESCE(MAX(sort_order), -1) FROM playbook_sections WHERE playbook_id = ?",
            (playbook_id,),
        ).fetchone()[0]
        cur = conn.execute(
            "INSERT INTO playbook_sections (playbook_id, title, content, sort_order) VALUES (?, ?, ?, ?)",
            (playbook_id, title, content, max_order + 1),
        )
        return cur.lastrowid


def update_section(section_id: int, title: str, content: str) -> None:
    with get_conn() as conn:
        conn.execute(
            "UPDATE playbook_sections SET title = ?, content = ? WHERE id = ?",
            (title.strip() or "Untitled Section", content, section_id),
        )


def delete_section(section_id: int) -> None:
    with get_conn() as conn:
        conn.execute("DELETE FROM playbook_sections WHERE id = ?", (section_id,))


def swap_section_order(playbook_id: int, section_id: int, direction: int) -> None:
    sections = get_sections(playbook_id)
    idx = next((i for i, s in enumerate(sections) if s["id"] == section_id), None)
    if idx is None:
        return
    target = idx + direction
    if target < 0 or target >= len(sections):
        return
    sections[idx], sections[target] = sections[target], sections[idx]
    with get_conn() as conn:
        for order, sec in enumerate(sections):
            conn.execute("UPDATE playbook_sections SET sort_order = ? WHERE id = ?", (order, sec["id"]))


def get_checklist(playbook_id: int) -> list[dict]:
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT * FROM playbook_checklists WHERE playbook_id = ? ORDER BY sort_order ASC, id ASC",
            (playbook_id,),
        ).fetchall()
        return [dict(r) for r in rows]


def add_checklist_item(playbook_id: int, rule_text: str = "") -> int:
    with get_conn() as conn:
        max_order = conn.execute(
            "SELECT COALESCE(MAX(sort_order), -1) FROM playbook_checklists WHERE playbook_id = ?",
            (playbook_id,),
        ).fetchone()[0]
        cur = conn.execute(
            "INSERT INTO playbook_checklists (playbook_id, rule_text, sort_order) VALUES (?, ?, ?)",
            (playbook_id, rule_text, max_order + 1),
        )
        return cur.lastrowid


def update_checklist_item(item_id: int, rule_text: str) -> None:
    with get_conn() as conn:
        conn.execute("UPDATE playbook_checklists SET rule_text = ? WHERE id = ?", (rule_text, item_id))


def delete_checklist_item(item_id: int) -> None:
    with get_conn() as conn:
        conn.execute("DELETE FROM playbook_checklists WHERE id = ?", (item_id,))


def swap_checklist_order(playbook_id: int, item_id: int, direction: int) -> None:
    items = get_checklist(playbook_id)
    idx = next((i for i, it in enumerate(items) if it["id"] == item_id), None)
    if idx is None:
        return
    target = idx + direction
    if target < 0 or target >= len(items):
        return
    items[idx], items[target] = items[target], items[idx]
    with get_conn() as conn:
        for order, it in enumerate(items):
            conn.execute("UPDATE playbook_checklists SET sort_order = ? WHERE id = ?", (order, it["id"]))


def get_changelog_entries(playbook_id: int) -> list[dict]:
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT * FROM playbook_changelog WHERE playbook_id = ? ORDER BY created_at DESC, id DESC",
            (playbook_id,),
        ).fetchall()
        return [dict(r) for r in rows]


def add_changelog_entry(
    playbook_id: int,
    note: str,
    version_label: str = "",
    source_trade_id: int | None = None,
) -> int:
    with get_conn() as conn:
        cur = conn.execute(
            """
            INSERT INTO playbook_changelog (playbook_id, version_label, note, source_trade_id)
            VALUES (?, ?, ?, ?)
            """,
            (playbook_id, version_label.strip(), note.strip(), source_trade_id),
        )
        return cur.lastrowid


def delete_changelog_entry(entry_id: int) -> None:
    with get_conn() as conn:
        conn.execute("DELETE FROM playbook_changelog WHERE id = ?", (entry_id,))


def get_pending_rule_tweak_notes(playbook_id: int, include_subvariants: bool = True) -> list[dict]:
    ids = {playbook_id}
    if include_subvariants:
        ids |= get_descendant_ids(playbook_id)
    placeholders = ",".join("?" for _ in ids)
    with get_conn() as conn:
        rows = conn.execute(
            f"""
            SELECT t.id, t.date_time, t.symbol, t.direction, t.r_multiple, t.trade_status,
                   t.rule_tweak_note, t.rule_tweak_status, p.title AS playbook_title
            FROM trades t
            LEFT JOIN playbooks p ON t.playbook_id = p.id
            WHERE t.playbook_id IN ({placeholders})
              AND TRIM(COALESCE(t.rule_tweak_note, '')) != ''
              AND COALESCE(t.rule_tweak_status, 'Pending') = 'Pending'
            ORDER BY t.date_time DESC, t.id DESC
            """,
            list(ids),
        ).fetchall()
        return [dict(r) for r in rows]


def update_rule_tweak_status(trade_id: int, status: str) -> None:
    with get_conn() as conn:
        conn.execute(
            "UPDATE trades SET rule_tweak_status = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
            (status, trade_id),
        )


def allocate_image_path(linked_type: str, ext: str = ".png") -> tuple[Path, str]:
    target_dir = PLAYBOOK_IMAGES_DIR if linked_type == "playbook" else TRADE_IMAGES_DIR
    target_dir.mkdir(parents=True, exist_ok=True)
    clean_ext = ext.lower() if ext.startswith(".") else f".{ext.lower()}"
    filename = f"{datetime.now().strftime('%Y%m%d_%H%M%S')}_{uuid.uuid4().hex[:8]}{clean_ext}"
    full_path = target_dir / filename
    return full_path, str(full_path.relative_to(BASE_DIR))


def save_image_file(source_path: str, linked_type: str) -> str:
    ext = Path(source_path).suffix or ".png"
    dest, rel_path = allocate_image_path(linked_type, ext)
    shutil.copy2(source_path, dest)
    return rel_path


def resolve_image_path(rel_path: str) -> Path:
    p = Path(rel_path)
    return p if p.is_absolute() else (BASE_DIR / p)


def add_image(
    linked_type: str,
    linked_id: int,
    file_path: str,
    timeframe: str = "",
    caption: str = "",
    category: str = "Example",
) -> int:
    with get_conn() as conn:
        max_order = conn.execute(
            "SELECT COALESCE(MAX(sort_order), -1) FROM images WHERE linked_type = ? AND linked_id = ?",
            (linked_type, linked_id),
        ).fetchone()[0]
        cur = conn.execute(
            """
            INSERT INTO images (linked_type, linked_id, file_path, timeframe, caption, category, sort_order)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (linked_type, linked_id, file_path, timeframe, caption, category, max_order + 1),
        )
        return cur.lastrowid


def promote_image_to_playbook(
    source_rel_path: str,
    playbook_id: int,
    category: str = "Example",
    timeframe: str = "",
    caption: str = "",
) -> int | None:
    src = resolve_image_path(source_rel_path)
    if not src.exists():
        return None
    new_rel = save_image_file(str(src), "playbook")
    return add_image("playbook", playbook_id, new_rel, timeframe, caption, category=category)


def get_images(linked_type: str, linked_id: int, category: str | None = None) -> list[dict]:
    with get_conn() as conn:
        if category is not None:
            rows = conn.execute(
                """
                SELECT * FROM images
                WHERE linked_type = ? AND linked_id = ? AND COALESCE(category, 'Example') = ?
                ORDER BY sort_order ASC, id ASC
                """,
                (linked_type, linked_id, category),
            ).fetchall()
        else:
            rows = conn.execute(
                """
                SELECT * FROM images
                WHERE linked_type = ? AND linked_id = ?
                ORDER BY sort_order ASC, id ASC
                """,
                (linked_type, linked_id),
            ).fetchall()
        return [dict(r) for r in rows]


def update_image(image_id: int, timeframe: str, caption: str) -> None:
    with get_conn() as conn:
        conn.execute(
            "UPDATE images SET timeframe = ?, caption = ? WHERE id = ?",
            (timeframe.strip(), caption.strip(), image_id),
        )


def delete_image(image_id: int) -> None:
    with get_conn() as conn:
        row = conn.execute("SELECT file_path FROM images WHERE id = ?", (image_id,)).fetchone()
        if row:
            fp = resolve_image_path(row["file_path"])
            if fp.exists():
                fp.unlink()
        conn.execute("DELETE FROM images WHERE id = ?", (image_id,))


def get_all_tags(category: str | None = None) -> list[dict]:
    with get_conn() as conn:
        if category:
            rows = conn.execute(
                "SELECT * FROM tags WHERE COALESCE(category, 'Context') = ? ORDER BY id ASC",
                (category,),
            ).fetchall()
        else:
            rows = conn.execute("SELECT * FROM tags ORDER BY category ASC, LOWER(name) ASC").fetchall()
        return [dict(r) for r in rows]


def create_custom_chip(raw_name: str, category: str) -> tuple[bool, str, str]:
    clean = normalize_chip_name(raw_name)
    if not clean:
        return False, "", "Enter a chip label first."
    cat = "Strength" if category == "Strength" else "Mistake"
    with get_conn() as conn:
        existing = conn.execute("SELECT id, name, category FROM tags WHERE LOWER(name) = LOWER(?)", (clean,)).fetchone()
        if existing:
            return True, existing["name"], ""
        conn.execute("INSERT INTO tags (name, category) VALUES (?, ?)", (clean, cat))
        return True, clean, ""


def get_trade_tags_detailed(trade_id: int) -> list[dict]:
    with get_conn() as conn:
        rows = conn.execute(
            """
            SELECT tg.name, COALESCE(tg.category, 'Context') AS category
            FROM tags tg
            JOIN trade_tags tt ON tt.tag_id = tg.id
            WHERE tt.trade_id = ?
            ORDER BY LOWER(tg.name) ASC
            """,
            (trade_id,),
        ).fetchall()
        return [dict(r) for r in rows]


def get_trade_tags(trade_id: int) -> list[str]:
    return [r["name"] for r in get_trade_tags_detailed(trade_id)]


def _sync_trade_tags_categorized(
    conn: sqlite3.Connection,
    trade_id: int,
    tagged_pairs: list[tuple[str, str]],
) -> None:
    conn.execute("DELETE FROM trade_tags WHERE trade_id = ?", (trade_id,))
    seen = set()
    for raw, category in tagged_pairs:
        tag_name = normalize_chip_name(raw) if category in ("Strength", "Mistake") else normalize_context_tag(raw)
        if not tag_name or tag_name.lower() in seen:
            continue
        seen.add(tag_name.lower())
        existing = conn.execute("SELECT id, category FROM tags WHERE LOWER(name) = LOWER(?)", (tag_name,)).fetchone()
        if existing:
            tag_id = existing["id"]
            if category in ("Strength", "Mistake") and existing["category"] != category:
                conn.execute("UPDATE tags SET category = ? WHERE id = ?", (category, tag_id))
        else:
            cur = conn.execute("INSERT INTO tags (name, category) VALUES (?, ?)", (tag_name, category))
            tag_id = cur.lastrowid
        conn.execute(
            "INSERT OR IGNORE INTO trade_tags (trade_id, tag_id) VALUES (?, ?)",
            (trade_id, tag_id),
        )


def _normalize_tag_input_pairs(tag_input) -> list[tuple[str, str]]:
    if isinstance(tag_input, dict):
        pairs = []
        for cat, items in tag_input.items():
            for raw in items:
                pairs.append((raw, cat))
        return pairs
    pairs = []
    for item in tag_input:
        if isinstance(item, tuple) and len(item) == 2:
            pairs.append((item[0], item[1]))
        else:
            pairs.append((str(item), "Context"))
    return pairs


def create_trade(data: dict, tag_input) -> int:
    pairs = _normalize_tag_input_pairs(tag_input)
    tweak_note = (data.get("rule_tweak_note") or "").strip()
    tweak_status = data.get("rule_tweak_status") or ("Pending" if tweak_note else "Reviewed")
    takeaway = (data.get("key_takeaway") or "").strip()

    with get_conn() as conn:
        cur = conn.execute(
            """
            INSERT INTO trades (
                date_time, symbol, direction, trade_status, account, session, playbook_id,
                market_regime, mental_state, entry_tag, stop_tag, exit_tag, size_tag,
                entry_price, stop_loss, exit_price, position_size,
                mfe_price, mae_price, mfe_r, mae_r,
                net_pnl, r_multiple, r_manual_override,
                setup_grade, execution_grade, checklist_results_json,
                notes, key_takeaway, notes_well, notes_bad, rule_tweak_note, rule_tweak_status
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                data["date_time"],
                data["symbol"].strip().upper(),
                data["direction"],
                data.get("trade_status", "Live") or "Live",
                data.get("account", "").strip(),
                data.get("session", "").strip(),
                data.get("playbook_id"),
                data.get("market_regime", "").strip(),
                data.get("mental_state", "").strip(),
                data.get("entry_tag", "").strip(),
                data.get("stop_tag", "").strip(),
                data.get("exit_tag", "").strip(),
                data.get("size_tag", "").strip(),
                data.get("entry_price"),
                data.get("stop_loss"),
                data.get("exit_price"),
                data.get("position_size"),
                data.get("mfe_price"),
                data.get("mae_price"),
                data.get("mfe_r"),
                data.get("mae_r"),
                float(data.get("net_pnl", 0.0) or 0.0),
                float(data.get("r_multiple", 0.0) or 0.0),
                1 if data.get("r_manual_override") else 0,
                data.get("setup_grade", "").strip(),
                data.get("execution_grade", "").strip(),
                data.get("checklist_results_json", "{}"),
                takeaway or (data.get("notes") or "").strip(),
                takeaway,
                (data.get("notes_well") or "").strip(),
                (data.get("notes_bad") or "").strip(),
                tweak_note,
                tweak_status,
            ),
        )
        trade_id = cur.lastrowid
        _sync_trade_tags_categorized(conn, trade_id, pairs)
        return trade_id


def update_trade(trade_id: int, data: dict, tag_input) -> None:
    pairs = _normalize_tag_input_pairs(tag_input)
    tweak_note = (data.get("rule_tweak_note") or "").strip()
    takeaway = (data.get("key_takeaway") or "").strip()

    with get_conn() as conn:
        prev = conn.execute(
            "SELECT rule_tweak_note, rule_tweak_status FROM trades WHERE id = ?",
            (trade_id,),
        ).fetchone()
        prev_note = (prev["rule_tweak_note"] or "").strip() if prev else ""
        prev_status = (prev["rule_tweak_status"] or "Pending") if prev else "Pending"

        if not tweak_note:
            tweak_status = "Reviewed"
        elif tweak_note != prev_note:
            tweak_status = "Pending"
        else:
            tweak_status = prev_status

        conn.execute(
            """
            UPDATE trades SET
                date_time = ?, symbol = ?, direction = ?, trade_status = ?,
                account = ?, session = ?, playbook_id = ?,
                market_regime = ?, mental_state = ?,
                entry_tag = ?, stop_tag = ?, exit_tag = ?, size_tag = ?,
                entry_price = ?, stop_loss = ?, exit_price = ?, position_size = ?,
                mfe_price = ?, mae_price = ?, mfe_r = ?, mae_r = ?,
                net_pnl = ?, r_multiple = ?, r_manual_override = ?,
                setup_grade = ?, execution_grade = ?, checklist_results_json = ?,
                notes = ?, key_takeaway = ?,
                rule_tweak_note = ?, rule_tweak_status = ?,
                updated_at = CURRENT_TIMESTAMP
            WHERE id = ?
            """,
            (
                data["date_time"],
                data["symbol"].strip().upper(),
                data["direction"],
                data.get("trade_status", "Live") or "Live",
                data.get("account", "").strip(),
                data.get("session", "").strip(),
                data.get("playbook_id"),
                data.get("market_regime", "").strip(),
                data.get("mental_state", "").strip(),
                data.get("entry_tag", "").strip(),
                data.get("stop_tag", "").strip(),
                data.get("exit_tag", "").strip(),
                data.get("size_tag", "").strip(),
                data.get("entry_price"),
                data.get("stop_loss"),
                data.get("exit_price"),
                data.get("position_size"),
                data.get("mfe_price"),
                data.get("mae_price"),
                data.get("mfe_r"),
                data.get("mae_r"),
                float(data.get("net_pnl", 0.0) or 0.0),
                float(data.get("r_multiple", 0.0) or 0.0),
                1 if data.get("r_manual_override") else 0,
                data.get("setup_grade", "").strip(),
                data.get("execution_grade", "").strip(),
                data.get("checklist_results_json", "{}"),
                takeaway or (data.get("notes") or "").strip(),
                takeaway,
                tweak_note,
                tweak_status,
                trade_id,
            ),
        )
        _sync_trade_tags_categorized(conn, trade_id, pairs)


def _hydrate_trade(conn: sqlite3.Connection, row: sqlite3.Row) -> dict:
    d = dict(row)
    d["trade_status"] = d.get("trade_status") or "Live"
    rows = conn.execute(
        """
        SELECT tg.name, COALESCE(tg.category, 'Context') AS category
        FROM tags tg
        JOIN trade_tags tt ON tt.tag_id = tg.id
        WHERE tt.trade_id = ?
        ORDER BY LOWER(tg.name) ASC
        """,
        (d["id"],),
    ).fetchall()
    detailed = [dict(x) for x in rows]
    d["tags_detailed"] = detailed
    d["tags"] = [x["name"] for x in detailed]
    d["has_red_leak"] = any(x["category"] == "Mistake" for x in detailed)
    return d

def _hydrate_trades_batch(conn: sqlite3.Connection, rows: list[sqlite3.Row]) -> list[dict]:
    if not rows:
        return []
    result = []
    id_list = []
    for r in rows:
        d = dict(r)
        d["trade_status"] = d.get("trade_status") or "Live"
        d["tags_detailed"] = []
        d["tags"] = []
        d["has_red_leak"] = False
        result.append(d)
        id_list.append(d["id"])

    by_id = {d["id"]: d for d in result}
    placeholders = ",".join("?" for _ in id_list)
    tag_rows = conn.execute(
        f"SELECT tt.trade_id, tg.name, COALESCE(tg.category, 'Context') AS category "
        f"FROM trade_tags tt JOIN tags tg ON tg.id = tt.tag_id "
        f"WHERE tt.trade_id IN ({placeholders}) ORDER BY LOWER(tg.name) ASC",
        id_list,
    ).fetchall()
    for tr in tag_rows:
        target = by_id.get(tr["trade_id"])
        if target is not None:
            cat = tr["category"]
            target["tags_detailed"].append({"name": tr["name"], "category": cat})
            target["tags"].append(tr["name"])
            if cat == "Mistake":
                target["has_red_leak"] = True
    return result



def get_trade(trade_id: int) -> dict | None:
    with get_conn() as conn:
        row = conn.execute(
            """
            SELECT t.*, p.title AS playbook_title, p.associated_tag AS playbook_tag
            FROM trades t
            LEFT JOIN playbooks p ON t.playbook_id = p.id
            WHERE t.id = ?
            """,
            (trade_id,),
        ).fetchone()
        return _hydrate_trade(conn, row) if row else None


def get_trades(
    symbol_query: str = "",
    direction: str = "All",
    playbook_filter: str = "All",
    tag_filter: str = "All",
    outcome: str = "All",
    status_filter: str = "All",
    regime_filter: str = "All",
    grade_filter: str = "All",
) -> list[dict]:
    query = """
        SELECT t.*, p.title AS playbook_title, p.associated_tag AS playbook_tag
        FROM trades t
        LEFT JOIN playbooks p ON t.playbook_id = p.id
        WHERE 1=1
    """
    params: list = []

    if symbol_query.strip():
        query += (
            " AND (UPPER(t.symbol) LIKE ? OR UPPER(COALESCE(t.key_takeaway, '')) LIKE ?"
            " OR UPPER(COALESCE(t.notes, '')) LIKE ?"
            " OR UPPER(COALESCE(t.notes_well, '')) LIKE ?"
            " OR UPPER(COALESCE(t.notes_bad, '')) LIKE ?"
            " OR UPPER(COALESCE(t.rule_tweak_note, '')) LIKE ?)"
        )
        like = f"%{symbol_query.strip().upper()}%"
        params.extend([like, like, like, like, like, like])

    if direction in ("Long", "Short"):
        query += " AND t.direction = ?"
        params.append(direction)

    if status_filter in ("Live", "Missed", "Sim"):
        query += " AND COALESCE(t.trade_status, 'Live') = ?"
        params.append(status_filter)

    if regime_filter not in ("All", ""):
        query += " AND COALESCE(t.market_regime, '') = ?"
        params.append(regime_filter)

    if grade_filter not in ("All", ""):
        query += " AND (COALESCE(t.setup_grade, '') = ? OR COALESCE(t.execution_grade, '') = ?)"
        params.extend([grade_filter, grade_filter])

    if playbook_filter == "Off-Playbook":
        query += " AND t.playbook_id IS NULL"
    elif playbook_filter != "All":
        query += " AND t.playbook_id = ?"
        params.append(int(playbook_filter))

    if tag_filter != "All":
        query += """
            AND EXISTS (
                SELECT 1 FROM trade_tags tt
                JOIN tags tg ON tg.id = tt.tag_id
                WHERE tt.trade_id = t.id AND tg.name = ?
            )
        """
        params.append(tag_filter)

    if outcome == "Winners":
        query += " AND t.r_multiple > 0"
    elif outcome == "Losers":
        query += " AND t.r_multiple < 0"
    elif outcome == "Breakeven":
        query += " AND t.r_multiple = 0"

    query += " ORDER BY t.date_time DESC, t.id DESC"

    with get_conn() as conn:
        rows = conn.execute(query, params).fetchall()
        return _hydrate_trades_batch(conn, rows)


def delete_trade(trade_id: int) -> None:
    with get_conn() as conn:
        img_rows = conn.execute(
            "SELECT file_path FROM images WHERE linked_type = 'trade' AND linked_id = ?",
            (trade_id,),
        ).fetchall()
        for row in img_rows:
            fp = resolve_image_path(row["file_path"])
            if fp.exists():
                fp.unlink()
        conn.execute(
            "DELETE FROM images WHERE linked_type = 'trade' AND linked_id = ?",
            (trade_id,),
        )
        conn.execute("DELETE FROM trades WHERE id = ?", (trade_id,))


def get_trades_for_playbook(
    playbook_id: int,
    include_subvariants: bool = True,
    status_filter: str = "Live",
) -> list[dict]:
    ids = {playbook_id}
    if include_subvariants:
        ids |= get_descendant_ids(playbook_id)
    placeholders = ",".join("?" for _ in ids)
    params: list = list(ids)

    status_clause = ""
    if status_filter in ("Live", "Missed", "Sim"):
        status_clause = " AND COALESCE(t.trade_status, 'Live') = ?"
        params.append(status_filter)

    with get_conn() as conn:
        rows = conn.execute(
            f"""
            SELECT t.*, p.title AS playbook_title, p.associated_tag AS playbook_tag
            FROM trades t
            LEFT JOIN playbooks p ON t.playbook_id = p.id
            WHERE t.playbook_id IN ({placeholders}){status_clause}
            ORDER BY t.date_time DESC, t.id DESC
            """,
            params,
        ).fetchall()
        return _hydrate_trades_batch(conn, rows)


def compute_trade_stats(trades: list[dict]) -> dict:
    total = len(trades)
    if total == 0:
        return {
            "total": 0,
            "wins": 0,
            "losses": 0,
            "breakeven": 0,
            "win_rate": 0.0,
            "net_r": 0.0,
            "avg_r": 0.0,
            "net_pnl": 0.0,
            "avg_pnl": 0.0,
            "profit_factor": None,
            "avg_mfe_r": None,
            "avg_mae_r": None,
            "avg_checklist_pct": None,
        }

    wins = sum(1 for t in trades if (t.get("r_multiple") or 0.0) > 0)
    losses = sum(1 for t in trades if (t.get("r_multiple") or 0.0) < 0)
    be = total - wins - losses
    net_r = sum(float(t.get("r_multiple") or 0.0) for t in trades)
    net_pnl = sum(float(t.get("net_pnl") or 0.0) for t in trades)

    gross_win_r = sum(float(t.get("r_multiple") or 0.0) for t in trades if (t.get("r_multiple") or 0.0) > 0)
    gross_loss_r = abs(sum(float(t.get("r_multiple") or 0.0) for t in trades if (t.get("r_multiple") or 0.0) < 0))
    if gross_loss_r > 0:
        pf = gross_win_r / gross_loss_r
    elif gross_win_r > 0:
        pf = float("inf")
    else:
        pf = None

    mfe_vals = [float(t["mfe_r"]) for t in trades if t.get("mfe_r") is not None]
    mae_vals = [float(t["mae_r"]) for t in trades if t.get("mae_r") is not None]
    avg_mfe = (sum(mfe_vals) / len(mfe_vals)) if mfe_vals else None
    avg_mae = (sum(mae_vals) / len(mae_vals)) if mae_vals else None

    chk_pcts = []
    for t in trades:
        p, tot = parse_checklist_score(t.get("checklist_results_json"))
        if tot > 0:
            chk_pcts.append((p / tot) * 100.0)
    avg_chk = (sum(chk_pcts) / len(chk_pcts)) if chk_pcts else None

    return {
        "total": total,
        "wins": wins,
        "losses": losses,
        "breakeven": be,
        "win_rate": (wins / total) * 100.0,
        "net_r": net_r,
        "avg_r": net_r / total,
        "net_pnl": net_pnl,
        "avg_pnl": net_pnl / total,
        "profit_factor": pf,
        "avg_mfe_r": avg_mfe,
        "avg_mae_r": avg_mae,
        "avg_checklist_pct": avg_chk,
    }


def get_filtered_trades_chronological(
    playbook_filter: str = "All",
    include_subvariants: bool = True,
    tag_filter: str = "All",
    status_filter: str = "Live",
    date_range: str = "All Time",
    regime_filter: str = "All",
) -> list[dict]:
    query = """
        SELECT t.*, p.title AS playbook_title, p.associated_tag AS playbook_tag
        FROM trades t
        LEFT JOIN playbooks p ON t.playbook_id = p.id
        WHERE 1=1
    """
    params: list = []

    cutoff = _date_cutoff_str(date_range)
    if cutoff:
        query += " AND t.date_time >= ?"
        params.append(cutoff)

    if status_filter in ("Live", "Missed", "Sim"):
        query += " AND COALESCE(t.trade_status, 'Live') = ?"
        params.append(status_filter)

    if regime_filter not in ("All", ""):
        query += " AND COALESCE(t.market_regime, '') = ?"
        params.append(regime_filter)

    if playbook_filter == "Off-Playbook":
        query += " AND t.playbook_id IS NULL"
    elif playbook_filter != "All":
        pb_id = int(playbook_filter)
        ids = {pb_id}
        if include_subvariants:
            ids |= get_descendant_ids(pb_id)
        placeholders = ",".join("?" for _ in ids)
        query += f" AND t.playbook_id IN ({placeholders})"
        params.extend(list(ids))

    if tag_filter != "All":
        query += """
            AND EXISTS (
                SELECT 1 FROM trade_tags tt
                JOIN tags tg ON tg.id = tt.tag_id
                WHERE tt.trade_id = t.id AND tg.name = ?
            )
        """
        params.append(tag_filter)

    query += " ORDER BY t.date_time ASC, t.id ASC"

    with get_conn() as conn:
        rows = conn.execute(query, params).fetchall()
        return _hydrate_trades_batch(conn, rows)


def get_playbook_breakdown(
    include_subvariants: bool = True,
    status_filter: str = "Live",
    date_range: str = "All Time",
    regime_filter: str = "All",
) -> list[dict]:
    trades = get_filtered_trades_chronological(
        playbook_filter="All",
        include_subvariants=True,
        tag_filter="All",
        status_filter=status_filter,
        date_range=date_range,
        regime_filter=regime_filter,
    )
    all_pbs = get_all_playbooks()
    by_parent: dict[int | None, list[dict]] = {}
    for pb in all_pbs:
        by_parent.setdefault(pb["parent_id"], []).append(pb)

    ordered: list[tuple[dict, int]] = []

    def walk(parent_id: int | None, depth: int):
        for pb in by_parent.get(parent_id, []):
            ordered.append((pb, depth))
            walk(pb["id"], depth + 1)

    walk(None, 0)

    rows_out: list[dict] = []
    for pb, depth in ordered:
        pb_ids = {pb["id"]}
        desc = get_descendant_ids(pb["id"])
        if include_subvariants:
            pb_ids |= desc
        matched = [t for t in trades if t.get("playbook_id") in pb_ids]
        stats = compute_trade_stats(matched)
        rows_out.append(
            {
                "playbook_id": pb["id"],
                "title": pb["title"],
                "depth": depth,
                "sub_count": len(desc),
                "associated_tag": pb.get("associated_tag") or "",
                **stats,
            }
        )

    off_trades = [t for t in trades if t.get("playbook_id") is None]
    if off_trades:
        stats = compute_trade_stats(off_trades)
        rows_out.append(
            {
                "playbook_id": None,
                "title": "Off-Playbook",
                "depth": 0,
                "sub_count": 0,
                "associated_tag": "",
                **stats,
            }
        )

    return rows_out


def get_regime_breakdown(trades: list[dict]) -> list[dict]:
    rows_out: list[dict] = []
    for regime in EXECUTION_PILL_OPTIONS["market_regime"]:
        matched = [t for t in trades if (t.get("market_regime") or "") == regime]
        rows_out.append({"regime": regime, **compute_trade_stats(matched)})
    unassigned = [t for t in trades if not (t.get("market_regime") or "").strip()]
    if unassigned:
        rows_out.append({"regime": "Unassigned", **compute_trade_stats(unassigned)})
    return rows_out


def get_mental_state_breakdown(trades: list[dict]) -> list[dict]:
    rows_out: list[dict] = []
    for state in EXECUTION_PILL_OPTIONS["mental_state"]:
        matched = [t for t in trades if (t.get("mental_state") or "") == state]
        rows_out.append({"state": state, **compute_trade_stats(matched)})
    return rows_out


def get_execution_pill_distributions(trades: list[dict]) -> dict[str, list[tuple[str, int, float]]]:
    dist: dict[str, list[tuple[str, int, float]]] = {}
    for field in ("entry_tag", "stop_tag", "exit_tag", "size_tag"):
        opts = EXECUTION_PILL_OPTIONS[field]
        counts = {o: 0 for o in opts}
        for t in trades:
            v = (t.get(field) or "").strip()
            if v in counts:
                counts[v] += 1
        tagged_total = sum(counts.values())
        dist[field] = [
            (o, counts[o], (counts[o] / tagged_total * 100.0) if tagged_total > 0 else 0.0)
            for o in opts
        ]
    return dist


def get_tag_breakdown(
    status_filter: str = "Live",
    trades_override: list[dict] | None = None,
) -> list[dict]:
    tags = get_all_tags()
    base_trades = trades_override if trades_override is not None else get_filtered_trades_chronological(status_filter=status_filter)

    rows_out: list[dict] = []
    for tg in tags:
        t_name = tg["name"]
        matched = [t for t in base_trades if t_name in (t.get("tags") or [])]
        stats = compute_trade_stats(matched)
        rows_out.append(
            {
                "tag_id": tg["id"],
                "name": t_name,
                "category": tg.get("category") or "Context",
                **stats,
            }
        )
    rows_out.sort(key=lambda r: (-r["total"], r["name"].lower()))
    return rows_out


def get_storage_summary() -> dict:
    with get_conn() as conn:
        playbook_count = conn.execute("SELECT COUNT(*) FROM playbooks").fetchone()[0]
        trade_count = conn.execute("SELECT COUNT(*) FROM trades").fetchone()[0]
        tag_count = conn.execute("SELECT COUNT(*) FROM tags").fetchone()[0]
        image_count = conn.execute("SELECT COUNT(*) FROM images").fetchone()[0]

    db_bytes = DB_PATH.stat().st_size if DB_PATH.exists() else 0
    img_bytes = 0
    if IMAGES_DIR.exists():
        for root, _, files_in_dir in os.walk(IMAGES_DIR):
            for f in files_in_dir:
                fp = Path(root) / f
                if fp.is_file():
                    img_bytes += fp.stat().st_size

    return {
        "playbooks": playbook_count,
        "trades": trade_count,
        "tags": tag_count,
        "images": image_count,
        "db_kb": db_bytes / 1024.0,
        "images_mb": img_bytes / (1024.0 * 1024.0),
    }


def export_backup_zip(dest_zip_path: str) -> str:
    dest = Path(dest_zip_path)
    with zipfile.ZipFile(dest, "w", zipfile.ZIP_DEFLATED) as zf:
        if DB_PATH.exists():
            zf.write(DB_PATH, arcname="tradebook.db")
        if IMAGES_DIR.exists():
            for root, _, files_in_dir in os.walk(IMAGES_DIR):
                for f in files_in_dir:
                    full_path = Path(root) / f
                    arc_name = full_path.relative_to(BASE_DIR)
                    zf.write(full_path, arcname=str(arc_name))
    return str(dest)


# ── Playbook Blueprint & Breadcrumb Helpers (Bento UI) ───────────────────────

def get_playbook_breadcrumb(playbook_id: int) -> list[str]:
    chain: list[str] = []
    seen: set[int] = set()
    cur_id: int | None = playbook_id
    with get_conn() as conn:
        while cur_id is not None and cur_id not in seen:
            seen.add(cur_id)
            row = conn.execute("SELECT id, parent_id, title FROM playbooks WHERE id = ?", (cur_id,)).fetchone()
            if not row:
                break
            chain.append(row["title"])
            cur_id = row["parent_id"]
    chain.reverse()
    if len(chain) == 1:
        return ["Setups", "Master Setups", chain[0]]
    return ["Setups"] + chain


def set_playbook_blueprint(playbook_id: int, image_id: int | None) -> None:
    with get_conn() as conn:
        conn.execute(
            "UPDATE playbooks SET blueprint_image_id = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
            (image_id, playbook_id),
        )


def get_playbook_blueprint(playbook_id: int) -> dict | None:
    with get_conn() as conn:
        pb = conn.execute("SELECT blueprint_image_id FROM playbooks WHERE id = ?", (playbook_id,)).fetchone()
        if pb and pb["blueprint_image_id"] is not None:
            row = conn.execute("SELECT * FROM images WHERE id = ?", (pb["blueprint_image_id"],)).fetchone()
            if row:
                return dict(row)
        row = conn.execute(
            "SELECT * FROM images WHERE linked_type = 'playbook' AND linked_id = ? AND category = 'Blueprint' ORDER BY id DESC LIMIT 1",
            (playbook_id,),
        ).fetchone()
        return dict(row) if row else None


# ── Two-Stage Quick-Punch, Settings & Tilt Interceptor (v3.5) ────────────────

def init_v35_schema() -> None:
    with get_conn() as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS app_settings (
                key TEXT PRIMARY KEY,
                value TEXT DEFAULT ''
            )
            """
        )
        _ensure_column(conn, "trades", "review_status", "TEXT DEFAULT 'Completed'")
        _ensure_column(conn, "trades", "quick_stop_flag", "TEXT DEFAULT ''")
        _ensure_column(conn, "trades", "quick_outcome", "TEXT DEFAULT ''")
        _ensure_column(conn, "trades", "timeframe", "TEXT DEFAULT '15S'")
        _ensure_column(conn, "images", "source_url", "TEXT DEFAULT ''")
        _ensure_column(conn, "trades", "tv_url", "TEXT DEFAULT ''")
        _ensure_column(conn, "images", "annotations_json", "TEXT DEFAULT '[]'")
        _ensure_column(conn, "images", "chart_date", "TEXT DEFAULT ''")
        _ensure_column(conn, "images", "show_date_badge", "INTEGER DEFAULT 1")

        for extra_leak in ("Added to Loser", "Froze / Late Exit", "Moved Stop", "Cut Winner Early"):
            row = conn.execute("SELECT id FROM tags WHERE LOWER(name) = LOWER(?)", (extra_leak,)).fetchone()
            if not row:
                conn.execute("INSERT INTO tags (name, category) VALUES (?, 'Mistake')", (extra_leak,))

        for k, v in (("curfew_time", "17:00"), ("hide_dollars", "0"), ("last_symbol", "ES"), ("tv_layout_url", "")):
            conn.execute("INSERT OR IGNORE INTO app_settings (key, value) VALUES (?, ?)", (k, v))


def get_setting(key: str, default: str = "") -> str:
    init_v35_schema()
    with get_conn() as conn:
        row = conn.execute("SELECT value FROM app_settings WHERE key = ?", (key,)).fetchone()
        return row["value"] if row else default


def set_setting(key: str, value: str) -> None:
    init_v35_schema()
    with get_conn() as conn:
        conn.execute(
            "INSERT INTO app_settings (key, value) VALUES (?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            (key, str(value)),
        )


def create_quick_trade(
    symbol: str,
    direction: str,
    playbook_id: int | None,
    entry_timing: str,
    stop_integrity: str,
    hold_outcome: str,
    trade_status: str = "Live",
    date_time_override: str | None = None,
) -> int:
    init_v35_schema()
    clean_sym = (symbol or get_setting("last_symbol", "ES") or "ES").strip().upper()
    set_setting("last_symbol", clean_sym)
    dt_str = date_time_override or datetime.now().strftime("%Y-%m-%d %H:%M")

    entry_map = {
        "Anticipated / Early": "Anticipated",
        "Textbook": "Textbook",
        "Late / Chased": "Chased",
    }
    stop_map = {
        "Clean Stop": "Structural",
        "Moved Stop": "Moved/Ignored",
        "Added to Loser": "Moved/Ignored",
        "Froze / Late Exit": "Moved/Ignored",
    }
    exit_map = {
        "Target / Plan Held": "Target Hit",
        "Cut Winner Early": "Cut Early",
        "Normal -1R Loss": "",
        "Rule-Breach Loss": "Held Too Long",
    }

    draft_r = -1.0 if hold_outcome in ("Normal -1R Loss", "Rule-Breach Loss") else 0.0
    leaks: list[str] = []
    strengths: list[str] = []

    if playbook_id is None:
        leaks.append("No Playbook/Impulse")
    if entry_timing == "Textbook":
        strengths.append("Waited for Trigger")
    if stop_integrity in ("Moved Stop", "Added to Loser", "Froze / Late Exit"):
        leaks.append(stop_integrity)
    if hold_outcome == "Cut Winner Early":
        leaks.append("Cut Winner Early")

    trade_id = create_trade(
        {
            "date_time": dt_str,
            "symbol": clean_sym,
            "direction": direction,
            "trade_status": trade_status,
            "playbook_id": playbook_id,
            "entry_tag": entry_map.get(entry_timing, ""),
            "stop_tag": stop_map.get(stop_integrity, ""),
            "exit_tag": exit_map.get(hold_outcome, ""),
            "r_multiple": draft_r,
            "net_pnl": 0.0,
        },
        {"Strength": strengths, "Mistake": leaks, "Context": []},
    )

    with get_conn() as conn:
        conn.execute(
            """
            UPDATE trades
            SET review_status = 'Pending Review',
                quick_stop_flag = ?,
                quick_outcome = ?
            WHERE id = ?
            """,
            (stop_integrity, hold_outcome, trade_id),
        )
    return trade_id


def set_trade_review_status(trade_id: int, status: str = "Completed") -> None:
    init_v35_schema()
    with get_conn() as conn:
        conn.execute(
            "UPDATE trades SET review_status = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
            (status, trade_id),
        )


def get_pending_review_trade_ids() -> list[int]:
    init_v35_schema()
    with get_conn() as conn:
        rows = conn.execute(
            """
            SELECT id FROM trades
            WHERE COALESCE(review_status, 'Completed') = 'Pending Review'
            ORDER BY date_time ASC, id ASC
            """
        ).fetchall()
        return [int(r["id"]) for r in rows]


def _is_stop_breach(trade: dict) -> bool:
    q_stop = (trade.get("quick_stop_flag") or "").strip()
    if q_stop in ("Moved Stop", "Added to Loser", "Froze / Late Exit"):
        return True
    if (trade.get("stop_tag") or "").strip() == "Moved/Ignored":
        return True
    tags_lower = {t.lower() for t in (trade.get("tags") or [])}
    return bool(tags_lower & {"moved stop", "added to loser", "froze / late exit"})


def _is_loss_trade(trade: dict) -> bool:
    q_out = (trade.get("quick_outcome") or "").strip()
    if q_out in ("Normal -1R Loss", "Rule-Breach Loss"):
        return True
    return float(trade.get("r_multiple") or 0.0) < 0


def _is_impulse_trade(trade: dict) -> bool:
    if trade.get("playbook_id") is None:
        return True
    tags_lower = {t.lower() for t in (trade.get("tags") or [])}
    return "no playbook/impulse" in tags_lower


def get_stop_integrity_streak() -> int:
    init_v35_schema()
    with get_conn() as conn:
        rows = conn.execute(
            """
            SELECT t.*, p.title AS playbook_title, p.associated_tag AS playbook_tag
            FROM trades t
            LEFT JOIN playbooks p ON t.playbook_id = p.id
            WHERE COALESCE(t.trade_status, 'Live') = 'Live'
            ORDER BY t.date_time DESC, t.id DESC
            LIMIT 200
            """
        ).fetchall()
        trades = _hydrate_trades_batch(conn, rows)

    streak = 0
    for t in trades:
        if _is_stop_breach(t):
            break
        streak += 1
    return streak


def evaluate_tilt_triggers(latest_trade_id: int) -> list[dict]:
    init_v35_schema()
    latest = get_trade(latest_trade_id)
    if not latest or (latest.get("trade_status") or "Live") == "Sim":
        return []

    day_prefix = (latest.get("date_time") or datetime.now().strftime("%Y-%m-%d"))[:10]
    with get_conn() as conn:
        rows = conn.execute(
            """
            SELECT t.*, p.title AS playbook_title, p.associated_tag AS playbook_tag
            FROM trades t
            LEFT JOIN playbooks p ON t.playbook_id = p.id
            WHERE SUBSTR(t.date_time, 1, 10) = ?
              AND COALESCE(t.trade_status, 'Live') != 'Sim'
            ORDER BY t.date_time ASC, t.id ASC
            """,
            (day_prefix,),
        ).fetchall()
        today_trades = _hydrate_trades_batch(conn, rows)

    if not today_trades:
        return []

    latest_idx = next(
        (i for i, t in enumerate(today_trades) if int(t["id"]) == int(latest_trade_id)),
        len(today_trades) - 1,
    )
    seq_trades = today_trades[: latest_idx + 1]
    alerts: list[dict] = []

    # 1. Immediate 1-Strike Hard Circuit Breaker (10-min mandatory cooldown)
    if _is_stop_breach(latest):
        breach_label = (latest.get("quick_stop_flag") or "").strip()
        if not breach_label or breach_label == "Clean Stop":
            breach_label = "Moved / Ignored Stop"
        alerts.append(
            {
                "severity": "hard",
                "cooldown_seconds": 600,
                "title": "HARD CIRCUIT BREAKER (1-STRIKE)",
                "message": (
                    f"Risk integrity breach detected ({breach_label}). "
                    "Moving a stop, averaging into a loser, or freezing on exit triggers an immediate "
                    "10-minute mandatory cooldown. Step away from the charts."
                ),
            }
        )

    # 2. 2-in-a-Row Entry / Exit Pattern Warnings
    if len(seq_trades) >= 2:
        prev, curr = seq_trades[-2], seq_trades[-1]
        if prev.get("entry_tag") == "Anticipated" and curr.get("entry_tag") == "Anticipated":
            alerts.append(
                {
                    "severity": "warning",
                    "cooldown_seconds": 0,
                    "title": "IMPATIENCE PATTERN (2x IN A ROW)",
                    "message": (
                        "2 consecutive Anticipated / Early entries today. "
                        "Wait for candle close + full structural trigger before clicking again."
                    ),
                }
            )
        if prev.get("entry_tag") == "Chased" and curr.get("entry_tag") == "Chased":
            alerts.append(
                {
                    "severity": "warning",
                    "cooldown_seconds": 0,
                    "title": "CHASING PATTERN (2x IN A ROW)",
                    "message": (
                        "2 consecutive Late / Chased entries today. "
                        "If you missed the trigger, let it go and wait for the next clean structure."
                    ),
                }
            )
        if prev.get("exit_tag") == "Cut Early" and curr.get("exit_tag") == "Cut Early":
            alerts.append(
                {
                    "severity": "warning",
                    "cooldown_seconds": 0,
                    "title": "P&L WATCHING DETECTED (2x CUT EARLY)",
                    "message": (
                        "You've cut 2 winners early in a row. "
                        "Enable Hide $ (R-Only), hide your broker P&L column, and let your next trade hit target or stop."
                    ),
                }
            )

    # 3. Session Curfew Warning
    curfew = get_setting("curfew_time", "17:00").strip()
    if re.fullmatch(r"\d{2}:\d{2}", curfew):
        trade_hhmm = (latest.get("date_time") or "")[11:16]
        if re.fullmatch(r"\d{2}:\d{2}", trade_hhmm) and trade_hhmm > curfew:
            alerts.append(
                {
                    "severity": "warning",
                    "cooldown_seconds": 0,
                    "title": f"PAST CURFEW WARNING ({curfew})",
                    "message": (
                        f"Trade logged at {trade_hhmm} (past your {curfew} session cutoff). "
                        "Your A-Game window is closed—step away before giving back session gains."
                    ),
                }
            )

    # 4. Tilt / Overtrading Lockout (2 Impulse trades today OR 3 consecutive losses)
    impulse_today = sum(1 for t in today_trades if _is_impulse_trade(t))
    if impulse_today >= 2 and _is_impulse_trade(latest):
        alerts.append(
            {
                "severity": "lockout",
                "cooldown_seconds": 600,
                "title": f"IMPULSE / OVERTRADING LOCKOUT ({impulse_today}x TODAY)",
                "message": (
                    f"You have logged {impulse_today} No Playbook / Impulse trades today. "
                    "Session edge is gone—shut down live trading or switch to Sim."
                ),
            }
        )

    if len(seq_trades) >= 3 and all(_is_loss_trade(t) for t in seq_trades[-3:]):
        alerts.append(
            {
                "severity": "lockout",
                "cooldown_seconds": 600,
                "title": "3-LOSS TILT LOCKOUT",
                "message": (
                    "3 consecutive losses in today's session. "
                    "Shut down live execution or switch to Sim and review your setups after the close."
                ),
            }
        )

    return alerts


# ── Lossless PNG Pipeline, .thumbs/ Cache & Study Reel Queries (v3.6) ────────

THUMBS_DIR = IMAGES_DIR / ".thumbs"


def save_qimage_lossless(qimg, linked_type: str) -> str:
    """Save clipboard/dropped QImage strictly as lossless PNG (quality=100, zero resizing)."""
    dest, rel_path = allocate_image_path(linked_type, ".png")
    qimg.save(str(dest), "PNG", 100)
    return rel_path


def get_thumbnail_path(rel_path: str, max_w: int = 1280) -> Path:
    """Generate/return a crisp 2x HiDPI PNG thumbnail in assets/images/.thumbs/ without touching originals."""
    src = resolve_image_path(rel_path)
    if not src.exists():
        return src
    try:
        from PySide6.QtCore import Qt
        from PySide6.QtGui import QImage

        THUMBS_DIR.mkdir(parents=True, exist_ok=True)
        safe_name = rel_path.replace("/", "_").replace("\\", "_")
        thumb_path = THUMBS_DIR / f"{safe_name}_w{max_w}.png"

        src_mtime = src.stat().st_mtime
        if thumb_path.exists() and thumb_path.stat().st_mtime >= src_mtime:
            return thumb_path

        img = QImage(str(src))
        if img.isNull() or img.width() <= max_w:
            return src

        scaled = img.scaledToWidth(max_w, Qt.TransformationMode.SmoothTransformation)
        if scaled.save(str(thumb_path), "PNG", 100):
            return thumb_path
        return src
    except Exception:
        return src


def remove_thumbnail_cache(rel_path: str) -> None:
    if not THUMBS_DIR.exists():
        return
    safe_name = rel_path.replace("/", "_").replace("\\", "_")
    for p in THUMBS_DIR.glob(f"{safe_name}_w*.png"):
        try:
            p.unlink()
        except OSError:
            pass


def get_images_for_trades(trade_ids: list[int]) -> list[dict]:
    if not trade_ids:
        return []
    placeholders = ",".join("?" for _ in trade_ids)
    order_pos = {int(tid): idx for idx, tid in enumerate(trade_ids)}
    with get_conn() as conn:
        rows = conn.execute(
            f"SELECT * FROM images WHERE linked_type = 'trade' AND linked_id IN ({placeholders}) "
            "ORDER BY sort_order ASC, id ASC",
            trade_ids,
        ).fetchall()
    items = [dict(r) for r in rows]
    items.sort(key=lambda r: (order_pos.get(int(r["linked_id"]), 999999), r.get("sort_order", 0), r["id"]))
    return items


def get_losing_trade_images_for_playbook(
    playbook_id: int,
    include_subvariants: bool = True,
    status_filter: str = "Live",
) -> list[dict]:
    trades = get_trades_for_playbook(
        playbook_id,
        include_subvariants=include_subvariants,
        status_filter=status_filter,
    )
    losers = [t for t in trades if float(t.get("r_multiple") or 0.0) < 0]
    if not losers:
        return []
    trade_map = {int(t["id"]): t for t in losers}
    imgs = get_images_for_trades(list(trade_map.keys()))
    enriched: list[dict] = []
    for rec in imgs:
        tr = trade_map.get(int(rec["linked_id"]))
        if tr:
            item = dict(rec)
            item["trade"] = tr
            item["is_losing_trade"] = True
            enriched.append(item)
    return enriched


def set_trade_timeframe(trade_id: int, timeframe: str) -> None:
    init_v35_schema()
    with get_conn() as conn:
        conn.execute(
            "UPDATE trades SET timeframe = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
            ((timeframe or "15S").strip(), trade_id),
        )


def set_image_source_url(image_id: int, source_url: str) -> None:
    init_v35_schema()
    with get_conn() as conn:
        conn.execute(
            "UPDATE images SET source_url = ? WHERE id = ?",
            ((source_url or "").strip(), image_id),
        )


def set_trade_tv_url(trade_id: int, tv_url: str) -> None:
    init_v35_schema()
    with get_conn() as conn:
        conn.execute(
            "UPDATE trades SET tv_url = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
            ((tv_url or "").strip(), trade_id),
        )


# ── Non-Destructive Vector Annotations & Corner Date Metadata (v3.7) ─────────

def get_image_annotations(image_id: int) -> list[dict]:
    init_v35_schema()
    with get_conn() as conn:
        row = conn.execute("SELECT annotations_json FROM images WHERE id = ?", (image_id,)).fetchone()
    if not row or not row["annotations_json"]:
        return []
    try:
        parsed = json.loads(row["annotations_json"])
        return parsed if isinstance(parsed, list) else []
    except Exception:
        return []


def save_image_annotations(image_id: int, annotations_list: list[dict]) -> None:
    init_v35_schema()
    payload = json.dumps(annotations_list, ensure_ascii=False)
    with get_conn() as conn:
        conn.execute("UPDATE images SET annotations_json = ? WHERE id = ?", (payload, image_id))


def get_image_date_meta(image_id: int) -> tuple[str, bool]:
    init_v35_schema()
    with get_conn() as conn:
        row = conn.execute("SELECT chart_date, show_date_badge FROM images WHERE id = ?", (image_id,)).fetchone()
    if not row:
        return "", True
    return (row["chart_date"] or "").strip(), bool(1 if row["show_date_badge"] is None else row["show_date_badge"])


def set_image_date_meta(image_id: int, chart_date: str, show_badge: bool) -> None:
    init_v35_schema()
    with get_conn() as conn:
        conn.execute(
            "UPDATE images SET chart_date = ?, show_date_badge = ? WHERE id = ?",
            ((chart_date or "").strip(), 1 if show_badge else 0, image_id),
        )
