from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from core.models import ACTION_MODES, ScoreResult
from core.scoring.postprocess import (
    MODE_FULL_NAMES,
    action_arrow_sequence,
    get_zone,
)


@dataclass(frozen=True)
class ModeNarrative:
    mode: str
    mode_name: str
    score: int
    zone: str
    strength: str
    erg: int
    headline: str
    natural_drive: str
    friction_trigger: str
    actionable_tip: str


@dataclass(frozen=True)
class InterpretationReport:
    archetype_title: str
    archetype_summary: str
    is_transition: bool
    transition_notice: str
    arrow_steps: list[tuple[str, str]]
    mode_narratives: list[ModeNarrative]
    dos: list[str]
    donts: list[str]


MODE_ZONE_LIBRARY: dict[tuple[str, str], dict[str, str]] = {
    ("FF", "CounterAct"): {
        "headline": "Cuts through excess detail to reach bottom-line decisions quickly.",
        "natural_drive": "You instinctively distill complex briefs down to core essentials, relying on executive summaries, clear headlines, and concise takeaways rather than exhaustive research.",
        "friction_trigger": "Dense 40-page reports, endless fact-checking loops, or being asked to justify every minor assumption before moving forward.",
        "actionable_tip": "Ask stakeholders for a three-bullet summary and the primary decision criteria up front; delegate deep background verification to someone who initiates in Fact Finder.",
    },
    ("FF", "ReAct"): {
        "headline": "Reviews relevant evidence and clarifies priorities without getting bogged down.",
        "natural_drive": "You naturally bridge detail-oriented specialists and fast decision-makers, gathering enough verified data to evaluate options sensibly without over-analyzing.",
        "friction_trigger": "Being forced either to guess completely blind with zero context or to spend weeks documenting minutiae that will not change the outcome.",
        "actionable_tip": "Set a clear timebox for research before starting a task so you capture critical facts and then transition cleanly into execution.",
    },
    ("FF", "Initiate"): {
        "headline": "Leads with precision, historical context, and verified proof.",
        "natural_drive": "You instinctively probe beneath surface claims, define exact terms, benchmark historical precedent, and build rock-solid factual foundations before committing.",
        "friction_trigger": "Vague instructions, unsupported hunches, shifting requirements, or being pressured to commit before verifying the numbers.",
        "actionable_tip": "Write down the exact scope, constraints, and measurable criteria at the start of every project so your precision accelerates the whole team.",
    },
    ("FT", "CounterAct"): {
        "headline": "Thrives on flexibility, rapid pivots, and breaking rigid routines.",
        "natural_drive": "You instinctively adapt on the fly, juggle shifting priorities, and spot shortcuts when rigid rules or repetitive checklists slow down real progress.",
        "friction_trigger": "Strict bureaucratic procedures, repetitive filing, or being locked into an unchangeable multi-month schedule.",
        "actionable_tip": "Use lightweight checklists only for high-stakes handoffs, and automate or delegate recurring administrative tracking wherever possible.",
    },
    ("FT", "ReAct"): {
        "headline": "Maintains dependable order while adapting smoothly when conditions shift.",
        "natural_drive": "You instinctively keep schedules, processes, and workflows running smoothly, following proven structures without becoming inflexible when adjustments are needed.",
        "friction_trigger": "Total operational chaos with no clear owners, or overly rigid micromanagement that prevents practical adjustments.",
        "actionable_tip": "Keep one clean master view of active deadlines and milestones so you can coordinate cleanly without building overly elaborate tracking systems.",
    },
    ("FT", "Initiate"): {
        "headline": "Designs repeatable systems, clean sequences, and long-term continuity.",
        "natural_drive": "You instinctively organize moving parts into logical architectures, build dependable workflows, and ensure every step connects cleanly from start to finish.",
        "friction_trigger": "Last-minute unannounced changes, disorganized handoffs, interrupted focus blocks, or ad-hoc workarounds that break established systems.",
        "actionable_tip": "Map the end-to-end sequence and lock key dependencies early; protect dedicated uninterrupted blocks to refine your core workflows.",
    },
    ("QS", "CounterAct"): {
        "headline": "Protects stability, reduces unnecessary risk, and steadies volatile situations.",
        "natural_drive": "You instinctively test new ideas against real-world downside, keep proven methods intact, and prevent teams from chasing unproven distractions.",
        "friction_trigger": "Constant unvetted pivots, ambiguous deadlines, or pressure to gamble on half-baked concepts without a safety net.",
        "actionable_tip": "When evaluating change, ask for a small low-risk pilot first so you can validate stability before committing full resources.",
    },
    ("QS", "ReAct"): {
        "headline": "Refines promising concepts and balances calculated experimentation with practicality.",
        "natural_drive": "You instinctively spot sensible improvements to existing approaches, adapting ideas to real constraints without forcing change for its own sake.",
        "friction_trigger": "Extreme risk-taking with zero guardrails on one side, or stubborn resistance to obvious upgrades on the other.",
        "actionable_tip": "Translate raw brainstorms into testable, time-bounded trials with clear success metrics before scaling them.",
    },
    ("QS", "Initiate"): {
        "headline": "Sparks momentum, experiments under uncertainty, and invents fresh paths.",
        "natural_drive": "You instinctively generate novel angles, act decisively with incomplete data, thrive against tight deadlines, and turn ambiguity into forward motion.",
        "friction_trigger": "Slow consensus committees, repetitive maintenance work, or long delays between conceiving an idea and testing it live.",
        "actionable_tip": "Sprint to a working prototype quickly, then partner with strong Follow Thru or Fact Finder peers to lock down documentation and long-term scaling.",
    },
    ("IM", "CounterAct"): {
        "headline": "Solves problems conceptually, abstractly, and through mental modeling.",
        "natural_drive": "You instinctively envision outcomes, design digital or conceptual frameworks, and direct work without needing to build physical artifacts yourself.",
        "friction_trigger": "Heavy hands-on manual assembly, repetitive physical maintenance, or workspaces that demand constant mechanical troubleshooting.",
        "actionable_tip": "Use clean digital diagrams, simulations, or concise verbal briefs to communicate your vision, and rely on skilled builders for physical fabrication.",
    },
    ("IM", "ReAct"): {
        "headline": "Handles practical, tangible tasks comfortably while bridging concept and reality.",
        "natural_drive": "You instinctively evaluate whether an idea holds up in the physical world, stepping in to fix, adjust, or demonstrate real tools when needed.",
        "friction_trigger": "Work that is either purely theoretical with no tangible outcome or strictly manual labor with zero strategic context.",
        "actionable_tip": "Pair conceptual planning with brief hands-on walk-throughs or live demos to verify practical usability early.",
    },
    ("IM", "Initiate"): {
        "headline": "Builds durable, tangible solutions through direct hands-on craftsmanship.",
        "natural_drive": "You instinctively work with real materials, physical space, tools, and live prototypes—trusting what you can construct, test, and demonstrate directly.",
        "friction_trigger": "Endless abstract meetings with nothing concrete produced, flimsy tools, or being kept away from the actual physical work.",
        "actionable_tip": "Get a tangible mock-up or physical sample on the table as early as possible; demonstrating how something works will persuade faster than slides.",
    },
}


