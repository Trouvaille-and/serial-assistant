"""utils 模块单元测试：不依赖硬件与图形界面。"""

from __future__ import annotations

from datetime import datetime
from types import SimpleNamespace

import pytest

from serial_assistant import utils
from serial_assistant.utils import (
    HexFormatError,
    PortInfo,
    RxBuffer,
    display_preview,
    encode_payload,
    format_byte_count,
    format_port_label,
    format_received,
    format_serial_summary,
    format_timestamp,
    line_ending_label,
    list_available_ports,
    parse_hex_text,
    port_in_list,
    port_key,
)


# ---------------------------------------------------------------------------
# HEX 解析与发送编码
# ---------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("AA 55 01", b"\xaa\x55\x01"),
        ("aa5501", b"\xaa\x55\x01"),
        ("AA,55;01", b"\xaa\x55\x01"),
        ("0xAA 0x55 0X01", b"\xaa\x55\x01"),
        ("  AA 55\n01\t02  ", b"\xaa\x55\x01\x02"),
        ("0x0a", b"\x0a"),
        ("00 FF", b"\x00\xff"),
    ],
)
def test_parse_hex_text_accepts_common_formats(text, expected):
    assert parse_hex_text(text) == expected


@pytest.mark.parametrize(
    ("text", "fragment"),
    [
        ("", "不能为空"),
        ("   \n\t", "不能为空"),
        (",,,", "不能为空"),
        ("A 55", "奇数"),
        ("AA 5", "奇数"),
        ("GG", "非十六进制字符"),
        ("AA ZZ", "非十六进制字符"),
        ("0x", "缺少十六进制数字"),
        ("0xAA0x55", "非十六进制字符"),
        ("AA 55,", None),  # 末尾多余分隔符是允许的
    ],
)
def test_parse_hex_text_validation(text, fragment):
    if fragment is None:
        assert parse_hex_text(text) == b"\xaa\x55"
        return
    with pytest.raises(HexFormatError, match=fragment):
        parse_hex_text(text)


def test_encode_payload_ascii_appends_line_endings():
    assert encode_payload("AT", "ASCII", "") == b"AT"
    assert encode_payload("AT", "ASCII", "\n") == b"AT\n"
    assert encode_payload("AT", "ASCII", "\r\n") == b"AT\r\n"
    assert encode_payload("你好", "ASCII", "\r\n") == "你好\r\n".encode()


def test_encode_payload_hex_is_raw_bytes_and_ignores_line_ending():
    assert encode_payload("AA 55", "HEX", "") == b"\xaa\x55"
    assert encode_payload("AA 55", "HEX", "\r\n") == b"\xaa\x55"
    with pytest.raises(HexFormatError):
        encode_payload("A", "HEX")


def test_encode_payload_rejects_invalid_mode_or_line_ending():
    with pytest.raises(ValueError, match="发送模式"):
        encode_payload("AT", "BINARY")
    with pytest.raises(ValueError, match="换行符"):
        encode_payload("AT", "ASCII", "\r")


# ---------------------------------------------------------------------------
# 接收显示格式化
# ---------------------------------------------------------------------------
FIXED_TIME = datetime(2026, 1, 2, 3, 4, 5, 123000)


def test_format_timestamp_milliseconds():
    assert format_timestamp(FIXED_TIME) == "03:04:05.123"
    assert len(format_timestamp()) == 12


def test_format_received_ascii_with_and_without_timestamp():
    assert format_received(b"hello", "ASCII", False, FIXED_TIME) == "hello"
    assert (
        format_received(b"hello", "ASCII", True, FIXED_TIME) == "[03:04:05.123] hello"
    )


def test_format_received_ascii_normalizes_newlines_and_strips_trailing_newline():
    data = b"line1\r\nline2\rline3\n"
    assert format_received(data, "ASCII", False) == "line1\nline2\nline3"


def test_format_received_ascii_handles_invalid_utf8_nul_and_blank_line():
    assert format_received(b"\xff", "ASCII", False) == "\ufffd"
    assert format_received(b"A\x00B", "ASCII", False) == "A␀B"
    assert format_received(b"\r\n", "ASCII", False) == ""
    assert format_received(b"\n", "ASCII", True, FIXED_TIME) == "[03:04:05.123]"


def test_format_received_hex_uses_uppercase_space_separated_bytes():
    assert format_received(b"\xaa\x55\x01", "HEX", False) == "AA 55 01"
    assert format_received(b"\x0a", "HEX", True, FIXED_TIME) == "[03:04:05.123] 0A"


def test_format_received_rejects_unknown_mode():
    with pytest.raises(ValueError, match="显示模式"):
        format_received(b"x", "UNKNOWN")


# ---------------------------------------------------------------------------
# 接收缓存上限
# ---------------------------------------------------------------------------
def test_rx_buffer_drops_oldest_when_chunk_limit_exceeded():
    buffer = RxBuffer(max_chunks=3, max_bytes=1024)
    for index in range(5):
        buffer.append(FIXED_TIME, bytes([index]))

    assert [record.data for record in buffer] == [b"\x02", b"\x03", b"\x04"]
    assert buffer.total_bytes == 3
    assert len(buffer) == 3


