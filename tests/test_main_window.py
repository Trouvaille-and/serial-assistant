"""主窗口集成冒烟测试（offscreen + 假串口，不访问真实硬件）。"""

from __future__ import annotations

import re
import time

import pytest
import serial
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QMessageBox

from serial_assistant import main_window as main_window_module
from serial_assistant.config import ConfigManager, default_config
from serial_assistant.main_window import MainWindow
from serial_assistant.utils import PortInfo

FAKE_PORT = PortInfo(device="COM_FAKE", description="Fake UART", hwid="FAKE\\VID_0001")


def _set_combo(combo, value) -> None:
    index = combo.findData(value)
    assert index >= 0, f"下拉框中不存在数据项：{value!r}"
    combo.setCurrentIndex(index)


def _click_connect_and_expect_opening(window) -> None:
    """点击“打开串口”后应立即进入后台打开状态，而不是阻塞界面。"""

    window.connect_btn.click()
    assert window._opening is True
    assert window._connected is False
    assert window.status_badge.text() == "● 打开中"
    assert window.connect_btn.text() == "取消打开"
    assert window.connect_btn.isEnabled()
    assert not window.port_combo.isEnabled()
    assert not window.send_btn.isEnabled()
    assert not window.timer_btn.isEnabled()


@pytest.fixture(autouse=True)
def dialog_spy(monkeypatch):
    """拦截 QMessageBox.warning，记录弹窗内容并避免测试阻塞在模态对话框。"""

    calls: list[dict[str, str]] = []

    def fake_warning(parent, title, text, *args, **kwargs):
        calls.append({"title": str(title), "text": str(text)})
        return QMessageBox.StandardButton.Ok

    monkeypatch.setattr(QMessageBox, "warning", staticmethod(fake_warning))
    return calls


@pytest.fixture
def window_factory(qapp, tmp_path, monkeypatch):
    """创建使用临时配置与假端口枚举的 MainWindow，并在结束时兜底清理。"""

    windows: list[MainWindow] = []

    def _create(ports=None):
        port_source = [] if ports is None else ports
        if callable(port_source):
            provider = port_source
        else:

            def provider():
                return list(port_source)

        monkeypatch.setattr(main_window_module, "list_available_ports", provider)
        manager = ConfigManager(tmp_path / "config.json")
        window = MainWindow(manager)
        window.show()
        qapp.processEvents()
        windows.append(window)
        return window, manager

    yield _create

    for window in windows:
        if window._worker is not None and window._worker.isRunning():
            window._worker.close_port()
        if window.isVisible():
            window.close()
        window.deleteLater()
    qapp.processEvents()


# ---------------------------------------------------------------------------
# 启动、枚举与配置
# ---------------------------------------------------------------------------
def test_startup_without_ports_is_safe(window_factory, qapp):
    window, manager = window_factory([])

    assert window.status_badge.text() == "● 未连接"
    assert window.port_combo.count() == 1
    assert window.port_combo.currentText() == "未发现可用串口"
    assert window.port_combo.currentData() is None
    assert not window.port_combo.isEnabled()
    assert window.connect_btn.text() == "打开串口"
    assert not window.connect_btn.isEnabled()

    # 即使没有串口，仍可编辑草稿、保存常用记录；发送按钮保持禁用。
    assert window.tx_edit.isEnabled()
    assert not window.send_btn.isEnabled()
    assert not window.timer_btn.isEnabled()
    assert window.history_save_btn.isEnabled()
    assert window.rx_view.maximumBlockCount() == 2000
    assert window.history_stack.currentIndex() == 0

    qapp.processEvents()
    window.close()

    assert manager.path.exists()
    assert ConfigManager(manager.path).load() == default_config()


