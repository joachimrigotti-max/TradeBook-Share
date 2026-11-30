from __future__ import annotations

import subprocess
from pathlib import Path

from PySide6.QtCore import Qt, QUrl, Signal
from PySide6.QtGui import QAction, QIcon, QPixmap
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMenu,
    QPushButton,
    QSizePolicy,
    QTextEdit,
    QVBoxLayout,
)

import database
from blueprint_card import CoverChartThumb

IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp", ".bmp", ".gif", ".tif", ".tiff"}


def resolve_macos_url(url: QUrl) -> Path | None:
    if not url.isLocalFile():
        return None
    local = url.toLocalFile()
    if local.startswith("/.file/id="):
        url_str = url.toString()
        try:
            jxa = (
                "function run(argv) {"
                ' ObjC.import("Foundation");'
                " var u = $.NSURL.URLWithString(argv[0]);"
                " var fp = u.filePathURL;"
                ' return fp ? ObjC.unwrap(fp.path) : "";'
                " }"
            )
            out = subprocess.check_output(
                ["osascript", "-l", "JavaScript", "-e", jxa, url_str],
                text=True,
                stderr=subprocess.DEVNULL,
                timeout=2,
            ).strip()
            if out:
                local = out
        except Exception:
            return None
    p = Path(local)
    return p if p.exists() and p.is_file() else None


def extract_image_paths_from_urls(urls: list[QUrl]) -> list[str]:
    valid: list[str] = []
    for url in urls:
        p = resolve_macos_url(url)
        if p is not None and p.suffix.lower() in IMAGE_EXTS:
            valid.append(str(p))
    return valid


def mime_might_contain_image(mime) -> bool:
    if mime.hasUrls():
        for url in mime.urls():
            if url.isLocalFile():
                local = url.toLocalFile()
                if local.startswith("/.file/id="):
                    return True
                if Path(local).suffix.lower() in IMAGE_EXTS:
                    return True
    if mime.hasImage():
        return True
    return False


class NoWheelComboBox(QComboBox):
    def wheelEvent(self, event):
        event.ignore()


class AutoResizingTextEdit(QTextEdit):
    def __init__(self, placeholder: str = "", min_height: int = 70):
        super().__init__()
        self._min_height = min_height
        self.setAcceptRichText(False)
        self.setAcceptDrops(False)
        self.setPlaceholderText(placeholder)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setMinimumHeight(min_height)
        self.document().documentLayout().documentSizeChanged.connect(self._adjust_height)
        self._adjust_height()

    def _adjust_height(self):
        doc_h = self.document().size().height()
        target = max(self._min_height, int(doc_h) + 18)
        if self.height() != target:
            self.setFixedHeight(target)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._adjust_height()

    def wheelEvent(self, event):
        event.ignore()


