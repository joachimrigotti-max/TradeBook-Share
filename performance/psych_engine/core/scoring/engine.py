from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from core.models import ACTION_MODES, Question, ResponseVector, ScoreResult
from core.scoring.base import BaseScorer
from core.scoring.common import compute_stage1_and_diagnostics, map_value_to_scale
from core.scoring.postprocess import build_score_result


class FiveStageScorer(BaseScorer):
    def __init__(self, config_path: str | Path = "data/scoring_config.json") -> None:
        self.config_path = Path(config_path)
        self.config: dict[str, Any] = {}
        if self.config_path.exists():
            self.config = json.loads(self.config_path.read_text(encoding="utf-8"))
        self.version = str(self.config.get("ipsative_version", "normed_ipsative_v3"))

    def score(
        self,
        response_vector: ResponseVector,
        questions: list[Question] | None = None,
    ) -> ScoreResult:
        diag = compute_stage1_and_diagnostics(response_vector, questions)
        net_map = diag["weighted_net"]

        per_mode_cuts: dict[str, list[float]] = self.config.get("ipsative_cutoffs", {})
        per_mode_sd: dict[str, float] = self.config.get("ipsative_sd", {})
        default_cuts = [-16.0, -11.0, -6.5, -2.5, 2.5, 6.5, 11.0, 15.5, 20.5]

        scaled: dict[str, int] = {}
        z_scores: dict[str, float] = {}
        for mode in ACTION_MODES:
            cuts = per_mode_cuts.get(mode, default_cuts)
            sd = max(1.0, float(per_mode_sd.get(mode, 9.0)))
            scaled[mode] = map_value_to_scale(net_map[mode], cuts)
            z_scores[mode] = round(net_map[mode] / sd, 3)

        has_initiator = any(v >= 7 for v in scaled.values())
        disc_thresh = float(self.config.get("transition_half_discrepancy_threshold", 5.5))
        flat_r_min = float(self.config.get("transition_flat_min_r", 0.15))
        severe_r = float(self.config.get("severe_contradiction_threshold", -0.25))

        is_transition = (
            (not has_initiator and (diag["split_half_r"] < flat_r_min or diag["half_discrepancy"] >= disc_thresh))
            or (diag["split_half_r"] < severe_r and diag["half_discrepancy"] >= disc_thresh * 0.8)
        )

        status_text = (
            "Inconsistent (Transition Flag)"
            if is_transition
            else ("Consistent Mediator" if not has_initiator else "Consistent")
        )

        metadata = {
            **diag,
            "latent_scores": z_scores,
            "score_metric_label": "Z-Score",
            "consistency_status": status_text,
            "total_duration_ms": response_vector.total_duration_ms(),
        }

        return build_score_result(
            scorer_version=self.version,
            ff=scaled["FF"],
            ft=scaled["FT"],
            qs=scaled["QS"],
            im=scaled["IM"],
            is_transition=is_transition,
            metadata=metadata,
        )