ARCHETYPE_LIBRARY: dict[str, tuple[str, str]] = {
    "FF": (
        "Specialist / Investigator (Single Initiator: Fact Finder)",
        "Your primary conative edge is gathering verified evidence and defining exact specifications. You anchor teams in reality by insisting on accuracy, precedent, and measurable criteria before action begins.",
    ),
    "FT": (
        "Architect / Systematizer (Single Initiator: Follow Thru)",
        "Your primary conative edge is creating structured order and dependable continuity. You turn scattered tasks into repeatable systems that scale smoothly without constant supervision.",
    ),
    "QS": (
        "Catalyst / Innovator (Single Initiator: Quick Start)",
        "Your primary conative edge is generating momentum under uncertainty. You spot unconventional opportunities quickly, experiment fearlessly, and push projects past inertia.",
    ),
    "IM": (
        "Craftsman / Demonstrator (Single Initiator: Implementor)",
        "Your primary conative edge is tangible execution. You translate ideas into durable, working physical outputs and prove value through live demonstration and quality workmanship.",
    ),
    "FF/FT": (
        "Strategic Planner (Dual Initiator: Fact Finder leading Follow Thru)",
        "You lead by verifying every critical fact and then immediately locking those findings into an airtight, repeatable plan. Your strongest work combines deep research with structured execution.",
    ),
    "FT/FF": (
        "Systems Analyst (Dual Initiator: Follow Thru leading Fact Finder)",
        "You lead by framing an orderly structure first and then populating each step with verified data and specifications. You excel at building rigorous, auditable processes.",
    ),
    "FF/QS": (
        "Calculated Entrepreneur (Dual Initiator: Fact Finder leading Quick Start)",
        "You verify the core numbers and downside first, then move rapidly to capitalize on the opening. Your Fact Finder instinct sharpens your Quick Start bets into high-conviction moves.",
    ),
    "QS/FF": (
        "Visionary Strategist (Dual Initiator: Quick Start leading Fact Finder)",
        "You spark bold opportunities quickly and then back them up with targeted proof and metrics. You move fast without flying blind, pairing rapid experimentation with sharp analytical judgment.",
    ),
    "FF/IM": (
        "Technical Specialist (Dual Initiator: Fact Finder leading Implementor)",
        "You research exact specifications first and then prove them hands-on through tangible models or precision builds. You excel where technical accuracy meets physical craftsmanship.",
    ),
    "IM/FF": (
        "Precision Builder (Dual Initiator: Implementor leading Fact Finder)",
        "You engage directly with real materials and tools first, backed by thorough technical verification. You build solutions that are both physically durable and factually sound.",
    ),
    "FT/QS": (
        "Structured Coordinator (Dual Initiator: Follow Thru leading Quick Start)",
        "You establish clear frameworks and guardrails first, then innovate rapidly inside them. You are uniquely equipped to launch new initiatives without letting operations fall into chaos.",
    ),
    "QS/FT": (
        "Agile Organizer (Dual Initiator: Quick Start leading Follow Thru)",
        "You kick off fresh ventures with speed and imagination, then quickly lay down repeatable structures to sustain momentum. You bridge startup energy with operational discipline.",
    ),
    "FT/IM": (
        "Operations Producer (Dual Initiator: Follow Thru leading Implementor)",
        "You map out disciplined production sequences and execute them with hands-on durability. You excel at turning complex physical workflows into reliable, high-quality output.",
    ),
    "IM/FT": (
        "Master Fabricator (Dual Initiator: Implementor leading Follow Thru)",
        "You lead with tangible craftsmanship and back it with consistent, methodical process control. Every physical deliverable you produce is built to last and cleanly repeatable.",
    ),
    "QS/IM": (
        "Venture Prototyper (Dual Initiator: Quick Start leading Implementor)",
        "You invent bold ideas on the fly and immediately build physical prototypes to test them in the real world. You thrive in fast-moving environments where concrete experimentation beats theory.",
    ),
    "IM/QS": (
        "Hands-On Pioneer (Dual Initiator: Implementor leading Quick Start)",
        "You dive directly into tangible challenges and improvise creative physical solutions under pressure. You bring practical ingenuity and real-world grit to uncharted territory.",
    ),
    "Mediator": (
        "Balanced Mediator (Accommodating Across All Four Modes)",
        "You operate smoothly in the middle zones across all four Action Modes without forcing any single extreme. Your natural advantage is versatility—translating between detail-heavy specialists, structured planners, rapid innovators, and hands-on builders to keep teams aligned.",
    ),
    "Transition": (
        "In Transition (Conflicting Conative Signals Detected)",
        "Your responses show flat overall totals combined with high internal contradiction across parallel halves of the index. Rather than reflecting a fixed style, this pattern typically signals external pressure, role strain, or answering based on how you feel expected to behave.",
    ),
}


