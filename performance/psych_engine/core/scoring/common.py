from __future__ import annotations

import math
from typing import Any

from core.models import ACTION_MODES, Question, ResponseVector, VALID_OPTIONS

DEFAULT_OPTION_MAP: dict[str, str] = {"A": "FF", "B": "FT", "C": "QS", "D": "IM"}
MODE_IDX: dict[str, int] = {m: i for i, m in enumerate(ACTION_MODES)}


def get_question_effect_vectors(question: Question | None) -> dict[str, tuple[float, float, float, float]]:
    if question is not None:
        custom_effects = question.tags.get("option_effects")
        if isinstance(custom_effects, dict):
            vectors: dict[str, tuple[float, float, float, float]] = {}
            for opt in VALID_OPTIONS:
                eff = custom_effects.get(opt, {})
                vectors[opt] = tuple(float(eff.get(m, 0.0)) for m in ACTION_MODES)
            return vectors

        opt_modes = question.tags.get("option_modes")
        if isinstance(opt_modes, dict):
            return {
                opt: tuple(1.0 if opt_modes.get(opt) == m else 0.0 for m in ACTION_MODES)
                for opt in VALID_OPTIONS
            }

    return {
        opt: tuple(1.0 if DEFAULT_OPTION_MAP[opt] == m else 0.0 for m in ACTION_MODES)
        for opt in VALID_OPTIONS
    }


def pearson_corr(xs: list[float], ys: list[float]) -> float:
    n = len(xs)
    if n < 2:
        return 1.0
    mx = sum(xs) / n
    my = sum(ys) / n
    dx = [x - mx for x in xs]
    dy = [y - my for y in ys]
    var_x = sum(v * v for v in dx)
    var_y = sum(v * v for v in dy)
    if var_x == 0.0 and var_y == 0.0:
        return 1.0
    if var_x == 0.0 or var_y == 0.0:
        return 0.0
    return sum(a * b for a, b in zip(dx, dy)) / math.sqrt(var_x * var_y)


def map_value_to_scale(value: float, cutoffs: list[float]) -> int:
    for idx, threshold in enumerate(cutoffs, start=1):
        if value < threshold:
            return idx
    return 10


def _max_consecutive_run(seq: list[Any]) -> int:
    if not seq:
        return 0
    best = 1
    cur = 1
    for i in range(1, len(seq)):
        if seq[i] == seq[i - 1]:
            cur += 1
            if cur > best:
                best = cur
        else:
            cur = 1
    return best


def compute_careless_responding_metrics(response_vector: ResponseVector) -> dict[str, Any]:
    """
    Screen for Insufficient Effort Responding (IER) using two established psychometric indices:
      1. Response Speed (Huang et al., 2012): < 2.0s average per item, or >= 40% of items < 1.5s.
      2. Longstring Index (Johnson, 2005; Meade & Craig, 2012): >= 6 consecutive identical
         (Most, Least) pairs, or >= 10 consecutive identical Most or Least option letters.
    """
    ordered = sorted(response_vector.responses, key=lambda r: r.question_id)
    n = max(1, len(ordered))

    pairs = [(r.most, r.least) for r in ordered]
    mosts = [r.most for r in ordered]
    leasts = [r.least for r in ordered]

    max_pair = _max_consecutive_run(pairs)
    max_most = _max_consecutive_run(mosts)
    max_least = _max_consecutive_run(leasts)

    timings = [r.duration_ms for r in ordered if r.duration_ms is not None]
    mean_item_s: float | None = None
    fast_item_count = 0
    is_rushed = False

    if len(timings) == len(ordered):
        mean_ms = sum(timings) / n
        mean_item_s = round(mean_ms / 1000.0, 2)
        fast_item_count = sum(1 for t in timings if t < 1500)
        if mean_ms < 2000.0 or fast_item_count >= math.ceil(0.40 * n):
            is_rushed = True

    is_straightlining = max_pair >= 6 or max_most >= 10 or max_least >= 10

    reasons: list[str] = []
    if is_rushed:
        reasons.append(f"Rushed ({mean_item_s}s/item avg)")
    if is_straightlining:
        reasons.append(f"Pattern clicking (pair streak={max_pair}, letter streak={max(max_most, max_least)})")

    is_careless = bool(reasons)
    validity_status = "Valid" if not is_careless else "Flagged: " + "; ".join(reasons)

    return {
        "is_careless": is_careless,
        "validity_status": validity_status,
        "mean_item_s": mean_item_s,
        "fast_item_count": fast_item_count,
        "max_longstring_pair": max_pair,
        "max_longstring_most": max_most,
        "max_longstring_least": max_least,
    }


def compute_stage1_and_diagnostics(
    response_vector: ResponseVector,
    questions: list[Question] | None = None,
) -> dict[str, Any]:
    q_map = {q.id: q for q in questions} if questions else {}

    most_counts = [0, 0, 0, 0]
    least_counts = [0, 0, 0, 0]
    acc_counts = [0, 0, 0, 0]

    net_total = [0.0, 0.0, 0.0, 0.0]
    odd_net = [0.0, 0.0, 0.0, 0.0]
    even_net = [0.0, 0.0, 0.0, 0.0]
    direct_net = [0.0, 0.0, 0.0, 0.0]
    shadow_net = [0.0, 0.0, 0.0, 0.0]

    for resp in response_vector.responses:
        q = q_map.get(resp.question_id)
        vecs = get_question_effect_vectors(q)
        item_type = q.tags.get("item_type", "direct") if q is not None else "direct"

        v_most = vecs[resp.most]
        v_least = vecs[resp.least]

        opt_modes = (
            q.tags.get("option_modes", DEFAULT_OPTION_MAP)
            if q is not None
            else DEFAULT_OPTION_MAP
        )
        most_counts[MODE_IDX[opt_modes[resp.most]]] += 1
        least_counts[MODE_IDX[opt_modes[resp.least]]] += 1
        for opt in VALID_OPTIONS:
            if opt != resp.most and opt != resp.least:
                acc_counts[MODE_IDX[opt_modes[opt]]] += 1

        target_half = odd_net if (resp.question_id % 2 == 1) else even_net
        target_group = direct_net if item_type == "direct" else shadow_net

        for i in range(4):
            delta = v_most[i] - v_least[i]
            net_total[i] += delta
            target_half[i] += delta
            target_group[i] += delta

    split_half_r = pearson_corr(odd_net, even_net)
    direct_shadow_r = pearson_corr(direct_net, shadow_net)
    half_discrepancy = math.sqrt(
        sum((odd_net[i] - even_net[i]) ** 2 for i in range(4)) / 4.0
    )

    ier = compute_careless_responding_metrics(response_vector)

    return {
        "most_counts": {m: most_counts[i] for i, m in enumerate(ACTION_MODES)},
        "least_counts": {m: least_counts[i] for i, m in enumerate(ACTION_MODES)},
        "accommodate_counts": {m: acc_counts[i] for i, m in enumerate(ACTION_MODES)},
        "weighted_net": {m: round(net_total[i], 3) for i, m in enumerate(ACTION_MODES)},
        "split_half_r": round(split_half_r, 3),
        "direct_shadow_r": round(direct_shadow_r, 3),
        "half_discrepancy": round(half_discrepancy, 3),
        **ier,
    }
