"""Расчёт метрик, вероятностного прогноза на год, рейтинга и проверки модели на истории.

Идея прогноза (честная, без «магии»):
  * Прошлая доходность акции — очень шумная оценка будущей. Поэтому ожидаемая доходность
    считается как взвешенное среднее: «что было у этой акции» и «что в среднем дают акции»
    (безрисковая ставка + премия за риск). Чем короче и волатильнее история, тем меньше вес прошлого.
  * Разброс исходов берётся из реальных недельных колебаний цены этой акции (бутстрэп),
    поэтому прогноз — это диапазон сценариев с вероятностями, а не одно число.
  * Модель проверяется на прошлом: как бы сработал рейтинг, если бы им пользовались последние годы.
"""
from __future__ import annotations

import bisect
import math
import re
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone

import numpy as np
import pandas as pd

import config
import fundamentals


# ============================================================ подготовка данных

@dataclass
class Series:
    daily: pd.DataFrame                 # index=date, columns: close, turnover
    weekly: pd.Series                   # недельные цены закрытия (пятница), с протяжкой
    notes: list[str] = field(default_factory=list)
    adj: list[tuple] = field(default_factory=list)  # (дата, k): цены до этой даты умножены на k (сплит или смена единицы котировки)


def _to_daily(hist: dict) -> pd.DataFrame:
    df = pd.DataFrame({
        "date": [datetime.fromtimestamp(t, tz=timezone.utc).date() for t in hist["t"]],
        "close": hist["c"],
        "turnover": hist.get("v") or [0.0] * len(hist["t"]),
    })
    df = df[(df["close"] > 0) & df["close"].notna()]
    df = df.groupby("date", as_index=True).last().sort_index()
    df.index = pd.to_datetime(df.index)
    return df


_NICE = sorted({float(n) for n in (2, 3, 4, 5, 10, 20, 25, 50, 100, 200, 500, 1000, 10000)}
               | {1 / n for n in (2, 3, 4, 5, 10, 20, 25, 50, 100, 200, 500, 1000, 10000)})


def _snap_ratio(rr: float, tol: float = 0.06) -> float | None:
    """Ближайший «круглый» коэффициент сплита (2, 1/10, 1/1000…), если rr отличается от него не больше чем на tol (в логах)."""
    best = min(_NICE, key=lambda k: abs(math.log(rr / k)))
    return best if abs(math.log(rr / best)) < tol else None


