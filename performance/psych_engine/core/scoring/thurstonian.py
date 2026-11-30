from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any

from core.models import ACTION_MODES, Question, ResponseVector, ScoreResult, VALID_OPTIONS
from core.scoring.base import BaseScorer
from core.scoring.common import (
    compute_stage1_and_diagnostics,
    get_question_effect_vectors,
    map_value_to_scale,
)
from core.scoring.postprocess import build_score_result

LOG_12 = math.log(12.0)


def fit_plackett_luce_theta(
    response_vector: ResponseVector,
    questions: list[Question] | None = None,
    l2_penalty: float = 0.08,
    max_iter: int = 80,
    lr: float = 0.04,
) -> tuple[list[float], float]:
    q_map = {q.id: q for q in questions} if questions else {}
    compiled: list[tuple[list[tuple[float, float, float, float]], int, int]] = []

    for resp in response_vector.responses:
        vecs_dict = get_question_effect_vectors(q_map.get(resp.question_id))
        vecs = [vecs_dict[k] for k in VALID_OPTIONS]
        m_idx = VALID_OPTIONS.index(resp.most)
        l_idx = VALID_OPTIONS.index(resp.least)
        compiled.append((vecs, m_idx, l_idx))

    theta = [0.0, 0.0, 0.0, 0.0]

    for _ in range(max_iter):
        grad = [-l2_penalty * theta[i] for i in range(4)]

        for vecs, m_idx, l_idx in compiled:
            u = [
                vecs[k][0] * theta[0]
                + vecs[k][1] * theta[1]
                + vecs[k][2] * theta[2]
                + vecs[k][3] * theta[3]
                for k in range(4)
            ]

            max_u = max(u)
            exp_u = [math.exp(val - max_u) for val in u]
            sum_exp_u = sum(exp_u)
            p_most = [val / sum_exp_u for val in exp_u]

            rem = [k for k in range(4) if k != m_idx]
            neg_u = [-u[k] for k in rem]
            max_neg = max(neg_u)
            exp_neg = [math.exp(val - max_neg) for val in neg_u]
            sum_exp_neg = sum(exp_neg)
            p_least = [val / sum_exp_neg for val in exp_neg]

            vm = vecs[m_idx]
            vl = vecs[l_idx]
            for i in range(4):
                exp_v_most = (
                    p_most[0] * vecs[0][i]
                    + p_most[1] * vecs[1][i]
                    + p_most[2] * vecs[2][i]
                    + p_most[3] * vecs[3][i]
                )
                exp_v_least = (
                    p_least[0] * vecs[rem[0]][i]
                    + p_least[1] * vecs[rem[1]][i]
                    + p_least[2] * vecs[rem[2]][i]
                )
                grad[i] += (vm[i] - exp_v_most) + (-vl[i] + exp_v_least)

        step_norm = 0.0
        for i in range(4):
            delta = lr * grad[i]
            theta[i] += delta
            step_norm += delta * delta

        mean_t = sum(theta) / 4.0
        for i in range(4):
            theta[i] -= mean_t

        if step_norm < 1e-10:
            break

    total_ll = 0.0
    for vecs, m_idx, l_idx in compiled:
        u = [
            vecs[k][0] * theta[0]
            + vecs[k][1] * theta[1]
            + vecs[k][2] * theta[2]
            + vecs[k][3] * theta[3]
            for k in range(4)
        ]
        max_u = max(u)
        log_denom_m = max_u + math.log(sum(math.exp(val - max_u) for val in u))
        ll_m = u[m_idx] - log_denom_m

        rem = [k for k in range(4) if k != m_idx]
        neg_u = [-u[k] for k in rem]
        max_neg = max(neg_u)
        log_denom_l = max_neg + math.log(sum(math.exp(val - max_neg) for val in neg_u))
        ll_l = -u[l_idx] - log_denom_l

        total_ll += ll_m + ll_l

    avg_ll = total_ll / max(1, len(compiled))
    pseudo_r2 = max(0.0, min(1.0, 1.0 - (avg_ll / -LOG_12)))
    return theta, pseudo_r2


class ThurstonianMLEScorer(BaseScorer):
    def __init__(self, config_path: str | Path = "data/scoring_config.json") -> None:
        self.config_path = Path(config_path)
        self.config: dict[str, Any] = {}
        if self.config_path.exists():
            self.config = json.loads(self.config_path.read_text(encoding="utf-8"))
        self.version = str(self.config.get("thurstonian_version", "thurstonian_mle_v3"))

    def score(
        self,
        response_vector: ResponseVector,
        questions: list[Question] | None = None,
    ) -> ScoreResult:
        diag = compute_stage1_and_diagnostics(response_vector, questions)
        l2 = float(self.config.get("mle_l2_penalty", 0.08))
        theta, pseudo_r2 = fit_plackett_luce_theta(response_vector, questions, l2_penalty=l2)

        default_cuts = [-1.45, -1.00, -0.58, -0.20, 0.20, 0.58, 1.00, 1.38, 1.82]
        per_mode_cuts: dict[str, list[float]] = self.config.get("thurstonian_cutoffs", {})

        scaled: dict[str, int] = {}
        theta_map: dict[str, float] = {}
        for i, mode in enumerate(ACTION_MODES):
            cuts = per_mode_cuts.get(mode, default_cuts)
            scaled[mode] = map_value_to_scale(theta[i], cuts)
            theta_map[mode] = round(theta[i], 3)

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
            "latent_scores": theta_map,
            "score_metric_label": "Latent θ",
            "person_fit_r2": round(pseudo_r2, 3),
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
