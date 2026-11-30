from __future__ import annotations

import re
import traceback
import weakref

from PySide6.QtCore import QEvent, QObject, Qt, QTimer
from PySide6.QtWidgets import (
    QBoxLayout,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLayout,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

import database
from performance import perf_data

_BRIDGE_LISTENERS: list[weakref.ref] = []

_DATE_TIME_RE = re.compile(r"\b(\d{4}-\d{2}-\d{2}\s+\d{2}:\d{2})\b")

_TONE_STYLES = {
    "green": ("rgba(48,209,88,0.14)", "#6EE794", "rgba(48,209,88,0.36)"),
    "amber": ("rgba(255,159,10,0.14)", "#FFD60A", "rgba(255,159,10,0.38)"),
    "red": ("rgba(255,69,58,0.14)", "#FF6961", "rgba(255,69,58,0.38)"),
    "blue": ("rgba(10,132,255,0.14)", "#64D2FF", "rgba(10,132,255,0.38)"),
    "neutral": ("rgba(255,255,255,0.05)", "#A1A6B4", "rgba(255,255,255,0.12)"),
}


def notify_telemetry_changed() -> None:
    """Notify any mounted Journal telemetry bridges to re-query SQLite immediately."""
    alive: list[weakref.ref] = []
    for ref in _BRIDGE_LISTENERS:
        obj = ref()
        if obj is not None:
            alive.append(ref)
            try:
                obj.schedule_refresh()
            except Exception:
                pass
    _BRIDGE_LISTENERS[:] = alive


def _ensure_ideal_columns() -> None:
    try:
        with database.get_conn() as conn:
            cols = {r[1] for r in conn.execute("PRAGMA table_info(trades)").fetchall()}
            for cname in ("ideal_entry_price", "ideal_stop_loss", "ideal_exit_price"):
                if cname not in cols:
                    conn.execute(f"ALTER TABLE trades ADD COLUMN {cname} REAL")
    except Exception:
        pass


def _to_float(val) -> float | None:
    if val is None or val == "":
        return None
    try:
        return float(val)
    except Exception:
        return None


def _price_unit_and_scale(symbol: str) -> tuple[str, float]:
    sym = (symbol or "").strip().upper()
    fx_quotes = ("USD", "GBP", "EUR", "AUD", "NZD", "CAD", "CHF")
    if len(sym) == 6 and sym.endswith("JPY"):
        return "pips", 100.0
    if len(sym) == 6 and sym[:3] in fx_quotes and sym[3:] in fx_quotes:
        return "pips", 10000.0
    return "pts", 1.0


def format_unit_value(val: float, unit: str) -> str:
    s = f"{abs(val):.2f}".rstrip("0").rstrip(".")
    return f"{s} {unit}"


def compute_trade_slippage(trade: dict) -> dict:
    """
    Compute direction-aware Entry, Stop, and Exit deltas vs. Ideal structural prices.
    Returns structured dicts for each available leg plus raw signed edge values in pts/pips.
    """
    sym = str(trade.get("symbol") or "")
    is_long = str(trade.get("direction") or "Long").strip().lower() != "short"
    unit, scale = _price_unit_and_scale(sym)

    my_e = _to_float(trade.get("entry_price"))
    id_e = _to_float(trade.get("ideal_entry_price"))
    my_s = _to_float(trade.get("stop_loss"))
    id_s = _to_float(trade.get("ideal_stop_loss"))
    my_x = _to_float(trade.get("exit_price"))
    id_x = _to_float(trade.get("ideal_exit_price"))

    out: dict = {"unit": unit, "entry": None, "stop": None, "exit": None}

    if my_e is not None and id_e is not None:
        edge = ((id_e - my_e) if is_long else (my_e - id_e)) * scale
        if abs(edge) < 1e-6:
            out["entry"] = {"val": 0.0, "text": "Entry: Exact", "tone": "green"}
        elif edge > 0:
            out["entry"] = {"val": edge, "text": f"Entry: +{format_unit_value(edge, unit)}", "tone": "green"}
        else:
            out["entry"] = {"val": edge, "text": f"Entry: -{format_unit_value(edge, unit)}", "tone": "amber"}

    if my_s is not None and id_s is not None:
        wider = ((id_s - my_s) if is_long else (my_s - id_s)) * scale
        if abs(wider) < 1e-6:
            out["stop"] = {"val": 0.0, "text": "Stop: Exact", "tone": "green"}
        elif wider > 0:
            out["stop"] = {"val": wider, "text": f"Stop: +{format_unit_value(wider, unit)} wider", "tone": "red"}
        else:
            out["stop"] = {"val": wider, "text": f"Stop: -{format_unit_value(wider, unit)} tighter", "tone": "amber"}

    if my_x is not None and id_x is not None:
        edge = ((my_x - id_x) if is_long else (id_x - my_x)) * scale
        if abs(edge) < 1e-6:
            out["exit"] = {"val": 0.0, "text": "Exit: Exact", "tone": "green"}
        elif edge > 0:
            out["exit"] = {"val": edge, "text": f"Exit: +{format_unit_value(edge, unit)}", "tone": "green"}
        else:
            out["exit"] = {"val": edge, "text": f"Exit: -{format_unit_value(edge, unit)} left", "tone": "amber"}

    return out


def get_day_telemetry(session_date: str) -> dict:
    """Return joined Daily Readiness + latest Go/No-Go run for a YYYY-MM-DD session date."""
    perf_data.init_performance_schema()
    sdate = (session_date or "").strip()[:10]
    if not sdate:
        return {"session_date": "", "logged": False}

    rec = perf_data.get_daily_readiness(sdate)
    gng = perf_data.get_latest_assessment_run("go_nogo", session_date=sdate)
    gng_m = (gng.get("metrics") or {}) if gng else {}

    logged = bool(rec is not None or gng is not None)
    return {
        "session_date": sdate,
        "logged": logged,
        "risk_mode": str(rec.get("risk_mode") or "") if rec else "",
        "sleep_state": str(rec.get("sleep_state") or "") if rec else "",
        "energy_state": str(rec.get("energy_state") or "") if rec else "",
        "stress_state": str(rec.get("stress_state") or "") if rec else "",
        "baggage": list(rec.get("baggage") or []) if rec else [],
        "process_focus": str(rec.get("process_focus") or "") if rec else "",
        "eod_lowest_state": str(rec.get("eod_lowest_state") or "") if rec else "",
        "eod_focus_result": str(rec.get("eod_focus_result") or "") if rec else "",
        "go_nogo_summary": str(gng.get("score_summary") or "") if gng else "",
        "go_nogo_flag": str(gng_m.get("readiness_flag") or "") if gng_m else "",
        "go_nogo_rt_ms": gng_m.get("median_rt_ms"),
        "go_nogo_fa": gng_m.get("false_alarms"),
    }


def _risk_tone(risk_mode: str) -> str:
    if risk_mode == "Full Size":
        return "green"
    if risk_mode == "Reduced Risk":
        return "amber"
    if risk_mode == "Observe Only":
        return "blue"
    return "neutral"


def _gng_tone(flag: str) -> str:
    if flag == "Sharp":
        return "green"
    if flag == "Caution":
        return "amber"
    if flag in ("Elevated Impulsivity", "Sluggish"):
        return "red"
    return "neutral"


def _make_pill(text: str, tone: str = "neutral", compact: bool = False) -> QLabel:
    bg, fg, bd = _TONE_STYLES.get(tone, _TONE_STYLES["neutral"])
    pad = "2px 7px" if compact else "3px 9px"
    fpx = 10 if compact else 11
    lbl = QLabel(text)
    lbl.setStyleSheet(
        f"QLabel {{ background: {bg}; color: {fg}; border: 1px solid {bd}; "
        f"border-radius: 6px; padding: {pad}; font-size: {fpx}px; font-weight: 700; }}"
    )
    return lbl


def fetch_journal_telemetry_snapshot() -> dict:
    """
    Fast batch query (3 SQL statements total) returning:
      - by_id: {trade_id: {"slippage": ..., "day": ..., "date_time": ...}}
      - by_dt: {date_time_str: [trade_id, ...]}
      - summary: aggregate Entry/Stop/Exit delta stats + readiness coverage
    """
    perf_data.init_performance_schema()
    _ensure_ideal_columns()

    by_id: dict[int, dict] = {}
    by_dt: dict[str, list[int]] = {}
    readiness_by_date: dict[str, dict] = {}
    gng_by_date: dict[str, dict] = {}

    try:
        with database.get_conn() as conn:
            for r in conn.execute("SELECT * FROM daily_readiness").fetchall():
                d = perf_data._decode_readiness_row(r)
                if d and d.get("session_date"):
                    readiness_by_date[str(d["session_date"])] = d

            for r in conn.execute(
                "SELECT * FROM assessment_runs WHERE module_key = 'go_nogo' ORDER BY id ASC"
            ).fetchall():
                d = perf_data._decode_run_row(r)
                if d and d.get("session_date"):
                    gng_by_date[str(d["session_date"])] = d

            trade_rows = conn.execute(
                """
                SELECT id, symbol, direction, date_time, trade_status,
                       entry_price, stop_loss, exit_price,
                       ideal_entry_price, ideal_stop_loss, ideal_exit_price
                FROM trades
                ORDER BY id DESC
                """
            ).fetchall()
    except Exception:
        traceback.print_exc()
        return {"by_id": {}, "by_dt": {}, "summary": {}}

    unit_buckets: dict[str, dict[str, list[float]]] = {
        "pts": {"entry": [], "stop": [], "exit": []},
        "pips": {"entry": [], "stop": [], "exit": []},
    }
    total_trades = 0
    linked_days_trades = 0

    for row in trade_rows:
        tr = dict(row)
        tid = int(tr["id"])
        dt_str = str(tr.get("date_time") or "").strip()
        sdate = dt_str[:10] if len(dt_str) >= 10 else ""
        rec = readiness_by_date.get(sdate)
        gng = gng_by_date.get(sdate)
        gng_m = (gng.get("metrics") or {}) if gng else {}

        day_tel = {
            "session_date": sdate,
            "logged": bool(rec is not None or gng is not None),
            "risk_mode": str(rec.get("risk_mode") or "") if rec else "",
            "sleep_state": str(rec.get("sleep_state") or "") if rec else "",
            "energy_state": str(rec.get("energy_state") or "") if rec else "",
            "stress_state": str(rec.get("stress_state") or "") if rec else "",
            "go_nogo_flag": str(gng_m.get("readiness_flag") or "") if gng_m else "",
            "go_nogo_rt_ms": gng_m.get("median_rt_ms"),
            "go_nogo_fa": gng_m.get("false_alarms"),
        }
        slip = compute_trade_slippage(tr)
        by_id[tid] = {"trade_id": tid, "date_time": dt_str, "symbol": str(tr.get("symbol") or ""), "slippage": slip, "day": day_tel}
        if dt_str:
            by_dt.setdefault(dt_str, []).append(tid)

        is_live = str(tr.get("trade_status") or "Live").strip().lower() == "live"
        if is_live:
            total_trades += 1
            if day_tel["logged"]:
                linked_days_trades += 1
            u = slip["unit"]
            if u in unit_buckets:
                for leg in ("entry", "stop", "exit"):
                    if slip[leg] is not None:
                        unit_buckets[u][leg].append(float(slip[leg]["val"]))

    pts_cnt = sum(len(v) for v in unit_buckets["pts"].values())
    pips_cnt = sum(len(v) for v in unit_buckets["pips"].values())
    primary_u = "pips" if (pips_cnt > pts_cnt) else "pts"
    bkt = unit_buckets[primary_u]

    def _avg(vals: list[float]) -> float | None:
        return (sum(vals) / len(vals)) if vals else None

    summary = {
        "unit": primary_u,
        "entry_avg": _avg(bkt["entry"]),
        "entry_n": len(bkt["entry"]),
        "stop_avg": _avg(bkt["stop"]),
        "stop_n": len(bkt["stop"]),
        "exit_avg": _avg(bkt["exit"]),
        "exit_n": len(bkt["exit"]),
        "total_live": total_trades,
        "linked_live": linked_days_trades,
    }
    return {"by_id": by_id, "by_dt": by_dt, "summary": summary}


class DayReadinessContextStrip(QFrame):
    """Compact read-only Daily Readiness + Go/No-Go telemetry strip displayed inside Trade Review."""

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setObjectName("TradeDayTelemetryStrip")
        self.setStyleSheet(
            "QFrame#TradeDayTelemetryStrip { background: rgba(255,255,255,0.025); "
            "border: 1px solid rgba(255,255,255,0.08); border-radius: 12px; }"
        )
        self._vl = QVBoxLayout(self)
        self._vl.setContentsMargins(14, 10, 14, 10)
        self._vl.setSpacing(6)

        self._top_row = QHBoxLayout()
        self._top_row.setContentsMargins(0, 0, 0, 0)
        self._top_row.setSpacing(8)
        self._vl.addLayout(self._top_row)

        self._sub_lbl = QLabel("")
        self._sub_lbl.setWordWrap(True)
        self._sub_lbl.setStyleSheet("color: #9A9FA9; font-size: 11px; font-weight: 600; background: transparent;")
        self._sub_lbl.hide()
        self._vl.addWidget(self._sub_lbl)

    @staticmethod
    def _clear_layout(layout) -> None:
        while layout.count():
            item = layout.takeAt(0)
            w = item.widget()
            if w is not None:
                w.deleteLater()

    def load_for_date(self, session_date: str) -> None:
        self._clear_layout(self._top_row)
        tel = get_day_telemetry(session_date)
        sdate = tel.get("session_date") or "—"

        hdr = QLabel(f"DAY READINESS  ·  {sdate}")
        hdr.setStyleSheet("color: #8E8E93; font-size: 10px; font-weight: 800; letter-spacing: 0.8px; background: transparent;")
        self._top_row.addWidget(hdr)

        if not tel.get("logged"):
            self._top_row.addWidget(_make_pill("Not logged for this date", "neutral", compact=True))
            self._top_row.addStretch(1)
            self._sub_lbl.hide()
            return

        rm = tel.get("risk_mode") or ""
        if rm:
            self._top_row.addWidget(_make_pill(rm, _risk_tone(rm), compact=True))

        phys = []
        if tel.get("sleep_state"):
            phys.append(f"Sleep: {tel['sleep_state']}")
        if tel.get("energy_state"):
            phys.append(f"Energy: {tel['energy_state']}")
        if tel.get("stress_state"):
            phys.append(f"Stress: {tel['stress_state']}")
        if phys:
            has_bad = any(x in ("Compromised", "Low", "Heavy") for x in (tel.get("sleep_state"), tel.get("energy_state"), tel.get("stress_state")))
            self._top_row.addWidget(_make_pill(" · ".join(phys), "amber" if has_bad else "neutral", compact=True))

        if tel.get("go_nogo_rt_ms"):
            fa = int(tel.get("go_nogo_fa") or 0)
            flag = tel.get("go_nogo_flag") or ""
            gtxt = f"Go/No-Go: {tel['go_nogo_rt_ms']}ms · {fa} FA"
            self._top_row.addWidget(_make_pill(gtxt, _gng_tone(flag), compact=True))

        if tel.get("eod_lowest_state"):
            eg = tel["eod_lowest_state"]
            etone = "green" if eg == "A-Game" else ("red" if eg == "C-Game" else "amber")
            self._top_row.addWidget(_make_pill(f"Day: {eg}", etone, compact=True))

        self._top_row.addStretch(1)

        sub_parts = []
        if tel.get("process_focus"):
            sub_parts.append(f"Focus: {tel['process_focus']}")
        bag = [b for b in (tel.get("baggage") or []) if b != "Clear & Detached"]
        if bag:
            sub_parts.append(f"Carryover: {', '.join(bag)}")
        if sub_parts:
            self._sub_lbl.setText("   ·   ".join(sub_parts))
            self._sub_lbl.show()
        else:
            self._sub_lbl.hide()


class _JournalTelemetrySummaryBar(QFrame):
    """Replaces legacy Strategy (Perfect) metrics on Trading Journal with real Entry/Stop/Exit vs. Ideal telemetry."""

    def __init__(self, on_open_perf_cb, parent: QWidget | None = None):
        super().__init__(parent)
        self._on_open_perf = on_open_perf_cb
        self.setObjectName("JournalTelemetrySummaryBar")
        self.setStyleSheet(
            "QFrame#JournalTelemetrySummaryBar { background: rgba(255,255,255,0.025); "
            "border: 1px solid rgba(255,255,255,0.08); border-radius: 11px; }"
        )
        self._hl = QHBoxLayout(self)
        self._hl.setContentsMargins(14, 7, 12, 7)
        self._hl.setSpacing(10)

    @staticmethod
    def _clear_layout(layout) -> None:
        while layout.count():
            item = layout.takeAt(0)
            w = item.widget()
            if w is not None:
                w.deleteLater()

    def update_summary(self, summary: dict) -> None:
        self._clear_layout(self._hl)
        lbl = QLabel("EXECUTION TELEMETRY")
        lbl.setStyleSheet("color: #8E8E93; font-size: 10px; font-weight: 800; letter-spacing: 0.8px; background: transparent;")
        self._hl.addWidget(lbl)

        unit = summary.get("unit") or "pts"
        e_avg, e_n = summary.get("entry_avg"), int(summary.get("entry_n") or 0)
        s_avg, s_n = summary.get("stop_avg"), int(summary.get("stop_n") or 0)
        x_avg, x_n = summary.get("exit_avg"), int(summary.get("exit_n") or 0)

        if e_n == 0 and s_n == 0 and x_n == 0:
            hint = QLabel("Add Ideal Entry / Stop / Exit in Trade Review to track execution drift")
            hint.setStyleSheet("color: #6E727D; font-size: 12px; font-weight: 500; background: transparent;")
            self._hl.addWidget(hint)
        else:
            if e_avg is not None:
                if abs(e_avg) < 1e-6:
                    self._hl.addWidget(_make_pill(f"Avg Entry Δ: Exact ({e_n})", "green", compact=True))
                elif e_avg > 0:
                    self._hl.addWidget(_make_pill(f"Avg Entry Δ: +{format_unit_value(e_avg, unit)} ({e_n})", "green", compact=True))
                else:
                    self._hl.addWidget(_make_pill(f"Avg Entry Δ: -{format_unit_value(e_avg, unit)} ({e_n})", "amber", compact=True))
            if s_avg is not None:
                if abs(s_avg) < 1e-6:
                    self._hl.addWidget(_make_pill(f"Avg Stop Δ: Exact ({s_n})", "green", compact=True))
                elif s_avg > 0:
                    self._hl.addWidget(_make_pill(f"Avg Stop Δ: +{format_unit_value(s_avg, unit)} wider ({s_n})", "red", compact=True))
                else:
                    self._hl.addWidget(_make_pill(f"Avg Stop Δ: -{format_unit_value(s_avg, unit)} tighter ({s_n})", "amber", compact=True))
            if x_avg is not None:
                if abs(x_avg) < 1e-6:
                    self._hl.addWidget(_make_pill(f"Avg Exit Δ: Exact ({x_n})", "green", compact=True))
                elif x_avg > 0:
                    self._hl.addWidget(_make_pill(f"Avg Exit Δ: +{format_unit_value(x_avg, unit)} ({x_n})", "green", compact=True))
                else:
                    self._hl.addWidget(_make_pill(f"Avg Exit Δ: -{format_unit_value(x_avg, unit)} left ({x_n})", "amber", compact=True))

        self._hl.addStretch(1)

        tot = int(summary.get("total_live") or 0)
        lnk = int(summary.get("linked_live") or 0)
        btn_r = QPushButton(f"Readiness Linked: {lnk}/{tot}" if tot > 0 else "Daily Readiness")
        btn_r.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_r.setToolTip("Open Performance -> Daily Readiness")
        btn_r.setStyleSheet(
            "QPushButton { background: rgba(10,132,255,0.12); color: #64D2FF; border: 1px solid rgba(10,132,255,0.32); "
            "border-radius: 7px; padding: 3px 10px; font-size: 11px; font-weight: 700; }"
            "QPushButton:hover { background: rgba(10,132,255,0.24); color: #FFFFFF; }"
        )
        btn_r.clicked.connect(self._on_open_perf)
        try:
            pending_cnt = len(database.get_pending_review_trade_ids())
            today_rec = perf_data.get_today_readiness()
            eod_done = bool(today_rec and (today_rec.get("eod_focus_result") or today_rec.get("eod_lowest_state")))
            if pending_cnt == 0 and not eod_done:
                btn_eod = QPushButton("Complete 20s EOD Closeout ›")
                btn_eod.setCursor(Qt.CursorShape.PointingHandCursor)
                btn_eod.setToolTip("Review queue is clear — jump straight to your 20-second End-of-Day Closeout")
                btn_eod.setStyleSheet(
                    "QPushButton { background: rgba(48,209,88,0.16); color: #6EE794; border: 1px solid rgba(48,209,88,0.40); "
                    "border-radius: 7px; padding: 3px 10px; font-size: 11px; font-weight: 700; }"
                    "QPushButton:hover { background: rgba(48,209,88,0.28); color: #FFFFFF; }"
                )
                btn_eod.clicked.connect(self._on_open_perf)
                self._hl.addWidget(btn_eod)
        except Exception:
            pass
        self._hl.addWidget(btn_r)


class _TradeCardTelemetryStrip(QWidget):
    """Non-blocking row of Readiness + Entry/Stop/Exit slippage pills stamped onto each Journal Trade Card."""

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setObjectName("TradeCardTelemetryStrip")
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.setStyleSheet("background: transparent;")
        self._hl = QHBoxLayout(self)
        self._hl.setContentsMargins(0, 4, 0, 2)
        self._hl.setSpacing(6)

    @staticmethod
    def _clear_layout(layout) -> None:
        while layout.count():
            item = layout.takeAt(0)
            w = item.widget()
            if w is not None:
                w.deleteLater()

    def set_telemetry(self, item: dict) -> None:
        self._clear_layout(self._hl)
        day = item.get("day") or {}
        slip = item.get("slippage") or {}

        pills: list[tuple[str, str]] = []
        if day.get("risk_mode"):
            pills.append((day["risk_mode"], _risk_tone(day["risk_mode"])))
        if day.get("go_nogo_rt_ms"):
            fa = int(day.get("go_nogo_fa") or 0)
            pills.append((f"Go/No-Go: {day['go_nogo_rt_ms']}ms · {fa} FA", _gng_tone(day.get("go_nogo_flag") or "")))
        for leg in ("entry", "stop", "exit"):
            d = slip.get(leg)
            if d is not None:
                pills.append((d["text"], d["tone"]))

        if not pills:
            self.hide()
            return

        for txt, tone in pills:
            p = _make_pill(txt, tone, compact=True)
            p.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
            self._hl.addWidget(p)
        self._hl.addStretch(1)
        self.show()


class JournalTelemetryBridge(QObject):
    """
    Mounts cleanly onto Trading Journal without fragile edits to journal_view.py:
      1. Adds the Execution Telemetry summary bar (Avg Entry/Stop/Exit vs. Ideal + Readiness Linked).
      2. Stamps compact Readiness + Slippage pills onto each matching Trade Card automatically.
    """

    def __init__(self, journal_view: QWidget, on_open_perf_cb):
        super().__init__(journal_view)
        self._journal = journal_view
        self._on_open_perf = on_open_perf_cb
        self._summary_bar: _JournalTelemetrySummaryBar | None = None
        self._watched_containers: set[int] = set()
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(80)
        self._timer.timeout.connect(self.refresh_now)

        _BRIDGE_LISTENERS.append(weakref.ref(self))
        self._mount_summary_bar()
        self._attach_watchers()
        self.schedule_refresh()

    def _mount_summary_bar(self) -> None:
        lay = self._journal.layout()
        if not isinstance(lay, QVBoxLayout):
            return
        self._summary_bar = _JournalTelemetrySummaryBar(self._on_open_perf, parent=self._journal)
        insert_idx = 1 if lay.count() >= 2 else 0
        for i in range(min(lay.count(), 4)):
            it = lay.itemAt(i)
            w = it.widget() if it else None
            if w is not None and w.isHidden():
                insert_idx = min(lay.count(), i + 2)
                break
        lay.insertWidget(insert_idx, self._summary_bar)

    def _attach_watchers(self) -> None:
        self._journal.installEventFilter(self)
        for sa in self._journal.findChildren(QScrollArea):
            cw = sa.widget()
            if cw is not None and id(cw) not in self._watched_containers:
                self._watched_containers.add(id(cw))
                cw.installEventFilter(self)

    def eventFilter(self, obj, event):
        et = event.type()
        if et in (QEvent.Type.Show, QEvent.Type.ChildAdded):
            self.schedule_refresh()
        return super().eventFilter(obj, event)

    def schedule_refresh(self) -> None:
        if not self._timer.isActive():
            self._timer.start()

    def _extract_card_trade_id(self, card: QFrame, by_id: dict[int, dict], by_dt: dict[str, list[int]]) -> int | None:
        for attr in ("trade_id", "_trade_id"):
            val = getattr(card, attr, None)
            if isinstance(val, int) and val in by_id:
                return val
        tr = getattr(card, "trade", None) or getattr(card, "_trade", None)
        if isinstance(tr, dict) and tr.get("id") in by_id:
            return int(tr["id"])
        prop = card.property("trade_id")
        if isinstance(prop, int) and prop in by_id:
            return prop

        for lbl in card.findChildren(QLabel):
            if lbl.parentWidget() is not None and lbl.parentWidget().objectName() == "TradeCardTelemetryStrip":
                continue
            m = _DATE_TIME_RE.search(lbl.text() or "")
            if m:
                cands = by_dt.get(m.group(1))
                if cands:
                    return cands[0]
        return None

    def refresh_now(self) -> None:
        try:
            self._attach_watchers()
            snap = fetch_journal_telemetry_snapshot()
            if self._summary_bar is not None:
                self._summary_bar.update_summary(snap.get("summary") or {})

            by_id = snap.get("by_id") or {}
            by_dt = snap.get("by_dt") or {}
            if not by_id:
                return

            candidate_cards: list[tuple[QFrame, int]] = []
            for sa in self._journal.findChildren(QScrollArea):
                cw = sa.widget()
                if cw is None:
                    continue
                for fr in cw.findChildren(QFrame):
                    if fr.objectName() in ("JournalTelemetrySummaryBar", "TradeCardTelemetryStrip"):
                        continue
                    if not isinstance(fr.layout(), QVBoxLayout):
                        continue
                    tid = self._extract_card_trade_id(fr, by_id, by_dt)
                    if tid is not None:
                        candidate_cards.append((fr, tid))

            card_set = {c for c, _ in candidate_cards}
            leaf_cards = [
                (c, tid) for c, tid in candidate_cards
                if not any(other is not c and c.isAncestorOf(other) for other in card_set)
            ]

            for card, tid in leaf_cards:
                item = by_id.get(tid)
                if item is None:
                    continue
                strip = card.findChild(_TradeCardTelemetryStrip, "TradeCardTelemetryStrip")
                if strip is None:
                    strip = _TradeCardTelemetryStrip(parent=card)
                    card.layout().addWidget(strip)
                strip.set_telemetry(item)
        except Exception:
            traceback.print_exc()