def clean_series(hist: dict, snap_tol: float = 0.06) -> Series | None:
    """snap_tol — допуск округления коэффициента сплита. Для акций шире (сплиты почти всегда «круглые»,
    а редкие сделки вокруг даты сплита искажают измеренный коэффициент); для фондов уже — у них смена
    котировки с тенге на доллары даёт «некруглый» коэффициент, равный курсу."""
    df = _to_daily(hist)
    if df.empty:
        return None
    notes: list[str] = []

    # 0) после перерыва в торгах больше года старые цены несопоставимы с новыми — отбрасываем их
    gaps = df.index.to_series().diff().dt.days
    long_gaps = gaps[gaps > 365]
    if not long_gaps.empty:
        restart = long_gaps.index[-1]
        df = df.loc[restart:]
        notes.append(f"торги возобновились {restart.strftime('%d.%m.%Y')} после перерыва "
                     f"{int(long_gaps.iloc[-1] / 365.25 * 12)} мес.; более ранняя история не используется")
    c = df["close"].to_numpy(dtype=float).copy()

    # 1) «выбросы»: 1–3 сделки подряд по странной цене, после которых цена вернулась на прежний уровень.
    #    Отклонение ≥50% с возвратом в пределах 15% или отклонение ≥25% с возвратом в пределах 7%.
    rules = [(math.log(1.5), math.log(1.15)), (math.log(1.25), math.log(1.07))]
    keep = np.ones(len(c), dtype=bool)
    i = 1
    while i < len(c) - 1:
        a = c[i - 1]
        up = c[i] > a
        dropped = False
        for dev, tol in rules:
            if dropped or abs(math.log(c[i] / a)) <= dev:
                continue
            for k in range(1, 4):
                if i + k >= len(c):
                    break
                run = c[i:i + k]
                if not all((x > a) == up and abs(math.log(x / a)) > dev for x in run):
                    break
                if abs(math.log(c[i + k] / a)) < tol:
                    keep[i:i + k] = False
                    i += k
                    dropped = True
                    break
        if not dropped:
            i += 1
    if (~keep).sum():
        notes.append(f"убрано разовых сделок по аномальной цене: {(~keep).sum()}")
    df = df[keep]
    c = df["close"].to_numpy(dtype=float).copy()
    dates = df.index

    adj: list[tuple] = []
    # 2) вероятные сплиты, консолидации и смены единицы котировки: цена скачком меняется и остаётся на новом уровне
    for i in range(1, len(c)):
        r = c[i] / c[i - 1]
        lr = abs(math.log(r))
        gap = (dates[i] - dates[i - 1]).days
        before = np.median(c[max(0, i - 5):i])
        after = np.median(c[i:i + 5])
        rr = after / before
        nice = _snap_ratio(rr, snap_tol)
        apply = None
        # скачок в 3+ раза за ≤45 дней или в 6+ раз за ≤180 дней (редкие сделки вокруг даты сплита)
        if (lr > math.log(3) and gap <= 45) or (lr > math.log(6) and gap <= 180):
            if abs(math.log(rr)) > math.log(3) and (rr > 1) == (r > 1):
                apply = nice if nice else rr
        # скачок ровно в 2–3 раза (сплит 1:2, 1:3 и т.п.), если новый уровень держится
        elif lr > math.log(1.8) and gap <= 45:
            small = _snap_ratio(rr, 0.06)
            if small and abs(math.log(r / small)) < 0.1:
                apply = small
        if apply:
            c[:i] *= apply
            adj.append((dates[i], float(apply)))
            notes.append(f"цена до {dates[i].strftime('%d.%m.%Y')} пересчитана с коэффициентом {apply:.4g} "
                         f"(вероятный сплит, консолидация или смена единицы котировки)")
    df = df.assign(close=c)

    weekly = df["close"].resample("W-FRI").last().ffill()
    return Series(daily=df, weekly=weekly, notes=notes, adj=adj)


def _price_at(daily: pd.DataFrame, when: pd.Timestamp, max_stale_days: int | None = None):
    sub = daily.loc[:when]
    if sub.empty:
        return None
    if max_stale_days is not None and (when - sub.index[-1]).days > max_stale_days:
        return None
    return float(sub["close"].iloc[-1])


def _rf_at(tonia: pd.Series | None, when: pd.Timestamp, fallback: float) -> float:
    if tonia is None or tonia.empty:
        return fallback
    sub = tonia.loc[:when]
    return float(sub.iloc[-1]) if not sub.empty else float(tonia.iloc[0])


def _div_sum(divs: list[dict], start: pd.Timestamp, end: pd.Timestamp) -> float:
    s = 0.0
    for d in divs:
        fx = d.get("fixation_date") or d.get("payment_start_date")
        ps = d.get("per_share")
        if not fx or not ps:
            continue
        ts = pd.Timestamp(fx[:10])
        if start < ts <= end:
            s += float(ps)
    return s


# ============================================================ признаки на дату

