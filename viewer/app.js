

if (!document.querySelector('link[rel~="icon"]')) {
  const ico = document.createElement('link');
  ico.rel = 'icon';
  ico.href = 'data:,';
  document.head.appendChild(ico);
}

let barsLimitOverride = 0;

function barsLimitParam() {
  if (barsLimitOverride === -1) return '';
  if (barsLimitOverride > 0) return '&limit=' + barsLimitOverride;
  const w = (typeof window !== 'undefined' && window.innerWidth) || 1920;
  if (w >= 900) return '';          
  if (w >= 520) return '&limit=8000';   
  return '&limit=4000';                 
}

async function reloadBarsForRange(days) {
  const sym = symbolSelect && symbolSelect.value;
  if (!sym) return;
  barsLimitOverride = (days === Infinity) ? -1
    : Math.max(4000, Math.ceil(days * 80 * 1.2));

  const deps = screenDepsFor(sym), rt = beginScreenLoad(sym), seq0 = barRequestSeq;
  try {

    const p = loadBars(sym, observeView());   
    await trackChartLoad(p, sym, barRequestSeq);
  } finally {
    barsLimitOverride = 0;
  }
  const barsOk = barsCommitted(sym, seq0);
  deps.then((d) => rt.finish([...(barsOk ? [] : ['bars']), ...d.lost],
    barsOk ? d.reason : `${sym}'s bars failed to load from both sources`));
}

const el = (id) => document.getElementById(id);

const ET_FMT = new Intl.DateTimeFormat('en-US', {
  timeZone: 'America/New_York', year: 'numeric', month: '2-digit', day: '2-digit',
  hour: '2-digit', minute: '2-digit', hourCycle: 'h23',
});
const MON = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
function etParts(sec) {
  const o = {};
  for (const p of ET_FMT.formatToParts(new Date(sec * 1000))) o[p.type] = p.value;
  return o;
}

function fmtET(sec) {
  const p = etParts(sec);
  return `${p.year}-${p.month}-${p.day} ${p.hour}:${p.minute}`;
}
const etDay = (sec) => fmtET(sec).slice(0, 10);

function fmtETDate(sec) {
  const p = etParts(sec);
  return `${MON[Number(p.month) - 1]} ${Number(p.day)}, ${p.year}`;
}

function fmtCents(v) {
  if (v == null || !Number.isFinite(v)) return '—';
  return `${v < 0 ? '-' : '+'}$${Math.abs(v).toLocaleString('en-US',
    { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
}

const PHONE_MEDIA = '(max-width: 520px), (max-height: 500px) and (max-width: 1000px)';
const PHONE_MQ = window.matchMedia(PHONE_MEDIA);
const statusLine = el('statusLine');
const banner = el('banner');
const symbolSelect = el('symbolSelect');
let symbolProvenance = {};
let communityMode = false;
let communityDefaultFamily = null;
const strategySelect = el('strategySelect');
const chartContainer = el('chartContainer');
const chartLegend = el('chartLegend');
const rangeBar = el('rangeBar');
const comboBox = el('comboBox');
const statsBox = el('statsBox');
const backtestUnsupported = el('backtestUnsupported');
const backtestForm = el('backtestForm');
const backtestResult = el('backtestResult');
const btRunBtn = el('btRunBtn');
const testerPanel = el('testerPanel');
const testerHeader = el('testerHeader');
const testerSummaryLine = el('testerSummaryLine');
const testerBody = el('testerBody');
const testerEmpty = el('testerEmpty');
const testerContent = el('testerContent');
const testerSummaryRow = el('testerSummaryRow');
const equityContainer = el('equityContainer');
const tradeTableBody = el('tradeTableBody');

const BACKTEST_API = '/api/engine';
let backtestSymbols = []; 

let chart = null;
let candleSeries = null;

const PRICE_FORMAT = { type: 'custom', minMove: 0.01,
  formatter: (p) => (p < 0 ? '' : p.toFixed(2)) };
let volumeSeries = null;
let seriesMarkers = null;
let equityChart = null;
let equitySeries = null;
let currentTrades = []; 
let tradeSort = { key: 'tradeNo', dir: 1 };

function setStatus(msg) {
  statusLine.textContent = msg;
}

function barsStatusText() {
  const n = rawBars.length.toLocaleString();
  return interval === '5' || !lastBars.length ? `${n} bars loaded`
    : `${n} bars loaded (5m), ${lastBars.length.toLocaleString()} × ${tfLabelOf(interval)} drawn`;
}

function showBanner(msg) {
  banner.textContent = msg;
  banner.classList.add('show');
}

function clearBanner() {
  banner.classList.remove('show');
  banner.textContent = '';
}

function showEmpty(container, title, detail) {
  container.querySelectorAll('.empty-msg').forEach((n) => n.remove());
  const div = document.createElement('div');
  div.className = 'empty-msg';
  div.appendChild(document.createTextNode(title));
  if (detail) {
    const span = document.createElement('span');
    span.className = 'code';
    span.textContent = detail;
    div.appendChild(span);
  }
  container.appendChild(div);
}

function clearEmpty(container) {
  container.querySelectorAll('.empty-msg').forEach((n) => n.remove());
}

function setChartSkeleton(on) {
  const sk = document.getElementById('chartSkeleton');
  if (!sk) return;
  sk.hidden = !on;
  if (on) clearEmpty(chartContainer);
}

function setResultsSkeleton(on) {
  const sk = document.getElementById('testerSkeleton');
  if (sk) sk.hidden = !on;
}

async function fetchJson(url) {
  const res = await fetch(url);
  let body;
  try {
    body = await res.json();
  } catch (e) {
    throw new Error(`Bad JSON from ${url}: ${e}`);
  }
  if (!res.ok) {

    const err = new Error(body.error || `HTTP ${res.status} from ${url}`);
    err.isApiError = true;
    throw err;
  }
  return body;
}

function initCharts() {
  const dark = {
    layout: {
      background: { color: '#0f0f0f' },
      textColor: '#dbdbdb',

      attributionLogo: false,
    },
    grid: {
      vertLines: { color: '#1c1c1c' },
      horzLines: { color: '#1c1c1c' },
    },
    crosshair: { mode: LightweightCharts.CrosshairMode.Normal },

    rightPriceScale: { borderColor: '#2a2a2a', scaleMargins: { top: 0.08, bottom: 0.06 } },

    timeScale: { borderColor: '#2a2a2a', timeVisible: true, secondsVisible: false,
                 minBarSpacing: 0.02, fixLeftEdge: true, fixRightEdge: true },
  };

  window.__chart = chart = LightweightCharts.createChart(chartContainer, {
    ...dark,
    layout: { ...dark.layout, attributionLogo: true },
    width: chartContainer.clientWidth,
    height: chartContainer.clientHeight,
  });
  candleSeries = chart.addSeries(LightweightCharts.CandlestickSeries, {
    upColor: '#089981', downColor: '#f23645',
    borderUpColor: '#089981', borderDownColor: '#f23645',
    wickUpColor: '#089981', wickDownColor: '#f23645',
    priceFormat: PRICE_FORMAT,
  });
  candleSeries.__kind = 'Candlestick';

  volumeSeries = chart.addSeries(LightweightCharts.HistogramSeries, {
    priceFormat: { type: 'volume' },
    color: 'rgba(120,123,134,0.45)',
    priceScaleId: '',
    lastValueVisible: false,
    priceLineVisible: false,
  });
  volumeSeries.priceScale().applyOptions({
    scaleMargins: { top: 0.8, bottom: 0 },
  });

  volumeSeries.applyOptions({ lastValueVisible: true });
  deskFontSize = chart.options().layout.fontSize;   
  applyPhoneChartOptions();
  chart.timeScale().subscribeVisibleLogicalRangeChange(axisRelabel);

  chart.subscribeCrosshairMove((param) => {
    if (!lastBars.length) return;

    const b = param?.seriesData?.get(candleSeries) ? barAtTime(param.time) : null;
    const bar = b || lastDrawnBar() || lastBars[lastBars.length - 1];
    renderLegend(symbolSelect.value, bar, !!b);
    renderDataWindow(bar);
    if (compareSym) renderCompareLegend(b ? param.time : null);
  });

  if (window.PineSessions) {
    window.PineSessions.init(chart, chartContainer);
    const sb = document.getElementById('sessionBtn');
    if (sb) sb.addEventListener('click', () => window.PineSessions.toggle());
  }

  if (window.PineIndicators) {
    window.PineIndicators.init(chart, candleSeries);
    const ib = document.getElementById('indBar');
    if (ib) ib.addEventListener('click', (e) => {
      const b = e.target.closest('button');
      if (!b) return;
      if (b.dataset.pane) { window.PineIndicators.togglePane(b.dataset.pane); return; }
      if (b.dataset.ind) window.PineIndicators.toggle(b.dataset.ind);
    });
    const R = window.PineIndicators.replay;
    const on = (id, fn) => { const el2 = document.getElementById(id); if (el2) el2.addEventListener('click', fn); };
    on('replayBtn', () => R.toggle());
    on('replayPlay', () => R.playPause());
    on('replayFwd', () => R.step(1));
    on('replayBack', () => R.step(-1));
    on('replayExit', () => R.exit());
    const sp = document.getElementById('replaySpeed');
    if (sp) sp.addEventListener('change', () => R.setSpeed(Number(sp.value)));
  }

  if (window.PineDrawings) {
    window.PineDrawings.init(chart, candleSeries, chartContainer);
    const bar = document.getElementById('drawBar');
    if (bar) {
      bar.addEventListener('click', (e) => {
        const b = e.target.closest('button');
        if (!b) return;
        if (b.id === 'drawClear') { window.PineDrawings.clearAll(); return; }
        if (b.id === 'magnetBtn') { window.PineDrawings.toggleMagnet(); return; }
        if (b.id === 'undoBtn') { window.PineDrawings.undo(); return; }
        if (b.id === 'redoBtn') { window.PineDrawings.redo(); return; }
        if (b.id === 'hideBtn') { window.PineDrawings.toggleHide(); return; }
        const t = b.dataset.tool;
        if (!t) return;

        if (PHONE_MQ.matches) { setMobileSheet(false); document.body.classList.add('mdraw'); }
        window.PineDrawings.setTool(b.classList.contains('active') ? null : t);
      });
    }
  }

  window.addEventListener('resize', () => {
    chart.resize(chartContainer.clientWidth, chartContainer.clientHeight);
    if (equityChart) equityChart.resize(equityContainer.clientWidth, equityContainer.clientHeight);
  });
}

function ensureEquityChart() {
  if (equityChart) return;
  equityChart = LightweightCharts.createChart(equityContainer, {
    layout: { background: { color: '#0f0f0f' }, textColor: '#dbdbdb',
              attributionLogo: false },
    grid: { vertLines: { color: '#1c1c1c' }, horzLines: { color: '#1c1c1c' } },
    rightPriceScale: { borderColor: '#2a2a2a' },
    timeScale: { borderColor: '#2a2a2a', timeVisible: true, secondsVisible: false },
    width: equityContainer.clientWidth,
    height: equityContainer.clientHeight,
  });
  equitySeries = equityChart.addSeries(LightweightCharts.LineSeries, {
    color: '#2962ff', lineWidth: 2,
  });

}

let lastBars = [];
let historyComplete = false; 

function fmtPx(v) {
  return v == null ? '—' : v.toFixed(2);
}

const fmtQty = (q) => `${q.toLocaleString('en-US')} ${q === 1 ? 'share' : 'shares'}`;

function engineCapital(st) {
  const c = st && st.net_profit_pct ? st.net_profit / (st.net_profit_pct / 100) : null;
  return Number.isFinite(c) && c > 0 ? Math.round(c) : null;
}
function fmtFill(v) {
  if (v == null || !Number.isFinite(Number(v))) return '—';
  const x = Number(v);
  if (Math.abs(x * 100 - Math.round(x * 100)) < 1e-6) return x.toFixed(2);
  const s = x.toFixed(4).replace(/0+$/, '');
  return s.split('.')[1].length < 3 ? x.toFixed(3) : s;
}

function renderVerdict(symbol) {
  const box = document.getElementById('verdictBox');
  if (!box) return;
  box.textContent = '';

  const say = (cls, tag, text) => {
    const t = document.createElement('span');
    t.className = `v-tag ${cls}`;
    t.textContent = tag;
    box.appendChild(t);
    const n = document.createElement('span');
    n.className = 'v-note';
    n.textContent = text;
    box.appendChild(n);
  };

  if (symbolInfoState === 'loading') {
    say('v-watch', 'checking', 'looking up the recorded curated assessment...');
    return;
  }
  if (symbolInfoState === 'unavailable') {
    say('v-rejected', 'unavailable',
        'curated assessment could not be loaded - absence here means NOT KNOWN, '
        + 'not approved.');
    return;
  }

  const rec = symbolInfo[symbol];
  if (!rec) {
    say('v-control', 'none recorded',
        'no curated assessment exists for this symbol.');
    return;
  }
  if (rec.conflict) {
    say('v-rejected', 'conflicting rows',
        'the ledger holds two different curated rows for this symbol.');
    return;
  }
  if (!rec.status) {
    say('v-control', 'none recorded', 'a row exists but records no status.');
    return;
  }

  const cls = ['recommended', 'watch', 'rejected', 'control'].includes(rec.status)
    ? `v-${rec.status}` : 'v-watch';
  const tag = document.createElement('span');
  tag.className = `v-tag ${cls}`;
  tag.textContent = rec.status;
  box.appendChild(tag);

  const note = document.createElement('span');
  note.className = 'v-note';
  const bits = [];

  if (rec.pf != null && rec.trades != null) {
    bits.push(`recorded assessment: PF ${rec.pf.toFixed(3)} on ${rec.trades} trades`);
  }
  const cfg = [rec.exit_mode, rec.direction].filter(Boolean).join(' / ');
  if (cfg) bits.push(cfg);
  bits.push(rec.updated ? `recorded ${rec.updated.slice(0, 10)}`
                        : 'no date recorded');
  if (rec.note) bits.push(rec.note);
  note.textContent = bits.join(' · ');
  box.appendChild(note);

  const warn = document.createElement('div');
  warn.className = 'v-note';
  warn.textContent = 'This assessment was recorded for the configuration above. '
    + 'It is not directly comparable with the best-saved figure below, which may '
    + 'come from a different configuration or window.';
  box.appendChild(warn);
}

function atCursor(bar) {
  const c = replayCut();
  return bar && c != null && bar.time > c ? lastDrawnBar() : bar;
}

function renderLegend(symbol, bar, hover = false) {
  if (!chartLegend) return;
  bar = atCursor(bar);
  chartLegend.innerHTML = '';

  const phone = PHONE_MQ.matches;

  const head = document.createElement('div');

  const venue = exchangeOf[symbol] || null;

  const parts = [['sym', symbol], ['tf', tfLabelOf(interval)]];
  if (venue && !phone) parts.push(['venue', venue]);
  chartLegend.title = (phone && venue) ? `${symbol} · ${venue}` : '';
  for (const [cls, text] of parts) {
    if (head.childNodes.length) {
      const sep = document.createElement('span');
      sep.className = 'sep'; sep.textContent = '·';
      head.appendChild(sep);
    }
    const sp = document.createElement('span');
    sp.className = cls; sp.textContent = text;
    head.appendChild(sp);
  }
  chartLegend.appendChild(head);
  renderHeaderPrice();
  if (!bar) return;

  if (phone && !hover) return;

  const chg = bar.close - bar.open;
  const pct = bar.open ? (100 * chg / bar.open) : 0;
  const dir = chg >= 0 ? 'up' : 'down';
  const ohlc = document.createElement('div');
  ohlc.className = 'ohlc';

  for (const [k, v, minor] of [['O', bar.open, true], ['H', bar.high, true],
                               ['L', bar.low, true], ['C', bar.close, false]]) {
    const item = document.createElement('span');
    const lab = document.createElement('i');
    lab.textContent = k;
    const val = document.createElement('b');
    val.className = `${dir}${minor ? ' minor' : ''}`;
    val.textContent = fmtPx(v);
    item.appendChild(lab); item.appendChild(val);
    ohlc.appendChild(item);
  }
  const d = document.createElement('span');
  d.className = `chg ${dir}`;

  const sign = chg >= 0 ? '+' : '−';
  d.textContent = `${sign}${Math.abs(chg).toFixed(2)} (${sign}${Math.abs(pct).toFixed(2)}%)`;
  ohlc.appendChild(d);
  chartLegend.appendChild(ohlc);
}

function renderHeaderPrice() {
  const header = document.querySelector('#app > header');
  if (!header) return;
  let chip = document.getElementById('hdrPrice');
  if (!chip) {
    chip = document.createElement('div');
    chip.id = 'hdrPrice';
    chip.style.cssText = 'display:none; flex-direction:column; align-items:flex-end; '
      + 'justify-content:center; order:-10; flex:0 0 auto; line-height:1.15; '
      + 'padding:0 2px; font-variant-numeric:tabular-nums; white-space:nowrap';
    const px = document.createElement('span');
    px.id = 'hdrPx';
    px.style.cssText = 'font-size:14px; font-weight:600';
    const sub = document.createElement('span');
    sub.style.cssText = 'display:flex; gap:5px; align-items:center; font-size:11px';
    const chg = document.createElement('span');
    chg.id = 'hdrChg';
    const stale = document.createElement('span');
    stale.id = 'hdrStale';
    stale.style.cssText = 'font-size:11px; font-weight:600; letter-spacing:.02em; '
      + 'padding:0 4px; border-radius:3px; border:1px solid #5a4c1c; '
      + 'background:#3a3116; color:#e3c04a';
    sub.appendChild(chg); sub.appendChild(stale);
    chip.appendChild(px); chip.appendChild(sub);

    chip.addEventListener('click', () => {
      const old = document.getElementById('hdrDetail');
      if (old) { old.remove(); return; }
      if (!chip.title) return;
      const d = document.createElement('div');
      d.id = 'hdrDetail';
      d.textContent = chip.title;
      d.style.cssText = 'position:fixed; top:52px; left:0; right:0; z-index:44; '
        + 'background:#3a3116; color:#e3c04a; border-bottom:1px solid #5a4c1c; '
        + 'padding:8px 12px; font-size:12px; line-height:1.4';
      d.addEventListener('click', () => d.remove());
      document.body.appendChild(d);
      setTimeout(() => d.remove(), 6000);
    });
    const box = document.getElementById('symbolBox');
    if (box && box.parentNode === header) box.after(chip); else header.appendChild(chip);
  }

  const q = currentQuote();
  chip.style.display = (PHONE_MQ.matches && q) ? 'flex' : 'none';
  if (!q) return;
  const color = (q.pct == null || q.pct >= 0) ? 'var(--green)' : 'var(--red)';
  const px = document.getElementById('hdrPx');
  px.textContent = fmtPx(q.last);
  px.style.color = color;
  const c = document.getElementById('hdrChg');
  c.textContent = fmtPct(q.pct);
  c.style.color = color;
}

const quoteCache = new Map();
let quoteMemo = { bars: null, q: null };
function quoteOf(bars) {
  if (!bars || !bars.length) return null;
  const last = bars[bars.length - 1];
  const day = etDay(last.time);
  let prev = null;
  for (let i = bars.length - 2; i >= 0; i--) {
    if (etDay(bars[i].time) !== day) { prev = bars[i].close; break; }
  }
  return { last: last.close, pct: prev ? 100 * (last.close - prev) / prev : null };
}
function currentQuote() {
  const bars = rawBars.length ? rawBars : lastBars;

  const cut = replayRawEnd();
  if (quoteMemo.bars !== bars || quoteMemo.cut !== cut) {
    quoteMemo = { bars, cut, q: quoteOf(cut == null ? bars : bars.filter((b) => b.time <= cut)) };
  }
  return quoteMemo.q;
}
const fmtPct = (p) => (p == null || !Number.isFinite(p) ? '—'
  : `${p >= 0 ? '+' : '−'}${Math.abs(p).toFixed(2)}%`);

function setHeaderStale(text, stale, title) {
  const b = document.getElementById('hdrStale');
  if (!b) return;
  b.textContent = text;
  b.style.background = stale ? '#3a3116' : 'transparent';
  b.style.borderColor = stale ? '#5a4c1c' : '#363a45';
  b.style.color = stale ? '#e3c04a' : '#868993';
  b.parentNode.parentNode.title = title;
}

function maxDrawableBars() {
  if (!chart) return Infinity;
  const ts = chart.timeScale();
  const w = ts.width() || 0;
  const min = (ts.options && ts.options().minBarSpacing) || 0;
  if (!w || !min) return Infinity;
  return Math.floor(w / min);
}

const INTERVAL_MINUTES = { '5': 5, '15': 15, '30': 30, '60': 60, '1D': 390 };
const INTERVAL_ORDER = ['5', '15', '30', '60', '1D'];

function finestIntervalThatFits(days) {
  if (!chart || lastBars.length < 2) return null;
  const cap = maxDrawableBars();
  if (!isFinite(cap) || cap <= 0) return null;
  const curMin = INTERVAL_MINUTES[String(interval)];
  const span = loadedSpanDays();
  if (!curMin || !span) return null;
  const want = (days === 'all' || !isFinite(days)) ? span : Math.min(days, span);
  if (!(want > 0)) return null;
  const minutesPerDay = (lastBars.length / span) * curMin;
  if (!isFinite(minutesPerDay) || minutesPerDay <= 0) return null;
  for (const iv of INTERVAL_ORDER) {
    if (want * (minutesPerDay / INTERVAL_MINUTES[iv]) <= cap) return iv;
  }
  return INTERVAL_ORDER[INTERVAL_ORDER.length - 1];
}

function reportRangeTruncation(days) {

  const strip = document.getElementById('truthStrip')
             || document.getElementById('rangeBar');
  if (!strip) return;
  let note = document.getElementById('rangeTruth');
  if (!note) {
    note = document.createElement('span');
    note.id = 'rangeTruth';
    strip.appendChild(note);
  }
  const cap = maxDrawableBars();
  if (!lastBars.length) { note.textContent = ''; note.title = ''; return; }

  const src = srcBars();
  const first = src[0].time;
  const last = src[src.length - 1].time;
  const loadedDays = (last - first) / 86400;
  const asked = rangeNeedsDays(days);

  const cov = visibleCoverage();
  if (!cov) { note.textContent = ''; return; }
  const drawnDays = (cov.to - cov.from) / 86400;

  const d = (n) => { const k = Math.round(n); return k + (k === 1 ? ' day' : ' days'); };
  const short = (asked !== Infinity && drawnDays < asked * 0.9);
  const capped = (isFinite(cap) && lastBars.length > cap);
  const missing = loadedDays - drawnDays;

  const capShort = (asked !== Infinity && loadedDays < asked * 0.95);

  const btn = rangeBar && rangeBar.querySelector('button.active');
  const label = btn ? btn.textContent.trim() : '';
  const span = `${fmtETDate(cov.from)} - ${fmtETDate(cov.to)}`;

  const history = historyComplete
    ? `History available: ${d(loadedDays)}, from ${fmtETDate(first)}.`
    : `Loaded so far: ${d(loadedDays)}, from ${fmtETDate(first)}.`;
  if (historyComplete && !short && !capped && missing < 1 && !capShort) {
    note.textContent = `Showing all ${d(loadedDays)} of history available`
      + (span ? `: ${span}` : '') + '.' + intervalNote(label);
    note.title = note.textContent + ' Every bar loaded for this symbol is on the chart.';
    note.removeAttribute('data-warn');
    return;
  }

  let shown = `Showing ${d(drawnDays)}` + (span ? `: ${span}` : '') + '.';
  if (Math.round(drawnDays) < 1) {
    const a = fmtETDate(cov.from), z = fmtETDate(cov.to);
    const h = Math.max(1, Math.round(drawnDays * 24));
    shown = a === z ? `Showing part of ${a}.` : `Showing ${h} ${h === 1 ? 'hour' : 'hours'}: ${span}.`;
  }

  if (sessionRange(days)) {
    const s = cov.sessions;
    shown = `Showing ${s} trading ${s === 1 ? 'day' : 'days'}` + (span ? `: ${span}` : '') + '.';
  }
  note.textContent = (capShort && historyComplete
      ? `${label || 'This range'} is ${d(asked)}, but only ${d(loadedDays)} of history exist. `
        + `${shown} ${history}`
      : `${shown} ${history}`)
    + intervalNote(label);
  note.setAttribute('data-warn', '1');
  const yr = (n) => (n >= 365 ? ' (' + (n / 365).toFixed(1) + ' years)' : '');
  note.title = note.textContent + ' The range covers ' + Math.round(asked === Infinity ? loadedDays : asked)
    + ' days' + yr(asked === Infinity ? loadedDays : asked) + '; '
    + Math.round(loadedDays) + ' days' + yr(loadedDays) + ' are loaded; '
    + Math.round(drawnDays) + ' days are drawn. '
    + 'This chart can draw about ' + (isFinite(cap) ? cap.toLocaleString() : 'many')
    + ' bars at once at its minimum bar width, so a longer range than that is '
    + 'loaded but not drawn. ' + Math.round(missing) + ' day(s) of loaded '
    + 'history are outside the drawn window. Pick a longer interval to see '
    + 'more of it in one view.';
}

const IV_WORDS = { '5': '5-minute', '15': '15-minute', '30': '30-minute', '60': '1-hour', '1D': 'daily' };
let autoInterval = null;        
let settingAutoInterval = false; 
function intervalNote(label) {

  if (!label || !autoInterval || String(interval) !== autoInterval) return '';
  return ` ${label} uses ${IV_WORDS[autoInterval] || autoInterval} bars to fit.`;
}

let viewMovedByUser = false;
if (chartContainer) {
  const mark = () => { viewMovedByUser = true; };
  chartContainer.addEventListener('touchmove', mark, { passive: true });
  chartContainer.addEventListener('wheel', mark, { passive: true });
  chartContainer.addEventListener('pointermove', (e) => { if (e.buttons) mark(); });
}

const sessionRange = (days) => days === 1 || days === 5 || days === '1' || days === '5';
const sessionDay = (t) => (interval === '1D' ? new Date(t * 1000).toISOString().slice(0, 10) : etDay(t));

function sessionStartIndex(n, bars = lastBars, dayOf = sessionDay) {
  let seen = 0, cur = null, i = bars.length - 1;
  for (; i >= 0; i--) {
    const d = dayOf(bars[i].time);
    if (d !== cur) { cur = d; if (++seen > n) break; }
  }
  return i + 1;
}

let rangeWant = null;   
const defaultWant = () => (((typeof window !== 'undefined' && window.innerWidth) || 1920) >= 900 ? 'all' : 'recent');
const currentWant = () => (rangeWant == null ? defaultWant() : rangeWant);
const wantOf = (d) => (d === 'all' || d === 'ytd' || d === 'recent' || d == null ? d : Number(d));
function setRangeWant(w) {
  rangeWant = w;
  const s = String(currentWant());
  if (rangeBar) rangeBar.querySelectorAll('button').forEach((b) => b.classList.toggle('active', b.dataset.days === s));
}

const srcBars = () => (rawBars.length ? rawBars : lastBars);
function firstAtOrAfter(arr, t) {
  let lo = 0, hi = arr.length;
  while (lo < hi) { const m = (lo + hi) >> 1; if (arr[m].time < t) lo = m + 1; else hi = m; }
  return lo;
}
function replayRawEnd() {
  const cut = replayCut();
  if (cut == null) return null;
  const src = srcBars();
  const i = firstAtOrAfter(lastBars, cut + 1);
  const limit = i < lastBars.length ? lastBars[i].time : Infinity;
  const j = firstAtOrAfter(src, limit) - 1;
  return j >= 0 ? src[j].time : null;
}
function revealedSrc() {
  const src = srcBars();
  const end = replayRawEnd();
  return end == null ? src : src.slice(0, firstAtOrAfter(src, end + 1));
}

const itemStart = (b) => (b.fromTime != null ? b.fromTime + 1 : b.time);
const itemEnd = (items, i) => (items[i].toTime != null ? items[i].toTime + 1
  : (i + 1 < items.length ? items[i + 1].time : Infinity));
function lowerBound(n, pred) {
  let lo = 0, hi = n;
  while (lo < hi) { const m = (lo + hi) >> 1; if (pred(m)) hi = m; else lo = m + 1; }
  return lo;
}

function drawnSpanFor(from, toEx) {
  const items = cutToReplay(shownBars);
  if (!items.length) return null;
  const i0 = lowerBound(items.length, (i) => itemEnd(items, i) > from);
  const i1 = lowerBound(items.length, (i) => itemStart(items[i]) >= toEx) - 1;
  return i0 <= i1 ? { i0, i1 } : null;
}

function visibleCoverage() {
  let lr = null;
  try { lr = chart && chart.timeScale().getVisibleLogicalRange(); } catch (e) { lr = null; }
  const items = cutToReplay(shownBars);
  if (!lr || !items.length) return null;
  const i0 = Math.max(0, Math.ceil(lr.from - 1e-6)), i1 = Math.min(items.length - 1, Math.floor(lr.to + 1e-6));
  if (i1 < i0) return null;
  const src = revealedSrc();
  const a = firstAtOrAfter(src, itemStart(items[i0]));
  const b = Math.min(src.length, firstAtOrAfter(src, itemEnd(items, i1))) - 1;
  if (b < a) return null;

  let sessions = 1;
  for (let k = a + 1; k <= b; k++) if (src[k].time - src[k - 1].time > 3 * 3600) sessions++;
  return { from: src[a].time, to: src[b].time, sessions };
}
let rangeApplySeq = 0;   
let rangePickSeq = 0;    

function applyRange(days) {
  viewMovedByUser = false;
  rangeApplySeq++;
  if (!lastBars.length) return;
  if (days === 'all') {
    chart.timeScale().fitContent();
  } else if (days === 'recent') {

    const ts = chart.timeScale();
    const n = lastBars.length;
    const w = ts.width() || Math.max(chartContainer.clientWidth - 64, 200);

    const count = Math.max(40, Math.round(w / 3));
    ts.setVisibleLogicalRange({ from: Math.max(0, n - count), to: n + 2 });

  } else {

    const w = testerWindowFor(days);
    const span = w && drawnSpanFor(w.from, w.toExclusive);
    if (span) {
      const { i0, i1 } = span;
      chart.timeScale().setVisibleLogicalRange(i1 - i0 < 1 ? { from: i0 - 0.5, to: i1 + 0.5 } : { from: i0, to: i1 });
    }
  }
  if (days === 'all' || days === 'recent') padRangeOnPhone(false);

  requestAnimationFrame(() => requestAnimationFrame(
    () => reportRangeTruncation(days)));
}

function padRangeOnPhone(dated = false) {
  if (!PHONE_MQ.matches) return;

  const seq = rangeApplySeq;
  requestAnimationFrame(() => {
    if (seq !== rangeApplySeq) return;
    const ts = chart.timeScale();
    const lr = ts.getVisibleLogicalRange();
    if (!lr) return;

    const px = Math.max(ts.width() - 40, 1) / Math.max(lr.to - lr.from, 1);

    const left = (!dated || lr.from <= 0.5) ? 28 / px : 0;
    ts.setVisibleLogicalRange({ from: lr.from - left, to: lr.to + 12 / px });
  });
}

let deskFontSize = 12;
let phoneOptsOn = false;
function applyPhoneChartOptions() {
  if (!chart) return;
  const phone = PHONE_MQ.matches;
  volumeSeries.applyOptions({ lastValueVisible: !phone });
  chart.priceScale('right').applyOptions({ minimumWidth: phone ? 64 : 0,

    scaleMargins: phone ? { top: 0.12, bottom: 0.2 } : { top: 0.08, bottom: 0.06 } });
  overlayTopMargin = null;   
  queueOverlayLayout();

  if (phone) {
    chart.applyOptions({
      layout: { fontSize: 11 },
      localization: { timeFormatter: phoneTimeFormatter },

      timeScale: { tickMarkFormatter: phoneTickMark, tickMarkMaxCharacterLength: 7.5 },
    });
  } else {

    if (phoneOptsOn) delete chart.options().timeScale.tickMarkMaxCharacterLength;
    chart.applyOptions({ ...(phoneOptsOn ? { layout: { fontSize: deskFontSize } } : {}),
      localization: { timeFormatter: deskTimeFormatter },
      timeScale: { tickMarkFormatter: deskTickMark } });
  }
  phoneOptsOn = phone;
  publishAxisInset();
}

function phoneTickMark(time, type) {
  if (!PHONE_MQ.matches || typeof time !== 'number') return null;

  const p = interval === '1D' ? (() => {
    const d = new Date(time * 1000);
    return { year: String(d.getUTCFullYear()), month: String(d.getUTCMonth() + 1),
             day: String(d.getUTCDate()), hour: '00', minute: '00' };
  })() : etParts(time);
  const mon = MON[Number(p.month) - 1];
  const label = (type === 0 || type === 1) ? `${mon} ${p.year}`
    : type === 2 ? `${mon} ${Number(p.day)}`
    : `${Number(p.month)}/${Number(p.day)} ${p.hour}:${p.minute}`;
  try {
    const ts = chart.timeScale();
    const x = ts.timeToCoordinate(time);
    const half = label.length * 3.3;          
    if (x != null && (x - half < 1 || x + half > ts.width() - 1)) return '';
  } catch (e) {  }
  return label;
}

function fmtBarTime(t) {
  if (typeof t !== 'number') return String(t);
  return interval === '1D' ? new Date(t * 1000).toISOString().slice(0, 10) : `${fmtET(t)} ET`;
}
const phoneTimeFormatter = (t) => fmtBarTime(t);

function deskTickMark(time, type) {
  if (PHONE_MQ.matches || typeof time !== 'number' || interval === '1D') return null;
  const p = etParts(time);
  return type === 0 ? p.year : type === 1 ? MON[Number(p.month) - 1]
    : type === 2 ? String(Number(p.day)) : `${p.hour}:${p.minute}`;
}
function deskTimeFormatter(t) { return fmtBarTime(t); }
let relabelQueued = false;
function axisRelabel() {
  if (relabelQueued || !PHONE_MQ.matches || !chart) return;
  relabelQueued = true;
  requestAnimationFrame(() => {
    relabelQueued = false;

    chart.applyOptions({ localization: { timeFormatter: phoneTimeFormatter } });
  });
}

function publishAxisInset() {
  if (!chart) return;
  if (!PHONE_MQ.matches) {
    chartContainer.style.removeProperty('--axis-inset');
    chartContainer.style.removeProperty('--time-axis-h');
    return;
  }
  requestAnimationFrame(() => {
    try {
      chartContainer.style.setProperty('--axis-inset', chart.priceScale('right').width() + 'px');
      chartContainer.style.setProperty('--time-axis-h', chart.timeScale().height() + 'px');
    } catch {  }
  });
}

let overlayTopMargin = null;
function layoutChartOverlays() {
  if (!chart || !chartContainer) return;
  const cc = chartContainer.getBoundingClientRect();
  if (!cc.width || !cc.height) return;
  const phone = PHONE_MQ.matches;
  const ind = el('indLegend');
  const box = el('stratBox');
  let axisW = 64;
  try { axisW = chart.priceScale('right').width() || 64; } catch {  }
  const lg = chartLegend ? chartLegend.getBoundingClientRect() : { width: 0, height: 0 };

  const lgBottom = !phone && lg.height ? lg.bottom - cc.top : 0;
  const lgRight = lg.width ? lg.right - cc.left : 0;
  let paneH = cc.height;
  try { paneH = chart.panes()[0].getHeight() || paneH; } catch {  }
  const showsBox = box && !box.hidden && getComputedStyle(box).display !== 'none';
  const place = () => {
    let sb = null;
    let indTop = Math.max(lgBottom, 8) + 4;
    if (showsBox) {
      box.style.right = (axisW + 12) + 'px';
      const fits = lgRight + 12 <= cc.width - axisW - 12 - box.offsetWidth;
      box.style.top = (fits ? 8 : Math.round(lgBottom + 4)) + 'px';
      const r = box.getBoundingClientRect();
      sb = { left: r.left - cc.left, bottom: r.bottom - cc.top };

      if (fits && sb.bottom - lgBottom <= 10) indTop = sb.bottom + 4;
    }
    let indBottom = 0;
    if (ind) {
      if (!phone) ind.style.top = Math.round(indTop) + 'px';
      const shares = sb && sb.bottom > ind.offsetTop;
      ind.style.right = Math.round(shares ? cc.width - sb.left + 8 : axisW + 12) + 'px';
      if (ind.childElementCount) indBottom = ind.getBoundingClientRect().bottom - cc.top;
    }
    return Math.max(lgBottom, indBottom, sb ? sb.bottom : 0);
  };

  let userOpened = false;
  try { userOpened = sessionStorage.getItem(STRATBOX_KEY) === '1'; } catch {  }
  if (showsBox && box.dataset.autoFold) { setStratBoxOpen(box, true); delete box.dataset.autoFold; }
  let band = place();
  if (showsBox && !userOpened && !box.classList.contains('collapsed') && (band + 24) / paneH > 0.45) {
    setStratBoxOpen(box, false);
    box.dataset.autoFold = '1';
    band = place();
  }
  const base = phone ? 0.12 : 0.08;
  const top = band ? Math.min(0.45, Math.max(base, (band + 24) / paneH)) : base;

  if (overlayTopMargin != null && top <= overlayTopMargin + 0.004 && top > overlayTopMargin - 0.03) return;
  overlayTopMargin = top;
  const sm = chart.priceScale('right').options().scaleMargins || {};
  chart.priceScale('right').applyOptions({ scaleMargins: { top, bottom: sm.bottom ?? (phone ? 0.2 : 0.06) } });
}
let overlayLayoutQueued = false;
function queueOverlayLayout() {
  if (overlayLayoutQueued) return;
  overlayLayoutQueued = true;
  requestAnimationFrame(() => { overlayLayoutQueued = false; layoutChartOverlays(); });

  setTimeout(layoutChartOverlays, 250);
}
window.__layoutChartOverlays = layoutChartOverlays;   
if (window.ResizeObserver) {
  const ro = new ResizeObserver(queueOverlayLayout);

  const mo = new MutationObserver(queueOverlayLayout);
  for (const id of ['chartContainer', 'chartLegend', 'indLegend', 'stratBox']) {
    const n = el(id);
    if (n) ro.observe(n);
    if (n && id !== 'chartContainer' && id !== 'chartLegend') mo.observe(n, { childList: true, attributes: true, attributeFilter: ['hidden'] });
  }
}

function fitDefaultRange() {
  setRangeWant(null);
  applyRange(currentWant());
  publishAxisInset();   
}

let rangeSymbol = null;
function reapplyRange() {
  setRangeWant(rangeWant);
  applyRange(currentWant());
  publishAxisInset();
}

let ownerInterval = null;
function restoreOwnerInterval() {
  if (!autoInterval || String(interval) !== autoInterval) { autoInterval = null; ownerInterval = null; return; }
  interval = ownerInterval || '5';
  const sel = el('intervalSelect');
  if (sel) sel.value = interval;
  if (typeof syncPickers === 'function') syncPickers();
  autoInterval = null; ownerInterval = null;
}

function rangeNeedsDays(d) {
  if (d === 'all') return Infinity;
  if (d === 'ytd') {
    const last = lastBars.length ? lastBars[lastBars.length - 1].time : null;
    if (!last) return 0;
    const dt = new Date(last * 1000);
    return (last - Date.UTC(dt.getUTCFullYear(), 0, 1) / 1000) / 86400;
  }
  return Number(d) || 0;
}

function loadedSpanDays() {
  if (lastBars.length < 2) return 0;
  return (lastBars[lastBars.length - 1].time - lastBars[0].time) / 86400;
}

if (rangeBar) {
  rangeBar.addEventListener('click', async (e) => {
    const btn = e.target.closest('button');
    if (!btn) return;
    tradeViewSeq++;   
    lastRangePick = btn;
    const d = btn.dataset.days;
    const want = wantOf(d);
    rangeSymbol = symbolSelect.value;
    setRangeWant(want);
    const pick = ++rangePickSeq;

    const need = rangeNeedsDays(want);
    let reloadSeq = barRequestSeq;
    if (need > loadedSpanDays() * 1.05 && typeof reloadBarsForRange === 'function') {
      reloadSeq = barRequestSeq + 1;   
      const prev = btn.textContent;
      btn.disabled = true;
      btn.textContent = '...';
      try {
        await reloadBarsForRange(need);
      } catch (err) {

        if (typeof setStatus === 'function') {
          setStatus('Could not load enough history for ' + prev + '.');
        }
      } finally {
        btn.disabled = false;
        btn.textContent = prev;
      }

      if (pick !== rangePickSeq || rangeWant !== want || symbolSelect.value !== rangeSymbol
          || barRequestSeq !== reloadSeq) return;
    }

    const target = finestIntervalThatFits(want === 'all' ? 'all' : need);
    const cur = String(interval);
    const rank = (iv) => INTERVAL_ORDER.indexOf(iv);
    let setIv = null;
    if (target && rank(target) > rank(cur)) setIv = target;           

    else if (target && cur === '1D' && want === 1 && rank(target) < rank(cur)) setIv = target;
    else if (target && autoInterval && cur === autoInterval) {

      const own = ownerInterval || '5';
      const back = rank(target) > rank(own) ? target : own;
      if (back !== cur) setIv = back;
    }
    if (setIv) {
      const sel = el('intervalSelect');
      if (sel && sel.value !== setIv) {
        if (!autoInterval) ownerInterval = cur;
        settingAutoInterval = true;
        try {
          sel.value = setIv;
          sel.dispatchEvent(new Event('change', { bubbles: true }));
        } finally { settingAutoInterval = false; }
        autoInterval = setIv === (ownerInterval || '5') ? null : setIv;
        if (!autoInterval) ownerInterval = null;
      }
    }
    leaveTradeFraming();
    setRangeWant(want);
    applyRange(want);

    requestAnimationFrame(() => requestAnimationFrame(() => requestAnimationFrame(() => {
      if (pick === rangePickSeq) renderTesterForWindow();
    })));

  });
}

function fmtAge(seconds) {
  if (seconds < 3600) return `${Math.round(seconds / 60)}m`;
  if (seconds < 86400) return `${Math.round(seconds / 3600)}h`;
  return `${Math.floor(seconds / 86400)}d`;
}

function tickSessionInfo() {
  const el2 = document.getElementById('sessionInfo');
  if (!el2) return;
  const now = new Date();
  const clock = now.toISOString().slice(11, 19);

  const lastBar = lastBars.length ? lastBars[lastBars.length - 1] : null;
  const last = lastBar ? lastBar.time : null;
  if (last == null) {
    const full = `NO BARS DRAWN · clock ${clock} UTC`;
    el2.textContent = PHONE_MQ.matches ? 'NO BARS' : full;
    el2.style.color = '';
    el2.title = `${full}. Nothing is plotted, so there is no as-of to state.`;
    setHeaderStale('no bars', false, el2.title);
    return;
  }

  const srcLast = rawBars.length ? rawBars[rawBars.length - 1].time : last;
  const asOf = new Date(srcLast * 1000).toISOString().slice(0, 16).replace('T', ' ');
  const ageSec = Math.max(0, Math.floor(now.getTime() / 1000 - srcLast));
  const stale = ageSec > 86400;

  const drawn = replayCut() != null ? lastDrawnBar() : null;
  const source = symbolProvenance[symbolSelect.value];
  const sourceLabel = source?.synthetic ? 'SYNTHETIC DEMO · invented prices'
    : source?.source === 'user-csv' ? 'USER CSV · adjustment status unverified' : 'DATA';
  const full = `${sourceLabel} AS OF ${asOf} UTC · ${fmtAge(ageSec)} old`
             + (drawn ? ` · REPLAY AT ${fmtBarTime(drawn.time)} · CHART ${drawn.close.toFixed(2)}`
                      : ` · CHART LAST ${lastBar.close.toFixed(2)}`)
             + ' · RTH'
             + ` · clock ${clock} UTC`;

  el2.textContent = PHONE_MQ.matches ? (source?.synthetic ? 'SYNTHETIC DEMO' : `● ${fmtAge(ageSec)} old`) : full;
  el2.style.color = stale ? '#e3c04a' : '';
  const why = stale
    ? `The newest bar on this chart closed ${fmtAge(ageSec)} ago. Nothing on this `
      + 'screen is live - the clock at the end is this browser’s, not the data’s.'
    : 'As-of is the close time of the newest bar drawn, not the wall clock.';
  el2.title = PHONE_MQ.matches ? `${full}. ${why}` : why;
  setHeaderStale(`${fmtAge(ageSec)} old`, stale, `${full}. ${why}`);
}
setInterval(tickSessionInfo, 1000);
tickSessionInfo();

PHONE_MQ.addEventListener('change', () => {
  renderLegend(symbolSelect.value, lastBars.length ? lastBars[lastBars.length - 1] : null);
  tickSessionInfo();
});

let rawBars = [];              
let savedRunView = null;       

let barProvenance = { symbol: null, source: null, requestId: 0 };

let screenGen = 0, screenDeps = null;
let screenState = { gen: 0, sym: null, state: 'loading', lost: [], reason: null };
function beginScreenLoad(sym) {
  const gen = ++screenGen, prev = screenState;
  screenState = { gen, sym, state: 'loading', lost: [], reason: null };
  return {
    gen, sym, prev,   
    finish(lost, reason, nav) {
      if (gen !== screenGen || (nav && !nav.current())) return false;   
      const s = this.sym;
      screenState = { gen, sym: s, state: lost.length ? 'failed' : 'ready', lost,
        reason: lost.length ? (reason || `${s}: ${lost.join(', ')} failed to load`) : null };
      return true;
    },
  };
}

function releaseScreen(nav, changed) {
  const rt = nav && nav.rt;
  if (!rt || rt.gen !== screenGen || screenState.state !== 'loading') return;
  const p = rt.prev;
  if (!changed && p.state !== 'loading') { rt.sym = p.sym; rt.finish(p.lost, p.reason); return; }
  rt.finish(['bars', 'markers', 'stats'], `${symbolSelect.value} did not finish loading - another action `
    + 'interrupted it. Reload to try again');
}

let screenCommitted = null;
const committedDeps = (sym) => (screenCommitted && screenCommitted.sym === sym ? screenCommitted
  : { sym, lost: ['markers', 'stats'], reason: `${sym}'s trade log and saved results were never loaded` });
function screenDepsFor(sym) {
  const st = screenState;
  if (st.sym === sym && st.state !== 'loading') {
    return Promise.resolve({ lost: st.lost.filter((x) => x !== 'bars'), reason: st.reason });
  }
  if (screenDeps && screenDeps.sym === sym) return screenDeps.promise;
  return Promise.resolve(committedDeps(sym));
}
const barsCommitted = (sym, seq0) => barProvenance.symbol === sym && barProvenance.requestId > seq0;

const runLost = (sym, d, tk) => [...new Set([...(barProvenance.symbol === sym ? [] : ['bars']),
  ...(tk.done ? d.lost.filter((x) => x !== 'markers') : d.lost),
  ...((tk.began || tk.threw) && !tk.done ? ['markers'] : [])])];
const runReason = (sym, d, tk) => ((tk.began || tk.threw) && !tk.done
  ? `${sym}'s run result was only partly drawn${tk.threw ? `: ${tk.threw.message}` : ''}` : d.reason);
window.__screenState = () => JSON.parse(JSON.stringify(screenState));

let barRequestSeq = 0;

window.__loadOutcomes = [];
function recordLoadOutcome(requestId, symbol, outcome, source) {
  window.__loadOutcomes.push({ requestId, symbol, outcome, source: source || null });
  if (window.__loadOutcomes.length > 50) window.__loadOutcomes.shift();
}
let interval = '5';            

function tfLabelOf(iv) { return iv === '1D' ? '1D' : String(iv) === '60' ? '1h' : `${iv}m`; }
let chartStyle = 'candles';

let exchangeOf = {};

let symbolInfo = {};

let symbolInfoState = 'loading';
let renkoView = [];          
let markersOffChart = 0;    
let renkoDropped = 0;        
let renkoPending = 0;        
let drawingsParked = false;  
let userHidPreference = false; 

function resample(bars, iv) {
  if (iv === '5') return bars;
  const bucketOf = iv === '1D'
    ? (t) => { const d = new Date(t * 1000); return Date.UTC(d.getUTCFullYear(), d.getUTCMonth(), d.getUTCDate()) / 1000; }
    : (t) => Math.floor(t / (Number(iv) * 60)) * (Number(iv) * 60);
  const out = [];
  let cur = null, key = null;
  for (const b of bars) {
    const k = bucketOf(b.time);
    if (k !== key) {
      if (cur) out.push(cur);
      key = k;
      cur = { time: k, open: b.open, high: b.high, low: b.low, close: b.close, volume: b.volume || 0 };
    } else {
      cur.high = Math.max(cur.high, b.high);
      cur.low = Math.min(cur.low, b.low);
      cur.close = b.close;
      cur.volume += b.volume || 0;
    }
  }
  if (cur) out.push(cur);
  return out;
}

function heikinAshi(bars) {
  const out = [];
  let prev = null;
  for (const b of bars) {
    const close = (b.open + b.high + b.low + b.close) / 4;
    const open = prev ? (prev.open + prev.close) / 2 : (b.open + b.close) / 2;
    const bar = { time: b.time, open, close, volume: b.volume,
                  high: Math.max(b.high, open, close), low: Math.min(b.low, open, close) };
    out.push(bar); prev = bar;
  }
  return out;
}

function atrOf(bars, n) {
  if (bars.length < 2) return 0;
  const start = Math.max(1, bars.length - n);
  let sum = 0, count = 0;
  for (let i = start; i < bars.length; i++) {
    sum += Math.max(bars[i].high - bars[i].low,
                    Math.abs(bars[i].high - bars[i - 1].close),
                    Math.abs(bars[i].low - bars[i - 1].close));
    count++;
  }
  return count ? sum / count : 0;
}

const PER_BAR_LIMIT = 5000;     
const TOTAL_BRICK_LIMIT = 60000;

function refuse(out) {
  out.length = 0;
  out.overflow = true;
  out.pendingVolume = 0;
  return out;
}

function renkoBricks(bars, size) {
  const out = [];
  if (!bars.length || !(size > 0)) return out;

  let lo = Infinity, hi = -Infinity;
  for (const b of bars) { if (b.low < lo) lo = b.low; if (b.high > hi) hi = b.high; }
  if ((hi - lo) / size > TOTAL_BRICK_LIMIT) return refuse(out);

  const anchor = Math.round(bars[0].close / size) * size;
  const P = (k) => anchor + k * size;
  let level = 0;
  let dir = 1;
  let vol = 0;
  let spanFrom = bars[0].time;

  const push = (open, close, bar, share) => {
    let t = bar.time;

    if (out.length && t <= out[out.length - 1].time) t = out[out.length - 1].time + 1;
    out.push({
      time: t, open, close,
      high: Math.max(open, close), low: Math.min(open, close),
      volume: share, fromTime: spanFrom, toTime: bar.time,
    });
    spanFrom = bar.time;
  };

  for (const b of bars) {
    vol += (b.volume || 0);
    const price = b.close;

    const pending = [];
    for (;;) {

      let open = null, close = null, next = level;
      if (dir > 0) {
        if (price >= P(level + 1)) { open = P(level); close = P(level + 1); next = level + 1; }
        else if (price <= P(level - 2)) { open = P(level - 1); close = P(level - 2); next = level - 2; }
      } else {
        if (price <= P(level - 1)) { open = P(level); close = P(level - 1); next = level - 1; }
        else if (price >= P(level + 2)) { open = P(level + 1); close = P(level + 2); next = level + 2; }
      }
      if (open === null) break;
      pending.push([open, close]);

      level = next;
      dir = close > open ? 1 : -1;

      if (pending.length > PER_BAR_LIMIT) return refuse(out);
    }
    if (pending.length) {
      const share = vol / pending.length;
      for (const [o, c] of pending) push(o, c, b, share);
      vol = 0;
    }
  }

  out.pendingVolume = vol;
  return out;
}

function effectiveBrickSize(bars) {
  const raw = (document.getElementById('brickSize') || {}).value;
  const typed = parseFloat(raw);
  if (Number.isFinite(typed) && typed > 0) return { size: typed, source: 'typed' };
  const atr = atrOf(bars, 14);

  const rounded = atr > 0 ? Number(atr.toPrecision(2)) : 0;
  return { size: rounded, source: 'ATR(14)' };
}

let shownBars = [];
function replayCut() {
  const R = window.PineIndicators && window.PineIndicators.replay;
  const c = R && R.cutoff ? R.cutoff() : null;
  return c == null ? null : c;
}
function cutToReplay(list) {
  const c = replayCut();
  return c == null ? list : list.filter((x) => x.time <= c);
}
function paintMainSeries() {
  const shaped = cutToReplay(shownBars);
  candleSeries.setData(chartStyle === 'line'
    ? shaped.map((b) => ({ time: b.time, value: b.close }))
    : shaped);

  volumeSeries.setData(shaped.map((b) => ({
    time: b.time, value: b.volume,
    color: b.close >= b.open ? 'rgba(8,153,129,0.45)' : 'rgba(242,54,69,0.45)',
  })));
}

function barAtTime(t) {
  if (t == null || typeof t !== 'number') return null;
  const c = replayCut();
  if (c != null && t > c) return null;
  let lo = 0, hi = shownBars.length;
  while (lo < hi) { const m = (lo + hi) >> 1; if (shownBars[m].time < t) lo = m + 1; else hi = m; }
  const b = shownBars[lo];
  return b && b.time === t ? b : null;
}
function lastDrawnBar() {
  const cut = cutToReplay(shownBars);
  return cut[cut.length - 1] || null;
}
window.addEventListener('pine:replay', (e) => {
  if (!candleSeries || !shownBars.length) return;
  paintMainSeries();
  rebaseCompare();
  applyMarkerDensity();
  const last = lastDrawnBar();
  if (last) { renderLegend(symbolSelect.value, last); renderDataWindow(last); }
  const lbl = el('replayPos');
  const d = e.detail || {};
  if (lbl && d.cutoff != null) lbl.textContent = `${fmtBarTime(d.cutoff)}  ·  ${d.idx}/${d.n}`;

  tickSessionInfo();
  renderHeaderPrice();
  if (fullBacktest) renderTesterForWindow();
  syncFullRunPanelToReplay();

  const want = currentWant();
  if (lastBars.length && !framing && !viewMovedByUser && (d.cutoff == null || want !== 'recent')) {
    requestAnimationFrame(() => applyRange(want));   
  } else {
    requestAnimationFrame(() => requestAnimationFrame(() => {
      if (lastBars.length) reportRangeTruncation(want);
    }));
  }
});

function applyStyleAndInterval() {

  if (barProvenance.symbol !== rangeSymbol) restoreOwnerInterval();
  const bars = resample(rawBars, interval);
  lastBars = bars;

  const want = chartStyle === 'line' ? 'Line'
             : chartStyle === 'bars' ? 'Bar' : 'Candlestick';
  if (candleSeries && candleSeries.__kind !== want) {
    chart.removeSeries(candleSeries);
    const opts = want === 'Line'
      ? { color: '#089981', lineWidth: 2, priceFormat: PRICE_FORMAT }
      : { upColor: '#089981', downColor: '#f23645',
          borderUpColor: '#089981', borderDownColor: '#f23645',
          wickUpColor: '#089981', wickDownColor: '#f23645', priceFormat: PRICE_FORMAT };
    candleSeries = chart.addSeries(LightweightCharts[`${want}Series`], opts);
    candleSeries.__kind = want;

    seriesMarkers = seriesMarkers
      ? LightweightCharts.createSeriesMarkers(candleSeries, []) : null;
    if (window.PineDrawings) window.PineDrawings.init(chart, candleSeries, chartContainer);
    if (window.PineIndicators) window.PineIndicators.init(chart, candleSeries);
  }
  let shaped = chartStyle === 'heikin' ? heikinAshi(bars) : bars;
  renkoView = [];
  if (chartStyle === 'renko') {
    const { size, source } = effectiveBrickSize(bars);
    renkoView = renkoBricks(bars, size);
    shaped = renkoView;
    renkoPending = renkoView.pendingVolume || 0;
    const note = document.getElementById('brickNote');
    if (note) {

      note.textContent = renkoView.overflow
        ? `brick size ${size} is too small for this range - nothing drawn, pick a larger one`
        : renkoView.length
          ? `${renkoView.length} bricks of ${size} (${source}) · volume allocated`
          : `no bricks at size ${size} (${source}) - try a smaller one`;

      note.title = 'Bricks are built from closes. Indicators and sessions are still '
                 + 'computed on the underlying bars, not on the bricks, so they do not '
                 + 'match TradingView’s Renko-based indicator values.';
    }
  }
  shownBars = shaped;
  paintMainSeries();
  rebaseCompare();
  if (/ bars loaded/.test(statusLine.textContent)) {
    const rest = statusLine.textContent.split(' · ').slice(1);
    setStatus([barsStatusText(), ...rest].join(' · '));
  }
  parkDrawingsForRenko(chartStyle === 'renko');
  applyMarkerDensity();
  if (chartStyle === 'renko') renkoMarkerNote();
  const bs = document.getElementById('brickWrap');
  if (bs) bs.hidden = chartStyle !== 'renko';

  if (window.PineIndicators) window.PineIndicators.setBars(bars, barProvenance);
  if (window.PineSessions) window.PineSessions.setBars(bars);
  if (window.PineDrawings && window.PineDrawings.setBars) window.PineDrawings.setBars(bars);
  renderLegend(symbolSelect.value, bars[bars.length - 1]);
  renderDataWindow(bars[bars.length - 1]);
  const tf = document.querySelector('.chart-legend .tf');
  if (tf) tf.textContent = tfLabelOf(interval);

  renderMarkerLegend();
  if (barProvenance.symbol !== rangeSymbol) { rangeSymbol = barProvenance.symbol; fitDefaultRange(); }
  else reapplyRange();
}

const symbolInput = el('symbolInput');
const symbolMenu = el('symbolMenu');
let menuIdx = -1;

function setSymbolValue(sym) {
  symbolSelect.value = sym;
  if (symbolInput) symbolInput.value = sym;
}

function rememberSymbolAddress(sym) {
  const address = new URL(window.location.href);
  address.searchParams.set('symbol', sym);
  window.history.replaceState(window.history.state, '', address);
}

function symbolMatches(q) {
  const all = [...symbolSelect.options].map((o) => o.value).filter(Boolean);

  if (!q) {
    const cur = symbolSelect.value;
    return (cur && all.includes(cur) ? [cur, ...all.filter((x) => x !== cur)] : all).slice(0, 40);
  }
  const up = q.toUpperCase();

  const pre = all.filter((x) => x.startsWith(up));
  const sub = all.filter((x) => !x.startsWith(up) && x.includes(up));
  return pre.concat(sub).slice(0, 40);
}

const TICKER_RE = /^[A-Z0-9]{1,10}$/;
let addSymbolAvailable = true;   

function renderSymbolMenu(q) {
  const hits = symbolMatches(q);
  const up = q.trim().toUpperCase();

  const offerAdd = up && TICKER_RE.test(up) && !hits.includes(up);
  symbolMenu.innerHTML = '';
  menuIdx = -1;
  if (!hits.length && !offerAdd) {
    const d = document.createElement('div');
    d.className = 'none'; d.textContent = `No symbol matching "${q}"`;
    symbolMenu.appendChild(d);
  }
  hits.forEach((sym, i) => {
    const row = document.createElement('div');
    row.className = 'row'; row.dataset.sym = sym;
    row.setAttribute('role', 'option');
    row.setAttribute('aria-selected', sym === symbolSelect.value ? 'true' : 'false');
    const t = document.createElement('span');
    t.className = 'tkr'; t.textContent = sym;

    row.appendChild(t);
    row.addEventListener('mousedown', (e) => { e.preventDefault(); pickSymbol(sym); });
    symbolMenu.appendChild(row);
  });
  if (offerAdd) {
    if (hits.length) {
      const sep = document.createElement('div');
      sep.className = 'divider';
      symbolMenu.appendChild(sep);
    }
    if (!addSymbolAvailable) {

      const d = document.createElement('div');
      d.className = 'none add-unavailable';
      d.textContent = `${up} isn't downloaded. Adding symbols needs the Pine Lab desktop app.`;
      symbolMenu.appendChild(d);
      symbolMenu.classList.add('open');
      if (symbolInput) symbolInput.setAttribute('aria-expanded', 'true');
      return;
    }
    const row = document.createElement('div');
    row.className = 'row add-row'; row.dataset.sym = up; row.dataset.add = '1';
    row.setAttribute('role', 'option');
    row.setAttribute('aria-selected', 'false');
    const t = document.createElement('span');
    t.className = 'tkr'; t.textContent = up;
    row.appendChild(t);
    row.addEventListener('mousedown', (e) => { e.preventDefault(); startAddSymbol(up); });
    symbolMenu.appendChild(row);
  }
  symbolMenu.classList.add('open');
  if (symbolInput) symbolInput.setAttribute('aria-expanded', 'true');
}

function highlight(delta) {
  const rows = [...symbolMenu.querySelectorAll('.row')];
  if (!rows.length) return;
  menuIdx = (menuIdx + delta + rows.length) % rows.length;
  rows.forEach((r, i) => {
    r.classList.toggle('sel', i === menuIdx);
    r.setAttribute('aria-selected', i === menuIdx ? 'true' : 'false');
  });
  rows[menuIdx].scrollIntoView({ block: 'nearest' });
}

async function pickSymbol(sym) {
  symbolMenu.classList.remove('open');

  const changed = symbolSelect.value !== sym;
  setSymbolValue(sym);
  rememberSymbolAddress(sym);
  symbolInput.blur();
  if (!changed) return;
  const nav = beginNavigation('symbol');   
  if (window.PineIndicators && window.PineIndicators.dropPanes) window.PineIndicators.dropPanes();
  setCompare(null);
  await trackChartLoad(loadStrategies(sym, nav), sym);
  if (!nav.view()) { releaseScreen(nav, true); return; }   
  await loadAll(nav);
}

if (symbolInput) {
  symbolInput.addEventListener('focus', () => { symbolInput.select(); renderSymbolMenu(''); });
  symbolInput.addEventListener('input', () => renderSymbolMenu(symbolInput.value.trim()));
  symbolInput.addEventListener('blur', () => {

    if (symbolInput.value !== addingSymbol) restoreSymbolBox();
    setTimeout(() => {

      if (document.activeElement === symbolInput) return;
      symbolMenu.classList.remove('open'); symbolInput.setAttribute('aria-expanded', 'false');
    }, 120);
  });
  symbolInput.addEventListener('keydown', (e) => {
    if (e.key === 'ArrowDown') { e.preventDefault(); highlight(1); }
    else if (e.key === 'ArrowUp') { e.preventDefault(); highlight(-1); }
    else if (e.key === 'Enter') {
      e.preventDefault();
      const rows = [...symbolMenu.querySelectorAll('.row')];
      const pick = menuIdx >= 0 ? rows[menuIdx] : rows[0];
      if (!pick) return;
      if (pick.dataset.add) startAddSymbol(pick.dataset.sym);
      else pickSymbol(pick.dataset.sym);
    } else if (e.key === 'Escape') { symbolMenu.classList.remove('open'); symbolInput.blur(); }
  });
}

const PICKERS = [];
let openPick = null;

function pickLabel(p) {
  const o = p.sel.options[p.sel.selectedIndex];
  return o ? o.text : '';
}

function syncPickers() {
  for (const p of PICKERS) if (p.trig) p.trig.textContent = pickLabel(p);
}

function closePick(p) {
  if (!p) return;
  p.menu.classList.remove('open');
  p.trig.setAttribute('aria-expanded', 'false');
  if (openPick === p) openPick = null;
}

function placePick(p) {
  if (PHONE_MQ.matches) {
    p.menu.style.left = ''; p.menu.style.top = ''; p.menu.style.minWidth = '';
    return;
  }
  const r = p.trig.getBoundingClientRect();
  p.menu.style.minWidth = `${Math.round(r.width)}px`;
  p.menu.style.top = `${Math.round(r.bottom + 4)}px`;
  p.menu.style.left = `${Math.round(Math.max(6, Math.min(r.left, window.innerWidth - r.width - 6)))}px`;
}

function openPick_(p) {
  if (openPick && openPick !== p) closePick(openPick);   
  p.menu.textContent = '';
  p.idx = -1;
  [...p.sel.options].forEach((o, i) => {
    const row = document.createElement('div');
    row.className = 'pick-row';
    row.setAttribute('role', 'option');
    row.dataset.value = o.value;
    row.textContent = o.text;
    const on = o.value === p.sel.value;
    row.setAttribute('aria-selected', on ? 'true' : 'false');
    if (on) p.idx = i;

    row.addEventListener('pointerdown', (e) => { e.preventDefault(); choosePick(p, o.value); });
    p.menu.appendChild(row);
  });
  placePick(p);
  p.menu.classList.add('open');
  p.trig.setAttribute('aria-expanded', 'true');
  openPick = p;
  const rows = [...p.menu.children];
  if (p.idx >= 0 && rows[p.idx]) {
    rows[p.idx].classList.add('sel');
    rows[p.idx].scrollIntoView({ block: 'nearest' });
  }
}

function movePick(p, delta) {
  const rows = [...p.menu.children];
  if (!rows.length) return;
  p.idx = (p.idx + delta + rows.length) % rows.length;
  rows.forEach((r, i) => r.classList.toggle('sel', i === p.idx));
  rows[p.idx].scrollIntoView({ block: 'nearest' });
}

function choosePick(p, value) {
  const changed = p.sel.value !== value;
  closePick(p);
  p.trig.focus();
  if (!changed) return;
  p.sel.value = value;
  syncPickers();
  p.sel.dispatchEvent(new Event('change', { bubbles: true }));
}

function buildPicker(selId, trigId, menuId) {
  const sel = el(selId), trig = el(trigId), menu = el(menuId);
  if (!sel || !trig || !menu) return;
  const p = { sel, trig, menu, box: trig.parentNode, idx: -1 };

  document.body.appendChild(menu);
  PICKERS.push(p);
  trig.addEventListener('click', () => {
    if (p.menu.classList.contains('open')) closePick(p); else openPick_(p);
  });
  trig.addEventListener('keydown', (e) => {
    const isOpen = p.menu.classList.contains('open');
    if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
      e.preventDefault();
      if (isOpen) movePick(p, e.key === 'ArrowDown' ? 1 : -1); else openPick_(p);
    } else if (e.key === 'Enter') {
      e.preventDefault();
      if (!isOpen) { openPick_(p); return; }
      const rows = [...p.menu.children];
      const row = p.idx >= 0 ? rows[p.idx] : rows[0];
      if (row) choosePick(p, row.dataset.value);
    } else if (e.key === 'Tab') {
      closePick(p);          
    }
  });

  sel.addEventListener('change', syncPickers);
  trig.textContent = pickLabel(p);
}

buildPicker('intervalSelect', 'intervalTrigger', 'intervalMenu');
buildPicker('styleSelect', 'styleTrigger', 'styleMenu');

document.addEventListener('pointerdown', (e) => {
  if (!openPick) return;
  if (openPick.box.contains(e.target) || openPick.menu.contains(e.target)) return;
  closePick(openPick);
});

window.addEventListener('resize', () => { if (openPick) closePick(openPick); });

document.addEventListener('keydown', (e) => {
  if (e.key !== 'Escape' || !openPick) return;
  const p = openPick;
  e.stopPropagation();
  closePick(p);
  p.trig.focus();
}, true);

function renderDataWindow(bar) {
  const host = el('dataWindow');
  if (!host) return;
  bar = atCursor(bar);

  if (!bar) return;
  host.innerHTML = '';
  const chg = bar.close - bar.open;
  const rows = [

    ['Date', fmtBarTime(bar.time)],
    ['Open', bar.open?.toFixed(2)], ['High', bar.high?.toFixed(2)],
    ['Low', bar.low?.toFixed(2)], ['Close', bar.close?.toFixed(2)],
    ['Change', `${chg >= 0 ? '+' : '−'}${Math.abs(chg).toFixed(2)}`],
    ['Volume', bar.volume != null ? Math.round(bar.volume).toLocaleString() : '—'],
  ];
  for (const [k, v] of rows) {
    const r = document.createElement('div');
    r.className = 'dw-row';
    const a = document.createElement('span'); a.className = 'k'; a.textContent = k;
    const b = document.createElement('span'); b.className = 'v'; b.textContent = v ?? '—';
    r.appendChild(a); r.appendChild(b);
    host.appendChild(r);
  }
}

const WL_KEY = 'pinelab.watchlist';

function wlLoad() {
  try {
    const v = JSON.parse(localStorage.getItem(WL_KEY) || 'null');
    if (Array.isArray(v) && v.length) return v;
  } catch (e) {  }
  return [...symbolSelect.options].map((o) => o.value).filter(Boolean).slice(0, 5);
}
function wlSave(list) {
  try { localStorage.setItem(WL_KEY, JSON.stringify(list)); } catch (e) {}
}

async function renderWatchlist() {
  const host = el('wlRows');
  if (!host) return;
  const list = wlLoad();

  if (!host.children.length && list.length) {
    const frag = document.createDocumentFragment();
    for (let i = 0; i < Math.min(list.length, 4); i++) {
      const row = document.createElement('div');
      row.className = 'skel-bar'; row.style.height = '14px'; row.style.margin = '4px 0';
      frag.appendChild(row);
    }
    host.appendChild(frag);
  }
  let quotes = [];
  try {
    const r = await fetchJson(`/api/quotes?symbols=${encodeURIComponent(list.join(','))}`);
    quotes = r.quotes || [];
  } catch (e) {  }
  const byS = new Map(quotes.map((q) => [q.symbol, q]));
  host.innerHTML = '';
  for (const sym of list) {
    const q = byS.get(sym);
    const row = document.createElement('div');
    row.className = 'wl-row' + (sym === symbolSelect.value ? ' active' : '');
    const s1 = document.createElement('span');
    s1.className = 's'; s1.textContent = sym;
    const p = document.createElement('span');
    p.className = 'p';
    const c = document.createElement('span');
    c.className = 'c';
    row.appendChild(s1); row.appendChild(p); row.appendChild(c);

    paintWatchQuote(row, quoteCache.get(sym)
      || (q ? { last: q.last, pct: q.change_pct } : null));

    const chartLast = (sym === symbolSelect.value && lastBars.length)
      ? lastBars[lastBars.length - 1].close : null;
    if (chartLast != null && q && q.last != null && !quoteCache.has(sym)
        && Math.abs(chartLast - q.last) >= 0.005) {
      const diff = `chart shows ${chartLast.toFixed(2)} — different file`;

      row.title = diff;
      if (!PHONE_MQ.matches) {
        const n = document.createElement('span');
        n.className = 'wl-diff';
        n.textContent = diff;
        row.appendChild(n);
      }
    }
    row.addEventListener('click', () => pickSymbol(sym));

    row.addEventListener('contextmenu', (ev) => {
      ev.preventDefault();
      wlSave(wlLoad().filter((x) => x !== sym));
      renderWatchlist();
    });
    host.appendChild(row);
  }
}

function paintWatchQuote(row, q) {
  const p = row.querySelector('.p'), c = row.querySelector('.c');
  const pc = q ? q.pct : null;
  if (p) p.textContent = q && q.last != null ? q.last.toFixed(2) : '—';
  if (c) {
    c.className = 'c' + (pc == null ? '' : (pc >= 0 ? ' up' : ' down'));
    c.textContent = fmtPct(pc);
  }
}

function syncWatchQuote(sym) {
  const q = quoteCache.get(sym);
  if (!q) return;
  for (const row of document.querySelectorAll('#wlRows .wl-row')) {
    const s = row.querySelector('.s');
    if (!s || s.textContent !== sym) continue;
    paintWatchQuote(row, q);
    row.removeAttribute('title');
    const n = row.querySelector('.wl-diff');
    if (n) n.remove();
  }
}

const wlAddBtn = el('wlAdd');
if (wlAddBtn) wlAddBtn.addEventListener('click', () => {
  const sym = symbolSelect.value;
  const list = wlLoad();
  if (sym && !list.includes(sym)) { list.push(sym); wlSave(list); }
  renderWatchlist();
});

const ASST_MAX_Q = 4000;

const ASST_MAX_CTX_BYTES = 192 * 1024;
const ASST_NO_RUN = { run: null, note: 'no backtest on screen' };

function asstClean(v, k) {
  if (Array.isArray(v)) return v.map((x) => asstClean(x, k));
  if (v && typeof v === 'object') {
    return Object.fromEntries(Object.entries(v).map(([kk, x]) => [kk, asstClean(x, kk)]));
  }
  if (typeof v !== 'number' || !Number.isFinite(v) || Number.isInteger(v)) return v;
  if (/^(size|qty|contracts|shares)$/i.test(k || '')) return v;   

  const r = /price/i.test(k || '') ? Number(fmtFill(v))
    : Math.sign(v) * Number(Math.abs(v).toLocaleString('en-US',
        { minimumFractionDigits: 2, maximumFractionDigits: 2, useGrouping: false }));
  return r === 0 && v !== 0 ? Number(v.toPrecision(2)) : r;
}
const asstBytes = (o) => new TextEncoder().encode(JSON.stringify(o)).length;

function asstInline(parent, text) {
  const re = /\*\*([^*\n]+)\*\*|`([^`\n]+)`|\*([^*\s][^*\n]*?)\*/g;
  let last = 0;
  let m;
  while ((m = re.exec(text))) {
    if (m.index > last) parent.appendChild(document.createTextNode(text.slice(last, m.index)));
    if (m[1] != null) parent.appendChild(mk('strong', null, m[1]));
    else if (m[2] != null) parent.appendChild(mk('code', null, m[2]));
    else parent.appendChild(mk('em', null, m[3]));
    last = m.index + m[0].length;
  }
  if (last < text.length) parent.appendChild(document.createTextNode(text.slice(last)));
}
function asstMarkdown(src) {
  const frag = document.createDocumentFragment();
  const lines = String(src || '').replace(/\r\n?/g, '\n').split('\n');
  const isRow = (l) => /^\s*\|.*\|\s*$/.test(l);
  const isSep = (l) => /^\s*\|?(\s*:?-{3,}:?\s*\|)+(\s*:?-{3,}:?\s*)?\|?\s*$/.test(l);
  const cells = (l) => l.trim().replace(/^\|/, '').replace(/\|$/, '').split('|').map((c) => c.trim());
  const LIST = /^\s*(?:([-*+•])|(\d+)[.)])\s+(.*)$/;
  let para = null;
  const endPara = () => { para = null; };
  for (let i = 0; i < lines.length; i++) {
    const line = lines[i];
    if (!line.trim()) { endPara(); continue; }
    if (/^\s*```/.test(line)) {                       
      endPara();
      const buf = [];
      for (i++; i < lines.length && !/^\s*```/.test(lines[i]); i++) buf.push(lines[i]);
      const pre = mk('pre');
      pre.appendChild(mk('code', null, buf.join('\n')));
      frag.appendChild(pre);
      continue;
    }
    if (isRow(line) && i + 1 < lines.length && isSep(lines[i + 1])) {   
      endPara();
      const wrap = mk('div', 'asst-table-wrap');
      const table = mk('table');
      const tr = mk('tr');
      for (const c of cells(line)) { const th = mk('th'); asstInline(th, c); tr.appendChild(th); }
      const thead = mk('thead'); thead.appendChild(tr); table.appendChild(thead);
      const tbody = mk('tbody');
      for (i += 2; i < lines.length && isRow(lines[i]); i++) {
        const r = mk('tr');
        for (const c of cells(lines[i])) { const td = mk('td'); asstInline(td, c); r.appendChild(td); }
        tbody.appendChild(r);
      }
      i--;
      table.appendChild(tbody); wrap.appendChild(table); frag.appendChild(wrap);
      continue;
    }
    const h = /^\s*#{1,6}\s+(.*)$/.exec(line);
    if (h) { endPara(); const p = mk('p', 'asst-md-h'); asstInline(p, h[1]); frag.appendChild(p); continue; }
    const li = LIST.exec(line);
    if (li) {
      endPara();
      const list = mk(li[2] != null ? 'ol' : 'ul');
      if (li[2] != null && li[2] !== '1') list.start = Number(li[2]);
      for (; i < lines.length; i++) {
        const mm = LIST.exec(lines[i]);
        if (!mm || (mm[2] != null) !== (li[2] != null)) break;
        const item = mk('li'); asstInline(item, mm[3]); list.appendChild(item);
      }
      i--;
      frag.appendChild(list);
      continue;
    }
    if (para) para.appendChild(mk('br'));
    else { para = mk('p'); frag.appendChild(para); }
    asstInline(para, line);
  }
  return frag;
}

function asstSummaries(rows, et) {
  const closed = rows.filter((r) => r.exitTime != null && Number.isFinite(r.pnl));
  const group = (name, keyOf) => {
    const m = new Map();
    for (const r of closed) {
      const k = keyOf(r) || '(none)';
      const g = m.get(k) || { [name]: k, trades: 0, net_pnl: 0, winners: 0, losers: 0 };
      g.trades += 1; g.net_pnl += r.pnl;
      if (r.pnl > 0) g.winners += 1; else if (r.pnl < 0) g.losers += 1;
      m.set(k, g);
    }
    return [...m.values()].map((g) => ({ ...g, avg_pnl: g.net_pnl / g.trades }))
      .sort((a, b) => b.trades - a.trades);
  };
  const byPnl = [...closed].sort((a, b) => a.pnl - b.pnl);
  const brief = (r) => ({ no: r.tradeNo, side: r.direction, pnl: r.pnl,
    exit_reason: r.exitSignal || null, entry_time: et(r.entryTime) });
  return {
    note: 'Exact totals Pine Lab computed over EVERY closed trade in this window. Use these '
      + 'instead of adding up the trade list yourself; they are complete even if the trade list was trimmed.',
    closed_trades: closed.length,
    open_trades: rows.length - closed.length,
    net_pnl: closed.reduce((s, r) => s + r.pnl, 0),
    by_exit_reason: group('exit_reason', (r) => r.exitSignal),
    by_side: group('side', (r) => r.direction),
    by_entry_signal: group('entry_signal', (r) => r.signal),
    by_exit_month: group('month', (r) => fmtET(r.exitTime).slice(0, 7))
      .sort((a, b) => (a.month < b.month ? -1 : 1)),
    worst_5: byPnl.slice(0, 5).map(brief),
    best_5: byPnl.slice(-5).reverse().map(brief),
  };
}

function assistantScreen() {
  const et = (t) => (t == null ? null : `${fmtET(t)} ET`);
  const PI = window.PineIndicators;
  const ids = PI && PI.seriesIdentity ? PI.seriesIdentity() : { overlays: [], panes: [] };
  const srcLast = rawBars.length ? rawBars[rawBars.length - 1].time : null;
  const age = srcLast == null ? null : Math.max(0, Math.floor(Date.now() / 1000 - srcLast));
  const pickText = (sel) => (sel && sel.selectedIndex >= 0 ? sel.options[sel.selectedIndex].text : null);
  const fam = document.querySelector('input[name="btFamily"]:checked');
  const best = el('ledgerBest');
  const bestRows = [...statsBox.querySelectorAll('.stat-row')].map((r) => [
    r.querySelector('.label')?.textContent, r.querySelector('.value')?.textContent]);
  const shade = window.PineSessionShading;

  const st = screenState, sel = symbolSelect.value;
  const failed = st.sym === sel && st.state === 'failed';
  const loading = !failed && (st.sym !== sel || st.state !== 'ready' || barProvenance.symbol !== sel);

  const lost = failed ? (st.lost.includes('bars') ? [...st.lost, 'markers'] : st.lost) : [];
  const drop = (v, part = 'bars') => (loading || lost.includes(part) ? undefined : v);
  return asstClean({
    symbol: symbolSelect.value || null,
    loading: loading && !failed ? `${symbolSelect.value} is still loading (${barProvenance.symbol === symbolSelect.value
      ? 'its bars, trade log or saved results are not all in yet' : `the chart still shows ${barProvenance.symbol || 'nothing'}`}), `
      + 'so its bars, markers and saved results are left out' : undefined,
    load_error: failed ? `${st.reason}. The chart is incomplete: what failed (${lost.join(', ')}) is left out. `
      + 'Reload to try again.' : undefined,
    interval: IV_WORDS[interval] || interval,
    chart_style: chartStyle,
    bars: drop(lastBars.length ? { count: lastBars.length, first: et(lastBars[0].time),
      last: et(lastBars[lastBars.length - 1].time) } : { count: 0 }),
    data_as_of: drop(srcLast == null ? null
      : { newest_bar: et(srcLast), age: fmtAge(age), stale: age > 86400 }),
    data_provenance: drop(savedRunView
      ? savedRunView.data.data_source || { source: 'unknown', synthetic: null }
      : symbolProvenance[sel] || null),
    chart_indicators: [
      ...ids.overlays.map((o) => ({ name: o.label, kind: o.key.replace(/\d+$/, ''),
        source: 'close', length: o.length, where: 'on price' })),
      ...ids.panes.map((p) => ({ name: p.label, kind: p.kind, params: p.params, where: 'own pane' })),
    ],
    sessions_shown: el('sessionBtn')?.classList.contains('active') ?? null,
    closed_market_shading: shade && shade.isEnabled ? shade.isEnabled() : null,
    compare_symbol: compareSym || null,

    trade_markers: drop({ from: pickText(strategySelect),
      on_chart: seriesMarkers ? seriesMarkers.markers().length : 0 }, 'markers'),
    strategy_overlays_shown: !!(PI && PI.strategyOverlaysShown && PI.strategyOverlaysShown()),
    run_your_own_strategy: fam ? (fam.closest('label')?.querySelector('b')?.textContent || fam.value).trim() : null,

    runnable_strategies: asstRunnable(),
    best_saved_result: drop(best && getComputedStyle(best).display !== 'none' && bestRows.length
      ? { note: 'the best eligible result shown: the highest profit factor among this symbol\'s ledger '
          + 'runs with at least 40 trades that you can see, PyneCore-verified runs preferred (an unverified '
          + 'one only when none is verified) - NOT the run on screen, and not every run ever recorded',
          config: comboBox.title || comboBox.textContent, rows: Object.fromEntries(bestRows) } : null, 'stats'),
    saved_run: savedRunView && !loading ? { id: savedRunView.run.id, from: savedRunView.run.created_at,
      strategy: savedRunView.run.strategy || null,
      note: 'a saved run from History is on the chart, with its own stored bars - nothing was re-run' } : null,
    bar_replay: drop(replayCut() != null ? { cursor: et(replayCut()) } : null),
  });
}

function asstScreenRev() {
  const { data_as_of, trade_markers, best_saved_result, ...rest } = assistantScreen();
  return JSON.stringify(rest);
}

function asstActionRev(family) {
  const s = assistantScreen();
  return JSON.stringify([s.symbol, barProvenance.symbol, barProvenance.source, s.saved_run || null,
    s.bar_replay || null, barsFingerprint(rawBars),
    (s.runnable_strategies || []).find((x) => x.family === family) || null]);
}

let barsFpCache = { list: null, fp: null };
function barsFingerprint(list) {
  if (barsFpCache.list === list) return barsFpCache.fp;
  let h = 0x811c9dc5;
  for (const b of list) {
    const s = `${b.time},${b.open},${b.high},${b.low},${b.close};`;
    for (let i = 0; i < s.length; i++) { h ^= s.charCodeAt(i); h = Math.imul(h, 0x01000193); }
  }
  barsFpCache = { list, fp: `${list.length}:${(h >>> 0).toString(16)}` };
  return barsFpCache.fp;
}

function isStrategySpec(o) {
  return !!o && typeof o === 'object' && !Array.isArray(o) && !('action' in o) && 'spec_version' in o;
}
function asstRunnable() {
  return [...document.querySelectorAll('input[name="btFamily"]')].map(r => ({
    family: r.value.replace(/^saved:/, ''),
    name: (r.closest('label')?.querySelector('b')?.textContent || r.value).trim(),
    settings: 'Its saved, validated strategy specification'
  }));
}
function assistantContext() {
  if (!fullBacktest || !lastRes) return null;
  const { data, view } = lastRes;
  const rows = currentTrades || [];
  const et = (t) => (t == null ? null : `${fmtET(t)} ET`);
  const tv = tvComparison(data, view);
  const trades = asstClean(rows.map((r) => ({
    no: r.tradeNo, side: r.direction,
    entry_time: et(r.entryTime), entry_price: r.entryPrice ?? null, entry_signal: r.signal || null,
    exit_time: et(r.exitTime), exit_price: r.exitPrice ?? null, exit_reason: r.exitSignal || null,
    pnl: r.pnl ?? null, size: r.qty ?? null,
  })));
  const ctx = asstClean({
    symbol: data.symbol,
    strategy: currentStrategyLabel(),
    data_source: data.data_source || null,
    data_feed: data.data_feed || 'unknown',

    current_strategy_spec: activeBuilderStrategy ? activeBuilderStrategy.spec : null,
    existing_strategies: asstStrategyNames(),
    result_kind: resultProvenance ? resultProvenance.kind : null,
    window: view && view.window
      ? { label: windowLabel(view), from: et(view.window.from), to: et(view.window.to - 300),
          note: 'trades ENTERED in this window, each with its full outcome; drawdown from window start',
          trades_in_window: data.trades, trades_in_full_run: fullBacktest.trades }
      : { label: 'Full run' },
    bars: '5-minute bars',
    stats: data.stats || {},
    execution_contract: data.execution_contract || null,
    tradingview: { status: tv.kind, summary: [tv.lead, tv.text].filter(Boolean).join(' ') },
    money_format: 'Write money in US dollars with a $ sign and thousands commas, e.g. -$6,455.00 or $121,868; '
      + 'prices as given; percentages with 2 decimals. All times are US Eastern (ET).',
    trades_total: rows.length,
    selected_trade: selectedTradeNo == null ? null : (trades.find(t => t.no === selectedTradeNo) || null),
    summaries: asstSummaries(rows, et),

    open_position: (() => {
      const op = openPositionOf(data);
      if (!op) return null;
      return { side: op.side, positions: op.n || 1, entry_time: et(op.entryTime), entry_price: op.entryPrice,
               last_price: op.markPrice, unrealised_pnl: op.pnl,
               note: op.atCursor
                 ? `open at the replay cursor (${et(op.markTime)}), marked at the cursor's close; NOT counted in trades, stats or P&L`
                 : 'still open at the end of the data; NOT counted in trades, stats or P&L' };
    })(),
    replay: replayCut() != null ? {
      cursor: et(replayRawEnd()),
      note: 'BAR REPLAY is on: only what is known at the cursor is included. Trades that exit after the cursor '
        + 'are not closed yet and are not in the trades or stats; nothing after the cursor exists yet.' } : null,
  });

  ctx.screen = assistantScreen();   
  ctx.trades_included = 'all';
  ctx.trades = trades;
  if (asstBytes(ctx) <= ASST_MAX_CTX_BYTES) return ctx;   
  const label = (n) => `the ${n} most recent of ${trades.length} (${trades.length - n} oldest dropped to fit the size limit)`;
  let keep = trades.length;
  for (;;) {
    keep = keep > 0 ? Math.floor(keep * 0.95) : 0;
    ctx.trades = keep > 0 ? trades.slice(-keep) : [];          
    ctx.trades_included = label(keep);
    if (keep === 0 || asstBytes(ctx) <= ASST_MAX_CTX_BYTES) break;
  }
  return ctx;   
}

const Assistant = (() => {

  let asstRunBusy = false;
  const panel = el('assistantPanel');
  const body = el('asstBody');
  const form = el('asstComposer');
  const input = el('asstInput');
  const send = el('asstSend');
  const signOutBtn = el('asstSignOut');

  const stratCard = el('asstStrategyCard');
  const stratRules = el('asstStrategyRules');
  const stratExecNote = el('asstStrategyExecNote');
  const stratTunables = el('asstStrategyTunables');
  const stratError = el('asstStrategyError');
  const stratSaveBtn = el('asstStrategySave');
  const versionsBox = el('asstStrategyVersions');
  const versionsList = el('asstStrategyVersionsList');
  const versionsToggle = el('asstStrategyVersionsToggle');
  const versionsLabel = el('asstStrategyVersionsLabel');

  if (versionsToggle && versionsList) {
    versionsToggle.addEventListener('click', () => {
      const open = versionsToggle.getAttribute('aria-expanded') === 'true';
      versionsToggle.setAttribute('aria-expanded', String(!open));
      versionsList.hidden = open;
    });
  }
  let pendingSpec = null;   
  let lastDraftSpec = null; 
  let state = 'idle';          
  let login = null;            
  let pollTimer = null;

  let opGen = 0;

  let authGen = 0;
  let asking = null;           
  let convRun = null;          
  let blockedMsg = '';
  const msgs = [];             
  const busy = () => asking !== null;


  let conversationId=null;
  let conversationLoaded=false;
  let conversationLoading=false;
  let conversationGeneration=0;
  let conversationArchived=false;
  let conversationOpening=false;
  let conversationListGeneration=0;
  let agentProgress='';
  let agentEvents=[];
  function restoreAgentDraft(events) {
    for (const e of events) {
      const p=e.payload;
      if(e.type!=='tool_result' || !p?.receipt?.ok) continue;
      if(p.name==='save_strategy') { lastDraftSpec=null; pendingSpec=null; hideStrategyCard(); }
      if(p.name==='preview_strategy' && p.receipt.response?.spec) {
        pendingSpec=p.receipt.response.spec;
        lastDraftSpec=pendingSpec;
        renderStrategyPreview(pendingSpec,p.receipt.response.tunables||{},p.receipt.response.execution_contract);
        if(stratSaveBtn) { stratSaveBtn.disabled=false;stratSaveBtn.textContent='Save & backtest'; }
      }
    }
  }
  const convSelect=el('asstConversation');
  const newChatBtn=el('asstNewChat');
  const exportBtn=el('asstExport');
  const stopBtn=el('asstStop');
  const chatSearch=el('asstChatSearch'), chatFilter=el('asstChatFilter');
  const chatTitle=el('asstChatTitle'), chatRename=el('asstChatRename'), chatArchive=el('asstChatArchive');
  const chatNotice=el('asstHistoryNotice'), chatMeta=el('asstChatMeta');
  let managingChat=false;
  const workflowPicker = window.PineLabWorkflows?.createPicker({
    container: el('asstWorkflows'), select: el('asstWorkflow'),
    description: el('asstWorkflowDescription'), source: el('asstWorkflowSource'),
    button: el('asstWorkflowUse'), feedback: el('asstWorkflowFeedback'), input,
    getState: () => { return {
      signedIn: state === 'chat', busy: busy() || asstRunBusy,
      loading: conversationLoading || screenState.state === 'loading' || screenState.sym !== symbolSelect.value,
      symbol: symbolSelect.value || null
    }; }
  });
  function turnScope(turn) {
    const context=turn.context||{},screen=context.screen||{};
    return {symbol:screen.symbol||context.symbol||null,strategy:context.strategy||null,run_id:screen.saved_run?.id||null};
  }
  function updateChatControls() {
    workflowPicker?.update();
    const on=state==='chat';
    el('asstHistoryTools').hidden=!on;
    const historyLocked=busy()||managingChat||conversationOpening;
    if (convSelect) convSelect.disabled=busy()||managingChat;
    if (newChatBtn) newChatBtn.disabled=busy()||managingChat;
    if (chatRename) chatRename.disabled=!conversationId||historyLocked;
    if (chatArchive) {chatArchive.disabled=!conversationId||historyLocked;chatArchive.textContent=conversationArchived?'Restore':'Archive';}
    if (chatTitle) chatTitle.disabled=!conversationId||historyLocked;
    if (chatSearch) chatSearch.disabled=busy()||managingChat;
    if (chatFilter) chatFilter.disabled=busy()||managingChat;
    if (el('asstChatFind')) el('asstChatFind').disabled=busy()||managingChat;
    if (exportBtn) { exportBtn.disabled=!conversationId;exportBtn.href=conversationId ? '/api/assistant/conversations/'+conversationId+'/export' : '#'; }
    if (stopBtn) { stopBtn.hidden=!on||!busy();stopBtn.disabled=!!asking?.cancel||!asking?.turnId; }
  }
  async function loadConversation(id) {
    if (busy()) return;
    const generation=++conversationGeneration, auth=authGen;
    conversationOpening=true;updateChatControls();
    const r=await call('conversations/'+id);
    if (generation!==conversationGeneration || auth!==authGen || state!=='chat') return;
    conversationOpening=false;
    if (!r.ok) { msgs.push({role:'error',text:plain(r)});render();return; }
    conversationId=id;msgs.length=0;agentEvents=r.body.events||[];
    conversationArchived=!!r.body.conversation?.archived;
    if(chatTitle)chatTitle.value=r.body.conversation?.title||'';
    if(chatMeta)chatMeta.textContent=(conversationArchived?'Archived · ':'')+(r.body.turns||[]).length+' turns · Updated '+new Date(Number(r.body.conversation?.updated_at||0)*1000).toLocaleString();
    lastDraftSpec=null;hideStrategyCard();restoreAgentDraft(agentEvents);
    for(const t of r.body.turns||[]) {
      msgs.push({role:'user',text:t.question,turn_id:t.id});
      if(t.answer) msgs.push({role:'assistant',text:t.answer,turn_id:t.id,run_ids:t.run_ids||[],scope:turnScope(t)});
      else if(!['running','cancelling'].includes(t.status)) msgs.push({role:'error',text:t.error||('Turn '+t.status),turn_id:t.id,run_ids:t.run_ids||[]});
    }
    saveMsgs();render();
    const live=(r.body.turns||[]).find(t=>['running','cancelling'].includes(t.status));
    if(live && !asking){const ex={auth:authGen,started:Number(live.created_at)*1000||Date.now(),turnId:live.id,agent:true,cancel:live.status==='cancelling'};asking=ex;pollAgent(ex);}
  }
  async function refreshConversations(preferred=conversationId, open=true) {
    if(state!=='chat')return;
    const request=++conversationListGeneration;
    conversationLoading=true;
    await chatIdentityReady;
    const auth=authGen, generation=conversationGeneration;
    try {
      const params=new URLSearchParams({q:chatSearch?.value||'',archived:chatFilter?.value||'0',limit:'200'});
      const r=await call('conversations?'+params);
      if(request!==conversationListGeneration || auth!==authGen || generation!==conversationGeneration || state!=='chat')return;
      if(!r.ok)throw Error(plain(r));
      const rows=r.body.conversations||[];
      convSelect.textContent='';
      const empty=mk('option',null,'New conversation');empty.value='';convSelect.appendChild(empty);
      for(const c of rows){const o=mk('option',null,c.title||'Conversation');o.value=c.id;convSelect.appendChild(o);}
      if(conversationId&&!rows.some(c=>c.id===conversationId)){const current=mk('option',null,'Current chat (outside filter)');current.value=conversationId;convSelect.appendChild(current);}
      conversationLoaded=true;
      convSelect.value=conversationId||'';
      if(chatNotice)chatNotice.textContent=rows.length===200?'Showing the newest 200 matches. Refine search for older chats.':rows.length+' matching '+(chatFilter?.value==='1'?'archived':'active')+' chats.';
      if(preferred && (preferred===conversationId||rows.some(c=>c.id===preferred))){convSelect.value=preferred;if(open&&!asking)await loadConversation(preferred);}
      else if(open&&!conversationId&&rows.length){convSelect.value=rows[0].id;if(!asking)await loadConversation(rows[0].id);}
      updateChatControls();
    }catch(e){if(auth===authGen && generation===conversationGeneration && state==='chat'){msgs.push({role:'error',text:'Chat history could not be loaded: '+e.message});render();}}
    finally{if(request===conversationListGeneration){conversationLoading=false;workflowPicker?.update();}}
  }
  async function manageConversation(changes) {
    if(!conversationId||busy()||managingChat||conversationOpening)return;
    const id=conversationId, auth=authGen;
    managingChat=true;updateChatControls();
    try {
      const r=await post('conversations/'+id,changes);
      if(auth!==authGen||id!==conversationId||state!=='chat')return;
      if(!r.ok)throw Error(plain(r));
      conversationArchived=!!r.body.conversation.archived;
      if('archived' in changes&&chatFilter)chatFilter.value=conversationArchived?'1':'0';
      await loadConversation(id);
      await refreshConversations(id,false);
    }catch(e){if(chatNotice)chatNotice.textContent='Could not update chat: '+e.message;}
    finally{managingChat=false;render();}
  }
  if(chatRename)chatRename.addEventListener('click',()=>manageConversation({title:chatTitle.value}));
  if(chatTitle)chatTitle.addEventListener('keydown',e=>{if(e.key==='Enter'){e.preventDefault();manageConversation({title:chatTitle.value});}});
  if(chatArchive)chatArchive.addEventListener('click',()=>manageConversation({archived:!conversationArchived}));
  const searchChats=()=>{if(!busy()&&!managingChat)refreshConversations(conversationId,false);};
  if(chatFilter)chatFilter.addEventListener('change',searchChats);
  if(el('asstChatFind'))el('asstChatFind').addEventListener('click',searchChats);
  if(chatSearch){chatSearch.addEventListener('search',searchChats);chatSearch.addEventListener('keydown',e=>{if(e.key==='Enter'){e.preventDefault();searchChats();}});}
  async function pollAgent(ex) {
    let after=0,netFailures=0;
    render();
    while(asking===ex && ex.auth===authGen) {
      const r=await call('turns/'+ex.turnId+'?after_event='+after);
      if(asking!==ex || ex.auth!==authGen || state!=='chat')return;
      if(!r.ok){netFailures++;agentProgress='Reconnecting';render();if(netFailures>=5){asking=null;msgs.push({role:'error',text:'Lost the turn connection. Reload this conversation to recover its saved status and logs.'});render();return;}}
      else {
        netFailures=0;
        const events=r.body.events||[];
        for(const e of events){if(!agentEvents.some(x=>x.id===e.id))agentEvents.push(e);after=Math.max(after,e.id||0);if(e.type==='tool_started')agentProgress='Using '+(e.payload?.tool||e.payload?.name||'an app tool');}
        restoreAgentDraft(events);
        after=Math.max(after,r.body.next_event_id||0);
        const t=r.body.turn;
        if(t && !['running','cancelling'].includes(t.status)) {
          asking=null;agentProgress='';
          if(t.answer) msgs.push({role:'assistant',text:t.answer,turn_id:t.id,run_ids:t.run_ids||[],scope:turnScope(t)});
          else msgs.push({role:'error',text:t.error||('Turn '+t.status),turn_id:t.id,run_ids:t.run_ids||[]});
          if(t.status==='limited'||t.status==='cancelled'||t.status==='interrupted')msgs.push({role:'error',text:'Turn '+t.status+'. Completed actions remain recorded in its logs.'});
          await refreshStrategyVersions();
          saveMsgs();render();
          await refreshConversations(conversationId);
          if(state==='chat')input.focus({preventScroll:true});
          return;
        }
      }
      render();
      await new Promise(resolve=>setTimeout(resolve,1000));
    }
  }
  if(convSelect)convSelect.addEventListener('change',()=>{if(!busy()&&convSelect.value)loadConversation(convSelect.value);});
  if(newChatBtn)newChatBtn.addEventListener('click',()=>{if(busy()||managingChat)return;conversationGeneration++;conversationOpening=false;conversationId=null;conversationArchived=false;if(chatTitle)chatTitle.value='';if(chatMeta)chatMeta.textContent='';msgs.length=0;agentEvents=[];convRun=null;lastDraftSpec=null;hideStrategyCard();convSelect.value='';saveMsgs();render();});
  if(stopBtn)stopBtn.addEventListener('click',async()=>{const ex=asking;if(!ex?.turnId||ex.cancel)return;ex.cancel=true;render();const r=await post('turns/'+ex.turnId+'/cancel');if(!r.ok){ex.cancel=false;msgs.push({role:'error',text:plain(r)});render();}});
  const CHAT_HISTORY_CAP = 50;
  const CHAT_KEY_PREFIX = 'pinelab.chat.';
  let chatKey = null;
  function loadMsgs() {
  if (!chatKey) return;
  try { const saved=JSON.parse(localStorage.getItem(chatKey)||'{}');
    if (/^[a-f0-9]{32}$/.test(saved.conversation_id||'')) conversationId=saved.conversation_id;
    if (isStrategySpec(saved.draft) && asstBytes(saved.draft)<32768) lastDraftSpec=saved.draft;
  } catch (_) {}
}
  function saveMsgs() {
  if (chatKey) try { localStorage.setItem(chatKey,JSON.stringify({conversation_id:conversationId,draft:lastDraftSpec})); } catch (_) {}
}

  const chatIdentityReady = (async () => {
    try {
      const s = await PL.session();
      const acct = (s && (s.sub || s.email)) || 'anon';
      chatKey = CHAT_KEY_PREFIX + acct;
      loadMsgs();
      if (msgs.length && panel && !panel.classList.contains('hidden')) render();
    } catch (e) {

    }
  })();

  const DEADLINE_MS = { 'login/status': 30000, 'login/start': 40000, 'login/cancel': 30000,
    logout: 60000, chat: 150000 };
  async function call(path, opts) {
    const ac = new AbortController();
    const t = setTimeout(() => ac.abort(), DEADLINE_MS[path] || 30000);
    try {
      const r = await fetch(`/api/assistant/${path}`, { credentials: 'same-origin', ...opts, signal: ac.signal });
      let b = null;
      try { b = await r.json(); } catch (e) { b = null; }
      return { status: r.status, ok: r.ok, body: b || {} };
    } catch (e) {
      return { status: ac.signal.aborted ? 504 : 0, ok: false, body: {} };
    } finally {
      clearTimeout(t);
    }
  }
  const post = (path, payload) => call(path, {
    method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload || {}) });

  const runKey = (ctx) => {
    if (!ctx) return null;
    const stable = (executedRun && executedRun.at)
      ? `${ctx.symbol}|${ctx.strategy}|${executedRun.at}`

      : `gen${resultGen}`;
    return `${stable}|${ctx.window.label}|${ctx.window.from || ''}|${ctx.window.to || ''}`;
  };
  const runLabel = (ctx) => `${ctx.symbol} ${ctx.strategy} ${ctx.window.label}`;

  const EXPIRED = 'Code expired - start again.';
  function syncRun(ctx) {
    const k = runKey(ctx);
    if (!k || k === convRun) return;
    if (asking && asking.run !== null) {

      asking.stale = true;
    }
    if (convRun !== null && msgs.length && msgs[msgs.length - 1].role !== 'divider') {
      msgs.push({ role: 'divider', text: `New run: ${runLabel(ctx)}` });
    }
    convRun = k;
  }

  let cancelNote = false;   
  function dropAuth() { authGen++; conversationGeneration++;conversationOpening=false;asking = null; msgs.length = 0; convRun = null; lastDraftSpec = null; conversationLoaded=false;agentEvents=[];previewGen++;hideStrategyCard(); }

  function plain(r, fallback) {

    if (r.status === 504) {
      return 'The connection timed out before the operation could be confirmed. Reopen the saved conversation and inspect its status and logs before retrying; accepted work may still finish.';
    }
    const e = r.body && r.body.error;

    if (r.status === 429 && /^Another assistant request/.test(e || '') && !asking) {
      return 'Another session on this account (another tab or device) is using the '
        + 'assistant right now - try again in a moment.';
    }
    if (r.status !== 500 && typeof e === 'string' && e.length && e.length < 300) return e;
    if (r.status === 500) return 'The assistant failed on the server. Try again in a moment.';
    if (r.status === 0) return 'Could not reach the Pine Lab server. Check your connection and try again.';
    if (r.status === 401) return 'Your Pine Lab session has ended. Sign in to Pine Lab again.';
    if (r.status === 404) return 'The assistant is not switched on for this server yet.';
    return fallback || `Something went wrong (error ${r.status}). Try again.`;
  }
  function stopPoll() { if (pollTimer) { clearTimeout(pollTimer); pollTimer = null; } }
  function typingText() {
  const sec=asking?.started ? Math.floor((Date.now()-asking.started)/1000) : 0;
  return (asking?.cancel ? 'Stopping after the current operation' : agentProgress || 'Working') + ' · ' + sec + 's';
}

  function setComposer(on, hasRun) {
    if (!form) return;
    form.hidden = !on;
    input.disabled = conversationArchived||managingChat||conversationOpening;
    send.disabled = busy()||conversationArchived||managingChat||conversationOpening;

    input.placeholder = hasRun
      ? 'Ask about this run, or "Build a strategy: buy when..."'
      : 'Ask a question, or "Build a strategy: buy when..."';
  }

  function render() {
    if (!body) return;
    updateChatControls();
    saveMsgs();
    body.textContent = '';
    if (signOutBtn) signOutBtn.hidden = state !== 'chat';
    if (state === 'checking' || state === 'idle') {
      body.appendChild(mk('p', 'asst-status', 'Checking your ChatGPT sign-in...'));

      const sk = mk('div', 'skel-rows');
      sk.appendChild(mk('span', 'skel-bar', ''));
      sk.appendChild(mk('span', 'skel-bar', ''));
      body.appendChild(sk);
      setComposer(false);
      return;
    }
    if (state === 'blocked') {
      const box = mk('div', 'asst-card');
      box.appendChild(mk('p', 'asst-err', blockedMsg));
      const again = mk('button', 'asst-btn', 'Try again');
      again.type = 'button';
      again.addEventListener('click', check);
      box.appendChild(again);
      body.appendChild(box);
      setComposer(false);
      return;
    }
    if (state === 'signedout') {
      const box = mk('div', 'asst-card asst-intro');
      box.appendChild(mk('h3', 'asst-h', 'Connect your agent'));
      box.appendChild(mk('p', null, 'Use ChatGPT to build a supported strategy or explain the chart and backtest on screen. '
        + 'Sign in with your own ChatGPT account. The chart and backtests also work without signing in.'));
      const go = mk('button', 'asst-btn asst-primary', 'Sign in with ChatGPT');
      go.type = 'button'; go.id = 'asstSignIn';
      go.addEventListener('click', startLogin);
      box.appendChild(go);
      if (blockedMsg) box.appendChild(mk('p', 'asst-err', blockedMsg));
      body.appendChild(box);
      setComposer(false);
      return;
    }
    if (state === 'pending' && !(login && login.code)) {

      const box = mk('div', 'asst-card');
      box.appendChild(mk('h3', 'asst-h', 'Sign in with ChatGPT'));
      const w = mk('p', 'asst-wait', 'Starting sign-in...');
      w.id = 'asstStarting';
      box.appendChild(w);
      if (blockedMsg) box.appendChild(mk('p', 'asst-err', blockedMsg));
      const cancel = mk('button', 'asst-btn', 'Cancel');
      cancel.type = 'button'; cancel.id = 'asstCancel';
      cancel.addEventListener('click', cancelLogin);
      box.appendChild(cancel);
      body.appendChild(box);
      setComposer(false);
      return;
    }
    if (state === 'pending') {
      const box = mk('div', 'asst-card');
      box.appendChild(mk('h3', 'asst-h', 'Sign in with ChatGPT'));
      box.appendChild(mk('p', 'asst-step', '1. Open the ChatGPT sign-in page (it opens in a new tab).'));
      if (login && /^https:\/\//.test(login.url || '')) {
        const a = mk('a', 'asst-btn asst-primary asst-link', 'Open ChatGPT sign-in');
        a.href = login.url; a.target = '_blank'; a.rel = 'noopener noreferrer'; a.id = 'asstLoginLink';
        box.appendChild(a);
      }
      box.appendChild(mk('p', 'asst-step', '2. Enter this code there:'));
      const row = mk('div', 'asst-code-row');
      const code = mk('code', 'asst-code', (login && login.code) || '');
      code.id = 'asstCode';
      const cp = mk('button', 'asst-btn', 'Copy');
      cp.type = 'button'; cp.setAttribute('aria-label', 'Copy the code');
      cp.addEventListener('click', () => copyText(login && login.code, cp));
      row.append(code, cp);
      box.appendChild(row);
      const wait = mk('p', 'asst-wait', 'Waiting for you to finish signing in...');
      wait.id = 'asstWait';
      box.appendChild(wait);
      if (login && login.deadline) {
        const mins = Math.max(0, Math.round((login.deadline - Date.now()) / 60000));
        box.appendChild(mk('p', 'asst-sub', `The code expires in about ${mins} minute${mins === 1 ? '' : 's'}.`));
      }
      if (blockedMsg) box.appendChild(mk('p', 'asst-err', blockedMsg));
      const cancel = mk('button', 'asst-btn', 'Cancel');
      cancel.type = 'button'; cancel.id = 'asstCancel';
      cancel.addEventListener('click', cancelLogin);
      box.appendChild(cancel);
      body.appendChild(box);
      setComposer(false);
      return;
    }

    const ctx = assistantContext();
    syncRun(ctx);
    const head = mk('div', 'asst-ctx');
    head.textContent = ctx
      ? `Reading: ${ctx.symbol} · ${ctx.strategy} · ${ctx.window.label} · ${ctx.trades_total} trades`
      : 'No backtest on screen - the assistant sees your chart (symbol, interval, indicators) but no trades. '
        + 'Run one for answers about your trades.';
    if (!ctx) head.id = 'asstNoRun';

    const w = ctx && ctx.window;
    if (w && w.from && w.trades_in_full_run != null) {
      const note = mk('div', 'asst-ctx-narrow',
        `Only the ${w.label} range is being read: ${w.trades_in_window} of ${w.trades_in_full_run} `
        + 'trades. Pick All on the chart\'s range bar to ask about the whole run.');
      note.id = 'asstNarrowNote';
      head.appendChild(note);
    }
    body.appendChild(head);

    if (!msgs.length) {
      body.appendChild(mk('p', 'asst-sub', 'Choose a workflow below to prepare a message, '
        + 'or describe your idea in the composer. Review it, then press Send.'));
    }
    const list = mk('div', 'asst-list');
    list.setAttribute('role', 'log');
    list.setAttribute('aria-label', 'Conversation');
    for (const m of msgs) {
      if (m.role === 'divider') {
        const d = mk('div', 'asst-divider', m.text);
        d.setAttribute('role', 'separator');
        list.appendChild(d);
        continue;
      }
      const row = mk('div', `asst-row asst-row--${m.role === 'user' ? 'user' : 'assistant'}`);

      const bub = m.role === 'assistant'
        ? mk('div', 'asst-bubble asst-md') : mk('div', `asst-bubble${m.role === 'error' ? ' asst-bubble--error' : ''}`, m.text);
      if (m.role === 'assistant') bub.appendChild(asstMarkdown(m.text));
      row.appendChild(bub);
      if (m.scope?.symbol) {
        const screen=assistantScreen();
        const moved=m.scope.symbol!==screen.symbol || (m.scope.run_id && m.scope.run_id!==screen.saved_run?.id);
        row.appendChild(mk('div','asst-turn-context',
          (moved ? 'Earlier chart context: ' : 'Context when asked: ') + m.scope.symbol
          + (m.scope.strategy ? ' · '+m.scope.strategy : '')
          + (m.scope.run_id ? ' · retained run #'+m.scope.run_id : '')));
      }
      if (m.role === 'assistant') {
        const cp = mk('button', 'asst-copy', 'Copy');
        cp.type = 'button'; cp.setAttribute('aria-label', 'Copy this answer');
        cp.addEventListener('click', () => copyText(m.text, cp));
        row.appendChild(cp);
      }
      if (m.role === 'assistant' && m.action) {
        const a = m.action;
        const known = asstRunnable().find((x) => x.family === a.family);
        const live = m.arev === asstActionRev(a.family);
        const go = mk('button', 'asst-btn asst-run', live
          ? `Run on chart: ${known ? known.name : a.family} on ${a.symbol}`
          : 'Chart changed since this answer - ask again to run it');
        go.type = 'button';
        go.disabled = !live || asstRunBusy;
        go.addEventListener('click', () => runAction(a, m.arev));
        row.appendChild(go);
      }
      if(m.turn_id && m.role!=='user') {
        const runLinks=new Set(m.run_ids||[]);
        for (const event of agentEvents.filter(e=>e.turn_id===m.turn_id&&e.type==='tool_result')) {
          const payload=event.payload,receipt=payload?.receipt;
          if(payload.name==='get_run' && receipt?.ok && Number.isInteger(receipt.response?.run?.id)) runLinks.add(receipt.response.run.id);
          if(payload.name==='compare_runs') for(const item of receipt?.runs||[]) if(Number.isInteger(item.run?.id))runLinks.add(item.run.id);
        }
        for(const id of runLinks) { const b=mk('button','asst-btn','Show run #'+id+' on chart');b.type='button';b.addEventListener('click',()=>openSavedRun(id,b));row.appendChild(b); }
        if(m.role!=='user') { const details=mk('details','asst-turn-log');details.appendChild(mk('summary',null,'Prompts, replies and tool receipts'));
          const pre=mk('pre',null,JSON.stringify(agentEvents.filter(e=>e.turn_id===m.turn_id),null,2));details.appendChild(pre);row.appendChild(details); }
      }
      list.appendChild(row);
    }
    if (busy()) {
      const row = mk('div', 'asst-row asst-row--assistant');
      const t = mk('div', 'asst-bubble asst-typing', typingText());
      t.id = 'asstTyping';
      t.setAttribute('role', 'status');
      row.appendChild(t);
      list.appendChild(row);
      const steps=mk('div','asst-agent-steps');steps.id='asstAgentSteps';steps.textContent=agentEvents.filter(e=>e.type==='tool_started'||e.type==='tool_result').slice(-6).map(e=>(e.type==='tool_started'?'Started: ':'Finished: ')+(e.payload?.tool||e.payload?.name||'app tool')).join('\n');list.appendChild(steps);
    }
    body.appendChild(list);
    setComposer(true, !!ctx);
    if (msgs.length || busy()) body.scrollTop = body.scrollHeight;
  }

  async function runAction(a, rev) {
    if (asstRunBusy) return;
    if (rev !== asstActionRev(a.family)) {
      msgs.push({ role: 'error', text: 'The chart changed since that answer, so its Run button is retired. Ask again.' });
      render(); return;
    }
    if (a.symbol !== symbolSelect.value) {
      msgs.push({ role: 'error', text: `The chart is on ${symbolSelect.value}, not ${a.symbol}. `
        + `Switch the chart to ${a.symbol} first, then press Run on chart again.` });
      render(); return;
    }
    if (!asstRunnable().some((x) => x.family === a.family)) {
      msgs.push({ role: 'error', text: 'That strategy is no longer in the strategy picker, so it cannot be run.' });
      render(); return;
    }

    const pin = { symbol: a.symbol, family: 'saved:' + a.family };
    asstRunBusy = true;
    render();
    try {
      if (a.family.startsWith('user_')) await backtestFamily(a.family);
      else { setChosenFamily(a.family); await runBacktest(pin); }
    } finally {
      asstRunBusy = false;
      render();
    }
  }
  async function copyText(text, btn) {
    if (!text) return;
    let ok = false;
    try { await navigator.clipboard.writeText(text); ok = true; } catch (e) { ok = false; }
    if (btn) {
      const was = btn.textContent;
      btn.textContent = ok ? 'Copied' : 'Copy failed';
      setTimeout(() => { btn.textContent = was; }, 1500);
    }
  }

  function go(s, msg) {

    if (s === 'signedout' || s === 'pending') dropAuth();
    state = s; blockedMsg = msg || ''; render(); if(s==='chat'&&!conversationLoaded)refreshConversations();
  }

  function schedulePoll(g) {
    stopPoll();
    if (g !== opGen || state !== 'pending') return;
    pollTimer = setTimeout(async () => {
      pollTimer = null;
      if (g !== opGen || state !== 'pending') return;
      if (login && login.deadline && Date.now() > login.deadline) {

        opGen++; login = null;
        go('signedout', EXPIRED);
        return;
      }
      const r = await call('login/status');
      if (g !== opGen || state !== 'pending') return;
      applyStatus(r);
      schedulePoll(g);
    }, 3000);
  }

  async function check() {
    const g = ++opGen;
    stopPoll();
    go('checking');
    const r = await call('login/status');
    if (g !== opGen) return;
    applyStatus(r);
    schedulePoll(g);
  }
  async function quietCheck() {
    const g = ++opGen;
    const r = await call('login/status');
    if (g !== opGen || state !== 'chat') return;
    if (r.ok && r.body.signed_in === true) return;   
    applyStatus(r);
    schedulePoll(g);
  }
  function applyStatus(r) {
    if (!r.ok) {
      if (state === 'pending' && r.status !== 401 && r.status !== 404) {
        blockedMsg = 'Could not check your sign-in just now - still trying.'; render(); return;
      }
      stopPoll();
      if (r.status === 401) dropAuth();     
      go('blocked', plain(r, 'Could not check your ChatGPT sign-in. Try again.'));
      return;
    }
    const b = r.body;
    if (b.signed_in === true) { stopPoll(); login = null; go('chat'); return; }
    if (b.signed_in === false && b.pending) {

      const l = parseLogin(b);
      if (!l.id && login) l.id = login.id;  
      if ((l.url && l.code) || !(login && login.code)) login = l;
      if (state !== 'pending') go('pending'); else { blockedMsg = ''; render(); }
      return;
    }
    if (b.signed_in === false) {
      stopPoll();
      if (state === 'pending') {
        const expired = login && login.deadline && Date.now() > login.deadline;
        login = null;
        const note = cancelNote ? 'Sign-in cancelled.' : expired ? EXPIRED
          : 'The sign-in was not finished in time, or it was stopped. Start again.';
        cancelNote = false;
        go('signedout', note);
      } else {
        const note = cancelNote ? 'Sign-in cancelled.' : undefined;
        cancelNote = false;
        go('signedout', note);
      }
      return;
    }

    if (state === 'pending') { blockedMsg = 'Could not check your sign-in just now - still trying.'; render(); return; }
    stopPoll();
    go('blocked', 'Could not check your ChatGPT sign-in. Try again.');
  }
  function parseLogin(b) {
    const url = b.url || b.verification_uri || '';
    const code = b.code || b.user_code || '';
    let deadline = null;
    if (b.expires_at != null) {
      const v = typeof b.expires_at === 'number' ? (b.expires_at < 1e12 ? b.expires_at * 1000 : b.expires_at)
        : Date.parse(b.expires_at);
      if (Number.isFinite(v)) deadline = v;
    } else if (Number.isFinite(b.expires_in)) deadline = Date.now() + b.expires_in * 1000;
    return { url, code, deadline, id: typeof b.login_id === 'string' ? b.login_id : null };
  }
  async function startLogin() {
    const g = ++opGen;
    stopPoll();
    const btn = el('asstSignIn');
    if (btn) { btn.disabled = true; btn.textContent = 'Starting sign-in...'; }
    const r = await post('login/start');
    if (g !== opGen) return;
    if (!r.ok) { go('signedout', plain(r, 'ChatGPT sign-in did not start. Try again.')); return; }
    if (r.body.state === 'signed_in' || r.body.signed_in === true) { go('chat'); return; }
    const l = parseLogin(r.body);
    if (!(l.url && l.code) && r.body.state !== 'pending' && !r.body.pending) {
      go('signedout', 'ChatGPT sign-in did not start. Try again.'); return;
    }
    login = l;                      
    go('pending');
    schedulePoll(g);
  }
  async function cancelLogin() {

    const g = ++opGen;
    stopPoll();
    const btn = el('asstCancel');
    if (btn) { btn.disabled = true; btn.textContent = 'Cancelling...'; }

    const r = await post('login/cancel', login && login.id ? { login_id: login.id } : {});
    if (g !== opGen) return;
    if (r.ok && r.body.ok === true) {

      login = null;
      cancelNote = true;
      check();
      return;
    }

    if (r.status === 409) { login = null; check(); return; }
    blockedMsg = 'Could not cancel the sign-in - try again.';
    render();
    schedulePoll(g);
  }
  async function signOut() {
    const g = ++opGen;
    signOutBtn.disabled = true;
    const r = await post('logout');
    signOutBtn.disabled = false;

    if (r.ok && r.body.ok === true && r.body.signed_in === false) {
      stopPoll(); login = null; dropAuth();
      check();
      return;
    }

    if (r.status === 401) {
      stopPoll(); login = null; dropAuth();
      go('blocked', plain(r, 'Your Pine Lab session has ended. Sign in to Pine Lab again.'));
      return;
    }
    if (g !== opGen) return;
    msgs.push({ role: 'error', text: 'Could not confirm sign-out - try again' });
    render();
  }
  async function ask(q) {
  const question=String(q||'').trim();
    if (!question || busy() || conversationArchived || managingChat || conversationOpening || state!=='chat') return;
  if (question.length>ASST_MAX_Q) { msgs.push({role:'error',text:'That question is too long.'});render();return; }
  const ctx=assistantContext() || {...ASST_NO_RUN,existing_strategies:asstStrategyNames(),screen:assistantScreen()};
  if (lastDraftSpec && asstBytes({...ctx,draft_strategy_spec:lastDraftSpec})<ASST_MAX_CTX_BYTES) ctx.draft_strategy_spec=lastDraftSpec;
  const ex={auth:authGen,started:Date.now(),screen:asstScreenRev(),run:runKey(assistantContext()),agent:true};
  asking=ex;agentProgress='Starting';agentEvents=[];hideStrategyCard();previewGen++;
  msgs.push({role:'user',text:question});input.value='';render();
  const r=await post('turns/start',{conversation_id:conversationId||undefined,question,context:ctx});
  if (asking!==ex || ex.auth!==authGen) return;
  if (!r.ok || !r.body.turn_id) { asking=null;msgs.push({role:'error',text:plain(r)});render();return; }
  conversationId=r.body.conversation_id;ex.turnId=r.body.turn_id;saveMsgs();
  await pollAgent(ex);
}

  async function engineCall(path, opts) {
    try {
      const r = await fetch(`${BACKTEST_API}/${path}`, { credentials: 'same-origin', ...opts });
      let b = null;
      try { b = await r.json(); } catch (e) { b = null; }
      return { status: r.status, ok: r.ok, body: b || {} };
    } catch (e) {
      return { status: 0, ok: false, body: {} };
    }
  }
  const enginePost = (path, payload) => engineCall(path, {
    method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(payload || {}) });

  function stripFencedJson(text) {
    const cleaned = String(text || '').replace(/```json\s*\n[\s\S]*?```/i, '').trim();
    return cleaned || 'Here is the strategy, shown below.';
  }

  function extractFencedJson(text) {
    for (const m of String(text || '').matchAll(/```json\s*\n([\s\S]*?)```/gi)) {
      let o;
      try { o = JSON.parse(m[1]); } catch (e) {
        if (/"spec_version"/.test(m[1])) return undefined;   
        continue;
      }
      if (isStrategySpec(o)) return o;
    }
    return null;
  }
  function getPath(obj, path) {

    const parts = String(path).slice(2).match(/[^.[\]]+|\[\d+\]/g) || [];
    let cur = obj;
    for (const p of parts) {
      cur = cur == null ? cur : cur[p.startsWith('[') ? Number(p.slice(1, -1)) : p];
    }
    return cur;
  }

  let labelSpec = null;   
  const FIELD_LABEL = { macd: 'MACD line', signal: 'MACD signal line', hist: 'MACD histogram',
    upper: 'upper band', mid: 'middle band', lower: 'lower band' };
  const SESSION_LABEL = { or_high: 'opening-range high', or_low: 'opening-range low',
    pd_high: "prior day's high", pd_low: "prior day's low", pd_close: "prior day's close",
    gap_pct: 'gap %' };
  const findInd = (id) => ((labelSpec && labelSpec.indicators) || []).find((i) => i.id === id);
  const REF_LABEL = (ref) => {
    if (!ref) return '?';
    if ('const' in ref) return String(ref.const);
    if ('indicator' in ref) {
      const ind = findInd(ref.indicator);
      const base = ind ? indicatorLabel(ind) : String(ref.indicator).replace(/_/g, ' ');
      if (!ref.field) return base;
      if (ind && ind.kind === 'bb') return `${base} ${FIELD_LABEL[ref.field] || ref.field}`;
      return FIELD_LABEL[ref.field] || `${base} ${ref.field}`;
    }
    if ('price' in ref) return `the ${ref.price}`;
    if ('session' in ref) return SESSION_LABEL[ref.session] || String(ref.session).replace(/_/g, ' ');
    return '?';
  };
  const IND_FIELD_WORD = { length: 'length (bars)', fast: 'fast length', slow: 'slow length',
    signal: 'signal length', mult: 'band width (x std dev)', bars: 'bars' };
  const EXIT_WORD = { stop: 'Stop distance', take_profit: 'Take-profit distance',
    trailing: 'Trailing-stop distance' };
  function tunableLabel(spec, name, path) {
    let m = /^\$\.indicators\[(\d+)\]\.(\w+)$/.exec(path || '');
    if (m) {
      const ind = (spec.indicators || [])[Number(m[1])];
      const same = (spec.indicators || []).filter((i) => ind && i.kind === ind.kind);
      const nm = ind ? (IND_NAME[ind.kind] || ind.kind) + (same.length > 1 ? ` #${same.indexOf(ind) + 1}` : '') : 'Indicator';
      return `${nm} ${IND_FIELD_WORD[m[2]] || m[2]}`;
    }
    m = /^\$\.exits\.(stop|take_profit|trailing)\.value$/.exec(path || '');
    if (m) {
      const d = spec.exits[m[1]];
      return `${EXIT_WORD[m[1]]} (${d && d.mode === 'atr' ? 'x ATR' : '%'})`;
    }
    if (path === '$.exits.max_bars') return 'Max bars in a trade';
    m = /^\$\.entry\.(long|short)\.sequence\.within_bars$/.exec(path || '');
    if (m) return `${m[1] === 'long' ? 'Long' : 'Short'} entry: max bars from setup to entry`;
    m = /^\$\.(entry|exits\.indicator_exit)\.(long|short)\b/.exec(path || '');
    if (m) return `${m[2] === 'long' ? 'Long' : 'Short'} ${m[1] === 'entry' ? 'entry' : 'exit'} level`;
    return String(name).replace(/_/g, ' ');
  }

  function condLabel(cond, nested = false) {
    if (!cond) return '(none)';
    const op = cond.op;
    if (op === 'and' || op === 'or') {
      const inner = cond.terms.map((t) => condLabel(t, true)).join(` ${op.toUpperCase()} `);
      return nested ? `(${inner})` : inner;
    }
    if (['gt', 'lt', 'gte', 'lte'].includes(op)) {
      const sym = { gt: '>', lt: '<', gte: '>=', lte: '<=' }[op];
      return `${REF_LABEL(cond.left)} ${sym} ${REF_LABEL(cond.right)}`;
    }
    if (op === 'cross_above' || op === 'cross_below') {
      return `${REF_LABEL(cond.left)} crosses ${op === 'cross_above' ? 'above' : 'below'} ${REF_LABEL(cond.right)}`;
    }
    if (op === 'rising' || op === 'falling') return `${REF_LABEL(cond.ref)} ${op} for ${cond.bars} bar(s), strictly`;
    return JSON.stringify(cond);
  }
  function sideLabel(se) {
    if (!se) return null;
    if (se.condition) return condLabel(se.condition);
    const s = se.sequence;
    return `arm when ${condLabel(s.arm)}, then enter when ${condLabel(s.then)} within ${s.within_bars} bar(s)`;
  }

  const IND_NAME = { sma: 'SMA', ema: 'EMA', rsi: 'RSI', atr: 'ATR', bb: 'Bollinger Bands',
    macd: 'MACD', vwap: 'VWAP', opening_range: 'opening range', prior_day: "prior day's range",
    gap_pct: 'gap %' };
  function indicatorLabel(i) {
    if (i.kind === 'vwap') return 'VWAP';
    if (i.kind === 'prior_day') return "Prior day's high/low/close";
    if (i.kind === 'gap_pct') return "Gap % from prior session's close";
    if (i.kind === 'opening_range') return `${i.bars}-bar opening range`;
    if (i.kind === 'bb') return `${i.length}-period Bollinger Bands (×${i.mult})`;
    if (i.kind === 'macd') return `MACD (${i.fast}/${i.slow}/${i.signal})`;
    return `${i.length}-period ${IND_NAME[i.kind] || i.kind}`;
  }
  function distLabel(d, verb) {
    if (!d) return null;
    return d.mode === 'pct' ? `${d.value}% ${verb}` : `${d.value}x ATR ${verb}`;
  }
  function renderStrategyPreview(spec, tunables, executionContract) {
    labelSpec = spec;
    stratRules.textContent = '';
    const ul = mk('ul');
    const nameLi = mk('li');
    nameLi.appendChild(mk('b', null, spec.name));
    ul.appendChild(nameLi);
    ul.appendChild(mk('li', null,
      spec.direction === 'both' ? 'Trades both long and short'
        : `${spec.direction === 'long' ? 'Long' : 'Short'} only`));
    ul.appendChild(mk('li', null, `Indicators: ${spec.indicators.map(indicatorLabel).join(', ')}`));
    if (spec.entry.long) ul.appendChild(mk('li', null, `Long entry: ${sideLabel(spec.entry.long)}`));
    if (spec.entry.short) ul.appendChild(mk('li', null, `Short entry: ${sideLabel(spec.entry.short)}`));
    const ex = spec.exits;
    const tp = distLabel(ex.take_profit, 'take profit');
    if (tp) ul.appendChild(mk('li', null, tp));
    const sl = distLabel(ex.stop, 'stop');
    if (sl) ul.appendChild(mk('li', null, sl));
    const tr = distLabel(ex.trailing, 'trailing stop');
    if (tr) ul.appendChild(mk('li', null, tr));
    if (ex.max_bars) ul.appendChild(mk('li', null, `Exit after ${ex.max_bars} bars in the trade`));
    if (ex.indicator_exit && ex.indicator_exit.long) ul.appendChild(mk('li', null, `Exit long when: ${condLabel(ex.indicator_exit.long)}`));
    if (ex.indicator_exit && ex.indicator_exit.short) ul.appendChild(mk('li', null, `Exit short when: ${condLabel(ex.indicator_exit.short)}`));
    ul.appendChild(mk('li', null, spec.session.rth_only !== false
      ? 'Regular trading hours only' : 'Trades outside regular hours too'));
    ul.appendChild(mk('li', null, 'End-of-day liquidation enabled.'));
    stratRules.appendChild(ul);
    stratExecNote.textContent = Array.isArray(executionContract?.summary)
      ? executionContract.summary.join(' ')
      : 'Execution assumptions were not recorded with this preview. Revalidate it to inspect the current compiler contract before saving.';
    stratTunables.textContent = '';
    const dl = mk('dl');
    const rows = Object.keys(tunables).map((name) => ({
      label: tunableLabel(spec, name, tunables[name].path), v: getPath(spec, tunables[name].path) }))
      .sort((a, b) => a.label.localeCompare(b.label));
    for (const row of rows) {
      dl.appendChild(mk('dt', null, row.label));
      dl.appendChild(mk('dd', null, String(row.v)));
    }
    stratTunables.appendChild(dl);
    stratError.hidden = true;
    stratCard.hidden = false;
  }

  function plainSpecError(msg, spec) {
    const label = (path) => {
      const m = /^\$\.indicators\[(\d+)\](?:\.(\w+))?/.exec(path);
      const key = (path.match(/(\w+)\]?$/) || [, ''])[1].replace(/_/g, ' ');
      if (m) {
        const ind = spec && Array.isArray(spec.indicators) ? spec.indicators[Number(m[1])] : null;
        let name = `indicator ${Number(m[1]) + 1}`;
        try { if (ind) name = indicatorLabel(ind); } catch (e) {  }
        return m[2] ? `the ${name}'s ${m[2].replace(/_/g, ' ')}` : `the ${name}`;
      }
      return `the ${key || 'strategy'} setting`;
    };
    let s = String(msg || '').replace(/\$\.[\w.[\]]+/g, (p) => label(p));
    s = s.replace(/:\s*must be an integer in \[(-?[\d.]+),\s*(-?[\d.]+)\]/g, ' must be a whole number from $1 to $2')
      .replace(/:\s*must be (a number )?in \[(-?[\d.]+),\s*(-?[\d.]+)\]/g, ' must be between $2 and $3')
      .replace(/^(the [^:]{1,80}?):\s+/, '$1 - ')
      .replace(/,\s*got ([^,;]+)/g, ' (it was $1)');
    s = s.charAt(0).toUpperCase() + s.slice(1);
    return `That strategy could not be validated: ${s}`.replace(/(validated:\s*)That strategy could not be validated\.?\s*/i, '$1');
  }
  function hideStrategyCard(errMsg) {
    pendingSpec = null;

    if (stratSaveBtn) { stratSaveBtn.disabled = true; stratSaveBtn.textContent = 'Save & backtest'; }
    if (errMsg) {
      stratCard.hidden = false;
      stratRules.textContent = ''; stratExecNote.textContent = ''; stratTunables.textContent = '';
      stratError.textContent = errMsg; stratError.hidden = false;
    } else {
      stratCard.hidden = true;
    }
  }

  let previewGen = 0;
  async function maybeShowStrategyPreview(answerText) {
    const myGen = ++previewGen;
    if (stratSaveBtn) stratSaveBtn.disabled = true;
    const parsed = extractFencedJson(answerText);
    if (parsed === null) { hideStrategyCard(); return; }   
    if (parsed === undefined) { hideStrategyCard('Could not read the proposed strategy (invalid JSON).'); return; }
    const r = await enginePost('strategy-preview', { spec: parsed });
    if (myGen !== previewGen) return;    
    if (r.ok && r.body.spec) {
      pendingSpec = r.body.spec;
      lastDraftSpec = r.body.spec;
      saveMsgs();
      renderStrategyPreview(r.body.spec, r.body.tunables || {},r.body.execution_contract);
      if (stratSaveBtn) { stratSaveBtn.disabled = false; stratSaveBtn.textContent = 'Save & backtest'; }
    } else {
      hideStrategyCard(r.status === 400 || r.status === 422
        ? plainSpecError(plain(r, 'it did not pass the checks.'), parsed)
        : plain(r, 'That strategy could not be validated.'));
    }
  }
  async function refreshStrategyVersions() {
    try {
      const available = await fetchJson('/api/strategies-available');
      communityMode = available.community_mode === true;
      communityDefaultFamily = communityMode ? available.default : null;
      if (communityMode) {
        for (const old of document.querySelectorAll('#stratChooser .sc-opt:not(.sc-opt--saved)')) old.remove();
        backtestForm.classList.add('fam-custom');
      }
    } catch (_) {  }
    const r = await engineCall('strategy-list', { method: 'GET' });
    if (!r.ok || !r.body.strategies) {
      versionsBox.hidden = true; savedStrategyNames = []; renderSavedFamilyRadios(); return;
    }
    const slugs = Object.keys(r.body.strategies);
    if (!slugs.length) {
      versionsBox.hidden = true; savedStrategyNames = []; renderSavedFamilyRadios(); return;
    }

    savedStrategyNames = slugs.flatMap((slug) =>
      r.body.strategies[slug].map((row) => ({ family: row.family, slug, version: row.version })));
    versionsList.textContent = '';
    for (const slug of slugs) {
      for (const row of r.body.strategies[slug]) {
        const line = mk('div', 'asst-strategy-version-row');
        line.appendChild(mk('span', null, `${slug} v${row.version}`));
        const btn = mk('button', 'asst-btn', 'Backtest');
        btn.type = 'button';
        btn.addEventListener('click', () => backtestFamily(row.family, btn));
        line.appendChild(btn);
        versionsList.appendChild(line);
      }
    }
    versionsBox.hidden = false;

    if (versionsToggle && versionsList) {
      versionsToggle.setAttribute('aria-expanded', 'false');
      versionsList.hidden = true;
    }
    if (versionsLabel) {
      const n = savedStrategyNames.length;
      versionsLabel.textContent = `Saved strategies (${n})`;
    }
    renderSavedFamilyRadios();
  }

  async function backtestFamily(family, btn, knownSpec) {   
    const sym = symbolSelect.value, tk = { rt: beginScreenLoad(sym), began: false, done: false, threw: null };
    try { await backtestFamilyInner(family, btn, knownSpec, tk); } catch (e) { tk.threw = e; throw e; } finally {
      screenDepsFor(sym).then((d) => tk.rt.finish(runLost(sym, d, tk), runReason(sym, d, tk)));
    }
  }
  async function backtestFamilyInner(family, btn, knownSpec, tk = {}) {
    const nav = beginNavigation('assistant-backtest');   
    nav.rt = tk.rt; nav.tk = tk;   
    if (savedRunView) await loadAll(nav);   
    if (!nav.current()) return;   
    const symbol = symbolSelect ? symbolSelect.value : null;
    if (!symbol) { hideStrategyCard('Pick a symbol on the chart first.'); return; }
    if (btn) { btn.disabled = true; btn.textContent = 'Running...'; }
    const mySeq = nav.t;

    let [specRes, r] = await Promise.all([
      engineCall(`strategy-get?name=${encodeURIComponent(family)}`, { method: 'GET' }),
      enginePost('backtest', { symbol, family, params: {} }),
    ]);
    if (!(specRes.ok && specRes.body && specRes.body.spec) && knownSpec) {
      specRes = { ok: true, body: { spec: knownSpec } };
    }
    if (btn) { btn.disabled = false; btn.textContent = 'Backtest'; }
    if (!ownsPlot(mySeq)) { refusePlot(); return; }   
    if (!r.ok) { hideStrategyCard(plain(r, 'That backtest failed.')); return; }
    tk.began = true;
    const data = r.body;

    setChosenFamily(`saved:${family}`);

    if (!data.symbol) data.symbol = symbol;
    activeBuilderStrategy = specRes.ok && specRes.body.spec
      ? { family, spec: specRes.body.spec } : null;

    const famVer = (String(family).match(/_v(\d+)$/) || [])[1];
    if (activeBuilderStrategy) {
      activeBuilderStrategy.label = activeBuilderStrategy.spec.name + (famVer ? ` v${famVer}` : '');
      data._customStrategyName = activeBuilderStrategy.label;
    }

    const sha = specRes.ok && specRes.body ? specRes.body.spec_sha256 : null;
    if (activeBuilderStrategy && sha) {
      persistRun(symbol, { family, spec_sha256: sha, spec: activeBuilderStrategy.spec }, data);
    } else {
      forgetSavedRun();
      persistNote = 'not saved: the strategy\'s fingerprint could not be read, so a reload could not check it';
    }

    resultProvenance = { kind: 'live', at: new Date().toISOString() };
    if (data.trades === 0) {

      executionNote = null;
      executionProxyOnly = false;
      setChartMarkers([]);
      clearTester(`This run made no trades: ${data.reason || 'the engine gave no reason'}.`);

      showStrategyOverlays(data, symbol);
      executedRun = { params: { family, symbol }, trades: 0, at: new Date().toISOString() };
    } else {

      const verified = applyExecutionVerification(data);
      selectLiveBacktestOption();
      setChartMarkers(tradeListToMarkers(data.trade_list || [], false));
      showStrategyOverlays(data, symbol);
      statusLine.title = 'markers from the saved strategy run you just ran';
      executedRun = { params: { family, symbol }, trades: data.trades,

                      name: activeBuilderStrategy ? activeBuilderStrategy.spec.name : null,
                      at: new Date().toISOString(),
                      inputVerified: verified.inputVerified,
                      inputProxyOnly: verified.inputProxyOnly,
                      dataFile: verified.dataFile };
      renderTester(data);
    }

    showExecutionNote();
    if (window.PineObjectTree) window.PineObjectTree.render();
    tk.done = true;

    const s = data.stats || {};
    const displayName = data._customStrategyName || family;
    const pf = Number.isFinite(s.profit_factor) ? s.profit_factor.toFixed(2) : '—';
    const wr = Number.isFinite(s.win_rate_pct) ? `${s.win_rate_pct.toFixed(2)}%` : '—';
    msgs.push({ role: 'assistant', text:
      `${displayName} on ${symbol}: ${data.trades} trades, net P&L ${fmtMoney(s.net_profit)}, `
      + `profit factor ${pf}, win rate ${wr}.` });
    render();
  }
  if (stratSaveBtn) stratSaveBtn.addEventListener('click', () => {
    if (!pendingSpec || stratSaveBtn.disabled || busy()) return;
    ask('Save the exact validated draft shown here, then backtest that saved version on my current chart. Keep every rule and its name unchanged.');
  });
  refreshStrategyVersions();

  if (panel && window.MutationObserver) {
    let wasHidden = panel.classList.contains('hidden');
    new MutationObserver(() => {
      const hid = panel.classList.contains('hidden');
      if (wasHidden && !hid) refreshStrategyVersions();
      wasHidden = hid;
    }).observe(panel, { attributes: true, attributeFilter: ['class'] });
  }
  document.addEventListener('visibilitychange', () => {
    if (document.visibilityState === 'visible') refreshStrategyVersions();
  });

  if (form) {
    form.addEventListener('submit', (e) => { e.preventDefault(); ask(input.value); });
    input.addEventListener('keydown', (e) => {
      if (e.key === 'Enter' && !e.shiftKey && !e.isComposing) { e.preventDefault(); ask(input.value); }
    });
    input.addEventListener('input', () => {
      input.style.height = 'auto';
      input.style.height = `${Math.min(input.scrollHeight, 140)}px`;
    });
  }
  if (signOutBtn) signOutBtn.addEventListener('click', signOut);

  return {

    open() {
      if (state === 'pending') { render(); return; }
      if (state === 'chat') { render(); quietCheck(); return; }
      check();
    },

    runChanged() { if (panel && !panel.classList.contains('hidden') && state === 'chat') render(); },

    backtestFamily(family) { return backtestFamily(family); },
  };
})();

const rightRail = el('rightRail');

const moreToggle = el('moreToggle');
function sheetOpen() {
  return document.body.classList.contains('mtools') || !!(moreToggle && moreToggle.checked);
}
let moreOpener = null;   
function setMobileSheet(open) {
  const was = sheetOpen();
  if (open && !was) moreOpener = document.activeElement;

  if (open && document.body.classList.contains('mresults')) leaveResults('none');
  document.body.classList.toggle('mtools', open);
  if (moreToggle) moreToggle.checked = open;
  const b = rightRail && rightRail.querySelector('button[data-panel="data"]');
  if (b) b.classList.toggle('active', open);
  if (!open && was && moreOpener && moreOpener !== document.body && moreOpener.isConnected) {
    moreOpener.focus({ preventScroll: true });
  }
  if (!open) moreOpener = null;
}
if (moreToggle) moreToggle.addEventListener('change', () => setMobileSheet(moreToggle.checked));

chartContainer.addEventListener('pointerdown', () => { if (sheetOpen()) setMobileSheet(false); });
document.addEventListener('keydown', (e) => {
  if (e.key === 'Escape' && sheetOpen()) setMobileSheet(false);
});
if (rightRail) rightRail.addEventListener('click', (e) => {
  const b = e.target.closest('button');
  if (!b) return;
  if (PHONE_MQ.matches) {
    if (b.dataset.panel === 'data') {

      const wasDraw = document.body.classList.contains('mdraw');
      document.body.classList.remove('mdraw');
      setMobileSheet(!wasDraw && !sheetOpen());
      return;               
    }
    setMobileSheet(false);  
    closeTradeSheet();
    if (b.dataset.panel === 'results') {

      if (resultsOpen()) {
        resTabTop[resTab] = 0;
        const p = resPanelOf(resTab);
        if (p) p.scrollTop = 0;
        return;
      }
      openResults(); return;
    }
    if (document.body.classList.contains('mresults')) leaveResults(null);
    if (b.dataset.panel !== 'none') showBackToResults(false);
  }
  setRailActive(b.dataset.panel);
  const panel = el('watchPanel');
  const tree = el('objectPanel');
  if (!panel) return;

  const keepRange = chart && !PHONE_MQ.matches ? chart.timeScale().getVisibleLogicalRange() : null;
  const restoreRange = () => {
    if (!keepRange) return;
    resizeAllCharts();
    try { chart.timeScale().setVisibleLogicalRange(keepRange); } catch {  }
  };

  panel.classList.toggle('hidden', b.dataset.panel !== 'watch');
  const asst = el('assistantPanel');
  if (asst) {
    asst.classList.toggle('hidden', b.dataset.panel !== 'assistant');
    if (b.dataset.panel === 'assistant') {
      Assistant.open();

      if (getComputedStyle(asst).position !== 'fixed') {
        if (asst.getBoundingClientRect().top > window.innerHeight * 0.5) {
          asst.scrollIntoView({ block: 'start' });
        }
        el('asstInput')?.focus({ preventScroll: true });
      }
    }
  }
  if (histPanel) {
    histPanel.classList.toggle('hidden', b.dataset.panel !== 'history');
    if (b.dataset.panel === 'history') histOpen();
  }
  if (tree) {
    tree.classList.toggle('hidden', b.dataset.panel !== 'tree');
    if (b.dataset.panel === 'tree' && window.PineObjectTree) window.PineObjectTree.render();
  }
  restoreRange();
});

const tradeList = el('tradeList');
const tradeSheet = el('tradeSheet');
const backToResultsBtn = el('backToResults');
let selectedTradeNo = null;
let sheetTrade = null;

let resultGen = 0;
let tradeViewSeq = 0;
let lastRangePick = null;          
let listRows = new Map();         

function setRailActive(panel) {
  if (!rightRail) return;
  rightRail.querySelectorAll('button').forEach((x) => {
    const on = x.dataset.panel === panel;
    x.classList.toggle('active', on);
    x.setAttribute('aria-selected', on ? 'true' : 'false');
  });
  const top = el('asstTopBtn');
  if (top) top.setAttribute('aria-pressed', panel === 'assistant' ? 'true' : 'false');
}

el('asstTopBtn')?.addEventListener('click', (e) => {
  const open = e.currentTarget.getAttribute('aria-pressed') === 'true';
  rightRail?.querySelector(`button[data-panel="${open ? 'watch' : 'assistant'}"]`)?.click();
  if (!open) el('asstInput')?.focus({ preventScroll: true });
});

const RES_TABS = ['overview', 'performance', 'trades'];
const resPanelOf = (t) => (t === 'trades' ? tradeList : el(`resPanel-${t}`));
let resTab = 'overview';                 
const resTabTop = { overview: 0, performance: 0, trades: 0 };
const resultsOpen = () => document.body.classList.contains('mresults');
function saveResTabScroll() {
  const p = resPanelOf(resTab);
  if (p && resultsOpen() && !p.hidden) resTabTop[resTab] = p.scrollTop;
}
function setResTab(t, focus) {
  saveResTabScroll();
  resTab = t;
  for (const k of RES_TABS) {
    const b = el(`resTab-${k}`), p = resPanelOf(k), on = k === t;
    if (b) { b.setAttribute('aria-selected', on ? 'true' : 'false'); b.tabIndex = on ? 0 : -1; }
    if (p) p.hidden = !on;
  }
  placeResNotice();
  const p = resPanelOf(t);
  if (p) p.scrollTop = resTabTop[t] || 0;
  if (focus) { const b = el(`resTab-${t}`); if (b) b.focus({ preventScroll: true }); }
}

const resNoticeEl = el('resNotice');
function placeResNotice() {
  const ov = el('resPanel-overview'), tabs = el('resTabs');
  if (!resNoticeEl || !ov || !tabs) return;

  tabs.before(resNoticeEl);
}
function resetResTabScroll() { for (const k of RES_TABS) resTabTop[k] = 0; }
{
  const strip = el('resTabs');
  if (strip) {
    strip.addEventListener('click', (e) => {
      const b = e.target.closest('[role="tab"]');
      if (!b) return;
      const t = b.dataset.tab;

      if (t === resTab) { resTabTop[t] = 0; const p = resPanelOf(t); if (p) p.scrollTop = 0; return; }
      setResTab(t);
    });

    strip.addEventListener('keydown', (e) => {
      const i = RES_TABS.indexOf(resTab);
      const j = { ArrowRight: i + 1, ArrowLeft: i - 1, Home: 0, End: RES_TABS.length - 1 }[e.key];
      if (j == null) return;
      e.preventDefault();
      setResTab(RES_TABS[(j + RES_TABS.length) % RES_TABS.length], true);
    });
  }
}

function showBackToResults(on) {
  if (backToResultsBtn) backToResultsBtn.hidden = !on;
}

function openResults() {
  for (const id of ['watchPanel', 'assistantPanel', 'objectPanel', 'historyPanel']) {
    const p = el(id);
    if (p) p.classList.add('hidden');
  }
  showBackToResults(false);
  tradeViewSeq++;
  clearTradeFrameFailure();
  leaveTradeFraming();
  document.body.classList.add('mresults');
  setRailActive('results');

  setResTab(resTab);
}

function leaveResults(panel) {
  saveResTabScroll();
  document.body.classList.remove('mresults');
  closeTradeSheet();
  if (panel) setRailActive(panel);
}

function exitStamp(r) {
  if (r.exitTime == null) return 'open';
  const x = fmtET(r.exitTime);
  return (r.entryTime != null && etDay(r.entryTime) === x.slice(0, 10)) ? x.slice(11) : x;
}

function renderTradeList(rows, view) {
  if (!tradeList) return;
  listRows = new Map();
  tradeList.textContent = '';
  if (!rows.length) {
    const e = document.createElement('div');
    e.className = 'tl-empty';
    e.textContent = view && view.window
      ? 'No trades were entered in this range. Pick a longer range below.'
      : 'This run made no trades.';
    tradeList.appendChild(e);
    return;
  }
  const frag = document.createDocumentFragment();
  for (const r of rows) {
    listRows.set(String(r.tradeNo), r);
    const b = document.createElement('button');
    b.type = 'button';
    b.className = 'tl-row' + (r.tradeNo === selectedTradeNo ? ' sel' : '');
    if (r.tradeNo === selectedTradeNo) b.setAttribute('aria-current', 'true');
    b.dataset.trade = String(r.tradeNo);
    const l1 = document.createElement('span'); l1.className = 'tl-l1';
    const no = document.createElement('span'); no.className = 'tl-no'; no.textContent = `#${r.tradeNo}`;
    const side = document.createElement('span'); side.className = 'tl-side';
    side.textContent = r.direction === 'short' ? 'Short' : 'Long';
    l1.append(no, side);

    const pnl = document.createElement('span');
    pnl.className = 'tl-pnl ' + (r.pnl >= 0 ? 'pos' : 'neg');
    pnl.textContent = fmtCents(r.pnl);
    l1.appendChild(pnl);
    const l2 = document.createElement('span'); l2.className = 'tl-l2';
    l2.textContent = `${r.entryTime != null ? fmtET(r.entryTime) : '—'} - ${exitStamp(r)} ET`;
    b.append(l1, l2);
    frag.appendChild(b);
  }
  tradeList.appendChild(frag);
}
if (tradeList) tradeList.addEventListener('click', (e) => {
  const b = e.target.closest('.tl-row');
  if (!b) return;
  const r = listRows.get(b.dataset.trade);
  if (r) openTradeSheet(r);
});

{
  let touch = null, lastScroll = 0;

  document.addEventListener('scroll', () => { lastScroll = performance.now(); }, { passive: true, capture: true });
  document.addEventListener('touchstart', (e) => {
    const t = e.touches[0];
    touch = PHONE_MQ.matches && e.touches.length === 1 && performance.now() - lastScroll > 150
      ? { x: t.clientX, y: t.clientY, at: performance.now() } : null;
  }, { passive: true });
  document.addEventListener('touchmove', (e) => {
    const t = e.touches[0];
    if (touch && Math.hypot(t.clientX - touch.x, t.clientY - touch.y) > 10) touch = null;
  }, { passive: true });
  document.addEventListener('touchcancel', () => { touch = null; }, { passive: true });
  document.addEventListener('touchend', (e) => {
    const s = touch; touch = null;
    if (!s || e.defaultPrevented || performance.now() - s.at > 600 || lastScroll >= s.at) return;
    const b = e.target.closest && e.target.closest('button');
    if (!b || b.disabled) return;
    if (e.cancelable) e.preventDefault();   
    b.click();
  }, { passive: false });
}

function selectTrade(no) {
  selectedTradeNo = no;
  if (!tradeList) return;
  for (const x of tradeList.querySelectorAll('.tl-row.sel')) {
    x.classList.remove('sel'); x.removeAttribute('aria-current');
  }
  const row = tradeList.querySelector(`.tl-row[data-trade="${no}"]`);
  if (row) { row.classList.add('sel'); row.setAttribute('aria-current', 'true'); }
}

function openTradeSheet(r) {
  if (!tradeSheet) return;
  sheetTrade = r;
  selectTrade(r.tradeNo);
  const t = el('tsTitle');
  t.textContent = `Trade #${r.tradeNo} · ${r.direction === 'short' ? 'Short' : 'Long'}`;

  const body = el('tsBody');
  body.textContent = '';
  const sig = r.exitSignal && r.exitSignal !== 'unnamed' ? r.exitSignal
    : (r.exitTime == null ? 'open' : '—');
  const px = fmtFill;
  const items = [
    ['Entry', r.entryTime != null ? `${fmtET(r.entryTime)} ET at ${px(r.entryPrice)}` : '—'],
    ['Exit', r.exitTime != null ? `${fmtET(r.exitTime)} ET at ${px(r.exitPrice)}` : 'still open'],
    ['Size', r.qty ? fmtQty(r.qty) : 'not reported by the engine'],
    ['Exit reason', sig],
    ['Entry reason', r.signal || '—'],
    ['P&L', fmtCents(r.pnl)],
    ['Cum. P&L', `${fmtCents(r.cumPnl)} (full run)`],
  ].filter(Boolean);
  for (const [k, v] of items) {
    const dt = document.createElement('dt'); dt.textContent = k;
    const dd = document.createElement('dd'); dd.textContent = v;
    if (k === 'P&L' || k === 'Cum. P&L') {
      const n = k === 'P&L' ? r.pnl : r.cumPnl;
      dd.className = n >= 0 ? 'pos' : 'neg';
    }
    body.append(dt, dd);
  }

  if (tradeSheet.hidden) {
    sheetOpener = (tradeList && tradeList.querySelector(`.tl-row[data-trade="${r.tradeNo}"]`))
      || (document.activeElement !== document.body ? document.activeElement : null);
  }
  tradeSheet.hidden = false;
  const go = el('tsShowOnChart');
  if (go) go.focus({ preventScroll: true });
}

let sheetOpener = null;
function closeTradeSheet(restoreFocus) {
  const was = tradeSheet && !tradeSheet.hidden;
  if (tradeSheet) tradeSheet.hidden = true;
  sheetTrade = null;
  if (was && restoreFocus && sheetOpener && sheetOpener.isConnected) sheetOpener.focus({ preventScroll: true });
  sheetOpener = null;
}
document.addEventListener('keydown', (e) => {
  if (e.key === 'Escape' && tradeSheet && !tradeSheet.hidden) closeTradeSheet(true);
});

let framing = false;
let framedTrade = null;   
let framedOwner = null;   
function frameTrade(r) {
  const n = lastBars.length;
  if (!chart || !n) return;
  const idx = (t) => {
    let lo = 0, hi = n - 1, ans = 0;
    while (lo <= hi) {
      const m = (lo + hi) >> 1;
      if (lastBars[m].time <= t) { ans = m; lo = m + 1; } else hi = m - 1;
    }
    return ans;
  };
  const iE = idx(r.entryTime);
  const iX = idx(r.exitTime != null ? r.exitTime : r.entryTime);

  const pad = Math.max(12, Math.ceil((iX - iE) * 0.25)) + 1;
  const EDGE = 2;
  let from = iE - pad, to = iX + pad;
  const over = to - (n - 1 + EDGE);
  if (over > 0) { from = Math.max(-EDGE, from - over); to -= over; }
  const under = -EDGE - from;
  if (under > 0) { to = Math.min(n - 1 + EDGE, to + under); from += under; }
  const ts = chart.timeScale();

  framedLabel = null;
  let text = PHONE_MQ.matches ? markerLabelOf(r.tradeNo) : null;
  if (text) {
    const P = ts.width() || chartContainer.clientWidth;
    const lay = chart.options().layout || {};
    const ctx = (frameTrade.cv || (frameTrade.cv = document.createElement('canvas'))).getContext('2d');
    ctx.font = `${lay.fontSize || 11}px ${lay.fontFamily || 'sans-serif'}`;
    let half = ctx.measureText(text).width / 2 + 10;
    if (2 * half > P * 0.9) { text = text.split(' -> ')[0]; half = ctx.measureText(text).width / 2 + 10; }
    const mid = (from + to) / 2;
    const entry = Math.abs(iE - mid) <= Math.abs(iX - mid);
    const m = entry ? iE : iX;
    const x = () => ((m - from + 0.5) / (to - from + 1)) * P;
    for (let k = 0; k < 400 && 2 * half < P && (x() < half || x() > P - half); k++) {
      if (x() < half) from -= 1; else to += 1;
    }
    framedLabel = { entry, text };
  }
  framing = true;
  framedTrade = r;
  framedOwner = { sym: symbolSelect && symbolSelect.value, gen: resultGen };
  ts.applyOptions({ fixLeftEdge: false, fixRightEdge: false });
  ts.setVisibleLogicalRange({ from, to });
  window.__framedTrade = { tradeNo: r.tradeNo, entryIndex: iE, exitIndex: iX, from, to };
  applyMarkerDensity();   
  if (!calloutRaf) placeFramedCallout();   
}
function leaveTradeFraming() {
  if (!framing || !chart) return;
  framing = false; framedTrade = null; framedOwner = null;
  chart.timeScale().applyOptions({ fixLeftEdge: true, fixRightEdge: true });
  applyMarkerDensity();
  cancelAnimationFrame(calloutRaf);
  placeFramedCallout();   
}

function clearTradeFrameFailure() {
  window.__tradeFrameFailed = null;
  const m = el('tradeFrameMsg');
  if (m) { m.hidden = true; m.textContent = ''; }
}

async function showTradeOnChart(r) {
  closeTradeSheet();
  selectTrade(r.tradeNo);
  leaveResults('none');
  showBackToResults(true);
  const token = { gen: resultGen, seq: ++tradeViewSeq, sym: symbolSelect && symbolSelect.value };
  const owns = () => token.gen === resultGen && token.seq === tradeViewSeq
    && token.sym === (symbolSelect && symbolSelect.value);
  window.__framedTrade = null;

  if (!rawBars.length || r.entryTime < rawBars[0].time) {
    const lit = rangeBar && rangeBar.querySelector('button.active');
    const pick0 = lastRangePick;
    const end = rawBars.length ? rawBars[rawBars.length - 1].time : Date.now() / 1000;
    try {
      await reloadBarsForRange((end - r.entryTime) / 86400 + 3);
    } catch (e) {  }
    if (!owns()) {

      const want = lastRangePick !== pick0 ? lastRangePick : lit;

      const stillOwned = () => framing && framedTrade && framedOwner
        && framedOwner.sym === (symbolSelect && symbolSelect.value) && framedOwner.gen === resultGen;
      if (stillOwned()) { requestAnimationFrame(() => { if (stillOwned()) frameTrade(framedTrade); }); return; }
      if (!framing && want && token.sym === (symbolSelect && symbolSelect.value)) {
        setRangeWant(wantOf(want.dataset.days));
        applyRange(currentWant());
      }
      return;
    }
    if (lit) setRangeWant(wantOf(lit.dataset.days));
  }

  const rn = rawBars.length;
  const rawStep = rn > 1 ? Math.max(1, rawBars[rn - 1].time - rawBars[rn - 2].time) : 300;
  const endT = r.exitTime != null ? r.exitTime : r.entryTime;
  const past = rn > 0 && endT >= rawBars[rn - 1].time + Math.min(rawStep, 300);
  if (!lastBars.length || r.entryTime < lastBars[0].time || past) {
    const msg = past ? 'The chart does not reach this trade yet (it ends before the trade does). Reload the chart and try again.'
      : "Could not load the chart back to this trade's date. Try again.";
    setStatus(msg);
    const m = el('tradeFrameMsg');
    if (m) { m.textContent = msg; m.hidden = false; }
    window.__tradeFrameFailed = { tradeNo: r.tradeNo, message: msg };
    return;
  }
  clearTradeFrameFailure();

  requestAnimationFrame(() => requestAnimationFrame(() => {
    if (!owns()) return;
    frameTrade(r);
    const lit = rangeBar && rangeBar.querySelector('button.active');
    requestAnimationFrame(() => requestAnimationFrame(() => {
      if (owns()) reportRangeTruncation(lit ? lit.dataset.days : 'recent');
    }));
  }));
}

{
  const b = el('tsShowOnChart');
  if (b) b.addEventListener('click', () => { if (sheetTrade) showTradeOnChart(sheetTrade); });
  const c = el('tsClose');
  if (c) c.addEventListener('click', () => closeTradeSheet(true));
  if (backToResultsBtn) backToResultsBtn.addEventListener('click', openResults);
  const o = el('resOpenSheet');
  if (o) o.addEventListener('click', () => setMobileSheet(true));

  const run = el('resRunBtn');
  if (run) run.addEventListener('click', runFromResults);

  const sr = el('sheetOpenResults');
  if (sr) sr.addEventListener('click', () => { setMobileSheet(false); openResults(); });
}

const DASH = '—';
const num = (v) => (v != null && Number.isFinite(v) ? v : null);
const money0 = (v) => (num(v) == null ? DASH : fmtMoney(v));
const pct2 = (v) => (num(v) == null ? DASH : `${v.toFixed(2)}%`);
const signedPct = (v) => (num(v) == null ? DASH : `${v >= 0 ? '+' : '-'}${Math.abs(v).toFixed(2)}%`);
const signedCents = (v) => (num(v) == null ? DASH : fmtCents(v));
const signCls = (v) => (num(v) == null || v === 0 ? '' : v > 0 ? 'pos' : 'neg');
function mk(tag, cls, text) {
  const n = document.createElement(tag);
  if (cls) n.className = cls;
  if (text != null) n.textContent = text;
  return n;
}

function pfText(s, n) {
  if (!n) return DASH;
  if (num(s.profit_factor) != null) return s.profit_factor.toFixed(2);
  return s.gross_loss === 0 || s.losing_trades === 0 ? 'no losing trades' : DASH;
}
function winRateText(s, n) {
  const w = num(s.winning_trades);
  if (!n) return DASH;
  if (w != null) return `${(100 * w / n).toFixed(2)}%`;
  return pct2(s.win_rate_pct);
}

function sizeText(rows) {
  const qs = rows.map((r) => r.qty).filter((q) => q > 0);
  if (!qs.length) return 'not reported by the engine';
  const lo = Math.min(...qs), hi = Math.max(...qs);
  return lo === hi ? `${fmtQty(lo)} per trade` : `size varies: ${lo.toLocaleString('en-US')}-${fmtQty(hi)}`;
}
function windowLabel(view) {
  const w = view && view.window;
  if (!w) return null;
  const b = rangeBar && w.want != null && rangeBar.querySelector(`button[data-days="${w.want}"]`);
  return b ? b.textContent.trim() : 'Range';
}

function tvComparison() { return { kind:'none', lead:'TradingView parity has not been verified.', text:'This run has no matched TradingView export.' }; }
let lastRes = null;   
function renderTvLine() {
  const host = el('resTv');
  if (!host) return;
  host.textContent = '';
  if (!lastRes) return;
  const c = tvComparison(lastRes.data, lastRes.view);
  host.dataset.kind = c.kind;
  host.append(mk('h3', 'ro-h', 'TradingView'), mk('p', 'ro-tv-lead', c.lead));
  if (c.text) host.appendChild(mk('p', 'ro-tv-text', c.text));
}

function equitySvg(rows, label) {
  const ex = rows.filter((r) => r.exitTime != null && num(r.pnl) != null)
    .sort((a, b) => a.exitTime - b.exitTime);
  const pts = [0];
  for (const r of ex) pts.push(pts[pts.length - 1] + r.pnl);
  const NS = 'http://www.w3.org/2000/svg';
  const svg = document.createElementNS(NS, 'svg');
  svg.setAttribute('viewBox', '0 0 300 100');
  svg.setAttribute('preserveAspectRatio', 'none');
  svg.setAttribute('role', 'img');
  svg.setAttribute('aria-label', label);
  svg.classList.add('ro-eq-svg');
  if (pts.length < 2) return svg;
  const lo = Math.min(0, ...pts), hi = Math.max(0, ...pts), span = hi - lo || 1;
  const X = (i) => (300 * i) / (pts.length - 1), Y = (v) => 4 + 92 * (1 - (v - lo) / span);
  const line = pts.map((v, i) => `${i ? 'L' : 'M'}${X(i).toFixed(1)},${Y(v).toFixed(1)}`).join('');
  const add = (tag, attrs) => {
    const e = document.createElementNS(NS, tag);
    for (const k in attrs) e.setAttribute(k, attrs[k]);
    svg.appendChild(e);
  };
  add('line', { x1: 0, x2: 300, y1: Y(0), y2: Y(0), class: 'ro-eq-zero' });
  add('path', { d: `${line}L300,${Y(0)}L0,${Y(0)}Z`, class: 'ro-eq-area' });
  add('path', { d: line, class: 'ro-eq-line' });
  return svg;
}

function renderPhoneResults(data, view, split) {
  lastRes = { data, view };
  renderOverview(data, view, split);
  renderPerformance(data, view, split);
  refreshResultsState();
}

function renderOverview(data, view, split) {
  const host = el('resPanel-overview');
  if (!host) return;

  const prov = el('resProv');
  host.textContent = '';
  placeResNotice();

  const st = mk('button', 'ro-settings', 'Backtest settings');
  st.type = 'button'; st.id = 'resOvSettings';
  st.addEventListener('click', () => setMobileSheet(true));
  host.appendChild(st);
  const s = data.stats || {};
  const full = fullBacktest || data;
  const n = data.trades || 0;
  const rows = currentTrades;
  const cap = engineCapital(full.stats);

  const scope = mk('div', 'ro-scope');
  scope.appendChild(mk('div', 'ro-what', `${data.symbol} · ${strategyNameOf(full)}`));
  let when;
  if (view && view.window) {
    when = `${windowLabel(view)} window · ${fmtETDate(view.window.from)} - ${fmtETDate(view.window.to - 300)}`
      + ` · ${n} of ${full.trades} trades entered in range`;
  } else {
    const t0 = rows.map((r) => r.entryTime).filter((x) => x != null);
    const t1 = rows.map((r) => (r.exitTime != null ? r.exitTime : r.entryTime)).filter((x) => x != null);
    when = `Full run${t0.length ? ` · ${fmtETDate(Math.min(...t0))} - ${fmtETDate(Math.max(...t1))}` : ''}`;
  }
  scope.appendChild(mk('div', 'ro-when', `${when} · times in ET`));
  host.appendChild(scope);

  const head = mk('section', 'ro-head');
  head.setAttribute('aria-label', 'Net P&L');
  head.appendChild(mk('div', 'ro-label', 'Net P&L'));
  head.appendChild(mk('div', `ro-net ${signCls(s.net_profit)}`.trim(), n ? signedMoney(s.net_profit) : DASH));
  if (n && num(s.net_profit_pct) != null && cap) {
    head.appendChild(mk('div', 'ro-netpct', `${signedPct(s.net_profit_pct)} of ${fmtMoney(cap)} capital`));
  }
  host.appendChild(head);

  const grid = mk('div', 'ro-grid');
  const cell = (label, value, sub) => {
    const c = mk('div', 'ro-cell');
    c.append(mk('div', 'ro-label', label), mk('div', 'ro-val', value));
    if (sub) c.appendChild(mk('div', 'ro-sub', sub));
    grid.appendChild(c);
  };
  cell('Trades', String(n), view && view.window ? `of ${full.trades} in the full run` : 'closed trades');
  const won = num(s.winning_trades);
  cell('Win rate', winRateText(s, n), won != null && n ? `${won} of ${n} trades won` : null);
  cell('Profit factor', pfText(s, n), n ? `over ${n} trades` : null);
  cell('Max drawdown (closed-trade peaks)', n ? money0(s.max_drawdown) : DASH,
    n && num(s.max_drawdown_pct) != null
      ? `${s.max_drawdown_pct.toFixed(2)}%${view && view.window ? ', from range start' : ''}` : null);
  host.appendChild(grid);

  const pos = mk('section', 'ro-pos');
  pos.appendChild(mk('h3', 'ro-h', 'Capital and size'));
  const dl = mk('dl', 'ro-dl');

  const comm = num(s.commission_paid) != null ? s.commission_paid : null;
  for (const [k, v] of [
    ['Capital', cap ? fmtMoney(cap) : 'not reported by the engine'],
    ['Size', sizeText(rows)],
    ['Commission', comm != null ? fmtMoney(comm) : DASH],
    ['Bars', '5-minute bars, whatever the chart interval shows'],
  ]) dl.append(mk('dt', null, k), mk('dd', null, v));
  pos.appendChild(dl);
  host.appendChild(pos);

  const tv = mk('section', 'ro-tv');
  tv.id = 'resTv';
  host.appendChild(tv);
  renderTvLine();

  const eq = mk('section', 'ro-eq');
  eq.appendChild(mk('h3', 'ro-h', 'Equity curve'));
  const dd = `Max drawdown (closed-trade peaks) ${money0(s.max_drawdown)}`
    + (num(s.max_drawdown_pct) != null ? ` (${s.max_drawdown_pct.toFixed(2)}%)` : '');
  let words;
  if (!n) words = 'No trades, so no curve.';
  else if (view && view.window) {
    words = `Cumulative P&L of the ${n} trades entered in this window: from $0 to ${signedMoney(s.net_profit)}. `
      + `${dd}, measured from the range start.`;
  } else if (cap) {
    words = `Equity went from ${fmtMoney(cap)} to ${fmtMoney(cap + s.net_profit)} (${signedMoney(s.net_profit)}) `
      + `over ${n} trades. ${dd}: the peak is taken at closed trades, dips inside open trades count.`;
  } else {
    words = `Cumulative P&L went from $0 to ${signedMoney(s.net_profit)} over ${n} trades. ${dd}.`;
  }
  eq.appendChild(equitySvg(rows, words));
  const txt = mk('p', 'ro-eq-text', words);
  txt.id = 'resEquityText';
  eq.appendChild(txt);
  host.appendChild(eq);

  if (prov) host.appendChild(prov);
}

const PERF_ROWS = [
  ['Net P&L', (s, n) => (n ? signedMoney(s.net_profit) : DASH), (s) => s.net_profit],
  ['Net P&L %', (s, n) => (n ? signedPct(s.net_profit_pct) : DASH), (s) => s.net_profit_pct],
  ['Gross profit', (s, n) => (n ? money0(s.gross_profit) : DASH)],
  ['Gross loss', (s, n) => (!n || num(s.gross_loss) == null ? DASH
    : s.gross_loss ? fmtMoney(-Math.abs(s.gross_loss)) : '$0')],
  ['Profit factor', (s, n) => pfText(s, n)],
  ['Max drawdown (closed-trade peaks)', (s, n) => (n ? money0(s.max_drawdown) : DASH)],
  ['Max drawdown % (closed-trade peaks)', (s, n) => (n ? pct2(s.max_drawdown_pct) : DASH)],
  ['Total closed trades', (s, n) => String(n)],
  ['Winning trades', (s, n) => (n && num(s.winning_trades) != null ? String(s.winning_trades) : DASH)],
  ['Losing trades', (s, n) => (n && num(s.losing_trades) != null ? String(s.losing_trades) : DASH)],
  ['Percent profitable', (s, n) => winRateText(s, n)],
  ['Avg P&L per trade', (s, n) => (n ? signedCents(s.net_profit / n) : DASH), (s, n) => (n ? s.net_profit / n : null)],
  ['Avg winning trade', (s, n) => (n ? signedCents(s.avg_win) : DASH), (s) => s.avg_win],
  ['Avg losing trade', (s, n) => (n ? signedCents(s.avg_loss) : DASH), (s) => s.avg_loss],
  ['Ratio avg win / avg loss', (s, n) => (n && num(s.win_loss_ratio) != null ? s.win_loss_ratio.toFixed(2) : DASH)],
  ['Largest winning trade', (s, n) => (n ? signedCents(s.largest_win) : DASH), (s) => s.largest_win],
  ['Largest losing trade', (s, n) => (n ? signedCents(s.largest_loss) : DASH), (s) => s.largest_loss],
  ['Avg bars in trades (5m)', (s, n) => (n && num(s.avg_bars) != null ? s.avg_bars.toFixed(1) : DASH)],
  ['Sharpe ratio', (s, n) => (n && num(s.sharpe_ratio) != null ? s.sharpe_ratio.toFixed(3) : DASH)],
  ['Sortino ratio', (s, n) => (n && num(s.sortino_ratio) != null ? s.sortino_ratio.toFixed(3) : DASH)],
  ['Commission paid', (s) => (num(s.commission_paid) != null ? fmtMoney(s.commission_paid) : DASH)],
];
let perfSide = 'long';   
function sideStats(data, side) {
  const tl = data.trade_list || [];
  const keep = new Set();
  for (const r of tl) {
    if (/entry/i.test(r.Type || '') && (/short/i.test(r.Type) ? 'short' : 'long') === side) keep.add(r['Trade #']);
  }
  const part = tl.filter((r) => keep.has(r['Trade #']));
  return { s: statsFromTradeList(part, (fullBacktest || data).stats), n: keep.size };
}
function perfTable(caption, cols, rows, cls) {
  const t = mk('table', `rp-table ${cls}`);
  t.appendChild(mk('caption', null, caption));
  const hr = document.createElement('tr');
  const h0 = mk('th', null, 'Metric'); h0.setAttribute('scope', 'col'); hr.appendChild(h0);
  for (const c of cols) { const th = mk('th', `rp-col-${c.key}`, c.label); th.setAttribute('scope', 'col'); hr.appendChild(th); }
  const thead = document.createElement('thead'); thead.appendChild(hr); t.appendChild(thead);
  const tb = document.createElement('tbody');
  for (const [label, fmt, signOf] of rows) {
    const tr = document.createElement('tr');
    const th = mk('th', null, label); th.setAttribute('scope', 'row'); tr.appendChild(th);
    for (const c of cols) {
      const sc = signOf ? signCls(signOf(c.s, c.n)) : '';
      const td = mk('td', `rp-col-${c.key} ${sc}`.trim(), fmt(c.s, c.n));
      td.dataset.col = c.label;   
      tr.appendChild(td);
    }
    tb.appendChild(tr);
  }
  t.appendChild(tb);
  return t;
}
function renderPerformance(data, view, split) {
  const host = el('resPanel-performance');
  if (!host) return;
  const report = el('resPerfReport');
  host.textContent = '';
  const n = data.trades || 0;

  const all = { ...statsFromTradeList(data.trade_list || [], (fullBacktest || data).stats) };
  for (const [k, v] of Object.entries(data.stats || {})) if (v != null) all[k] = v;
  const L = sideStats(data, 'long'), S = sideStats(data, 'short');

  if (perfSide === 'long' && L.n === 0 && S.n > 0) perfSide = 'short';
  else if (perfSide === 'short' && S.n === 0 && L.n > 0) perfSide = 'long';
  host.appendChild(mk('p', 'rp-scope', view && view.window
    ? `${windowLabel(view)} window: the ${n} trades entered in range. Drawdown from the range start; Sharpe and Sortino exist for the full run only.`
    : `Full run: ${n} trades. Long and Short are the same run split by side.`));
  const seg = mk('div', 'rp-side');
  seg.setAttribute('role', 'group');
  seg.setAttribute('aria-label', 'Compare All with');
  for (const [k, label] of [['long', 'Long'], ['short', 'Short']]) {
    const b = mk('button', null, label);
    b.type = 'button';
    b.dataset.side = k;
    b.setAttribute('aria-pressed', perfSide === k ? 'true' : 'false');
    b.addEventListener('click', () => {
      perfSide = k;
      for (const x of seg.querySelectorAll('button')) x.setAttribute('aria-pressed', x.dataset.side === k ? 'true' : 'false');
      const m = host.querySelector('.rp-main');
      if (m) m.dataset.side = k;
    });
    seg.appendChild(b);
  }
  host.appendChild(seg);
  const main = perfTable('Performance summary', [
    { key: 'all', label: 'All', s: all, n },
    { key: 'long', label: 'Long', s: L.s, n: L.n },
    { key: 'short', label: 'Short', s: S.s, n: S.n },
  ], PERF_ROWS, 'rp-main');
  main.dataset.side = perfSide;
  host.appendChild(main);

  if (report) host.appendChild(report);
}

const REPORT_IDS = ['signalBars', 'reportTabs', 'reportBody'];
function placeReport() {
  const box = el('resPerfReport'), anchor = el('perfLegend');
  if (!box || !anchor) return;
  for (const id of REPORT_IDS) {
    const x = el(id);
    if (!x) continue;
    if (PHONE_MQ.matches) box.appendChild(x);
    else anchor.parentNode.insertBefore(x, anchor);
  }
}
placeReport();
PHONE_MQ.addEventListener('change', placeReport);

let runInFlight = false;
let runFailedMsg = null;       
let resultFormKey = null;      
let pendingRunKey = null;      

function formKey(pin) { return JSON.stringify([pin ? pin.symbol : symbolSelect?.value, pin ? pin.family : chosenFamily]); }
function runFromResults() {
  if (btRunBtn.disabled) return;   
  if (backtestForm.style.display === 'none') { setMobileSheet(true); return; }
  btRunBtn.click();
}
function settingsChanged() { return !!fullBacktest && resultFormKey != null && formKey() !== resultFormKey; }
function refreshResultsState() {
  const box = el('resNotice');
  if (!box) return;
  const restored = !!resultProvenance && resultProvenance.kind === 'restored';
  const msgs = [];
  if (runInFlight) msgs.push('Running a new backtest. Below: the previous run.');
  else if (runFailedMsg) msgs.push(`Backtest failed: ${runFailedMsg} Below: the previous run.`);
  if (restored) msgs.push('Restored from this browser, not re-measured. Press Run to measure it.');
  if (!runInFlight && settingsChanged()) {
    const now = { family: chosenFamily };
    const same = strategyNameOf(now) === strategyNameOf(fullBacktest) && symbolSelect.value === fullBacktest.symbol;
    msgs.push(`Results are for ${fullBacktest.symbol} ${strategyNameOf(fullBacktest)} - press Run for `
      + `${symbolSelect.value} ${strategyNameOf(now)}${same ? ' with the new settings' : ''}.`);
  }
  box.textContent = '';

  if (msgs.length) box.appendChild(mk('span', 'res-notice-text', msgs.join(' ')));

  if (!runInFlight && (restored || settingsChanged())) {
    const b = document.createElement('button');
    b.type = 'button'; b.id = 'resNoticeRun'; b.textContent = 'Run backtest';
    b.addEventListener('click', runFromResults);
    box.appendChild(b);
  }
  box.hidden = !msgs.length || !fullBacktest;
  renderTvLine();
}

let compareSeries = null;
let compareSym = null;
let compareBars = [];

function renderCompareBtn() {
  const btn = el('compareBtn');
  if (!btn) return;
  btn.classList.toggle('active', !!compareSym);
  btn.textContent = compareSym ? `vs ${compareSym}` : '+ Compare';
}

let compareSeq = 0;
async function setCompare(sym) {
  const mySeq = ++compareSeq, myView = viewSeq;
  const stale = () => mySeq !== compareSeq || myView !== viewSeq;   
  if (compareSeries) {
    try { chart.removeSeries(compareSeries); } catch (e) {}
    compareSeries = null; compareSym = null;
  }
  compareBars = [];
  if (!sym) {
    renderCompareBtn();
    renderCompareLegend();
    return;
  }
  let bars;
  try {
    bars = (await fetchJson(`/api/bars?symbol=${encodeURIComponent(sym)}${barsLimitParam()}`)).bars || [];
  } catch (e) {
    if (stale()) return;
    showBanner(`Compare failed for ${sym}: ${e.message}`);
    renderCompareBtn();
    renderCompareLegend();
    return;
  }
  if (stale()) return;
  if (!bars.length) {

    showBanner(`No bars for ${sym} - comparison cleared`);
    renderCompareBtn();
    renderCompareLegend();
    return;
  }

  compareSeries = chart.addSeries(LightweightCharts.LineSeries, {
    color: '#f5c542', lineWidth: 1,
    priceScaleId: 'cmp', lastValueVisible: false, priceLineVisible: false,
    crosshairMarkerVisible: false,
  });
  try {
    compareSeries.priceScale().applyOptions({
      scaleMargins: chart.priceScale('right').options().scaleMargins });
  } catch (e) {  }

  const lo = lastBars.length ? lastBars[0].time : -Infinity;
  const hi = lastBars.length ? lastBars[lastBars.length - 1].time : Infinity;
  compareBars = bars.filter((b) => b.time >= lo && b.time <= hi);
  if (!compareBars.length) {
    showBanner(`${sym} has no bars overlapping ${symbolSelect.value}`);
    try { chart.removeSeries(compareSeries); } catch (e) {}
    compareSeries = null;
    renderCompareBtn();
    renderCompareLegend();
    return;
  }
  compareSym = sym;

  rebaseCompare();
  chart.timeScale().subscribeVisibleTimeRangeChange(rebaseCompare);
  renderCompareBtn();
  renderCompareLegend();
}

let compareIv = { iv: null, src: null, bars: [] };
function compareOnInterval() {
  if (compareIv.iv !== interval || compareIv.src !== compareBars) {
    compareIv = { iv: interval, src: compareBars, bars: resample(compareBars, interval) };
  }
  return compareIv.bars;
}
function rebaseCompare() {
  if (!compareSeries || !compareBars.length) return;
  const bars = compareOnInterval();
  const r = chart.timeScale().getVisibleRange();
  const from = r ? r.from : bars[0].time;
  const anchor = bars.find((b) => b.time >= from) || bars[0];
  const base = anchor.close;
  if (!base) return;
  compareSeries.setData(cutToReplay(bars).map((b) => ({
    time: b.time, value: 100 * (b.close - base) / base,
  })));
}

function renderCompareLegend(t) {
  const host = el('indLegend');
  if (!host) return;
  host.querySelectorAll('.cmp-chip').forEach((n) => n.remove());
  if (!compareSym) return;
  const c = document.createElement('span');
  c.className = 'ind-chip cmp-chip';
  c.style.color = '#f5c542';

  let v = null;
  try {
    const d = compareSeries ? compareSeries.data() : [];
    const p = t != null ? d.find((x) => x.time === t) : d[d.length - 1];
    if (p && Number.isFinite(p.value)) v = p.value;
  } catch (e) {  }
  c.textContent = v == null ? `${compareSym} (% change)`
    : `${compareSym} ${v >= 0 ? '+' : '−'}${Math.abs(v).toFixed(2)}%`;
  c.title = 'Percent change from the first VISIBLE bar, re-rebased as you pan. '
          + 'Two instruments at different price levels share no useful axis, and a '
          + 'baseline off-screen would answer a different question than the chart asks.';
  host.appendChild(c);
}

function askText(anchor, label, value, opts = {}) {
  return new Promise((resolve) => {
    document.querySelectorAll('.ask-pop').forEach((n) => n.remove());
    const pop = document.createElement('form');
    pop.className = 'ask-pop';
    const lab = document.createElement('label');
    lab.textContent = label;
    const inp = document.createElement('input');
    inp.value = value || '';
    inp.autocomplete = 'off';
    inp.setAttribute('aria-label', label);
    lab.appendChild(inp);
    if (opts.list) {
      const dl = document.createElement('datalist');
      dl.id = 'askPopList';
      for (const s of opts.list) { const o = document.createElement('option'); o.value = s; dl.appendChild(o); }
      pop.appendChild(dl);
      inp.setAttribute('list', dl.id);
    }
    const ok = document.createElement('button');
    ok.type = 'submit'; ok.textContent = opts.okText || 'OK';
    const no = document.createElement('button');
    no.type = 'button'; no.textContent = 'Cancel';
    pop.append(lab, ok, no);
    document.body.appendChild(pop);
    const r = anchor && anchor.getBoundingClientRect ? anchor.getBoundingClientRect() : null;
    const W = pop.offsetWidth, H = pop.offsetHeight;
    let top = r ? r.bottom + 6 : 80;
    if (top + H > window.innerHeight - 8) top = Math.max(8, (r ? r.top : 80) - H - 6);
    pop.style.top = `${top}px`;
    pop.style.left = `${Math.max(8, Math.min((r ? r.left : 8), window.innerWidth - W - 8))}px`;
    const away = (e) => { if (!pop.contains(e.target)) done(null); };
    function done(v) {
      document.removeEventListener('pointerdown', away, true);
      pop.remove();
      resolve(v);
    }
    pop.addEventListener('submit', (e) => { e.preventDefault(); done(inp.value.trim() || null); });
    no.addEventListener('click', () => done(null));
    pop.addEventListener('keydown', (e) => { if (e.key === 'Escape') { e.stopPropagation(); done(null); } });
    setTimeout(() => document.addEventListener('pointerdown', away, true), 0);
    inp.focus(); inp.select();
  });
}

const compareBtn = el('compareBtn');
if (compareBtn) compareBtn.addEventListener('click', async () => {
  if (compareSym) { setCompare(null); return; }
  const known0 = [...symbolSelect.options].map((o) => o.value).filter(Boolean);
  const sym = ((await askText(compareBtn, 'Compare with', '',
    { list: known0.filter((s) => s !== symbolSelect.value), okText: 'Compare' })) || '').toUpperCase();
  if (!sym) return;
  const known = [...symbolSelect.options].map((o) => o.value);
  if (!known.includes(sym)) { showBanner(`No cached bars for ${sym}`); return; }
  setCompare(sym);
});

const LAYOUT_KEY = 'pinelab.layouts';

function layoutsAll() {
  try { return JSON.parse(localStorage.getItem(LAYOUT_KEY) || '{}'); }
  catch (e) { return {}; }
}
function layoutsSave(obj) {
  try { localStorage.setItem(LAYOUT_KEY, JSON.stringify(obj)); } catch (e) {}
}

function captureLayout() {
  const onInds = [...document.querySelectorAll('#indBar button[data-ind].active')]
    .map((b) => b.dataset.ind);
  const onPanes = [...document.querySelectorAll('#indBar button[data-pane].active')]
    .map((b) => b.dataset.pane);
  return {
    symbol: symbolSelect.value,
    interval,
    style: chartStyle,
    indicators: onInds,
    panes: onPanes,
    compare: compareSym || null,
    sessions: document.getElementById('sessionBtn')?.classList.contains('active') ?? true,
    watchlist: wlLoad(),
    savedAt: new Date().toISOString(),
  };
}

async function applyLayout(L) {
  if (!L) return;
  if (L.watchlist) { wlSave(L.watchlist); renderWatchlist(); }

  const nav = (L.symbol && L.symbol !== symbolSelect.value) ? beginNavigation('layout') : observeView();
  const mySeq = ++layoutSeq;   
  const gone = () => mySeq !== layoutSeq || !nav.view();   
  if (L.symbol && L.symbol !== symbolSelect.value) {
    setSymbolValue(L.symbol);
    rememberSymbolAddress(L.symbol);
    await trackChartLoad(loadStrategies(L.symbol, nav), L.symbol);
    if (gone()) { releaseScreen(nav, true); return; }   
    await loadAll(nav);
    if (gone()) return;   
  }
  const iv = el('intervalSelect'), st = el('styleSelect');
  if (iv && L.interval) { iv.value = L.interval; interval = L.interval; }
  if (st && L.style) { st.value = L.style; chartStyle = L.style; }

  syncPickers();
  applyStyleAndInterval();

  for (const b of document.querySelectorAll('#indBar button[data-ind]')) {
    const want = (L.indicators || []).includes(b.dataset.ind);
    if (want !== b.classList.contains('active')) window.PineIndicators.toggle(b.dataset.ind);
  }
  for (const b of document.querySelectorAll('#indBar button[data-pane]')) {
    const want = (L.panes || []).includes(b.dataset.pane);
    if (want !== b.classList.contains('active')) { await window.PineIndicators.togglePane(b.dataset.pane); if (gone()) return; }
  }
  const sb = document.getElementById('sessionBtn');
  if (sb && (sb.classList.contains('active') !== !!L.sessions)) window.PineSessions.toggle();
  if (gone()) return;
  await setCompare(L.compare || null);
}

function refreshLayoutList(selected) {
  const sel = el('layoutSelect');
  if (!sel) return;
  const all = layoutsAll();
  sel.innerHTML = '';
  const blank = document.createElement('option');
  blank.value = ''; blank.textContent = 'Layout\u2026';
  sel.appendChild(blank);
  for (const name of Object.keys(all).sort()) {
    const o = document.createElement('option');
    o.value = name; o.textContent = name;
    sel.appendChild(o);
  }
  if (selected) sel.value = selected;
}

const layoutSaveBtn = el('layoutSave');
if (layoutSaveBtn) layoutSaveBtn.addEventListener('click', async () => {
  const name = (await askText(layoutSaveBtn, 'Layout name',
    `${symbolSelect.value} ${tfLabelOf(interval)}`, { okText: 'Save' })) || '';
  if (!name) return;
  const all = layoutsAll();
  all[name] = captureLayout();
  layoutsSave(all);
  refreshLayoutList(name);
  setStatus(`layout "${name}" saved`);
});

const layoutSel = el('layoutSelect');
if (layoutSel) layoutSel.addEventListener('change', async () => {
  const name = layoutSel.value;
  if (!name) return;
  const L = layoutsAll()[name];
  if (!L) return;
  setStatus(`loading layout "${name}"\u2026`);
  await applyLayout(L);
  setStatus(`layout "${name}" loaded`);
});

const replicaUpdateBtn = el('replicaUpdateBtn');
const symbolProgress = el('symbolProgress');

function setSymbolProgress(text, opts = {}) {
  if (!symbolProgress) return;
  symbolProgress.innerHTML = '';
  if (!text) { symbolProgress.hidden = true; symbolProgress.classList.remove('err'); return; }
  symbolProgress.hidden = false;
  symbolProgress.classList.toggle('err', !!opts.err);
  if (!opts.err) {
    const spin = document.createElement('span');
    spin.className = 'spin'; spin.setAttribute('aria-hidden', 'true');
    symbolProgress.appendChild(spin);
  }
  symbolProgress.appendChild(document.createTextNode(text));
  if (opts.retry) {
    const btn = document.createElement('button');
    btn.type = 'button'; btn.className = 'retry'; btn.textContent = 'Retry';
    btn.addEventListener('click', opts.retry);
    symbolProgress.appendChild(btn);
  }
  if (opts.err) {

    const x = document.createElement('button');
    x.type = 'button'; x.className = 'dismiss'; x.textContent = 'Dismiss';
    x.setAttribute('aria-label', 'Dismiss this message');
    x.addEventListener('click', () => setSymbolProgress(null));
    symbolProgress.appendChild(x);
  }
}

function restoreSymbolBox() {
  addingSymbol = null;
  if (symbolInput && document.activeElement !== symbolInput) symbolInput.value = symbolSelect.value || '';
}
let addingSymbol = null;   

document.addEventListener('pointerdown', (e) => {
  if (symbolProgress && !symbolProgress.hidden && symbolProgress.classList.contains('err')
      && !e.target.closest('#symbolBox')) setSymbolProgress(null);
}, true);

async function pollAddSymbolStatus(symbol) {
  for (;;) {
    await new Promise((r) => setTimeout(r, 1000));
    let st;
    try {
      st = await fetchJson(`/api/symbols/status?symbol=${encodeURIComponent(symbol)}`);
    } catch (e) {
      setChartSkeleton(false);
      setSymbolProgress(`Lost track of ${symbol}: ${e.message}`, { err: true, retry: () => startAddSymbol(symbol) });
      setStatus('');
      restoreSymbolBox();
      return;
    }
    if (st.status === 'running') {

      setChartSkeleton(true);
      setSymbolProgress(st.message || `Adding ${symbol}\u2026`);
      setStatus(st.message || `adding ${symbol}\u2026`);
      continue;
    }
    if (st.status === 'ready') {

      setSymbolProgress('Ready');
      const nav = beginNavigation('symbol');   
      await loadSymbols(nav);
      await loadBacktestSymbols();
      if (!nav.view()) { releaseScreen(nav, false); setSymbolProgress(null); return; }   

      if (window.PineIndicators && window.PineIndicators.dropPanes) window.PineIndicators.dropPanes();
      setSymbolValue(symbol);
      rememberSymbolAddress(symbol);
      setCompare(null);
      await trackChartLoad(loadStrategies(symbol, nav), symbol);
      if (nav.view()) await loadAll(nav); else releaseScreen(nav, true);
      setStatus(`${symbol} added`);
      setSymbolProgress(null);
      return;
    }

    setChartSkeleton(false);
    const msg = st.error || `Could not add ${symbol}`;
    setSymbolProgress(msg, { err: true, retry: () => startAddSymbol(symbol) });
    setStatus('');
    restoreSymbolBox();

    const errText = st.error || '';
    if (/alpaca/i.test(errText) && /key/i.test(errText)) promptAlpacaKey();
    return;
  }
}

async function startAddSymbol(raw) {
  const sym = (raw || '').trim().toUpperCase();
  if (!sym || !TICKER_RE.test(sym)) return;
  symbolMenu.classList.remove('open');
  addingSymbol = sym;
  if (symbolInput) { symbolInput.value = sym; symbolInput.blur(); }
  setSymbolProgress(`Downloading ${sym}\u2026`);
  setChartSkeleton(true);
  setStatus(`adding ${sym}\u2026`);
  try {
    const res = await fetch('/api/symbols/add', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ symbol: sym }),
    });
    const body = await res.json().catch(() => ({}));
    if (!res.ok && body.unavailable) {

      addSymbolAvailable = false;
      setChartSkeleton(false);
      setSymbolProgress(`Could not add ${sym}: ${body.error}`, { err: true });
      setStatus('');
      restoreSymbolBox();
      return;
    }
    if (!res.ok) throw new Error(body.error || `HTTP ${res.status}`);
    await pollAddSymbolStatus(sym);
  } catch (e) {
    setChartSkeleton(false);
    setSymbolProgress(`Could not add ${sym}: ${e.message}`, { err: true, retry: () => startAddSymbol(sym) });
    setStatus('');
    restoreSymbolBox();
  }
}

async function promptAlpacaKey() {
  const key = (window.prompt('Alpaca API key (ALPACA_API_KEY):', '') || '').trim();
  if (!key) return;
  const secret = (window.prompt('Alpaca secret (ALPACA_SECRET_KEY, not shown again):', '') || '').trim();
  if (!secret) return;
  try {
    const res = await fetch('/api/alpaca-key', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ key, secret }),
    });
    const body = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(body.error || `HTTP ${res.status}`);
    setStatus('Alpaca key saved');
  } catch (e) {
    showBanner(`Could not save the Alpaca key: ${e.message}`);
  }
}

if (replicaUpdateBtn) {
  fetch('/api/replica-status').then((r) => r.json()).then((st) => {
    if (st.available && st.primary === false) replicaUpdateBtn.hidden = false;
  }).catch(() => {});
  replicaUpdateBtn.addEventListener('click', async () => {
    if (!window.confirm('Pull this person’s latest backup from the main PC? '
      + 'PineLab will close - reopen it afterward to finish.')) return;
    replicaUpdateBtn.disabled = true;
    try {
      const res = await fetch('/api/replica-update', { method: 'POST' });
      const body = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(body.error || `HTTP ${res.status}`);
      setStatus(body.message || 'Restoring - reopen PineLab in a moment');
    } catch (e) {
      showBanner(`Could not start the replica update: ${e.message}`);
      replicaUpdateBtn.disabled = false;
    }
  });
}

const syncBox = el('syncBox');
const syncText = el('syncText');
const syncNowBtn = el('syncNowBtn');
const redownloadBtn = el('redownloadBtn');
let syncPollTimer = null;
let redownloadList = [];

function syncAgo(iso) {
  const s = Math.max(0, (Date.now() - Date.parse(iso)) / 1000);
  if (!Number.isFinite(s)) return '';
  if (s < 90) return 'just now';
  if (s < 5400) return `${Math.round(s / 60)} min ago`;
  if (s < 129600) return `${Math.round(s / 3600)}h ago`;
  return `${Math.round(s / 86400)}d ago`;
}

function renderSync(st) {
  if (!syncBox || !st || !st.available) return;
  syncBox.hidden = false;
  syncBox.classList.toggle('is-failed', st.state === 'failed');
  const text = {
    ok: `☁ Synced ${syncAgo(st.last_ok_at)} ✓`,
    pending: `☁ Sync pending${st.reason ? ` (${st.reason})` : ''}`,
    running: '☁ Syncing…',
    failed: `⚠ Sync failed: ${st.reason || 'unknown error'}`,
    off: `☁ Sync off: ${st.reason || 'not set up'}`,
  }[st.state] || '☁ Sync status unknown';
  syncText.textContent = text;
  syncText.title = text;
  syncNowBtn.hidden = st.state === 'off';
  syncNowBtn.disabled = st.state === 'running';
  redownloadList = Array.isArray(st.redownload) ? st.redownload : [];
  redownloadBtn.hidden = redownloadList.length === 0;
  redownloadBtn.textContent = `Re-download prices (${redownloadList.length})`;
  redownloadBtn.title = `Price data is not backed up. Download again with your Alpaca key: ${redownloadList.join(', ')}`;
}

async function refreshSync() {
  try {
    const res = await fetch('/api/sync-status');
    if (res.ok) renderSync(await res.json());
  } catch (_) {  }
}

if (syncBox) {
  refreshSync();
  setInterval(refreshSync, 60000);
  syncNowBtn.addEventListener('click', async () => {
    syncNowBtn.disabled = true;
    syncText.textContent = '☁ Syncing…';
    let before = null;
    try {
      before = (await (await fetch('/api/sync-status')).json()).last_cycle_at || null;
    } catch (_) {  }
    try {
      const res = await fetch('/api/sync-now', { method: 'POST' });
      const body = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(body.error || `HTTP ${res.status}`);
    } catch (e) {
      syncBox.classList.add('is-failed');
      syncText.textContent = `⚠ Sync failed: ${e.message}`;
      syncNowBtn.disabled = false;
      return;
    }

    clearInterval(syncPollTimer);
    let n = 0;
    syncPollTimer = setInterval(async () => {
      n += 1;
      try {
        const st = await (await fetch('/api/sync-status')).json();
        const done = st.state !== 'running' && (st.last_cycle_at || null) !== before;
        if (done || n >= 60) { clearInterval(syncPollTimer); renderSync(st); return; }
        renderSync({ ...st, state: 'running' });
      } catch (_) {  }
    }, 2000);
  });
  redownloadBtn.addEventListener('click', async () => {
    redownloadBtn.disabled = true;

    for (const sym of [...redownloadList]) await startAddSymbol(sym);
    redownloadBtn.disabled = false;
    refreshSync();
  });
}

async function loadSymbols(nav) {
  try {
    const data = await fetchJson('/api/symbols');
    symbolProvenance = data.provenance || {};
    const stale = nav && !nav.view();   
    const keep = symbolSelect.value;

    addSymbolAvailable = data.add_available !== false;
    if (symbolInput) {
      symbolInput.title = addSymbolAvailable
        ? 'Search your symbols, or type a ticker to add it from your own Alpaca account'
        : 'Search imported symbols. Use Import CSV to add your own data.';
    }
    symbolSelect.innerHTML = '';
    if (!data.symbols.length) {

      if (symbolInput) symbolInput.value = '';

      setChartSkeleton(false);
      showEmpty(chartContainer, addSymbolAvailable
        ? 'No symbols yet. Type a ticker in the box above and choose "+ Add" to fetch it from your own Alpaca account.'
        : 'No symbols yet. Use Import CSV to add data, or restart with the synthetic demo enabled.');
      return;
    }
    clearEmpty(chartContainer);
    for (const sym of data.symbols) {
      const opt = document.createElement('option');
      opt.value = sym; opt.textContent = sym;
      symbolSelect.appendChild(opt);
    }
    if (stale) { if (data.symbols.includes(keep)) setSymbolValue(keep); return; }

    if (data.symbols.includes('DEMO')) symbolSelect.value = 'DEMO';
    setSymbolValue(symbolSelect.value);
    refreshLayoutList();

    window.__mainSymbol = symbolSelect.value;
    if (window.PineObjectTree) window.PineObjectTree.init(el('otRows'));
    if (window.PineGrid) {
      window.PineGrid.init(
        el('chartCol'), chartContainer,
        [...symbolSelect.options].map((o) => o.value),
        resizeAllCharts);   
    }

    const wanted = new URLSearchParams(window.location.search).get('symbol');
    if (wanted && data.symbols.includes(wanted.toUpperCase())) {
      setSymbolValue(wanted.toUpperCase());
    }
  } catch (e) {
    showBanner(`Could not load symbol list: ${e.message}`);
  }
}

const storedLogName = s => `Saved: ${s}`;
function updateMarkerSrcNote() {
  const n = el('markerSrcNote');
  if (!n) return;

  const v = markerSource;
  const differs = !PHONE_MQ.matches && !!fullBacktest && !!v && v !== LIVE_OPT;
  n.textContent = differs ? `Chart markers are from the saved trade log "${storedLogName(v).replace(/^Saved: /, '')}"; the Strategy Tester shows the `
    + `${fullBacktest.symbol} ${strategyNameOf(fullBacktest)} run. They are different trades.` : '';
  n.hidden = !differs;
}

let savedLoadSeq = 0;
PHONE_MQ.addEventListener('change', () => {
  if (PHONE_MQ.matches) {
    savedLoadSeq++;
    if (strategySelect.value && strategySelect.value !== LIVE_OPT) {
      strategySelect.value = '';
      setChartMarkers([]);
    }

    if (framing && framedTrade && !framedLabel) {
      const text = markerLabelOf(framedTrade.tradeNo);
      if (text) framedLabel = { entry: true, text };
    }
    startCallout();
  }
  updateMarkerSrcNote();
});

async function loadStrategies(symbol, nav) {
  const stale = () => nav && !nav.view();   
  if (stale()) return;
  strategySelect.innerHTML = '<option>Loading...</option>';
  try {
    const data = await fetchJson(`/api/strategies?symbol=${encodeURIComponent(symbol)}`);
    if (stale()) return;

    const live = [...strategySelect.options].find((o) => o.value === LIVE_OPT);
    strategySelect.innerHTML = '';
    if (!data.strategies.length) {
      strategySelect.innerHTML = '<option value="">No trade logs for this symbol</option>';
      if (live) { strategySelect.insertBefore(live, strategySelect.firstChild); strategySelect.value = LIVE_OPT; }
      return;
    }
    const noneOpt = document.createElement('option');
    noneOpt.value = ''; noneOpt.textContent = 'No trade markers';
    strategySelect.appendChild(noneOpt);
    for (const s of data.strategies) {
      const opt = document.createElement('option');
      opt.value = s; opt.textContent = storedLogName(s);
      strategySelect.appendChild(opt);
    }

    if (data.strategies.length) strategySelect.value = PHONE_MQ.matches ? '' : data.strategies[0];
    if (live) { strategySelect.insertBefore(live, strategySelect.firstChild); strategySelect.value = LIVE_OPT; }
  } catch (e) {
    if (stale()) return;
    if ([...strategySelect.options].some((o) => o.value === LIVE_OPT)) return;   
    strategySelect.innerHTML = '<option value="">error</option>';
    showBanner(`Could not load strategies for ${symbol}: ${e.message}`);
  }
}

function renderBarSourceNote(src) {
  let note = document.getElementById('barSourceNote');
  if (!note) {
    note = document.createElement('span');
    note.id = 'barSourceNote';
    note.style.cssText = 'font-size:11px; padding:2px 7px; border-radius:3px; '
      + 'background:#3a3116; color:#e3c04a; font-weight:600; '
      + 'letter-spacing:.03em; border:1px solid #5a4c1c; white-space:nowrap';

    const row = document.getElementById('dataBar');
    if (row) row.insertBefore(note, row.firstChild);
    else statusLine.parentNode.insertBefore(note, statusLine.nextSibling);
  }

  const fallback = !!src && src !== 'engine';
  note.style.display = fallback ? '' : 'none';
  if (!fallback) { note.textContent = ''; note.title = ''; return; }
  note.textContent = 'BARS NOT FROM THE ENGINE';
  note.title = 'The backtest engine was unreachable. These candles came from a fallback file and have not been verified against the current run inputs.';
}

async function loadBars(symbol, nav) {
  if (nav && !nav.view()) return 0;   
  const requestId = ++barRequestSeq;
  const stale = () => requestId !== barRequestSeq || (nav && !nav.view()) || symbolSelect.value !== symbol;
  clearEmpty(chartContainer);
  setChartSkeleton(true);
  candleSeries.setData([]);
  volumeSeries.setData([]);

  try {

    let bars, src = 'engine';

    const askedLimit = Number((barsLimitParam().match(/limit=(\d+)/) || [])[1]) || 0;
    if (savedRunView && savedRunView.run.symbol === symbol) bars = savedRunView.bars;   
    else try {

      const r = await fetch(`${BACKTEST_API}/bars?symbol=${encodeURIComponent(symbol)}${barsLimitParam()}`);
      if (!r.ok) throw new Error(String(r.status));
      bars = await r.json();
    } catch {
      bars = (await fetchJson(`/api/bars?symbol=${encodeURIComponent(symbol)}${barsLimitParam()}`)).bars;
      src = 'full history - NOT the tested window';
    }

    if (stale()) {
      recordLoadOutcome(requestId, symbol, 'superseded', src);
      return 0;
    }
    setChartSkeleton(false);
    candleSeries.setData(bars.map((b) => ({
      time: b.time, open: b.open, high: b.high, low: b.low, close: b.close,
    })));
    volumeSeries.setData(bars.map((b) => ({
      time: b.time, value: b.volume,
      color: b.close >= b.open ? 'rgba(38,166,154,0.5)' : 'rgba(239,83,80,0.5)',
    })));
    chart.timeScale().fitContent();

    rawBars = bars;

    historyComplete = !askedLimit || bars.length !== askedLimit;

    barProvenance = { symbol, source: src, requestId };
    if (window.PineDrawings) window.PineDrawings.setSymbol(symbol);
  window.__mainSymbol = symbol;

    applyStyleAndInterval();
    quoteCache.set(symbol, quoteOf(bars));
    syncWatchQuote(symbol);
    renderHeaderPrice();
    recordLoadOutcome(requestId, symbol, 'committed', src);

    setStatus(barsStatusText());
    statusLine.title = `source: ${src}`;

    renderBarSourceNote(src);
    return bars.length;
  } catch (e) {

    if (stale()) {
      recordLoadOutcome(requestId, symbol, 'superseded', null);
      return 0;
    }
    recordLoadOutcome(requestId, symbol, 'failed', null);

    rawBars = []; lastBars = [];
    barProvenance = { symbol: null, source: null, requestId };
    renderLegend(symbol, null);

    { const dw = el('dataWindow'); if (dw) dw.innerHTML = ''; }
    tickSessionInfo();
    renderBarSourceNote(null);
    setChartSkeleton(false);
    showEmpty(chartContainer, 'No chart data available.', e.message);
    setStatus(`${symbol}: bars failed to load`);
    return 0;
  }
}

let allMarkers = [];

const MARKER_LABEL_LIMIT = 12;

function visibleMarkerCount() {
  const r = chart.timeScale().getVisibleRange();
  if (!r) return allMarkers.length;
  return allMarkers.filter((m) => m.time >= r.from && m.time <= r.to).length;
}

const labelsHiddenByOverlays = () =>
  !!(window.PineIndicators && window.PineIndicators.strategyOverlaysShown
     && window.PineIndicators.strategyOverlaysShown());
function markersForAxis(list) {
  const out = cutToReplay(markersForAxisAll(list));
  return labelsHiddenByOverlays() ? out.map((m) => ({ ...m, text: '' })) : out;
}
window.addEventListener('pine:strategy-overlays', () => { try { applyMarkerDensity(); } catch (e) {} });
function markersForAxisAll(list) {
  if (chartStyle !== 'renko') {

    const out = list.map(onContainingBar).filter(Boolean);
    markersOffChart = list.length - out.length; renkoDropped = 0;
    return out;
  }

  if (!renkoView.length) { renkoDropped = list.length; return []; }
  const out = [];
  let dropped = 0;

  let i = 0;
  const sorted = [...list].sort((x, y) => x.time - y.time);
  for (const m of sorted) {
    while (i < renkoView.length && renkoView[i].toTime < m.time) i++;
    const b = renkoView[i];
    if (b && m.time >= b.fromTime && m.time <= b.toTime) {
      out.push({ ...m, time: b.time, __srcTime: m.time });
    } else {
      dropped++;
    }
  }
  renkoDropped = dropped;
  return out;
}

const IV_SEC = { '5': 300, '15': 900, '30': 1800, '60': 3600, '1D': 86400 };
function onContainingBar(m) {
  const n = lastBars.length, rn = rawBars.length;
  if (!n || m.time < lastBars[0].time) return null;

  if (!rn || m.time < rawBars[0].time || m.time > rawBars[rn - 1].time) return null;
  let lo = 0, hi = n;
  while (lo < hi) { const k = (lo + hi) >> 1; if (lastBars[k].time <= m.time) lo = k + 1; else hi = k; }
  const bar = lastBars[lo - 1];
  if (bar.time === m.time) return m;
  if (m.time >= bar.time + (IV_SEC[String(interval)] || 300)) return null;   
  return { ...m, time: bar.time, __srcTime: m.time };
}

function renkoMarkerNote() {
  const n = document.getElementById('brickNote');
  if (!n || chartStyle !== 'renko') return;
  if (renkoDropped > 0) {
    n.textContent += ` · ${renkoDropped} trade(s) outside the bricks, not shown`;
  }
}

function applyMarkerDensity() {
  if (!allMarkers.length) renkoDropped = 0;
  if (!seriesMarkers || !allMarkers.length) { markersThinned = null; renderThinNote(); return; }
  seriesMarkers.setMarkers(thinMarkers(markersForAxis(densityMarkers(visibleMarkerCount()))));
  startCallout();   
}

const MARKER_PX = 8;
let markersThinned = null;   
function thinMarkers(list) {
  markersThinned = null;
  if (!PHONE_MQ.matches || framing || !chart || !list.length) { renderThinNote(); return list; }
  const ts = chart.timeScale();
  const w = ts.width();
  const cap = Math.floor(w / MARKER_PX);
  const r = ts.getVisibleRange();
  if (!r) { renderThinNote(); return list; }
  const xs = list.map((m) => ts.timeToCoordinate(m.time));
  const seen = (i) => xs[i] != null && list[i].time >= r.from && list[i].time <= r.to;   
  let inView = 0;
  list.forEach((m, i) => { if (seen(i)) inView++; });
  if (!cap || inView <= cap) { renderThinNote(); return list; }
  const col = new Map();   
  list.forEach((m, i) => {
    if (xs[i] == null) return;
    const k = Math.floor(xs[i] / MARKER_PX);
    const j = col.get(k);
    if (j === undefined || (m.entry && !list[j].entry)) col.set(k, i);
  });
  const keep = new Set(col.values());
  const out = list.filter((m, i) => keep.has(i));
  let shown = 0;
  for (const i of keep) if (seen(i)) shown++;
  if (shown > cap) {   
    let drop = shown - cap;
    for (let i = out.length - 1; i >= 0 && drop > 0; i--) {
      if (out[i].time >= r.from && out[i].time <= r.to) { out.splice(i, 1); drop--; shown--; }
    }
  }
  markersThinned = { shown, total: inView, all: list.length };
  renderThinNote();
  return out;
}
window.__markersThinned = () => markersThinned;
function renderThinNote() {
  const host = document.getElementById('legLegend');
  if (!host) return;
  let n = document.getElementById('markerThin');
  if (!markersThinned) {
    if (n) n.remove();
    if (!host.childElementCount) host.hidden = true;
    return;
  }
  if (!n) {
    n = document.createElement('span');
    n.id = 'markerThin';
    n.className = 'lg-item lg-hint';
    host.appendChild(n);
  }
  const t = markersThinned;
  n.textContent = `Showing ${t.shown.toLocaleString()} of ${t.total.toLocaleString()} trade markers `
    + `(${(t.total - t.shown).toLocaleString()} hidden); zoom in for all`;
  host.hidden = false;
}

function renderMarkerLegend() {
  const key = el('markerKey');
  if (key) {
    key.hidden = false;
    const entryKey = key.querySelector('span:first-child');
    if (entryKey?.lastChild) {
      const sides = new Set(allMarkers.filter(m => m.entry && m.side).map(m => m.side));
      entryKey.lastChild.textContent = sides.size === 1 ? 'Entry ' + [...sides][0] : 'Entry';
    }
  }
  const host = el('legLegend');
  if (host) { host.hidden = true; host.textContent = ''; }
  renderThinNote();
}

const isSavedFamily = (f) => typeof f === 'string' && f.startsWith('saved:');
function setChosenFamily(f) {
  chosenFamily = isSavedFamily(f) ? f : null;
  for (const r of document.querySelectorAll('input[name="btFamily"]')) r.checked = r.value === chosenFamily;
  refreshResultsState();
}
for (const r of document.querySelectorAll('input[name="btFamily"]')) {
  r.addEventListener('change', () => { if (r.checked) setChosenFamily(r.value); });
}

function renderSavedFamilyRadios() {
  const chooser = document.getElementById('stratChooser');
  if (!chooser) return;
  for (const old of chooser.querySelectorAll('.sc-opt--saved')) old.remove();
  const latestBySlug = new Map();
  for (const s of savedStrategyNames) {
    const prev = latestBySlug.get(s.slug);
    if (!prev || s.version > prev.version) latestBySlug.set(s.slug, s);
  }
  for (const s of latestBySlug.values()) {
    const label = document.createElement('label');
    label.className = 'sc-opt sc-opt--saved';
    const radio = document.createElement('input');
    radio.type = 'radio'; radio.name = 'btFamily'; radio.value = `saved:${s.family}`;
    radio.checked = chosenFamily === radio.value;
    const span = document.createElement('span');
    const b = document.createElement('b'); b.textContent = `${humanSlug(s.slug)} v${s.version}`;
    const small = document.createElement('small');
    small.textContent = 'Saved rules. Select to run on this chart.';
    span.appendChild(b); span.appendChild(small);
    label.appendChild(radio); label.appendChild(span);
    chooser.appendChild(label);
    radio.addEventListener('change', () => { if (radio.checked) setChosenFamily(radio.value); });
  }

  if ((communityMode && !isSavedFamily(chosenFamily))
      || (isSavedFamily(chosenFamily) && !chooser.querySelector(`input[value="${chosenFamily}"]`))) {
    const fallback = communityMode
      ? [...chooser.querySelectorAll('input[name="btFamily"]')].find((r) => r.value === `saved:${communityDefaultFamily}`)
        || chooser.querySelector('input[name="btFamily"]') : null;
    setChosenFamily(fallback ? fallback.value : null);
  }
  if (communityMode) btRunBtn.disabled = !chooser.querySelector('input[name="btFamily"]');
}

const MARKER_LETTER_LIMIT = 80;
function densityMarkers(n) {
  if (PHONE_MQ.matches) return phoneMarkers();
  if (n <= MARKER_LABEL_LIMIT) return allMarkers;
  const letters = n <= MARKER_LETTER_LIMIT;
  return allMarkers.map(({ text, short, ...rest }) => (letters && short ? { ...rest, text: short } : rest));
}

function markerLabelOf(no) {
  const own = allMarkers.filter((m) => m.tradeNo === no && m.text);
  if (!own.length) return null;
  return own.map((m, k) => (k ? m.text.replace(/^\S*#\d+\s*/, '') : m.text)).join(' -> ');
}
let framedLabel = null;   

function phoneMarkers() {
  return allMarkers.map(({ text, short, ...rest }) => rest);
}

let calloutRaf = 0;
window.__framedCallout = null;

const startCallout = () => { if (!calloutRaf) placeFramedCallout(); };
function placeFramedCallout() {
  calloutRaf = 0;
  let c = el('framedCallout');

  const want = PHONE_MQ.matches && framing && framedTrade && framedLabel && framedOwner
    && framedOwner.sym === (symbolSelect && symbolSelect.value) && framedOwner.gen === resultGen
    && chart && candleSeries && seriesMarkers;
  const no = want ? framedTrade.tradeNo : null;
  const own = want ? seriesMarkers.markers().filter((m) => m.tradeNo === no) : [];
  if (!own.length) { if (c) c.remove(); window.__framedCallout = null; return; }
  calloutRaf = requestAnimationFrame(placeFramedCallout);
  if (!c) {
    c = document.createElement('div');
    c.id = 'framedCallout';
    c.setAttribute('role', 'note');
    chartContainer.appendChild(c);

    if (window.ResizeObserver) new ResizeObserver(() => { c._mw = 0; }).observe(c);
  }
  const m = own.find((x) => !!x.entry === framedLabel.entry) || own[0];
  const text = markerLabelOf(no) || framedLabel.text;
  if (c.textContent !== text) c.textContent = text;
  const ts = chart.timeScale();
  const W = ts.width();
  const H = (chart.paneSize && chart.paneSize(0).height) || (chartContainer.clientHeight - ts.height());
  const pt = (k) => (k ? [ts.timeToCoordinate(k.time), candleSeries.priceToCoordinate(k.price)] : [null, null]);
  const [x, y] = pt(m);
  const hide = (why) => { c.hidden = true; window.__framedCallout = { tradeNo: no, text, hidden: true, why }; };
  if (x == null || y == null || x < 0 || x > W || y < 0 || y > H) return hide('offpane');

  const l0 = ts.coordinateToLogical(0), l1 = ts.coordinateToLogical(100);
  const bs = l0 != null && l1 != null && l1 !== l0 ? 100 / (l1 - l0) : 6;
  const S = Math.min(Math.max(bs, 12), 30), hw = Math.max(S / 2, bs / 2) + 3;
  const pc = (p) => candleSeries.priceToCoordinate(p);
  const barBox = (xx) => {   
    const li = ts.coordinateToLogical(xx);
    const b = li == null ? null : candleSeries.dataByIndex(Math.round(li));
    if (!b) return null;
    const ys = ('high' in b ? [b.high, b.low] : [b.value]).map(pc).filter((v) => v != null);
    return ys.length ? [xx - bs / 2 - 2, Math.min(...ys) - 3, xx + bs / 2 + 2, Math.max(...ys) + 3] : null;
  };
  const hard = [];
  const xs = [];
  for (const k of own) {
    const [a, b] = pt(k);
    if (a == null || b == null) continue;
    xs.push(a);
    hard.push([a - hw, b - S - 6, a + hw, b + S + 6]);
    const bb = barBox(a);
    if (bb) hard.push(bb);
  }
  const soft = [];
  if (xs.length > 1) {
    const lo = Math.max(0, Math.min(...xs) + bs), hi = Math.min(W, Math.max(...xs) - bs);
    for (let xx = lo; xx <= hi && bs > 0; xx += bs) { const bb = barBox(xx); if (bb) soft.push(bb); }
  }

  const tradeZones = hard.concat(soft);
  const lg = el('legLegend');
  if (lg && !lg.hidden) {
    const cr = chartContainer.getBoundingClientRect(), r = lg.getBoundingClientRect();
    soft.push([r.left - cr.left, r.top - cr.top, r.right - cr.left, r.bottom - cr.top]);
  }
  c.style.borderLeftColor = m.color || 'var(--accent)';

  if (c._mt !== text || !c._mw || c._mW !== W || c._mH !== H) {
    c.hidden = false; c._mw = c.offsetWidth; c._mh = c.offsetHeight; c._mt = text; c._mW = W; c._mH = H;
  }
  const w = c._mw, h = c._mh;

  const G = 8;
  const top = Math.min(...tradeZones.map((r) => r[1]));
  const bot = Math.max(...tradeZones.map((r) => r[3]));
  const xMid = xs.length ? (Math.min(...xs) + Math.max(...xs)) / 2 : x;
  const lefts = [xMid - w / 2, x - w / 2, x + hw + G, x - hw - G - w, 2, W - w - 2];
  const spots = [];
  for (const tt of [top - G - h, bot + G]) for (const ll of lefts) spots.push([ll, tt]);
  for (const tt of [y - h / 2, y - S - G - h, y + S + G]) for (const ll of [x + hw + G, x - hw - G - w]) spots.push([ll, tt]);
  for (const sp of spots) sp[0] = Math.min(Math.max(2, sp[0]), W - w - 2);
  const inPane = ([l, t]) => l >= 2 && t >= 2 && l + w <= W - 2 && t + h <= H - 2;
  const clearOf = (rs) => ([l, t]) => rs.every(([a, b, cc, d]) => l + w <= a || l >= cc || t + h <= b || t >= d);
  const clearHard = clearOf(hard), clearSoft = clearOf(soft);
  const pick = spots.find((sp) => inPane(sp) && clearHard(sp) && clearSoft(sp))
    || spots.find((sp) => inPane(sp) && clearHard(sp));
  if (!pick) return hide('noroom');
  const l = Math.round(pick[0]), t = Math.round(pick[1]);
  c.style.left = `${l}px`; c.style.top = `${t}px`;
  c.hidden = false;
  window.__framedCallout = { tradeNo: no, text, hidden: false, left: l, top: t, width: w, height: h,
    markerX: x, markerY: y, paneWidth: W, paneHeight: H, keepOut: hard };
}

function parkDrawingsForRenko(on) {
  const D = window.PineDrawings;
  if (!D || !D.setAllHidden) return;
  if (on) {

    if (!drawingsParked) { userHidPreference = D.allHidden(); drawingsParked = true; }

    if (D.setDisabled) D.setDisabled(true);
    else { if (!D.allHidden()) D.setAllHidden(true); D.setTool(null); }
  } else if (drawingsParked) {

    if (D.setDisabled) D.setDisabled(false);
    D.setAllHidden(userHidPreference);
    drawingsParked = false;
  }
  const rail = document.getElementById('drawBar');
  if (rail) {
    rail.classList.toggle('parked', on);
    rail.title = on ? 'Drawing is off in Renko: a brick axis has no slot for a bar timestamp' : '';
  }
}

let markerSource = null;
function setChartMarkers(markers, source = null) {
  allMarkers = markers || [];
  markerSource = allMarkers.length ? source : null;
  updateMarkerSrcNote();

  const barsHead = statusLine.textContent.split(' · ')[0];
  if (/bars loaded$/.test(barsHead)) {
    setStatus(allMarkers.length ? `${barsHead} · ${allMarkers.length} markers` : barsHead);
  }

  const initial = densityMarkers(visibleMarkerCount());
  renderMarkerLegend();
  if (!seriesMarkers) {
    seriesMarkers = LightweightCharts.createSeriesMarkers(candleSeries, thinMarkers(markersForAxis(initial)));

    let t = null;
    chart.timeScale().subscribeVisibleTimeRangeChange(() => {
      clearTimeout(t);
      t = setTimeout(applyMarkerDensity, 120);
    });
  } else {
    seriesMarkers.setMarkers(thinMarkers(markersForAxis(initial)));
  }
  startCallout();   
}

async function loadTrades(symbol, strategy, ticket) {

  if (strategy === LIVE_OPT) return;

  const mySeq = ticket;
  if (!ownsPlot(mySeq)) { refusePlot(); return; }
  if (seriesMarkers) {
    seriesMarkers.setMarkers([]);
  }

  allMarkers = [];
  markerSource = null; updateMarkerSrcNote();   
  if (!strategy) return;
  const mySaved = savedLoadSeq;

  try {
    const data = await fetchJson(
      `/api/trades?symbol=${encodeURIComponent(symbol)}&strategy=${encodeURIComponent(strategy)}`,
    );
    const markers = data.trades
      .filter((t) => fillPrice(t.price) !== null)
      .map((t) => {

        const up = t.type === 'entry' ? t.side !== 'short' : t.side === 'short';
        const shape = up ? 'arrowUp' : 'arrowDown';
        return {
        time: t.time,
        price: fillPrice(t.price), position: atTip(shape),
        color: t.type === 'entry' ? '#089981' : '#f23645',
        shape,
        text: `${t.type === 'entry' ? 'E' : 'X'}#${t.trade_no} ${t.signal}`.trim(),
      }; });

    if (!ownsPlot(mySeq) || PHONE_MQ.matches || mySaved !== savedLoadSeq) { refusePlot(); return; }
    setChartMarkers(markers, strategy);
    statusLine.title = `markers from saved strategy: ${strategy}`;

    clearExecutedRun('saved-strategy markers replaced the run\'s', true);   
  } catch (e) {
    if (!ownsPlot(mySeq) || mySaved !== savedLoadSeq) { refusePlot(); return; }
    showBanner(`Trade markers not shown: ${e.message}`);
    return false;   
  }
}

function showStrategyOverlays(data, symbol) {
  const P = window.PineIndicators;
  if (!P || !P.setStrategyOverlays) return;
  if (data && data.overlays) P.setStrategyOverlays(data.overlays, symbol);
  else P.clearStrategyOverlays(data && data.trades
    ? 'overlays not available for built-in strategies yet' : '');
}

function parseBacktestDateTime(s) {
  const iso = s.replace(/([+-]\d{2})(\d{2})$/, '$1:$2');
  const ms = Date.parse(iso);
  return Number.isNaN(ms) ? null : Math.floor(ms / 1000);
}

const LIVE_OPT = '__live__';

function selectLiveBacktestOption() {
  let opt = [...strategySelect.options].find((o) => o.value === LIVE_OPT);
  if (!opt) {
    opt = document.createElement('option');
    opt.value = LIVE_OPT;
    strategySelect.insertBefore(opt, strategySelect.firstChild);
  }

  opt.textContent = (resultProvenance && resultProvenance.kind === 'restored')
    ? 'Restored backtest — not re-measured'
    : activeBuilderStrategy ? `Live backtest - ${activeBuilderStrategy.label || activeBuilderStrategy.spec.name} (saved)`
    : `Live backtest - ${strategyNameOf(fullBacktest)}`;
  strategySelect.value = LIVE_OPT;
  updateMarkerSrcNote();
}

let chosenFamily = null;
const strategyNameOf = d => d?._customStrategyName || d?.strategy?.name || d?.family?.replace(/^saved:/, '').replace(/^user_/, '').replace(/_/g, ' ') || 'Saved strategy';
const signedMoney = (v) => (v == null ? '—' : `${v >= 0 ? '+' : ''}${fmtMoney(v)}`);

const atTip = (shape) => (shape === 'arrowUp' ? 'atPriceBottom' : 'atPriceTop');

const fillPrice = (v) => { if (v === null || v === undefined || v === '') return null; const x = Number(v); return Number.isFinite(x) && x > 0 ? x : null; };

let markersNoPrice = 0;
window.__markersNoPrice = () => markersNoPrice;

const noStop = (s) => String(s || '').trim().replace(/[.\s]+$/, '');

function tradeListToMarkers(tradeList) {
  markersNoPrice = 0;

  const pnlOf = new Map();
  for (const t of tradeList) if (!/entry/i.test(t.Type || '')) pnlOf.set(t['Trade #'], t['Profit USD']);
  return tradeList
    .map((t) => {
      const time = parseBacktestDateTime(t['Date/Time']);
      if (time === null) return null;
      const isEntry = /entry/i.test(t.Type || '');
      const price = fillPrice(t['Price USD']);
      if (price === null) { markersNoPrice++; return null; }
      const long = !/short/i.test(t.Type || '');
      const shape = (isEntry ? long : !long) ? 'arrowUp' : 'arrowDown';   
      return {
        time, price, position: atTip(shape),
        color: isEntry ? '#089981' : '#f23645',
        shape,
        text: `${isEntry ? 'E' : 'X'}#${t['Trade #']} ${t.Signal || ''}`.trim(),
        tradeNo: t['Trade #'], entry: isEntry, side: long ? 'long' : 'short',
      };
    })
    .filter(Boolean);
}

function buildTradeRows(tradeList) {
  const byNo = new Map();
  for (const t of tradeList) {
    const no = t['Trade #'];
    if (no == null) continue;
    if (!byNo.has(no)) byNo.set(no, { tradeNo: no });
    const rec = byNo.get(no);
    const time = parseBacktestDateTime(t['Date/Time']);
    const isEntry = /entry/i.test(t.Type || '');
    if (isEntry) {
      rec.direction = /short/i.test(t.Type) ? 'short' : 'long';
      rec.entryTime = time;
      rec.entryPrice = t['Price USD'];

      rec.signal = (t.Signal || '').trim() || 'unnamed';
    } else {
      rec.exitTime = time;
      rec.exitPrice = t['Price USD'];
      rec.exitSignal = (t.Signal || '').trim() || 'unnamed';
    }

    if (Number.isFinite(t['Bar Index'])) rec[isEntry ? 'entryBar' : 'exitBar'] = t['Bar Index'];
    if (rec.entryBar != null && rec.exitBar != null) rec.bars = rec.exitBar - rec.entryBar;
    rec.pnl = t['Profit USD'];
    rec.cumPnl = t['Cumulative profit USD'];

    const q = Number(t.Contracts);
    if (rec.qty == null && t.Contracts != null && Number.isFinite(q) && q > 0) rec.qty = q;
  }
  return Array.from(byNo.values())
    .filter((r) => r.entryTime != null)
    .sort((a, b) => a.tradeNo - b.tradeNo);
}

function toggleTester(open) {
  testerPanel.classList.toggle('open', open);

  requestAnimationFrame(() => {
    chart.resize(chartContainer.clientWidth, chartContainer.clientHeight);
    if (equityChart) equityChart.resize(equityContainer.clientWidth, equityContainer.clientHeight);
  });
}

const DD_DEF = 'Max drawdown: the peak is taken at closed trades; dips inside open trades count.';
function renderKeyStats(stats, totalTrades) {
  const host = el('keyStats');
  if (!host) return;
  host.textContent = '';
  const winners = stats.winning_trades;
  const pct = (winners != null && totalTrades)
    ? `${(100 * winners / totalTrades).toFixed(2)}%` : '—';
  const cards = [
    ['Total PnL', fmtMoney(stats.net_profit),
     stats.net_profit_pct != null ? `${stats.net_profit_pct >= 0 ? '+' : '−'}${Math.abs(stats.net_profit_pct).toFixed(2)}%` : '',
     stats.net_profit >= 0 ? 'pos' : 'neg'],
    ['Max drawdown', fmtMoney(stats.max_drawdown),
     stats.max_drawdown_pct != null ? `${stats.max_drawdown_pct.toFixed(2)}%` : '', null],
    ['Profitable trades', pct,
     (winners != null && totalTrades) ? `${winners}/${totalTrades}` : '', null],

    ['Profit factor',
     stats.profit_factor != null ? stats.profit_factor.toFixed(2) : '—', '',

     stats.profit_factor == null ? null
       : (stats.profit_factor >= 1 ? 'pos' : 'neg')],
  ];
  for (const [label, value, sub, cls] of cards) {
    const c = document.createElement('div');
    c.className = 'ks-card';
    const l = document.createElement('div');
    l.className = 'ks-label';
    l.textContent = label;
    const v = document.createElement('div');
    v.className = 'ks-value' + (cls ? ' ' + cls : '');
    v.textContent = value ?? '—';
    c.appendChild(l); c.appendChild(v);
    if (sub) {
      const sEl = document.createElement('div');
      sEl.className = 'ks-sub';
      sEl.textContent = sub;
      c.appendChild(sEl);
    }
    host.appendChild(c);
  }
}

function renderTesterSummary(stats, totalTrades) {
  renderKeyStats(stats, totalTrades);

  requestAnimationFrame(() => document.querySelectorAll('#keyStats *, #testerSummary *').forEach((e) => {
    if (e.children.length === 0 && /^max drawdown$/i.test((e.textContent || '').trim())) e.title = DD_DEF;
  }));
  const cards = [
    ['Net P&L', fmtMoney(stats.net_profit), stats.net_profit >= 0 ? 'pos' : 'neg'],
    ['Profit Factor', stats.profit_factor?.toFixed(2) ?? '—', null],
    ['Total Trades', totalTrades, null],
    ['Percent Profitable', stats.win_rate_pct != null ? `${stats.win_rate_pct.toFixed(1)}%` : '—', null],
    ['Gross Profit', fmtMoney(stats.gross_profit), 'pos'],
    ['Gross Loss', fmtMoney(-Math.abs(stats.gross_loss ?? 0)), 'neg'],
    ['Max Drawdown', stats.max_drawdown_pct != null
      ? `${fmtMoney(stats.max_drawdown)} (${stats.max_drawdown_pct.toFixed(2)}%)` : '—', 'neg'],

    ['Sharpe', stats.sharpe_ratio != null ? stats.sharpe_ratio.toFixed(3) : '—',
      stats.sharpe_ratio != null && stats.sharpe_ratio < 0.5 ? 'caution' : null],
    ['Sortino', stats.sortino_ratio != null ? stats.sortino_ratio.toFixed(3) : '—',
      stats.sortino_ratio != null && stats.sortino_ratio < 0.5 ? 'caution' : null],
    ['Avg Win / Avg Loss', stats.win_loss_ratio != null ? stats.win_loss_ratio.toFixed(2) : '—', null],
    ['Largest Win', fmtMoney(stats.largest_win), 'pos'],
    ['Largest Loss', fmtMoney(stats.largest_loss), 'neg'],

    ['Top Trade % of Gross', (stats.largest_win && stats.gross_profit)
      ? `${(100 * stats.largest_win / stats.gross_profit).toFixed(1)}%` : '—',
      (stats.largest_win && stats.gross_profit
        && 100 * stats.largest_win / stats.gross_profit > 15) ? 'caution' : null],
    ['Avg Bars In Trade', stats.avg_bars != null ? stats.avg_bars.toFixed(1) : '—', null],

    ['Commission Paid', fmtMoney(stats.commission_paid),
      (stats.commission_paid === 0) ? 'caution' : null],
  ];
  testerSummaryRow.innerHTML = '';
  for (const [label, value, cls] of cards) {
    const card = document.createElement('div');
    card.className = 'tester-card';
    const l = document.createElement('div');
    l.className = 'label'; l.textContent = label;
    const v = document.createElement('div');
    v.className = cls ? `value ${cls}` : 'value'; v.textContent = value;
    card.appendChild(l); card.appendChild(v);
    testerSummaryRow.appendChild(card);
  }
  renderProvenance(stats);
}

function renderProvenance() {
  let bar = el('provenanceBar');
  if (!bar) { bar = mk('div'); bar.id = 'provenanceBar'; testerSummaryRow.parentNode.insertBefore(bar, testerSummaryRow.nextSibling); }
  const source = fullBacktest && (fullBacktest.data_source || (!savedRunView && symbolProvenance[fullBacktest.symbol]));
  bar.textContent = source?.synthetic === true
    ? 'Synthetic demonstration: these results use invented prices. No out-of-sample assessment has been verified.'
    : source?.source && source.source !== 'unknown'
      ? 'Research result on imported data. No out-of-sample assessment has been verified.'
      : 'Research result. Data-source provenance and out-of-sample performance have not been verified.';
  const rp = el('resProv'); if (rp) rp.textContent = bar.textContent;
}

function concentrationText(st) {
  const s = st || {};
  const win = Number(s.largest_win), gp = Number(s.gross_profit), net = Number(s.net_profit);
  if (!(win > 0) || !(gp > 0)) return '';
  const p = (x) => `${(100 * x).toFixed(1)}%`;
  return `, and its largest trade is ${p(win / gp)} of gross profit`
    + (net > 0 ? ` and ${p(win / net)} of net profit` : ' (net profit is not positive)');
}

function wireTesterViewToggle() {
  const body = document.getElementById('testerBody');
  const rep = document.getElementById('viewReport');
  const trd = document.getElementById('viewTrades');
  if (!body || !rep || !trd || rep.dataset.wired) return;
  rep.addEventListener('click', () => {
    body.classList.remove('view-trades');
    rep.classList.add('active'); trd.classList.remove('active');
  });
  trd.addEventListener('click', () => {
    body.classList.add('view-trades');
    trd.classList.add('active'); rep.classList.remove('active');
  });
  rep.dataset.wired = '1';
}

function renderTesterToolbar(data, trades) {
  wireTesterViewToggle();
  const set = (id, text) => {
    const el2 = document.getElementById(id);
    if (el2) el2.querySelector('b').textContent = text;
  };
  const name = document.getElementById('stratName');
  if (name) name.textContent = strategyNameOf(data);
  const times = trades.map((t) => t.entryTime).filter(Boolean).sort((a, b) => a - b);
  if (times.length) {
    const f = new Date(times[0] * 1000), l = new Date(times[times.length - 1] * 1000);
    const fmt = (d) => d.toLocaleDateString(undefined, { month: 'short', day: 'numeric', year: 'numeric' });
    set('ttRange', `${fmt(f)} — ${fmt(l)}`);
  }

  const ci = document.getElementById('capitalInput');
  if (ci && !ci.dataset.wired) {
    ci.value = localStorage.getItem('pinelab.capital') || '';
    ci.addEventListener('change', () => {
      const v = Number(String(ci.value).replace(/[^0-9.]/g, ''));
      if (v > 0) localStorage.setItem('pinelab.capital', String(v));
      else localStorage.removeItem('pinelab.capital');
      if (window.PineReport && window.PineReport.rerender) window.PineReport.rerender();

      if (symbolSelect && symbolSelect.value) loadStats(symbolSelect.value);
    });
    ci.dataset.wired = '1';
  }

  if (ci) {
    const cap = engineCapital((fullBacktest || data).stats);
    ci.placeholder = cap ? fmtMoney(cap) : 'not set';   
    const tc = document.getElementById('ttCapital');
    if (tc) {
      tc.title = (cap ? `The engine ran this backtest with ${fmtMoney(cap)} starting capital - `
        + 'its Net % is of that. ' : '')
        + 'Type a different capital to derive the report\'s percentages from it instead; '
        + 'anything derived from a capital you type is marked as an ASSUMPTION.';
    }
  }
}

function renderStratBox(data) {
  const box = document.getElementById('stratBox');
  if (!box) return;

  box.hidden = false;
  const s = data.stats || {};
  box.innerHTML = '';
  const t = document.createElement('div');
  t.className = 'title'; t.textContent = `${strategyNameOf(data)} · live run`;
  box.appendChild(t);
  const rows = [
    ['Net profit', fmtMoney(s.net_profit)],
    ['Closed trades', String(data.trades ?? '—')],
    ['Profit factor', s.profit_factor != null ? s.profit_factor.toFixed(3) : '—'],
    ['Max drawdown', fmtMoney(s.max_drawdown)],
  ];

  for (const [k, v] of rows) {
    const r = document.createElement('div');
    r.className = 'r';
    const a = document.createElement('span'); a.textContent = k;
    const b = document.createElement('span'); b.textContent = v;
    r.appendChild(a); r.appendChild(b);
    box.appendChild(r);
  }

  const tg = document.createElement('button');
  tg.type = 'button'; tg.className = 'sb-toggle';
  tg.addEventListener('click', () => {
    const open = box.classList.contains('collapsed');
    try { sessionStorage.setItem(STRATBOX_KEY, open ? '1' : '0'); } catch (e) {  }
    setStratBoxOpen(box, open);
  });
  box.appendChild(tg);
  setStratBoxOpen(box, stratBoxOpenPref());
}
const STRATBOX_KEY = 'pinelab.stratBoxOpen';
function stratBoxOpenPref() {
  let v = null;
  try { v = sessionStorage.getItem(STRATBOX_KEY); } catch (e) {  }
  return v === '1' ? true : v === '0' ? false : window.innerWidth > 1100;
}
function setStratBoxOpen(box, open) {
  box.classList.toggle('collapsed', !open);
  const tg = box.querySelector('.sb-toggle');
  if (!tg) return;
  tg.textContent = open ? '−' : '+';
  tg.setAttribute('aria-expanded', open ? 'true' : 'false');
  tg.setAttribute('aria-label', open ? 'Hide the strategy summary' : 'Show the strategy summary');
  tg.title = tg.getAttribute('aria-label');
}

function renderEquityCurve(trades) {
  ensureEquityChart();
  const points = trades
    .filter((r) => r.exitTime != null)
    .sort((a, b) => a.exitTime - b.exitTime)
    .map((r) => ({ time: r.exitTime, value: r.cumPnl }));

  if (window.PinePerformance) {
    if (equitySeries) {
      try { equityChart.removeSeries(equitySeries); } catch (e) {}
      equitySeries = null;
    }
    const st = (savedRunView && savedRunView.data.stats) || {}, bh = savedRunView && savedRunView.buy_hold;

    const cap = st.buy_hold_return != null && st.buy_hold_return_pct ? st.buy_hold_return / (st.buy_hold_return_pct / 100) : null;
    window.PinePerformance.render(equityChart, trades, rawBars, bh ? { capital: cap, pct: bh.pct, ok: bh.ok } : null);
  } else {
    equitySeries.setData(points);
  }
  equityChart.timeScale().fitContent();

  requestAnimationFrame(() => {
    requestAnimationFrame(() => {
      if (!equityChart) return;
      equityChart.resize(equityContainer.clientWidth, equityContainer.clientHeight);
      equityChart.timeScale().fitContent();
    });
  });
}

function renderTradeTable() {
  const { key, dir } = tradeSort;
  const rows = [...currentTrades].sort((a, b) => {
    const av = a[key] ?? 0, bv = b[key] ?? 0;
    if (av < bv) return -1 * dir;
    if (av > bv) return 1 * dir;
    return 0;
  });
  tradeTableBody.innerHTML = '';
  for (const r of rows) {
    const tr = document.createElement('tr');
    const pnlCls = r.pnl >= 0 ? 'pos' : 'neg';
    const cells = [
      [r.tradeNo, null],
      [r.direction, null],

      [r.exitSignal && r.exitSignal !== 'unnamed' ? r.exitSignal
        : (r.exitTime == null ? 'open' : '—'), 'signal'],
      [r.entryTime != null ? fmtDateTime(r.entryTime) : '—', null],
      [r.entryPrice != null ? fmtFill(r.entryPrice) : '—', null],
      [r.exitTime != null ? fmtDateTime(r.exitTime) : 'open', null],
      [r.exitPrice != null ? fmtFill(r.exitPrice) : '—', null],
      [fmtMoney(r.pnl), pnlCls],
      [fmtMoney(r.cumPnl), r.cumPnl >= 0 ? 'pos' : 'neg'],
    ];
    for (const [text, cls] of cells) {
      const td = document.createElement('td');
      if (cls) td.className = cls;
      td.textContent = text;
      tr.appendChild(td);
    }

    tr.addEventListener('click', () => {
      selectTrade(r.tradeNo);
      zoomToTrade(r);
      if (window.matchMedia(PHONE_MEDIA).matches) {
        const open = tr.nextElementSibling &&
                     tr.nextElementSibling.classList.contains('trade-detail');
        const existing = tradeTableBody.querySelector('tr.trade-detail');
        if (existing) existing.remove();
        if (!open) {
          const d = document.createElement('tr');
          d.className = 'trade-detail';
          const td = document.createElement('td');
          td.colSpan = 9;
          const sig = r.exitSignal && r.exitSignal !== 'unnamed'
            ? r.exitSignal : (r.exitTime == null ? 'open' : '—');

          td.textContent =
            'Signal ' + sig +
            '  ·  In ' + (r.entryTime != null ? fmtET(r.entryTime) + ' ET' : '—') +
            '  ·  Out ' + (r.exitTime != null ? fmtET(r.exitTime) + ' ET' : 'open') +
            '  ·  Cum ' + fmtMoney(r.cumPnl);
          d.appendChild(td);
          tr.after(d);
        }
        const chart = document.getElementById('chartCol');
        if (chart && chart.scrollIntoView) {
          chart.scrollIntoView({ behavior: 'smooth', block: 'start' });
        }
      }
    });
    tradeTableBody.appendChild(tr);
  }
  for (const th of document.querySelectorAll('#tradeTable th')) {
    th.classList.toggle('sorted', th.dataset.key === key);
  }
  renderTradeList(rows, lastTesterView);
}

function fmtDateTime(unixSeconds) { return fmtET(unixSeconds); }

function zoomToTrade(r) {
  const from = r.entryTime;
  const to = r.exitTime ?? r.entryTime;
  const pad = Math.max((to - from), 300) * 2; 
  chart.timeScale().setVisibleRange({ from: from - pad, to: to + pad });
}

let resultProvenance = null;
window.PineResultProvenance = () => (resultProvenance ? { ...resultProvenance } : null);

function renderResultProvenance() {
  const restored = !!resultProvenance && resultProvenance.kind === 'restored';

  const WHERE = resultProvenance && resultProvenance.saved
    ? `SAVED RUN #${resultProvenance.saved} - REPLAYED FROM WHAT IT STORED, NOT RE-MEASURED`
    : 'RESTORED FROM THIS BROWSER — NOT RE-MEASURED';
  refreshResultsState();
  const note = document.querySelector('#testerHeader .title-note');
  if (note) {
    note.textContent = !resultProvenance ? 'no result'
      : restored ? WHERE : 'run in this session';
    note.style.color = restored ? '#e3c04a' : '';
    note.style.fontWeight = restored ? '700' : '';
  }

  if (!resultProvenance) {
    const box = document.getElementById('stratBox');

    if (box) { box.textContent = ''; box.hidden = true; }
    const keys = document.getElementById('keyStats');
    if (keys) keys.textContent = '';
    const line0 = document.getElementById('testerSummaryLine');
    if (line0 && /trades/.test(line0.textContent || '')) {
      line0.textContent = 'Run a backtest to see results';
    }
    const bar0 = document.getElementById('restoredResultBar');
    if (bar0) bar0.style.display = 'none';
    const trust0 = document.getElementById('resultTrustNote');
    if (trust0) trust0.style.display = 'none';
    return;
  }
  const host = document.getElementById('testerSummaryRow');
  let bar = document.getElementById('restoredResultBar');
  if (!bar && host && host.parentNode) {
    bar = document.createElement('div');
    bar.id = 'restoredResultBar';
    bar.style.cssText = 'background:#3a3116; color:#e3c04a; '
      + 'border-bottom:1px solid #5a4c1c; padding:8px 14px; font-size:12px; '
      + 'line-height:1.5';
    host.parentNode.insertBefore(bar, host);
  }
  if (bar) {
    bar.style.display = restored ? '' : 'none';
    if (restored && resultProvenance.saved) {
      bar.textContent = `SAVED RUN #${resultProvenance.saved}, saved at ${resultProvenance.at}. Replayed from the bars, plot, trades and numbers that run stored on this PC. `
        + 'Nothing re-ran. Press Run Backtest to measure the live strategy.';
    } else if (restored) {
      bar.textContent = 'RESTORED RESULT — NOT MEASURED BY THIS SESSION. Every '
        + 'number below was read out of this browser’s local storage, saved at '
        + `${resultProvenance.at}. Nothing re-ran and nothing re-checked the `
        + 'values, so they carry no more authority than the storage they came '
        + 'from. A newer completed run may already sit in the ledger that this '
        + 'screen cannot see. Press Run Backtest to measure it.';
    }
  }

  const boxTitle = document.querySelector('#stratBox .title');
  if (boxTitle) {
    boxTitle.textContent = restored
      ? `${strategyNameOf(fullBacktest)} · RESTORED — not re-measured`
      : `${strategyNameOf(fullBacktest)} · live run`;
    boxTitle.style.color = restored ? '#e3c04a' : '';
  }

  const line = document.getElementById('testerSummaryLine');
  if (line && restored && !line.textContent.startsWith('RESTORED')) {
    line.textContent = `RESTORED · ${line.textContent}`;
  }

  const ks = document.getElementById('keyStats');
  if (ks) {
    const tag = document.getElementById('keyStatsProvenance');
    if (restored && !tag) {
      const t = document.createElement('div');
      t.id = 'keyStatsProvenance';
      t.style.cssText = 'grid-column:1/-1; color:#e3c04a; font-weight:700; '
        + 'font-size:11px; letter-spacing:.06em';
      t.textContent = WHERE;
      ks.insertBefore(t, ks.firstChild);
    } else if (!restored && tag) tag.remove();
  }

  const trust = document.getElementById('resultTrustNote');
  if (trust) {
    trust.style.display = restored ? '' : 'none';
    trust.textContent = restored
      ? (resultProvenance.saved ? WHERE : 'RESULT RESTORED FROM THIS BROWSER — NOT RE-MEASURED') : '';
  }
}

let fullBacktest = null;
renderResultProvenance();

function statsFromTradeList(tl, full) {
  const byNo = new Map();
  for (const r of tl) {
    const no = r['Trade #'];
    if (no == null) continue;
    if (!byNo.has(no)) byNo.set(no, {});
    const t = byNo.get(no);
    if (/entry/i.test(r.Type || '')) t.eb = r['Bar Index'];
    else { t.xb = r['Bar Index']; t.pnl = r['Profit USD']; t.dd = r['Drawdown USD']; }
  }
  const T = [...byNo.keys()].sort((a, b) => a - b).map((k) => byNo.get(k))
    .filter((t) => t.pnl != null);
  const p = T.map((t) => t.pnl);

  const W = p.filter((x) => x > 0), L = p.filter((x) => x < 0);
  const sum = (a) => a.reduce((s, x) => s + x, 0);
  const gw = sum(W), gl = -sum(L), net = sum(p);

  let cap = full && full.net_profit_pct ? full.net_profit / (full.net_profit_pct / 100) : null;
  if (!(Number.isFinite(cap) && cap > 0)) cap = null;
  let peak = 0, cum = 0, mdd = 0, mddPeak = 0;
  for (const t of T) {
    const low = cum - Math.abs(t.dd || 0);
    if (peak - low > mdd) { mdd = peak - low; mddPeak = peak; }
    cum += t.pnl;
    peak = Math.max(peak, cum);
  }
  const avgW = W.length ? gw / W.length : null;
  const avgL = L.length ? sum(L) / L.length : null;
  return {
    net_profit: net, net_profit_pct: cap ? 100 * net / cap : null,
    gross_profit: gw, gross_loss: gl, profit_factor: gl > 0 ? gw / gl : null,
    winning_trades: W.length, losing_trades: L.length,
    win_rate_pct: p.length ? 100 * W.length / p.length : null,

    largest_win: W.length ? Math.max(...W) : null,
    largest_loss: L.length ? Math.min(...L) : null,
    avg_win: avgW, avg_loss: avgL,
    win_loss_ratio: avgW != null && avgL ? avgW / Math.abs(avgL) : null,
    avg_bars: T.length ? sum(T.map((t) => t.xb - t.eb)) / T.length : null,
    max_drawdown: mdd, max_drawdown_pct: cap ? 100 * mdd / (cap + mddPeak) : null,
    commission_paid: full && full.commission_paid === 0 ? 0 : null,
    sharpe_ratio: null, sortino_ratio: null,
  };
}

window.__statsFromTradeList = statsFromTradeList;

function testerWindowFor(want) {

  const src = revealedSrc();
  const inReplay = replayCut() != null;
  if (!src.length) return null;
  const end = src[src.length - 1].time + 300;
  if (want == null || want === 'all' || want === 'recent') {
    return inReplay ? { from: src[0].time, toExclusive: end } : null;
  }
  let from;
  if (want === 'ytd') {
    const d = new Date(end * 1000);
    from = Date.UTC(d.getUTCFullYear(), 0, 1) / 1000;
  } else if (sessionRange(want)) {

    from = src[sessionStartIndex(Number(want), src, etDay)].time;
  } else {
    const n = Number(want);
    if (!(n > 0)) return null;
    from = end - n * 86400;
  }
  return { from, toExclusive: end };
}

function renderTesterForWindow(want) {
  if (!fullBacktest) return;
  if (want === undefined) want = currentWant();

  const win = testerWindowFor(want);
  if (!win) {
    renderTester(fullBacktest, { window: null });
    return;
  }
  window.__testerWindow = win;

  const inReplay = replayCut() != null;
  const rows = fullBacktest.trade_list || [];
  const entryAt = new Map(), exitAt = new Map(), entryRow = new Map();
  for (const r of rows) {
    const t = parseBacktestDateTime(r['Date/Time']);
    if (/entry/i.test(r.Type || '')) { entryAt.set(r['Trade #'], t); entryRow.set(r['Trade #'], r); }
    else exitAt.set(r['Trade #'], t);
  }
  const keep = new Set();
  const openRows = [];
  for (const [no, t] of entryAt) {
    if (t == null || t >= win.toExclusive) continue;
    const x = exitAt.get(no);
    if (inReplay && !(x != null && x < win.toExclusive)) openRows.push(entryRow.get(no));
    else if (t >= win.from) keep.add(no);
  }
  const tl = rows.filter((r) => keep.has(r['Trade #']));
  const extra = {};
  if (inReplay) {

    for (const r of fullBacktest.open_trade_list || []) {
      const t = /entry/i.test(r.Type || '') ? parseBacktestDateTime(r['Date/Time']) : null;
      if (t != null && t < win.toExclusive) openRows.push(r);
    }
    extra.open_trade_list = [];
    extra._cursorOpen = cursorOpenPosition(openRows);
  }
  renderTester({ ...fullBacktest, trade_list: tl, trades: keep.size, ...extra,
                 stats: statsFromTradeList(tl, fullBacktest.stats) },
               { window: { from: win.from, to: win.toExclusive, want } });
}

function cursorOpenPosition(entries) {
  if (!entries.length) return null;
  const src = revealedSrc();
  const mark = src[src.length - 1];
  if (!mark) return null;
  const side = /short/i.test(entries[0].Type || '') ? 'short' : 'long';
  let pnl = 0;
  for (const en of entries) {
    const q = Number(en.Contracts), px = Number(en['Price USD']);
    if (!Number.isFinite(q) || !Number.isFinite(px)) { pnl = null; break; }
    pnl += q * (mark.close - px) * (/short/i.test(en.Type || '') ? -1 : 1);
  }
  return { side, n: entries.length, atCursor: true,
           entryTime: parseBacktestDateTime(entries[0]['Date/Time']), entryPrice: entries[0]['Price USD'],
           markTime: mark.time, markPrice: mark.close, pnl };
}

function renderFullRunPanel(data) {
  clearFullRunPanel();
  const s = data.stats || {};
  const pct = (v) => (Number.isFinite(v) ? `${v.toFixed(2)}%` : null);
  const rows = [
    ['Trades', data.trades, null],
    ['Profit Factor', s.profit_factor?.toFixed(2), null],
    ['Net Profit', fmtMoney(s.net_profit), s.net_profit >= 0 ? 'pos' : 'neg'],
    ['Net %', pct(s.net_profit_pct), null],
    ['Gross Profit', fmtMoney(s.gross_profit), 'pos'],
    ['Gross Loss', fmtMoney(-Math.abs(s.gross_loss)), 'neg'],
    ['Max Drawdown %', pct(s.max_drawdown_pct), null],

    ['Win Rate %', (() => {
      const pct = Number.isFinite(s.win_rate_pct) ? s.win_rate_pct : null;
      const won = Number.isFinite(s.winning_trades) ? s.winning_trades : null;
      const n = Number.isFinite(data.trades) ? data.trades : null;

      if (n === 0) return 'no trades to rate';
      if (n == null) return won != null ? 'trade count not recorded' : 'not measured';
      if (won != null) return `${(100 * won / n).toFixed(1)}% (${won}/${n})`;
      if (pct != null) return `${pct.toFixed(1)}% (counts not recorded)`;
      return null;   
    })(), null],
    ['Sharpe', s.sharpe_ratio?.toFixed(2), null],
  ];

  const head = document.createElement('div');
  head.className = 'stat-row';
  const hl = document.createElement('span'); hl.className = 'label';
  const hb = document.createElement('b');
  hb.textContent = resultProvenance && resultProvenance.kind === 'restored'
    ? 'Full run (restored, not re-measured)' : 'Full run';
  hl.appendChild(hb);
  const hv = document.createElement('span'); hv.className = 'value';
  hv.textContent = `all ${data.trades} trades`;
  head.appendChild(hl); head.appendChild(hv);
  backtestResult.prepend(head);
  let after = head;
  for (const [label, value, cls] of rows) {
    const row = document.createElement('div');
    row.className = 'stat-row';
    const labelSpan = document.createElement('span');
    labelSpan.className = 'label'; labelSpan.textContent = label;
    const valueSpan = document.createElement('span');
    valueSpan.className = cls ? `value ${cls}` : 'value';
    valueSpan.textContent = value ?? '—';
    row.appendChild(labelSpan); row.appendChild(valueSpan);
    after.after(row); after = row;
  }
  const op = openPositionOf(data);
  if (op) after.after(mk('div', 'combo-box open-pos-note', openPositionText(op)));
  syncFullRunPanelToReplay();
}
function clearFullRunPanel() {
  backtestResult.querySelectorAll('.stat-row, .open-pos-note, .replay-full-note').forEach((n) => n.remove());
}

function syncFullRunPanelToReplay() {
  const on = replayCut() != null;
  backtestResult.querySelectorAll('.stat-row, .open-pos-note').forEach((n) => { n.style.display = on ? 'none' : ''; });
  const note = backtestResult.querySelector('.replay-full-note');
  if (on && fullBacktest && !note) {
    backtestResult.prepend(mk('div', 'combo-box replay-full-note', 'Full-run figures are hidden during replay: '
      + 'they include trades the cursor has not reached. The Strategy Tester shows what is known at the cursor.'));
  } else if (!on && note) note.remove();
}

function openPositionOf(data) {

  if (data && '_cursorOpen' in data) return data._cursorOpen;
  const tl = (data && data.open_trade_list) || [];
  const en = tl.find((r) => /entry/i.test(r.Type || ''));
  if (!en) return null;
  const mark = tl.find((r) => !/entry/i.test(r.Type || ''));
  return {
    side: /short/i.test(en.Type || '') ? 'short' : 'long',
    entryTime: parseBacktestDateTime(en['Date/Time']), entryPrice: en['Price USD'],
    markTime: mark ? parseBacktestDateTime(mark['Date/Time']) : null,
    markPrice: mark ? mark['Price USD'] : null,
    pnl: mark && Number.isFinite(mark['Profit USD']) ? mark['Profit USD'] : null,
  };
}
function openPositionText(op) {
  if (op.atCursor) {
    return `Open at the replay cursor: ${op.n > 1 ? `${op.n} ${op.side} positions` : `1 ${op.side} position`} from `
      + `${op.entryTime != null ? `${fmtET(op.entryTime)} ET` : 'an unknown time'}`
      + `${op.pnl != null ? `, unrealised ${signedMoney(op.pnl)} at the cursor's close (${fmtPx(op.markPrice)})` : ''}`
      + '. Not counted in the trades or P&L above.';
  }
  return `Still open at the end of the data: 1 ${op.side} position from `
    + `${op.entryTime != null ? `${fmtET(op.entryTime)} ET` : 'an unknown time'}`
    + `${op.pnl != null ? `, unrealised ${signedMoney(op.pnl)} at the last close` : ''}`
    + '. Not counted in the trades or P&L above.';
}

let lastTesterView = null;
function renderTester(data, view) {
  histRefreshSoon();
  if (!view) {
    fullBacktest = data; selectedTradeNo = null; resetResTabScroll(); resultGen++;
    leaveTradeFraming();   

    resultFormKey = pendingRunKey || formKey(); pendingRunKey = null; runFailedMsg = null;
  }

  closeTradeSheet();
  tradeViewSeq++;
  lastTesterView = view || null;
  const trades = buildTradeRows(data.trade_list || []);
  currentTrades = trades;
  testerEmpty.style.display = 'none';
  testerBody.classList.remove('is-empty');
  testerContent.style.display = 'flex';
  renderTesterSummary(data.stats || {}, data.trades);
  renderEquityCurve(trades);
  if (window.PineReport) window.PineReport.render(trades, data.stats || {});
  renderTesterToolbar(data, trades);
  renderStratBox(data);
  renderTradeTable();
  const s = data.stats || {};
  testerSummaryLine.textContent =
    `${data.symbol} · ${data.trades} trades · Net P&L ${fmtMoney(s.net_profit)} · PF ${s.profit_factor?.toFixed(2) ?? '—'}`
    + (openPositionOf(data) ? ' · 1 open position not counted' : '');
  if (!view) renderFullRunPanel(data);

  if (view && view.window && fullBacktest) {
    const w = view.window;
    const fmtD = (s) => new Date(s * 1000).toLocaleDateString(undefined,
      { month: 'short', day: 'numeric', year: 'numeric' });
    const rb = document.querySelector('#ttRange b');

    if (rb) rb.textContent = `${fmtD(w.from)} - ${fmtD(w.to)}, ${data.trades} of ${fullBacktest.trades} trades entered in range`;
    testerSummaryLine.textContent = `${data.symbol}  ${data.trades} of ${fullBacktest.trades} trades entered in range, drawdown from range start` +
      `  Net P&L ${fmtMoney(s.net_profit)}` +
      (s.profit_factor != null ? `  PF ${s.profit_factor.toFixed(2)}` : '');

    const op = openPositionOf(data);
    if (op && op.atCursor) testerSummaryLine.textContent += `  ${openPositionText(op)}`;
  }

  renderPhoneResults(data, view, null);

  renderResultProvenance();

  if (!view) toggleTester(true);
  Assistant.runChanged();

  if (!view) {
    const w = currentWant();
    if ((w !== 'all' && w !== 'recent') || replayCut() != null) requestAnimationFrame(() => renderTesterForWindow());
  }
}

function clearTester(message) {
  if (window.PineIndicators && window.PineIndicators.clearStrategyOverlays) window.PineIndicators.clearStrategyOverlays();

  resultProvenance = null;
  renderResultProvenance();
  currentTrades = [];
  fullBacktest = null;
  clearFullRunPanel();   
  updateMarkerSrcNote();
  resultGen++;
  leaveTradeFraming();   

  testerContent.style.display = 'none';
  testerEmpty.style.display = 'block';
  testerEmpty.textContent = message;
  testerSummaryLine.textContent = message;

  testerBody.classList.add('is-empty');
  Assistant.runChanged();

  if (tradeList) tradeList.textContent = '';
  for (const [id, keepId] of [['resPanel-overview', 'resProv'], ['resPanel-performance', 'resPerfReport']]) {
    const p = el(id), keep = el(keepId);
    if (p) { p.textContent = ''; if (keep) p.appendChild(keep); }
  }
  const rp = el('resProv');
  if (rp) rp.textContent = '';
  const es = el('resEmptyStats');
  if (es) es.hidden = !/made no trades/i.test(message);
  lastRes = null;
  runFailedMsg = null;
  resultFormKey = null;
  refreshResultsState();
  listRows = new Map();
  selectedTradeNo = null;
  resetResTabScroll();
  closeTradeSheet();
  showBackToResults(false);
}

clearTester('Run a backtest to see results');

testerHeader.addEventListener('click', () => toggleTester(!testerPanel.classList.contains('open')));
for (const th of document.querySelectorAll('#tradeTable th')) {
  th.addEventListener('click', () => {
    if (tradeSort.key === th.dataset.key) {
      tradeSort.dir *= -1;
    } else {
      tradeSort = { key: th.dataset.key, dir: 1 };
    }
    renderTradeTable();
  });
}

async function loadBacktestSymbols() {
  try {
    const res = await fetch(`${BACKTEST_API}/symbols`);
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    const data = await res.json();
    backtestSymbols = data.symbols || [];
  } catch (e) {

    backtestSymbols = [];
    backtestUnsupported.style.display = 'block';
    backtestUnsupported.textContent = `Backtest API unreachable at ${BACKTEST_API}: ${e.message}`;
    backtestForm.style.display = 'none';
  }
}

function refreshBacktestAvailability(symbol, ticket) {
  if (backtestSymbols.length === 0) return; 
  if (backtestSymbols.includes(symbol)) {
    backtestUnsupported.style.display = 'none';
    backtestForm.style.display = 'block';
  } else {
    backtestUnsupported.style.display = 'block';
    backtestUnsupported.textContent =
      `Backtest engine has no cached data for ${symbol}. Supported: ${backtestSymbols.join(', ')}.`;
    backtestForm.style.display = 'none';
  }

  if (ticket !== undefined && !ownsPlot(ticket)) return;
  backtestResult.innerHTML = '';
  clearTester('Run a backtest to see results');
}

let executedRun = null;

let activeBuilderStrategy = null;
let savedStrategyNames = [];

const humanSlug = (slug) => String(slug || '').split('_').filter(Boolean)
  .map((w) => w[0].toUpperCase() + w.slice(1)).join(' ');
const asstStrategyNames = () =>
  savedStrategyNames.map((s) => ({ name: humanSlug(s.slug), version: s.version }));
const currentStrategyLabel = () =>
  activeBuilderStrategy ? (activeBuilderStrategy.label || activeBuilderStrategy.spec.name)
    : strategyNameOf(fullBacktest);

let plotSeq = 0;
const claimPlot = () => ++plotSeq;
const ownsPlot = (ticket) => ticket === plotSeq;

window.__supersededWrites = 0;
const refusePlot = () => { window.__supersededWrites += 1; (window.__navLog = window.__navLog || []).push('refuse'); };

let layoutSeq = 0;   
let viewSeq = 0;   
function beginNavigation(kind) {
  const t = claimPlot();
  const exec = kind === 'run' || kind === 'assistant-backtest';

  layoutSeq++;
  if (!exec || savedRunView) viewSeq++;   
  const v = viewSeq;
  (window.__navLog = window.__navLog || []).push(kind + '#' + t); if (window.__navLog.length > 60) window.__navLog.shift();   

  const rt = exec ? null : beginScreenLoad(symbolSelect.value);
  return { kind, t, rt, current: () => ownsPlot(t), view: () => v === viewSeq };
}

function observeView() {
  const v = viewSeq;
  return { kind: 'observe', t: null, current: () => true, view: () => v === viewSeq };
}

function forgetSavedRun() {

  try { localStorage.removeItem(RUN_KEY); } catch (e) {  }
}

function clearExecutedRun(why, keepClaim) {   

  if (!keepClaim) claimPlot();
  executedRun = null;
  activeBuilderStrategy = null;
  forgetSavedRun();
  if (window.PineObjectTree && typeof window.PineObjectTree.render === 'function') {
    window.PineObjectTree.render();
  }
}

window.PineExecutedRun = () => (executedRun ? JSON.parse(JSON.stringify(executedRun)) : null);

const RUN_KEY = 'pinelab.lastRun';

function barsDigestNow() {

  if (!window.PineIndicators || typeof window.PineIndicators.digestOf !== 'function') return null;
  try { return window.PineIndicators.digestOf(lastBars); } catch (e) { return null; }
}

let persistNote = null;
window.PineRunPersistNote = () => persistNote;

let executionNote = null;
window.PineExecutionNote = () => executionNote;

let executionProxyOnly = false;
window.PineExecutionProxyOnly = () => executionProxyOnly;

function applyExecutionVerification(data) {
  const ex = data.execution || {};
  const chartDigest = barsDigestNow();
  executionNote = null;
  executionProxyOnly = false;
  const covers = ex.digest_covers;
  const scope = ex.digest_scope;
  const interpretable = covers === 'execution-input'
    && scope === 'time-seconds-and-close';
  const decoded = interpretable ? ex.bars_digest : null;
  const source = ex.source_digest;
  const q = ex.quantisation;
  if (!chartDigest) {
    executionNote = 'This chart could not produce a digest of its own bars, so '
      + `the engine's report (${ex.data_file}, ${ex.bars} bars) cannot be `
      + 'compared with what is on screen. The failure is on this side.';
  } else if (!decoded) {
    executionNote = 'The engine did not report which bars it executed on in '
      + 'terms this page can interpret'
      + `${ex.decode_problem ? ` - ${ex.decode_problem}` : ''}`
      + `${ex.bars_digest ? ` (covers ${covers || 'unstated'}, scope `
          + `${scope || 'unstated'})` : ''}`
      + ', so this result cannot be matched to the candles on screen. '
      + (source && source === chartDigest
         ? 'The source file this dataset names does match this chart, which is '
           + 'suggestive and is not the same as knowing what was read.'
         : "The numbers are the engine's; whether they describe this chart is "
           + 'unverified.');
  } else if (decoded === chartDigest) {
    executionNote = null;
  } else if (source === chartDigest && q && q.explains === true) {
    executionProxyOnly = true;
    executionNote = "The cache's TIME-AND-CLOSE SERIES matches the source file "
      + "after applying the close encoding, so the engine executed a "
      + `REDUCED-PRECISION rendering of that series. Its cache (${ex.data_file}) `
      + "stores high, low and close as 32-bit offsets from a 64-bit open, so "
      + "the closes it computed on are not bit-for-bit the ones drawn here - "
      + `on this dataset, ${q.differing.toLocaleString()} of `
      + `${q.bars.toLocaleString()} bars differ (${q.pct}%), by at most `
      + `${q.max_abs.toExponential(2)}. Open, high, low and volume were not `
      + "compared and nothing here speaks for them.";
  } else if (source === chartDigest && q) {
    executionNote = "The engine read a time-and-close series that differs from "
      + "this chart's, and the difference is NOT explained by the cache "
      + "format: re-encoding the source file the way the container does does "
      + `not reproduce what the cache holds (${q.unexplained} of ${q.bars} `
      + "bars unexplained). The source file matches this chart, so the cache "
      + "is the odd one out - it may be stale or belong to another dataset.";
  } else if (source === chartDigest) {
    executionNote = "The source file matches this chart's time-and-close "
      + "series, but the engine read something different from it, and whether "
      + "the cache encoding explains that difference COULD NOT BE DETERMINED "
      + "- the two series were not comparable bar for bar. The cause is open.";
  } else {
    executionNote = "THE TIME-AND-CLOSE SERIES THE ENGINE READ IS NOT THIS "
      + `CHART'S. It read ${ex.bars} bars from ${ex.data_file} (digest `
      + `${String(decoded).slice(0, 8)}...) and the chart holds `
      + `${chartDigest.slice(0, 8)}...`
      + (source
         ? (source !== chartDigest
            ? `, and the source file this dataset names (${String(source).slice(0, 8)}`
              + "...) has a time-and-close series that also differs from this "
              + `chart's${source === decoded ? ", though it matches what the "
                  + "engine read" : ""}.`
            : ".")
         : ", and no source digest was reported to compare against.")
      + " Whether that is a different dataset, a stale cache or something else "
      + "is not established here. Reload the chart, then run it again.";
  }
  return { inputVerified: !executionNote, inputProxyOnly: executionProxyOnly,
           dataFile: ex.data_file || null };
}

let justLoaded = true;

function persistRun(symbol, params, data) {
  const digest = barsDigestNow();
  if (!digest) { persistNote = 'not saved: the bar digest could not be computed'; return; }

  const tails = {};
  for (const n of [4000, 8000]) {   
    if (rawBars.length > n) {
      try { tails[n] = window.PineIndicators.digestOf(rawBars.slice(-n)); } catch (e) {  }
    }
  }

  let rawDigest = null;
  try { rawDigest = window.PineIndicators.digestOf(rawBars); } catch (e) {  }
  try {

    const { overlays: _ov, ...slim } = data;
    localStorage.setItem(RUN_KEY, JSON.stringify(
      { v: 1, symbol, params, data: slim, digest, tails, rawDigest, rawN: rawBars.length, at: new Date().toISOString() }));
    persistNote = null;
  } catch (e) {

    persistNote = `not saved: ${e.name || 'storage error'}`;
    try { localStorage.removeItem(RUN_KEY); } catch (e2) {  }
  }
}

function readSavedRun() {
  let raw;
  try { raw = localStorage.getItem(RUN_KEY); } catch (e) { return null; }
  if (!raw) return null;
  try {
    const rec = JSON.parse(raw);

    if (!rec || rec.v !== 1 || !rec.symbol || !rec.digest || !rec.data) return null;

    const plainObject = (v) => !!v && typeof v === 'object' && !Array.isArray(v);
    const d = rec.data;
    if (!plainObject(d)) return null;
    if (!Number.isFinite(d.trades) || d.trades < 0) return null;
    if (!Array.isArray(d.trade_list)) return null;

    if (d.trades > 0 && d.trade_list.length === 0) return null;
    if (d.trade_list.some((t) => !plainObject(t))) return null;

    if (d.trade_list.some((t) => t['Trade #'] == null)) return null;
    const ids = new Set(d.trade_list.map((t) => t['Trade #']));
    if (ids.size !== d.trades) return null;

    const lifecycle = new Map();
    for (const t of d.trade_list) {
      const id = t['Trade #'];
      const e = lifecycle.get(id) || { entry: 0, exit: 0 };
      if (/entry/i.test(t.Type || '')) e.entry += 1; else e.exit += 1;
      lifecycle.set(id, e);
    }
    let closedTrades = 0;
    for (const [, e] of lifecycle) {
      if (e.entry !== 1 || e.exit > 1) return null;
      if (e.exit === 1) closedTrades += 1;
    }
    if (!plainObject(d.stats)) return null;

    let counted = 0;
    for (const k of ['winning_trades', 'losing_trades']) {
      const v = d.stats[k];
      if (v === null || v === undefined) continue;
      if (typeof v !== 'number' || !Number.isFinite(v) || v < 0) return null;
      if (v > d.trades) return null;
      counted += v;
    }

    if (counted > closedTrades) return null;
    if (!plainObject(rec.params)) return null;
    if (rec.params.family !== undefined) {

      if (!/^user_[a-z0-9_]+_v[1-9][0-9]*$/.test(String(rec.params.family))) return null;
      if (!/^[0-9a-f]{64}$/.test(String(rec.params.spec_sha256))) return null;
      if (!plainObject(rec.params.spec) || typeof rec.params.spec.name !== 'string') return null;
    } else return null;
    if (typeof rec.at !== 'string' || !rec.at.trim()) return null;
    return rec;
  } catch (e) { return null; }
}

let restoreNote = null;
window.PineRestoreNote = () => restoreNote;

function savedRunForThisChart() {
  restoreNote = null;
  const rec = readSavedRun();
  if (!rec) return null;
  if (rec.symbol !== symbolSelect.value) {

    return null;
  }
  if (!savedRunDigestMatches(rec)) {
    restoreNote = 'A saved backtest for this symbol was not restored: it ran on '
                + 'bars that have since changed, so its numbers describe data '
                + 'this chart is no longer showing. Run it again.';
    return null;
  }
  return rec;
}

function savedRunDigestMatches(rec) {
  const now = barsDigestNow();
  if (!now) return false;
  if (now === rec.digest) return true;
  const L = rawBars.length;
  const dig = (bars) => { try { return window.PineIndicators.digestOf(bars); } catch (e) { return null; } };

  if (typeof rec.rawDigest === 'string' && Number.isInteger(rec.rawN) && rec.rawN > 0 && L >= rec.rawN) {
    if (dig(L === rec.rawN ? rawBars : rawBars.slice(-rec.rawN)) === rec.rawDigest) return true;
  }
  const t = rec.tails;
  if (!t || typeof t !== 'object' || !t[L]) return false;
  return t[L] === dig(rawBars);
}

function restoreRun(rec, ticket) {
  if (!rec) return false;

  if (ticket !== undefined && !ownsPlot(ticket)) { refusePlot(); return false; }
  if (rec.symbol !== symbolSelect.value) { refusePlot(); return false; }
  if (!savedRunDigestMatches(rec)) { refusePlot(); return false; }

  let markers;
  try { markers = tradeListToMarkers(rec.data.trade_list || []); }
  catch (e) { refusePlot(); return false; }
  if (markers.length !== (rec.data.trade_list || []).length) { refusePlot(); return false; }

  resultProvenance = { kind: 'restored', at: rec.at };

  const fam = rec.params.family;
  activeBuilderStrategy = fam
    ? { family: fam, spec: rec.params.spec, label: rec.data._customStrategyName || rec.params.spec.name }
    : null;
  if (fam) setChosenFamily(`saved:${fam}`);   
  renderTester(rec.data);
  selectLiveBacktestOption();
  setChartMarkers(markers);
  showStrategyOverlays(null);   
  if (ticket !== undefined && !ownsPlot(ticket)) { refusePlot(); return false; }
  executedRun = { params: fam ? { family: fam, symbol: rec.symbol } : { ...rec.params },
                  trades: rec.data.trades,
                  name: fam ? rec.params.spec.name : undefined,
                  at: rec.at,

                  restored: true };
  if (window.PineObjectTree) window.PineObjectTree.render();
  return true;
}

const LIVE_CLEARED_MSG = 'The live run was cleared when you picked a saved log - press Run to see it again.';
function showLiveClearedNotice() {
  testerEmpty.textContent = '';
  const p = mk('p', 'live-cleared-msg', LIVE_CLEARED_MSG);
  const b = mk('button', 'live-cleared-run', 'Run');
  b.type = 'button'; b.id = 'liveClearedRun';
  b.addEventListener('click', () => { if (!btRunBtn.disabled) runBacktest(); });
  testerEmpty.append(p, b);
  testerSummaryLine.textContent = LIVE_CLEARED_MSG;
  toggleTester(true);
}

let runSeq = 0;

const RUN_TIMEOUT_MS = 180000;

const chartWaitMs = () => window.__chartWaitMs || 60000;

function runFailure(text) { const e = new Error(text); e.plain = true; return e; }

async function runBacktest(pin) {
  const sym = symbolSelect.value, tk = { rt: beginScreenLoad(sym), began: false, done: false, threw: null };

  try { await runBacktestInner(pin, tk); } catch (e) { tk.threw = e; throw e; } finally {
    screenDepsFor(sym).then((d) => tk.rt.finish(runLost(sym, d, tk), runReason(sym, d, tk)));
  }
}
async function runBacktestInner(pin, tk = {}) {
  pin = pin && pin.family ? pin : null;
  const nav = beginNavigation('run');   
  nav.rt = tk.rt; nav.tk = tk;   
  if (savedRunView) await loadAll(nav);   
  if (!nav.current()) return;

  const fromSheet = PHONE_MQ.matches && sheetOpen();
  let landed = false;

  if (relevantChartLoads().length) {
    btRunBtn.disabled = true;
    btRunBtn.textContent = 'Waiting for chart...';
    const wasEmpty = testerBody.classList.contains('is-empty');
    if (wasEmpty) {
      testerEmpty.textContent = 'Waiting for the chart to finish loading, then running the backtest...';
      setResultsSkeleton(true);
    }
    const deadline = Date.now() + chartWaitMs();

    const lostWhileWaiting = () => {
      if (nav.current()) return false;
      if (btRunBtn.textContent === 'Waiting for chart...') { btRunBtn.disabled = false; btRunBtn.textContent = 'Run Backtest'; }
      if (wasEmpty && testerEmpty.textContent.startsWith('Waiting for the chart')) { testerEmpty.textContent = ''; setResultsSkeleton(false); }
      return true;
    };
    for (let ps; (ps = relevantChartLoads()).length;) {
      if (lostWhileWaiting()) return;
      const left = deadline - Date.now();
      if (left <= 0) {
        const msg = 'The chart did not finish loading within a minute, so the backtest '
          + 'was not run. Nothing was changed; try Run again.';
        btRunBtn.disabled = false;
        btRunBtn.textContent = 'Run Backtest';
        setResultsSkeleton(false);
        const old = el('chartWaitMsg');
        if (old) old.remove();
        const box = document.createElement('div');
        box.className = 'combo-box';
        box.id = 'chartWaitMsg';
        box.textContent = msg;
        backtestResult.prepend(box);
        if (wasEmpty) testerEmpty.textContent = msg;
        setStatus(msg);
        return;
      }
      let timer;

      await Promise.race([Promise.all(ps), new Promise((r) => { timer = setTimeout(r, Math.min(left, 250)); })]);
      clearTimeout(timer);
      await new Promise((r) => setTimeout(r, 0));
    }
    if (lostWhileWaiting()) return;   
  }
  if (!nav.current()) return;   
  const symbol = symbolSelect.value;
  if (pin && pin.symbol !== symbol) return;   
  const family = pin ? pin.family : chosenFamily;

  if (!isSavedFamily(family)) { setStatus('Choose a saved strategy before running a backtest.'); return; }
  btRunBtn.disabled = true;
  btRunBtn.textContent = 'Running...';
  try {
    await Assistant.backtestFamily(family.slice('saved:'.length));
    if (fromSheet && PHONE_MQ.matches && sheetOpen()) { setMobileSheet(false); openResults(); }
  } finally { btRunBtn.disabled = false; btRunBtn.textContent = 'Run Backtest'; }
}

function fmtMoney(v) {
  if (v === null || v === undefined) return '—';

  const c = Math.round(Math.abs(v) * 100) / 100;
  const sign = v < 0 ? '-' : '';
  return `${sign}$${c.toLocaleString(undefined, { maximumFractionDigits: 0 })}`;
}

const COMBO_LABELS = [];

const COMBO_KEY_ACRONYMS = new Set(['rsi', 'atr', 'ema', 'sma', 'macd']);
function humanizeComboKey(key) {
  return key.split('_').map((w, i) => (COMBO_KEY_ACRONYMS.has(w.toLowerCase())
    ? w.toUpperCase()
    : (i === 0 ? w.charAt(0).toUpperCase() + w.slice(1) : w))).join(' ');
}

const COMBO_EQUALS_KV = /^([a-z][a-z0-9_]*)=(.*)$/;

const COMBO_CONCAT_KV = /^([a-z][a-z0-9_]*?)(-?\d+(?:\.\d+)?%?|True|False)$/;

const COMBO_BARE_TICKER = /^[A-Z][A-Z0-9.]{0,9}$/;
function classifyComboToken(p) {
  for (const [re, fn] of COMBO_LABELS) {
    const m = p.match(re);
    if (m) return fn(m);
  }
  let m = p.match(COMBO_EQUALS_KV);
  if (m) return [humanizeComboKey(m[1]), m[2]];
  m = p.match(COMBO_CONCAT_KV);
  if (m) return [humanizeComboKey(m[1]), m[2]];
  if (COMBO_BARE_TICKER.test(p)) return ['Symbol', p];
  return ['', p];      
}
function renderComboChips(combo) {
  comboBox.innerHTML = '';
  if (!combo) { comboBox.textContent = '(no combo string)'; return; }
  comboBox.title = combo;            

  const chips = combo.split(/[|;]/).map(classifyComboToken);
  for (const [label, value] of chips) {
    const chip = document.createElement('span');
    chip.className = 'combo-chip';
    if (label) {
      const l = document.createElement('span');
      l.className = 'k'; l.textContent = label;
      chip.appendChild(l);
    }
    const v = document.createElement('span');
    v.className = 'v'; v.textContent = value;
    chip.appendChild(v);
    comboBox.appendChild(chip);
  }
}

async function loadStats(symbol, nav) {
  const stale = () => (nav && !nav.view()) || symbolSelect.value !== symbol;   
  if (stale()) return;
  comboBox.textContent = '—';
  statsBox.innerHTML = '';

  renderVerdict(symbol);
  let noResult = false;
  try {
    const data = await fetchJson(`/api/stats?symbol=${encodeURIComponent(symbol)}`);
    if (stale()) return;

    if (!data.run) { noResult = true; throw new Error(data.error || 'No backtest stats available.'); }
    const r = data.run;

    renderComboChips(r.combo);

    const wrDenom = (r.total_trades != null && r.total_trades > 0)
      ? r.total_trades : null;
    const wrCount = (r.winners != null && wrDenom != null) ? r.winners : null;
    const winRate = wrCount != null
      ? 100 * wrCount / wrDenom
      : (r.win_rate_pct != null && wrDenom != null ? r.win_rate_pct : null);

    const noTrades = r.total_trades === 0;
    const denomMissing = r.total_trades == null && r.winners != null;
    const wrFraction = wrCount != null ? `${wrCount}/${wrDenom}` : null;

    const rawCap = Number(localStorage.getItem('pinelab.capital'));
    const cap = Number.isFinite(rawCap) && rawCap > 0 ? rawCap : null;

    const netKnown = r.net_pnl != null && Number.isFinite(r.net_pnl);

    const rawPct = (cap && netKnown) ? (100 * (r.net_pnl / cap)) : null;
    const netPct = Number.isFinite(rawPct) ? rawPct : null;
    const pctOverflowed = rawPct != null && !Number.isFinite(rawPct);
    const engPct = netKnown && Number.isFinite(r.net_pct) ? r.net_pct : null;
    const engCap = engPct ? engineCapital({ net_profit: r.net_pnl, net_profit_pct: engPct }) : null;
    const rows = [
      ['Profit Factor', r.profit_factor?.toFixed(2), null],
      ['Total Trades', r.total_trades, null],
      ['Gross Profit', fmtMoney(r.gross_profit), 'pos'],
      ['Gross Loss', fmtMoney(-Math.abs(r.gross_loss)), 'neg'],
      ['Net P&L', fmtMoney(r.net_pnl), r.net_pnl >= 0 ? 'pos' : 'neg'],

      engPct != null && netPct == null ? ['Net P&L %',
        `${engPct >= 0 ? '+' : '−'}${Math.abs(engPct).toFixed(2)}%`, null,
        `Recorded by the engine: ${fmtMoney(r.net_pnl)} on the `
          + `${engCap ? fmtMoney(engCap) : 'starting'} capital it ran with.`] :
      ['Net P&L %',
       netPct != null ? `${netPct >= 0 ? '+' : '−'}${Math.abs(netPct).toFixed(2)}%`
                      : pctOverflowed ? 'capital too small to express'
                      : (netKnown ? 'no capital set' : 'net P&L not recorded'),
       netPct != null ? 'assumed' : 'absent',
       netPct != null
         ? `${fmtMoney(r.net_pnl)} against the ${fmtMoney(cap)} starting capital `
           + 'you entered in the Strategy Tester toolbar. THE LEDGER DOES NOT '
           + 'RECORD A CAPITAL - this is derived from your input, not a recorded '
           + 'figure, and it assumes the whole net was earned on that capital.'
         : pctOverflowed
           ? 'The capital you entered is so small that the percentage overflows '
             + 'to infinity. Nothing is shown rather than a number that is not one.'
           : (netKnown
            ? 'A percentage needs a starting capital and the ledger does not '
              + 'record one. Run a backtest in the Strategy Tester below - its '
              + 'toolbar only exists once there is a run - then set the starting '
              + 'capital there and this fills in, marked as derived from your '
              + 'input rather than recorded.'
            : 'This result has no net P&L recorded, so there is nothing to take a '
              + 'percentage OF. That is missing data on this row, not a missing '
              + 'setting - a capital would not fill it in.')],

      ['Max Drawdown %', r.max_dd_pct != null ? `${r.max_dd_pct.toFixed(2)}%` : 'not measured',
       r.max_dd_pct != null ? null : 'absent',
       r.max_dd_pct != null ? null
         : 'This result has no drawdown percentage recorded - it is missing, not '
         + 'zero, and the ledger does not record when or why it went missing. '
         + 'Re-running this symbol produces a new result, which would carry one. '
         + 'The Strategy Tester below computes drawdown live and is unaffected.'],
      ['Win Rate %',
       winRate == null
         ? (noTrades ? 'no trades to rate'
            : denomMissing ? 'trade count not recorded' : 'not measured')
         : wrFraction ? `${winRate.toFixed(1)}% (${wrFraction})`
         : `${winRate.toFixed(1)}% (counts not recorded)`,
       winRate != null ? null : 'absent',
       winRate == null
         ? (noTrades
            ? 'This result closed no trades, so there is no rate to compute - that '
            + 'is a property of the run rather than a missing record. Re-running '
            + 'the same rules over the same bars would close no trades again.'
            : denomMissing
              ? `The winning-trade count IS recorded for this row (${r.winners}), `
                + 'but the total it should be divided by is not, so the rate cannot '
                + 'be worked out and the count alone would not mean anything. It is '
                + 'the trade count that is missing here, not the winners.'
              : 'This result has no winning-trade count recorded, so a win rate '
              + 'cannot be worked out. "Same reason as Max Drawdown above" is what '
              + 'this said until round 51 measured it: 3,097 rows are missing this '
              + 'count while carrying a drawdown, and the two do not travel '
              + 'together. Re-running produces a new result, which would carry it.')
         : wrFraction
           ? `${wrFraction} winning trades, and the percentage is computed from `
             + 'those two counts rather than from the ledger\'s stored win_rate_pct '
             + '- so the rate and the fraction here cannot disagree with each other. '
             + 'The denominator is the same Total Trades shown above.'
           : 'The ledger recorded a rate for this row but not the winning-trade '
             + 'count, so the fraction behind it cannot be shown. The percentage is '
             + 'the stored one.'],
      ['Exit Mode', r.exit_mode, null],

      ['Recorded by', r.last_written_by || r.actor || 'before this was tracked',
       (r.last_written_by || r.actor) ? null : 'absent',
       r.event_count === null
         ? 'The history table could not be read, so this is unknown - it is NOT '
           + 'the same as "never tracked".'
         : r.event_count > 1
           ? `Written ${r.event_count} times. run_events keeps each write's own `
             + `metrics plus the PROFIT FACTOR and author it displaced - not a full `
             + `snapshot of the row that was overwritten.`
           : 'Writes to this configuration are logged to run_events, which records '
             + 'the new metrics plus the profit factor and author it displaced. '
             + 'History starts from the round-13 migration; earlier writes were '
             + 'never recorded and cannot be recovered.'],
      ['Engine', r.engine === 'pynecore' ? 'PyneCore (verified)'
                : r.engine ? `${r.engine} — UNVERIFIED` : 'unknown',
       r.engine === 'pynecore' ? 'pos' : 'warn'],
    ];
    for (const [label, value, cls, why] of rows) {
      const row = document.createElement('div');
      row.className = 'stat-row';

      if (why) row.title = why;
      const labelSpan = document.createElement('span');
      labelSpan.className = 'label';
      labelSpan.textContent = label;
      const valueSpan = document.createElement('span');
      valueSpan.className = cls ? `value ${cls}` : 'value';
      valueSpan.textContent = value ?? '—';
      row.appendChild(labelSpan);
      row.appendChild(valueSpan);
      statsBox.appendChild(row);
    }
    return true;   
  } catch (e) {
    if (stale()) return;
    comboBox.textContent = 'No backtest stats available.';
    statsBox.textContent = '';
    const reasonRow = document.createElement('div');
    reasonRow.className = 'combo-box';
    reasonRow.textContent = e.message;
    statsBox.appendChild(reasonRow);

    return noResult;
  }
}

const chartLoads = new Map();
function trackChartLoad(p, sym = null, barSeq = null) {
  const t = Promise.resolve(p).catch(() => {}).finally(() => chartLoads.delete(t));
  chartLoads.set(t, { sym, barSeq });
  return p;
}
function relevantChartLoads() {
  const cur = symbolSelect && symbolSelect.value;
  return [...chartLoads].filter(([, m]) => (m.sym == null || m.sym === cur)
    && (m.barSeq == null || m.barSeq === barRequestSeq)).map(([t]) => t);
}
window.__chartLoading = () => relevantChartLoads().length > 0;

const histPanel = el('historyPanel');
let histTab = 'runs', histSeq = 0, histRuns = [], histTimer = null;
const HIST_PAGE = 30;
const HIST_TF = '5';   
const HIST_BADGE = { full: 'chart kept', trades_only: 'trades only', metrics_only: 'metrics only',
                     legacy_metrics: 'metrics only (before 0.5)' };
const hPct = (v) => (v == null ? '—' : `${v > 0 ? '+' : ''}${v.toFixed(1)}%`);
const hPf = (r) => (r.pf_inf ? '∞' : r.pf == null ? '—' : r.pf.toFixed(2));
const hWhen = (s) => (s ? s.slice(0, 16).replace('T', ' ') : '—');

async function histJson(url, opts) {
  const r = await fetch(url, { credentials: 'same-origin', ...opts });
  const body = await r.json().catch(() => null);
  if (!r.ok) throw new Error((body && (body.error || body.detail)) || `HTTP ${r.status}`);
  return body;
}

function histMsg(row, text) {
  if (row.nextSibling && row.nextSibling.classList && row.nextSibling.classList.contains('hr-msg')) row.nextSibling.remove();
  row.after(mk('div', 'hr-msg', text));
}

function histCard(r, board) {
  const row = mk('div', 'hr-row' + (savedRunView && savedRunView.run.id === r.id ? ' sel' : ''));
  row.dataset.id = r.id;
  const open = mk('button', 'hr-open');
  open.type = 'button';
  const top = mk('div', 'hr-top');
  top.append(mk('b', '', board ? `#${r.rank} · run ${r.id}` : `#${r.id}`), mk('span', '', hWhen(r.created_at)),
    mk('span', 'hr-dim', [board ? r.symbol : null, r.strategy || '—', r.kind || '—', r.window || '—'].filter(Boolean).join(' · ')),
    mk('span', 'hr-badge' + (r.payload === 'full' ? ' full' : ''), HIST_BADGE[r.payload] || r.payload));
  const grid = mk('div', 'hr-grid');
  for (const [k, v] of [['Trades', r.trades ?? '—'], ['Net', hPct(r.net_pct)], ['PF', hPf(r)],
    ['Win', r.win_pct == null ? '—' : `${r.win_pct.toFixed(0)}%`],
    ['Max DD', r.max_dd_pct == null ? '—' : `${r.max_dd_pct.toFixed(1)}%`], ['Buy & hold', hPct(r.buy_hold_pct)]]) {
    const s = mk('span');
    s.append(mk('small', '', k), String(v));
    grid.append(s);
  }
  open.append(top, grid);
  open.addEventListener('click', () => openSavedRun(r.id, row));
  row.append(open);
  if (!board) {
    const st = mk('button', 'hr-star', r.starred ? '★' : '☆');
    st.type = 'button';
    st.setAttribute('aria-pressed', String(!!r.starred));
    st.setAttribute('aria-label', `Keep chart data of run ${r.id} on this PC`);
    st.title = 'Keep this run\'s chart data on this PC. Online backup keeps metrics and trades only.';
    st.addEventListener('click', async () => {
      try {
        const o = await histJson(`/api/runs/${r.id}/star`, { method: 'POST' });
        r.starred = o.starred;
        st.textContent = o.starred ? '★' : '☆';
        st.setAttribute('aria-pressed', String(o.starred));
      } catch (e) { histMsg(row, `Could not change the star: ${e.message}`); }
    });
    row.append(st);
  }
  return row;
}

async function histLoad(more) {
  const sym = symbolSelect.value, host = el('histRuns'), seq = ++histSeq;
  el('histSub').textContent = sym ? `${sym} · runs kept on this PC` : '';
  if (!sym) return;
  if (!more) { histRuns = []; host.replaceChildren(mk('p', 'hr-note', 'Loading…')); }
  try {
    const d = await histJson(`/api/history?symbol=${encodeURIComponent(sym)}&limit=${HIST_PAGE}&offset=${histRuns.length}`);
    if (seq !== histSeq) return;
    histRuns = histRuns.concat(d.runs);
    host.replaceChildren(mk('p', 'hr-note', 'Replay retained runs: click one to see it exactly as it was saved - nothing is re-run. '
      + '★ keeps a run\'s chart data on this PC; online backup keeps metrics and trades only.'));
    if (d.holdout_hidden) host.append(mk('p', 'hr-note', `${d.holdout_hidden} sealed-holdout run(s) are not listed.`));
    if (!histRuns.length) host.append(mk('p', 'hr-note', `No runs yet for ${sym}. Press Run backtest.`));
    for (const r of histRuns) host.append(histCard(r, false));
    if (histRuns.length < d.total) {
      const m = mk('button', 'hr-more', `Show more (${histRuns.length} of ${d.total})`);
      m.type = 'button';
      m.addEventListener('click', () => histLoad(true));
      host.append(m);
    }
  } catch (e) { if (seq === histSeq) host.replaceChildren(mk('p', 'hr-note', `History unavailable: ${e.message}`)); }
}

async function boardLoad(cohort) {
  const host = el('histBoard'), seq = ++histSeq, sym = symbolSelect.value;
  host.replaceChildren(mk('p', 'hr-note', 'Loading…'));
  try {
    let d = await histJson(`/api/leaderboard?timeframe=${HIST_TF}` + (cohort ? `&cohort=${encodeURIComponent(cohort)}` : ''));
    if (!cohort && sym) {   
      const mine = d.cohorts.find((c) => c.symbol === sym);
      if (mine && mine.cohort !== d.cohort) d = await histJson(`/api/leaderboard?timeframe=${HIST_TF}&cohort=${encodeURIComponent(mine.cohort)}`);
    }
    if (seq !== histSeq) return;
    const f = d.filters, bar = mk('div', 'hr-filters');
    bar.append(mk('span', 'hr-chip', `Timeframe ${f.timeframe}m`), mk('span', 'hr-chip', `Min ${f.min_trades} trades`),
      mk('span', 'hr-chip', 'Holdout runs excluded'), mk('span', 'hr-chip', 'Latest run per configuration'));
    const pick = mk('select');
    pick.setAttribute('aria-label', 'Cohort: symbol and window');
    for (const c of d.cohorts) {
      const o = mk('option', '', `${c.symbol} · ${c.window || '—'} (${c.runs} configs)`);
      o.value = c.cohort;
      o.selected = c.cohort === d.cohort;
      pick.append(o);
    }
    pick.addEventListener('change', () => boardLoad(pick.value));
    host.replaceChildren(bar);
    if (d.cohorts.length) host.append(pick);
    host.append(mk('p', 'hr-note', 'Ranked by profit factor. ∞ = no losing trade, listed after every finite PF because a few wins prove little. '
      + 'Repeat runs of one configuration count once (the latest). Click a row to replay that run.'));
    if (!d.rows.length) host.append(mk('p', 'hr-note', 'Nothing qualifies yet: a run needs at least 30 trades and must not be a holdout run.'));
    for (const r of d.rows) host.append(histCard(r, true));
  } catch (e) { if (seq === histSeq) host.replaceChildren(mk('p', 'hr-note', `Leaderboard unavailable: ${e.message}`)); }
}

function histOpen() { if (histTab === 'board') boardLoad(); else histLoad(false); }
function histRefreshSoon() {
  clearTimeout(histTimer);
  histTimer = setTimeout(() => { if (histPanel && !histPanel.classList.contains('hidden')) histOpen(); }, 300);
}
el('histTabs')?.addEventListener('click', (e) => {
  const b = e.target.closest('button[data-hist]');
  if (!b) return;
  histTab = b.dataset.hist;
  for (const x of el('histTabs').querySelectorAll('button')) {
    x.setAttribute('aria-selected', String(x === b));
    x.tabIndex = x === b ? 0 : -1;
  }
  el('histRuns').hidden = histTab !== 'runs';
  el('histBoard').hidden = histTab !== 'board';
  histOpen();
});

function showSavedBanner() {
  const b = el('savedRunBanner'), v = savedRunView;
  if (!b) return;
  if (!v) { b.hidden = true; b.replaceChildren(); return; }
  const back = mk('button', '', 'Back to live');
  back.type = 'button';
  back.id = 'savedRunBack';
  back.addEventListener('click', leaveSavedRun);
  b.replaceChildren(mk('span', '', `Viewing saved run #${v.run.id} from ${hWhen(v.run.created_at)} - its own bars, overlays and numbers; nothing was re-run.`), back);
  b.hidden = false;
}

function dropSavedRun() {
  savedRunView = null;
  showSavedBanner();
  histPanel?.querySelectorAll('.hr-row.sel').forEach((r) => r.classList.remove('sel'));
}

function exitSavedMode(why) {
  if (!savedRunView) return;
  dropSavedRun();
  clearExecutedRun(why, true);
  if (window.PineIndicators) window.PineIndicators.clearStrategyOverlays('');
}

async function leaveSavedRun() {   
  const nav = beginNavigation('live');
  if (savedRunView) await loadAll(nav);   
  else releaseScreen(nav, false);
}

async function openSavedRun(id, row) {
  const nav = beginNavigation('replay');
  let d;
  try { d = await histJson(`/api/runs/${id}/replay`); }
  catch (e) { if (nav.current()) histMsg(row, `Could not open run ${id}: ${e.message}`); releaseScreen(nav, false); return; }
  if (!nav.current()) { releaseScreen(nav, false); return; }   
  if (!d.available) {
    histMsg(row, d.reason + (d.result ? ` (${d.result.trades} trades and the numbers are kept)` : ''));
    releaseScreen(nav, false);
    return;
  }
  const run = d.run;
  savedRunView = { run, bars: d.bars, buy_hold: d.buy_hold,
                   data: { ...d.result, overlays: d.overlays, _customStrategyName: run.strategy || null } };
  clearExecutedRun('a retained run was opened', true);
  if (symbolSelect.value !== run.symbol) {
    setSymbolValue(run.symbol);
    rememberSymbolAddress(run.symbol);
    await trackChartLoad(loadStrategies(run.symbol, nav), run.symbol);
    if (!nav.current()) { releaseScreen(nav, true); return; }   
  }
  const out = await loadAll(nav);   
  if (!nav.current() || !savedRunView || !out) { releaseScreen(nav, true); return; }   
  const data = savedRunView.data;
  let retainedSpec = null;
  const retainedFamily = run.family || data.family;
  if (/^user_[a-z0-9_]+_v[1-9][0-9]*$/.test(retainedFamily || '')) {
    try {
      const response = await fetch(`${BACKTEST_API}/strategy-get?name=${encodeURIComponent(retainedFamily)}`);
      if (response.ok) retainedSpec = (await response.json()).spec || null;
    } catch (_) {}
  }
  if (!nav.current() || !savedRunView) { releaseScreen(nav, true); return; }
  activeBuilderStrategy = retainedSpec ? {family:retainedFamily,spec:retainedSpec,label:retainedSpec.name} : null;
  if (activeBuilderStrategy) {
    data._customStrategyName = retainedSpec.name;
    setChosenFamily(`saved:${retainedFamily}`);
  }
  try {
    resultProvenance = { kind: 'restored', at: run.created_at, saved: run.id };
    const markers = tradeListToMarkers(data.trade_list || []);
    renderTester(data);
    selectLiveBacktestOption();
    setChartMarkers(markers);
    showStrategyOverlays(data, run.symbol);
    executedRun = { params: { symbol: run.symbol }, trades: data.trades, name: run.strategy || undefined,
                    at: run.created_at, restored: true };
    if (window.PinePerformance) window.PinePerformance.set('bh', true);
    if (window.PineObjectTree) window.PineObjectTree.render();
    showSavedBanner();
  } catch (e) {
    nav.rt.finish([...out.lost, 'markers'], `saved run #${id} could not be drawn: ${e.message}`, nav);
    throw e;
  }
  nav.rt.finish(out.lost, out.reason, nav);   
  histPanel?.querySelectorAll('.hr-row').forEach((r) => r.classList.toggle('sel', Number(r.dataset.id) === id));
  if (PHONE_MQ.matches) rightRail?.querySelector('button[data-panel="none"]')?.click();   
}

async function loadAll(nav) {   
  if (!(nav && typeof nav.current === 'function')) nav = beginNavigation('reload');
  const symbol = symbolSelect.value;
  if (!symbol) { releaseScreen(nav, false); return loadAllInner(nav); }
  const own = nav.rt && nav.rt.gen === screenGen && screenState.state === 'loading';
  const rt = own ? nav.rt : beginScreenLoad(symbol), seq0 = barRequestSeq;
  rt.sym = symbol;

  const holder = ['replay', 'run', 'assistant-backtest'].includes(nav.kind);
  if (holder && !own) { nav.rt = rt; if (nav.tk) nav.tk.rt = rt; }
  let depsDone, res, outcome;
  screenDeps = { sym: symbol, promise: new Promise((r) => { depsDone = r; }) };
  try {
    res = await loadAllInner(nav);
  } catch (e) {
    res = { error: e };
    throw e;
  } finally {
    const lost = res && res.error ? ['bars', 'markers', 'stats'] : [
      ...(barsCommitted(symbol, seq0) ? [] : ['bars']),
      ...(res && res.tradesOk === false ? ['markers'] : []), ...(res && res.statsOk === false ? ['stats'] : [])];
    const reason = res && res.error ? `${symbol} failed to load: ${res.error.message}`
      : lost.includes('bars') ? `${symbol}'s bars failed to load from both sources`
        : lost.length ? `${symbol}'s ${lost.map((x) => (x === 'stats' ? 'saved results' : 'trade markers')).join(' and ')} failed to load` : null;
    if (res) screenCommitted = { sym: symbol, lost: lost.filter((x) => x !== 'bars'), reason };
    depsDone(res ? screenCommitted : committedDeps(symbol));
    if (res && (!holder || res.error)) rt.finish(lost, reason, nav);
    outcome = res && { lost, reason };
  }
  return outcome;
}
async function loadAllInner(nav) {
  if (nav.kind !== 'replay') exitSavedMode('the chart was reloaded');
  clearBanner();
  const symbol = symbolSelect.value;
  if (!symbol) return;

  const loadTicket = nav.t;
  setStatus(`${symbol}: loading...`);
  { const p = loadBars(symbol, nav); await trackChartLoad(p, symbol, barRequestSeq); }
  if (!nav.view()) return;

  let restorable = (justLoaded || strategySelect.value === LIVE_OPT
                      || !strategySelect.value)
    ? savedRunForThisChart() : null;

  if (restorable && restorable.params.family) {
    const fam = restorable.params.family;
    const r = await fetch(`${BACKTEST_API}/strategy-get?name=${encodeURIComponent(fam)}`,
      { credentials: 'same-origin' })
      .then(async (x) => ({ ok: x.ok, body: await x.json().catch(() => null) }))
      .catch(() => ({ ok: false }));
    if (!(r.ok && r.body && r.body.spec_sha256 === restorable.params.spec_sha256)) {
      restoreNote = `A saved backtest of ${restorable.data._customStrategyName || fam} was not `
        + 'restored: that strategy ' + (r.ok ? 'has changed since it ran' : 'could not be checked')
        + ', so its numbers may not describe it. Run it again.';
      restorable = null;
    }
  }
  if (!nav.view()) return;
  if (restorable && nav.current()) selectLiveBacktestOption();
  justLoaded = false;
  const strategy = strategySelect.value === LIVE_OPT || PHONE_MQ.matches ? '' : strategySelect.value;
  const tradesOk = await loadTrades(symbol, strategy, loadTicket);
  if (!nav.view()) return;
  const statsOk = await loadStats(symbol, nav);
  if (!nav.view()) return;
  refreshBacktestAvailability(symbol, loadTicket);

  {
    if (restoreRun(restorable, loadTicket)) {
      setStatus(`${statusLine.textContent.split(' · ')[0]} · `
        + `${(window.__markersOnAxis ? window.__markersOnAxis().length : 0)} markers`);
      statusLine.title = 'markers from a saved backtest, restored on load';
    }
  }

  if (ownsPlot(loadTicket)) showRestoreNote();
  renderWatchlist();
  histRefreshSoon();
  return { tradesOk, statsOk };   
}

function showExecutionNote() {
  const note = window.PineExecutionNote ? window.PineExecutionNote() : null;
  const host = document.getElementById('backtestResult');
  if (!host) return;
  host.querySelectorAll('.exec-note').forEach((n) => n.remove());
  if (!note) return;
  const box = document.createElement('div');
  box.className = 'combo-box exec-note';

  const plain = document.createElement('div');
  plain.textContent = executionProxyOnly
    ? 'The engine ran on a slightly rounded copy of these candles, so its numbers can differ from this chart in the last decimal places.'
    : 'This result could not be checked against the candles on this chart. The numbers are the engine’s own.';
  const more = document.createElement('details');
  const sum = document.createElement('summary');
  sum.textContent = 'Technical detail';
  const body = document.createElement('div');
  body.textContent = note;
  more.append(sum, body);
  box.append(plain, more);
  host.appendChild(box);
}

function showRestoreNote() {
  const note = window.PineRestoreNote ? window.PineRestoreNote() : null;
  const host = document.getElementById('backtestResult');
  if (!host) return;
  host.querySelectorAll('.restore-note').forEach((n) => n.remove());
  if (!note) return;
  const box = document.createElement('div');
  box.className = 'combo-box restore-note';
  box.textContent = note;
  host.appendChild(box);
}

const ivSel = el('intervalSelect');
if (ivSel) ivSel.addEventListener('change', () => {

  if (!settingAutoInterval) { autoInterval = null; ownerInterval = null; }
  interval = ivSel.value; applyStyleAndInterval();
});
const stSel = el('styleSelect');
if (stSel) stSel.addEventListener('change', () => {

  const ts = chart && chart.timeScale();
  const was = chartStyle;
  const moved = viewMovedByUser;
  let lr = null;
  try { lr = ts && ts.getVisibleLogicalRange(); } catch (e) { lr = null; }
  chartStyle = stSel.value; applyStyleAndInterval();

  if (!moved || !lr || chartStyle === 'renko' || was === 'renko') return;
  const restore = () => { try { ts.setVisibleLogicalRange(lr); } catch (e) {  } };
  restore();
  viewMovedByUser = true;
  requestAnimationFrame(() => requestAnimationFrame(() => {
    restore();
    reportRangeTruncation(currentWant());
  }));
});

window.__renkoView = () => renkoView.map((b) => ({ ...b }));
window.__markersOnAxis = () => markersForAxis(allMarkers).map((m) => m.time);

window.__markersFull = () => markersForAxis(allMarkers).map(
  (m) => ({ time: m.time, position: m.position, shape: m.shape,
            color: m.color, text: m.text, price: m.price, srcTime: m.__srcTime,
            tradeNo: m.tradeNo, entry: m.entry }));
window.__barsVolume = () => lastBars.reduce((s, b) => s + (b.volume || 0), 0);

const seriesData = (ser) => {
  try { return (ser && typeof ser.data === 'function') ? ser.data() : null; }
  catch (e) { return null; }
};
const medianGap = (rows) => {
  if (!rows || rows.length < 2) return null;
  const gaps = [];
  for (let i = 1; i < rows.length; i += 1) gaps.push(rows[i].time - rows[i - 1].time);
  gaps.sort((a, b) => a - b);

  return gaps[Math.floor(gaps.length / 2)];
};
window.__drawnView = () => {
  const main = seriesData(candleSeries);
  const cmp = seriesData(compareSeries);
  return {

    bars: main ? main.length : null,
    spacingSec: medianGap(main),
    seriesType: (candleSeries && typeof candleSeries.seriesType === 'function')
      ? candleSeries.seriesType() : null,
    firstTime: main && main.length ? main[0].time : null,
    lastTime: main && main.length ? main[main.length - 1].time : null,
    comparePoints: cmp ? cmp.length : 0,
    compareOnChart: !!(cmp && cmp.length),

    handedBars: lastBars.length,
    handedSpacingSec: medianGap(lastBars),
    handedKind: candleSeries ? candleSeries.__kind : null,

    compareSym,
    compareSeriesExists: !!compareSeries,
  };
};

window.__replayView = () => {
  const lastT = (ser) => { const d = seriesData(ser); return d && d.length ? d[d.length - 1].time : null; };
  const mk = markersForAxis(allMarkers);
  let vis = null;
  try { vis = chart.timeScale().getVisibleRange(); } catch (e) {  }
  return { cutoff: replayCut(), candle: lastT(candleSeries), volume: lastT(volumeSeries),
           compare: lastT(compareSeries),
           marker: mk.length ? Math.max(...mk.map((m) => m.time)) : null,
           visFrom: vis ? vis.from : null, visTo: vis ? vis.to : null };
};

window.__drawnRows = (n) => {
  const d = seriesData(candleSeries) || [];
  return d.slice(0, n || 5).map((b) => ({ ...b }));
};
window.__renkoPending = () => renkoPending;
window.__renkoDropped = () => renkoDropped;
window.__markersOffChart = () => markersOffChart;

window.__drawnBarTimes = () => lastBars.map((b) => b.time);

window.__priceLabel = (p) => candleSeries.priceFormatter().format(p);
window.__rawSpan = () => (rawBars.length ? [rawBars[0].time, rawBars[rawBars.length - 1].time] : null);

const brickIn = el('brickSize');
if (brickIn) brickIn.addEventListener('change', () => { if (chartStyle === 'renko') applyStyleAndInterval(); });

symbolSelect.addEventListener('change', async () => {
  setSymbolValue(symbolSelect.value);
  rememberSymbolAddress(symbolSelect.value);
  const nav = beginNavigation('symbol');   

  if (window.PineIndicators && window.PineIndicators.dropPanes) window.PineIndicators.dropPanes();

  clearExecutedRun('the symbol changed', true);
  const sym = symbolSelect.value;
  await trackChartLoad(loadStrategies(sym, nav), sym);
  if (!nav.view()) { releaseScreen(nav, true); return; }   
  await loadAll(nav);
});
strategySelect.addEventListener('change', async () => {

  const nav = beginNavigation('log');
  const wantLive = strategySelect.value === LIVE_OPT;
  if (!wantLive) clearExecutedRun('a stored strategy was selected', true);
  await loadAll(nav);

  if (wantLive && strategySelect.value === LIVE_OPT && !fullBacktest && !runInFlight) showLiveClearedNotice();
});
el('reloadBtn').addEventListener('click', loadAll);
btRunBtn.addEventListener('click', runBacktest);

setChosenFamily('current');

(async function start() {
  initCharts();
  setStatus('loading symbol list...');

  fetch('/api/symbolinfo')
    .then((r) => {
      if (!r.ok) throw new Error(`symbolinfo ${r.status}`);
      return r.json();
    })
    .then((d) => {
      const map = d && d.info;
      if (!map || typeof map !== 'object' || Array.isArray(map)) {
        symbolInfoState = 'unavailable';
        renderVerdict(symbolSelect.value);
        return;
      }

      const clean = {};
      for (const [k, v] of Object.entries(map)) {
        if (typeof k !== 'string' || !v || typeof v !== 'object') continue;
        clean[k] = {
          exchange: typeof v.exchange === 'string' ? v.exchange : null,
          status: typeof v.status === 'string' ? v.status : null,
          note: typeof v.note === 'string' ? v.note : null,
          pf: typeof v.pf === 'number' ? v.pf : null,
          trades: typeof v.trades === 'number' ? v.trades : null,
          exit_mode: typeof v.exit_mode === 'string' ? v.exit_mode : null,
          direction: typeof v.direction === 'string' ? v.direction : null,
          updated: typeof v.updated === 'string' ? v.updated : null,
          conflict: v.conflict === true,
        };
      }
      symbolInfo = clean;
      symbolInfoState = 'ready';
      exchangeOf = {};
      for (const [k, v] of Object.entries(clean)) {
        if (v.exchange) exchangeOf[k] = v.exchange;
      }
      renderVerdict(symbolSelect.value);
      if (symbolSelect.value && lastBars.length) {
        renderLegend(symbolSelect.value, lastBars[lastBars.length - 1]);
      }
    })
    .catch(() => {
      symbolInfoState = 'unavailable';
      renderVerdict(symbolSelect.value);
    });
  const nav = beginNavigation('start');   
  await trackChartLoad((async () => {
    await loadSymbols(nav);
    await loadBacktestSymbols();
    if (symbolSelect.value) await loadStrategies(symbolSelect.value, nav);
  })());
  if (nav.view() && symbolSelect.value) await loadAll(nav);
  else releaseScreen(nav, false);
})();

function resizeAllCharts() {
  try {

    const ts = chart.timeScale();
    const before = ts.getVisibleLogicalRange();
    const n = shownBars.length;
    const pinned = before && n && before.to >= n - 1.5;
    chart.resize(chartContainer.clientWidth, chartContainer.clientHeight);

    const repin = () => {
      const after = ts.getVisibleLogicalRange();
      if (!after || after.to >= n - 1.5) return;
      const right = Math.max(before.to, n - 1);     
      ts.setVisibleLogicalRange({ from: right - (after.to - after.from), to: right });
    };
    if (pinned) { repin(); requestAnimationFrame(repin); }
    if (typeof equityChart !== 'undefined' && equityChart) {
      equityChart.resize(equityContainer.clientWidth, equityContainer.clientHeight);
    }
  } catch {  }
}

function makeDrag(handleId, cssVar, storeKey, opts) {
  const h = document.getElementById(handleId);
  if (!h) return;
  const saved = (() => { try { return localStorage.getItem(storeKey); } catch { return null; } })();
  if (saved) document.documentElement.style.setProperty(cssVar, saved + 'px');

  let dragPointerId = null;

  h.style.touchAction = 'none';

  h.addEventListener('pointerdown', (e) => {

    if (dragPointerId !== null) return;
    if (e.button !== undefined && e.button !== 0 && e.pointerType === 'mouse') return;
    dragPointerId = e.pointerId;
    e.preventDefault();

    try { h.setPointerCapture(e.pointerId); } catch {  }
    h.classList.add('active');
    document.body.classList.add('dragging');
    document.body.style.cursor = opts.cursor;
    const start = opts.axis === 'y' ? e.clientY : e.clientX;
    const cur = parseInt(getComputedStyle(document.documentElement)
      .getPropertyValue(cssVar) || opts.def, 10) || opts.def;

    const move = (ev) => {
      if (ev.pointerId !== dragPointerId) return;
      const now = opts.axis === 'y' ? ev.clientY : ev.clientX;

      let v = cur + (start - now);
      v = Math.max(opts.min, Math.min(opts.max(), v));
      document.documentElement.style.setProperty(cssVar, v + 'px');
      resizeAllCharts();
    };

    const up = (ev) => {
      if (ev && ev.pointerId !== dragPointerId) return;
      h.removeEventListener('pointermove', move);
      h.removeEventListener('pointerup', up);
      h.removeEventListener('pointercancel', up);
      try { h.releasePointerCapture(dragPointerId); } catch {  }
      dragPointerId = null;
      h.classList.remove('active');
      document.body.classList.remove('dragging');
      document.body.style.cursor = '';
      const final = parseInt(getComputedStyle(document.documentElement)
        .getPropertyValue(cssVar), 10);

      if (Number.isFinite(final)) {
        try { localStorage.setItem(storeKey, String(final)); } catch {  }
      }
      resizeAllCharts();
    };
    h.addEventListener('pointermove', move);
    h.addEventListener('pointerup', up);
    h.addEventListener('pointercancel', up);
  });

  h.addEventListener('dblclick', () => {
    document.documentElement.style.setProperty(cssVar, opts.def + 'px');
    try { localStorage.setItem(storeKey, String(opts.def)); } catch {}
    resizeAllCharts();
  });
}

makeDrag('dragH', '--tester-h', 'pinelab.testerH',
  { axis: 'y', cursor: 'ns-resize', def: 320, min: 80,
    max: () => Math.max(120, window.innerHeight - 220) });
makeDrag('dragV', '--side-w', 'pinelab.sideW',
  { axis: 'x', cursor: 'ew-resize', def: 280, min: 180,
    max: () => Math.max(200, window.innerWidth - 400) });

window.addEventListener('resize', resizeAllCharts);   

function viewportTier() {

  if (PHONE_MQ.matches) return 'phone';
  return window.innerWidth >= 900 ? 'desktop' : 'tablet';
}
let lastTier = viewportTier();
let settleTimer = null;
let settledWidth = null;   
const moreBtn = rightRail && rightRail.querySelector('button[data-panel="data"]');
const moreTitleDesktop = moreBtn ? moreBtn.title : '';
function onViewportSettled() {
  resizeAllCharts();
  const tier = viewportTier();
  if (moreBtn) moreBtn.title = tier === 'phone'
    ? 'More: strategy, indicators, layouts, drawing tools' : moreTitleDesktop;

  if (moreBtn) moreBtn.setAttribute('aria-label', tier === 'phone' ? 'More' : 'Data window');
  const chartBtn = rightRail && rightRail.querySelector('button[data-panel="none"]');
  if (chartBtn) chartBtn.setAttribute('aria-label', tier === 'phone' ? 'Chart' : 'Hide panel');

  const lit = rangeBar && rangeBar.querySelector('button.active');
  const turned = settledWidth !== null && window.innerWidth !== settledWidth;
  settledWidth = window.innerWidth;
  if (lastBars.length && lit && !framing && !viewMovedByUser && turned && PHONE_MQ.matches) {
    applyRange(currentWant());
  } else if (lastBars.length && document.getElementById('rangeTruth')) {
    requestAnimationFrame(() => requestAnimationFrame(() => {
      const lit2 = rangeBar && rangeBar.querySelector('button.active');
      reportRangeTruncation(lit2 ? lit2.dataset.days : 'recent');
    }));
  }
  if (tier === lastTier) return;
  lastTier = tier;
  if (tier !== 'phone') { setMobileSheet(false); document.body.classList.remove('mdraw'); }
  applyPhoneChartOptions();

  setRangeWant(null);
  restoreOwnerInterval();
  if (symbolSelect.value && lastBars.length) {
    if (savedRunView) openSavedRun(savedRunView.run.id);
    else loadAll();
  }
}
const settle = () => { clearTimeout(settleTimer); settleTimer = setTimeout(onViewportSettled, 250); };
window.addEventListener('resize', settle);
window.addEventListener('orientationchange', settle);
onViewportSettled();   

if (typeof ResizeObserver !== 'undefined') {
  let raf = 0;
  new ResizeObserver(() => {
    if (raf) return;
    raf = requestAnimationFrame(() => { raf = 0; resizeAllCharts(); publishAxisInset(); });
  }).observe(chartContainer);
}