def test_rx_buffer_drops_oldest_when_byte_limit_exceeded():
    buffer = RxBuffer(max_chunks=100, max_bytes=7)
    buffer.append(FIXED_TIME, b"abc")
    buffer.append(FIXED_TIME, b"defg")
    buffer.append(FIXED_TIME, b"hi")

    # 总共 3+4+2=9 字节，需丢弃最早的 3 字节记录，剩 defg + hi = 6 字节。
    assert [record.data for record in buffer] == [b"defg", b"hi"]
    assert buffer.total_bytes == 6


def test_rx_buffer_oversized_chunk_keeps_only_tail():
    buffer = RxBuffer(max_chunks=10, max_bytes=5)
    buffer.append(FIXED_TIME, b"123456789")
    assert [record.data for record in buffer] == [b"56789"]
    assert buffer.total_bytes == 5


def test_rx_buffer_clear_and_empty_append_and_invalid_limits():
    buffer = RxBuffer(max_chunks=2, max_bytes=4)
    buffer.append(FIXED_TIME, b"")
    assert len(buffer) == 0
    buffer.append(FIXED_TIME, b"abcd")
    buffer.clear()
    assert len(buffer) == 0
    assert buffer.total_bytes == 0
    with pytest.raises(ValueError):
        RxBuffer(max_chunks=0, max_bytes=10)
    with pytest.raises(ValueError):
        RxBuffer(max_chunks=10, max_bytes=0)


# ---------------------------------------------------------------------------
# 展示辅助
# ---------------------------------------------------------------------------
def test_format_byte_count_is_exact_with_thousands_separator():
    assert format_byte_count(0) == "0 B"
    assert format_byte_count(999) == "999 B"
    assert format_byte_count(1_024) == "1,024 B"
    assert format_byte_count(1_234_567) == "1,234,567 B"


def test_display_preview_escapes_newlines_and_truncates():
    assert display_preview("AT+GMR\r\nOK") == "AT+GMR ⏎ OK"
    assert display_preview("A\tB") == "A B"
    assert display_preview("1234567890", max_length=5) == "1234…"
    assert display_preview("  \n\t") == "（空白内容）"
    with pytest.raises(ValueError):
        display_preview("x", max_length=0)


def test_line_ending_label():
    assert line_ending_label("") == "无换行"
    assert line_ending_label("\n") == "\\n"
    assert line_ending_label("\r\n") == "\\r\\n"


def test_format_serial_summary():
    settings = SimpleNamespace(
        baudrate=115200, data_bits=8, stop_bits="1", parity="None", flow_control="None"
    )
    assert format_serial_summary(settings) == "115200 bps · 8N1 · 无流控"

    settings2 = SimpleNamespace(
        baudrate=9600, data_bits=7, stop_bits="2", parity="Even", flow_control="RTS/CTS"
    )
    assert format_serial_summary(settings2) == "9600 bps · 7E2 · RTS/CTS"


# ---------------------------------------------------------------------------
# 串口枚举与标签（通过 monkeypatch 模拟，不触碰真实设备）
# ---------------------------------------------------------------------------
class DummyPort:
    def __init__(self, device, description="", hwid=""):
        self.device = device
        self.description = description
        self.hwid = hwid


def test_list_available_ports_sorts_naturally_and_survives_errors(monkeypatch):
    raw_ports = [
        DummyPort("COM10", "USB Serial (COM10)", "USB\\VID_1"),
        DummyPort("COM2", "n/a", ""),
        DummyPort("COM1", "通信端口 (COM1)", "ACPI\\PNP0501"),
    ]
    monkeypatch.setattr(utils.list_ports, "comports", lambda: raw_ports)

    ports = list_available_ports()
    assert [port.device for port in ports] == ["COM1", "COM2", "COM10"]
    assert ports[0] == PortInfo("COM1", "通信端口 (COM1)", "ACPI\\PNP0501")

    def broken_comports():
        raise OSError("enumeration failed")

    monkeypatch.setattr(utils.list_ports, "comports", broken_comports)
    assert list_available_ports() == []


def test_format_port_label_strips_duplicate_device_suffix():
    assert format_port_label(PortInfo("COM3", "USB-SERIAL CH340 (COM3)", "")) == (
        "COM3 · USB-SERIAL CH340"
    )
    assert format_port_label(PortInfo("COM4", "n/a", "")) == "COM4"
    assert format_port_label(PortInfo("/dev/ttyUSB0", "USB Serial", "")) == (
        "/dev/ttyUSB0 · USB Serial"
    )
    assert format_port_label(PortInfo("COM9", "COM9", "")) == "COM9"


def test_port_key_and_port_in_list_are_case_insensitive():
    assert port_key(" COM3 ") == "com3"
    ports = [PortInfo("COM3"), PortInfo("COM4")]
    assert port_in_list("com3", ports) is True
    assert port_in_list("COM5", ports) is False
