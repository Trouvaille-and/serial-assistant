"""与界面无关的工具函数。

本模块只依赖标准库和 pyserial 的端口枚举接口，不依赖 PySide6，
因此可以直接在无图形环境的单元测试中导入。
"""

from __future__ import annotations

import logging
import re
from collections import deque
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from datetime import datetime

from serial.tools import list_ports

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# 共享常量（配置校验与界面控件共用，避免魔法字符串散落各处）
# ---------------------------------------------------------------------------
BAUD_RATES: tuple[int, ...] = (
    9600,
    19200,
    38400,
    57600,
    115200,
    230400,
    460800,
    921600,
)
MIN_BAUD_RATE = 1
MAX_BAUD_RATE = 4_000_000

DATA_BITS_OPTIONS: tuple[int, ...] = (5, 6, 7, 8)
STOP_BITS_OPTIONS: tuple[str, ...] = ("1", "1.5", "2")
PARITY_OPTIONS: tuple[str, ...] = ("None", "Even", "Odd", "Mark", "Space")
FLOW_CONTROL_OPTIONS: tuple[str, ...] = ("None", "RTS/CTS", "XON/XOFF")

DISPLAY_MODES: tuple[str, ...] = ("ASCII", "HEX")
LINE_ENDINGS: tuple[str, ...] = ("", "\n", "\r\n")
LINE_ENDING_LABELS: dict[str, str] = {
    "": "无追加",
    "\n": "追加 \\n",
    "\r\n": "追加 \\r\\n",
}
PARITY_LETTERS: dict[str, str] = {
    "None": "N",
    "Even": "E",
    "Odd": "O",
    "Mark": "M",
    "Space": "S",
}
FLOW_CONTROL_LABELS: dict[str, str] = {
    "None": "无流控",
    "RTS/CTS": "RTS/CTS",
    "XON/XOFF": "XON/XOFF",
}

MAX_LINES_MIN = 100
MAX_LINES_MAX = 50_000
MAX_LINES_DEFAULT = 2_000
TIMER_INTERVAL_MIN = 10
TIMER_INTERVAL_MAX = 3_600_000
TIMER_INTERVAL_DEFAULT = 1_000
MAX_SNIPPETS = 50
MAX_SNIPPET_LENGTH = 8_192

# 接收区用于切换显示模式的历史缓存上限，防止长时间运行占用过多内存。
RX_HISTORY_MAX_CHUNKS = 4_000
RX_HISTORY_MAX_BYTES = 4 * 1024 * 1024


class HexFormatError(ValueError):
    """用户输入的 HEX 字符串格式不正确。"""


# ---------------------------------------------------------------------------
# 串口枚举
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class PortInfo:
    """一个系统串口的最小描述。"""

    device: str
    description: str = ""
    hwid: str = ""


def _natural_key(text: str) -> tuple[tuple[int, object], ...]:
    """让 COM2 排在 COM10 前面。"""

    parts = re.split(r"(\d+)", text.casefold())
    return tuple((1, int(part)) if part.isdigit() else (0, part) for part in parts)


def port_key(device: str) -> str:
    """用于比较端口名；Windows 的 COM3 / com3 应视为同一个端口。"""

    return device.strip().casefold()


def port_in_list(device: str, ports: Iterable[PortInfo]) -> bool:
    """判断指定端口是否仍在当前枚举结果中。"""

    target = port_key(device)
    return any(port_key(item.device) == target for item in ports)


def list_available_ports() -> list[PortInfo]:
    """枚举当前系统可见串口。

    枚举失败（例如底层驱动异常）时只记录日志并返回空列表，不让界面崩溃。
    """

    try:
        raw_ports = list(list_ports.comports())
    except Exception:  # pragma: no cover - 依赖具体系统驱动，难以稳定模拟
        logger.exception("枚举串口失败")
        return []

    result = [
        PortInfo(
            device=str(port.device),
            description=str(getattr(port, "description", "") or ""),
            hwid=str(getattr(port, "hwid", "") or ""),
        )
        for port in raw_ports
        if getattr(port, "device", None)
    ]
    result.sort(key=lambda item: _natural_key(item.device))
    return result