class EditSetupDialog(QDialog):
    """Modal opened from 'Edit Setup' to edit Title, Parent, #Tag, or Delete."""

    def __init__(self, playbook: dict, parent=None):
        super().__init__(parent)
        self.playbook = playbook
        self.action_taken: str = "save"

        self.setWindowTitle("Edit Setup")
        self.resize(480, 250)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(22, 20, 22, 18)
        layout.setSpacing(14)

        hdr = QLabel("Setup Settings")
        hdr.setObjectName("CardTitle")
        layout.addWidget(hdr)

        form = QFormLayout()
        form.setSpacing(10)

        self.title_edit = QLineEdit(playbook["title"])
        self.title_edit.setPlaceholderText("Setup Name...")

        self.parent_combo = NoWheelComboBox()
        self.parent_combo.addItem("None (Master Setup)", 0)
        excluded = {playbook["id"]} | database.get_descendant_ids(playbook["id"])
        for other in database.get_all_playbooks():
            if other["id"] not in excluded:
                self.parent_combo.addItem(other["title"], other["id"])
        target_parent = playbook["parent_id"] if playbook["parent_id"] is not None else 0
        idx = self.parent_combo.findData(target_parent)
        self.parent_combo.setCurrentIndex(idx if idx >= 0 else 0)

        self.tag_edit = QLineEdit(playbook.get("associated_tag") or "")
        self.tag_edit.setPlaceholderText("#BBOS")

        form.addRow("Setup Title:", self.title_edit)
        form.addRow("Parent Setup:", self.parent_combo)
        form.addRow("Linked #Tag:", self.tag_edit)
        layout.addLayout(form)

        self.error_lbl = QLabel("")
        self.error_lbl.setStyleSheet("color: #FF453A; font-size: 12px; background: transparent;")
        self.error_lbl.hide()
        layout.addWidget(self.error_lbl)

        layout.addStretch()

        btn_row = QHBoxLayout()
        btn_row.setSpacing(8)

        btn_del = QPushButton("Delete")
        btn_del.setObjectName("DangerButton")
        btn_del.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_del.clicked.connect(self._on_delete)

        btn_sub = QPushButton("+ Sub-Variant")
        btn_sub.setObjectName("SecondaryButton")
        btn_sub.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_sub.clicked.connect(self._on_subvariant)

        btn_cancel = QPushButton("Cancel")
        btn_cancel.setObjectName("SecondaryButton")
        btn_cancel.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_cancel.clicked.connect(self.reject)

        btn_save = QPushButton("Save Changes")
        btn_save.setObjectName("PrimaryButton")
        btn_save.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_save.clicked.connect(self._on_save)

        btn_row.addWidget(btn_del)
        btn_row.addWidget(btn_sub)
        btn_row.addStretch()
        btn_row.addWidget(btn_cancel)
        btn_row.addWidget(btn_save)
        layout.addLayout(btn_row)

    def _on_save(self):
        new_title = self.title_edit.text().strip() or "Untitled Setup"
        raw_parent = self.parent_combo.currentData()
        new_parent = None if raw_parent in (None, 0) else int(raw_parent)
        raw_tag = self.tag_edit.text().strip()

        old_tag = self.playbook.get("associated_tag") or ""
        if (
            self.playbook["title"] == "Untitled Setup"
            and new_title != "Untitled Setup"
            and raw_tag == old_tag
            and old_tag.startswith("#untitled_setup")
        ):
            raw_tag = database.slugify_tag(new_title)

        ok, err = database.update_playbook(self.playbook["id"], new_title, new_parent, raw_tag)
        if not ok:
            self.error_lbl.setText(err)
            self.error_lbl.show()
            return

        self.action_taken = "save"
        self.accept()

    def _on_subvariant(self):
        self.action_taken = "subvariant"
        self.accept()

    def _on_delete(self):
        self.action_taken = "delete"
        self.accept()


class SectionCard(QFrame):
    changed = Signal()
    move_requested = Signal(int, int)
    delete_requested = Signal(int)

    def __init__(self, section_id: int, title: str, content: str):
        super().__init__()
        self.section_id = section_id
        self.setObjectName("BentoRuleCard")
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 13, 16, 14)
        layout.setSpacing(6)

        top = QHBoxLayout()
        top.setSpacing(4)

        self.title_input = QLineEdit(title)
        self.title_input.setObjectName("BentoRuleTitleInput")
        self.title_input.setPlaceholderText("SECTION TITLE (E.G. MARKET CONTEXT)")
        self.title_input.textChanged.connect(lambda *_: self.changed.emit())
        top.addWidget(self.title_input, 1)

        btn_up = QPushButton("↑")
        btn_up.setObjectName("SubtleIconButton")
        btn_up.setToolTip("Move section up")
        btn_up.setFixedSize(24, 24)
        btn_up.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_up.clicked.connect(lambda: self.move_requested.emit(self.section_id, -1))

        btn_down = QPushButton("↓")
        btn_down.setObjectName("SubtleIconButton")
        btn_down.setToolTip("Move section down")
        btn_down.setFixedSize(24, 24)
        btn_down.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_down.clicked.connect(lambda: self.move_requested.emit(self.section_id, 1))

        btn_del = QPushButton("×")
        btn_del.setObjectName("DangerIconButton")
        btn_del.setToolTip("Delete section")
        btn_del.setFixedSize(24, 24)
        btn_del.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_del.clicked.connect(lambda: self.delete_requested.emit(self.section_id))

        top.addWidget(btn_up)
        top.addWidget(btn_down)
        top.addWidget(btn_del)
        layout.addLayout(top)

        self.content_edit = AutoResizingTextEdit("Write rules, context, or triggers...", min_height=66)
        self.content_edit.setObjectName("BentoRuleBodyInput")
        self.content_edit.setPlainText(content)
        self.content_edit.textChanged.connect(lambda *_: self.changed.emit())
        layout.addWidget(self.content_edit)

    def get_values(self) -> tuple[int, str, str]:
        return self.section_id, self.title_input.text(), self.content_edit.toPlainText()


