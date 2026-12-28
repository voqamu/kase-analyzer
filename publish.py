"""Отправка готовой страницы на сайт GitHub Pages.

  python publish.py --connect https://github.com/ИМЯ/РЕПОЗИТОРИЙ.git   — подключить сайт (один раз)
  python publish.py                                                    — отправить нынешний report.html

Сайт лежит в отдельной ветке gh-pages, её копия — в папке .site рядом с программой. Пока сайт не подключён,
ничего никуда не отправляется. Отключить: удалить папку .site (сам сайт на GitHub при этом останется).
После подключения auto_update.py отправляет страницу сам, после каждого удачного обновления.
"""
import argparse
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import config

SITE = config.BASE_DIR / ".site"
BRANCH = "gh-pages"
MIN_BYTES = 1_000_000  # страница с данными весит около 5 МБ; намного меньше — значит, собралась без данных


class PublishError(Exception):
    """Отправлять нельзя или не получилось; текст понятен человеку."""


def _git(*args, ok=(0,), ask=False):
    """Команда git в папке сайта. ask=False: без окон и вопросов — по расписанию отвечать на них некому."""
    exe = shutil.which("git") or str(Path(os.environ.get("LOCALAPPDATA", "")) / "Programs/MinGit/cmd/git.exe")
    env = dict(os.environ, GIT_TERMINAL_PROMPT="0")
    if not ask:
        env["GCM_INTERACTIVE"] = "never"
    try:
        r = subprocess.run([exe, *args], cwd=SITE, env=env, stdin=subprocess.DEVNULL, capture_output=True, text=True, encoding="utf-8",
                           errors="replace", timeout=600, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except FileNotFoundError:
        raise PublishError("не найдена программа git") from None
    except subprocess.TimeoutExpired:
        raise PublishError(f"git {args[0]} не ответил за 10 минут") from None
    if r.returncode not in ok:
        raise PublishError(f"git {args[0]}: {(r.stderr or r.stdout).strip()[-500:]}")
    return r


def check(html: str) -> None:
    """Последняя проверка перед отправкой: страница целая и в ней нет путей и имени с этого компьютера."""
    if len(html.encode("utf-8")) < MIN_BYTES or not html.rstrip().endswith("</html>"):
        raise PublishError("страница пустая или обрезана")
    if '"stocks":[{' not in html:
        raise PublishError("в странице нет данных по акциям")
    if re.search(r"[A-Za-z]:(\\\\|\\|/)+Users\b", html) or str(Path.home()) in html:
        raise PublishError("в страницу попал путь с этого компьютера")


def connect(url: str) -> None:
    m = re.fullmatch(r"https://github\.com/([\w-]+)/([\w.-]+?)(\.git)?/?", url)
    if not m:
        raise PublishError("нужен адрес вида https://github.com/имя/репозиторий.git")
    _setup(f"https://github.com/{m[1]}/{m[2]}.git", m[1])


def _setup(url: str, user: str) -> None:
    if (SITE / ".git").exists():
        raise PublishError("сайт уже подключён (папка .site)")
    SITE.mkdir(exist_ok=True)
    _git("init", "-q", "-b", BRANCH)
    _git("config", "user.name", user)
    _git("config", "user.email", f"{user}@users.noreply.github.com")  # настоящая почта в истории не видна
    _git("config", "core.autocrlf", "false")
    _git("remote", "add", "origin", url)
    if _git("ls-remote", "--exit-code", "--heads", "origin", BRANCH, ok=(0, 2), ask=True).returncode == 0:
        _git("fetch", "-q", "origin", BRANCH, ask=True)  # сайт уже был: продолжаем его историю
        _git("reset", "-q", "--hard", "FETCH_HEAD")


def publish(ask=False) -> str:
    """Отправить report.html. Возвращает строку для журнала, при неудаче — PublishError."""
    if not (SITE / ".git").exists():
        return "сайт не подключён, отправлять некуда"
    try:
        html = config.REPORT_PATH.read_text(encoding="utf-8")
    except OSError as e:
        raise PublishError(f"report.html не читается ({type(e).__name__})") from None
    check(html)
    (SITE / "index.html").write_text(html, encoding="utf-8", newline="\n")
    (SITE / ".nojekyll").write_text("", encoding="utf-8")  # GitHub отдаёт файлы как есть
    _git("add", "index.html", ".nojekyll")
    if _git("diff", "--cached", "--quiet", ok=(0, 1)).returncode:
        asof = re.search(r'"asof":"([\d-]+)"', html)
        _git("commit", "-q", "-m", f"Отчёт на {asof[1] if asof else 'новую дату'}")
    _git("push", "-q", "origin", BRANCH, ask=ask)  # и без новых изменений: вдруг прошлая отправка не дошла
    return "страница отправлена на сайт"


def main() -> int:
    p = argparse.ArgumentParser(description="Отправка страницы на GitHub Pages")
    p.add_argument("--connect", metavar="АДРЕС", help="подключить сайт к репозиторию GitHub")
    a = p.parse_args()
    try:
        if a.connect:
            connect(a.connect)
            print("Сайт подключён. Отправить страницу: python publish.py")
        else:
            print(publish(ask=True))
        return 0
    except PublishError as e:
        print(f"Не получилось: {e}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
