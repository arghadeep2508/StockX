'use strict';
// ---- helpers -----------------------------------------------------------------
const $ = (id) => document.getElementById(id);
const esc = (s) => String(s ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c]);
const num = (n, d = 0) => Math.abs(n).toLocaleString('en-IN', { minimumFractionDigits: d, maximumFractionDigits: d });
const rs = (n, d = 0) => (n < 0 && +n.toFixed(d) ? '−' : '') + '₹' + num(n, d);
const sg = (n) => (Math.round(n) < 0 ? '−₹' : '+₹') + num(n);
const pnl = (n) => `<span class="${Math.round(n) < 0 ? 'down' : 'up'}">${Math.round(n) < 0 ? '▼' : '▲'} ${sg(n)}</span>`;
const plural = (n, w) => `${n} ${w}${n === 1 ? '' : 's'}`;
const day = (iso, year) => new Date(iso + 'T00:00').toLocaleDateString('en-IN', { day: 'numeric', month: 'short', ...(year ? { year: 'numeric' } : {}) });
const hm = (t) => Math.floor(t / 60) + ':' + String(t % 60).padStart(2, '0');

/** Write HTML only when it changed, and keep the keyboard focus where it was. */
function put(id, html) {
  const el = $(id);
  if (!el || el.last === html || (pressed && el.contains(pressed))) return;
  const f = document.activeElement, key = f && el.contains(f) ? f.dataset.k || f.id : null;
  el.innerHTML = el.last = html;
  if (key) (el.querySelector(`[data-k="${CSS.escape(key)}"]`) || $(key))?.focus();
}
/** On a phone, leave what a finger is on alone until it lifts, or the tap would be lost. */
let pressed = null, pressTimer;
const letGo = () => { clearTimeout(pressTimer); pressed = null; };
document.addEventListener('pointerdown', (e) => { letGo(); if (phone.matches) pressed = e.target; }, true);
document.addEventListener('pointerup', () => { pressTimer = setTimeout(letGo, 400); }, true);
document.addEventListener('pointercancel', letGo, true);
document.addEventListener('click', letGo, true);
let toastTimer;
function toast(text) {
  $('toast').textContent = text;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => { $('toast').textContent = ''; }, 6000);
}
async function api(path, body) {
  let r;
  if (window.stockxInBrowser) return window.stockxInBrowser(path, body);  // online: see browser.js
  try {
    r = await fetch('/api/' + path, body ? { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) } : {});
  } catch { throw new Error('StockX is not answering. Check that its window is still open.'); }
  const d = await r.json();
  if (!r.ok) throw new Error(d.error);
  return d;
}
/** Send something, show any problem, then refresh. */
async function send(path, body, said) {
  try {
    const d = await api(path, body);
    if (said) toast(said);
    await refresh();
    return d;
  } catch (e) { toast(e.message); return null; }
}

// ---- state -------------------------------------------------------------------
const PAGES = { dashboard: 'Dashboard', strategies: 'Strategies', backtest: 'Backtest', orders: 'Orders', broker: 'Broker' };
const phone = matchMedia('(max-width:700px)');   // phones get their own layout of the same screens
let CW, CH, CR, CB, BW, BH, BR;                  // chart sizes: width, height and room for the numbers
function sizes() { [CW, CH, CR, CB, BW, BH, BR] = phone.matches ? [330, 250, 56, 26, 330, 225, 48] : [860, 356, 78, 28, 860, 300, 86]; }
sizes();
let at = '', sheet = null, sheetFrom = null;     // the address shown, and the phone's pull-up sheet
let S = null, page = '', asking = false, stock = null, hover = null, ignored = new Set();
let ed = null, tab = 'blocks', check = null, notes = [], ideaBusy = false;   // the rule editor
let bt = null, btId = null, btBusy = false, btHover = null;                   // the backtest
let filter = 'All', picked = null;                                            // orders
let lim = null, broker = null;                                                // limits and broker

const LEVELS = { or_high: 'High of 9:15 to 9:30', or_low: 'Low of 9:15 to 9:30', prev_high: "Yesterday's high", prev_low: "Yesterday's low", vwap: 'VWAP' };
const SIGNALS = { price_above: ['Price goes above', 'Price is above'], price_below: ['Price goes below', 'Price is below'], rsi_below: ['RSI goes below', 'RSI is below'],
  rsi_above: ['RSI goes above', 'RSI is above'], ema_above: ['Fast EMA crosses above slow', 'Fast EMA is above slow'], ema_below: ['Fast EMA crosses below slow', 'Fast EMA is below slow'],
  time_before: [null, 'Time is before'], time_after: [null, 'Time is after'] };
const blankCond = (type) => type.startsWith('price') ? { type, level: 'or_high' } : type.startsWith('rsi') ? { type, value: type === 'rsi_below' ? 30 : 60 }
  : type.startsWith('ema') ? { type, fast: 9, slow: 21 } : { type, time: type === 'time_before' ? '11:00' : '10:00' };
const newRule = () => ({ name: 'My new rule', stock: 'RELIANCE', candle: 5, conditions: [blankCond('price_above')], qty: 50, stop_pct: 1, target_pct: null, exit_time: '15:10' });
const strat = (id) => S.strategies.find((s) => s.id === id);

async function refresh() {
  try {
    const first = !S;
    S = await api('state?stock=' + encodeURIComponent(stock || ''));
    if (first) {
      stock = S.positions[0]?.stock || S.strategies[0]?.stock || 'RELIANCE';
      if (S.chart.stock !== stock) S = await api('state?stock=' + stock);
      go();
    } else draw();
    if ($('offline')) put('bar', '');
  } catch (e) {
    if (!S && !window.stockxInBrowser) $('main').innerHTML = '<h1>StockX is starting</h1>';
    put('bar', `<div class="note" id="offline" role="alert"><div><strong>Not connected.</strong> ${esc(e.message)}</div></div>`);
  }
}

// ---- shell -------------------------------------------------------------------
const OCT = '<svg width="18" height="18" viewBox="0 0 18 18" aria-hidden="true"><path d="M5.6 1h6.8L17 5.6v6.8L12.4 17H5.6L1 12.4V5.6z" fill="#fff"/><path d="M5.6 5.6h6.8v6.8H5.6z" fill="#D40D17"/></svg>';
const ICONS = {
  dashboard: '<circle cx="12" cy="12" r="8.5" opacity=".45"/><path d="M12 3.5a8.5 8.5 0 0 1 6 14.5"/>', strategies: '<circle cx="6" cy="5.5" r="2.3"/><circle cx="6" cy="18.5" r="2.3"/><path d="M6 7.8v8.4M11.5 5.5H20M11.5 18.5H20M11.5 12H17"/>',
  backtest: '<path d="M3.5 20.5h17M4 15.5l4.5-5 4 3.5L20 5"/>', orders: '<path d="M5 3.5h14v17l-3.5-2-3.5 2-3.5-2-3.5 2zM9 8.5h6M9 12.5h6"/>', broker: '<path d="M12 3l7.5 3v5.5c0 4.5-3 7.8-7.5 9.5-4.5-1.7-7.5-5-7.5-9.5V6zM8.7 11.8l2.4 2.4 4.3-4.6"/>' };
const arrow = (d) => `<svg class="arr" width="16" height="16" viewBox="0 0 16 16" aria-hidden="true"><path d="${d}"/></svg>`;
const NEXT = arrow('M6 3l5 5-5 5'), BACK = arrow('M10 3L5 8l5 5'), DOWN = arrow('M3 6l5 5 5-5');
function shell() {
  if (phone.matches) put('tabs', Object.entries(PAGES).map(([k, n]) => `<a href="#${k}" data-k="t-${k}"${k === page ? ' aria-current="page"' : ''}><svg width="24" height="24" viewBox="0 0 24 24" aria-hidden="true">${ICONS[k]}</svg>${n}</a>`).join(''));
  put('nav', Object.entries(PAGES).map(([k, n]) => `<a href="#${k}" data-k="${k}"${k === page ? ' aria-current="page"' : ''}>${n}</a>`).join(''));
  put('kill', S.killed ? '<button class="btn white" data-act="resume" data-k="kill">Resume trading</button>' : `<button class="btn kill" data-act="ask" data-k="kill">${OCT}Kill switch</button>`);
  const on = S.strategies.filter((s) => s.on).length;
  put('bar', S.killed ? '<div class="note" role="status"><div><strong>All trading is stopped.</strong> No strategy can place an order until you press Resume trading.</div></div>'
    : asking ? `<div class="note" role="alertdialog" aria-label="Confirm kill switch"><div><strong>Stop everything now?</strong><br>This pauses ${on === 1 ? 'your 1 running strategy' : `all ${on} running strategies`}, cancels waiting orders and closes ${S.positions.length ? `your ${plural(S.positions.length, 'open position')}` : 'any open positions'} at the market price.</div><button class="btn kill" data-act="kill" data-k="yes">Yes, stop everything</button><button class="btn" data-act="keep">Keep trading</button></div>`
      : S.capped ? `<div class="note" role="status"><div><strong>Your daily loss cap was reached.</strong> StockX closed everything. Trading starts again on the next day.</div></div>` : '');
  put('clock', `<span><b>${S.online ? 'Online demo' : 'Practice day'}</b> ${day(S.date)}, ${S.time}</span><span class="mute">${S.online ? 'Made-up prices, practice money. Your rules and trades are saved in this browser.' : 'Made-up prices and practice money. No real orders.'}</span>
    ${S.over ? '' : `<button data-act="pause" data-k="pause">${S.playing ? 'Pause' : 'Play'}</button>`}<label><span class="hide">Speed</span><select data-act="speed" data-k="speed">${[['slow', 'Slow'], ['normal', 'Normal speed'], ['fast', 'Fast']].map(([v, n]) => `<option value="${v}"${S.speed === v ? ' selected' : ''}>${n}</option>`).join('')}</select></label>
    <button data-act="new-day" data-k="new-day">${S.over ? 'Start the next day' : 'Skip to next day'}</button>`);
  put('foot', `Practice trades on made-up prices. They are not real and not advice.${S.problems.length ? ` <span class="err">Problem loading: ${esc(S.problems.join(' | '))}</span>` : ''}`);
}

