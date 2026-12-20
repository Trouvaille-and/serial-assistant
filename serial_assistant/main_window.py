"""主窗口与界面主题。

界面只负责参数收集、状态展示和用户交互；所有串口 I/O 都委托给
:class:`~serial_assistant.serial_worker.SerialWorker` 在线程中完成。
"""

from __future__ import annotations

import logging
import re
from datetime import datetime
from pathlib import Path
from typing import Any

from PySide6.QtCore import QRectF, QSize, QStandardPaths, Qt, QTimer
from PySide6.QtGui import (
    QCloseEvent,
    QColor,
    QFont,
    QIcon,
    QIntValidator,
    QKeySequence,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPalette,
    QPen,
    QPixmap,
    QShortcut,
    QTextCursor,
)
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QCheckBox,
    QComboBox,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QSizePolicy,
    QSpinBox,
    QSplitter,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from . import APP_DISPLAY_NAME, __version__
from .config import ConfigManager
from .serial_worker import SerialSettings, SerialWorker, SerialWorkerError
from .utils import (
    BAUD_RATES,
    DATA_BITS_OPTIONS,
    FLOW_CONTROL_OPTIONS,
    LINE_ENDING_LABELS,
    LINE_ENDINGS,
    MAX_BAUD_RATE,
    MAX_LINES_DEFAULT,
    MAX_LINES_MAX,
    MAX_LINES_MIN,
    MAX_SNIPPET_LENGTH,
    MAX_SNIPPETS,
    MIN_BAUD_RATE,
    PARITY_OPTIONS,
    RX_HISTORY_MAX_BYTES,
    RX_HISTORY_MAX_CHUNKS,
    STOP_BITS_OPTIONS,
    TIMER_INTERVAL_DEFAULT,
    TIMER_INTERVAL_MAX,
    TIMER_INTERVAL_MIN,
    HexFormatError,
    RxBuffer,
    display_preview,
    encode_payload,
    format_byte_count,
    format_port_label,
    format_received,
    format_serial_summary,
    line_ending_label,
    list_available_ports,
    port_in_list,
)

logger = logging.getLogger(__name__)

PARITY_LABELS: dict[str, str] = {
    "None": "无校验",
    "Even": "偶校验",
    "Odd": "奇校验",
    "Mark": "Mark",
    "Space": "Space",
}
FLOW_LABELS: dict[str, str] = {
    "None": "无",
    "RTS/CTS": "RTS/CTS",
    "XON/XOFF": "XON/XOFF",
}

PORT_SCAN_INTERVAL_MS = 2_000
UNPLUG_CHECK_INTERVAL_MS = 1_000
CONFIG_SAVE_DELAY_MS = 600

APP_STYLESHEET = """
QMainWindow, QWidget#root {
    background: #f2f5f9;
}
QWidget {
    color: #17212b;
    font-size: 13px;
}
QFrame#card {
    background: #ffffff;
    border: 1px solid #dfe6ee;
    border-radius: 12px;
}
QLabel#appTitle {
    font-size: 22px;
    font-weight: 700;
    color: #102a43;
}
QLabel#appSubtitle {
    color: #6b7c93;
    font-size: 12px;
}
QLabel#sectionTitle {
    font-size: 14px;
    font-weight: 700;
    color: #102a43;
}
QLabel#hintLabel {
    color: #7b8a9c;
    font-size: 12px;
}
QLabel#fieldLabel {
    color: #52637a;
    font-size: 12px;
    font-weight: 600;
}
QLabel#toolbarLabel {
    color: #52637a;
    font-size: 12px;
}
QLabel#versionBadge {
    background: #e8eef5;
    color: #5b6b7f;
    border-radius: 9px;
    padding: 3px 9px;
    font-size: 11px;
    font-weight: 600;
}
QLabel#statusBadge {
    border-radius: 13px;
    padding: 5px 12px;
    font-weight: 600;
    font-size: 12px;
}
QLabel#statusBadge[state="disconnected"] {
    background: #e9eef4;
    color: #52637a;
}
QLabel#statusBadge[state="connected"] {
    background: #dcf5ee;
    color: #0f766e;
}
QLabel#statusBadge[state="opening"] {
    background: #fef3c7;
    color: #92400e;
}
QLabel#statChip {
    background: #f1f5f9;
    border: 1px solid #e2e8f0;
    border-radius: 10px;
    padding: 3px 9px;
    font-size: 12px;
    font-weight: 600;
    color: #334155;
}
QComboBox, QSpinBox, QLineEdit {
    background: #ffffff;
    border: 1px solid #cfd9e4;
    border-radius: 7px;
    padding: 4px 8px;
    min-height: 24px;
    selection-background-color: #0f766e;
    selection-color: #ffffff;
}
QComboBox:hover, QSpinBox:hover, QLineEdit:hover {
    border-color: #9fb0c2;
}
QComboBox:focus, QSpinBox:focus, QLineEdit:focus {
    border-color: #0f766e;
}
QComboBox:disabled, QSpinBox:disabled, QLineEdit:disabled {
    background: #f1f4f8;
    color: #8a98a8;
    border-color: #e1e7ee;
}
QComboBox::drop-down {
    border: none;
    background: transparent;
}
QComboBox QLineEdit {
    border: none;
    padding: 0px;
    background: transparent;
    min-height: 0px;
}
QComboBox QAbstractItemView {
    background: #ffffff;
    border: 1px solid #cfd9e4;
    outline: 0;
    selection-background-color: #dff3ee;
    selection-color: #0b4f4a;
    padding: 3px;
}
QPushButton {
    background: #ffffff;
    border: 1px solid #cfd9e4;
    border-radius: 7px;
    padding: 5px 12px;
    min-height: 24px;
    font-weight: 500;
}
QPushButton:hover {
    background: #f3fbf9;
    border-color: #0f766e;
    color: #0f766e;
}
QPushButton:pressed {
    background: #e0f2ee;
}
QPushButton:disabled {
    background: #f1f4f8;
    color: #9aa8b6;
    border-color: #e1e7ee;
}
QPushButton#smallButton {
    padding: 4px 9px;
    min-height: 20px;
    font-size: 12px;
}
QPushButton#primaryButton {
    background: #0f766e;
    border-color: #0f766e;
    color: #ffffff;
    font-weight: 600;
    padding: 5px 16px;
}
QPushButton#primaryButton:hover {
    background: #0d9488;
    border-color: #0d9488;
    color: #ffffff;
}
QPushButton#primaryButton:pressed {
    background: #115e59;
}
QPushButton#primaryButton:disabled {
    background: #c8d6d4;
    border-color: #c8d6d4;
    color: #ffffff;
}
QPushButton#connectButton {
    background: #0f766e;
    border-color: #0f766e;
    color: #ffffff;
    font-weight: 600;
    font-size: 13px;
    padding: 5px 14px;
    min-height: 24px;
}
QPushButton#connectButton:hover {
    background: #0d9488;
    border-color: #0d9488;
    color: #ffffff;
}
QPushButton#connectButton:pressed {
    background: #115e59;
}
QPushButton#connectButton[state="connected"] {
    background: #ffffff;
    border-color: #f0b4ae;
    color: #b42318;
}
QPushButton#connectButton[state="connected"]:hover {
    background: #fff5f4;
    border-color: #d92d20;
    color: #b42318;
}
QPushButton#connectButton[state="opening"] {
    background: #fffbeb;
    border-color: #f5d08a;
    color: #92400e;
}
QPushButton#connectButton[state="opening"]:hover {
    background: #fef3c7;
    border-color: #eab308;
    color: #78350f;
}
QPushButton#connectButton:disabled {
    background: #dfe8e7;
    border-color: #dfe8e7;
    color: #8fa5a2;
}
QPushButton#timerButton:checked {
    background: #fef2f2;
    border-color: #fca5a5;
    color: #b91c1c;
    font-weight: 600;
}
QPushButton#timerButton:checked:hover {
    background: #fee2e2;
    border-color: #f87171;
    color: #991b1b;
}
QCheckBox {
    spacing: 6px;
    color: #334155;
}
QCheckBox:disabled {
    color: #9aa8b6;
}
QPlainTextEdit#terminal {
    background: #0e1a2b;
    color: #d7e3f4;
    border: 1px solid #16263c;
    border-radius: 9px;
    padding: 10px 12px;
    selection-background-color: #2563eb;
    selection-color: #ffffff;
}
QPlainTextEdit#txEdit {
    background: #f8fafc;
    color: #17212b;
    border: 1px solid #cfd9e4;
    border-radius: 9px;
    padding: 8px 10px;
    selection-background-color: #0f766e;
    selection-color: #ffffff;
}
QPlainTextEdit#txEdit:focus {
    background: #ffffff;
    border-color: #0f766e;
}
QPlainTextEdit#txEdit:disabled {
    background: #f1f4f8;
    color: #7b8a9c;
    border-color: #e1e7ee;
}
QFrame#historyPanel {
    background: #f8fafc;
    border: 1px solid #e1e7ee;
    border-radius: 10px;
}
QFrame#emptyHistory {
    background: #ffffff;
    border: 1px dashed #cfd9e4;
    border-radius: 8px;
}
QLabel#emptyHistoryLabel {
    color: #8392a5;
    font-size: 12px;
}
QListWidget#historyList {
    background: #ffffff;
    border: 1px solid #e1e7ee;
    border-radius: 8px;
    outline: 0;
    padding: 3px;
}
QListWidget#historyList::item {
    border-radius: 6px;
    padding: 5px 8px;
    margin: 1px;
    color: #263445;
}
QListWidget#historyList::item:hover {
    background: #eef5f7;
}
QListWidget#historyList::item:selected {
    background: #dff3ee;
    color: #0b4f4a;
}
QListWidget#historyList:disabled {
    background: #f1f4f8;
    color: #9aa8b6;
}
QStackedWidget {
    background: transparent;
    border: none;
}
QSplitter::handle {
    background: transparent;
}
QScrollBar:vertical {
    background: transparent;
    width: 10px;
    margin: 2px;
}
QScrollBar::handle:vertical {
    background: #b9c6d5;
    border-radius: 4px;
    min-height: 24px;
}
QScrollBar::handle:vertical:hover {
    background: #8fa1b5;
}
QScrollBar:horizontal {
    background: transparent;
    height: 10px;
    margin: 2px;
}
QScrollBar::handle:horizontal {
    background: #b9c6d5;
    border-radius: 4px;
    min-width: 24px;
}
QScrollBar::handle:horizontal:hover {
    background: #8fa1b5;
}
QScrollBar::add-line, QScrollBar::sub-line {
    width: 0px;
    height: 0px;
    border: none;
    background: transparent;
}
QScrollBar::add-page, QScrollBar::sub-page {
    background: transparent;
}
QStatusBar {
    background: transparent;
    color: #64748b;
    font-size: 12px;
}
QStatusBar::item {
    border: none;
}
QToolTip {
    background: #102a43;
    color: #ffffff;
    border: none;
    padding: 5px 7px;
}
"""


