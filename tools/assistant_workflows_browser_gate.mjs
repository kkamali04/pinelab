// Real app/browser + synthetic chart navigation. Assistant auth/turn transport
// is intercepted completely: zero real model or sign-in requests. Disposable
// loopback profiles only; the runner below supplies one automatically.
import assert from 'node:assert/strict';
import { writeFile } from 'node:fs/promises';
import { chromium } from 'playwright';
const base = process.env.PINELAB_URL;
if (!base || !/^http:\/\/(127\.0\.0\.1|localhost):\d+$/.test(base)) throw Error('Use a disposable loopback PINELAB_URL');
const report = { mode: 'real app + synthetic data + mocked Assistant transport; zero model requests', checks: [], errors: [] };
const check = (name, ok) => { report.checks.push({ name, passed: !!ok }); assert.ok(ok, name); console.log('PASS ' + name); };
const latch = () => { let release, receive; const promise = new Promise(r => { release = r; }); const received = new Promise(r => { receive = r; }); return { promise, received, release, receive }; };
let signedIn = false, historyWait = null, pollWait = null, barsWait = null;
const starts = [], engineWrites = [];
const cid = 'c'.repeat(32), tid = 'd'.repeat(32);
const browser = await chromium.launch({ headless: true });
try {
  const session = await (await fetch(base + '/api/session')).json();
  check('disposable source session is local', session.local_mode === true && session.authenticated === true);
  const rows = ['time,open,high,low,close,volume'];
  for (let i = 0; i < 78; i++) rows.push(`${new Date(Date.UTC(2026, 0, 5, 14, 30 + i * 5)).toISOString()},100,101,99,100,1000`);
  const imported = await fetch(base + '/api/local-import', { method: 'POST', headers: { Origin: base, 'Content-Type': 'application/json' }, body: JSON.stringify({ symbol: 'WFNAV', csv: rows.join('\n') }) });
  check('generated navigation data imported', imported.status === 201);
  const page = await browser.newPage({ viewport: { width: 1440, height: 1000 } });
  page.on('pageerror', e => report.errors.push(e.message));
  page.on('request', r => { if (r.method() === 'POST' && /\/api\/engine\/(backtest|strategy-save)/.test(r.url())) engineWrites.push(r.url()); });
  await page.route('**/api/assistant/**', async route => {
    const req = route.request(), url = new URL(req.url()), path = url.pathname.slice('/api/assistant/'.length);
    if (path === 'login/status') return route.fulfill({ json: { signed_in: signedIn } });
    if (path === 'conversations') {
      if (historyWait) { historyWait.receive(); await historyWait.promise; }
      return route.fulfill({ json: { conversations: [] } });
    }
    if (path === 'turns/start') {
      starts.push(req.postDataJSON());
      return route.fulfill({ status: 202, json: { conversation_id: cid, turn_id: tid, status: 'running', limits: { max_steps: 12, max_backtests: 6, max_seconds: 360 } } });
    }
    if (path.startsWith('turns/' + tid)) {
      if (pollWait) { pollWait.receive(); await pollWait.promise; }
      return route.fulfill({ json: { turn: { id: tid, conversation_id: cid, status: 'completed', answer: 'Mock transport fixture; no model was called.', run_ids: [], context: starts.at(-1)?.context || {} }, events: [], next_event_id: 0 } });
    }
    report.errors.push('Unexpected Assistant route blocked: ' + path);
    return route.fulfill({ status: 500, json: { error: 'Unplanned transport fixture' } });
  });
  await page.route('**/bars?**', async route => {
    if (new URL(route.request().url()).searchParams.get('symbol') === 'WFNAV' && barsWait) {
      barsWait.receive(); await barsWait.promise;
    }
    return route.continue();
  });
  const ready = () => page.waitForFunction(() => window.__screenState?.().state === 'ready' && !window.__chartLoading?.(), null, { timeout: 90000 });
  const open = async () => { await page.locator('#asstTopBtn').click(); await page.locator('#asstWorkflows').waitFor({ state: 'visible' }); };
  await page.goto(base + '/?symbol=DEMO'); await ready(); await open();
  const select = page.locator('#asstWorkflow'), use = page.locator('#asstWorkflowUse'), input = page.locator('#asstInput');
  await select.selectOption('clarify-strategy');
  await page.locator('#asstSignIn').waitFor({ state: 'visible' });
  check('signed-out starter is disabled without weakening auth', await use.isDisabled() && (await page.locator('#asstWorkflowFeedback').innerText()).includes('Connect ChatGPT'));
  await select.selectOption('external-tutor');
  check('external skill is guidance, not an embedded tutor', await use.isDisabled() && (await page.locator('#asstWorkflowSource').innerText()).includes('skills/pinelab-tutor/SKILL.md'));
  check('signed-out browsing sends no turn', starts.length === 0);
  signedIn = true; historyWait = latch();
  await page.reload(); await ready(); await open(); await historyWait.received;
  await input.waitFor({ state: 'visible' }); await select.selectOption('clarify-strategy');
  check('history-loading state blocks starter fill', await use.isDisabled());
  historyWait.release(); historyWait = null;
  await use.waitFor({ state: 'visible' }); await page.waitForFunction(() => !document.getElementById('asstWorkflowUse').disabled);
  const canonicalBefore = await page.evaluate(() => JSON.stringify(assistantContext()?.current_strategy_spec || null));
  for (const id of ['clarify-strategy', 'inspect-run', 'compare-runs', 'three-variants', 'learn-concept']) {
    await input.fill('Preserve this unsent draft'); await select.selectOption(id);
    check('selection preserves composer in real app: ' + id, await input.inputValue() === 'Preserve this unsent draft');
    await use.click();
    check('starter fills without dispatch in real app: ' + id, (await input.inputValue()).length > 100 && starts.length === 0 && engineWrites.length === 0);
  }
  check('picker preserves selected canonical spec', await page.evaluate(() => JSON.stringify(assistantContext()?.current_strategy_spec || null)) === canonicalBefore);
  const draft = await input.inputValue();
  barsWait = latch();
  await page.locator('#symbolInput').fill('WFNAV'); await page.locator('#symbolMenu .row[data-sym="WFNAV"]').click(); await barsWait.received;
  await use.dispatchEvent('click');
  check('chart-loading stale click does not replace draft or dispatch', await input.inputValue() === draft && starts.length === 0 && (await page.locator('#asstWorkflowFeedback').innerText()).includes('finish loading'));
  barsWait.release(); barsWait = null; await ready();
  await select.selectOption('inspect-run'); await use.click();
  const question = await input.inputValue();
  pollWait = latch(); await page.locator('#asstSend').click(); await pollWait.received;
  check('only explicit Send starts exactly one mocked turn', starts.length === 1 && starts[0].question === question);
  check('explicit Send uses newly selected symbol, not starter-time chart', starts[0].context.screen.symbol === 'WFNAV');
  check('active turn disables picker', await select.isDisabled() && await use.isDisabled());
  pollWait.release(); pollWait = null;
  await page.waitForFunction(() => !document.getElementById('asstSend').disabled && !document.getElementById('asstTyping'));
  for (const id of ['external-setup', 'external-research', 'external-tutor', 'overnight', 'providers-research']) {
    await select.selectOption(id); await use.dispatchEvent('click');
    check('guidance/planned item cannot dispatch: ' + id, await use.isDisabled() && starts.length === 1 && engineWrites.length === 0);
  }
  await page.setViewportSize({ width: 390, height: 844 });
  await select.selectOption('clarify-strategy');
  const mobile = await page.locator('#asstWorkflows').evaluate(e => {
    const box = e.getBoundingClientRect(); return { left: box.left, right: box.right, viewport: innerWidth, overflow: e.scrollWidth > e.clientWidth, target: document.getElementById('asstWorkflow').getBoundingClientRect().height };
  });
  check('390px workflow layout fits and has touch-size picker', mobile.left >= 0 && mobile.right <= mobile.viewport && !mobile.overflow && mobile.target >= 44);
  check('no engine save/backtest from workflow picker', engineWrites.length === 0);
  check('actual app boots and finishes without JavaScript errors', report.errors.length === 0);
} finally {
  if (historyWait) historyWait.release(); if (pollWait) pollWait.release(); if (barsWait) barsWait.release();
  await browser.close();
  if (process.env.PINELAB_WORKFLOW_REPORT) await writeFile(process.env.PINELAB_WORKFLOW_REPORT, JSON.stringify(report, null, 2));
}
console.log(`PASS ${report.checks.length} workflow integration checks; zero real model requests`);