// ---- the phone's pull-up sheet -----------------------------------------------
const SHEETS = {
  kill() {
    const on = S.strategies.filter((s) => s.on).length, wait = S.orders.filter((o) => o.status === 'Waiting').length;
    return ['Confirm kill switch', `<h2>Stop everything now?</h2><ul><li>Pauses <b>${on ? (on === 1 ? '1 running strategy' : `${on} running strategies`) : 'every strategy'}</b></li><li>Cancels <b>${wait ? plural(wait, 'waiting order') : 'any waiting orders'}</b></li><li>Closes <b>${S.positions.length ? plural(S.positions.length, 'open position') : 'any open positions'}</b> at the market price</li></ul><button class="btn kill" data-act="kill" data-k="yes">Yes, stop everything</button><button class="btn" data-act="shut" data-k="shut">Keep trading</button>`];
  },
  order() {
    const d = S.orders.find((o) => o.id === picked);
    return d && ['Order details', `${orderInfo(d)}<button class="btn" data-act="shut" data-k="shut">Close</button>`];
  },
  day: () => ['Practice day', `<h2>${S.online ? 'Online demo' : 'Practice day'}</h2><p class="mute">${day(S.date)}, ${S.time}. Practice account, your own account only. ${S.online ? 'Made-up prices and practice money. Your rules and trades are saved in this browser.' : 'Made-up prices, practice money and no real orders.'}</p>
    ${S.over ? '' : `<button class="btn pri" data-act="pause" data-k="pause">${S.playing ? 'Pause' : 'Play'}</button>`}<div><div class="mute sm" id="spl">Speed</div><div class="pills" role="group" aria-labelledby="spl">${[['slow', 'Slow'], ['normal', 'Normal'], ['fast', 'Fast']].map(([v, n]) => `<button data-act="speed" data-v="${v}" data-k="sp-${v}" aria-pressed="${S.speed === v}">${n}</button>`).join('')}</div></div>
    <button class="btn" data-act="new-day" data-k="new-day">${S.over ? 'Start the next day' : 'Skip to next day'}</button><button class="btn" data-act="shut" data-k="shut">Close</button>`],
};
function drawSheet() {
  const got = sheet && SHEETS[sheet]();
  if (sheet && !got) return closeSheet();
  document.documentElement.classList.toggle('sheeted', !!got);
  for (const el of document.querySelectorAll('.top,#bar,#main,#foot,.low')) el.inert = !!got;
  put('sheet', got ? `<button class="shade" data-act="shut" aria-label="Close" tabindex="-1"></button><div class="card ${sheet}" role="${sheet === 'kill' ? 'alertdialog' : 'dialog'}" aria-modal="true" aria-label="${got[0]}" tabindex="-1">${got[1]}</div>` : '');
}
function openSheet(kind) {
  sheetFrom = document.activeElement?.dataset.k;
  sheet = kind;
  if (!history.state?.sheet) history.pushState({ sheet: 1 }, '');  // so the phone's Back button closes it
  drawSheet();
  $('sheet').querySelector('.card')?.focus();
}
function closeSheet(byBack) {
  if (!sheet) return;
  sheet = null;
  drawSheet();
  if (sheetFrom) document.querySelector(`[data-k="${CSS.escape(sheetFrom)}"]`)?.focus();
  if (!byBack && history.state?.sheet) history.back();
}

