from __future__ import annotations

from typing import Any

from performance.modules.psych_report_ui import clean_copy, ordinal

_KOLBE_META = (
    ("FF", "Fact Finder"),
    ("FT", "Follow Thru"),
    ("QS", "Quick Start"),
    ("IM", "Implementor"),
)

_KOLBE_COPY = {
    ("FF", "Initiate"): (
        "Specify",
        "You instinctively gather hard evidence, context, and historical proof before committing to a decision.",
        "You excel at pre-market preparation and multi-timeframe confluence, though you can hesitate on fast entries if your trigger criteria are vague.",
        "Distill your pre-trade research into a binary 3-point entry checklist so preparation turns cleanly into execution.",
    ),
    ("FF", "ReAct"): (
        "Explain",
        "You naturally bridge deep researchers and fast actors — gathering enough verified context to decide soundly without getting lost in analysis paralysis.",
        "You read market structure efficiently without over-complicating charts, keeping execution grounded in real levels rather than guesswork.",
        "Timebox pre-market prep to 15 minutes and stick to 3 core variables once the session opens.",
    ),
    ("FF", "CounterAct"): (
        "Simplify",
        "You cut straight to the bottom line and prefer clean, distilled signals over exhaustive background research.",
        "You act decisively off clear price structure, though cluttered indicators or lengthy checklists create immediate mental friction.",
        "Keep your chart layout minimalist and summarize every setup in three bullet rules.",
    ),
    ("FT", "Initiate"): (
        "Systematize",
        "Your strongest natural drive is creating structured order, clear sequences, and repeatable workflows that hold together under pressure.",
        "You are wired for codified playbooks, bracket orders, and structured review loops — and experience immediate friction in improvised, unstructured chop.",
        "Define your exact entry, stop, and target sequence before the bell so you execute a pre-built plan rather than improvising live.",
    ),
    ("FT", "ReAct"): (
        "Maintain",
        "You follow established processes comfortably while staying flexible enough to adapt when conditions shift.",
        "You balance playbook consistency with market-regime awareness, avoiding both rigid stubbornness and random style drift.",
        "Keep a short core routine for opening and closing the desk, and review rule tweaks only on weekends.",
    ),
    ("FT", "CounterAct"): (
        "Adapt",
        "You resist rigid step-by-step routines and work best when free to respond dynamically to what is in front of you.",
        "Multi-step live checklists will feel suffocating; you perform best when risk constraints are automated by your broker rather than tracked manually.",
        "Automate hard stops and daily loss locks on the server side so your mind stays focused strictly on price.",
    ),
    ("QS", "Initiate"): (
        "Innovate",
        "You thrive on momentum, fast decisions, and testing new angles under uncertainty without needing complete certainty first.",
        "You pull the trigger quickly when volatility expands, but risk chasing unvetted breakouts or tweaking rules mid-session.",
        "Separate live execution from experimentation — log new ideas in a notepad and test them only after the close.",
    ),
    ("QS", "ReAct"): (
        "Modify",
        "You evaluate risk pragmatically — willing to take calculated opportunities without gambling recklessly.",
        "You stay patient for defined asymmetry and adjust calmly when structure invalidates.",
        "Pair your measured risk appetite with clear invalidation levels so you never linger in unclear setups.",
    ),
    ("QS", "CounterAct"): (
        "Stabilize",
        "You instinctively stress-test ideas against real-world downside, protecting capital and favoring proven methods over impulsive gambles.",
        "This is a major defensive edge: you naturally resist chasing random breakouts and perform best when every trade is pre-defined before entry.",
        "Honor your need for stability — never force trades in chaotic news spikes or half-baked setups without a clear structural floor.",
    ),
    ("IM", "Initiate"): (
        "Demonstrate",
        "You think tangibly and learn best through direct, hands-on interaction with concrete visual tools.",
        "Visual schematics, annotated chart templates, and clean order-flow tools click much faster for you than abstract theory.",
        "Keep visual setup blueprints visible while stalking entries so pattern recognition stays concrete.",
    ),
    ("IM", "ReAct"): (
        "Restore",
        "You comfortably connect big-picture concepts with practical, hands-on execution when adjustments are needed.",
        "You bridge higher-timeframe market theory with real order placement smoothly without over-engineering tools.",
        "Test any new rule or indicator on a small sample of live charts before rolling it into your core playbook.",
    ),
    ("IM", "CounterAct"): (
        "Envision",
        "You work naturally in the conceptual and screen-based world rather than through physical trial-and-error.",
        "You excel at mental mapping of market structure and pattern geometry directly on screen.",
        "Lean on clean digital checklists and automated order templates to handle execution mechanics.",
    ),
}