def test_manual_refresh_updates_ports_and_settings_persist(window_factory, qapp):
    ports: list[PortInfo] = []
    window, manager = window_factory(ports)
    assert not window.connect_btn.isEnabled()

    ports.append(FAKE_PORT)
    window.refresh_btn.click()

    assert window.port_combo.currentData() == "COM_FAKE"
    assert window.port_combo.currentText() == "COM_FAKE · Fake UART"
    assert window.port_combo.isEnabled()
    assert window.connect_btn.isEnabled()
    assert "发现 1 个串口" in window.statusBar().currentMessage()

    window.baud_combo.setEditText("250000")
    _set_combo(window.data_bits_combo, 7)
    _set_combo(window.stop_bits_combo, "2")
    _set_combo(window.parity_combo, "Even")
    _set_combo(window.flow_combo, "RTS/CTS")

    _set_combo(window.rx_mode_combo, "HEX")
    window.rx_timestamp_check.setChecked(False)
    window.rx_autoscroll_check.setChecked(False)
    window.rx_max_lines_spin.setValue(5000)
    assert window.rx_view.maximumBlockCount() == 5000

    _set_combo(window.tx_mode_combo, "HEX")
    _set_combo(window.tx_ending_combo, "\n")
    assert not window.tx_ending_combo.isEnabled()
    window.interval_spin.setValue(250)

    qapp.processEvents()
    window.close()

    saved = ConfigManager(manager.path).load()
    assert saved["serial"] == {
        "port": "COM_FAKE",
        "baudrate": 250000,
        "data_bits": 7,
        "stop_bits": "2",
        "parity": "Even",
        "flow_control": "RTS/CTS",
    }
    assert saved["receive"] == {
        "display_mode": "HEX",
        "timestamp": False,
        "auto_scroll": False,
        "max_lines": 5000,
    }
    assert saved["send"] == {"mode": "HEX", "line_ending": "\n", "interval_ms": 250}


def test_corrupted_config_shows_status_without_crashing(tmp_path, window_factory, qapp):
    (tmp_path / "config.json").write_text("{broken json", encoding="utf-8")
    window, manager = window_factory([FAKE_PORT])

    assert "配置文件读取失败" in window.statusBar().currentMessage()
    assert window.baud_combo.currentText() == "115200"
    assert window.port_combo.currentData() == "COM_FAKE"
    window.close()
    # 关闭时用默认配置覆盖损坏文件，下次启动可以正常读取。
    assert ConfigManager(manager.path).load() == {
        **default_config(),
        "serial": {**default_config()["serial"], "port": "COM_FAKE"},
    }


# ---------------------------------------------------------------------------
# 常用发送记录
# ---------------------------------------------------------------------------
def test_snippets_save_load_update_delete_and_persist(window_factory, qapp):
    window, manager = window_factory([])

    _set_combo(window.tx_mode_combo, "ASCII")
    _set_combo(window.tx_ending_combo, "\r\n")
    window.tx_edit.setPlainText("AT")
    window.history_save_btn.click()

    assert len(window._snippets) == 1
    assert window.history_list.count() == 1
    assert window.history_stack.currentIndex() == 1
    assert window.history_count_label.text() == "1 条"
    assert window.history_list.currentRow() == 0
    assert window.history_load_btn.isEnabled()
    assert window.history_update_btn.isEnabled()
    assert window.history_delete_btn.isEnabled()

    # 重复保存不会产生第二条记录，而是选中已有记录。
    window.history_save_btn.click()
    assert len(window._snippets) == 1
    assert "已存在" in window.statusBar().currentMessage()

    # 载入：丢弃未保存的草稿，恢复所选记录内容。
    window.tx_edit.setPlainText("未保存的草稿")
    window.history_load_btn.click()
    assert window.tx_edit.toPlainText() == "AT"
    assert window.tx_mode_combo.currentData() == "ASCII"
    assert window.tx_ending_combo.currentData() == "\r\n"

    # 更新所选。
    window.tx_edit.setPlainText("AT+GMR")
    _set_combo(window.tx_ending_combo, "\n")
    window.history_update_btn.click()
    assert window._snippets == [
        {"content": "AT+GMR", "mode": "ASCII", "line_ending": "\n"}
    ]
    assert "AT+GMR" in window.history_list.item(0).text()

    # 删除后回到空状态。
    window.history_delete_btn.click()
    assert window._snippets == []
    assert window.history_list.count() == 0
    assert window.history_stack.currentIndex() == 0
    assert not window.history_load_btn.isEnabled()
    assert not window.history_update_btn.isEnabled()
    assert not window.history_delete_btn.isEnabled()

    # 再保存一条 HEX 记录并验证持久化。
    _set_combo(window.tx_mode_combo, "HEX")
    _set_combo(window.tx_ending_combo, "\r\n")
    window.tx_edit.setPlainText("AA 55 01")
    window.history_save_btn.click()
    assert len(window._snippets) == 1
    window.close()

    saved = ConfigManager(manager.path).load()
    assert saved["snippets"] == [
        {"content": "AA 55 01", "mode": "HEX", "line_ending": "\r\n"}
    ]


