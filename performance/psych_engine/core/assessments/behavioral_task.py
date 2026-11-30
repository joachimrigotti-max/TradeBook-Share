from __future__ import annotations

import json
import math
import statistics
from dataclasses import dataclass
from pathlib import Path
from typing import Any


@dataclass(frozen=True)
class BehavioralTrial:
    id: int
    frame: str  # "gain", "loss", "mixed"
    section: str
    scenario: str
    options: dict[str, dict[str, Any]]  # "A" and "B"
    ev_optimal_role: str
    gain_loss_ratio: float | None = None


def load_behavioral_trials(
    path: str | Path = "data/behavioral_task_trials.json",
) -> list[BehavioralTrial]:
    raw = json.loads(Path(path).read_text(encoding="utf-8"))
    trials = [
        BehavioralTrial(
            id=int(t["id"]),
            frame=str(t["frame"]),
            section=str(t["section"]),
            scenario=str(t["scenario"]),
            options=dict(t["options"]),
            ev_optimal_role=str(t["ev_optimal_role"]),
            gain_loss_ratio=(
                float(t["gain_loss_ratio"]) if t.get("gain_loss_ratio") is not None else None
            ),
        )
        for t in raw["trials"]
    ]
    if len(trials) != 12:
        raise ValueError(f"Expected 12 behavioral trials, found {len(trials)}.")
    return trials


def _max_consecutive_run(seq: list[str]) -> int:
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


LAMBDA_BY_REJECTIONS: dict[int, float] = {
    0: 1.05,
    1: 1.40,
    2: 1.85,
    3: 2.45,
    4: 3.10,
}


def classify_behavioral_profile(
    gain_early_cut_pct: float,
    loss_gamble_pct: float,
    loss_aversion_lambda: float,
    ev_alignment_pct: float,
) -> tuple[str, str]:
    if ev_alignment_pct >= 75.0 and loss_gamble_pct <= 25.0:
        return (
            "EV-Aligned Executor",
            "You consistently favor positive Expected Value across both gains and losses, cutting losers cleanly and letting valid winners run.",
        )
    if gain_early_cut_pct >= 50.0 and loss_gamble_pct >= 50.0:
        return (
            "Classic Disposition Bias",
            "Strong Prospect Theory asymmetry detected: you lock in small gains early while gambling on losing positions in hopes of getting back to breakeven.",
        )
    if loss_gamble_pct >= 50.0 and gain_early_cut_pct < 50.0:
        return (
            "Risk-Seeking / Stop-Widening Bias",
            "You let winners run comfortably, but you strongly resist realizing losses—creating severe tail-risk exposure when trades go against you.",
        )
    if gain_early_cut_pct >= 50.0 and loss_aversion_lambda >= 2.2:
        return (
            "Hyper-Cautious / Execution Freezing",
            "Elevated loss aversion causes you to pass up strong positive-expectancy entries and snatch modest profits before targets are reached.",
        )
    return (
        "Mixed / Situational Risk Behavior",
        "Your choices show mild situational bias rather than a single extreme distortion. Focus on pre-committing bracket targets and stops before entry.",
    )


