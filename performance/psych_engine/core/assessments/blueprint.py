from __future__ import annotations

from typing import Any

from core.assessments.abc_game import (
    LEAK_CATEGORY_LABELS,
    normalize_abc_item,
    summarize_abc_logs,
)
from core.assessments.mini_ipip import ensure_normed_mini_ipip
from core.models import ScoreResult


def _clamp(val: float, lo: float = 0.0, hi: float = 100.0) -> float:
    return max(lo, min(hi, val))


def _scale_1_10(val: float) -> float:
    return _clamp(((float(val) - 1.0) / 9.0) * 100.0)


def _scale_4_20(val: float) -> float:
    return _clamp(((float(val) - 4.0) / 16.0) * 100.0)


def _scale_lambda_to_hesitation(lam: float) -> float:
    # Map lambda 1.0..3.1 onto 10..95 hesitation intensity
    return _clamp(10.0 + ((float(lam) - 1.0) / 2.1) * 85.0)


def _weighted_index(
    components: list[tuple[float, float, str]],
) -> tuple[float | None, list[str]]:
    if not components:
        return None, []
    total_w = sum(w for _, w, _ in components)
    if total_w <= 0:
        return None, []
    score = _clamp(sum(v * w for v, w, _ in components) / total_w)
    ranked = sorted(components, key=lambda x: x[0] * x[1], reverse=True)
    drivers = [label for _, _, label in ranked[:3]]
    return round(score, 1), drivers


def _risk_band(score: float | None) -> str:
    if score is None:
        return "Insufficient Data"
    if score < 40.0:
        return "Low"
    if score <= 65.0:
        return "Moderate"
    return "Elevated"


def _fit_band(score: float | None) -> str:
    if score is None:
        return "Insufficient Data"
    if score >= 72.0:
        return "Strong Fit"
    if score >= 52.0:
        return "Workable Fit"
    return "High Friction"