# ---------------------------------------------------------------------------
# 假串口联调：打开、接收、切换显示、发送、统计、关闭
# ---------------------------------------------------------------------------
def test_connection_receive_display_send_and_stats(
    qapp, fake_serial, window_factory, wait_until
):
    fake_serial.read_chunks.extend([b"Hello", b"\x01\x02"])
    window, manager = window_factory([FAKE_PORT])

    window.baud_combo.setEditText("250000")
    _click_connect_and_expect_opening(window)
    wait_until(lambda: window._connected, message="串口在后台打开完成")

    assert window._connected is True
    assert window._opening is False
    assert window._worker is not None
    handle = fake_serial.last_instance
    assert handle.kwargs["port"] == "COM_FAKE"
    assert handle.kwargs["baudrate"] == 250000

    assert window.status_badge.text() == "● 已连接"
    assert window.connect_btn.text() == "关闭串口"
    assert not window.port_combo.isEnabled()
    assert not window.baud_combo.isEnabled()
    assert not window.refresh_btn.isEnabled()
    assert window.send_btn.isEnabled()
    assert window.timer_btn.isEnabled()

    wait_until(
        lambda: window._rx_bytes == 7 and len(window._rx_history) == 2,
        message="接收两帧数据",
    )
    first_view = window.rx_view.toPlainText()
    assert re.search(r"\[\d{2}:\d{2}:\d{2}\.\d{3}\] Hello", first_view)
    assert window.rx_stat_label.text() == "RX 7 B"
    assert window._rx_history.total_bytes == 7

    # 切换 HEX：用缓存重新渲染全部数据，统计不受影响。
    _set_combo(window.rx_mode_combo, "HEX")
    hex_view = window.rx_view.toPlainText()
    assert "48 65 6C 6C 6F" in hex_view
    assert "01 02" in hex_view
    assert window.rx_stat_label.text() == "RX 7 B"

    # 关闭时间戳后重新渲染。
    window.rx_timestamp_check.setChecked(False)
    no_ts_view = window.rx_view.toPlainText()
    assert not no_ts_view.startswith("[")
    assert "48 65 6C 6C 6F" in no_ts_view

    _set_combo(window.rx_mode_combo, "ASCII")
    window.rx_timestamp_check.setChecked(True)
    assert "Hello" in window.rx_view.toPlainText()

    # ASCII 发送，不追加换行。
    _set_combo(window.tx_mode_combo, "ASCII")
    _set_combo(window.tx_ending_combo, "")
    window.tx_edit.setPlainText("AT")
    window.send_btn.click()
    wait_until(lambda: window._tx_bytes == 2, message="ASCII 发送字节统计")
    assert fake_serial.writes[-1] == b"AT"
    assert window.tx_stat_label.text() == "TX 2 B"

    # HEX 发送：即使换行下拉框保留 CRLF，也不追加换行。
    _set_combo(window.tx_mode_combo, "HEX")
    _set_combo(window.tx_ending_combo, "\r\n")
    assert not window.tx_ending_combo.isEnabled()
    window.tx_edit.setPlainText("aa 55 0d 0a")
    window.send_btn.click()
    wait_until(lambda: window._tx_bytes == 6, message="HEX 发送字节统计")
    assert fake_serial.writes[-1] == b"\xaa\x55\x0d\x0a"
    assert window.tx_stat_label.text() == "TX 6 B"

    # 清零统计不清空接收内容。
    window.reset_stats_btn.click()
    assert window.tx_stat_label.text() == "TX 0 B"
    assert window.rx_stat_label.text() == "RX 0 B"
    assert "Hello" in window.rx_view.toPlainText()
    assert len(window._rx_history) == 2

    # 清空接收区与缓存，不影响统计（此时统计已为零）。
    window.rx_clear_btn.click()
    assert window.rx_view.toPlainText() == ""
    assert len(window._rx_history) == 0
    assert window.rx_stat_label.text() == "RX 0 B"

    # 手动关闭：线程退出、句柄释放、界面状态恢复。
    window.connect_btn.click()
    assert window._connected is False
    assert window._worker is None
    assert handle.closed is True
    assert window.status_badge.text() == "● 未连接"
    assert window.connect_btn.text() == "打开串口"
    assert window.port_combo.isEnabled()
    assert window.refresh_btn.isEnabled()
    assert not window.send_btn.isEnabled()
    assert not window.timer_btn.isEnabled()

    window.close()
    saved = ConfigManager(manager.path).load()
    assert saved["serial"]["port"] == "COM_FAKE"
    assert saved["serial"]["baudrate"] == 250000


