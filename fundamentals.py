"""Показатели из отчётности эмитентов KASE: P/E, P/B, рентабельность капитала, рост прибыли.

Источник: /api/companies/fin-data/<код эмитента>/ — сводные цифры отчётности, которые публикует сама биржа.
change_date — дата, НА которую составлен отчёт: '2026-10-01' = за 9 месяцев 2026 г., '2026-01-01' = за весь 2025 г.
Прибыль и выручка — нарастающим итогом с начала года, поэтому прибыль за последние 12 месяцев считается так:
    с начала этого года + весь прошлый год − тот же период прошлого года.
"""
from __future__ import annotations

from datetime import date

UNITS = {"thnd": 1e3, "mln": 1e6, "bln": 1e9}
MAX_REPORT_AGE_DAYS = 456      # отчёт старше ~15 месяцев не используем
MAX_PRICE_AGE_DAYS = 90        # цена старше — P/E и P/B по ней обманчивы
MIN_TRADE_DAYS = 5             # меньше дней со сделками за год — цена случайна
PERIODS = {1: "год", 4: "3 месяца", 7: "6 месяцев", 10: "9 месяцев"}


def _num(x) -> float | None:
    return float(x) if isinstance(x, (int, float)) and not isinstance(x, bool) else None


def parse_reports(raw: list[dict] | None) -> dict[date, dict]:
    """{дата отчёта: {profit, equity, revenue, liabilities, assets, audited}} в тенге. Только стандартные квартальные даты."""
    out: dict[date, dict] = {}
    for x in raw or []:
        if not isinstance(x, dict) or x.get("currency") != "KZT" or x.get("units") not in UNITS:
            continue
        try:
            d = date.fromisoformat(str(x.get("change_date"))[:10])
        except ValueError:
            continue
        if d.day != 1 or d.month not in PERIODS:
            continue
        u = UNITS[x["units"]]
        rec = {k: (v * u if (v := _num(x.get(src))) is not None else None) for k, src in (
            ("profit", "net_profit"), ("equity", "own_capital"), ("revenue", "volume_sale"),
            ("liabilities", "total_liabilities"), ("assets", "aggregate_assets"))}
        rec["audited"] = x.get("audited")
        old = out.get(d)  # дубль за ту же дату: берём аудированный или более полный вариант
        if old is None or (rec["audited"] is True and old["audited"] is not True) or \
                sum(v is None for v in rec.values()) < sum(v is None for v in old.values()):
            out[d] = rec
    return out


def ttm(reps: dict[date, dict], d: date, key: str) -> float | None:
    """Показатель за 12 месяцев, закончившихся на дату d."""
    cur = reps.get(d, {}).get(key)
    if cur is None or d.month == 1:
        return cur
    fy = reps.get(date(d.year, 1, 1), {}).get(key)
    same = reps.get(date(d.year - 1, d.month, 1), {}).get(key)
    return cur + fy - same if fy is not None and same is not None else None


def suspicious_quarter(reps: dict[date, dict], d: date) -> bool:
    """Похоже ли, что прибыль за период до d на сайте KASE ошибочна (пример: Банк ЦентрКредит, 9 месяцев 2025 г.).
    Признаки должны совпасть: квартал до d и следующий резко отличаются по прибыли, а капитал при этом менялся ровно,
    то есть «недостающая» в одном квартале прибыль всплывает в другом."""
    if d.month == 1:
        return False
    prev = date(d.year, d.month - 3, 1)
    nxt = date(d.year + (d.month == 10), d.month % 12 + 3 if d.month != 10 else 1, 1)
    a, b, c = reps.get(prev), reps.get(d), reps.get(nxt)
    fy = reps.get(date(d.year + 1, 1, 1))
    if not (a and b and c) or any(x[k] is None for x in (a, b, c) for k in ("profit", "equity")):
        return False
    q1 = b["profit"] - (0 if prev.month == 1 else a["profit"])
    q2 = c["profit"] - b["profit"]
    r1, r2 = (b["equity"] - a["equity"]) - q1, (c["equity"] - b["equity"]) - q2
    avg = abs(fy["profit"]) / 4 if fy and fy["profit"] else (abs(q1) + abs(q2)) / 2
    return (abs(q1 - q2) > 0.8 * avg and min(abs(r1), abs(r2)) > 0.5 * avg and r1 * r2 < 0
            and r1 * (q2 - q1) > 0 and abs((q1 + r1) - (q2 + r2)) < 0.35 * abs(q1 - q2))


def fix_equity(reps: dict[date, dict]) -> set[date]:
    """Сверяет капитал с «активы минус обязательства». Если они расходятся, берёт то число, которое ближе к прошлому отчёту."""
    bad = set()
    prev = None
    for d in sorted(reps):
        r = reps[d]
        if r["equity"] is not None and r["assets"] and r["liabilities"] is not None:
            alt = r["assets"] - r["liabilities"]
            if abs(r["equity"] - alt) > 0.05 * abs(r["assets"]):
                near = [v for v in (r["equity"], alt) if prev and abs(v - prev) <= 0.25 * abs(prev)]
                r["equity"] = near[0] if len(near) == 1 else None
                if r["equity"] is None:
                    bad.add(d)
        prev = r["equity"] if r["equity"] is not None else prev
    return bad


