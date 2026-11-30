from __future__ import annotations

import inspect
import traceback

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QBoxLayout,
    QDialog,
    QDoubleSpinBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

import database
import v40_data
from confluence_widgets import (
    ConfluenceBankDialog,
    ConfluencePickerWidget,
    SendToPlaybookDialog,
)
from strategy_analytics import StrategyAnalyticsPanel

_HOOKED = False


def _prepend_top_bar(widget: QWidget, bar: QWidget) -> None:
    root = widget.layout()
    if isinstance(root, QVBoxLayout):
        root.insertWidget(0, bar)
        return
    if isinstance(root, QBoxLayout):
        holder = QWidget()
        holder.setObjectName("TransparentWrap")
        inner = QHBoxLayout(holder)
        inner.setContentsMargins(root.contentsMargins())
        inner.setSpacing(root.spacing())
        while root.count():
            st = root.stretch(0)
            it = root.takeAt(0)
            if it.widget() is not None:
                inner.addWidget(it.widget(), st)
            elif it.layout() is not None:
                inner.addLayout(it.layout(), st)
            elif it.spacerItem() is not None:
                inner.addSpacerItem(it.spacerItem())
        QWidget().setLayout(root)
        new_root = QVBoxLayout(widget)
        new_root.setContentsMargins(0, 0, 0, 0)
        new_root.setSpacing(0)
        new_root.addWidget(bar)
        new_root.addWidget(holder, 1)


def _find_class(mod, preferred_names: tuple[str, ...], base_cls):
    for name in preferred_names:
        cls = getattr(mod, name, None)
        if isinstance(cls, type) and issubclass(cls, base_cls):
            return cls
    for _name, obj in inspect.getmembers(mod, inspect.isclass):
        if obj.__module__ == mod.__name__ and issubclass(obj, base_cls):
            return obj
    return None


def _parse_float_or_none(text: str) -> float | None:
    s = (text or "").strip().replace("R", "").replace("r", "").strip()
    if not s:
        return None
    try:
        return float(s)
    except ValueError:
        return None


def _extract_actual_r_from_dialog(dlg) -> float | None:
    for attr in ("manual_r_spin", "r_spin", "r_multiple_spin", "r_edit", "manual_r_edit", "r_input"):
        w = getattr(dlg, attr, None)
        if isinstance(w, QDoubleSpinBox):
            return float(w.value())
        if isinstance(w, QLineEdit):
            val = _parse_float_or_none(w.text())
            if val is not None:
                return val
    tid = getattr(dlg, "trade_id", None) or getattr(dlg, "_trade_id", None)
    if tid:
        tr = database.get_trade(int(tid))
        if tr and tr.get("r_multiple") is not None:
            return float(tr["r_multiple"])
    return None