def test_open_failure_is_friendly_and_does_not_crash(
    qapp, fake_serial, window_factory, wait_until, dialog_spy
):
    fake_serial.open_error = serial.SerialException(
        "could not open port 'COM_FAKE': PermissionError(13, 'Access is denied.', None, 5)"
    )
    window, _ = window_factory([FAKE_PORT])

    _click_connect_and_expect_opening(window)
    wait_until(
        lambda: any(call["title"] == "打开串口失败" for call in dialog_spy),
        message="打开失败提示",
    )

    assert window._opening is False
    assert window._connected is False
    assert window._worker is None
    assert window.status_badge.text() == "● 未连接"
    assert window.connect_btn.text() == "打开串口"
    assert window.connect_btn.isEnabled()
    assert window.send_btn.isEnabled() is False

    assert dialog_spy[-1]["title"] == "打开串口失败"
    text = dialog_spy[-1]["text"]
    assert "COM_FAKE" in text
    assert "占用" in text
    assert "Access is denied" in text
    window.close()


def test_slow_open_keeps_ui_responsive_and_can_be_cancelled(
    qapp, fake_serial, window_factory, wait_until, dialog_spy
):
    """模拟打开较慢的设备：期间事件循环继续工作，且“取消打开”能正确回收资源。"""

    fake_serial.open_delay = 0.25
    window, _ = window_factory([FAKE_PORT])

    timer_fired: list[bool] = []
    QTimer.singleShot(20, lambda: timer_fired.append(True))

    _click_connect_and_expect_opening(window)
    wait_until(
        lambda: bool(timer_fired),
        timeout=0.15,
        message="打开串口期间界面事件循环仍可响应",
    )
    # 此时后台仍处于打开过程中（0.25 秒延迟远大于 20 毫秒计时器）。
    assert window._opening is True
    assert window.status_badge.text() == "● 打开中"

    # 再次点击连接按钮即“取消打开”。
    window.connect_btn.click()

    assert window._opening is False
    assert window._connected is False
    assert window._worker is None
    assert window.status_badge.text() == "● 未连接"
    assert window.connect_btn.text() == "打开串口"
    assert "已取消打开" in window.statusBar().currentMessage()
    assert fake_serial.last_instance.closed is True
    assert dialog_spy == []

    window.close()


