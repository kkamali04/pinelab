// Pine Lab Scanner — leaderboard over the `runs` table. One row per symbol.
// Talks to server.py's /api/scanner (read-only against pine-lab.db).

const el = (id) => document.getElementById(id);
const statusLine = el('statusLine');
const banner = el('banner');
const note = el('note');
const rowsBody = el('rows');
const grid = document.querySelector('main table');
const fStrategy = el('fStrategy');
const fEngine = el('fEngine');
const fWindow = el('fWindow');
const fMinTrades = el('fMinTrades');

// Server already sorts by share_ge2 desc (the metric this project judges on) -
// this is just the default the client renders with before any header click.
let sortKey = 'share_ge2';
let sortDir = -1;
let rows = [];
// The filter block the server echoed back on the last successful load. The
// empty-state sentence names the exact slice that came back empty, so keep it.
let filters = null;

function showBanner(msg) {
  banner.textContent = msg;
  banner.classList.add('show');
}

function hideBanner() {
  banner.textContent = '';
  banner.classList.remove('show');
}

// The table body is the only thing the user is looking at, so every outcome
// writes into it - data, "nothing matched", or "the service is broken". A blank
// body with no sentence is never a legal state of this page.
function showMessage(headline, why, isError) {
  rowsBody.innerHTML = '';
  // A message has no columns, so the table drops its 900px column grid while it
  // is showing one. Without this the sentence is laid out at 900px and the phone
  // only ever sees the first half of it.
  grid.classList.add('msgmode');
  const tr = document.createElement('tr');
  tr.className = 'msgrow';
  const td = document.createElement('td');
  td.className = isError ? 'msg err' : 'msg';
  td.colSpan = document.querySelectorAll('th[data-key]').length;
  const box = document.createElement('div');
  box.className = 'msgbox';
  box.textContent = headline;
  if (why) {
    const span = document.createElement('span');
    span.className = 'why';
    span.textContent = why;
    box.appendChild(span);
  }
  td.appendChild(box);
  tr.appendChild(td);
  rowsBody.appendChild(tr);
}

// A failure is not the same event as an empty result, and the user has to be
// able to tell them apart: one means "look elsewhere in the data", the other
// means "the service is down". Separate sentences, deliberately.
function showFailure(headline, why) {
  showBanner(headline);
  showMessage(headline, why, true);
  statusLine.textContent = 'error';
}

function pct(x) {
  return x == null ? '—' : `${(x * 100).toFixed(0)}%`;
}

function fillSelect(sel, options, chosen) {
  sel.innerHTML = '';
  for (const o of options) {
    const opt = document.createElement('option');
    opt.value = o; opt.textContent = o;
    if (o === chosen) opt.selected = true;
    sel.appendChild(opt);
  }
}

function tagClass(consistency) {
  return consistency === 'N/A' ? 'NA' : consistency;
}

function sortRows() {
  const dir = sortDir;
  const key = sortKey;
  const val = (r) => {
    if (key === 'train') return r.train ? r.train.share_ge2 : -1;
    if (key === 'test') return r.test ? r.test.share_ge2 : -1;
    return r[key];
  };
  rows.sort((a, b) => {
    const av = val(a), bv = val(b);
    if (typeof av === 'string') return dir * av.localeCompare(bv);
    return dir * ((av ?? -Infinity) - (bv ?? -Infinity));
  });
}

function render() {
  sortRows();
  document.querySelectorAll('th[data-key]').forEach((th) => {
    th.classList.toggle('sorted', th.dataset.key === sortKey);
    th.querySelector('.arrow')?.remove();
    if (th.dataset.key === sortKey) {
      const arrow = document.createElement('span');
      arrow.className = 'arrow';
      arrow.textContent = sortDir === -1 ? '▼' : '▲';
      th.appendChild(arrow);
    }
  });

  if (!rows.length) {
    showMessage(
      'No symbols matched these filters.',
      filters
        ? `The ledger holds no ${filters.strategy} runs on the ${filters.engine} engine `
          + `in window ${filters.window} with at least ${filters.min_trades} trades. `
          + 'Change Strategy, Engine or Window above, or lower Min trades. '
          + 'This is an empty slice of the data, not a broken page.'
        : 'Change the filters above.',
      false,
    );
    statusLine.textContent = '0 symbols';
    return;
  }

  rowsBody.innerHTML = '';
  grid.classList.remove('msgmode');
  for (const r of rows) {
    const tr = document.createElement('tr');
    tr.title = `Load ${r.symbol} into the chart`;
    tr.addEventListener('click', () => {
      window.location.href = `/?symbol=${encodeURIComponent(r.symbol)}`;
    });
    const cells = [
      [r.symbol, 'sym'],
      [r.configs, ''],
      [r.median_pf?.toFixed(2), r.median_pf >= 2 ? 'pos' : ''],
      [r.best_pf?.toFixed(2), ''],
      [pct(r.share_ge2), r.share_ge2 >= 0.5 ? 'pos' : (r.share_ge2 > 0 ? '' : 'neg')],
      [r.median_trades, 'dim'],
      [r.train ? `${pct(r.train.share_ge2)} (${r.train.configs})` : '—', r.train?.passes ? 'pos' : 'dim'],
      [r.test ? `${pct(r.test.share_ge2)} (${r.test.configs})` : '—', r.test?.passes ? 'pos' : 'dim'],
    ];
    for (const [val, cls] of cells) {
      const td = document.createElement('td');
      if (cls) td.className = cls;
      td.textContent = val ?? '—';
      tr.appendChild(td);
    }
    const tagTd = document.createElement('td');
    const tag = document.createElement('span');
    tag.className = `tag ${tagClass(r.consistency)}`;
    tag.textContent = r.consistency;
    tagTd.appendChild(tag);
    tr.appendChild(tagTd);
    rowsBody.appendChild(tr);
  }
  statusLine.textContent = `${rows.length} symbol${rows.length === 1 ? '' : 's'}`;
}