// ---- dashboard ---------------------------------------------------------------
function ring() {
  const c = 2 * Math.PI * 214, f = Math.min(1, S.at_risk / S.limits.cap);
  return `<svg viewBox="0 0 480 480" role="img" aria-label="${Math.round(f * 100)}% of your daily loss cap is lost if every stop hits"><defs><filter id="gl" x="-20%" y="-20%" width="140%" height="140%"><feGaussianBlur stdDeviation="11"/></filter><linearGradient id="sv" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="#fff"/><stop offset="1" stop-color="#A9A6A6"/></linearGradient></defs>
  <circle cx="240" cy="240" r="214" fill="none" stroke="#E3121B" stroke-width="9" opacity=".6" filter="url(#gl)"/><circle cx="240" cy="240" r="214" fill="none" stroke="#B70D15" stroke-width="7"/>
  ${f > 0.004 ? `<circle cx="240" cy="240" r="214" fill="none" stroke="url(#sv)" stroke-width="13" stroke-linecap="round" stroke-dasharray="${(c * f).toFixed(1)} ${c.toFixed(1)}" transform="rotate(-90 240 240)"/>` : ''}</svg>`;
}
function chartScale() {
  const cs = S.chart.candles, p = S.positions.find((x) => x.stock === S.chart.stock);
  const ys = cs.flatMap((c) => [c[2], c[3]]);
  if (p) ys.push(p.entry, p.stop, ...(p.target ? [p.target] : []));
  let lo = Math.min(...ys), hi = Math.max(...ys);
  const pad = Math.max((hi - lo) * 0.08, hi * 0.0008);
  lo -= pad; hi += pad;
  const n = Math.max(30, cs.length), sw = (CW - CR - 12) / n;
  return { cs, p, lo, hi, sw, x: (i) => 8 + sw * (i + 0.5), y: (v) => 8 + (hi - v) / (hi - lo) * (CH - CB - 8) };
}
function candleChart() {
  const { cs, p, lo, hi, sw, x, y } = chartScale();
  if (!cs.length) return '<p class="mute">The day is about to start.</p>';
  const raw = (hi - lo) / 5, mag = 10 ** Math.floor(Math.log10(raw)), step = [1, 2, 5, 10].map((k) => k * mag).find((k) => k >= raw), f = (v) => v.toFixed(1);
  let s = `<svg class="chart" id="candles" viewBox="0 0 ${CW} ${CH}" role="img" aria-label="Five minute candles for ${S.chart.stock}, last price ${num(cs.at(-1)[4], 2)}">`;
  for (let v = Math.ceil(lo / step) * step; v < hi; v += step) s += `<path d="M0 ${f(y(v))}H${CW - CR}" stroke="#1D1D20"/>${Math.abs(y(v) - y(cs.at(-1)[4])) < 20 ? '' : `<text x="${CW - CR + 8}" y="${f(y(v) + 4.5)}" font-size="13" fill="#A3A0A5">${num(v, step < 1 ? 1 : 0)}</text>`}`;
  const every = cs.length > 45 ? 12 : 6;
  for (let i = 3; i < Math.max(30, cs.length); i += every) s += `<text x="${f(x(i))}" y="${CH - 7}" font-size="13" text-anchor="middle" fill="#A3A0A5">${hm(555 + 5 * i)}</text>`;
  const or = cs.slice(0, 3), oh = Math.max(...or.map((c) => c[2])), ol = Math.min(...or.map((c) => c[3]));
  s += `<rect x="${f(x(0) - sw / 2)}" y="${f(y(oh))}" width="${f(sw * or.length)}" height="${f(y(ol) - y(oh))}" fill="#EDEBEA" opacity=".1"/><path id="cross" d="M0 8V${CH - CB}" stroke="#A3A0A5" style="opacity:0"/>`;
  const bw = Math.min(sw * 0.62, 11);
  cs.forEach(([, o, h, l, c], i) => {
    const up = c >= o, col = up ? '#DAD8D7' : '#E59A2B', a = y(Math.max(o, c));
    s += `<path d="M${f(x(i))} ${f(y(h))}V${f(y(l))}" stroke="${col}" stroke-width="1.3"/><rect x="${f(x(i) - bw / 2)}" y="${f(a)}" width="${f(bw)}" height="${f(Math.max(y(Math.min(o, c)) - a, 1.5))}" fill="${up ? col : '#111113'}" stroke="${col}" stroke-width="1.3"/>`;
  });
  if (p) {
    for (const [v, t] of [[p.entry, 'Entry'], [p.stop, 'Stop'], [p.target, 'Target']]) if (v) s += `<path d="M0 ${f(y(v))}H${CW - CR}" stroke="#EDEBEA" stroke-width="1.5" stroke-dasharray="6 4" opacity=".75"/><text x="${CW - CR - 8}" y="${f(y(v) + (t === 'Entry' ? 17 : -7))}" text-anchor="end" font-size="14" font-weight="600" fill="#EDEBEA" stroke="#111113" stroke-width="4" paint-order="stroke">${t} ${num(v, 2)}</text>`;
    s += `<path d="M${f(x(Math.min(p.slot, cs.length - 1)))} ${f(y(p.entry) + 5)}l6 11h-12z" fill="#EDEBEA" stroke="#111113" stroke-width="2"/>`;
  }
  const last = cs.at(-1)[4], ly = y(last);
  return s + `<rect x="${CW - CR + 2}" y="${f(ly - 12)}" width="${CR - 4}" height="24" rx="4" fill="#EDEBEA"/><text x="${CW - CR / 2}" y="${f(ly + 5)}" text-anchor="middle" font-size="${phone.matches ? 12 : 13.5}" font-weight="700" fill="#111113">${num(last, 2)}</text></svg>`;
}
function ohlc() {
  const cs = S.chart.candles;
  if (!cs.length || !$('ohlc')) return;
  const i = hover === null || hover >= cs.length ? cs.length - 1 : hover, c = cs[i], { x } = chartScale();
  $('ohlc').textContent = phone.matches ? `${hm(c[0])}  Open ${num(c[1], 2)}  Close ${num(c[4], 2)}` : `${hm(c[0])}  Open ${num(c[1], 2)}  High ${num(c[2], 2)}  Low ${num(c[3], 2)}  Close ${num(c[4], 2)}`;
  const k = $('cross');
  if (k) { k.style.opacity = hover === null ? 0 : 1; k.style.transform = `translateX(${x(i)}px)`; }
}
function status(s) {
  if (S.killed) return 'Stopped';
  if (!s.on) return 'Off';
  if (S.positions.some((p) => p.sid === s.id)) return 'In a trade';
  return s.traded || S.over || S.capped ? 'Done today' : 'Watching';
}
/** The phone's list of strategies: a name, how it is doing, and a tap to open it. */
const ruleRows = () => S.strategies.map((s) => `<button data-act="edit" data-id="${esc(s.id)}" data-k="s${esc(s.id)}"><span><b>${esc(s.name)}</b><span class="mute sm">${s.stock}, ${status(s).toLowerCase()}</span></span>${s.traded ? pnl(s.today) : ''}${NEXT}</button>`).join('');
const dash = {
  shell: () => phone.matches ? `<button id="strip" data-act="day" data-k="strip"></button><div class="ring" id="ring"></div><section class="stats" id="stats" aria-label="Risk"></section><aside class="p side" id="eagle"></aside>
    <section class="p" aria-label="Price chart"><div class="pills slide" role="group" aria-label="Stock on the chart" id="cpills"></div><div class="bar" style="flex-wrap:nowrap"><h2 id="ctitle"></h2><div id="cside"></div></div><div class="mute sm" id="cby"></div><div id="ohlc" class="mute sm" style="white-space:pre-wrap;margin-bottom:10px"></div><div id="cbox"></div><div id="cclose"></div></section>
    <section class="p rows"><div class="bar"><h2>Your strategies</h2><button class="btn pri" data-act="new-rule" data-k="new">New</button></div><div id="strats"></div></section>` : `<section class="row" style="align-items:center;gap:28px 36px"><div class="ring" id="ring"></div>
    <div class="p wide"><div class="bar" style="margin-bottom:10px"><div><h2 id="ctitle"></h2></div><div class="btns" id="cside"></div><label><span class="hide">Stock on the chart</span><select data-act="stock" id="cstock">${S.stocks.map((x) => `<option${x.stock === stock ? ' selected' : ''}>${x.stock}</option>`).join('')}</select></label>
    <div id="ohlc" class="mute sm" style="flex:1 1 100%;white-space:pre-wrap"></div></div><div class="scroll" id="cbox"></div></div></section>
    <section class="stats" id="stats" aria-label="Risk"></section>
    <div class="row"><section class="p wide" style="padding:20px 12px 8px"><div class="bar" style="padding:0 12px 8px"><h2>Your strategies</h2><button class="btn pri" data-act="new-rule">New strategy</button></div><div class="scroll" id="strats"></div></section>
    <aside class="p side" id="eagle"></aside></div>`,
  draw() {
    const pc = S.pnl / S.capital * 100, down = Math.round(S.pnl) < 0;
    put('ring', `${ring()}<img src="logo-eagle.png" alt=""><div><h1>Today's ${down ? 'loss' : 'profit'}</h1><div class="sum">${sg(S.pnl)}</div><div class="${down ? 'down' : 'up'}" style="font-size:17px;margin-top:4px">${down ? '▼ −' : '▲ +'}${Math.abs(pc).toFixed(2)}% on ${rs(S.capital)}</div></div>`);
    const p = S.positions.find((x) => x.stock === S.chart.stock);
    const shut = p && `<button class="btn" data-act="close" data-stock="${p.stock}" data-k="close"${p.closing ? ' disabled' : ''}>${p.closing ? 'Closing' : 'Close position'}</button>`;
    if (phone.matches) {
      put('strip', `<span><b>${S.online ? 'Online demo' : 'Practice day'}</b> <span class="mute">${day(S.date)}, ${S.time}</span></span><b>${S.over ? 'Day over' : S.playing ? 'Playing' : 'Paused'}${DOWN}</b>`);
      put('cpills', S.stocks.map((x) => `<button data-act="stock" data-v="${x.stock}" data-k="c-${x.stock}" aria-pressed="${x.stock === stock}">${x.stock}</button>`).join(''));
      put('ctitle', esc(S.chart.stock));
      put('cby', p ? `${esc(p.by)}, ${plural(p.qty, 'share')}` : 'No open position');
      put('cclose', shut || '');
    } else put('ctitle', esc(S.chart.stock + (p ? ', ' + p.by : '')));
    put('cside', !p ? '' : phone.matches ? pnl(p.pnl) : `<span style="font-size:19px;align-self:center">${pnl(p.pnl)}</span>${shut}`);
    const box = $('cbox'), fresh = !box.last;
    put('cbox', candleChart());
    if (fresh) box.scrollLeft = box.scrollWidth;  // on a phone, begin at the latest price
    ohlc();
    const x = Math.round(S.at_risk / S.limits.cap * 100);
    put('stats', [['If every stop hits', rs(S.if_stops), S.at_risk ? phone.matches ? `${x}% of cap, silver arc` : `${x}% of your cap, the silver arc` : 'You would still end the day up or level'], ['Daily loss cap', rs(S.limits.cap), 'Trading stops itself here'],
      ['Money in trades', rs(S.used), `${rs(S.cash)} free`], ['Open positions', `${S.positions.length} of ${S.limits.pos}`, 'Your own limit']]
      .map(([a, b, c]) => `<div><span class="mute sm">${a}</span><b>${b}</b><span class="mute sm">${c}</span></div>`).join(''));
    put('strats', S.strategies.length && phone.matches ? ruleRows() : S.strategies.length ? `<table><thead><tr><th scope="col">Strategy</th><th scope="col">Stock</th><th scope="col">Status</th><th scope="col">Buys when</th><th scope="col" class="r">Today</th></tr></thead><tbody>${S.strategies.map((s) => `<tr><th scope="row"><button class="link" data-act="edit" data-id="${esc(s.id)}" data-k="s${esc(s.id)}">${esc(s.name)}</button></th><td>${s.stock}</td><td>${status(s)}</td><td style="white-space:normal;min-width:220px">${esc(s.when)}</td><td class="r">${s.traded ? pnl(s.today) : '<span class="mute">No trade yet</span>'}</td></tr>`).join('')}</tbody></table>` : '<p class="mute" style="padding:12px">No strategies yet. Make your first one.</p>');
    const n = S.eagle.find((e) => !ignored.has(e.text));
    put('eagle', `<h2>${phone.matches ? '<img src="logo-eagle.png" alt="">' : ''}Eagle Eye</h2><p class="big">${n ? esc(n.text) : 'Nothing else needs your attention right now.'}</p><p class="mute sm">Eagle Eye only reads your own rules and trades. It never places an order by itself.</p>${n ? `<div class="btns" style="margin-top:auto">${n.sid && strat(n.sid) ? `<button class="btn pri" data-act="edit" data-id="${esc(n.sid)}" data-k="rev">Review the rule</button>` : ''}<button class="btn" data-act="ignore" data-text="${esc(n.text)}" data-k="ign">Ignore</button></div>` : ''}`);
  },
};

