# Точка входа для сборки (PyInstaller) и запуска без установки.
import os
import sys
import traceback


def _log_path():
    return os.path.join(os.path.expanduser("~"), "uRub.log")


if __name__ == "__main__":
    # без консоли (pythonw / собранная программа) ошибки пишем в ~/uRub.log
    if sys.stderr is None or sys.stdout is None:
        try:
            f = open(_log_path(), "a", encoding="utf-8", buffering=1)
            sys.stdout = sys.stdout or f
            sys.stderr = sys.stderr or f
        except Exception:
            pass
    try:
        if len(sys.argv) > 1 and sys.argv[1] in ("--serve", "--install-panel", "--remove-panel", "--check", "--version"):
            from jilo.cli import main
        else:
            from jilo.app import main
        sys.exit(main())
    except SystemExit:
        raise
    except Exception:
        try:
            with open(_log_path(), "a", encoding="utf-8") as f:
                f.write(traceback.format_exc() + "\n")
        except Exception:
            pass
        raise
