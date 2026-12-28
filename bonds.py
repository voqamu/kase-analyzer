"""Облигации: сбор с KASE и AIX (Astana International Exchange), купоны, доходность к погашению, риск.

Источники:
  KASE: /api/instruments/securities (список и доходность последней сделки), /api/instruments/{bonds|gsecs}/<код>/characteristics
        (номинал, тип купона), /api/instruments/coupon-payments/<код> (график купонов),
        /tv-charts/securities/history (дневные «грязные» цены, в валюте за одну облигацию).
  AIX:  market-backend.aixkz.com/api/table/mw-main-records (список и цены), /api/profile/<код> (параметры выпуска),
        /api/coupon-details/<код> (график купонов), /api/symbol/historical-specific (дневная история, чистая цена в %).

Все цены приводятся к процентам от номинала. Доход за период = изменение «грязной» цены (чистая цена + накопленный
купон) + выплаченные купоны.
"""
from __future__ import annotations

import html
import json
import math
import re
import statistics
import time
from datetime import date, datetime, timedelta, timezone
from urllib.parse import quote

import requests

import config
from fetch import _get_json, _safe, _session

AIX_API = "https://market-backend.aixkz.com/api"
HISTORY_YEARS = 6


# ============================================================ общие помощники

def _num(s) -> float | None:
    """'1 000,00' → 1000.0; '15,45' → 15.45."""
    if s is None:
        return None
    if isinstance(s, (int, float)):
        return float(s)
    # первое число в строке: '1 000,00' → 1000; '1,00 (минимальный размер долга, ...)' → 1
    m = re.search(r"-?\d[\d  ]*(?:[.,]\d+)?", str(s))
    if not m:
        return None
    try:
        return float(re.sub(r"[  ]", "", m.group(0)).replace(",", "."))
    except ValueError:
        return None


def _d(s) -> date | None:
    if not s:
        return None
    try:
        return datetime.fromisoformat(str(s)[:10]).date()
    except ValueError:
        return None


def _years(a: date, b: date) -> float:
    return (b - a).days / 365.25


_KZ = str.maketrans("қіәөүұғңһ", "киаоуугнх")


def categorize(issuer: str, kase_sec_type: str = "", fin_sec: str = "") -> str:
    s = (issuer or "").lower().translate(_KZ)
    if re.search(r"министерств\w* финансов (сша|королевства|турец|австри|султанат)|республика|султанат|sultanate|treasury|united states|kingdom of|republic of (?!kaz)", s) \
            and not re.search(r"казахстан|kazakhstan", s):
        return "Иностранные государства"
    if kase_sec_type == "gsec" or re.search(r"министерств\w* финанс|ministry of finance|минфин|республика казахстан|republic of kazakhstan|"
                                            r"национальный банк|national bank of kaz|акимат|местн\w+ исполнит", s):
        return "Государственные РК"
    if "международных" in (fin_sec or "") or re.search(
            r"reconstruction and development|asian development|eurasian development|евразийский банк развития|"
            r"азиатский банк развития|европейский банк|international finance corp|международная финансовая|"
            r"исламск\w+ корпорац|islamic corporation|european investment|всемирн|black sea trade|черноморск", s):
        return "Международные организации"
    if re.search(r"\bмфо\b|микрофинанс|microfinance|\bmfo\b|ломбард|lombard", s):
        return "МФО и ломбарды"
    if re.search(r"самрук|samruk|байтерек|baiterek|даму|damu|казахстанская жилищная|kazakhstan housing|ипотечная компания|"
                 r"mortgage|банк развития казахстана|development bank of kaz|казагро|kazagro|продкорпорац|food contract|"
                 r"фонд проблемных|отбасы|otbasy|qazaqgaz|казмунайгаз|kazmunaygas|казатомпром|kazatomprom|kegoc|"
                 r"казахстан темир жолы|казакстан темир жолы|temir zholy|\bktz\b|ктж|казтемиртранс|kaztemirtrans|"
                 r"пассажирские перевозки|kazakhtelecom|казахтелеком|аграрная кредитная|agrarian credit|"
                 r"фонд устойчивости|sustainability fund|фонд развития промышленности|industrial development fund|"
                 r"национальн\w+ компани|national company|kazakhstan investment corp|qazaqstan investment|"
                 r"фонд развития предпринимательства|kazakhstan project preparation|казахэкспорт|kazakhexport", s):
        return "Квазигосударственные"
    if re.search(r"банк|bank", s):
        return "Банки"
    return "Корпоративные"


# ============================================================ купоны и доходность
#
# Элемент графика: {"date": дата отсечения (после неё купон получает прежний владелец, цена с купоном «падает»),
#                   "pay": дата выплаты, "rate": % годовых, "prev": начало купонного периода}.
# На KASE дата отсечения = дата фиксации реестра; на AIX — дата выплаты (дата фиксации не публикуется).