// ---- strategies --------------------------------------------------------------
const opts = (o, v) => Object.entries(o).map(([k, n]) => `<option value="${esc(k)}"${String(v) === k ? ' selected' : ''}>${esc(n)}</option>`).join('');
const times = (a, b) => { const o = {}; for (let t = a; t <= b; t += 15) o[hm(t)] = hm(t); return o; };
const field = (label, html) => `<label><span class="hide">${label}</span>${html}</label>`;
function condRow(c, i) {
  const kinds = {};
  for (const [k, n] of Object.entries(SIGNALS)) { const t = n[i ? 1 : 0]; if (t) kinds[k] = t; }
  let h = field('Signal', `<select data-c="${i}" data-f="type" data-k="t${i}">${opts(kinds, c.type)}</select>`);
  if ('level' in c) h += field('Level', `<select data-c="${i}" data-f="level" data-k="l${i}">${opts(LEVELS, c.level)}</select>`);
  if ('value' in c) h += field('RSI value', `<input type="number" min="1" max="99" value="${c.value}" data-c="${i}" data-f="value" data-k="v${i}">`);
  if ('fast' in c) h += field('Fast EMA candles', `<input type="number" min="2" max="100" value="${c.fast}" data-c="${i}" data-f="fast" data-k="f${i}">`) + '<span>and</span>' + field('Slow EMA candles', `<input type="number" min="3" max="200" value="${c.slow}" data-c="${i}" data-f="slow" data-k="w${i}">`);
  if ('time' in c) h += field('Time', `<select data-c="${i}" data-f="time" data-k="m${i}">${opts({ ...times(570, 900), [c.time]: c.time }, c.time)}</select>`);
  if (!i) h += '<span class="of">on a</span>' + field('Candle', `<select data-f="candle" data-k="candle">${opts({ 5: '5 min candle', 15: '15 min candle' }, ed.rule.candle)}</select>`);
  else h += `<button class="btn" data-act="drop-cond" data-i="${i}" aria-label="Remove this condition">Remove</button>`;
  return `<div class="step"><b>${i ? 'And' : 'When'}</b><i></i><div>${h}</div></div>`;
}
function blocks() {
  const r = ed.rule;
  return r.conditions.map(condRow).join('')
    + (r.conditions.length < 5 ? '<div class="step"><b></b><i></i><div><button class="btn" data-act="add-cond" data-k="add" style="border-style:dashed">Add a condition</button></div></div>' : '')
    + `<div class="step"><b>Buy</b><i></i><div><span class="qty"><button data-act="qty" data-d="-10" data-k="less" aria-label="10 fewer shares">−</button>${field('Shares', `<input type="number" id="qty" min="1" value="${r.qty}" data-f="qty">`)}<button data-act="qty" data-d="10" data-k="more" aria-label="10 more shares">+</button></span><span class="of">shares of</span>${field('Stock', `<select data-f="stock" data-k="stock">${S.stocks.map((x) => `<option${x.stock === r.stock ? ' selected' : ''}>${x.stock}</option>`).join('')}</select>`)}</div></div>
    <div class="step"><b>Stop</b><i></i><div><span>Sell all if it falls</span>${field('Stop, percent', `<input type="number" min="0.1" max="10" step="0.1" value="${r.stop_pct}" data-f="stop_pct" data-k="stop">`)}<span>% below the buy price</span></div></div>
    <div class="step"><b>Target</b><i></i><div><span>Sell all if it rises</span>${field('Target, percent. Leave empty for none', `<input type="number" min="0.1" max="30" step="0.1" placeholder="none" value="${r.target_pct ?? ''}" data-f="target_pct" data-k="target">`)}<span>% above it</span></div></div>
    <div class="step"><b>Exit</b><i></i><div><span>Sell all at</span>${field('Exit time', `<select data-f="exit_time" data-k="exit">${opts({ ...times(600, 900), '15:10': '15:10', [r.exit_time]: r.exit_time }, r.exit_time)}</select>`)}<span>if still open</span></div></div>`;
}
let checkNo = 0, checkTimer;
function recheck(now) {
  clearTimeout(checkTimer);
  if (!ed?.rule) return;
  const no = ++checkNo;
  checkTimer = setTimeout(async () => {
    let c;
    try { c = await api('check', { rule: ed.rule }); } catch (e) { c = { error: e.message }; }
    if (no === checkNo) { check = c; if (page === 'strategies') strats.draw(); }
  }, now ? 0 : 250);
}
async function openRule(id) {
  notes = []; check = null; tab = 'blocks';
  if (!id) ed = { id: null, rule: newRule(), dirty: true };
  else {
    try { const d = await api('strategy?id=' + encodeURIComponent(id)); ed = { ...d, dirty: false }; } catch (e) { toast(e.message); return; }
  }
  recheck(true);
  if (page === 'strategies') { drawEditor(); strats.draw(); }
}
function drawEditor() {
  if (!ed) return;
  const r = ed.rule, small = phone.matches;
  const kinds = r ? `<div class="tabs"><button data-act="tab" data-v="blocks" data-k="tb" aria-pressed="${tab === 'blocks'}">Blocks</button><button data-act="tab" data-v="code" data-k="tc" aria-pressed="${tab === 'code'}">Code</button></div>` : '';
  if (small) {
    put('edtabs', kinds);
    put('edname', r ? field('Name of the rule', `<input type="text" id="rname" maxlength="60" value="${esc(r.name)}" data-f="name">`) : `<h1>${esc(ed.name)}</h1>`);
  }
  put('editor', `${small ? '' : `<div class="bar" style="margin-bottom:18px">${r ? field('Name of the rule', `<input type="text" id="rname" maxlength="60" value="${esc(r.name)}" data-f="name" style="font:400 22px Gloock,Georgia,serif;width:min(360px,100%)">`) : `<h2>${esc(ed.name)}</h2>`}
    ${kinds}</div>`}
    ${notes.length ? `<div class="sm" style="margin:-4px 0 18px"><b>Please check</b><ul style="margin:4px 0 0;padding-left:20px">${notes.map((n) => `<li>${esc(n)}</li>`).join('')}</ul></div>` : ''}
    ${!r ? `<p class="big">${esc(ed.why)}.</p><p class="mute" style="margin:12px 0 18px">This strategy is written in Python. To change it, edit <b>my_strategies/${esc(ed.file)}</b> and start StockX again.</p>`
    : tab === 'blocks' ? blocks() : `<p class="mute sm" style="margin-bottom:10px">The same rule in Python. To take it further, save it as a file in the my_strategies folder.</p><pre tabindex="0">${esc(check?.code || check?.error || '')}</pre>`}`);
}
const strats = {
  shell: () => at === 'rule' && phone.matches ? `<div class="bar"><a class="back" href="#strategies">${BACK}Strategies</a><div id="edtabs"></div></div><div id="edname"></div><div id="onoff"></div><section id="editor" aria-label="The rule"></section><div id="edend"></div>`
    : phone.matches ? `<div class="bar"><h1>Strategies</h1><button class="btn pri" data-act="new-rule" data-k="new">New strategy</button></div>
    <section class="p idea" aria-label="Describe a rule"><form data-form="idea"><label for="idea"><img src="logo-eagle.png" alt="">Tell Eagle Eye your idea in plain words</label><textarea id="idea" rows="3" maxlength="500" required placeholder="Buy Reliance when it breaks the first 15 minute high, before 11"></textarea><button class="btn pri" id="ideabtn">Turn into a rule</button><p class="mute sm">${S.claude ? 'Claude writes the rule.' : 'StockX reads common phrases: price levels, VWAP, RSI, EMA crosses, times, stops and targets.'} You check it, test it and switch it on.</p></form></section>
    <section class="p rows"><h2>Yours</h2><div id="slist"></div></section>` : `<div class="bar"><h1>Strategies</h1><button class="btn pri" data-act="new-rule">New strategy</button></div>
    <section class="p idea" aria-label="Describe a rule"><img src="logo-eagle.png" alt=""><form data-form="idea"><label for="idea">Tell Eagle Eye your idea in plain words</label><div class="btns"><input id="idea" type="text" maxlength="500" placeholder="Buy Reliance when it breaks the first 15 minute high, before 11"><button class="btn pri" id="ideabtn">Turn into a rule</button></div><p class="mute sm" style="margin-top:8px">${S.claude ? 'Claude writes the rule.' : 'StockX reads common phrases: price levels, VWAP, RSI, EMA crosses, times, stops and targets.'} You check it, test it and switch it on.</p></form></section>
    <div class="row"><nav class="p list" aria-label="Your strategies"><h2>Yours</h2><div id="slist"></div></nav><section class="p" style="flex:999 1 520px;padding:20px 24px 6px" id="editor"></section><aside class="p side" style="flex-basis:280px" id="safety"></aside></div>`,
  start() { if (!ed) openRule(S.strategies[0]?.id); else { drawEditor(); recheck(true); } },
  draw() {
    if (phone.matches) return this.small();
    put('slist', S.strategies.map((s) => `<button data-act="edit" data-id="${esc(s.id)}" data-k="${esc(s.id)}"${ed?.id === s.id ? ' aria-current="true"' : ''}><span><b>${esc(s.name)}</b><span class="mute sm">${s.stock}, ${status(s).toLowerCase()}</span></span>${s.traded ? pnl(s.today) : ''}</button>`).join('') + (ed && !ed.id ? `<button aria-current="true"><span><b>${esc(ed.rule.name)}</b><span class="mute sm">Not saved yet</span></span></button>` : ''));
    if (!ed) return;
    if (tab === 'code') drawEditor();
    const s = ed.id && strat(ed.id), r = ed.rule || ed, price = S.stocks.find((x) => x.stock === r.stock)?.price || 0;
    const risk = check?.risk ?? (ed.rule ? null : r.qty * price * r.stop_pct / 100), max = S.limits.per, over = risk > max, bad = ed.rule && check?.error;
    const cost = r.qty * price;
    put('safety', `<h2>Safety check</h2>${bad ? `<p class="err" role="alert">▼ ${esc(check.error)}</p>` : risk === null ? '<p class="mute">Checking</p>' : `<div><div class="mute sm">Most you plan to lose on this trade</div><div style="font-size:44px;font-weight:700;line-height:1.05">${rs(risk)}</div></div><div class="meter" aria-hidden="true"><i class="${over ? 'over' : ''}" style="width:${Math.min(100, risk / max * 100)}%"></i></div><div class="mute sm">Your limit is ${rs(max)} a trade. A sudden jump past the stop can lose more.</div>${over ? '<p class="err" role="alert">▼ Over your trade limit, so StockX would block it. Buy fewer shares or move the stop closer.</p>' : cost > S.capital ? `<p class="err" role="alert">▼ It costs ${rs(cost)} and you have ${rs(S.capital)} in all.</p>` : `<p>Inside your limits. It uses about ${rs(cost)}.</p>`}`}
      <div style="margin-top:auto;padding-top:14px;display:flex;flex-direction:column;gap:10px">${ed.rule && (ed.dirty || !ed.id) ? `<button class="btn pri" data-act="save" data-k="save"${bad ? ' disabled' : ''}>Save rule</button>` : ''}
      <button class="btn${ed.dirty ? '' : ' pri'}" data-act="test" data-k="test"${bad ? ' disabled' : ''}>Test on past prices</button>${s && !ed.dirty ? `<button class="btn" data-act="switch" data-k="switch">${s.on ? 'Switch off' : 'Practise with this rule'}</button>` : ''}${s && ed.rule ? `<button class="btn" data-act="delete" data-k="delete">${ed.sure ? 'Press again to delete' : 'Delete rule'}</button>` : ''}</div>`);
  },
  /** On a phone the list and the rule are two screens, and the safety check stays at the bottom of the rule. */
  small() {
    if (at !== 'rule') { put('slist', (ed && !ed.id ? `<button data-act="reopen" data-k="unsaved"><span><b>${esc(ed.rule.name)}</b><span class="mute sm">Not saved yet</span></span>${NEXT}</button>` : '') + ruleRows() || '<p class="mute">No strategies yet. Make your first one.</p>'); return; }
    if (!ed) return;
    if (tab === 'code') drawEditor();
    const s = ed.id && strat(ed.id), r = ed.rule || ed, price = S.stocks.find((x) => x.stock === r.stock)?.price || 0, fresh = ed.rule && (ed.dirty || !ed.id);
    const risk = check?.risk ?? (ed.rule ? null : r.qty * price * r.stop_pct / 100), max = S.limits.per, over = risk > max, bad = ed.rule && check?.error, cost = r.qty * price;
    put('onoff', s && !ed.dirty ? `<button role="switch" aria-checked="${!!s.on}" data-act="switch" data-k="switch"><span><b>${s.on ? 'On, with practice money' : 'Off'}</b><span class="mute sm">${s.on ? status(s) : 'Tap to practise with this rule'}</span></span><i></i></button>` : '');
    put('edend', s && ed.rule ? `<button class="btn" data-act="delete" data-k="delete">${ed.sure ? 'Press again to delete' : 'Delete rule'}</button>` : '');
    put('dock', `<section aria-label="Safety check">${bad ? `<p class="err" role="alert">▼ ${esc(check.error)}</p>` : risk === null ? '<p class="mute">Checking</p>' : `<div class="bar"><span>Most you plan to lose</span><span class="mute"><b class="${over ? 'over' : ''}">${rs(risk)}</b> of ${rs(max)}</span></div><div class="meter" aria-hidden="true"><i class="${over ? 'over' : ''}" style="width:${Math.min(100, risk / max * 100)}%"></i></div>
      ${over ? '<p class="err" role="alert">▼ Over your limit, so StockX would block it. Buy fewer shares or move the stop closer.</p>' : cost > S.capital ? `<p class="err" role="alert">▼ It costs ${rs(cost)} and you have ${rs(S.capital)} in all.</p>` : `<p class="mute">Inside your limits. It uses about ${rs(cost)}. A sudden jump past the stop can lose more.</p>`}`}
      <div class="btns">${fresh ? `<button class="btn pri" data-act="save" data-k="save"${bad ? ' disabled' : ''}>Save rule</button>` : ''}<button class="btn${fresh ? '' : ' pri'}" data-act="test" data-k="test"${bad ? ' disabled' : ''}>Test on past prices</button></div></section>`);
  },
};
function setField(el) {
  const f = el.dataset.f, r = ed.rule;
  let v = el.value;
  if (el.type === 'number' || f === 'candle') v = v === '' ? null : Number(v);
  if (el.dataset.c !== undefined) {
    const i = +el.dataset.c;
    if (f === 'type') { r.conditions[i] = v.split('_')[0] === r.conditions[i].type.split('_')[0] ? { ...r.conditions[i], type: v } : blankCond(v); drawEditor(); }
    else r.conditions[i][f] = v;
  } else r[f] = v;
  ed.dirty = true;
  recheck();
  strats.draw();
}