def format_port_label(port: PortInfo) -> str:
    """生成下拉框里的端口标签，例如 ``COM3 · USB-SERIAL CH340``。"""

    device = port.device.strip()
    description = port.description.strip()
    # Windows 的描述常以 " (COM3)" 结尾，和前面的端口名重复，去掉更清爽。
    suffix = f" ({device})"
    if description.endswith(suffix):
        description = description[: -len(suffix)].strip()
    if description and description.casefold() not in {device.casefold(), "n/a", "none"}:
        return f"{device} · {description}"
    return device


# ---------------------------------------------------------------------------
# HEX / 文本编码
# ---------------------------------------------------------------------------
_HEX_SEPARATOR_RE = re.compile(r"[\s,;]+")
_HEX_TOKEN_RE = re.compile(r"^[0-9A-Fa-f]+$")
_HEX_DIGITS = frozenset("0123456789abcdefABCDEF")


def parse_hex_text(text: str) -> bytes:
    """把用户输入的十六进制文本解析为字节串。

    支持的写法：
      - ``AA 55 01`` / ``AA,55,01`` / 多行
      - ``AA5501``（连续写法）
      - ``0xAA 0x55 0x01``

    每个分隔后的片段必须包含偶数个十六进制数字。格式不合法时抛出
    :class:`HexFormatError`，错误信息可直接展示给用户。
    """

    stripped = text.strip()
    if not stripped:
        raise HexFormatError("HEX 内容不能为空。")

    result = bytearray()
    for raw_token in _HEX_SEPARATOR_RE.split(stripped):
        if not raw_token:
            continue

        token = raw_token
        if token[:2].lower() == "0x":
            token = token[2:]
            if not token:
                raise HexFormatError("HEX 格式错误：“0x” 后缺少十六进制数字。")

        if not _HEX_TOKEN_RE.fullmatch(token):
            bad_char = next((ch for ch in token if ch not in _HEX_DIGITS), token[0])
            raise HexFormatError(
                f"HEX 格式错误：“{raw_token}” 含非十六进制字符 “{bad_char}”，"
                "仅允许 0-9、A-F 和 0x 前缀。"
            )
        if len(token) % 2 != 0:
            raise HexFormatError(
                f"HEX 格式错误：“{raw_token}” 的位数为奇数，每个字节需要两位十六进制数字。"
            )
        result.extend(bytes.fromhex(token))

    if not result:
        raise HexFormatError("HEX 内容不能为空。")
    return bytes(result)


def encode_payload(text: str, mode: str, line_ending: str = "") -> bytes:
    """根据发送模式和换行配置生成最终字节串。

    - ASCII 模式：按 UTF-8 编码文本，再追加 ``line_ending``。
    - HEX 模式：直接把十六进制文本解析为原始字节，不追加换行。
    """

    if mode not in DISPLAY_MODES:
        raise ValueError(f"不支持的发送模式：{mode!r}")
    if line_ending not in LINE_ENDINGS:
        raise ValueError(f"不支持的换行符：{line_ending!r}")
    if mode == "HEX":
        return parse_hex_text(text)
    return (text + line_ending).encode("utf-8")


# ---------------------------------------------------------------------------
# 接收显示格式化
# ---------------------------------------------------------------------------
def format_timestamp(moment: datetime | None = None) -> str:
    """返回 ``HH:MM:SS.mmm`` 格式的时间戳。"""

    value = moment or datetime.now()
    return value.strftime("%H:%M:%S.") + f"{value.microsecond // 1000:03d}"


