from __future__ import annotations

from dataclasses import asdict
from pathlib import Path
from typing import Any

from core.assessments.abc_game import (
    LEAK_CATEGORY_LABELS,
    VALID_LEAK_TAGS,
    build_personalized_abc_map,
    grade_abc_session,
    normalize_abc_map,
    summarize_abc_logs,
)
from core.assessments.behavioral_task import (
    build_behavioral_interpretation,
    load_behavioral_trials,
    score_behavioral_task,
)
from core.assessments.blueprint import build_unified_blueprint
from core.assessments.mini_ipip import (
    build_mini_ipip_interpretation,
    ensure_normed_mini_ipip,
    load_mini_ipip_questions,
    score_mini_ipip,
)
from core.assessments.risk_impulsivity import (
    build_risk_impulsivity_interpretation,
    load_risk_impulsivity_questions,
    score_risk_impulsivity,
)
from core.db import Database
from core.interpretation import build_interpretation
from core.models import ItemResponse, ResponseVector, ScoreResult, load_questions
from core.scoring.engine import FiveStageScorer
from core.scoring.thurstonian import ThurstonianMLEScorer


def _score_result_to_dict(res: ScoreResult) -> dict[str, Any]:
    return {
        "scorer_version": res.scorer_version,
        "ff": res.ff,
        "ft": res.ft,
        "qs": res.qs,
        "im": res.im,
        "mo_string": res.mo_string,
        "ergs": dict(res.ergs),
        "strengths": dict(res.strengths),
        "natural_advantage": res.natural_advantage,
        "is_transition": bool(res.is_transition),
        "metadata": dict(res.metadata),
    }


