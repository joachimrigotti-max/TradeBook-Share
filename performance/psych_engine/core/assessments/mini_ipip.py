from __future__ import annotations

import json
import math
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from core.models import ScoreResult

OCEAN_TRAITS: tuple[str, ...] = ("O", "C", "E", "A", "N")

TRAIT_NAMES: dict[str, str] = {
    "O": "Openness / Intellect",
    "C": "Conscientiousness",
    "E": "Extraversion",
    "A": "Agreeableness",
    "N": "Neuroticism",
}

TRAIT_COLORS: dict[str, str] = {
    "O": "#7c3aed",
    "C": "#2563eb",
    "E": "#0891b2",
    "A": "#16a34a",
    "N": "#dc2626",
}

# Published Mini-IPIP adult item-mean norms: Donnellan et al. (2006), Study 1 (N = 2,663)
MINI_IPIP_NORMS: dict[str, tuple[float, float]] = {
    "O": (3.70, 0.73),
    "C": (3.42, 0.78),
    "E": (3.28, 0.90),
    "A": (4.01, 0.69),
    "N": (2.54, 0.80),
}


@dataclass(frozen=True)
class MiniIPIPQuestion:
    id: int
    text: str
    trait: str
    reverse: bool


def load_mini_ipip_questions(
    path: str | Path = "data/mini_ipip_questions.json",
) -> tuple[list[MiniIPIPQuestion], list[str]]:
    raw = json.loads(Path(path).read_text(encoding="utf-8"))
    labels = list(raw["scale_labels"])
    qs = [
        MiniIPIPQuestion(
            id=int(item["id"]),
            text=str(item["text"]),
            trait=str(item["trait"]),
            reverse=bool(item["reverse"]),
        )
        for item in raw["questions"]
    ]
    if len(qs) != 20:
        raise ValueError(f"Expected 20 Mini-IPIP items, found {len(qs)}.")
    return qs, labels


def _max_consecutive_run(seq: list[int]) -> int:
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


def compute_normed_percentile(trait: str, item_mean: float) -> tuple[float, float]:
    """Return (z_score, population_percentile_1_to_99) using Donnellan et al. (2006) norms."""
    mu, sd = MINI_IPIP_NORMS[trait]
    z = (item_mean - mu) / sd
    pct = 50.0 * (1.0 + math.erf(z / math.sqrt(2.0)))
    pct = max(1.0, min(99.0, pct))
    return round(z, 2), round(pct, 1)


def classify_normed_band(percentile: float) -> str:
    if percentile < 30.0:
        return "Low"
    if percentile <= 70.0:
        return "Moderate"
    return "High"


def ensure_normed_mini_ipip(scored: dict[str, Any]) -> dict[str, Any]:
    """
    Guarantee that both newly scored and legacy v6/v7 saved Mini-IPIP runs carry
    true population-normed percentiles, z-scores, and normative bands.
    """
    out = dict(scored)
    scores = out.get("scores", {})
    means = {t: round(float(scores[t]) / 4.0, 2) for t in OCEAN_TRAITS}
    z_scores: dict[str, float] = {}
    norm_pcts: dict[str, float] = {}
    bands: dict[str, str] = {}

    for t in OCEAN_TRAITS:
        z, pct = compute_normed_percentile(t, means[t])
        z_scores[t] = z
        norm_pcts[t] = pct
        bands[t] = classify_normed_band(pct)

    out["means"] = means
    out["z_scores"] = z_scores
    out["norm_pcts"] = norm_pcts
    out["pcts"] = norm_pcts
    out["bands"] = bands
    out["norm_source"] = "Donnellan et al. (2006) Study 1 (N=2,663)"
    return out


def score_mini_ipip(
    answers: list[dict[str, Any]],
    questions: list[MiniIPIPQuestion],
) -> dict[str, Any]:
    q_map = {q.id: q for q in questions}
    ordered = sorted(answers, key=lambda a: int(a["question_id"]))
    if len(ordered) != len(questions):
        raise ValueError(f"Expected {len(questions)} answers, got {len(ordered)}.")

    sums: dict[str, int] = {t: 0 for t in OCEAN_TRAITS}
    raw_vals: list[int] = []
    timings: list[int] = []
    item_audit: list[dict[str, Any]] = []

    for ans in ordered:
        qid = int(ans["question_id"])
        val = int(ans["value"])
        if val < 1 or val > 5:
            raise ValueError(f"Question {qid} value must be 1-5, got {val}.")
        q = q_map[qid]
        scored = (6 - val) if q.reverse else val
        sums[q.trait] += scored
        raw_vals.append(val)
        dur = ans.get("duration_ms")
        if isinstance(dur, (int, float)):
            timings.append(int(dur))
        item_audit.append(
            {
                "question_id": qid,
                "trait": q.trait,
                "reverse": q.reverse,
                "raw": val,
                "scored": scored,
            }
        )

    max_ls = _max_consecutive_run(raw_vals)
    total_ms = sum(timings) if len(timings) == len(ordered) else None
    mean_s = round((total_ms / len(ordered)) / 1000.0, 2) if total_ms is not None else None
    fast_count = sum(1 for t in timings if t < 1000)

    reasons: list[str] = []
    if mean_s is not None and (mean_s < 1.5 or fast_count >= math.ceil(0.40 * len(ordered))):
        reasons.append(f"Rushed ({mean_s}s/item avg)")
    if max_ls >= 10:
        reasons.append(f"Straight-lining (streak={max_ls})")

    is_careless = bool(reasons)
    validity_status = "Valid" if not is_careless else "Flagged: " + "; ".join(reasons)

    payload: dict[str, Any] = {
        "instrument_key": "mini_ipip",
        "scorer_version": "mini_ipip_normed_v2",
        "scores": sums,
        "metadata": {
            "is_careless": is_careless,
            "validity_status": validity_status,
            "total_duration_ms": total_ms,
            "mean_item_s": mean_s,
            "max_longstring": max_ls,
            "item_audit": item_audit,
        },
    }
    return ensure_normed_mini_ipip(payload)