document.querySelectorAll('th[data-key]').forEach((th) => {
  th.addEventListener('click', () => {
    const key = th.dataset.key;
    sortDir = key === sortKey ? -sortDir : (key === 'symbol' ? 1 : -1);
    sortKey = key;
    render();
  });
});

function bold(text) {
  const b = document.createElement('b');
  b.textContent = text;
  return b;
}

// Built with DOM calls, not innerHTML - strategy/engine/window are DB values,
// not hardcoded strings, so they go through textContent rather than markup.
function setNote(f) {
  note.textContent = '';
  note.append(
    'Active: ', bold(f.strategy), ' / ', bold(f.engine), ' / window ', bold(f.window),
    ' — rows below exclude configs with fewer than ', bold(String(f.min_trades)), ' trades',
    ' (a profit factor from a handful of trades isn’t evidence).',
    ' Consistency compares TRAIN vs TEST regardless of the window filter above:',
    ` a window "passes" when ≥${(f.pass_share * 100).toFixed(0)}%`,
    ` of its qualifying configs clear PF ${f.pf_bar}.`,
  );
}

async function loadScanner() {
  const params = new URLSearchParams();
  if (fStrategy.value) params.set('strategy', fStrategy.value);
  if (fEngine.value) params.set('engine', fEngine.value);
  if (fWindow.value) params.set('window', fWindow.value);
  if (fMinTrades.value !== '') params.set('min_trades', fMinTrades.value);

  const url = `/api/scanner?${params}`;
  statusLine.textContent = 'loading...';

  // Four distinct failures, four distinct sentences. Collapsing them into one
  // "could not load" is what made this page unexplainable when it broke.
  let res, body;
  try {
    res = await fetch(url);
    body = await res.text();
  } catch (e) {
    showFailure(
      'The scanner service is not responding.',
      `The page asked ${url} for the leaderboard and the request never completed `
      + `(${e.message}). The viewer server - server.py on port 8787 - is most likely `
      + 'not running. Start it and reload this page.',
    );
    return;
  }

  let data;
  try {
    data = JSON.parse(body);
  } catch {
    showFailure(
      `The scanner service answered with HTTP ${res.status}, but the reply was not JSON.`,
      `Nothing can be shown until that is fixed. The reply began: ${body.slice(0, 200)}`,
    );
    return;
  }

  if (!res.ok) {
    showFailure(
      `The scanner service refused the request (HTTP ${res.status}).`,
      `It said: ${data.error || 'no reason given'}.`,
    );
    return;
  }

  if (!data.filters || !Array.isArray(data.rows)) {
    showFailure(
      'The scanner service replied in a shape this page does not understand.',
      'The reply was valid JSON but had no "filters" object or no "rows" array, so there '
      + 'is nothing to render. server.py and scanner.js have drifted apart.',
    );
    return;
  }

  hideBanner();
  filters = data.filters;

  fillSelect(fStrategy, data.filters.strategies, data.filters.strategy);
  fillSelect(fEngine, data.filters.engines, data.filters.engine);
  fillSelect(fWindow, data.filters.windows, data.filters.window);
  fMinTrades.value = data.filters.min_trades;

  setNote(data.filters);

  rows = data.rows;
  render();
}

[fStrategy, fEngine, fWindow].forEach((s) => s.addEventListener('change', loadScanner));
fMinTrades.addEventListener('change', loadScanner);

loadScanner();
