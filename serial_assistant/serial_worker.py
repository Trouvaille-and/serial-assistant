"""串口 I/O 线程。

所有阻塞式串口操作（打开、读取、写入、关闭）都放在 :class:`SerialWorker`
所在的线程中执行，界面线程只通过队列提交待发送数据，并通过 Qt 信号接收
结果，从而避免串口阻塞导致界面卡死。
"""

from __future__ import annotations

import logging
import queue
import threading
from dataclasses import dataclass

import serial
from PySide6.QtCore import QObject, QThread, Signal

from .utils import (
    DATA_BITS_OPTIONS,
    FLOW_CONTROL_OPTIONS,
    MAX_BAUD_RATE,
    MIN_BAUD_RATE,
    PARITY_OPTIONS,
    STOP_BITS_OPTIONS,
)

logger = logging.getLogger(__name__)

BYTESIZE_MAP: dict[int, int] = {
    5: serial.FIVEBITS,
    6: serial.SIXBITS,
    7: serial.SEVENBITS,
    8: serial.EIGHTBITS,
}
STOPBITS_MAP: dict[str, float] = {
    "1": serial.STOPBITS_ONE,
    "1.5": serial.STOPBITS_ONE_POINT_FIVE,
    "2": serial.STOPBITS_TWO,
}
PARITY_MAP: dict[str, str] = {
    "None": serial.PARITY_NONE,
    "Even": serial.PARITY_EVEN,
    "Odd": serial.PARITY_ODD,
    "Mark": serial.PARITY_MARK,
    "Space": serial.PARITY_SPACE,
}


class SerialWorkerError(RuntimeError):
    """串口线程当前不处于可发送状态。"""


@dataclass(frozen=True)
class SerialSettings:
    """打开一个串口所需的全部参数。"""

    port: str
    baudrate: int
    data_bits: int = 8
    stop_bits: str = "1"
    parity: str = "None"
    flow_control: str = "None"


def _exception_text(exc: BaseException) -> str:
    text = str(exc).strip()
    return text or exc.__class__.__name__


def serial_kwargs_from_settings(
    settings: SerialSettings,
    read_timeout: float = 0.05,
    write_timeout: float = 1.0,
) -> dict[str, object]:
    """把界面友好的参数转换为 ``serial.Serial`` 的关键字参数。

    参数不合法时抛出 ``ValueError``，消息可直接展示给用户。
    """

    port = settings.port.strip() if isinstance(settings.port, str) else ""
    if not port:
        raise ValueError("串口名称不能为空。")

    if (
        isinstance(settings.baudrate, bool)
        or not isinstance(settings.baudrate, int)
        or not MIN_BAUD_RATE <= settings.baudrate <= MAX_BAUD_RATE
    ):
        raise ValueError(f"波特率必须是 {MIN_BAUD_RATE}–{MAX_BAUD_RATE:,} 之间的整数。")
    if settings.data_bits not in DATA_BITS_OPTIONS:
        raise ValueError(f"不支持的数据位：{settings.data_bits!r}")
    if settings.stop_bits not in STOP_BITS_OPTIONS:
        raise ValueError(f"不支持的停止位：{settings.stop_bits!r}")
    if settings.parity not in PARITY_OPTIONS:
        raise ValueError(f"不支持的校验位：{settings.parity!r}")
    if settings.flow_control not in FLOW_CONTROL_OPTIONS:
        raise ValueError(f"不支持的流控方式：{settings.flow_control!r}")

    return {
        "port": port,
        "baudrate": settings.baudrate,
        "bytesize": BYTESIZE_MAP[settings.data_bits],
        "stopbits": STOPBITS_MAP[settings.stop_bits],
        "parity": PARITY_MAP[settings.parity],
        "timeout": read_timeout,
        "write_timeout": write_timeout,
        "xonxoff": settings.flow_control == "XON/XOFF",
        "rtscts": settings.flow_control == "RTS/CTS",
        "dsrdtr": False,
    }