class ChecklistRow(QFrame):
    changed = Signal()
    move_requested = Signal(int, int)
    delete_requested = Signal(int)

    def __init__(self, item_id: int, rule_text: str, index_num: int):
        super().__init__()
        self.item_id = item_id
        self.setStyleSheet("background: transparent; border: none;")

        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 1, 0, 1)
        layout.setSpacing(8)

        num_lbl = QLabel(f"{index_num}.")
        num_lbl.setStyleSheet("color: #7D818C; font-size: 13px; font-weight: 500; min-width: 18px; background: transparent;")
        layout.addWidget(num_lbl)

        box_icon = QLabel("☐")
        box_icon.setStyleSheet("color: #5C606B; font-size: 15px; background: transparent;")
        layout.addWidget(box_icon)

        self.rule_input = QLineEdit(rule_text)
        self.rule_input.setObjectName("BentoChecklistInput")
        self.rule_input.setPlaceholderText("Add checklist rule...")
        self.rule_input.textChanged.connect(lambda *_: self.changed.emit())
        layout.addWidget(self.rule_input, 1)

        btn_up = QPushButton("↑")
        btn_up.setObjectName("SubtleIconButton")
        btn_up.setFixedSize(22, 22)
        btn_up.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_up.clicked.connect(lambda: self.move_requested.emit(self.item_id, -1))

        btn_down = QPushButton("↓")
        btn_down.setObjectName("SubtleIconButton")
        btn_down.setFixedSize(22, 22)
        btn_down.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_down.clicked.connect(lambda: self.move_requested.emit(self.item_id, 1))

        btn_del = QPushButton("×")
        btn_del.setObjectName("DangerIconButton")
        btn_del.setFixedSize(22, 22)
        btn_del.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_del.clicked.connect(lambda: self.delete_requested.emit(self.item_id))

        layout.addWidget(btn_up)
        layout.addWidget(btn_down)
        layout.addWidget(btn_del)