def features(ser: Series, divs: list[dict], asof: pd.Timestamp, rf_pct: float) -> dict | None:
    daily = ser.daily.loc[:asof]
    if daily.empty:
        return None
    price = float(daily["close"].iloc[-1])
    last_trade = daily.index[-1]
    year_ago = asof - pd.Timedelta(days=365)
    last_year = daily.loc[daily.index > year_ago]
    trade_days = int(len(last_year))
    turnover_year = float(last_year["turnover"].sum())

    weekly = ser.weekly.loc[:asof]
    weekly = weekly.loc[weekly.index > asof - pd.Timedelta(days=int(365.25 * config.LOOKBACK_YEARS))]
    rets = np.diff(np.log(weekly.to_numpy(dtype=float))) if len(weekly) > 1 else np.array([])

    def ret(days):
        p0 = _price_at(ser.daily, asof - pd.Timedelta(days=days))
        if p0 is None or ser.daily.index[0] > asof - pd.Timedelta(days=days - 10):
            return None
        return price / p0 - 1

    r1y = ret(365)
    r3y = ret(1096)
    p_1m = _price_at(ser.daily, asof - pd.Timedelta(days=30))
    p_12m = _price_at(ser.daily, asof - pd.Timedelta(days=365))
    momentum = (p_1m / p_12m - 1) if (p_1m and p_12m and r1y is not None) else None

    div_ttm = _div_sum(divs, year_ago, asof)
    div_yield = div_ttm / price if price else 0.0

    f = {
        "price": price,
        "last_trade": last_trade.strftime("%Y-%m-%d"),
        "days_since_trade": int((asof - last_trade).days),
        "trade_days_1y": trade_days,
        "turnover_1y": turnover_year,
        "ret_1m": ret(30), "ret_3m": ret(91), "ret_6m": ret(182), "ret_1y": r1y,
        "ret_3y": r3y,
        "cagr_3y": ((1 + r3y) ** (1 / 3) - 1) if r3y is not None and r3y > -1 else None,
        "momentum": momentum,
        "div_ttm": div_ttm,
        "div_yield": div_yield,
        "weeks": int(len(rets)),
        "rf": rf_pct / 100,
        "eligible": False,
    }
    if len(rets) < 8:
        if f["days_since_trade"] > 60:
            f["reason"] = f"нет сделок с {last_trade.strftime('%d.%m.%Y')}"
        else:
            f["reason"] = "слишком короткая история торгов"
        return f

    vol = float(np.std(rets, ddof=1) * math.sqrt(52))
    mean_log = float(np.mean(rets) * 52)
    cum = weekly.to_numpy(dtype=float)
    maxdd = float(np.min(cum / np.maximum.accumulate(cum) - 1))
    hist_total = mean_log + 0.5 * vol ** 2 + div_yield

    rf = rf_pct / 100
    prior = rf + config.EQUITY_PREMIUM / 100
    years = len(rets) / 52
    tau2 = (config.PRIOR_UNCERTAINTY / 100) ** 2
    w = tau2 / (tau2 + max(vol, 0.05) ** 2 / years)
    mu = w * hist_total + (1 - w) * prior

    f.update({
        "vol": vol,
        "max_drawdown": maxdd,
        "hist_return": hist_total,
        "weight_history": w,
        "exp_return": mu,
        "sharpe_hist": (hist_total - rf) / vol if vol > 0 else None,
        "_rets": rets,
    })

    wild_weeks = int((np.abs(rets) > 0.4).sum())  # недели с движением цены больше чем в 1,5 раза
    f["wild_weeks"] = wild_weeks
    reasons = []
    if wild_weeks >= 3 or (np.abs(rets) > math.log(3)).any():
        reasons.append(f"цена хаотично скачет ({wild_weeks} нед. с изменением >50%) — данные ненадёжны")
    if trade_days < config.MIN_TRADE_DAYS_FOR_FORECAST:
        reasons.append(f"мало сделок за год ({trade_days})")
    if len(rets) < config.MIN_WEEKS_HISTORY:
        reasons.append("история короче года")
    if f["days_since_trade"] > 60:
        reasons.append("нет сделок более 2 месяцев")
    f["eligible"] = not reasons
    f["reason"] = "; ".join(reasons)
    return f


# ============================================================ сценарии (Монте-Карло)

