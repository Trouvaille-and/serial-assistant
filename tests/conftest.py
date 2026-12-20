"""pytest 公共夹具：无窗口 Qt 应用、事件循环等待、假串口设备。"""

from __future__ import annotations

import os
import sys
import threading
import time
from collections import deque
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

# 必须在导入 PySide6 之前设置，保证无显示设备的 CI / 服务器也能运行界面测试。
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from PySide6.QtWidgets import QApplication

from serial_assistant import serial_worker as serial_worker_module
from serial_assistant.main_window import apply_theme


@pytest.fixture(scope="session")
def qapp():
    """整个测试会话共用一个 offscreen QApplication。"""

    app = QApplication.instance() or QApplication([])
    apply_theme(app)
    yield app


@pytest.fixture
def wait_until(qapp):
    """轮询条件并驱动 Qt 事件循环，用于等待跨线程信号或定时器。"""

    def _wait(
        predicate: Callable[[], bool], timeout: float = 3.0, message: str = "条件"
    ) -> None:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            qapp.processEvents()
            if predicate():
                return
            time.sleep(0.01)
        qapp.processEvents()
        assert predicate(), f"等待超时：{message}"

    return _wait


class FakeSerialDevice:
    """可编程的假串口设备控制器。

    - ``read_chunks``：后台线程每次 read 依次取出的字节块；为空时短暂休眠并返回 b""。
    - ``read_error`` / ``read_error_after``：第 N+1 次 read 调用抛出异常。
    - ``write_error``：write 时抛出的异常；``write_return_override`` 可模拟部分写入。
    - ``open_error``：下一次构造串口句柄（打开串口）时抛出的异常。
    """

    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.instances: list[Any] = []
        self.read_chunks: deque[bytes] = deque()
        self.read_delay = 0.005
        self.read_error: BaseException | None = None
        self.read_error_after = 0
        self.write_error: BaseException | None = None
        self.write_return_override: int | None = None
        self.open_error: BaseException | None = None
        self.open_delay = 0.0  # 模拟蓝牙串口等打开较慢的设备
        self.writes: list[bytes] = []

    @property
    def last_instance(self) -> Any:
        assert self.instances, "假串口尚未被打开"
        return self.instances[-1]

    def make_serial_class(self):
        device = self

        class FakeSerialHandle:
            def __init__(self, **kwargs: Any) -> None:
                if device.open_delay > 0:
                    time.sleep(device.open_delay)
                if device.open_error is not None:
                    raise device.open_error
                self.kwargs = dict(kwargs)
                self.closed = False
                self.cancel_read_called = 0
                self.read_calls = 0
                with device.lock:
                    device.instances.append(self)

            @property
            def in_waiting(self) -> int:
                with device.lock:
                    return sum(len(chunk) for chunk in device.read_chunks)

            def read(self, size: int = 1) -> bytes:
                self.read_calls += 1
                call_number = self.read_calls
                with device.lock:
                    if (
                        device.read_error is not None
                        and call_number > device.read_error_after
                    ):
                        raise device.read_error
                    if device.read_chunks:
                        return bytes(device.read_chunks.popleft())
                    delay = device.read_delay
                time.sleep(delay)
                return b""

            def write(self, data: bytes) -> int:
                payload = bytes(data)
                with device.lock:
                    if device.write_error is not None:
                        raise device.write_error
                    device.writes.append(payload)
                    override = device.write_return_override
                return len(payload) if override is None else int(override)

            def cancel_read(self) -> None:
                self.cancel_read_called += 1

            def close(self) -> None:
                self.closed = True

        return FakeSerialHandle


@pytest.fixture
def fake_serial(monkeypatch):
    """用 FakeSerialDevice 替换 serial.Serial，测试过程不会触碰真实串口。"""

    device = FakeSerialDevice()
    monkeypatch.setattr(
        serial_worker_module.serial, "Serial", device.make_serial_class()
    )
    return device