def build_unified_blueprint(
    participant_code: str,
    kolbe_result: ScoreResult | None = None,
    mini_ipip_scored: dict[str, Any] | None = None,
    risk_scored: dict[str, Any] | None = None,
    behavioral_scored: dict[str, Any] | None = None,
    abc_logs: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """
    Merge all 5 modules (Kolbe A, Normed Big 5 Mini-IPIP, Trader Risk & Impulsivity,
    Objective Loss Aversion & Disposition Task, and A/B/C Game Daily Logs) into
    a JSON-serializable Unified Trader Blueprint.
    """
    ipip = ensure_normed_mini_ipip(mini_ipip_scored) if mini_ipip_scored else None
    logs = abc_logs or []
    abc_summary = summarize_abc_logs(logs)

    module_status = {
        "kolbe": kolbe_result is not None,
        "mini_ipip": ipip is not None,
        "risk_impulsivity": risk_scored is not None,
        "behavioral_task": behavioral_scored is not None,
        "abc_logs": len(logs) > 0,
    }
    modules_completed = sum(1 for v in module_status.values() if v)

    ipip_pct = ipip["norm_pcts"] if ipip else {}
    ipip_bands = ipip["bands"] if ipip else {}
    r_sc = (risk_scored or {}).get("scores", {})
    r_bands = (risk_scored or {}).get("bands", {})
    r_der = (risk_scored or {}).get("derived", {})
    b_sc = (behavioral_scored or {}).get("scores", {})

    b_mental_pct = 0.0
    if logs:
        b_mental_hits = sum(
            1 for log in logs if len(log.get("checked", {}).get("B", {}).get("mental", [])) > 0
        )
        b_mental_pct = round(100.0 * b_mental_hits / len(logs), 1)

    # ------------------------------------------------------------------
    # 1. Four Composite Trader Risk Indices (0-100)
    # ------------------------------------------------------------------
    tilt_comp: list[tuple[float, float, str]] = []
    hesit_comp: list[tuple[float, float, str]] = []
    drift_comp: list[tuple[float, float, str]] = []
    bored_comp: list[tuple[float, float, str]] = []

    if kolbe_result is not None:
        tilt_comp.append((_scale_1_10(kolbe_result.qs), 0.20, f"Quick Start ({kolbe_result.qs})"))
        hesit_comp.append((_scale_1_10(kolbe_result.ff), 0.25, f"Fact Finder ({kolbe_result.ff})"))
        ft_drift = 100.0 - _scale_1_10(kolbe_result.ft)
        if kolbe_result.ft >= 7 and ipip_bands.get("O") == "High":
            ft_drift = max(ft_drift, 68.0)
            drift_comp.append((ft_drift, 0.22, f"FT ({kolbe_result.ft}) x High Openness Tension"))
        else:
            drift_comp.append((ft_drift, 0.22, f"Follow Thru Flexibility ({kolbe_result.ft})"))
        bored_comp.append((_scale_1_10(kolbe_result.qs), 0.20, f"Quick Start ({kolbe_result.qs})"))

    if ipip is not None:
        tilt_comp.append((float(ipip_pct["N"]), 0.20, f"Neuroticism ({ipip_pct['N']:.0f}th pct)"))
        hesit_comp.append((float(ipip_pct["N"]), 0.20, f"Neuroticism ({ipip_pct['N']:.0f}th pct)"))
        drift_comp.append((float(ipip_pct["O"]), 0.22, f"Openness ({ipip_pct['O']:.0f}th pct)"))
        drift_comp.append((100.0 - float(ipip_pct["C"]), 0.22, f"Low Conscientiousness ({ipip_pct['C']:.0f}th pct)"))
        bored_comp.append((float(ipip_pct["E"]), 0.16, f"Extraversion ({ipip_pct['E']:.0f}th pct)"))

    if risk_scored is not None:
        tilt_comp.append((_scale_4_20(r_sc["NU"]), 0.26, f"Negative Urgency ({r_sc['NU']}/20)"))
        tilt_comp.append((_scale_4_20(r_sc["GR"]), 0.12, f"Gambling Risk ({r_sc['GR']}/20)"))

        hesit_comp.append((_scale_4_20(r_sc["RP"]), 0.15, f"Risk Perception ({r_sc['RP']}/20)"))
        hesit_comp.append((100.0 - _scale_4_20(r_sc["IR"]), 0.10, f"Conservative Investing ({r_sc['IR']}/20)"))

        drift_comp.append((_scale_4_20(r_sc["LPS"]), 0.20, f"Lack of Perseverance ({r_sc['LPS']}/20)"))
        drift_comp.append((_scale_4_20(r_sc["LPM"]), 0.14, f"Lack of Premeditation ({r_sc['LPM']}/20)"))

        bored_comp.append((_scale_4_20(r_sc["SS"]), 0.22, f"Sensation Seeking ({r_sc['SS']}/20)"))
        bored_comp.append((_scale_4_20(r_sc["PU"]), 0.18, f"Positive Urgency ({r_sc['PU']}/20)"))
        bored_comp.append((_scale_4_20(r_sc["GR"]), 0.14, f"Gambling Risk ({r_sc['GR']}/20)"))

    if behavioral_scored is not None:
        tilt_comp.append((float(b_sc["loss_gamble_pct"]), 0.14, f"Objective Loss-Gambling ({b_sc['loss_gamble_pct']:.0f}%)"))
        hesit_comp.append((float(b_sc["gain_early_cut_pct"]), 0.12, f"Early Winner Cuts ({b_sc['gain_early_cut_pct']:.0f}%)"))
        hesit_comp.append((_scale_lambda_to_hesitation(b_sc["loss_aversion_lambda"]), 0.10, f"Loss Aversion (lambda={b_sc['loss_aversion_lambda']:.2f})"))
        bored_comp.append((100.0 - _scale_lambda_to_hesitation(b_sc["loss_aversion_lambda"]), 0.10, f"Low Loss Fear (lambda={b_sc['loss_aversion_lambda']:.2f})"))

    if logs:
        tilt_comp.append((float(abc_summary["c_pct"]), 0.08, f"Live C-Game Rate ({abc_summary['c_pct']:.0f}%)"))
        hesit_comp.append((b_mental_pct, 0.08, f"Live B-Mental Drift ({b_mental_pct:.0f}%)"))

    raw_indices = [
        ("tilt_velocity", "Tilt & Revenge Velocity", tilt_comp),
        ("hesitation_paralysis", "Hesitation & Analysis Paralysis", hesit_comp),
        ("system_drift", "System Drift & Over-Tinkering", drift_comp),
        ("boredom_overtrading", "Boredom & Overtrading Risk", bored_comp),
    ]

    risk_indices: list[dict[str, Any]] = []
    risk_index_map: dict[str, float | None] = {}
    for key, label, comps in raw_indices:
        val, drivers = _weighted_index(comps)
        risk_index_map[key] = val
        risk_indices.append(
            {
                "key": key,
                "name": label,
                "score": val,
                "band": _risk_band(val),
                "drivers": drivers,
            }
        )

    # ------------------------------------------------------------------
    # 2. Trading Style Fit Matrix (0-100%)
    # ------------------------------------------------------------------
    sys_c: list[tuple[float, float, str]] = []
    intraday_c: list[tuple[float, float, str]] = []
    swing_c: list[tuple[float, float, str]] = []
    hybrid_c: list[tuple[float, float, str]] = []

    if kolbe_result is not None:
        sys_c.append((_scale_1_10(kolbe_result.ft), 0.28, f"Follow Thru ({kolbe_result.ft})"))
        intraday_c.append((_scale_1_10(kolbe_result.qs), 0.28, f"Quick Start ({kolbe_result.qs})"))
        swing_c.append((_scale_1_10(kolbe_result.ff), 0.28, f"Fact Finder ({kolbe_result.ff})"))
        vals = [kolbe_result.ff, kolbe_result.ft, kolbe_result.qs, kolbe_result.im]
        balance_score = _clamp(100.0 - (max(vals) - min(vals)) * 8.0, 25.0, 95.0)
        hybrid_c.append((balance_score, 0.24, f"Action Mode Balance (MO {kolbe_result.mo_string})"))

    if ipip is not None:
        sys_c.append((float(ipip_pct["C"]), 0.24, f"Conscientiousness ({ipip_pct['C']:.0f}th pct)"))
        sys_c.append((100.0 - float(ipip_pct["O"]), 0.10, f"Low Openness ({ipip_pct['O']:.0f}th pct)"))
        intraday_c.append((100.0 - float(ipip_pct["N"]), 0.18, f"Emotional Stability (N:{ipip_pct['N']:.0f}th)"))
        swing_c.append((float(ipip_pct["C"]), 0.15, f"Conscientiousness ({ipip_pct['C']:.0f}th pct)"))
        hybrid_c.append((float(ipip_pct["C"]), 0.24, f"Conscientiousness ({ipip_pct['C']:.0f}th pct)"))
        hybrid_c.append((100.0 - float(ipip_pct["N"]), 0.14, f"Emotional Stability (N:{ipip_pct['N']:.0f}th)"))

    if risk_scored is not None:
        sys_c.append((100.0 - _scale_4_20(r_sc["LPM"]), 0.14, f"Premeditation (LPM:{r_sc['LPM']}/20)"))
        sys_c.append((100.0 - _scale_4_20(r_sc["LPS"]), 0.10, f"Perseverance (LPS:{r_sc['LPS']}/20)"))
        sys_c.append((100.0 - _scale_4_20(r_sc["GR"]), 0.08, f"Low Gambling ({r_sc['GR']}/20)"))

        intraday_c.append((100.0 - _scale_4_20(r_sc["NU"]), 0.18, f"Post-Loss Control (NU:{r_sc['NU']}/20)"))
        intraday_c.append((_scale_4_20(r_sc["IR"]), 0.14, f"Investing Comfort ({r_sc['IR']}/20)"))
        intraday_c.append((_scale_4_20(r_sc["RP"]), 0.12, f"Tail-Risk Radar ({r_sc['RP']}/20)"))

        swing_c.append((_scale_4_20(r_sc["IR"]), 0.18, f"Investing Comfort ({r_sc['IR']}/20)"))
        swing_c.append((100.0 - _scale_4_20(r_sc["SS"]), 0.14, f"Patience / Low SS ({r_sc['SS']}/20)"))
        swing_c.append((100.0 - _scale_4_20(r_sc["GR"]), 0.10, f"Low Gambling ({r_sc['GR']}/20)"))
        swing_c.append((_scale_4_20(r_sc["RP"]), 0.08, f"Tail-Risk Radar ({r_sc['RP']}/20)"))

        hybrid_c.append((_scale_4_20(r_sc["IR"]), 0.18, f"Investing Comfort ({r_sc['IR']}/20)"))
        hybrid_c.append((_scale_4_20(r_sc["RP"]), 0.12, f"Tail-Risk Radar ({r_sc['RP']}/20)"))

    if behavioral_scored is not None:
        ev_al = float(b_sc["ev_alignment_pct"])
        anti_disp = 100.0 - float(b_sc["disposition_index"])
        sys_c.append((ev_al, 0.10, f"EV Alignment ({ev_al:.0f}%)"))
        intraday_c.append((100.0 - float(b_sc["loss_gamble_pct"]), 0.10, f"Objective Stop Discipline ({100.0 - float(b_sc['loss_gamble_pct']):.0f}%)"))
        swing_c.append((anti_disp, 0.10, f"Low Disposition Bias ({anti_disp:.0f}%)"))
        hybrid_c.append((ev_al, 0.10, f"EV Alignment ({ev_al:.0f}%)"))

    style_defs = [
        (
            "systematic",
            "Systematic / Mechanical Rules-Based",
            sys_c,
            "Best suited for codified setups, hard rule engines, and repeatable execution with zero discretionary overrides.",
        ),
        (
            "intraday_momentum",
            "Discretionary Intraday / Momentum",
            intraday_c,
            "Best suited for fast order-flow pivots, short-duration volatility, and rapid execution under controlled risk.",
        ),
        (
            "research_swing",
            "Research-Driven / Structural Swing",
            swing_c,
            "Best suited for higher-timeframe thesis building, asymmetric multi-day moves, and patient position management.",
        ),
        (
            "hybrid_playbook",
            "Hybrid Playbook Execution",
            hybrid_c,
            "Best suited for structured A+ setup playbooks paired with tactical discretion inside strict daily risk limits.",
        ),
    ]

    style_fits: list[dict[str, Any]] = []
    for key, name, comps, desc in style_defs:
        val, drivers = _weighted_index(comps)
        style_fits.append(
            {
                "key": key,
                "name": name,
                "score": val,
                "band": _fit_band(val),
                "description": desc,
                "drivers": drivers,
            }
        )
    style_fits.sort(key=lambda x: (-1.0 if x["score"] is None else x["score"]), reverse=True)

    # ------------------------------------------------------------------
    # 3. Prioritized Mechanical Execution Guardrails
    # ------------------------------------------------------------------
    guardrails: list[dict[str, str]] = []

    def _add_rule(priority: str, title: str, trigger: str, rule: str) -> None:
        if not any(g["title"] == title for g in guardrails):
            guardrails.append(
                {"priority": priority, "title": title, "trigger": trigger, "rule": rule}
            )

    if r_der.get("tail_risk_blindspot"):
        _add_rule(
            "CRITICAL",
            "Automated Broker-Level Risk Lockout",
            f"Tail-Risk Blindspot (Gambling {r_sc.get('GR')}/20 vs. Risk Perception {r_sc.get('RP')}/20)",
            "Never size manually by feel. Enforce broker-side daily max-loss auto-liquidation and hard server-side stop orders on every position.",
        )

    if behavioral_scored is not None and float(b_sc["loss_gamble_pct"]) >= 50.0:
        _add_rule(
            "CRITICAL",
            "Non-Editable Server-Side Stop-Loss Rule",
            f"Objective Loss-Frame Gambling ({b_sc['loss_gamble_pct']:.0f}% of losing trials held past stop)",
            "Eliminate mental stops completely. Attach fixed OCO stop-losses at entry and prohibit widening stops once a position is live.",
        )

    if (risk_index_map["tilt_velocity"] or 0.0) > 65.0 or r_bands.get("NU") == "High":
        _add_rule(
            "CRITICAL",
            "Mandatory Post-Stop Cooldown & Daily Loss Cap",
            f"Tilt & Revenge Velocity at {risk_index_map['tilt_velocity']}/100",
            "Install a mandatory 15-minute screen walk-away after any full stop-out and a hard 2-R or 2-loss daily lockout with zero re-entry exceptions.",
        )

    if behavioral_scored is not None and float(b_sc["gain_early_cut_pct"]) >= 50.0:
        _add_rule(
            "HIGH",
            "Hide Open P&L & Automate Structural Profit Targets",
            f"Objective Early Profit-Taking ({b_sc['gain_early_cut_pct']:.0f}% of +EV winners cut early)",
            "Mask live dollar P&L columns during open trades and pre-set bracket scale-out targets at structural levels to neutralize premature exits.",
        )

    if r_bands.get("PU") == "High":
        _add_rule(
            "HIGH",
            "Fixed Intraday Sizing Cap & Profit Giveback Stop",
            f"High Positive Urgency ({r_sc.get('PU')}/20)",
            "Ban mid-session size increases after winning trades. Lock a daily trailing profit guard (stop trading if 30% of peak green P&L is given back).",
        )

    if (risk_index_map["hesitation_paralysis"] or 0.0) > 62.0:
        _add_rule(
            "HIGH",
            "Binary Pre-Entry Trigger Checklist",
            f"Hesitation & Analysis Paralysis at {risk_index_map['hesitation_paralysis']}/100",
            "Write exact IF-THEN entry and invalidation triggers before the market open. If all 3 criteria hit, execute automatically via hotkey without checking secondary indicators.",
        )

    if (risk_index_map["system_drift"] or 0.0) > 62.0:
        _add_rule(
            "HIGH",
            "Weekend-Only Playbook & Parameter Freeze",
            f"System Drift & Over-Tinkering at {risk_index_map['system_drift']}/100",
            "Ban indicator, timeframe, or rule edits Monday through Friday. Require a minimum 30-trade logged sample before modifying any playbook criterion.",
        )

    if (risk_index_map["boredom_overtrading"] or 0.0) > 62.0:
        _add_rule(
            "HIGH",
            "Strict Active Window & Trade-Count Ceiling",
            f"Boredom & Overtrading Risk at {risk_index_map['boredom_overtrading']}/100",
            "Trade only primary high-volume windows (e.g., first 2 hours after NY open) with a hard cap of 3-4 trades per day; shut screens down during midday chop.",
        )

    if r_bands.get("LPM") == "High":
        _add_rule(
            "HIGH",
            "OCO Bracket Order Mandate",
            f"High Lack of Premeditation ({r_sc.get('LPM')}/20)",
            "Attach stop-loss and target automatically on entry using OCO bracket templates so risk is defined before a single tick moves.",
        )

    if kolbe_result is not None and kolbe_result.ft <= 3:
        _add_rule(
            "STANDARD",
            "Low-Friction 30-Second Execution Logging",
            f"CounterAct Follow Thru ({kolbe_result.ft})",
            "Avoid long-form written journals that trigger compliance burnout. Use rapid checkbox A/B/C check-ins and automated broker trade imports.",
        )

    if kolbe_result is not None and kolbe_result.is_transition:
        _add_rule(
            "CRITICAL",
            "Transition State Risk Reduction",
            "Kolbe A Flagged in Transition (Internal Conative Conflict)",
            "Trade reduced unit size (25%-50% normal risk) until external stress resolves and a calm Kolbe A retake confirms stable conative alignment.",
        )

    if not guardrails:
        _add_rule(
            "STANDARD",
            "Baseline Capital Preservation Protocol",
            "Balanced Risk Profile (No Extreme Red Flags)",
            "Maintain fixed fractional risk per trade, log daily A/B/C execution grades, and audit rolling 20-session B-Game drift weekly.",
        )

    prio_rank = {"CRITICAL": 0, "HIGH": 1, "STANDARD": 2}
    guardrails.sort(key=lambda g: prio_rank.get(g["priority"], 9))

    # ------------------------------------------------------------------
    # 4. Predicted vs. Actual Leak Audit (Explicit Category Tags First)
    # ------------------------------------------------------------------
    predicted_cats: dict[str, list[str]] = {}

    def _predict(cat: str, source: str) -> None:
        predicted_cats.setdefault(cat, [])
        if source not in predicted_cats[cat]:
            predicted_cats[cat].append(source)

    if kolbe_result is not None:
        if kolbe_result.qs >= 7:
            _predict("boredom_overtrading", f"Kolbe High QS ({kolbe_result.qs})")
            _predict("revenge_tilt", f"Kolbe High QS ({kolbe_result.qs})")
        if kolbe_result.ff >= 7:
            _predict("hesitation_paralysis", f"Kolbe High FF ({kolbe_result.ff})")
        if kolbe_result.ft <= 3:
            _predict("system_drift", f"Kolbe Low FT ({kolbe_result.ft})")

    if ipip is not None:
        if ipip_bands.get("N") == "High":
            _predict("revenge_tilt", f"Big 5 High N ({ipip_pct['N']:.0f}th)")
            _predict("hesitation_paralysis", f"Big 5 High N ({ipip_pct['N']:.0f}th)")
        if ipip_bands.get("C") == "Low":
            _predict("system_drift", f"Big 5 Low C ({ipip_pct['C']:.0f}th)")
        if ipip_bands.get("O") == "High":
            _predict("system_drift", f"Big 5 High O ({ipip_pct['O']:.0f}th)")
        if ipip_bands.get("E") == "High":
            _predict("boredom_overtrading", f"Big 5 High E ({ipip_pct['E']:.0f}th)")

    if risk_scored is not None:
        if r_bands.get("NU") == "High":
            _predict("revenge_tilt", f"High Negative Urgency ({r_sc['NU']}/20)")
        if r_bands.get("PU") == "High":
            _predict("euphoria_oversize", f"High Positive Urgency ({r_sc['PU']}/20)")
        if r_bands.get("SS") == "High" or r_bands.get("GR") == "High":
            _predict("boredom_overtrading", f"High SS/GR ({r_sc['SS']}/{r_sc['GR']})")
        if r_bands.get("LPM") == "High" or r_der.get("tail_risk_blindspot"):
            _predict("risk_discipline", "High LPM / Tail-Risk Blindspot")
        if r_bands.get("LPS") == "High":
            _predict("system_drift", f"High Lack of Perseverance ({r_sc['LPS']}/20)")

    if behavioral_scored is not None:
        if float(b_sc["disposition_index"]) >= 50.0 or float(b_sc["gain_early_cut_pct"]) >= 50.0 or float(b_sc["loss_gamble_pct"]) >= 50.0:
            _predict("disposition_bias", f"Objective Disposition ({b_sc['disposition_index']:.0f}/100)")
        if float(b_sc["loss_gamble_pct"]) >= 50.0:
            _predict("risk_discipline", f"Loss-Frame Gambling ({b_sc['loss_gamble_pct']:.0f}%)")
        if float(b_sc["loss_aversion_lambda"]) >= 2.2:
            _predict("hesitation_paralysis", f"High Loss Aversion (lambda={b_sc['loss_aversion_lambda']:.2f})")

    observed_cats: dict[str, int] = {}
    for log in logs:
        chk = log.get("checked", {})
        for g in ("B", "C"):
            for dom in ("mental", "tactical"):
                for raw_item in chk.get(g, {}).get(dom, []):
                    norm = normalize_abc_item(raw_item, g)
                    cat = norm["category"]
                    if cat and cat != "execution_excellence":
                        observed_cats[cat] = observed_cats.get(cat, 0) + 1

    audit_rows: list[dict[str, Any]] = []
    all_cats = sorted(set(predicted_cats.keys()) | set(observed_cats.keys()))
    for cat in all_cats:
        preds = predicted_cats.get(cat, [])
        obs_count = observed_cats.get(cat, 0)
        if preds and obs_count > 0:
            status = "Confirmed Leak"
        elif preds and obs_count == 0:
            status = "Controlled Risk" if logs else "Predicted (No Logs Yet)"
        else:
            status = "Emerging Blindspot"
        audit_rows.append(
            {
                "category_key": cat,
                "category": LEAK_CATEGORY_LABELS.get(cat, cat),
                "predicted_by": ", ".join(preds) if preds else "Not flagged statically",
                "observed_hits": obs_count,
                "status": status,
            }
        )
    status_order = {
        "Confirmed Leak": 0,
        "Emerging Blindspot": 1,
        "Controlled Risk": 2,
        "Predicted (No Logs Yet)": 3,
    }
    audit_rows.sort(key=lambda r: (status_order.get(r["status"], 9), -r["observed_hits"]))

    # ------------------------------------------------------------------
    # 5. Executive Headline & Data Quality Summary
    # ------------------------------------------------------------------
    top_style = style_fits[0]["name"] if style_fits and style_fits[0]["score"] is not None else "Pending Data"
    elevated_risks = [r for r in risk_indices if r["score"] is not None]
    elevated_risks.sort(key=lambda r: r["score"], reverse=True)
    primary_risk = elevated_risks[0] if elevated_risks else None

    if modules_completed == 0:
        headline = f"No completed assessments found for {participant_code}."
    else:
        kolbe_part = (
            f"Kolbe MO {kolbe_result.mo_string} ({kolbe_result.natural_advantage})"
            if kolbe_result is not None
            else "Kolbe A Pending"
        )
        risk_part = (
            f"Top Risk: {primary_risk['name']} ({primary_risk['score']:.0f}/100)"
            if primary_risk is not None
            else "Risk Indices Pending"
        )
        headline = f"{kolbe_part}   |   Best Style Fit: {top_style}   |   {risk_part}"

    quality_flags: list[str] = []
    if kolbe_result is not None and kolbe_result.metadata.get("is_careless"):
        quality_flags.append(f"Kolbe A: {kolbe_result.metadata.get('validity_status')}")
    if ipip is not None and ipip.get("metadata", {}).get("is_careless"):
        quality_flags.append(f"Big 5: {ipip['metadata'].get('validity_status')}")
    if risk_scored is not None and risk_scored.get("metadata", {}).get("is_careless"):
        quality_flags.append(f"Risk Screen: {risk_scored['metadata'].get('validity_status')}")
    if behavioral_scored is not None and behavioral_scored.get("metadata", {}).get("is_careless"):
        quality_flags.append(f"Behavioral Task: {behavioral_scored['metadata'].get('validity_status')}")

    return {
        "participant_code": participant_code,
        "modules_completed": modules_completed,
        "modules_total": 5,
        "module_status": module_status,
        "headline": headline,
        "kolbe_summary": (
            {
                "mo_string": kolbe_result.mo_string,
                "natural_advantage": kolbe_result.natural_advantage,
                "is_transition": kolbe_result.is_transition,
                "scorer_version": kolbe_result.scorer_version,
            }
            if kolbe_result is not None
            else None
        ),
        "big5_summary": (
            {
                "norm_pcts": ipip_pct,
                "bands": ipip_bands,
                "scores": ipip["scores"],
            }
            if ipip is not None
            else None
        ),
        "risk_summary": (
            {
                "scores": r_sc,
                "bands": r_bands,
                "derived": r_der,
            }
            if risk_scored is not None
            else None
        ),
        "behavioral_summary": (
            {
                "scores": b_sc,
                "profile_name": behavioral_scored.get("profile_name", ""),
                "bands": behavioral_scored.get("bands", {}),
            }
            if behavioral_scored is not None
            else None
        ),
        "abc_summary": abc_summary,
        "risk_indices": risk_indices,
        "style_fits": style_fits,
        "guardrails": guardrails,
        "audit_rows": audit_rows,
        "quality_flags": quality_flags,
    }
