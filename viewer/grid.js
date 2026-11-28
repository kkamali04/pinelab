// grid.js — TradingView's multi-chart layout, scoped honestly.
//
// TradingView splits the chart area into 1, 2 or 4 panels, each on its own
// symbol. What a trader uses that for is watching several instruments at once -
// not running four independent drawing/indicator/backtest stacks.
//
// So: PANEL 1 IS THE REAL CHART, untouched. It keeps drawings, sessions,
// indicators, replay, the strategy box and the tester, because all of those are
// wired to #chartContainer and cloning them per panel would be four times the
// surface for a fraction of the value. The extra panels are read-only symbol
// views: candles, volume, a live legend, and a symbol picker.
//
// That is a deliberate limit, and the UI says so on each panel rather than
// letting someone discover it by clicking a drawing tool on panel 3 and getting
// nothing back.
window.PineGrid = (function () {
  let layout = 1;                 // 1 | 2 | 4
  const panels = [];              // secondary panels only; panel 1 is the main chart
  let host = null;                // #chartCol
  let mainWrap = null;            // #chartContainer
  let gridEl = null;              // wrapper holding panels 2..n
  let symbols = [];
  const chosen = [];             // per-slot symbol, kept across layout changes
  let onResizeMain = null;

  const OPTS = (w, h) => ({
    layout: { background: { color: '#0f0f0f' }, textColor: '#868993',
              attributionLogo: false, fontSize: 11 },
    grid: { vertLines: { color: '#1a1a1a' }, horzLines: { color: '#1a1a1a' } },
    rightPriceScale: { borderColor: '#2a2a2a' },
    timeScale: { borderColor: '#2a2a2a', timeVisible: true, secondsVisible: false,
                 minBarSpacing: 0.02 },
    crosshair: { mode: 0 },
    width: w, height: h,
  });

  function fmt(n, d) {
    return n == null ? '—' : n.toLocaleString(undefined,
      { minimumFractionDigits: d, maximumFractionDigits: d });
  }

  function makePanel(symbol) {
    const box = document.createElement('div');
    box.className = 'gridPanel';

    const bar = document.createElement('div');
    bar.className = 'gp-bar';
    const sel = document.createElement('select');
    sel.className = 'gp-sym';
    for (const s of symbols) {
      const o = document.createElement('option');
      o.value = s; o.textContent = s;
      sel.appendChild(o);
    }
    sel.value = symbol;
    const leg = document.createElement('span');
    leg.className = 'gp-leg';
    const ro = document.createElement('span');
    ro.className = 'gp-ro';
    ro.textContent = 'view only';
    ro.title = 'Drawings, indicators and the Strategy Tester live on the main '
             + 'panel. These extra panels are for watching other symbols.'
             + String.fromCharCode(10, 10)
             + 'BAR REPLAY DOES NOT APPLY HERE: this panel always shows the full '
             + 'history, so while you are replaying the main chart these bars are '
             + 'ahead of your cursor. Do not read them as information you would '
             + 'have had at the time.';
    bar.appendChild(sel); bar.appendChild(leg); bar.appendChild(ro);

    const cv = document.createElement('div');
    cv.className = 'gp-canvas';
    box.appendChild(bar); box.appendChild(cv);

    const p = { box, cv, sel, leg, chart: null, candle: null, vol: null,
                symbol, bars: [] };
    sel.addEventListener('change', () => {
      p.symbol = sel.value;
      chosen[panels.indexOf(p)] = sel.value;
      loadPanel(p);
    });
    panels.push(p);
    return p;
  }

  function buildChart(p) {
    if (p.chart) { try { p.chart.remove(); } catch (e) {} p.chart = null; }
    const w = p.cv.clientWidth || 400, h = p.cv.clientHeight || 240;
    p.chart = LightweightCharts.createChart(p.cv, OPTS(w, h));
    p.candle = p.chart.addSeries(LightweightCharts.CandlestickSeries, {
      upColor: '#089981', downColor: '#f23645',
      borderUpColor: '#089981', borderDownColor: '#f23645',
      wickUpColor: '#089981', wickDownColor: '#f23645',
    });
    // Volume shares the pane, as it does on the main chart and on TradingView.
    p.vol = p.chart.addSeries(LightweightCharts.HistogramSeries, {
      priceFormat: { type: 'volume' }, priceScaleId: 'gv',
      lastValueVisible: false, priceLineVisible: false,
    });
    p.chart.priceScale('gv').applyOptions({ scaleMargins: { top: 0.82, bottom: 0 } });
    p.chart.subscribeCrosshairMove(function (param) {
      const b = param && param.seriesData ? param.seriesData.get(p.candle) : null;
      renderLegend(p, b || p.bars[p.bars.length - 1]);
    });
  }

  function renderLegend(p, b) {
    if (!b) { p.leg.textContent = ''; return; }
    const up = b.close >= b.open;
    const chg = b.close - b.open;
    const pct = b.open ? (100 * chg / b.open) : 0;
    const sign = chg >= 0 ? '+' : '−';     // U+2212, as on the main chart
    // Built as DOM nodes rather than an innerHTML string. Everything here is a
    // number from our own /api/bars, so there is no injection today - but a
    // legend is exactly the kind of thing that later grows a symbol name or a
    // note field, and then the string version is a hole.
    p.leg.textContent = '';
    for (const [k, v] of [['O', b.open], ['H', b.high], ['L', b.low], ['C', b.close]]) {
      const key = document.createElement('span');
      key.className = 'k';
      key.textContent = k;
      p.leg.appendChild(key);
      p.leg.appendChild(document.createTextNode(fmt(v, 2) + ' '));
    }
    const d = document.createElement('span');
    d.className = up ? 'up' : 'dn';
    d.textContent = sign + fmt(Math.abs(chg), 2)
                  + ' (' + sign + fmt(Math.abs(pct), 2) + '%)';
    p.leg.appendChild(d);
  }

  // U8 (blind test R2): three panels each pulled the FULL history (~11 MB of
  // JSON for AAPL/NVDA) at once, and the desktop 4-chart layout sat on
  // "loading…" for over 6 s. The last 4,000 bars paint first (what the main
  // chart's first paint uses too), then the full history replaces them in the
  // background with the view kept where it is.
  async function loadPanel(p) {
    p.leg.textContent = 'loading…';
    const tok = p.tok = (p.tok || 0) + 1;
    for (const lim of ['&limit=4000', '']) {
      let bars;
      try {
        const r = await fetch('/api/bars?symbol=' + encodeURIComponent(p.symbol) + lim);
        bars = (await r.json()).bars || [];
      } catch (e) {
        if (tok === p.tok && !p.bars.length) p.leg.textContent = 'failed: ' + e.message;
        return;
      }
      if (tok !== p.tok || !p.box.isConnected) return;   // superseded or torn down
      if (!bars.length) { if (!p.bars.length) p.leg.textContent = 'no cached bars'; return; }
      const first = !p.bars.length || lim;
      const keep = first ? null : p.chart.timeScale().getVisibleRange();
      p.bars = bars;
      if (!p.chart) buildChart(p);
      p.candle.setData(bars.map(function (b) {
        return { time: b.time, open: b.open, high: b.high, low: b.low, close: b.close };
      }));
      p.vol.setData(bars.map(function (b) {
        return { time: b.time, value: b.volume,
                 color: b.close >= b.open ? 'rgba(8,153,129,.45)' : 'rgba(242,54,69,.45)' };
      }));
      if (keep) p.chart.timeScale().setVisibleRange(keep);
      else p.chart.timeScale().fitContent();
      renderLegend(p, bars[bars.length - 1]);
      if (bars.length < 4000) return;   // the slice already was everything
    }
  }

  function apply(n) {
    layout = n;
    host.classList.toggle('grid-on', n > 1);
    host.dataset.layout = String(n);
    // Tear every secondary panel down, then build what this layout needs. A
    // previous version of the drawings layer leaked a canvas per toggle by
    // adding without removing; this rebuilds from zero every time.
    const old = panels.splice(0);
    for (let i = 0; i < old.length; i++) chosen[i] = old[i].symbol;
    for (const p of old) {
      try { if (p.chart) p.chart.remove(); } catch (e) {}
      p.box.remove();
    }
    if (!gridEl) {
      gridEl = document.createElement('div');
      gridEl.id = 'gridExtra';
      mainWrap.after(gridEl);
    }
    gridEl.className = 'layout-' + n;
    gridEl.style.display = n > 1 ? '' : 'none';
    const want = n - 1;
    const main = window.__mainSymbol || '';
    const pick = symbols.filter(function (s) { return s !== main; });
    // Keep what the user chose. Rebuilding from defaults on every layout change
    // threw away their comparison set the moment they went 2 -> 4 -> 2, which is
    // exactly the motion someone makes while looking at things.
    for (let i = 0; i < want; i++) {
      const p = makePanel(chosen[i] || pick[i] || symbols[i] || symbols[0]);
      gridEl.appendChild(p.box);
    }
    // The main chart's box just changed size and lightweight-charts does not
    // observe that on its own - it has to be told, or it keeps the old width.
    requestAnimationFrame(function () {
      if (onResizeMain) onResizeMain();
      // The drawings and sessions overlays only re-measure on a window resize,
      // so a layout change left a stale canvas painting over the new panels.
      // Telling the window it resized is the one signal every overlay listens
      // to, rather than reaching into each module's internals.
      window.dispatchEvent(new Event('resize'));
      for (const p of panels) { buildChart(p); loadPanel(p); }
    });
    const btns = document.querySelectorAll('#layoutBtns button');
    for (const b of btns) b.classList.toggle('active', Number(b.dataset.n) === n);
  }

  return {
    init: function (chartCol, chartContainer, symbolList, resizeMain) {
      host = chartCol; mainWrap = chartContainer;
      symbols = symbolList || []; onResizeMain = resizeMain;
      const bar = document.getElementById('layoutBtns');
      if (bar && !bar.dataset.wired) {
        bar.addEventListener('click', function (ev) {
          const b = ev.target.closest('button[data-n]');
          if (b) apply(Number(b.dataset.n));
        });
        bar.dataset.wired = '1';
      }
      window.addEventListener('resize', function () {
        for (const p of panels) {
          if (!p.chart) continue;
          // U4: a narrower panel keeps its newest bar in view, not its oldest.
          const ts = p.chart.timeScale();
          const r = ts.getVisibleLogicalRange();
          const pinned = r && p.bars.length && r.to >= p.bars.length - 1.5;
          p.chart.resize(p.cv.clientWidth, p.cv.clientHeight);
          if (pinned) ts.scrollToRealTime();
        }
      });
    },
    apply: apply,
    get layout() { return layout; },
    get panelCount() { return panels.length; },
  };
})();
