

(function () {
  'use strict';

  const BAND_RGB = '242,54,69';

  const BAND_ALPHA_DARK = 0.14;
  const BAND_ALPHA_LIGHT = 0.20;
  let BAND_ALPHA = BAND_ALPHA_DARK;
  const EDGE_ALPHA = 0.30;   
  const EDGE_MIN_W = 8;      

  const MIN_BAND_PX = 3;     
  const MIN_BAR_SPACING = 0.9;   
  const MAX_SHADE_FRACTION = 0.10;  
  const MAX_BANDS = 400;     

  const GAP_FACTOR = 1.5;    
  const DAILY_SEC = 86400;   
  const LS_KEY = 'pineSessionShading.enabled';

  let chart = null, series = null, host = null, canvas = null, ctx = null;
  let bars = [], closures = [], barIntervalSec = 0;
  let dataSig = '';                    
  let enabled = readEnabled();
  let lastStatus = { reason: 'not-attached', bands: [] };
  let rafPending = false;

  function readEnabled() {
    try {
      const v = localStorage.getItem(LS_KEY);
      return v === null ? true : v === '1';   
    } catch (e) { return true; }               
  }
  function writeEnabled(v) {
    try { localStorage.setItem(LS_KEY, v ? '1' : '0'); } catch (e) {  }
  }

  const ET = new Intl.DateTimeFormat('en-US', {
    timeZone: 'America/New_York', weekday: 'short', year: 'numeric',
    month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit',
    hour12: false, timeZoneName: 'short',
  });
  function etParts(sec) {
    const p = {};
    for (const x of ET.formatToParts(new Date(sec * 1000))) p[x.type] = x.value;
    return p;                            
  }
  function etLabel(sec) {
    const p = etParts(sec);
    return `${p.weekday} ${p.year}-${p.month}-${p.day} ${p.hour}:${p.minute} ${p.timeZoneName}`;
  }

  const dayCache = new Map();
  function etDay(sec) {
    let v = dayCache.get(sec);
    if (v === undefined) {
      const p = etParts(sec);
      v = `${p.year}-${p.month}-${p.day}`;
      if (dayCache.size > 20000) dayCache.clear();
      dayCache.set(sec, v);
    }
    return v;
  }

  function median(nums) {
    if (!nums.length) return 0;
    const a = nums.slice().sort((x, y) => x - y);
    const m = a.length >> 1;
    return a.length % 2 ? a[m] : (a[m - 1] + a[m]) / 2;
  }

  function recompute() {
    closures = []; barIntervalSec = 0;
    if (bars.length < 3) { lastStatus.reason = 'no-bars'; return; }

    const diffs = [];
    let nonMonotonic = 0;

    const lim = Math.min(bars.length, 5001);
    for (let i = 1; i < lim; i++) {
      const d = bars[i].time - bars[i - 1].time;
      if (d <= 0) { nonMonotonic++; continue; }
      diffs.push(d);
    }
    
    if (nonMonotonic > lim * 0.05 || !diffs.length) {
      lastStatus.reason = 'non-monotonic-times'; return;
    }
    barIntervalSec = median(diffs);
    if (!barIntervalSec) { lastStatus.reason = 'no-interval'; return; }

    if (barIntervalSec >= DAILY_SEC) { lastStatus.reason = 'interval-daily-or-longer'; return; }

    const threshold = barIntervalSec * GAP_FACTOR;
    for (let i = 1; i < bars.length; i++) {
      const prev = bars[i - 1].time, next = bars[i].time;
      if (next - prev <= threshold) continue;

      if (etDay(prev) === etDay(next)) continue;
      closures.push({
        prevBar: prev,                        
        nextBar: next,                        
        closedFrom: prev + barIntervalSec,    
        closedTo: next,
        closedSec: next - prev - barIntervalSec,
      });
    }
    classify();
    lastStatus.reason = closures.length ? 'ok' : 'no-closures';
  }

  function classify() {
    if (!closures.length) return;
    const weekdayOf = (t) => etParts(t).weekday;
    const minuteOf = (t) => { const p = etParts(t); return (+p.hour) * 60 + (+p.minute); };

    const counts = new Map();
    for (const c of closures) {
      const m = minuteOf(c.prevBar);
      counts.set(m, (counts.get(m) || 0) + 1);
    }
    let normalCloseMin = 0, best = -1;
    for (const [m, n] of counts) if (n > best) { best = n; normalCloseMin = m; }

    const overnight = closures.filter((c) => weekdayOf(c.prevBar) !== 'Fri').map((c) => c.closedSec);
    const typicalOvernight = median(overnight) || 0;

    for (const c of closures) {
      const early = minuteOf(c.prevBar) < normalCloseMin;
      if (weekdayOf(c.prevBar) === 'Fri') c.kind = early ? 'early-close+weekend' : 'weekend';
      else if (typicalOvernight && c.closedSec > typicalOvernight * 1.6) c.kind = 'holiday-or-outage';
      else c.kind = early ? 'early-close' : 'overnight';
    }
  }

  function syncAlpha() {
    try {
      const c = chart.options().layout.background.color || '';
      const m = c.match(/#([0-9a-f]{6})/i) || c.match(/rgba?\(\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)/i);
      let r, g, b;
      if (!m) return;
      if (m.length === 2) { const v = parseInt(m[1], 16); r = v >> 16; g = (v >> 8) & 255; b = v & 255; }
      else { r = +m[1]; g = +m[2]; b = +m[3]; }
      const lum = (0.299 * r + 0.587 * g + 0.114 * b) / 255;
      BAND_ALPHA = lum > 0.5 ? BAND_ALPHA_LIGHT : BAND_ALPHA_DARK;
    } catch (e) {  }
  }

  function plotRect() {
    const ts = chart.timeScale();
    const w = ts.width(), axisH = ts.height();
    let h = Math.max(0, host.clientHeight - axisH);
    const hr = host.getBoundingClientRect();
    for (const c of host.querySelectorAll('canvas')) {
      const r = c.getBoundingClientRect();
      if (Math.abs(r.width - w) < 1.5 && r.height > axisH + 1 && Math.abs(r.x - hr.x) < 1.5) {
        h = r.height; break;                      
      }
    }
    return { w, h };
  }

  function visibleBands() {
    const ts = chart.timeScale();
    const range = ts.getVisibleRange();
    if (!range) return { bands: [], reason: 'no-visible-range' };

    const inView = closures.filter((c) => c.nextBar >= range.from && c.prevBar <= range.to);
    if (!inView.length) return { bands: [], reason: 'none-in-view' };
    if (inView.length > MAX_BANDS) {
      return { bands: [], reason: 'too-dense', seams: inView.length };
    }

    const { w: plotW, h: plotH } = plotRect();
    const spacing = ts.options().barSpacing;
    if (spacing < MIN_BAR_SPACING) {
      return { bands: [], reason: 'zoomed-out', seams: inView.length,
               barSpacing: spacing, minBarSpacing: MIN_BAR_SPACING, plotW, plotH };
    }

    const bandW = Math.max(MIN_BAND_PX, spacing);
    const fraction = (inView.length * bandW) / (plotW || 1);
    if (fraction > MAX_SHADE_FRACTION) {
      return { bands: [], reason: 'too-dense', seams: inView.length,
               shadeFraction: +fraction.toFixed(4), maxShadeFraction: MAX_SHADE_FRACTION,
               barSpacing: spacing, plotW, plotH };
    }

    const bands = [];
    for (const c of inView) {
      const x0 = ts.timeToCoordinate(c.prevBar);
      const x1 = ts.timeToCoordinate(c.nextBar);
      if (x0 === null || x1 === null) continue;    
      const mid = (x0 + x1) / 2;

      const wpx = Math.max(MIN_BAND_PX, x1 - x0);
      let left = mid - wpx / 2, right = mid + wpx / 2;
      if (right <= 0 || left >= plotW) continue;   
      left = Math.max(0, left); right = Math.min(plotW, right);
      bands.push({
        x: left, y: 0, w: right - left, h: plotH,
        kind: c.kind, closedSec: c.closedSec,
        fromET: etLabel(c.closedFrom), toET: etLabel(c.closedTo),
        closedFrom: c.closedFrom, closedTo: c.closedTo,
      });
    }
    return { bands, reason: bands.length ? 'ok' : 'clipped',
             seams: inView.length, barSpacing: spacing,
             shadeFraction: +fraction.toFixed(4), plotW, plotH };
  }

  function paint() {
    if (!ctx || !chart || !host) return;
    const dpr = window.devicePixelRatio || 1;
    const cw = host.clientWidth, ch = host.clientHeight;
    if (canvas.width !== Math.round(cw * dpr) || canvas.height !== Math.round(ch * dpr)) {
      canvas.width = Math.round(cw * dpr);
      canvas.height = Math.round(ch * dpr);
      canvas.style.width = cw + 'px';
      canvas.style.height = ch + 'px';
    }
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.clearRect(0, 0, cw, ch);

    if (!enabled) { lastStatus = { reason: 'disabled', bands: [], bandCount: 0, enabled: false }; return; }
    syncAlpha();
    syncBars();
    if (!closures.length) {

      lastStatus = { ...lastStatus, bands: [], bandCount: 0, seamsInView: 0,
                     enabled: true, closures: 0, barIntervalSec };
      return;
    }

    const r = visibleBands();
    for (const b of r.bands) {
      ctx.fillStyle = `rgba(${BAND_RGB},${BAND_ALPHA})`;
      ctx.fillRect(b.x, b.y, b.w, b.h);

      if (b.w >= EDGE_MIN_W) {
        ctx.fillStyle = `rgba(${BAND_RGB},${EDGE_ALPHA})`;
        ctx.fillRect(b.x, b.y, 1, b.h);
        ctx.fillRect(b.x + b.w - 1, b.y, 1, b.h);
      }
    }

    if (!r.bands.length && (r.reason === 'too-dense' || r.reason === 'zoomed-out')) {
      const { h: plotH } = r.plotH ? { h: r.plotH } : plotRect();
      ctx.font = '10px -apple-system,Segoe UI,sans-serif';
      ctx.fillStyle = 'rgba(219,219,219,0.42)';
      ctx.fillText('market-closed shading · zoom in', 8, Math.max(12, plotH - 8));
    }

    lastStatus = {
      enabled: true, reason: r.reason, closures: closures.length,
      barIntervalSec, bandCount: r.bands.length, bands: r.bands,
      seamsInView: r.seams, barSpacing: r.barSpacing,
      shadeFraction: r.shadeFraction, plotW: r.plotW, plotH: r.plotH,
      alpha: BAND_ALPHA, color: `rgba(${BAND_RGB},${BAND_ALPHA})`,
    };
  }

  function schedule() {
    if (rafPending) return;
    rafPending = true;
    requestAnimationFrame(() => { rafPending = false; paint(); });
  }

  function sigOf(list) {
    return list.length ? `${list.length}:${list[0].time}:${list[list.length - 1].time}` : '0';
  }
  function pullFromSeries() {
    try {
      if (!series && chart && typeof chart.panes === 'function') {
        for (const p of chart.panes()) {
          for (const s of p.getSeries()) {
            const t = s.seriesType();
            if (t === 'Candlestick' || t === 'Bar' || t === 'Line' || t === 'Area') { series = s; break; }
          }
          if (series) break;
        }
      }
      return series && typeof series.data === 'function' ? series.data() : null;
    } catch (e) { return null; }
  }
  function syncBars() {
    const d = pullFromSeries();
    const list = (d && d.length) ? d : bars;
    const sig = sigOf(list);
    if (sig === dataSig) return;
    bars = list; dataSig = sig; recompute();
  }

  function bindToggleButtons() {
    const sel = '#closedShadeBtn,#sessionShadeBtn,[data-pine-toggle="closed-shading"]';
    for (const b of document.querySelectorAll(sel)) {
      if (b.__pineShadeBound) continue;
      b.__pineShadeBound = true;
      b.classList.toggle('active', enabled);
      b.setAttribute('aria-pressed', String(enabled));
      b.addEventListener('click', () => api.toggle());
    }
  }
  function reflectButtons() {
    for (const b of document.querySelectorAll('#closedShadeBtn,#sessionShadeBtn,[data-pine-toggle="closed-shading"]')) {
      b.classList.toggle('active', enabled);
      b.setAttribute('aria-pressed', String(enabled));
    }
  }

  const api = {
    attach(chartObj, seriesObj, hostEl) {
      chart = chartObj || window.__chart;
      if (!chart) return this;
      series = seriesObj || series || null;
      host = hostEl || document.getElementById('chartContainer')
             || (chart.chartElement && chart.chartElement().parentElement);
      if (!host) return this;

      if (!canvas) {
        canvas = document.getElementById('closedShadeLayer');
        if (!canvas) {
          canvas = document.createElement('canvas');
          canvas.id = 'closedShadeLayer';

          Object.assign(canvas.style, {
            position: 'absolute', inset: '0', zIndex: 1, pointerEvents: 'none',
          });
          const sl = document.getElementById('sessionLayer');
          if (sl && sl.parentElement === host) host.insertBefore(canvas, sl);
          else host.appendChild(canvas);
        }
        ctx = canvas.getContext('2d');
      }

      const ts = chart.timeScale();
      ts.subscribeVisibleTimeRangeChange(schedule);
      ts.subscribeVisibleLogicalRangeChange(schedule);   
      window.addEventListener('resize', () => setTimeout(schedule, 60));
      if (window.ResizeObserver) new ResizeObserver(schedule).observe(host);

      if (window.MutationObserver) {
        new MutationObserver(() => setTimeout(schedule, 30)).observe(document.documentElement,
          { attributes: true, attributeFilter: ['class', 'data-theme'] });
        new MutationObserver(() => setTimeout(schedule, 30)).observe(document.body,
          { attributes: true, attributeFilter: ['class', 'data-theme'] });
      }

      bindToggleButtons();
      dataSig = '';            
      schedule();
      return this;
    },
    setBars(list) { bars = list || []; dataSig = sigOf(bars); recompute(); schedule(); return this; },
    setEnabled(v) { enabled = !!v; writeEnabled(enabled); reflectButtons(); paint(); return enabled; },
    isEnabled() { return enabled; },
    toggle() { return api.setEnabled(!enabled); },
    repaint() { paint(); return this; },
    status() { return { ...lastStatus, enabled, closures: closures.length, barIntervalSec }; },

    bands() { return (lastStatus.bands || []).map((b) => ({ ...b })); },
  };

  window.PineSessionShading = api;
  window.__closedBands = api.bands;
  window.__closedShadeStatus = api.status;

  (function boot() {
    let tries = 0;
    const t = setInterval(() => {
      if (window.__chart) { clearInterval(t); api.attach(window.__chart); return; }
      if (++tries > 300) clearInterval(t);          
    }, 100);
    document.addEventListener('DOMContentLoaded', bindToggleButtons);
  })();
})();
