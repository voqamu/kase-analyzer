'use strict';
// Данные и вычисления страницы. Здесь нет обращений к разметке: только DATA (вписывает report.py) и расчёты.
// Формулы перенесены из прежней страницы (template.html) без изменения смысла. Справочник для авторов экранов: README.md.

// ================================================================== данные
const STOCKS = DATA.stocks || [];
const BONDS = ((DATA.bonds && DATA.bonds.rows) || []).map((b) => ({ ...b, name: b.issuer, full_name: b.issuer_full, unit: '%' }));
const BENCH = Object.assign({ usdkzt: { t: [], v: [] }, tonia: { t: [], v: [] }, index: { t: [], v: [] }, usdkzt_now: null, index_now: null }, DATA.bench);
const BACKTEST = DATA.backtest || { ok: false }, DIARY = DATA.diary || {}, ASOF = DATA.asof;
const BEST_RULE = (DATA.bonds && DATA.bonds.best_rule) || { min_trade_days: 60, max_days_since_trade: 30 };

// ================================================================== цвета, шрифты, графика
const U = '#1A2BC4', PALE = '#98A1EC', INK = '#111214', MUT = '#4E525A', OFF = '#646973', GREY = '#7C818B', RULE = '#C9CCD2', HAIR = '#DFE1E6';
const SERIF = "'Source Serif 4',Georgia,serif", SANS = "Commissioner,'Segoe UI',sans-serif";
const NB = '\u00A0';
const WEB = typeof location !== 'undefined' && /^https?:$/.test(location.protocol) && !/^(localhost|127\.0\.0\.1)$/.test(location.hostname); // страница открыта на сайте, а не на своём компьютере: советы про файлы программы не к месту
const VIEWS = [1232, 1000, 760, 560, 350]; // ширина рисунка для классов v5…v1
const f1 = (n) => Math.round(n * 10) / 10;
const line = (pts) => (pts.length ? 'M' + pts.map((p) => f1(p[0]) + ' ' + f1(p[1])).join('L') : 'M0 0');
const seg = (x1, y1, x2, y2) => 'M' + f1(x1) + ' ' + f1(y1) + 'L' + f1(x2) + ' ' + f1(y2);
const T = (x, y, t, o = {}) => ({ x: f1(x), y: f1(y), t, a: o.a || 'start', s: o.s || 14, w: o.w || 400, f: o.serif ? SERIF : SANS, c: o.c || INK });
const textW = (t, size = 14, serif = false) => String(t).replace(/\u00AD/g, '').length * size * (serif ? 0.53 : 0.56); // примерная ширина подписи
const views = (sizes, draw) => sizes.map(([w, h], i) => ({ cls: 'v v' + (5 - i), ...draw(w, h, i) })); // пять рисунков для пяти ширин экрана
function niceStep(span, n = 5) { // шаг сетки 1, 2 или 5 × 10^k, чтобы делений было не больше n
  if (!(span > 0)) return 1;
  const m = Math.pow(10, Math.floor(Math.log10(span / n)));
  return [1, 2, 5, 10].map((k) => +(k * m).toPrecision(12)).find((s) => span / s <= n) || 10 * m;
}
function niceTicks(min, max, n = 5) { // круглые деления внутри [min, max]
  const s = niceStep(max - min || Math.abs(max) || 1, n), out = [];
  for (let i = Math.ceil(min / s - 1e-9); i * s <= max + 1e-9 * s; i++) out.push(+(i * s).toFixed(10));
  return out;
}
function spread(list, gap, lo = -Infinity, hi = Infinity) { // раздвигает подписи [{y}] по высоте, чтобы между ними было не меньше gap; пишет .ly
  const a = [...list].sort((p, q) => p.y - q.y); a.forEach((e) => { e.ly = e.y; });
  for (let k = 0; k < 80; k++) for (let i = 1; i < a.length; i++) { const o = gap - (a[i].ly - a[i - 1].ly); if (o > 0) { a[i].ly += o / 2; a[i - 1].ly -= o / 2; } }
  if (a.length) { const up = lo - a[0].ly; if (up > 0) a.forEach((e) => { e.ly += up; }); const dn = a[a.length - 1].ly - hi; if (dn > 0) a.forEach((e) => { e.ly -= dn; }); }
  return list;
}
// вид переключателя: разметка кнопки берёт on, ink, line, thick
const opt = (on) => ({ on: on ? 'true' : 'false', ink: on ? INK : OFF, line: on ? U : RULE, thick: on ? '3px' : '1px' });

// ================================================================== числа
const num = (v, d = 0) => { if (v == null || isNaN(v)) return '—'; const [a, b] = Math.abs(v).toFixed(d).split('.'); return a.replace(/\B(?=(\d{3})+$)/g, NB) + (b ? ',' + b : ''); }; // без знака!
const sign = (v) => (v < 0 ? '−' : '+');
const neg = (v) => (v < 0 ? '−' : '');
const cut0 = (v, d) => (+Math.abs(v).toFixed(d) === 0 ? 0 : v); // то, что при показе округлится до нуля, — ноль: без «−0,00»
const usd = (v) => '$' + num(v);
const kzt = (v) => num(v) + NB + '₸';
const pct = (v, d = 0) => { if (v == null || isNaN(v)) return '—'; const r = +(Math.abs(v) * 100 + 1e-6).toFixed(d); return (r === 0 ? '' : sign(v)) + num(r, d) + '%'; }; // 0.052 → «+5%»
const share = (v, d = 0) => (v == null || isNaN(v) ? '—' : num(Math.abs(v) * 100 + 1e-9, d) + '%'); // доля без знака: 0.76 → «76%»
const rate = (x, d = 2) => (x == null || isNaN(x) ? '—' : neg(cut0(x, d)) + num(x, d) + '%'); // уже в процентах: 16.09 → «16,09%»
const pp = (x, d = 1) => { if (x == null || isNaN(x)) return '—'; const r = cut0(x, d); return (r > 0 ? '+' : neg(r)) + num(x, d) + NB + 'п.п.'; };
const of100 = (v) => (v == null || isNaN(v) ? null : Math.round(v * 100 + 1e-6)); // вероятность → целое из 100
const CURSYM = { USD: '$', KZT: '₸', EUR: '€', RUB: '₽', CNY: '¥', AED: 'AED', GBP: '£' };
const curSym = (c) => CURSYM[c] || c || '';
const inCur = (text, c) => (c === 'USD' ? '$' + text : text + NB + curSym(c)); // «$12», «12 ₸», «12 €»
const cashDec = (amt, c) => (c !== 'KZT' && Math.abs(amt) < 500 ? 2 : 0); // мелкие суммы в валюте показываем с центами
const cash = (v, c, d = cashDec(v, c)) => (v == null || isNaN(v) ? '—' : neg(cut0(v, d)) + inCur(num(v, d), c));
const cashSign = (v, c, d = cashDec(v, c)) => (v == null || isNaN(v) ? '—' : (cut0(v, d) > 0 ? '+' : neg(cut0(v, d))) + inCur(num(v, d), c));
function cashShort(v, c) { // для осей и узких мест: «1,34 млн ₸», «250 тыс. ₸», «$1 300»
  const a = Math.abs(v), t = (x) => num(x, 2).replace(/,?0+$/, ''), up = (lim, k) => a >= lim * (1 - k); // порог чуть ниже круглого: 999 999 — это «1 млн», а не «1 000 тыс.»
  if (v == null || isNaN(v)) return '—';
  for (const [lim, name] of [[1e12, 'трлн'], [1e9, 'млрд'], [1e6, 'млн']]) if (up(lim, lim === 1e6 ? 5e-5 : 5e-6)) return neg(v) + inCur(t(Math.max(a / lim, 1)) + NB + name, c);
  if (a >= 1e5) return neg(v) + inCur(num(a / 1e3, a % 1e3 ? 1 : 0).replace(/,0$/, '') + NB + 'тыс.', c);
  const d = a < 10 && a % 1 ? 2 : 0; return neg(cut0(v, d)) + inCur(num(a, d), c);
}
const price = (x, c) => (x == null ? '—' : inCur(num(x, x >= 1000 || x % 1 === 0 ? 0 : 2), c)); // цена бумаги
const big = (x, c) => { // крупные суммы отчётности: «975,9 млрд ₸»
  if (x == null) return '—'; const a = Math.abs(x), t = a >= 1e12 ? num(a / 1e12, 2) + NB + 'трлн' : a >= 1e9 ? num(a / 1e9, 1) + NB + 'млрд' : a >= 1e6 ? num(a / 1e6, 1) + NB + 'млн' : num(a);
  return neg(x) + (c ? inCur(t, c) : t); };
const mult = (x) => (x == null ? '—' : x >= 100 ? '>100' : neg(x) + num(x, 1)); // P/E и подобное
function parseNum(s) { // «1 234,56», «1234.56», «1,234.56», «$1 000», «500 ₸» → число; не число → NaN
  let t = String(s ?? '').replace(/[\s\u00a0\u202f]/g, '').replace(/^[$₸]|[$₸]$/g, ''); if (!t) return NaN;
  const c = t.lastIndexOf(','), p = t.lastIndexOf('.');
  if (c >= 0 && p >= 0) t = c > p ? t.replace(/\./g, '').replace(',', '.') : t.replace(/,/g, '');
  else if (c >= 0) t = t.indexOf(',') === c ? t.replace(',', '.') : t.replace(/,/g, '');
  else if (t.indexOf('.') !== p) t = t.replace(/\./g, '');
  return /^\d*\.?\d+$|^\d+\.$/.test(t) ? +t : NaN;
}
const parseSum = (s) => { // то же для суммы вложения: «1,234» и «12.500» — тысячи, но «0,125» и «1,234.567» — дробь; больше нуля, иначе NaN
  const t = String(s ?? '').replace(/[\s\u00a0\u202f$₸]/g, ''), v = /^[1-9]\d{0,2}(?:(?:,\d{3})+|(?:\.\d{3})+)$/.test(t) ? +t.replace(/[.,]/g, '') : parseNum(s);
  return v > 0 && v <= 1e13 ? v : NaN; };
const showSum = (v) => (v == null || isNaN(v) ? '' : num(v, v % 1 ? 2 : 0)); // число → текст для поля ввода

