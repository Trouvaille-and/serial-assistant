"""本地配置与日志初始化。

配置文件使用 UTF-8 JSON，保存在当前用户的应用数据目录中：

- Windows: ``%APPDATA%\\SerialAssistant\\config.json``
- macOS:   ``~/Library/Application Support/SerialAssistant/config.json``
- Linux:   ``$XDG_CONFIG_HOME/SerialAssistant/config.json``
            （未设置 XDG_CONFIG_HOME 时为 ``~/.config/SerialAssistant/config.json``）

设置环境变量 ``SERIAL_ASSISTANT_HOME`` 可整体改写到指定目录。
"""

from __future__ import annotations

import copy
import json
import logging
import os
import re
import sys
from collections.abc import Mapping
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import Any

from . import APP_NAME
from .utils import (
    BAUD_RATES,
    DATA_BITS_OPTIONS,
    DISPLAY_MODES,
    FLOW_CONTROL_OPTIONS,
    LINE_ENDINGS,
    MAX_BAUD_RATE,
    MAX_LINES_DEFAULT,
    MAX_LINES_MAX,
    MAX_LINES_MIN,
    MAX_SNIPPET_LENGTH,
    MAX_SNIPPETS,
    MIN_BAUD_RATE,
    PARITY_OPTIONS,
    STOP_BITS_OPTIONS,
    TIMER_INTERVAL_DEFAULT,
    TIMER_INTERVAL_MAX,
    TIMER_INTERVAL_MIN,
)

logger = logging.getLogger(__name__)

_DEFAULT_BAUDRATE = 115200
_INT_RE = re.compile(r"^[+-]?\d+$")
LOG_MAX_BYTES = 1_000_000
LOG_BACKUP_COUNT = 3
_LOG_FORMAT = "%(asctime)s | %(levelname)-7s | %(name)s | %(message)s"


class _AppFileHandler(RotatingFileHandler):
    """带标记的滚动文件处理器，便于重复初始化时识别。"""

    _serial_assistant_file = True


def get_app_data_dir() -> Path:
    """返回配置与日志的基础目录。"""

    override = os.environ.get("SERIAL_ASSISTANT_HOME", "").strip()
    if override:
        return Path(override).expanduser().resolve()

    if sys.platform.startswith("win"):
        base = os.environ.get("APPDATA") or os.environ.get("LOCALAPPDATA")
        if not base:
            base = str(Path.home() / "AppData" / "Roaming")
    elif sys.platform == "darwin":
        base = str(Path.home() / "Library" / "Application Support")
    else:
        base = os.environ.get("XDG_CONFIG_HOME") or str(Path.home() / ".config")
        base = os.path.expanduser(base)

    return Path(base) / APP_NAME


def get_log_path(data_dir: Path | None = None) -> Path:
    """返回日志文件路径；默认与应用数据目录放在一起。"""

    base_dir = (
        Path(data_dir).expanduser() if data_dir is not None else get_app_data_dir()
    )
    return base_dir / "logs" / "serial-assistant.log"


def default_config() -> dict[str, Any]:
    """返回一份全新的默认配置。"""

    return {
        "serial": {
            "port": "",
            "baudrate": _DEFAULT_BAUDRATE,
            "data_bits": 8,
            "stop_bits": "1",
            "parity": "None",
            "flow_control": "None",
        },
        "receive": {
            "display_mode": "ASCII",
            "timestamp": True,
            "auto_scroll": True,
            "max_lines": MAX_LINES_DEFAULT,
        },
        "send": {
            "mode": "ASCII",
            "line_ending": "\r\n",
            "interval_ms": TIMER_INTERVAL_DEFAULT,
        },
        "snippets": [],
    }


