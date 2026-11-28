

window.PineObjectTree = (function () {
  let host = null;
  let wired = false;

  function row(label, opts) {
    opts = opts || {};
    const r = document.createElement('div');
    r.className = 'ot-row' + (opts.sub ? ' sub' : '');

    const ic = document.createElement('span');
    ic.className = 'ot-ic';
    const want = opts.icon || '';
    if (want.charAt(0) === '#') {
      const svg = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
      svg.setAttribute('class', 'ic');
      svg.setAttribute('aria-hidden', 'true');
      const use = document.createElementNS('http://www.w3.org/2000/svg', 'use');
      use.setAttribute('href', want);
      svg.appendChild(use);
      ic.appendChild(svg);
    } else {
      ic.textContent = want;
    }
    const nm = document.createElement('span');

    nm.className = 'ot-name' + (opts.wrap ? ' ot-wrap' : '');
    nm.textContent = label;
    if (opts.title) r.title = opts.title;
    r.appendChild(ic);
    r.appendChild(nm);
    if (opts.detail) {
      const d = document.createElement('span');
      d.className = 'ot-detail';
      d.textContent = opts.detail;
      r.appendChild(d);
    }
    if (opts.onToggle) {
      const t = document.createElement('button');
      t.className = 'ot-eye';

      t.textContent = '';
      (function (id) {
        const svg = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
        svg.setAttribute('class', 'ic');
        svg.setAttribute('aria-hidden', 'true');
        const use = document.createElementNS('http://www.w3.org/2000/svg', 'use');
        use.setAttribute('href', id);
        svg.appendChild(use);
        t.appendChild(svg);
      })(opts.on ? '#i-eye' : '#i-eye-off');
      t.title = opts.on ? 'Switch off' : 'Switch on';

      t.setAttribute('aria-label', (opts.ariaName || label) + ' visibility');
      t.setAttribute('aria-pressed', opts.on ? 'true' : 'false');
      t.setAttribute('type', 'button');
      t.addEventListener('click', (e) => {
        e.stopPropagation();
        opts.onToggle();

        setTimeout(renderKeepingFocus, 120);
      });
      r.appendChild(t);
    }
    return r;
  }

  const LOCK_BODY = 'M5 11h14a2 2 0 0 1 2 2v7a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-7a2 2 0 0 1 2-2z';
  const LOCK_SHUT = 'M7 11V7a5 5 0 0 1 10 0v4';
  const LOCK_OPEN = 'M7 11V7a5 5 0 0 1 9.9-1';
  function lockIcon(locked) {
    const svg = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
    svg.setAttribute('class', 'ic');
    svg.setAttribute('viewBox', '0 0 24 24');
    svg.setAttribute('aria-hidden', 'true');

    svg.style.width = '12px';
    svg.style.height = '12px';
    for (const d of [LOCK_BODY, locked ? LOCK_SHUT : LOCK_OPEN]) {
      const p = document.createElementNS('http://www.w3.org/2000/svg', 'path');
      p.setAttribute('d', d);
      p.setAttribute('stroke-width', '2');
      p.setAttribute('stroke-linecap', 'round');
      p.setAttribute('stroke-linejoin', 'round');
      svg.appendChild(p);
    }
    return svg;
  }

  const NAMES = {
    trend: 'Trend line', hline: 'Horizontal line', ray: 'Ray',
    rect: 'Rectangle', fib: 'Fib retracement', ruler: 'Measure',
    text: 'Text', long: 'Long position', short: 'Short position',
    vline: 'Vertical line', channel: 'Parallel channel',
    fibext: 'Fib extension',
  };

  const ICONS = {
    trend: '#i-slash', hline: '#i-minus', ray: '#i-arrow-up-right',
    rect: '#i-square', fib: '#i-fib', ruler: '#i-ruler', text: '#i-type',
    long: '#i-trending-up', short: '#i-trending-down', vline: '#i-vline',
    channel: '#i-chevrons-left-right', fibext: '#i-fibext',
  };

  function activeButtons(sel) {
    return [...document.querySelectorAll(sel)];
  }

  function render() {
    if (!host) return;
    host.textContent = '';

    const sym = document.getElementById('symbolSelect');
    const iv = document.getElementById('intervalSelect');
    const style = document.getElementById('styleSelect');
    host.appendChild(row(

      `${sym ? sym.value : '—'} · ${iv && iv.selectedIndex >= 0 ? iv.options[iv.selectedIndex].text : '5m'}`,
      { icon: '#i-chart-column',
        detail: style ? style.options[style.selectedIndex].text : '',
        title: 'The instrument and interval this chart is drawn from.' }));

    if (window.__volumeSeries || document.querySelector('#chartContainer canvas')) {
      host.appendChild(row('Vol', { icon: '#i-audio-waveform', sub: true,
        title: 'Volume, overlaid in the price pane rather than in a pane of its own.' }));
    }

    const ident = window.PineIndicators && typeof window.PineIndicators.seriesIdentity === 'function'
      ? window.PineIndicators.seriesIdentity() : null;
    for (const b of activeButtons('#indBar button[data-ind]')) {
      const on = b.classList.contains('active');
      if (!on) continue;
      const found = ident && ident.overlays.find((o) => o.key === b.dataset.ind);
      host.appendChild(row(found ? found.label : b.textContent.trim(), {
        icon: '#i-spline', sub: true, on,
        detail: found ? 'computed here' : '',
        onToggle: () => window.PineIndicators && window.PineIndicators.toggle(b.dataset.ind),
        title: found
          ? `Overlay drawn on the price pane, over ${found.length} bars. `
          + 'COMPUTED IN THE BROWSER from the bars this chart is drawing - no '
          + 'server was asked for it, so this length is the one the page used '
          + 'rather than one reported back. That is a different kind of fact '
          + 'from the panes below, whose parameters come from a response.'
          : 'Overlay drawn on the price pane. Its length could not be read from '
          + 'the series, so this row names the button rather than the data.' }));
    }
    for (const b of activeButtons('#indBar button[data-pane]')) {
      const on = b.classList.contains('active');
      if (!on) continue;
      const found = ident && ident.panes.find((x) => x.kind === b.dataset.pane);

      host.appendChild(row(found && found.params ? found.label : b.textContent.trim(), {
        icon: '#i-grid-3x3', sub: true, on,
        detail: found && found.params ? 'pane · served' : 'pane · params unread',
        onToggle: () => window.PineIndicators && window.PineIndicators.togglePane(b.dataset.pane),
        title: found && found.params
          ? `Indicator in its own pane below the price. The parameters here are `
            + `the ones the SERVER reported serving for ${found.symbol || 'this symbol'}, `
            + 'not the ones the request asked for - the label is a claim about the '
            + 'data that came back. The Strategy Tester below holds its own RSI '
            + 'length, which is a SEPARATE series and MAY use a different length '
            + '- they are equal whenever someone sets them equal.'
          : 'Indicator in its own pane below the price. Its parameters were not '
          + 'readable from the response, so this row does not state any - a '
          + 'number taken from the request would not be a fact about what is drawn.' }));
    }

    const cmp = document.getElementById('compareBtn');
    if (cmp && cmp.classList.contains('active')) {
      host.appendChild(row(cmp.textContent.replace(/^vs\s*/, ''), {
        icon: '#i-arrow-left-right', sub: true, on: true, detail: '% change',
        title: 'Comparison symbol, rebased to percent change - two instruments at '
             + 'different price levels share no useful axis.' }));
    }

    const ses = document.getElementById('sessionBtn');
    if (ses) {
      host.appendChild(row('Session shading', {
        icon: '#i-sun', sub: true, on: ses.classList.contains('active'),
        onToggle: () => window.PineSessions && window.PineSessions.toggle(),
        title: 'Session opens and the end-of-day flat window.' }));
    }

    const D = window.PineDrawings;
    if (D && typeof D.list === 'function') {
      const shapes = D.list();
      const globallyOff = typeof D.allHidden === 'function' && D.allHidden();
      host.appendChild(row('Drawings', {
        icon: '#i-square-pen',
        detail: globallyOff ? 'ALL HIDDEN' : (shapes.length ? `${shapes.length}` : 'none'),
        title: globallyOff
          ? 'The toolbar eye is hiding every drawing. The per-shape switches '
          + 'below still show their own setting, but nothing is drawn until the '
          + 'toolbar eye is switched back on.'
          : 'Shapes on this symbol. Stored per symbol, in data space, so they '
          + 'stay put when you change interval or zoom.' }));

      const nOfType = {};
      for (const s of shapes) nOfType[s.type] = (nOfType[s.type] || 0) + 1;
      const seenOfType = {};
      for (const sh of shapes) {
        const base = NAMES[sh.type] || sh.type;
        seenOfType[sh.type] = (seenOfType[sh.type] || 0) + 1;
        const aname = nOfType[sh.type] > 1 ? `${base} ${seenOfType[sh.type]}` : base;
        const r = row(base, {
          icon: ICONS[sh.type] || '#i-circle', sub: true,
          on: !sh.hidden, ariaName: aname,
          detail: sh.channel
            ? `${sh.channel.barsInside} bars in`
            : sh.plan && sh.plan.rr != null
            ? `R:R ${sh.plan.rr.toFixed(2)}`
            : (sh.label ? String(sh.label).slice(0, 14) : ''),
          onToggle: () => D.setHidden(sh.id, !sh.hidden),
          title: sh.hidden ? 'Hidden. Switch on to draw it again.'
                           : 'Click the name to select it on the chart.',
        });
        if (sh.selected) r.classList.add('sel');
        if (sh.hidden) r.classList.add('off');
        if (sh.locked) r.classList.add('locked');

        const lk = document.createElement('button');
        lk.className = 'ot-lock';
        lk.type = 'button';

        lk.appendChild(lockIcon(sh.locked));
        lk.setAttribute('aria-label', aname + ' lock');
        lk.setAttribute('aria-pressed', sh.locked ? 'true' : 'false');
        lk.title = sh.locked ? 'Unlock' : 'Lock so it cannot be moved or deleted';
        lk.addEventListener('click', (e) => {
          e.stopPropagation();
          D.setLocked(sh.id, !sh.locked);
        });
        r.appendChild(lk);

        const nameEl = r.querySelector('.ot-name');
        const pick = () => D.select(sh.id);
        nameEl.tabIndex = 0;
        nameEl.setAttribute('role', 'button');
        nameEl.setAttribute('aria-label', 'Select ' + aname + ' on the chart');
        nameEl.addEventListener('click', pick);
        nameEl.addEventListener('keydown', (e) => {
          if (e.key === 'Enter' || e.key === ' ' || e.key === 'Spacebar') {
            e.preventDefault();   
            pick();
          }
        });
        host.appendChild(r);
      }
    }

    if (window.PineGrid && window.PineGrid.panelCount > 0) {
      host.appendChild(row('Extra chart panels', {
        icon: '#i-frame', sub: true, detail: `${window.PineGrid.panelCount}`,
        title: 'Read-only symbol views. Tools and the Strategy Tester act on the '
             + 'main panel only.' }));
    }

    const strat = document.getElementById('strategySelect');
    if (strat && strat.value) {
      const combo = document.querySelector('#comboChips');

      const chosen = strat.options[strat.selectedIndex];
      const stratLabel = (chosen && chosen.textContent.trim()) || strat.value;
      host.appendChild(row(stratLabel, {
        icon: '#i-settings', detail: 'selected',

        title: (combo ? combo.textContent.replace(/\s+/g, ' ').trim().slice(0, 160) + ' '
                      : '')
             + 'Read from the strategy picker, so this is what is SELECTED - not '
             + 'a record of what produced the markers currently drawn. The two '
             + 'part company if the picker is changed without reloading.' }));

      const ex=typeof window.PineExecutedRun==='function' ? window.PineExecutedRun() : null;
      if(ex)host.appendChild(row(ex.name || 'Saved strategy',{
        icon:'#i-play',sub:true,wrap:true,
        detail:(ex.restored?'retained':'executed')+' · '+ex.trades+' trades'+(ex.inputVerified===false?' · input unverified':''),
        title:'The run currently on the chart. Its saved strategy specification and execution receipt are available in History.'
      }));
    }

    if (!host.children.length) {
      const e = document.createElement('div');
      e.className = 'ot-empty';
      e.textContent = 'Nothing on the chart yet.';
      host.appendChild(e);
    }
  }

  function renderKeepingFocus() {
    if (!host) return;
    const active = document.activeElement;
    const keep = active && host.contains(active) && active.getAttribute
      ? active.getAttribute('aria-label') : null;
    render();
    if (!keep) return;
    const again = [...host.querySelectorAll('[aria-label]')]
      .find((n) => n.getAttribute('aria-label') === keep);
    if (again) again.focus();
  }

  return {
    init(el) {

      if (host === el && wired) { render(); return; }
      host = el;
      if (wired) { render(); return; }
      wired = true;
      render();

      let pending = null;
      const schedule = () => {
        if (host.closest('.hidden')) return;         
        clearTimeout(pending);                        
        pending = setTimeout(renderKeepingFocus, 150);
      };
      document.addEventListener('click', schedule, true);
      document.addEventListener('change', schedule, true);

      if (window.PineDrawings && window.PineDrawings.onChange) {
        window.PineDrawings.onChange(schedule);
      }
    },
    render,
  };
})();
