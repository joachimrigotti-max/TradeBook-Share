from __future__ import annotations
import os

import subprocess
import sys
import traceback
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QPalette
from PySide6.QtWidgets import (
    QApplication,
    QButtonGroup,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

import database
import desk_data
from desk_hub_view import DeskHubView
from playbook_view import PlaybookView
from journal_view import JournalView
from analytics_view import AnalyticsView
from live_session import QuickPunchWindow


def make_metric_card(label_text: str, value_text: str) -> tuple[QFrame, QLabel]:
    card = QFrame()
    card.setObjectName("Card")
    layout = QVBoxLayout(card)
    layout.setContentsMargins(18, 16, 18, 16)
    layout.setSpacing(6)
    lbl = QLabel(label_text.upper())
    lbl.setObjectName("MetricLabel")
    val = QLabel(value_text)
    val.setObjectName("MetricValue")
    layout.addWidget(lbl)
    layout.addWidget(val)
    return card, val


class EmptyModuleView(QWidget):
    def __init__(self, title: str, subtitle: str, badge: str, details: str):
        super().__init__()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(36, 32, 36, 32)
        layout.setSpacing(20)
        header_box = QVBoxLayout()
        header_box.setSpacing(4)
        t_lbl = QLabel(title)
        t_lbl.setObjectName("PageTitle")
        s_lbl = QLabel(subtitle)
        s_lbl.setObjectName("PageSubtitle")
        header_box.addWidget(t_lbl)
        header_box.addWidget(s_lbl)
        layout.addLayout(header_box)
        card = QFrame()
        card.setObjectName("Card")
        c_layout = QVBoxLayout(card)
        c_layout.setContentsMargins(24, 24, 24, 24)
        c_layout.setSpacing(10)
        b_lbl = QLabel(badge)
        b_lbl.setObjectName("CardTitle")
        d_lbl = QLabel(details)
        d_lbl.setObjectName("CardMeta")
        d_lbl.setWordWrap(True)
        c_layout.addWidget(b_lbl)
        c_layout.addWidget(d_lbl)
        layout.addWidget(card)
        layout.addStretch()


class BackupExportView(QWidget):
    def __init__(self):
        super().__init__()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(36, 32, 36, 32)
        layout.setSpacing(22)
        header = QVBoxLayout()
        header.setSpacing(4)
        title = QLabel("Backup & Export")
        title.setObjectName("PageTitle")
        subtitle = QLabel("All playbooks, journal entries, and chart screenshots live locally on your Mac.")
        subtitle.setObjectName("PageSubtitle")
        header.addWidget(title)
        header.addWidget(subtitle)
        layout.addLayout(header)
        metrics_row = QHBoxLayout()
        metrics_row.setSpacing(14)
        c1, self.val_playbooks = make_metric_card("Playbook Setups", "0")
        c2, self.val_trades = make_metric_card("Logged Trades", "0")
        c3, self.val_images = make_metric_card("Stored Charts", "0")
        c4, self.val_size = make_metric_card("Local Storage", "0 KB")
        for c in (c1, c2, c3, c4):
            metrics_row.addWidget(c)
        layout.addLayout(metrics_row)
        action_card = QFrame()
        action_card.setObjectName("Card")
        ac_layout = QVBoxLayout(action_card)
        ac_layout.setContentsMargins(24, 22, 24, 22)
        ac_layout.setSpacing(14)
        ac_title = QLabel("Local Data Archive")
        ac_title.setObjectName("CardTitle")
        ac_layout.addWidget(ac_title)
        db_info = QLabel(f"Database:  {database.DB_PATH}")
        db_info.setObjectName("CardMeta")
        db_info.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        ac_layout.addWidget(db_info)
        img_info = QLabel(f"Images Folder:  {database.IMAGES_DIR}")
        img_info.setObjectName("CardMeta")
        img_info.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        ac_layout.addWidget(img_info)
        divider = QFrame()
        divider.setObjectName("Divider")
        divider.setFrameShape(QFrame.Shape.HLine)
        ac_layout.addWidget(divider)
        btn_row = QHBoxLayout()
        btn_row.setSpacing(12)
        btn_zip = QPushButton("Export Full Backup (.zip)")
        btn_zip.setObjectName("PrimaryButton")
        btn_zip.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_zip.clicked.connect(self.handle_export_zip)
        btn_finder = QPushButton("Open Data Folder in Finder")
        btn_finder.setObjectName("SecondaryButton")
        btn_finder.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_finder.clicked.connect(self.handle_open_finder)
        btn_row.addWidget(btn_zip)
        btn_row.addWidget(btn_finder)
        btn_row.addStretch()
        ac_layout.addLayout(btn_row)
        layout.addWidget(action_card)
        layout.addStretch()
        self.refresh_stats()

    def refresh_stats(self):
        stats = database.get_storage_summary()
        self.val_playbooks.setText(str(stats["playbooks"]))
        self.val_trades.setText(str(stats["trades"]))
        self.val_images.setText(str(stats["images"]))
        if stats["images_mb"] >= 1.0:
            size_str = f"{stats['images_mb'] + (stats['db_kb'] / 1024.0):.1f} MB"
        else:
            size_str = f"{stats['db_kb'] + (stats['images_mb'] * 1024.0):.1f} KB"
        self.val_size.setText(size_str)

    def handle_open_finder(self):
        (os.startfile(str(database.BASE_DIR)) if sys.platform == "win32" else subprocess.Popen(["open" if sys.platform == "darwin" else "xdg-open", str(database.BASE_DIR)]))

    def handle_export_zip(self):
        default_name = f"TradeBook_Backup_{datetime.now().strftime('%Y-%m-%d_%H%M')}.zip"
        default_path = str(Path.home() / "Desktop" / default_name)
        file_path, _ = QFileDialog.getSaveFileName(self, "Save Full Backup", default_path, "Zip Archives (*.zip)")
        if file_path:
            if not file_path.endswith(".zip"):
                file_path += ".zip"
            database.export_backup_zip(file_path)
            QMessageBox.information(self, "Backup Created", f"Saved database and images to:\n{file_path}")


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("TradeBook")
        self.resize(1540, 920)
        self.setMinimumSize(1020, 660)

        root = QWidget()
        self.setCentralWidget(root)
        root_layout = QHBoxLayout(root)
        root_layout.setContentsMargins(0, 0, 0, 0)
        root_layout.setSpacing(0)

        sidebar = QFrame()
        sidebar.setObjectName("Sidebar")
        sidebar.setFixedWidth(220)
        sb_layout = QVBoxLayout(sidebar)
        sb_layout.setContentsMargins(14, 22, 14, 18)
        sb_layout.setSpacing(6)

        brand_box = QVBoxLayout()
        brand_box.setContentsMargins(10, 0, 0, 12)
        brand_box.setSpacing(2)
        app_title = QLabel("TradeBook")
        app_title.setObjectName("AppTitle")
        app_sub = QLabel("Playbook & Journal")
        app_sub.setObjectName("AppSubtitle")
        brand_box.addWidget(app_title)
        brand_box.addWidget(app_sub)
        sb_layout.addLayout(brand_box)

        self.btn_quick_log = QPushButton("Quick Log")
        self.btn_quick_log.setObjectName("QuickLogSidebarBtn")
        self.btn_quick_log.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_quick_log.clicked.connect(self.open_quick_log)
        sb_layout.addWidget(self.btn_quick_log)
        sb_layout.addSpacing(4)

        sec_workspace = QLabel("WORKSPACE")
        sec_workspace.setObjectName("SidebarSection")
        sb_layout.addWidget(sec_workspace)

        self.nav_group = QButtonGroup(self)
        self.nav_group.setExclusive(True)

        self.btn_desk = self._make_nav_btn("Desk Hub", 0)
        self.btn_playbook = self._make_nav_btn("Playbook", 1)
        self.btn_journal = self._make_nav_btn("Trading Journal", 2)
        self.btn_analytics = self._make_nav_btn("Analytics", 3)

        sb_layout.addWidget(self.btn_desk)
        sb_layout.addWidget(self.btn_playbook)
        sb_layout.addWidget(self.btn_journal)
        sb_layout.addWidget(self.btn_analytics)
        sb_layout.addStretch()

        sec_system = QLabel("SYSTEM")
        sec_system.setObjectName("SidebarSection")
        sb_layout.addWidget(sec_system)

        self.btn_settings = QPushButton("Settings")
        self.btn_settings.setObjectName("NavButton")
        self.btn_settings.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_settings.clicked.connect(self.open_settings_dialog)
        sb_layout.addWidget(self.btn_settings)

        self.btn_backup = self._make_nav_btn("Backup && Export", 4)
        sb_layout.addWidget(self.btn_backup)
        sb_layout.addSpacing(10)

        status_box = QFrame()
        status_box.setObjectName("StatusBox")
        st_layout = QVBoxLayout(status_box)
        st_layout.setContentsMargins(12, 10, 12, 10)
        self.sidebar_status = QLabel("0 Setups  ·  0 Trades")
        self.sidebar_status.setObjectName("StatusText")
        st_layout.addWidget(self.sidebar_status)
        sb_layout.addWidget(status_box)
        root_layout.addWidget(sidebar)

        self.stack = QStackedWidget()
        self.view_desk = DeskHubView()
        self.view_playbook = PlaybookView()
        self.view_playbook.data_changed.connect(self._on_playbook_or_journal_changed)
        self.view_journal = JournalView()
        self.view_journal.data_changed.connect(self._on_playbook_or_journal_changed)
        self.view_analytics = AnalyticsView()
        self.view_backup = BackupExportView()

        self.view_desk.open_playbook_requested.connect(self.jump_to_playbook)
        self.view_desk.create_setup_requested.connect(self.create_new_playbook_from_desk)
        self.view_desk.open_review_requested.connect(self.jump_to_pending_review)
        self.view_desk.trade_logged.connect(self._on_quick_trade_logged)
        self.view_desk.hide_dollars_changed.connect(lambda _v: self._on_hide_dollars_forced())

        self.view_playbook.trade_open_requested.connect(self.jump_to_trade)
        self.view_playbook.log_trade_for_playbook_requested.connect(self.log_trade_for_playbook)
        self.view_journal.playbook_open_requested.connect(self.jump_to_playbook)
        self.view_journal.quick_log_requested.connect(self.open_quick_log)
        self.quick_punch = QuickPunchWindow(self)
        self.quick_punch.trade_logged.connect(self._on_quick_trade_logged)
        self.quick_punch.hide_dollars_requested.connect(self._on_hide_dollars_forced)
        self.view_analytics.playbook_open_requested.connect(self.jump_to_playbook)
        self.view_analytics.tag_filter_requested.connect(self.jump_to_journal_tag)

        self.stack.addWidget(self.view_desk)
        self.stack.addWidget(self.view_playbook)
        self.stack.addWidget(self.view_journal)
        self.stack.addWidget(self.view_analytics)
        self.stack.addWidget(self.view_backup)
        root_layout.addWidget(self.stack, 1)

        self.btn_desk.setChecked(True)
        self.stack.setCurrentIndex(0)
        self.refresh_sidebar_status()

    def _make_nav_btn(self, label: str, index: int) -> QPushButton:
        btn = QPushButton(label)
        btn.setObjectName("NavButton")
        btn.setCheckable(True)
        btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.nav_group.addButton(btn, index)
        btn.clicked.connect(lambda: self.switch_page(index))
        return btn

    def switch_page(self, index: int):
        if self.stack.currentIndex() == 1 and self.view_playbook._dirty:
            self.view_playbook.save_current_playbook()
        self.stack.setCurrentIndex(index)
        if index == 0:
            self.view_desk._exit_stalking_mode()
            self.view_desk.refresh_all()
        elif index == 1:
            self.view_playbook.refresh_linked_trades()
        elif index == 2:
            self.view_journal.refresh_all()
        elif index == 3:
            self.view_analytics.refresh_all()
        elif index == 4:
            self.view_backup.refresh_stats()
        self.refresh_sidebar_status()

    def open_settings_dialog(self):
        try:
            from settings_dialog import SettingsDialog
            dlg = SettingsDialog(initial_tab=0, parent=self)
            dlg.settings_changed.connect(self._on_settings_updated)
            dlg.exec()
        except Exception as exc:
            traceback.print_exc()
            QMessageBox.warning(self, "Settings Error", f"Could not open Settings:\n{exc}")

    def _on_settings_updated(self):
        self.view_desk._exit_stalking_mode()
        self.view_desk.refresh_all()
        self.view_journal.sync_hide_dollars_button()
        self.view_journal.refresh_all()
        self.view_analytics.refresh_all()

    def jump_to_playbook(self, playbook_id: int):
        self.btn_playbook.setChecked(True)
        self.switch_page(1)
        self.view_playbook.select_playbook(playbook_id)

    def create_new_playbook_from_desk(self):
        self.btn_playbook.setChecked(True)
        self.switch_page(1)
        for btn in self.view_playbook.findChildren(QPushButton):
            if "+ Master" in (btn.text() or ""):
                btn.click()
                return

    def jump_to_trade(self, trade_id: int):
        self.btn_journal.setChecked(True)
        self.switch_page(2)
        self.view_journal.open_trade_editor(trade_id)

    def jump_to_pending_review(self, trade_id: int):
        self.btn_journal.setChecked(True)
        self.switch_page(2)
        if trade_id and trade_id > 0:
            self.view_journal.open_trade_editor(trade_id)

    def log_trade_for_playbook(self, playbook_id: int):
        self.view_journal.open_trade_editor(None, default_playbook_id=playbook_id)
        self.view_playbook.refresh_linked_trades()
        self.view_desk._exit_stalking_mode()
        self.view_desk.refresh_all()
        self.refresh_sidebar_status()

    def jump_to_journal_tag(self, tag_name: str):
        self.btn_journal.setChecked(True)
        self.switch_page(2)
        self.view_journal.filter_by_tag(tag_name)

    def open_quick_log(self):
        self.quick_punch.refresh_setups_and_meta()
        self.quick_punch.show()
        self.quick_punch.raise_()
        self.quick_punch.activateWindow()

    def _on_quick_trade_logged(self, _trade_id: int):
        self.view_journal.refresh_all()
        self.view_playbook.refresh_linked_trades()
        self.view_analytics.refresh_all()
        self.view_desk._exit_stalking_mode()
        self.view_desk.refresh_all()
        self.refresh_sidebar_status()

    def _on_playbook_or_journal_changed(self):
        self.refresh_sidebar_status()
        if self.stack.currentIndex() == 0:
            self.view_desk._exit_stalking_mode()
            self.view_desk.refresh_all()

    def _on_hide_dollars_forced(self):
        self.view_journal.sync_hide_dollars_button()
        self.view_journal.reload_table()
        self.view_desk._exit_stalking_mode()
        self.view_desk.refresh_all()

    def refresh_sidebar_status(self):
        stats = database.get_storage_summary()
        self.sidebar_status.setText(f"{stats['playbooks']} Setups  ·  {stats['trades']} Trades")

    def closeEvent(self, event):
        if self.view_playbook._dirty:
            self.view_playbook.save_current_playbook()
        super().closeEvent(event)


def apply_dark_palette(app: QApplication):
    app.setStyle("Fusion")
    palette = QPalette()
    palette.setColor(QPalette.ColorRole.Window, QColor("#0D0D0F"))
    palette.setColor(QPalette.ColorRole.WindowText, QColor("#F5F5F7"))
    palette.setColor(QPalette.ColorRole.Base, QColor("#141416"))
    palette.setColor(QPalette.ColorRole.AlternateBase, QColor("#1C1C1E"))
    palette.setColor(QPalette.ColorRole.Text, QColor("#F5F5F7"))
    palette.setColor(QPalette.ColorRole.Button, QColor("#2C2C2E"))
    palette.setColor(QPalette.ColorRole.ButtonText, QColor("#F5F5F7"))
    palette.setColor(QPalette.ColorRole.Highlight, QColor("#0A84FF"))
    palette.setColor(QPalette.ColorRole.HighlightedText, QColor("#FFFFFF"))
    app.setPalette(palette)


def main():
    database.init_db()
    desk_data.init_desk_schema()
    app = QApplication(sys.argv)
    apply_dark_palette(app)

    qss_path = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent)) / "styles.qss"
    if qss_path.exists():
        app.setStyleSheet(qss_path.read_text(encoding="utf-8"))

    import v40_hooks
    v40_hooks.install_v40_hooks()
    import dialog_guard
    dialog_guard.install_app_dialog_guard(QApplication.instance())
    window = MainWindow()
    from performance.perf_host import install_performance_tab
    install_performance_tab(window)
    window.showMaximized()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