def _build_trade_editor_v40_card(dlg) -> QFrame:
    tid = getattr(dlg, "trade_id", None) or getattr(dlg, "_trade_id", None)
    init_perf = v40_data.get_trade_perfect_r(tid) if tid else None
    init_cids = v40_data.get_trade_confluence_ids(tid) if tid else []

    card = QFrame()
    card.setObjectName("QuickSectionCard")
    vl = QVBoxLayout(card)
    vl.setContentsMargins(12, 10, 12, 10)
    vl.setSpacing(8)

    hdr_row = QHBoxLayout()
    hdr = QLabel("STRATEGY EVALUATION & CONFLUENCES")
    hdr.setObjectName("BentoSectionLabel")
    hdr_row.addWidget(hdr)
    hdr_row.addStretch()

    if tid:
        btn_promote = QPushButton("Send Chart to Playbook")
        btn_promote.setObjectName("SubtleMiniBtn")
        btn_promote.setCursor(Qt.CursorShape.PointingHandCursor)

        def _on_promote():
            imgs = database.get_images("trade", int(tid))
            if not imgs:
                QMessageBox.information(dlg, "No Chart Attached", "Paste or attach a chart screenshot to this trade first, then save.")
                return
            pb_combo = getattr(dlg, "playbook_combo", None)
            pb_id = pb_combo.currentData() if pb_combo is not None else None
            cap = (imgs[0].get("caption") or "").strip()
            sdlg = SendToPlaybookDialog(int(imgs[0]["id"]), default_playbook_id=pb_id, default_caption=cap, parent=dlg)
            if sdlg.exec():
                QMessageBox.information(dlg, "Sent to Playbook", "Chart, vector annotations, and confluences copied to Playbook cleanly.")

        btn_promote.clicked.connect(_on_promote)
        hdr_row.addWidget(btn_promote)
    vl.addLayout(hdr_row)

    r_row = QHBoxLayout()
    r_row.setSpacing(10)
    lbl_pr = QLabel("PERFECT / SYSTEM R")
    lbl_pr.setObjectName("MetricLabel")

    perf_edit = QLineEdit("" if init_perf is None else f"{init_perf:g}")
    perf_edit.setPlaceholderText("e.g. 2.5 (if traded cleanly)")
    perf_edit.setFixedWidth(165)

    gap_pill = QLabel("Execution Gap: —")
    gap_pill.setObjectName("InspectorPillNeutral")

    def _update_gap():
        pr = _parse_float_or_none(perf_edit.text())
        ar = _extract_actual_r_from_dialog(dlg)
        gap = v40_data.compute_execution_gap(ar, pr)
        if gap is None:
            gap_pill.setText("Execution Gap: —")
            gap_pill.setObjectName("InspectorPillNeutral")
        else:
            gap_pill.setText(f"Execution Gap: {gap:+.2f}R")
            gap_pill.setObjectName("InspectorPillGreen" if gap >= 0 else "InspectorPillRed")
        gap_pill.style().unpolish(gap_pill)
        gap_pill.style().polish(gap_pill)

    perf_edit.textChanged.connect(lambda _t: _update_gap())
    _update_gap()

    r_row.addWidget(lbl_pr)
    r_row.addWidget(perf_edit)
    r_row.addWidget(gap_pill)
    r_row.addStretch()
    vl.addLayout(r_row)

    c_lbl = QLabel("CONFLUENCES (MULTI-SELECT)")
    c_lbl.setObjectName("MetricLabel")
    vl.addWidget(c_lbl)

    picker = ConfluencePickerWidget(init_cids)
    vl.addWidget(picker)

    card._perf_edit = perf_edit
    card._picker = picker
    return card


def _inject_card_into_trade_editor(dlg, card: QFrame):
    best_layout, best_count = None, -1
    for sc in dlg.findChildren(QScrollArea):
        w = sc.widget()
        if w is None:
            continue
        lay = w.layout()
        if isinstance(lay, QVBoxLayout) and lay.count() > best_count:
            best_layout, best_count = lay, lay.count()
    if best_layout is not None:
        idx = best_layout.count()
        if idx > 0 and best_layout.itemAt(idx - 1).spacerItem() is not None:
            best_layout.insertWidget(idx - 1, card)
        else:
            best_layout.addWidget(card)
        return
    root = dlg.layout()
    if isinstance(root, QVBoxLayout):
        root.insertWidget(max(0, root.count() - 1), card)


def _hook_trade_editor():
    try:
        import trade_editor
    except Exception:
        return
    cls = _find_class(trade_editor, ("TradeEditorDialog",), QDialog)
    if cls is None or getattr(cls, "_v40_hooked", False):
        return
    orig_init, orig_accept = cls.__init__, cls.accept

    def _new_init(self, *args, **kwargs):
        self._v40_max_tid_before = v40_data.get_max_trade_id()
        orig_init(self, *args, **kwargs)
        try:
            self._v40_card = _build_trade_editor_v40_card(self)
            _inject_card_into_trade_editor(self, self._v40_card)
        except Exception as exc:
            print("[v40_hooks] TradeEditor init hook skipped:", exc)

    def _new_accept(self):
        try:
            card = getattr(self, "_v40_card", None)
            if card is not None:
                tid = getattr(self, "trade_id", None) or getattr(self, "_trade_id", None)
                if not tid:
                    cur_max = v40_data.get_max_trade_id()
                    if cur_max > getattr(self, "_v40_max_tid_before", 0):
                        tid = cur_max
                if tid:
                    v40_data.set_trade_perfect_r(int(tid), _parse_float_or_none(card._perf_edit.text()))
                    v40_data.set_trade_confluences(int(tid), card._picker.selected_ids())
        except Exception as exc:
            print("[v40_hooks] TradeEditor accept hook error:", exc)
        return orig_accept(self)

    cls.__init__ = _new_init
    cls.accept = _new_accept
    cls._v40_hooked = True


