"""Дневник прогнозов: при каждом обновлении сохраняет, что модель обещала, а позже сверяет с тем, что вышло.

Записи лежат в data/diary/ГГГГ-ММ-ДД.json, окончательные итоги — в data/diary/results. Это вне data/cache, поэтому --refresh их не стирает. Прошлые записи программа
никогда не меняет: повторный запуск в тот же день обновляет только сегодняшнюю.
В отличие от проверки на истории здесь видны и бумаги, которые потом ушли с биржи.
"""
from __future__ import annotations

import json
import time
from datetime import date, timedelta

import pandas as pd

import config

DIARY_DIR = config.DATA_DIR / "diary"
HORIZON_DAYS = 365        # на сколько вперёд сделан прогноз
MIN_DAYS = 28             # раньше подводить даже промежуточный итог бессмысленно
MIN_STOCKS = 20           # меньше прогнозов — данные загрузились с ошибкой, такую запись не сохраняем


def record(result: dict) -> dict:
    """Сохраняет сегодняшние прогнозы по акциям и фондам и снимок торгуемых облигаций."""
    stocks = [{"code": s["code"], "price": s["price"], "cur": s["currency"], "class": s["asset_class"],
               "p10": s["forecast"]["p10"], "p50": s["forecast"]["p50"], "p90": s["forecast"]["p90"],
               "beat": s["forecast"]["prob_beat_rf"], "signal": s["signal"], "score": s.get("score")}
              for s in result["stocks"] if s.get("eligible") and s.get("forecast")]
    bonds = [{"code": b["code"], "ex": b["exchange"], "dirty": b["dirty"], "ytm": b["ytm"], "risk": b["risk"], "best": b["best"]}
             for b in (result.get("bonds") or {}).get("rows", []) if b.get("tradable")]
    entry = {"date": result["asof"], "model": config.MODEL_VERSION, "rf_kzt": result["rf_kzt"], "rf_usd": result["rf_usd"],
             "stocks": stocks, "bonds": bonds}
    if len(stocks) >= MIN_STOCKS:
        DIARY_DIR.mkdir(parents=True, exist_ok=True)
        path = DIARY_DIR / f"{result['asof']}.json"
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(entry, ensure_ascii=False), encoding="utf-8")
        tmp.replace(path)  # замена целиком: прерванный запуск не испортит запись
    else:
        print(f"  ! дневник: прогнозов всего {len(stocks)}, запись не сохранена")
    return entry


def load() -> list[dict]:
    out = []
    for p in sorted(DIARY_DIR.glob("????-??-??.json")) if DIARY_DIR.exists() else []:
        try:
            out.append(json.loads(p.read_text(encoding="utf-8")))
        except (OSError, ValueError) as e:
            print(f"  ! дневник: не читается {p.name}: {e}")
    return out


def _close_at(close: pd.Series, when: pd.Timestamp, max_stale: int) -> float | None:
    sub = close.loc[:when]
    if sub.empty or (when - sub.index[-1]).days > max_stale:
        return None
    return float(sub.iloc[-1])


def _mean(xs: list) -> float | None:
    return sum(xs) / len(xs) if xs else None


