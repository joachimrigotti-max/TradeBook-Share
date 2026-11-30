from __future__ import annotations

import json
import math
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from core.assessments.mini_ipip import ensure_normed_mini_ipip
from core.models import ScoreResult

RISK_SUBSCALES: tuple[str, ...] = ("NU", "PU", "LPM", "LPS", "SS", "GR", "IR", "RP")

SUBSCALE_NAMES: dict[str, str] = {
    "NU": "Negative Urgency",
    "PU": "Positive Urgency",
    "LPM": "Lack of Premeditation",
    "LPS": "Lack of Perseverance",
    "SS": "Sensation Seeking",
    "GR": "Gambling Risk Propensity",
    "IR": "Investing Risk Propensity",
    "RP": "Tail-Risk Perception",
}

SUBSCALE_COLORS: dict[str, str] = {
    "NU": "#dc2626",
    "PU": "#ea580c",
    "LPM": "#d97706",
    "LPS": "#ca8a04",
    "SS": "#9333ea",
    "GR": "#be123c",
    "IR": "#2563eb",
    "RP": "#0f766e",
}


@dataclass(frozen=True)
class RiskImpulsivityQuestion:
    id: int
    section: str
    stem: str
    scale_labels: list[str]
    subscale: str
    reverse: bool
    text: str


def load_risk_impulsivity_questions(
    path: str | Path = "data/risk_impulsivity_questions.json",
) -> list[RiskImpulsivityQuestion]:
    raw = json.loads(Path(path).read_text(encoding="utf-8"))
    scale_sets: dict[str, list[str]] = raw["scale_sets"]
    qs = [
        RiskImpulsivityQuestion(
            id=int(item["id"]),
            section=str(item["section"]),
            stem=str(item["stem"]),
            scale_labels=list(scale_sets[item["scale"]]),
            subscale=str(item["subscale"]),
            reverse=bool(item["reverse"]),
            text=str(item["text"]),
        )
        for item in raw["questions"]
    ]
    if len(qs) != 32:
        raise ValueError(f"Expected 32 Risk & Impulsivity items, found {len(qs)}.")
    return qs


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


def classify_subscale_band(score_sum: int) -> str:
    if score_sum <= 10:
        return "Low"
    if score_sum <= 13:
        return "Moderate"
    return "High"


def score_risk_impulsivity(
    answers: list[dict[str, Any]],
    questions: list[RiskImpulsivityQuestion],
) -> dict[str, Any]:
    q_map = {q.id: q for q in questions}
    ordered = sorted(answers, key=lambda a: int(a["question_id"]))
    if len(ordered) != len(questions):
        raise ValueError(f"Expected {len(questions)} answers, got {len(ordered)}.")

    sums: dict[str, int] = {s: 0 for s in RISK_SUBSCALES}
    raw_vals: list[int] = []
    timings: list[int] = []

    for ans in ordered:
        qid = int(ans["question_id"])
        val = int(ans["value"])
        if val < 1 or val > 5:
            raise ValueError(f"Question {qid} value must be 1-5, got {val}.")
        q = q_map[qid]
        scored = (6 - val) if q.reverse else val
        sums[q.subscale] += scored
        raw_vals.append(val)
        dur = ans.get("duration_ms")
        if isinstance(dur, (int, float)):
            timings.append(int(dur))

    means = {s: round(sums[s] / 4.0, 2) for s in RISK_SUBSCALES}
    pcts = {s: round(((sums[s] - 4.0) / 16.0) * 100.0, 1) for s in RISK_SUBSCALES}
    bands = {s: classify_subscale_band(sums[s]) for s in RISK_SUBSCALES}

    # Derived trading risk diagnostics
    gambling_investing_gap = sums["GR"] - sums["IR"]
    tail_risk_blindspot = sums["GR"] >= 13 and sums["RP"] <= 12
    overall_impulsivity_avg = round(
        sum(sums[s] for s in ("NU", "PU", "LPM", "LPS", "SS")) / 5.0, 2
    )

    # IER screening (speed < 1.5s/item or >= 12 consecutive identical ratings across 32 items)
    max_ls = _max_consecutive_run(raw_vals)
    total_ms = sum(timings) if len(timings) == len(ordered) else None
    mean_s = round((total_ms / len(ordered)) / 1000.0, 2) if total_ms is not None else None
    fast_count = sum(1 for t in timings if t < 1000)

    reasons: list[str] = []
    if mean_s is not None and (mean_s < 1.5 or fast_count >= math.ceil(0.40 * len(ordered))):
        reasons.append(f"Rushed ({mean_s}s/item avg)")
    if max_ls >= 12:
        reasons.append(f"Straight-lining (streak={max_ls})")

    is_careless = bool(reasons)
    validity_status = "Valid" if not is_careless else "Flagged: " + "; ".join(reasons)

    return {
        "instrument_key": "risk_impulsivity",
        "scorer_version": "risk_impulsivity_v1",
        "scores": sums,
        "means": means,
        "pcts": pcts,
        "bands": bands,
        "derived": {
            "overall_impulsivity_avg": overall_impulsivity_avg,
            "gambling_investing_gap": gambling_investing_gap,
            "tail_risk_blindspot": tail_risk_blindspot,
        },
        "metadata": {
            "is_careless": is_careless,
            "validity_status": validity_status,
            "total_duration_ms": total_ms,
            "mean_item_s": mean_s,
            "max_longstring": max_ls,
        },
    }