def score_behavioral_task(
    answers: list[dict[str, Any]],
    trials: list[BehavioralTrial],
) -> dict[str, Any]:
    """
    Score the 12-trial Loss Aversion & Disposition Micro-Task.
    Each answer: {"trial_id": int (or "question_id": int), "choice": "A"|"B", "duration_ms": int|None}
    """
    t_map = {t.id: t for t in trials}
    normalized: list[dict[str, Any]] = []
    for a in answers:
        tid = int(a.get("trial_id", a.get("question_id")))
        ch = str(a["choice"]).strip().upper()
        if ch not in ("A", "B"):
            raise ValueError(f"Trial {tid} choice must be A or B, got {ch}.")
        normalized.append({"trial_id": tid, "choice": ch, "duration_ms": a.get("duration_ms")})

    ordered = sorted(normalized, key=lambda x: x["trial_id"])
    if len(ordered) != len(trials):
        raise ValueError(f"Expected {len(trials)} trial responses, got {len(ordered)}.")

    gain_total = gain_safe = 0
    loss_total = loss_gamble = 0
    mixed_decisions: list[tuple[float, str]] = []
    ev_hits = 0

    raw_letters: list[str] = []
    timings: list[int] = []
    trial_audit: list[dict[str, Any]] = []

    for ans in ordered:
        t = t_map[ans["trial_id"]]
        ch = ans["choice"]
        role = str(t.options[ch]["role"])
        is_ev_opt = role == t.ev_optimal_role
        if is_ev_opt:
            ev_hits += 1

        if t.frame == "gain":
            gain_total += 1
            if role == "safe":
                gain_safe += 1
        elif t.frame == "loss":
            loss_total += 1
            if role == "gamble":
                loss_gamble += 1
        elif t.frame == "mixed":
            mixed_decisions.append((t.gain_loss_ratio or 1.0, role))

        raw_letters.append(ch)
        dur = ans.get("duration_ms")
        if isinstance(dur, (int, float)):
            timings.append(int(dur))

        trial_audit.append(
            {
                "trial_id": t.id,
                "frame": t.frame,
                "choice": ch,
                "role": role,
                "ev_optimal": is_ev_opt,
            }
        )

    gain_early_cut_pct = round(100.0 * gain_safe / max(1, gain_total), 1)
    loss_gamble_pct = round(100.0 * loss_gamble / max(1, loss_total), 1)
    disposition_index = round((gain_early_cut_pct + loss_gamble_pct) / 2.0, 1)
    ev_alignment_pct = round(100.0 * ev_hits / len(trials), 1)

    mixed_decisions.sort(key=lambda x: x[0])
    n_rejected = sum(1 for _, r in mixed_decisions if r == "reject")
    loss_aversion_lambda = LAMBDA_BY_REJECTIONS.get(n_rejected, 1.85)

    # Monotonic consistency: once trader accepts a ratio, they should not reject a higher ratio
    seen_accept = False
    monotonic_consistent = True
    for _, role in mixed_decisions:
        if role == "accept":
            seen_accept = True
        elif seen_accept and role == "reject":
            monotonic_consistent = False

    profile_name, profile_summary = classify_behavioral_profile(
        gain_early_cut_pct, loss_gamble_pct, loss_aversion_lambda, ev_alignment_pct
    )

    # IER checks (rushed < 1.2s/trial or >= 8 identical A/B button clicks given alternating layout)
    max_ls = _max_consecutive_run(raw_letters)
    total_ms = sum(timings) if len(timings) == len(ordered) else None
    mean_s = round((total_ms / len(ordered)) / 1000.0, 2) if total_ms is not None else None
    median_ms = int(statistics.median(timings)) if timings else None
    fast_count = sum(1 for ms in timings if ms < 900)

    reasons: list[str] = []
    if mean_s is not None and (mean_s < 1.2 or fast_count >= math.ceil(0.50 * len(ordered))):
        reasons.append(f"Rushed ({mean_s}s/trial avg)")
    if max_ls >= 8:
        reasons.append(f"Button straight-lining (streak={max_ls})")

    is_careless = bool(reasons)
    validity_status = "Valid" if not is_careless else "Flagged: " + "; ".join(reasons)

    return {
        "instrument_key": "behavioral_task",
        "scorer_version": "behavioral_task_v1",
        "scores": {
            "disposition_index": disposition_index,
            "gain_early_cut_pct": gain_early_cut_pct,
            "loss_gamble_pct": loss_gamble_pct,
            "ev_alignment_pct": ev_alignment_pct,
            "loss_aversion_lambda": loss_aversion_lambda,
        },
        "profile_name": profile_name,
        "profile_summary": profile_summary,
        "bands": {
            "disposition": "High" if disposition_index >= 60.0 else ("Moderate" if disposition_index >= 35.0 else "Low"),
            "loss_aversion": "High" if loss_aversion_lambda >= 2.2 else ("Moderate" if loss_aversion_lambda >= 1.5 else "Low"),
            "ev_alignment": "Strong" if ev_alignment_pct >= 75.0 else ("Moderate" if ev_alignment_pct >= 50.0 else "Weak"),
        },
        "metadata": {
            "is_careless": is_careless,
            "validity_status": validity_status,
            "total_duration_ms": total_ms,
            "mean_item_s": mean_s,
            "median_trial_ms": median_ms,
            "max_longstring": max_ls,
            "monotonic_consistent": monotonic_consistent,
            "mixed_rejections": n_rejected,
            "trial_audit": trial_audit,
        },
    }


def build_behavioral_interpretation(scored: dict[str, Any]) -> dict[str, Any]:
    sc = scored["scores"]
    guardrails: list[str] = []

    if sc["loss_gamble_pct"] >= 50.0:
        guardrails.append(
            f"Hard Server-Side Stop Mandate: You gambled to avoid realizing a loss on {sc['loss_gamble_pct']:.0f}% of losing trials. Never trade with mental stops; lock hard broker-side OCO stops that cannot be widened."
        )
    if sc["gain_early_cut_pct"] >= 50.0:
        guardrails.append(
            f"Set-and-Forget Bracket Targets: You cut positive-EV winners early on {sc['gain_early_cut_pct']:.0f}% of winning trials. Hide open P&L dollar displays and use automated scale-out targets at structural levels."
        )
    if sc["loss_aversion_lambda"] >= 2.2:
        guardrails.append(
            f"Sizing Down to Neutralize Loss Fear (lambda={sc['loss_aversion_lambda']:.2f}): Elevated loss aversion causes hesitation on valid 1.5R–2R setups. Reduce unit size by 30–50% until taking +EV triggers feels mechanical."
        )
    if sc["loss_aversion_lambda"] <= 1.15 and sc["loss_gamble_pct"] >= 50.0:
        guardrails.append(
            f"Downside Protection Cap (lambda={sc['loss_aversion_lambda']:.2f}): Low sensitivity to loss combined with loss-frame gambling increases drawdown blowup risk. Enforce a strict hard daily max-loss auto-lockout."
        )
    if not guardrails:
        guardrails.append(
            "Strong Objective Discipline: Your simulated choices align well with Expected Value. Keep tracking live sessions in the A/B/C Tracker to verify real-money execution matches this baseline."
        )

    return {
        "profile_name": scored["profile_name"],
        "profile_summary": scored["profile_summary"],
        "guardrails": guardrails,
    }