def _hook_analytics_view():
    try:
        import analytics_view
    except Exception:
        return
    cls = _find_class(analytics_view, ("AnalyticsView",), QWidget)
    if cls is None or getattr(cls, "_v40_hooked", False):
        return
    orig_init = cls.__init__

    def _new_init(self, *args, **kwargs):
        orig_init(self, *args, **kwargs)
        try:
            old_layout = self.layout()
            if not isinstance(old_layout, QBoxLayout):
                return
            overview = QWidget()
            overview.setObjectName("TransparentWrap")
            ov_lay = QVBoxLayout(overview) if isinstance(old_layout, QVBoxLayout) else QHBoxLayout(overview)
            ov_lay.setContentsMargins(old_layout.contentsMargins())
            ov_lay.setSpacing(old_layout.spacing())
            while old_layout.count():
                stretch = old_layout.stretch(0)
                item = old_layout.takeAt(0)
                if item.widget() is not None:
                    ov_lay.addWidget(item.widget(), stretch)
                elif item.layout() is not None:
                    ov_lay.addLayout(item.layout(), stretch)
                elif item.spacerItem() is not None:
                    ov_lay.addSpacerItem(item.spacerItem())
            self._v40_strategy_panel = StrategyAnalyticsPanel(parent=self)
            tabs = QTabWidget()
            tabs.addTab(overview, "Overview & Equity")
            tabs.addTab(self._v40_strategy_panel, "Strategy Edge · Confluences · Steps")
            tabs.currentChanged.connect(lambda idx: self._v40_strategy_panel.refresh() if idx == 1 else None)
            old_layout.setContentsMargins(0, 0, 0, 0)
            old_layout.setSpacing(0)
            old_layout.addWidget(tabs)
        except Exception as exc:
            print("[v40_hooks] AnalyticsView hook skipped:", exc)

    cls.__init__ = _new_init
    for fn_name in ("refresh_all", "reload_all", "reload"):
        orig_fn = getattr(cls, fn_name, None)
        if callable(orig_fn):
            def _make_wrap(ofn):
                def _wrapped(self, *args, **kwargs):
                    res = ofn(self, *args, **kwargs)
                    sp = getattr(self, "_v40_strategy_panel", None)
                    if sp is not None:
                        try:
                            sp.refresh()
                        except Exception:
                            pass
                    return res
                return _wrapped
            setattr(cls, fn_name, _make_wrap(orig_fn))
    cls._v40_hooked = True


def _hook_playbook_view():
    try:
        import playbook_view
    except Exception:
        return
    cls = _find_class(playbook_view, ("PlaybookView",), QWidget)
    if cls is None or getattr(cls, "_v40_hooked", False):
        return
    orig_init = cls.__init__

    def _new_init(self, *args, **kwargs):
        orig_init(self, *args, **kwargs)
        try:
            bar = QFrame()
            bar.setObjectName("LightboxTopBar")
            hl = QHBoxLayout(bar)
            hl.setContentsMargins(14, 6, 14, 6)
            hl.setSpacing(8)
            lbl = QLabel("PLAYBOOK CHART BANK")
            lbl.setObjectName("MetricLabel")
            hint = QLabel("Filter traded examples & untraded chart studies across any combination of Confluences.")
            hint.setObjectName("CardMeta")
            btn = QPushButton("Filter Charts by Confluences")
            btn.setObjectName("SubVariantTogglePill")
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.clicked.connect(lambda: ConfluenceBankDialog(initial_scope="playbook", initial_playbook_id=getattr(self, "current_playbook_id", None), parent=self).exec())
            hl.addWidget(lbl)
            hl.addWidget(hint, 1)
            hl.addWidget(btn)
            _prepend_top_bar(self, bar)
        except Exception as exc:
            print("[v40_hooks] PlaybookView hook skipped:", exc)

    cls.__init__ = _new_init
    cls._v40_hooked = True


