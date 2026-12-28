"""Загрузка данных с сайта KASE: список акций, история цен, дивиденды, капитализация.

Использует те же JSON-эндпоинты, что и сам сайт kase.kz. Ответы кешируются в data/cache,
поэтому повторный запуск в течение CACHE_MAX_AGE_HOURS не ходит в сеть.
"""
from __future__ import annotations

import json
import time
from datetime import datetime, timezone
from urllib.parse import quote

import requests

import config

_session = requests.Session()
_session.headers["User-Agent"] = config.USER_AGENT
_last_request = 0.0


def _get_json(url: str, cache_name: str, max_age_h: float = config.CACHE_MAX_AGE_HOURS, retries: int = 3):
    global _last_request
    path = config.CACHE_DIR / cache_name
    if path.exists() and (time.time() - path.stat().st_mtime) < max_age_h * 3600:
        return json.loads(path.read_text(encoding="utf-8"))

    for attempt in range(retries):
        wait = config.REQUEST_PAUSE_SEC - (time.time() - _last_request)
        if wait > 0:
            time.sleep(wait)
        try:
            _last_request = time.time()
            r = _session.get(url, timeout=120)
            if r.status_code == 404:
                data = None
                break
            r.raise_for_status()
            data = r.json()
            break
        except (requests.RequestException, ValueError) as e:
            if attempt == retries - 1:
                if path.exists():  # сеть недоступна — используем устаревший кеш
                    print(f"  ! {url}: {e}; беру старые данные из кеша")
                    return json.loads(path.read_text(encoding="utf-8"))
                raise
            time.sleep(2 * (attempt + 1))

    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    return data


def _safe(code: str) -> str:
    return "".join(c if c.isalnum() or c in "_-" else "_" for c in code)


# ---------------------------------------------------------------- список бумаг

def fetch_instruments() -> list[dict]:
    """Все торгуемые сейчас акции (основная и альтернативная площадки, нелистинговые, депозитарные расписки,
    KASE Global), а также паи инвестфондов и ETF."""
    allsec = _get_json(f"{config.KASE}/api/instruments/securities", "securities.json")
    out = []
    for x in allsec:
        if x.get("sec_type") not in ("share", "dept", "mif"):
            continue
        t = x.get("ticker")
        if not t:
            continue  # без тикера — бумаги, исключённые из торгов
        non_list = bool(t.get("non_list")) or t.get("ticker_category") == "non_list"
        if not x.get("board_ru") and not non_list:
            continue  # без площадки и не в секторе нелистинговых бумаг — служебные коды
        fin = x.get("fin_sec_ru") or ""
        is_fund = x["sec_type"] == "mif"
        if is_fund and fin == "KASE Global":
            segment = "ETF (KASE Global)"
        elif is_fund:
            segment = "Паи и ETF фондов РК"
        elif non_list:
            segment = "Нелистинговые"
        elif fin == "KASE Global":
            segment = "KASE Global"
        elif x["sec_type"] == "dept":
            segment = "Депозитарные расписки"
        elif x["board_ru"] == "основная":
            segment = "Основная площадка"
        elif x["board_ru"] == "альтернативная":
            segment = "Альтернативная площадка"
        else:
            segment = x["board_ru"].capitalize()
        out.append({
            "code": x["code"],
            "name": (x.get("org_short_name_ru") or x.get("org_name_ru") or x["code"]).strip(),
            "full_name": (x.get("org_name_ru") or "").strip(),
            "name_en": x.get("org_short_name_en") or "",
            "segment": segment,
            "asset_class": "Фонды" if is_fund else "Акции",
            "kind": x.get("subcategory_name_ru") or (t.get("typesec_ru") or ""),
            "isin": t.get("nin") or "",
            "currency": x.get("currency_type") or "KZT",
            "last_price": x.get("price"),
            "last_trade": x.get("date0"),
            "in_kase_index": bool(t.get("is_index_kase")),
            "liquid_class": x.get("liquid_class"),
            "sec_type": x["sec_type"],
            "org_code": x.get("org_code") or "",
        })
    out.sort(key=lambda r: r["code"])
    return out