_BIG5_META = (
    ("O", "Openness", "Practical", "Curious"),
    ("C", "Conscientiousness", "Flexible", "Structured"),
    ("E", "Extraversion", "Solitary", "Social"),
    ("A", "Agreeableness", "Challenging", "Cooperative"),
    ("N", "Neuroticism", "Calm", "Reactive"),
)

_BIG5_COPY = {
    ("O", "High"): (
        "You have strong intellectual curiosity, love synthesizing complex patterns, and naturally question standard assumptions.",
        "This fuels deep strategy research and sharp pattern recognition, but can tempt you into tinkering with proven rules too early.",
        "Lock your live playbook during the trading week and restrict new ideas or indicator experiments to scheduled weekend review blocks.",
    ),
    ("O", "Moderate"): (
        "You balance curiosity for new insights with a practical respect for methods that already work.",
        "You can refine your edge over time without constantly abandoning working setups.",
        "Evaluate every playbook adjustment over at least 20 logged trades before changing live rules.",
    ),
    ("O", "Low"): (
        "You prefer concrete, proven techniques and repeatable clarity over abstract speculation.",
        "You stick cleanly to established setups without getting distracted by shiny new theories.",
        "Schedule a quarterly review so you catch genuine market-regime shifts without over-tinkering.",
    ),
    ("C", "High"): (
        "You are naturally organized, methodical, and comfortable sticking to disciplined routines.",
        "Your follow-through supports consistent journaling, risk limits, and checklist execution.",
        "Watch out for perfectionism that causes hesitation when a valid setup looks slightly imperfect.",
    ),
    ("C", "Moderate"): (
        "You maintain dependable structure on core priorities while staying adaptable when plans shift.",
        "You handle live execution cleanly as long as your checklists stay concise.",
        "Keep pre-trade steps to 3 items or fewer so compliance stays effortless.",
    ),
    ("C", "Low"): (
        "You prefer fluid, low-friction environments and naturally resist heavy administrative clutter or willpower-based habits.",
        "Even if you love designing clean systems, relying on pure willpower to enforce live habits breaks down fast under fatigue.",
        "Use mechanical friction instead of willpower: automated OCO brackets, broker-side daily loss locks, and 1-click logging.",
    ),
    ("E", "High"): (
        "You draw energy from fast-paced environments, external stimulation, and active collaboration.",
        "High energy helps during active market sessions, but quiet chop can trigger boredom-driven trades.",
        "Define strict session hours and step away from the screens during dead midday ranges.",
    ),
    ("E", "Moderate"): (
        "You work comfortably both in solo focus and in selective discussion with trusted peers.",
        "You can review setups objectively without absorbing crowd panic or hype.",
        "Keep live trading hours quiet and save desk discussions for post-session reviews.",
    ),
    ("E", "Low"): (
        "You are self-contained, deeply focused, and energized by quiet, independent work free of social noise.",
        "This is a genuine trading advantage: you are naturally insulated from chat-room FOMO, social hype, and herd pressure.",
        "Because you process internally, review objective journal stats weekly so subtle blind spots get challenged by data.",
    ),
    ("A", "High"): (
        "You are perceptive, cooperative, and attuned to harmony and others' perspectives.",
        "In trading, high empathy is helpful in collaboration but can occasionally make it harder to hold a lonely contrarian thesis.",
        "Anchor your entries to objective invalidation levels rather than seeking external confirmation.",
    ),
    ("A", "Moderate"): (
        "You balance open-minded collaboration with healthy skepticism when evaluating ideas.",
        "You can take feedback constructively without letting someone else override your trade plan.",
        "Keep your trade execution strictly rule-driven regardless of outside market commentary.",
    ),
    ("A", "Low"): (
        "You are naturally independent-minded, direct, and completely comfortable taking an unpopular stance.",
        "You have zero trouble fading crowded moves when structure confirms your thesis.",
        "Ensure independence never turns into stubbornly fighting clear price invalidation.",
    ),
    ("N", "High"): (
        "You detect downside threats quickly and feel sharper emotional spikes during drawdowns, uncertainty, or frustration.",
        "After a sudden stop-out or volatile swing, emotional intensity rises fast — creating real vulnerability to revenge entries or cutting winners early.",
        "Never make execution decisions right after a loss: install a mandatory 15-minute screen walk-away after any full stop-out.",
    ),
    ("N", "Moderate"): (
        "You feel normal stress under real financial risk while staying reasonably composed during routine swings.",
        "Standard drawdowns stay manageable, though consecutive losses can still erode patience.",
        "Respect your daily loss cap so a normal red day never snowballs into tilt.",
    ),
    ("N", "Low"): (
        "You stay remarkably calm and emotionally steady even under sharp volatility or unexpected setbacks.",
        "Low reactivity keeps execution smooth, though you must make sure calmness never dulls your respect for tail risk.",
        "Pair your composure with hard server-side stops so comfort never turns into holding losers past invalidation.",
    ),
}