def period_label(d: date) -> str:
    return f"за {d.year - 1} год" if d.month == 1 else f"за {PERIODS[d.month]} {d.year} года"


def company(raw: list[dict] | None, today: date) -> dict:
    """Показатели компании, не зависящие от цены акции. Если посчитать нельзя — None, а в note причина."""
    empty = {k: None for k in ("pe", "pb", "roe", "profit_growth", "leverage", "earn_yield", "profit_ttm", "profit_prev", "equity")}
    reps = parse_reports(raw)
    if not reps:
        note = ("отчётность этой компании на сайте KASE — не в тенге, показатели пока не считаются" if raw
                else "KASE не публикует отчётность этой компании")
        return {**empty, "note": note}
    bad_equity = fix_equity(reps)
    d = max(reps)
    out = {**empty, "report_date": d.isoformat(), "period": period_label(d), "audited": reps[d]["audited"] is True, "note": None}
    years = [y for y in sorted(reps) if y.month == 1][-5:]  # годовая история — для таблицы в карточке
    out["years"] = [{"year": y.year - 1, "profit": reps[y]["profit"], "equity": reps[y]["equity"]} for y in years]
    if (today - d).days > MAX_REPORT_AGE_DAYS:
        out["note"] = (f"в сводной таблице KASE последние данные — {period_label(d)}, они устарели, поэтому показатели не считаются. "
                       "Свежие отчёты смотрите на сайте компании")
        return out

    same = date(d.year - 1, d.month, 1)
    p, basis = ttm(reps, d, "profit"), d
    wrong = suspicious_quarter(reps, same)
    if p is None or wrong:  # не хватает отчёта или он ошибочный — берём последний полный год, если он не старый
        fy = [y for y in reps if y.month == 1 and reps[y]["profit"] is not None and (today - y).days <= MAX_REPORT_AGE_DAYS]
        p, basis = (reps[max(fy)]["profit"], max(fy)) if fy else (None, d)
        if wrong:
            out["note"] = (f"прибыль {period_label(same)} на сайте KASE похожа на ошибочную, "
                           f"поэтому показатели посчитаны {period_label(basis)}")
    prev_d = date(basis.year - 1, basis.month, 1)
    prev_ok = basis.month == 1 or not suspicious_quarter(reps, date(prev_d.year - 1, prev_d.month, 1))
    p_prev = ttm(reps, prev_d, "profit") if prev_ok else None
    eq, eq_b, eq_prev = reps[d]["equity"], reps[basis]["equity"], reps.get(prev_d, {}).get("equity")
    out.update({"profit_ttm": p, "profit_prev": p_prev, "equity": eq,
                "basis": "за последние 12 месяцев" if basis == d and d.month != 1 else period_label(basis)})
    if d in bad_equity:
        out["note"] = "капитал в последнем отчёте на сайте KASE не сходится с активами и обязательствами: P/B и ROE не считаются"
    elif eq and eq_prev and eq > 0 and eq_prev > 0 and not 1 / 8 < eq / eq_prev < 8:
        out.update({**empty, "note": "в отчётности на сайте KASE резкий скачок капитала — вероятно, ошибка единиц, показатели не считаются"})
        return out
    if p is not None and eq_b is not None and eq_b > 0:
        out["roe"] = p / ((eq_b + eq_prev) / 2 if eq_prev and eq_prev > 0 else eq_b)
    if p is not None and p > 0 and p_prev is not None and p_prev > 0:  # смену прибыли на убыток процентами не выразить
        out["profit_growth"] = p / p_prev - 1
    if eq is not None and eq > 0 and reps[d]["liabilities"] is not None:
        out["leverage"] = reps[d]["liabilities"] / eq
    if eq is not None and eq <= 0:
        out["note"] = "капитал отрицательный: долгов больше, чем активов"
    return out


def value_share(comp: dict, price: float | None, shares: float | None, age_days: int | None, trade_days: int | None) -> dict:
    """P/E и P/B для конкретной бумаги: её цена против прибыли и капитала на одну акцию (все виды акций вместе)."""
    out = dict(comp)
    if not comp.get("report_date") or (comp["profit_ttm"] is None and comp["equity"] is None):
        return out
    if not shares or not price:
        why = "KASE не публикует цену или число акций"
    elif age_days is None or age_days > MAX_PRICE_AGE_DAYS or (trade_days or 0) < MIN_TRADE_DAYS:
        why = "сделок по бумаге почти нет, её цена устарела или случайна"
    else:
        why = None
    p, eq = comp["profit_ttm"], comp["equity"]
    if why is None:
        cap = price * shares
        if p is not None:
            out["earn_yield"] = p / cap
            if p > 0:
                out["pe"] = cap / p
        if eq is not None and eq > 0:
            out["pb"] = cap / eq
    out["pe_note"] = None if out["pe"] is not None else why or (
        f"убыток {comp['basis']}: P/E не имеет смысла" if p is not None and p <= 0 else "нет данных о прибыли")
    out["pb_note"] = None if out["pb"] is not None else why or (
        "капитал отрицательный" if eq is not None and eq <= 0 else "нет данных о капитале")
    return out