def _coerce_int(value: Any, default: int) -> int:
    """把 JSON 中可能是数字或数字字符串的值转成 int，失败时返回默认值。"""

    if isinstance(value, bool):
        return default
    if isinstance(value, int):
        return value
    if isinstance(value, float) and value.is_integer():
        return int(value)
    if isinstance(value, str) and _INT_RE.fullmatch(value.strip()):
        return int(value.strip())
    return default


def _clamp(value: int, low: int, high: int) -> int:
    return max(low, min(high, value))


def _sanitize_snippets(raw_snippets: Any) -> list[dict[str, str]]:
    if not isinstance(raw_snippets, list):
        return []

    cleaned: list[dict[str, str]] = []
    for item in raw_snippets:
        if len(cleaned) >= MAX_SNIPPETS:
            break
        if not isinstance(item, dict):
            continue
        content = item.get("content")
        if not isinstance(content, str) or not content.strip():
            continue
        content = content[:MAX_SNIPPET_LENGTH]
        mode = item.get("mode") if item.get("mode") in DISPLAY_MODES else "ASCII"
        line_ending = (
            item.get("line_ending") if item.get("line_ending") in LINE_ENDINGS else ""
        )
        cleaned.append(
            {
                "content": content,
                "mode": mode,
                "line_ending": line_ending,
            }
        )
    return cleaned


def sanitize_config(raw: Any) -> dict[str, Any]:
    """把任意来源的配置对象整理为合法结构，缺失或非法字段回退默认值。"""

    config = default_config()
    if not isinstance(raw, Mapping):
        return config

    serial_raw = raw.get("serial")
    if isinstance(serial_raw, Mapping):
        port = serial_raw.get("port")
        if isinstance(port, str):
            config["serial"]["port"] = port.strip()[:256]

        baudrate = _coerce_int(serial_raw.get("baudrate"), _DEFAULT_BAUDRATE)
        if not MIN_BAUD_RATE <= baudrate <= MAX_BAUD_RATE:
            baudrate = _DEFAULT_BAUDRATE
        config["serial"]["baudrate"] = baudrate

        data_bits = serial_raw.get("data_bits")
        if (
            isinstance(data_bits, int)
            and not isinstance(data_bits, bool)
            and data_bits in DATA_BITS_OPTIONS
        ):
            config["serial"]["data_bits"] = data_bits

        stop_bits = serial_raw.get("stop_bits")
        if isinstance(stop_bits, int) and not isinstance(stop_bits, bool):
            stop_bits = str(stop_bits)
        if stop_bits in STOP_BITS_OPTIONS:
            config["serial"]["stop_bits"] = stop_bits

        if serial_raw.get("parity") in PARITY_OPTIONS:
            config["serial"]["parity"] = serial_raw["parity"]
        if serial_raw.get("flow_control") in FLOW_CONTROL_OPTIONS:
            config["serial"]["flow_control"] = serial_raw["flow_control"]

    receive_raw = raw.get("receive")
    if isinstance(receive_raw, Mapping):
        if receive_raw.get("display_mode") in DISPLAY_MODES:
            config["receive"]["display_mode"] = receive_raw["display_mode"]
        if isinstance(receive_raw.get("timestamp"), bool):
            config["receive"]["timestamp"] = receive_raw["timestamp"]
        if isinstance(receive_raw.get("auto_scroll"), bool):
            config["receive"]["auto_scroll"] = receive_raw["auto_scroll"]
        max_lines = _coerce_int(receive_raw.get("max_lines"), MAX_LINES_DEFAULT)
        config["receive"]["max_lines"] = _clamp(max_lines, MAX_LINES_MIN, MAX_LINES_MAX)

    send_raw = raw.get("send")
    if isinstance(send_raw, Mapping):
        if send_raw.get("mode") in DISPLAY_MODES:
            config["send"]["mode"] = send_raw["mode"]
        if send_raw.get("line_ending") in LINE_ENDINGS:
            config["send"]["line_ending"] = send_raw["line_ending"]
        interval = _coerce_int(send_raw.get("interval_ms"), TIMER_INTERVAL_DEFAULT)
        config["send"]["interval_ms"] = _clamp(
            interval, TIMER_INTERVAL_MIN, TIMER_INTERVAL_MAX
        )

    config["snippets"] = _sanitize_snippets(raw.get("snippets"))
    return config


