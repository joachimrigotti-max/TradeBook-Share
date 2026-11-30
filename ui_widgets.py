from __future__ import annotations

from PySide6.QtCore import QPoint, QRect, QSize, Qt, Signal
from PySide6.QtWidgets import (
    QHBoxLayout,
    QLayout,
    QPushButton,
    QSizePolicy,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)


class ScrollFriendlyTextEdit(QTextEdit):
    """QTextEdit that forwards mouse-wheel/trackpad scroll to the outer scroll area."""

    def wheelEvent(self, event):
        event.ignore()


class CenteredMaxWidthWidget(QWidget):
    """Uses 100% width on smaller windows, caps & centers cleanly on ultrawide monitors."""

    def __init__(self, inner: QWidget, max_width: int = 1640, parent=None):
        super().__init__(parent)
        self._max_width = max_width
        self.setObjectName("TransparentWrap")
        self._layout = QVBoxLayout(self)
        self._layout.setContentsMargins(0, 0, 0, 0)
        self._layout.setSpacing(0)
        self._layout.addWidget(inner)

    def _update_margins(self):
        extra = max(0, self.width() - self._max_width)
        side = extra // 2
        m = self._layout.contentsMargins()
        if m.left() != side or m.right() != side:
            self._layout.setContentsMargins(side, 0, side, 0)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._update_margins()


class FlowLayout(QLayout):
    """Wraps variable-width pills/chips naturally across multiple lines."""

    def __init__(self, parent=None, margin: int = 0, h_spacing: int = 6, v_spacing: int = 6):
        super().__init__(parent)
        self._items = []
        self._h_space = h_spacing
        self._v_space = v_spacing
        self.setContentsMargins(margin, margin, margin, margin)

    def addItem(self, item):
        self._items.append(item)

    def count(self) -> int:
        return len(self._items)

    def itemAt(self, index: int):
        if 0 <= index < len(self._items):
            return self._items[index]
        return None

    def takeAt(self, index: int):
        if 0 <= index < len(self._items):
            return self._items.pop(index)
        return None

    def expandingDirections(self):
        return Qt.Orientation(0)

    def hasHeightForWidth(self) -> bool:
        return True

    def heightForWidth(self, width: int) -> int:
        return self._do_layout(QRect(0, 0, width, 0), test_only=True)

    def setGeometry(self, rect: QRect):
        super().setGeometry(rect)
        self._do_layout(rect, test_only=False)

    def sizeHint(self) -> QSize:
        return self.minimumSize()

    def minimumSize(self) -> QSize:
        size = QSize()
        for item in self._items:
            size = size.expandedTo(item.minimumSize())
        m = self.contentsMargins()
        size += QSize(m.left() + m.right(), m.top() + m.bottom())
        return size

    def _do_layout(self, rect: QRect, test_only: bool) -> int:
        m = self.contentsMargins()
        eff = rect.adjusted(m.left(), m.top(), -m.right(), -m.bottom())
        x = eff.x()
        y = eff.y()
        line_h = 0

        for item in self._items:
            w_widget = item.widget()
            if w_widget is not None:
                w_widget.ensurePolished()
            hint = item.sizeHint()
            if isinstance(w_widget, QPushButton):
                fm = w_widget.fontMetrics()
                txt = w_widget.text().replace('&&', '&')
                text_w = fm.horizontalAdvance(txt)
                hint = QSize(max(hint.width() + 14, text_w + 36), max(hint.height(), fm.height() + 14))
            next_x = x + hint.width() + self._h_space
            if next_x - self._h_space > eff.right() and line_h > 0:
                x = eff.x()
                y = y + line_h + self._v_space
                next_x = x + hint.width() + self._h_space
                line_h = 0

            if not test_only:
                item.setGeometry(QRect(QPoint(x, y), hint))

            x = next_x
            line_h = max(line_h, hint.height())

        return y + line_h - rect.y() + m.bottom()


class PillSelectorRow(QWidget):
    """Single-select toggleable pill bar using ID-scoped transparency (never blocks child fills)."""

    value_changed = Signal(str)

    def __init__(
        self,
        options: list[str],
        tone_map: dict[str, str] | None = None,
        compact: bool = True,
        parent=None,
    ):
        super().__init__(parent)
        self.setObjectName("TransparentWrap")
        self._buttons: dict[str, QPushButton] = {}
        self._value: str = ""

        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(5 if compact else 6)

        tone_map = tone_map or {}
        for opt in options:
            btn = QPushButton(opt)
            btn.setCheckable(True)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            tone = tone_map.get(opt, "blue")
            prefix = "ExecPill" if compact else "RegimePill"
            if tone == "green":
                btn.setObjectName(f"{prefix}Green")
            elif tone == "red":
                btn.setObjectName(f"{prefix}Red")
            elif tone == "amber":
                btn.setObjectName(f"{prefix}Amber")
            else:
                btn.setObjectName(f"{prefix}Blue")

            btn.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
            btn.clicked.connect(lambda checked=False, val=opt: self._on_clicked(val))
            self._buttons[opt] = btn
            layout.addWidget(btn)

    def _on_clicked(self, clicked_val: str):
        self._value = "" if self._value == clicked_val else clicked_val
        self._sync_checked()
        self.value_changed.emit(self._value)

    def _sync_checked(self):
        for opt, btn in self._buttons.items():
            btn.setChecked(opt == self._value)

    def set_value(self, value: str):
        val = (value or "").strip()
        self._value = val if val in self._buttons else ""
        self._sync_checked()

    def value(self) -> str:
        return self._value