class SerialWorker(QThread):
    """在独立线程中完成串口的打开、收发与关闭。

    信号：
      - ``port_opened()``：串口在后台线程中成功打开，可以开始收发。
      - ``open_failed(str)``：串口打开失败，失败原因文本由界面层转换为友好提示。
      - ``data_received(object)``：收到一段 ``bytes`` 数据。
      - ``bytes_written(int)``：底层实际写入的字节数。
      - ``write_failed(str)``：写入超时或写入不完整（不代表串口一定断开）。
      - ``connection_lost(str)``：非主动关闭情况下发生串口异常，线程已退出。
    """

    port_opened = Signal()
    open_failed = Signal(str)
    data_received = Signal(object)
    bytes_written = Signal(int)
    write_failed = Signal(str)
    connection_lost = Signal(str)

    READ_CHUNK_SIZE = 4096
    READ_TIMEOUT = 0.05
    WRITE_TIMEOUT = 1.0
    TX_QUEUE_SIZE = 64
    CLOSE_WAIT_MS = 2000

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._serial: serial.Serial | None = None
        self._serial_kwargs: dict[str, object] | None = None
        self._stop_event = threading.Event()
        self._tx_queue: queue.Queue[bytes] = queue.Queue(maxsize=self.TX_QUEUE_SIZE)

    # ------------------------------------------------------------------
    # 生命周期
    # ------------------------------------------------------------------
    def open_port(self, settings: SerialSettings) -> None:
        """校验参数并启动后台线程打开串口（非阻塞）。

        ``serial.Serial`` 的实际打开动作在 :meth:`run` 中执行，结果通过
        ``port_opened`` 或 ``open_failed`` 信号返回，避免蓝牙串口等设备
        打开较慢时阻塞界面。参数校验不通过时同步抛出 ``ValueError``。
        """

        if self.isRunning():
            raise SerialWorkerError("串口线程正在运行，不能重复打开。")

        self._serial_kwargs = serial_kwargs_from_settings(
            settings,
            read_timeout=self.READ_TIMEOUT,
            write_timeout=self.WRITE_TIMEOUT,
        )
        self._serial = None
        self._clear_tx_queue()
        self._stop_event.clear()
        try:
            self.start()
        except Exception:
            self._serial_kwargs = None
            raise

    def run(self) -> None:
        """线程入口：先打开串口，再进入收发主循环，最后统一释放资源。"""

        kwargs = self._serial_kwargs
        if kwargs is None:
            return

        handle: serial.Serial | None = None
        open_failure: str | None = None
        lost_reason: str | None = None
        try:
            try:
                # 真正的 open 放在工作线程中，慢速设备（如蓝牙串口）不会冻结界面。
                handle = serial.Serial(**kwargs)
            except Exception as exc:  # noqa: BLE001 - 驱动可能抛出任意异常，需要转为友好提示
                if not self._stop_event.is_set():
                    open_failure = _exception_text(exc)

            if handle is not None:
                self._serial = handle
                if not self._stop_event.is_set():
                    self.port_opened.emit()
                    lost_reason = self._io_loop(handle)
        finally:
            self._close_serial_safely(handle)
            if self._serial is handle:
                self._serial = None
            self._clear_tx_queue()
            # 先释放资源再通知界面，确保界面收到信号时句柄已关闭。
            if open_failure is not None:
                self.open_failed.emit(open_failure)
            elif lost_reason is not None and not self._stop_event.is_set():
                self.connection_lost.emit(lost_reason)

    def _io_loop(self, handle: serial.Serial) -> str | None:
        """收发循环：优先处理发送队列，空闲时阻塞读取（带 50 ms 超时）。

        正常退出或发生异常时返回 ``None``；串口异常时返回掉线原因。
        """

        try:
            while not self._stop_event.is_set():
                payload = self._dequeue_tx()
                if payload is not None:
                    lost_reason = self._write_once(handle, payload)
                    if lost_reason is not None:
                        return lost_reason
                    continue

                try:
                    waiting = int(getattr(handle, "in_waiting", 0) or 0)
                    read_size = min(max(waiting, 1), self.READ_CHUNK_SIZE)
                    chunk = handle.read(read_size)
                except (serial.SerialException, OSError) as exc:
                    return None if self._stop_event.is_set() else _exception_text(exc)

                if chunk:
                    self.data_received.emit(bytes(chunk))
        except Exception as exc:  # noqa: BLE001 - 驱动或底层库抛出的意外异常也不能让线程静默崩溃
            if not self._stop_event.is_set():
                return f"串口线程发生未预期异常：{_exception_text(exc)}"
        return None

    def _write_once(self, handle: serial.Serial, payload: bytes) -> str | None:
        """执行一次写入。

        返回非 ``None`` 表示发生导致连接中断的异常；写超时或写入不完整只
        发出 ``write_failed``，不直接判定为掉线。
        """

        try:
            written = handle.write(payload)
            count = len(payload) if written is None else int(written)
            if count > 0:
                self.bytes_written.emit(count)
            if count != len(payload):
                self.write_failed.emit(
                    f"数据未完整写入：期望 {len(payload)} 字节，实际 {count} 字节。"
                    "请检查流控设置或设备状态。"
                )
        except serial.SerialTimeoutException:
            # 写超时通常由流控阻塞或设备未及时取走数据引起，不直接判定为掉线。
            self.write_failed.emit(
                "写入超时，请检查流控设置（RTS/CTS 或 XON/XOFF）或设备状态。"
            )
        except (serial.SerialException, OSError) as exc:
            if not self._stop_event.is_set():
                return _exception_text(exc)
        return None

    def send_bytes(self, payload: bytes) -> bool:
        """把待发送数据放入线程安全队列。

        返回 ``False`` 表示发送队列已满；串口未打开时抛出
        :class:`SerialWorkerError`；空数据抛出 ``ValueError``。
        """

        data = bytes(payload)
        if not data:
            raise ValueError("发送内容不能为空。")
        if not self.isRunning() or self._stop_event.is_set() or self._serial is None:
            raise SerialWorkerError("串口尚未打开或正在关闭。")
        try:
            self._tx_queue.put_nowait(data)
        except queue.Full:
            return False
        return True

    def close_port(self, wait_ms: int | None = None) -> bool:
        """请求线程退出并释放串口资源。

        返回 ``True`` 表示接收线程已退出。极端情况下会直接关闭底层句柄来
        解除阻塞；若线程仍未退出，则返回 ``False``，由调用方保留对象并提示。
        """

        self._stop_event.set()
        self._clear_tx_queue()
        handle = self._serial

        if handle is not None:
            cancel_read = getattr(handle, "cancel_read", None)
            if callable(cancel_read):
                try:
                    cancel_read()
                except Exception as exc:  # noqa: BLE001 - cancel_read 在不同后端/驱动上可能不可用
                    # 取消失败不影响后续关闭流程。
                    logger.debug("cancel_read 失败：%s", exc)

        if not self.isRunning():
            if handle is not None:
                self._close_serial_safely(handle)
                if self._serial is handle:
                    self._serial = None
            return True

        timeout = self.CLOSE_WAIT_MS if wait_ms is None else max(0, int(wait_ms))
        if self.wait(timeout):
            return True

        # 正常情况下 50 ms 读超时足以让线程很快退出；这里只是最后兜底。
        if handle is not None:
            self._close_serial_safely(handle)
        return self.wait(1000)

    # ------------------------------------------------------------------
    # 内部辅助
    # ------------------------------------------------------------------
    def _dequeue_tx(self) -> bytes | None:
        try:
            return self._tx_queue.get_nowait()
        except queue.Empty:
            return None

    def _clear_tx_queue(self) -> None:
        while True:
            try:
                self._tx_queue.get_nowait()
            except queue.Empty:
                return

    @staticmethod
    def _close_serial_safely(handle: serial.Serial | None) -> None:
        if handle is None:
            return
        try:
            handle.close()
        except Exception as exc:  # noqa: BLE001 - 关闭阶段尽量吞掉驱动异常，避免退出时崩溃
            logger.debug("关闭串口句柄时出现异常：%s", exc)


__all__ = [
    "BYTESIZE_MAP",
    "PARITY_MAP",
    "STOPBITS_MAP",
    "SerialSettings",
    "SerialWorker",
    "SerialWorkerError",
    "serial_kwargs_from_settings",
]
