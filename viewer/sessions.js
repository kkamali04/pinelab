

(function () {
  const MAX_SESSION_LINES = 60;    

  let chart = null, host = null, canvas = null, ctx = null;
  let bars = [], sessionStarts = [], enabled = true;

  function indexSessions(list) {
    sessionStarts = [];
    let lastDay = null;
    for (const b of list) {
      const d = new Date(b.time * 1000);
      const day = `${d.getFullYear()}-${d.getMonth()}-${d.getDate()}`;
      if (day !== lastDay) { sessionStarts.push(b.time); lastDay = day; }
    }
  }

  function paint() {
    if (!ctx) return;
    const w = host.clientWidth, h = host.clientHeight;
    if (canvas.width !== w || canvas.height !== h) { canvas.width = w; canvas.height = h; }
    ctx.clearRect(0, 0, w, h);
    if (!enabled || !bars.length) return;

    const ts = chart.timeScale();
    const range = ts.getVisibleRange();
    if (!range) return;

    const visible = sessionStarts.filter((t) => t >= range.from && t <= range.to);
    if (visible.length > MAX_SESSION_LINES) return;   

    ctx.strokeStyle = 'rgba(120,123,134,0.35)';
    ctx.lineWidth = 1;
    ctx.setLineDash([3, 3]);
    for (const t of visible) {
      const x = ts.timeToCoordinate(t);
      if (x === null) continue;
      ctx.beginPath(); ctx.moveTo(x + 0.5, 0); ctx.lineTo(x + 0.5, h); ctx.stroke();
    }
    ctx.setLineDash([]);

  }

  window.PineSessions = {
    init(chartObj, hostEl) {
      chart = chartObj; host = hostEl;
      const existing = document.getElementById('sessionLayer');
      if (existing) { canvas = existing; ctx = canvas.getContext('2d'); paint(); return this; }
      canvas = document.createElement('canvas');
      canvas.id = 'sessionLayer';

      Object.assign(canvas.style, {
        position: 'absolute', inset: '0', zIndex: 1, pointerEvents: 'none',
      });
      host.appendChild(canvas);
      ctx = canvas.getContext('2d');
      chart.timeScale().subscribeVisibleTimeRangeChange(paint);
      window.addEventListener('resize', () => setTimeout(paint, 60));
      return this;
    },
    setBars(list) { bars = list || []; indexSessions(bars); paint(); },
    toggle() {
      enabled = !enabled;
      const b = document.getElementById('sessionBtn');
      if (b) b.classList.toggle('active', enabled);
      paint();
      return enabled;
    },
    repaint: paint,
  };
})();