def _hook_journal_view():
    try:
        import journal_view
    except Exception:
        return
    cls = _find_class(journal_view, ("JournalView",), QWidget)
    if cls is None or getattr(cls, "_v40_hooked", False):
        return
    orig_init = cls.__init__

    def _refresh_journal_gap_bar(self):
        lbl_p = getattr(self, "_v40_j_perf", None)
        lbl_a = getattr(self, "_v40_j_act", None)
        lbl_g = getattr(self, "_v40_j_gap", None)
        if not lbl_p:
            return
        try:
            ov = v40_data.get_strategy_analytics_bundle()["overall"]
            lbl_p.setText(f"Strategy (Perfect): {ov['perfect_avg_r']:+.2f}R" if ov["perfect_avg_r"] is not None else "Strategy (Perfect): —")
            lbl_a.setText(f"Execution (Actual): {ov['actual_avg_r']:+.2f}R" if ov["n"] else "Execution (Actual): —")
            if ov["avg_gap_r"] is not None:
                lbl_g.setText(f"Execution Gap: {ov['avg_gap_r']:+.2f}R")
                lbl_g.setObjectName("InspectorPillGreen" if ov["avg_gap_r"] >= 0 else "InspectorPillRed")
            else:
                lbl_g.setText("Execution Gap: —")
                lbl_g.setObjectName("InspectorPillNeutral")
            lbl_g.style().unpolish(lbl_g)
            lbl_g.style().polish(lbl_g)
        except Exception:
            pass

    def _new_init(self, *args, **kwargs):
        orig_init(self, *args, **kwargs)
        try:
            bar = QFrame()
            bar.setObjectName("LightboxTopBar")
            hl = QHBoxLayout(bar)
            hl.setContentsMargins(14, 6, 14, 6)
            hl.setSpacing(8)
            self._v40_j_perf = QLabel("Strategy (Perfect): —")
            self._v40_j_perf.setObjectName("InspectorPillBlue")
            self._v40_j_act = QLabel("Execution (Actual): —")
            self._v40_j_act.setObjectName("InspectorPillNeutral")
            self._v40_j_gap = QLabel("Execution Gap: —")
            self._v40_j_gap.setObjectName("InspectorPillNeutral")
            btn_cf = QPushButton("Filter Journal Charts by Confluences")
            btn_cf.setObjectName("SubVariantTogglePill")
            btn_cf.setCursor(Qt.CursorShape.PointingHandCursor)
            btn_cf.clicked.connect(lambda: ConfluenceBankDialog(initial_scope="journal", parent=self).exec())
            hl.addWidget(self._v40_j_perf)
            hl.addWidget(self._v40_j_act)
            hl.addWidget(self._v40_j_gap)
            hl.addStretch()
            hl.addWidget(btn_cf)
            _prepend_top_bar(self, bar)
            _refresh_journal_gap_bar(self)
        except Exception as exc:
            print("[v40_hooks] JournalView hook skipped:", exc)

    cls.__init__ = _new_init
    for fn_name in ("reload_table", "refresh_all", "reload_all", "reload"):
        orig_fn = getattr(cls, fn_name, None)
        if callable(orig_fn):
            def _make_wrap(ofn):
                def _wrapped(self, *args, **kwargs):
                    res = ofn(self, *args, **kwargs)
                    _refresh_journal_gap_bar(self)
                    return res
                return _wrapped
            setattr(cls, fn_name, _make_wrap(orig_fn))
    cls._v40_hooked = True


def _hook_main_window_settings():
    """Ensure every Settings / button on MainWindow opens SettingsDialog reliably."""
    try:
        import __main__
        cls = getattr(__main__, "MainWindow", None)
        if cls is None or getattr(cls, "_v41_settings_hooked", False):
            return
        orig_init = cls.__init__

        def _open_settings_safe(win):
            try:
                from settings_dialog import SettingsDialog
                dlg = SettingsDialog(initial_tab=0, parent=win)
                if hasattr(win, "_on_settings_updated"):
                    dlg.settings_changed.connect(win._on_settings_updated)
                dlg.exec()
            except Exception as exc:
                traceback.print_exc()
                QMessageBox.warning(win, "Settings Error", f"Could not open Settings:\n{exc}")

        def _new_init(self, *args, **kwargs):
            orig_init(self, *args, **kwargs)
            for b in self.findChildren(QPushButton):
                txt = b.text() or ""
                if "Settings" in txt or txt.strip() == "Settings":
                    try:
                        b.clicked.disconnect()
                    except Exception:
                        pass
                    b.clicked.connect(lambda _=False, _w=self: _open_settings_safe(_w))

        cls.__init__ = _new_init
        cls._v41_settings_hooked = True
    except Exception:
        pass


def install_v40_hooks() -> None:
    global _HOOKED
    if _HOOKED:
        return
    v40_data.init_v40_schema()
    _hook_trade_editor()
    _hook_analytics_view()
    _hook_playbook_view()
    _hook_journal_view()
    _hook_main_window_settings()
    try:
        import v41_lightbox_ext
        v41_lightbox_ext.install_v41_lightbox_ext()
    except Exception as exc:
        traceback.print_exc()
        print("[v40_hooks] v41_lightbox_ext skipped:", exc)
    try:
        import v42_ui_upgrade
        v42_ui_upgrade.install_v42_ui_upgrade()
    except Exception as e:
        print(e)
    _HOOKED = True