# ---------------------------------------------------------------- по одной бумаге

def fetch_history(code: str) -> dict | None:
    """Дневные свечи (t, o, h, l, c, v) — тот же источник, что у графика на сайте. v — оборот в валюте торгов."""
    start = int(datetime.fromisoformat(config.HISTORY_FROM).replace(tzinfo=timezone.utc).timestamp())
    end = int(time.time()) + 86400
    url = (f"{config.KASE}/tv-charts/securities/history?symbol={quote('ALL:' + code)}"
           f"&resolution=1D&from={start}&to={end}&countback=20000&chart_language_code=ru")
    data = _get_json(url, f"history/{_safe(code)}.json")
    if not data or data.get("s") != "ok" or not data.get("t"):
        return None
    return data


def fetch_dividends(code: str) -> list[dict]:
    data = _get_json(f"{config.KASE}/api/instruments/shares/{quote(code)}/dividends",
                     f"dividends/{_safe(code)}.json", max_age_h=72)
    return data or []


def fetch_details(code: str) -> dict:
    data = _get_json(f"{config.KASE}/api/instruments/shares/{quote(code)}",
                     f"details/{_safe(code)}.json")
    if not isinstance(data, dict):
        return {}
    ch = data.get("characteristics") or {}
    return {"market_cap": data.get("capit"), "shares_out": ch.get("market_number")}


def fetch_financials(org_code: str) -> list[dict]:
    """Сводная отчётность эмитента по кварталам (прибыль, капитал, выручка, обязательства). Нет данных — пустой список."""
    try:
        data = _get_json(f"{config.KASE}/api/companies/fin-data/{quote(org_code)}/",
                         f"financials/{_safe(org_code)}.json", max_age_h=72)
    except requests.RequestException as e:
        print(f"\n  ! отчётность {org_code}: {e}")
        return []
    return data if isinstance(data, list) else []


def fetch_fund_details(code: str) -> dict:
    """Характеристики пая/ETF: полное название фонда, тип, управляющая компания."""
    data = _get_json(f"{config.KASE}/api/instruments/mifs/{quote(code)}/characteristics",
                     f"funds/{_safe(code)}.json", max_age_h=72)
    if not isinstance(data, dict):
        return {}
    by_label = {v.get("label"): v.get("value") for v in data.values() if isinstance(v, dict)}
    return {
        "fund_name": by_label.get("Полное наименование фонда") or "",
        "fund_type": by_label.get("Тип фонда") or "",
        "fund_manager": by_label.get("Управляющая компания") or "",
    }


def fetch_usdkzt(years: int = 7) -> dict:
    """Официальный курс доллара Нацбанка РК по пятницам за последние `years` лет (на KASE история курса
    в графиках обрывается в 2015 г.). Прошлые курсы не меняются, поэтому кешируются навсегда."""
    import re
    from datetime import date as _date, timedelta as _td
    path = config.CACHE_DIR.parent / "fx_usdkzt.json"  # вне cache/, чтобы --refresh его не стирал
    rates: dict[str, float] = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    today = _date.today()
    d = today - _td(days=365 * years)
    d += _td(days=(4 - d.weekday()) % 7)  # ближайшая пятница
    wanted = set()
    while d <= today:
        wanted.add(d)
        d += _td(days=7)
    # за последние ~13 месяцев — каждый день (для точного расчёта «если бы вложил год назад»)
    for k in range(0, 400):
        wanted.add(today - _td(days=k))
    wanted = sorted(wanted)
    missing = [x for x in wanted if x.isoformat() not in rates or x == today]
    if missing:
        print(f"  курс доллара (Нацбанк РК): загружаю {len(missing)} дат...")
    for i, day in enumerate(missing, 1):
        try:
            time.sleep(0.15)
            r = _session.get(f"https://nationalbank.kz/rss/get_rates.cfm?fdate={day.strftime('%d.%m.%Y')}", timeout=60)
            m = re.search(r"<title>USD</title>\s*<description>([\d.]+)</description>", r.text)
            if m:
                rates[day.isoformat()] = float(m.group(1))
        except requests.RequestException as e:
            print(f"  ! курс на {day}: {e}")
        if i % 25 == 0:
            print(f"    {i}/{len(missing)}", end="\r", flush=True)
            path.write_text(json.dumps(rates), encoding="utf-8")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(rates), encoding="utf-8")
    return dict(sorted(rates.items()))