SUBSCALE_GUIDANCE: dict[str, dict[str, dict[str, str]]] = {
    "NU": {
        "High": {
            "headline": "High revenge-trading vulnerability immediately after a loss or frustration.",
            "guardrail": "Enforce an automatic 15-minute lockout after any full stop-out and a hard broker-side daily max loss.",
        },
        "Moderate": {
            "headline": "Generally composed, but sharp consecutive losses can trigger impatient entries.",
            "guardrail": "Step away from the screen for 5 minutes after two consecutive red trades before taking a third.",
        },
        "Low": {
            "headline": "Strong emotional braking after losses—rarely acts rashly out of frustration.",
            "guardrail": "Maintain your existing post-loss review habit; watch instead for apathy or hesitation.",
        },
    },
    "PU": {
        "High": {
            "headline": "High euphoria-oversizing risk—big winning streaks trigger looser limits.",
            "guardrail": "Lock fixed position size per session; ban sizing up mid-day after green streaks or big wins.",
        },
        "Moderate": {
            "headline": "Occasional overconfidence after strong runs can lead to giving back profits.",
            "guardrail": "Set a daily profit-protection trailing stop (e.g., stop trading if you give back 30% of peak daily gains).",
        },
        "Low": {
            "headline": "Steady under wins—euphoria rarely distorts your sizing or setup standards.",
            "guardrail": "Keep size scaling strictly tied to weekly or monthly equity milestones rather than intraday mood.",
        },
    },
    "LPM": {
        "High": {
            "headline": "Acts quickly without verifying downside, stop location, or checklist criteria.",
            "guardrail": "Use bracket/OCO orders exclusively so stop-loss and target attach automatically on every click.",
        },
        "Moderate": {
            "headline": "Plans most entries properly, though fast market spikes can bypass your checklist.",
            "guardrail": "Keep a 3-point binary pre-trade checklist visible directly beside your order-entry dome.",
        },
        "Low": {
            "headline": "Deliberate and methodical—consistently calculates worst-case risk before acting.",
            "guardrail": "Ensure thorough pre-trade checks stay concise so you do not miss fast valid triggers.",
        },
    },
    "LPS": {
        "High": {
            "headline": "Drifts away from slow routines and abandons valid strategies during flat periods.",
            "guardrail": "Commit to a fixed sample size (e.g., 30 logged trades) before altering any playbook parameter.",
        },
        "Moderate": {
            "headline": "Follows through reasonably well, but prolonged chop erodes discipline.",
            "guardrail": "Define strict trading-window cutoffs (e.g., first 2 hours) so you are not sitting through midday chop.",
        },
        "Low": {
            "headline": "High grit and follow-through—sticks cleanly to repeatable processes through boredom.",
            "guardrail": "Pair your persistence with scheduled periodic audits so you don't persist in a genuinely broken edge.",
        },
    },
    "SS": {
        "High": {
            "headline": "Strong craving for volatility, speed, and high-adrenaline market action.",
            "guardrail": "Trade naturally volatile sessions with strict caps rather than forcing trades during dead ranges.",
        },
        "Moderate": {
            "headline": "Appreciates healthy market movement without constantly chasing extreme spikes.",
            "guardrail": "Use alerts at key price levels instead of staring at low-volume ticks waiting for excitement.",
        },
        "Low": {
            "headline": "Prefers calm, structured, lower-noise conditions over adrenaline-heavy volatility.",
            "guardrail": "Avoid chaotic news-spike scalping; favor higher-timeframe structure with clean risk boundaries.",
        },
    },
    "GR": {
        "High": {
            "headline": "Elevated speculative / gambling propensity—drawn to unhedged hunches and high-variance bets.",
            "guardrail": "Eliminate averaging down on losers completely; separate a small 'sandbox' account if needed, never mix with core capital.",
        },
        "Moderate": {
            "headline": "Mostly structured risk-taking with occasional temptation toward speculative flyers.",
            "guardrail": "Require every trade to match a named playbook setup before entry; zero unlogged 'hunch' trades.",
        },
        "Low": {
            "headline": "Low gambling appetite—strongly resists averaging down and unverified punts.",
            "guardrail": "This is a major trading advantage; protect it by keeping clear statistical expectations on every setup.",
        },
    },
    "IR": {
        "High": {
            "headline": "High comfort deploying capital into calculated, positive-expectancy edges with defined risk.",
            "guardrail": "Verify that your conviction is backed by recorded expectancy data rather than subjective optimism.",
        },
        "Moderate": {
            "headline": "Balanced willingness to commit capital when setups meet clear criteria.",
            "guardrail": "Use fixed fractional risk (e.g., 0.5%–1% per trade) to keep execution emotionally neutral.",
        },
        "Low": {
            "headline": "Conservative capital deployment—may hesitate to pull the trigger even on verified A+ setups.",
            "guardrail": "Start with smaller unit size (e.g., micro contracts) until pulling the trigger on valid edges feels automatic.",
        },
    },
    "RP": {
        "High": {
            "headline": "Sharp awareness of tail risk—accurately recognizes the danger of leverage and broken stops.",
            "guardrail": "Strong defensive radar; make sure healthy caution does not harden into freezing on defined-risk entries.",
        },
        "Moderate": {
            "headline": "Realistic general risk perception with minor blind spots during hot streaks.",
            "guardrail": "Review your worst historical drawdown scenarios quarterly to keep tail-risk respect sharp.",
        },
        "Low": {
            "headline": "Tail-Risk Underestimation—rates dangerous behaviors (removing stops, over-leveraging) as low risk.",
            "guardrail": "CRITICAL: Never rely on intuition for sizing. Enforce hard automated risk limits and broker-level stop-losses.",
        },
    },
}


