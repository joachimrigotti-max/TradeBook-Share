from __future__ import annotations

import re
from typing import Any

from core.assessments.mini_ipip import ensure_normed_mini_ipip
from core.models import ScoreResult

GRADE_TO_NUM: dict[str, int] = {"A": 3, "B": 2, "C": 1}
GRADE_COLORS: dict[str, str] = {"A": "#16a34a", "B": "#d97706", "C": "#dc2626"}

LEAK_CATEGORY_LABELS: dict[str, str] = {
    "revenge_tilt": "Post-Loss Tilt & Revenge Entries",
    "euphoria_oversize": "Post-Win Euphoria & Oversizing",
    "hesitation_paralysis": "Hesitation, Freezing & Entry Doubt",
    "disposition_bias": "Cutting Winners Early / Holding Losers",
    "boredom_overtrading": "Boredom, Chasing & Overtrading",
    "system_drift": "System Tinkering & Routine/Checklist Drift",
    "risk_discipline": "Stop-Loss & Position Sizing Rule Breaks",
    "execution_excellence": "Peak A-Game Execution",
    "custom_other": "Custom / Uncategorized Behavior",
}

VALID_LEAK_TAGS: tuple[str, ...] = (
    "revenge_tilt",
    "euphoria_oversize",
    "hesitation_paralysis",
    "disposition_bias",
    "boredom_overtrading",
    "system_drift",
    "risk_discipline",
)

_TAG_PREFIX_RE = re.compile(r"^\s*\[([a-zA-Z0-9_]+)\]\s*(.+?)\s*$")


def infer_leak_category(text: str, grade: str = "B") -> str:
    if grade == "A":
        return "execution_excellence"
    low = text.lower()
    if any(k in low for k in ("cut a valid", "winner early", "disposition", "hoping for breakeven", "widened stop", "loss-frame")):
        return "disposition_bias"
    if any(k in low for k in ("revenge", "tilt", "anger", "frustration", "spiral", "breakeven", "red trade", "high nu", "high n")):
        return "revenge_tilt"
    if any(k in low for k in ("euphori", "winning streak", "green streak", "overconfiden", "high pu")):
        return "euphoria_oversize"
    if any(k in low for k in ("hesitat", "second-guess", "over-analyz", "freez", "extra confirmation", "high ff", "high lambda", "loss fear")):
        return "hesitation_paralysis"
    if any(k in low for k in ("boredom", "impatienc", "restless", "stimulation", "excitement", "overtrad", "marginal", "chasing", "high qs", "high ss", "high e")):
        return "boredom_overtrading"
    if any(k in low for k in ("tinker", "unverified ideas", "drifted", "routine", "checklist", "logging", "preparation", "high o", "low ft", "low c")):
        return "system_drift"
    if any(k in low for k in ("stop-loss", "oversiz", "daily loss", "blindspot", "leverage", "speculative", "before defining", "high lpm")):
        return "risk_discipline"
    return "custom_other"


def parse_abc_editor_line(line: str, grade: str) -> dict[str, str] | None:
    stripped = line.strip()
    if not stripped:
        return None
    m = _TAG_PREFIX_RE.match(stripped)
    if m:
        tag = m.group(1).strip().lower()
        body = m.group(2).strip()
        if tag in LEAK_CATEGORY_LABELS:
            return {"text": body, "category": tag}
        return {"text": body, "category": infer_leak_category(body, grade)}
    return {"text": stripped, "category": infer_leak_category(stripped, grade)}


def normalize_abc_item(item: Any, grade: str = "B") -> dict[str, str]:
    if isinstance(item, dict):
        text = str(item.get("text", "")).strip()
        cat = str(item.get("category", "")).strip().lower()
        if cat not in LEAK_CATEGORY_LABELS:
            cat = infer_leak_category(text, grade)
        return {"text": text, "category": cat}
    parsed = parse_abc_editor_line(str(item), grade)
    if parsed is not None:
        return parsed
    return {"text": "", "category": "execution_excellence" if grade == "A" else "custom_other"}


def normalize_abc_map(raw_map: dict[str, Any]) -> dict[str, dict[str, list[dict[str, str]]]]:
    out: dict[str, dict[str, list[dict[str, str]]]] = {}
    for g in ("A", "B", "C"):
        out[g] = {}
        for dom in ("mental", "tactical"):
            items = raw_map.get(g, {}).get(dom, [])
            norm_list: list[dict[str, str]] = []
            seen: set[str] = set()
            for it in items:
                norm = normalize_abc_item(it, g)
                if norm["text"] and norm["text"] not in seen:
                    seen.add(norm["text"])
                    norm_list.append(norm)
            out[g][dom] = norm_list
    return out


