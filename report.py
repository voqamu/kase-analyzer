"""Сборка самодостаточной HTML-страницы (данные встраиваются в файл, интернет для просмотра не нужен).

build()     — собирает страницу того вида, что выбран в config.PAGE; если новая не собралась, делает прежнюю, чтобы отчёт всё равно обновился;
build_web() — новая страница из папки web: каркас, стили, расчёты, движок и экраны (устройство описано в web/README.md);
build_old() — прежняя страница из template.html.
"""
from __future__ import annotations

import html as _html
import json
import math
import re

import config

TEMPLATE = config.BASE_DIR / "template.html"
WEB_DIR = config.BASE_DIR / "web"
SCREENS = ("home", "stocks", "stock", "bonds", "bond", "portfolio", "check", "whatif")


def _clean(o):
    if isinstance(o, float):
        return None if math.isnan(o) or math.isinf(o) else round(o, 6)
    if isinstance(o, dict):
        return {k: _clean(v) for k, v in o.items() if not k.startswith("_")}
    if isinstance(o, (list, tuple)):
        return [_clean(v) for v in o]
    if hasattr(o, "item"):  # numpy-скаляры
        return _clean(o.item())
    return o


def _payload(result: dict) -> str:
    payload = json.dumps(_clean(result), ensure_ascii=False, separators=(",", ":"))
    return payload.replace("</", "<\\/").replace("<!--", "\\u003c!--")  # иначе текст из данных мог бы закрыть <script>


def _write(path, html: str) -> str:
    tmp = path.with_suffix(".tmp")
    tmp.write_text(html, encoding="utf-8")
    tmp.replace(path)  # замена целиком: если компьютер выключат посреди записи, останется прежний отчёт
    return str(path)


def build(result: dict, path=config.REPORT_PATH) -> str:
    if config.PAGE != "old":
        try:
            return build_web(result, path)
        except (OSError, ValueError) as e:  # файл из папки web удалён, испорчен или не читается
            print(f"  ! новая страница не собралась ({type(e).__name__}: {e}), делаю прежнюю")
    return build_old(result, path)


def build_old(result: dict, path=config.REPORT_PATH) -> str:
    html = TEMPLATE.read_text(encoding="utf-8").replace("/*__DATA__*/null", _payload(result), 1)
    return _write(path, html)


def _screen(name: str, web) -> tuple[str, str, str] | None:
    """Экран из web/screens/имя.html → (стиль, разметка, скрипт). Нет файла или он испорчен — None: движок покажет вместо него сообщение."""
    path = web / "screens" / f"{name}.html"
    try:
        text = path.read_text(encoding="utf-8-sig")
    except (OSError, ValueError) as e:
        print(f"  ! экран {name}: файла нет или он не читается ({type(e).__name__}), раздел останется пустым")
        return None
    title = re.search(r"<title>(.*?)</title>", text, re.S)
    script = re.search(r"<script\b[^>]*>(.*)</script>", text, re.S)
    if not script or "class Component" not in script.group(1) or "</script" in script.group(1):
        print(f"  ! экран {name}: нет ровно одного <script> с классом Component, раздел останется пустым")
        return None
    css = "\n".join(re.findall(r"<style\b[^>]*>(.*?)</style>", text, re.S)).strip()
    if css.count("{") != css.count("}"):
        print(f"  ! экран {name}: в <style> не закрыта скобка, стили экрана пропущены")
        css = ""
    body = text[:script.start()] + text[script.end():]
    body = re.sub(r"<title>.*?</title>", "", body, count=1, flags=re.S)  # только название экрана: <title> внутри рисунков — подсказки
    body = re.sub(r"<style\b[^>]*>.*?</style>|<!--.*?-->", "", body, flags=re.S).strip()
    return (f'<style>[data-screen="{name}"]{{\n{css}\n}}</style>' if css else "",
            f'<script type="text/plain" id="screen-{name}">{body}</script>',
            f"<script>KASE.screen({json.dumps(name)}, {json.dumps(_html.unescape(title.group(1).strip()) if title else '', ensure_ascii=False)}, "
            f"(DCLogic) => {{\n{script.group(1).strip()}\nreturn Component;\n}});</script>")


def build_web(result: dict, path=config.REPORT_PATH, web=WEB_DIR) -> str:
    """Новая страница: собирает папку web в один файл. Экраны, которых нет в папке, пропускаются."""
    read = lambda name: (web / name).read_text(encoding="utf-8-sig")
    found = {n: _screen(n, web) for n in SCREENS}
    if not found["home"]:
        raise ValueError("нет главного экрана (screens/home.html)")
    screens = [s for s in found.values() if s]
    parts = {
        "/*__STYLE__*/": read("style.css"),
        "<!--__SCREEN_STYLES__-->": "\n".join(s[0] for s in screens if s[0]),
        "<!--__SCREENS__-->": "\n".join(s[1] for s in screens),
        "/*__DATA__*/null": _payload(result),
        "/*__CORE__*/": read("core.js"),
        "/*__RUNTIME__*/": read("runtime.js"),
        "<!--__SCREEN_SCRIPTS__-->": "\n".join(s[2] for s in screens),
    }
    # одним проходом: метки, которые случайно встретятся внутри данных или кода, не заменяются
    for name, key in (("core.js", "/*__CORE__*/"), ("runtime.js", "/*__RUNTIME__*/")):
        if not parts[key].rstrip().endswith("// конец файла"):  # по этой метке видно, что файл не обрезан
            raise ValueError(f"файл {name} пуст или обрезан")
    shell = read("shell.html")
    lost = [k for k in parts if k not in shell]
    if lost:
        raise ValueError("в shell.html нет меток: " + ", ".join(lost))
    html = re.sub("|".join(re.escape(k) for k in parts), lambda m: parts[m.group(0)], shell)
    return _write(path, html)
