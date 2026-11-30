from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QButtonGroup,
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from performance import perf_data
from performance.modules.psych_report_ui import fit_dialog_to_screen
from performance.module_contract import BasePerformanceModule, PerformanceModuleSpec

A_GAME_PRESETS = [
    "Wait for full 15s candle close before clicking",
    "Accept structural -1R stop with zero hesitation",
    "Hold winners to planned target without early cuts",
    "Stand down cleanly when price is mid-range chop",
]

B_GAME_PRESETS = [
    "Flipping Timeframes",
    "Leaning Forward / Tense",
    "Annoyed at Missed Move",
    "Watching P&L",
    "Urge to Make Back Loss",
    "Chasing Candle Wicks",
]

C_GAME_PRESETS = [
    ("Stopped out on a wick then price runs", "Step away 10 min, hide P&L, drop to Reduced Risk"),
    ("2 consecutive live losses", "Switch to A+ setups only at half size or lock out"),
    ("Missed an A+ move", "Log Missed Setup immediately — zero chase entries"),
]


class ABCGameMapDialog(QDialog):
    """Structured A / B / C-Game Behavioral Map editor (operational tells & reset protocols)."""

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setWindowTitle("A / B / C-Game Behavioral Map")
        fit_dialog_to_screen(self, pref_w=940, pref_h_ratio=0.80, max_h=920)
        self.setMinimumSize(820, 560)
        self.setModal(True)
        self.setStyleSheet("QDialog { background-color: #0E1015; }")

        self._a_items: list[dict] = []
        self._b_items: list[dict] = []
        self._c_items: list[dict] = []
        self._saved_payload: dict | None = None

        self._esc = QShortcut(QKeySequence(Qt.Key.Key_Escape), self)
        self._esc.activated.connect(self.reject)

        self._load_existing()
        self._build_ui()
        self._refresh_all_lists()
        self._select_tab(0)
        self._show_intro()

    def result_payload(self) -> dict | None:
        return self._saved_payload

    def _load_existing(self) -> None:
        for r in perf_data.get_trader_rules(active_only=True):
            if r.get("source_module") != "abc_game_map":
                continue
            rt = r.get("rule_type")
            item = {
                "title": str(r.get("title") or "").strip(),
                "detail": str(r.get("detail") or "").strip(),
                "pinned": bool(r.get("pinned_to_desk")),
            }
            if not item["title"]:
                continue
            if rt == "a_game":
                self._a_items.append(item)
            elif rt == "b_game_tell":
                self._b_items.append(item)
            elif rt == "c_game_trigger":
                self._c_items.append(item)

    def _build_ui(self) -> None:
        vl = QVBoxLayout(self)
        vl.setContentsMargins(22, 18, 22, 18)
        vl.setSpacing(14)

        top = QHBoxLayout()
        top.setSpacing(10)
        self.btn_back = QPushButton("‹ Back")
        self.btn_back.setObjectName("SecondaryButton")
        self.btn_back.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_back.clicked.connect(self._on_back_clicked)

        hdr = QLabel("A / B / C-Game Behavioral Map")
        hdr.setStyleSheet("color: #F5F5F7; font-size: 18px; font-weight: 700; background: transparent;")

        self.btn_guide = QPushButton("What Is This?")
        self.btn_guide.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_guide.setStyleSheet(
            "QPushButton { background: rgba(255,255,255,0.05); color: #A1A6B4; border: 1px solid rgba(255,255,255,0.12); "
            "border-radius: 7px; padding: 4px 10px; font-size: 11px; font-weight: 600; }"
            "QPushButton:hover { background: rgba(255,255,255,0.12); color: #FFFFFF; }"
        )
        self.btn_guide.clicked.connect(self._show_intro)

        self.summary_pill = QLabel("")
        self.summary_pill.setStyleSheet(
            "QLabel { background: rgba(255,255,255,0.06); color: #A1A6B4; border: 1px solid rgba(255,255,255,0.10); "
            "border-radius: 8px; padding: 3px 10px; font-size: 11px; font-weight: 700; }"
        )

        top.addWidget(self.btn_back)
        top.addSpacing(4)
        top.addWidget(hdr, 1)
        top.addWidget(self.btn_guide)
        top.addWidget(self.summary_pill)
        vl.addLayout(top)

        self.root_stack = QStackedWidget()
        self.root_stack.addWidget(self._build_intro_page())
        self.root_stack.addWidget(self._build_editor_page())
        vl.addWidget(self.root_stack, 1)

    @staticmethod
    def _input_qss() -> str:
        return (
            "QLineEdit { background: #10131A; color: #F5F5F7; border: 1px solid rgba(255,255,255,0.12); "
            "border-radius: 9px; padding: 6px 12px; font-size: 13px; }"
            "QLineEdit:focus { border: 1px solid #0A84FF; }"
        )

    @staticmethod
    def _preset_btn_qss() -> str:
        return (
            "QPushButton { background: rgba(255,255,255,0.04); color: #9A9FA9; border: 1px solid rgba(255,255,255,0.10); "
            "border-radius: 7px; padding: 4px 10px; font-size: 11px; font-weight: 600; }"
            "QPushButton:hover { background: rgba(10,132,255,0.18); color: #FFFFFF; border: 1px solid rgba(10,132,255,0.40); }"
        )

    def _make_list_scroll(self) -> tuple[QScrollArea, QVBoxLayout]:
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setStyleSheet("QScrollArea { background: transparent; border: none; }")
        inner = QWidget()
        inner.setStyleSheet("background: transparent;")
        lay = QVBoxLayout(inner)
        lay.setContentsMargins(0, 2, 4, 4)
        lay.setSpacing(8)
        scroll.setWidget(inner)
        return scroll, lay

    def _build_a_page(self) -> QWidget:
        card = QFrame()
        card.setObjectName("ABCPageCardA")
        card.setStyleSheet(
            "QFrame#ABCPageCardA { background: #161920; border: 1px solid rgba(48,209,88,0.22); border-radius: 14px; }"
        )
        vl = QVBoxLayout(card)
        vl.setContentsMargins(18, 16, 18, 16)
        vl.setSpacing(10)

        desc = QLabel("Define what clean, disciplined A-Game execution looks like on the desk. Pin any standard to rotate it on Desk Hub.")
        desc.setWordWrap(True)
        desc.setStyleSheet("color: #A1A6B4; font-size: 12px; background: transparent;")
        vl.addWidget(desc)

        add_row = QHBoxLayout()
        add_row.setSpacing(8)
        self.a_input = QLineEdit()
        self.a_input.setPlaceholderText("Add an A-Game execution standard...")
        self.a_input.setStyleSheet(self._input_qss())
        self.a_input.returnPressed.connect(self._add_a_item)
        btn = QPushButton("+ Add")
        btn.setObjectName("PrimaryButton")
        btn.setCursor(Qt.CursorShape.PointingHandCursor)
        btn.clicked.connect(self._add_a_item)
        add_row.addWidget(self.a_input, 1)
        add_row.addWidget(btn)
        vl.addLayout(add_row)

        pr = QHBoxLayout()
        pr.setSpacing(6)
        pl = QLabel("Quick add:")
        pl.setStyleSheet("color: #6E727D; font-size: 11px; font-weight: 600; background: transparent;")
        pr.addWidget(pl)
        for preset in A_GAME_PRESETS[:3]:
            pb = QPushButton(preset.split("before")[0].split("with")[0].strip())
            pb.setCursor(Qt.CursorShape.PointingHandCursor)
            pb.setToolTip(preset)
            pb.setStyleSheet(self._preset_btn_qss())
            pb.clicked.connect(lambda _=False, t=preset: self._append_unique(self._a_items, t))
            pr.addWidget(pb)
        pr.addStretch(1)
        vl.addLayout(pr)

        scroll, self.a_list_layout = self._make_list_scroll()
        vl.addWidget(scroll, 1)
        return card

    def _build_b_page(self) -> QWidget:
        card = QFrame()
        card.setObjectName("ABCPageCardB")
        card.setStyleSheet(
            "QFrame#ABCPageCardB { background: #161920; border: 1px solid rgba(255,159,10,0.24); border-radius: 14px; }"
        )
        vl = QVBoxLayout(card)
        vl.setContentsMargins(18, 16, 18, 16)
        vl.setSpacing(10)

        desc = QLabel(
            "List your subtle physical or behavioral warning signs BEFORE a loss or rule breach happens. "
            "These populate the 1-tap Drift Tells inside your 20-second EOD Closeout."
        )
        desc.setWordWrap(True)
        desc.setStyleSheet("color: #A1A6B4; font-size: 12px; background: transparent;")
        vl.addWidget(desc)

        add_row = QHBoxLayout()
        add_row.setSpacing(8)
        self.b_input = QLineEdit()
        self.b_input.setPlaceholderText("Add a B-Game early warning sign (e.g. Flipping timeframes rapidly)...")
        self.b_input.setStyleSheet(self._input_qss())
        self.b_input.returnPressed.connect(self._add_b_item)
        btn = QPushButton("+ Add")
        btn.setObjectName("PrimaryButton")
        btn.setCursor(Qt.CursorShape.PointingHandCursor)
        btn.clicked.connect(self._add_b_item)
        add_row.addWidget(self.b_input, 1)
        add_row.addWidget(btn)
        vl.addLayout(add_row)

        pr = QHBoxLayout()
        pr.setSpacing(6)
        pl = QLabel("Quick add:")
        pl.setStyleSheet("color: #6E727D; font-size: 11px; font-weight: 600; background: transparent;")
        pr.addWidget(pl)
        for preset in B_GAME_PRESETS[:4]:
            pb = QPushButton(preset.replace("&", "&&"))
            pb.setCursor(Qt.CursorShape.PointingHandCursor)
            pb.setStyleSheet(self._preset_btn_qss())
            pb.clicked.connect(lambda _=False, t=preset: self._append_unique(self._b_items, t))
            pr.addWidget(pb)
        pr.addStretch(1)
        vl.addLayout(pr)

        scroll, self.b_list_layout = self._make_list_scroll()
        vl.addWidget(scroll, 1)
        return card

    def _build_c_page(self) -> QWidget:
        card = QFrame()
        card.setObjectName("ABCPageCardC")
        card.setStyleSheet(
            "QFrame#ABCPageCardC { background: #161920; border: 1px solid rgba(255,69,58,0.24); border-radius: 14px; }"
        )
        vl = QVBoxLayout(card)
        vl.setContentsMargins(18, 16, 18, 16)
        vl.setSpacing(10)

        desc = QLabel(
            "Pair each high-risk tilt trigger with the exact mechanical reset protocol that pulls you back. "
            "Pinning a pair surfaces the reset rule directly on Desk Hub."
        )
        desc.setWordWrap(True)
        desc.setStyleSheet("color: #A1A6B4; font-size: 12px; background: transparent;")
        vl.addWidget(desc)

        add_row = QHBoxLayout()
        add_row.setSpacing(8)
        self.c_trigger_input = QLineEdit()
        self.c_trigger_input.setPlaceholderText("Trigger (e.g. Stopped out then price runs)...")
        self.c_trigger_input.setStyleSheet(self._input_qss())
        self.c_reset_input = QLineEdit()
        self.c_reset_input.setPlaceholderText("Mechanical Reset Protocol (e.g. 10m walk away, hide P&L)...")
        self.c_reset_input.setStyleSheet(self._input_qss())
        self.c_reset_input.returnPressed.connect(self._add_c_item)
        btn = QPushButton("+ Add Pair")
        btn.setObjectName("PrimaryButton")
        btn.setCursor(Qt.CursorShape.PointingHandCursor)
        btn.clicked.connect(self._add_c_item)
        add_row.addWidget(self.c_trigger_input, 1)
        add_row.addWidget(self.c_reset_input, 1)
        add_row.addWidget(btn)
        vl.addLayout(add_row)

        pr = QHBoxLayout()
        pr.setSpacing(6)
        pl = QLabel("Quick add:")
        pl.setStyleSheet("color: #6E727D; font-size: 11px; font-weight: 600; background: transparent;")
        pr.addWidget(pl)
        for trig, reset in C_GAME_PRESETS:
            pb = QPushButton(trig.replace("&", "&&"))
            pb.setCursor(Qt.CursorShape.PointingHandCursor)
            pb.setToolTip(f"{trig} -> {reset}")
            pb.setStyleSheet(self._preset_btn_qss())
            pb.clicked.connect(lambda _=False, tr=trig, rs=reset: self._append_unique(self._c_items, tr, rs))
            pr.addWidget(pb)
        pr.addStretch(1)
        vl.addLayout(pr)

        scroll, self.c_list_layout = self._make_list_scroll()
        vl.addWidget(scroll, 1)
        return card

    def _select_tab(self, idx: int) -> None:
        self._tab_btns[idx].setChecked(True)
        self.stack.setCurrentIndex(idx)

    def _append_unique(self, target_list: list[dict], title: str, detail: str = "") -> None:
        t = title.strip()
        if not t:
            return
        if any(x["title"].lower() == t.lower() for x in target_list):
            return
        target_list.append({"title": t, "detail": detail.strip(), "pinned": False})
        self._refresh_all_lists()

    def _add_a_item(self) -> None:
        t = self.a_input.text().strip()
        if t:
            self._append_unique(self._a_items, t)
            self.a_input.clear()

    def _add_b_item(self) -> None:
        t = self.b_input.text().strip()
        if t:
            self._append_unique(self._b_items, t)
            self.b_input.clear()

    def _add_c_item(self) -> None:
        tr = self.c_trigger_input.text().strip()
        rs = self.c_reset_input.text().strip()
        if tr:
            self._append_unique(self._c_items, tr, rs)
            self.c_trigger_input.clear()
            self.c_reset_input.clear()

    @staticmethod
    def _clear_layout(layout) -> None:
        while layout.count():
            item = layout.takeAt(0)
            w = item.widget()
            if w is not None:
                w.deleteLater()

    def _make_item_row(self, items: list[dict], idx: int, accent: str, allow_pin: bool) -> QFrame:
        item = items[idx]
        row = QFrame()
        row.setObjectName("ABCItemRow")
        row.setStyleSheet(
            "QFrame#ABCItemRow { background: rgba(255,255,255,0.035); border: 1px solid rgba(255,255,255,0.08); border-radius: 10px; }"
        )
        hl = QHBoxLayout(row)
        hl.setContentsMargins(14, 10, 12, 10)
        hl.setSpacing(10)

        txt_col = QVBoxLayout()
        txt_col.setSpacing(3)
        t_lbl = QLabel(item["title"])
        t_lbl.setWordWrap(True)
        t_lbl.setStyleSheet("color: #F5F5F7; font-size: 13px; font-weight: 600; background: transparent;")
        txt_col.addWidget(t_lbl)
        if item.get("detail"):
            d_lbl = QLabel(f"Reset: {item['detail']}")
            d_lbl.setWordWrap(True)
            d_lbl.setStyleSheet(f"color: {accent}; font-size: 12px; font-weight: 600; background: transparent;")
            txt_col.addWidget(d_lbl)
        hl.addLayout(txt_col, 1)

        if allow_pin:
            pinned = bool(item.get("pinned"))
            btn_pin = QPushButton("Pinned to Desk" if pinned else "Pin to Desk")
            btn_pin.setCursor(Qt.CursorShape.PointingHandCursor)
            btn_pin.setStyleSheet(
                "QPushButton { background: rgba(10,132,255,0.18); color: #64D2FF; border: 1px solid rgba(10,132,255,0.42); "
                "border-radius: 7px; padding: 4px 10px; font-size: 11px; font-weight: 700; }"
                if pinned
                else "QPushButton { background: rgba(255,255,255,0.05); color: #A1A6B4; border: 1px solid rgba(255,255,255,0.12); "
                "border-radius: 7px; padding: 4px 10px; font-size: 11px; font-weight: 600; }"
                "QPushButton:hover { background: rgba(255,255,255,0.12); color: #FFFFFF; }"
            )
            btn_pin.clicked.connect(lambda _=False, lst=items, i=idx: self._toggle_pin(lst, i))
            hl.addWidget(btn_pin)

        btn_del = QPushButton("Remove")
        btn_del.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_del.setStyleSheet(
            "QPushButton { background: transparent; color: #8E8E93; border: none; font-size: 12px; font-weight: 600; padding: 2px 6px; }"
            "QPushButton:hover { color: #FF6961; }"
        )
        btn_del.clicked.connect(lambda _=False, lst=items, i=idx: self._remove_item(lst, i))
        hl.addWidget(btn_del)
        return row

    def _toggle_pin(self, items: list[dict], idx: int) -> None:
        if 0 <= idx < len(items):
            items[idx]["pinned"] = not items[idx]["pinned"]
            self._refresh_all_lists()

    def _remove_item(self, items: list[dict], idx: int) -> None:
        if 0 <= idx < len(items):
            items.pop(idx)
            self._refresh_all_lists()

    def _refresh_all_lists(self) -> None:
        for lay, items, accent, allow_pin, empty_msg in (
            (self.a_list_layout, self._a_items, "#6EE794", True, "No A-Game standards added yet. Type above or tap a quick-add chip."),
            (self.b_list_layout, self._b_items, "#FFD60A", False, "No custom B-Game tells yet. Until added, EOD Closeout uses default drift tells."),
            (self.c_list_layout, self._c_items, "#FF6961", True, "No C-Game trigger/reset pairs yet. Map your biggest tilt scenario and reset action above."),
        ):
            self._clear_layout(lay)
            if not items:
                em = QLabel(empty_msg)
                em.setWordWrap(True)
                em.setStyleSheet("color: #6E727D; font-size: 13px; padding: 10px 4px; background: transparent;")
                lay.addWidget(em)
            else:
                for i in range(len(items)):
                    lay.addWidget(self._make_item_row(items, i, accent, allow_pin))
            lay.addStretch(1)

        self.summary_pill.setText(
            f"{len(self._a_items)} A-Game  ·  {len(self._b_items)} B-Game Tells  ·  {len(self._c_items)} C-Game"
        )

    def _on_save(self) -> None:
        rules_payload: list[dict] = []
        for it in self._a_items:
            rules_payload.append({"rule_type": "a_game", "title": it["title"], "detail": "", "pinned_to_desk": bool(it.get("pinned"))})
        for it in self._b_items:
            rules_payload.append({"rule_type": "b_game_tell", "title": it["title"], "detail": "", "pinned_to_desk": False})
        for it in self._c_items:
            rules_payload.append({"rule_type": "c_game_trigger", "title": it["title"], "detail": it.get("detail", ""), "pinned_to_desk": bool(it.get("pinned"))})

        perf_data.replace_module_rules("abc_game_map", rules_payload)

        summary = f"{len(self._a_items)} A-Game · {len(self._b_items)} B-Game Tells · {len(self._c_items)} C-Game"
        metrics = {
            "a_game_count": len(self._a_items),
            "b_game_count": len(self._b_items),
            "c_game_count": len(self._c_items),
            "a_game": [x["title"] for x in self._a_items],
            "b_game_tells": [x["title"] for x in self._b_items],
            "c_game_pairs": [{"trigger": x["title"], "reset": x.get("detail", "")} for x in self._c_items],
        }
        run_id = perf_data.save_assessment_run(
            module_key="abc_game_map",
            category="baseline",
            score_summary=summary,
            metrics=metrics,
        )
        self._saved_payload = {"run_id": run_id, "score_summary": summary, **metrics}
        self.accept()

    def _build_intro_page(self) -> QWidget:
        page = QWidget()
        page.setStyleSheet("background: transparent;")
        vl = QVBoxLayout(page)
        vl.setContentsMargins(0, 6, 0, 0)
        vl.setSpacing(16)

        hero = QFrame()
        hero.setObjectName("ABCIntroHero")
        hero.setStyleSheet(
            "QFrame#ABCIntroHero { background: #161920; border: 1px solid rgba(10,132,255,0.28); border-radius: 16px; }"
        )
        hl = QVBoxLayout(hero)
        hl.setContentsMargins(24, 20, 24, 20)
        hl.setSpacing(8)
        eb = QLabel("WHAT THIS TOOL IS FOR")
        eb.setStyleSheet("color: #64D2FF; font-size: 11px; font-weight: 800; letter-spacing: 1px; background: transparent;")
        hd = QLabel("Catch execution drift early — before it turns into a blown stop or tilt session.")
        hd.setWordWrap(True)
        hd.setStyleSheet("color: #F5F5F7; font-size: 18px; font-weight: 700; background: transparent;")
        bd = QLabel(
            "You rarely go from disciplined to full tilt in one click — you drift gradually. "
            "Map your exact habits across three tiers while calm so TradeBook can wire them straight into your EOD Closeout and Desk Hub."
        )
        bd.setWordWrap(True)
        bd.setStyleSheet("color: #B4B8C4; font-size: 13px; line-height: 1.4; background: transparent;")
        hl.addWidget(eb); hl.addWidget(hd); hl.addWidget(bd)
        vl.addWidget(hero)

        cols = QHBoxLayout(); cols.setSpacing(12)
        for obj_n, bg, bd_c, col, h_txt, d_txt, f_txt in (
            ("ABCTierA", "rgba(48,209,88,0.08)", "rgba(48,209,88,0.32)", "#6EE794", "A-GAME  ·  PEAK STANDARD",
             "What your cleanest execution looks like when following your playbook without hesitation.", "Feeds into: Optional pinned rule on Desk Hub."),
            ("ABCTierB", "rgba(255,159,10,0.08)", "rgba(255,159,10,0.34)", "#FFD60A", "B-GAME  ·  EARLY DRIFT TELLS",
             "Subtle warning signs BEFORE you lose money (flipping timeframes, watching P&L, feeling rushed).", "Feeds into: 1-tap checkboxes in your 20s EOD Closeout."),
            ("ABCTierC", "rgba(255,69,58,0.08)", "rgba(255,69,58,0.34)", "#FF6961", "C-GAME  ·  TILT & RESET RULE",
             "The exact triggers that make you break rules, paired with the mechanical reset that stops the spiral.", "Feeds into: Pinnable Reset Protocol on Desk Hub."),
        ):
            c = QFrame(); c.setObjectName(obj_n)
            c.setStyleSheet(f"QFrame#{obj_n} {{ background: {bg}; border: 1px solid {bd_c}; border-radius: 14px; }}")
            cv = QVBoxLayout(c); cv.setContentsMargins(16, 16, 16, 16); cv.setSpacing(8)
            lh = QLabel(h_txt); lh.setStyleSheet(f"color: {col}; font-size: 11px; font-weight: 800; letter-spacing: 0.7px; background: transparent;")
            ld = QLabel(d_txt); ld.setWordWrap(True); ld.setStyleSheet("color: #E5E5EA; font-size: 13px; line-height: 1.38; background: transparent;")
            lf = QLabel(f_txt); lf.setWordWrap(True); lf.setStyleSheet("color: #9A9FA9; font-size: 11px; font-weight: 600; background: transparent;")
            cv.addWidget(lh); cv.addWidget(ld, 1); cv.addWidget(lf)
            cols.addWidget(c, 1)
        vl.addLayout(cols)

        tip = QLabel("Takes ~2 minutes. Add 2–4 short honest bullets per tier — or tap quick-add presets on each tab.")
        tip.setStyleSheet("color: #8E8E93; font-size: 12px; font-weight: 600; background: transparent;")
        vl.addWidget(tip); vl.addStretch(1)

        foot = QHBoxLayout(); foot.setSpacing(10)
        b_cl = QPushButton("Close"); b_cl.setObjectName("SecondaryButton"); b_cl.setCursor(Qt.CursorShape.PointingHandCursor); b_cl.clicked.connect(self.reject)
        has_any = bool(self._a_items or self._b_items or self._c_items)
        b_go = QPushButton("Edit My A/B/C Map ›" if has_any else "Build My A/B/C Map ›")
        b_go.setCursor(Qt.CursorShape.PointingHandCursor); b_go.setFixedHeight(42)
        b_go.setStyleSheet("QPushButton { background: #0A84FF; color: #FFFFFF; border: 1px solid #5AC8FA; border-radius: 10px; padding: 0px 22px; font-size: 14px; font-weight: 700; } QPushButton:hover { background: #2194FF; }")
        b_go.clicked.connect(self._show_editor)
        foot.addStretch(1); foot.addWidget(b_cl); foot.addWidget(b_go)
        vl.addLayout(foot)
        return page

    def _build_editor_page(self) -> QWidget:
        page = QWidget(); page.setStyleSheet("background: transparent;")
        vl = QVBoxLayout(page); vl.setContentsMargins(0, 0, 0, 0); vl.setSpacing(12)

        tab_row = QHBoxLayout(); tab_row.setSpacing(8)
        self._tab_grp = QButtonGroup(self); self._tab_grp.setExclusive(True); self._tab_btns = []
        for idx, (lbl, bg, bd) in enumerate([
            ("1. A-Game Standard", "#248A3D", "#30D158"),
            ("2. B-Game Drift Tells", "#B26A00", "#FF9F0A"),
            ("3. C-Game Triggers && Resets", "#C9342B", "#FF6961"),
        ]):
            tb = QPushButton(lbl); tb.setCheckable(True); tb.setCursor(Qt.CursorShape.PointingHandCursor); tb.setFixedHeight(38)
            tb.setStyleSheet(
                "QPushButton { background: rgba(255,255,255,0.05); color: #C7CAD4; border: 1px solid rgba(255,255,255,0.12); border-radius: 9px; padding: 0px 14px; font-size: 13px; font-weight: 600; }"
                "QPushButton:hover { background: rgba(255,255,255,0.10); color: #FFFFFF; }"
                f"QPushButton:checked {{ background: {bg}; color: #FFFFFF; border: 1.5px solid {bd}; font-weight: 700; }}"
            )
            tb.clicked.connect(lambda _=False, i=idx: self._select_tab(i))
            self._tab_grp.addButton(tb); self._tab_btns.append(tb); tab_row.addWidget(tb, 1)
        vl.addLayout(tab_row)

        self.stack = QStackedWidget()
        self.stack.addWidget(self._build_a_page())
        self.stack.addWidget(self._build_b_page())
        self.stack.addWidget(self._build_c_page())
        vl.addWidget(self.stack, 1)

        foot = QHBoxLayout(); foot.setSpacing(10)
        self.footer_hint = QLabel("B-Game tells update your EOD Closeout checkboxes immediately on save.")
        self.footer_hint.setStyleSheet("color: #8E8E93; font-size: 12px; background: transparent;")
        bc = QPushButton("Cancel"); bc.setObjectName("SecondaryButton"); bc.setCursor(Qt.CursorShape.PointingHandCursor); bc.clicked.connect(self.reject)
        bs = QPushButton("Save && Apply Map"); bs.setObjectName("PrimaryButton"); bs.setCursor(Qt.CursorShape.PointingHandCursor); bs.clicked.connect(self._on_save)
        foot.addWidget(self.footer_hint, 1); foot.addWidget(bc); foot.addWidget(bs)
        vl.addLayout(foot)
        return page

    def _show_intro(self) -> None:
        self.root_stack.setCurrentIndex(0)
        self.btn_guide.hide()

    def _show_editor(self) -> None:
        self.root_stack.setCurrentIndex(1)
        self.btn_guide.show()

    def _on_back_clicked(self) -> None:
        if self.root_stack.currentIndex() == 1:
            self._show_intro()
        else:
            self.reject()


class ABCGameMapModule(BasePerformanceModule):
    """Plug-in module for the operational A / B / C-Game Behavioral Map."""

    def __init__(self):
        super().__init__(
            PerformanceModuleSpec(
                module_key="abc_game_map",
                title="A / B / C-Game Behavioral Map",
                subtitle="Define your exact A-Game execution standard, early B-Game drift tells (synced to EOD Closeout), and C-Game tilt reset protocols.",
                category="baseline",
                est_duration="3 min",
                phase_label="",
                status="ready",
                order=10,
            )
        )

    def launch(self, parent: QWidget | None = None) -> dict | None:
        dlg = ABCGameMapDialog(parent=parent)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            return dlg.result_payload()
        return None