def fetch_tonia() -> dict | None:
    """История TONIA (ставка овернайт-репо в тенге, % годовых) — ориентир доходности денег без риска."""
    start = int(datetime.fromisoformat(config.HISTORY_FROM).replace(tzinfo=timezone.utc).timestamp())
    end = int(time.time()) + 86400
    try:
        data = _get_json(f"{config.KASE}/tv-charts/indicators/history?symbol=TONIA&resolution=1D"
                         f"&from={start}&to={end}&countback=20000", "tonia_history.json")
        return data if data and data.get("s") == "ok" and data.get("c") else None
    except Exception as e:  # noqa: BLE001
        print(f"  ! TONIA не получена ({e}), беру {config.RISK_FREE_KZT_FALLBACK}%")
        return None


def fetch_kase_index() -> dict | None:
    start = int(datetime.fromisoformat(config.HISTORY_FROM).replace(tzinfo=timezone.utc).timestamp())
    end = int(time.time()) + 86400
    data = _get_json(f"{config.KASE}/tv-charts/indicators/history?symbol=INDEX_KASE&resolution=1D"
                     f"&from={start}&to={end}&countback=20000", "index_kase.json")
    return data if data and data.get("s") == "ok" else None


def fetch_all() -> dict:
    print("Загружаю список бумаг KASE...")
    instruments = fetch_instruments()
    n_funds = sum(1 for i in instruments if i["asset_class"] == "Фонды")
    print(f"  найдено акций и расписок: {len(instruments) - n_funds}, паёв и ETF: {n_funds}")
    tonia = fetch_tonia()
    rf_kzt = float(tonia["c"][-1]) if tonia else config.RISK_FREE_KZT_FALLBACK
    index = fetch_kase_index()
    usdkzt = fetch_usdkzt()

    financials: dict[str, list] = {}  # по эмитенту: у обыкновенных, привилегированных акций и расписок отчётность одна
    for i, ins in enumerate(instruments, 1):
        code = ins["code"]
        print(f"  [{i}/{len(instruments)}] {code}", end="\r", flush=True)
        ins["history"] = fetch_history(code)
        ins["dividends"] = []
        ins["market_cap"] = None
        if ins["sec_type"] == "share" and ins["segment"] != "KASE Global":
            ins["dividends"] = fetch_dividends(code)
            ins.update(fetch_details(code))
        elif ins["sec_type"] == "mif":
            ins.update(fetch_fund_details(code))
        org = ins["org_code"]
        if org and ins["asset_class"] == "Акции" and ins["segment"] != "KASE Global" and org not in financials:
            financials[org] = fetch_financials(org)
    print()
    return {"instruments": instruments, "rf_kzt": rf_kzt, "rf_usd": config.RISK_FREE_USD, "tonia": tonia, "usdkzt": usdkzt,
            "financials": financials,
            "index": index, "fetched_at": datetime.now().isoformat(timespec="minutes")}


if __name__ == "__main__":
    d = fetch_all()
    have = sum(1 for x in d["instruments"] if x["history"])
    print(f"С историей цен: {have} из {len(d['instruments'])}; TONIA = {d['rf_kzt']}%")
