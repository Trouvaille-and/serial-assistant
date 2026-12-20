"""无需串口硬件的工具函数演示。

运行方式（在项目根目录）::

    python examples/hex_utils_demo.py

演示内容：HEX 输入解析、发送数据编码、接收数据格式化以及常用记录预览。
"""

from __future__ import annotations

from datetime import datetime

from serial_assistant.utils import (
    HexFormatError,
    display_preview,
    encode_payload,
    format_received,
    parse_hex_text,
)


def main() -> None:
    print("== HEX 解析 ==")
    for text in ("AA 55 01", "aa5501", "0xAA, 0x55; 0x01"):
        data = parse_hex_text(text)
        print(f"{text!r:24} -> {data!r}")

    print("\n== 非法 HEX 校验 ==")
    for text in ("AA 5", "AA GG", "0x"):
        try:
            parse_hex_text(text)
        except HexFormatError as exc:
            print(f"{text!r:8} -> {exc}")

    print("\n== 发送编码 ==")
    print("ASCII + CRLF :", encode_payload("AT+GMR", "ASCII", "\r\n"))
    print("HEX          :", encode_payload("AA 55 0D 0A", "HEX", "\r\n"))

    print("\n== 接收显示 ==")
    moment = datetime(2026, 1, 2, 3, 4, 5, 678000)
    payload = "温度=25.6℃\r\n".encode()
    print("ASCII:", format_received(payload, "ASCII", True, moment))
    print("\nHEX  :", format_received(b"\xaa\x55\x0d\x0a", "HEX", True, moment))

    print("\n== 常用记录预览 ==")
    print(display_preview("AT+GMR\r\n", max_length=20))


if __name__ == "__main__":
    main()
