'use strict';
// Маленький движок страницы: разметка экранов с {{ путь }}, sc-for, sc-if и on…, класс Component extends DCLogic,
// точечное обновление (фокус, курсор и прокрутка не теряются) и переходы по адресу после #. Справочник: README.md.
const KASE = (() => {
  const SVG = 'http://www.w3.org/2000/svg', screens = {}, missing = new Set();
  const TITLE = 'Биржа Казахстана';

  // ---------------------------------------------------------------- разбор разметки
  const HOLE = /\{\{\s*([^}]+?)\s*\}\}/g, BOOL = new Set(['disabled', 'checked', 'hidden', 'open', 'required', 'readonly', 'multiple', 'selected', 'autofocus', 'novalidate']);
  let uid = 0;
  const parts = (s) => { // 'a{{ x }}b' → ['a', {path}, 'b']; строка без подстановок → null
    const out = []; let i = 0, m; HOLE.lastIndex = 0;
    while ((m = HOLE.exec(s))) { if (m.index > i) out.push(s.slice(i, m.index)); out.push(path(m[1])); i = m.index + m[0].length; }
    if (!out.length) return null; if (i < s.length) out.push(s.slice(i)); return out;
  };
  const path = (p) => { const no = p[0] === '!', t = no ? p.slice(1).trim() : p; return { p: t, no, k: t.split('.'), lit: t === 'true' ? true : t === 'false' ? false : /^-?\d+(\.\d+)?$/.test(t) ? +t : undefined }; };
  const get = (h, scope) => {
    let v; if (h.lit !== undefined) v = h.lit; else { v = scope; for (let i = 0; i < h.k.length; i++) { if (v == null || !(h.k[i] in Object(v))) { missing.add(h.p); v = undefined; break; } v = v[h.k[i]]; } }
    return h.no ? !v : v;
  };
  const text = (v) => (v == null || v === false || typeof v === 'function' ? '' : String(v));
  const value = (ps, scope) => (ps.length === 1 && typeof ps[0] !== 'string' ? get(ps[0], scope) : ps.map((x) => (typeof x === 'string' ? x : text(get(x, scope)))).join(''));
  const EVENTS = { ondoubleclick: 'dblclick' };
  function eventName(attr, tag, type) { // onChange у полей ввода текста срабатывает на каждый знак, как в макетах
    if (attr !== 'onchange') return EVENTS[attr] || attr.slice(2);
    return tag === 'select' || type === 'checkbox' || type === 'radio' || type === 'file' ? 'change' : 'input';
  }
  function compile(node, tight) { // узел разметки → шаблон
    if (node.nodeType === 3) { const s = node.nodeValue; if (tight && !s.trim()) return null; const ps = parts(s); return { id: ++uid, type: 'text', str: ps ? null : s, ps }; }
    if (node.nodeType !== 1) return null;
    const tag = node.localName, sc = tag === 'template' && node.getAttribute('data-sc'), kidsOf = (n, t) => [...(n.content || n).childNodes].map((x) => compile(x, t)).filter(Boolean);
    if (sc) {
      const one = (a) => { const ps = parts(node.getAttribute(a) || ''); return ps && typeof ps[0] !== 'string' ? ps[0] : null; };
      return sc === 'for' ? { id: ++uid, type: 'for', list: one('list'), as: node.getAttribute('as') || 'item', key: one('key'), kids: kidsOf(node, tight) } : { id: ++uid, type: 'if', value: one('value'), kids: kidsOf(node, tight) };
    }
    const t = { id: ++uid, type: 'el', tag, ns: node.namespaceURI === SVG ? SVG : null, stat: [], dyn: [], ev: [], kids: [] }, kind = (node.getAttribute('type') || '').toLowerCase();
    for (const { name, value: v } of [...node.attributes]) {
      if (/^hint-/.test(name)) continue;
      const ps = parts(v);
      if (/^on/i.test(name)) { if (ps && typeof ps[0] !== 'string') t.ev.push([eventName(name.toLowerCase(), tag, kind), ps[0]]); continue; } // чужой код в on… не выполняем
      if (ps) t.dyn.push([name, ps]); else t.stat.push([name, v]);
    }
    const live = (a) => a[0] === 'value' || a[0] === 'checked'; t.dyn = [...t.dyn.filter((a) => !live(a)), ...t.dyn.filter(live)]; // значение после min, max и step, иначе ползунок его обрежет
    t.kids = kidsOf(node, node.namespaceURI === SVG ? tag !== 'text' && tag !== 'title' : /^(table|thead|tbody|tfoot|tr|select|datalist|ul|ol)$/.test(tag));
    return t;
  }
  function parse(html) { // sc-for и sc-if превращаем в <template>: их парсер не выбрасывает из таблиц
    const box = document.createElement('template');
    box.innerHTML = html.replace(/<(\/?)sc-(for|if)\b/g, (_, c, k) => (c ? '</template' : '<template data-sc="' + k + '"'));
    return [...box.content.childNodes].map((n) => compile(n, true)).filter(Boolean);
  }

  // ---------------------------------------------------------------- построение и точечное обновление
  function expand(kids, scope, pre, out) { // раскрывает повторы и условия в плоский список {t, scope, key}
    for (const t of kids) {
      if (t.type === 'if') { if (t.value && get(t.value, scope)) expand(t.kids, scope, pre + t.id + '.', out); }
      else if (t.type === 'for') {
        const list = t.list ? get(t.list, scope) : null, seen = t.key && new Set();
        if (list) Array.from(list).forEach((item, i) => {
          const s = Object.create(scope); s[t.as] = item; s.$index = i;
          let k = i; if (t.key) { k = 'k' + text(get(t.key, s)); while (seen.has(k)) k += '~'; seen.add(k); }
          expand(t.kids, s, pre + t.id + ':' + k + '.', out);
        });
      } else out.push({ t, scope, key: pre + t.id });
    }
    return out;
  }
  function setAttr(el, name, v) {
    if (name === 'value' && 'value' in el && !/^(option|li|button)$/.test(el.localName)) { el.$value = text(v); applyValue(el); return; }
    if (name === 'checked') { el.checked = !!v && v !== 'false'; return; }
    if (/^(xlink:href|href|src|action|formaction)$/.test(name) && /^\s*(javascript|data|vbscript):/i.test(text(v).replace(/[\u0000-\u0020]/g, ''))) v = null;
    if (v == null || typeof v === 'function' || (v === false && !/^(aria-|data-|spellcheck|draggable|contenteditable)/.test(name)) || (BOOL.has(name) && (!v || v === 'false'))) { el.removeAttribute(name); return; } // пустая строка и ноль у disabled, hidden и подобных — «нет»
    el.setAttribute(name, v === true && BOOL.has(name) ? '' : String(v));
  }
  function applyValue(el) { // значение поля: не трогаем, если уже такое; положение курсора сохраняем
    const v = el.$value; if (v === undefined || el.value === v || el.$composing) return;
    if (document.activeElement === el && typeof el.selectionStart === 'number') {
      const tail = el.value.length - el.selectionEnd, atEnd = tail === 0; el.value = v; const p = atEnd ? v.length : Math.max(0, Math.min(v.length, v.length - tail)); el.setSelectionRange(p, p);
    } else el.value = v;
  }
  function create(item) {
    const { t, scope, key } = item;
    if (t.type === 'text') { const s = t.ps ? text(value(t.ps, scope)) : t.str; return { key, t, el: document.createTextNode(s), str: s }; }
    const el = t.ns ? document.createElementNS(t.ns, t.tag) : document.createElement(t.tag), rec = { key, t, el, vals: [], kids: [], fn: {} };
    for (const [n, v] of t.stat) el.setAttribute(n, v);
    for (const [name] of t.ev) if (!(name in rec.fn)) { rec.fn[name] = null; el.addEventListener(name, (e) => { if (name === 'submit') e.preventDefault(); const f = rec.fn[name]; if (f) f(e); }); }
    if (/^(input|textarea)$/.test(t.tag)) { el.addEventListener('compositionstart', () => { el.$composing = true; }); el.addEventListener('compositionend', () => { el.$composing = false; applyValue(el); }); }
    update(rec, scope); return rec;
  }
  function update(rec, scope) {
    const { t, el } = rec;
    if (t.type === 'text') { if (t.ps) { const s = text(value(t.ps, scope)); if (s !== rec.str) { el.nodeValue = s; rec.str = s; } } return; }
    for (const [name, h] of t.ev) { const f = get(h, scope); rec.fn[name] = typeof f === 'function' ? f : null; }
    if (t.kids.length) reconcile(rec, el, expand(t.kids, scope, '', []));
    for (let i = 0; i < t.dyn.length; i++) { // после детей: у select значение ставится, когда варианты уже есть
      const v = value(t.dyn[i][1], scope), live = t.dyn[i][0] === 'value' || t.dyn[i][0] === 'checked';
      if (live || v !== rec.vals[i] || !(i in rec.vals)) { setAttr(el, t.dyn[i][0], v); rec.vals[i] = v; }
    }
  }
  function reconcile(rec, el, items) {
    const old = rec.kids; let same = old.length === items.length; for (let i = 0; same && i < items.length; i++) same = old[i].key === items[i].key;
    if (same) { for (let i = 0; i < items.length; i++) update(old[i], items[i].scope); return; }
    const by = new Map(old.map((r) => [r.key, r])), keep = new Set(items.map((x) => x.key));
    for (const r of old) if (!keep.has(r.key)) r.el.remove(); // сначала убрать лишнее, чтобы оставшееся не переезжало и не теряло фокус
    let at = el.firstChild; const now = [];
    for (const x of items) {
      let r = by.get(x.key); if (r) update(r, x.scope); else r = create(x);
      if (r.el === at) at = at.nextSibling; else el.insertBefore(r.el, at);
      now.push(r);
    }
    rec.kids = now;
  }

  // ---------------------------------------------------------------- класс экрана
  class DCLogic {
    constructor(props) { this.props = props || {}; this.state = {}; }
    setState(s, done) { // изменить состояние и перерисовать экран (один раз за событие)
      const add = typeof s === 'function' ? s(this.state, this.props) : s; if (add) this.state = Object.assign({}, this.state, add); this.forceUpdate(done);
    }
    forceUpdate(done) { if (!this.$live) return; if (done) this.$done.push(done); if (this.$due) return; this.$due = true; queueMicrotask(() => { this.$due = false; if (this.$live) paint(this); }); }
    $(selector) { return this.root ? this.root.querySelector(selector) : null; } // элемент этого экрана
    renderVals() { return {}; }
    componentDidMount() {} componentDidUpdate() {} componentWillUnmount() {}
  }
  function paint(c) {
    try {
      const focus = document.activeElement, vals = c.renderVals() || {};
      reconcile(c.$rec, c.root, expand(c.$tpl, vals, '', []));
      if (focus && focus !== document.activeElement && c.root.contains(focus)) focus.focus({ preventScroll: true });
    } catch (e) { fail(c, e); return; }
    setTitle(c); safe(c, () => c.componentDidUpdate()); c.$done.splice(0).forEach((f) => safe(c, f));
  }
  function safe(c, f) { try { f(); } catch (e) { console.error('Экран «' + c.$name + '»:', e); } } // ошибка после отрисовки не прячет уже показанный экран
  function fail(c, e) { console.error('Экран «' + c.$name + '»:', e); c.$live = false; c.$failed = true; delete kept[c.$path]; c.root.replaceChildren(message('Этот раздел не удалось показать', 'Остальные разделы работают. Обновите ' + (typeof WEB !== 'undefined' && WEB ? 'страницу' : 'отчёт') + '; если не поможет, сообщите тому, кто собирал страницу.', '#/', 'На главную')); }
  const setTitle = (c) => { let t = ''; try { t = typeof c.title === 'function' ? c.title() : c.title || ''; } catch (e) { /* без названия */ } t = t || (screens[c.$name] || {}).title; document.title = (t ? t + ' — ' : '') + TITLE; };

  // ---------------------------------------------------------------- экраны
  function screen(name, title, make) { // вызывается из собранной страницы для каждого файла screens/*.html
    try { const C = make(DCLogic); screens[name] = { name, title, Component: C }; } catch (e) { console.error('Экран «' + name + '» не загрузился:', e); screens[name] = { name, title, broken: true }; }
  }
  function message(title, body, href, link) {
    const box = document.createElement('section'), add = (tag, css, s) => { const e = document.createElement(tag); e.style.cssText = css; e.textContent = s; box.append(e); return e; }; box.className = 'note-screen';
    add('h1', 'margin:64px 0 0;font-family:' + SERIF + ';font-weight:400;font-size:clamp(34px,4.6vw,58px);line-height:1.05;letter-spacing:-0.024em;max-width:820px', title);
    add('p', 'margin:18px 0 0;max-width:560px', body); add('a', 'display:inline-block;margin-top:10px;line-height:44px;font-weight:500', link).setAttribute('href', href); return box;
  }

  // ---------------------------------------------------------------- переходы
  const ROUTES = [ // адрес → экран; tab — подсвеченный пункт шапки, own — это сам раздел
    [/^\/?$/, 'home', '#/', true], [/^\/stocks\/?$/, 'stocks', '#/stocks', true], [/^\/stock\/([^/]+)\/?$/, 'stock', '#/stocks', false, ['code']], [/^\/bonds\/?$/, 'bonds', '#/bonds', true],
    [/^\/bond\/([^/]+)\/([^/]+)\/?$/, 'bond', '#/bonds', false, ['ex', 'code']], [/^\/portfolio\/?$/, 'portfolio', '#/portfolio', true], [/^\/check\/?$/, 'check', '#/check', true], [/^\/whatif\/?$/, 'whatif', '#/', false],
  ];
  const dec = (s) => { try { return decodeURIComponent(s); } catch (e) { return s; } };
  function parseHash(hash) {
    const raw = String(hash || '').replace(/^#/, ''), i = raw.indexOf('?'), p = i < 0 ? raw : raw.slice(0, i), query = {};
    if (i >= 0) for (const kv of raw.slice(i + 1).split('&')) { const j = kv.indexOf('='); if (kv) query[dec(j < 0 ? kv : kv.slice(0, j))] = j < 0 ? '' : dec(kv.slice(j + 1).replace(/\+/g, ' ')); }
    for (const [re, name, tab, own, args] of ROUTES) { const m = re.exec(p); if (m) { const props = { query }; (args || []).forEach((a, k) => { props[a] = dec(m[k + 1]); }); return { name, tab, own, props, path: p.replace(/\/$/, '') || '/' }; } }
    return p && p[0] !== '/' ? parseHash('') : { name: '', props: { query }, path: p }; // старые закладки вида #pfH ведут на главную
  }
  let cur = null, here = null, app = null, entry = null, last = 0; const kept = {}, scrolls = {}, focuses = {}; // here — текущий адрес, entry — запись истории
  const plain = (v) => v === null || typeof v === 'string' || typeof v === 'boolean' || (typeof v === 'number' && isFinite(v)) || (Array.isArray(v) ? v.every(plain) : typeof v === 'object' && Object.getPrototypeOf(v) === Object.prototype && Object.values(v).every(plain));
  const keep = () => { if (cur && !cur.$failed) kept[cur.$path] = cur.state; }; // выбор, на котором экран сломался, не запоминаем: иначе он не открылся бы снова
  function leave() {
    if (entry != null) { scrolls[entry] = scrollY; const a = document.activeElement; focuses[entry] = a && app.contains(a) ? (a.id ? '#' + CSS.escape(a.id) : a.getAttribute('href') ? 'a[href="' + CSS.escape(a.getAttribute('href')) + '"]' : '') : ''; }
    if (cur) { keep(); cur.$live = false; try { cur.componentWillUnmount(); } catch (e) { console.error(e); } cur = null; }
  }
  function enter(first) {
    const r = parseHash(location.hash); let back = false;
    try { const k = history.state && history.state.kase; if (k != null) { back = !first || scrolls[k] != null; entry = k; last = Math.max(last, k); } else { entry = ++last; history.replaceState({ kase: entry }, ''); } } catch (e) { entry = ++last; }
    here = r; nav(r); app.replaceChildren();
    const s = screens[r.name], bad = lost(r);
    if (bad || !s || s.broken) {
      const m = bad || (r.name && (s || document.getElementById('screen-' + r.name)) ? ['Этот раздел не загрузился', 'Остальные разделы работают.', '#/', 'На главную'] : ['Этого раздела пока нет', 'Он не вошёл в эту сборку страницы.', '#/', 'На главную']); const box = message(...m); app.append(box); document.title = m[0] + ' — ' + TITLE; settle(first, back); return;
    }
    let c; const root = document.createElement('div'); root.setAttribute('data-screen', r.name); app.append(root);
    try {
      c = new s.Component(r.props); c.props = c.props || r.props; c.$name = r.name; c.$path = r.path; c.$done = []; c.root = root; c.$rec = { kids: [] };
      if (kept[r.path] && (back || !Object.keys(r.props.query).length)) c.state = Object.assign({}, c.state, kept[r.path]); // фильтры и выбор возвращаются; у новой ссылки с параметрами главнее параметры
      if (!s.tpl) s.tpl = parse(document.getElementById('screen-' + r.name).textContent); c.$tpl = s.tpl;
      reconcile(c.$rec, root, expand(c.$tpl, c.renderVals() || {}, '', [])); c.$live = true; cur = c;
    } catch (e) { fail(c || { $name: r.name, $path: r.path, root }, e); settle(first, back); setTitle({ $name: r.name }); return; }
    setTitle(c); safe(c, () => c.componentDidMount());
    settle(first, back);
  }
  function lost(r) { // неизвестный адрес или бумага
    if (!r.name) return ['Такой страницы нет', 'Возможно, адрес набран с ошибкой.', '#/', 'На главную'];
    if (r.name === 'stock' && !findStock(r.props.code)) return ['Бумаги «' + r.props.code + '» нет в списке', 'Возможно, она ушла с биржи или код набран с ошибкой.', '#/stocks', 'Все акции и фонды'];
    if (r.name === 'bond' && !findBond(r.props.ex, r.props.code)) return ['Облигации «' + r.props.code + '» нет в списке', BONDS.length ? 'Возможно, её уже погасили, по ней год не было сделок или код набран с ошибкой.' : 'Данные по облигациям в этот раз не загрузились.', '#/bonds', 'Все облигации'];
    return null;
  }
  function settle(first, back) { // прокрутка и фокус после перехода
    const y = back ? scrolls[entry] || 0 : 0; scrollTo(0, y);
    const h = app.querySelector('h1'); if (h && !h.hasAttribute('tabindex')) h.setAttribute('tabindex', '-1');
    if (first) return; let el = null; if (back && focuses[entry]) try { el = app.querySelector(focuses[entry]); } catch (e) { /* нет такого */ }
    if (el || h) (el || h).focus({ preventScroll: true });
  }
  function nav(r) { document.querySelectorAll('header nav a').forEach((a) => { const on = r.name && a.getAttribute('href') === r.tab; if (on) a.setAttribute('aria-current', r.own ? 'page' : 'true'); else a.removeAttribute('aria-current'); }); }
  const go = (hash) => { if (location.hash === hash || (hash === '#/' && !location.hash)) { scrollTo(0, 0); return; } location.hash = hash; };

  // ---------------------------------------------------------------- шапка и запуск
  function head() {
    const m = market(), put = (id, s) => { const e = document.getElementById(id); if (e) e.textContent = s; }, row = (id, name, v, y) => { const e = document.getElementById(id); if (!e) return; if (v == null) { if (e.classList.contains('push') && e.nextElementSibling) e.nextElementSibling.classList.add('push'); e.remove(); return; } const b = document.createElement('b'); b.textContent = v; e.replaceChildren(name + ' ', b, y == null ? '' : ', за год ' + pct(y, 1)); };
    put('asof', 'Данные на ' + dateLong(ASOF).replace(/\u00A0/g, ' ')); row('m-index', 'Индекс KASE', m.index == null ? null : num(m.index, 2), m.indexYear); row('m-usd', 'Доллар', m.usd == null ? null : num(m.usd, 2) + NB + '₸', m.usdYear);
  }
  const SKEY = 'kase_page_v1'; // прокрутка и выбор на время, пока открыта вкладка (для F5); портфеля здесь нет
  function start() {
    app = document.getElementById('app'); head(); try { history.scrollRestoration = 'manual'; } catch (e) { /* старый браузер */ }
    try { const s = JSON.parse(sessionStorage.getItem(SKEY) || 'null'); if (s) { last = s.last || 0; if (s.asof === ASOF + DATA.fetched_at) { Object.assign(scrolls, s.scrolls); Object.assign(kept, s.kept); } } } catch (e) { /* хранилище недоступно */ }
    addEventListener('hashchange', () => { if (/^#(?!\/|$)/.test(location.hash)) return; leave(); enter(false); });
    addEventListener('pagehide', () => { try { if (entry != null) scrolls[entry] = scrollY; keep(); const k = {}; for (const p in kept) if (plain(kept[p])) k[p] = kept[p]; sessionStorage.setItem(SKEY, JSON.stringify({ asof: ASOF + DATA.fetched_at, last, scrolls, kept: k })); } catch (e) { /* хранилище недоступно */ } });
    if (document.fonts && document.fonts.addEventListener) document.fonts.addEventListener('loadingdone', fontsCame);
    addEventListener('storage', (e) => { if (e.key === PKEY) { pfLoad(); refresh(); } }); // портфель изменили в другой вкладке
    document.addEventListener('click', (e) => {
      const a = e.target.closest && e.target.closest('a[href^="#"]'); if (!a || e.ctrlKey || e.metaKey || e.shiftKey || e.button) return; const h = a.getAttribute('href');
      if (h === location.hash || (h === '#/' && !location.hash)) { e.preventDefault(); scrollTo(0, 0); return; } // тот же раздел — просто наверх
      if (!h.startsWith('#/')) { e.preventDefault(); const t = document.getElementById(h.slice(1)); if (t) { t.scrollIntoView(); if (!t.hasAttribute('tabindex')) t.setAttribute('tabindex', '-1'); t.focus({ preventScroll: true }); } } // ссылка внутри экрана
    });
    enter(true);
  }
  const refresh = () => { if (cur) cur.forceUpdate(); };

  // ---------------------------------------------------------------- ширина текста
  let pen = null; const widths = new Map(); // настоящая ширина строки тем шрифтом, который сейчас на странице: без интернета он запасной и шире
  function measure(s, size = 14, serif = false, weight = 400) {
    const t = String(s).replace(/\d/g, '0'), k = t + '|' + size + '|' + serif + '|' + weight; if (widths.has(k)) return widths.get(k); // все цифры одной ширины
    if (!pen) { pen = document.createElement('span'); pen.setAttribute('aria-hidden', 'true'); document.body.append(pen); }
    pen.style.cssText = 'position:absolute;left:0;top:0;visibility:hidden;white-space:pre;letter-spacing:0;word-spacing:' + (serif ? '-0.02em' : '0.12em') + ';font:' + weight + ' ' + size + 'px ' + (serif ? SERIF : SANS) + ';font-variant-numeric:lining-nums tabular-nums';
    pen.textContent = t; const w = pen.getBoundingClientRect().width; pen.textContent = ''; if (widths.size > 5000) widths.clear(); widths.set(k, w); return w;
  }
  const fontsCame = () => { widths.clear(); if (cur) { cur.memo = null; refresh(); } }; // шрифты догрузились: пересчитать подписи, ширина стала другой

  // ---------------------------------------------------------------- файлы
  function saveFile(name, body, type = 'application/json') { const a = document.createElement('a'), u = URL.createObjectURL(new Blob([body], { type })); a.href = u; a.download = name; document.body.append(a); a.click(); a.remove(); setTimeout(() => URL.revokeObjectURL(u), 1000); }
  const pickFile = (accept = '.json,application/json') => new Promise((done) => { // выбор файла → его текст; null, если отменили
    const f = document.createElement('input'); f.type = 'file'; f.accept = accept; f.style.display = 'none'; document.body.append(f); f.addEventListener('cancel', () => { f.remove(); done(null); });
    f.addEventListener('change', async () => { const x = f.files[0]; f.remove(); done(x ? await x.text().catch(() => null) : null); }); f.click(); });

  return { screen, start, go, refresh, saveFile, pickFile, measure, missing, DCLogic, parseHash, get current() { return cur; }, get route() { return here; }, screens };
})();
const DCLogic = KASE.DCLogic, saveFile = KASE.saveFile, pickFile = KASE.pickFile, go = KASE.go, measure = KASE.measure;
// конец файла
