"""Общее оформление Qt и локальные ресурсы V Deploy."""
from pathlib import Path

from PySide6.QtCore import QDir
from PySide6.QtGui import QColor, QFont, QIcon, QPalette
from PySide6.QtWidgets import QApplication

TITLE = "V Deploy"
ASSETS = Path(__file__).resolve().parent / "assets"
BACKGROUND = "#101214"
PANEL = "#191D20"
SURFACE = "#252B2E"
BORDER = "#343B3F"
SILVER = "#536166"
ACCENT = "#83A68D"
TEXT = "#E2E5E7"
MUTED = "#A7B2B7"
ERROR = "#DB8989"
WARNING = "#D6B878"
GAP = 14
RAIL = 208
ROW_HEIGHT = 39


def icon(name: str) -> QIcon:
    return QIcon(str(ASSETS / name))


def apply_theme(app: QApplication) -> None:
    app.setApplicationDisplayName(TITLE)
    app.setWindowIcon(icon("taskbar.ico"))
    app.setStyle("Fusion")
    app.setFont(QFont("Segoe UI", 10))
    palette = app.palette()
    for role, color in (
        (QPalette.Window, BACKGROUND), (QPalette.WindowText, TEXT),
        (QPalette.Button, SURFACE), (QPalette.ButtonText, TEXT),
        (QPalette.Base, PANEL), (QPalette.AlternateBase, SURFACE),
        (QPalette.Text, TEXT), (QPalette.Highlight, "#41654F"),
        (QPalette.HighlightedText, "#FFFFFF"), (QPalette.PlaceholderText, MUTED),
        (QPalette.ToolTipBase, SURFACE), (QPalette.ToolTipText, TEXT),
    ):
        palette.setColor(role, QColor(color))
    for role in (QPalette.WindowText, QPalette.ButtonText, QPalette.Text):
        palette.setColor(QPalette.Disabled, role, QColor(MUTED))
    app.setPalette(palette)
    QDir.setSearchPaths("vdeploy", [str(ASSETS)])
    app.setStyleSheet(STYLES)


