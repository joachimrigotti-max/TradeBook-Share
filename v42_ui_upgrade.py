from __future__ import annotations

import re
from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import QPushButton, QTabWidget

_INSTALLED = False


def _esc_amp(text: str) -> str:
    return re.sub(r"(?<!&)&(?!&)", "&&", text) if text and "&" in text else text


def install_v42_ui_upgrade() -> None:
    """Only fixes '&' mnemonic underscores in SettingsDialog; Lightbox is now 100% native."""
    global _INSTALLED
    if _INSTALLED:
        return
    try:
        import settings_dialog
        cls = getattr(settings_dialog, "SettingsDialog", None)
        if cls is not None and not getattr(cls, "_amp_fixed", False):
            orig_init = cls.__init__

            def _new_init(self, *args, **kwargs):
                orig_init(self, *args, **kwargs)
                self.setWindowModality(Qt.WindowModality.ApplicationModal)
                tabs = getattr(self, "tabs", None)
                if isinstance(tabs, QTabWidget):
                    for i in range(tabs.count()):
                        tabs.setTabText(i, _esc_amp(tabs.tabText(i)))
                for b in self.findChildren(QPushButton):
                    if "&" in (b.text() or ""):
                        b.setText(_esc_amp(b.text()))
                QTimer.singleShot(0, lambda: (self.raise_(), self.activateWindow()))

            cls.__init__ = _new_init
            cls._amp_fixed = True
    except Exception:
        pass
    _INSTALLED = True