def build_risk_impulsivity_interpretation(
    scored: dict[str, Any],
    kolbe_result: ScoreResult | None = None,
    mini_ipip_scored: dict[str, Any] | None = None,
) -> dict[str, Any]:
    scores = scored["scores"]
    bands = scored["bands"]
    derived = scored.get("derived", {})

    cards: list[dict[str, Any]] = []
    for sub in RISK_SUBSCALES:
        band = bands[sub]
        g = SUBSCALE_GUIDANCE[sub][band]
        cards.append(
            {
                "subscale": sub,
                "name": SUBSCALE_NAMES[sub],
                "score": scores[sub],
                "mean": scored["means"][sub],
                "pct": scored["pcts"][sub],
                "band": band,
                "headline": g["headline"],
                "guardrail": g["guardrail"],
            }
        )

    alerts: list[str] = []
    if derived.get("tail_risk_blindspot"):
        alerts.append(
            f"Tail-Risk Blindspot Detected: Elevated Gambling Risk ({scores['GR']}/20) paired with low Risk Perception ({scores['RP']}/20). You risk oversizing because dangerous actions feel safer than they really are."
        )
    if derived.get("gambling_investing_gap", 0) >= 3:
        alerts.append(
            f"Speculative Tilt ({scores['GR']}/20 Gambling vs. {scores['IR']}/20 Investing): Appetite for unverified high-variance bets currently exceeds disciplined edge deployment."
        )

    ipip_normed = ensure_normed_mini_ipip(mini_ipip_scored) if mini_ipip_scored else None
    ipip_bands = ipip_normed["bands"] if ipip_normed else {}

    if kolbe_result is not None:
        if kolbe_result.qs >= 7 and bands["NU"] == "High":
            alerts.append(
                f"Kolbe x Impulsivity Collision: High Quick Start ({kolbe_result.qs}) + High Negative Urgency ({scores['NU']}/20) produces High-Velocity Revenge Risk. Mandatory post-loss cooldowns are essential."
            )
        if kolbe_result.qs >= 7 and bands["PU"] == "High":
            alerts.append(
                f"Kolbe x Impulsivity Collision: High Quick Start ({kolbe_result.qs}) + High Positive Urgency ({scores['PU']}/20) creates rapid euphoria oversizing after green mornings."
            )
        if kolbe_result.ft <= 3 and bands["LPS"] == "High":
            alerts.append(
                f"Kolbe x Perseverance Link: CounterAct Follow Thru ({kolbe_result.ft}) + High Lack of Perseverance ({scores['LPS']}/20) signals high strategy-hopping risk during slow stretches."
            )

    if ipip_bands:
        if ipip_bands.get("N") == "High" and bands["NU"] == "High":
            alerts.append(
                f"Big 5 x Impulsivity Collision: High Neuroticism ({ipip_normed['norm_pcts']['N']:.0f}th pct) + High Negative Urgency ({scores['NU']}/20) amplifies emotional drawdown spirals."
            )
        if ipip_bands.get("C") == "Low" and bands["LPM"] == "High":
            alerts.append(
                f"Big 5 x Premeditation Link: Low Conscientiousness ({ipip_normed['norm_pcts']['C']:.0f}th pct) + High Lack of Premeditation ({scores['LPM']}/20) requires hard mechanical order brackets."
            )

    if not alerts:
        alerts.append(
            "No severe cross-layer impulsivity collisions detected. Focus on maintaining hard stop discipline and periodic A/B/C Game reviews."
        )

    return {
        "cards": cards,
        "alerts": alerts,
        "kolbe_mo": kolbe_result.mo_string if kolbe_result is not None else None,
        "has_big5": ipip_normed is not None,
    }