def format_received(
    data: bytes,
    mode: str = "ASCII",
    show_timestamp: bool = False,
    timestamp: datetime | None = None,
) -> str:
    """把一次接收到的字节格式化为接收区中的一个文本块。

    ASCII 模式按 UTF-8 解码，无法解码的字节替换为 ````；CRLF/CR 统一成 LF，
    并去掉块末尾的换行，避免 ``appendPlainText`` 产生多余空行。二进制协议
    应切换到 HEX 显示。
    """

    if mode not in DISPLAY_MODES:
        raise ValueError(f"不支持的显示模式：{mode!r}")

    prefix = f"[{format_timestamp(timestamp)}] " if show_timestamp else ""
    if mode == "HEX":
        body = data.hex(" ").upper()
    else:
        body = data.decode("utf-8", errors="replace")
        body = body.replace("\r\n", "\n").replace("\r", "\n")
        body = body.replace("\x00", "␀").rstrip("\n")

    return f"{prefix}{body}" if body else prefix.rstrip()


@dataclass(frozen=True)
class RxRecord:
    """缓存的一条接收记录。"""

    timestamp: datetime
    data: bytes


class RxBuffer:
    """带条数与字节数上限的接收历史缓存。

    只在内存中保留最近的数据；超出限制时丢弃最旧的记录。
    """

    def __init__(
        self,
        max_chunks: int = RX_HISTORY_MAX_CHUNKS,
        max_bytes: int = RX_HISTORY_MAX_BYTES,
    ) -> None:
        if max_chunks <= 0 or max_bytes <= 0:
            raise ValueError("缓存上限必须为正整数")
        self.max_chunks = max_chunks
        self.max_bytes = max_bytes
        self._records: deque[RxRecord] = deque()
        self._total_bytes = 0

    def __len__(self) -> int:
        return len(self._records)

    def __iter__(self) -> Iterator[RxRecord]:
        return iter(self._records)

    @property
    def total_bytes(self) -> int:
        return self._total_bytes

    def append(self, timestamp: datetime, data: bytes) -> None:
        if not data:
            return

        data = bytes(data)
        if len(data) > self.max_bytes:
            # 单条记录本身超过总上限时只保留尾部，保证内存上限成立。
            self._records.clear()
            self._total_bytes = 0
            data = data[-self.max_bytes :]

        self._records.append(RxRecord(timestamp=timestamp, data=data))
        self._total_bytes += len(data)

        while (
            len(self._records) > self.max_chunks or self._total_bytes > self.max_bytes
        ):
            dropped = self._records.popleft()
            self._total_bytes -= len(dropped.data)

    def clear(self) -> None:
        self._records.clear()
        self._total_bytes = 0


# ---------------------------------------------------------------------------
# 展示辅助
# ---------------------------------------------------------------------------
def format_byte_count(value: int) -> str:
    """统计区使用的精确字节数格式。"""

    return f"{int(value):,} B"


def line_ending_label(line_ending: str) -> str:
    """换行符的简短展示名（用于常用记录列表）。"""

    return {"": "无换行", "\n": "\\n", "\r\n": "\\r\\n"}.get(line_ending, line_ending)


def display_preview(content: str, max_length: int = 34) -> str:
    """把发送记录压成单行预览，换行显示为 ⏎。"""

    if max_length < 1:
        raise ValueError("max_length 必须大于 0")
    if not content.strip():
        return "（空白内容）"
    normalized = content.replace("\r\n", "\n").replace("\r", "\n")
    normalized = normalized.replace("\t", " ").replace("\n", " ⏎ ")
    if len(normalized) > max_length:
        return normalized[: max_length - 1] + "…"
    return normalized


def format_serial_summary(settings: object) -> str:
    """生成串口参数摘要，例如 ``115200 bps · 8N1 · 无流控``。

    使用鸭子类型读取属性，避免工具模块反向依赖串口线程模块。
    """

    parity = PARITY_LETTERS.get(getattr(settings, "parity", ""), "?")
    flow = FLOW_CONTROL_LABELS.get(
        getattr(settings, "flow_control", ""),
        str(getattr(settings, "flow_control", "")),
    )
    return (
        f"{getattr(settings, 'baudrate', '?')} bps · "
        f"{getattr(settings, 'data_bits', '?')}{parity}{getattr(settings, 'stop_bits', '?')} · "
        f"{flow}"
    )
