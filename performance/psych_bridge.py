from __future__ import annotations

import sys
import traceback
from pathlib import Path
from typing import Any

from performance import perf_data

PARTICIPANT_CODE = "TRADER_01"
ENGINE_ROOT = Path(__file__).resolve().parent / "psych_engine"
DATA_DIR = ENGINE_ROOT / "data"
# _PSYCH_FROZEN_PATCH
import sys as _pb_sys, shutil as _pb_shutil
if getattr(_pb_sys, "frozen", False):
    _pb_user_dir = Path.home() / "Documents" / "TradeBookData"
    _pb_user_dir.mkdir(parents=True, exist_ok=True)
    DB_PATH = _pb_user_dir / "trader_psych.db"
    _seed_psych = DATA_DIR / "trader_psych.db"
    if _seed_psych.exists() and not DB_PATH.exists():
        _pb_shutil.copy2(_seed_psych, DB_PATH)
else:
    DB_PATH = DATA_DIR / "trader_psych.db"

_ENGINE_INSTANCE = None


def is_engine_installed() -> bool:
    if not (DATA_DIR / "questions.json").exists():
        return False
    if (ENGINE_ROOT / "core" / "engine_api.py").exists():
        return True
    if getattr(sys, "frozen", False):
        root_str = str(ENGINE_ROOT)
        if root_str not in sys.path:
            sys.path.insert(0, root_str)
        try:
            import core.engine_api  # noqa: F401
            return True
        except Exception:
            traceback.print_exc()
            return False
    return False


def get_engine():
    """Return singleton PsychologyEngineAPI backed by performance/psych_engine/ (equations untouched)."""
    global _ENGINE_INSTANCE
    if _ENGINE_INSTANCE is not None:
        return _ENGINE_INSTANCE
    if not is_engine_installed():
        raise FileNotFoundError(
            f"Psychology engine not found in {ENGINE_ROOT}. Copy core/ and data/*.json first."
        )
    root_str = str(ENGINE_ROOT)
    if root_str not in sys.path:
        sys.path.insert(0, root_str)
    from core.engine_api import PsychologyEngineAPI

    _ENGINE_INSTANCE = PsychologyEngineAPI(data_dir=DATA_DIR, db_path=DB_PATH)
    return _ENGINE_INSTANCE


def summarize_submission(instrument_key: str, res: dict[str, Any]) -> tuple[str, dict[str, Any]]:
    key = instrument_key.strip().lower()
    sc = res.get("scored") or {}
    if key == "kolbe_a":
        mo = sc.get("mo_string") or "—"
        adv = sc.get("natural_advantage") or ""
        flag = " · Transition" if sc.get("is_transition") else ""
        return f"MO {mo} ({adv}){flag}", {
            "mo_string": mo,
            "ff": sc.get("ff"),
            "ft": sc.get("ft"),
            "qs": sc.get("qs"),
            "im": sc.get("im"),
            "natural_advantage": adv,
            "is_transition": bool(sc.get("is_transition")),
        }
    if key == "mini_ipip":
        pcts = sc.get("norm_pcts") or {}
        parts = [f"{k}:{round(pcts[k])}%" for k in ("O", "C", "E", "A", "N") if k in pcts]
        return " · ".join(parts) if parts else "Completed", {
            "norm_pcts": pcts,
            "scores": sc.get("scores") or {},
            "bands": sc.get("bands") or {},
        }
    if key == "risk_impulsivity":
        sc_map = sc.get("scores") or {}
        der = sc.get("derived") or {}
        imp_avg = der.get("overall_impulsivity_avg")
        nu = sc_map.get("NU")
        pu = sc_map.get("PU")
        parts = []
        if nu is not None:
            parts.append(f"NU:{nu}/20")
        if pu is not None:
            parts.append(f"PU:{pu}/20")
        if imp_avg is not None:
            parts.append(f"Avg:{imp_avg:.1f}")
        if der.get("tail_risk_blindspot"):
            parts.append("Tail-Risk Flag")
        return " · ".join(parts) if parts else "Completed", {
            "scores": sc_map,
            "bands": sc.get("bands") or {},
            "derived": der,
        }
    if key == "behavioral_task":
        sc_map = sc.get("scores") or {}
        disp = sc_map.get("disposition_index")
        lam = sc_map.get("loss_aversion_lambda")
        ev = sc_map.get("ev_alignment_pct")
        parts = []
        if disp is not None:
            parts.append(f"Disp:{disp:.0f}")
        if lam is not None:
            parts.append(f"λ:{lam:.2f}")
        if ev is not None:
            parts.append(f"EV:{ev:.0f}%")
        return " · ".join(parts) if parts else "Completed", {
            "scores": sc_map,
            "profile_name": sc.get("profile_name") or "",
            "bands": sc.get("bands") or {},
        }
    return "Completed", sc