DEFAULT_ABC_MAP: dict[str, dict[str, list[dict[str, str]]]] = {
    "A": {
        "mental": [
            {"text": "Calm, detached, and objective under live risk", "category": "execution_excellence"},
            {"text": "Patiently waiting for clean confirmation without boredom", "category": "execution_excellence"},
            {"text": "Accepting defined risk before entering", "category": "execution_excellence"},
            {"text": "Focused on process execution rather than P&L", "category": "execution_excellence"},
        ],
        "tactical": [
            {"text": "Executed only A+ playbook setups at planned locations", "category": "execution_excellence"},
            {"text": "Respected exact stop-loss and invalidation levels", "category": "execution_excellence"},
            {"text": "Held winners cleanly to pre-defined targets", "category": "execution_excellence"},
            {"text": "Completed pre-session plan and sizing checks", "category": "execution_excellence"},
        ],
    },
    "B": {
        "mental": [
            {"text": "Watching P&L ticks instead of structure", "category": "revenge_tilt"},
            {"text": "Mild hesitation or second-guessing valid entries", "category": "hesitation_paralysis"},
            {"text": "Subtle impatience or boredom during slow stretches", "category": "boredom_overtrading"},
            {"text": "Feeling slight urgency to make back a small loss", "category": "revenge_tilt"},
        ],
        "tactical": [
            {"text": "Entered slightly early or late (chasing a few ticks)", "category": "boredom_overtrading"},
            {"text": "Cut a valid winner early out of nervousness", "category": "disposition_bias"},
            {"text": "Took a marginal B-grade setup out of boredom", "category": "boredom_overtrading"},
            {"text": "Skipped or rushed pre-session preparation", "category": "system_drift"},
        ],
    },
    "C": {
        "mental": [
            {"text": "Active tilt, anger, or frustration after a stop-out", "category": "revenge_tilt"},
            {"text": "Euphoric overconfidence after a big winning streak", "category": "euphoria_oversize"},
            {"text": "Forcing a directional bias despite clear invalidation", "category": "revenge_tilt"},
            {"text": "Desperation to get back to breakeven today", "category": "revenge_tilt"},
        ],
        "tactical": [
            {"text": "Revenge-entered immediately after a loss", "category": "revenge_tilt"},
            {"text": "Moved or removed a stop-loss on a losing position", "category": "risk_discipline"},
            {"text": "Oversized beyond max risk or broke daily loss limit", "category": "risk_discipline"},
            {"text": "Overtraded rapidly without a valid setup", "category": "boredom_overtrading"},
        ],
    },
}