def simulate(f: dict, rng: np.random.Generator, n: int = config.N_SIMULATIONS) -> dict:
    """Бутстрэп реальных недельных доходностей (блоками по 4 недели), со сдвигом на ожидаемую доходность."""
    rets = f["_rets"]
    vol = f["vol"]
    weeks = int(52 * config.HORIZON_YEARS)
    centered = rets - rets.mean()
    m = math.log(1 + f["exp_return"]) - 0.5 * vol ** 2  # чтобы среднее брутто-доходности = 1 + exp_return
    block = 4
    nblocks = math.ceil(weeks / block)
    starts = rng.integers(0, max(1, len(centered) - block + 1), size=(n, nblocks))
    idx = (starts[:, :, None] + np.arange(block)[None, None, :]).reshape(n, -1)[:, :weeks]
    idx = np.minimum(idx, len(centered) - 1)
    total_log = centered[idx].sum(axis=1)
    total_log = total_log - total_log.mean() + m * config.HORIZON_YEARS
    if f.get("extra"):  # неопределённость, которой не видно в недельных колебаниях; медиану не сдвигает
        total_log = total_log + rng.normal(0.0, f["extra"] * math.sqrt(config.HORIZON_YEARS), size=n)
    R = np.exp(total_log) - 1
    rf = f["rf"]
    return {
        "p10": float(np.percentile(R, 10)),
        "p25": float(np.percentile(R, 25)),
        "p50": float(np.percentile(R, 50)),
        "p75": float(np.percentile(R, 75)),
        "p90": float(np.percentile(R, 90)),
        "prob_loss": float((R < 0).mean()),
        "prob_beat_rf": float((R > rf).mean()),
        "hist": np.histogram(R, bins=np.linspace(-0.8, 1.5, 47))[0].tolist(),
    }


def analytic_quantiles(f: dict) -> tuple[float, float, float]:
    """Быстрый логнормальный вариант (для проверки на истории): P10, P90 и вероятность обогнать ставку."""
    vol = f["vol"]
    m = math.log(1 + f["exp_return"]) - 0.5 * vol ** 2
    z = 1.2815515655446004
    sd = math.sqrt(vol ** 2 + f.get("extra", 0.0) ** 2)
    p10 = math.exp(m - z * sd) - 1
    p90 = math.exp(m + z * sd) - 1
    x = (math.log(1 + f["rf"]) - m) / sd if sd > 0 else 0
    prob_beat = 0.5 * math.erfc(x / math.sqrt(2))
    return p10, p90, prob_beat


# ============================================================ рейтинг

SCORE_WEIGHTS = {
    "exp_excess_per_risk": 0.35,  # (ожидаемая доходность − ставка) / волатильность
    "momentum": 0.20,             # рост за 12 мес без последнего месяца
    "div_yield": 0.15,
    "drawdown": 0.10,             # меньше просадка — лучше
    "liquidity": 0.20,            # больше дней со сделками — лучше
}


def score_universe(feats: dict[str, dict]) -> dict[str, float]:
    codes = [c for c, f in feats.items() if f and f.get("eligible")]
    if len(codes) < 3:
        return {}
    df = pd.DataFrame({
        "exp_excess_per_risk": [(feats[c]["exp_return"] - feats[c]["rf"]) / max(feats[c]["vol"], 0.05) for c in codes],
        "momentum": [feats[c]["momentum"] if feats[c]["momentum"] is not None else np.nan for c in codes],
        "div_yield": [feats[c]["div_yield"] for c in codes],
        "drawdown": [feats[c]["max_drawdown"] for c in codes],
        "liquidity": [feats[c]["trade_days_1y"] for c in codes],
    }, index=codes)
    ranks = df.rank(pct=True).fillna(0.5)
    score = sum(ranks[k] * w for k, w in SCORE_WEIGHTS.items()) * 100
    return score.round(1).to_dict()


def signal(prob_beat: float | None, eligible: bool) -> str:
    if not eligible or prob_beat is None:
        return "нет оценки"
    if prob_beat >= 0.58:
        return "благоприятный"
    if prob_beat >= 0.48:
        return "нейтральный"
    return "неблагоприятный"


# ============================================================ проверка на истории

def _spearman(a: pd.Series, b: pd.Series) -> float:
    return float(a.rank().corr(b.rank()))