STYLES = f"""
QTabWidget::pane, QTabBar, QScrollArea, QWidget#rows {{
    border: none; background: transparent;
}}
QFrame#panel, QFrame#progress, QMessageBox {{
    background: qlineargradient(x1:0,y1:0,x2:0,y2:1,stop:0 #1D2427,stop:1 #151A1D);
    border: 1px solid {SILVER}; border-radius: 7px;
}}
QFrame#row {{ border: none; border-bottom: 1px solid {BORDER}; }}
QFrame#row:hover {{ background: {SURFACE}; }}
QFrame#columns, QFrame#logHeader {{
    background: qlineargradient(x1:0,y1:0,x2:0,y2:1,stop:0 #293236,stop:1 #20272A);
    border: 1px solid #3F4A4E; border-radius: 3px;
}}
QLabel {{ background: transparent; }}
QLabel#title {{ font-size: 23pt; font-weight: 600; color: #C5CDD0; }}
QLabel#section {{ font-size: 12pt; font-weight: 600; }}
QLabel#heading {{ font-weight: 600; }}
QLabel#muted {{ color: {MUTED}; }}
QLabel#counter {{ color: {TEXT}; border-left: 3px solid {ACCENT}; padding-left: 10px; }}
QLabel#problem {{ color: {ERROR}; }}
QLabel#presetStatus {{ color: {MUTED}; padding-left: 4px; }}
QPushButton#presetMenu {{ padding-right: 24px; }}
QPushButton#presetMenu::menu-indicator {{
    image: url(vdeploy:down.svg); width: 14px; height: 14px; subcontrol-position: center right;
    right: 5px;
}}
QMenu, QTreeWidget {{ background: {PANEL}; border: 1px solid {SILVER}; color: {TEXT}; }}
QMenu::item {{ padding: 6px 18px; }}
QMenu::item:selected {{ background: #41654F; }}
QMenu::item:disabled {{ color: {MUTED}; }}
QMenu::separator {{ height: 1px; margin: 4px; background: {BORDER}; }}
QPushButton {{
    background: qlineargradient(x1:0,y1:0,x2:0,y2:1,stop:0 #323B3F,stop:1 #202629);
    color: {TEXT}; padding: 5px 12px; border: 1px solid {SILVER}; border-radius: 4px;
}}
QPushButton#action, QPushButton#start, QPushButton#stop {{
    padding: 9px 13px; font-weight: 600;
}}
QPushButton#start[compact="true"], QPushButton#stop[compact="true"], QPushButton#action[compact="true"] {{
    padding: 7px 6px;
}}
QPushButton:hover {{ background: #384348; border-color: #879499; }}
QPushButton#start {{
    background: qlineargradient(x1:0,y1:0,x2:0,y2:1,stop:0 #4B805E,stop:1 #295039);
    color: white; border-color: #86B092;
}}
QPushButton#start:hover {{ background: #487957; border-color: #ADCFB4; }}
QPushButton#stop:hover {{ background: #653F40; border-color: {ERROR}; }}
QPushButton:pressed, QPushButton#start:pressed, QPushButton#stop:pressed {{
    background: #1A2523; border-color: {ACCENT};
}}
QPushButton:disabled, QPushButton#stop:disabled, QPushButton#start:disabled {{
    color: #929C9F; background: #1E2325; border-color: #3E474A;
}}
QPushButton#start:disabled {{ background: #263D31; color: #9CAD9F; border-color: #486553; }}
QPushButton:focus, QPushButton#start:focus, QPushButton#stop:focus {{
    border-color: #C5DDCB;
}}
QCheckBox {{ spacing: 12px; padding: 3px 0; border: none; }}
QCheckBox::indicator, QTreeView::indicator {{
    width: 16px; height: 16px; background: #101618;
    border: 1px solid #7F9096; border-radius: 2px;
}}
QCheckBox::indicator:checked, QTreeView::indicator:checked {{
    image: url(vdeploy:check.svg); border-color: #8ABB96;
    background: qlineargradient(x1:0,y1:0,x2:0,y2:1,stop:0 #50845F,stop:1 #376345);
}}
QCheckBox::indicator:disabled {{ border-color: {SILVER}; }}
QCheckBox::indicator:checked:disabled {{ background: #364E3C; }}
QCheckBox::indicator:hover, QCheckBox::indicator:focus {{ border-color: #E1F3E4; }}
QPlainTextEdit#log {{
    border: none; background: transparent; padding: 3px 8px; selection-background-color: #355C44;
}}
QLineEdit, QComboBox, QTableView, QComboBox QAbstractItemView {{
    background: {PANEL}; color: {TEXT}; border: 1px solid {SILVER};
    border-radius: 3px; padding: 4px; gridline-color: {BORDER};
}}
QLineEdit:focus, QComboBox:focus {{ border-color: {ACCENT}; }}
QComboBox::drop-down {{ border: none; width: 24px; }}
QComboBox::down-arrow {{ image: url(vdeploy:down.svg); width: 14px; height: 14px; }}
QHeaderView::section {{ background: {SURFACE}; color: {TEXT}; border: 1px solid {BORDER}; padding: 5px; }}
QProgressBar {{
    background: #222B2F; border: 1px solid {SILVER}; border-radius: 5px;
    color: white; text-align: center; font-weight: 600;
}}
QProgressBar::chunk {{
    background: qlineargradient(x1:0,y1:0,x2:0,y2:1,stop:0 #558363,stop:1 #3B6649);
    border-radius: 4px;
}}
QScrollBar {{ background: #20282B; border: none; border-radius: 5px; }}
QScrollBar:vertical {{ width: 12px; }}
QScrollBar:horizontal {{ height: 12px; }}
QScrollBar::handle {{ background: #58656A; border-radius: 4px; margin: 2px; }}
QScrollBar::handle:vertical {{ min-height: 22px; }}
QScrollBar::handle:horizontal {{ min-width: 22px; }}
QScrollBar::handle:hover {{ background: #75848A; }}
QScrollBar::add-line, QScrollBar::sub-line {{ height: 0; width: 0; }}
QScrollBar::add-page, QScrollBar::sub-page {{ background: transparent; }}
QToolTip {{ background: {SURFACE}; color: {TEXT}; border: 1px solid {SILVER}; padding: 5px; }}
"""
