

(function () {
  const HIT_PX = 6;          
  const STORE_KEY = 'pinelab.drawings';

  let chart = null, series = null, host = null, canvas = null, ctx = null;
  let tool = null;           
  let drawings = [];         
  let pending = null;        
  let downAt = null;         
  let selected = -1;
  let draggingStop = -1;
  let draggingWidth = -1;
  let movingShape = -1;        
  let movingAnchor = -1;       
  let grabData = null;         

  let pendingSnapshot = false;
  function snapshotOnce() {
    if (!pendingSnapshot) return;
    pendingSnapshot = false;
    snapshot();
  }

  const watchers = [];
  let notifying = false;
  function notify() {

    if (notifying) return;
    notifying = true;
    try {
      for (const fn of watchers) {

        try { fn(); } catch (e) { console.error('PineDrawings watcher failed:', e); }
      }
    } finally { notifying = false; }
  }

  let nextId = 1;
  let disabled = false;   

  function allocId() {
    if (!Number.isSafeInteger(nextId) || nextId >= Number.MAX_SAFE_INTEGER) {

      let k = 1;
      for (const d of drawings) d.id = k++;
      nextId = k;
      selected = -1;
      save();
    }
    return nextId++;
  }
  function ensureIds() {
    const seen = new Set();
    for (const d of drawings) {
      if (Number.isSafeInteger(d.id) && d.id > 0 && !seen.has(d.id)) {
        seen.add(d.id);
        if (d.id >= nextId) nextId = d.id + 1;
      }
    }
    let repaired = false;
    for (const d of drawings) {

      const bad = !(Number.isSafeInteger(d.id) && d.id > 0);
      if (bad) { d.id = allocId(); seen.add(d.id); repaired = true; }
    }

    const held = new Set();
    for (const d of drawings) {
      if (held.has(d.id)) { d.id = allocId(); repaired = true; }
      held.add(d.id);
    }

    if (repaired) save();
  }

  function mintId() {
    ensureIds();
    return allocId();
  }
  function byId(id) {
    ensureIds();
    return drawings.findIndex((d) => d.id === id);
  }
  let symbol = '';
  let hidden = false;

  const COLOR = '#2962ff';

  function load() {
    try {
      const all = JSON.parse(localStorage.getItem(STORE_KEY) || '{}');
      drawings = all[symbol] || [];
    } catch (e) { drawings = []; }
  }
  function save() {
    try {
      const all = JSON.parse(localStorage.getItem(STORE_KEY) || '{}');
      all[symbol] = drawings;
      localStorage.setItem(STORE_KEY, JSON.stringify(all));
    } catch (e) {  }
  }

  function toXY(pt) {
    const x = chart.timeScale().timeToCoordinate(pt.time);
    const y = series.priceToCoordinate(pt.price);
    return (x === null || y === null) ? null : { x, y };
  }
  function toData(x, y) {
    const time = chart.timeScale().coordinateToTime(x);
    const price = series.coordinateToPrice(y);
    return (time === null || price === null) ? null : { time, price };
  }

  function positionLevels(d) {
    const entry = d.pts[0].price;
    const target = d.pts[1].price;
    const reward = target - entry;
    const stop = entry - reward * (d.stopFrac == null ? 0.5 : d.stopFrac);
    return { entry, target, stop, reward, risk: entry - stop };
  }

  function channelOffset(d) {

    if (d.offset != null && Number.isFinite(d.offset) && d.offset > 0) return d.offset;

    const key = `${barIndex.length}|${d.pts[0].time}|${d.pts[0].price}`
              + `|${d.pts[1].time}|${d.pts[1].price}`;
    if (d.autoOffset != null && d.autoKey === key) return d.autoOffset;

    const [p0, p1] = d.pts;
    const lo = Math.min(p0.time, p1.time), hi = Math.max(p0.time, p1.time);
    const span = p1.time - p0.time;
    let worst = 0;

    if (span !== 0) {
      for (const bar of barIndex) {
        if (bar.time < lo || bar.time > hi) continue;
        
        const onLine = p0.price + (p1.price - p0.price) * ((bar.time - p0.time) / span);
        worst = Math.max(worst, Math.abs(bar.high - onLine), Math.abs(bar.low - onLine));
      }
    }

    let out = worst;
    if (!(out > 0)) {
      const scale = Math.max(Math.abs(p0.price), Math.abs(p1.price),
                             Math.abs(p1.price - p0.price));
      out = scale > 0 ? scale * 0.01 : 1;
    }
    d.autoOffset = out;
    d.autoKey = key;
    return out;
  }

  function drawChannel(d, a, b) {
    const off = channelOffset(d);
    const yUp0 = series.priceToCoordinate(d.pts[0].price + off);
    const yUp1 = series.priceToCoordinate(d.pts[1].price + off);
    const yDn0 = series.priceToCoordinate(d.pts[0].price - off);
    const yDn1 = series.priceToCoordinate(d.pts[1].price - off);
    if (yUp0 === null || yUp1 === null || yDn0 === null || yDn1 === null) return;
    
    ctx.save();
    ctx.fillStyle = (d.color || COLOR) + '1a';
    ctx.beginPath();
    ctx.moveTo(a.x, yUp0); ctx.lineTo(b.x, yUp1);
    ctx.lineTo(b.x, yDn1); ctx.lineTo(a.x, yDn0);
    ctx.closePath();
    ctx.fill();
    ctx.restore();
    
    ctx.moveTo(a.x, a.y);   ctx.lineTo(b.x, b.y);
    ctx.moveTo(a.x, yUp0);  ctx.lineTo(b.x, yUp1);
    ctx.moveTo(a.x, yDn0);  ctx.lineTo(b.x, yDn1);
    
    const mx = (a.x + b.x) / 2, my = (yUp0 + yUp1) / 2;
    ctx.stroke();
    ctx.beginPath();
    ctx.save();
    ctx.fillStyle = d.color || COLOR;
    ctx.strokeStyle = '#0f0f0f';
    ctx.lineWidth = 1.5;
    ctx.arc(mx, my, 5, 0, Math.PI * 2);
    ctx.fill(); ctx.stroke();
    ctx.restore();
    ctx.beginPath();
  }

  function channelHandleAt(x, y) {
    for (let i = drawings.length - 1; i >= 0; i--) {
      const d = drawings[i];
      if (d.hidden || d.locked || d.type !== 'channel') continue;
      const a = toXY(d.pts[0]), b = d.pts[1] ? toXY(d.pts[1]) : null;
      if (!a || !b) continue;
      const off = channelOffset(d);
      const y0 = series.priceToCoordinate(d.pts[0].price + off);
      const y1 = series.priceToCoordinate(d.pts[1].price + off);
      if (y0 === null || y1 === null) continue;
      if (Math.abs(x - (a.x + b.x) / 2) <= 9 && Math.abs(y - (y0 + y1) / 2) <= 9) return i;
    }
    return -1;
  }

  function stopHandleAt(x, y) {
    for (let i = drawings.length - 1; i >= 0; i--) {
      const d = drawings[i];
      if (d.hidden || d.locked || (d.type !== 'long' && d.type !== 'short')) continue;
      const a = toXY(d.pts[0]), b = d.pts[1] ? toXY(d.pts[1]) : null;
      if (!a || !b) continue;
      const yStop = series.priceToCoordinate(positionLevels(d).stop);
      if (yStop === null) continue;
      const hx = Math.min(a.x, b.x) + 10;
      if (Math.abs(x - hx) <= 9 && Math.abs(y - yStop) <= 9) return i;
    }
    return -1;
  }

  function drawPosition(d, a, b) {
    const L = positionLevels(d);
    const yFor = (price) => {
      const c = series.priceToCoordinate(price);
      return c === null ? null : c;
    };
    const yStop = yFor(L.stop);
    if (yStop === null) return;
    const x0 = Math.min(a.x, b.x), x1 = Math.max(a.x, b.x);
    const wBox = Math.max(4, x1 - x0);

    ctx.fillStyle = 'rgba(8,153,129,0.16)';
    ctx.fillRect(x0, Math.min(a.y, b.y), wBox, Math.abs(b.y - a.y));
    
    ctx.fillStyle = 'rgba(242,54,69,0.16)';
    ctx.fillRect(x0, Math.min(a.y, yStop), wBox, Math.abs(yStop - a.y));

    const line = (y, colour) => {
      ctx.save();
      ctx.strokeStyle = colour;
      ctx.lineWidth = 1;
      ctx.beginPath();
      ctx.moveTo(x0, y); ctx.lineTo(x1, y);
      ctx.stroke();
      ctx.restore();
    };
    line(a.y, '#b2b5be');            
    line(b.y, '#089981');            
    line(yStop, '#f23645');          

    const rr = L.risk !== 0 ? Math.abs(L.reward / L.risk) : 0;
    const pct = (v) => (L.entry ? (100 * v / L.entry) : 0);
    const fmt = (v) => v.toFixed(2);
    ctx.save();
    ctx.font = '11px -apple-system, "Segoe UI", Roboto, Arial, sans-serif';
    ctx.textBaseline = 'middle';
    const label = (y, text, colour) => {
      ctx.fillStyle = colour;
      ctx.fillText(text, x1 + 6, y);
    };

    label(b.y, `Target ${fmt(L.target)}  +${fmt(Math.abs(pct(L.reward)))}%`, '#089981');
    label(a.y, `Entry ${fmt(L.entry)}`, '#b2b5be');
    label(yStop, `Stop ${fmt(L.stop)}  −${fmt(Math.abs(pct(L.risk)))}%`, '#f23645');
    ctx.fillStyle = d.type === 'long' ? '#089981' : '#f23645';
    ctx.font = 'bold 12px -apple-system, "Segoe UI", Roboto, Arial, sans-serif';
    ctx.fillText(`${d.type === 'long' ? 'LONG' : 'SHORT'}  R:R ${rr.toFixed(2)}`,
                 x0 + 4, Math.min(a.y, b.y, yStop) - 8);
    ctx.restore();

    ctx.save();
    ctx.fillStyle = '#f23645';
    ctx.strokeStyle = '#0f0f0f';
    ctx.lineWidth = 1.5;
    ctx.beginPath();
    ctx.arc(x0 + 10, yStop, 5, 0, Math.PI * 2);
    ctx.fill();
    ctx.stroke();
    ctx.restore();
  }

  function paint() {
    if (!ctx) return;
    const w = host.clientWidth, h = host.clientHeight;
    if (canvas.width !== w || canvas.height !== h) { canvas.width = w; canvas.height = h; }
    ctx.clearRect(0, 0, w, h);
    if (hidden) return;
    const list = pending ? drawings.concat([pending]) : drawings;
    list.forEach((d, i) => {

      if (d.hidden) return;
      const a = toXY(d.pts[0]);
      const b = d.pts[1] ? toXY(d.pts[1]) : null;
      if (!a) return;
      ctx.strokeStyle = d.color || COLOR;
      ctx.fillStyle = (d.color || COLOR) + '22';
      ctx.lineWidth = i === selected ? 2.5 : 1.5;
      ctx.beginPath();
      if (d.type === 'hline') {
        ctx.moveTo(0, a.y); ctx.lineTo(w, a.y);
      } else if (b && d.type === 'trend') {
        ctx.moveTo(a.x, a.y); ctx.lineTo(b.x, b.y);
      } else if (b && d.type === 'ray') {
        
        const e = rayEnd(a, b, w, h);
        ctx.moveTo(a.x, a.y); ctx.lineTo(e.x, e.y);
      } else if (b && d.type === 'fib') {
        drawFib(d, a, b);
      } else if (b && d.type === 'fibext') {
        drawFib(d, a, b);
      } else if (b && d.type === 'ruler') {
        drawRuler(d, a, b);
      } else if (d.type === 'text') {
        ctx.font = '12px -apple-system, "Segoe UI", Roboto, Arial, sans-serif';
        ctx.fillStyle = d.color || COLOR;
        ctx.fillText(d.label || 'text', a.x + 5, a.y - 4);
      } else if (b && d.type === 'rect') {
        ctx.rect(Math.min(a.x, b.x), Math.min(a.y, b.y),
                 Math.abs(b.x - a.x), Math.abs(b.y - a.y));
        ctx.fill();
      } else if (b && (d.type === 'long' || d.type === 'short')) {
        drawPosition(d, a, b);
      } else if (d.type === 'vline') {

        ctx.setLineDash([4, 3]);
        ctx.moveTo(a.x, 0); ctx.lineTo(a.x, h);
        ctx.stroke();
        ctx.setLineDash([]);
        ctx.beginPath();
      } else if (b && d.type === 'channel') {
        drawChannel(d, a, b);
      }
      ctx.stroke();
      
      if (i === selected) {
        for (const p of [a, b]) {
          if (!p) continue;
          ctx.fillStyle = '#fff';
          ctx.beginPath(); ctx.arc(p.x, p.y, 3.5, 0, Math.PI * 2); ctx.fill();
        }
      }
    });
  }

  const FIB = [0, 0.236, 0.382, 0.5, 0.618, 0.786, 1];
  let barIndex = [];        
  let barTimes = [];
  let magnet = false;

  const FIB_EXT = [1, 1.272, 1.414, 1.618, 2, 2.618];

  const FIB_SPEC = {
    fib:    { levels: FIB,     mode: 'span'   },
    fibext: { levels: FIB_EXT, mode: 'extend' },
  };

  function rayEnd(a, b, w, h) {
    const dx = b.x - a.x, dy = b.y - a.y;
    if (dx === 0) return { x: a.x, y: dy > 0 ? h : 0 };
    return { x: w, y: a.y + dy * ((w - a.x) / dx) };
  }

  function fibGeometry(d, a, b) {
    const spec = FIB_SPEC[d.type];
    if (!spec) return { from: a.x, to: a.x, rails: [] };
    const levels = spec.levels, mode = spec.mode;
    const x0 = Math.min(a.x, b.x), x1 = Math.max(a.x, b.x);
    const xEnd = b.x;
    const p0 = d.pts[0].price, p1 = d.pts[1].price;
    const from = mode === 'extend' ? xEnd : x0;
    const to = mode === 'extend' ? xEnd + 160 : Math.max(x1, x0 + 70);
    const rails = [];
    for (const lv of levels) {
      const price = p0 + (p1 - p0) * lv;
      const y = series.priceToCoordinate(price);
      if (y === null) continue;
      rails.push({ lv, price, y });
    }
    return { from, to, rails };
  }

  function drawFib(d, a, b) {
    const g = fibGeometry(d, a, b);
    ctx.save();
    ctx.font = '10px ui-monospace, Consolas, monospace';
    for (const r of g.rails) {
      ctx.strokeStyle = (r.lv === 0 || r.lv === 1)
        ? 'rgba(41,98,255,0.85)' : 'rgba(41,98,255,0.45)';
      ctx.beginPath();
      ctx.moveTo(g.from, r.y); ctx.lineTo(g.to, r.y); ctx.stroke();
      ctx.fillStyle = 'rgba(219,219,219,0.85)';
      ctx.fillText((r.lv * 100).toFixed(1) + '%  ' + r.price.toFixed(2),
                   g.from + 4, r.y - 3);
    }
    ctx.restore();
  }

  function barsBetween(t0, t1) {
    if (!barTimes.length) return null;
    const lo = Math.min(t0, t1), hi = Math.max(t0, t1);
    let n = 0;
    for (const t of barTimes) if (t >= lo && t <= hi) n++;
    return n ? n - 1 : 0;
  }

  function drawRuler(d, a, b) {
    const p0 = d.pts[0].price, p1 = d.pts[1].price;
    const dp = p1 - p0;
    const pc = p0 ? (100 * dp / p0) : 0;
    const up = dp >= 0;
    ctx.save();
    ctx.fillStyle = up ? 'rgba(8,153,129,0.16)' : 'rgba(242,54,69,0.16)';
    ctx.fillRect(Math.min(a.x, b.x), Math.min(a.y, b.y),
                 Math.abs(b.x - a.x), Math.abs(b.y - a.y));
    const bars = barsBetween(d.pts[0].time, d.pts[1].time);
    const sign = up ? '+' : '\u2212';
    let txt = sign + Math.abs(dp).toFixed(2) + '  (' + sign + Math.abs(pc).toFixed(2) + '%)';
    if (bars != null) txt += '  ' + bars + ' bars';
    ctx.font = '11px -apple-system, "Segoe UI", Roboto, Arial, sans-serif';
    const mx = (a.x + b.x) / 2, my = Math.min(a.y, b.y) - 6;
    const wt = ctx.measureText(txt).width;
    ctx.fillStyle = 'rgba(15,15,15,0.88)';
    ctx.fillRect(mx - wt / 2 - 5, my - 14, wt + 10, 18);
    ctx.fillStyle = up ? '#089981' : '#f23645';
    ctx.fillText(txt, mx - wt / 2, my);
    ctx.restore();
  }

  function snap(pt) {
    if (!magnet || !barIndex.length) return pt;
    let best = null, bd = Infinity;
    for (const b of barIndex) {
      const d = Math.abs(b.time - pt.time);
      if (d < bd) { bd = d; best = b; }
    }
    if (!best) return pt;
    let price = best.close, pd = Math.abs(best.close - pt.price);
    for (const v of [best.open, best.high, best.low]) {
      const d = Math.abs(v - pt.price);
      if (d < pd) { pd = d; price = v; }
    }
    return { time: best.time, price };
  }

  function distToSegment(px, py, a, b) {
    const dx = b.x - a.x, dy = b.y - a.y;
    const len2 = dx * dx + dy * dy;
    if (!len2) return Math.hypot(px - a.x, py - a.y);
    let t = ((px - a.x) * dx + (py - a.y) * dy) / len2;
    t = Math.max(0, Math.min(1, t));
    return Math.hypot(px - (a.x + t * dx), py - (a.y + t * dy));
  }

  function setStatusLocked() {
    const el = document.getElementById('statusLine');
    if (el) {
      const was = el.textContent;
      el.textContent = 'that drawing is locked - unlock it in the Object Tree first';
      setTimeout(() => { if (el.textContent.startsWith('that drawing is locked')) el.textContent = was; }, 2600);
    }
  }

  function anchorAt(d, x, y) {
    for (let k = 0; k < d.pts.length; k++) {
      const p = toXY(d.pts[k]);
      if (p && Math.abs(x - p.x) <= HIT_PX && Math.abs(y - p.y) <= HIT_PX) return k;
    }
    return -1;
  }

  function hitTest(x, y) {
    for (let i = drawings.length - 1; i >= 0; i--) {   
      const d = drawings[i];

      if (d.hidden) continue;
      const a = toXY(d.pts[0]);
      if (!a) continue;
      if (d.type === 'hline' && Math.abs(y - a.y) <= HIT_PX) return i;
      if (d.type === 'vline' && Math.abs(x - a.x) <= HIT_PX) return i;
      if (d.type === 'text' && Math.abs(x - a.x) < 70 && Math.abs(y - a.y) < 14) return i;
      const b = d.pts[1] ? toXY(d.pts[1]) : null;
      if (!b) continue;
      if (d.type === 'long' || d.type === 'short') {

        const yStop = series.priceToCoordinate(positionLevels(d).stop);
        const ys = [a.y, b.y, yStop === null ? a.y : yStop];
        if (x >= Math.min(a.x, b.x) - HIT_PX && x <= Math.max(a.x, b.x) + HIT_PX
            && y >= Math.min(...ys) - HIT_PX && y <= Math.max(...ys) + HIT_PX) return i;
        continue;
      }
      if (d.type === 'trend' && distToSegment(x, y, a, b) <= HIT_PX) return i;
      if (d.type === 'ray') {
        
        const e = rayEnd(a, b, canvas.width, canvas.height);
        if (distToSegment(x, y, a, e) <= HIT_PX) return i;
      }
      if (d.type === 'channel' && d.pts[1]) {

        const off = channelOffset(d);
        const xa = Math.min(a.x, b.x), xb = Math.max(a.x, b.x);
        if (x >= xa - HIT_PX && x <= xb + HIT_PX) {
          const t = (b.x === a.x) ? 0 : (x - a.x) / (b.x - a.x);
          const baseP = d.pts[0].price + (d.pts[1].price - d.pts[0].price) * t;
          const yUp = series.priceToCoordinate(baseP + off);
          const yDn = series.priceToCoordinate(baseP - off);
          if (yUp !== null && yDn !== null
              && y >= Math.min(yUp, yDn) - HIT_PX
              && y <= Math.max(yUp, yDn) + HIT_PX) return i;
        }
      }
      if (d.type === 'fib' || d.type === 'fibext') {

        const g = fibGeometry(d, a, b);
        if (x >= g.from - HIT_PX && x <= g.to + HIT_PX) {
          for (const r of g.rails) if (Math.abs(y - r.y) <= HIT_PX) return i;
        }
      }
      if (d.type === 'ruler') {
        const fx0 = Math.min(a.x, b.x), fx1 = Math.max(a.x, b.x);
        const fy0 = Math.min(a.y, b.y), fy1 = Math.max(a.y, b.y);
        if (x >= fx0 - HIT_PX && x <= fx1 + HIT_PX
            && y >= fy0 - HIT_PX && y <= fy1 + HIT_PX) return i;
      }
      if (d.type === 'rect') {
        const x0 = Math.min(a.x, b.x), x1 = Math.max(a.x, b.x);
        const y0 = Math.min(a.y, b.y), y1 = Math.max(a.y, b.y);

        if (x >= x0 - HIT_PX && x <= x1 + HIT_PX
            && y >= y0 - HIT_PX && y <= y1 + HIT_PX) return i;
        const nearV = (Math.abs(x - x0) <= HIT_PX || Math.abs(x - x1) <= HIT_PX) && y >= y0 - HIT_PX && y <= y1 + HIT_PX;
        const nearH = (Math.abs(y - y0) <= HIT_PX || Math.abs(y - y1) <= HIT_PX) && x >= x0 - HIT_PX && x <= x1 + HIT_PX;
        if (nearV || nearH) return i;
      }
    }
    return -1;
  }

  function onDown(ev) {
    const r = canvas.getBoundingClientRect();
    const x = ev.clientX - r.left, y = ev.clientY - r.top;
    if (!tool) {
      selected = hitTest(x, y);

      paint();
      return;
    }
    let pt = toData(x, y);
    if (!pt) return;
    pt = snap(pt);
    if (tool === 'text') {
      const label = window.prompt('Label:', '');
      if (label) {
        snapshot();
        drawings.push({ id: mintId(), type: 'text', pts: [pt], color: COLOR, label: label });
        notify();
      }
      setTool(null); save(); paint();
      return;
    }
    if (tool === 'hline' || tool === 'vline') {
      snapshot();
      drawings.push({ id: mintId(), type: tool, pts: [pt], color: COLOR });
      notify();
      setTool(null); save(); paint();
      return;
    }

    if (pending && pending.awaitSecond) {
      pending.pts[1] = pt;
      finishPending();
      return;
    }
    pending = { type: tool, pts: [pt, pt], color: COLOR };
    downAt = { x: ev.clientX, y: ev.clientY };
  }
  function onMove(ev) {
    const r = canvas.getBoundingClientRect();
    if (movingShape >= 0) {
      const d = drawings[movingShape];
      const now = toData(ev.clientX - r.left, ev.clientY - r.top);
      if (d && now && grabData) {
        if (movingAnchor >= 0) {
          
          snapshotOnce();
          d.pts[movingAnchor] = snap(now);
        } else {

          const dt = now.time - grabData.time;
          const dp = now.price - grabData.price;
          
          if (dt !== 0 || dp !== 0) snapshotOnce();
          for (const pt of d.pts) { pt.time += dt; pt.price += dp; }
          grabData = now;
        }
        
        if (d.autoKey != null) d.autoKey = null;

        paint();
      }
      return;
    }
    if (draggingWidth >= 0) {
      const d = drawings[draggingWidth];
      const pt = toData(ev.clientX - r.left, ev.clientY - r.top);
      if (d && pt) {

        const mid = (d.pts[0].price + d.pts[1].price) / 2;
        const off = Math.abs(pt.price - mid);
        if (Number.isFinite(off) && off > 0) {
          snapshotOnce();
          d.offset = off;
          d.autoOffset = null;   
          save(); paint();
        }
      }
      return;
    }
    if (draggingStop >= 0) {
      const d = drawings[draggingStop];
      const pt = toData(ev.clientX - r.left, ev.clientY - r.top);
      if (d && pt) {
        const reward = d.pts[1].price - d.pts[0].price;
        if (Math.abs(reward) > 1e-9) {

          const frac = (d.pts[0].price - pt.price) / reward;

          if (Number.isFinite(frac) && frac > 0.02) {
            d.stopFrac = frac;
            save(); paint();
          }
        }
      }
      return;
    }
    if (!pending) return;
    const pt = toData(ev.clientX - r.left, ev.clientY - r.top);
    if (pt) { pending.pts[1] = snap(pt); paint(); }
  }
  function onUp(ev) {
    if (movingShape >= 0) {
      movingShape = -1; movingAnchor = -1; grabData = null;
      pendingSnapshot = false;
      save();          
      notify();
      return;
    }
    if (draggingWidth >= 0) { draggingWidth = -1; pendingSnapshot = false; notify(); return; }
    if (draggingStop >= 0) { draggingStop = -1; pendingSnapshot = false; notify(); return; }
    if (!pending || pending.awaitSecond) return;

    if (ev && ev.type === 'pointerup' && downAt
        && Math.hypot(ev.clientX - downAt.x, ev.clientY - downAt.y) < 4) {
      pending.awaitSecond = true;
      return;
    }
    finishPending();
  }
  function finishPending() {
    delete pending.awaitSecond;
    snapshot();
    pending.id = mintId();
    drawings.push(pending);
    pending = null;
    downAt = null;

    setTool(null); save(); paint(); notify();
  }

  function setTool(t) {

    if (disabled && t) return;
    if (pending && pending.awaitSecond) { pending = null; downAt = null; }   
    tool = t;

    canvas.style.pointerEvents = t ? 'auto' : 'none';
    canvas.style.cursor = t ? 'crosshair' : 'default';
    document.querySelectorAll('#drawBar button[data-tool]').forEach((b) => {
      b.classList.toggle('active', b.dataset.tool === t);
    });
  }

  const undoStack = [];
  const redoStack = [];
  const MAX_UNDO = 50;

  function snapshot() {
    undoStack.push(JSON.stringify(drawings));
    if (undoStack.length > MAX_UNDO) undoStack.shift();
    redoStack.length = 0;      
    updateUndoButtons();
  }
  function undo() {
    if (!undoStack.length) return;
    redoStack.push(JSON.stringify(drawings));
    drawings = JSON.parse(undoStack.pop());
    selected = -1; save(); paint(); updateUndoButtons(); notify();
  }
  function redo() {
    if (!redoStack.length) return;
    undoStack.push(JSON.stringify(drawings));
    drawings = JSON.parse(redoStack.pop());
    selected = -1; save(); paint(); updateUndoButtons(); notify();
  }
  function updateUndoButtons() {
    const u = document.getElementById('undoBtn');
    const r = document.getElementById('redoBtn');
    if (u) u.disabled = !undoStack.length;
    if (r) r.disabled = !redoStack.length;
  }

  window.PineDrawings = {
    init(chartObj, seriesObj, hostEl) {
      chart = chartObj; series = seriesObj; host = hostEl;

      const existing = document.getElementById('drawLayer');
      if (existing) { canvas = existing; ctx = canvas.getContext('2d'); paint(); return this; }
      canvas = document.createElement('canvas');
      canvas.id = 'drawLayer';
      Object.assign(canvas.style, {
        position: 'absolute', inset: '0', zIndex: 2, pointerEvents: 'none',
      });
      host.appendChild(canvas);
      ctx = canvas.getContext('2d');

      canvas.style.touchAction = 'none';
      canvas.addEventListener('pointerdown', (ev) => {
        try { canvas.setPointerCapture(ev.pointerId); } catch (e) {}
        onDown(ev);
      });
      window.addEventListener('pointermove', onMove);
      window.addEventListener('pointerup', onUp);

      window.addEventListener('pointercancel', onUp);

      host.addEventListener('pointerdown', (ev) => {
        if (tool) return;                       
        const r = canvas.getBoundingClientRect();
        const x = ev.clientX - r.left, y = ev.clientY - r.top;
        const stopGrab = stopHandleAt(x, y);
        const chanGrab = stopGrab < 0 ? channelHandleAt(x, y) : -1;
        if (stopGrab < 0 && chanGrab < 0) return;   
        ev.preventDefault();
        ev.stopPropagation();
        selected = stopGrab >= 0 ? stopGrab : chanGrab;
        if (stopGrab >= 0) draggingStop = stopGrab; else draggingWidth = chanGrab;
        pendingSnapshot = true;     
        paint();
      }, true);

      host.addEventListener('pointerdown', (ev) => {
        if (tool || !drawings.length) return;
        const r = canvas.getBoundingClientRect();
        const x = ev.clientX - r.left, y = ev.clientY - r.top;
        const i = hitTest(x, y);
        if (i !== selected) { selected = i; paint(); }
        if (i < 0 || drawings[i].locked) return;

        movingAnchor = anchorAt(drawings[i], x, y);
        movingShape = i;
        grabData = toData(x, y);
        if (!grabData) { movingShape = -1; return; }
        pendingSnapshot = true;     
        ev.preventDefault();
        ev.stopPropagation();
      }, true);
      document.addEventListener('keydown', (ev) => {
        if (ev.key === 'Escape') { pending = null; setTool(null); paint(); }
        if ((ev.key === 'Delete' || ev.key === 'Backspace') && selected >= 0) {

          if (drawings[selected] && drawings[selected].locked) {
            setStatusLocked();
          } else {
            snapshot();
            drawings.splice(selected, 1); selected = -1; save(); paint();
          }
        }
        
        if ((ev.ctrlKey || ev.metaKey) && ev.key.toLowerCase() === 'z') {
          ev.preventDefault();
          if (ev.shiftKey) redo(); else undo();
        }
      });

      chart.timeScale().subscribeVisibleTimeRangeChange(paint);
      window.addEventListener('resize', () => setTimeout(paint, 60));
      return this;
    },

    setSymbol(sym) { pending = null; downAt = null; symbol = sym; selected = -1; load(); paint(); notify(); },
    setBars(list) {
      barIndex = list || [];
      barTimes = barIndex.map(function (b) { return b.time; });
      paint();
    },
    toggleMagnet() {
      magnet = !magnet;
      const mb = document.getElementById('magnetBtn');
      if (mb) mb.classList.toggle('active', magnet);
      return magnet;
    },

    setAllHidden(v) {
      
      if (disabled && !v) return hidden;
      hidden = !!v; paint(); notify(); return hidden;
    },

    setDisabled(v) {

      if (v) setTool(null);
      disabled = !!v;
      if (disabled) { hidden = true; paint(); notify(); }
      return disabled;
    },
    isDisabled() { return disabled; },
    toggleHide() {

      if (disabled) return hidden;
      hidden = !hidden;
      const hb = document.getElementById('hideBtn');
      if (hb) hb.classList.toggle('active', hidden);
      paint();
      notify();
      return hidden;
    },
    setTool,
    clearAll() { snapshot(); drawings = []; selected = -1; save(); paint(); notify(); },

    count() { return drawings.length; },

    hitTestAt(x, y) {
      const i = hitTest(x, y);
      return i < 0 ? null : drawings[i].id;
    },
    handleXY(id) {
      const i = byId(id);
      if (i < 0) return null;
      const d = drawings[i];
      if (d.type === 'channel' && d.pts[1]) {
        const a = toXY(d.pts[0]), b = toXY(d.pts[1]);
        if (!a || !b) return null;
        const off = channelOffset(d);
        const y0 = series.priceToCoordinate(d.pts[0].price + off);
        const y1 = series.priceToCoordinate(d.pts[1].price + off);
        if (y0 === null || y1 === null) return null;
        return { x: (a.x + b.x) / 2, y: (y0 + y1) / 2 };
      }
      if (d.type !== 'long' && d.type !== 'short') return null;
      const a = toXY(d.pts[0]), b = d.pts[1] ? toXY(d.pts[1]) : null;
      if (!a || !b) return null;
      const y = series.priceToCoordinate(positionLevels(d).stop);
      if (y === null) return null;
      return { x: Math.min(a.x, b.x) + 10, y };
    },
    onChange(fn) {
      if (typeof fn !== 'function') return () => {};
      if (watchers.indexOf(fn) === -1) watchers.push(fn);
      return () => {
        const i = watchers.indexOf(fn);
        if (i >= 0) watchers.splice(i, 1);
      };
    },

    list() {
      ensureIds();
      return drawings.map((d, i) => ({
        id: d.id,
        i,
        type: d.type,
        label: d.label || null,
        hidden: !!d.hidden,
        locked: !!d.locked,

        geo: d.pts.map((pt) => `${Math.round(pt.time)}:${pt.price.toFixed(4)}`).join('|'),
        selected: i === selected,

        channel: d.type === 'channel' && d.pts[1] ? (() => {
          const off = channelOffset(d);
          const [p0, p1] = d.pts;
          const span = p1.time - p0.time;
          let inside = 0, outside = 0;
          const lo = Math.min(p0.time, p1.time), hi = Math.max(p0.time, p1.time);
          for (const bar of barIndex) {
            if (bar.time < lo || bar.time > hi) continue;
            const onLine = span === 0 ? p0.price
              : p0.price + (p1.price - p0.price) * ((bar.time - p0.time) / span);
            const within = bar.high <= onLine + off + 1e-9
                        && bar.low  >= onLine - off - 1e-9;
            if (within) inside++; else outside++;
          }
          return { offset: off, barsInside: inside, barsOutside: outside,
                   userSet: d.offset != null };
        })() : null,
        plan: (d.type === 'long' || d.type === 'short') ? (() => {
          const L = positionLevels(d);
          return {
            entry: L.entry, target: L.target, stop: L.stop,
            reward: L.reward, risk: L.risk,
            rr: L.risk !== 0 ? Math.abs(L.reward / L.risk) : null,
          };
        })() : null,
      }));
    },

    allHidden() { return hidden; },
    setLocked(id, v) {
      const i = byId(id);
      if (i < 0) return;
      if (!!drawings[i].locked === !!v) return;
      drawings[i].locked = !!v;
      if (drawings[i].locked && selected === i) selected = -1;
      save(); paint(); notify();
    },
    setHidden(id, v) {
      const i = byId(id);
      if (i < 0) return;                       
      if (!!drawings[i].hidden === !!v) return; 
      drawings[i].hidden = !!v;
      if (drawings[i].hidden && selected === i) selected = -1;
      save(); paint(); notify();
    },
    select(id) {
      if (id === -1 || id == null) {
        if (selected === -1) return;
        selected = -1; paint(); notify(); return;
      }
      const i = byId(id);
      if (i < 0 || drawings[i].hidden || selected === i) return;
      selected = i;
      paint(); notify();
    },
    remove(id) {
      const i = byId(id);
      if (i < 0) return;          
      snapshot();                 
      drawings.splice(i, 1);
      selected = -1;
      save(); paint(); notify();
    },
    undo, redo,
    repaint: paint,
  };
})();