ARROW_STEP_TEMPLATES: dict[tuple[str, str], str] = {
    ("FF", "Initiate"): "Start by gathering verified facts, historical benchmarks, and exact criteria before committing.",
    ("FF", "ReAct"): "Review the essential data and clarify key definitions without stalling in excessive research.",
    ("FF", "CounterAct"): "Keep information gathering lean—rely on top-line summaries and move quickly past minor details.",
    ("FT", "Initiate"): "Lay out a clean, sequential system with defined milestones and clear dependencies.",
    ("FT", "ReAct"): "Keep a practical schedule in place while staying ready to adjust steps as realities shift.",
    ("FT", "CounterAct"): "Stay agile—skip rigid templates and adapt your sequence dynamically as new signals arrive.",
    ("QS", "Initiate"): "Generate bold options, test an early version quickly, and use urgency to build momentum.",
    ("QS", "ReAct"): "Refine existing approaches with targeted improvements rather than starting from a blank slate.",
    ("QS", "CounterAct"): "Stabilize the situation first—filter out unnecessary risk and protect proven foundations.",
    ("IM", "Initiate"): "Make it tangible early—build a physical sample, live demo, or concrete hands-on output.",
    ("IM", "ReAct"): "Check real-world usability directly and step in with practical fixes when needed.",
    ("IM", "CounterAct"): "Keep execution conceptual or digital and delegate heavy hands-on fabrication.",
}


