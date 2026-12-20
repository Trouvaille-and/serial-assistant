"""config 模块单元测试：默认值、校验、损坏回退、原子保存与日志。"""

from __future__ import annotations

import json
import logging

from serial_assistant.config import (
    ConfigManager,
    default_config,
    get_app_data_dir,
    get_log_path,
    sanitize_config,
    setup_logging,
)
from serial_assistant.utils import (
    MAX_LINES_MAX,
    MAX_LINES_MIN,
    MAX_SNIPPET_LENGTH,
    MAX_SNIPPETS,
    TIMER_INTERVAL_MAX,
    TIMER_INTERVAL_MIN,
)


def test_default_config_is_fresh_and_complete():
    first = default_config()
    second = default_config()
    assert first == second
    assert first is not second
    assert first["serial"]["baudrate"] == 115200
    assert first["serial"]["data_bits"] == 8
    assert first["receive"]["max_lines"] == 2000
    assert first["send"]["line_ending"] == "\r\n"
    assert first["snippets"] == []
    first["serial"]["baudrate"] = 9600
    assert second["serial"]["baudrate"] == 115200


def test_sanitize_config_rejects_invalid_top_level_and_fields():
    assert sanitize_config(None) == default_config()
    assert sanitize_config(["not", "a", "dict"]) == default_config()

    raw = {
        "serial": {
            "port": "  COM9  ",
            "baudrate": 0,
            "data_bits": 9,
            "stop_bits": "3",
            "parity": "Unknown",
            "flow_control": "Magic",
        },
        "receive": {
            "display_mode": "BINARY",
            "timestamp": "yes",
            "auto_scroll": 0,
            "max_lines": 5,
        },
        "send": {
            "mode": "BINARY",
            "line_ending": "\r",
            "interval_ms": 1,
        },
        "snippets": "not-a-list",
    }
    cleaned = sanitize_config(raw)
    assert cleaned["serial"] == {
        "port": "COM9",
        "baudrate": 115200,
        "data_bits": 8,
        "stop_bits": "1",
        "parity": "None",
        "flow_control": "None",
    }
    assert cleaned["receive"] == {
        "display_mode": "ASCII",
        "timestamp": True,
        "auto_scroll": True,
        "max_lines": MAX_LINES_MIN,
    }
    assert cleaned["send"] == {
        "mode": "ASCII",
        "line_ending": "\r\n",
        "interval_ms": TIMER_INTERVAL_MIN,
    }
    assert cleaned["snippets"] == []


def test_sanitize_config_clamps_limits_and_normalizes_values():
    raw = {
        "serial": {
            "baudrate": "250000",
            "data_bits": 7,
            "stop_bits": 2,
            "parity": "Even",
            "flow_control": "XON/XOFF",
        },
        "receive": {
            "display_mode": "HEX",
            "timestamp": False,
            "auto_scroll": False,
            "max_lines": 999_999_999,
        },
        "send": {"mode": "HEX", "line_ending": "\n", "interval_ms": 99_999_999},
    }
    cleaned = sanitize_config(raw)
    assert cleaned["serial"]["baudrate"] == 250000
    assert cleaned["serial"]["data_bits"] == 7
    assert cleaned["serial"]["stop_bits"] == "2"
    assert cleaned["serial"]["parity"] == "Even"
    assert cleaned["serial"]["flow_control"] == "XON/XOFF"
    assert cleaned["receive"] == {
        "display_mode": "HEX",
        "timestamp": False,
        "auto_scroll": False,
        "max_lines": MAX_LINES_MAX,
    }
    assert cleaned["send"] == {
        "mode": "HEX",
        "line_ending": "\n",
        "interval_ms": TIMER_INTERVAL_MAX,
    }

    for bad_baud in (True, -1, 4_000_001, "abc", 12.5, None):
        assert (
            sanitize_config({"serial": {"baudrate": bad_baud}})["serial"]["baudrate"]
            == 115200
        )