// ================================================================== русские слова
const plural = (n, one, two, five) => { const a = Math.abs(n), d = a % 10, h = a % 100; return a % 1 ? two : d === 1 && h !== 11 ? one : d > 1 && d < 5 && (h < 12 || h > 14) ? two : five; };
const WORDS = {
  paper: ['бумага', 'бумаги', 'бумаг'], share: ['акция', 'акции', 'акций'], fund: ['фонд', 'фонда', 'фондов'], bond: ['облигация', 'облигации', 'облигаций'],
  issue: ['выпуск', 'выпуска', 'выпусков'], day: ['день', 'дня', 'дней'], week: ['неделя', 'недели', 'недель'], month: ['месяц', 'месяца', 'месяцев'], year: ['год', 'года', 'лет'],
  buy: ['покупка', 'покупки', 'покупок'], record: ['запись', 'записи', 'записей'], forecast: ['прогноз', 'прогноза', 'прогнозов'], payment: ['выплата', 'выплаты', 'выплат'],
  chance: ['шанс', 'шанса', 'шансов'], piece: ['штука', 'штуки', 'штук'], times: ['раз', 'раза', 'раз'], split: ['сделка', 'сделки', 'сделок'], hit: ['попадание', 'попадания', 'попаданий'],
};
const word = (n, w) => plural(n, ...(Array.isArray(w) ? w : WORDS[w])); // word(3, 'paper') → «бумаги»
const count = (n, w) => num(n, n % 1 ? 1 : 0) + NB + word(n, w); // count(3, 'paper') → «3 бумаги»
const NUMN = { m: ['ноль', 'один', 'два'], f: ['ноль', 'одна', 'две'], n: ['ноль', 'одно', 'два'] }, NUMR = ['три', 'четыре', 'пять', 'шесть', 'семь', 'восемь', 'девять', 'десять'];
const NUMG = { m: ['нуля', 'одного'], f: ['нуля', 'одной'], n: ['нуля', 'одного'] }, NUMH = ['двух', 'трёх', 'четырёх', 'пяти', 'шести', 'семи', 'восьми', 'девяти', 'десяти'];
const numWord = (n, g = 'f') => (n < 3 ? NUMN[g][n] : NUMR[n - 3]) || num(n); // «шесть»; больше десяти цифрами
const numGen = (n, g = 'f') => (n < 2 ? NUMG[g][n] : NUMH[n - 2]) || num(n); // «шести» (родительный)
const cap = (s) => (s ? s[0].toUpperCase() + s.slice(1) : '');
const listAnd = (a) => (a.length < 2 ? a.join('') : a.slice(0, -1).join(', ') + ' и' + NB + a[a.length - 1]);

// ================================================================== даты (везде строки ГГГГ-ММ-ДД)
const DAY = 864e5;
const NOM = ['январь', 'февраль', 'март', 'апрель', 'май', 'июнь', 'июль', 'август', 'сентябрь', 'октябрь', 'ноябрь', 'декабрь'];
const OF = ['января', 'февраля', 'марта', 'апреля', 'мая', 'июня', 'июля', 'августа', 'сентября', 'октября', 'ноября', 'декабря'];
const IN = ['январе', 'феврале', 'марте', 'апреле', 'мае', 'июне', 'июле', 'августе', 'сентябре', 'октябре', 'ноябре', 'декабре'];
const YM = (s) => [+s.slice(0, 4), +s.slice(5, 7) - 1, +s.slice(8, 10)];
const fmtDate = (s) => (s ? s.slice(8, 10) + '.' + s.slice(5, 7) + '.' + s.slice(0, 4) : '—'); // 27.12.2026
const dayMonth = (s) => (s ? YM(s)[2] + NB + OF[YM(s)[1]] : '—'); // 27 декабря
const dateLong = (s) => (s ? dayMonth(s) + NB + YM(s)[0] : '—'); // 27 декабря 2026
const monthIn = (s, year = true) => 'в' + NB + IN[YM(s)[1]] + (year ? NB + YM(s)[0] : ''); // в декабре 2026
const monthNom = (s, year = true) => NOM[YM(s)[1]] + (year ? NB + YM(s)[0] : ''); // декабрь 2026
const iso = (ms) => new Date(ms).toISOString().slice(0, 10);
const ms = (s) => Date.parse(s);
const addDays = (s, n) => iso(ms(s) + n * DAY);
const addMonths = (s, n) => { const [y, m, d] = YM(s), last = new Date(Date.UTC(y, m + n + 1, 0)).getUTCDate(); return iso(Date.UTC(y, m + n, Math.min(d, last))); }; // 31 марта минус месяц — 28 февраля
const monthsAgo = (n) => addMonths(ASOF, -n);
const daysBetween = (a, b) => Math.round((new Date(b) - new Date(a)) / DAY);
function parseDate(s) { // «27.12.2025», «7/1/25», «2025-12-27» → ГГГГ-ММ-ДД; не дата → ''
  const t = String(s ?? '').trim(); let y, m, d, r;
  if ((r = /^(\d{4})-(\d{1,2})-(\d{1,2})$/.exec(t))) [, y, m, d] = r; else if ((r = /^(\d{1,2})[.\/ -](\d{1,2})[.\/ -](\d{4}|\d{2})$/.exec(t))) [, d, m, y] = r; else return '';
  if (y.length === 2) y = '20' + y; const x = new Date(Date.UTC(+y, m - 1, +d));
  return x.getUTCFullYear() === +y && x.getUTCMonth() === m - 1 && x.getUTCDate() === +d ? iso(+x) : '';
}
const dateGrid = (d0, n, d1 = ASOF) => { const a = ms(d0) / DAY, z = ms(d1) / DAY; return Array.from({ length: n + 1 }, (_, i) => iso(Math.floor(a + (z - a) * i / n + 1e-9) * DAY)); }; // n+1 дата через равные промежутки

