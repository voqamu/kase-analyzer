"""Тихое обновление отчёта по расписанию (задача Планировщика Windows «KASE - обновление отчёта»).

Делает то же, что run.py, но без окна и без открытия браузера. Что произошло, пишет в data/auto_update.log.
"""
import os
import sys
import traceback
from datetime import datetime
from pathlib import Path

BASE = Path(__file__).resolve().parent
LOG = BASE / "data" / "auto_update.log"
KEEP_LINES = 400


class LogWriter:
    """Пишет в журнал только законченные строки; счётчики вида «[12/488]», которые затирают друг друга, пропускает."""

    def __init__(self, file):
        self.file, self.buf = file, ""

    def write(self, text):
        self.buf += text
        *lines, self.buf = self.buf.split("\n")
        for line in lines:
            line = line.split("\r")[-1].rstrip()
            if line:
                self.file.write(f"{datetime.now():%H:%M:%S} {line}\n")
        self.file.flush()

    def flush(self):
        self.file.flush()


def main() -> int:
    os.chdir(BASE)
    LOG.parent.mkdir(parents=True, exist_ok=True)
    old = LOG.read_text(encoding="utf-8").splitlines()[-KEEP_LINES:] if LOG.exists() else []
    with LOG.open("w", encoding="utf-8") as f:
        f.write("\n".join(old + ["", f"=== {datetime.now():%d.%m.%Y %H:%M} обновление по расписанию"]) + "\n")
        sys.stdout = sys.stderr = LogWriter(f)
        sys.argv = ["run.py"]
        try:
            import run
            run.main()
            print("УСПЕХ")
            try:  # сайт — дополнение: если отправка не удалась, отчёт на компьютере всё равно обновлён
                import publish
                print(f"Сайт: {publish.publish()}")
            except Exception as e:
                print(f"  ! сайт не обновлён: {e}")
            return 0
        except BaseException:  # окна нет, поэтому любая ошибка должна попасть в журнал
            traceback.print_exc()
            print("ОШИБКА: отчёт не обновлён, остался прежний")
            return 1
        finally:  # журнал сейчас закроется: Python не должен писать в него при выходе, иначе задача вернёт код 120
            sys.stdout = sys.stderr = None


if __name__ == "__main__":
    sys.exit(main())