class PsychologyEngineAPI:
    """
    Headless, UI-agnostic facade for the complete 5-module trader psychology suite.
    Zero PySide6 imports. All inputs and outputs are standard JSON-serializable dicts/lists.
    Drop `core/` and `data/` directly into any FastAPI, Django, Flask, or desktop frontend.
    """

    def __init__(
        self,
        data_dir: str | Path = "data",
        db_path: str | Path = "data/kolbe_local.db",
    ) -> None:
        self.data_dir = Path(data_dir)
        self.db = Database(db_path)

        self.kolbe_questions = load_questions(self.data_dir / "questions.json", expected_count=36)
        self.mini_ipip_questions, self.mini_ipip_labels = load_mini_ipip_questions(
            self.data_dir / "mini_ipip_questions.json"
        )
        self.risk_questions = load_risk_impulsivity_questions(
            self.data_dir / "risk_impulsivity_questions.json"
        )
        self.behavioral_trials = load_behavioral_trials(
            self.data_dir / "behavioral_task_trials.json"
        )

        cfg = self.data_dir / "scoring_config.json"
        self.kolbe_scorers = {
            "thurstonian": ThurstonianMLEScorer(cfg),
            "ipsative": FiveStageScorer(cfg),
        }

    def list_instruments(self) -> list[dict[str, Any]]:
        return [
            {
                "instrument_key": "kolbe_a",
                "name": "Kolbe A Conative Index",
                "format": "forced_choice_most_least",
                "item_count": len(self.kolbe_questions),
                "requires_feature_flag": True,
            },
            {
                "instrument_key": "mini_ipip",
                "name": "Big 5 Personality (Normed Mini-IPIP)",
                "format": "likert_5",
                "item_count": len(self.mini_ipip_questions),
                "requires_feature_flag": False,
            },
            {
                "instrument_key": "risk_impulsivity",
                "name": "Trader Risk & Impulsivity Screen",
                "format": "likert_5_multi_anchor",
                "item_count": len(self.risk_questions),
                "requires_feature_flag": False,
            },
            {
                "instrument_key": "behavioral_task",
                "name": "Loss Aversion & Disposition Micro-Task",
                "format": "binary_choice_ab",
                "item_count": len(self.behavioral_trials),
                "requires_feature_flag": False,
            },
            {
                "instrument_key": "abc_game",
                "name": "A/B/C Game Behavior Map & Daily Log",
                "format": "behavior_mapper_and_daily_log",
                "item_count": 0,
                "requires_feature_flag": False,
            },
        ]

    def get_quiz(self, instrument_key: str) -> dict[str, Any]:
        key = instrument_key.strip().lower()
        if key == "kolbe_a":
            return {
                "instrument_key": "kolbe_a",
                "framing": "If I were free to be myself, I would...",
                "questions": [
                    {"id": q.id, "prompt": q.prompt, "options": dict(q.options)}
                    for q in self.kolbe_questions
                ],
            }
        if key == "mini_ipip":
            return {
                "instrument_key": "mini_ipip",
                "framing": "Describe yourself as you generally are now — not as you wish to be.",
                "scale_labels": list(self.mini_ipip_labels),
                "questions": [
                    {"id": q.id, "text": q.text, "trait": q.trait, "reverse": q.reverse}
                    for q in self.mini_ipip_questions
                ],
            }
        if key == "risk_impulsivity":
            return {
                "instrument_key": "risk_impulsivity",
                "framing": "Answer strictly based on your actual behavior under real pressure, wins, and losses.",
                "questions": [
                    {
                        "id": q.id,
                        "section": q.section,
                        "stem": q.stem,
                        "text": q.text,
                        "scale_labels": list(q.scale_labels),
                        "subscale": q.subscale,
                        "reverse": q.reverse,
                    }
                    for q in self.risk_questions
                ],
            }
        if key == "behavioral_task":
            return {
                "instrument_key": "behavioral_task",
                "framing": "Choose the option you would genuinely execute with real capital on the line.",
                "trials": [
                    {
                        "id": t.id,
                        "frame": t.frame,
                        "section": t.section,
                        "scenario": t.scenario,
                        "options": {
                            k: {"label": v["label"]} for k, v in t.options.items()
                        },
                    }
                    for t in self.behavioral_trials
                ],
            }
        raise ValueError(f"Unknown quiz instrument_key: {instrument_key}")

    def score_submission(
        self,
        instrument_key: str,
        participant_code: str,
        answers: list[dict[str, Any]],
        save: bool = True,
        scorer: str = "thurstonian",
        session_type: str = "initial",
    ) -> dict[str, Any]:
        key = instrument_key.strip().lower()
        pcode = participant_code.strip() or "P001"

        if key == "kolbe_a":
            items = tuple(
                ItemResponse(
                    question_id=int(a["question_id"]),
                    most=str(a["most"]).upper(),
                    least=str(a["least"]).upper(),
                    duration_ms=a.get("duration_ms"),
                )
                for a in answers
            )
            rv = ResponseVector(items, expected_count=36)
            engine = self.kolbe_scorers.get(scorer, self.kolbe_scorers["thurstonian"])
            res = engine.score(rv, self.kolbe_questions)
            session_id = None
            if save:
                session_id = self.db.save_session(pcode, rv, session_type=session_type, consent_given=True)
                self.db.save_result(session_id, res)
            report = build_interpretation(res)
            return {
                "instrument_key": "kolbe_a",
                "participant_code": pcode,
                "record_id": session_id,
                "scored": _score_result_to_dict(res),
                "interpretation": asdict(report),
            }

        if key == "mini_ipip":
            scored = score_mini_ipip(answers, self.mini_ipip_questions)
            run_id = None
            if save:
                run_id = self.db.save_assessment_run(
                    pcode, "mini_ipip", scored["scorer_version"], answers, scored
                )
            kolbe = self.db.get_latest_kolbe_for_participant(pcode)
            interp = build_mini_ipip_interpretation(scored, kolbe_result=kolbe)
            return {
                "instrument_key": "mini_ipip",
                "participant_code": pcode,
                "record_id": run_id,
                "scored": scored,
                "interpretation": interp,
            }

        if key == "risk_impulsivity":
            scored = score_risk_impulsivity(answers, self.risk_questions)
            run_id = None
            if save:
                run_id = self.db.save_assessment_run(
                    pcode, "risk_impulsivity", scored["scorer_version"], answers, scored
                )
            kolbe = self.db.get_latest_kolbe_for_participant(pcode)
            ipip = self.db.get_latest_assessment_for_participant(pcode, "mini_ipip")
            interp = build_risk_impulsivity_interpretation(
                scored, kolbe_result=kolbe, mini_ipip_scored=ipip
            )
            return {
                "instrument_key": "risk_impulsivity",
                "participant_code": pcode,
                "record_id": run_id,
                "scored": scored,
                "interpretation": interp,
            }

        if key == "behavioral_task":
            scored = score_behavioral_task(answers, self.behavioral_trials)
            run_id = None
            if save:
                run_id = self.db.save_assessment_run(
                    pcode, "behavioral_task", scored["scorer_version"], answers, scored
                )
            interp = build_behavioral_interpretation(scored)
            return {
                "instrument_key": "behavioral_task",
                "participant_code": pcode,
                "record_id": run_id,
                "scored": scored,
                "interpretation": interp,
            }

        raise ValueError(f"Unknown instrument_key: {instrument_key}")

    def get_abc_map(self, participant_code: str, auto_seed: bool = True) -> dict[str, Any]:
        pcode = participant_code.strip() or "P001"
        saved = self.db.get_abc_map(pcode)
        if saved is not None:
            abc_map = normalize_abc_map(saved)
        elif auto_seed:
            abc_map = build_personalized_abc_map(
                kolbe_result=self.db.get_latest_kolbe_for_participant(pcode),
                mini_ipip_scored=self.db.get_latest_assessment_for_participant(pcode, "mini_ipip"),
                risk_scored=self.db.get_latest_assessment_for_participant(pcode, "risk_impulsivity"),
                behavioral_scored=self.db.get_latest_assessment_for_participant(pcode, "behavioral_task"),
            )
            self.db.save_abc_map(pcode, abc_map)
        else:
            abc_map = build_personalized_abc_map()

        return {
            "participant_code": pcode,
            "valid_categories": {k: LEAK_CATEGORY_LABELS[k] for k in VALID_LEAK_TAGS},
            "map": abc_map,
        }

    def save_abc_map(self, participant_code: str, abc_map: dict[str, Any]) -> dict[str, Any]:
        pcode = participant_code.strip() or "P001"
        normalized = normalize_abc_map(abc_map)
        self.db.save_abc_map(pcode, normalized)
        return {"participant_code": pcode, "map": normalized}

    def log_abc_session(
        self,
        participant_code: str,
        session_date: str,
        checked: dict[str, Any],
        trigger_note: str = "",
        logic_injection: str = "",
    ) -> dict[str, Any]:
        pcode = participant_code.strip() or "P001"
        norm_checked = normalize_abc_map(checked)
        grades = grade_abc_session(norm_checked)
        log_id = self.db.save_abc_log(
            participant_code=pcode,
            session_date=session_date,
            mental_grade=grades["mental_grade"],
            tactical_grade=grades["tactical_grade"],
            overall_grade=grades["overall_grade"],
            checked=norm_checked,
            trigger_note=trigger_note,
            logic_injection=logic_injection,
        )
        return {
            "log_id": log_id,
            "participant_code": pcode,
            "session_date": session_date,
            **grades,
            "checked": norm_checked,
        }

    def get_abc_logs(self, participant_code: str | None = None) -> dict[str, Any]:
        logs = self.db.list_abc_logs(participant_code)
        return {"summary": summarize_abc_logs(logs), "logs": logs}

    def get_unified_blueprint(self, participant_code: str) -> dict[str, Any]:
        pcode = participant_code.strip() or "P001"
        return build_unified_blueprint(
            participant_code=pcode,
            kolbe_result=self.db.get_latest_kolbe_for_participant(pcode),
            mini_ipip_scored=self.db.get_latest_assessment_for_participant(pcode, "mini_ipip"),
            risk_scored=self.db.get_latest_assessment_for_participant(pcode, "risk_impulsivity"),
            behavioral_scored=self.db.get_latest_assessment_for_participant(pcode, "behavioral_task"),
            abc_logs=self.db.list_abc_logs(pcode),
        )

    def get_participant_profile(self, participant_code: str) -> dict[str, Any]:
        pcode = participant_code.strip() or "P001"
        kolbe = self.db.get_latest_kolbe_for_participant(pcode)
        ipip = self.db.get_latest_assessment_for_participant(pcode, "mini_ipip")
        risk = self.db.get_latest_assessment_for_participant(pcode, "risk_impulsivity")
        beh = self.db.get_latest_assessment_for_participant(pcode, "behavioral_task")
        logs = self.db.list_abc_logs(pcode)
        return {
            "participant_code": pcode,
            "kolbe_a": _score_result_to_dict(kolbe) if kolbe is not None else None,
            "mini_ipip": ensure_normed_mini_ipip(ipip) if ipip is not None else None,
            "risk_impulsivity": risk,
            "behavioral_task": beh,
            "abc_logs": {"summary": summarize_abc_logs(logs), "count": len(logs)},
            "unified_blueprint": build_unified_blueprint(
                pcode, kolbe, ipip, risk, beh, logs
            ),
        }

    def export_dataset_csv(self, instrument_key: str, output_path: str | Path) -> int:
        key = instrument_key.strip().lower()
        if key == "kolbe_a":
            return self.db.export_to_csv(output_path)
        if key == "mini_ipip":
            return self.db.export_mini_ipip_csv(output_path)
        if key == "risk_impulsivity":
            return self.db.export_risk_impulsivity_csv(output_path)
        if key == "behavioral_task":
            return self.db.export_behavioral_task_csv(output_path)
        if key == "abc_game":
            return self.db.export_abc_logs_csv(output_path)
        raise ValueError(f"Unknown instrument_key: {instrument_key}")