def backtest(series: dict[str, Series], divs: dict[str, list], tonia: pd.Series | None,
             index_daily: pd.DataFrame | None, asof: pd.Timestamp) -> dict:
    """Ежемесячно (последние ~6 лет) строим рейтинг только по данным, доступным на ту дату,
    и смотрим, что реально случилось с акциями через год."""
    start = asof - pd.DateOffset(years=7)
    end = asof - pd.DateOffset(years=1)
    dates = pd.date_range(start, end, freq="ME")
    rows = []
    per_date = []
    for d in dates:
        rf_pct = _rf_at(tonia, d, config.RISK_FREE_KZT_FALLBACK)
        feats = {}
        for code, ser in series.items():
            f = features(ser, divs.get(code, []), d, rf_pct)
            if not f or not f["eligible"]:
                continue
            fwd_date = d + pd.Timedelta(days=365)
            p1 = _price_at(ser.daily, fwd_date, max_stale_days=90)
            if p1 is None:
                continue
            f["extra"] = config.MODEL_UNCERTAINTY / 100
            f["fwd_return"] = p1 / f["price"] - 1 + _div_sum(divs.get(code, []), d, fwd_date) / f["price"]
            feats[code] = f
        if len(feats) < 6:
            continue
        sc = score_universe(feats)
        rf = rf_pct / 100
        idx_ret = None
        if index_daily is not None:
            p0 = _price_at(index_daily, d)
            p1 = _price_at(index_daily, d + pd.Timedelta(days=365))
            if p0 and p1:
                idx_ret = p1 / p0 - 1
        date_rows = []
        for code, f in feats.items():
            p10, p90, pb = analytic_quantiles(f)
            date_rows.append({"date": d, "code": code, "score": sc[code], "fwd": f["fwd_return"],
                              "exp": f["exp_return"], "hist": f["hist_return"], "p10": p10, "p90": p90,
                              "prob_beat": pb, "rf": rf, "idx": idx_ret})
        rows.extend(date_rows)
        ddf = pd.DataFrame(date_rows)
        ddf["tercile"] = pd.qcut(ddf["score"].rank(method="first"), 3, labels=["low", "mid", "top"])
        g = ddf.groupby("tercile", observed=True)["fwd"].mean()
        per_date.append({
            "date": d.strftime("%Y-%m"), "n": len(ddf),
            "top": float(g.get("top", np.nan)), "mid": float(g.get("mid", np.nan)),
            "low": float(g.get("low", np.nan)), "all": float(ddf["fwd"].mean()),
            "rf": rf, "index": idx_ret,
            "ic": _spearman(ddf["score"], ddf["fwd"]),
            "ic_hist": _spearman(ddf["hist"], ddf["fwd"]),
        })
    if not rows:
        return {"ok": False}

    df = pd.DataFrame(rows)
    pdf = pd.DataFrame(per_date)
    inside = ((df["fwd"] >= df["p10"]) & (df["fwd"] <= df["p90"])).mean()
    beat = df["fwd"] > df["rf"]
    # калибровка: когда модель говорила «вероятность обогнать ставку X», как часто это случалось
    bins = [0, 0.45, 0.55, 0.65, 1.01]
    df["pb_bin"] = pd.cut(df["prob_beat"], bins, right=False)
    calib = []
    for b, g in df.groupby("pb_bin", observed=True):
        calib.append({"bin": f"{b.left:.0%}–{min(b.right, 1):.0%}", "n": int(len(g)),
                      "predicted": float(g["prob_beat"].mean()),
                      "actual": float((g["fwd"] > g["rf"]).mean())})
    # ошибка прогноза доходности: наша оценка vs «просто прошлая доходность»
    mae_model = float((df["fwd"] - df["exp"]).abs().median())
    mae_hist = float((df["fwd"] - df["hist"]).abs().median())

    # по годам (чтобы не создавать иллюзию большого числа независимых наблюдений)
    pdf["year"] = pdf["date"].str[:4]
    yearly = pdf.groupby("year")[["top", "mid", "low", "all", "rf", "index"]].mean().reset_index()

    return {
        "ok": True,
        "period": f"{pdf['date'].iloc[0]} — {pdf['date'].iloc[-1]}",
        "n_dates": int(len(pdf)),
        "n_obs": int(len(df)),
        "avg_universe": float(pdf["n"].mean()),
        "top_avg": float(pdf["top"].mean()), "mid_avg": float(pdf["mid"].mean()),
        "low_avg": float(pdf["low"].mean()), "all_avg": float(pdf["all"].mean()),
        "rf_avg": float(pdf["rf"].mean()),
        "index_avg": float(pdf["index"].dropna().mean()) if pdf["index"].notna().any() else None,
        "top_beats_low_share": float((pdf["top"] > pdf["low"]).mean()),
        "ic_mean": float(pdf["ic"].mean()),
        "ic_hist_mean": float(pdf["ic_hist"].mean()),
        "interval_hit": float(inside),
        "interval_below": float((df["fwd"] < df["p10"]).mean()),
        "interval_above": float((df["fwd"] > df["p90"]).mean()),
        "beat_rf_share": float(beat.mean()),
        "calibration": calib,
        "mae_model": mae_model, "mae_hist": mae_hist,
        "yearly": yearly.to_dict(orient="records"),
        "per_date": pdf.drop(columns=["year"]).to_dict(orient="records"),
    }


