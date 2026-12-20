"""程序入口：解析命令行参数、初始化日志/主题并启动主窗口。"""

from __future__ import annotations

import argparse
import logging
import platform
import sys
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QApplication, QMessageBox

from . import APP_DISPLAY_NAME, APP_NAME, __version__
from .config import ConfigManager, get_app_data_dir, get_log_path, setup_logging
from .main_window import MainWindow, apply_theme, create_app_icon

logger = logging.getLogger(__name__)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="serial-assistant",
        description="串口调试助手：基于 PySide6 与 pyserial 的轻量跨平台串口调试工具。",
    )
    parser.add_argument(
        "--version",
        action="version",
        version=f"%(prog)s {__version__}",
    )
    parser.add_argument(
        "--config-dir",
        type=Path,
        default=None,
        metavar="DIR",
        help="自定义配置与日志目录（config.json 与 logs/ 会存放在这里；默认使用系统应用数据目录）",
    )
    return parser


def _install_excepthook() -> None:
    """记录未处理异常并显示友好提示，避免界面直接消失却没有任何说明。"""

    def hook(exc_type, exc, tb) -> None:  # type: ignore[no-untyped-def]
        if issubclass(exc_type, KeyboardInterrupt):
            sys.__excepthook__(exc_type, exc, tb)
            return
        logging.getLogger("serial_assistant").critical(
            "未处理的异常", exc_info=(exc_type, exc, tb)
        )
        if QApplication.instance() is not None:
            try:
                QMessageBox.critical(
                    None,
                    "程序错误",
                    f"发生未预期的错误：\n{exc}\n\n详细信息已写入日志，请查看日志文件排查。",
                )
            except Exception as dialog_exc:  # noqa: BLE001 - 提示框失败不能影响日志与原始异常输出
                logging.getLogger("serial_assistant").debug(
                    "显示异常提示框失败：%s", dialog_exc
                )
        sys.__excepthook__(exc_type, exc, tb)

    sys.excepthook = hook


def _set_windows_app_id() -> None:
    """让 Windows 任务栏使用本应用的图标分组。"""

    if not sys.platform.startswith("win"):
        return
    try:
        import ctypes

        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(
            "SerialAssistant.Desktop"
        )
    except Exception as exc:  # noqa: BLE001 - 仅影响任务栏图标分组，失败无需打扰用户
        logging.getLogger("serial_assistant").debug(
            "设置 Windows AppUserModelID 失败：%s", exc
        )


def main(argv: list[str] | None = None) -> int:
    """应用主函数；返回进程退出码。"""

    parser = build_parser()
    args = parser.parse_args(argv)

    data_dir = (
        Path(args.config_dir).expanduser().resolve()
        if args.config_dir is not None
        else get_app_data_dir()
    )
    log_path = setup_logging(get_log_path(data_dir))
    logger.info("=" * 64)
    logger.info(
        "启动 %s v%s | Python %s | %s",
        APP_DISPLAY_NAME,
        __version__,
        platform.python_version(),
        platform.platform(),
    )
    logger.info("配置目录：%s", data_dir)
    logger.info(
        "日志文件：%s", log_path if log_path is not None else "不可用（写入日志失败）"
    )

    try:
        QGuiApplication.setHighDpiScaleFactorRoundingPolicy(
            Qt.HighDpiScaleFactorRoundingPolicy.PassThrough
        )
    except Exception as exc:  # noqa: BLE001 - 旧版本 Qt 可能没有该策略，忽略即可
        logging.getLogger("serial_assistant").debug("设置高 DPI 策略失败：%s", exc)

    _set_windows_app_id()
    app = QApplication([sys.argv[0] if sys.argv else APP_NAME])
    app.setApplicationName(APP_NAME)
    app.setApplicationDisplayName(APP_DISPLAY_NAME)
    app.setOrganizationName(APP_NAME)
    app.setApplicationVersion(__version__)

    apply_theme(app)
    icon = create_app_icon()
    app.setWindowIcon(icon)
    _install_excepthook()

    config_manager = ConfigManager(data_dir / "config.json")
    window = MainWindow(config_manager)
    window.show()

    exit_code = app.exec()
    logger.info("事件循环结束，退出码=%d", exit_code)
    return int(exit_code)


if __name__ == "__main__":
    raise SystemExit(main())