_RISK_EXPLAIN = {
    "Tilt & Revenge Velocity": (
        "TILT VELOCITY",
        "Measures how quickly frustration after a loss or missed move can accelerate into impulsive re-entries or oversized bets.",
        "When elevated, the danger window is the first 15 minutes immediately after a stop-out — where emotion tries to win the money back immediately.",
        "Install an automatic 15-minute cooldown after every full stop-out and a hard broker-side daily max loss.",
    ),
    "Hesitation & Analysis Paralysis": (
        "HESITATION",
        "Measures your tendency to second-guess valid entries or lock in profits prematurely to escape live uncertainty.",
        "Shows up as watching textbook setups leave without you, or taking quick small profits right before the real structural move unfolds.",
        "Pre-define binary entry triggers and hide live open P&L dollar columns while a trade is active.",
    ),
    "System Drift & Over-Tinkering": (
        "SYSTEM DRIFT",
        "Measures the pull to tweak indicators, bend rules, or abandon a working playbook before it has played out over a real sample.",
        "Even a positive-expectancy edge loses money if you keep altering the rules every few sessions.",
        "Freeze live playbook rules Monday through Friday and keep all strategy research strictly inside weekend review blocks.",
    ),
    "Boredom & Overtrading Risk": (
        "OVERTRADING",
        "Measures vulnerability to forcing low-quality setups during slow chop or increasing size after a hot streak.",
        "Shows up either as midday boredom clicks or mid-session oversizing after an early green trade.",
        "Lock fixed position size for the entire session and step away once your primary trading window closes.",
    ),
}


def _kolbe_zone(score: int) -> str:
    if score >= 7:
        return "Initiate"
    if score >= 4:
        return "ReAct"
    return "CounterAct"


def kolbe_inspector_items(bp: dict[str, Any]) -> list[dict[str, Any]]:
    ks = bp.get("kolbe_summary") or {}
    mo = str(ks.get("mo_string") or "").strip()
    parts = [int(p.strip()) for p in mo.split("-") if p.strip().isdigit()]
    if len(parts) != 4:
        return []
    out = []
    for (code, name), score in zip(_KOLBE_META, parts):
        zone = _kolbe_zone(score)
        strength, meaning, impact, tip = _KOLBE_COPY[(code, zone)]
        tone = "green" if zone == "Initiate" else ("amber" if zone == "CounterAct" else "blue")
        out.append({
            "key": code,
            "mode": code,
            "name": name,
            "mode_name": name,
            "score": score,
            "zone": zone,
            "strength": strength,
            "tone": tone,
            "badge": f"{score}/10 · {strength} ({zone})",
            "meaning": meaning,
            "trading_impact": impact,
            "how_to_work": tip,
        })
    return out