def submit_assessment(instrument_key: str, answers: list[dict[str, Any]], scorer: str = "thurstonian") -> dict[str, Any]:
    eng = get_engine()
    res = eng.score_submission(
        instrument_key=instrument_key,
        participant_code=PARTICIPANT_CODE,
        answers=answers,
        save=True,
        scorer=scorer,
    )
    summary, metrics = summarize_submission(instrument_key, res)
    perf_data.save_assessment_run(
        module_key=instrument_key,
        category="baseline",
        score_summary=summary,
        metrics=metrics,
    )
    return res


def sync_eod_logs_to_engine() -> None:
    try:
        eng = get_engine()
        recent = perf_data.list_recent_readiness(limit=60)
        existing_logs = eng.db.list_abc_logs(PARTICIPANT_CODE)
        by_date = {str(x.get("session_date") or ""): x for x in existing_logs}

        for rec in recent:
            sdate = str(rec.get("session_date") or "").strip()
            lowest = str(rec.get("eod_lowest_state") or "").strip()
            tells = list(rec.get("eod_tells") or [])
            note = str(rec.get("eod_note") or "").strip()
            if not sdate or not (lowest or tells or note):
                continue

            grade_letter = "A"
            if lowest.startswith("C"):
                grade_letter = "C"
            elif lowest.startswith("B") or tells:
                grade_letter = "B"

            checked = {
                "A": {"mental": ["Clean A-Game session"] if grade_letter == "A" else [], "tactical": []},
                "B": {"mental": list(tells) if grade_letter == "B" else [], "tactical": []},
                "C": {"mental": list(tells) if grade_letter == "C" else [], "tactical": [note] if (grade_letter == "C" and note) else []},
            }
            if sdate in by_date:
                eng.db.delete_abc_log(int(by_date[sdate]["log_id"]))
            eng.log_abc_session(
                participant_code=PARTICIPANT_CODE,
                session_date=sdate,
                checked=checked,
                trigger_note=note,
                logic_injection=str(rec.get("process_focus") or ""),
            )
    except Exception:
        traceback.print_exc()


def get_unified_blueprint(sync_eod: bool = True) -> dict[str, Any] | None:
    if not is_engine_installed():
        return None
    if sync_eod:
        sync_eod_logs_to_engine()
    return get_engine().get_unified_blueprint(PARTICIPANT_CODE)


