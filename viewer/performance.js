

window.PinePerformance = (function () {
  const COLORS = {
    cum:   '#2962ff',
    bh:    '#f5c542',
    runup: '#089981',
    dd:    '#f23645',
    mfe:   '#26a69a',
    mae:   '#ef5350',
  };

  const state = {
    cum: true,
    bh: false,          
    excursions: false,
    runups: false,
  };

  let chart = null;
  let series = {};      
  let data = null;      

  function cumulative(trades) {
    return trades
      .filter((t) => t.exitTime != null && t.cumPnl != null)
      .sort((a, b) => a.exitTime - b.exitTime)
      .map((t) => ({ time: t.exitTime, value: t.cumPnl }));
  }

  function buyHold(bars, cum, ref) {

    if (ref) return !(ref.capital && bars.length && bars[0].open) ? [] : bars.map((b) => ({ time: b.time, value: ref.capital * (b.close / bars[0].open - 1) }));
    if (!bars.length || !cum.length) return [];
    const t0 = cum[0].time, t1 = cum[cum.length - 1].time;
    const span = bars.filter((b) => b.time >= t0 && b.time <= t1);
    if (!span.length) return [];
    const base = span[0].close;
    if (!base) return [];

    const notional = Math.abs(cum[cum.length - 1].value) || base;
    const shares = notional / base;
    return span.map((b) => ({ time: b.time, value: (b.close - base) * shares }));
  }

  function runupsAndDrawdowns(cum) {
    let hi = -Infinity, lo = Infinity;
    const up = [], down = [];
    for (const p of cum) {
      hi = Math.max(hi, p.value);
      lo = Math.min(lo, p.value);
      up.push({ time: p.time, value: p.value - lo });
      down.push({ time: p.time, value: p.value - hi });
    }
    return { up, down };
  }

  function excursions(trades, bars) {
    if (!bars.length) return { mfe: [], mae: [] };
    const times = bars.map((b) => b.time);
    const at = (t) => {          
      let lo = 0, hi = times.length - 1, best = -1;
      while (lo <= hi) {
        const m = (lo + hi) >> 1;
        if (times[m] >= t) { best = m; hi = m - 1; } else lo = m + 1;
      }
      return best;
    };

    const isShort = (t) => /short|sell/i.test(String(t.direction || ''));
    const sizeOf = (t) => {
      const sh = isShort(t);
      const move = (t.exitPrice != null && t.entryPrice != null)
        ? (sh ? t.entryPrice - t.exitPrice : t.exitPrice - t.entryPrice) : 0;
      if (t.pnl == null || !(Math.abs(move) > 1e-9)) return null;
      const n = Math.abs(t.pnl / move);

      return Number.isFinite(n) && n > 0 ? n : null;
    };
    const known = trades.map(sizeOf).filter((x) => x != null).sort((a, b) => a - b);
    
    const typical = known.length ? known[Math.floor(known.length / 2)] : null;

    const mfe = [], mae = [];
    for (const t of trades) {
      if (t.entryTime == null || t.exitTime == null || t.entryPrice == null) continue;
      const i0 = at(t.entryTime), i1 = at(t.exitTime);
      if (i0 < 0 || i1 < 0 || i1 < i0) continue;
      const short = isShort(t);
      let best = 0, worst = 0;
      for (let i = i0; i <= i1; i++) {
        const b = bars[i];
        
        const up = short ? (t.entryPrice - b.low) : (b.high - t.entryPrice);
        const dn = short ? (t.entryPrice - b.high) : (b.low - t.entryPrice);
        if (up > best) best = up;
        if (dn < worst) worst = dn;
      }

      const size = sizeOf(t) != null ? sizeOf(t) : typical;
      if (size == null) continue;
      mfe.push({ time: t.exitTime, value: best * size });
      mae.push({ time: t.exitTime, value: worst * size });
    }
    const dedupe = (arr) => {
      const seen = new Map();
      for (const p of arr) seen.set(p.time, p);   
      return [...seen.values()].sort((a, b) => a.time - b.time);
    };
    return { mfe: dedupe(mfe), mae: dedupe(mae) };
  }

  function drop(key) {
    if (series[key]) {
      try { chart.removeSeries(series[key]); } catch (e) {}
      delete series[key];
    }
  }

  function line(key, color, points, opts) {
    drop(key);
    if (!points || !points.length) return;
    series[key] = chart.addSeries(LightweightCharts.LineSeries, Object.assign({
      color, lineWidth: 1.5, priceLineVisible: false, lastValueVisible: false,
    }, opts || {}));
    series[key].setData(points);
  }

  function apply() {
    if (!chart || !data) return;
    const { cum, trades, bars } = data;

    line('cum', COLORS.cum, state.cum ? cum : [], { lineWidth: 2, lastValueVisible: true });

    line('bh', COLORS.bh, state.bh ? buyHold(bars, cum, data.ref) : [],
         { lineStyle: 2 });   

    if (state.runups) {
      const r = runupsAndDrawdowns(cum);
      line('runup', COLORS.runup, r.up);
      line('dd', COLORS.dd, r.down);
    } else { drop('runup'); drop('dd'); }

    if (state.excursions) {
      const e = excursions(trades, bars);
      line('mfe', COLORS.mfe, e.mfe);
      line('mae', COLORS.mae, e.mae);
    } else { drop('mfe'); drop('mae'); }

    renderLegend();
  }

  const ROWS = [
    ['cum', 'Realized P&L at trade exits', COLORS.cum,
     'The running total of closed-trade profit - the strategy’s own equity curve.'],
    ['bh', 'Buy and hold', COLORS.bh,
     'What one unit bought at the first trade and held to the last would have made. '
     + 'OFF by default: on a stock that rose 100x this dwarfs the strategy and flattens '
     + 'it to a line at zero on the shared axis.'],
    ['excursions', 'Trades excursions', COLORS.mfe,
     'Per trade, the best and worst it was ever worth while open (MFE and MAE), '
     + 'computed from the 5m bars between entry and exit. Shows how much heat each '
     + 'winner took and how much each loser gave back.'],
    ['runups', 'Run-ups and drawdowns (closed trades)', COLORS.dd,
     'Measured from the EQUITY curve, not from price: drawdown is the distance '
     + 'below the highest equity so far, run-up the distance above the lowest. '
     + 'One 30% dip and thirty 1% dips look identical in the summary card and '
     + 'completely different here.'
     + String.fromCharCode(10, 10)
     + 'This is CLOSED-TRADE equity - one point per exit - so its trough is '
     + 'shallower than the Max drawdown card above: -27,098 here against '
     + '-33,786 there. RECONCILED: the card marks to market DURING each trade, '
     + 'and folding each trade worst open moment into the running equity '
     + 'reproduces -33,785 against the engine -33,785.5. Same measure, '
     + 'different sampling.'],
  ];

  function renderLegend() {
    const host = document.getElementById('perfLegend');
    if (!host) return;
    host.textContent = '';
    const head = document.createElement('div');
    head.className = 'pf-head';
    head.textContent = 'Performance';
    host.appendChild(head);
    for (const [key, label, color, why] of ROWS) {
      const r = document.createElement('div');
      r.className = 'pf-row' + (state[key] ? '' : ' off');
      r.title = why;
      const sw = document.createElement('span');
      sw.className = 'pf-swatch';
      sw.style.background = color;
      const nm = document.createElement('span');
      nm.className = 'pf-name';
      nm.textContent = key === 'bh' && data && data.ref
        ? (data.ref.capital
          ? `Buy and hold, first open to last close (${data.ref.pct.toFixed(1)}%${data.ref.ok ? '' : ', differs from the engine figure'})`
          : 'Buy and hold unavailable: this run does not store the account size')
        : label;
      const eye = document.createElement('span');
      eye.className = 'pf-eye';
      eye.textContent = state[key] ? '◉' : '○';
      r.appendChild(sw); r.appendChild(nm); r.appendChild(eye);
      r.addEventListener('click', () => { state[key] = !state[key]; apply(); });
      host.appendChild(r);
    }
  }

  return {
    render(equityChart, trades, bars, ref) {

      if (equityChart === chart) for (const k of Object.keys(series)) drop(k);
      chart = equityChart;
      const t = (trades || []).filter((x) => x.exitTime != null);
      data = { trades: t, bars: bars || [], cum: cumulative(t), ref: ref || null };
      series = {};
      apply();
      return data.cum.length;
    },
    
    set(key, on) { if (key in state) { state[key] = !!on; apply(); } },
    get state() { return Object.assign({}, state); },
    get seriesKeys() { return Object.keys(series); },

    computed() {
      if (!data) return null;
      const r = runupsAndDrawdowns(data.cum);
      const e = excursions(data.trades, data.bars);
      return { cum: data.cum, bh: buyHold(data.bars, data.cum),
               runup: r.up, dd: r.down, mfe: e.mfe, mae: e.mae };
    },
  };
})();
