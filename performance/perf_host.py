from __future__ import annotations

import traceback

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (
    QBoxLayout,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLayout,
    QPushButton,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from performance import perf_data
from performance.modules import register_builtin_modules
from performance.performance_view import PerformanceView


def _find_box_layout_containing(root_layout: QLayout | None, target: QWidget, depth: int = 0) -> QBoxLayout | None:
    if root_layout is None or depth > 8:
        return None
    if isinstance(root_layout, QBoxLayout) and root_layout.indexOf(target) >= 0:
        return root_layout
    for i in range(root_layout.count()):
        item = root_layout.itemAt(i)
        if item is None:
            continue
        sub = item.layout()
        if sub is not None:
            found = _find_box_layout_containing(sub, target, depth + 1)
            if found is not None:
                return found
    return None


def _find_main_workspace_stack(window: QWidget) -> QStackedWidget | None:
    candidates = [s for s in window.findChildren(QStackedWidget) if s.count() >= 4]
    if not candidates:
        candidates = list(window.findChildren(QStackedWidget))
    if not candidates:
        return None

    def _depth(w: QWidget) -> int:
        d = 0
        cur = w.parentWidget()
        while cur is not None and cur is not window:
            d += 1
            cur = cur.parentWidget()
        return d

    candidates.sort(key=lambda s: (_depth(s), -s.count()))
    return candidates[0]


def _style_desk_readiness_pill(btn: QPushButton, risk_mode: str) -> None:
    if risk_mode == "Full Size":
        btn.setText("Full Size")
        btn.setToolTip("Today's Readiness: Full Size — Click to open Performance")
        btn.setStyleSheet(
            "QPushButton { background: rgba(48,209,88,0.16); color: #6EE794; border: 1px solid rgba(48,209,88,0.40); "
            "border-radius: 7px; padding: 3px 10px; font-size: 11px; font-weight: 700; }"
            "QPushButton:hover { background: rgba(48,209,88,0.28); color: #FFFFFF; }"
        )
    elif risk_mode == "Reduced Risk":
        btn.setText("Reduced Risk")
        btn.setToolTip("Today's Readiness: Reduced Risk (A+ Only) — Click to open Performance")
        btn.setStyleSheet(
            "QPushButton { background: rgba(255,159,10,0.16); color: #FFD60A; border: 1px solid rgba(255,159,10,0.42); "
            "border-radius: 7px; padding: 3px 10px; font-size: 11px; font-weight: 700; }"
            "QPushButton:hover { background: rgba(255,159,10,0.28); color: #FFFFFF; }"
        )
    elif risk_mode == "Observe Only":
        btn.setText("Observe Only")
        btn.setToolTip("Today's Readiness: Observe Only — Click to open Performance")
        btn.setStyleSheet(
            "QPushButton { background: rgba(10,132,255,0.16); color: #64D2FF; border: 1px solid rgba(10,132,255,0.42); "
            "border-radius: 7px; padding: 3px 10px; font-size: 11px; font-weight: 700; }"
            "QPushButton:hover { background: rgba(10,132,255,0.28); color: #FFFFFF; }"
        )
    else:
        btn.setText("Readiness")
        btn.setToolTip("Daily Readiness not logged yet — Click to open Performance")
        btn.setStyleSheet(
            "QPushButton { background: rgba(255,255,255,0.05); color: #A1A6B4; border: 1px solid rgba(255,255,255,0.12); "
            "border-radius: 7px; padding: 3px 10px; font-size: 11px; font-weight: 600; }"
            "QPushButton:hover { background: rgba(255,255,255,0.12); color: #FFFFFF; }"
        )


class _PinnedRuleStrip(QFrame):
    """Minimalist single-line strip on Desk Hub displaying pinned Trader Rules & Reset Protocols."""

    def __init__(self, on_manage_cb, parent: QWidget | None = None):
        super().__init__(parent)
        self._rules: list[dict] = []
        self._idx: int = 0
        self.setObjectName("DeskPinnedRuleStrip")
        self.setStyleSheet(
            "QFrame#DeskPinnedRuleStrip { background: rgba(255,255,255,0.03); border: 1px solid rgba(255,255,255,0.08); border-radius: 9px; }"
        )
        hl = QHBoxLayout(self)
        hl.setContentsMargins(12, 5, 10, 5)
        hl.setSpacing(10)

        self.tag_lbl = QLabel("DESK RULE")
        self.tag_lbl.setStyleSheet(
            "QLabel { background: rgba(10,132,255,0.16); color: #64D2FF; border-radius: 5px; "
            "padding: 2px 7px; font-size: 10px; font-weight: 800; letter-spacing: 0.7px; }"
        )

        self.rule_btn = QPushButton("")
        self.rule_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.rule_btn.setStyleSheet(
            "QPushButton { background: transparent; color: #E5E5EA; border: none; text-align: left; font-size: 12px; font-weight: 600; }"
            "QPushButton:hover { color: #FFFFFF; }"
        )
        self.rule_btn.clicked.connect(self.next_rule)

        self.counter_btn = QPushButton("")
        self.counter_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.counter_btn.setToolTip("Click for next pinned rule")
        self.counter_btn.setStyleSheet(
            "QPushButton { background: rgba(255,255,255,0.06); color: #8E8E93; border: none; "
            "border-radius: 6px; padding: 2px 7px; font-size: 10px; font-weight: 700; }"
            "QPushButton:hover { background: rgba(255,255,255,0.12); color: #FFFFFF; }"
        )
        self.counter_btn.clicked.connect(self.next_rule)

        btn_manage = QPushButton("Rules")
        btn_manage.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_manage.setToolTip("Open Performance -> Trader Profile")
        btn_manage.setStyleSheet(
            "QPushButton { background: transparent; color: #8E8E93; border: none; font-size: 11px; font-weight: 600; padding: 2px 4px; }"
            "QPushButton:hover { color: #64D2FF; }"
        )
        btn_manage.clicked.connect(on_manage_cb)

        hl.addWidget(self.tag_lbl)
        hl.addWidget(self.rule_btn, 1)
        hl.addWidget(self.counter_btn)
        hl.addWidget(btn_manage)

        self._rot_timer = QTimer(self)
        self._rot_timer.setInterval(25000)
        self._rot_timer.timeout.connect(self._auto_advance)
        self.hide()

    def set_rules(self, rules: list[dict]) -> None:
        self._rules = list(rules or [])
        if not self._rules:
            self._rot_timer.stop()
            self.hide()
            return
        self._idx = self._idx % len(self._rules)
        self._render_current()
        self.show()
        if len(self._rules) > 1:
            self._rot_timer.start()
        else:
            self._rot_timer.stop()

    def _auto_advance(self) -> None:
        if self.isVisible() and len(self._rules) > 1:
            self.next_rule()

    def next_rule(self) -> None:
        if len(self._rules) <= 1:
            return
        self._idx = (self._idx + 1) % len(self._rules)
        self._render_current()

    def _render_current(self) -> None:
        r = self._rules[self._idx]
        rt = str(r.get("rule_type") or "counter_rule")
        if rt == "c_game_trigger":
            self.tag_lbl.setText("RESET PROTOCOL")
            self.tag_lbl.setStyleSheet(
                "QLabel { background: rgba(255,69,58,0.16); color: #FF6961; border-radius: 5px; "
                "padding: 2px 7px; font-size: 10px; font-weight: 800; letter-spacing: 0.7px; }"
            )
        elif rt == "a_game":
            self.tag_lbl.setText("A-GAME")
            self.tag_lbl.setStyleSheet(
                "QLabel { background: rgba(48,209,88,0.16); color: #6EE794; border-radius: 5px; "
                "padding: 2px 7px; font-size: 10px; font-weight: 800; letter-spacing: 0.7px; }"
            )
        else:
            self.tag_lbl.setText("DESK RULE")
            self.tag_lbl.setStyleSheet(
                "QLabel { background: rgba(10,132,255,0.16); color: #64D2FF; border-radius: 5px; "
                "padding: 2px 7px; font-size: 10px; font-weight: 800; letter-spacing: 0.7px; }"
            )

        txt = str(r.get("display_text") or r.get("title") or "").replace("&", "&&")
        self.rule_btn.setText(txt)
        if len(self._rules) > 1:
            self.counter_btn.setText(f"{self._idx + 1}/{len(self._rules)}")
            self.counter_btn.show()
        else:
            self.counter_btn.hide()


def install_performance_tab(window: QWidget) -> PerformanceView | None:
    """
    Mounts the Performance tab into MainWindow's sidebar & workspace stack cleanly,
    and connects Desk Hub's top status bar, Pinned Desk Rules strip, and Stalking Shield Process Focus cue.
    """
    try:
        if getattr(window, "view_performance", None) is not None:
            return window.view_performance

        perf_data.init_performance_schema()
        register_builtin_modules()

        stack = _find_main_workspace_stack(window)
        if stack is None:
            return None

        nav_by_name: dict[str, QPushButton] = {}
        for btn in window.findChildren(QPushButton):
            t = (btn.text() or "").strip()
            if t in ("Desk Hub", "Playbook", "Trading Journal", "Analytics"):
                nav_by_name[t] = btn

        anchor_btn = nav_by_name.get("Analytics") or nav_by_name.get("Trading Journal")
        if anchor_btn is None:
            return None

        sidebar_owner = anchor_btn.parentWidget()
        sidebar_lay = _find_box_layout_containing(sidebar_owner.layout() if sidebar_owner else None, anchor_btn)
        if sidebar_lay is None:
            return None

        perf_view = PerformanceView(parent=stack)
        stack.addWidget(perf_view)
        window.view_performance = perf_view

        perf_btn = QPushButton("Performance", parent=sidebar_owner)
        perf_btn.setObjectName(anchor_btn.objectName())
        perf_btn.setCheckable(anchor_btn.isCheckable())
        perf_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        perf_btn.setSizePolicy(anchor_btn.sizePolicy())
        if anchor_btn.minimumHeight() > 0:
            perf_btn.setMinimumHeight(anchor_btn.minimumHeight())
        if anchor_btn.maximumHeight() < 10000:
            perf_btn.setMaximumHeight(anchor_btn.maximumHeight())
        if anchor_btn.styleSheet():
            perf_btn.setStyleSheet(anchor_btn.styleSheet())

        grp = anchor_btn.group()
        if grp is not None:
            grp.addButton(perf_btn)

        idx_analytics = sidebar_lay.indexOf(anchor_btn)
        insert_pos = idx_analytics if "Analytics" in nav_by_name else idx_analytics + 1
        sidebar_lay.insertWidget(insert_pos, perf_btn)
        window.btn_nav_performance = perf_btn

        sibling_navs = list(nav_by_name.values())

        def _set_btn_active(btn: QPushButton, active: bool) -> None:
            if btn.isCheckable():
                btn.setChecked(active)
            if btn.property("active") is not None:
                btn.setProperty("active", active)
                btn.style().unpolish(btn)
                btn.style().polish(btn)

        def _open_performance(subtab: str = "overview") -> None:
            if grp is None:
                for sb in sibling_navs:
                    _set_btn_active(sb, False)
            _set_btn_active(perf_btn, True)
            stack.setCurrentWidget(perf_view)
            if subtab == "profile":
                perf_view.show_profile()
            elif subtab == "daily":
                perf_view.show_daily()
            else:
                perf_view.show_overview()

        perf_btn.clicked.connect(lambda _=False: _open_performance("overview"))
        window.open_performance_tab = _open_performance

        desk_pill_btn: QPushButton | None = None
        stalk_focus_bar: QLabel | None = None
        pinned_strip: _PinnedRuleStrip | None = None

        desk_view = getattr(window, "view_desk", None)
        if desk_view is None:
            for w in window.findChildren(QWidget):
                if type(w).__name__ == "DeskHubView":
                    desk_view = w
                    break

        if desk_view is not None:
            quotes_btn = None
            for b in desk_view.findChildren(QPushButton):
                if (b.text() or "").strip() == "Quotes":
                    quotes_btn = b
                    break
            if quotes_btn is not None:
                cap_owner = quotes_btn.parentWidget()
                cap_lay = _find_box_layout_containing(cap_owner.layout() if cap_owner else None, quotes_btn)
                if cap_lay is not None:
                    desk_pill_btn = QPushButton("Readiness", parent=cap_owner)
                    desk_pill_btn.setCursor(Qt.CursorShape.PointingHandCursor)
                    desk_pill_btn.clicked.connect(lambda _=False: _open_performance("daily"))
                    cap_lay.insertWidget(cap_lay.indexOf(quotes_btn), desk_pill_btn)

            if isinstance(desk_view.layout(), QVBoxLayout):
                pinned_strip = _PinnedRuleStrip(lambda _=False: _open_performance("profile"), parent=desk_view)
                desk_view.layout().insertWidget(1, pinned_strip)

            chk_card = desk_view.findChild(QFrame, "StalkChecklistCard")
            if chk_card is not None and isinstance(chk_card.layout(), QVBoxLayout):
                stalk_focus_bar = QLabel("", parent=chk_card)
                stalk_focus_bar.setWordWrap(True)
                stalk_focus_bar.setStyleSheet(
                    "QLabel { background: rgba(10,132,255,0.12); color: #A6D8FF; border: 1px solid rgba(10,132,255,0.32); "
                    "border-radius: 9px; padding: 7px 11px; font-size: 12px; font-weight: 600; }"
                )
                stalk_focus_bar.hide()
                chk_card.layout().insertWidget(0, stalk_focus_bar)

        def _sync_desk_surfaces() -> None:
            rec = perf_data.get_today_readiness()
            rm = (rec.get("risk_mode") or "") if rec else ""
            focus = (rec.get("process_focus") or "") if rec else ""
            if desk_pill_btn is not None:
                _style_desk_readiness_pill(desk_pill_btn, rm)
            if stalk_focus_bar is not None:
                parts = []
                if rm == "Reduced Risk":
                    parts.append("HALF SIZE · A+ ONLY")
                elif rm == "Observe Only":
                    parts.append("OBSERVE ONLY · SIM MODE")
                if focus:
                    parts.append(f"TODAY'S FOCUS: {focus}")
                if parts:
                    stalk_focus_bar.setText("   |   ".join(parts))
                    if rm == "Reduced Risk":
                        stalk_focus_bar.setStyleSheet(
                            "QLabel { background: rgba(255,159,10,0.14); color: #FFD60A; border: 1px solid rgba(255,159,10,0.38); "
                            "border-radius: 9px; padding: 7px 11px; font-size: 12px; font-weight: 700; }"
                        )
                    elif rm == "Observe Only":
                        stalk_focus_bar.setStyleSheet(
                            "QLabel { background: rgba(10,132,255,0.16); color: #64D2FF; border: 1px solid rgba(10,132,255,0.42); "
                            "border-radius: 9px; padding: 7px 11px; font-size: 12px; font-weight: 700; }"
                        )
                    else:
                        stalk_focus_bar.setStyleSheet(
                            "QLabel { background: rgba(10,132,255,0.12); color: #A6D8FF; border: 1px solid rgba(10,132,255,0.32); "
                            "border-radius: 9px; padding: 7px 11px; font-size: 12px; font-weight: 600; }"
                        )
                    stalk_focus_bar.show()
                else:
                    stalk_focus_bar.hide()
            if pinned_strip is not None:
                pinned_strip.set_rules(perf_data.get_pinned_desk_rules())

        perf_view.readiness_updated.connect(_sync_desk_surfaces)

        def _on_stack_changed(index: int) -> None:
            cur = stack.widget(index)
            if cur is not perf_view:
                if grp is None:
                    _set_btn_active(perf_btn, False)
                _sync_desk_surfaces()

        stack.currentChanged.connect(_on_stack_changed)
        journal_view = getattr(window, "view_journal", None)
        if journal_view is None:
            for i in range(stack.count()):
                w = stack.widget(i)
                if type(w).__name__ in ("JournalView", "TradingJournalView"):
                    journal_view = w
                    break
                for b in w.findChildren(QPushButton):
                    if "log trade" in (b.text() or "").strip().lower():
                        journal_view = w
                        break
                if journal_view is not None:
                    break

        if journal_view is not None:
            from performance.telemetry_bridge import JournalTelemetryBridge
            j_bridge = JournalTelemetryBridge(journal_view, lambda _=False: _open_performance("daily"))
            window.journal_telemetry_bridge = j_bridge
            perf_view.readiness_updated.connect(j_bridge.schedule_refresh)
            stack.currentChanged.connect(lambda _idx: j_bridge.schedule_refresh())
            if desk_view is not None and hasattr(desk_view, "trade_logged"):
                try:
                    desk_view.trade_logged.connect(lambda _tid: j_bridge.schedule_refresh())
                except Exception:
                    pass

        QTimer.singleShot(0, _sync_desk_surfaces)
        return perf_view
    except Exception:
        traceback.print_exc()
        return None