# ============================================================ основной расчёт

INCOME_ETF = re.compile(r"bond|treasury|corporate|investment grade|high yield|1-3 mo|t-bill", re.I)


def _tonia_series(tonia_raw: dict | None) -> pd.Series | None:
    if not tonia_raw:
        return None
    s = pd.Series(tonia_raw["c"], index=pd.to_datetime([datetime.fromtimestamp(t, tz=timezone.utc).date()
                                                        for t in tonia_raw["t"]]))
    return s[~s.index.duplicated(keep="last")].sort_index()


def _unit_splits(adj: list[tuple], usdkzt: dict[str, float]) -> list[dict]:
    """Пересчёты, при которых меняется число бумаг у владельца. Перевод котировки фонда с тенге на доллары
    (коэффициент равен курсу) сюда не входит: число паёв при нём прежнее."""
    days = sorted(usdkzt)
    out = []
    for d, k in adj:
        i = bisect.bisect_right(days, d.strftime("%Y-%m-%d")) - 1
        rate = usdkzt[days[i]] if i >= 0 else None
        if rate and min(abs(math.log(k * rate)), abs(math.log(k / rate))) < 0.25:  # редкие сделки искажают коэффициент
            continue
        out.append({"date": d.strftime("%Y-%m-%d"), "k": k})
    return out


def _divs_now(divs: list[dict], splits: list[dict]) -> list[dict]:
    """Выплаты в расчёте на сегодняшнюю бумагу: цены уже пересчитаны на сплиты, а биржа отдаёт дивиденды на прежнюю акцию."""
    out = []
    for d in divs:
        day, k = (d.get("fixation_date") or d.get("payment_start_date") or "")[:10], 1.0
        for x in splits:
            if day and x["date"] > day:
                k *= x["k"]
        out.append({**d, "per_share": float(d["per_share"]) * k} if k != 1.0 and d.get("per_share") else d)
    return out


def _dividends(raw: list[dict], trading_days: list[str]) -> list[dict]:
    """Все дивиденды по бумаге. ex — первый день, когда покупатель их уже не получает: сделки на KASE рассчитываются
    на второй торговый день, поэтому цена падает за два торговых дня до фиксации реестра."""
    out = []
    for d in raw:
        if not d.get("per_share"):
            continue
        rec = (d.get("fixation_date") or "")[:10]
        day = rec or (d.get("payment_start_date") or "")[:10]  # у части выплат биржа не указывает дату фиксации
        ex = day
        if rec:
            i = bisect.bisect_left(trading_days, rec)
            if 2 <= i < len(trading_days):
                ex = trading_days[i - 2]
            else:  # будущая дата или раньше истории индекса — считаем по будням
                ex = str(np.busday_offset(rec, -2, roll="backward"))
        out.append({"date": day, "ex": ex, "per_share": d["per_share"], "period": (d.get("period_start_date") or "")[:4],
                    "paid": d.get("is_paid"), "by_pay": not rec})
    return sorted(out, key=lambda x: x["date"])


