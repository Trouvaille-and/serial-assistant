"""允许通过 ``python -m serial_assistant`` 启动应用。"""

from .main import main

if __name__ == "__main__":
    raise SystemExit(main())