# ---------------------------------------------------------------------------
# 主题与品牌图形
# ---------------------------------------------------------------------------
def _repolish(widget: QWidget) -> None:
    """动态属性变化后重新应用样式表。"""

    style = widget.style()
    style.unpolish(widget)
    style.polish(widget)
    widget.update()


def _set_style_state(widget: QWidget, state: str) -> None:
    widget.setProperty("state", state)
    _repolish(widget)


def _paint_logo(painter: QPainter, target: QRectF) -> None:
    """在 target 区域内绘制渐变底与白色“信号波形”标志。"""

    painter.save()
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    scale = target.width() / 44.0
    painter.translate(target.topLeft())
    painter.scale(scale, scale)

    gradient = QLinearGradient(0, 0, 44, 44)
    gradient.setColorAt(0.0, QColor("#0f766e"))
    gradient.setColorAt(1.0, QColor("#0e7490"))
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(gradient)
    painter.drawRoundedRect(QRectF(0.8, 0.8, 42.4, 42.4), 11.5, 11.5)

    pen = QPen(QColor("#ffffff"), 2.7)
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    painter.setPen(pen)
    painter.setBrush(Qt.BrushStyle.NoBrush)

    path = QPainterPath()
    path.moveTo(8.0, 22.5)
    path.lineTo(13.0, 22.5)
    path.lineTo(17.0, 14.8)
    path.lineTo(21.3, 30.8)
    path.lineTo(25.7, 11.6)
    path.lineTo(29.7, 22.5)
    path.lineTo(36.0, 22.5)
    painter.drawPath(path)
    painter.restore()


class BrandMark(QWidget):
    """标题栏左侧的品牌标志。"""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setFixedSize(44, 44)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)

    def paintEvent(self, event: object) -> None:
        painter = QPainter(self)
        _paint_logo(painter, QRectF(0, 0, self.width(), self.height()))
        painter.end()


def create_app_icon() -> QIcon:
    """运行时生成应用图标，避免依赖外部图片资源。"""

    pixmap = QPixmap(256, 256)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    _paint_logo(painter, QRectF(0, 0, 256, 256))
    painter.end()
    return QIcon(pixmap)


def _ui_font() -> QFont:
    font = QFont()
    font.setFamilies(
        [
            "Microsoft YaHei UI",
            "PingFang SC",
            "Noto Sans CJK SC",
            "Source Han Sans SC",
            "Segoe UI",
            "Sans Serif",
        ]
    )
    font.setPointSize(10)
    return font


def _mono_font() -> QFont:
    font = QFont()
    font.setFamilies(
        [
            "Cascadia Mono",
            "Consolas",
            "SF Mono",
            "Menlo",
            "DejaVu Sans Mono",
            "Liberation Mono",
            "Noto Sans Mono",
            "Monospace",
        ]
    )
    font.setPointSizeF(10.5)
    return font


def apply_theme(app: QApplication) -> None:
    """统一设置 Fusion 风格、字体、调色板与样式表。"""

    app.setStyle("Fusion")
    app.setFont(_ui_font())

    palette = QPalette()
    palette.setColor(QPalette.ColorRole.Window, QColor("#f2f5f9"))
    palette.setColor(QPalette.ColorRole.WindowText, QColor("#17212b"))
    palette.setColor(QPalette.ColorRole.Base, QColor("#ffffff"))
    palette.setColor(QPalette.ColorRole.AlternateBase, QColor("#f8fafc"))
    palette.setColor(QPalette.ColorRole.Text, QColor("#17212b"))
    palette.setColor(QPalette.ColorRole.Button, QColor("#ffffff"))
    palette.setColor(QPalette.ColorRole.ButtonText, QColor("#17212b"))
    palette.setColor(QPalette.ColorRole.Highlight, QColor("#0f766e"))
    palette.setColor(QPalette.ColorRole.HighlightedText, QColor("#ffffff"))
    palette.setColor(QPalette.ColorRole.ToolTipBase, QColor("#102a43"))
    palette.setColor(QPalette.ColorRole.ToolTipText, QColor("#ffffff"))
    palette.setColor(QPalette.ColorRole.PlaceholderText, QColor("#7b8a9c"))
    app.setPalette(palette)
    app.setStyleSheet(APP_STYLESHEET)