def get_latest_instrument_report(instrument_key: str) -> dict[str, Any] | None:
    if not is_engine_installed():
        return None
    eng = get_engine()
    key = instrument_key.strip().lower()
    if key == "kolbe_a":
        k = eng.db.get_latest_kolbe_for_participant(PARTICIPANT_CODE)
        if k is None:
            return None
        from dataclasses import asdict
        from core.engine_api import _score_result_to_dict
        from core.interpretation import build_interpretation
        return {"instrument_key": key, "scored": _score_result_to_dict(k), "interpretation": asdict(build_interpretation(k))}
    if key == "mini_ipip":
        sc = eng.db.get_latest_assessment_for_participant(PARTICIPANT_CODE, "mini_ipip")
        if sc is None:
            return None
        from core.assessments.mini_ipip import build_mini_ipip_interpretation, ensure_normed_mini_ipip
        sc = ensure_normed_mini_ipip(sc)
        k = eng.db.get_latest_kolbe_for_participant(PARTICIPANT_CODE)
        return {"instrument_key": key, "scored": sc, "interpretation": build_mini_ipip_interpretation(sc, kolbe_result=k)}
    if key == "risk_impulsivity":
        sc = eng.db.get_latest_assessment_for_participant(PARTICIPANT_CODE, "risk_impulsivity")
        if sc is None:
            return None
        from core.assessments.risk_impulsivity import build_risk_impulsivity_interpretation
        k = eng.db.get_latest_kolbe_for_participant(PARTICIPANT_CODE)
        ip = eng.db.get_latest_assessment_for_participant(PARTICIPANT_CODE, "mini_ipip")
        return {"instrument_key": key, "scored": sc, "interpretation": build_risk_impulsivity_interpretation(sc, kolbe_result=k, mini_ipip_scored=ip)}
    if key == "behavioral_task":
        sc = eng.db.get_latest_assessment_for_participant(PARTICIPANT_CODE, "behavioral_task")
        if sc is None:
            return None
        from core.assessments.behavioral_task import build_behavioral_interpretation
        return {"instrument_key": key, "scored": sc, "interpretation": build_behavioral_interpretation(sc)}
    return None


def pin_guardrail_to_desk(guardrail: dict[str, Any]) -> bool:
    title = str(guardrail.get("title") or "").strip()
    rule = str(guardrail.get("rule") or "").strip()
    if not title:
        return False
    display = f"{title}: {rule}" if rule else title
    existing = perf_data.get_trader_rules(rule_type="counter_rule", active_only=True)
    for r in existing:
        if str(r.get("title") or "").strip().lower() in (title.lower(), display.lower()):
            perf_data.toggle_rule_pin(int(r["id"]), True)
            return True
    perf_data.save_trader_rule(
        title=display,
        detail=str(guardrail.get("trigger") or ""),
        rule_type="counter_rule",
        source_module="psych_blueprint",
        pinned_to_desk=True,
    )
    return True


def seed_tradebook_abc_from_blueprint() -> dict[str, int]:
    eng = get_engine()
    res = eng.get_abc_map(PARTICIPANT_CODE, auto_seed=True)
    amap = res.get("map") or {}

    existing = perf_data.get_trader_rules(active_only=True)
    abc_rows = [r for r in existing if r.get("source_module") == "abc_game_map"]
    seen = {(str(r.get("rule_type")), str(r.get("title") or "").strip().lower()) for r in abc_rows}

    merged = [
        {
            "rule_type": str(r.get("rule_type") or "a_game"),
            "title": str(r.get("title") or "").strip(),
            "detail": str(r.get("detail") or "").strip(),
            "pinned_to_desk": bool(r.get("pinned_to_desk")),
        }
        for r in abc_rows
    ]

    added = {"a": 0, "b": 0, "c": 0}
    for grade, rtype, key_cnt in (("A", "a_game", "a"), ("B", "b_game_tell", "b"), ("C", "c_game_trigger", "c")):
        bucket = amap.get(grade) or {}
        combined = list(bucket.get("mental") or []) + list(bucket.get("tactical") or [])
        for raw in combined[:4]:
            clean = str(raw or "").strip()
            if clean.startswith("[") and "]" in clean:
                clean = clean.split("]", 1)[1].strip()
            if not clean or (rtype, clean.lower()) in seen:
                continue
            seen.add((rtype, clean.lower()))
            merged.append({"rule_type": rtype, "title": clean, "detail": "", "pinned_to_desk": False})
            added[key_cnt] += 1

    perf_data.replace_module_rules("abc_game_map", merged)
    a_n = sum(1 for x in merged if x["rule_type"] == "a_game")
    b_n = sum(1 for x in merged if x["rule_type"] == "b_game_tell")
    c_n = sum(1 for x in merged if x["rule_type"] == "c_game_trigger")
    perf_data.save_assessment_run(
        module_key="abc_game_map",
        category="baseline",
        score_summary=f"{a_n} A-Game · {b_n} B-Game Tells · {c_n} C-Game",
        metrics={"a_game_count": a_n, "b_game_count": b_n, "c_game_count": c_n},
    )
    return added
