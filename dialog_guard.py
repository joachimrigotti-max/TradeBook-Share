from __future__ import annotations

import re
import traceback
import weakref

from PySide6.QtCore import QEvent, QObject, QSize, Qt, QTimer
from PySide6.QtWidgets import (
    QAbstractSpinBox,
    QApplication,
    QBoxLayout,
    QColorDialog,
    QComboBox,
    QDialog,
    QFileDialog,
    QFontDialog,
    QFrame,
    QInputDialog,
    QLabel,
    QLayout,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSpinBox,
    QWidget,
)

_NATIVE_SKIP = (QMessageBox, QFileDialog, QInputDialog, QColorDialog, QFontDialog)
_SINGLE_AMP_RE = re.compile(r"(?<!&)&(?!&)")
_LEGACY_JOURNAL_PREFIXES = ("strategy (perfect)", "execution (actual)", "execution gap")


class _StayHiddenFilter(QObject):
    """Keeps retired legacy widgets hidden even if an older hook calls .show() on refresh."""

    def eventFilter(self, obj, event):
        if event.type() == QEvent.Type.Show and isinstance(obj, QWidget):
            obj.hide()
            return True
        return super().eventFilter(obj, event)


def _find_box_layout_containing(root_layout: QLayout | None, target: QWidget, depth: int = 0) -> QBoxLayout | None:
    if root_layout is None or depth > 6:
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