// ---- backtest ----------------------------------------------------------------
async function runTest(body) {
  btBusy = true; btId = body.id || null;
  if (page === 'backtest') back.draw();
  try { bt = { ...(await api('backtest', body)), body }; btHover = null; } catch (e) { bt = null; toast(e.message); }
  btBusy = false;
  if (page === 'backtest') back.draw();
}
function equity() {
  const e = bt.curve, n = e.length - 1, hi0 = Math.max(0, ...e), lo0 = Math.min(0, ...e), raw = Math.max((hi0 - lo0) / 4, 1), mag = 10 ** Math.floor(Math.log10(raw)), step = [1, 2, 5, 10].map((k) => k * mag).find((k) => k >= raw);
  const hi = Math.ceil(hi0 / step) * step || step, lo = Math.floor(lo0 / step) * step, x = (i) => 6 + i * (BW - BR) / Math.max(n, 1), y = (v) => 26 + (hi - v) / (hi - lo) * (BH - 60);
  let s = `<svg class="chart" id="equity" viewBox="0 0 ${BW} ${BH}" role="img" aria-label="Profit after costs over ${n} trades, ending at ${rs(e[n])}"><rect x="${x(bt.split_at)}" y="0" width="${x(n) - x(bt.split_at)}" height="${BH - 32}" fill="#1E1E22"/><text x="${x(bt.split_at) + 10}" y="18" font-size="14" font-weight="600" fill="#EDEBEA">The last third${phone.matches ? '' : `, from ${day(bt.split)}`}</text>`;
  for (let v = lo; v <= hi + 1e-6; v += step) s += `<path d="M0 ${y(v)}H${x(n)}" stroke="${Math.abs(v) < 1e-6 ? '#55525A' : '#26262A'}"/><text x="${x(n) + 10}" y="${y(v) + 5}" font-size="13" fill="#A3A0A5">${v < 0 ? '−' : ''}${step >= 1000 ? Math.abs(v) / 1000 + (v ? 'K' : '') : num(v)}</text>`;
  let seen = '', spot = -99;
  bt.trades.forEach((t, i) => { const m = t.day.slice(0, 7); if (m !== seen) { if (x(i) < x(n) - 24 && x(i) - spot > 30) { spot = x(i); s += `<text x="${x(i)}" y="${BH - 8}" font-size="13" fill="#A3A0A5">${new Date(t.day).toLocaleDateString('en-IN', { month: 'short' })}</text>`; } seen = m; } });
  const d = 'M' + e.map((v, i) => `${x(i).toFixed(1)} ${y(v).toFixed(1)}`).join('L');
  return s + `<path d="${d}L${x(n)} ${y(0)}L${x(0)} ${y(0)}Z" fill="#fff" opacity=".08"/><path d="${d}" fill="none" stroke="#EDEBEA" stroke-width="2" stroke-linejoin="round"/><circle cx="${x(n)}" cy="${y(e[n])}" r="5" fill="#fff" stroke="#111113" stroke-width="2"/><path id="ecross" d="M0 0V${BH - 32}" stroke="#A3A0A5" style="opacity:0"/></svg>`;
}
function equityRead() {
  const n = bt.curve.length - 1, i = btHover ?? n, t = bt.trades[i - 1];
  $('eread').textContent = t ? `After trade ${i}, ${day(t.day)}: ${sg(bt.curve[i])}` : 'Before the first trade';
  const k = $('ecross');
  if (k) { k.style.opacity = btHover === null ? 0 : 1; k.style.transform = `translateX(${6 + i * (BW - BR) / Math.max(n, 1)}px)`; }
}
function months() {
  const ms = bt.months, H = 250, up = Math.max(0, ...ms.map((m) => m.net)), dn = Math.max(0, ...ms.map((m) => -m.net)), k = (H - 48) / (up + dn || 1), z = 24 + up * k, W = 290, w = W / ms.length;
  return `<svg viewBox="0 0 ${W} ${H + 30}" role="img" aria-label="Profit after costs by month: ${ms.map((m) => `${m.month} ${rs(m.net)}`).join(', ')}" style="display:block;width:100%;height:auto"><path d="M0 ${z}H${W}" stroke="#55525A"/>${ms.map((m, i) => {
    const x = w * (i + 0.5), h = Math.abs(m.net) * k, pos = m.net >= 0, r = Math.min(4, h), e = pos ? z - h : z + h, q = pos ? r : -r;
    return `<path d="M${x - 11} ${z}V${e + q}q0 ${-q} ${r} ${-q}h${22 - 2 * r}q${r} 0 ${r} ${q}V${z}Z" fill="${pos ? '#2DB88A' : '#E59A2B'}"/><text x="${x}" y="${pos ? e - 7 : e + 17}" text-anchor="middle" font-size="13" font-weight="600" fill="#EDEBEA">${pos ? '+' : '−'}${(Math.abs(m.net) / 1000).toFixed(1)}K</text><text x="${x}" y="${H + 24}" text-anchor="middle" font-size="14" fill="#A3A0A5">${new Date(m.month + '-01T00:00').toLocaleDateString('en-IN', { month: 'short' })}</text>`;
  }).join('')}</svg>`;
}
const back = {
  shell: () => '<div id="btop"></div><form class="fields" data-form="backtest" id="bform"></form><div id="bbody" style="display:flex;flex-direction:column;gap:22px"></div>',
  start() { if (!bt && !btBusy && S.strategies[0]) runTest({ id: S.strategies[0].id }); },
  draw() {
    const id = btId ?? '';
    put('bform', `<label><span class="l">Strategy</span><select id="bsel">${bt?.body.rule || (btBusy && !btId) ? `<option value="">${esc(bt?.name || 'Your unsaved rule')} (being edited)</option>` : ''}${S.strategies.map((s) => `<option value="${esc(s.id)}"${s.id === id ? ' selected' : ''}>${esc(s.name)}, ${s.stock}</option>`).join('')}</select></label><button class="btn"${btBusy ? ' disabled' : ''}>${btBusy ? 'Testing' : 'Run test'}</button>`);
    if (!bt) { put('btop', `<h1>${btBusy ? 'Testing on past prices' : 'Backtest'}</h1>`); put('bbody', S.strategies.length ? '' : '<p class="mute">Make a strategy first, then test it here.</p>'); return; }
    const a = bt.all, n = a.trades, made = a.net >= 0;
    const again = btId ? `<button class="btn" data-act="edit" data-id="${esc(btId)}" data-k="again">Edit the rule</button>` : `<a class="btn" href="#${phone.matches ? 'rule' : 'strategies'}">Back to the rule</a>`;
    put('btop', `<div class="bar" style="align-items:end"><div style="flex:1 1 480px"><h1>${n ? `This rule ${made ? 'made' : 'lost'} ${rs(Math.abs(a.net))} after costs` : 'This rule never found a trade'}</h1><p class="mute big" style="margin-top:8px">${esc(bt.name)} on ${bt.stock}, ${bt.qty} shares, ${day(bt.from, 1)} to ${day(bt.to, 1)}. ${bt.simulated ? 'These are <b style="color:var(--ink)">made-up prices</b>, so this shows how the test works, not whether the rule is good.' : 'Tested on your own price file.'}</p></div>${phone.matches ? '' : `<div class="btns">${again}</div>`}</div>`);
    if (!n) { put('bbody', `<p>Try a looser signal, or remove a condition.</p>${phone.matches ? again : ''}`); return; }
    const { early: e, late: l } = bt, row = (t, f) => `<tr><th scope="row">${t}</th><td class="r">${f(e)}</td><td class="r">${f(l)}</td><td class="r">${f(a)}</td></tr>`;
    const verdict = l.trades < 10 ? `Only ${plural(l.trades, 'trade')} fell in the last third, too few to judge.` : e.avg > 0 && l.avg <= 0 ? 'It made money at first, then lost in the last third. That often means a rule only fitted the past.' : e.avg <= 0 && l.avg > 0 ? 'It lost for most of the period and only did well at the end. That may be luck.' : !made ? `Costs came to ${rs(a.cost)}. The rule lost both early and late, so it needs a rethink.` : `It made money in both parts: ${rs(e.avg)} a trade at first and ${rs(l.avg)} in the last third.`;
    put('bbody', `<div class="row"><section class="p wide"><div class="bar" style="margin-bottom:10px"><h2>Profit after costs</h2><span class="mute sm" id="eread"></span></div><div class="scroll" id="ebox">${equity()}</div></section><section class="p side"><h2>Month by month</h2><div style="margin:auto 0">${months()}</div></section></div>
      <section class="stats" aria-label="Results">${[['Trades', n, `${bt.wins} won, ${bt.losses} lost`], ['Won', Math.round(bt.wins / n * 100) + '%', `Average win ${rs(bt.avg_win)}, loss ${rs(Math.abs(bt.avg_loss))}`], ['Deepest fall', rs(bt.fall), 'From a high to the next low'], ['Worst single trade', rs(Math.min(0, bt.worst)), 'After costs']].map(([p, q, r]) => `<div><span class="mute sm">${p}</span><b>${q}</b><span class="mute sm">${r}</span></div>`).join('')}</section>
      <div class="row"><section class="p wide" style="padding:20px 12px 8px"><h2 style="padding:0 12px 8px">Does it hold up?</h2><div class="scroll"><table class="hold"><thead><tr><th scope="col"><span class="hide">Measure</span></th><th scope="col" class="r">First two thirds</th><th scope="col" class="r">Last third</th><th scope="col" class="r">All</th></tr></thead><tbody>${row('Trades', (v) => v.trades)}${row('Before costs', (v) => sg(v.gross))}${row('Brokerage and taxes', (v) => rs(-v.cost))}${row('After costs', (v) => sg(v.net))}${row('Average per trade', (v) => sg(v.avg))}</tbody></table></div></section>
      <aside class="p side"><h2>Eagle Eye</h2><p class="big">${verdict}</p><p class="big">The deepest fall was ${rs(Math.abs(bt.fall))}. Ask yourself if you would have kept going.</p><p class="mute sm">Fills are set 0.02% worse than the price seen, and charges follow Zerodha's intraday rates. Past results do not promise future results.</p></aside></div>${phone.matches ? again : ''}`);
    equityRead();
  },
};