class ConfigManager:
    """负责 ``config.json`` 的读取、校验与原子写入。"""

    def __init__(self, path: str | os.PathLike[str] | None = None) -> None:
        self.path = (
            Path(path).expanduser()
            if path is not None
            else get_app_data_dir() / "config.json"
        )
        self.data: dict[str, Any] = default_config()
        self.load_error: str | None = None

    def load(self) -> dict[str, Any]:
        """读取配置文件；文件缺失、损坏或格式错误时回退到默认配置。"""

        self.load_error = None
        if not self.path.exists():
            self.data = default_config()
            return copy.deepcopy(self.data)

        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, UnicodeError, json.JSONDecodeError) as exc:
            self.load_error = f"读取配置文件失败：{exc}"
            logger.warning("%s（%s），将使用默认配置", self.load_error, self.path)
            self.data = default_config()
            return copy.deepcopy(self.data)

        if not isinstance(raw, dict):
            self.load_error = "配置文件顶层不是 JSON 对象"
            logger.warning("%s（%s），将使用默认配置", self.load_error, self.path)
            self.data = default_config()
            return copy.deepcopy(self.data)

        self.data = sanitize_config(raw)
        return copy.deepcopy(self.data)

    def save(self, config: Mapping[str, Any] | None = None) -> dict[str, Any]:
        """校验并原子写入配置文件，返回实际写入的配置副本。

        写入过程使用同目录临时文件 + ``os.replace``，避免写到一半时留下
        损坏的 JSON。写入失败会抛出 ``OSError``，由调用方决定如何提示。
        """

        clean = sanitize_config(dict(config) if config is not None else self.data)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temp_path = self.path.with_name(f".{self.path.name}.{os.getpid()}.tmp")

        try:
            with temp_path.open("w", encoding="utf-8", newline="\n") as handle:
                json.dump(clean, handle, ensure_ascii=False, indent=2)
                handle.write("\n")
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temp_path, self.path)
        except Exception:
            try:
                temp_path.unlink(missing_ok=True)
            except OSError:
                pass
            raise

        self.data = clean
        return copy.deepcopy(clean)


def setup_logging(
    log_path: str | os.PathLike[str] | None = None, level: int = logging.INFO
) -> Path | None:
    """初始化滚动文件日志，返回实际日志路径；初始化失败时返回 ``None``。

    日志只写入本机文件，不向网络发送。单文件上限 1 MB，保留 3 个备份。
    """

    path = Path(log_path).expanduser() if log_path is not None else get_log_path()
    app_logger = logging.getLogger("serial_assistant")
    app_logger.setLevel(level)
    app_logger.propagate = False

    for handler in app_logger.handlers:
        if getattr(handler, "_serial_assistant_file", False):
            return Path(getattr(handler, "baseFilename", str(path)))

    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        handler = _AppFileHandler(
            path,
            maxBytes=LOG_MAX_BYTES,
            backupCount=LOG_BACKUP_COUNT,
            encoding="utf-8",
        )
    except OSError as exc:
        logger.warning("无法创建日志文件 %s：%s", path, exc)
        if not app_logger.handlers:
            app_logger.addHandler(logging.NullHandler())
        return None

    formatter = logging.Formatter(_LOG_FORMAT, datefmt="%Y-%m-%d %H:%M:%S")
    handler.setFormatter(formatter)
    app_logger.addHandler(handler)
    return path


__all__ = [
    "BAUD_RATES",
    "ConfigManager",
    "default_config",
    "get_app_data_dir",
    "get_log_path",
    "sanitize_config",
    "setup_logging",
]