def build_personalized_abc_map(
    kolbe_result: ScoreResult | None = None,
    mini_ipip_scored: dict[str, Any] | None = None,
    risk_scored: dict[str, Any] | None = None,
    behavioral_scored: dict[str, Any] | None = None,
) -> dict[str, dict[str, list[dict[str, str]]]]:
    abc = normalize_abc_map(DEFAULT_ABC_MAP)

    def _add(grade: str, domain: str, text: str, category: str) -> None:
        if not any(x["text"] == text for x in abc[grade][domain]):
            abc[grade][domain].append({"text": text, "category": category})

    normed_ipip = ensure_normed_mini_ipip(mini_ipip_scored) if mini_ipip_scored else None
    bands = normed_ipip["bands"] if normed_ipip else {}
    r_bands = (risk_scored or {}).get("bands", {})
    r_der = (risk_scored or {}).get("derived", {})
    b_sc = (behavioral_scored or {}).get("scores", {})

    if kolbe_result is not None:
        if kolbe_result.qs >= 7:
            _add("B", "mental", "Restlessness during range-bound or slow conditions (High QS)", "boredom_overtrading")
            _add("C", "tactical", "Impulsive rapid-fire entries without full checklist (High QS)", "boredom_overtrading")
        if kolbe_result.ff >= 7:
            _add("B", "mental", "Over-analyzing conflicting data and freezing at entry (High FF)", "hesitation_paralysis")
            _add("B", "tactical", "Missed valid setup while waiting for extra confirmation (High FF)", "hesitation_paralysis")
        if kolbe_result.ft <= 3:
            _add("B", "tactical", "Skipped routine checklist or post-session logging (Low FT)", "system_drift")
        if kolbe_result.ft >= 7 and bands.get("O") == "High":
            _add("B", "tactical", "Tinkered with rules or indicators mid-session (High FT + High O)", "system_drift")

    if bands:
        if bands.get("N") == "High":
            _add("B", "mental", "Heightened tension or P&L anxiety after first red trade (High N)", "revenge_tilt")
            _add("C", "mental", "Emotional spiral or revenge mindset following a stop-out (High N)", "revenge_tilt")
        if bands.get("C") == "Low":
            _add("B", "tactical", "Drifted from written sizing or routine rules (Low C)", "system_drift")
        if bands.get("E") == "High":
            _add("B", "mental", "Seeking action or stimulation during dead periods (High E)", "boredom_overtrading")
        if bands.get("O") == "High":
            _add("B", "tactical", "Testing unverified ideas live instead of sticking to playbook (High O)", "system_drift")

    if r_bands:
        if r_bands.get("NU") == "High":
            _add("C", "tactical", "Immediate revenge entry within minutes of a stop-out (High NU)", "revenge_tilt")
        if r_bands.get("PU") == "High":
            _add("C", "tactical", "Oversized position immediately after a green streak (High PU)", "euphoria_oversize")
        if r_bands.get("LPM") == "High":
            _add("B", "tactical", "Clicked into entry before defining exact stop-loss (High LPM)", "risk_discipline")
        if r_bands.get("SS") == "High":
            _add("B", "mental", "Chasing high-volatility spikes for excitement (High SS)", "boredom_overtrading")
        if r_der.get("tail_risk_blindspot"):
            _add("C", "tactical", "Took high-leverage speculative punt underestimating tail risk (Blindspot)", "risk_discipline")

    if b_sc:
        if float(b_sc.get("gain_early_cut_pct", 0.0)) >= 50.0:
            _add("B", "tactical", "Locked in modest winner before structural target (Disposition)", "disposition_bias")
        if float(b_sc.get("loss_gamble_pct", 0.0)) >= 50.0:
            _add("C", "tactical", "Held losing trade past stop hoping for breakeven (Loss-Frame Gamble)", "disposition_bias")
        if float(b_sc.get("loss_aversion_lambda", 0.0)) >= 2.2:
            _add("B", "mental", "Hesitated on valid +EV entry out of loss fear (High Lambda)", "hesitation_paralysis")

    return abc


def grade_domain(a_checked: list[Any], b_checked: list[Any], c_checked: list[Any]) -> str:
    if c_checked:
        return "C"
    if b_checked:
        return "B"
    return "A"


def grade_abc_session(checked: dict[str, dict[str, list[Any]]]) -> dict[str, str]:
    m_grade = grade_domain(
        checked.get("A", {}).get("mental", []),
        checked.get("B", {}).get("mental", []),
        checked.get("C", {}).get("mental", []),
    )
    t_grade = grade_domain(
        checked.get("A", {}).get("tactical", []),
        checked.get("B", {}).get("tactical", []),
        checked.get("C", {}).get("tactical", []),
    )
    overall = min((m_grade, t_grade), key=lambda g: GRADE_TO_NUM[g])
    return {
        "mental_grade": m_grade,
        "tactical_grade": t_grade,
        "overall_grade": overall,
    }


def summarize_abc_logs(logs: list[dict[str, Any]]) -> dict[str, Any]:
    total = len(logs)
    if total == 0:
        return {
            "total": 0,
            "a_pct": 0.0,
            "b_pct": 0.0,
            "c_pct": 0.0,
            "top_leaks": [],
        }

    counts = {"A": 0, "B": 0, "C": 0}
    leak_freq: dict[str, int] = {}

    for log in logs:
        og = str(log.get("overall_grade", "A"))
        if og in counts:
            counts[og] += 1
        chk = log.get("checked", {})
        for g in ("B", "C"):
            for dom in ("mental", "tactical"):
                for raw_item in chk.get(g, {}).get(dom, []):
                    norm = normalize_abc_item(raw_item, g)
                    key = f"[{g}-{dom[0].upper()}] {norm['text']}"
                    leak_freq[key] = leak_freq.get(key, 0) + 1

    top_leaks = sorted(leak_freq.items(), key=lambda kv: (-kv[1], kv[0]))[:5]
    return {
        "total": total,
        "a_pct": round(100.0 * counts["A"] / total, 1),
        "b_pct": round(100.0 * counts["B"] / total, 1),
        "c_pct": round(100.0 * counts["C"] / total, 1),
        "top_leaks": top_leaks,
    }