# ---------------------------------------------------------------------------
# 主窗口
# ---------------------------------------------------------------------------
class MainWindow(QMainWindow):
    """串口调试助手主窗口。"""

    def __init__(
        self, config_manager: ConfigManager, parent: QWidget | None = None
    ) -> None:
        super().__init__(parent)
        self.config_manager = config_manager
        self._config: dict[str, Any] = self.config_manager.load()

        # 串口连接状态
        self._worker: SerialWorker | None = None
        self._connected = False
        self._opening = False
        self._pending_settings: SerialSettings | None = None
        self._closing_serial = False
        self._current_port: str | None = None
        self._last_port_devices: tuple[str, ...] | None = None
        self._config_save_failed = False

        # 接收缓存与统计
        self._rx_history = RxBuffer(
            max_chunks=RX_HISTORY_MAX_CHUNKS,
            max_bytes=RX_HISTORY_MAX_BYTES,
        )
        self._tx_bytes = 0
        self._rx_bytes = 0

        # 发送记录与定时发送
        self._snippets: list[dict[str, str]] = [
            dict(item) for item in self._config["snippets"]
        ]
        self._timed_sending = False
        self._timed_payload: bytes | None = None

        self.setWindowTitle(f"{APP_DISPLAY_NAME} · Serial Assistant")
        self.setWindowIcon(create_app_icon())
        self.setMinimumSize(1080, 700)
        self.resize(1280, 860)

        self._build_ui()
        self._apply_config()
        self._connect_signals()
        self._setup_timers()

        self.refresh_ports(announce=False)
        self._update_stats()
        self._update_connection_ui()
        self._update_tx_mode_ui()
        self._update_history_buttons()

        if self.config_manager.load_error:
            self._set_status("配置文件读取失败，已使用默认配置")
        elif self._config_save_failed:
            self._set_status("配置保存失败，请检查配置目录是否可写")
        else:
            self._set_status("就绪 · 请选择串口并打开")

    # ------------------------------------------------------------------
    # 界面构建
    # ------------------------------------------------------------------
    def _build_ui(self) -> None:
        central = QWidget(self)
        central.setObjectName("root")
        self.setCentralWidget(central)

        root = QVBoxLayout(central)
        root.setContentsMargins(18, 14, 18, 6)
        root.setSpacing(12)

        root.addLayout(self._build_header())
        root.addWidget(self._build_connection_card())

        self.main_splitter = QSplitter(Qt.Orientation.Vertical, self)
        self.main_splitter.setObjectName("mainSplitter")
        self.main_splitter.setChildrenCollapsible(False)
        self.main_splitter.setHandleWidth(10)
        self.main_splitter.addWidget(self._build_receive_card())
        self.main_splitter.addWidget(self._build_send_card())
        self.main_splitter.setStretchFactor(0, 3)
        self.main_splitter.setStretchFactor(1, 2)
        self.main_splitter.setSizes([430, 280])
        root.addWidget(self.main_splitter, 1)

        self.statusBar().setSizeGripEnabled(False)
        self.statusBar().showMessage("就绪")

    def _build_header(self) -> QHBoxLayout:
        row = QHBoxLayout()
        row.setContentsMargins(2, 0, 2, 0)
        row.setSpacing(12)

        row.addWidget(BrandMark(self))

        titles = QVBoxLayout()
        titles.setContentsMargins(0, 0, 0, 0)
        titles.setSpacing(1)
        title = QLabel(APP_DISPLAY_NAME, self)
        title.setObjectName("appTitle")
        subtitle = QLabel("Serial Debug Assistant · 面向单片机开发的轻量串口工具", self)
        subtitle.setObjectName("appSubtitle")
        titles.addWidget(title)
        titles.addWidget(subtitle)
        row.addLayout(titles)
        row.addStretch(1)

        version = QLabel(f"v{__version__}", self)
        version.setObjectName("versionBadge")
        version.setToolTip("当前版本")
        row.addWidget(version, 0, Qt.AlignmentFlag.AlignVCenter)

        self.status_badge = QLabel("● 未连接", self)
        self.status_badge.setObjectName("statusBadge")
        self.status_badge.setProperty("state", "disconnected")
        self.status_badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.status_badge.setMinimumWidth(92)
        row.addWidget(self.status_badge, 0, Qt.AlignmentFlag.AlignVCenter)
        return row

    @staticmethod
    def _make_field(label_text: str, *widgets: QWidget) -> QVBoxLayout:
        field_layout = QVBoxLayout()
        field_layout.setContentsMargins(0, 0, 0, 0)
        field_layout.setSpacing(4)
        label = QLabel(label_text)
        label.setObjectName("fieldLabel")
        field_layout.addWidget(label)

        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(6)
        for index, widget in enumerate(widgets):
            # 第一个控件（串口下拉框）占据剩余宽度。
            row.addWidget(widget, 1 if index == 0 else 0)
        field_layout.addLayout(row)
        return field_layout

    def _build_connection_card(self) -> QFrame:
        card = QFrame(self)
        card.setObjectName("card")
        layout = QVBoxLayout(card)
        layout.setContentsMargins(16, 12, 16, 14)
        layout.setSpacing(10)

        header = QHBoxLayout()
        header.setContentsMargins(0, 0, 0, 0)
        header.setSpacing(8)
        title = QLabel("串口连接", card)
        title.setObjectName("sectionTitle")
        hint = QLabel("选择端口与通信参数，打开后即可收发数据", card)
        hint.setObjectName("hintLabel")
        header.addWidget(title)
        header.addWidget(hint)
        header.addStretch(1)
        layout.addLayout(header)

        self.port_combo = QComboBox(card)
        self.port_combo.setObjectName("portCombo")
        self.port_combo.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed
        )
        self.port_combo.setMinimumWidth(210)
        self.port_combo.setToolTip(
            "自动枚举到的可用串口；热插拔后会自动更新，也可点击“刷新” (F5)"
        )

        self.refresh_btn = QPushButton("刷新", card)
        self.refresh_btn.setObjectName("smallButton")
        self.refresh_btn.setToolTip("重新扫描串口列表 (F5)")

        self.baud_combo = QComboBox(card)
        self.baud_combo.setEditable(True)
        self.baud_combo.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        self.baud_combo.addItems([str(rate) for rate in BAUD_RATES])
        self.baud_combo.setValidator(QIntValidator(MIN_BAUD_RATE, MAX_BAUD_RATE, self))
        self.baud_combo.setFixedWidth(118)
        self.baud_combo.setToolTip(
            f"常用档位：{' / '.join(str(rate) for rate in BAUD_RATES)}\n"
            f"也可直接输入 {MIN_BAUD_RATE}–{MAX_BAUD_RATE:,} 的自定义整数"
        )

        self.data_bits_combo = QComboBox(card)
        for bits in DATA_BITS_OPTIONS:
            self.data_bits_combo.addItem(str(bits), bits)
        self.data_bits_combo.setFixedWidth(68)
        self.data_bits_combo.setToolTip("数据位")

        self.stop_bits_combo = QComboBox(card)
        for stop_bits in STOP_BITS_OPTIONS:
            self.stop_bits_combo.addItem(stop_bits, stop_bits)
        self.stop_bits_combo.setFixedWidth(74)
        self.stop_bits_combo.setToolTip("停止位（1.5 位并非所有平台和驱动都支持）")

        self.parity_combo = QComboBox(card)
        for value in PARITY_OPTIONS:
            self.parity_combo.addItem(PARITY_LABELS[value], value)
        self.parity_combo.setFixedWidth(94)
        self.parity_combo.setToolTip("校验位")

        self.flow_combo = QComboBox(card)
        for value in FLOW_CONTROL_OPTIONS:
            self.flow_combo.addItem(FLOW_LABELS[value], value)
        self.flow_combo.setFixedWidth(108)
        self.flow_combo.setToolTip("流控方式；一般调试场景选择“无”")

        self.connect_btn = QPushButton("打开串口", card)
        self.connect_btn.setObjectName("connectButton")
        self.connect_btn.setProperty("state", "disconnected")
        self.connect_btn.setMinimumWidth(110)
        self.connect_btn.setToolTip("打开或关闭当前串口")

        fields = QHBoxLayout()
        fields.setContentsMargins(0, 0, 0, 0)
        fields.setSpacing(10)
        fields.addLayout(self._make_field("串口", self.port_combo, self.refresh_btn), 1)
        fields.addLayout(self._make_field("波特率", self.baud_combo), 0)
        fields.addLayout(self._make_field("数据位", self.data_bits_combo), 0)
        fields.addLayout(self._make_field("停止位", self.stop_bits_combo), 0)
        fields.addLayout(self._make_field("校验位", self.parity_combo), 0)
        fields.addLayout(self._make_field("流控", self.flow_combo), 0)
        fields.addWidget(self.connect_btn, 0, Qt.AlignmentFlag.AlignBottom)
        layout.addLayout(fields)
        return card

    def _build_receive_card(self) -> QFrame:
        card = QFrame(self)
        card.setObjectName("card")
        card.setMinimumHeight(210)
        layout = QVBoxLayout(card)
        layout.setContentsMargins(16, 12, 16, 14)
        layout.setSpacing(8)

        top = QHBoxLayout()
        top.setContentsMargins(0, 0, 0, 0)
        top.setSpacing(8)
        title = QLabel("接收区", card)
        title.setObjectName("sectionTitle")
        hint = QLabel("实时显示已接收数据", card)
        hint.setObjectName("hintLabel")
        top.addWidget(title)
        top.addWidget(hint)
        top.addStretch(1)

        self.rx_stat_label = QLabel("RX 0 B", card)
        self.rx_stat_label.setObjectName("statChip")
        self.rx_stat_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.rx_stat_label.setToolTip(
            "累计接收字节数；清空接收区或切换显示模式都不会改变统计"
        )
        self.tx_stat_label = QLabel("TX 0 B", card)
        self.tx_stat_label.setObjectName("statChip")
        self.tx_stat_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.tx_stat_label.setToolTip("累计成功写入串口的字节数")
        self.reset_stats_btn = QPushButton("清零统计", card)
        self.reset_stats_btn.setObjectName("smallButton")
        self.reset_stats_btn.setToolTip("将 TX / RX 字节计数清零")
        top.addWidget(self.rx_stat_label)
        top.addWidget(self.tx_stat_label)
        top.addWidget(self.reset_stats_btn)
        layout.addLayout(top)

        toolbar = QHBoxLayout()
        toolbar.setContentsMargins(0, 0, 0, 0)
        toolbar.setSpacing(8)
        mode_label = QLabel("显示", card)
        mode_label.setObjectName("toolbarLabel")
        self.rx_mode_combo = QComboBox(card)
        for mode in ("ASCII", "HEX"):
            self.rx_mode_combo.addItem(mode, mode)
        self.rx_mode_combo.setFixedWidth(80)
        self.rx_mode_combo.setToolTip(
            "ASCII：按 UTF-8 解码显示文本；HEX：显示原始字节。切换后会重新渲染当前缓存"
        )

        self.rx_timestamp_check = QCheckBox("时间戳", card)
        self.rx_timestamp_check.setToolTip(
            "在每条接收记录前显示本机接收时间（HH:MM:SS.mmm）"
        )
        self.rx_autoscroll_check = QCheckBox("自动滚动", card)
        self.rx_autoscroll_check.setToolTip(
            "新数据到达时自动滚动到底部；关闭后保持当前查看位置"
        )

        max_lines_label = QLabel("最大行数", card)
        max_lines_label.setObjectName("toolbarLabel")
        self.rx_max_lines_spin = QSpinBox(card)
        self.rx_max_lines_spin.setRange(MAX_LINES_MIN, MAX_LINES_MAX)
        self.rx_max_lines_spin.setSingleStep(100)
        self.rx_max_lines_spin.setValue(MAX_LINES_DEFAULT)
        self.rx_max_lines_spin.setSuffix(" 行")
        self.rx_max_lines_spin.setGroupSeparatorShown(True)
        self.rx_max_lines_spin.setFixedWidth(114)
        self.rx_max_lines_spin.setToolTip(
            f"接收区最多保留的行数（{MAX_LINES_MIN:,}–{MAX_LINES_MAX:,}），超出后自动丢弃最早的行"
        )

        self.rx_clear_btn = QPushButton("清空", card)
        self.rx_clear_btn.setObjectName("smallButton")
        self.rx_clear_btn.setToolTip("清空接收区与显示缓存，不影响统计数据 (Ctrl+L)")
        self.rx_save_btn = QPushButton("保存日志", card)
        self.rx_save_btn.setObjectName("smallButton")
        self.rx_save_btn.setToolTip("把当前接收区内容保存为 UTF-8 编码的 .txt 文件")

        toolbar.addWidget(mode_label)
        toolbar.addWidget(self.rx_mode_combo)
        toolbar.addSpacing(4)
        toolbar.addWidget(self.rx_timestamp_check)
        toolbar.addWidget(self.rx_autoscroll_check)
        toolbar.addStretch(1)
        toolbar.addWidget(max_lines_label)
        toolbar.addWidget(self.rx_max_lines_spin)
        toolbar.addWidget(self.rx_clear_btn)
        toolbar.addWidget(self.rx_save_btn)
        layout.addLayout(toolbar)

        self.rx_view = QPlainTextEdit(card)
        self.rx_view.setObjectName("terminal")
        self.rx_view.setReadOnly(True)
        self.rx_view.setUndoRedoEnabled(False)
        self.rx_view.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        self.rx_view.setFont(_mono_font())
        self.rx_view.setMinimumHeight(130)
        self.rx_view.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding
        )
        self.rx_view.setPlaceholderText(
            "接收到的数据会显示在这里…\n请先在上方选择串口并点击“打开串口”"
        )
        self.rx_view.setAccessibleName("接收区")
        layout.addWidget(self.rx_view, 1)
        return card

    def _build_send_card(self) -> QFrame:
        card = QFrame(self)
        card.setObjectName("card")
        layout = QVBoxLayout(card)
        layout.setContentsMargins(16, 12, 16, 14)
        layout.setSpacing(10)

        header = QHBoxLayout()
        header.setContentsMargins(0, 0, 0, 0)
        header.setSpacing(8)
        title = QLabel("发送区", card)
        title.setObjectName("sectionTitle")
        hint = QLabel("文本按 UTF-8 编码；HEX 模式按原始字节发送并忽略换行设置", card)
        hint.setObjectName("hintLabel")
        shortcut_hint = QLabel("Ctrl+Enter 发送", card)
        shortcut_hint.setObjectName("hintLabel")
        header.addWidget(title)
        header.addWidget(hint)
        header.addStretch(1)
        header.addWidget(shortcut_hint)
        layout.addLayout(header)

        body = QHBoxLayout()
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(14)

        left = QVBoxLayout()
        left.setContentsMargins(0, 0, 0, 0)
        left.setSpacing(8)

        self.tx_edit = QPlainTextEdit(card)
        self.tx_edit.setObjectName("txEdit")
        self.tx_edit.setFont(_mono_font())
        self.tx_edit.setMinimumHeight(70)
        self.tx_edit.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding
        )
        self.tx_edit.setTabChangesFocus(True)
        self.tx_edit.setAccessibleName("发送内容输入框")
        self.tx_edit.setToolTip("Ctrl+Enter 发送输入内容")
        left.addWidget(self.tx_edit, 1)

        controls = QHBoxLayout()
        controls.setContentsMargins(0, 0, 0, 0)
        controls.setSpacing(8)

        mode_label = QLabel("格式", card)
        mode_label.setObjectName("fieldLabel")
        self.tx_mode_combo = QComboBox(card)
        for mode in ("ASCII", "HEX"):
            self.tx_mode_combo.addItem(mode, mode)
        self.tx_mode_combo.setFixedWidth(80)
        self.tx_mode_combo.setToolTip(
            "ASCII：发送文本；HEX：发送十六进制字节，发送前会校验格式"
        )

        ending_label = QLabel("换行", card)
        ending_label.setObjectName("fieldLabel")
        self.tx_ending_combo = QComboBox(card)
        for ending in LINE_ENDINGS:
            self.tx_ending_combo.addItem(LINE_ENDING_LABELS[ending], ending)
        self.tx_ending_combo.setFixedWidth(106)
        self.tx_ending_combo.setToolTip(
            "仅在 ASCII 模式下追加换行；HEX 模式按输入字节原样发送"
        )

        self.send_btn = QPushButton("发送", card)
        self.send_btn.setObjectName("primaryButton")
        self.send_btn.setMinimumWidth(74)
        self.send_btn.setToolTip("发送当前输入内容 (Ctrl+Enter)")

        self.timer_btn = QPushButton("定时发送", card)
        self.timer_btn.setObjectName("timerButton")
        self.timer_btn.setCheckable(True)
        self.timer_btn.setMinimumWidth(92)
        self.timer_btn.setToolTip(
            "启动后立即发送一次，之后按设定间隔重复发送；再次点击“停止定时”停止"
        )

        interval_label = QLabel("间隔", card)
        interval_label.setObjectName("fieldLabel")
        self.interval_spin = QSpinBox(card)
        self.interval_spin.setRange(TIMER_INTERVAL_MIN, TIMER_INTERVAL_MAX)
        self.interval_spin.setSingleStep(100)
        self.interval_spin.setValue(TIMER_INTERVAL_DEFAULT)
        self.interval_spin.setSuffix(" ms")
        self.interval_spin.setGroupSeparatorShown(True)
        self.interval_spin.setFixedWidth(122)
        self.interval_spin.setToolTip(
            f"定时发送间隔（{TIMER_INTERVAL_MIN:,}–{TIMER_INTERVAL_MAX:,} 毫秒）"
        )

        controls.addWidget(mode_label)
        controls.addWidget(self.tx_mode_combo)
        controls.addSpacing(2)
        controls.addWidget(ending_label)
        controls.addWidget(self.tx_ending_combo)
        controls.addStretch(1)
        controls.addWidget(self.send_btn)
        controls.addWidget(self.timer_btn)
        controls.addWidget(interval_label)
        controls.addWidget(self.interval_spin)
        left.addLayout(controls)
        body.addLayout(left, 1)

        history_panel = QFrame(card)
        history_panel.setObjectName("historyPanel")
        history_panel.setFixedWidth(360)
        history_layout = QVBoxLayout(history_panel)
        history_layout.setContentsMargins(10, 9, 10, 10)
        history_layout.setSpacing(7)

        history_header = QHBoxLayout()
        history_header.setContentsMargins(0, 0, 0, 0)
        history_header.setSpacing(6)
        history_title = QLabel("常用发送", history_panel)
        history_title.setObjectName("sectionTitle")
        self.history_count_label = QLabel("0 条", history_panel)
        self.history_count_label.setObjectName("hintLabel")
        history_header.addWidget(history_title)
        history_header.addWidget(self.history_count_label)
        history_header.addStretch(1)
        history_layout.addLayout(history_header)

        self.history_stack = QStackedWidget(history_panel)
        self.history_stack.setMinimumHeight(84)
        empty_page = QFrame(self.history_stack)
        empty_page.setObjectName("emptyHistory")
        empty_layout = QVBoxLayout(empty_page)
        empty_layout.setContentsMargins(10, 8, 10, 8)
        empty_layout.setAlignment(Qt.AlignmentFlag.AlignCenter)
        empty_label = QLabel("暂无常用发送\n输入内容后点击“保存为常用”", empty_page)
        empty_label.setObjectName("emptyHistoryLabel")
        empty_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        empty_label.setWordWrap(True)
        empty_layout.addWidget(empty_label)
        self.history_stack.addWidget(empty_page)

        self.history_list = QListWidget(self.history_stack)
        self.history_list.setObjectName("historyList")
        self.history_list.setSelectionMode(
            QAbstractItemView.SelectionMode.SingleSelection
        )
        self.history_list.setUniformItemSizes(True)
        self.history_list.setTextElideMode(Qt.TextElideMode.ElideRight)
        self.history_list.setHorizontalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAlwaysOff
        )
        self.history_list.setToolTip(
            "双击可载入到输入区；修改内容后点击“更新所选”覆盖该记录"
        )
        self.history_stack.addWidget(self.history_list)
        history_layout.addWidget(self.history_stack, 1)

        history_buttons = QHBoxLayout()
        history_buttons.setContentsMargins(0, 0, 0, 0)
        history_buttons.setSpacing(6)
        self.history_save_btn = QPushButton("保存为常用", history_panel)
        self.history_save_btn.setObjectName("smallButton")
        self.history_save_btn.setToolTip("把当前输入区内容和发送格式保存为一条常用记录")
        self.history_load_btn = QPushButton("载入", history_panel)
        self.history_load_btn.setObjectName("smallButton")
        self.history_load_btn.setToolTip("把选中的常用记录载入到输入区")
        self.history_update_btn = QPushButton("更新所选", history_panel)
        self.history_update_btn.setObjectName("smallButton")
        self.history_update_btn.setToolTip(
            "用当前输入区内容和发送格式覆盖选中的常用记录"
        )
        self.history_delete_btn = QPushButton("删除", history_panel)
        self.history_delete_btn.setObjectName("smallButton")
        self.history_delete_btn.setToolTip("删除选中的常用记录")
        history_buttons.addWidget(self.history_save_btn)
        history_buttons.addWidget(self.history_load_btn)
        history_buttons.addWidget(self.history_update_btn)
        history_buttons.addWidget(self.history_delete_btn)
        history_layout.addLayout(history_buttons)

        body.addWidget(history_panel, 0)
        layout.addLayout(body, 1)
        return card

    # ------------------------------------------------------------------
    # 配置应用与信号连接
    # ------------------------------------------------------------------
    @staticmethod
    def _select_combo_data(combo: QComboBox, value: object) -> None:
        index = combo.findData(value)
        if index >= 0:
            combo.setCurrentIndex(index)

    def _apply_config(self) -> None:
        serial_cfg = self._config["serial"]
        baud_text = str(serial_cfg["baudrate"])
        baud_index = self.baud_combo.findText(baud_text)
        if baud_index >= 0:
            self.baud_combo.setCurrentIndex(baud_index)
        else:
            self.baud_combo.setEditText(baud_text)
        self._select_combo_data(self.data_bits_combo, serial_cfg["data_bits"])
        self._select_combo_data(self.stop_bits_combo, serial_cfg["stop_bits"])
        self._select_combo_data(self.parity_combo, serial_cfg["parity"])
        self._select_combo_data(self.flow_combo, serial_cfg["flow_control"])

        receive_cfg = self._config["receive"]
        self._select_combo_data(self.rx_mode_combo, receive_cfg["display_mode"])
        self.rx_timestamp_check.setChecked(bool(receive_cfg["timestamp"]))
        self.rx_autoscroll_check.setChecked(bool(receive_cfg["auto_scroll"]))
        max_lines = int(receive_cfg["max_lines"])
        self.rx_max_lines_spin.setValue(max_lines)
        self.rx_view.setMaximumBlockCount(max_lines)

        send_cfg = self._config["send"]
        self._select_combo_data(self.tx_mode_combo, send_cfg["mode"])
        self._select_combo_data(self.tx_ending_combo, send_cfg["line_ending"])
        self.interval_spin.setValue(int(send_cfg["interval_ms"]))

        self._refresh_history_list()

    def _connect_signals(self) -> None:
        self.refresh_btn.clicked.connect(self._on_refresh_clicked)
        self.connect_btn.clicked.connect(self._toggle_connection)
        self.port_combo.currentIndexChanged.connect(self._on_port_selection_changed)
        self.baud_combo.currentTextChanged.connect(self._schedule_config_save)
        for combo in (
            self.data_bits_combo,
            self.stop_bits_combo,
            self.parity_combo,
            self.flow_combo,
        ):
            combo.currentIndexChanged.connect(self._schedule_config_save)

        # 接收区
        self.rx_mode_combo.currentIndexChanged.connect(self._on_rx_display_mode_changed)
        self.rx_timestamp_check.toggled.connect(self._on_rx_display_mode_changed)
        self.rx_autoscroll_check.toggled.connect(self._on_rx_autoscroll_changed)
        self.rx_max_lines_spin.valueChanged.connect(self._on_rx_max_lines_changed)
        self.rx_clear_btn.clicked.connect(self.clear_receive)
        self.rx_save_btn.clicked.connect(self.save_receive_log)
        self.reset_stats_btn.clicked.connect(self.reset_statistics)

        # 发送区
        self.tx_mode_combo.currentIndexChanged.connect(self._on_tx_mode_changed)
        self.tx_ending_combo.currentIndexChanged.connect(self._schedule_config_save)
        self.send_btn.clicked.connect(self._send_current)
        self.timer_btn.toggled.connect(self._on_timer_button_toggled)
        self.interval_spin.valueChanged.connect(self._schedule_config_save)

        # 常用发送
        self.history_save_btn.clicked.connect(self._save_current_as_snippet)
        self.history_load_btn.clicked.connect(self._load_selected_snippet)
        self.history_update_btn.clicked.connect(self._update_selected_snippet)
        self.history_delete_btn.clicked.connect(self._delete_selected_snippet)
        self.history_list.currentRowChanged.connect(self._update_history_buttons)
        self.history_list.itemDoubleClicked.connect(
            lambda _item: self._load_selected_snippet()
        )

        # 快捷键
        self._shortcuts: list[QShortcut] = []
        for sequence in ("Ctrl+Return", "Ctrl+Enter"):
            shortcut = QShortcut(QKeySequence(sequence), self)
            shortcut.activated.connect(self._send_current)
            self._shortcuts.append(shortcut)
        refresh_shortcut = QShortcut(QKeySequence("F5"), self)
        refresh_shortcut.activated.connect(self._on_refresh_clicked)
        self._shortcuts.append(refresh_shortcut)
        clear_shortcut = QShortcut(QKeySequence("Ctrl+L"), self)
        clear_shortcut.activated.connect(self.clear_receive)
        self._shortcuts.append(clear_shortcut)

    def _setup_timers(self) -> None:
        self._port_scan_timer = QTimer(self)
        self._port_scan_timer.setInterval(PORT_SCAN_INTERVAL_MS)
        self._port_scan_timer.timeout.connect(
            lambda: self.refresh_ports(announce=False)
        )
        self._port_scan_timer.start()

        self._unplug_timer = QTimer(self)
        self._unplug_timer.setInterval(UNPLUG_CHECK_INTERVAL_MS)
        self._unplug_timer.timeout.connect(self._check_connected_port_presence)

        self._config_save_timer = QTimer(self)
        self._config_save_timer.setSingleShot(True)
        self._config_save_timer.setInterval(CONFIG_SAVE_DELAY_MS)
        self._config_save_timer.timeout.connect(lambda: self._save_config_now())

        self._timed_timer = QTimer(self)
        self._timed_timer.setTimerType(Qt.TimerType.PreciseTimer)
        self._timed_timer.timeout.connect(self._on_timed_send_timeout)

    # ------------------------------------------------------------------
    # 串口枚举与连接
    # ------------------------------------------------------------------
    def _on_refresh_clicked(self) -> None:
        self.refresh_ports(announce=True, force=True)

    def refresh_ports(self, announce: bool = False, force: bool = False) -> None:
        """重新枚举串口并尽量保留当前/上次选择。

        连接状态下不会重扫串口列表，避免打断正在使用的连接；此时手动刷新
        （``force=True``）也只在状态栏给出提示。
        """

        if self._opening:
            if force:
                self._set_status("串口正在打开，请稍候…")
            return
        if self._connected and not force:
            return
        if self._connected:
            # 手动刷新不应打断正在使用的串口；连接状态下触发刷新只提示不重扫。
            self._set_status("串口已连接；关闭串口后会自动刷新列表")
            return

        ports = list_available_ports()
        current_device = self.port_combo.currentData()
        saved_port = self._config["serial"].get("port", "")
        devices = tuple(port.device for port in ports)

        self.port_combo.blockSignals(True)
        self.port_combo.clear()
        if ports:
            for index, port in enumerate(ports):
                self.port_combo.addItem(format_port_label(port), port.device)
                tooltip = port.hwid or port.description or port.device
                self.port_combo.setItemData(index, tooltip, Qt.ItemDataRole.ToolTipRole)
        else:
            self.port_combo.addItem("未发现可用串口", None)

        target_index = 0
        for candidate in (current_device, saved_port, devices[0] if devices else None):
            if not candidate:
                continue
            found = self.port_combo.findData(candidate)
            if found >= 0:
                target_index = found
                break
        self.port_combo.setCurrentIndex(target_index)
        self.port_combo.blockSignals(False)

        if devices != self._last_port_devices:
            self._last_port_devices = devices
            if devices:
                logger.info("串口列表更新：%s", ", ".join(devices))
            else:
                logger.info("串口列表更新：未发现可用串口")

        self._update_connection_ui()
        if announce:
            if ports:
                self._set_status(f"已刷新串口列表：发现 {len(ports)} 个串口")
            else:
                self._set_status("已刷新串口列表：未发现可用串口")

    def _on_port_selection_changed(self, _index: int) -> None:
        self._update_connection_ui()
        self._schedule_config_save()

    def _parse_baudrate(self) -> int | None:
        text = self.baud_combo.currentText().strip()
        if not text or not text.isascii() or not re.fullmatch(r"\d+", text):
            return None
        value = int(text)
        if MIN_BAUD_RATE <= value <= MAX_BAUD_RATE:
            return value
        return None

    def _read_serial_settings(self) -> SerialSettings:
        port = self.port_combo.currentData()
        if not isinstance(port, str) or not port:
            raise ValueError("没有可用串口。请连接设备后点击“刷新”，再选择串口。")
        baudrate = self._parse_baudrate()
        if baudrate is None:
            raise ValueError(
                f"波特率必须是 {MIN_BAUD_RATE}–{MAX_BAUD_RATE:,} 之间的整数。"
            )
        return SerialSettings(
            port=port,
            baudrate=baudrate,
            data_bits=int(self.data_bits_combo.currentData()),
            stop_bits=str(self.stop_bits_combo.currentData()),
            parity=str(self.parity_combo.currentData()),
            flow_control=str(self.flow_combo.currentData()),
        )

    def _toggle_connection(self) -> None:
        if self._opening:
            # 打开动作在后台线程中执行，等待期间按钮变成“取消打开”。
            self._close_serial(show_errors=True)
        elif self._connected:
            if self._close_serial(show_errors=True):
                self._save_config_now()
        else:
            self._open_serial()

    @staticmethod
    def _friendly_open_error_detail(port: str, raw_detail: str) -> str:
        detail = raw_detail.strip() or "未知错误"
        lower = detail.casefold()
        if any(
            key in lower
            for key in (
                "permission",
                "access is denied",
                "拒绝访问",
                "errno 13",
                "winerror 5",
            )
        ):
            hint = "可能原因：串口正被其他程序占用，或当前用户没有访问权限。"
        elif any(
            key in lower
            for key in (
                "filenotfound",
                "cannot find",
                "找不到",
                "no such file",
                "errno 2",
            )
        ):
            hint = "可能原因：设备已拔出，或端口名称已经变化。"
        else:
            hint = (
                "可能原因：串口被其他程序占用、设备已拔出、当前系统或驱动不支持该参数组合，"
                "或者没有访问权限。"
            )
        return f"无法打开串口 {port}。\n\n{hint}\n\n详细信息：{detail}"

    @classmethod
    def _friendly_open_error(cls, port: str, exc: Exception) -> str:
        detail = str(exc).strip() or exc.__class__.__name__
        return cls._friendly_open_error_detail(port, detail)

    def _open_serial(self) -> None:
        """启动后台线程打开串口；实际打开结果由槽函数异步处理。"""

        if self._opening:
            self._set_status("串口正在打开，请稍候…")
            return

        old_worker = self._worker
        if old_worker is not None:
            if not old_worker.close_port():
                self._show_warning(
                    "串口正在关闭",
                    "上一次串口连接的后台线程仍未退出，请稍后重试。",
                )
                return
            self._worker = None
            old_worker.deleteLater()

        try:
            settings = self._read_serial_settings()
        except ValueError as exc:
            self._show_warning("串口参数无效", str(exc))
            return

        worker = SerialWorker(self)
        worker.port_opened.connect(self._on_port_opened)
        worker.open_failed.connect(self._on_open_failed)
        worker.data_received.connect(self._on_data_received)
        worker.bytes_written.connect(self._on_bytes_written)
        worker.write_failed.connect(self._on_write_failed)
        worker.connection_lost.connect(self._on_connection_lost)

        try:
            # open_port 只做参数校验并启动线程；真正的 serial.Serial(...) 在线程中执行。
            worker.open_port(settings)
        except ValueError as exc:
            worker.deleteLater()
            self._show_warning("串口参数无效", str(exc))
            return
        except Exception as exc:
            logger.exception("启动串口线程失败：port=%s", settings.port)
            worker.deleteLater()
            self._set_status(f"打开串口 {settings.port} 失败")
            self._show_warning(
                "打开串口失败", self._friendly_open_error(settings.port, exc)
            )
            return

        self._worker = worker
        self._pending_settings = settings
        self._current_port = settings.port
        self._opening = True

        self._port_scan_timer.stop()
        self._unplug_timer.stop()
        self._update_connection_ui()

        summary = format_serial_summary(settings)
        logger.info("正在打开串口：port=%s, %s", settings.port, summary)
        self._set_status(f"正在打开 {settings.port} · {summary}…")

    def _on_port_opened(self) -> None:
        """后台线程成功打开串口后切换到已连接状态。"""

        if not self._opening or self._worker is None:
            return
        settings = self._pending_settings
        if settings is None:
            return

        self._opening = False
        self._connected = True
        self._pending_settings = None
        self._config["serial"] = {
            "port": settings.port,
            "baudrate": settings.baudrate,
            "data_bits": settings.data_bits,
            "stop_bits": settings.stop_bits,
            "parity": settings.parity,
            "flow_control": settings.flow_control,
        }

        self._unplug_timer.start()
        self._update_connection_ui()
        self._save_config_now()

        summary = format_serial_summary(settings)
        logger.info("串口已打开：port=%s, %s", settings.port, summary)
        self._set_status(f"已打开 {settings.port} · {summary}")

    def _on_open_failed(self, detail: str) -> None:
        """后台线程打开串口失败：清理线程并给出友好提示。"""

        if not self._opening or self._worker is None:
            return
        worker = self._worker
        settings = self._pending_settings
        port = settings.port if settings is not None else (self._current_port or "串口")

        self._opening = False
        self._connected = False
        self._pending_settings = None
        self._worker = None
        self._current_port = None

        # open_failed 是线程退出前的最后一个信号；等它结束再 deleteLater 更稳妥。
        if worker.isRunning():
            worker.wait(500)
        worker.deleteLater()

        self._update_connection_ui()
        if not self._port_scan_timer.isActive():
            self._port_scan_timer.start()
        self.refresh_ports(announce=False)

        detail_text = detail.strip() or "未知错误"
        logger.warning("打开串口失败：port=%s, detail=%s", port, detail_text)
        self._set_status(f"打开串口 {port} 失败")
        self._show_warning(
            "打开串口失败",
            self._friendly_open_error_detail(port, detail_text),
        )

    def _close_serial(self, show_errors: bool = True) -> bool:
        """关闭串口（或取消正在进行的打开操作）与后台线程。

        返回 ``True`` 表示后台线程已退出、资源已释放。
        """

        worker = self._worker
        was_opening = self._opening
        if not self._connected and not was_opening and worker is None:
            return True

        port = self._current_port
        self._closing_serial = True
        self._stop_timed_send("取消打开串口" if was_opening else "关闭串口")
        self._unplug_timer.stop()

        stopped = True
        if worker is not None:
            stopped = worker.close_port()

        if not stopped:
            self._closing_serial = False
            if self._connected:
                self._unplug_timer.start()
            logger.error("后台串口线程未在预期时间内退出：port=%s", port)
            if show_errors:
                if was_opening:
                    self._show_warning(
                        "暂时无法取消打开",
                        "串口仍在打开中（设备或驱动响应较慢），请稍候重试。",
                    )
                else:
                    self._show_warning(
                        "关闭串口超时",
                        "串口接收线程尚未退出，请稍后重试。\n若问题持续出现，请检查设备驱动状态。",
                    )
            return False

        if worker is not None:
            worker.deleteLater()
        self._worker = None
        self._connected = False
        self._opening = False
        self._pending_settings = None
        self._closing_serial = False
        self._current_port = None

        self._update_connection_ui()
        if not self._port_scan_timer.isActive():
            self._port_scan_timer.start()
        if was_opening:
            logger.info("已取消打开串口：port=%s", port)
            self._set_status(f"已取消打开 {port}" if port else "已取消打开串口")
        elif port:
            logger.info(
                "串口已关闭：port=%s, TX=%d B, RX=%d B",
                port,
                self._tx_bytes,
                self._rx_bytes,
            )
            self._set_status(f"已关闭串口 {port}")
        else:
            logger.info("串口已关闭")
            self._set_status("串口已关闭")
        return True

    def _check_connected_port_presence(self) -> None:
        if not self._connected or not self._current_port:
            return
        ports = list_available_ports()
        if not port_in_list(self._current_port, ports):
            self._handle_connection_lost("串口设备已从系统移除（端口列表检查）")

    def _handle_connection_lost(self, detail: str) -> None:
        """统一处理设备拔出、驱动异常等非主动断开事件。"""

        if self._closing_serial or self._opening or not self._connected:
            return

        port = self._current_port or "串口"
        # 先切换状态，避免工作线程的 connection_lost 信号与轮询重复触发弹窗。
        self._connected = False
        self._stop_timed_send("连接中断")
        self._unplug_timer.stop()

        worker = self._worker
        if worker is not None:
            if worker.close_port():
                worker.deleteLater()
                self._worker = None
            else:
                # 极端情况下保留线程引用，等待下次关闭/退出时再次回收。
                logger.error("连接中断后接收线程未及时退出：port=%s", port)

        self._current_port = None
        self._update_connection_ui()
        self.refresh_ports(announce=False)
        if not self._port_scan_timer.isActive():
            self._port_scan_timer.start()

        detail_text = detail.strip() or "未知原因"
        logger.warning("串口连接中断：port=%s, detail=%s", port, detail_text)
        self._set_status(f"串口 {port} 连接中断，已自动关闭")
        self._show_warning(
            "串口连接中断",
            f"串口 {port} 的连接已中断，可能原因：设备被拔出、驱动异常或端口被系统重置。\n\n"
            f"详细信息：{detail_text}\n\n"
            "串口已自动关闭。",
        )
        self._save_config_now()

    # ------------------------------------------------------------------
    # 串口线程信号
    # ------------------------------------------------------------------
    def _on_data_received(self, data: object) -> None:
        if not self._connected:
            return
        try:
            payload = bytes(data)
        except Exception:
            logger.exception("收到无法解析的接收数据对象")
            return
        if not payload:
            return

        self._rx_bytes += len(payload)
        received_at = datetime.now()
        self._rx_history.append(received_at, payload)

        block = format_received(
            payload,
            mode=self._current_rx_mode(),
            show_timestamp=self.rx_timestamp_check.isChecked(),
            timestamp=received_at,
        )
        self._append_rx_block(block)
        self._update_stats()

    def _on_bytes_written(self, count: int) -> None:
        if count > 0:
            self._tx_bytes += int(count)
            self._update_stats()

    def _on_write_failed(self, message: str) -> None:
        logger.warning("发送失败：%s", message)
        self._set_status(f"发送失败：{message}")
        was_timed = self._timed_sending
        if was_timed:
            self._stop_timed_send("写入失败")
        if self._connected:
            suffix = "\n\n定时发送已自动停止。" if was_timed else ""
            self._show_warning("发送失败", f"{message}{suffix}")

    def _on_connection_lost(self, detail: str) -> None:
        self._handle_connection_lost(detail)

    # ------------------------------------------------------------------
    # 接收区
    # ------------------------------------------------------------------
    def _current_rx_mode(self) -> str:
        mode = self.rx_mode_combo.currentData()
        return str(mode) if mode in ("ASCII", "HEX") else "ASCII"

    def _scroll_rx_to_bottom(self) -> None:
        cursor = self.rx_view.textCursor()
        cursor.movePosition(QTextCursor.MoveOperation.End)
        self.rx_view.setTextCursor(cursor)
        self.rx_view.ensureCursorVisible()
        scrollbar = self.rx_view.verticalScrollBar()
        scrollbar.setValue(scrollbar.maximum())

    def _append_rx_block(self, block: str) -> None:
        auto_scroll = self.rx_autoscroll_check.isChecked()
        scrollbar = self.rx_view.verticalScrollBar()
        old_value = scrollbar.value()
        self.rx_view.appendPlainText(block)
        if auto_scroll:
            self._scroll_rx_to_bottom()
        else:
            scrollbar.setValue(min(old_value, scrollbar.maximum()))

    def _rerender_rx_view(self) -> None:
        """根据缓存重新渲染接收区；用于切换 ASCII/HEX 与时间戳。"""

        mode = self._current_rx_mode()
        show_timestamp = self.rx_timestamp_check.isChecked()
        scrollbar = self.rx_view.verticalScrollBar()
        old_value = scrollbar.value()

        blocks = [
            format_received(record.data, mode, show_timestamp, record.timestamp)
            for record in self._rx_history
        ]
        self.rx_view.setPlainText("\n".join(blocks))
        if self.rx_autoscroll_check.isChecked():
            self._scroll_rx_to_bottom()
        else:
            scrollbar.setValue(min(old_value, scrollbar.maximum()))

    def _on_rx_display_mode_changed(self, *_args: object) -> None:
        self._rerender_rx_view()
        self._schedule_config_save()

    def _on_rx_autoscroll_changed(self, checked: bool) -> None:
        if checked:
            self._scroll_rx_to_bottom()
        self._schedule_config_save()

    def _on_rx_max_lines_changed(self, value: int) -> None:
        self.rx_view.setMaximumBlockCount(int(value))
        self._schedule_config_save()

    def clear_receive(self) -> None:
        """清空接收区与显示缓存；不清空累计统计。"""

        logger.info(
            "清空接收区：缓存 %d 条 / %d B",
            len(self._rx_history),
            self._rx_history.total_bytes,
        )
        self._rx_history.clear()
        self.rx_view.clear()
        self._set_status("已清空接收区与显示缓存（统计数据未清零）")

    def save_receive_log(self) -> None:
        """把当前接收区内容保存为 UTF-8 文本文件。"""

        text = self.rx_view.toPlainText()
        if not text:
            self._show_warning("无法保存日志", "接收区目前为空，没有可保存的内容。")
            return

        documents_dir = QStandardPaths.writableLocation(
            QStandardPaths.StandardLocation.DocumentsLocation
        )
        base_dir = Path(documents_dir) if documents_dir else Path.home()
        default_path = base_dir / f"serial-log-{datetime.now():%Y%m%d-%H%M%S}.txt"
        filename, _selected_filter = QFileDialog.getSaveFileName(
            self,
            "保存接收日志",
            str(default_path),
            "文本文件 (*.txt);;所有文件 (*)",
        )
        if not filename:
            return
        path = Path(filename)
        if not path.suffix:
            path = path.with_suffix(".txt")
        try:
            path.write_text(text + "\n", encoding="utf-8")
        except OSError as exc:
            logger.exception("保存接收日志失败：%s", path)
            self._show_warning(
                "保存日志失败", f"无法写入文件：\n{path}\n\n详细信息：{exc}"
            )
            return
        logger.info("接收日志已保存：%s", path)
        self._set_status(f"接收日志已保存：{path}")

    # ------------------------------------------------------------------
    # 统计
    # ------------------------------------------------------------------
    def _update_stats(self) -> None:
        self.rx_stat_label.setText(f"RX {format_byte_count(self._rx_bytes)}")
        self.tx_stat_label.setText(f"TX {format_byte_count(self._tx_bytes)}")
        self.rx_stat_label.setToolTip(f"累计接收：{self._rx_bytes:,} 字节")
        self.tx_stat_label.setToolTip(f"累计发送：{self._tx_bytes:,} 字节")

    def reset_statistics(self) -> None:
        """手动清零 TX / RX 统计。"""

        logger.info(
            "手动清零统计：旧值 TX=%d B, RX=%d B", self._tx_bytes, self._rx_bytes
        )
        self._tx_bytes = 0
        self._rx_bytes = 0
        self._update_stats()
        self._set_status("TX / RX 统计已清零")

    # ------------------------------------------------------------------
    # 发送区
    # ------------------------------------------------------------------
    def _update_tx_mode_ui(self) -> None:
        mode = self.tx_mode_combo.currentData()
        if mode == "HEX":
            self.tx_edit.setPlaceholderText(
                "输入十六进制字节，例如：AA 55 01 0D 0A\n支持空格、逗号、分号或换行分隔，也支持 0xAA 55 写法"
            )
            self.tx_edit.setToolTip(
                "HEX 模式：仅接受偶数位十六进制数字；Ctrl+Enter 发送"
            )
        else:
            self.tx_edit.setPlaceholderText(
                "输入要发送的文本，例如：AT+GMR\n文本按 UTF-8 编码；可在下方选择追加 \\n 或 \\r\\n"
            )
            self.tx_edit.setToolTip("ASCII 模式：按 UTF-8 编码发送；Ctrl+Enter 发送")

    def _on_tx_mode_changed(self, *_args: object) -> None:
        self._update_tx_mode_ui()
        self._update_send_controls()
        self._schedule_config_save()

    def _update_send_controls(self) -> None:
        connected = self._connected
        timing = self._timed_sending
        mode = self.tx_mode_combo.currentData()

        self.tx_edit.setEnabled(not timing)
        self.tx_mode_combo.setEnabled(not timing)
        self.tx_ending_combo.setEnabled(not timing and mode == "ASCII")
        self.send_btn.setEnabled(connected and not timing)
        self.timer_btn.setEnabled(connected)
        self.interval_spin.setEnabled(not timing)
        self._update_history_buttons()

    def _build_payload(self, show_errors: bool = True) -> bytes | None:
        text = self.tx_edit.toPlainText()
        mode = str(self.tx_mode_combo.currentData() or "ASCII")
        ending = (
            str(self.tx_ending_combo.currentData() or "") if mode == "ASCII" else ""
        )

        if not text:
            if show_errors:
                self._show_warning("无法发送", "发送内容为空，请输入要发送的数据。")
                self.tx_edit.setFocus()
            return None
        try:
            payload = encode_payload(text, mode, ending)
        except HexFormatError as exc:
            if show_errors:
                self._show_warning("HEX 格式错误", str(exc))
                self.tx_edit.setFocus()
            return None
        if not payload:
            if show_errors:
                self._show_warning("无法发送", "发送内容为空，请输入要发送的数据。")
                self.tx_edit.setFocus()
            return None
        return payload

    def _submit_payload(
        self, payload: bytes, context: str, interactive: bool = True
    ) -> bool:
        worker = self._worker
        if not self._connected or worker is None:
            if interactive:
                self._show_warning("串口未打开", "请先打开串口再发送数据。")
            return False
        try:
            accepted = worker.send_bytes(payload)
        except SerialWorkerError as exc:
            logger.warning("%s失败：%s", context, exc)
            if interactive:
                self._handle_connection_lost(str(exc))
            return False
        if not accepted:
            logger.warning("%s失败：发送队列已满", context)
            if interactive:
                self._show_warning("发送队列已满", "待发送数据较多，请稍后再试。")
            return False
        return True

    def _send_current(self) -> None:
        if not self._connected or self._worker is None:
            self._set_status("请先打开串口")
            return
        if self._timed_sending:
            self._set_status("定时发送进行中，请先停止定时发送")
            return
        payload = self._build_payload(show_errors=True)
        if payload is None:
            return
        if self._submit_payload(payload, context="手动发送"):
            self._set_status(f"已提交发送：{len(payload)} 字节")

    # ------------------------------------------------------------------
    # 定时发送
    # ------------------------------------------------------------------
    def _reset_timer_button(self) -> None:
        self.timer_btn.blockSignals(True)
        self.timer_btn.setChecked(False)
        self.timer_btn.setText("定时发送")
        self.timer_btn.blockSignals(False)

    def _on_timer_button_toggled(self, checked: bool) -> None:
        if checked:
            if not self._start_timed_send():
                self._reset_timer_button()
        elif self._timed_sending:
            self._stop_timed_send("用户停止", announce=True)

    def _start_timed_send(self) -> bool:
        if not self._connected or self._worker is None:
            self._show_warning("无法启动定时发送", "请先打开串口。")
            return False
        payload = self._build_payload(show_errors=True)
        if payload is None:
            return False
        if not self._submit_payload(payload, context="定时发送（首帧）"):
            return False

        interval = int(self.interval_spin.value())
        self._timed_payload = payload
        self._timed_sending = True
        self.timer_btn.setText("停止定时")
        self._timed_timer.start(interval)
        self._update_send_controls()

        logger.info("定时发送已启动：interval_ms=%d, bytes=%d", interval, len(payload))
        self._set_status(
            f"定时发送已启动：每 {interval} ms 发送 {len(payload)} 字节（已立即发送首帧）"
        )
        return True

    def _stop_timed_send(self, reason: str = "", announce: bool = False) -> None:
        was_active = self._timed_sending or self._timed_timer.isActive()
        self._timed_timer.stop()
        self._timed_sending = False
        self._timed_payload = None
        self._reset_timer_button()
        self._update_send_controls()
        if was_active:
            logger.info("定时发送已停止：%s", reason or "未说明原因")
            if announce:
                self._set_status("定时发送已停止")

    def _on_timed_send_timeout(self) -> None:
        if not self._timed_sending or self._timed_payload is None:
            return
        worker = self._worker
        if not self._connected or worker is None:
            self._stop_timed_send("串口已关闭")
            return
        try:
            accepted = worker.send_bytes(self._timed_payload)
        except SerialWorkerError as exc:
            self._stop_timed_send("串口不可用")
            self._handle_connection_lost(str(exc))
            return
        if not accepted:
            self._stop_timed_send("发送队列已满")
            self._set_status("定时发送已停止：发送队列已满")
            self._show_warning(
                "定时发送已停止",
                "待发送队列已满，请检查流控设置（RTS/CTS 或 XON/XOFF）或设备状态后重试。",
            )

    # ------------------------------------------------------------------
    # 常用发送记录
    # ------------------------------------------------------------------
    def _refresh_history_list(self, select_row: int | None = None) -> None:
        self.history_list.blockSignals(True)
        self.history_list.clear()
        for index, snippet in enumerate(self._snippets):
            mode = snippet["mode"]
            ending = snippet["line_ending"]
            meta = f"{mode} · {line_ending_label(ending)}"
            if mode == "HEX" and ending:
                meta += "（HEX 忽略换行）"
            item = QListWidgetItem(f"{display_preview(snippet['content'])}\n{meta}")
            item.setData(Qt.ItemDataRole.UserRole, index)
            item.setSizeHint(QSize(0, 48))
            content = snippet["content"]
            item.setToolTip(content if len(content) <= 600 else content[:600] + "…")
            self.history_list.addItem(item)
        if select_row is not None and 0 <= select_row < len(self._snippets):
            self.history_list.setCurrentRow(select_row)
        self.history_list.blockSignals(False)

        self.history_stack.setCurrentIndex(1 if self._snippets else 0)
        self.history_count_label.setText(f"{len(self._snippets)} 条")
        self._update_history_buttons()

    def _update_history_buttons(self, *_args: object) -> None:
        timing = self._timed_sending
        has_selection = 0 <= self.history_list.currentRow() < len(self._snippets)
        self.history_list.setEnabled(not timing)
        self.history_save_btn.setEnabled(not timing)
        self.history_load_btn.setEnabled(not timing and has_selection)
        self.history_update_btn.setEnabled(not timing and has_selection)
        self.history_delete_btn.setEnabled(not timing and has_selection)

    def _save_current_as_snippet(self) -> None:
        if self._timed_sending:
            return
        content = self.tx_edit.toPlainText()
        if not content.strip():
            self._show_warning("无法保存", "发送内容为空，无法保存为常用记录。")
            return
        if len(content) > MAX_SNIPPET_LENGTH:
            self._show_warning(
                "内容过长",
                f"常用发送内容不能超过 {MAX_SNIPPET_LENGTH:,} 个字符。",
            )
            return

        record = {
            "content": content,
            "mode": str(self.tx_mode_combo.currentData() or "ASCII"),
            "line_ending": str(self.tx_ending_combo.currentData() or ""),
        }
        for index, existing in enumerate(self._snippets):
            if existing == record:
                self.history_list.setCurrentRow(index)
                self._set_status("该内容已存在于常用发送中，已为你选中")
                return

        if len(self._snippets) >= MAX_SNIPPETS:
            self._show_warning(
                "常用记录已满",
                f"最多保存 {MAX_SNIPPETS} 条常用记录，请先删除不用的记录。",
            )
            return

        self._snippets.append(record)
        self._refresh_history_list(select_row=len(self._snippets) - 1)
        self._save_config_now()
        logger.info("保存常用发送记录：共 %d 条", len(self._snippets))
        self._set_status(f"已保存为常用发送（共 {len(self._snippets)} 条）")

    def _load_selected_snippet(self) -> None:
        if self._timed_sending:
            return
        row = self.history_list.currentRow()
        if not 0 <= row < len(self._snippets):
            self._set_status("请先选择一条常用发送记录")
            return
        snippet = self._snippets[row]
        self._select_combo_data(self.tx_mode_combo, snippet["mode"])
        self._select_combo_data(self.tx_ending_combo, snippet["line_ending"])
        # 若当前已经是同一模式，上面的 setCurrentIndex 不会触发信号，这里手动刷新一次。
        self._update_tx_mode_ui()
        self._update_send_controls()
        self.tx_edit.setPlainText(snippet["content"])
        cursor = self.tx_edit.textCursor()
        cursor.movePosition(QTextCursor.MoveOperation.End)
        self.tx_edit.setTextCursor(cursor)
        self.tx_edit.setFocus()
        logger.info("载入常用发送记录：row=%d", row)
        self._set_status("已载入常用记录，可编辑后点击“更新所选”或直接发送")

    def _update_selected_snippet(self) -> None:
        if self._timed_sending:
            return
        row = self.history_list.currentRow()
        if not 0 <= row < len(self._snippets):
            self._set_status("请先选择要更新的常用发送记录")
            return
        content = self.tx_edit.toPlainText()
        if not content.strip():
            self._show_warning("无法更新", "发送内容为空，无法更新常用记录。")
            return
        if len(content) > MAX_SNIPPET_LENGTH:
            self._show_warning(
                "内容过长",
                f"常用发送内容不能超过 {MAX_SNIPPET_LENGTH:,} 个字符。",
            )
            return

        self._snippets[row] = {
            "content": content,
            "mode": str(self.tx_mode_combo.currentData() or "ASCII"),
            "line_ending": str(self.tx_ending_combo.currentData() or ""),
        }
        self._refresh_history_list(select_row=row)
        self._save_config_now()
        logger.info("更新常用发送记录：row=%d", row)
        self._set_status("已更新所选常用发送记录")

    def _delete_selected_snippet(self) -> None:
        if self._timed_sending:
            return
        row = self.history_list.currentRow()
        if not 0 <= row < len(self._snippets):
            self._set_status("请先选择要删除的常用发送记录")
            return
        removed = self._snippets.pop(row)
        next_row = min(row, len(self._snippets) - 1) if self._snippets else None
        self._refresh_history_list(select_row=next_row)
        self._save_config_now()
        logger.info("删除常用发送记录：row=%d", row)
        self._set_status(f"已删除常用记录：{display_preview(removed['content'], 24)}")

    # ------------------------------------------------------------------
    # 状态与配置
    # ------------------------------------------------------------------
    def _update_connection_ui(self) -> None:
        connected = self._connected
        opening = self._opening
        busy = connected or opening

        if connected:
            state = "connected"
            badge_text = "● 已连接"
            badge_tip = f"当前串口：{self._current_port}"
            button_text = "关闭串口"
        elif opening:
            state = "opening"
            badge_text = "● 打开中"
            badge_tip = f"正在打开串口：{self._current_port or ''}"
            button_text = "取消打开"
        else:
            state = "disconnected"
            badge_text = "● 未连接"
            badge_tip = "尚未打开串口"
            button_text = "打开串口"

        self.status_badge.setText(badge_text)
        self.status_badge.setToolTip(badge_tip)
        _set_style_state(self.status_badge, state)

        self.connect_btn.setText(button_text)
        _set_style_state(self.connect_btn, state)

        for widget in (
            self.port_combo,
            self.baud_combo,
            self.data_bits_combo,
            self.stop_bits_combo,
            self.parity_combo,
            self.flow_combo,
            self.refresh_btn,
        ):
            widget.setEnabled(not busy)

        has_port = self.port_combo.currentData() is not None
        if not busy:
            self.port_combo.setEnabled(has_port)
        self.connect_btn.setEnabled(busy or has_port)
        self._update_send_controls()

    def _collect_config(self) -> dict[str, Any]:
        previous_serial = self._config.get("serial", {})
        port = self.port_combo.currentData()
        if not isinstance(port, str) or not port:
            port = str(previous_serial.get("port", ""))

        baudrate = self._parse_baudrate()
        if baudrate is None:
            baudrate = int(previous_serial.get("baudrate", 115200))

        return {
            "serial": {
                "port": port,
                "baudrate": baudrate,
                "data_bits": int(self.data_bits_combo.currentData()),
                "stop_bits": str(self.stop_bits_combo.currentData()),
                "parity": str(self.parity_combo.currentData()),
                "flow_control": str(self.flow_combo.currentData()),
            },
            "receive": {
                "display_mode": self._current_rx_mode(),
                "timestamp": bool(self.rx_timestamp_check.isChecked()),
                "auto_scroll": bool(self.rx_autoscroll_check.isChecked()),
                "max_lines": int(self.rx_max_lines_spin.value()),
            },
            "send": {
                "mode": str(self.tx_mode_combo.currentData() or "ASCII"),
                "line_ending": str(self.tx_ending_combo.currentData() or ""),
                "interval_ms": int(self.interval_spin.value()),
            },
            "snippets": [dict(item) for item in self._snippets],
        }

    def _schedule_config_save(self, *_args: object) -> None:
        self._config_save_timer.start()

    def _save_config_now(self) -> bool:
        """立即写入配置文件；失败时只记录日志并更新状态栏，不打断用户操作。"""

        self._config_save_timer.stop()
        try:
            clean = self._collect_config()
            self._config = self.config_manager.save(clean)
            self._config_save_failed = False
            return True
        except OSError:
            logger.exception("保存配置失败：%s", self.config_manager.path)
            if not self._config_save_failed:
                self._config_save_failed = True
                self._set_status("配置保存失败：请检查配置目录是否可写")
            return False

    def _set_status(self, message: str) -> None:
        self.statusBar().showMessage(message)

    def _show_warning(self, title: str, text: str) -> None:
        QMessageBox.warning(self, title, text)

    # ------------------------------------------------------------------
    # 退出
    # ------------------------------------------------------------------
    def closeEvent(self, event: QCloseEvent) -> None:
        """退出前停止定时发送、回收串口线程并保存配置。"""

        if self._closing_serial:
            event.ignore()
            return

        self._port_scan_timer.stop()
        self._unplug_timer.stop()
        self._config_save_timer.stop()

        if not self._close_serial(show_errors=False):
            if self._connected:
                self._unplug_timer.start()
            event.ignore()
            self._show_warning(
                "暂时无法退出",
                "串口后台线程尚未退出，请稍候再试。\n如果问题持续出现，请检查串口驱动或设备状态。",
            )
            return

        self._port_scan_timer.stop()
        self._unplug_timer.stop()
        self._config_save_timer.stop()
        self._save_config_now()
        logger.info("主窗口关闭，应用退出")
        event.accept()


__all__ = [
    "APP_STYLESHEET",
    "BrandMark",
    "MainWindow",
    "apply_theme",
    "create_app_icon",
]