def evaluate(entries: list[dict], series: dict[str, pd.Series], divs: dict[str, list], tonia: pd.Series | None,
             index: pd.Series | None, today: date, currency: dict[str, str] | None = None, save: bool = False) -> dict:
    """Итоги по записям (одна в месяц, чтобы частые обновления не раздували статистику).
    series — цены закрытия с поправкой на сплиты; доходность = рост цены + дивиденды, в валюте бумаги.
    Окончательный итог считается один раз и с save=True сохраняется: иначе бумага, ушедшая с биржи позже, исчезла бы из него задним числом."""
    monthly: dict[str, dict] = {}
    for e in entries:
        monthly.setdefault(e["date"][:7], e)
    rows, final = [], []
    for e in monthly.values():
        d0 = date.fromisoformat(e["date"])
        age = (today - d0).days
        if age < MIN_DAYS:
            continue
        d1 = min(today, d0 + timedelta(days=HORIZON_DAYS))
        done = age >= HORIZON_DAYS
        t0, t1 = pd.Timestamp(d0), pd.Timestamp(d1)
        saved = DIARY_DIR / "results" / f"{e['date']}.json"
        if done and saved.exists():
            res = json.loads(saved.read_text(encoding="utf-8"))
            rows.append(res["row"])
            final += res["got"]
            continue
        days = pd.Series(float(e["rf_kzt"]), index=pd.date_range(t0, t1 - pd.Timedelta(days=1)))
        if tonia is not None:
            days = tonia.reindex(days.index, method="ffill").fillna(e["rf_kzt"])
        deposit = float((1 + days / 100 / 365).prod() - 1)
        # та же планка, что была в прогнозе: ставка на день записи, простые проценты
        bar = {"KZT": e["rf_kzt"] / 100 * len(days) / 365, "USD": e["rf_usd"] / 100 * len(days) / 365}
        got, gone = [], []
        for s in e["stocks"]:
            close = series.get(s["code"])
            p0 = _close_at(close, t0, 90) if close is not None else None
            p1 = _close_at(close, t1, 90) if close is not None else None
            if not p0 or not p1 or (currency or {}).get(s["code"], s["cur"]) != s["cur"] or s["cur"] not in bar:
                gone.append(s["code"])  # ушла с биржи, перестала торговаться или сменила валюту цены
                continue
            dv = sum(float(x["per_share"]) for x in divs.get(s["code"], [])
                     if x.get("per_share") and x.get("fixation_date") and t0 < pd.Timestamp(x["fixation_date"][:10]) <= t1)
            r = (p1 + dv) / p0 - 1
            got.append({**s, "ret": r, "won": r > bar[s["cur"]]})
        ranked = sorted((g for g in got if g["score"] is not None), key=lambda g: -g["score"])
        k = len(ranked) // 3
        i0 = _close_at(index, t0, 30) if index is not None else None
        i1 = _close_at(index, t1, 30) if index is not None else None
        by = {}
        for sig in ("благоприятный", "нейтральный", "неблагоприятный"):
            g = [x for x in got if x["signal"] == sig]
            by[sig] = {"n": len(g), "ret": _mean([x["ret"] for x in g]), "won": _mean([float(x["won"]) for x in g])}
        row = {"date": e["date"], "until": d1.isoformat(), "days": (d1 - d0).days, "done": done, "n": len(got), "gone": gone,
                     "signals": by, "top": _mean([x["ret"] for x in ranked[:k]]), "low": _mean([x["ret"] for x in ranked[-k:]]) if k else None,
                     "index": i1 / i0 - 1 if i0 and i1 else None, "deposit": deposit}
        rows.append(row)
        if done:
            final += got
            if save:
                saved.parent.mkdir(parents=True, exist_ok=True)
                saved.write_text(json.dumps({"row": row, "got": got}, ensure_ascii=False), encoding="utf-8")
    return {
        "count": len(entries), "first": entries[0]["date"] if entries else None, "last": entries[-1]["date"] if entries else None,
        "first_final": (date.fromisoformat(entries[0]["date"]) + timedelta(days=HORIZON_DAYS)).isoformat() if entries else None,
        "first_interim": (date.fromisoformat(entries[0]["date"]) + timedelta(days=MIN_DAYS)).isoformat() if entries else None,
        "today_n": len(entries[-1]["stocks"]) if entries else 0,
        "rows": rows,
        "final": {"n": len(final), "gone": sum(len(r["gone"]) for r in rows if r["done"]), "hit": _mean([float(x["p10"] <= x["ret"] <= x["p90"]) for x in final]),
                  "below": _mean([float(x["ret"] < x["p10"]) for x in final]), "above": _mean([float(x["ret"] > x["p90"]) for x in final]),
                  "beat_said": _mean([x["beat"] for x in final]), "beat_was": _mean([float(x["won"]) for x in final])} if final else None,
    }


def update(result: dict) -> dict:
    listing = config.CACHE_DIR / "securities.json"
    if time.time() - listing.stat().st_mtime < (config.CACHE_MAX_AGE_HOURS + 1) * 3600:
        record(result)
    else:  # биржа была недоступна, расчёт сделан по старому кешу: такая запись исказила бы дневник
        print("  ! дневник: свежие данные не загрузились, запись не сделана")
    p = result["_diary_inputs"]
    return evaluate(load(), p["series"], p["divs"], p["tonia"], p["index"], date.fromisoformat(result["asof"]),
                    p["currency"], save=True)