// ---- orders ------------------------------------------------------------------
const MARK = { Done: '●', Waiting: '○', Blocked: '■', Cancelled: '–' };
const orderInfo = (d) => `<div><div class="mute sm">${o_time(d)}, ${esc(d.by)}</div><h2 style="font-size:30px;margin-top:4px">${d.side} ${num(d.qty)} ${d.stock}</h2><div style="font-size:19px;margin-top:4px">at ${rs(d.price, 2)}</div></div><div class="tag">${d.status}</div><div><h3>Why</h3><p class="big">${esc(d.why)}</p></div><div><h3>What it means</h3><p class="big">${esc(d.means)}</p></div>`;
const orders = {
  shell: () => phone.matches ? `<div><h1>Today's orders</h1><p class="mute" style="margin-top:6px">Tap any order to see why it was sent, or why it was stopped.</p></div><div class="pills slide" role="group" aria-label="Filter orders" id="pills"></div><div id="obox"></div><button class="btn" data-act="download">Download all trades</button>` : `<div class="bar" style="align-items:end"><div><h1>Today's orders</h1><p class="mute big" style="margin-top:8px">Pick any order to see why it was sent, or why it was stopped.</p></div><button class="btn" data-act="download">Download all trades</button></div><div class="btns pills" role="group" aria-label="Filter orders" id="pills"></div><div class="row" style="align-items:flex-start" id="obox"></div>`,
  draw() {
    const all = S.orders, count = (f) => all.filter((o) => f === 'All' || o.status === f).length;
    put('pills', ['All', ...Object.keys(MARK)].map((f) => `<button data-act="filter" data-v="${f}" data-k="${f}" aria-pressed="${f === filter}">${f} ${count(f)}</button>`).join(''));
    const list = all.filter((o) => filter === 'All' || o.status === filter), d = list.find((o) => o.id === picked) || list[0];
    if (!d) { put('obox', `<p class="mute">${all.length ? 'No orders like that today.' : 'No orders yet today. Your strategies are watching for their signals.'}</p>`); return; }
    if (phone.matches) { put('obox', `<section class="p rows" aria-label="Orders">${list.map((o) => `<button data-act="pick" data-id="${o.id}" data-k="o${o.id}"><span><b>${o.side} ${num(o.qty)} ${o.stock}</b><span class="mute sm">${o.time}, ${esc(o.by)}</span></span><span class="r"><b>${rs(o.price, 2)}</b><span class="sm ${o.status === 'Blocked' ? 'b' : 'mute'}">${MARK[o.status]} ${o.status}</span></span></button>`).join('')}</section>`); return; }
    put('obox', `<section class="p wide" style="flex-basis:600px;padding:10px 12px 8px"><div class="scroll"><table class="orders"><thead><tr><th scope="col">Time</th><th scope="col">Stock</th><th scope="col">Side</th><th scope="col" class="r">Shares</th><th scope="col" class="r">Price</th><th scope="col">Sent by</th><th scope="col">Status</th></tr></thead><tbody>${list.map((o) => `<tr${o === d ? ' class="on"' : ''}><td>${o.time}</td><th scope="row"><button class="link" data-act="pick" data-id="${o.id}" data-k="o${o.id}"${o === d ? ' aria-current="true"' : ''}>${o.stock}</button></th><td>${o.side}</td><td class="r">${num(o.qty)}</td><td class="r">${num(o.price, 2)}</td><td>${esc(o.by)}</td><td${o.status === 'Blocked' ? ' class="b"' : ''}>${MARK[o.status]} ${o.status}</td></tr>`).join('')}</tbody></table></div></section>
      <aside class="p side" style="flex-basis:340px">${orderInfo(d)}</aside>`);
  },
};
const o_time = (o) => o.done && o.done !== o.time ? `Sent ${o.time}, done ${o.done}` : o.time;