def test_sanitize_config_cleans_snippets_and_enforces_limits():
    long_content = "A" * (MAX_SNIPPET_LENGTH + 100)
    raw_snippets = [
        {"content": "AT", "mode": "ASCII", "line_ending": "\r\n"},
        {"content": "  \n", "mode": "HEX", "line_ending": ""},
        "not-a-dict",
        {"content": "AA 55", "mode": "HEX", "line_ending": "bad", "extra": "ignored"},
        {"content": long_content, "mode": "BOGUS", "line_ending": "\n"},
    ]
    cleaned = sanitize_config({"snippets": raw_snippets})["snippets"]
    assert len(cleaned) == 3
    assert cleaned[0] == {"content": "AT", "mode": "ASCII", "line_ending": "\r\n"}
    assert cleaned[1] == {"content": "AA 55", "mode": "HEX", "line_ending": ""}
    assert cleaned[2]["mode"] == "ASCII"
    assert len(cleaned[2]["content"]) == MAX_SNIPPET_LENGTH

    many = [
        {"content": f"msg-{index}", "mode": "ASCII", "line_ending": ""}
        for index in range(80)
    ]
    assert len(sanitize_config({"snippets": many})["snippets"]) == MAX_SNIPPETS


def test_config_manager_missing_file_returns_defaults(tmp_path):
    manager = ConfigManager(tmp_path / "nested" / "config.json")
    loaded = manager.load()
    assert loaded == default_config()
    assert manager.load_error is None
    assert not manager.path.exists()


def test_config_manager_roundtrip_is_atomic_and_utf8(tmp_path):
    path = tmp_path / "config.json"
    manager = ConfigManager(path)
    payload = default_config()
    payload["serial"].update(
        {
            "port": "COM7",
            "baudrate": 921600,
            "data_bits": 7,
            "stop_bits": "2",
            "parity": "Even",
        }
    )
    payload["receive"].update(
        {"display_mode": "HEX", "timestamp": False, "max_lines": 5000}
    )
    payload["send"].update({"mode": "HEX", "interval_ms": 250})
    payload["snippets"] = [
        {"content": "温度读取", "mode": "ASCII", "line_ending": "\n"}
    ]

    saved = manager.save(payload)
    assert path.exists()
    assert list(tmp_path.glob("*.tmp")) == []
    raw_text = path.read_text(encoding="utf-8")
    assert "温度读取" in raw_text  # ensure_ascii=False，中文可读
    assert json.loads(raw_text) == saved

    loaded = ConfigManager(path).load()
    assert loaded == saved


def test_config_manager_corrupted_json_falls_back(tmp_path):
    path = tmp_path / "config.json"
    path.write_text("{ this is not valid json", encoding="utf-8")

    manager = ConfigManager(path)
    loaded = manager.load()
    assert loaded == default_config()
    assert manager.load_error is not None
    assert "读取配置文件失败" in manager.load_error


def test_config_manager_non_object_json_falls_back(tmp_path):
    path = tmp_path / "config.json"
    path.write_text('["COM1", "COM2"]', encoding="utf-8")

    manager = ConfigManager(path)
    assert manager.load() == default_config()
    assert manager.load_error == "配置文件顶层不是 JSON 对象"


def test_get_app_data_dir_respects_environment_override(monkeypatch, tmp_path):
    override = tmp_path / "custom-home"
    monkeypatch.setenv("SERIAL_ASSISTANT_HOME", str(override))
    assert get_app_data_dir() == override.resolve()
    assert get_log_path() == override.resolve() / "logs" / "serial-assistant.log"
    assert get_log_path(tmp_path) == tmp_path / "logs" / "serial-assistant.log"


def test_setup_logging_writes_rotating_file(tmp_path):
    log_path = tmp_path / "logs" / "serial-assistant.log"
    app_logger = logging.getLogger("serial_assistant")
    existing = [
        handler
        for handler in app_logger.handlers
        if getattr(handler, "_serial_assistant_file", False)
    ]
    try:
        configured_path = setup_logging(log_path)
        assert configured_path == log_path
        # 重复调用不会叠加 handler
        assert setup_logging(log_path) == log_path

        logging.getLogger("serial_assistant.test").info("日志写入测试-中文")
        for handler in app_logger.handlers:
            if getattr(handler, "_serial_assistant_file", False):
                handler.flush()
        assert "日志写入测试-中文" in log_path.read_text(encoding="utf-8")
        file_handlers = [
            handler
            for handler in app_logger.handlers
            if getattr(handler, "_serial_assistant_file", False)
        ]
        assert len(file_handlers) == 1
    finally:
        for handler in list(app_logger.handlers):
            if (
                getattr(handler, "_serial_assistant_file", False)
                and handler not in existing
            ):
                app_logger.removeHandler(handler)
                handler.close()
        if not existing:
            # 避免影响其他测试：去掉空 handler 列表或 NullHandler。
            for handler in list(app_logger.handlers):
                app_logger.removeHandler(handler)
                handler.close()