def test_invalid_baudrate_and_invalid_hex_show_warnings(
    qapp, fake_serial, window_factory, wait_until, dialog_spy
):
    window, _ = window_factory([FAKE_PORT])

    # 空波特率：在打开前被校验拦截，不会触碰串口句柄。
    window.baud_combo.lineEdit().setText("")
    window.connect_btn.click()
    assert not window._connected
    assert fake_serial.instances == []
    assert dialog_spy[-1]["title"] == "串口参数无效"
    assert "波特率" in dialog_spy[-1]["text"]

    # 修正波特率并打开后，输入非法 HEX：提示格式错误，不发送任何字节。
    window.baud_combo.setEditText("115200")
    _click_connect_and_expect_opening(window)
    wait_until(lambda: window._connected, message="串口打开完成")
    assert window._connected is True

    _set_combo(window.tx_mode_combo, "HEX")
    _set_combo(window.tx_ending_combo, "\r\n")
    window.tx_edit.setPlainText("AA 5")
    window.send_btn.click()

    assert dialog_spy[-1]["title"] == "HEX 格式错误"
    assert "奇数" in dialog_spy[-1]["text"]
    assert fake_serial.writes == []
    assert window._tx_bytes == 0
    assert window._connected is True

    window.tx_edit.setPlainText("GG")
    window.send_btn.click()
    assert dialog_spy[-1]["title"] == "HEX 格式错误"
    assert "非十六进制字符" in dialog_spy[-1]["text"]
    assert fake_serial.writes == []

    window.close()


# ---------------------------------------------------------------------------
# 定时发送
# ---------------------------------------------------------------------------
def test_timed_send_starts_immediately_repeats_and_stops(
    qapp, fake_serial, window_factory, wait_until, dialog_spy
):
    window, _ = window_factory([FAKE_PORT])
    _click_connect_and_expect_opening(window)
    wait_until(lambda: window._connected, message="串口打开完成")
    assert window._connected is True

    # 空内容时无法启动，按钮状态应自动恢复。
    window.timer_btn.click()
    assert window._timed_sending is False
    assert window.timer_btn.isChecked() is False
    assert window.timer_btn.text() == "定时发送"
    assert dialog_spy[-1]["title"] == "无法发送"
    dialog_spy.clear()

    _set_combo(window.tx_mode_combo, "ASCII")
    _set_combo(window.tx_ending_combo, "")
    window.tx_edit.setPlainText("PING")
    window.interval_spin.setValue(20)

    window.timer_btn.click()

    # 启动后立即发送首帧，并锁定输入区避免中途改动。
    assert window._timed_sending is True
    assert window.timer_btn.isChecked() is True
    assert window.timer_btn.text() == "停止定时"
    assert not window.tx_edit.isEnabled()
    assert not window.tx_mode_combo.isEnabled()
    assert not window.send_btn.isEnabled()
    assert not window.interval_spin.isEnabled()
    assert not window.history_save_btn.isEnabled()
    assert not window.history_list.isEnabled()

    wait_until(
        lambda: (
            len(fake_serial.writes) >= 4
            and window._tx_bytes == len(fake_serial.writes) * len(b"PING")
        ),
        message="定时发送至少写入 4 帧并更新统计",
    )
    assert all(frame == b"PING" for frame in fake_serial.writes)

    # 停止定时发送。
    window.timer_btn.click()
    assert window._timed_sending is False
    assert window.timer_btn.isChecked() is False
    assert window.timer_btn.text() == "定时发送"
    assert window.tx_edit.isEnabled()
    assert window.tx_mode_combo.isEnabled()
    assert window.send_btn.isEnabled()
    assert window.interval_spin.isEnabled()
    assert window.history_save_btn.isEnabled()
    assert window.history_list.isEnabled()

    # 已入队的帧允许写完后，不再产生新帧。
    worker = window._worker
    assert worker is not None
    wait_until(lambda: worker._tx_queue.empty(), message="发送队列排空")
    qapp.processEvents()
    count_after_stop = len(fake_serial.writes)
    deadline = time.monotonic() + 0.15
    while time.monotonic() < deadline:
        qapp.processEvents()
        time.sleep(0.01)
    assert len(fake_serial.writes) == count_after_stop
    assert len(fake_serial.writes) >= 4
    assert dialog_spy == []

    window.close()


