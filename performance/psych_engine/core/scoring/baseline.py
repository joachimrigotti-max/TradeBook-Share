from __future__ import annotations

from core.models import ACTION_MODES, Question, ResponseVector, ScoreResult
from core.scoring.base import BaseScorer
from core.scoring.postprocess import build_score_result

DEFAULT_OPTION_MAP: dict[str, str] = {
    "A": "FF",
    "B": "FT",
    "C": "QS",
    "D": "IM",
}


class BaselineScorer(BaseScorer):
    """
    Simple unit-weight (+1 Most / -1 Least) placeholder scorer.
    Replace or subclass this once you train your reverse-engineered thesis model.
    """

    version = "baseline_unit_v1"

    def score(
        self,
        response_vector: ResponseVector,
        questions: list[Question] | None = None,
    ) -> ScoreResult:
        q_map = {q.id: q for q in questions} if questions else {}
        tallies: dict[str, int] = {m: 0 for m in ACTION_MODES}

        for resp in response_vector.responses:
            opt_to_mode = DEFAULT_OPTION_MAP
            if resp.question_id in q_map:
                custom = q_map[resp.question_id].tags.get("option_modes")
                if isinstance(custom, dict):
                    opt_to_mode = custom

            most_mode = opt_to_mode[resp.most]
            least_mode = opt_to_mode[resp.least]
            tallies[most_mode] += 1
            tallies[least_mode] -= 1

        # Scale raw net tallies to 1-10 centered at 5
        n = max(1, len(response_vector.responses))
        scale_span = max(1.0, n * 0.5)
        scaled: dict[str, int] = {}
        for mode in ACTION_MODES:
            raw_val = 5.0 + 5.0 * (tallies[mode] / scale_span)
            scaled[mode] = max(1, min(10, int(round(raw_val))))

        return build_score_result(
            scorer_version=self.version,
            ff=scaled["FF"],
            ft=scaled["FT"],
            qs=scaled["QS"],
            im=scaled["IM"],
            is_transition=False,
            metadata={"raw_tallies": tallies},
        )
