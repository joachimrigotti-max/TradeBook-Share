from __future__ import annotations

import math
from typing import Any

from core.models import ScoreResult

DOMINANCE_RANK: dict[str, int] = {
    "FF": 0,
    "QS": 1,
    "FT": 2,
    "IM": 3,
}

MODE_FULL_NAMES: dict[str, str] = {
    "FF": "Fact Finder",
    "FT": "Follow Thru",
    "QS": "Quick Start",
    "IM": "Implementor",
}

STRENGTH_TABLE: dict[str, tuple[str, str, str]] = {
    "FF": ("Simplify", "Explain", "Specify"),
    "FT": ("Adapt", "Maintain", "Systematize"),
    "QS": ("Stabilize", "Modify", "Innovate"),
    "IM": ("Envision", "Restore", "Demonstrate"),
}

ZONE_NAMES: tuple[str, str, str] = ("CounterAct", "ReAct", "Initiate")


def compute_ergs(ff: int, ft: int, qs: int, im: int) -> dict[str, int]:
    scores = {"FF": ff, "FT": ft, "QS": qs, "IM": im}
    total = sum(scores.values())
    if total <= 0:
        raise ValueError("Sum of MO scores must be positive.")

    exact = {m: (v / total) * 100.0 for m, v in scores.items()}
    floors = {m: int(math.floor(val)) for m, val in exact.items()}
    remainder = 100 - sum(floors.values())

    ranked_modes = sorted(
        scores.keys(),
        key=lambda m: (-(exact[m] - floors[m]), -scores[m], DOMINANCE_RANK[m]),
    )
    for m in ranked_modes[:remainder]:
        floors[m] += 1

    return floors


def get_zone(score: int) -> str:
    if score <= 3:
        return ZONE_NAMES[0]
    if score <= 6:
        return ZONE_NAMES[1]
    return ZONE_NAMES[2]


def get_strengths(ff: int, ft: int, qs: int, im: int) -> dict[str, str]:
    scores = {"FF": ff, "FT": ft, "QS": qs, "IM": im}
    strengths: dict[str, str] = {}
    for mode, val in scores.items():
        idx = 0 if val <= 3 else (1 if val <= 6 else 2)
        strengths[mode] = STRENGTH_TABLE[mode][idx]
    return strengths


def action_arrow_sequence(ff: int, ft: int, qs: int, im: int) -> list[str]:
    scores = {"FF": ff, "FT": ft, "QS": qs, "IM": im}
    return sorted(scores.keys(), key=lambda m: (-scores[m], DOMINANCE_RANK[m]))


def classify_natural_advantage(
    ff: int,
    ft: int,
    qs: int,
    im: int,
    is_transition: bool = False,
) -> str:
    scores = {"FF": ff, "FT": ft, "QS": qs, "IM": im}
    initiators = [m for m, val in scores.items() if val >= 7]

    if not initiators:
        return "Transition" if is_transition else "Mediator"

    ordered = sorted(initiators, key=lambda m: (-scores[m], DOMINANCE_RANK[m]))
    if len(ordered) == 1:
        return ordered[0]
    return f"{ordered[0]}/{ordered[1]}"


def build_score_result(
    scorer_version: str,
    ff: int,
    ft: int,
    qs: int,
    im: int,
    is_transition: bool = False,
    metadata: dict[str, Any] | None = None,
) -> ScoreResult:
    meta = dict(metadata or {})
    meta.setdefault("mo_sum", ff + ft + qs + im)
    meta.setdefault("arrow_sequence", action_arrow_sequence(ff, ft, qs, im))
    meta.setdefault("zones", {m: get_zone(v) for m, v in (("FF", ff), ("FT", ft), ("QS", qs), ("IM", im))})

    return ScoreResult(
        scorer_version=scorer_version,
        ff=ff,
        ft=ft,
        qs=qs,
        im=im,
        ergs=compute_ergs(ff, ft, qs, im),
        strengths=get_strengths(ff, ft, qs, im),
        natural_advantage=classify_natural_advantage(ff, ft, qs, im, is_transition),
        is_transition=is_transition,
        metadata=meta,
    )
