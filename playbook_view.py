from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QEvent, Qt, QTimer, Signal
from PySide6.QtGui import QAction, QKeySequence
from PySide6.QtWidgets import (
    QApplication,
    QButtonGroup,
    QDialog,
    QFileDialog,
    QInputDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMenu,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSplitter,
    QTextEdit,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

import database
import desk_data
from setup_schematics import SchematicBuilderDialog
import tradingview_bridge
from blueprint_card import MasterBlueprintCard
from ui_widgets import CenteredMaxWidthWidget
from evolution_widget import EvolutionLogCard, clear_layout
from lightbox import ChartStudyLightbox
from linked_trades_widget import LinkedTradesSection
from playbook_cards import (
    ChecklistRow,
    EditSetupDialog,
    GalleryDropZone,
    ImageCard,
    NoWheelComboBox,
    SectionCard,
    extract_image_paths_from_urls,
    mime_might_contain_image,
)


class PlaybookView(QWidget):
    data_changed = Signal()
    trade_open_requested = Signal(int)
    log_trade_for_playbook_requested = Signal(int)

    def __init__(self):
        super().__init__()
        self.current_playbook_id: int | None = None
        self._active_gallery_cat: str = "Example"
        self._active_gallery_deck: list[dict] = []
        self._changelog_open: bool = False
        self._loading = False
        self._dirty = False
        self._section_cards: list[SectionCard] = []
        self._checklist_rows: list[ChecklistRow] = []

        self._save_timer = QTimer(self)
        self._save_timer.setSingleShot(True)
        self._save_timer.setInterval(450)
        self._save_timer.timeout.connect(self.save_current_playbook)

        self.setAcceptDrops(True)
        self._build_ui()
        self.reload_tree()

        QApplication.instance().installEventFilter(self)

    def dragEnterEvent(self, event):
        if self.current_playbook_id is not None and mime_might_contain_image(event.mimeData()):
            event.acceptProposedAction()
            return
        event.ignore()

    def dragMoveEvent(self, event):
        if self.current_playbook_id is not None and mime_might_contain_image(event.mimeData()):
            event.acceptProposedAction()
            return
        event.ignore()

    def dropEvent(self, event):
        if self.current_playbook_id is None:
            event.ignore()
            return
        mime = event.mimeData()
        if mime.hasUrls():
            paths = extract_image_paths_from_urls(mime.urls())
            if paths:
                self._add_image_files(paths)
                event.acceptProposedAction()
                return
        if mime.hasImage():
            qimg = mime.imageData()
            if qimg is not None and not qimg.isNull():
                self._add_qimage(qimg)
                event.acceptProposedAction()
                return
        event.ignore()

    def _build_ui(self):
        root_layout = QHBoxLayout(self)
        root_layout.setContentsMargins(0, 0, 0, 0)
        root_layout.setSpacing(0)

        # Collapsed tree rail
        self.collapsed_rail = QFrame()
        self.collapsed_rail.setObjectName("TreePane")
        self.collapsed_rail.setFixedWidth(36)
        cr_l = QVBoxLayout(self.collapsed_rail)
        cr_l.setContentsMargins(4, 16, 4, 16)
        cr_l.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignHCenter)
        btn_expand_tree = QPushButton("»")
        btn_expand_tree.setObjectName("SubtleIconButton")
        btn_expand_tree.setToolTip("Expand Playbook Tree")
        btn_expand_tree.setFixedSize(26, 26)
        btn_expand_tree.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_expand_tree.clicked.connect(lambda: self._set_tree_collapsed(False))
        cr_l.addWidget(btn_expand_tree)
        self.collapsed_rail.hide()
        root_layout.addWidget(self.collapsed_rail)

        self.splitter = QSplitter(Qt.Orientation.Horizontal)
        self.splitter.setHandleWidth(1)

        # ── LEFT: Collapsible Setup Tree Pane ────────────────────────────────
        self.left_pane = QFrame()
        self.left_pane.setObjectName("TreePane")
        self.left_pane.setMinimumWidth(230)
        self.left_pane.setMaximumWidth(340)
        lp_layout = QVBoxLayout(self.left_pane)
        lp_layout.setContentsMargins(14, 18, 14, 14)
        lp_layout.setSpacing(10)

        pane_hdr = QHBoxLayout()
        pane_title = QLabel("PLAYBOOK")
        pane_title.setStyleSheet("color: #F5F5F7; font-size: 13px; font-weight: 700; letter-spacing: 0.8px; background: transparent;")
        btn_collapse_tree = QPushButton("«")
        btn_collapse_tree.setObjectName("SubtleIconButton")
        btn_collapse_tree.setToolTip("Collapse Setup Tree")
        btn_collapse_tree.setFixedSize(26, 26)
        btn_collapse_tree.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_collapse_tree.clicked.connect(lambda: self._set_tree_collapsed(True))
        pane_hdr.addWidget(pane_title)
        pane_hdr.addStretch()
        pane_hdr.addWidget(btn_collapse_tree)
        lp_layout.addLayout(pane_hdr)

        self.tree_search = QLineEdit()
        self.tree_search.setObjectName("TreeSearchInput")
        self.tree_search.setPlaceholderText("Search setups...")
        self.tree_search.textChanged.connect(self._filter_tree)
        lp_layout.addWidget(self.tree_search)

        btn_row = QHBoxLayout()
        btn_row.setSpacing(6)
        self.btn_new_master = QPushButton("+ Master")
        self.btn_new_master.setObjectName("PrimaryButton")
        self.btn_new_master.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_new_master.clicked.connect(lambda: self.create_new_setup(parent_id=None))

        self.btn_new_variant = QPushButton("+ Variant")
        self.btn_new_variant.setObjectName("SecondaryButton")
        self.btn_new_variant.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_new_variant.clicked.connect(self._create_variant_from_selected)

        btn_row.addWidget(self.btn_new_master, 1)
        btn_row.addWidget(self.btn_new_variant)
        lp_layout.addLayout(btn_row)

        tree_sec_lbl = QLabel("MASTER SETUPS")
        tree_sec_lbl.setObjectName("SidebarSection")
        lp_layout.addWidget(tree_sec_lbl)

        self.tree = QTreeWidget()
        self.tree.setHeaderHidden(True)
        self.tree.setIndentation(16)
        self.tree.setAnimated(True)
        self.tree.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.tree.customContextMenuRequested.connect(self._show_tree_context_menu)
        self.tree.currentItemChanged.connect(self._on_tree_selection_changed)
        lp_layout.addWidget(self.tree, 1)

        self.splitter.addWidget(self.left_pane)

        # ── RIGHT: Linear Bento Workspace ────────────────────────────────────
        self.right_container = QWidget()
        rc_layout = QVBoxLayout(self.right_container)
        rc_layout.setContentsMargins(0, 0, 0, 0)
        rc_layout.setSpacing(0)

        self.empty_state = QWidget()
        es_layout = QVBoxLayout(self.empty_state)
        es_layout.setAlignment(Qt.AlignmentFlag.AlignCenter)
        es_layout.setSpacing(12)

        es_title = QLabel("Your Playbook Is Empty")
        es_title.setObjectName("PageTitle")
        es_title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        es_sub = QLabel(
            "Create your first Master Setup on the left, pin a Master Blueprint chart,\n"
            "build your 2-column rule cards, and track live performance roll-ups."
        )
        es_sub.setObjectName("PageSubtitle")
        es_sub.setAlignment(Qt.AlignmentFlag.AlignCenter)

        es_btn = QPushButton("+ Create First Master Setup")
        es_btn.setObjectName("PrimaryButton")
        es_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        es_btn.clicked.connect(lambda: self.create_new_setup(parent_id=None))

        es_layout.addWidget(es_title)
        es_layout.addWidget(es_sub)
        es_layout.addSpacing(6)
        es_layout.addWidget(es_btn, alignment=Qt.AlignmentFlag.AlignCenter)
        rc_layout.addWidget(self.empty_state)

        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)

        self.workspace = QWidget()
        self.workspace.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.MinimumExpanding)
        self.ws_layout = QVBoxLayout(self.workspace)
        self.ws_layout.setContentsMargins(30, 22, 30, 36)
        self.ws_layout.setSpacing(18)

        # ── 1. TOP HEADER BAR ────────────────────────────────────────────────
        header_box = QVBoxLayout()
        header_box.setSpacing(6)

        self.breadcrumb_lbl = QLabel("Setups  /  Master Setups")
        self.breadcrumb_lbl.setObjectName("BreadcrumbLabel")
        header_box.addWidget(self.breadcrumb_lbl)

        title_row = QHBoxLayout()
        title_row.setSpacing(10)

        self.title_lbl = QLabel("Untitled Setup")
        self.title_lbl.setObjectName("BentoHeroTitle")
        self.title_lbl.setCursor(Qt.CursorShape.PointingHandCursor)
        self.title_lbl.setToolTip("Double-click or click 'Edit Setup' to rename")
        self.title_lbl.mouseDoubleClickEvent = lambda _e: self._open_edit_setup_dialog()
        title_row.addWidget(self.title_lbl)

        self.tag_pill_lbl = QLabel("#setup")
        self.tag_pill_lbl.setObjectName("HeaderTagPill")
        title_row.addWidget(self.tag_pill_lbl)

        self.btn_changelog_pill = QPushButton("Changelog (0) ▾")
        self.btn_changelog_pill.setObjectName("ChangelogPill")
        self.btn_changelog_pill.setCheckable(True)
        self.btn_changelog_pill.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_changelog_pill.clicked.connect(self._toggle_changelog_drawer)
        title_row.addWidget(self.btn_changelog_pill)

        self.save_status_lbl = QLabel("")
        self.save_status_lbl.setObjectName("CardMeta")
        title_row.addWidget(self.save_status_lbl)

        title_row.addStretch()

        self.btn_design_schematic = QPushButton("Design Schematic")
        self.btn_design_schematic.setObjectName("PrimaryButton")
        self.btn_design_schematic.setToolTip("Design or edit this setup's Candle Blueprint schematic")
        self.btn_design_schematic.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_design_schematic.clicked.connect(self._open_schematic_builder)
        title_row.addWidget(self.btn_design_schematic)

        self.btn_edit_setup = QPushButton("Edit Setup")
        self.btn_edit_setup.setObjectName("HeaderActionBtn")
        self.btn_edit_setup.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_edit_setup.clicked.connect(self._open_edit_setup_dialog)
        title_row.addWidget(self.btn_edit_setup)

        self.btn_sub_toggle = QPushButton("+ Sub-Variants")
        self.btn_sub_toggle.setObjectName("SubVariantTogglePill")
        self.btn_sub_toggle.setCheckable(True)
        self.btn_sub_toggle.setChecked(True)
        self.btn_sub_toggle.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_sub_toggle.toggled.connect(self._on_header_filter_changed)
        title_row.addWidget(self.btn_sub_toggle)

        self.header_status_combo = NoWheelComboBox()
        self.header_status_combo.setObjectName("HeaderFilterCombo")
        self.header_status_combo.addItems(["Live Only", "All Statuses", "Missed", "Sim"])
        self.header_status_combo.setMinimumWidth(122)
        self.header_status_combo.currentIndexChanged.connect(self._on_header_filter_changed)
        title_row.addWidget(self.header_status_combo)

        header_box.addLayout(title_row)
        self.ws_layout.addLayout(header_box)

        # Collapsible Changelog & Pending Notes Drawer
        self.evolution_card = EvolutionLogCard()
        self.evolution_card.trade_open_requested.connect(self.trade_open_requested.emit)
        self.evolution_card.updated.connect(self._refresh_changelog_pill)
        self.evolution_card.hide()
        self.ws_layout.addWidget(self.evolution_card)

        # ── 2. 60/40 ASYMMETRIC HERO SPLIT ───────────────────────────────────
        hero_row = QHBoxLayout()
        hero_row.setSpacing(14)

        self.blueprint_card = MasterBlueprintCard(mime_might_contain_image, extract_image_paths_from_urls)
        self.blueprint_card.open_requested.connect(self._open_lightbox)
        self.blueprint_card.edit_schematic_requested.connect(self._open_schematic_builder)
        self.blueprint_card.paste_requested.connect(self._paste_blueprint_from_clipboard)
        self.blueprint_card.upload_requested.connect(self._upload_blueprint_image)
        self.blueprint_card.tv_link_requested.connect(self._prompt_blueprint_tv_link)
        self.blueprint_card.clear_requested.connect(self._clear_blueprint)
        self.blueprint_card.files_dropped.connect(self._set_blueprint_from_files)
        self.blueprint_card.qimage_dropped.connect(self._set_blueprint_from_qimage)
        hero_row.addWidget(self.blueprint_card, 3)

        right_hero = QVBoxLayout()
        right_hero.setSpacing(12)

        kpi_grid = QGridLayout()
        kpi_grid.setSpacing(8)
        self.kpi_wr = self._make_hero_kpi_cell(kpi_grid, 0, 0, "Win Rate:", "—")
        self.kpi_pf = self._make_hero_kpi_cell(kpi_grid, 0, 1, "Profit Factor:", "—")
        self.kpi_avg_r = self._make_hero_kpi_cell(kpi_grid, 0, 2, "Avg R:", "—")
        self.kpi_pnl = self._make_hero_kpi_cell(kpi_grid, 1, 0, "Net P&L:", "—")
        self.kpi_mfe = self._make_hero_kpi_cell(kpi_grid, 1, 1, "Avg MFE:", "—")
        self.kpi_trades = self._make_hero_kpi_cell(kpi_grid, 1, 2, "Trades:", "0")
        for c in range(3):
            kpi_grid.setColumnStretch(c, 1)
        right_hero.addLayout(kpi_grid)

        self.checklist_card = QFrame()
        self.checklist_card.setObjectName("BentoCard")
        self.checklist_card.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        cl_outer = QVBoxLayout(self.checklist_card)
        cl_outer.setContentsMargins(16, 14, 16, 14)
        cl_outer.setSpacing(10)

        chk_hdr = QHBoxLayout()
        chk_title = QLabel("Execution Checklist")
        chk_title.setStyleSheet("color: #F5F5F7; font-size: 15px; font-weight: 600; background: transparent;")
        btn_add_chk = QPushButton("+ Add Rule")
        btn_add_chk.setObjectName("SubtleMiniBtn")
        btn_add_chk.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_add_chk.clicked.connect(self._add_checklist_item)
        chk_hdr.addWidget(chk_title)
        chk_hdr.addStretch()
        chk_hdr.addWidget(btn_add_chk)
        cl_outer.addLayout(chk_hdr)

        chk_scroll = QScrollArea()
        chk_scroll.setWidgetResizable(True)
        chk_scroll.setFrameShape(QFrame.Shape.NoFrame)
        chk_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        chk_scroll.setStyleSheet("background: transparent;")

        chk_inner = QWidget()
        chk_inner.setStyleSheet("background: transparent;")
        self.checklist_layout = QVBoxLayout(chk_inner)
        self.checklist_layout.setContentsMargins(0, 0, 2, 0)
        self.checklist_layout.setSpacing(6)
        self.checklist_layout.setAlignment(Qt.AlignmentFlag.AlignTop)

        chk_scroll.setWidget(chk_inner)
        cl_outer.addWidget(chk_scroll, 1)

        right_hero.addWidget(self.checklist_card, 1)
        hero_row.addLayout(right_hero, 2)
        self.ws_layout.addLayout(hero_row)

        # ── 3. 2-COLUMN RULE CARDS ───────────────────────────────────────────
        sec_hdr = QHBoxLayout()
        sec_title = QLabel("PLAYBOOK RULES")
        sec_title.setObjectName("BentoSectionLabel")
        btn_add_sec = QPushButton("+ Add Rule Card")
        btn_add_sec.setObjectName("SubtleMiniBtn")
        btn_add_sec.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_add_sec.clicked.connect(self._add_section)
        sec_hdr.addWidget(sec_title)
        sec_hdr.addStretch()
        sec_hdr.addWidget(btn_add_sec)
        self.ws_layout.addLayout(sec_hdr)

        self.sections_grid = QGridLayout()
        self.sections_grid.setSpacing(12)
        self.sections_grid.setColumnStretch(0, 1)
        self.sections_grid.setColumnStretch(1, 1)
        self.ws_layout.addLayout(self.sections_grid)

        self.no_sections_lbl = QLabel("No rule cards yet. Click '+ Add Rule Card' to add Market Context, Entry Triggers, or Invalidation.")
        self.no_sections_lbl.setObjectName("CardMeta")
        self.ws_layout.addWidget(self.no_sections_lbl)

        # ── 4. TABBED 3-COLUMN CHART GALLERY ─────────────────────────────────
        gallery_card = QFrame()
        gallery_card.setObjectName("BentoCard")
        gc_layout = QVBoxLayout(gallery_card)
        gc_layout.setContentsMargins(16, 14, 16, 16)
        gc_layout.setSpacing(12)

        gal_hdr = QHBoxLayout()
        gal_hdr.setSpacing(8)

        gal_lbl = QLabel("CHART GALLERY")
        gal_lbl.setObjectName("BentoSectionLabel")
        gal_hdr.addWidget(gal_lbl)
        gal_hdr.addSpacing(6)

        self.gal_tab_group = QButtonGroup(self)
        self.gal_tab_group.setExclusive(True)

        self.btn_tab_examples = QPushButton("Textbook Examples (0)")
        self.btn_tab_examples.setObjectName("GallerySegTab")
        self.btn_tab_examples.setCheckable(True)
        self.btn_tab_examples.setChecked(True)
        self.btn_tab_examples.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_tab_examples.clicked.connect(lambda: self._switch_gallery_tab("Example"))

        self.btn_tab_traps = QPushButton("Traps && Fakeouts (0)")
        self.btn_tab_traps.setObjectName("GallerySegTabTrap")
        self.btn_tab_traps.setCheckable(True)
        self.btn_tab_traps.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_tab_traps.clicked.connect(lambda: self._switch_gallery_tab("Trap"))

        self.btn_tab_contrast = QPushButton("Contrast View")
        self.btn_tab_contrast.setObjectName("GallerySegTab")
        self.btn_tab_contrast.setCheckable(True)
        self.btn_tab_contrast.setToolTip("Compare Textbook Winners side-by-side against Traps & Losing Trades")
        self.btn_tab_contrast.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_tab_contrast.clicked.connect(lambda: self._switch_gallery_tab("Contrast"))

        self.gal_tab_group.addButton(self.btn_tab_examples)
        self.gal_tab_group.addButton(self.btn_tab_traps)
        self.gal_tab_group.addButton(self.btn_tab_contrast)

        gal_hdr.addWidget(self.btn_tab_examples)
        gal_hdr.addWidget(self.btn_tab_traps)
        gal_hdr.addWidget(self.btn_tab_contrast)
        gal_hdr.addStretch()

        btn_paste = QPushButton("Paste (⌘V)")
        btn_paste.setObjectName("SubtleMiniBtn")
        btn_paste.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_paste.clicked.connect(self.paste_from_clipboard)

        btn_upload = QPushButton("Upload")
        btn_upload.setObjectName("SubtleMiniBtn")
        btn_upload.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_upload.clicked.connect(self._upload_images)

        gal_hdr.addWidget(btn_paste)
        gal_hdr.addWidget(btn_upload)
        gc_layout.addLayout(gal_hdr)

        gal_tv_row = QHBoxLayout()
        gal_tv_row.setSpacing(8)
        self.gal_tv_input = QLineEdit()
        self.gal_tv_input.setObjectName("TreeSearchInput")
        self.gal_tv_input.setPlaceholderText("Paste TradingView Option+S link (https://www.tradingview.com/x/...) to import directly into this setup...")
        self.gal_tv_input.returnPressed.connect(self._import_gallery_tv_link)
        btn_gal_tv_add = QPushButton("Import to Gallery")
        btn_gal_tv_add.setObjectName("SubtleMiniBtn")
        btn_gal_tv_add.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_gal_tv_add.clicked.connect(self._import_gallery_tv_link)
        btn_gal_tv_bp = QPushButton("Set as Blueprint")
        btn_gal_tv_bp.setObjectName("SubtleMiniBtn")
        btn_gal_tv_bp.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_gal_tv_bp.clicked.connect(self._import_gallery_tv_as_blueprint)
        gal_tv_row.addWidget(self.gal_tv_input, 1)
        gal_tv_row.addWidget(btn_gal_tv_add)
        gal_tv_row.addWidget(btn_gal_tv_bp)
        gc_layout.addLayout(gal_tv_row)

        self.gallery_zone = GalleryDropZone()
        self.gallery_zone.files_dropped.connect(self._add_image_files)
        self.gallery_zone.qimage_dropped.connect(self._add_qimage)
        gz_layout = QVBoxLayout(self.gallery_zone)
        gz_layout.setContentsMargins(0, 4, 0, 0)
        gz_layout.setSpacing(10)

        self.gallery_empty_lbl = QLabel("No Textbook Examples yet. Drop PNG/JPG charts here, click Upload, or press ⌘V.")
        self.gallery_empty_lbl.setObjectName("CardMeta")
        self.gallery_empty_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        gz_layout.addWidget(self.gallery_empty_lbl)

        self.gallery_grid = QGridLayout()
        self.gallery_grid.setSpacing(12)
        self.gallery_grid.setColumnStretch(0, 1)
        self.gallery_grid.setColumnStretch(1, 1)
        self.gallery_grid.setColumnStretch(2, 1)
        gz_layout.addLayout(self.gallery_grid)

        gc_layout.addWidget(self.gallery_zone)
        self.ws_layout.addWidget(gallery_card)

        # ── 5. LINKED JOURNAL TRADES (BELOW ON SCROLL) ───────────────────────
        self.linked_trades = LinkedTradesSection()
        self.linked_trades.trade_open_requested.connect(self.trade_open_requested.emit)
        self.linked_trades.log_trade_requested.connect(self.log_trade_for_playbook_requested.emit)
        self.ws_layout.addWidget(self.linked_trades)

        self.ws_layout.addStretch()

        self._centered_host = CenteredMaxWidthWidget(self.workspace, max_width=1640)
        self.scroll.setWidget(self._centered_host)
        rc_layout.addWidget(self.scroll)
        self.splitter.addWidget(self.right_container)

        self.splitter.setSizes([250, 1120])
        root_layout.addWidget(self.splitter, 1)

    @staticmethod
    def _make_hero_kpi_cell(grid: QGridLayout, row: int, col: int, label: str, value: str) -> QLabel:
        card = QFrame()
        card.setObjectName("HeroKpiCard")
        v = QVBoxLayout(card)
        v.setContentsMargins(12, 9, 12, 9)
        v.setSpacing(3)
        lbl = QLabel(label)
        lbl.setStyleSheet("color: #8E929D; font-size: 11px; font-weight: 500; background: transparent;")
        val = QLabel(value)
        val.setStyleSheet("color: #F5F5F7; font-size: 19px; font-weight: 700; background: transparent;")
        v.addWidget(lbl)
        v.addWidget(val)
        grid.addWidget(card, row, col)
        return val

    def _set_tree_collapsed(self, collapsed: bool):
        self.left_pane.setVisible(not collapsed)
        self.collapsed_rail.setVisible(collapsed)

    def _filter_tree(self, query: str):
        q = query.strip().lower()

        def filter_item(item: QTreeWidgetItem) -> bool:
            text_match = (not q) or (q in item.text(0).lower())
            child_match = False
            for i in range(item.childCount()):
                if filter_item(item.child(i)):
                    child_match = True
            visible = text_match or child_match
            item.setHidden(not visible)
            if child_match:
                item.setExpanded(True)
            return visible

        for i in range(self.tree.topLevelItemCount()):
            filter_item(self.tree.topLevelItem(i))

    def _toggle_changelog_drawer(self):
        self._changelog_open = self.btn_changelog_pill.isChecked()
        self.evolution_card.setVisible(self._changelog_open)
        if self._changelog_open:
            self.evolution_card._set_expanded(True)
        self._refresh_changelog_pill()

    def _refresh_changelog_pill(self):
        if self.current_playbook_id is None:
            return
        pending = database.get_pending_rule_tweak_notes(self.current_playbook_id, include_subvariants=True)
        entries = database.get_changelog_entries(self.current_playbook_id)
        count = len(pending) if pending else len(entries)
        arrow = "▴" if self._changelog_open else "▾"
        self.btn_changelog_pill.setText(f"Changelog ({count}) {arrow}")
        if pending:
            self.btn_changelog_pill.setToolTip(f"{len(pending)} pending rule tweak note(s) from trades to review")
            self.btn_changelog_pill.setProperty("hasPending", True)
        else:
            self.btn_changelog_pill.setToolTip(f"{len(entries)} logged rule evolution entry(ies)")
            self.btn_changelog_pill.setProperty("hasPending", False)
        self.btn_changelog_pill.style().unpolish(self.btn_changelog_pill)
        self.btn_changelog_pill.style().polish(self.btn_changelog_pill)

    def _current_status_filter(self) -> str:
        return {
            "Live Only": "Live",
            "All Statuses": "All",
            "Missed": "Missed",
            "Sim": "Sim",
        }.get(self.header_status_combo.currentText(), "Live")

    def _on_header_filter_changed(self):
        if self._loading or self.current_playbook_id is None:
            return
        self._refresh_hero_kpis_and_linked()
        if self._active_gallery_cat == 'Contrast':
            self._reload_gallery()

    def _refresh_hero_kpis_and_linked(self):
        if self.current_playbook_id is None:
            return

        sub_ids = database.get_descendant_ids(self.current_playbook_id)
        if sub_ids:
            self.btn_sub_toggle.setText(f"+ Sub-Variants ({len(sub_ids)})")
            self.btn_sub_toggle.setVisible(True)
            include_sub = self.btn_sub_toggle.isChecked()
        else:
            self.btn_sub_toggle.setVisible(False)
            include_sub = False

        status_val = self._current_status_filter()
        trades = database.get_trades_for_playbook(
            self.current_playbook_id,
            include_subvariants=include_sub,
            status_filter=status_val,
        )
        stats = database.compute_trade_stats(trades)

        self.kpi_trades.setText(str(stats["total"]))
        self.kpi_wr.setText(f"{stats['win_rate']:.0f}%" if stats["total"] else "—")

        pf = stats["profit_factor"]
        if pf is None:
            self.kpi_pf.setText("—")
        elif pf == float("inf"):
            self.kpi_pf.setText("∞")
        else:
            self.kpi_pf.setText(f"{pf:.1f}")

        if stats["total"]:
            avg_r = stats["avg_r"]
            r_col = "#30D158" if avg_r > 0 else ("#FF453A" if avg_r < 0 else "#F5F5F7")
            self.kpi_avg_r.setText(f"{avg_r:+.1f}R")
            self.kpi_avg_r.setStyleSheet(f"color: {r_col}; font-size: 19px; font-weight: 700; background: transparent;")

            pnl_v = stats["net_pnl"]
            p_col = "#30D158" if pnl_v > 0 else ("#FF453A" if pnl_v < 0 else "#F5F5F7")
            self.kpi_pnl.setText(f"{pnl_v:+.0f}")
            self.kpi_pnl.setStyleSheet(f"color: {p_col}; font-size: 19px; font-weight: 700; background: transparent;")
        else:
            self.kpi_avg_r.setText("—")
            self.kpi_avg_r.setStyleSheet("color: #F5F5F7; font-size: 19px; font-weight: 700; background: transparent;")
            self.kpi_pnl.setText("—")
            self.kpi_pnl.setStyleSheet("color: #F5F5F7; font-size: 19px; font-weight: 700; background: transparent;")

        mfe_v = stats.get("avg_mfe_r")
        if mfe_v is not None:
            self.kpi_mfe.setText(f"{mfe_v:+.1f}R")
            self.kpi_mfe.setStyleSheet("color: #30D158; font-size: 19px; font-weight: 700; background: transparent;")
        else:
            self.kpi_mfe.setText("—")
            self.kpi_mfe.setStyleSheet("color: #F5F5F7; font-size: 19px; font-weight: 700; background: transparent;")

        self.linked_trades.sync_filters(status_text=self.header_status_combo.currentText(), include_sub=include_sub)
        self.linked_trades.set_playbook(self.current_playbook_id)

    def _switch_gallery_tab(self, category: str):
        self._active_gallery_cat = category
        self._reload_gallery()

    def reload_tree(self, select_id: int | None = None):
        self._loading = True
        self.tree.clear()

        playbooks = database.get_all_playbooks()
        by_parent: dict[int | None, list[dict]] = {}
        for pb in playbooks:
            by_parent.setdefault(pb["parent_id"], []).append(pb)

        item_map: dict[int, QTreeWidgetItem] = {}

        def build_branch(parent_id: int | None, parent_widget):
            for pb in by_parent.get(parent_id, []):
                prefix = "↳ " if parent_widget is not None else ""
                item = QTreeWidgetItem([f"{prefix}{pb['title']}"])
                item.setData(0, Qt.ItemDataRole.UserRole, pb["id"])
                if pb["associated_tag"]:
                    item.setToolTip(0, pb["associated_tag"])
                if parent_widget is None:
                    self.tree.addTopLevelItem(item)
                else:
                    parent_widget.addChild(item)
                item_map[pb["id"]] = item
                build_branch(pb["id"], item)

        build_branch(None, None)
        self.tree.expandAll()
        if self.tree_search.text().strip():
            self._filter_tree(self.tree_search.text())
        self._loading = False

        target_id = select_id if select_id in item_map else (playbooks[0]["id"] if playbooks else None)
        if target_id is not None and target_id in item_map:
            self.tree.setCurrentItem(item_map[target_id])
            self._load_playbook(target_id)
        else:
            self.current_playbook_id = None
            self.btn_new_variant.setEnabled(False)
            self.empty_state.show()
            self.scroll.hide()

    def _on_tree_selection_changed(self, current: QTreeWidgetItem | None, previous: QTreeWidgetItem | None):
        if self._loading:
            return
        if self.current_playbook_id is not None:
            self.save_current_playbook()
        if current is None:
            self.current_playbook_id = None
            self.btn_new_variant.setEnabled(False)
            self.empty_state.show()
            self.scroll.hide()
            return
        pb_id = current.data(0, Qt.ItemDataRole.UserRole)
        self._load_playbook(pb_id)

    def _show_tree_context_menu(self, pos):
        item = self.tree.itemAt(pos)
        menu = QMenu(self)

        if item is not None:
            pb_id = item.data(0, Qt.ItemDataRole.UserRole)
            act_sub = QAction("+ Add Sub-Variant", self)
            act_sub.triggered.connect(lambda: self.create_new_setup(parent_id=pb_id))
            menu.addAction(act_sub)

            act_edit = QAction("Edit Setup...", self)
            act_edit.triggered.connect(lambda: self._open_edit_setup_dialog(pb_id))
            menu.addAction(act_edit)

            menu.addSeparator()

            act_del = QAction("Delete Setup", self)
            act_del.triggered.connect(lambda: self._confirm_delete_playbook(pb_id))
            menu.addAction(act_del)
        else:
            act_master = QAction("+ New Master Setup", self)
            act_master.triggered.connect(lambda: self.create_new_setup(parent_id=None))
            menu.addAction(act_master)

        menu.exec(self.tree.viewport().mapToGlobal(pos))

    def _create_variant_from_selected(self):
        if self.current_playbook_id is not None:
            self.create_new_setup(parent_id=self.current_playbook_id)

    def create_new_setup(self, parent_id: int | None = None):
        if self.current_playbook_id is not None:
            self.save_current_playbook()
        new_id = database.create_playbook("Untitled Setup", parent_id=parent_id)
        self.reload_tree(select_id=new_id)
        self.data_changed.emit()
        pb = database.get_playbook(new_id)
        if not pb:
            return
        dlg = EditSetupDialog(pb, self)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            if dlg.action_taken == "delete":
                self._confirm_delete_playbook(new_id)
                return
            if dlg.action_taken == "subvariant":
                self.create_new_setup(parent_id=new_id)
                return
            self.reload_tree(select_id=new_id)
            self.data_changed.emit()
            self._open_schematic_builder(new_id)

    def _open_edit_setup_dialog(self, playbook_id: int | bool | None = None):
        pid = self.current_playbook_id if (playbook_id is None or isinstance(playbook_id, bool)) else int(playbook_id)
        if pid is None:
            return
        if self._dirty:
            self.save_current_playbook()
        pb = database.get_playbook(pid)
        if not pb:
            return
        dlg = EditSetupDialog(pb, self)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            if dlg.action_taken == "delete":
                self._confirm_delete_playbook(pid)
            elif dlg.action_taken == "subvariant":
                self.create_new_setup(parent_id=pid)
            else:
                self.reload_tree(select_id=pid)
                self.data_changed.emit()

    def _load_playbook(self, playbook_id: int):
        pb = database.get_playbook(playbook_id)
        if not pb:
            return

        self._loading = True
        self._dirty = False
        self.current_playbook_id = playbook_id
        self.btn_new_variant.setEnabled(True)
        self.empty_state.hide()
        self.scroll.show()

        crumbs = database.get_playbook_breadcrumb(playbook_id)
        if len(crumbs) > 1:
            prefix = "  /  ".join(crumbs[:-1])
            self.breadcrumb_lbl.setText(f"{prefix}  /  <span style='color:#E5E5EA;'>{crumbs[-1]}</span>")
        else:
            self.breadcrumb_lbl.setText(crumbs[0] if crumbs else "Setups")

        self.title_lbl.setText(pb["title"])
        tag = (pb.get("associated_tag") or "").strip()
        self.tag_pill_lbl.setText(tag)
        self.tag_pill_lbl.setVisible(bool(tag))
        self.save_status_lbl.setText("")

        self._changelog_open = False
        self.btn_changelog_pill.setChecked(False)
        self.evolution_card.hide()
        self.evolution_card.set_playbook(playbook_id)
        self._refresh_changelog_pill()

        self._reload_blueprint()
        self._reload_checklist()
        self._reload_sections()
        self._reload_gallery()
        self._refresh_hero_kpis_and_linked()

        self._loading = False

    def _mark_dirty(self):
        if self._loading or self.current_playbook_id is None:
            return
        self._dirty = True
        self.save_status_lbl.setText("Saving...")
        self._save_timer.start()

    def _flush_sections_and_checklist(self):
        for card in self._section_cards:
            sec_id, sec_title, sec_content = card.get_values()
            database.update_section(sec_id, sec_title, sec_content)
        for row in self._checklist_rows:
            database.update_checklist_item(row.item_id, row.rule_input.text().strip())

    def save_current_playbook(self):
        if self.current_playbook_id is None:
            return
        self._save_timer.stop()
        self._flush_sections_and_checklist()
        self._dirty = False
        self.save_status_lbl.setText("Saved")
        QTimer.singleShot(1400, lambda: self.save_status_lbl.setText("") if not self._dirty else None)
        self.data_changed.emit()

    def _confirm_delete_playbook(self, playbook_id: int):
        pb = database.get_playbook(playbook_id)
        if not pb:
            return
        descendants = database.get_descendant_ids(playbook_id)
        extra = f"\n\nThis will also delete {len(descendants)} nested sub-variant(s)." if descendants else ""
        reply = QMessageBox.question(
            self,
            "Delete Setup",
            f"Delete '{pb['title']}' and its playbook reference charts?{extra}\n\n"
            "(Logged journal trades will NOT be deleted—their setup link will simply clear.)",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if reply == QMessageBox.StandardButton.Yes:
            self._dirty = False
            self._save_timer.stop()
            database.delete_playbook(playbook_id)
            self.reload_tree()
            self.data_changed.emit()

    def _reload_blueprint(self):
        if self.current_playbook_id is None:
            self.blueprint_card.set_blueprint(None)
            return
        bp = database.get_playbook_blueprint(self.current_playbook_id)
        self.blueprint_card.set_blueprint(bp)

    def _pin_gallery_as_blueprint(self, image_id: int):
        if self.current_playbook_id is None:
            return
        database.set_playbook_blueprint(self.current_playbook_id, image_id)
        self._reload_blueprint()
        self._reload_gallery()

    def _clear_blueprint(self):
        if self.current_playbook_id is None:
            return
        bp = database.get_playbook_blueprint(self.current_playbook_id)
        database.set_playbook_blueprint(self.current_playbook_id, None)
        if bp and bp.get("category") == "Blueprint":
            database.delete_image(bp["id"])
        self._reload_blueprint()
        self._reload_gallery()

    def _upload_blueprint_image(self):
        if self.current_playbook_id is None:
            return
        path, _ = QFileDialog.getOpenFileName(
            self,
            "Select Master Blueprint Chart",
            str(Path.home() / "Desktop"),
            "Images (*.png *.jpg *.jpeg *.webp *.bmp *.gif *.tif *.tiff)",
        )
        if path:
            self._set_blueprint_from_files([path])

    def _set_blueprint_from_files(self, paths: list[str]):
        if self.current_playbook_id is None or not paths:
            return
        rel_path = database.save_image_file(paths[0], "playbook")
        img_id = database.add_image("playbook", self.current_playbook_id, rel_path, "", "", category="Blueprint")
        database.set_playbook_blueprint(self.current_playbook_id, img_id)
        self._reload_blueprint()
        self._reload_gallery()
        self.data_changed.emit()

    def _set_blueprint_from_qimage(self, qimg):
        if self.current_playbook_id is None or qimg is None or qimg.isNull():
            return
        rel_path = database.save_qimage_lossless(qimg, "playbook")
        img_id = database.add_image("playbook", self.current_playbook_id, rel_path, "", "", category="Blueprint")
        database.set_playbook_blueprint(self.current_playbook_id, img_id)
        self._reload_blueprint()
        self._reload_gallery()
        self.data_changed.emit()

    def _paste_blueprint_from_clipboard(self):
        if self.current_playbook_id is None:
            return
        clipboard = QApplication.clipboard()
        mime = clipboard.mimeData()
        if mime.hasUrls():
            paths = extract_image_paths_from_urls(mime.urls())
            if paths:
                self._set_blueprint_from_files(paths)
                return
        if mime.hasImage():
            qimg = clipboard.image()
            if not qimg.isNull():
                self._set_blueprint_from_qimage(qimg)
                return
        if mime.hasText():
            tv_url = tradingview_bridge.extract_tv_snapshot_url(mime.text())
            if tv_url:
                self._set_blueprint_from_tv_url(tv_url)
                return
        QMessageBox.information(
            self,
            "Clipboard Empty",
            "Copy a chart screenshot, image file, or TradingView Option+S link first, then click Paste Blueprint.",
        )

    def _prompt_blueprint_tv_link(self):
        if self.current_playbook_id is None:
            return
        val, ok = QInputDialog.getText(
            self,
            "Set Master Blueprint from TradingView Link",
            "Paste a TradingView Option+S link (https://www.tradingview.com/x/...):",
        )
        if ok and val.strip():
            self._set_blueprint_from_tv_url(val.strip())

    def _set_blueprint_from_tv_url(self, url_text: str):
        if self.current_playbook_id is None:
            return
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            rel_path, share_url, err = tradingview_bridge.download_tv_snapshot_png(url_text, "playbook")
        finally:
            QApplication.restoreOverrideCursor()
        if not rel_path:
            QMessageBox.warning(self, "TradingView Snapshot Failed", err)
            return
        img_id = database.add_image("playbook", self.current_playbook_id, rel_path, "", "", category="Blueprint")
        database.set_image_source_url(img_id, share_url)
        database.set_playbook_blueprint(self.current_playbook_id, img_id)
        self._reload_blueprint()
        self._reload_gallery()
        self.data_changed.emit()

    def _import_gallery_tv_link(self):
        if self.current_playbook_id is None:
            return
        raw = self.gal_tv_input.text().strip()
        if not raw:
            return
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            rel_path, share_url, err = tradingview_bridge.download_tv_snapshot_png(raw, "playbook")
        finally:
            QApplication.restoreOverrideCursor()
        if not rel_path:
            QMessageBox.warning(self, "TradingView Snapshot Failed", err)
            return
        cat = "Trap" if self._active_gallery_cat == "Trap" else "Example"
        img_id = database.add_image("playbook", self.current_playbook_id, rel_path, "", "", category=cat)
        database.set_image_source_url(img_id, share_url)
        self.gal_tv_input.clear()
        self._reload_gallery()
        self.data_changed.emit()

    def _import_gallery_tv_as_blueprint(self):
        if self.current_playbook_id is None:
            return
        raw = self.gal_tv_input.text().strip()
        if not raw:
            return
        self._set_blueprint_from_tv_url(raw)
        self.gal_tv_input.clear()

    def _reload_sections(self):
        self._section_cards.clear()
        clear_layout(self.sections_grid)

        sections = database.get_sections(self.current_playbook_id)
        self.no_sections_lbl.setVisible(len(sections) == 0)

        for idx, sec in enumerate(sections):
            card = SectionCard(sec["id"], sec["title"], sec["content"])
            card.changed.connect(self._mark_dirty)
            card.move_requested.connect(self._move_section)
            card.delete_requested.connect(self._delete_section)
            self._section_cards.append(card)
            self.sections_grid.addWidget(card, idx // 2, idx % 2)

    def _add_section(self):
        if self.current_playbook_id is None:
            return
        self._flush_sections_and_checklist()
        database.add_section(self.current_playbook_id, "NEW SECTION", "")
        self._reload_sections()
        if self._section_cards:
            self._section_cards[-1].title_input.setFocus()
            self._section_cards[-1].title_input.selectAll()

    def _move_section(self, section_id: int, direction: int):
        if self.current_playbook_id is None:
            return
        self._flush_sections_and_checklist()
        database.swap_section_order(self.current_playbook_id, section_id, direction)
        self._reload_sections()

    def _delete_section(self, section_id: int):
        if self.current_playbook_id is None:
            return
        self._flush_sections_and_checklist()
        database.delete_section(section_id)
        self._reload_sections()

    def _reload_checklist(self):
        self._checklist_rows.clear()
        clear_layout(self.checklist_layout)

        items = database.get_checklist(self.current_playbook_id)
        if not items:
            lbl = QLabel("No checklist rules yet. Click '+ Add Rule' to verify entries in the Journal.")
            lbl.setObjectName("CardMeta")
            lbl.setWordWrap(True)
            self.checklist_layout.addWidget(lbl)
            return

        for idx, it in enumerate(items, 1):
            row = ChecklistRow(it["id"], it["rule_text"], idx)
            row.changed.connect(self._mark_dirty)
            row.move_requested.connect(self._move_checklist_item)
            row.delete_requested.connect(self._delete_checklist_item)
            self._checklist_rows.append(row)
            self.checklist_layout.addWidget(row)

    def _add_checklist_item(self):
        if self.current_playbook_id is None:
            return
        self._flush_sections_and_checklist()
        database.add_checklist_item(self.current_playbook_id, "")
        self._reload_checklist()
        if self._checklist_rows:
            self._checklist_rows[-1].rule_input.setFocus()

    def _move_checklist_item(self, item_id: int, direction: int):
        if self.current_playbook_id is None:
            return
        self._flush_sections_and_checklist()
        database.swap_checklist_order(self.current_playbook_id, item_id, direction)
        self._reload_checklist()

    def _delete_checklist_item(self, item_id: int):
        if self.current_playbook_id is None:
            return
        self._flush_sections_and_checklist()
        database.delete_checklist_item(item_id)
        self._reload_checklist()

    def _reload_gallery(self):
        clear_layout(self.gallery_grid)
        self._active_gallery_deck = []
        if self.current_playbook_id is None:
            return

        pb = database.get_playbook(self.current_playbook_id)
        pb_title = pb["title"] if pb else ""
        bp = database.get_playbook_blueprint(self.current_playbook_id)
        bp_id = bp["id"] if bp else None

        examples = database.get_images("playbook", self.current_playbook_id, category="Example")
        traps = database.get_images("playbook", self.current_playbook_id, category="Trap")
        for r in examples:
            r["_setup_title"] = pb_title
        for r in traps:
            r["_setup_title"] = pb_title

        self.btn_tab_examples.setText(f"Textbook Examples ({len(examples)})")
        self.btn_tab_traps.setText(f"Traps && Fakeouts ({len(traps)})")

        if self._active_gallery_cat == "Contrast":
            inc_sub = self.btn_sub_toggle.isChecked() if self.btn_sub_toggle.isVisible() else False
            losing_imgs = database.get_losing_trade_images_for_playbook(
                self.current_playbook_id,
                include_subvariants=inc_sub,
                status_filter=self._current_status_filter(),
            )
            right_items = traps + losing_imgs
            self._active_gallery_deck = examples + right_items
            self.gallery_empty_lbl.setVisible(len(examples) == 0 and len(right_items) == 0)
            self.gallery_empty_lbl.setText(
                "Add Textbook Examples, Traps, or losing trade screenshots to compare side-by-side."
            )
            if not examples and not right_items:
                return

            split_host = QWidget()
            split_host.setObjectName("TransparentWrap")
            sh = QHBoxLayout(split_host)
            sh.setContentsMargins(0, 0, 0, 0)
            sh.setSpacing(14)

            left_col = QFrame()
            left_col.setObjectName("ContrastColWin")
            lc = QVBoxLayout(left_col)
            lc.setContentsMargins(12, 10, 12, 12)
            lc.setSpacing(10)
            l_hdr = QLabel(f"TEXTBOOK WINNERS ({len(examples)})")
            l_hdr.setStyleSheet("color: #30D158; font-size: 11px; font-weight: 700; letter-spacing: 0.7px; background: transparent;")
            lc.addWidget(l_hdr)
            if not examples:
                e_l = QLabel("No Textbook Examples yet.")
                e_l.setObjectName("CardMeta")
                lc.addWidget(e_l)
            else:
                for rec in examples:
                    card = ImageCard(rec, is_blueprint=(rec["id"] == bp_id))
                    card.open_requested.connect(self._open_lightbox)
                    card.delete_requested.connect(self._delete_image)
                    card.move_category_requested.connect(self._move_image_category)
                    card.pin_blueprint_requested.connect(self._pin_gallery_as_blueprint)
                    lc.addWidget(card)
            lc.addStretch()

            right_col = QFrame()
            right_col.setObjectName("ContrastColTrap")
            rc = QVBoxLayout(right_col)
            rc.setContentsMargins(12, 10, 12, 12)
            rc.setSpacing(10)
            r_hdr = QLabel(f"TRAPS & LOSING TRADES ({len(right_items)})")
            r_hdr.setStyleSheet("color: #FF6961; font-size: 11px; font-weight: 700; letter-spacing: 0.7px; background: transparent;")
            rc.addWidget(r_hdr)
            if not right_items:
                e_r = QLabel("No Traps or losing linked trade charts yet.")
                e_r.setObjectName("CardMeta")
                rc.addWidget(e_r)
            else:
                for rec in right_items:
                    is_tr = bool(rec.get("is_losing_trade"))
                    card = ImageCard(rec, is_blueprint=(not is_tr and rec["id"] == bp_id), readonly_trade=is_tr)
                    card.open_requested.connect(lambda r=rec: self._open_lightbox(r, auto_compare=True))
                    if not is_tr:
                        card.delete_requested.connect(self._delete_image)
                        card.move_category_requested.connect(self._move_image_category)
                        card.pin_blueprint_requested.connect(self._pin_gallery_as_blueprint)
                    rc.addWidget(card)
            rc.addStretch()

            sh.addWidget(left_col, 1)
            sh.addWidget(right_col, 1)
            self.gallery_grid.addWidget(split_host, 0, 0, 1, 3)
            return

        imgs = examples if self._active_gallery_cat == "Example" else traps
        self._active_gallery_deck = list(imgs)
        cat_label = "Textbook Examples" if self._active_gallery_cat == "Example" else "Traps & Fakeouts"
        self.gallery_empty_lbl.setText(
            f"No {cat_label} yet. Drop PNG/JPG charts here, click Upload, or press ⌘V."
        )
        self.gallery_empty_lbl.setVisible(len(imgs) == 0)

        for idx, rec in enumerate(imgs):
            card = ImageCard(rec, is_blueprint=(rec["id"] == bp_id))
            card.open_requested.connect(self._open_lightbox)
            card.delete_requested.connect(self._delete_image)
            card.move_category_requested.connect(self._move_image_category)
            card.pin_blueprint_requested.connect(self._pin_gallery_as_blueprint)
            self.gallery_grid.addWidget(card, idx // 3, idx % 3)

        if 0 < len(imgs) < 3:
            for empty_col in range(len(imgs), 3):
                spacer = QWidget()
                spacer.setObjectName("TransparentWrap")
                spacer.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Ignored)
                self.gallery_grid.addWidget(spacer, 0, empty_col)

    def _move_image_category(self, image_id: int, new_category: str):
        with database.get_conn() as conn:
            conn.execute("UPDATE images SET category = ? WHERE id = ?", (new_category, image_id))
        self._reload_gallery()

    def _upload_images(self):
        if self.current_playbook_id is None:
            return
        files, _ = QFileDialog.getOpenFileNames(
            self,
            "Select Reference Charts",
            str(Path.home() / "Desktop"),
            "Images (*.png *.jpg *.jpeg *.webp *.bmp *.gif *.tif *.tiff)",
        )
        if files:
            self._add_image_files(files)

    def _add_image_files(self, paths: list[str]):
        if self.current_playbook_id is None:
            return
        for path in paths:
            rel_path = database.save_image_file(path, "playbook")
            database.add_image(
                "playbook",
                self.current_playbook_id,
                rel_path,
                "",
                "",
                category=("Trap" if self._active_gallery_cat == "Trap" else "Example"),
            )
        self._reload_gallery()
        self.data_changed.emit()

    def _add_qimage(self, qimg):
        if self.current_playbook_id is None or qimg is None or qimg.isNull():
            return
        rel_path = database.save_qimage_lossless(qimg, "playbook")
        database.add_image(
            "playbook",
            self.current_playbook_id,
            rel_path,
            "",
            "",
            category=("Trap" if self._active_gallery_cat == "Trap" else "Example"),
        )
        self._reload_gallery()
        self.data_changed.emit()

    def paste_from_clipboard(self):
        if self.current_playbook_id is None:
            return
        clipboard = QApplication.clipboard()
        mime = clipboard.mimeData()

        if mime.hasUrls():
            paths = extract_image_paths_from_urls(mime.urls())
            if paths:
                self._add_image_files(paths)
                return

        if mime.hasImage():
            qimg = clipboard.image()
            if not qimg.isNull():
                self._add_qimage(qimg)
                return
        if mime.hasText():
            tv_url = tradingview_bridge.extract_tv_snapshot_url(mime.text())
            if tv_url:
                QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
                try:
                    rel_path, share_url, err = tradingview_bridge.download_tv_snapshot_png(tv_url, "playbook")
                finally:
                    QApplication.restoreOverrideCursor()
                if not rel_path:
                    QMessageBox.warning(self, "TradingView Snapshot Failed", err)
                    return
                cat = "Trap" if self._active_gallery_cat == "Trap" else "Example"
                img_id = database.add_image("playbook", self.current_playbook_id, rel_path, "", "", category=cat)
                database.set_image_source_url(img_id, share_url)
                self._reload_gallery()
                self.data_changed.emit()
                return

        QMessageBox.information(
            self,
            "Clipboard Empty",
            "No image found in your clipboard.\nCopy a chart screenshot or image file first, then press ⌘V.",
        )

    def eventFilter(self, obj, event):
        if (
            self.isVisible()
            and self.current_playbook_id is not None
            and event.type() == QEvent.Type.KeyPress
            and event.matches(QKeySequence.StandardKey.Paste)
        ):
            clipboard = QApplication.clipboard()
            mime = clipboard.mimeData()
            focus_w = QApplication.focusWidget()
            in_text_input = isinstance(focus_w, (QLineEdit, QTextEdit))

            if mime.hasUrls():
                paths = extract_image_paths_from_urls(mime.urls())
                if paths:
                    self._add_image_files(paths)
                    return True

            if mime.hasText() and not in_text_input and tradingview_bridge.extract_tv_snapshot_url(mime.text()):
                self.paste_from_clipboard()
                return True
            if mime.hasImage() and (not in_text_input or not mime.hasText()):
                self.paste_from_clipboard()
                return True

        return super().eventFilter(obj, event)

    def _open_lightbox(self, img_record: dict, auto_compare: bool = False):
        full_path = database.resolve_image_path(img_record["file_path"])
        if not full_path.exists():
            QMessageBox.warning(self, "File Missing", f"Could not locate:\n{full_path}")
            return
        bp = database.get_playbook_blueprint(self.current_playbook_id) if self.current_playbook_id is not None else None
        deck = list(self._active_gallery_deck) if self._active_gallery_deck else [img_record]
        start_idx = next((i for i, r in enumerate(deck) if r.get("id") == img_record.get("id")), -1)
        if start_idx < 0:
            deck = [img_record] + deck
            start_idx = 0
        dlg = ChartStudyLightbox(
            deck,
            start_index=start_idx,
            blueprint_record=bp,
            initial_compare=auto_compare,
            default_playbook_id=self.current_playbook_id,
            parent=self,
        )
        dlg.details_saved.connect(self._on_lightbox_saved)
        dlg.exec()

    def _on_lightbox_saved(self, image_id: int, timeframe: str, caption: str):
        database.update_image(image_id, timeframe, caption)
        self._reload_blueprint()
        self._reload_gallery()

    def _delete_image(self, image_id: int):
        if self.current_playbook_id is not None:
            bp = database.get_playbook_blueprint(self.current_playbook_id)
            if bp and bp["id"] == image_id:
                database.set_playbook_blueprint(self.current_playbook_id, None)
        database.delete_image(image_id)
        self._reload_blueprint()
        self._reload_gallery()
        self.data_changed.emit()

    def refresh_linked_trades(self):
        if self.current_playbook_id is not None:
            self.reload_tree(select_id=self.current_playbook_id)
        else:
            self.reload_tree()

    def select_playbook(self, playbook_id: int):
        if self._dirty and self.current_playbook_id is not None:
            self.save_current_playbook()
        self.reload_tree(select_id=playbook_id)

    def _open_schematic_builder(self, playbook_id: int | bool | None = None):
        pid = self.current_playbook_id if (playbook_id is None or isinstance(playbook_id, bool)) else int(playbook_id)
        if pid is None:
            return
        if self._dirty:
            self.save_current_playbook()
        pb = database.get_playbook(pid)
        if not pb:
            return
        initial_sc = desk_data.get_playbook_schematic(pid)
        if initial_sc is None and pb.get("parent_id") is not None:
            initial_sc = desk_data.get_playbook_schematic(int(pb["parent_id"]))
        dlg = SchematicBuilderDialog(pb["title"], initial_sc, parent=self)
        if dlg.exec() == QDialog.DialogCode.Accepted and dlg.result_schematic() is not None:
            desk_data.save_playbook_schematic(pid, dlg.result_schematic(), pin_to_playbook=True)
            self._reload_blueprint()
            self._reload_gallery()
            self.data_changed.emit()