// ---- broker and limits -------------------------------------------------------
const TICK = '<svg width="24" height="24" viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="11" fill="#EDEBEA"/><path d="M7 12.5l3.4 3.4L17 9" fill="none" stroke="#151416" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round"/></svg>';
const TODO = '<svg width="24" height="24" viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="10.5" fill="none" stroke="#A3A0A5" stroke-width="1.5"/></svg>';
const LIMITS = [['cap', 'Daily loss cap', 1000, 50000, 500, 'At this loss StockX closes everything and stops for the day.'], ['per', 'Most to lose on one trade', 200, 10000, 100, 'A trade that risks more is never sent.'], ['pos', 'Open positions at once', 1, 10, 1, '']];
function limitText() {
  const now = S.limits, up = LIMITS.filter(([k]) => lim[k] > now[k]), down = LIMITS.filter(([k]) => lim[k] < now[k]);
  for (const [k] of LIMITS) if ($('o-' + k)) $('o-' + k).textContent = k === 'pos' ? lim[k] : rs(lim[k]);
  const wait = LIMITS.filter(([k]) => S.pending[k]).map(([k, n]) => `${n.toLowerCase()} ${k === 'pos' ? S.pending[k] : rs(S.pending[k])}`).join(', ');
  const same = LIMITS.every(([k]) => lim[k] === (S.pending[k] ?? S.limits[k]));
  const says = same ? (wait ? `Saved. From the next day: ${wait}.` : 'These limits are on now.') : up.length && down.length ? 'Tighter limits start now, looser ones on the next day.' : up.length ? 'This is looser, so it starts on the next day.' : down.length ? (lim.cap <= -S.pnl ? 'Today has already lost this much, so saving closes everything now.' : 'This is tighter, so it starts now.') : 'Saving keeps the limits that are on now.';
  put('lmsg', says);
  if (phone.matches) put('dock', same ? '' : `<div class="bar"><span>${says}</span><button class="btn pri" data-act="save-limits" data-k="savelim">Save limits</button></div>`);
  const f = Math.min(1, S.at_risk / lim.cap), c = 2 * Math.PI * 92;
  put('lring', `<svg viewBox="0 0 220 220" role="img" aria-label="${Math.round(S.at_risk / lim.cap * 100)}% of the daily cap is at risk now" style="width:210px;max-width:100%"><circle cx="110" cy="110" r="92" fill="none" stroke="#B70D15" stroke-width="5"/>${f > 0.004 ? `<circle cx="110" cy="110" r="92" fill="none" stroke="#E4E1E0" stroke-width="10" stroke-linecap="round" transform="rotate(-90 110 110)" stroke-dasharray="${c * f} ${c}"/>` : ''}<text x="110" y="${phone.matches ? 126 : 118}" text-anchor="middle" font-size="46" font-weight="700" fill="#EDEBEA">${Math.round(S.at_risk / lim.cap * 100)}%</text>${phone.matches ? '' : '<text x="110" y="142" text-anchor="middle" font-size="15" fill="#A3A0A5">of cap at risk</text>'}</svg><p class="mute sm" style="max-width:15em">${phone.matches ? '<span style="color:var(--ink)">of your daily cap is at risk.</span> ' : ''}${S.at_risk ? `${rs(S.at_risk)} is lost if every stop hits today` : 'Nothing is lost if every stop hits now'}</p>`);
}
const limitRows = () => LIMITS.map(([k, n, a, b, st, t]) => `<div class="lim"><div class="bar"><label for="l-${k}" class="b" style="font-size:17px">${n}</label><output id="o-${k}" for="l-${k}"></output></div><input type="range" id="l-${k}" data-lim="${k}" min="${a}" max="${b}" step="${st}" value="${lim[k]}"><div class="mute sm">${t || 'StockX keeps one position in each stock.'}</div></div>`).join('');
const KILLS = '<h3>What the kill switch does</h3><p class="mute">It pauses every strategy, cancels waiting orders, then closes your open positions. Nothing restarts until you press Resume trading.</p>';
const brk = {
  shell: () => phone.matches ? `<h1>Broker and safety limits</h1><section class="p"><h2>Your safety limits</h2><p class="mute sm" style="margin:6px 0 14px">Making a limit tighter works at once. Making it looser waits until the next trading day, so a bad day can't talk you into it.</p><div id="lring"></div>${limitRows()}<b id="lmsg" role="status"></b></section>
    <section class="p"><h2>Your broker</h2><div id="bcards"></div></section><div id="blink"></div><section class="p"><h2>Before real money</h2><ul class="checks" id="bchecks"></ul></section><div>${KILLS}</div>` : `<h1>Broker and safety limits</h1><section aria-label="Brokers" id="bcards" class="row" style="gap:16px"></section><div id="blink"></div>
    <div class="row"><section class="p" style="flex:1 1 420px;padding:22px 24px 10px"><h2>Before real money</h2><ul class="checks" id="bchecks"></ul><div style="border-top:1px solid var(--line);padding:16px 0 14px">${KILLS}</div></section>
    <section class="p" style="flex:2 1 560px;padding:22px 24px"><h2>Your safety limits</h2><p class="mute" style="margin:6px 0 14px">Making a limit tighter works at once. Making it looser waits until the next trading day, so a bad day can't talk you into it.</p>
    <div class="row" style="gap:10px 32px;align-items:center"><div style="flex:999 1 320px;min-width:0">${limitRows()}</div><div id="lring" style="flex:1 1 210px;display:flex;flex-direction:column;align-items:center;gap:12px;text-align:center"></div></div>
    <div class="bar" style="margin-top:14px"><b id="lmsg" role="status"></b><button class="btn pri" data-act="save-limits">Save limits</button></div></section></div>`,
  prep() { lim = { ...S.limits, ...S.pending }; },
  start() { loadBroker(); },
  draw() {
    limitText();
    const st = broker?.state, linked = st === 'linked';
    put('bcards', `<div class="brk${linked ? ' on' : ''}"><div><b>Zerodha</b><span class="mute sm">${linked ? `Linked${broker.user ? ' to ' + esc(broker.user) : ''}${broker.free != null ? `, ${rs(broker.free)} free` : ''}` : st === 'login' ? "Needs today's login" : st === 'online' ? 'Link it from StockX on your own computer' : 'Not linked'}</span></div>${linked ? '<button class="btn" data-act="unlink">Unlink</button>' : st === 'login' ? `<span class="btns"><a class="btn pri" href="${esc(broker.login)}">Log in</a><button class="btn" data-act="unlink">Unlink</button></span>` : ''}</div>${['Angel One', 'Dhan'].map((n) => `<div class="brk"><div><b>${n}</b><span class="mute sm">Not built yet</span></div></div>`).join('')}`);
    put('blink', st === 'none' ? `<form class="p" data-form="zerodha"><h2>Link your Zerodha account</h2><p class="mute" style="margin:6px 0 14px;max-width:46em">Make an app at developers.kite.trade with the redirect address <b style="color:var(--ink)">${esc(location.origin)}/api/zerodha/callback</b>, then paste its two codes here. They are saved only on this computer. StockX reads your name and free balance. It cannot place a real order.</p><div class="fields"><label><span class="l">API key</span><input type="text" id="zk" autocomplete="off" required></label><label><span class="l">API secret</span><input type="password" id="zs" autocomplete="off" required></label><button class="btn pri">Go to Zerodha login</button></div></form>` : broker?.note ? `<p class="mute">${esc(broker.note)}</p>` : '');
    put('bchecks', [[1, 'Your own account', 'One person, one account. StockX never holds or pools money.'], [1, 'Under 10 orders a second', 'StockX holds back anything faster, so your rules stay below the exchange registration limit.'], [linked, 'Logged in today', 'Zerodha asks for a fresh login every trading day.'], [0, 'Fixed internet address', 'Zerodha takes orders only from an address you have registered with it.'], [0, 'Real orders', 'Switched off in this version. Everything here trades practice money.']].map(([ok, a, b]) => `<li>${ok ? TICK : TODO}<div><b>${a}<span class="hide">${ok ? ', done' : ', not done'}</span></b><span class="mute sm">${b}</span></div></li>`).join(''));
  },
};
async function loadBroker() {
  try { broker = await api('zerodha'); } catch (e) { toast(e.message); }
  if (page === 'broker') brk.draw();
}