def attach_fundamentals(rows: list[dict], financials: dict[str, list], today: date) -> None:
    """Добавляет row["fund"] акциям казахстанских эмитентов. P/E и P/B считаются по цене самой бумаги и общему числу
    размещённых акций (обыкновенных и привилегированных). Для расписок — по обыкновенной акции: сколько акций
    в одной расписке, KASE не публикует."""
    by_org: dict[str, list[dict]] = {}
    for r in rows:
        if r.get("asset_class") == "Акции" and r.get("segment") != "KASE Global" and r.get("org_code"):
            by_org.setdefault(r["org_code"], []).append(r)
    for org, rs in by_org.items():
        comp = fundamentals.company(financials.get(org), today)
        shares = [r for r in rs if r["sec_type"] == "share"]
        total = sum(r.get("shares_out") or 0 for r in shares)
        for r in shares:
            r["fund"] = fundamentals.value_share(comp, r.get("price") if r["currency"] == "KZT" else None, total,
                                                 r.get("days_since_trade"), r.get("trade_days_1y"))
        common = next((r for r in shares if "привилег" not in (r.get("kind") or "").lower()), None)
        for r in rs:
            if r["sec_type"] != "share":
                r["fund"] = {**common["fund"], "via": common["code"]} if common else fundamentals.value_share(comp, None, None, None, None)