def big5_inspector_items(bp: dict[str, Any]) -> list[dict[str, Any]]:
    b5 = bp.get("big5_summary") or {}
    pcts = b5.get("norm_pcts") or {}
    bands = b5.get("bands") or {}
    if not pcts:
        return []
    out = []
    for code, name, left_p, right_p in _BIG5_META:
        if code not in pcts:
            continue
        pct = float(pcts[code])
        bnd = str(bands.get(code) or "Moderate")
        if code == "N":
            col = "#FF453A" if bnd == "High" else ("#FF9F0A" if bnd == "Moderate" else "#30D158")
            tone = "red" if bnd == "High" else ("amber" if bnd == "Moderate" else "green")
        elif code == "C":
            col = "#FF9F0A" if bnd == "Low" else ("#30D158" if bnd == "High" else "#0A84FF")
            tone = "amber" if bnd == "Low" else ("green" if bnd == "High" else "blue")
        else:
            col = "#64D2FF"
            tone = "blue" if bnd == "High" else "neutral"
        meaning, impact, tip = _BIG5_COPY.get((code, bnd), ("", "", ""))
        out.append({
            "key": code,
            "name": name,
            "left_pole": left_p,
            "right_pole": right_p,
            "pct": pct,
            "ord_label": ordinal(pct),
            "band": bnd,
            "color": col,
            "tone": tone,
            "badge": f"{ordinal(pct)} Percentile · {bnd}",
            "meaning": meaning,
            "trading_impact": impact,
            "how_to_work": tip,
        })
    return out


def risk_inspector_items(bp: dict[str, Any]) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    for r in (bp.get("risk_indices") or []):
        if r.get("score") is None:
            continue
        name = str(r.get("name") or "")
        sc = float(r["score"])
        band = str(r.get("band") or "")
        col = "#FF453A" if sc >= 65 else ("#FF9F0A" if sc >= 45 else "#30D158")
        tone = "red" if sc >= 65 else ("amber" if sc >= 45 else "green")
        short_t, meaning, impact, tip = _RISK_EXPLAIN.get(
            name,
            (name[:13].upper(), "Composite behavioral execution risk index.", "Monitor this pattern during live sessions.", "Use a pre-committed guardrail."),
        )
        drivers = [clean_copy(d) for d in (r.get("drivers") or [])]
        if drivers:
            impact = f"{impact}  Key drivers: {', '.join(drivers[:3])}."
        items.append({
            "key": f"risk_{len(items)}",
            "title": name,
            "short_title": short_t,
            "score": sc,
            "band": band,
            "color": col,
            "tone": tone,
            "badge": f"{sc:.0f}/100 · {band}",
            "meaning": meaning,
            "trading_impact": impact,
            "how_to_work": tip,
            "module_key": "risk_impulsivity",
        })

    beh_sum = bp.get("behavioral_summary") or {}
    beh_sc = beh_sum.get("scores") or {}
    if beh_sc.get("disposition_index") is not None:
        disp = float(beh_sc["disposition_index"])
        cut_w = float(beh_sc.get("gain_early_cut_pct") or 0.0)
        gam_l = float(beh_sc.get("loss_gamble_pct") or 0.0)
        dcol = "#FF453A" if disp >= 65 else ("#FF9F0A" if disp >= 35 else "#30D158")
        dtone = "red" if disp >= 65 else ("amber" if disp >= 35 else "green")
        items.append({
            "key": "beh_disposition",
            "title": "Disposition Bias",
            "short_title": "DISPOSITION",
            "score": disp,
            "band": "High Bias" if disp >= 65 else ("Moderate" if disp >= 35 else "Clean"),
            "color": dcol,
            "tone": dtone,
            "badge": f"{disp:.0f}/100 · {'High Bias' if disp >= 65 else ('Moderate' if disp >= 35 else 'Clean')}",
            "meaning": "Measures the classic human pull to cash out winning trades too early while holding losing trades past invalidation in hope of getting back to breakeven.",
            "trading_impact": f"In live-money scenarios you cut winners early {cut_w:.0f}% of the time and gambled on losers {gam_l:.0f}% of the time — reversing the asymmetry your edge depends on.",
            "how_to_work": "Attach non-editable server-side OCO stops and structural bracket targets at entry, and hide open dollar P&L while in a position.",
            "module_key": "behavioral_task",
        })

    if beh_sc.get("ev_alignment_pct") is not None:
        ev = float(beh_sc["ev_alignment_pct"])
        lam = float(beh_sc.get("loss_aversion_lambda") or 1.0)
        ecol = "#30D158" if ev >= 75 else ("#FF9F0A" if ev >= 50 else "#FF453A")
        etone = "green" if ev >= 75 else ("amber" if ev >= 50 else "red")
        items.append({
            "key": "beh_ev",
            "title": "Expected-Value Alignment",
            "short_title": "EV ALIGNMENT",
            "score": ev,
            "band": f"λ = {lam:.2f}",
            "color": ecol,
            "tone": etone,
            "badge": f"{ev:.0f}% Aligned · λ = {lam:.2f}",
            "meaning": "Shows how consistently your gut trade-management choices match mathematically positive expected value (+EV) rather than emotional relief.",
            "trading_impact": f"Your loss sensitivity (λ = {lam:.2f}) paired with {ev:.0f}% EV alignment shows emotional framing still overrides pure math when money is fluctuating live.",
            "how_to_work": "Make trade management binary before entry — decide target, stop, and scale-outs on the chart when flat, never mid-candle.",
            "module_key": "behavioral_task",
        })
    return items