class AppDialogLayoutGuard(QObject):
    """
    Global UI invariant enforced across TradeBook:
      1. Prevents form inputs inside dialogs from compressing or misaligning embedded QLineEdits.
      2. Auto-escapes single '&' in dialog QPushButton labels so macOS never renders mnemonic underlines.
      3. Locks dialog minimumSize to true content minimumSizeHint so modals cannot shrink into a messy state.
      4. Expands initial dialog geometry so all controls are visible on open and centers cleanly on parent.
      5. Retires the legacy Trading Journal 'Strategy (Perfect) / Execution Gap' top strip cleanly.
    """

    def __init__(self, app: QApplication):
        super().__init__(app)
        self._guarded: set[int] = set()
        self._journal_cleaned: set[int] = set()
        self._stay_hidden = _StayHiddenFilter(self)

    def eventFilter(self, obj, event):
        try:
            if event.type() == QEvent.Type.Show:
                if isinstance(obj, QDialog) and not isinstance(obj, _NATIVE_SKIP):
                    oid = id(obj)
                    if oid not in self._guarded:
                        self._guarded.add(oid)
                        obj.destroyed.connect(lambda _=None, k=oid: self._guarded.discard(k))
                        self.enforce_dialog(obj, recenter=True)
                        ref = weakref.ref(obj)
                        QTimer.singleShot(0, lambda r=ref: self._safe_recheck(r))
                elif isinstance(obj, QLabel) and not isinstance(obj.window(), QDialog):
                    txt = (obj.text() or "").strip().lower()
                    if any(txt.startswith(p) for p in _LEGACY_JOURNAL_PREFIXES):
                        host = obj.window()
                        if host is not None and id(host) not in self._journal_cleaned:
                            ref = weakref.ref(host)
                            QTimer.singleShot(0, lambda r=ref: self._cleanup_legacy_journal_header(r))
        except Exception:
            traceback.print_exc()
        return super().eventFilter(obj, event)

    def _hide_permanently(self, widget: QWidget):
        widget.hide()
        widget.installEventFilter(self._stay_hidden)

    def _cleanup_legacy_journal_header(self, win_ref):
        try:
            win = win_ref()
            if win is None or isinstance(win, QDialog) or id(win) in self._journal_cleaned:
                return

            log_btn = None
            for b in win.findChildren(QPushButton):
                if "log trade" in (b.text() or "").strip().lower() and not isinstance(b.window(), QDialog):
                    log_btn = b
                    break
            if log_btn is None:
                return

            legacy_lbls: list[QLabel] = []
            journal_root = log_btn.parentWidget()
            hops = 0
            while journal_root is not None and journal_root is not win and hops < 8:
                found = [
                    l for l in journal_root.findChildren(QLabel)
                    if any((l.text() or "").strip().lower().startswith(p) for p in _LEGACY_JOURNAL_PREFIXES)
                ]
                if found:
                    legacy_lbls = found
                    break
                journal_root = journal_root.parentWidget()
                hops += 1

            if not legacy_lbls or journal_root is None:
                return

            for lbl in legacy_lbls:
                self._hide_permanently(lbl)

            strip = legacy_lbls[0].parentWidget()
            if strip is not None and strip is not journal_root and not strip.isAncestorOf(log_btn):
                sh = 0
                while (
                    strip.parentWidget() is not None
                    and strip.parentWidget() is not journal_root
                    and not strip.parentWidget().isAncestorOf(log_btn)
                    and sh < 4
                ):
                    strip = strip.parentWidget()
                    sh += 1

                conf_btn = None
                for b in strip.findChildren(QPushButton):
                    if "confluence" in (b.text() or "").strip().lower():
                        conf_btn = b
                        break

                if conf_btn is not None:
                    hdr_owner = log_btn.parentWidget()
                    hdr_lay = _find_box_layout_containing(hdr_owner.layout() if hdr_owner else None, log_btn)
                    if hdr_lay is not None and hdr_owner is not None and not conf_btn.isAncestorOf(hdr_owner):
                        insert_idx = hdr_lay.indexOf(log_btn)
                        for i in range(hdr_lay.count()):
                            w = hdr_lay.itemAt(i).widget()
                            if isinstance(w, QPushButton) and "r-only" in (w.text() or "").lower():
                                insert_idx = min(insert_idx, i)
                                break
                        conf_btn.setToolTip("Filter Journal Charts by Confluences")
                        conf_btn.setText("Confluences")
                        hdr_lay.insertWidget(max(0, insert_idx), conf_btn)

                remaining = [
                    w for w in strip.findChildren(QWidget)
                    if w is not strip
                    and w not in legacy_lbls
                    and isinstance(w, (QPushButton, QComboBox, QLineEdit, QLabel))
                    and w.isVisibleTo(strip)
                ]
                if not remaining and type(strip) in (QFrame, QWidget):
                    self._hide_permanently(strip)

            self._journal_cleaned.add(id(win))
        except Exception:
            traceback.print_exc()

    def _safe_recheck(self, dlg_ref):
        try:
            dlg = dlg_ref()
            if dlg is not None and dlg.isVisible() and not dlg.isMaximized() and not dlg.isFullScreen():
                self.enforce_dialog(dlg, recenter=False)
        except Exception:
            traceback.print_exc()

    @staticmethod
    def enforce_dialog(dlg: QDialog, recenter: bool = True):
        if dlg.objectName() == "StudyLightboxDialog" or dlg.isMaximized() or dlg.isFullScreen():
            return

        for btn in dlg.findChildren(QPushButton):
            txt = btn.text() or ""
            if "&" in txt:
                fixed = _SINGLE_AMP_RE.sub("&&", txt)
                if fixed != txt:
                    btn.setText(fixed)

        for widget_cls in (QLineEdit, QComboBox, QAbstractSpinBox):
            for w in dlg.findChildren(widget_cls):
                if isinstance(w, QLineEdit) and isinstance(w.parentWidget(), (QComboBox, QAbstractSpinBox)):
                    w.setMinimumHeight(0)
                    w.setAlignment(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft)
                    w.setStyleSheet("QLineEdit { background: transparent; border: none; padding: 0px 2px; margin: 0px; min-height: 0px; }")
                    continue
                if w.minimumHeight() < 34:
                    w.setMinimumHeight(34)
                sp = w.sizePolicy()
                if sp.verticalPolicy() != QSizePolicy.Policy.Fixed:
                    w.setSizePolicy(sp.horizontalPolicy(), QSizePolicy.Policy.Fixed)

        lay = dlg.layout()
        if lay is not None:
            lay.invalidate()
            lay.activate()

        scr = dlg.screen() or QApplication.primaryScreen()
        avail = scr.availableGeometry() if scr else None
        max_w = int(avail.width() * 0.92) if avail else 1600
        max_h = int(avail.height() * 0.90) if avail else 940

        min_hint = dlg.minimumSizeHint()
        ideal_hint = dlg.sizeHint()
        if lay is not None:
            min_hint = min_hint.expandedTo(lay.minimumSize())
            ideal_hint = ideal_hint.expandedTo(lay.sizeHint())

        has_scroll = bool(dlg.findChildren(QScrollArea))
        pad_w, pad_h = 24, 24

        req_min_w = max(dlg.minimumWidth(), min_hint.width() + pad_w)
        req_min_h = max(dlg.minimumHeight(), min_hint.height() + pad_h)

        if not has_scroll:
            req_min_w = max(req_min_w, min(ideal_hint.width() + pad_w, max_w))
            req_min_h = max(req_min_h, min(ideal_hint.height() + pad_h, max_h))

        safe_min_w = min(req_min_w, max_w)
        safe_min_h = min(req_min_h, max_h)
        dlg.setMinimumSize(QSize(safe_min_w, safe_min_h))

        target_w = min(max(dlg.width(), ideal_hint.width() + pad_w, safe_min_w), max_w)
        target_h = min(max(dlg.height(), ideal_hint.height() + pad_h, safe_min_h), max_h)
        if target_w != dlg.width() or target_h != dlg.height():
            dlg.resize(target_w, target_h)

        if recenter and avail is not None:
            pw = dlg.parentWidget()
            ref = pw.window().frameGeometry() if (pw is not None and pw.isVisible()) else avail
            x = max(avail.left() + 12, min(avail.right() - dlg.width() - 12, ref.center().x() - (dlg.width() // 2)))
            y = max(avail.top() + 12, min(avail.bottom() - dlg.height() - 12, ref.center().y() - (dlg.height() // 2)))
            dlg.move(x, y)


_GUARD_INSTANCE: AppDialogLayoutGuard | None = None


def install_app_dialog_guard(app: QApplication | None) -> AppDialogLayoutGuard | None:
    global _GUARD_INSTANCE
    if _GUARD_INSTANCE is None and app is not None:
        _GUARD_INSTANCE = AppDialogLayoutGuard(app)
        app.installEventFilter(_GUARD_INSTANCE)
    return _GUARD_INSTANCE