# ---------------------------------------------------------------------------
# 设备断开与内存上限
# ---------------------------------------------------------------------------
def test_device_disconnect_is_handled_gracefully(
    qapp, fake_serial, window_factory, wait_until, dialog_spy
):
    fake_serial.read_error = serial.SerialException("device removed while reading")
    fake_serial.read_error_after = 0

    window, manager = window_factory([FAKE_PORT])
    _click_connect_and_expect_opening(window)

    wait_until(
        lambda: any(call["title"] == "串口连接中断" for call in dialog_spy),
        message="设备断开提示",
    )

    assert window._connected is False
    assert window._opening is False
    assert window._worker is None
    assert window.status_badge.text() == "● 未连接"
    assert window.connect_btn.text() == "打开串口"
    assert window.connect_btn.isEnabled() is True  # 枚举列表中仍有该端口
    assert not window.send_btn.isEnabled()
    assert not window.timer_btn.isEnabled()
    assert window.timer_btn.isChecked() is False
    assert fake_serial.last_instance.closed is True

    call = dialog_spy[-1]
    assert "COM_FAKE" in call["text"]
    assert "设备被拔出" in call["text"]
    assert "device removed while reading" in call["text"]
    assert "连接中断" in window.statusBar().currentMessage()

    # 可以再次发起连接（假串口仍可打开），说明状态已干净复位。
    fake_serial.read_error = None
    _click_connect_and_expect_opening(window)
    wait_until(lambda: window._connected, message="重新打开串口完成")
    assert window._connected is True
    assert len(fake_serial.instances) == 2
    window.close()
    assert ConfigManager(manager.path).path.exists()


def test_max_display_lines_cap_rerender_and_autoscroll(
    qapp, fake_serial, window_factory, wait_until
):
    frame_count = 130
    frames = [f"L{index:03d}".encode() for index in range(frame_count)]
    expected_bytes = sum(len(frame) for frame in frames)
    fake_serial.read_chunks.extend(frames)

    window, _ = window_factory([FAKE_PORT])
    window.rx_max_lines_spin.setValue(100)  # 允许的最小值
    window.rx_autoscroll_check.setChecked(False)
    _click_connect_and_expect_opening(window)

    wait_until(
        lambda: (
            window._rx_bytes == expected_bytes
            and len(window._rx_history) == frame_count
        ),
        message="接收全部 130 帧",
    )

    lines = window.rx_view.toPlainText().splitlines()
    assert len(lines) == 100
    assert "L030" in lines[0]
    assert "L129" in lines[-1]
    assert len(window._rx_history) == frame_count  # 原始缓存独立保留，用于切换显示

    # 关闭自动滚动时，新数据不会把视图拽到底部。
    scrollbar = window.rx_view.verticalScrollBar()
    assert scrollbar.maximum() > 0
    assert scrollbar.value() == 0

    # 切换为 HEX 会触发全量重渲染，但仍必须受最大行数约束。
    _set_combo(window.rx_mode_combo, "HEX")
    hex_lines = window.rx_view.toPlainText().splitlines()
    assert len(hex_lines) == 100
    assert "4C 30 33 30" in hex_lines[0]  # "L030"
    assert "4C 31 32 39" in hex_lines[-1]  # "L129"
    assert window.rx_view.verticalScrollBar().value() == 0

    # 打开自动滚动后立即滚到底部。
    window.rx_autoscroll_check.setChecked(True)
    qapp.processEvents()
    scrollbar = window.rx_view.verticalScrollBar()
    assert scrollbar.value() == scrollbar.maximum()

    window.close()