def build_interpretation(result: ScoreResult) -> InterpretationReport:
    scores = result.mo_dict
    arrow = result.metadata.get("arrow_sequence") or action_arrow_sequence(
        result.ff, result.ft, result.qs, result.im
    )

    adv_key = "Transition" if result.is_transition else result.natural_advantage
    archetype_title, archetype_summary = ARCHETYPE_LIBRARY.get(
        adv_key, ARCHETYPE_LIBRARY["Mediator"]
    )

    transition_notice = ""
    if result.is_transition:
        transition_notice = (
            "Standard profile coaching is paused because Stage 2 diagnostics flagged contradictory responses "
            "(Split-Half r = {r}, Half Discrepancy = {d}). This commonly occurs during career shifts, high stress, "
            "or when answering for a specific job role instead of pure instinct. Re-take the 36 questions when relaxed "
            "and answer strictly from 'If I were free to be myself'."
        ).format(
            r=result.metadata.get("split_half_r", "N/A"),
            d=result.metadata.get("half_discrepancy", "N/A"),
        )

    mode_narratives: list[ModeNarrative] = []
    for mode in ACTION_MODES:
        val = scores[mode]
        zone = get_zone(val)
        entry = MODE_ZONE_LIBRARY[(mode, zone)]
        mode_narratives.append(
            ModeNarrative(
                mode=mode,
                mode_name=MODE_FULL_NAMES[mode],
                score=val,
                zone=zone,
                strength=result.strengths[mode],
                erg=result.ergs[mode],
                headline=entry["headline"],
                natural_drive=entry["natural_drive"],
                friction_trigger=entry["friction_trigger"],
                actionable_tip=entry["actionable_tip"],
            )
        )

    step_roles = ["1. Lead With", "2. Reinforce With", "3. Balance With", "4. Conserve Energy On"]
    arrow_steps: list[tuple[str, str]] = []
    for idx, mode in enumerate(arrow):
        val = scores[mode]
        zone = get_zone(val)
        label = f"{step_roles[idx]} {MODE_FULL_NAMES[mode]} ({val} — {result.strengths[mode]})"
        arrow_steps.append((label, ARROW_STEP_TEMPLATES[(mode, zone)]))

    dos: list[str] = []
    donts: list[str] = []

    if result.is_transition:
        dos = [
            "Pause major role or workflow changes based on this single run until you complete a calm retake.",
            "Compare your Odd-Half vs. Even-Half choices on the Diagnostics tab to spot where workplace pressure crept in.",
            "Answer future runs rapidly on first gut instinct rather than over-thinking how you 'should' respond.",
        ]
        donts = [
            "Do not treat flat scores caused by contradicting answers as a permanent Mediator profile.",
            "Do not force yourself into an initiating style that drains your energy just to satisfy external expectations.",
        ]
    else:
        for mn in mode_narratives:
            if mn.zone == "Initiate":
                dos.append(f"Leverage {mn.mode_name} ({mn.strength}): {mn.actionable_tip}")
                donts.append(f"Avoid {mn.mode_name} friction: {mn.friction_trigger}")
            elif mn.zone == "CounterAct":
                dos.append(f"Protect your {mn.mode_name} ({mn.strength}) bandwidth: {mn.actionable_tip}")
                donts.append(f"Do not get trapped in {mn.mode_name} overload: {mn.friction_trigger}")

        if not dos:
            dos = [
                "Position yourself as a bridge between specialists with opposing work styles.",
                "Clarify which Action Mode a project needs most before diving in so your versatility stays focused.",
                "Protect dedicated recovery time—accommodating across all four modes still expends real mental energy.",
            ]
            donts = [
                "Avoid taking on extreme single-mode roles (purely rigid bureaucracy or pure high-stakes speculation) without balanced support.",
                "Do not let louder Initiators pull you away from your natural mediating judgment.",
            ]

    return InterpretationReport(
        archetype_title=archetype_title,
        archetype_summary=archetype_summary,
        is_transition=result.is_transition,
        transition_notice=transition_notice,
        arrow_steps=arrow_steps,
        mode_narratives=mode_narratives,
        dos=dos[:4],
        donts=donts[:4],
    )
