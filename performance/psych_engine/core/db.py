from __future__ import annotations

import csv
import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from core.models import ResponseVector, ScoreResult


class Database:
    def __init__(self, db_path: str | Path = "data/kolbe_local.db") -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.init_db()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON;")
        return conn

    def init_db(self) -> None:
        with self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS sessions (
                    session_id INTEGER PRIMARY KEY AUTOINCREMENT,
                    participant_code TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    question_count INTEGER NOT NULL,
                    raw_answers_json TEXT NOT NULL,
                    notes TEXT DEFAULT '',
                    session_type TEXT NOT NULL DEFAULT 'initial',
                    consent_given INTEGER NOT NULL DEFAULT 1
                );

                CREATE TABLE IF NOT EXISTS scored_results (
                    result_id INTEGER PRIMARY KEY AUTOINCREMENT,
                    session_id INTEGER NOT NULL,
                    scored_at TEXT NOT NULL,
                    scorer_version TEXT NOT NULL,
                    ff INTEGER NOT NULL,
                    ft INTEGER NOT NULL,
                    qs INTEGER NOT NULL,
                    im INTEGER NOT NULL,
                    ergs_json TEXT NOT NULL,
                    strengths_json TEXT NOT NULL,
                    natural_advantage TEXT NOT NULL,
                    is_transition INTEGER NOT NULL DEFAULT 0,
                    metadata_json TEXT NOT NULL DEFAULT '{}',
                    FOREIGN KEY (session_id) REFERENCES sessions(session_id) ON DELETE CASCADE
                );

                CREATE TABLE IF NOT EXISTS assessment_runs (
                    run_id INTEGER PRIMARY KEY AUTOINCREMENT,
                    participant_code TEXT NOT NULL,
                    instrument_key TEXT NOT NULL,
                    scorer_version TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    raw_answers_json TEXT NOT NULL,
                    scores_json TEXT NOT NULL,
                    metadata_json TEXT NOT NULL DEFAULT '{}'
                );

                CREATE TABLE IF NOT EXISTS abc_maps (
                    participant_code TEXT PRIMARY KEY,
                    updated_at TEXT NOT NULL,
                    map_json TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS daily_abc_logs (
                    log_id INTEGER PRIMARY KEY AUTOINCREMENT,
                    participant_code TEXT NOT NULL,
                    session_date TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    mental_grade TEXT NOT NULL,
                    tactical_grade TEXT NOT NULL,
                    overall_grade TEXT NOT NULL,
                    checked_json TEXT NOT NULL,
                    trigger_note TEXT DEFAULT '',
                    logic_injection TEXT DEFAULT ''
                );
                """
            )
            cols = {
                row["name"]
                for row in conn.execute("PRAGMA table_info(sessions)").fetchall()
            }
            if "session_type" not in cols:
                conn.execute(
                    "ALTER TABLE sessions ADD COLUMN session_type TEXT NOT NULL DEFAULT 'initial'"
                )
            if "consent_given" not in cols:
                conn.execute(
                    "ALTER TABLE sessions ADD COLUMN consent_given INTEGER NOT NULL DEFAULT 1"
                )

    # --- Kolbe A Sessions ---

    def save_session(
        self,
        participant_code: str,
        response_vector: ResponseVector,
        notes: str = "",
        session_type: str = "initial",
        consent_given: bool = True,
    ) -> int:
        now = datetime.now(timezone.utc).isoformat()
        payload = json.dumps(response_vector.to_list())
        clean_type = "retest" if str(session_type).lower() == "retest" else "initial"
        with self._connect() as conn:
            cur = conn.execute(
                """
                INSERT INTO sessions (
                    participant_code, created_at, question_count,
                    raw_answers_json, notes, session_type, consent_given
                )
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    participant_code.strip(),
                    now,
                    len(response_vector.responses),
                    payload,
                    notes,
                    clean_type,
                    1 if consent_given else 0,
                ),
            )
            return int(cur.lastrowid)

    def delete_session(self, session_id: int) -> bool:
        with self._connect() as conn:
            cur = conn.execute(
                "DELETE FROM sessions WHERE session_id = ?", (session_id,)
            )
            return cur.rowcount > 0

    def save_result(self, session_id: int, result: ScoreResult) -> int:
        now = datetime.now(timezone.utc).isoformat()
        with self._connect() as conn:
            cur = conn.execute(
                """
                INSERT INTO scored_results (
                    session_id, scored_at, scorer_version,
                    ff, ft, qs, im,
                    ergs_json, strengths_json, natural_advantage,
                    is_transition, metadata_json
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    session_id,
                    now,
                    result.scorer_version,
                    result.ff,
                    result.ft,
                    result.qs,
                    result.im,
                    json.dumps(result.ergs),
                    json.dumps(result.strengths),
                    result.natural_advantage,
                    1 if result.is_transition else 0,
                    json.dumps(result.metadata),
                ),
            )
            return int(cur.lastrowid)

    def get_session(self, session_id: int) -> dict[str, Any] | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM sessions WHERE session_id = ?", (session_id,)
            ).fetchone()
            if row is None:
                return None
            raw_items = json.loads(row["raw_answers_json"])
            return {
                "session_id": row["session_id"],
                "participant_code": row["participant_code"],
                "created_at": row["created_at"],
                "notes": row["notes"],
                "session_type": row["session_type"],
                "consent_given": bool(row["consent_given"]),
                "response_vector": ResponseVector.from_list(
                    raw_items, expected_count=row["question_count"]
                ),
            }

    def get_latest_result(self, session_id: int) -> ScoreResult | None:
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT * FROM scored_results
                WHERE session_id = ?
                ORDER BY result_id DESC
                LIMIT 1
                """,
                (session_id,),
            ).fetchone()
            if row is None:
                return None
            return ScoreResult(
                scorer_version=row["scorer_version"],
                ff=int(row["ff"]),
                ft=int(row["ft"]),
                qs=int(row["qs"]),
                im=int(row["im"]),
                ergs=json.loads(row["ergs_json"]),
                strengths=json.loads(row["strengths_json"]),
                natural_advantage=row["natural_advantage"],
                is_transition=bool(row["is_transition"]),
                metadata=json.loads(row["metadata_json"] or "{}"),
            )

    def get_latest_kolbe_for_participant(self, participant_code: str) -> ScoreResult | None:
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT r.*
                FROM scored_results r
                JOIN sessions s ON s.session_id = r.session_id
                WHERE LOWER(s.participant_code) = LOWER(?)
                ORDER BY s.session_id DESC, r.result_id DESC
                LIMIT 1
                """,
                (participant_code.strip(),),
            ).fetchone()
            if row is None:
                return None
            return ScoreResult(
                scorer_version=row["scorer_version"],
                ff=int(row["ff"]),
                ft=int(row["ft"]),
                qs=int(row["qs"]),
                im=int(row["im"]),
                ergs=json.loads(row["ergs_json"]),
                strengths=json.loads(row["strengths_json"]),
                natural_advantage=row["natural_advantage"],
                is_transition=bool(row["is_transition"]),
                metadata=json.loads(row["metadata_json"] or "{}"),
            )

    def list_sessions(self) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT
                    s.session_id,
                    s.participant_code,
                    s.created_at,
                    s.question_count,
                    s.session_type,
                    s.consent_given,
                    r.scorer_version,
                    r.ff, r.ft, r.qs, r.im,
                    r.natural_advantage,
                    r.is_transition,
                    r.metadata_json
                FROM sessions s
                LEFT JOIN scored_results r
                    ON r.result_id = (
                        SELECT MAX(r2.result_id)
                        FROM scored_results r2
                        WHERE r2.session_id = s.session_id
                    )
                ORDER BY s.session_id DESC
                """
            ).fetchall()
            out: list[dict[str, Any]] = []
            for r in rows:
                d = dict(r)
                meta = json.loads(d.pop("metadata_json") or "{}")
                d["validity_status"] = meta.get("validity_status", "Valid")
                out.append(d)
            return out

    def export_to_csv(
        self,
        output_path: str | Path,
        scorer_version: str | None = None,
    ) -> int:
        query = """
            SELECT
                s.session_id, s.participant_code, s.created_at,
                s.session_type, s.consent_given, s.raw_answers_json,
                r.scorer_version, r.ff, r.ft, r.qs, r.im,
                r.ergs_json, r.natural_advantage, r.is_transition, r.metadata_json
            FROM sessions s
            LEFT JOIN scored_results r ON r.session_id = s.session_id
        """
        params: list[Any] = []
        if scorer_version is not None:
            query += " WHERE r.scorer_version = ?"
            params.append(scorer_version)
        query += " ORDER BY s.session_id ASC, r.result_id ASC"

        with self._connect() as conn:
            rows = conn.execute(query, params).fetchall()

        if not rows:
            return 0

        all_qids: set[int] = set()
        parsed_answers: list[dict[int, dict[str, Any]]] = []
        for row in rows:
            ans_list = json.loads(row["raw_answers_json"])
            ans_map = {int(item["question_id"]): item for item in ans_list}
            all_qids.update(ans_map.keys())
            parsed_answers.append(ans_map)

        sorted_qids = sorted(all_qids)
        base_cols = [
            "session_id", "participant_code", "session_type", "consent_given",
            "created_at", "scorer_version",
            "ff", "ft", "qs", "im", "mo_string", "mo_sum", "natural_advantage",
            "is_transition", "validity_status", "is_careless",
            "total_duration_s", "mean_item_s", "max_longstring_pair", "max_longstring_most",
            "split_half_r", "half_discrepancy",
            "erg_ff", "erg_ft", "erg_qs", "erg_im",
        ]
        item_cols = [
            col
            for qid in sorted_qids
            for col in (f"q{qid}_most", f"q{qid}_least", f"q{qid}_ms")
        ]

        out_file = Path(output_path)
        out_file.parent.mkdir(parents=True, exist_ok=True)
        with out_file.open("w", newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(f, fieldnames=base_cols + item_cols)
            writer.writeheader()
            for row, ans_map in zip(rows, parsed_answers):
                ergs = json.loads(row["ergs_json"]) if row["ergs_json"] else {}
                meta = json.loads(row["metadata_json"]) if row["metadata_json"] else {}
                mo_str = (
                    f"{row['ff']}-{row['ft']}-{row['qs']}-{row['im']}"
                    if row["ff"] is not None
                    else ""
                )
                mo_sum = (
                    int(row["ff"]) + int(row["ft"]) + int(row["qs"]) + int(row["im"])
                    if row["ff"] is not None
                    else ""
                )
                dur_ms = meta.get("total_duration_ms")
                dur_s = round(dur_ms / 1000.0, 2) if isinstance(dur_ms, (int, float)) else ""
                flat: dict[str, Any] = {
                    "session_id": row["session_id"],
                    "participant_code": row["participant_code"],
                    "session_type": row["session_type"],
                    "consent_given": row["consent_given"],
                    "created_at": row["created_at"],
                    "scorer_version": row["scorer_version"] or "",
                    "ff": row["ff"] if row["ff"] is not None else "",
                    "ft": row["ft"] if row["ft"] is not None else "",
                    "qs": row["qs"] if row["qs"] is not None else "",
                    "im": row["im"] if row["im"] is not None else "",
                    "mo_string": mo_str,
                    "mo_sum": mo_sum,
                    "natural_advantage": row["natural_advantage"] or "",
                    "is_transition": row["is_transition"] if row["is_transition"] is not None else "",
                    "validity_status": meta.get("validity_status", "Valid"),
                    "is_careless": int(bool(meta.get("is_careless", False))),
                    "total_duration_s": dur_s,
                    "mean_item_s": meta.get("mean_item_s", ""),
                    "max_longstring_pair": meta.get("max_longstring_pair", ""),
                    "max_longstring_most": meta.get("max_longstring_most", ""),
                    "split_half_r": meta.get("split_half_r", ""),
                    "half_discrepancy": meta.get("half_discrepancy", ""),
                    "erg_ff": ergs.get("FF", ""),
                    "erg_ft": ergs.get("FT", ""),
                    "erg_qs": ergs.get("QS", ""),
                    "erg_im": ergs.get("IM", ""),
                }
                for qid in sorted_qids:
                    item = ans_map.get(qid, {})
                    flat[f"q{qid}_most"] = item.get("most", "")
                    flat[f"q{qid}_least"] = item.get("least", "")
                    flat[f"q{qid}_ms"] = item.get("duration_ms", "")
                writer.writerow(flat)

        return len(rows)

    # --- Generic Multi-Instrument Runs (Big 5 Mini-IPIP, etc.) ---

    def save_assessment_run(
        self,
        participant_code: str,
        instrument_key: str,
        scorer_version: str,
        raw_answers: list[dict[str, Any]],
        scored_payload: dict[str, Any],
    ) -> int:
        now = datetime.now(timezone.utc).isoformat()
        meta = scored_payload.get("metadata", {})
        scores_only = {k: v for k, v in scored_payload.items() if k != "metadata"}
        with self._connect() as conn:
            cur = conn.execute(
                """
                INSERT INTO assessment_runs (
                    participant_code, instrument_key, scorer_version,
                    created_at, raw_answers_json, scores_json, metadata_json
                )
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    participant_code.strip(),
                    instrument_key,
                    scorer_version,
                    now,
                    json.dumps(raw_answers),
                    json.dumps(scores_only),
                    json.dumps(meta),
                ),
            )
            return int(cur.lastrowid)

    def list_assessment_runs(self, instrument_key: str) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT * FROM assessment_runs
                WHERE instrument_key = ?
                ORDER BY run_id DESC
                """,
                (instrument_key,),
            ).fetchall()
            out: list[dict[str, Any]] = []
            for r in rows:
                d = dict(r)
                d["scores_payload"] = json.loads(d.pop("scores_json") or "{}")
                d["metadata"] = json.loads(d.pop("metadata_json") or "{}")
                d["raw_answers"] = json.loads(d.pop("raw_answers_json") or "[]")
                out.append(d)
            return out

    def get_assessment_run(self, run_id: int) -> dict[str, Any] | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM assessment_runs WHERE run_id = ?", (run_id,)
            ).fetchone()
            if row is None:
                return None
            payload = json.loads(row["scores_json"] or "{}")
            payload["metadata"] = json.loads(row["metadata_json"] or "{}")
            return {
                "run_id": int(row["run_id"]),
                "participant_code": row["participant_code"],
                "instrument_key": row["instrument_key"],
                "scorer_version": row["scorer_version"],
                "created_at": row["created_at"],
                "raw_answers": json.loads(row["raw_answers_json"] or "[]"),
                "scored": payload,
            }

    def get_latest_assessment_for_participant(
        self, participant_code: str, instrument_key: str
    ) -> dict[str, Any] | None:
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT * FROM assessment_runs
                WHERE LOWER(participant_code) = LOWER(?) AND instrument_key = ?
                ORDER BY run_id DESC
                LIMIT 1
                """,
                (participant_code.strip(), instrument_key),
            ).fetchone()
            if row is None:
                return None
            payload = json.loads(row["scores_json"] or "{}")
            payload["metadata"] = json.loads(row["metadata_json"] or "{}")
            return payload

    def delete_assessment_run(self, run_id: int) -> bool:
        with self._connect() as conn:
            cur = conn.execute(
                "DELETE FROM assessment_runs WHERE run_id = ?", (run_id,)
            )
            return cur.rowcount > 0

    def export_mini_ipip_csv(self, output_path: str | Path) -> int:
        runs = self.list_assessment_runs("mini_ipip")
        if not runs:
            return 0

        base_cols = [
            "run_id", "participant_code", "created_at", "scorer_version",
            "openness", "conscientiousness", "extraversion", "agreeableness", "neuroticism",
            "validity_status", "is_careless", "mean_item_s", "max_longstring",
        ]
        item_cols = [
            col for qid in range(1, 21) for col in (f"q{qid}_raw", f"q{qid}_ms")
        ]
        out_file = Path(output_path)
        out_file.parent.mkdir(parents=True, exist_ok=True)
        with out_file.open("w", newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(f, fieldnames=base_cols + item_cols)
            writer.writeheader()
            for run in reversed(runs):
                sc = run["scores_payload"].get("scores", {})
                meta = run["metadata"]
                ans_map = {int(a["question_id"]): a for a in run["raw_answers"]}
                flat: dict[str, Any] = {
                    "run_id": run["run_id"],
                    "participant_code": run["participant_code"],
                    "created_at": run["created_at"],
                    "scorer_version": run["scorer_version"],
                    "openness": sc.get("O", ""),
                    "conscientiousness": sc.get("C", ""),
                    "extraversion": sc.get("E", ""),
                    "agreeableness": sc.get("A", ""),
                    "neuroticism": sc.get("N", ""),
                    "validity_status": meta.get("validity_status", "Valid"),
                    "is_careless": int(bool(meta.get("is_careless", False))),
                    "mean_item_s": meta.get("mean_item_s", ""),
                    "max_longstring": meta.get("max_longstring", ""),
                }
                for qid in range(1, 21):
                    item = ans_map.get(qid, {})
                    flat[f"q{qid}_raw"] = item.get("value", "")
                    flat[f"q{qid}_ms"] = item.get("duration_ms", "")
                writer.writerow(flat)
        return len(runs)

    # --- A/B/C Game Behavior Maps & Daily Logs ---

    def save_abc_map(self, participant_code: str, abc_map: dict[str, Any]) -> None:
        now = datetime.now(timezone.utc).isoformat()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO abc_maps (participant_code, updated_at, map_json)
                VALUES (?, ?, ?)
                ON CONFLICT(participant_code) DO UPDATE SET
                    updated_at = excluded.updated_at,
                    map_json = excluded.map_json
                """,
                (participant_code.strip(), now, json.dumps(abc_map)),
            )

    def get_abc_map(self, participant_code: str) -> dict[str, Any] | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT map_json FROM abc_maps WHERE LOWER(participant_code) = LOWER(?)",
                (participant_code.strip(),),
            ).fetchone()
            if row is None:
                return None
            return json.loads(row["map_json"])

    def save_abc_log(
        self,
        participant_code: str,
        session_date: str,
        mental_grade: str,
        tactical_grade: str,
        overall_grade: str,
        checked: dict[str, Any],
        trigger_note: str = "",
        logic_injection: str = "",
    ) -> int:
        now = datetime.now(timezone.utc).isoformat()
        with self._connect() as conn:
            cur = conn.execute(
                """
                INSERT INTO daily_abc_logs (
                    participant_code, session_date, created_at,
                    mental_grade, tactical_grade, overall_grade,
                    checked_json, trigger_note, logic_injection
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    participant_code.strip(),
                    session_date.strip(),
                    now,
                    mental_grade,
                    tactical_grade,
                    overall_grade,
                    json.dumps(checked),
                    trigger_note.strip(),
                    logic_injection.strip(),
                ),
            )
            return int(cur.lastrowid)

    def list_abc_logs(self, participant_code: str | None = None) -> list[dict[str, Any]]:
        query = "SELECT * FROM daily_abc_logs"
        params: list[Any] = []
        if participant_code is not None:
            query += " WHERE LOWER(participant_code) = LOWER(?)"
            params.append(participant_code.strip())
        query += " ORDER BY session_date DESC, log_id DESC"
        with self._connect() as conn:
            rows = conn.execute(query, params).fetchall()
            out: list[dict[str, Any]] = []
            for r in rows:
                d = dict(r)
                d["checked"] = json.loads(d.pop("checked_json") or "{}")
                out.append(d)
            return out

    def delete_abc_log(self, log_id: int) -> bool:
        with self._connect() as conn:
            cur = conn.execute("DELETE FROM daily_abc_logs WHERE log_id = ?", (log_id,))
            return cur.rowcount > 0

    def export_abc_logs_csv(
        self, output_path: str | Path, participant_code: str | None = None
    ) -> int:
        logs = self.list_abc_logs(participant_code)
        if not logs:
            return 0
        cols = [
            "log_id", "participant_code", "session_date", "created_at",
            "overall_grade", "mental_grade", "tactical_grade",
            "b_mental_count", "b_tactical_count", "c_mental_count", "c_tactical_count",
            "trigger_note", "logic_injection", "checked_behaviors",
        ]
        out_file = Path(output_path)
        out_file.parent.mkdir(parents=True, exist_ok=True)
        with out_file.open("w", newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(f, fieldnames=cols)
            writer.writeheader()
            for log in reversed(logs):
                chk = log["checked"]
                flat_items: list[str] = []
                for g in ("A", "B", "C"):
                    for dom in ("mental", "tactical"):
                        for it in chk.get(g, {}).get(dom, []):
                            if isinstance(it, dict):
                                flat_items.append(f"[{g}-{dom[0].upper()}:{it.get('category','')}] {it.get('text','')}")
                            else:
                                flat_items.append(f"[{g}-{dom[0].upper()}] {it}")
                writer.writerow(
                    {
                        "log_id": log["log_id"],
                        "participant_code": log["participant_code"],
                        "session_date": log["session_date"],
                        "created_at": log["created_at"],
                        "overall_grade": log["overall_grade"],
                        "mental_grade": log["mental_grade"],
                        "tactical_grade": log["tactical_grade"],
                        "b_mental_count": len(chk.get("B", {}).get("mental", [])),
                        "b_tactical_count": len(chk.get("B", {}).get("tactical", [])),
                        "c_mental_count": len(chk.get("C", {}).get("mental", [])),
                        "c_tactical_count": len(chk.get("C", {}).get("tactical", [])),
                        "trigger_note": log["trigger_note"],
                        "logic_injection": log["logic_injection"],
                        "checked_behaviors": " | ".join(flat_items),
                    }
                )
        return len(logs)

    def export_risk_impulsivity_csv(self, output_path: str | Path) -> int:
        runs = self.list_assessment_runs("risk_impulsivity")
        if not runs:
            return 0
        base_cols = [
            "run_id", "participant_code", "created_at", "scorer_version",
            "nu", "pu", "lpm", "lps", "ss", "gr", "ir", "rp",
            "overall_impulsivity_avg", "gambling_investing_gap", "tail_risk_blindspot",
            "validity_status", "is_careless", "mean_item_s", "max_longstring",
        ]
        item_cols = [
            col for qid in range(1, 33) for col in (f"q{qid}_raw", f"q{qid}_ms")
        ]
        out_file = Path(output_path)
        out_file.parent.mkdir(parents=True, exist_ok=True)
        with out_file.open("w", newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(f, fieldnames=base_cols + item_cols)
            writer.writeheader()
            for run in reversed(runs):
                sc = run["scores_payload"].get("scores", {})
                der = run["scores_payload"].get("derived", {})
                meta = run["metadata"]
                ans_map = {int(a["question_id"]): a for a in run["raw_answers"]}
                flat: dict[str, Any] = {
                    "run_id": run["run_id"],
                    "participant_code": run["participant_code"],
                    "created_at": run["created_at"],
                    "scorer_version": run["scorer_version"],
                    "nu": sc.get("NU", ""),
                    "pu": sc.get("PU", ""),
                    "lpm": sc.get("LPM", ""),
                    "lps": sc.get("LPS", ""),
                    "ss": sc.get("SS", ""),
                    "gr": sc.get("GR", ""),
                    "ir": sc.get("IR", ""),
                    "rp": sc.get("RP", ""),
                    "overall_impulsivity_avg": der.get("overall_impulsivity_avg", ""),
                    "gambling_investing_gap": der.get("gambling_investing_gap", ""),
                    "tail_risk_blindspot": int(bool(der.get("tail_risk_blindspot", False))),
                    "validity_status": meta.get("validity_status", "Valid"),
                    "is_careless": int(bool(meta.get("is_careless", False))),
                    "mean_item_s": meta.get("mean_item_s", ""),
                    "max_longstring": meta.get("max_longstring", ""),
                }
                for qid in range(1, 33):
                    item = ans_map.get(qid, {})
                    flat[f"q{qid}_raw"] = item.get("value", "")
                    flat[f"q{qid}_ms"] = item.get("duration_ms", "")
                writer.writerow(flat)
        return len(runs)

    def export_behavioral_task_csv(self, output_path: str | Path) -> int:
        runs = self.list_assessment_runs("behavioral_task")
        if not runs:
            return 0
        base_cols = [
            "run_id", "participant_code", "created_at", "scorer_version",
            "profile_name", "disposition_index", "gain_early_cut_pct",
            "loss_gamble_pct", "ev_alignment_pct", "loss_aversion_lambda",
            "monotonic_consistent", "validity_status", "is_careless",
            "mean_item_s", "median_trial_ms", "max_longstring",
        ]
        trial_cols = [
            col for tid in range(1, 13) for col in (f"t{tid}_choice", f"t{tid}_ms")
        ]
        out_file = Path(output_path)
        out_file.parent.mkdir(parents=True, exist_ok=True)
        with out_file.open("w", newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(f, fieldnames=base_cols + trial_cols)
            writer.writeheader()
            for run in reversed(runs):
                sc = run["scores_payload"].get("scores", {})
                meta = run["metadata"]
                ans_map = {int(a.get("trial_id", a.get("question_id"))): a for a in run["raw_answers"]}
                flat: dict[str, Any] = {
                    "run_id": run["run_id"],
                    "participant_code": run["participant_code"],
                    "created_at": run["created_at"],
                    "scorer_version": run["scorer_version"],
                    "profile_name": run["scores_payload"].get("profile_name", ""),
                    "disposition_index": sc.get("disposition_index", ""),
                    "gain_early_cut_pct": sc.get("gain_early_cut_pct", ""),
                    "loss_gamble_pct": sc.get("loss_gamble_pct", ""),
                    "ev_alignment_pct": sc.get("ev_alignment_pct", ""),
                    "loss_aversion_lambda": sc.get("loss_aversion_lambda", ""),
                    "monotonic_consistent": int(bool(meta.get("monotonic_consistent", True))),
                    "validity_status": meta.get("validity_status", "Valid"),
                    "is_careless": int(bool(meta.get("is_careless", False))),
                    "mean_item_s": meta.get("mean_item_s", ""),
                    "median_trial_ms": meta.get("median_trial_ms", ""),
                    "max_longstring": meta.get("max_longstring", ""),
                }
                for tid in range(1, 13):
                    item = ans_map.get(tid, {})
                    flat[f"t{tid}_choice"] = item.get("choice", "")
                    flat[f"t{tid}_ms"] = item.get("duration_ms", "")
                writer.writerow(flat)
        return len(runs)
