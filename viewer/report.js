// report.js — the Strategy Tester report tabs, rebuilt from our own trade list.
//
// Labels are copied VERBATIM from TradingView's live Strategy Tester, captured
// into tv-export/STRATEGY-TESTER-METRICS.md before the trial expires. Where a
// metric needs data we do not have, it renders "not available" with the reason
// rather than a plausible-looking number - a report that quietly invents a
// figure is worse than one that admits a gap.
//
// Everything here is a group-by over trades we already store. None of it is an
// algorithm worth shopping for.

(function () {
  const pct = (v) => (v == null || !isFinite(v)) ? '—' : `${v >= 0 ? '+' : '−'}${Math.abs(v).toFixed(2)}%`;
  // N7 (blind test R3): to the cent, then the dollar - exactly as app.js
  // fmtMoney - so one total never prints -$2,119 here and -$2,120 there.
  const dollars = (v) => (Math.round(Math.abs(v) * 100) / 100).toLocaleString(undefined, { maximumFractionDigits: 0 });
  const usd = (v) => (v == null || !isFinite(v)) ? '—'
    // R9 (blind test round 2): one money format across the app ($253,071, as
    // fmtMoney prints it) - the report alone said "253,070.5 USD".
    : `${v < 0 ? '−' : ''}$${dollars(v)}`;
  const n2 = (v) => (v == null || !isFinite(v)) ? '—' : v.toFixed(3);

  const DAYS = ['Sunday', 'Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday'];
  const MONTHS = ['January', 'February', 'March', 'April', 'May', 'June', 'July',
                  'August', 'September', 'October', 'November', 'December'];

  // --- the computations ----------------------------------------------------
  function streaks(trades) {
    let bestW = 0, bestL = 0, curW = 0, curL = 0;
    const winRuns = [], lossRuns = [];
    for (const t of trades) {
      if (t.pnl > 0) {
        curW++; if (curL) { lossRuns.push(curL); curL = 0; }
        bestW = Math.max(bestW, curW);
      } else if (t.pnl < 0) {
        curL++; if (curW) { winRuns.push(curW); curW = 0; }
        bestL = Math.max(bestL, curL);
      }
    }
    if (curW) winRuns.push(curW);
    if (curL) lossRuns.push(curL);
    const avg = (a) => a.length ? a.reduce((x, y) => x + y, 0) / a.length : 0;
    return { bestW, bestL, avgW: avg(winRuns), avgL: avg(lossRuns) };
  }

  // "Best hour/day/month for entries" is win RATE by bucket. TradingView shows
  // the bucket with the highest share of winners.
  function bestBucket(trades, keyFn, labelFn) {
    const b = new Map();
    for (const t of trades) {
      if (t.entryTime == null) continue;
      const k = keyFn(new Date(t.entryTime * 1000));
      const e = b.get(k) || { w: 0, n: 0 };
      e.n++; if (t.pnl > 0) e.w++;
      b.set(k, e);
    }
    let best = null;
    for (const [k, e] of b) {
      // A single lucky trade is not a "best hour"; require at least 3.
      if (e.n < 3) continue;
      const r = e.w / e.n;
      if (!best || r > best.rate) best = { k, rate: r, n: e.n };
    }
    return best ? `${labelFn(best.k)}, ${(100 * best.rate).toFixed(2)}% winners` : '—';
  }

  function computeAll(trades, stats) {
    // Read once per render. Absent by default - an unset capital keeps every
    // percentage absent rather than inventing a denominator.
    const userCap = Number(localStorage.getItem('pinelab.capital') || 0) || null;
    // N7 (blind test R3): with no capital typed, Periodical said "Total return
    // not available" beside a Net % the engine had reported. The engine's own
    // capital is recovered from its figures (net / net%), as app.js does.
    let engineCap = stats && stats.net_profit_pct ? stats.net_profit / (stats.net_profit_pct / 100) : null;
    if (!(Number.isFinite(engineCap) && engineCap > 0)) engineCap = null;
    const cap = userCap || engineCap;
    const assumed = !!userCap;
    const wins = trades.filter((t) => t.pnl > 0);
    const losses = trades.filter((t) => t.pnl < 0);
    const evens = trades.filter((t) => t.pnl === 0);
    const gp = wins.reduce((s, t) => s + t.pnl, 0);
    const gl = Math.abs(losses.reduce((s, t) => s + t.pnl, 0));
    const net = gp - gl;
    const s = streaks(trades);
    const durs = trades.map((t) => t.bars).filter((x) => x != null && isFinite(x));
    const avgDur = durs.length ? durs.reduce((a, b) => a + b, 0) / durs.length : null;
    const largestWin = wins.length ? Math.max(...wins.map((t) => t.pnl)) : null;
    const largestLoss = losses.length ? Math.min(...losses.map((t) => t.pnl)) : null;
    const expectancy = trades.length ? net / trades.length : null;
    // Years spanned, for CAGR, taken from the trades themselves.
    const ts = trades.map((t) => t.entryTime).filter(Boolean).sort((a, b) => a - b);
    const years = ts.length > 1 ? (ts[ts.length - 1] - ts[0]) / (365.25 * 86400) : null;
    const cagr = (cap && years && years > 0)
      ? (Math.pow((cap + net) / cap, 1 / years) - 1) * 100 : null;

    return {
      breakdown: [
        ['Gross profit', usd(gp), null, wins.length ? `${wins.length} winning trades` : null],
        ['Gross loss', usd(gl), null, losses.length ? `${losses.length} losing trades` : null],
        ['Profit factor', gl ? (gp / gl).toFixed(3) : '—'],
        // Real, and it is zero: nothing has ever been charged in these backtests.
        ['Commission load', stats && stats.commission_paid === 0 ? '0.00%' : '—'],
      ],
      periodical: [
        ['Annualized return (CAGR)',
         cap ? pct(cagr) : 'not available',
         assumed ? 'ASSUMPTION: computed from the starting capital you entered, not a recorded figure'
           : cap ? "from the engine's starting capital (its net profit / net %), over the span of these trades"
             : 'set a starting capital in the toolbar above to derive this',
         assumed ? 'assumed' : null],
        ['Total return',
         cap ? pct(100 * net / cap) : 'not available',
         assumed ? 'ASSUMPTION: derived from the capital you entered'
           : cap ? "the engine's net % for these trades"
             : 'set a starting capital in the toolbar above to derive this',
         assumed ? 'assumed' : null],
        ['Sharpe ratio', n2(stats && stats.sharpe_ratio)],
        ['Sortino ratio', n2(stats && stats.sortino_ratio)],
      ],
      benchmarking: [
        ['Strategy return', usd(net)],
        ['Buy and hold return', stats && stats.buy_hold_return != null ? usd(stats.buy_hold_return) : '—'],
        ['Strategy outperformance', 'not available', 'both sides need the same capital base to compare'],
        ['Correlation', 'not available', 'needs a per-bar equity series; we store per-trade'],
      ],
      distribution: [
        ['Expectancy', usd(expectancy), null,
         trades.length ? `over ${trades.length} trades` : null],
        ['Outliers PnL', 'not available', 'TradingView defines outliers by its own threshold; ours would be a guess'],
        ['Largest profit', usd(largestWin), null,
         (largestWin && gp) ? `${(100 * largestWin / gp).toFixed(1)}% of gross profit` : null],
        ['Largest loss', usd(largestLoss), null,
         (largestLoss && gl) ? `${(100 * Math.abs(largestLoss) / gl).toFixed(1)}% of gross loss` : null],
      ],
      distributionSide: [
        ['Total trades', String(trades.length)],
        ['Winners', `${wins.length} trades / ${trades.length ? (100 * wins.length / trades.length).toFixed(2) : '0.00'}%`],
        ['Losers', `${losses.length} trades / ${trades.length ? (100 * losses.length / trades.length).toFixed(2) : '0.00'}%`],
        ['Breakevens', `${evens.length} trades / ${trades.length ? (100 * evens.length / trades.length).toFixed(2) : '0.00'}%`],
      ],
      streaks: [
        ['Longest winning streak', `${s.bestW} trades`],
        ['Longest losing streak', `${s.bestL} trades`],
        ['Average winning streak', `${s.avgW.toFixed(1)} trades`],
        ['Average losing streak', `${s.avgL.toFixed(1)} trades`],
      ],
      timePatterns: [
        ['Best hour for entries', bestBucket(trades, (d) => d.getHours(),
          (h) => `${String(h).padStart(2, '0')}:00`)],
        ['Best day for entries', bestBucket(trades, (d) => d.getDay(), (i) => DAYS[i])],
        ['Best month for entries', bestBucket(trades, (d) => d.getMonth(), (i) => MONTHS[i])],
        // N7: the same one-decimal figure as "Avg bars in trades" (was "—":
        // the rows never carried a duration).
        ['Average trade duration', avgDur != null ? `${avgDur.toFixed(1)} bars` : '—'],
      ],
    };
  }


  // --- per-signal P&L bars --------------------------------------------------
  // TradingView draws one horizontal bar per entry signal under "Profits and
  // losses", with a By signals / By side selector. Bars are scaled to the
  // LARGEST ABSOLUTE value so a small loss beside a large profit stays visible
  // rather than collapsing to a hairline.
  let signalMode = 'signals';   // 'signals' | 'side'

  function groupPnl(trades, mode) {
    const g = new Map();
    for (const t of trades) {
      const key = mode === 'side'
        ? (t.direction === 'short' ? 'Short' : 'Long')
        : (t.signal || 'unnamed');
      const e = g.get(key) || { key, pnl: 0, n: 0 };
      e.pnl += (t.pnl || 0);
      e.n += 1;
      g.set(key, e);
    }
    const rows = [...g.values()].sort((x, y) => y.pnl - x.pnl);
    const total = trades.reduce((s, t) => s + (t.pnl || 0), 0);
    rows.unshift({ key: 'All signals', pnl: total, n: trades.length, all: true });
    return rows;
  }

  function renderSignalBars(trades) {
    const host = document.getElementById('signalBars');
    if (!host) return;
    host.innerHTML = '';
    const rows = groupPnl(trades, signalMode);
    const max = Math.max(...rows.map((x) => Math.abs(x.pnl)), 1);

    const head = document.createElement('div');
    head.className = 'sb-head';
    const t = document.createElement('span');
    t.textContent = 'Profits and losses';
    head.appendChild(t);
    for (const [val, label] of [['signals', 'By signals'], ['side', 'By side']]) {
      const b = document.createElement('button');
      b.textContent = label;
      b.className = signalMode === val ? 'active' : '';
      b.addEventListener('click', () => { signalMode = val; renderSignalBars(trades); });
      head.appendChild(b);
    }
    host.appendChild(head);

    for (const row of rows) {
      const line = document.createElement('div');
      line.className = 'sb-row' + (row.all ? ' all' : '');
      const name = document.createElement('span');
      name.className = 'n';
      name.textContent = row.key;
      const track = document.createElement('span');
      track.className = 'track';
      const fill = document.createElement('span');
      fill.className = 'fill ' + (row.pnl >= 0 ? 'pos' : 'neg');
      fill.style.width = `${Math.max(1, 100 * Math.abs(row.pnl) / max)}%`;
      track.appendChild(fill);
      const val = document.createElement('span');
      val.className = 'v ' + (row.pnl >= 0 ? 'pos' : 'neg');
      val.textContent = `${row.pnl >= 0 ? '+' : '\u2212'}$${dollars(row.pnl)}`;
      const cnt = document.createElement('span');
      cnt.className = 'c';
      cnt.textContent = `${row.n} trades`;
      line.appendChild(name); line.appendChild(track);
      line.appendChild(val); line.appendChild(cnt);
      host.appendChild(line);
    }
  }

  // --- rendering -----------------------------------------------------------
  const TABS = [
    ['breakdown', 'Breakdown'], ['periodical', 'Periodical'],
    ['benchmarking', 'Benchmarking'], ['distribution', 'Distribution'],
    ['streaks', 'Streaks'], ['timePatterns', 'Time patterns'],
  ];
  let data = null, active = 'breakdown';

  function rows(list) {
    const wrap = document.createElement('div');
    wrap.className = 'rep-rows';
    for (const [label, value, why, sub] of list) {
      const r = document.createElement('div');
      r.className = 'rep-row';
      const l = document.createElement('span');
      l.className = 'l'; l.textContent = label;
      const v = document.createElement('span');
      v.className = 'v' + (value === 'not available' ? ' absent' : '');
      v.textContent = value;
      if (why) v.title = why;
      // A value derived from an assumed capital is marked, so it can never read
      // as a recorded result.
      if (sub === 'assumed') { v.classList.add('assumed'); }
      r.appendChild(l); r.appendChild(v);
      // TradingView stacks a secondary figure under the main one (791.00 USD
      // above 3.25%). Only render it when we genuinely have one.
      if (sub && sub !== 'assumed') {
        const sv = document.createElement('span');
        sv.className = 'sub'; sv.textContent = sub;
        r.appendChild(sv);
      }
      wrap.appendChild(r);
    }
    return wrap;
  }

  function paint() {
    const host = document.getElementById('reportBody');
    const bar = document.getElementById('reportTabs');
    if (!host || !bar || !data) return;
    bar.querySelectorAll('button').forEach((b) =>
      b.classList.toggle('active', b.dataset.tab === active));
    host.innerHTML = '';
    host.appendChild(rows(data[active]));
    if (active === 'distribution') host.appendChild(rows(data.distributionSide));
  }

  let lastArgs = null;
  window.PineReport = {
    rerender() { if (lastArgs) this.render(lastArgs[0], lastArgs[1]); },
    render(trades, stats) {
      lastArgs = [trades, stats];
      renderSignalBars(trades || []);
      data = computeAll(trades || [], stats || {});
      const bar = document.getElementById('reportTabs');
      if (bar && !bar.dataset.wired) {
        bar.innerHTML = '';
        for (const [key, label] of TABS) {
          const b = document.createElement('button');
          b.dataset.tab = key; b.textContent = label;
          bar.appendChild(b);
        }
        bar.addEventListener('click', (e) => {
          const b = e.target.closest('button');
          if (!b) return;
          active = b.dataset.tab; paint();
        });
        bar.dataset.wired = '1';
      }
      paint();
    },
  };
})();