def analyze(data: dict) -> dict:
    asof = pd.Timestamp(date.today())
    rng = np.random.default_rng(42)
    tonia = _tonia_series(data.get("tonia"))
    index_daily = _to_daily(data["index"]) if data.get("index") else None
    trading_days = [d.strftime("%Y-%m-%d") for d in index_daily.index] if index_daily is not None else []

    results, feats_now, series_map, divs_map = [], {}, {}, {}
    for ins in data["instruments"]:
        row = {k: ins.get(k) for k in ("code", "name", "full_name", "name_en", "segment", "kind", "isin",
                                       "currency", "in_kase_index", "market_cap", "sec_type", "asset_class", "org_code", "shares_out",
                                       "fund_type", "fund_manager")}
        if ins.get("asset_class") == "Фонды" and ins.get("fund_name"):
            row["full_name"] = ins["fund_name"]
            if ins["segment"] == "ETF (KASE Global)":
                row["name"] = ins["fund_name"]
            else:  # «Halyk Finance: ИПИФ "Глобальные акции"»
                short = ins["fund_name"]
                for long, abbr in ((r"интервальный па\w+ инвестиционный фонд", "ИПИФ"),
                                   (r"открытый па\w+ инвестиционный фонд", "ОПИФ"),
                                   (r"биржевой па\w+ инвестиционный фонд", "ETF"),
                                   (r"ETF \(Exchange Traded Fund\)( \([^)]*\))*", "ETF")):
                    short = re.sub(long, abbr, short, flags=re.I)
                row["name"] = f"{ins.get('name')}: {short}"
        # сайт иногда отдаёт одну и ту же выплату дважды — убираем дубли (та же дата фиксации и сумма)
        seen, uniq = set(), []
        for dv in ins.get("dividends") or []:
            key = ((dv.get("fixation_date") or "")[:10], dv.get("per_share"))
            if key not in seen:
                seen.add(key)
                uniq.append(dv)
        ins["dividends"] = uniq
        snap_tol = 0.06 if ins.get("asset_class") == "Фонды" else 0.25
        ser = clean_series(ins["history"], snap_tol) if ins.get("history") else None
        if ser is None:
            row.update({"eligible": False, "reason": "нет истории торгов", "signal": "нет оценки"})
            results.append(row)
            continue
        rf_pct = data["rf_kzt"] if ins["currency"] == "KZT" else data["rf_usd"]
        splits = _unit_splits(ser.adj, data.get("usdkzt") or {})
        divs = _divs_now(ins.get("dividends") or [], splits)
        f = features(ser, divs, asof, rf_pct)
        if ins.get("segment") == "ETF (KASE Global)" and INCOME_ETF.search(ins.get("fund_name") or ""):
            f["eligible"] = False
            f["reason"] = ("облигационный ETF: основной доход — регулярные выплаты, которые KASE не публикует; "
                           "прогноз только по цене был бы занижен")
        series_map[ins["code"]] = ser
        divs_map[ins["code"]] = divs
        feats_now[ins["code"]] = f
        row.update({k: v for k, v in f.items() if not k.startswith("_")})
        row["notes"] = list(ser.notes)
        if ins.get("asset_class") == "Фонды":
            row["notes"].append("KASE не публикует выплаты по фондам: если фонд распределяет доход "
                                "(например, облигационные ETF), реальная доходность выше показанной")
        if ins["currency"] == "KZT" and ins["segment"] != "KASE Global" and ins.get("asset_class") == "Акции":
            f["extra"] = config.MODEL_UNCERTAINTY / 100
        if f.get("vol") is not None:
            row["forecast"] = simulate(f, rng)
        row["signal"] = signal(row.get("forecast", {}).get("prob_beat_rf"), f["eligible"])
        # недельная история цен для графика (компактно)
        w = ser.weekly
        recent = ser.daily.loc[ser.daily.index > asof - pd.Timedelta(days=400), "close"]
        row["daily"] = {"t": [d.strftime("%Y-%m-%d") for d in recent.index], "c": [round(float(x), 4) for x in recent]}
        trades = ser.daily["close"].resample("W-FRI").size().reindex(w.index, fill_value=0)
        row["chart"] = {"t": [d.strftime("%Y-%m-%d") for d in w.index], "c": [round(float(x), 4) for x in w],
                        "k": [int(x) for x in trades]}  # k — число дней со сделками в неделе
        row["dividends"] = _dividends(ins.get("dividends") or [], trading_days)
        row["no_div_source"] = ins["sec_type"] != "share" or ins["segment"] == "KASE Global"  # выплаты есть только по акциям РК
        row["splits"] = splits
        results.append(row)

    attach_fundamentals(results, data.get("financials") or {}, asof.date())
    scores = score_universe(feats_now)
    for r in results:
        r["score"] = scores.get(r["code"])

    print("Проверка модели на истории (тенговые акции)...")
    kzt_codes = {i["code"] for i in data["instruments"]
                 if i["currency"] == "KZT" and i["segment"] != "KASE Global" and i.get("asset_class") == "Акции"}
    bt = backtest({c: s for c, s in series_map.items() if c in kzt_codes}, divs_map, tonia, index_daily, asof)

    # недельные ряды для калькулятора «если бы вложил»: курс USD/KZT, TONIA, индекс KASE
    def weekly(series: pd.Series | None, key: str) -> dict:
        if series is None or series.empty:
            return {"t": [], key: []}
        w = series.sort_index().resample("W-FRI").last().ffill().dropna()
        return {"t": [d.strftime("%Y-%m-%d") for d in w.index], key: [round(float(x), 4) for x in w]}

    fx_raw = data.get("usdkzt") or {}
    fx = pd.Series(list(fx_raw.values()), index=pd.to_datetime(list(fx_raw.keys()))) if fx_raw else None
    bench = {
        # курс без прореживания: по пятницам за 7 лет и ежедневно за последние ~13 месяцев
        "usdkzt": {"t": list(fx_raw.keys()), "v": list(fx_raw.values())},
        "tonia": weekly(tonia, "v"),
        "index": weekly(index_daily["close"] if index_daily is not None else None, "v"),
        "usdkzt_now": float(fx.iloc[-1]) if fx is not None else None,
        "index_now": float(index_daily["close"].iloc[-1]) if index_daily is not None else None,
    }

    return {
        "asof": asof.strftime("%Y-%m-%d"),
        "bench": bench,
        "fetched_at": data.get("fetched_at"),
        "rf_kzt": data["rf_kzt"], "rf_usd": data["rf_usd"],
        "settings": {"equity_premium": config.EQUITY_PREMIUM, "prior_uncertainty": config.PRIOR_UNCERTAINTY,
                     "lookback_years": config.LOOKBACK_YEARS, "simulations": config.N_SIMULATIONS,
                     "min_trade_days": config.MIN_TRADE_DAYS_FOR_FORECAST,
                     "model_uncertainty": config.MODEL_UNCERTAINTY,
                     "weights": SCORE_WEIGHTS},
        "_diary_inputs": {"series": {c: s.daily["close"] for c, s in series_map.items()}, "divs": divs_map, "tonia": tonia,
                          "index": index_daily["close"] if index_daily is not None else None,
                          "currency": {r["code"]: r["currency"] for r in results}},
        "stocks": results,
        "backtest": bt,
    }