def build_portrait(bp: dict[str, Any]) -> dict[str, Any]:
    k_items = kolbe_inspector_items(bp)
    b5_items = big5_inspector_items(bp)
    r_items = risk_inspector_items(bp)
    fits = bp.get("style_fits") or []
    ks = bp.get("kolbe_summary") or {}
    mo_str = str(ks.get("mo_string") or "").strip()
    lead = str(ks.get("natural_advantage") or "").strip()

    k_by = {x["key"]: x for x in k_items}
    b5_by = {x["key"]: x for x in b5_items}
    top_fit = fits[0] if fits and fits[0].get("score") is not None else None

    if not k_items and not b5_items:
        return {
            "eyebrow": "YOUR TRADER PROFILE",
            "title": "Build Your Psychology Portrait",
            "subtitle": "Complete your four short baseline assessments to unlock a personalized narrative of how you think, decide, and react under live market pressure.",
            "narrative": "Once calibrated, this page translates your instinctive action style, personality poles, and decision biases into plain English — showing where your natural trading edge lives and which automated guardrails protect you best.",
            "narrative_p1": "Once calibrated, this dossier translates your instinctive action style, personality poles, and live-money decision biases into plain English.",
            "narrative_p2": "Complete the baseline instruments in Assessments to generate your bespoke signature and mechanical desk guardrails.",
            "edges": ["Discover your natural execution rhythm (Kolbe A)", "See your personality extremes on diverging scales (Big Five)", "Pinpoint hidden live-money biases before they cost capital"],
            "pressures": ["Complete assessments in the Assessments tab to populate your profile"],
        }

    arch_title = {
        "FT": "The Structured Architect",
        "FF": "The Analytical Strategist",
        "QS": "The Opportunistic Catalyst",
        "IM": "The Precision Tactician",
    }.get(lead, "The Balanced Operator")

    sub_parts = []
    if lead == "FT" and (b5_by.get("O") or {}).get("band") == "High":
        sub_parts.append("A deeply analytical system-builder who thrives on repeatable rules and quiet focus")
    elif lead == "FT":
        sub_parts.append("A methodical system-builder who performs best inside clean, repeatable playbooks")
    elif lead == "FF":
        sub_parts.append("An evidence-driven strategist who builds conviction from hard market context")
    else:
        sub_parts.append("A pragmatic decision-maker who blends pattern structure with disciplined execution")

    beh_sc = ((bp.get("behavioral_summary") or {}).get("scores")) or {}
    if float(beh_sc.get("disposition_index") or 0) >= 65:
        sub_parts.append("and protects his edge by automating stops and targets before live emotion hits.")
    elif (b5_by.get("N") or {}).get("band") == "High":
        sub_parts.append("and stays sharpest when cooldown rules buffer emotional spikes after losses.")
    else:
        sub_parts.append("and scales smoothly through consistent review loops.")
    subtitle = " — ".join(sub_parts)

    sentences = []
    if k_by.get("FT") and k_by["FT"]["score"] >= 7:
        if (b5_by.get("O") or {}).get("band") == "High":
            sentences.append(
                "At your core, you combine a strong instinct for building clean, repeatable systems with high intellectual curiosity — meaning you love codifying market structure into clear playbooks and continually sharpening your edge."
            )
        else:
            sentences.append(
                "At your core, your mind naturally turns noisy price action into structured, repeatable workflows — you are at your calmest and sharpest when every step from stalking to exit is defined in advance."
            )
    elif k_items:
        top_k = max(k_items, key=lambda x: x["score"])
        sentences.append(
            f"Your instinctive strength leads with {top_k['name']} ({top_k['strength']}), shaping how you gather information and move from analysis into execution."
        )

    if (b5_by.get("E") or {}).get("band") == "Low" and k_by.get("QS") and k_by["QS"]["score"] <= 3:
        sentences.append(
            "In quiet focus, you hold two rare defensive advantages: you are naturally immune to crowd FOMO and chat-room noise, and you instinctively resist chasing random breakouts without a proven structural floor."
        )
    elif (b5_by.get("E") or {}).get("band") == "Low":
        sentences.append(
            "Your solitary, self-contained focus naturally insulates you from crowd FOMO and external market noise, letting you execute cleanly off your own read."
        )

    pressure_clauses = []
    if (b5_by.get("N") or {}).get("band") == "High":
        pressure_clauses.append("emotional intensity rises sharply right after a stop-out")
    if float(beh_sc.get("disposition_index") or 0) >= 65:
        pressure_clauses.append("live P&L fluctuations tempt you to cut winners early and linger in losers")
    if (b5_by.get("C") or {}).get("band") == "Low":
        pressure_clauses.append("relying purely on willpower to follow manual routines fades under fatigue")

    if pressure_clauses:
        joined = (", ".join(pressure_clauses[:-1]) + (", and " if len(pressure_clauses) > 2 else " and ") + pressure_clauses[-1]) if len(pressure_clauses) > 1 else pressure_clauses[0]
        sentences.append(f"Your real vulnerability only appears under live heat, where {joined}.")

    if top_fit:
        sentences.append(
            f"That is why {top_fit['name']} fits you best: let your mind design the rules when you are flat, and let automated stops, bracket targets, and hard cooldowns enforce them when money is live."
        )

    edges = []
    if k_by.get("FT") and k_by["FT"]["score"] >= 7:
        edges.append("Natural system-builder — excels at repeatable playbooks and clean execution rules.")
    if k_by.get("QS") and k_by["QS"]["score"] <= 3:
        edges.append("Built-in capital protector — naturally resists chasing random breakouts or gambling.")
    if (b5_by.get("E") or {}).get("band") == "Low":
        edges.append("Immune to crowd noise — thrives in quiet, independent analysis without FOMO.")
    if (b5_by.get("O") or {}).get("band") == "High" and len(edges) < 3:
        edges.append("High pattern curiosity — spots structural nuances and refines setups deeply.")
    if not edges:
        edges.append("Balanced decision style — adapts smoothly across structured setups.")

    pressures = []
    if float(beh_sc.get("disposition_index") or 0) >= 65:
        pressures.append("Live P&L asymmetry — strong pull to lock small wins early while giving losers extra room.")
    if any(r["score"] >= 55 and "Tilt" in r["title"] for r in r_items):
        pressures.append("Post-loss urgency — sharp emotional spike right after a stop-out risks revenge entries.")
    if (b5_by.get("C") or {}).get("band") == "Low":
        pressures.append("Willpower fatigue — manual routines slip under stress unless backed by broker automation.")
    if (b5_by.get("O") or {}).get("band") == "High" and len(pressures) < 3:
        pressures.append("Mid-week tinkering — curiosity can pull you into tweaking a working system too soon.")
    if not pressures:
        pressures.append("Keep monitoring EOD Closeouts to verify calm execution under live drawdowns.")

    p1 = " ".join(sentences[:2]) if len(sentences) >= 2 else " ".join(sentences)
    p2 = " ".join(sentences[2:]) if len(sentences) > 2 else ""
    return {
        "eyebrow": f"TRADER PORTRAIT  ·  MO {mo_str}" if mo_str else "TRADER PORTRAIT",
        "title": arch_title,
        "subtitle": subtitle,
        "narrative": " ".join(sentences),
        "narrative_p1": p1,
        "narrative_p2": p2,
        "edges": edges[:3],
        "pressures": pressures[:3],
    }