// ================================================================== названия бумаг
// код: [понятное название, слова для поиска]
const NAMES = {
  HSBK: ['Народный Банк', 'халык halyk'], HSBKd: ['Народный Банк', 'халык halyk'], KMGZ: ['КазМунайГаз', 'кмг kazmunaygas'], KZTO: ['КазТрансОйл', 'kaztransoil'], KSPI: ['Kaspi.kz', 'каспи'], KSPId: ['Kaspi.kz', 'каспи'],
  KZAP: ['Казатомпром', 'kazatomprom уран'], KZAPd: ['Казатомпром', 'kazatomprom уран'], CCBN: ['Банк ЦентрКредит', 'бцк centercredit'], CCBNp: ['Банк ЦентрКредит', 'бцк centercredit'], KZTK: ['Казахтелеком', 'kazakhtelecom'], KZTKp: ['Казахтелеком', 'kazakhtelecom'],
  AIRA: ['Эйр Астана', 'air astana эир'], AIRAd: ['Эйр Астана', 'air astana эир'], KEGC: ['KEGOC', 'кегок'], KCEL: ['Kcell', 'кселл'], ASBN: ['ForteBank', 'форте'], IFDR: ['Teniz Capital', 'тениз'], KASE: ['Биржа KASE', 'казахстанская фондовая биржа'],
  UTMK: ['УКТМК', 'усть-каменогорский титано-магниевый комбинат'], UTMKp: ['УКТМК', 'усть-каменогорский титано-магниевый комбинат'], RAHT: ['Рахат', 'лотте lotte rakhat'], AKZM: ['Актюбинский завод металло\u00ADконструкций', ''], AZNO: ['Актюбинский завод нефтяного оборудования', ''],
  ALMS: ['Алтыналмас', ''], ASLF: ['Freedom Life', 'фридом страхование жизни'], SKSL: ['Standard Life', 'страхование жизни'], SABR: ['Sinoasia B&R', 'синоазия страховая'], SABRp: ['Sinoasia B&R', 'синоазия страховая'], EXCS: ['Товарная биржа «Каспий»', ''], EXCSp: ['Товарная биржа «Каспий»', ''],
  FHRP: ['Холдинг «Республика»', 'финансовый'], KZIK: ['Казахстанская жилищная компания', 'ипотека'], TSBN: ['Alatau City Bank', 'джусан jusan'], TSBNp: ['Alatau City Bank', 'джусан jusan'], ULBS: ['Ulmus Besshoky', 'улмус бесшокы'], FFIN: ['Фридом Финанс', 'freedom'], CORE_KZ: ['Solidcore Resources', 'полиметалл polymetal'],
  FRHC_KZ: ['Freedom Holding', 'фридом'], AAPL_KZ: ['Apple', 'эпл эппл'], MSFT_KZ: ['Microsoft', 'майкрософт'], GOOG_KZ: ['Alphabet (Google)', 'гугл'], AMZN_KZ: ['Amazon', 'амазон'], META_KZ: ['Meta', 'мета фейсбук facebook'], NVDA_KZ: ['NVIDIA', 'нвидиа энвидиа'], TSLA_KZ: ['Tesla', 'тесла'], NFLX_KZ: ['Netflix', 'нетфликс'],
  KO_KZ: ['Coca-Cola', 'кока кола'], MA_KZ: ['Mastercard', 'мастеркард'], V_KZ: ['Visa', 'виза'], XOM_KZ: ['ExxonMobil', ''], AMD_KZ: ['AMD', 'advanced micro devices'], SBUX_KZ: ['Starbucks', 'старбакс'], INTC_KZ: ['Intel', 'интел'], NKE_KZ: ['Nike', 'найк'], ORCL_KZ: ['Oracle', 'оракл'], CRM_KZ: ['Salesforce', ''], BA_KZ: ['Boeing', 'боинг'],
  DIS_KZ: ['Disney', 'дисней'], QCOM_KZ: ['Qualcomm', ''], PYPL_KZ: ['PayPal', 'пейпал'], PFE_KZ: ['Pfizer', 'пфайзер'], UBER_KZ: ['Uber', 'убер'], F_KZ: ['Ford Motor', 'форд'], JPM_KZ: ['JPMorgan Chase', ''], LLY_KZ: ['Eli Lilly', ''], SPCX_KZ: ['SpaceX', 'space exploration'], ANT_KZ: ['Anthropic', ''], GALP_KZ: ['Galp Energia', ''],
  BABAd: ['Alibaba', 'алибаба'], BIDUd: ['Baidu', 'байду'], HEPSd: ['Hepsiburada', 'd-market'], SKHYd: ['SK hynix', ''], NBIS_KZ: ['Nebius', 'яндекс'], SMCI_KZ: ['Super Micro Computer', ''], GB_ALTN: ['AltynGold', ''],
  SPY_KZ: ['Фонд S&P 500', 'spdr'], QQQ_KZ: ['Фонд Nasdaq-100', 'invesco'], GLD_KZ: ['Фонд золота', 'золото gold spdr'], GDX_KZ: ['Фонд золотодобытчиков', 'gold vaneck'], SLV_KZ: ['Фонд серебра', 'серебро silver ishares'], ASKQ: ['Altyn Samruk Qazaqstan', 'алтын самрук'], ASKQp: ['Altyn Samruk Qazaqstan', 'алтын самрук'], BITO_KZ: ['Фонд биткоина', 'биткойн bitcoin'], BITI_KZ: ['Фонд против биткоина', 'биткойн bitcoin'], IBIT_KZ: ['Фонд биткоина iShares', 'биткойн bitcoin'],
  ETHA_KZ: ['Фонд эфира', 'ethereum эфириум'], ETHT_KZ: ['Фонд удвоенного эфира', 'ethereum эфириум'], SOLZ_KZ: ['Фонд Solana', 'солана'], FLGB_KZ: ['Фонд акций Великобритании', 'franklin'], EWQ_KZ: ['Фонд акций Франции', 'ishares msci'], FXI_KZ: ['Фонд крупных компаний Китая', 'ishares china'], ICLN_KZ: ['Фонд чистой энергетики', 'ishares'],
  XLP_KZ: ['Фонд повседневных товаров США', 'spdr'], XLU_KZ: ['Фонд коммунальных компаний США', 'spdr'], PHO_KZ: ['Фонд водных ресурсов', 'invesco'], BOTZ_KZ: ['Фонд роботов и ИИ', 'global x'], URA_KZ: ['Фонд урана', 'global x'], BIL_KZ: ['Фонд коротких гособлигаций США', 'spdr bloomberg'], TLT_KZ: ['Фонд длинных гособлигаций США', 'ishares treasury'],
  LQD_KZ: ['Фонд надёжных корпоративных облигаций США', 'ishares iboxx'], HYG_KZ: ['Фонд высокодоходных облигаций США', 'ishares iboxx'], IGLB_KZ: ['Фонд длинных корпоративных облигаций США', 'ishares'],
  BCCI_cc: ['ЦентрКредит-\u2060Валютный', ''], BCCIrb: ['ЦентрКредит «Разумный баланс»', ''], BCCIeur: ['BCC Euro', ''], CSECgm: ['Сентрас «Глобальные рынки»', ''], KASXf: ['Фонд индекса KASE', 'bcc'], MBM_f: ['Фонд MBM Index KASE', 'bcc'], TNSRef: ['EURO-FINANCE', 'закрытый паевой'], STDIprm: ['Standard Prime', ''],
};
// родительный падеж есть только у пяти быстрых бумаг, остальные ставим в кавычки после общего слова: «в акции «Рахат»»
const GEN = { HSBK: 'Народного Банка', KMGZ: 'КазМунайГаза', KZTO: 'КазТрансОйла', KSPI: 'Kaspi.kz', KZAP: 'Казатомпрома' };
const QUICK = ['HSBK', 'KMGZ', 'KZTO', 'KSPI', 'KZAP'];
const MANAGERS = ['SPDR', 'iShares', 'Invesco', 'VanEck', 'ProShares', 'Franklin', 'Global X', 'Volatility Shares'];
const bareName = (n) => { // название из данных биржи, приведённое к короткому виду
  const q = /"([^"]+)"/.exec(n);
  if (/ИПИФ|ОПИФ|инвестиционный фонд/.test(n)) return (q ? q[1] : n.replace(/^.*(ИПИФ|ОПИФ|фонд\S*)\s*/, '')).trim();
  return n.replace(/^The /, '').replace(/,? (Inc\.?|Corp\.?|Corporation|Company|PBC|plc|N\.V\.|& Co\.|Ltd\.?|Holdings?|Group Holding)(?=[\s,.]|$)\.?/gi, '').replace(/^Национальная (атомная )?компания "(.+)"$/, '$2').replace(/\s+/g, ' ').replace(/^[ ,"]+|[ ,"]+$/g, '');
};
const stockName = (s) => (NAMES[s.code] ? NAMES[s.code][0] : bareName(s.name || s.code));
const isFund = (s) => s.asset_class === 'Фонды';
const isPref = (s) => /привилег/.test(s.kind || '');
const isReceipt = (s) => s.sec_type === 'dept' || /расписк/.test(s.kind || '');
const stockGroup = (s) => (isFund(s) ? 'fund' : /_KZ$/.test(s.code) || s.segment === 'KASE Global' ? 'us' : 'kz'); // 'kz' казахстанские, 'us' зарубежные, 'fund' фонды
const GROUPS = { kz: 'казахстанские', us: 'зарубежные', fund: 'фонды' };
const managerName = (s) => (!isFund(s) ? '' : /:/.test(s.name) ? s.name.split(':')[0].replace(/^Инвестиционная компания /, '') : MANAGERS.find((m) => (s.name + ' ' + (s.fund_manager || '')).toLowerCase().includes(m.toLowerCase())) || (s.fund_manager || '').trim());
const stockNote = (s) => (isFund(s) ? (/^фонд/i.test(stockName(s)) ? managerName(s) : 'фонд' + NB + managerName(s)) : isReceipt(s) ? 'расписка' + (s.currency === 'USD' ? ' в' + NB + 'долларах' : '') : isPref(s) ? 'привилегированная' : ''); // уточнение мелким шрифтом
const stockTitle = (s) => stockName(s) + (isReceipt(s) && NAMES[s.code] && STOCKS.some((x) => x.org_code === s.org_code && x !== s) ? ', расписка' : isPref(s) ? ', привилегированная' : ''); // название, по которому бумагу не спутать