// ---- moving between screens --------------------------------------------------
const VIEWS = { dashboard: dash, strategies: strats, backtest: back, orders, broker: brk };
function go() {
  let h = location.hash.slice(1);
  if (h === 'broker-failed') { h = 'broker'; history.replaceState(null, '', '#broker'); toast('Zerodha did not accept the login. Check the API secret and try again.'); }
  const moved = at && at !== h;
  at = h;
  page = h === 'rule' ? 'strategies' : PAGES[h] ? h : 'dashboard';  // #rule is one strategy, on a phone
  document.body.classList.toggle('rule', h === 'rule');
  if (sheet) closeSheet(true);
  put('dock', '');
  document.title = `${PAGES[page]} | StockX`;
  const v = VIEWS[page];
  v.prep?.();
  $('main').innerHTML = v.shell();
  draw();
  v.start?.();
  if (moved) { scrollTo(0, 0); $('main').focus({ preventScroll: phone.matches }); }
}
function draw() { shell(); VIEWS[page].draw(); if (sheet) drawSheet(); }
function toRule() { const to = phone.matches ? 'rule' : 'strategies'; if (location.hash.slice(1) !== to) location.hash = to; }

const ACT = {
  ask() { if (phone.matches) return openSheet('kill'); asking = true; shell(); document.querySelector('[data-act=kill]').focus(); },
  keep() { asking = false; shell(); $('kill').firstElementChild.focus(); },
  shut: () => closeSheet(),
  day: () => openSheet('day'),
  speed: (d) => send('clock', { speed: d.v }),
  stock(d) { stock = d.v; hover = null; refresh(); },
  reopen: () => toRule(),
  async kill() { asking = false; closeSheet(); await send('kill', {}); },
  resume: () => send('resume', {}, 'Trading is on again.'),
  pause: () => send('clock', { playing: !S.playing }),
  'new-day': () => { closeSheet(); ignored.clear(); picked = null; send('new-day', {}); },
  close: (d) => send('close', { stock: d.stock }),
  ignore(d) { ignored.add(d.text); dash.draw(); },
  edit(d) { leave(async () => { await openRule(d.id); toRule(); }); },
  'new-rule'() { leave(async () => { await openRule(null); toRule(); }); },
  tab(d) { tab = d.v; drawEditor(); },
  qty(d) { ed.rule.qty = Math.max(1, (ed.rule.qty || 0) + +d.d); if (ed.rule.qty === 1 + +d.d) ed.rule.qty = +d.d; $('qty').value = ed.rule.qty; setField($('qty')); },
  'add-cond'() { ed.rule.conditions.push(blankCond('time_before')); ed.dirty = true; drawEditor(); recheck(); strats.draw(); },
  'drop-cond'(d) { ed.rule.conditions.splice(+d.i, 1); ed.dirty = true; drawEditor(); recheck(); strats.draw(); },
  async save() {
    const fresh = !ed.id, d = await send('save', { rule: ed.rule, id: ed.id }, fresh ? 'Saved. It is off until you switch it on.' : 'Saved.');
    if (d) { ed.id = d.id; ed.dirty = false; notes = []; drawEditor(); strats.draw(); }
  },
  test() { runTest(ed.rule && (ed.dirty || !ed.id) ? { rule: ed.rule } : { id: ed.id }); location.hash = 'backtest'; },
  switch() { const s = strat(ed.id); send('switch', { id: s.id, on: !s.on }, s.on ? `${s.name} is off.${S.positions.some((p) => p.sid === s.id) ? ' Its open trade keeps its stop.' : ''}` : `${s.name} is on, with practice money.`); },
  async delete() {
    if (!ed.sure) { ed.sure = true; strats.draw(); return; }
    ed.sure = false;
    if (await send('delete', { id: ed.id }, 'Deleted.')) { if (btId === ed.id) { bt = null; btId = null; } ed = null; if (phone.matches) { location.hash = 'strategies'; return; } $('editor').innerHTML = $('editor').last = ''; if (S.strategies[0]) openRule(S.strategies[0].id); else openRule(null); }
  },
  filter(d) { filter = d.v; picked = null; orders.draw(); },
  async download() {
    try {
      const a = document.createElement('a');
      a.href = URL.createObjectURL(new Blob(['\ufeff' + (await api('trades')).csv], { type: 'text/csv' }));
      a.download = 'stockx-practice-trades.csv';
      a.click();
      setTimeout(() => URL.revokeObjectURL(a.href), 10000);
    } catch (e) { toast(e.message); }
  },
  pick(d) { picked = +d.id; if (phone.matches) openSheet('order'); else orders.draw(); },
  async 'save-limits'() { if (await send('limits', lim, 'Limits saved.')) { brk.prep(); for (const [k] of LIMITS) $('l-' + k).value = lim[k]; brk.draw(); } },
  async unlink() { if (await send('zerodha/forget', {}, 'Zerodha is unlinked and its codes are deleted from this computer.')) loadBroker(); },
};
/** Unsaved work stays until you press the same button twice. */
let leaveOk = 0;
function leave(then) {
  if (ed?.dirty && ed.id && Date.now() - leaveOk > 6000) { leaveOk = Date.now(); toast('This rule has changes you have not saved. Press again to leave them.'); return; }
  leaveOk = 0; then();
}
document.addEventListener('click', (e) => { const b = e.target.closest('button[data-act]'); if (b) ACT[b.dataset.act]?.(b.dataset); });
document.addEventListener('change', (e) => {
  const t = e.target;
  if (t.dataset.act === 'speed') send('clock', { speed: t.value });
  if (t.dataset.act === 'stock') { stock = t.value; hover = null; refresh(); }
  if (t.dataset.f && t.tagName === 'SELECT') setField(t);
});
document.addEventListener('input', (e) => {
  const t = e.target;
  if (t.dataset.f && t.tagName === 'INPUT') setField(t);
  if (t.dataset.lim) { lim[t.dataset.lim] = +t.value; limitText(); }
});
document.addEventListener('submit', async (e) => {
  e.preventDefault();
  const f = e.target.dataset.form;
  if (f === 'backtest') { const id = $('bsel').value; runTest(id ? { id } : bt.body); }
  if (f === 'zerodha') { try { location.href = (await api('zerodha/begin', { key: $('zk').value, secret: $('zs').value })).login; } catch (x) { toast(x.message); } }
  if (f === 'idea' && !ideaBusy) {
    ideaBusy = true; $('ideabtn').textContent = 'Reading your idea'; $('ideabtn').disabled = true;
    try {
      const d = await api('idea', { text: $('idea').value });
      ed = { id: null, rule: d.rule, dirty: true }; notes = d.notes; tab = 'blocks'; check = null;
      if (phone.matches) toRule();
      else if (page === 'strategies') { drawEditor(); strats.draw(); $('editor').scrollIntoView({ block: 'nearest' }); }
      recheck(true);
    } catch (x) { toast(x.message); }
    ideaBusy = false;
    if ($('ideabtn')) { $('ideabtn').textContent = 'Turn into a rule'; $('ideabtn').disabled = false; }
  }
});
function point(e) {
  const at = (id, w, lo, hi, n) => { const el = $(id); if (!el?.contains(e.target) && el?.parentNode !== e.target) return null; const b = el.getBoundingClientRect(), i = Math.round(((e.clientX - b.left) / b.width * w - lo) / (hi - lo) * n); return i >= 0 && i <= n ? i : null; };
  if (page === 'dashboard' && S?.chart.candles.length) { const n = Math.max(30, S.chart.candles.length), sw = (CW - CR - 12) / n, i = at('candles', CW, 8 + sw / 2, 8 + sw * (n - 0.5), n - 1), h = i !== null && i < S.chart.candles.length ? i : null; if (h !== hover) { hover = h; ohlc(); } }
  if (page === 'backtest' && bt?.all.trades) { const h = at('equity', BW, 6, BW - BR + 6, bt.curve.length - 1); if (h !== btHover) { btHover = h; equityRead(); } }
}
document.addEventListener('pointermove', point);
document.addEventListener('pointerdown', point);
document.addEventListener('keydown', (e) => { if (e.key !== 'Escape') return; if (sheet) closeSheet(); else if (asking) ACT.keep(); });
window.addEventListener('popstate', () => { if (!history.state?.sheet) closeSheet(true); });
phone.addEventListener('change', () => { sizes(); asking = false; closeSheet(); if (S) go(); });
window.addEventListener('hashchange', () => S && go());

(async function poll() {
  if (!document.hidden) await refresh();
  setTimeout(poll, 1000);
})();