class ImageCard(QFrame):
    open_requested = Signal(dict)
    delete_requested = Signal(int)
    move_category_requested = Signal(int, str)
    pin_blueprint_requested = Signal(int)

    def __init__(self, img_record: dict, is_blueprint: bool = False, readonly_trade: bool = False):
        super().__init__()
        self.img_record = img_record
        self.is_blueprint = is_blueprint
        self.setObjectName("GalleryCard")

        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setSpacing(6)

        self.thumb_btn = CoverChartThumb(min_h=160, max_h=245, radius=8, mode='cover', use_lossless=False)
        self.thumb_btn.clicked.connect(lambda: self.open_requested.emit(self.img_record))
        if not readonly_trade:
            self.thumb_btn.context_menu_requested.connect(self._show_img_ctx_menu)
        self.thumb_btn.set_image_record(img_record["file_path"])
        layout.addWidget(self.thumb_btn)

        footer = QHBoxLayout()
        footer.setSpacing(5)

        tf = img_record.get("timeframe", "").strip()
        if tf:
            tf_badge = QLabel(tf)
            tf_badge.setObjectName("PillBlue")
            footer.addWidget(tf_badge)

        cap_text = img_record.get("caption", "").strip() or "Click to zoom & caption"
        cap_lbl = QLabel(cap_text)
        cap_lbl.setObjectName("CardMeta")
        cap_lbl.setWordWrap(False)
        footer.addWidget(cap_lbl, 1)

        if readonly_trade:
            tr = img_record.get("trade") or {}
            r_v = float(tr.get("r_multiple") or 0.0)
            loss_badge = QLabel(f"{tr.get('symbol', '')} {r_v:+.2f}R")
            loss_badge.setObjectName("MicroBadgeRed")
            footer.addWidget(loss_badge)
        else:
            btn_pin = QPushButton("Pin")
            btn_pin.setObjectName("PinStarButtonActive" if is_blueprint else "PinStarButton")
            btn_pin.setToolTip("Pinned as Master Blueprint" if is_blueprint else "Set as Master Blueprint")
            btn_pin.setFixedSize(24, 24)
            btn_pin.setCursor(Qt.CursorShape.PointingHandCursor)
            btn_pin.clicked.connect(lambda: self.pin_blueprint_requested.emit(img_record["id"]))
            footer.addWidget(btn_pin)

            btn_del = QPushButton("×")
            btn_del.setObjectName("DangerIconButton")
            btn_del.setToolTip("Remove chart")
            btn_del.setFixedSize(22, 22)
            btn_del.setCursor(Qt.CursorShape.PointingHandCursor)
            btn_del.clicked.connect(lambda: self.delete_requested.emit(img_record["id"]))
            footer.addWidget(btn_del)

        layout.addLayout(footer)

    def _show_img_ctx_menu(self, pos):
        cur = self.img_record.get("category") or "Example"
        target = "Trap" if cur == "Example" else "Example"
        move_lbl = "Move to Traps & Fakeouts" if target == "Trap" else "Move to Textbook Examples"

        menu = QMenu(self)
        act_pin = QAction("Set as Master Blueprint", self)
        act_pin.triggered.connect(lambda: self.pin_blueprint_requested.emit(self.img_record["id"]))
        act_move = QAction(move_lbl, self)
        act_move.triggered.connect(lambda: self.move_category_requested.emit(self.img_record["id"], target))
        act_del = QAction("Delete Chart", self)
        act_del.triggered.connect(lambda: self.delete_requested.emit(self.img_record["id"]))

        menu.addAction(act_pin)
        menu.addAction(act_move)
        menu.addSeparator()
        menu.addAction(act_del)
        menu.exec(self.thumb_btn.mapToGlobal(pos))


class GalleryDropZone(QFrame):
    files_dropped = Signal(list)
    qimage_dropped = Signal(object)

    def __init__(self):
        super().__init__()
        self.setObjectName("DropZone")
        self.setAcceptDrops(True)
        self.setMinimumHeight(130)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)

    def dragEnterEvent(self, event):
        if mime_might_contain_image(event.mimeData()):
            self.setProperty("dragging", True)
            self.style().unpolish(self)
            self.style().polish(self)
            event.acceptProposedAction()
            return
        event.ignore()

    def dragMoveEvent(self, event):
        if mime_might_contain_image(event.mimeData()):
            event.acceptProposedAction()
            return
        event.ignore()

    def dragLeaveEvent(self, event):
        self.setProperty("dragging", False)
        self.style().unpolish(self)
        self.style().polish(self)
        super().dragLeaveEvent(event)

    def dropEvent(self, event):
        self.setProperty("dragging", False)
        self.style().unpolish(self)
        self.style().polish(self)
        mime = event.mimeData()

        if mime.hasUrls():
            paths = extract_image_paths_from_urls(mime.urls())
            if paths:
                self.files_dropped.emit(paths)
                event.acceptProposedAction()
                return

        if mime.hasImage():
            qimg = mime.imageData()
            if qimg is not None and not qimg.isNull():
                self.qimage_dropped.emit(qimg)
                event.acceptProposedAction()
                return

        event.ignore()
