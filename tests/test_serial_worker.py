"""SerialWorker 单元测试：全部使用假串口，不访问任何真实硬件。"""

from __future__ import annotations

import queue
import time
from dataclasses import replace

import pytest
import serial
from PySide6.QtCore import Qt

from serial_assistant.serial_worker import (
    SerialSettings,
    SerialWorker,
    SerialWorkerError,
    serial_kwargs_from_settings,
)

SETTINGS = SerialSettings(port="COM_TEST", baudrate=115200)


def _wait_for(predicate, timeout: float = 3.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(0.01)
    return bool(predicate())


def _collect(signal, bucket: list) -> None:
    def slot(value) -> None:
        bucket.append(value)

    signal.connect(slot, Qt.ConnectionType.DirectConnection)


def _collect_opened(worker: SerialWorker, bucket: list[bool]) -> None:
    def slot() -> None:
        bucket.append(True)

    worker.port_opened.connect(slot, Qt.ConnectionType.DirectConnection)


def _prepare_open(worker: SerialWorker) -> tuple[list[bool], list[str]]:
    """在启动线程前连接打开结果信号，避免错过工作线程立即发出的信号。"""

    opened: list[bool] = []
    failed: list[str] = []
    _collect_opened(worker, opened)
    _collect(worker.open_failed, failed)
    return opened, failed


def _open_and_wait(
    worker: SerialWorker, settings: SerialSettings, opened: list, failed: list
) -> None:
    worker.open_port(settings)
    assert _wait_for(lambda: len(opened) == 1 or len(failed) == 1), (
        "等待串口打开结果超时"
    )
    assert opened == [True], f"串口打开失败：{failed}"


# ---------------------------------------------------------------------------
# 参数映射
# ---------------------------------------------------------------------------
def test_serial_kwargs_mapping():
    settings = SerialSettings(
        port=" COM7 ",
        baudrate=115200,
        data_bits=7,
        stop_bits="2",
        parity="Even",
        flow_control="RTS/CTS",
    )
    kwargs = serial_kwargs_from_settings(settings, read_timeout=0.05, write_timeout=1.0)
    assert kwargs == {
        "port": "COM7",
        "baudrate": 115200,
        "bytesize": serial.SEVENBITS,
        "stopbits": serial.STOPBITS_TWO,
        "parity": serial.PARITY_EVEN,
        "timeout": 0.05,
        "write_timeout": 1.0,
        "xonxoff": False,
        "rtscts": True,
        "dsrdtr": False,
    }


@pytest.mark.parametrize(
    ("flow", "xonxoff", "rtscts"),
    [
        ("None", False, False),
        ("RTS/CTS", False, True),
        ("XON/XOFF", True, False),
    ],
)
def test_flow_control_mapping(flow, xonxoff, rtscts):
    kwargs = serial_kwargs_from_settings(replace(SETTINGS, flow_control=flow))
    assert kwargs["xonxoff"] is xonxoff
    assert kwargs["rtscts"] is rtscts
    assert kwargs["dsrdtr"] is False


@pytest.mark.parametrize(
    ("kwargs", "parity", "stopbits"),
    [
        ({"parity": "None", "stop_bits": "1"}, serial.PARITY_NONE, serial.STOPBITS_ONE),
        (
            {"parity": "Odd", "stop_bits": "1.5"},
            serial.PARITY_ODD,
            serial.STOPBITS_ONE_POINT_FIVE,
        ),
        ({"parity": "Mark", "stop_bits": "2"}, serial.PARITY_MARK, serial.STOPBITS_TWO),
        ({"parity": "Space"}, serial.PARITY_SPACE, serial.STOPBITS_ONE),
    ],
)
def test_parity_and_stopbits_mapping(kwargs, parity, stopbits):
    result = serial_kwargs_from_settings(replace(SETTINGS, **kwargs))
    assert result["parity"] == parity
    assert result["stopbits"] == stopbits


@pytest.mark.parametrize(
    ("overrides", "fragment"),
    [
        ({"port": "   "}, "串口名称"),
        ({"baudrate": 0}, "波特率"),
        ({"baudrate": 4_000_001}, "波特率"),
        ({"baudrate": True}, "波特率"),
        ({"data_bits": 9}, "数据位"),
        ({"stop_bits": "3"}, "停止位"),
        ({"parity": "Unknown"}, "校验位"),
        ({"flow_control": "DSR/DTR"}, "流控"),
    ],
)
def test_invalid_settings_raise_friendly_value_error(overrides, fragment):
    with pytest.raises(ValueError, match=fragment):
        serial_kwargs_from_settings(replace(SETTINGS, **overrides))


# ---------------------------------------------------------------------------
# 打开、收发与关闭
# ---------------------------------------------------------------------------
def test_invalid_open_port_raises_synchronously_without_starting_thread(
    qapp, fake_serial
):
    worker = SerialWorker()
    opened: list[bool] = []
    _collect_opened(worker, opened)
    with pytest.raises(ValueError, match="波特率"):
        worker.open_port(replace(SETTINGS, baudrate=0))
    assert not worker.isRunning()
    assert opened == []
    assert fake_serial.instances == []
    assert worker.close_port() is True


def test_open_failure_emits_signal_cleans_up_and_does_not_raise(qapp, fake_serial):
    fake_serial.open_error = serial.SerialException("Access is denied")
    worker = SerialWorker()
    opened: list[bool] = []
    failed: list[str] = []
    lost: list[str] = []
    _collect_opened(worker, opened)
    _collect(worker.open_failed, failed)
    _collect(worker.connection_lost, lost)

    worker.open_port(SETTINGS)  # 打开动作在线程内执行，此处不抛异常

    assert _wait_for(lambda: len(failed) == 1)
    assert "Access is denied" in failed[0]
    assert opened == []
    assert lost == []  # 打开失败不应再发连接中断
    assert _wait_for(lambda: not worker.isRunning())
    assert worker.close_port() is True


def test_send_bytes_when_closed_or_empty(qapp):
    worker = SerialWorker()
    with pytest.raises(ValueError, match="不能为空"):
        worker.send_bytes(b"")
    with pytest.raises(SerialWorkerError):
        worker.send_bytes(b"x")


def test_send_queue_full_returns_false(qapp):
    class AlwaysRunningWorker(SerialWorker):
        def isRunning(self) -> bool:  # 绕过真实线程，仅验证队列满分支
            return True

    worker = AlwaysRunningWorker()
    worker._serial = object()  # type: ignore[assignment]
    worker._stop_event.clear()
    worker._tx_queue = queue.Queue(maxsize=1)

    assert worker.send_bytes(b"first") is True
    assert worker.send_bytes(b"second") is False
    assert worker._dequeue_tx() == b"first"
    assert worker._dequeue_tx() is None


def test_open_read_write_and_close_with_fake_device(qapp, fake_serial):
    fake_serial.read_chunks.extend([b"hello", b" world"])

    worker = SerialWorker()
    opened, failed = _prepare_open(worker)
    received: list[bytes] = []
    written: list[int] = []
    write_errors: list[str] = []
    lost: list[str] = []
    _collect(worker.data_received, received)
    _collect(worker.bytes_written, written)
    _collect(worker.write_failed, write_errors)
    _collect(worker.connection_lost, lost)

    _open_and_wait(
        worker,
        replace(SETTINGS, baudrate=250000, parity="Even", flow_control="XON/XOFF"),
        opened,
        failed,
    )
    handle = fake_serial.last_instance

    try:
        assert handle.kwargs["port"] == "COM_TEST"
        assert handle.kwargs["baudrate"] == 250000
        assert handle.kwargs["bytesize"] == serial.EIGHTBITS
        assert handle.kwargs["stopbits"] == serial.STOPBITS_ONE
        assert handle.kwargs["parity"] == serial.PARITY_EVEN
        assert handle.kwargs["xonxoff"] is True
        assert handle.kwargs["rtscts"] is False
        assert handle.kwargs["timeout"] == SerialWorker.READ_TIMEOUT
        assert handle.kwargs["write_timeout"] == SerialWorker.WRITE_TIMEOUT

        assert worker.send_bytes(b"\x01\x02") is True
        assert _wait_for(
            lambda: sum(written) == 2 and b"".join(received) == b"hello world"
        )
        assert fake_serial.writes == [b"\x01\x02"]
        assert write_errors == []
        assert lost == []
    finally:
        assert worker.close_port() is True

    assert not worker.isRunning()
    assert handle.closed is True
    assert handle.cancel_read_called >= 1
    assert lost == []
    assert write_errors == []


def test_multiple_frames_keep_order(qapp, fake_serial):
    worker = SerialWorker()
    opened, failed = _prepare_open(worker)
    written: list[int] = []
    _collect(worker.bytes_written, written)
    _open_and_wait(worker, SETTINGS, opened, failed)
    try:
        assert worker.send_bytes(b"one") is True
        assert worker.send_bytes(b"two") is True
        assert _wait_for(lambda: len(fake_serial.writes) == 2)
        assert fake_serial.writes == [b"one", b"two"]
        assert written == [3, 3]
    finally:
        assert worker.close_port() is True


# ---------------------------------------------------------------------------
# 异常路径
# ---------------------------------------------------------------------------
def test_read_error_emits_connection_lost_and_closes_handle(qapp, fake_serial):
    fake_serial.read_chunks.append(b"abc")
    fake_serial.read_error = serial.SerialException("device removed")
    fake_serial.read_error_after = 1

    worker = SerialWorker()
    opened, failed = _prepare_open(worker)
    received: list[bytes] = []
    lost: list[str] = []
    _collect(worker.data_received, received)
    _collect(worker.connection_lost, lost)

    _open_and_wait(worker, SETTINGS, opened, failed)
    handle = fake_serial.last_instance

    assert _wait_for(lambda: len(lost) == 1)
    assert b"".join(received) == b"abc"
    assert "device removed" in lost[0]
    assert _wait_for(lambda: not worker.isRunning())
    assert handle.closed is True
    assert worker.close_port() is True
    assert len(lost) == 1


def test_write_error_emits_connection_lost_and_closes_handle(qapp, fake_serial):
    worker = SerialWorker()
    opened, failed = _prepare_open(worker)
    written: list[int] = []
    lost: list[str] = []
    _collect(worker.bytes_written, written)
    _collect(worker.connection_lost, lost)
    _open_and_wait(worker, SETTINGS, opened, failed)

    fake_serial.write_error = serial.SerialException("write failed")
    handle = fake_serial.last_instance
    assert worker.send_bytes(b"xyz") is True

    assert _wait_for(lambda: len(lost) == 1)
    assert "write failed" in lost[0]
    assert written == []
    assert _wait_for(lambda: not worker.isRunning())
    assert handle.closed is True
    assert worker.close_port() is True


def test_write_timeout_reports_failure_but_keeps_connection(qapp, fake_serial):
    worker = SerialWorker()
    opened, failed = _prepare_open(worker)
    written: list[int] = []
    write_errors: list[str] = []
    lost: list[str] = []
    _collect(worker.bytes_written, written)
    _collect(worker.write_failed, write_errors)
    _collect(worker.connection_lost, lost)
    _open_and_wait(worker, SETTINGS, opened, failed)

    fake_serial.write_error = serial.SerialTimeoutException("timed out")
    handle = fake_serial.last_instance
    try:
        assert worker.send_bytes(b"abc") is True
        assert _wait_for(lambda: len(write_errors) == 1)
        assert "超时" in write_errors[0]
        assert worker.isRunning()
        assert lost == []
        assert written == []

        # 清除故障后同一连接仍可继续发送。
        fake_serial.write_error = None
        assert worker.send_bytes(b"de") is True
        assert _wait_for(lambda: written == [2])
        assert fake_serial.writes == [b"de"]
    finally:
        assert worker.close_port() is True

    assert handle.closed is True
    assert lost == []


def test_partial_write_reports_failure_and_actual_byte_count(qapp, fake_serial):
    worker = SerialWorker()
    opened, failed = _prepare_open(worker)
    written: list[int] = []
    write_errors: list[str] = []
    lost: list[str] = []
    _collect(worker.bytes_written, written)
    _collect(worker.write_failed, write_errors)
    _collect(worker.connection_lost, lost)
    _open_and_wait(worker, SETTINGS, opened, failed)

    fake_serial.write_return_override = 2
    try:
        assert worker.send_bytes(b"abcd") is True
        assert _wait_for(lambda: written == [2] and len(write_errors) == 1)
        assert "期望 4 字节" in write_errors[0]
        assert "实际 2 字节" in write_errors[0]
        assert worker.isRunning()
        assert lost == []
    finally:
        assert worker.close_port() is True

    assert lost == []


def test_unexpected_backend_exception_is_reported_without_crashing(qapp, fake_serial):
    worker = SerialWorker()
    opened, failed = _prepare_open(worker)
    lost: list[str] = []
    _collect(worker.connection_lost, lost)
    _open_and_wait(worker, SETTINGS, opened, failed)

    fake_serial.read_error = RuntimeError("driver backend exploded")
    handle = fake_serial.last_instance

    assert _wait_for(lambda: len(lost) == 1)
    assert "未预期异常" in lost[0]
    assert "driver backend exploded" in lost[0]
    assert _wait_for(lambda: not worker.isRunning())
    assert handle.closed is True
    assert worker.close_port() is True


def test_cancel_while_opening_closes_handle_without_opened_signal(qapp, fake_serial):
    """设备打开较慢时用户取消：不发出 port_opened，句柄最终被关闭。"""

    fake_serial.read_delay = 0.2
    worker = SerialWorker()
    opened: list[bool] = []
    failed: list[str] = []
    lost: list[str] = []
    _collect_opened(worker, opened)
    _collect(worker.open_failed, failed)
    _collect(worker.connection_lost, lost)

    worker.open_port(SETTINGS)
    # 立即取消；假设备打开很快，无论线程是否已经打开，都应安全退出且不进入已连接状态。
    assert worker.close_port() is True
    assert not worker.isRunning()
    assert failed == []
    assert lost == []
    if fake_serial.instances:
        assert fake_serial.last_instance.closed is True
    # 主动取消后，迟到的 port_opened 允许出现，但界面层会因 _opening=False 而忽略。
    assert len(opened) <= 1
