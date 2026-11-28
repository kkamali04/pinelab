
(function () {
  'use strict';

  var KEY = 'pinelab.theme';          
  var DEFAULT = 'dark';               
  var EVENT = 'pinelab:themechange';

  var THEMES = {
    dark: {
      label: 'Dark',
      tokens: {
        '--bg':             '#0f0f0f',
        '--panel':          '#0f0f0f',
        '--panel-2':        '#1f1f1f',
        '--panel-border':   '#2a2a2a',
        '--text':           '#dbdbdb',   
        '--text-dim':       '#868993',   
        '--accent':         '#2962ff',
        '--green':          '#089981',   
        '--red':            '#f23645',   
        '--control':        '#3d3d3d',
        '--control-hover':  '#4a4a4a',
        '--control-border': '#4a4a4a',
        '--control-active': '#2e2e2e',
        '--up':             '#089981',
        '--down':           '#f23645'
      },
      chart: {
        background:  '#0f0f0f',
        textColor:   '#dbdbdb',
        grid:        '#1c1c1c',
        border:      '#2a2a2a',
        volume:      'rgba(120,123,134,0.45)',
        equityLine:  '#2962ff',
        up:          '#089981',
        down:        '#f23645'
      }
    },

    light: {
      label: 'Light',
      tokens: {
        '--bg':             '#ffffff',
        '--panel':          '#ffffff',
        '--panel-2':        '#f0f3fa',
        '--panel-border':   '#c7cad3',   
        '--text':           '#131722',   
        '--text-dim':       '#5a5e6b',   
        '--accent':         '#1d4ed8',   
        '--green':          '#00695c',   
        '--red':            '#b3232f',   
        '--control':        '#f0f3fa',
        '--control-hover':  '#e0e3eb',
        '--control-border': '#868b96',   
        '--control-active': '#d6dae3',
        
        '--up':             '#089981',
        '--down':           '#f23645'
      },
      chart: {
        background:  '#ffffff',
        textColor:   '#131722',
        grid:        '#e0e3eb',
        border:      '#d6dae3',
        volume:      'rgba(120,123,134,0.38)',
        equityLine:  '#1d4ed8',
        up:          '#089981',
        down:        '#f23645'
      }
    }
  };

  var LIGHT_OVERRIDES = [
    ':root[data-theme="light"]{',
    '  --warn:#7a5200;',          
    '  --warn-bg:#fdf3d0;',       
    '  --warn-border:#e0c98a;',
    '}',

    ':root[data-theme="light"] [style*="#e3c04a" i],' +
      ':root[data-theme="light"] [style*="rgb(227, 192, 74)"],' +
      ':root[data-theme="light"] [style*="rgb(227,192,74)"]' +
      '{color:var(--warn)!important}',
    
    ':root[data-theme="light"] [style*="#3a3116" i],' +
      ':root[data-theme="light"] [style*="rgb(58, 49, 22)"],' +
      ':root[data-theme="light"] [style*="rgb(58,49,22)"]' +
      '{background-color:var(--warn-bg)!important}',
    ':root[data-theme="light"] [style*="#5a4c1c" i],' +
      ':root[data-theme="light"] [style*="rgb(90, 76, 28)"],' +
      ':root[data-theme="light"] [style*="rgb(90,76,28)"]' +
      '{border-color:var(--warn-border)!important}',
    
    ':root[data-theme="light"] [style*="#868993" i],' +
      ':root[data-theme="light"] [style*="rgb(134, 137, 147)"],' +
      ':root[data-theme="light"] [style*="rgb(134,137,147)"]' +
      '{color:var(--text-dim)!important}',
    
    ':root[data-theme="light"] [style*="#f5c542" i],' +
      ':root[data-theme="light"] [style*="rgb(245, 197, 66)"],' +
      ':root[data-theme="light"] [style*="rgb(245,197,66)"]' +
      '{color:var(--warn)!important}',
    
    ':root[data-theme="light"] [style*="#c792ea" i],' +
      ':root[data-theme="light"] [style*="rgb(199, 146, 234)"],' +
      ':root[data-theme="light"] [style*="rgb(199,146,234)"]' +
      '{color:#6a3fa0!important}',
    
    ':root[data-theme="light"] [style*="#e040fb" i],' +
      ':root[data-theme="light"] [style*="rgb(224, 64, 251)"],' +
      ':root[data-theme="light"] [style*="rgb(224,64,251)"]' +
      '{color:#a3145e!important}',
    
    ':root[data-theme="light"] #provenanceBar{color:var(--warn)!important;' +
      'background:var(--warn-bg)!important;border-left-color:var(--warn)!important}',
    ':root[data-theme="light"] #provenanceBar b{color:var(--warn)!important}',

    ':root[data-theme="light"] .stat-row .value.warn,' +
      ':root[data-theme="light"] #backtestResult .stat-row .value.warn,' +
      ':root[data-theme="light"] .tester-card .value.caution,' +
      ':root[data-theme="light"] .stat-row .value.assumed,' +
      ':root[data-theme="light"] .rep-row .v.assumed,' +
      ':root[data-theme="light"] .panel-note b,' +
      ':root[data-theme="light"] .pane-note-unknown' +
      '{color:var(--warn)!important}',

    ':root[data-theme="light"] .stat-row .value.absent,' +
      ':root[data-theme="light"] .rep-row .v.absent{color:#5c616e}',

    ':root[data-theme="light"] #drawBar button:hover:not(:disabled),' +
      ':root[data-theme="light"] #layoutBtns button:hover,' +
      ':root[data-theme="light"] #layoutBtns button.active,' +
      ':root[data-theme="light"] #indBar button:hover,' +
      ':root[data-theme="light"] #indBar button.active,' +
      ':root[data-theme="light"] #replayBtn:hover,' +
      ':root[data-theme="light"] #sessionBtn:hover,' +
      ':root[data-theme="light"] #sessionBtn.active,' +
      ':root[data-theme="light"] #compareBtn:hover,' +
      ':root[data-theme="light"] #compareBtn.active,' +
      ':root[data-theme="light"] #rightRail button:hover,' +
      ':root[data-theme="light"] #rightRail button.active,' +
      ':root[data-theme="light"] .tt-toggle button.active,' +
      ':root[data-theme="light"] #reportTabs button:hover,' +
      ':root[data-theme="light"] #symbolInput:focus' +
      '{background:var(--control-hover)!important;color:var(--text)!important}',
    ':root[data-theme="light"] #symbolMenu,' +
      ':root[data-theme="light"] .ot-panel,' +
      ':root[data-theme="light"] #noteBox,' +
      ':root[data-theme="light"] #reportBox' +
      '{background:var(--panel)!important;color:var(--text)!important}',
    ':root[data-theme="light"] .ot-row:hover,' +
      ':root[data-theme="light"] .ni-row:hover,' +
      ':root[data-theme="light"] .wl-row:hover' +
      '{background:var(--panel-2)!important}',
    ':root[data-theme="light"] .ot-row.sel,' +
      ':root[data-theme="light"] .ni-row.cur,' +
      ':root[data-theme="light"] .wl-row.active' +
      '{background:#dce6f7!important}',
    ':root[data-theme="light"] #tradeTable tbody tr:nth-child(even)' +
      '{background:var(--panel-2)!important}',
    ':root[data-theme="light"] .sb-row .track{background:var(--panel-2)!important}',
    ':root[data-theme="light"] #sidebar::-webkit-scrollbar-thumb' +
      '{background:#b8bcc7!important}',

    ':root[data-theme="light"] #chartLegend,' +
      ':root[data-theme="light"] #chartLegend > div,' +
      ':root[data-theme="light"] .chart-legend > div,' +
      ':root[data-theme="light"] .chart-legend .ohlc,' +
      ':root[data-theme="light"] #indLegend,' +
      ':root[data-theme="light"] #indLegend > *,' +
      ':root[data-theme="light"] #stratBox' +
      '{background-color:rgba(255,255,255,.92)!important;color:var(--text)!important}',

    ':root[data-theme="light"] #symbolInput' +
      '{background-color:var(--panel)!important;color:var(--text)!important}',

    ':root[data-theme="light"] .combo-chip' +
      '{background-color:var(--panel-2)!important;border-color:var(--panel-border)!important}',

    ':root[data-theme="light"] #signOutBtn' +
      '{background:#fdeaea!important;color:#a01b26!important;border-color:#e3a3a8!important}',
    ':root[data-theme="light"] #signOutBtn:hover:not(:disabled)' +
      '{background:#fbd9d9!important;color:#7d141d!important}',

    ':root[data-theme="light"] select' +
      '{background-image:linear-gradient(45deg,transparent 50%,#5a5e6b 50%),' +
      'linear-gradient(135deg,#5a5e6b 50%,transparent 50%)!important}',

    '#themeToggleBtn{display:inline-flex;align-items:center;gap:5px}',
    '#themeToggleBtn .ic{width:14px;height:14px;flex:0 0 auto}'
  ].join('\n');

  var root = document.documentElement;
  var sheetEl = null;

  function read() {
    try {
      var v = localStorage.getItem(KEY);
      return (v && THEMES[v]) ? v : DEFAULT;
    } catch (e) { return DEFAULT; }   
  }

  function write(name) {
    try { localStorage.setItem(KEY, name); } catch (e) {  }
  }

  function ensureSheet() {
    if (sheetEl && sheetEl.isConnected) return sheetEl;
    sheetEl = document.getElementById('pinelabThemeOverrides');
    if (!sheetEl) {
      sheetEl = document.createElement('style');
      sheetEl.id = 'pinelabThemeOverrides';
      sheetEl.textContent = LIGHT_OVERRIDES;
      (document.head || root).appendChild(sheetEl);
    }
    return sheetEl;
  }

  function current() {
    return THEMES[root.getAttribute('data-theme')] ? root.getAttribute('data-theme') : DEFAULT;
  }

  function applyTheme(name, opts) {
    if (!THEMES[name]) name = DEFAULT;
    var t = THEMES[name].tokens, k;
    for (k in t) if (Object.prototype.hasOwnProperty.call(t, k)) {
      root.style.setProperty(k, t[k]);
    }
    root.setAttribute('data-theme', name);
    ensureSheet();
    if (!(opts && opts.persist === false)) write(name);
    applyChartTheme(name);
    syncToggle(name);
    try {
      window.dispatchEvent(new CustomEvent(EVENT, { detail: { theme: name } }));
    } catch (e) {  }
    return name;
  }

  function toggle() {
    return applyTheme(current() === 'dark' ? 'light' : 'dark');
  }

  function pick(fn) { try { var v = fn(); return v || null; } catch (e) { return null; } }

  var SERIES_LIGHT = { '#f5c542': '#7a5200', '#c792ea': '#6a3fa0', '#e040fb': '#a3145e' };
  var SERIES_DARK = (function (m) { var r = {}, k; for (k in m) r[m[k]] = k; return r; })(SERIES_LIGHT);

  function remapSeries(main, name) {
    var map = name === 'light' ? SERIES_LIGHT : SERIES_DARK;
    var res = { panes: 0, scanned: 0, changed: 0 };
    if (!main || typeof main.panes !== 'function') return res;
    var panes;
    try { panes = main.panes() || []; } catch (e) { return res; }
    res.panes = panes.length;
    for (var i = 0; i < panes.length; i++) {
      var list;
      try { list = panes[i].getSeries() || []; } catch (e) { continue; }
      for (var j = 0; j < list.length; j++) {
        var s = list[j], o, patch = null, n, v;
        try { o = s.options() || {}; } catch (e) { continue; }
        res.scanned++;
        for (n = 0; n < 2; n++) {
          var key = n ? 'lineColor' : 'color';
          v = o[key] && String(o[key]).toLowerCase();
          if (v && map[v]) { (patch || (patch = {}))[key] = map[v]; }
        }
        if (patch) { try { s.applyOptions(patch); res.changed++; } catch (e) {} }
      }
    }
    return res;
  }

  function applyChartTheme(name) {
    if (!THEMES[name]) name = current();
    var c = THEMES[name].chart;

    var main = pick(function () { return window.__chart; }) ||
               pick(function () { return chart; });
    var eq   = pick(function () { return equityChart; });
    var cs   = pick(function () { return candleSeries; });
    var vs   = pick(function () { return volumeSeries; });
    var es   = pick(function () { return equitySeries; });

    function chartOpts(logo) {
      return {
        layout: { background: { color: c.background }, textColor: c.textColor,
                  attributionLogo: logo },
        grid: { vertLines: { color: c.grid }, horzLines: { color: c.grid } },
        rightPriceScale: { borderColor: c.border },
        timeScale: { borderColor: c.border }
      };
    }

    var touched = { chart: false, equityChart: false,
                    candleSeries: false, volumeSeries: false, equitySeries: false };

    if (main && main.applyOptions) { main.applyOptions(chartOpts(true));  touched.chart = true; }
    if (eq   && eq.applyOptions)   { eq.applyOptions(chartOpts(false));   touched.equityChart = true; }

    if (cs && cs.applyOptions) {
      cs.applyOptions({
        upColor: c.up, downColor: c.down,
        borderUpColor: c.up, borderDownColor: c.down,
        wickUpColor: c.up, wickDownColor: c.down
      });
      touched.candleSeries = true;
    }
    if (vs && vs.applyOptions) { vs.applyOptions({ color: c.volume });    touched.volumeSeries = true; }
    if (es && es.applyOptions) { es.applyOptions({ color: c.equityLine }); touched.equitySeries = true; }

    touched.series = remapSeries(main, name);

    return touched;
  }

  var SUN = '<svg class="ic" viewBox="0 0 24 24" fill="none" stroke="currentColor" ' +
    'stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">' +
    '<circle cx="12" cy="12" r="4"/><path d="M12 2v2"/><path d="M12 20v2"/>' +
    '<path d="m4.93 4.93 1.41 1.41"/><path d="m17.66 17.66 1.41 1.41"/>' +
    '<path d="M2 12h2"/><path d="M20 12h2"/><path d="m6.34 17.66-1.41 1.41"/>' +
    '<path d="m19.07 4.93-1.41 1.41"/></svg>';
  var MOON = '<svg class="ic" viewBox="0 0 24 24" fill="none" stroke="currentColor" ' +
    'stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">' +
    '<path d="M12 3a6 6 0 0 0 9 9 9 9 0 1 1-9-9z"/></svg>';

  function syncToggle(name) {
    var b = document.getElementById('themeToggleBtn');
    if (!b) return;
    var goingTo = name === 'dark' ? 'light' : 'dark';

    b.innerHTML = (goingTo === 'light' ? SUN : MOON) +
                  '<span>' + THEMES[goingTo].label + '</span>';
    b.title = 'Switch to the ' + THEMES[goingTo].label.toLowerCase() + ' theme';
    b.setAttribute('aria-pressed', name === 'light' ? 'true' : 'false');
  }

  function mountToggle() {
    if (document.getElementById('themeToggleBtn')) return;
    var header = document.querySelector('header');
    if (!header) return;
    var b = document.createElement('button');
    b.id = 'themeToggleBtn';
    b.type = 'button';
    b.setAttribute('aria-label', 'Switch colour theme');
    b.addEventListener('click', toggle);
    var out = document.getElementById('signOutBtn');
    if (out && out.parentNode === header) header.insertBefore(b, out);
    else header.appendChild(b);
    syncToggle(current());
  }

  var initial = read();
  applyTheme(initial, { persist: false });

  function wrap(obj, key) {
    if (!obj || typeof obj[key] !== 'function' || obj[key].__plThemed) return false;
    var orig = obj[key];
    var w = function () {
      var r = orig.apply(this, arguments);

      setTimeout(function () { applyChartTheme(current()); }, 0);
      return r;
    };
    w.__plThemed = true;
    obj[key] = w;
    return true;
  }

  function hookCreators() {
    return {
      ensureEquityChart: wrap(window, 'ensureEquityChart'),
      indicatorToggle: wrap(window.PineIndicators, 'toggle'),
      indicatorTogglePane: wrap(window.PineIndicators, 'togglePane')
    };
  }

  var hooks = null;

  function onReady() {
    mountToggle();
    hooks = hookCreators();
    applyChartTheme(current());
  }
  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', onReady);
  } else {
    onReady();
  }

  window.PLTheme = {
    THEMES: THEMES,
    apply: applyTheme,
    applyChartTheme: applyChartTheme,
    toggle: toggle,
    current: current,
    STORAGE_KEY: KEY,
    EVENT: EVENT,

    hooks: function () { return hooks; }
  };
})();