TRAIT_INTERPRETATIONS: dict[tuple[str, str], dict[str, str]] = {
    ("O", "High"): {
        "headline": "High intellectual curiosity, abstract thinking, and appetite for novel ideas.",
        "summary": "You naturally enjoy exploring unconventional theories, questioning standard assumptions, and synthesizing abstract patterns.",
        "watchout": "Novelty-seeking can pull you into constant tinkering or abandoning proven routines too early.",
    },
    ("O", "Moderate"): {
        "headline": "Balanced blend of practical realism and selective curiosity.",
        "summary": "You remain open to fresh concepts when they show clear utility while staying grounded in concrete reality.",
        "watchout": "Verify whether a new idea actually solves a real bottleneck before investing time in it.",
    },
    ("O", "Low"): {
        "headline": "Practical, concrete, and focused on proven, tangible methods.",
        "summary": "You favor direct facts, familiar frameworks, and straightforward execution over abstract speculation.",
        "watchout": "Watch for reluctance to adapt when your environment genuinely changes.",
    },
    ("C", "High"): {
        "headline": "Disciplined, organized, and consistently follows through on commitments.",
        "summary": "You naturally build order, respect rules and checklists, and keep execution clean even during repetitive stretches.",
        "watchout": "High standards can tip into perfectionism or frustration when others operate loosely.",
    },
    ("C", "Moderate"): {
        "headline": "Dependable structure with enough flexibility to pivot under pressure.",
        "summary": "You maintain solid follow-through on core priorities without getting bogged down in rigid micro-organization.",
        "watchout": "Externalize your highest-stakes rules into visible checklists so fatigue does not erode consistency.",
    },
    ("C", "Low"): {
        "headline": "Spontaneous, flexible, and resistant to rigid routine or administrative clutter.",
        "summary": "You thrive in fluid environments where rapid adaptation matters more than strict procedural compliance.",
        "watchout": "Relying purely on willpower for routine habits fails quickly—use automated constraints and minimal friction workflows.",
    },
    ("E", "High"): {
        "headline": "Energetic, assertive, and drawn to stimulation, momentum, and interaction.",
        "summary": "You gain fuel from active engagement, fast-paced environments, and vocalizing ideas with others.",
        "watchout": "Quiet or slow periods can trigger restlessness and unnecessary activity just to relieve boredom.",
    },
    ("E", "Moderate"): {
        "headline": "Adaptable social energy—comfortable collaborating or working independently.",
        "summary": "You can step forward assertively when needed and withdraw into deep solitary focus without draining rapidly.",
        "watchout": "Protect dedicated solo recovery blocks after extended high-stimulation sessions.",
    },
    ("E", "Low"): {
        "headline": "Reserved, self-contained, and energized by quiet, independent focus.",
        "summary": "You prefer processing internally, working deeply without noise, and avoiding unnecessary social drama.",
        "watchout": "Make sure you still seek external objective feedback so blind spots do not go unchallenged.",
    },
    ("A", "High"): {
        "headline": "Empathetic, cooperative, and attuned to interpersonal harmony.",
        "summary": "You instinctively read others' emotions, build trust quickly, and prefer collaborative solutions over friction.",
        "watchout": "High agreeableness can make it harder to hold an unpopular contrarian stance or enforce firm boundaries.",
    },
    ("A", "Moderate"): {
        "headline": "Balances diplomacy with objective, independent judgment.",
        "summary": "You cooperate smoothly when goals align while staying willing to push back firmly when standards or facts require it.",
        "watchout": "Stay intentional about separating interpersonal warmth from cold analytical decisions.",
    },
    ("A", "Low"): {
        "headline": "Direct, skeptical, and comfortable standing apart from consensus.",
        "summary": "You prioritize objective truth and personal conviction over social approval, making independent stances easy to hold.",
        "watchout": "Bluntness or skepticism can create unnecessary friction when team alignment actually matters.",
    },
    ("N", "High"): {
        "headline": "Heightened emotional reactivity and strong sensitivity to stress or setbacks.",
        "summary": "You detect threats and downside quickly, experiencing sharper emotional spikes during uncertainty or negative outcomes.",
        "watchout": "Avoid making major decisions immediately after a setback—install mandatory cooldown windows to let emotion settle.",
    },
    ("N", "Moderate"): {
        "headline": "Normal emotional range—generally steady, with noticeable stress under sustained pressure.",
        "summary": "You handle everyday friction calmly while still feeling clear urgency during high-stakes swings.",
        "watchout": "Track your early physical or mental tension cues so mild stress does not quietly compound.",
    },
    ("N", "Low"): {
        "headline": "Calm, emotionally steady, and resilient under pressure or setbacks.",
        "summary": "You rarely get rattled by short-term swings, keeping a level head when situations turn volatile.",
        "watchout": "Low anxiety can occasionally mask genuine risk—rely on objective risk limits rather than gut calm alone.",
    },
}