const ISSUERS = {
  'Минфин': 'Минфин Казахстана', 'MINISTRY OF FINANCE OF THE REPUBLIC OF KAZAKHSTAN': 'Минфин Казахстана', 'Министерство финансов США': 'Минфин США', 'Министерства финансов Королевства Саудовской Аравии': 'Минфин Саудовской Аравии', 'Национальный Банк': 'Нацбанк Казахстана',
  'Казахстанский фонд устойчивости': 'Фонд устойчивости', 'Национальный инвестиционный холдинг "Байтерек"': 'Холдинг «Байтерек»', 'Фонд национального благосостояния "Самрук-Қазына': 'Самрук-Қазына', 'Национальная компания "Қазақстан темір жолы"': 'Қазақстан темір жолы', 'Народный Банк Казахстана': 'Народный Банк',
  'Национальная компания "QazaqGaz"': 'QazaqGaz', 'АК Алтыналмас': 'Алтыналмас', 'Казахстанская Жилищная Компания': 'Казахстанская жилищная компания', 'Bank Bank RBK JSC': 'Bank RBK', 'KazMunayGas': 'КазМунайГаз',
  "JSC 'Home Credit Bank' (SB of JSC 'ForteBank')": 'Home Credit Bank', 'Частная компания BI Development Ltd.': 'BI Development', 'BI Development Ltd. Private company': 'BI Development', 'Частная компания JET Group Ltd.': 'Jet Group', 'JET GROUP LTD': 'Jet Group',
  'Компания специального назначения Asia Minerals Resource SPC Limited': 'Asia Mineral Resource', 'Asia Mineral Resource SPC Ltd.': 'Asia Mineral Resource', 'FREEDOM FINANCE SPC LTD': 'Freedom Finance SPC', 'Microfinance Organization GoldFinMarket LLP': 'МФО GoldFinMarket', 'Микрофинансовая организация "Шинхан Финанс"': 'МФО Шинхан Финанс',
  'ALTYNGOLD PLC': 'AltynGold', 'Capital Leasing Group (Капитал Лизинг Груп)': 'Capital Leasing Group', 'Специальная финансовая компания "СМК ФФ-2"': 'СФК СМК ФФ-2',
};
const issuerCache = {};
function issuerName(b) { // понятное имя заёмщика; можно передать облигацию или строку
  const raw = String((b && b.issuer) ?? b ?? '').trim(); if (issuerCache[raw]) return issuerCache[raw]; if (ISSUERS[raw]) return ISSUERS[raw];
  let n = raw.replace(/\s*\([^)]*[А-Яа-яЁё][^)]*\)/g, '').replace(/^Национальная (атомная )?компания\s+/, '').replace(/^(Частная компания|АО|ТОО)\s+/, '').replace(/["«»“”]|(^|\s)'|'(?=\s|$)/g, ' ')
    .replace(/,?\s*(LLP|Limited Liability Partnership|Joint Stock Company|JSC|LTD\.?|Limited|Private company)(?=[\s,.]|$)\.?/gi, ' ').replace(/\s+/g, ' ').trim();
  n = n.replace(/\b[A-Z]{4,}\b/g, (w) => (/^(KEGOC|KASE|CITIX|MOST)$/.test(w) ? w : w[0] + w.slice(1).toLowerCase()));
  return (issuerCache[raw] = n || raw);
}
const bondTitle = (b) => issuerName(b) + ', ' + b.code;
const bondKey = (b) => b.code + ' · ' + b.exchange; // так бумага записана в поле «Бумага» портфеля

// бумага любого вида: {kind: 's'|'b', o: строка DATA}
const asPaper = (o) => (o ? { kind: 'exchange' in o ? 'b' : 's', o } : null);
const findStock = (code) => STOCKS.find((s) => s.code === code) || STOCKS.find((s) => s.code.toLowerCase() === String(code || '').toLowerCase()) || null;
const findBond = (ex, code) => { const e = String(ex || '').toLowerCase(), c = String(code || '').toLowerCase(); return BONDS.find((b) => b.code === code && (!ex || b.exchange === ex)) || BONDS.find((b) => b.code.toLowerCase() === c && (!e || b.exchange.toLowerCase() === e)) || null; };
const stockHref = (s) => '#/stock/' + encodeURIComponent(s.code);
const bondHref = (b) => '#/bond/' + encodeURIComponent(b.exchange) + '/' + encodeURIComponent(b.code);
const paperHref = (p) => (p.kind === 's' ? stockHref(p.o) : bondHref(p.o));
const paperName = (p) => (p.kind === 's' ? stockTitle(p.o) : issuerName(p.o));
const paperNote = (p) => (p.kind === 's' ? [p.o.code, stockNote(p.o)].filter(Boolean).join(', ') : ['облигация', p.o.code, p.o.exchange, p.o.maturity ? 'до' + NB + fmtDate(p.o.maturity) : ''].filter(Boolean).join(', '));
const inQuotes = (n) => (/[«»]/.test(n) ? n.replace(/«/g, '„').replace(/»/g, '“') : n).replace(/^(.*)$/, '«$1»');
// подлежащее для вывода: {t: текст, many: множественное число}. «Народный Банк обогнал», «Акции «Рахат» обогнали», «Облигации KEGOC обогнали»
function paperSubject(p) {
  if (p.kind === 'b') return { t: 'Облигации «' + issuerName(p.o).replace(/[«»]/g, '') + '»', many: true };
  const s = p.o, n = stockName(s);
  if (GEN[s.code]) return { t: n, many: false };
  if (isFund(s)) return { t: /^Фонд/.test(n) ? n : 'Фонд ' + inQuotes(n), many: false };
  return { t: (isReceipt(s) ? 'Расписки ' : isPref(s) ? 'Привилегированные акции ' : 'Акции ') + inQuotes(n), many: true };
}
const verb = (subj, one, many) => (subj.many ? many : one);
// «в акции Народного Банка», «в акции «Рахат»», «в фонд «allEM»», «в облигации «KEGOC»»
const intoPaper = (p) => (p.kind === 'b' ? 'в' + NB + 'облигации «' + issuerName(p.o).replace(/[«»]/g, '') + '»' : GEN[p.o.code] ? 'в' + NB + 'акции ' + GEN[p.o.code] : isFund(p.o) ? 'в' + NB + (/^Фонд/.test(stockName(p.o)) ? 'ф' + stockName(p.o).slice(1) : 'фонд ' + inQuotes(stockName(p.o))) : 'в' + NB + (isReceipt(p.o) ? 'расписки ' : isPref(p.o) ? 'привилегированные акции ' : 'акции ') + inQuotes(stockName(p.o)));

// ---- поиск
const clean = (s) => String(s ?? '').toLowerCase().replace(/ё/g, 'е').replace(/[\u00AD\u2060]/g, '').replace(/[«»„“"'.,()_\-–—·:/\s]+/g, ' ').trim();
STOCKS.forEach((s) => { s.find = clean([s.code, stockName(s), stockNote(s), s.name, s.full_name, s.name_en, s.fund_manager, s.isin, NAMES[s.code] && NAMES[s.code][1], isFund(s) ? 'фонд' : 'акция'].join(' ')); });
BONDS.forEach((b) => { b.find = clean([b.code, issuerName(b), b.issuer, b.issuer_full, b.isin, b.exchange, 'облигация'].join(' ')); });
const matches = (o, q) => { const w = clean(q).split(' ').filter(Boolean); return w.every((x) => o.find.includes(x)); }; // все слова запроса есть в бумаге
function findPapers(q, limit = 8, what = 'all') { // поиск по всем бумагам: сначала точный код, потом начало названия, потом прочие. what: 'all' | 's' | 'b'
  const t = clean(q); if (!t) return []; const out = [];
  const add = (o, kind, name) => { if (!matches(o, q)) return; const c = clean(o.code), n = clean(name); out.push([c === t ? 0 : n === t ? 1 : n.startsWith(t) || c.startsWith(t) ? 2 : (' ' + n).includes(' ' + t) ? 3 : 4, kind === 's' ? 0 : 1, -(o.turnover_1y || 0), { kind, o }]); };
  if (what !== 'b') STOCKS.forEach((s) => add(s, 's', stockName(s))); if (what !== 's') BONDS.forEach((b) => add(b, 'b', issuerName(b)));
  return out.sort((a, b) => a[0] - b[0] || a[1] - b[1] || a[2] - b[2]).slice(0, limit).map((a) => a[3]);
}
function sortNull(rows, get, dir = -1) { // сортировка, при которой пустые значения всегда в конце; dir: 1 по возрастанию, -1 по убыванию
  return rows.map((r, i) => [r, get(r), i]).sort((a, b) => { const x = a[1], y = b[1]; if (x == null && y == null) return a[2] - b[2]; if (x == null) return 1; if (y == null) return -1;
    return (typeof x === 'string' ? x.localeCompare(y, 'ru') : x - y) * dir || a[2] - b[2]; }).map((a) => a[0]);
}

// ================================================================== ряды и ориентиры
function lastIdx(ts, date) { // индекс последней точки с датой ≤ date, иначе -1
  let a = 0, b = ts.length - 1, r = -1;
  while (a <= b) { const m = (a + b) >> 1; if (ts[m] <= date) { r = m; a = m + 1; } else b = m - 1; }
  return r;
}
function seriesAt(ser, date) { const i = lastIdx(ser.t, date); return i < 0 ? null : ser.v[i]; }
const TONIA_OK = BENCH.tonia.t.length > 0; // false — депозит посчитан по сегодняшней ставке, экран обязан это написать
function toniaGrowth(d0, d1 = ASOF) { // во сколько раз вырос тенге на депозите под TONIA с d0 до d1
  let g = 1; const t = BENCH.tonia.t, v = BENCH.tonia.v, N = (x) => new Date(x).getTime() / DAY, a = N(d0), z = N(d1);
  if (!t.length) return z > a ? (1 + DATA.rf_kzt / 100 * 7 / 365) ** ((z - a) / 7) : 1; // история ставки не загрузилась: считаем по сегодняшней, TONIA_OK об этом скажет
  for (let i = 0; i < t.length; i++) { const end = i === t.length - 1 ? z : Math.min(N(t[i]), z), n = end - Math.max(a, N(t[i]) - 7); if (n > 0) g *= 1 + v[i] / 100 * n / 365; }
  return g;
}
const fxAt = (d) => (d >= ASOF ? BENCH.usdkzt_now : seriesAt(BENCH.usdkzt, d)); // тенге за доллар на дату; null — курса ещё нет
const FX_FROM = BENCH.usdkzt.t[0] || '2012-01-01'; // раньше этой даты курса доллара нет
const rfOf = (s) => (s.currency === 'USD' ? DATA.rf_usd : DATA.rf_kzt) / 100; // ставка депозита в валюте бумаги, доля
const change = (now, was) => (now == null || !was ? null : now / was - 1);
const market = () => { const d = monthsAgo(12); return { index: BENCH.index_now, indexYear: change(BENCH.index_now, seriesAt(BENCH.index, d)), usd: BENCH.usdkzt_now, usdYear: change(BENCH.usdkzt_now, seriesAt(BENCH.usdkzt, d)) }; };

function priceOn(s, d0) { // цена последней сделки на дату d0 и сколько дней назад она была: {p, date, gap} или null
  const D = s.daily;
  if (D && D.t.length && d0 >= D.t[0]) { const i = lastIdx(D.t, d0); return { p: D.c[i], date: D.t[i], gap: daysBetween(D.t[i], d0) }; }
  const C = s.chart; if (!C) return null; const i = lastIdx(C.t, d0);
  if (i < 0) return null;
  let j = i; while (j > 0 && !(C.k[j] > 0)) j--; // неделя, в которой реально была сделка
  return { p: C.c[i], date: s.last_trade && C.t[j] > s.last_trade ? s.last_trade : C.t[j], gap: Math.max(0, daysBetween(C.t[j], d0) - 6) };
}
function maxJump(s, d0) { // самое резкое недельное изменение цены за период (признак нераспознанного сплита)
  const C = s.chart; let m = 0;
  for (let j = Math.max(1, lastIdx(C.t, d0) + 1); j < C.c.length; j++) m = Math.max(m, Math.abs(Math.log(C.c[j] / C.c[j - 1])));
  return m;
}
const firstTrade = (p) => (p.kind === 's' ? (p.o.chart ? p.o.chart.t[0] : null) : p.o.hist && p.o.hist.t.length ? p.o.hist.t[0] : null);

// ================================================================== калькулятор «если бы я вложил»
const TERMS = [[1, 'месяц', 'за месяц'], [3, '3 месяца', 'за три месяца'], [6, 'полгода', 'за полгода'], [12, 'год', 'за год'], [36, '3 года', 'за три года'], [60, '5 лет', 'за пять лет']];
const divNow = (s, d) => d.per_share / pfUnits(s, d.ex, ASOF); // дивиденд в расчёте на сегодняшнюю акцию: цены уже пересчитаны на сплит, выплаты — нет
function calcOne(s, d0, amt, ic, fx0, fxN, withDiv) { // акция или фонд; ic — валюта вложения; результат {value, profit, ret, liquid, stale, suspicious, …} либо {skip}
  if (!s.chart || s.price == null) return null;
  const po = priceOn(s, d0);
  if (!po) return { s, skip: 'young' };
  const p0 = po.p, sc = s.currency;
  if (sc !== ic && (fx0 == null || fxN == null)) return { s, skip: 'young' };
  const to0 = sc === ic ? 1 : (ic === 'USD' ? fx0 : 1 / fx0); // валюта инвестора → валюта бумаги
  const toN = sc === ic ? 1 : (ic === 'USD' ? 1 / fxN : fxN); // валюта бумаги → валюта инвестора
  const units = amt * to0 / p0;
  let dps = 0;
  if (withDiv) for (const d of s.dividends || []) if (d.ex && d.ex > d0 && d.ex <= ASOF) dps += divNow(s, d);
  const value = units * (s.price + dps) * toN, fxEffect = sc === ic ? 0 : (toN * to0 - 1); // как изменился курс сам по себе
  const stale = (s.days_since_trade || 0) > 30;
  return { s, p0, d0trade: po.date, gap: po.gap, pN: s.price, dps, units, value, profit: value - amt, ret: value / amt - 1,
    priceRet: s.price / p0 - 1, fxEffect, liquid: po.gap <= 14 && !stale, stale, suspicious: maxJump(s, d0) > Math.log(1.6) || /хаотично/.test(s.reason || '') };
}
function bondRet(b, d0) { // полная доходность с даты d0: изменение грязной цены + выплаченные купоны (в валюте облигации)
  const H = b.hist; if (!H || !H.t.length) return null;
  const i = lastIdx(H.t, d0); if (i < 0) return null;
  const n = H.t.length - 1; if (H.t[n] <= d0) return { nosince: true };
  const p0 = H.p[i], pN = b.last_ref ?? H.p[n]; // случайную последнюю цену заменяем обычной
  // купон достаётся покупателю, если сделка покупки была до даты отсечения (c.date), а последняя цена — уже после неё
  let cpn = 0; for (const c of b.coupons || []) if (c.date > H.t[i] && c.date <= H.t[n]) cpn += c.amount;
  let jump = 0; for (let j = Math.max(1, i + 1); j <= n; j++) jump = Math.max(jump, Math.abs(Math.log(H.p[j] / H.p[j - 1])));
  // цена покупки сильно отличается от сделок рядом (±30 дней) — вероятно, нерыночная сделка
  const near = []; for (let j = 0; j <= n; j++) if (j !== i && Math.abs(daysBetween(H.t[j], H.t[i])) <= 30) near.push(H.p[j]);
  near.sort((x, y) => x - y);
  if (near.length >= 2 && Math.abs(p0 / near[near.length >> 1] - 1) > 0.1) jump = Math.max(jump, 1);
  return { p0, pN, d0trade: H.t[i], gap: daysBetween(H.t[i], d0), tN: H.t[n], cpn, ret: (pN + cpn) / p0 - 1, jump };
}
function calcBond(b, d0, amt, ic, fx0, fxN) {
  if (b.currency !== 'USD' && b.currency !== 'KZT') return { s: b, skip: 'cur' };
  if (!b.hist || !b.hist.t.length) return { s: b, skip: 'nohist' };
  const r = bondRet(b, d0); if (!r) return { s: b, skip: 'young' };
  if (r.nosince) return { s: b, skip: 'nosince' };
  const sc = b.currency;
  if (sc !== ic && (fx0 == null || fxN == null)) return { s: b, skip: 'young' };
  const to0 = sc === ic ? 1 : (ic === 'USD' ? fx0 : 1 / fx0), toN = sc === ic ? 1 : (ic === 'USD' ? 1 / fxN : fxN);
  const value = amt * to0 * (1 + r.ret) * toN, stale = daysBetween(r.tN, ASOF) > 30;
  return { s: b, bond: true, p0: r.p0, d0trade: r.d0trade, gap: r.gap, pN: r.pN, dps: r.cpn, value, profit: value - amt, ret: value / amt - 1,
    fxEffect: sc === ic ? 0 : toN * to0 - 1, liquid: r.gap <= 14 && !stale, stale, suspicious: b.amortizing || r.jump > Math.log(1.25) };
}
BONDS.forEach((b) => { const r = bondRet(b, monthsAgo(12)); // итог облигации за год; ненадёжные случаи — null
  b.ret_1y = r && !r.nosince && r.gap <= 30 && daysBetween(r.tN, ASOF) <= 30 && !(r.jump > Math.log(1.25)) ? r.ret : null; });

const calcPaper = (p, d0, amt, ic, withDiv = true) => (p.kind === 's' ? calcOne(p.o, d0, amt, ic, seriesAt(BENCH.usdkzt, d0), BENCH.usdkzt_now, withDiv) : calcBond(p.o, d0, amt, ic, seriesAt(BENCH.usdkzt, d0), BENCH.usdkzt_now));
function calcBench(d0, amt, ic) { // ориентиры: сколько стало бы на депозите, в индексе и в долларах; null — нет курса или индекса на эту дату
  const fx0 = seriesAt(BENCH.usdkzt, d0), fxN = BENCH.usdkzt_now, inKZT = ic === 'KZT' ? amt : fx0 ? amt * fx0 : null;
  const back = (v) => (v == null ? null : ic === 'KZT' ? v : fxN ? v / fxN : null), i0 = seriesAt(BENCH.index, d0);
  return { fx0, fxN, tonia: back(inKZT == null ? null : inKZT * toniaGrowth(d0)), index: i0 && inKZT != null ? back(inKZT * BENCH.index_now / i0) : null, usd: ic === 'USD' ? amt : fx0 && fxN ? amt / fx0 * fxN : null };
}
function calcAll({ amt, cur, date, cls = '', liquid = true, reliable = true, div = true }) { // результат по ВСЕМ бумагам. cls: '' (акции и фонды) | 'Акции' | 'Фонды' | 'Облигации'
  const isB = cls === 'Облигации', fx0 = seriesAt(BENCH.usdkzt, date), fxN = BENCH.usdkzt_now, rows = [], skipped = { young: 0, illiquid: 0, susp: 0, cur: 0, nohist: 0, nosince: 0, noprice: 0 };
  for (const s of isB ? BONDS : STOCKS) {
    if (!isB && cls && s.asset_class !== cls) continue;
    const r = isB ? calcBond(s, date, amt, cur, fx0, fxN) : calcOne(s, date, amt, cur, fx0, fxN, div);
    if (!r) { skipped.noprice++; continue; } // ни одной сделки
    if (r.skip) { skipped[r.skip]++; continue; }
    if (liquid && !r.liquid) { skipped.illiquid++; continue; }
    if (reliable && r.suspicious) { skipped.susp++; continue; }
    rows.push(r);
  }
  rows.sort((a, b) => b.value - a.value);
  const bench = calcBench(date, amt, cur), n = rows.length;
  return { rows, skipped, bench, bonds: isB, avg: n ? rows.reduce((a, r) => a + r.value, 0) / n : null, plus: rows.filter((r) => r.profit > amt * 1e-9).length, beat: bench.tonia == null ? null : rows.filter((r) => r.value > bench.tonia + amt * 1e-9).length }; // допуск — против ошибок дробной арифметики у бумаг с неизменной ценой
}
function skippedList(res, { liquid = true, reliable = true } = {}) { // почему бумаги не вошли: [{n, text}] без нулей
  const k = res.skipped, all = [[k.young, 'ещё не торговались на эту дату'], [liquid ? k.illiquid : 0, 'не было сделок в пределах двух недель до даты покупки или в последний месяц'], [reliable ? k.susp : 0, 'скрыты из-за резких скачков цены'],
    [k.nosince, 'не было сделок после даты покупки'], [k.nohist, 'нет истории сделок'], [k.cur, 'облигации в других валютах (евро, юани, рубли и другие)'], [k.noprice, 'на бирже не было ни одной сделки']];
  return all.filter((a) => a[0]).map(([n, text]) => ({ n, text }));
}
function growthSeries(p, d0, amt, ic, { div = true, points = 52 } = {}) { // как росла сумма: по точке на неделю или реже. Последняя точка равна calcPaper и calcBench
  const r = calcPaper(p, d0, amt, ic, div), days = daysBetween(d0, ASOF);
  if (!r || r.skip) return { skip: r ? r.skip : 'noprice', first: firstTrade(p) };
  const n = Math.max(1, Math.min(points, days)), dates = dateGrid(d0, n), sc = p.o.currency, B = calcBench(d0, amt, ic), fx = dates.map((d, i) => (i === n ? BENCH.usdkzt_now : seriesAt(BENCH.usdkzt, d)));
  const cross = (i) => (sc === ic ? 1 : ic === 'USD' ? 1 / fx[i] : fx[i]), to0 = sc === ic ? 1 : ic === 'USD' ? fx[0] : 1 / fx[0], inKZT = ic === 'KZT' ? amt : amt * B.fx0, back = (v, i) => (ic === 'KZT' ? v : v / fx[i]);
  const own = (d, i) => {
    if (p.kind === 's') { let dps = 0; if (div) for (const x of p.o.dividends || []) if (x.ex && x.ex > d0 && x.ex <= d) dps += divNow(p.o, x); return amt * to0 / r.p0 * (priceOn(p.o, d).p + dps) * cross(i); }
    const H = p.o.hist, k = lastIdx(H.t, d); let cpn = 0; for (const c of p.o.coupons || []) if (c.date > r.d0trade && c.date <= H.t[k]) cpn += c.amount; return amt * to0 * (H.p[k] + cpn) / r.p0 * cross(i);
  };
  const run = (f, last) => dates.map((d, i) => (i === 0 ? amt : i === n ? last : f(d, i))), i0 = seriesAt(BENCH.index, d0);
  return { r, n, days, dates, bench: B, paper: run(own, r.value), deposit: B.tonia == null ? null : run((d, i) => back(inKZT * toniaGrowth(d0, d), i), B.tonia),
    index: B.index == null ? null : run((d, i) => back(inKZT * seriesAt(BENCH.index, d) / i0, i), B.index), dollars: ic === 'USD' || B.usd == null ? null : run((d, i) => amt / B.fx0 * fx[i], B.usd) };
}
// настройки калькулятора в адресе: #/whatif?sum=1000&cur=USD&months=12  или  &date=2025-03-01
const calcHref = ({ amt, cur, months, date }) => '#/whatif?sum=' + amt + '&cur=' + cur + (months ? '&months=' + months : '&date=' + date);
function readCalc(q = {}) { // query → настройки с запасными значениями
  const raw = +q.sum, amt = raw > 0 && raw <= 1e13 ? raw : parseSum(q.sum), date /* calcHref пишет число с точкой: 100.125 — это не тысячи */ = parseDate(q.date), months = TERMS.some((t) => t[0] === +q.months) ? +q.months : date ? 0 : 12;
  return { amt: isNaN(amt) ? 1000 : amt, cur: q.cur === 'KZT' ? 'KZT' : 'USD', months, date: months ? monthsAgo(months) : date > ASOF ? ASOF : date < FX_FROM ? FX_FROM : date };
}

// ================================================================== акции и фонды
const SIGNALS = ['благоприятный', 'нейтральный', 'неблагоприятный', 'нет оценки'];
const hasForecast = (s) => !!(s.eligible && s.forecast);
const noForecast = (s) => (hasForecast(s) ? '' : s.reason || 'недостаточно данных'); // причина, почему прогноза нет
const kaseUrl = (s) => 'https://kase.kz/ru/investors/' + (s.sec_type === 'dept' ? 'depts' : s.sec_type === 'mif' ? 'mifs' : 'shares') + '/' + encodeURIComponent(s.code);
function filterStocks({ q = '', cls = '', seg: segment = '', sig = '', group = '', forecast = false } = {}) {
  return STOCKS.filter((s) => (!q || matches(s, q)) && (!cls || s.asset_class === cls) && (!segment || s.segment === segment) && (!sig || s.signal === sig) && (!group || group === 'all' || stockGroup(s) === group) && (!forecast || hasForecast(s)));
}
function spark(s, n = 40, d0 = monthsAgo(12)) { // цена за год в n+1 точке; последняя — цена сегодня. Нет данных → []
  if (!s.chart || s.price == null) return []; const a = dateGrid(d0, n).map((d, i) => { const r = i === n ? { p: s.price } : priceOn(s, d); return r && r.p; }).filter((v) => v != null);
  return a.length > 1 ? a : [];
}
function priceSpan(s, d0) { // точки графика с даты d0: [{t, p}], недельные; у свежих сроков дневные
  const D = s.daily, C = s.chart; if (!C) return []; const A = D && D.t.length && d0 >= D.t[0] ? { t: D.t, p: D.c } : { t: C.t, p: C.c };
  return A.t.map((t, i) => ({ t, p: A.p[i] })).filter((x) => x.t >= d0);
}
const HIST = { lo: -0.8, step: 0.05 }; // forecast.hist: столбцы по 5% от −80%
const mainStocks = (n = 6) => { // самые торгуемые казахстанские акции с прогнозом: пять быстрых и дальше по обороту
  const all = STOCKS.filter((s) => hasForecast(s) && stockGroup(s) === 'kz' && s.currency === 'KZT' && !isPref(s) && !isReceipt(s)), rank = (s) => { const i = QUICK.indexOf(s.code); return i < 0 ? 9 : i; };
  return all.sort((a, b) => (rank(a) < 9 || rank(b) < 9 ? rank(a) - rank(b) : 0) || (b.turnover_1y || 0) - (a.turnover_1y || 0)).slice(0, n).sort((a, b) => b.forecast.prob_beat_rf - a.forecast.prob_beat_rf);
};
const peMedian = () => { // медиана P/E: одно значение на компанию
  const a = [...new Map(STOCKS.filter((x) => x.fund && x.fund.pe != null).reverse().map((x) => [x.org_code, x.fund.pe])).values()].sort((x, y) => x - y);
  return a.length ? (a[(a.length - 1) >> 1] + a[a.length >> 1]) / 2 : null; };
const growTimes = (g) => { if (g == null) return '—'; const up = Math.round(1 + g), dn = Math.round(1 / (1 + g)); // «в 5 раз больше», «+12%»
  return g >= 4 ? 'в' + NB + num(up) + NB + word(up, 'times') + ' больше' : g <= -0.8 ? 'в' + NB + num(dn) + NB + word(dn, 'times') + ' меньше' : pct(g); };
function fundFacts(s) { // отчётность компании для карточки; null — раздела нет
  const f = s.fund; if (!f) return null; if (!f.report_date) return { empty: cap(f.note || 'Нет данных') + '.' };
  const loss = f.profit_ttm != null && f.profit_ttm <= 0, y = /^за (\d{4}) год/.exec(f.basis || '');
  return { ...f, loss, peMedian: peMedian(), per100: f.pe == null ? null : f.earn_yield * 100, deposit100: DATA.rf_kzt,
    notes: [f.note, f.pe == null && f.pe_note, f.pb == null && f.pb_note !== f.pe_note && f.pb_note].filter(Boolean).map((n) => cap(n) + '.'),
    prevLabel: y ? 'годом раньше' : 'год назад', growth: f.profit_growth != null ? growTimes(f.profit_growth) : loss && f.profit_prev > 0 ? 'была прибыль, стал убыток' : f.profit_ttm > 0 && f.profit_prev != null && f.profit_prev <= 0 ? 'был убыток, стала прибыль' : '—', years: f.years || [] };
}

// ================================================================== облигации
const RISKS = ['низкий', 'умеренный', 'повышенный', 'высокий', 'очень высокий', 'нет оценки'];
const riskRank = (b) => { const i = RISKS.indexOf(b.risk); return i < 0 ? 5 : i; };
const isFloating = (b) => !!b.link;
const LINK = { // к чему привязан купон: коротко для таблицы, подробно для карточки
  rate: ['Купон плавающий: он сам подстраивается под ставку, поэтому цена от неё почти не зависит', 'Купон плавающий: он сам подстраивается под ставку, поэтому цена от неё почти не зависит. Зато при снижении ставок уменьшится и сам купон.'],
  inflation: ['Купон привязан к инфляции: цена зависит от того, растут ли ставки быстрее инфляции, поэтому простой расчёт не годится', 'Купон привязан к инфляции. Если ставки вырастут вместе с инфляцией, цена почти не изменится, а если без неё — облигация подешевеет. Точную цифру посчитать нельзя.'],
  fx: ['Купон растёт при девальвации тенге. Расчёт сделан по текущему купону', 'Купон растёт при девальвации тенге, а от ставок не зависит. Расчёт сделан по текущему купону.'],
  other: ['Купон может меняться. Расчёт сделан по текущему купону', 'Купон этого выпуска может меняться, но биржа не указывает, к чему он привязан. Расчёт сделан по текущему купону.'],
};
function filterBonds({ q = '', ex = '', cur = '', cat = '', risk = '', liquid = false, retail = false, best = false } = {}) { // {rows, hidden}: hidden — сколько подошло, но не входит в «лучшие»
  const found = BONDS.filter((b) => (!q || matches(b, q)) && (!ex || b.exchange === ex) && (!cur || b.currency === cur) && (!cat || b.category === cat) && (!risk || b.risk === risk) && (!liquid || b.tradable) && (!retail || b.retail));
  const rows = best ? found.filter((b) => b.best) : found; return { rows, hidden: found.length - rows.length };
}
const byCount = (key) => { const m = {}; BONDS.forEach((b) => { m[b[key]] = (m[b[key]] || 0) + 1; }); return Object.keys(m).sort((a, b) => m[b] - m[a]); }; // значения поля по частоте: byCount('currency')
const median = (a) => { const s = a.filter((x) => x != null).sort((x, y) => x - y); return s.length ? s[s.length >> 1] : null; };
function curveAt(cur, years) { const p = ((DATA.bonds && DATA.bonds.curve) || {})[cur]; if (!p || !p.length) return null; let best = p[0]; for (const q of p) if (Math.abs(q[0] - years) < Math.abs(best[0] - years)) best = q; return best[1]; } // доходность гособлигаций на ближайший срок
function bondStats() { // типичные доходности, % в год
  const tr = BONDS.filter((b) => b.tradable && !b.short), mfo = tr.filter((b) => b.category.startsWith('МФО') && b.currency === 'KZT'), corp = tr.filter((b) => ['Банки', 'Корпоративные', 'Квазигосударственные'].includes(b.category) && b.currency === 'KZT');
  return { total: BONDS.length, tradable: BONDS.filter((b) => b.tradable).length, kase: BONDS.filter((b) => b.exchange === 'KASE').length, aix: BONDS.filter((b) => b.exchange === 'AIX').length,
    gov: curveAt('KZT', 1), govLong: curveAt('KZT', 7.5), govUsd: curveAt('USD', 3), corp: median(corp.map((b) => b.ytm)), corpN: corp.length, mfo: median(mfo.map((b) => b.ytm)), mfoN: mfo.length };
}
const couponText = (b) => (b.coupon_rate ? rate(b.coupon_rate) + ' годовых' + (b.coupon_type ? ', ' + b.coupon_type : '') : b.coupon_type === 'нет данных' ? 'биржа не публикует график выплат' : 'нет: доход — разница между ценой покупки и номиналом');
function bondWarnings(b) { // особенности выпуска, простыми предложениями
  const o = [];
  if (!b.retail) o.push('Этот выпуск на AIX доступен только профессиональным (квалифицированным) инвесторам.');
  if (!b.tradable) o.push('По облигации мало сделок: цена и доходность могут быть устаревшими, продать её до погашения может быть трудно.');
  if (b.price_note) o.push('Внимание: ' + b.price_note + '. Обе цены здесь без накопленного купона; на графике цена вместе с ним, поэтому она другая.');
  if (b.special) o.push('Особенность выпуска. По данным KASE: «' + b.special + '». Наш расчёт этого не учитывает.');
  if (b.short) o.push('До погашения меньше 3 месяцев: годовая доходность здесь неустойчива (малая разница в цене даёт большие проценты). Ориентируйтесь на купон и цену.');
  if (b.amortizing) o.push('Номинал гасится частями до даты погашения: график выплат сложнее, чем показан здесь.');
  return o;
}
const yearsLeft = (b) => (b.years_left == null ? '—' : b.years_left < 0.25 ? count(daysBetween(ASOF, b.maturity), 'day') : b.years_left < 1.95 ? count(Math.max(1, Math.round(b.years_left * 12)), 'month') : /,0$/.test(num(b.years_left, 1)) ? count(Math.round(b.years_left), 'year') : num(b.years_left, 1) + NB + 'года');
const bondHold = (b, sum = 1000) => (b.hold_value == null ? null : { sum, back: sum * b.hold_value / 100, gain: b.hold_value / 100 - 1, days: daysBetween(ASOF, b.maturity) }); // купить сейчас на sum и держать до погашения
const sensRows = (b, sum = 1000) => (!b.sens ? [] : [['up2', 'вырастут на 2 п.п.'], ['up1', 'вырастут на 1 п.п.'], ['dn1', 'снизятся на 1 п.п.'], ['dn2', 'снизятся на 2 п.п.']].map(([k, text]) => ({ key: k, text, v: b.sens[k], left: sum * (1 + b.sens[k]) }))); // что будет с ценой, если ставки изменятся
function couponRows(b, past = 4) { // последние выплаченные и все будущие: {date — фиксация, pay — выплата, rate, amount — % номинала, sum — на 1 облигацию, status}
  const all = b.coupons || [], old = all.filter((c) => c.date <= ASOF), fut = all.filter((c) => c.date > ASOF);
  return (past ? old.slice(-past) : []).concat(fut).map((c) => ({ ...c, pay: c.pay || c.date, sum: c.amount / 100 * b.nominal, status: (c.pay || c.date) <= ASOF ? 'выплачен' : c.date <= ASOF ? 'отсечён, ждёт выплаты' : 'предстоит' }));
}
function bondAcc(b, d) { // накопленный купон на дату, % номинала (та же формула, что в bonds.py)
  const i = (b.coupons || []).findIndex((c) => c.date > d); if (i < 0) return 0;
  const c = b.coupons[i]; return !c.prev || d <= c.prev ? 0 : c.amount * Math.min(1, daysBetween(c.prev, d) / (daysBetween(c.prev, c.pay) || 1));
}

// ================================================================== мой портфель (хранится только в этом браузере)
const PKEY = 'kase_portfolio_v1';
let PF = [], pfStoreOk = true;
const pfList = () => PF;
const pfStored = () => pfStoreOk; // false — браузер не хранит записи, нужно предупредить

function pfClean(a) { // проверка данных из хранилища или файла: лишнее и битое отбрасываем
  if (!Array.isArray(a)) return [];
  return a.filter((p) => p && typeof p.code === 'string' && (p.kind === 's' || p.kind === 'b') && +p.qty > 0 && isFinite(+p.qty) && +p.cost >= 0 && isFinite(+p.cost)
      && /^\d{4}-\d{2}-\d{2}$/.test(p.date) && !isNaN(new Date(p.date)))
    .map((p) => ({ id: String(p.id || Math.random().toString(36).slice(2)), kind: p.kind, code: p.code, ex: p.ex === 'AIX' ? 'AIX' : p.ex === 'KASE' ? 'KASE' : '',
      qty: +p.qty, date: p.date, cost: +p.cost, snap: p.snap && typeof p.snap === 'object' ? {
        name: String(p.snap.name || ''), currency: String(p.snap.currency || ''), nominal: +p.snap.nominal || 0, maturity: String(p.snap.maturity || ''),
        coupons: Array.isArray(p.snap.coupons) ? p.snap.coupons.filter((c) => c && c.date && isFinite(+c.amount)).map((c) => ({ date: String(c.date), pay: String(c.pay || c.date), amount: +c.amount })) : [] } : null }));
}
let PFBAD = []; // записи, которые страница не смогла прочитать: в расчёт не идут, но из хранилища не стираются
function pfLoad() { PFBAD = []; try { const a = JSON.parse(localStorage.getItem(PKEY) || '[]'); PF = pfClean(a); if (Array.isArray(a)) PFBAD = a.filter((x) => !pfClean([x]).length); } catch (e) { PF = []; pfStoreOk = false; } return PF; }
function pfSave() { try { localStorage.setItem(PKEY, JSON.stringify([...PF, ...PFBAD])); pfStoreOk = true; } catch (e) { pfStoreOk = false; } return pfStoreOk; }

function pfFind(text) { // строка из поля «Бумага» → {kind, o}: код, «КОД · БИРЖА», точное название или единственное совпадение
  const q = String(text || '').trim().toLowerCase(); if (!q) return null;
  const s = STOCKS.find((x) => x.code.toLowerCase() === q); if (s) return { kind: 's', o: s };
  const b = BONDS.find((x) => bondKey(x).toLowerCase() === q) || BONDS.find((x) => x.code.toLowerCase() === q); if (b) return { kind: 'b', o: b };
  const c = clean(q), n = STOCKS.filter((x) => clean(stockTitle(x)) === c); return n.length === 1 ? { kind: 's', o: n[0] } : null;
}
const pfText = (p) => (p.kind === 's' ? stockTitle(p.o) : bondKey(p.o)); // бумага → текст для поля; pfFind понимает его обратно
const pfObj = (p) => (p.kind === 's' ? STOCKS.find((x) => x.code === p.code) : BONDS.find((x) => x.code === p.code && (!p.ex || x.exchange === p.ex)));
const pfUnits = (o, from, to) => (o.splits || []).reduce((a, x) => (x.date > from && x.date <= to ? a / x.k : a), 1); // во сколько раз выросло число бумаг из-за сплитов
function pfPriceAt(f, d) { // цена одной бумаги на дату в её валюте; у облигаций — вместе с накопленным купоном; {p, date} или null
  if (f.kind === 's') { if (d >= ASOF) return f.o.price == null ? null : { p: f.o.price, date: f.o.last_trade };
    const r = f.o.chart ? priceOn(f.o, d) : null; return r ? { p: r.p * pfUnits(f.o, d, ASOF), date: r.date } : null; } // цена в «тогдашних» бумагах
  const b = f.o; if (d >= ASOF) return b.dirty == null ? null : { p: b.dirty * b.nominal / 100, date: b.last_trade };
  const i = b.hist ? lastIdx(b.hist.t, d) : -1; if (i < 0 || (b.issue_date && d < b.issue_date)) return null;
  return { p: (b.hist.p[i] - bondAcc(b, b.hist.t[i]) + bondAcc(b, d)) * b.nominal / 100, date: b.hist.t[i] };
}
const pfFx = (cur, to, d) => { // сколько единиц to за 1 cur на дату; null — курса нет
  if (cur === to) return 1; if (!['USD', 'KZT'].includes(cur) || !['USD', 'KZT'].includes(to)) return null;
  const r = fxAt(d); return r ? (cur === 'USD' ? r : 1 / r) : null; };

function pfValue(p) { // во что превратилась покупка, в валюте бумаги
  const o = pfObj(p), as = ASOF, pays = [], next = [];
  const bondFlows = (cps, nominal) => { for (const c of cps || []) { if (!(c.date > p.date)) continue;
    const sum = c.amount / 100 * nominal * p.qty; (c.date <= as ? pays : next).push({ date: c.pay || c.date, cut: c.date, sum, what: 'купон' });
    if (c.date <= as && (c.pay || c.date) > as) next.push({ date: c.pay, sum, what: 'купон', counted: true }); } };
  if (!o) {
    const n = p.snap; if (!n || !n.maturity || n.maturity > as) return { p, missing: true, name: n ? n.name : '', cur: n ? n.currency : '' };
    bondFlows(n.coupons, n.nominal); pays.push({ date: n.maturity, sum: n.nominal * p.qty, what: 'погашение' });
    return { p, name: n.name, cur: n.currency, now: 0, pays, next: [], redeemed: true, issuer: n.name };
  }
  if (p.kind === 's') {
    if (o.price == null) return { p, o, missing: true, why: 'по бумаге нет сделок, поэтому нет и цены', name: stockTitle(o), cur: o.currency };
    for (const d of o.dividends || []) if (d.ex && d.ex > p.date) (d.ex <= as ? pays : next).push({ date: d.date, cut: d.ex, sum: d.per_share * p.qty * pfUnits(o, p.date, d.ex), what: 'дивиденды' });
    const mult = pfUnits(o, p.date, as);
    return { p, o, name: stockTitle(o), cur: o.currency, now: o.price * p.qty * mult, mult, pays, next, stale: (o.days_since_trade || 0) > 30, issuer: isFund(o) ? null : o.full_name || o.name, who: stockName(o) };
  }
  if (o.dirty == null) return { p, missing: true, name: issuerName(o), cur: o.currency };
  bondFlows(o.coupons, o.nominal);
  if (o.maturity && !o.amortizing) next.push({ date: o.maturity, sum: o.nominal * p.qty, what: 'погашение' });
  return { p, o, name: issuerName(o), cur: o.currency, now: o.dirty / 100 * o.nominal * p.qty, pays, next, stale: (o.days_since_trade || 0) > 30,
    issuer: o.category === 'Государственные РК' ? null : o.issuer_full || o.issuer, who: issuerName(o), floating: isFloating(o), amort: o.amortizing };
}

function pfSummary(to = 'KZT', list = PF) { // весь портфель в валюте to. Строки: r.skip — причина, по которой запись не вошла в итоги
  const as = ASOF, rows = list.map(pfValue), out = []; let cost = 0, now = 0, inc = 0, red = 0, dep = 0;
  const paid = (r, k, fN) => r.pays.filter((x) => (x.what === 'погашение') === k).reduce((a, x) => a + x.sum * (pfFx(r.cur, to, x.date > as ? as : x.date) ?? fN), 0);
  for (const r of rows) {
    const f0 = r.missing ? null : pfFx(r.cur, to, r.p.date), fN = r.missing ? null : pfFx(r.cur, to, as), k0 = r.missing ? null : pfFx(r.cur, 'KZT', r.p.date);
    if (f0 == null || fN == null) { r.skip = r.missing ? r.why || (r.p.kind === 'b' && !BONDS.length ? 'облигации в этот раз не загрузились' : 'бумага пропала из данных биржи') : ['USD', 'KZT'].includes(r.cur) ? !BENCH.usdkzt.t.length ? 'курс доллара в этот раз не загрузился' : 'курс доллара есть только с ' + fmtDate(FX_FROM) + ', а покупка раньше' : 'программа не знает курса ' + r.cur; out.push(r); continue; }
    r.c = r.p.cost * f0; r.v = r.now * fN; r.i = paid(r, false, fN); r.red = paid(r, true, fN); r.profit = r.v + r.i + r.red - r.c;
    r.dep = k0 == null ? NaN : r.p.cost * k0 * toniaGrowth(r.p.date) * pfFx('KZT', to, as); r.ret = r.c > 0 ? r.profit / r.c : null; r.depRet = r.c > 0 && !isNaN(r.dep) ? r.dep / r.c - 1 : null;
    cost += r.c; now += r.v; inc += r.i; red += r.red; dep += r.dep; out.push(r);
  }
  const used = out.filter((r) => !r.skip), profit = now + inc + red - cost, lim = addMonths(as, 12);
  used.forEach((r) => { r.part = now > 0 ? r.v / now : null; });
  const next = used.flatMap((r) => r.next.map((x) => ({ ...x, r, val: x.sum * (pfFx(r.cur, to, as) || 0) }))).filter((x) => x.date > as).sort((a, b) => (a.date < b.date ? -1 : a.date > b.date ? 1 : 0));
  const soon = next.filter((x) => x.date <= lim), soonIncome = soon.filter((x) => x.what !== 'погашение').reduce((a, x) => a + x.val, 0);
  return { to, empty: !list.length, rows: out, used, cost, now, paid: inc, redeemed: red, total: now + inc + red, profit, ret: cost > 0 ? profit / cost : null, deposit: isNaN(dep) || !used.length ? null : dep, depositProfit: isNaN(dep) || !used.length ? null : dep - cost, next, soon, soonIncome, warnings: pfWarnings(out, used, now) };
}
function pfWarnings(out, used, now) { // «Обратите внимание»: [{who, text}]
  const warn = [], by = {}, add = (who, text) => warn.push({ who, text });
  used.forEach((r) => { if (r.issuer && r.v > 0) { const k = r.issuer.toUpperCase().replace(/["«»“”]/g, ''); (by[k] = by[k] || { n: r.who || r.issuer, v: 0 }).v += r.v; } });
  if (now > 0) {
    Object.values(by).filter((x) => x.v / now > 0.25).sort((a, b) => b.v - a.v).forEach((x) => add(x.n, share(x.v / now) + ' портфеля. Если у этой компании начнутся проблемы, пострадает ' + (x.v / now > 0.5 ? 'большая часть' : x.v / now >= 0.45 ? 'почти половина' : 'заметная часть') + ' денег.'));
    const hi = used.filter((r) => r.o && r.p.kind === 'b' && /высокий/.test(r.o.risk)).reduce((a, r) => a + r.v, 0);
    if (hi / now > 0.2) add('Облигации с высоким риском', share(hi / now) + ' портфеля.');
  }
  used.filter((r) => r.mult && Math.abs(r.mult - 1) > 1e-9).forEach((r) => add(r.name, 'после покупки был сплит или изменилась единица цены. Программа считает, что у вас теперь ' + num(r.p.qty * r.mult, 2).replace(/,00$/, '') + ' шт. Сверьтесь с брокером.'));
  const nodiv = [...new Set(used.filter((r) => r.o && r.o.no_div_source).map((r) => r.name))];
  if (nodiv.length) add(nodiv.join(', '), 'биржа не публикует выплаты по этим бумагам. Если они были, настоящая прибыль выше.');
  used.filter((r) => r.stale).forEach((r) => add(r.name, 'последняя сделка ' + fmtDate(r.o.last_trade) + ', цена могла устареть.'));
  used.filter((r) => r.amort).forEach((r) => add(r.name, 'долг возвращают частями, поэтому расчёт приблизительный.'));
  out.filter((r) => r.skip).forEach((r) => add(r.name || r.p.code, 'не входит в итоги: ' + r.skip + '.'));
  return warn;
}
function pfSeries(to = 'KZT', list = PF, points = 52) { // портфель по датам: стоимость вместе с полученными выплатами, депозит и вложенное. Последняя точка равна pfSummary. null — считать нечего
  const S = pfSummary(to, list); if (!S.used.length) return null;
  const d0 = S.used.reduce((a, r) => (r.p.date < a ? r.p.date : a), ASOF), days = daysBetween(d0, ASOF); if (days < 1) return null;
  const n = Math.min(points, days), dates = dateGrid(d0, n), total = [], deposit = [], invested = [];
  dates.forEach((d, i) => {
    if (i === n) { total.push(S.total); deposit.push(S.deposit); invested.push(S.cost); return; }
    let v = 0, dp = 0, c = 0;
    S.used.forEach((r) => { if (r.p.date > d) return; c += r.c; dp += r.p.cost * pfFx(r.cur, 'KZT', r.p.date) * toniaGrowth(r.p.date, d) * pfFx('KZT', to, d);
      const q = r.redeemed ? (d >= r.p.snap.maturity ? { sum: 0 } : { sum: r.p.cost }) : d === r.p.date ? { sum: r.p.cost } : (() => { const x = pfPriceAt({ kind: r.p.kind, o: r.o }, d); return { sum: x ? x.p * r.p.qty * (r.p.kind === 's' ? pfUnits(r.o, r.p.date, d) : 1) : r.p.cost }; })();
      v += q.sum * pfFx(r.cur, to, d); r.pays.forEach((x) => { if ((x.cut || x.date) <= d) v += x.sum * (pfFx(r.cur, to, x.date > ASOF ? ASOF : x.date) ?? 0); }); });
    total.push(v); deposit.push(dp); invested.push(c);
  });
  return { dates, total, deposit: S.deposit == null ? null : deposit, invested, days };
}

// ---- форма покупки: {paper, qty, date, cost} — тексты полей; old — запись, которую меняют, или null
const pfKeeps = (form, old) => !!old && !pfFind(form.paper) && String(form.paper).trim() === old.code; // бумага уже ушла с биржи, но запись можно править
function pfHint(form, old = null) { // подсказка под формой и оценка суммы: {found, cur, price, date, cost, text}
  const f = pfFind(form.paper), d = parseDate(form.date), q = parseNum(form.qty), keep = pfKeeps(form, old), cur = f ? f.o.currency : keep && old.snap ? old.snap.currency : '';
  if (!f) return { found: null, cur, price: null, cost: '', text: keep ? (old.snap ? old.snap.name + '. ' : '') + 'Бумаги уже нет в данных биржи, но количество, дату и сумму можно изменить.' : String(form.paper || '').trim() ? 'Такой бумаги в списке нет: выберите из подсказок.' : '' };
  const pr = d ? pfPriceAt(f, d) : null;
  return { found: f, cur, price: pr ? pr.p : null, date: pr ? pr.date : '', cost: pr && q > 0 ? showSum(+(pr.p * q).toFixed(2)) : '',
    text: paperName(f) + '. ' + (pr ? 'Цена' + (f.kind === 'b' ? ' одной облигации с купоном' : '') + ', последняя сделка ' + fmtDate(pr.date) + ': ' + inCur(num(pr.p, 2), f.o.currency) + '. ' : d ? 'Цены на эту дату нет. ' : '')
      + ((f.o.splits || []).some((x) => x.date > d) ? 'После этой даты был сплит: укажите, сколько бумаг купили тогда, остальное программа учтёт сама. ' : '') + 'Сумму лучше взять из отчёта брокера, вместе с комиссией.' };
}
function pfCheck(form, old = null) { // ошибка в форме или ''
  const f = pfFind(form.paper), q = parseNum(form.qty), d = parseDate(form.date), c = parseNum(form.cost);
  return !f && !pfKeeps(form, old) ? 'Выберите бумагу из списка.' : !(q > 0) ? 'Укажите количество числом больше нуля, например 100 или 10,5.' : !String(form.date || '').trim() ? 'Укажите дату покупки.' : !d ? 'Проверьте дату: нужны день, месяц и год, например ' + fmtDate(monthsAgo(12)) + '.'
    : d > ASOF ? 'Дата покупки позже даты отчёта. ' + (WEB ? 'Свежий отчёт выходит по субботам.' : 'Сначала обновите отчёт.') : !(c > 0) ? 'Укажите числом, сколько заплатили, например 38 825,50.' : f && f.kind === 'b' && f.o.maturity && d >= f.o.maturity ? 'Облигация уже погашена на эту дату.' : '';
}
const pfSnap = (o, d) => ({ name: o.issuer, currency: o.currency, nominal: o.nominal, maturity: o.maturity || '', coupons: (o.coupons || []).filter((x) => x.date > d).map((x) => ({ date: x.date, pay: x.pay, amount: x.amount })) });
function pfPut(form, old = null) { // проверить, записать и сохранить; возвращает текст ошибки или ''
  const err = pfCheck(form, old); if (err) return err;
  const f = pfFind(form.paper), d = parseDate(form.date), base = pfKeeps(form, old) ? old : f.kind === 's' ? { kind: 's', code: f.o.code, ex: '', snap: { name: f.o.name, currency: f.o.currency } } : { kind: 'b', code: f.o.code, ex: f.o.exchange, snap: pfSnap(f.o, d) };
  const rec = { ...base, id: old ? old.id : Date.now().toString(36) + Math.random().toString(36).slice(2, 6), qty: parseNum(form.qty), date: d, cost: parseNum(form.cost) };
  PF = pfClean(old ? PF.map((x) => (x.id === old.id ? rec : x)) : [...PF, rec]); pfSave(); return '';
}
const pfForm = (p) => ({ paper: pfObj(p) ? pfText({ kind: p.kind, o: pfObj(p) }) : p.code, qty: String(p.qty).replace('.', ','), date: p.date, cost: String(p.cost).replace('.', ',') }); // запись → поля формы (дата ГГГГ-ММ-ДД)
function pfRemove(id) { const i = PF.findIndex((x) => x.id === id), p = PF[i]; if (!p) return null; PF = PF.filter((x) => x.id !== id); pfSave(); return { p, i }; } // результат можно отдать в pfRestore
function pfRestore(r) { if (r && !PF.some((x) => x.id === r.p.id)) { PF = [...PF.slice(0, r.i), r.p, ...PF.slice(r.i)]; pfSave(); } }
const pfExport = () => ({ name: 'мой-портфель-' + ASOF + '.json', text: JSON.stringify({ kind: PKEY, saved: ASOF, positions: PF }, null, 1) }); // отдать в saveFile
function pfImport(text) { try { const j = JSON.parse(String(text).replace(/^\uFEFF/, '')), a = pfClean(j && j.kind === PKEY ? j.positions : null); return a.length ? a : null; } catch (e) { return null; } } // текст файла → записи; null — в файле нет портфеля
function pfReplace(list) { PF = pfClean(list); pfSave(); pfRefreshSnaps(); }
function pfRefreshSnaps() { // пока бумага есть в данных, держим свежую копию её графика выплат — пригодится после погашения
  let ch = false; PF.forEach((p) => { const o = p.kind === 'b' && pfObj(p); if (!o) return; p.snap = pfSnap(o, p.date); ch = true; });
  if (ch) pfSave();
}
pfLoad(); pfRefreshSnaps();
// конец файла
