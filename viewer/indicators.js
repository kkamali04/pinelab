

(function () {
  let chart = null, candleSeries = null, allBars = [];

  let committed = { symbol: null, source: null, requestId: 0 };

  const paneRefusals = new Map();

  const _dv = new DataView(new ArrayBuffer(8));
  function barsDigest(bars) {
    let h1 = 0x811c9dc5 >>> 0, h2 = 0x01000193 >>> 0;
    const mix = (byte) => {
      h1 = Math.imul(h1 ^ byte, 0x01000193) >>> 0;
      h2 = Math.imul(h2 ^ byte, 0x01000193) >>> 0;
    };
    for (const b of bars) {
      _dv.setBigInt64(0, BigInt(Math.trunc(b.time)), true);
      for (let i = 0; i < 8; i++) mix(_dv.getUint8(i));
      _dv.setFloat64(0, b.close, true);
      for (let i = 0; i < 8; i++) mix(_dv.getUint8(i));
    }
    return (h1 >>> 0).toString(16).padStart(8, '0')
         + (h2 >>> 0).toString(16).padStart(8, '0');
  }

  const overlays = new Map();          

  const RSI_LENGTH = 14;

  const MACD_FAST = 12, MACD_SLOW = 26, MACD_SIGNAL = 9;

  function sma(bars, len) {
    const out = []; let sum = 0;
    for (let i = 0; i < bars.length; i++) {
      sum += bars[i].close;
      if (i >= len) sum -= bars[i - len].close;
      if (i >= len - 1) out.push({ time: bars[i].time, value: sum / len });
    }
    return out;
  }

  function ema(bars, len) {
    const out = [];
    if (bars.length < len) return out;
    const k = 2 / (len + 1);
    let seed = 0;
    for (let i = 0; i < len; i++) seed += bars[i].close;
    let prev = seed / len;                       
    out.push({ time: bars[len - 1].time, value: prev });
    for (let i = len; i < bars.length; i++) {
      prev = prev + k * (bars[i].close - prev);  
      out.push({ time: bars[i].time, value: prev });
    }
    return out;
  }

  const DEFS = [
    { key: 'sma20',  label: 'SMA 20',  fn: sma, len: 20,  color: '#f5c542' },
    { key: 'sma50',  label: 'SMA 50',  fn: sma, len: 50,  color: '#2962ff' },
    { key: 'ema200', label: 'EMA 200', fn: ema, len: 200, color: '#e040fb' },
  ];

  function toggle(key) {
    const def = DEFS.find((d) => d.key === key);
    if (!def) return;
    if (overlays.has(key)) {
      chart.removeSeries(overlays.get(key).series);
      overlays.delete(key);
    } else {
      const s = chart.addSeries(LightweightCharts.LineSeries, {
        color: def.color, lineWidth: 1.5,
        lastValueVisible: false, priceLineVisible: false,
      });
      
      s.setData(def.fn(replayOn ? allBars.slice(0, idx) : allBars, def.len));
      overlays.set(key, { series: s, def });
    }
    document.querySelectorAll('#indBar button[data-ind]').forEach((b) =>
      b.classList.toggle('active', overlays.has(b.dataset.ind)));
    renderIndLegend();
  }

  function setNote(n, plain, detail) {
    n.textContent = '';
    const a = document.createElement('span');
    a.className = 'note-plain'; a.textContent = plain;
    const b = document.createElement('span');
    b.className = 'note-detail'; b.textContent = detail;
    n.append(a, b);
  }

  function renderIndLegend() {
    const host = document.getElementById('indLegend');
    if (!host) return;
    host.innerHTML = '';

    const g = document.createElement('span');
    g.className = 'ind-group';
    for (const { def } of overlays.values()) {
      const s = document.createElement('span');
      s.className = 'ind-chip';
      s.style.color = def.color;
      s.textContent = def.label;
      g.appendChild(s);
    }
    if (overlays.size) host.appendChild(g);

    if (!overlays.size) return;

    const n = document.createElement('span');
    n.className = 'ind-chip pane-note ma-note';
    setNote(n, 'Browser moving averages', 'Calculated from the displayed close series');
    n.title = 'SMA uses a rolling mean. EMA uses a simple-mean seed and a recursive update.';
    g.appendChild(n);
  }

  function recompute() {
    for (const { series, def } of overlays.values()) series.setData(def.fn(allBars, def.len));

    renderIndLegend();
  }

  let replayOn = false, idx = 0, timer = null, speed = 1;

  function replayCutoff() {
    return replayOn && allBars[idx - 1] ? allBars[idx - 1].time : null;
  }
  function publishReplay() {
    const cutoff = replayCutoff();
    for (const p of panes.values()) {
      p.series.forEach((s, i) => {
        const rows = p.rows[i] || [];
        s.setData(cutoff == null ? rows : rows.filter((d) => d.time <= cutoff));
      });
    }
    stratReplayCut();
    window.dispatchEvent(new CustomEvent('pine:replay',
      { detail: { cutoff, idx, n: allBars.length } }));
  }

  function replayRender() {
    const done = allBars.slice(0, idx);
    for (const { series, def } of overlays.values()) series.setData(def.fn(done, def.len));
    publishReplay();

    try {
      const ts = chart.timeScale();
      const r = ts.getVisibleLogicalRange();
      if (r) {
        const w = Math.max(20, r.to - r.from);
        if (idx - 1 > r.to - 1 || idx - 1 < r.from) {
          ts.setVisibleLogicalRange({ from: idx - 1 - w * 0.8, to: idx - 1 + w * 0.2 });
        }
      }
    } catch (e) {  }
  }

  function step(n) {
    idx = Math.max(1, Math.min(allBars.length, idx + n));
    replayRender();
    if (idx >= allBars.length) pause();
  }
  function play() {
    if (timer) return;
    replayOn = true;
    timer = setInterval(() => step(1), Math.max(16, 400 / speed));
    document.getElementById('replayPlay').textContent = '⏸';
  }
  function pause() {
    clearInterval(timer); timer = null;
    const b = document.getElementById('replayPlay');
    if (b) b.textContent = '▶';
  }
  function enter() {
    if (!allBars.length) return;
    replayOn = true;
    idx = Math.max(1, Math.floor(allBars.length * 0.7));   
    document.getElementById('replayBar').style.display = 'flex';
    replayRender();
  }
  function exit() {
    pause(); replayOn = false;
    document.getElementById('replayBar').style.display = 'none';
    recompute();
    publishReplay();      
  }

  const panes = new Map();   

  const pendingPanes = new Map();   
  let paneSeq = 0;

  async function togglePane(kind) {

    if (panes.has(kind) || paneRefusals.has(kind) || pendingPanes.has(kind)) {
      removePane(kind);
      markPaneButtons();
      return;
    }
    const token = ++paneSeq;
    pendingPanes.set(kind, token);
    const superseded = () => pendingPanes.get(kind) !== token;
    const sym = committed.symbol || document.getElementById('symbolSelect').value;
    let data;
    try {

      const q = kind === 'rsi'
        ? `&length=${RSI_LENGTH}`
        : `&fast=${MACD_FAST}&slow=${MACD_SLOW}&signal=${MACD_SIGNAL}`;
      const r = await fetch(`/api/indicator?symbol=${encodeURIComponent(sym)}&kind=${kind}${q}`, {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          symbol: sym, kind, source: committed.source,
          length: RSI_LENGTH, fast: MACD_FAST, slow: MACD_SLOW, signal: MACD_SIGNAL,
          bars: allBars.map((b) => [b.time, b.close]),
        }),
      });
      data = await r.json();
      if (superseded()) return;
      if (data.error) throw new Error(data.error);

      if (kind === 'rsi' && Number(data.length) !== RSI_LENGTH) {
        console.warn(`asked for RSI ${RSI_LENGTH}, served ${data.length}`);
      }
    } catch (e) {
      if (superseded()) return;
      pendingPanes.delete(kind);
      console.warn('indicator fetch failed:', e.message);
      paneRefusals.set(kind, `${kind.toUpperCase()} not drawn: the data could `
                            + `not be loaded: ${e.message}`);
      markPaneButtons();
      return;
    }

    pendingPanes.delete(kind);
    if (panes.has(kind)) removePane(kind);   
    const chartDigest = barsDigest(allBars);
    const paneDigest = data.bars_digest;
    let why = null;
    if (!data.bar_source || !committed.source) {
      why = `${kind.toUpperCase()} not drawn: the data did not say which file it `
          + `came from, so it cannot be shown to describe this chart.`;
    } else if (!paneDigest || !chartDigest) {
      why = `${kind.toUpperCase()} not drawn: no dataset digest, so identity with `
          + `the candles is unverified.`;
    } else if (data.bar_source !== committed.source) {
      why = `${kind.toUpperCase()} not drawn: it was computed from `
          + `"${data.bar_source}" but the candles came from "${committed.source}" `
          + `- different files, so the pane would not describe this chart.`;
    } else if (paneDigest !== chartDigest) {
      why = `${kind.toUpperCase()} not drawn: same file, DIFFERENT DATA - the `
          + `pane's bars digest to ${paneDigest} and the chart's to `
          + `${chartDigest}, so the two were not computed from the same bars.`;
    }
    if (why) {
      paneRefusals.set(kind, why);
      markPaneButtons();
      return;
    }
    paneRefusals.delete(kind);
    const pane = chart.addPane();
    const paneIndex = chart.panes().length - 1;   
    const made = [];
    const rows = [];   
    if (kind === 'rsi') {
      const line = chart.addSeries(LightweightCharts.LineSeries,
        { color: '#c792ea', lineWidth: 1.5, priceLineVisible: false,

          title: 'RSI' }, paneIndex);
      rows.push(data.series);

      for (const lv of [70, 50, 30]) {
        line.createPriceLine({
          price: lv, color: lv === 50 ? 'rgba(219,219,219,0.45)' : 'rgba(120,123,134,0.35)',
          lineWidth: 1, lineStyle: 2, axisLabelVisible: true,
          title: lv === 50 ? 'midline' : String(lv),
        });
      }
      made.push(line);
    } else {
      const hist = chart.addSeries(LightweightCharts.HistogramSeries,
        { priceLineVisible: false, lastValueVisible: false }, paneIndex);
      rows.push(data.series.filter((d) => d.hist != null).map((d) => ({
        time: d.time, value: d.hist,
        color: d.hist >= 0 ? 'rgba(8,153,129,0.6)' : 'rgba(242,54,69,0.6)',
      })));
      const m = chart.addSeries(LightweightCharts.LineSeries,
        { color: '#2962ff', lineWidth: 1.5, priceLineVisible: false }, paneIndex);

      rows.push(data.series.filter((d) => d.macd != null)
        .map((d) => ({ time: d.time, value: d.macd })));
      const sg = chart.addSeries(LightweightCharts.LineSeries,
        { color: '#f5c542', lineWidth: 1.5, priceLineVisible: false }, paneIndex);
      rows.push(data.series.filter((d) => d.signal != null)
        .map((d) => ({ time: d.time, value: d.signal })));
      made.push(hist, m, sg);
    }
    const cut = replayCutoff();
    made.forEach((s, i) => s.setData(cut == null ? rows[i] : rows[i].filter((d) => d.time <= cut)));
    try { pane.setHeight(120); } catch (e) {}

    panes.set(kind, { pane, series: made, rows, method: data.method, symbol: sym,
                      length: Number(data.length),

                      barSource: data.bar_source || null,
                      barCount: Number(data.bars) || null,
                      barsDigest: data.bars_digest || null,

                      config: [data.fast, data.slow, data.signal].join('/') });
    markPaneButtons();
  }

  function removePane(kind) {
    paneRefusals.delete(kind);          
    pendingPanes.delete(kind);          
    const p = panes.get(kind);
    if (!p) return;
    for (const s of p.series) { try { chart.removeSeries(s); } catch (e) {} }
    try {
      const idx = chart.panes().indexOf(p.pane);
      if (idx > 0) chart.removePane(idx);
    } catch (e) {}
    panes.delete(kind);
  }

  function markPaneButtons() {
    document.querySelectorAll('#indBar button[data-pane]').forEach((b) =>
      b.classList.toggle('active', panes.has(b.dataset.pane) || pendingPanes.has(b.dataset.pane)));
    const host = document.getElementById('indLegend');
    if (!host) return;
    host.querySelectorAll('.pane-group, .pane-chip').forEach((n) => n.remove());

    for (const [, reason] of paneRefusals) {
      const r = document.createElement('span');
      r.className = 'ind-chip pane-chip pane-note pane-note-unknown';
      setNote(r, `${reason.split(' ')[0]} could not be drawn`, reason);
      r.title = 'Indicator inputs must match the displayed timestamp and close series. Mismatched inputs are refused.';
      host.appendChild(r);
    }
    for (const [kind, p] of panes) {
      const c = document.createElement('span');
      c.className = 'ind-chip pane-chip';
      c.style.color = kind === 'rsi' ? '#c792ea' : '#2962ff';
      c.textContent = kind.toUpperCase();
      c.title = p.method || '';
      const g = document.createElement('span');
      g.className = 'ind-group pane-group';
      g.appendChild(c);
      host.appendChild(g);

      {

        c.textContent = kind === 'rsi' ? `RSI ${p.length}` : `MACD ${p.config}`;
        const n = document.createElement('span');

        n.className = 'ind-chip pane-chip pane-note';

        n.classList.add('pane-note-ok');
        setNote(n, 'Engine indicator', 'Computed from the same timestamp and close inputs as this chart');
        n.title = 'The input digest is checked before drawing. This identifies the data used; it does not establish parity with another platform.';
        g.appendChild(n);
      }
    }
  }

  function dropPanes() {
    for (const kind of [...panes.keys(), ...pendingPanes.keys()]) removePane(kind);

    paneRefusals.clear();
    markPaneButtons();
  }

  const strat = { payload: null, symbol: null, on: true, series: [], panes: [],
                  lines: [], cards: [], unsub: [], pinned: null };
  const STRAT_COLORS = ['#f5c542', '#2962ff', '#e040fb', '#26a69a', '#ff7043', '#8bc34a', '#00bcd4'];

  function fitPanes(release) {
    const host = document.getElementById('chartContainer');
    if (!chart || !host) return;
    const ps = chart.panes(), n = ps.length - 1;
    if (n < 1) { host.style.minHeight = ''; return; }
    if (release) host.style.minHeight = '';   
    const PRICE_MIN = 220, SUB_MIN = 110, SUB_WANT = 150;
    const H = host.clientHeight;
    const need = PRICE_MIN + SUB_MIN * n;
    if (H < need) host.style.minHeight = need + 'px';
    const total = Math.max(H, need);
    const sub = Math.max(SUB_MIN, Math.min(SUB_WANT, Math.floor((total - PRICE_MIN) / n)));
    try { chart.resize(host.clientWidth, total); } catch (e) {}

    try { ps[0].setStretchFactor(total - sub * n); } catch (e) {}
    for (let i = 1; i < ps.length; i++) { try { ps[i].setStretchFactor(sub); } catch (e) {} }
  }

  if (window.ResizeObserver && !window.__stratRO) {
    let raf = 0;
    window.__stratRO = new ResizeObserver(() => {
      if (!strat.panes.length && !panes.size) return;
      cancelAnimationFrame(raf);
      raf = requestAnimationFrame(() => fitPanes(false));
    });
    const h = document.getElementById('chartContainer');
    if (h) window.__stratRO.observe(h);
  }

  function stratErase() {
    for (const u of strat.unsub) { try { u(); } catch (e) {} }
    for (const { s, line } of strat.lines) { try { s.removePriceLine(line); } catch (e) {} }
    for (const { s } of strat.series) { try { chart.removeSeries(s); } catch (e) {} }
    for (const p of strat.panes) {
      try { const i = chart.panes().indexOf(p); if (i > 0) chart.removePane(i); } catch (e) {}
    }
    strat.series = []; strat.panes = []; strat.lines = []; strat.unsub = []; strat.cards = [];
    stratHideCard();
    fitPanes(true);
  }

  function stratSyncUi() {
    
    window.dispatchEvent(new CustomEvent('pine:strategy-overlays'));
    const btn = document.getElementById('stratOvBtn');
    if (btn) { btn.hidden = !strat.payload; btn.classList.toggle('active', strat.on); }
  }

  function fmtT(sec) {
    if (sec == null) return '-';
    return new Date(sec * 1000).toLocaleString('en-US', { timeZone: 'America/New_York',
      month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit', hour12: false });
  }
  const px = (v) => (v == null ? '-' : Number(v).toFixed(2));

  function stratCardEl() {
    let el = document.getElementById('stratCard');
    if (!el) {
      el = document.createElement('div');
      el.id = 'stratCard';
      el.hidden = true;
      (document.getElementById('chartContainer') || document.body).appendChild(el);
    }
    return el;
  }
  function stratHideCard() {
    strat.pinned = null; strat.shown = null;
    const el = document.getElementById('stratCard');
    if (el) el.hidden = true;
  }

  function stratView(c) {
    const cut = replayCutoff();
    if (cut == null || (c.entry_t <= cut && (c.exit_t == null || c.exit_t <= cut))) return c;
    
    const pending = c.entry_t > cut;
    return { ...c, open: true, pending, exit_t: null, exit_price: null, exit_signal: null,
             pnl: null, pnl_pct: null, r: null, r_note: 'open',
             ...(pending ? { entry_t: null, entry_price: null } : {}) };
  }
  function stratShowCard(c0, pinned) {
    const c = stratView(c0);
    strat.shown = c0;
    const el = stratCardEl();
    el.textContent = '';
    const row = (txt, cls) => {
      const d = document.createElement('div');
      if (cls) d.className = cls;
      d.textContent = txt;
      el.appendChild(d);
    };
    row(`Trade #${c.n} ${c.side}${c.pending ? ' (pending)' : c.open ? ' (still open)' : ''}`, 'sc-h');
    row(`Signal: ${c.signal || '-'}`);
    if (c.pending) {
      row(`Order pending (${c.side}, decided ${fmtT(c.d_t)})`);
    } else {
      row(`Entry ${fmtT(c.entry_t)} @ ${px(c.entry_price)}`);
      row(c.open && c.exit_t == null ? 'Exit - (not yet)'
          : `Exit ${fmtT(c.exit_t)} @ ${px(c.exit_price)}${c.open ? '' : ` (${c.exit_signal || '-'})`}`);
      row(c.pnl == null ? 'P&L -' : `P&L ${c.pnl < 0 ? '-' : ''}$${Math.abs(c.pnl).toFixed(2)}`
          + (c.pnl_pct == null ? '' : ` (${c.pnl_pct}%)`), c.pnl < 0 ? 'sc-neg' : 'sc-pos');
    }
    row(`Initial stop ${px(c.stop)} - target ${px(c.target)}`);
    if (!c.pending) row(c.r == null ? `R —${c.r_note ? ' (' + c.r_note + ')' : ''}` : `R ${c.r.toFixed(2)}`);
    if (pinned) {
      const x = document.createElement('button');
      x.type = 'button'; x.className = 'sc-x'; x.textContent = 'Close';
      x.addEventListener('click', (e) => { e.stopPropagation(); stratHideCard(); });
      el.appendChild(x);
    }
    el.classList.toggle('pinned', !!pinned);
    el.hidden = false;
  }

  function stratCardAt(x) {
    if (x == null || !strat.cards.length) return null;
    const ts = chart.timeScale();
    const a = ts.coordinateToTime(x - 14), b = ts.coordinateToTime(x + 14);
    if (a == null || b == null) return null;
    const mid = (a + b) / 2;
    let best = null, bd = Infinity;
    const cut = replayCutoff();
    for (const c of strat.cards) {
      if (cut != null && c.d_t != null && c.d_t > cut) continue;   
      for (const tt of [c.d_t, c.entry_t, c.exit_t]) {
        if (cut != null && tt != null && tt > cut) continue;
        if (tt != null && tt >= a && tt <= b && Math.abs(tt - mid) < bd) { bd = Math.abs(tt - mid); best = c; }
      }
    }
    return best;
  }

  function stratSegments(mine, d, t, key) {
    const rows = [];
    const push = (bi, v) => {
      if (t[bi] != null && (!rows.length || t[bi] > rows[rows.length - 1].time)) {
        rows.push(v === undefined ? { time: t[bi] } : { time: t[bi], value: v });
      }
    };
    let j = 0;
    for (let k = 0; k < mine.length; k++) {
      const c = mine[k];
      while (j < d.idx.length && d.idx[j] <= c.entry_bar) j++;
      if (c[key] == null) continue;
      push(c.decision_bar, c[key]);
      let last = c[key];
      while (j < d.idx.length && d.idx[j] <= c.exit_bar) { last = d.val[j]; push(d.idx[j], last); j++; }
      push(c.exit_bar, last);
      const nxt = mine[k + 1];
      
      if (!nxt || t[c.exit_bar + 1] < t[nxt.decision_bar]) push(c.exit_bar + 1);
    }
    return rows;
  }

  function stratDraw() {
    const P = strat.payload;
    if (!P || !strat.on || !chart) return;
    const t = P.t, M = P.manifest;
    const cut = replayCutoff();
    const add = (rows, opts, paneIdx) => {
      const s = chart.addSeries(LightweightCharts.LineSeries,
        { lastValueVisible: false, priceLineVisible: false, crosshairMarkerVisible: false, ...opts }, paneIdx);
      s.setData(cut == null ? rows : rows.filter((d) => d.time <= cut));
      strat.series.push({ s, rows });
      return s;
    };
    const paneIdx = new Map([['price', 0]]);
    for (const pn of M.panes) {
      const p = chart.addPane();
      strat.panes.push(p);
      paneIdx.set(pn.id, chart.panes().length - 1);
      
    }
    fitPanes();
    const firstIn = new Map();   
    let ci = 0;
    for (const sd of M.series) {
      const d = P.series[sd.id];
      if (!d || sd.kind === 'sig' || sd.kind === 'stop' || sd.kind === 'tgt') continue;
      if (sd.kind === 'lvl' && d.const != null) continue;   
      const rows = [];
      (d.v || []).forEach((v, i) => { if (v != null) rows.push({ time: t[i], value: v }); });
      const s = add(rows, { color: STRAT_COLORS[ci++ % STRAT_COLORS.length], lineWidth: 1.5,
                            title: sd.label,
                            ...(sd.kind === 'lvl' ? { lineStyle: 2, lineWidth: 1 } : {}) }, paneIdx.get(sd.pane) || 0);
      if (!firstIn.has(sd.pane)) firstIn.set(sd.pane, s);
    }
    for (const sd of M.series) {
      const d = P.series[sd.id];
      if (!d || sd.kind !== 'lvl' || d.const == null) continue;
      const host = sd.pane === 'price' ? candleSeries : firstIn.get(sd.pane);
      if (!host) continue;
      const line = host.createPriceLine({ price: d.const, color: 'rgba(219,219,219,0.45)',
        lineWidth: 1, lineStyle: 2, axisLabelVisible: true, title: String(d.const) });
      strat.lines.push({ s: host, line });
    }

    const cards = P.cards || [];
    for (const ent of M.entries) {
      for (const [key, color] of [['stop', '#f23645'], ['target', '#089981']]) {
        const d = ent[key] && P.series[ent[key]];
        if (!d) continue;
        const mine = cards.filter((c) => c.entry_id === ent.id).sort((a, b) => a.entry_bar - b.entry_bar);
        const rows = stratSegments(mine, d, t, key);
        add(rows, { color, lineWidth: 1, lineStyle: 2, lineType: LightweightCharts.LineType.WithSteps,
                    title: `${ent.side} ${key}` }, 0);
      }
    }
    
    const close = new Map(allBars.map((b) => [b.time, b.close]));
    const dots = new Map();
    for (const c of cards) {
      c.d_t = t[c.decision_bar];
      for (const bi of [c.decision_ok ? c.decision_bar : null, c.exit_decision_bar]) {
        if (bi != null && close.has(t[bi])) dots.set(t[bi], close.get(t[bi]));
      }
    }
    strat.cards = cards;
    if (dots.size) {
      add([...dots].sort((a, b) => a[0] - b[0]).map(([time, value]) => ({ time, value })),
          { color: '#ffd54f', lineVisible: false, pointMarkersVisible: true, pointMarkersRadius: 3,
            title: 'decision' }, 0);
    }
    
    const onMove = (p) => {
      if (strat.pinned) return;
      const c = p && p.point ? stratCardAt(p.point.x) : null;
      if (c) stratShowCard(c, false); else stratHideCard();
    };
    const onClick = (p) => {
      const c = p && p.point ? stratCardAt(p.point.x) : null;
      if (c) { stratShowCard(c, true); strat.pinned = c; } else stratHideCard();
    };
    chart.subscribeCrosshairMove(onMove);
    chart.subscribeClick(onClick);
    strat.unsub.push(() => chart.unsubscribeCrosshairMove(onMove), () => chart.unsubscribeClick(onClick));
  }

  function stratSetNote(msg) {
    const note = document.getElementById('stratOvNote');
    if (note) { note.textContent = msg || ''; note.hidden = !msg; }
  }
  function stratReplayCut() {
    const cut = replayCutoff();
    if (strat.shown) {   
      const el = document.getElementById('stratCard');
      if (cut != null && strat.shown.d_t > cut) { if (el) el.hidden = true; }   
      else stratShowCard(strat.shown, !!strat.pinned);
    }
    for (const { s, rows } of strat.series) s.setData(cut == null ? rows : rows.filter((d) => d.time <= cut));
  }

  window.PineIndicators = {
    init(chartObj, seriesObj) {

      const swapped = chart && chart !== chartObj;
      if (swapped) overlays.clear();
      if (!swapped && strat.payload) stratErase();
      if (swapped) { strat.series = []; strat.panes = []; strat.lines = []; strat.unsub = []; }
      chart = chartObj; candleSeries = seriesObj;
      if (strat.payload) stratDraw();
      
      const lg = document.getElementById('indLegend');
      if (lg && !lg.dataset.noteTap) {
        lg.dataset.noteTap = '1';
        lg.addEventListener('click', (e) => {
          const n = e.target.closest('.pane-note');
          if (n) n.classList.toggle('expanded');
        });
      }
      document.querySelectorAll('#indBar button[data-ind]').forEach((b) =>
        b.classList.toggle('active', overlays.has(b.dataset.ind)));
      const ob = document.getElementById('stratOvBtn');
      if (ob && !ob.dataset.bound) {
        ob.dataset.bound = '1';
        ob.addEventListener('click', () => window.PineIndicators.toggleStrategyOverlays());
      }
    },
    setBars(bars, meta) {
      allBars = bars || [];
      if (strat.payload && strat.symbol !== ((meta && meta.symbol) || null)) {
        stratErase(); strat.payload = null; stratSyncUi();   
      }

      committed = {
        symbol: (meta && meta.symbol) || null,
        source: (meta && meta.source) || null,

        requestId: (meta && meta.requestId) || 0,
      };
      if (replayOn) exit(); else recompute();

      for (const kind of [...pendingPanes.keys()]) { removePane(kind); togglePane(kind); }
      const dg = panes.size ? barsDigest(allBars) : null;
      for (const [kind, p] of [...panes]) {
        if (p.barsDigest === dg) continue;
        removePane(kind);
        togglePane(kind);
      }
    },
    toggle,
    togglePane,
    dropPanes,
    
    setStrategyOverlays(payload, symbol) {
      stratErase();
      strat.payload = payload; strat.symbol = symbol; strat.on = true;
      stratSetNote('');
      stratDraw(); stratSyncUi();
    },
    clearStrategyOverlays(note) {
      stratErase(); strat.payload = null; stratSyncUi(); stratSetNote(note || '');
    },
    toggleStrategyOverlays() {
      if (!strat.payload) return false;
      strat.on = !strat.on;
      if (strat.on) stratDraw(); else stratErase();
      stratSyncUi();
      return strat.on;
    },
    strategyOverlayInfo() {
      return { has: !!strat.payload, on: strat.on, series: strat.series.length,
               panes: strat.panes.length, lines: strat.lines.length, cards: strat.cards.length,
               ids: strat.payload ? strat.payload.manifest.series.map((x) => x.id) : [],
               userOverlays: [...overlays.keys()], userPanes: [...panes.keys()] };
    },
    strategyCardAt(x) { return stratCardAt(x); },
    fitPanes() { fitPanes(true); },
    strategyOverlaysShown() { return !!(strat.payload && strat.on); },
    strategySegments: stratSegments,
    strategyCardView(c) { return stratView(c); },
    strategyCards() { return strat.cards.map((c) => ({ ...c })); },

    overlayData(key) {
      const o = overlays.get(key);
      if (!o) return null;
      try { return o.series.data().map((d) => ({ time: d.time, value: d.value })); }
      catch (e) { return { error: String(e) }; }
    },
    overlayKeys() { return [...overlays.keys()]; },

    parityRecord() { return {}; },

    seriesIdentity() {
      const out = { overlays: [], panes: [] };
      for (const [key, o] of overlays) {

        out.overlays.push({ key, label: o.def.label, length: o.def.len,
                            origin: 'computed-here' });
      }
      for (const [kind, p] of panes) {
        let params = null;
        if (kind === 'rsi') {
          params = Number.isFinite(p.length) ? String(p.length) : null;
        } else if (kind === 'macd') {

          const parts = String(p.config || '').split('/').map((x) => x.trim());
          params = (parts.length === 3
                    && parts.every((x) => x !== '' && Number.isFinite(Number(x))))
            ? parts.join(', ') : null;
        }
        out.panes.push({ kind, symbol: p.symbol || null, params,
                         origin: params ? 'served' : 'unread',
                         label: params ? `${kind.toUpperCase()} ${params}` : kind.toUpperCase() });
      }
      return out;
    },

    paneKinds() { return [...panes.keys()]; },

    digestOf(bars) { return barsDigest(bars); },
    chartPaneCount() {
      try { return chart ? chart.panes().length : null; } catch (e) { return null; }
    },
    paneSeriesCount(kind) {
      const p = panes.get(kind);
      return p ? p.series.length : 0;
    },

    paneTriplet(kind) {
      const p = panes.get(kind);
      if (!p || kind !== 'macd') return null;
      const lines = p.series.filter((x) => typeof x.data === 'function');
      if (lines.length < 3) return null;
      const [histS, macdS, sigS] = lines;
      const byTime = (ser) => {
        const m = new Map();
        for (const d of ser.data()) m.set(d.time, d.value);
        return m;
      };
      const H = byTime(histS), M = byTime(macdS), S = byTime(sigS);
      let from = null, to = null, ts = null;
      try {
        ts = chart.timeScale();
        const r = ts.getVisibleRange();
        if (r) { from = r.from; to = r.to; }
      } catch (e) {  }
      const out = [];
      for (const [time, macd] of M) {
        if (from != null && (time < from || time > to)) continue;
        const sig = S.get(time), h = H.get(time);
        if (!Number.isFinite(macd) || !Number.isFinite(sig) || !Number.isFinite(h)) continue;
        let x = null;
        try { x = ts ? ts.timeToCoordinate(time) : null; } catch (e) { x = null; }
        if (x == null) continue;
        out.push({ time, x: Math.round(x), macd, signal: sig, hist: h });
      }
      return { symbol: p.symbol, config: p.config, visible: out.length, points: out };
    },
    paneValues(kind) {
      const p = panes.get(kind);
      if (!p) return null;
      const line = p.series.find((x) => typeof x.data === 'function' && x.seriesType
                                        && x.seriesType() === 'Line');
      if (!line) return null;
      let from = null, to = null;
      try {
        const r = chart.timeScale().getVisibleRange();
        if (r) { from = r.from; to = r.to; }
      } catch (e) {  }
      const rows = line.data().map((d) => ({ time: d.time, value: d.value }));
      const inView = (from == null) ? rows : rows.filter((d) => d.time >= from && d.time <= to);
      const vals = inView.map((d) => d.value).filter((v) => Number.isFinite(v));
      return {
        symbol: p.symbol, length: p.length,
        total: rows.length, visible: inView.length,
        from, to,
        min: vals.length ? Math.min(...vals) : null,
        max: vals.length ? Math.max(...vals) : null,
        last: inView.length ? inView[inView.length - 1].value : null,
        
        midCrossings: vals.reduce((n, v, i) =>
          (i && ((vals[i - 1] - 50) * (v - 50) < 0) ? n + 1 : n), 0),

        points: (() => {
          const out = [];
          let ts = null;
          try { ts = chart.timeScale(); } catch (e) { return out; }
          if (!ts) return out;
          for (const d of inView) {
            let x = null;
            try { x = ts.timeToCoordinate(d.time); } catch (e) { x = null; }
            if (x != null && Number.isFinite(d.value)) {
              out.push({ time: d.time, value: d.value, x: Math.round(x) });
            }
          }
          return out;
        })(),
      };
    },

    overlayInput(full) {
      return {
        n: allBars.length,
        first: allBars[0] || null,
        last: allBars[allBars.length - 1] || null,
        symbol: committed.symbol,
        source: committed.source,
        requestId: committed.requestId,

        bars: full ? allBars.map((b) => [b.time, b.close]) : undefined,
      };
    },
    replay: { enter, exit, play, pause, step,
              toggle: () => (replayOn ? exit() : enter()),
              playPause: () => (timer ? pause() : play()),
              setSpeed: (s) => { speed = s; if (timer) { pause(); play(); } },
              isOn: () => replayOn, cutoff: replayCutoff },
  };
})();