def build_mini_ipip_interpretation(
    scored: dict[str, Any],
    kolbe_result: ScoreResult | None = None,
) -> dict[str, Any]:
    normed = ensure_normed_mini_ipip(scored)
    scores = normed["scores"]
    bands = normed["bands"]

    cards: list[dict[str, Any]] = []
    for t in OCEAN_TRAITS:
        band = bands[t]
        info = TRAIT_INTERPRETATIONS[(t, band)]
        cards.append(
            {
                "trait": t,
                "name": TRAIT_NAMES[t],
                "score": scores[t],
                "mean": normed["means"][t],
                "z_score": normed["z_scores"][t],
                "pct": normed["norm_pcts"][t],
                "band": band,
                "headline": info["headline"],
                "summary": info["summary"],
                "watchout": info["watchout"],
            }
        )

    interactions: list[str] = []
    if kolbe_result is not None:
        ff, ft, qs, im = kolbe_result.ff, kolbe_result.ft, kolbe_result.qs, kolbe_result.im

        if qs >= 7 and bands["N"] == "High":
            interactions.append(
                f"High Quick Start ({qs}) + High Neuroticism ({normed['norm_pcts']['N']:.0f}th pct): Fast instinctive action combined with elevated emotional reactivity creates rapid impulse risk after setbacks. Use hard cooldown timers before acting under stress."
            )
        if ff >= 7 and bands["N"] == "High":
            interactions.append(
                f"High Fact Finder ({ff}) + High Neuroticism ({normed['norm_pcts']['N']:.0f}th pct): Analytical drive can spiral into hesitation or over-checking when anxious. Define exact binary decision criteria in advance."
            )
        if ft >= 7 and bands["O"] == "High":
            interactions.append(
                f"High Follow Thru ({ft}) + High Openness ({normed['norm_pcts']['O']:.0f}th pct): Your need for clean repeatable systems competes with curiosity for new methods. Restrict experimentation to scheduled review blocks so core routines stay intact."
            )
        if ft <= 3 and bands["C"] == "Low":
            interactions.append(
                f"CounterAct Follow Thru ({ft}) + Low Conscientiousness ({normed['norm_pcts']['C']:.0f}th pct): Heavy multi-step checklists and long logs will create immediate friction. Use minimal-click tracking and automated guardrails."
            )
        if qs >= 7 and bands["C"] == "High":
            interactions.append(
                f"High Quick Start ({qs}) + High Conscientiousness ({normed['norm_pcts']['C']:.0f}th pct): Strong executive balance—you can initiate rapidly under uncertainty while maintaining disciplined follow-through."
            )
        if ff >= 7 and bands["A"] == "Low":
            interactions.append(
                f"High Fact Finder ({ff}) + Low Agreeableness ({normed['norm_pcts']['A']:.0f}th pct): Independent, evidence-driven conviction—you naturally resist crowd pressure when the data contradicts consensus."
            )
        if im >= 7 and bands["O"] == "Low":
            interactions.append(
                f"High Implementor ({im}) + Low Openness ({normed['norm_pcts']['O']:.0f}th pct): Strongly grounded in concrete, proven execution—you trust tangible demonstrations over abstract theory."
            )
        if not interactions:
            interactions.append(
                f"Balanced Cross-Layer Profile (Kolbe MO {kolbe_result.mo_string} / {kolbe_result.natural_advantage}): No extreme conative-affective collision flags detected. Your population-normed Big 5 traits align smoothly with your natural Action Mode wiring."
            )

    return {
        "cards": cards,
        "kolbe_mo": kolbe_result.mo_string if kolbe_result is not None else None,
        "kolbe_advantage": kolbe_result.natural_advantage if kolbe_result is not None else None,
        "interactions": interactions,
    }