def _add_months(d: date, m: int) -> date:
    y, mo = divmod(d.month - 1 + m, 12)
    for day in (d.day, 30, 29, 28):
        try:
            return date(d.year + y, mo + 1, day)
        except ValueError:
            continue
    return d


def build_schedule(coupons: list[dict], maturity: date | None, freq: int | None, last_rate: float | None,
                   start: date | None = None) -> list[dict]:
    """График купонов от даты начала обращения (если известна) до погашения. Опубликованный график берётся как есть;
    недостающие купоны достраиваются шагом 12/freq месяцев с последней известной ставкой (для плавающих — допущение)."""
    pts = sorted((dict(c) for c in coupons if c.get("date") and c.get("rate") is not None), key=lambda c: c["date"])
    sched: list[dict] = []
    for c in pts:  # опубликованные купоны берём все, кроме точных дубликатов дат
        if sched and c["date"] == sched[-1]["date"]:
            continue
        sched.append(c)
    if start and (maturity and start >= maturity or sched and start >= sched[-1]["date"]):
        start = None  # дата начала обращения явно ошибочна
    if start:
        sched = [c for c in sched if c["date"] > start]
    published_first_prev = bool(sched and sched[0].get("prev"))
    gaps = sorted((b["date"] - a["date"]).days for a, b in zip(sched, sched[1:]))
    if not freq:
        if gaps:
            gap = gaps[len(gaps) // 2]
        elif sched and start:
            gap = (sched[0]["date"] - start).days
        else:
            gap = 182 if (last_rate or 0) > 0 else 0
        freq = max(1, min(12, round(365 / gap))) if gap else 0
    step = (12 // freq if freq and 12 % freq == 0 else 6) if freq else 6
    rate = sched[-1]["rate"] if sched else last_rate
    lim = start or (date.today() - timedelta(days=365 * HISTORY_YEARS))
    if freq and rate:
        if not sched and maturity:  # графика нет совсем — строим назад от погашения
            cur, back = maturity, []
            while cur > lim + timedelta(days=15):
                back.append({"date": cur, "rate": rate})
                cur = _add_months(cur, -step)
            sched = back[::-1]
        elif maturity:  # вперёд до погашения
            cur = sched[-1]["date"]
            while True:
                nxt = _add_months(cur, step)
                if nxt > maturity + timedelta(days=20):
                    break
                sched.append({"date": nxt, "rate": rate})
                cur = nxt
        if sched and not published_first_prev:  # назад до начала обращения, если ранние купоны не опубликованы
            cur = sched[0]["date"]
            while True:
                prv = _add_months(cur, -step)
                if prv <= lim + timedelta(days=15):
                    break
                sched.insert(0, {"date": prv, "rate": sched[0]["rate"]})
                cur = prv
    for i, c in enumerate(sched):
        if not c.get("pay"):
            c["pay"] = c["date"]
        if not c.get("prev"):  # купонный период — от предыдущей выплаты (или начала обращения) до этой выплаты
            c["prev"] = sched[i - 1]["pay"] if i else (start if start and start < c["pay"] else _add_months(c["pay"], -step))
    return sched


def coupon_amount(sched: list[dict], i: int) -> float:
    """Размер i-го купона, % от номинала."""
    c = sched[i]
    days = (c["pay"] - c["prev"]).days
    # регулярный период — ровно ставка/частоту (так считают при 30/360 и actual/actual); иначе — по дням
    for lo, hi, f in ((25, 35, 12), (80, 100, 4), (170, 195, 2), (350, 380, 1)):
        if lo <= days <= hi:
            return c["rate"] / f
    return c["rate"] * days / 365.0


def accrued(sched: list[dict], d: date) -> float:
    """Накопленный купонный доход на дату d, % от номинала (0 до начала обращения и между отсечением и выплатой)."""
    for i, c in enumerate(sched):
        if c["date"] > d:  # ближайший ещё не отсечённый купон
            if d <= c["prev"]:
                return 0.0
            span = (c["pay"] - c["prev"]).days or 1
            return coupon_amount(sched, i) * min(1.0, (d - c["prev"]).days / span)
    return 0.0


def detect_ex_dates(sched: list[dict], hist: list[tuple]) -> None:
    """KASE: купон часто отсекается на 1–3 рабочих дня раньше даты фиксации реестра (расчёты T+n).
    Ищем по сделкам: первое падение «грязной» цены хотя бы на 60% купона в окне за неделю до фиксации."""
    if len(hist) < 2:
        return
    ts = [h[0] for h in hist]
    for i, c in enumerate(sched):
        amt = coupon_amount(sched, i)
        lo, hi = c["date"] - timedelta(days=7), c["date"]
        for k in range(1, len(hist)):
            if lo < ts[k] <= hi and hist[k - 1][1] - hist[k][1] >= 0.6 * amt and ts[k] < c["date"]:
                if ts[k - 1] > c["prev"]:
                    c["date"] = ts[k]
                break
            if ts[k] > hi:
                break


def drop_spikes(pts: list[tuple], tol: float = 0.2) -> tuple[list[tuple], int]:
    """Убирает одиночные сделки по нерыночной цене: точка отличается от обеих соседних больше чем на tol,
    а соседние между собой близки (в пределах 10%)."""
    if len(pts) < 3:
        return pts, 0
    keep = [pts[0]]
    dropped = 0
    for k in range(1, len(pts) - 1):
        a, p, b = pts[k - 1][1], pts[k][1], pts[k + 1][1]
        if abs(p / a - 1) > tol and abs(p / b - 1) > tol and abs(a / b - 1) < 0.1:
            dropped += 1
            continue
        keep.append(pts[k])
    keep.append(pts[-1])
    return keep, dropped


def sched_freq(sched: list[dict]) -> int:
    """Сколько купонов в год (по медианному интервалу графика); 1 — если купонов нет."""
    gaps = sorted((b["date"] - a["date"]).days for a, b in zip(sched, sched[1:]))
    if not gaps:
        return 1
    return max(1, min(12, round(365 / max(gaps[len(gaps) // 2], 28))))


def cash_flows(sched: list[dict], maturity: date, today: date) -> list[tuple[float, float]]:
    """Будущие выплаты покупателю: [(сумма в % номинала, через сколько лет)]."""
    cfs = [(coupon_amount(sched, i), c["pay"]) for i, c in enumerate(sched) if today < c["date"] <= maturity + timedelta(days=20)]
    cfs.append((100.0, maturity))
    return [(a, max(_years(today, d), 1 / 365)) for a, d in cfs]


def _pv(cfs: list[tuple[float, float]], y: float) -> float:
    return sum(a / (1 + y) ** t for a, t in cfs)


def rate_sensitivity(sched: list[dict], maturity: date, today: date, y_pct: float) -> dict:
    """На сколько изменится цена (доля от текущей цены с купоном), если доходность сразу станет выше или ниже.
    Точный пересчёт всех выплат, а не приближение через дюрацию. dur — модифицированная дюрация, лет."""
    cfs = cash_flows(sched, maturity, today)
    f = sched_freq([c for c in sched if c["date"] <= maturity + timedelta(days=20)])

    def price(nominal):
        return _pv(cfs, (1 + nominal / 100 / f) ** f - 1)
    p0 = price(y_pct)
    ch = {k: price(y_pct + dy) / p0 - 1 for k, dy in (("up1", 1), ("up2", 2), ("dn1", -1), ("dn2", -2))}
    return {**ch, "dur": -(price(y_pct + 0.01) - price(y_pct - 0.01)) / (0.02 * p0) * 100}


def ytm(dirty_pct: float, sched: list[dict], maturity: date, today: date) -> float | None:
    """Доходность к погашению, % годовых — в конвенции KASE: номинальная ставка с начислением с частотой купонов
    (для полугодового купона 2·((1+y)^½−1), где y — эффективная годовая). Проверено на торгуемых облигациях KASE:
    расхождение с доходностью биржи меньше 0,15 п.п. у 93% выпусков."""
    if not dirty_pct or dirty_pct <= 0 or not maturity or maturity <= today:
        return None
    cfs = cash_flows(sched, maturity, today)

    def pv(y):
        return _pv(cfs, y)
    lo, hi = -0.9, 20.0
    if (pv(lo) - dirty_pct) * (pv(hi) - dirty_pct) > 0:
        return None
    for _ in range(120):
        mid = (lo + hi) / 2
        if pv(mid) > dirty_pct:
            lo = mid
        else:
            hi = mid
    y = (lo + hi) / 2
    f = sched_freq([c for c in sched if c["date"] <= maturity + timedelta(days=20)])
    return f * ((1 + y) ** (1 / f) - 1) * 100


def hold_to_maturity(dirty_pct: float, sched: list[dict], maturity: date, today: date) -> float | None:
    """Сколько денег вернётся на каждые 100 вложенных при покупке сейчас и держании до погашения (без реинвестиции)."""
    if not dirty_pct or not maturity or maturity <= today:
        return None
    cpn = sum(coupon_amount(sched, i) for i, c in enumerate(sched) if today < c["date"] <= maturity + timedelta(days=20))
    return (100.0 + cpn) / dirty_pct * 100


def _drop_scale_breaks(pts: list[tuple]) -> list[tuple]:
    """Убирает точки, отличающиеся от медианы ряда в 4+ раза (ошибки единиц у биржи: цена ×10 или ÷10)."""
    if len(pts) < 3:
        return pts
    ps = sorted(p for _, p, _ in pts)
    m = ps[len(ps) // 2]
    return [x for x in pts if 0.25 < x[1] / m < 4]


def _text(s) -> str:
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", str(s or "")))).strip()


def _dmy(s) -> date | None:
    """'03.12.24' или '03.12.2024' → date."""
    m = re.match(r"\s*(\d{1,2})\.(\d{1,2})\.(\d{2,4})", str(s or ""))
    if not m:
        return None
    d, mo, y = (int(g) for g in m.groups())
    if y < 100:
        y += 2000 if y < 50 else 1900  # '16.08.99' → 1999
    try:
        return date(y, mo, d)
    except ValueError:
        return None


# ============================================================ KASE

def fetch_kase_bonds() -> list[dict]:
    allsec = _get_json(f"{config.KASE}/api/instruments/securities", "securities.json")
    cutoff = (date.today() - timedelta(days=365)).isoformat()
    today = date.today()
    sel = [x for x in allsec if x.get("sec_type") in ("bond", "gsec") and x.get("ticker")
           and (x.get("date0") or "") >= cutoff
           and (_d(x["ticker"].get("finish_date")) or date.max) > today]
    print(f"  KASE: облигаций с торгами за год: {len(sel)}")
    out = []
    start_ts = int((datetime.now() - timedelta(days=365 * HISTORY_YEARS)).timestamp())
    for i, x in enumerate(sel, 1):
        code = x["code"]
        print(f"    [{i}/{len(sel)}] {code}          ", end="\r", flush=True)
        path = "gsecs" if x["sec_type"] == "gsec" else "bonds"
        try:
            ch = _get_json(f"{config.KASE}/api/instruments/{path}/{quote(code)}/characteristics",
                           f"bonds/kase_char_{_safe(code)}.json", max_age_h=24 * 7) or {}
            cp = _get_json(f"{config.KASE}/api/instruments/coupon-payments/{quote(code)}",
                           f"bonds/kase_cpn_{_safe(code)}.json", max_age_h=72) or []
            hist = _get_json(f"{config.KASE}/tv-charts/securities/history?symbol={quote('ALL:' + code)}&resolution=1D"
                             f"&from={start_ts}&to={int(time.time()) + 86400}&countback=5000&chart_language_code=ru",
                             f"bonds/kase_hist_{_safe(code)}.json")
        except requests.RequestException as e:
            print(f"\n  ! {code}: {e} — пропускаю")
            continue
        lab = {v.get("label"): v.get("value") for v in ch.values() if isinstance(v, dict)} if isinstance(ch, dict) else {}
        t = x["ticker"]
        nominal = _num(lab.get("Номинальная стоимость в валюте выпуска")) or 100.0
        cp = [c for c in cp if isinstance(c, dict)]
        # купон получает тот, кто владеет облигацией на дату фиксации реестра; выплата — с start_date
        coupons = [{"date": _d(c.get("fixation_date") or c.get("start_date")), "pay": _d(c.get("start_date") or c.get("fixation_date")),
                    "rate": c.get("total_rate") if c.get("total_rate") is not None else c.get("rate")} for c in cp]
        hist_pts = []
        if hist and hist.get("s") == "ok":
            for ts, c, v in zip(hist["t"], hist["c"], hist.get("v") or [None] * len(hist["t"])):
                if c and c > 0:  # tv-charts: цена с накопленным купоном за одну облигацию в валюте
                    hist_pts.append((datetime.fromtimestamp(ts, timezone.utc).date(), c * 100.0 / nominal, v or 0))
        hist_pts = _drop_scale_breaks(hist_pts)
        # цена последней сделки: обычно чистая в % номинала, но у части выпусков — грязная и/или в валюте за штуку
        subj = (lab.get("Предмет котирования") or "").lower()
        unit = (lab.get("Единица котирования") or "").lower()
        price = x.get("price")
        if price is not None:
            if "валют" in unit or (price > 300 and 20 < price * 100 / nominal < 300):
                price = price * 100 / nominal
        # у части выпусков tv-charts отдаёт цену в другом масштабе (×0,1, ×0,01): калибруем по последней сделке
        if price and hist_pts:
            last_day = _d(x.get("date0"))
            bar = next((p for d, p, _ in reversed(hist_pts) if d == last_day), hist_pts[-1][1])
            k = price / bar
            p10 = 10 ** round(math.log10(k)) if k > 0 else 1
            if p10 != 1 and 0.8 < k / p10 < 1.25:
                hist_pts = [(d, p * p10, v) for d, p, v in hist_pts]
        name = (lab.get("Наименование облигации") or "").lower()
        note = _text(lab.get("Примечание"))
        early = _text(lab.get("Порядок досрочного погашения"))
        special = []  # особенности выпуска, из-за которых простой расчёт может быть неверным
        if re.search(r"част\w+ номинальной стоимости|номинальная стоимость \w+ рассчитывается", note, re.I):
            special.append(note)
        if early and "государственных казначейских" not in early:
            special.append("возможно досрочное погашение: " + early[0].lower() + early[1:])
        ctype = (lab.get("Вид купонной ставки") or "").lower()
        if not ctype:
            rates = {c["rate"] for c in coupons if c["rate"] is not None}
            if not coupons:
                ctype = "дисконтная"
            elif any(c.get("index_rate") is not None for c in cp):
                ctype = "плавающая"
            elif len(rates) == 1:
                ctype = "фиксированная"
        if not coupons and ("фикс" in ctype or "плав" in ctype or "купонн" in name):
            ctype = "нет данных"  # купоны есть, но график биржа ещё не опубликовала
        method = _text(lab.get("Метод индексации")).lower()
        link = None  # к чему привязан купон: rate — ставка, inflation — инфляция, fx — курс, other — неизвестно
        if any(c.get("index_rate") is not None for c in cp):
            link = "inflation" if "МУИКАМ" in (x.get("subcategory_name_ru") or "") or "инфляц" in method else \
                "other" if "другое" in method else "rate"
        elif "деваль" in method:
            link = "fx"
        elif re.search(r"плава|индекс", ctype):
            link = "other"
        cur = lab.get("Валюта выпуска и обслуживания") or t.get("currency") or x.get("currency_type") or "KZT"
        cur = cur.strip().upper() if re.fullmatch(r"\s*[A-Za-z]{3}\s*", cur or "") else (x.get("currency_type") or "KZT")
        out.append({
            "exchange": "KASE",
            "code": code,
            "isin": t.get("nin") or "",
            "issuer": x.get("org_short_name_ru") or x.get("org_name_ru") or "",
            "issuer_full": x.get("org_name_ru") or "",
            "category": categorize(x.get("org_name_ru") or "", x["sec_type"], x.get("fin_sec_ru") or ""),
            "kind": x.get("subcategory_name_ru") or "",
            "currency": cur,
            "nominal": nominal,
            "coupon_type": ctype,
            "link": link,
            "special": " ".join(special)[:700] or None,
            "maturity": _d(t.get("finish_date")),
            "start": _dmy(lab.get("Дата начала обращения")) or _dmy(lab.get("Дата открытия торгов")),
            "amortizing": "амортиз" in name,
            "board": x.get("board_ru") or "",
            "retail": True,
            "price": price,
            "price_is_dirty": "грязн" in subj,
            "last_trade": (x.get("date0") or "")[:10],
            "exchange_ytm": x.get("dohod"),
            "coupons": coupons,
            "history": hist_pts,  # (дата, грязная цена в % номинала, оборот)
            "history_is_dirty": True,
            "url": f"https://kase.kz/ru/investors/{path}/{quote(code)}",
        })
    print()
    return out


# ============================================================ AIX

_AIX_CTYPE = {"fixed": "фиксированная", "floating": "плавающая", "zero": "дисконтная", "capitalized": "капитализируемая"}


def fetch_aix_bonds() -> list[dict]:
    try:
        rows = _get_json(f"{AIX_API}/table/mw-main-records?instrument=&search=&listing_before=&listing_after="
                         f"&listing_between_start=&listing_between_end=&is_etf_etn=true", "bonds/aix_list.json")
    except requests.RequestException as e:
        print(f"  ! AIX недоступна: {e}")
        return []
    today = date.today()
    year_ago = today - timedelta(days=365)
    # только облигации, сукук и коммерческие бумаги; структурные продукты и ETN (тоже «DEBT» на AIX) — не облигации
    sel = [r for r in rows or [] if r.get("assetClass") == "DEBT" and r.get("state") == "Active"
           and re.search(r"bond|sukuk|commercial paper", r.get("instrument") or "", re.I)]
    print(f"  AIX: активных облигаций в листинге: {len(sel)}")
    out, skipped, untraded = [], [], 0
    d_from = (today - timedelta(days=365 * HISTORY_YEARS)).isoformat()
    for i, r in enumerate(sel, 1):
        code = r["secCode"]
        print(f"    [{i}/{len(sel)}] {code}          ", end="\r", flush=True)
        try:
            prof = _get_json(f"{AIX_API}/profile/{quote(code)}", f"bonds/aix_prof_{_safe(code)}.json", max_age_h=24 * 7) or {}
        except requests.RequestException as e:
            skipped.append(f"{code}: {e}")
            continue
        maturity = _d(prof.get("maturityDate"))
        if maturity and maturity <= today:
            continue
        if "%" not in (prof.get("tradingMethod") or "%"):  # котируется не в % от номинала — сравнивать нельзя
            continue
        flt = json.dumps({"secCode": code, "dateFrom": d_from, "dateTo": today.isoformat()})
        try:
            hist = _get_json(f"{AIX_API}/symbol/historical-specific/?filter={quote(flt)}",
                             f"bonds/aix_hist_{_safe(code)}.json") or []
        except requests.RequestException as e:
            skipped.append(f"{code}: {e}")
            continue
        hist_pts = []
        for h in hist if isinstance(hist, list) else []:
            # только дни с реальными сделками (в остальные дни биржа повторяет прошлую цену)
            if h.get("value") and h.get("close") and _d(h.get("date")):
                hist_pts.append((_d(h["date"]), float(h["close"]), float(h.get("value") or 0)))
        hist_pts = _drop_scale_breaks(sorted(hist_pts))
        if not hist_pts or hist_pts[-1][0] < year_ago:  # то же правило, что для KASE: были сделки за последний год
            untraded += 1
            continue
        try:
            cpn = _get_json(f"{AIX_API}/coupon-details/{quote(code)}", f"bonds/aix_cpn_{_safe(code)}.json", max_age_h=72) or []
        except requests.RequestException:
            cpn = []  # у части выпусков (например, дисконтных) графика купонов нет — сервер отвечает 400
        coupons = [{"date": _d(c.get("payment_commencement_date")), "prev": _d(c.get("commencement_date")),
                    "rate": c.get("coupon_rate")} for c in cpn if isinstance(c, dict)]
        instr = r.get("instrument") or ""
        sname = (prof.get("securityName") or "").lower()
        raw_ct = (prof.get("couponType") or "").strip().lower()
        ctype = _AIX_CTYPE.get(raw_ct, "")
        if not ctype and not coupons:
            ctype = "дисконтная" if re.search(r"\bzc\b|zero|discount|commercial paper", sname + " " + instr.lower()) else "нет данных"
        out.append({
            "exchange": "AIX",
            "code": code,
            "isin": r.get("isin") or "",
            "issuer": r.get("issuer") or prof.get("issuer") or "",
            "issuer_full": prof.get("issuer") or r.get("issuer") or "",
            "category": categorize(r.get("issuer") or ""),
            "kind": instr.strip(),
            "currency": prof.get("faceCurrency") or r.get("currency") or "",
            "nominal": _num(prof.get("faceValue")) or 100.0,
            "coupon_type": ctype,
            "link": "rate" if raw_ct == "floating" else None,
            "special": None,
            "maturity": maturity,
            "start": _d(prof.get("issueDate")),
            "amortizing": "amortiz" in sname,
            "board": r.get("segment") or "",
            "retail": "professional" not in instr.lower(),
            "price": hist_pts[-1][1],
            "price_is_dirty": False,
            "last_trade": hist_pts[-1][0].isoformat(),
            "exchange_ytm": None,
            "coupons": coupons,
            "freq": int(_num(prof.get("couponFreq")) or 0) or None,
            "coupon_rate": _num(prof.get("couponRate")),
            "history": hist_pts,  # (дата, ЧИСТАЯ цена в %, оборот) — грязную считаем ниже
            "history_is_dirty": False,
            "url": f"https://market.aixkz.com/details/{quote(code)}/profile",
        })
    print()
    if untraded:
        print(f"  AIX: без сделок за последний год (не включены): {untraded}")
    if skipped:
        print(f"  ! AIX: пропущено выпусков из-за ошибок сервера: {len(skipped)} (например, {skipped[0]})")
    return out


# ============================================================ анализ

def analyze_bonds(raw: list[dict], rf_kzt: float, rf_usd: float) -> dict:
    today = date.today()
    rows = []
    for b in raw:
        last_rate = b.get("coupon_rate")
        if last_rate is None and b["coupons"]:
            known = [c for c in b["coupons"] if c["date"] and c["rate"] is not None]
            last_rate = known[-1]["rate"] if known else None
        no_cf = b["coupon_type"] in ("нет данных", "капитализируемая")  # денежный поток неизвестен
        if no_cf:
            last_rate = None if b["coupon_type"] == "нет данных" else last_rate
        sched = [] if no_cf else build_schedule(b["coupons"], b["maturity"], b.get("freq"), last_rate, b.get("start"))
        def to_dirty():
            return [(d, p if b["history_is_dirty"] else p + accrued(sched, d), v) for d, p, v in b["history"] if d]
        # дата отсечения купона — по падению «грязной» цены (KASE: до даты фиксации; AIX: до даты выплаты)
        detect_ex_dates(sched, to_dirty())
        hist = to_dirty()  # история в «грязных» процентах (для AIX пересчитана с уточнёнными датами отсечения)
        year_ago = today - timedelta(days=365)
        last_year = [h for h in hist if h[0] > year_ago]  # дни со сделками считаем до чистки выбросов
        hist, n_spikes = drop_spikes(hist)
        last_trade = _d(b["last_trade"]) or (hist[-1][0] if hist else None)
        ai_now = accrued(sched, today)
        clean = b["price"]
        if clean is not None and b.get("price_is_dirty"):
            clean -= accrued(sched, last_trade or today)
        if clean is None and hist:
            clean = hist[-1][1] - accrued(sched, hist[-1][0])
        # одна мелкая сделка может пройти по случайной цене. Если последняя цена заметно отличается от медианы последних
        # дней торгов и не подтверждена соседними сделками, доходность и риск считаем по медиане
        price_note, price_off = None, 0.0
        exch_y = b["exchange_ytm"]
        years_left = _years(today, b["maturity"]) if b["maturity"] else None
        recent = [p - accrued(sched, d) for d, p, _ in hist if (today - d).days <= 90 + (today - last_trade).days][-REF_TRADES:] if last_trade else []
        if clean is not None and len(recent) >= 4 and not b["amortizing"]:
            med = statistics.median(recent)
            # три последние сделки рядом — цена действительно сменилась. Чем короче бумага, тем строже допуск:
            # у годовой 1% цены — это 1 п.п. доходности, у трёхлетней — около 0,4
            confirmed = max(recent[-3:]) / min(recent[-3:]) - 1 < 0.005 * min(3.0, max(0.5, years_left or 0.5))
            off = abs(clean / med - 1)
            dy = 0.0
            if off > 0.002 and not no_cf and (years_left or 0) >= 0.25:
                y1, y2 = (ytm(c + ai_now, sched, b["maturity"], today) for c in (clean, med))
                dy = abs(y1 - y2) if y1 is not None and y2 is not None else 99.0
            if not confirmed and (off > 0.05 or dy > 0.5):
                price_off = off
                price_note = (f"последняя сделка прошла по {clean:.2f}%, а обычная цена последних дней торгов — {med:.2f}%. "
                              "Доходность и риск посчитаны по обычной цене").replace(".", ",").replace(", Доход", ". Доход")
                clean = med
                exch_y = None  # доходность биржи посчитана по случайной сделке
        dirty_now = (clean + ai_now) if clean else None
        # для амортизируемых и выпусков без известного графика выплат свой расчёт доходности был бы неверным
        my_ytm = ytm(dirty_now, sched, b["maturity"], today) if dirty_now and not b["amortizing"] and not no_cf else None
        # у выпусков с меняющимся купоном доходность биржи посчитана на день сделки, по старому купону, — берём свою
        y = my_ytm if my_ytm is not None and (b["link"] or exch_y in (None, 0)) else exch_y or None
        cur_rate = next((c["rate"] for c in sched if c["date"] > today), last_rate)
        hold = hold_to_maturity(dirty_now, sched, b["maturity"], today) if my_ytm is not None else None
        # купон, привязанный к ставке, сам под неё подстраивается; привязанный к инфляции — зависит от реальных ставок
        sens = rate_sensitivity(sched, b["maturity"], today, my_ytm) if my_ytm is not None and b["link"] not in ("rate", "inflation") else None
        rows.append({
            **{k: b[k] for k in ("exchange", "code", "isin", "issuer", "issuer_full", "category", "kind", "currency",
                                 "nominal", "coupon_type", "board", "retail", "amortizing", "url")},
            "maturity": b["maturity"].isoformat() if b["maturity"] else None,
            "years_left": years_left,
            "coupon_rate": cur_rate,
            "price": clean,
            "accrued": ai_now,
            "dirty": dirty_now,
            "ytm": y,
            "ytm_calc": my_ytm,
            "last_trade": last_trade.isoformat() if last_trade else None,
            "days_since_trade": (today - last_trade).days if last_trade else None,
            "trade_days_1y": len(last_year),
            "turnover_1y": sum(h[2] for h in last_year),
            "hold_value": hold,
            "price_note": price_note,
            "sens": sens,
            "link": b["link"],
            "special": b["special"],
            "price_off": price_off,
            "last_ref": clean + accrued(sched, hist[-1][0]) if price_note and hist else None,  # «обычная» цена с купоном на день последней сделки
            "spikes_removed": n_spikes,
            "issue_date": b["start"].isoformat() if b.get("start") else None,
            "coupons": [{"date": c["date"].isoformat(), "pay": c["pay"].isoformat(), "prev": c["prev"].isoformat(), "rate": round(c["rate"], 4),
                         "amount": round(coupon_amount(sched, i), 5)} for i, c in enumerate(sched)],
            "hist": {"t": [h[0].isoformat() for h in hist], "p": [round(h[1], 4) for h in hist]},
        })

    # кривая гособлигаций по валютам: медиана доходности в корзинах по сроку
    buckets = [(0, 1), (1, 3), (3, 5), (5, 10), (10, 50)]
    curve: dict[str, list] = {}
    for cur in {r["currency"] for r in rows}:
        pts = [r for r in rows if r["currency"] == cur and r["category"] == "Государственные РК" and r["ytm"] and not r["link"]
               and r["years_left"] and r["years_left"] >= 0.25 and r["trade_days_1y"] >= 5 and 0 < r["ytm"] < 60]
        cv = []
        for lo, hi in buckets:
            ys = sorted(r["ytm"] for r in pts if lo <= r["years_left"] < hi)
            if ys:
                cv.append(((lo + min(hi, 15)) / 2, ys[len(ys) // 2]))
        if cv:
            curve[cur] = cv

    def gov_yield(cur, yrs):
        cv = curve.get(cur)
        if not cv or yrs is None:
            return None
        if yrs <= cv[0][0]:
            return cv[0][1]
        for (x0, y0), (x1, y1) in zip(cv, cv[1:]):
            if x0 <= yrs <= x1:
                return y0 + (y1 - y0) * (yrs - x0) / (x1 - x0)
        return cv[-1][1]

    # плавающие сравниваем с плавающими гособлигациями: доходность «как будто ставка не изменится» у всех завышена одинаково
    gov_float = {}
    for cur in {r["currency"] for r in rows}:
        ys = [r["ytm"] for r in rows if r["currency"] == cur and r["link"] == "rate" and r["category"] == "Государственные РК"
              and r["ytm"] is not None and r["trade_days_1y"] >= 5]
        if ys:
            gov_float[cur] = statistics.median(ys)

    for r in rows:
        g = gov_float.get(r["currency"]) if r["link"] == "rate" else None
        g = g if g is not None else gov_yield(r["currency"], r["years_left"])
        r["gov_yield"] = g
        r["spread"] = (r["ytm"] - g) if (r["ytm"] is not None and g is not None) else None
        rf = rf_kzt if r["currency"] == "KZT" else rf_usd if r["currency"] == "USD" else None
        r["rf"] = rf
        r["vs_deposit"] = (r["ytm"] - rf) if (r["ytm"] is not None and rf is not None) else None
        r["risk"], r["risk_note"] = risk_label(r)
        r["tradable"] = bool(r["trade_days_1y"] >= 5 and r["days_since_trade"] is not None and r["days_since_trade"] <= 90)
        # до погашения меньше 3 месяцев: копеечная разница в цене даёт огромную «годовую» доходность
        r["short"] = bool(r["years_left"] is not None and r["years_left"] < 0.25)
        r["best"] = is_best(r)

    return {"rows": rows, "curve": curve,
            "best_rule": {"min_trade_days": BEST_MIN_TRADE_DAYS, "max_days_since_trade": BEST_MAX_DAYS_SINCE_TRADE}}


REF_TRADES = 10  # по скольким последним дням торгов считается «обычная» цена
BEST_MIN_TRADE_DAYS = 60
BEST_MAX_DAYS_SINCE_TRADE = 30


def is_best(r: dict) -> bool:
    """Фильтр «Лучшие»: ликвидные выпуски с невысоким риском и понятной доходностью. Это отсев, а не рекомендация."""
    return bool(r["trade_days_1y"] >= BEST_MIN_TRADE_DAYS
                and r["days_since_trade"] is not None and r["days_since_trade"] <= BEST_MAX_DAYS_SINCE_TRADE
                and r["risk"] in ("низкий", "умеренный")
                and r["retail"] and not r["short"] and not r["amortizing"]
                and r["price_off"] <= 0.2 and not r["special"] and r["ytm"] is not None and r["ytm_calc"] is not None)


def risk_label(r: dict) -> tuple[str, str]:
    cat, sp, y = r["category"], r["spread"], r["ytm"]
    short = r["years_left"] is not None and r["years_left"] < 0.25
    if y is not None and (y < 0.5 or y > 300) and not short and cat != "Иностранные государства":
        return "нет оценки", "цена последней сделки выглядит нерыночной — доходность по ней не имеет смысла"
    if r["coupon_type"] == "нет данных":
        return "нет оценки", "биржа не публикует график выплат по этому выпуску"
    if y is not None and y > 40 and not short:
        return "очень высокий", "доходность выше 40% — рынок сомневается, что долг вернут полностью"
    # низкая цена — признак проблем, только если у облигации нормальный купон (у бумаг с купоном ~0% она низкая по конструкции)
    if r.get("price") is not None and r["price"] < 70 and not short and cat not in ("Государственные РК", "Иностранные государства") \
            and (r.get("coupon_rate") or 0) >= 2 and not r["amortizing"]:
        return "очень высокий", f"цена {r['price']:.0f}% от номинала — рынок сомневается, что долг вернут полностью"
    if cat in ("Государственные РК", "Международные организации"):
        return "низкий", "Республика Казахстан или международная организация развития"
    if cat == "Иностранные государства":
        if sp is not None and sp < 1:
            return "низкий", "иностранное государство с доходностью не выше казахстанской"
    if cat == "МФО и ломбарды":
        return "высокий", "микрофинансовая организация или ломбард: бизнес чувствителен к кризисам, выпуски небольшие"
    if sp is None:
        return "нет оценки", "не с чем сравнить: нет гособлигаций в этой валюте и сроке"
    if sp < -1 and cat == "Корпоративные":
        return "нет оценки", f"доходность ниже гособлигаций на {-sp:.1f} п.п. — для частной компании это значит, что цена сделки, скорее всего, нерыночная"
    if sp < 2:
        return "умеренный", f"премия к гособлигациям {sp:+.1f} п.п."
    if sp < 6:
        return "повышенный", f"премия к гособлигациям {sp:+.1f} п.п."
    return "высокий", f"премия к гособлигациям {sp:+.1f} п.п. — рынок закладывает заметный риск"


def collect(rf_kzt: float, rf_usd: float) -> dict:
    print("Облигации:")
    raw = fetch_kase_bonds() + fetch_aix_bonds()
    print(f"  всего выпусков: {len(raw)}; считаю доходность и риск...")
    return analyze_bonds(raw, rf_kzt, rf_usd)
