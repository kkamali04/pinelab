// Offline Assistant transport regression: scripted auth/conversation/turn fixtures.
// NOT a model test. Chart/data/preview/save/backtest/history/replay APIs stay real.
import { chromium } from 'playwright';
import { readFile, writeFile } from 'node:fs/promises';

const base = process.env.PINELAB_URL;
if (!base || !/^http:\/\/(127\.0\.0\.1|localhost):\d+$/.test(base)) throw new Error('PINELAB_URL must name a disposable loopback source profile');
if (process.argv.includes('--live')) throw new Error('This gate mocks Assistant transport. Run independent real-model tasks separately.');
const report = { mode: 'mock Assistant/auth transport + real browser/app/API/engine + synthetic data', checks: [], errors: [], started_at: new Date().toISOString() };
const check = (name, ok, detail) => {
  report.checks.push({ name, passed: !!ok, ...(detail === undefined ? {} : { detail }) });
  console.log(`${ok ? 'PASS' : 'FAIL'} ${name}`);
  if (!ok) throw new Error(name + (detail === undefined ? '' : ': ' + JSON.stringify(detail)));
};
const canonical = value => JSON.stringify(value, (_, v) => v && typeof v === 'object' && !Array.isArray(v)
  ? Object.fromEntries(Object.entries(v).sort(([a], [b]) => a.localeCompare(b))) : v);
const clone = value => JSON.parse(JSON.stringify(value));
const id = n => n.toString(16).padStart(32, '0');
const C = { draft: id(1), a: id(2), b: id(3), recovery: id(4), stale: id(5) };
let sequence = 100, eventId = 0, signedIn = true, nextScenario;
const conversations = new Map();
const starts = [], cancelPosts = [], exportRequests = [];
const apiWrites = [], browserWrites = [];
const heldConversations = new Map(), heldPolls = new Map();
const held = () => {
  let release, receive;
  const promise = new Promise(resolve => { release = resolve; });
  const received = new Promise(resolve => { receive = resolve; });
  return { promise, release, received, receive };
};
const conversation = (cid, title) => {
  if (!conversations.has(cid)) conversations.set(cid, { format: 'pine-lab-assistant-v1', conversation: { id: cid, title, created_at: 1, updated_at: Date.now() / 1000 }, turns: [], events: [] });
  return conversations.get(cid);
};
const turn = (cid, question, answer, status = 'completed', runIds = []) => {
  const data = conversation(cid, question);
  const t = { id: id(++sequence), conversation_id: cid, question, answer, status, run_ids: runIds, created_at: Date.now() / 1000, updated_at: Date.now() / 1000 };
  data.turns.push(t); data.conversation.updated_at = t.updated_at;
  return t;
};
const event = (t, type, payload) => {
  const e = { id: ++eventId, turn_id: t.id, step: 1, type, payload, created_at: Date.now() / 1000 };
  conversations.get(t.conversation_id).events.push(e);
  return e;
};
const findTurn = tid => [...conversations.values()].flatMap(c => c.turns).find(t => t.id === tid);
const replyTurn = (tid, after) => {
  const t = findTurn(tid), events = conversations.get(t.conversation_id).events.filter(e => e.turn_id === tid && e.id > after);
  return { turn: clone(t), events: clone(events), next_event_id: events.at(-1)?.id || after };
};
async function api(path, body) {
  if (body !== undefined) apiWrites.push(path);
  const response = await fetch(base + path, body === undefined ? {} : { method: 'POST', headers: { Origin: base, 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
  const value = await response.json();
  if (!response.ok) throw new Error(`${path}: HTTP ${response.status}`);
  return value;
}
const browser = await chromium.launch({ headless: true });
let page;
try {
  const session = await api('/api/session');
  check('real disposable source session is local', session.local_mode === true && session.authenticated === true);
  const catalog = await api('/api/strategies-available');
  check('real community catalog contains only saved specs', catalog.community_mode === true && catalog.strategies.length > 0 && catalog.strategies.every(s => /^user_/.test(s.id)), catalog.strategies.map(s => s.id));
  const families = await api('/api/engine/families');
  check('real engine ready with saved spec default', families.community_mode === true && /^user_/.test(families.default));
  check('real DEMO provenance is synthetic', (await api('/api/symbols')).provenance?.DEMO?.synthetic === true);
  // Generated test prices for real cross-symbol navigation; no provider is used.
  const navigationRows = ['time,open,high,low,close,volume'];
  for (let day = 0; day < 2; day++) for (let bar = 0; bar < 78; bar++) {
    const time = new Date(Date.UTC(2026, 0, 5 + day, 14, 30 + bar * 5)).toISOString();
    const price = 200 + day + bar / 100;
    navigationRows.push(`${time},${price},${price + 0.1},${price - 0.1},${price},1000`);
  }
  const navigationImport = await api('/api/local-import', { symbol: 'NAVTEST', csv: navigationRows.join('\n') });
  check('real generated CSV navigation fixture imported', navigationImport.symbol === 'NAVTEST' && navigationImport.bars === 156);
  const proposed = JSON.parse(await readFile(new URL('../skills/pinelab-strategies/examples/ema-cross.json', import.meta.url), 'utf8'));
  proposed.name = 'Harness UI ' + Date.now();
  const preview = await api('/api/engine/strategy-preview', { spec: proposed });
  check('real validator produced canonical preview', preview.spec?.name === proposed.name && Object.keys(preview.tunables || {}).length > 0);
  const expectedSpec = clone(preview.spec);
  // Chromium native downloads bypass route interception on this host. Use a real
  // empty scratch conversation ID for that transport check; mocked UI turns below
  // are deliberately not claimed to have been persisted by the real store.
  C.draft = (await api('/api/assistant/conversations', { title: 'Browser gate native export fixture' })).conversation.id;
  page = await browser.newPage({ acceptDownloads: true, viewport: { width: 1440, height: 1000 } });
  page.on('pageerror', error => report.errors.push(error.message));
  page.on('request', request => {
    if (!['GET', 'HEAD'].includes(request.method())) browserWrites.push({ path: new URL(request.url()).pathname, method: request.method() });
  });
  await page.context().route('**/api/assistant/**', async route => {
    const request = route.request(), url = new URL(request.url()), path = url.pathname.slice('/api/assistant/'.length);
    const fulfill = async (value, status = 200, headers = {}) => {
      try { await route.fulfill({ status, json: clone(value), headers }); }
      catch (error) { if (!/Target.*closed|already handled|Invalid InterceptionId|disposed|closed/i.test(error.message)) throw error; }
    };
    if (path === 'login/status') return fulfill({ signed_in: signedIn });
    if (path === 'logout') { signedIn = false; return fulfill({ ok: true, signed_in: false }); }
    if (path === 'conversations' && request.method() === 'GET') return fulfill({ conversations: [...conversations.values()].map(c => c.conversation).reverse() });
    if (path === 'turns/start') {
      const input = request.postDataJSON(); starts.push(input);
      if (!nextScenario) throw new Error('Unplanned Assistant start: ' + input.question);
      const scenario = nextScenario; nextScenario = undefined;
      const t = scenario(input);
      return fulfill({ conversation_id: t.conversation_id, turn_id: t.id, status: 'running', limits: { max_steps: 12, max_backtests: 6, max_seconds: 360 } }, 202);
    }
    const cm = /^conversations\/([a-f0-9]{32})(\/export)?$/.exec(path);
    if (cm) {
      if (cm[2]) exportRequests.push(cm[1]);
      const wait = heldConversations.get(cm[1]);
      if (wait && !cm[2]) { wait.receive(); await wait.promise; }
      const data = conversations.get(cm[1]);
      if (!data) return fulfill({ error: 'conversation not found' }, 404);
      return fulfill(data, 200, cm[2] ? { 'Content-Disposition': 'attachment; filename="mock-ui-conversation.json"' } : {});
    }
    const tm = /^turns\/([a-f0-9]{32})(\/cancel)?$/.exec(path);
    if (tm) {
      const t = findTurn(tm[1]);
      if (tm[2]) {
        cancelPosts.push({ id: tm[1], body: request.postDataJSON() });
        t.status = 'cancelled'; t.answer = null; t.error = 'Stopped by user; recorded actions remain.';
        event(t, 'cancel_requested', { engine_cancel_supported: false });
        event(t, 'finished', { status: 'cancelled', run_ids: t.run_ids });
        return fulfill({ turn: t, cancel_requested: true, engine_cancel_supported: false });
      }
      const wait = heldPolls.get(tm[1]);
      if (wait) { wait.receive(); await wait.promise; }
      return fulfill(replyTurn(tm[1], Number(url.searchParams.get('after_event') || 0)));
    }
    throw new Error('Unexpected Assistant route; never forwarded to a real model: ' + path);
  });
  const ready = () => page.waitForFunction(() => window.__screenState?.().state === 'ready' && !window.__chartLoading?.(), null, { timeout: 90000 });
  const openAssistant = async (idle = true) => {
    if (await page.locator('#assistantPanel').evaluate(e => e.classList.contains('hidden'))) await page.locator('#asstTopBtn').click();
    await page.locator('#asstInput').waitFor({ state: 'visible' });
    if (idle) await page.waitForFunction(() => !document.querySelector('#asstSend').disabled);
  };
  const settled = () => page.waitForFunction(() => !document.querySelector('#asstSend').disabled && !document.querySelector('#asstTyping'), null, { timeout: 20000 });
  const ask = async (question, scenario) => {
    nextScenario = scenario;
    const count = starts.length;
    await page.locator('#asstInput').fill(question); await page.locator('#asstSend').click(); await settled();
    check('one transport start: ' + question, starts.length === count + 1);
    return starts.at(-1);
  };
  const simple = (input, answer = 'Fixture answer: UI transport only.') => turn(input.conversation_id || C.draft, input.question, answer);
  await page.goto(base + '/?symbol=DEMO'); await ready();
  const navigationWrites = { api: apiWrites.length, browser: browserWrites.length, starts: starts.length };
  for (const symbol of ['NAVTEST', 'DEMO']) {
    await page.locator('#symbolInput').fill(symbol);
    await page.locator(`#symbolMenu .row[data-sym="${symbol}"]`).click();
    await page.waitForFunction(sym => symbolSelect.value === sym && barProvenance.symbol === sym
      && window.__screenState().state === 'ready' && !window.__chartLoading(), symbol);
    check('symbol picker updates address: ' + symbol, new URL(page.url()).searchParams.get('symbol') === symbol);
    await page.reload(); await ready();
    const state = await page.evaluate(() => ({ symbol: symbolSelect.value, input: symbolInput.value,
      barsSymbol: barProvenance.symbol, bars: lastBars.length, address: new URL(location.href).searchParams.get('symbol') }));
    check('ordinary reload keeps selected symbol and its bars: ' + symbol,
      state.symbol === symbol && state.input === symbol && state.barsSymbol === symbol && state.address === symbol
      && state.bars === (symbol === 'NAVTEST' ? 156 : 3120), state);
  }
  check('symbol navigation and reload dispatch no writes or model starts', apiWrites.length === navigationWrites.api
    && browserWrites.length === navigationWrites.browser && starts.length === navigationWrites.starts);
  await openAssistant();
  check('legacy strategy radios absent', await page.locator('#stratChooser input:not([value^="saved:user_"])').count() === 0);
  const pickerValues = await page.locator('#stratChooser input').evaluateAll(rows => rows.map(r => r.value));
  check('picker exposes only current canonical saved families', pickerValues.every(value => value.startsWith('saved:user_') && Object.hasOwn(families.families, value.slice('saved:'.length))));
  const draftInput = await ask('Preview this EMA example only.', input => {
    const t = simple(input, 'Validated preview fixture.');
    event(t, 'model_input', { prompt: '<img src=x onerror="window.__unsafeLogExecuted=true">LOG_ONLY_SENTINEL' });
    event(t, 'tool_result', { name: 'preview_strategy', arguments: { spec: proposed }, receipt: { ok: true, response: preview } });
    return t;
  });
  check('real screen sends synthetic provenance', draftInput.context?.screen?.data_provenance?.synthetic === true);
  await page.locator('#asstStrategyCard').waitFor({ state: 'visible' });
  check('canonical preview rules displayed', (await page.locator('#asstStrategyRules').innerText()).includes(expectedSpec.name));
  await page.locator('.asst-turn-log summary').first().click();
  check('tool log is inert text', (await page.locator('.asst-turn-log pre').first().innerText()).includes('LOG_ONLY_SENTINEL') && await page.locator('#asstBody img').count() === 0 && !(await page.evaluate(() => window.__unsafeLogExecuted)));
  const clarify = await ask('What stop is in the same draft?', simple);
  check('follow-up receives exact canonical draft', canonical(clarify.context?.draft_strategy_spec) === canonical(expectedSpec));
  check('browser does not supply role history', !('conversation' in clarify) && !('conversation' in clarify.context));
  await page.reload(); await ready(); await openAssistant();
  await page.locator('#asstStrategyCard').waitFor({ state: 'visible' });
  const reloadInput = await ask('Retain this preview after reload.', simple);
  check('draft survives ordinary reply and reload exactly', canonical(reloadInput.context?.draft_strategy_spec) === canonical(expectedSpec));

  // Real engine fixtures are created by this test, independently of mocked agent replies.
  const saved = await api('/api/engine/strategy-save', { spec: expectedSpec });
  const run = await api('/api/engine/backtest', { family: saved.family, symbol: 'DEMO', params: {} });
  check('actual engine fixture succeeded and retained its run', !run.failed && run.trades > 0 && run.history_logged && Number.isInteger(run.run_history?.id));
  check('actual engine receipt identifies execution input', /^[a-f0-9]{64}$/.test(run.execution?.input_sha256 || '') && run.execution?.digest_covers === 'execution-input');
  report.engine_run_id = run.run_history.id;
  const replay = await api('/api/runs/' + run.run_history.id + '/replay');
  const replayMatch = { available: replay.available, family: replay.run.family, expected: saved.family,
    trades: canonical(replay.result.trade_list) === canonical(run.trade_list), stats: canonical(replay.result.stats) === canonical(run.stats),
    input: replay.result.execution?.input_sha256 === run.execution?.input_sha256 };
  check('actual replay matches trades stats and execution', replayMatch.available && replayMatch.family === replayMatch.expected && replayMatch.trades && replayMatch.stats && replayMatch.input, replayMatch);
  check('actual replay retains structured execution contract', run.execution_contract && typeof run.execution_contract.compiler_version === 'string'
    && canonical(replay.result.execution_contract) === canonical(run.execution_contract));
  const countBeforeSave = starts.length;
  nextScenario = input => {
    const t = turn(input.conversation_id, input.question, 'Recorded save/backtest fixture.', 'completed', [run.run_history.id]);
    event(t, 'tool_result', { name: 'save_strategy', arguments: { spec: expectedSpec }, receipt: { ok: true, response: saved } });
    event(t, 'tool_result', { name: 'run_backtest', arguments: { family: saved.family, symbol: 'DEMO' }, receipt: { ok: true, response: run } });
    return t;
  };
  await page.locator('#asstStrategySave').click(); await settled();
  check('card save uses recorded workflow transport', starts.length === countBeforeSave + 1 && canonical(starts.at(-1).context?.draft_strategy_spec) === canonical(expectedSpec));
  check('successful save receipt clears draft card', await page.locator('#asstStrategyCard').isHidden());
  await page.reload(); await ready(); await openAssistant();
  const savedInput = await ask('Inspect my saved version.', simple);
  check('saved draft stays cleared after reload', !savedInput.context?.draft_strategy_spec && await page.locator('#asstStrategyCard').isHidden());
  const show = page.getByRole('button', { name: 'Show run #' + run.run_history.id + ' on chart', exact: true });
  await show.click(); await ready();
  const drawn = await page.evaluate(() => ({ run: window.PineExecutedRun(), markerCount: window.__markersFull().length, text: document.querySelector('#testerSummaryLine').textContent, overlay: window.PineIndicators.strategyOverlaysShown() }));
  check('retained run draws exact markers and tester', drawn.run?.restored === true && drawn.run.trades === run.trades && drawn.markerCount === run.trades * 2 && drawn.text.includes(` · ${run.trades} trades · `) && drawn.overlay === true, drawn);
  check('retained replay starts without a selected trade', await page.evaluate(() => assistantContext().selected_trade === null && selectedTradeNo === null));
  const replayContext = await ask('Read this retained strategy specification.', simple);
  check('retained replay restores canonical strategy context', canonical(replayContext.context?.current_strategy_spec) === canonical(expectedSpec)
    && replayContext.context?.screen?.saved_run?.id === run.run_history.id);
  const workflowBefore = await page.evaluate(() => ({ context: assistantContext(), run: window.PineExecutedRun(), markers: window.__markersFull() }));
  const workflowWrites = { api: apiWrites.length, browser: browserWrites.length, starts: starts.length };
  await page.locator('#asstInput').fill('Existing unsent retained-run question');
  await page.locator('#asstWorkflow').selectOption('inspect-run');
  check('workflow selection preserves an unsent retained-run question', await page.locator('#asstInput').inputValue() === 'Existing unsent retained-run question');
  await page.locator('#asstWorkflowUse').click();
  const workflowAfter = await page.evaluate(() => ({ context: assistantContext(), run: window.PineExecutedRun(), markers: window.__markersFull() }));
  check('starter preserves actual retained canonical spec, run and markers', canonical(workflowAfter) === canonical(workflowBefore)
    && canonical(workflowAfter.context.current_strategy_spec) === canonical(expectedSpec)
    && workflowAfter.context.screen.saved_run.id === run.run_history.id);
  check('retained-run starter fills only without writes or model start', (await page.locator('#asstInput').inputValue()).startsWith('Inspect the retained run')
    && apiWrites.length === workflowWrites.api && browserWrites.length === workflowWrites.browser && starts.length === workflowWrites.starts);
  const viewportWrites = { api: apiWrites.length, browser: browserWrites.length, starts: starts.length };
  for (const viewport of [{ width: 390, height: 844 }, { width: 844, height: 390 }, { width: 1440, height: 1000 }]) {
    await page.setViewportSize(viewport);
    // The tier transition is debounced by 250 ms and must reopen the real replay.
    await page.waitForTimeout(600); await ready();
    const state = await page.evaluate(() => ({ id: savedRunView?.run.id, family: activeBuilderStrategy?.family,
      spec: activeBuilderStrategy?.spec, context: assistantContext(), restored: window.PineExecutedRun()?.restored,
      trades: fullBacktest?.trades, stats: fullBacktest?.stats, list: fullBacktest?.trade_list,
      input: fullBacktest?.execution?.input_sha256, contract: fullBacktest?.execution_contract,
      markers: window.__markersFull().length, summary: document.querySelector('#testerSummaryLine').textContent }));
    const matches = state.id === run.run_history.id && state.context.screen?.saved_run?.id === run.run_history.id
      && state.family === saved.family && canonical(state.spec) === canonical(expectedSpec)
      && canonical(state.context.current_strategy_spec) === canonical(expectedSpec) && state.restored === true
      && state.trades === run.trades && state.context.trades_total === run.trades && state.markers === run.trades * 2
      && canonical(state.stats) === canonical(run.stats) && canonical(state.list) === canonical(run.trade_list)
      && state.input === run.execution.input_sha256 && canonical(state.contract) === canonical(run.execution_contract)
      && state.summary.includes(` · ${run.trades} trades · `);
    check(`retained replay survives viewport ${viewport.width}x${viewport.height}`, matches,
      { id: state.id, family: state.family, trades: state.trades, contextTrades: state.context.trades_total,
        markers: state.markers, input: state.input, summary: state.summary });
    if (viewport.width === 390) {
      await page.locator('#rightRail button[data-panel="results"]').click();
      await page.locator('#resTab-trades').click();
      await page.locator('#tradeList .tl-row[data-trade="1"]').click();
      await page.locator('#tradeSheet').waitFor({ state: 'visible' });
      const entry = run.trade_list.find(t => t['Trade #'] === 1 && /entry/i.test(t.Type));
      const exit = run.trade_list.find(t => t['Trade #'] === 1 && /exit/i.test(t.Type));
      const eastern = value => {
        const parts = Object.fromEntries(new Intl.DateTimeFormat('en-US', { timeZone: 'America/New_York',
          year: 'numeric', month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit', hourCycle: 'h23' })
          .formatToParts(new Date(value)).map(p => [p.type, p.value]));
        return `${parts.year}-${parts.month}-${parts.day} ${parts.hour}:${parts.minute} ET`;
      };
      const expectedTrade = { no: 1, side: /short/i.test(entry.Type) ? 'short' : 'long',
        entry_time: eastern(entry['Date/Time']), entry_price: Number(entry['Price USD'].toFixed(2)), entry_signal: entry.Signal,
        exit_time: eastern(exit['Date/Time']), exit_price: Number(exit['Price USD'].toFixed(2)), exit_reason: exit.Signal,
        pnl: Number(exit['Profit USD'].toFixed(2)), size: entry.Contracts };
      const selected = await page.evaluate(() => ({ trade: assistantContext().selected_trade,
        selected: document.querySelector('#tradeList .tl-row.sel')?.dataset.trade,
        title: document.querySelector('#tsTitle').textContent, run: assistantContext().screen.saved_run.id }));
      await page.locator('#tsClose').click();
      await page.locator('#rightRail button[data-panel="assistant"]').click();
      await page.locator('#asstInput').waitFor({ state: 'visible' });
      check('visible mobile Trade 1 reaches Assistant as exact actual receipt facts', selected.selected === '1'
        && selected.title.startsWith('Trade #1') && selected.run === run.run_history.id
        && canonical(selected.trade) === canonical(expectedTrade)
        && canonical(await page.evaluate(() => assistantContext().selected_trade)) === canonical(expectedTrade), selected);
      await page.locator('#symbolInput').fill('NAVTEST');
      await page.locator('#symbolMenu .row[data-sym="NAVTEST"]').click();
      await page.waitForFunction(() => symbolSelect.value === 'NAVTEST' && barProvenance.symbol === 'NAVTEST'
        && window.__screenState().state === 'ready' && !window.__chartLoading());
      check('symbol navigation clears previous retained trade selection', await page.evaluate(() => selectedTradeNo === null
        && assistantContext()?.selected_trade == null && savedRunView === null));
      await show.click(); await ready();
      check('reopening retained run does not inherit previous trade selection', await page.evaluate(() => selectedTradeNo === null
        && assistantContext().selected_trade === null && assistantContext().screen.saved_run.id) === run.run_history.id
        && new URL(page.url()).searchParams.get('symbol') === 'DEMO');
    }
  }
  check('viewport tier changes dispatch no writes or model starts', apiWrites.length === viewportWrites.api
    && browserWrites.length === viewportWrites.browser && starts.length === viewportWrites.starts);
  // Rendering a retained result on the phone opens Results and closes side panels.
  await openAssistant();
  check('export targets active conversation', (await page.locator('#asstExport').getAttribute('href')) === '/api/assistant/conversations/' + C.draft + '/export');
  report.export_control_after_viewports = await page.locator('#asstExport').evaluate(e => {
    const r = e.getBoundingClientRect();
    return { rect: { x: r.x, y: r.y, width: r.width, height: r.height },
      viewport: [innerWidth, innerHeight], panelHidden: document.querySelector('#assistantPanel').classList.contains('hidden') };
  });
  const [download] = await Promise.all([page.waitForEvent('download'), page.locator('#asstExport').click()]);
  const nativeExport = JSON.parse(await readFile(await download.path(), 'utf8'));
  check('native export downloads actual empty scratch conversation', nativeExport.format === 'pine-lab-assistant-v1' && nativeExport.conversation.id === C.draft && nativeExport.turns.length === 0 && nativeExport.events.length === 0);
  report.native_export_boundary = 'Real endpoint/file download of an empty scratch conversation. Mocked UI turn records are tested separately and were never persisted by this route.';
  const exportCount = exportRequests.length;
  const exported = await page.evaluate(async () => (await fetch(document.querySelector('#asstExport').getAttribute('href'))).json());
  check('browser export fetch targets exact mock conversation', exportRequests.length === exportCount + 1 && exportRequests.at(-1) === C.draft);
  check('export contains canonical save and actual run ID', exported.conversation.id === C.draft && exported.turns.some(t => t.run_ids.includes(run.run_history.id)) && exported.events.some(e => e.payload?.name === 'save_strategy' && canonical(e.payload.arguments.spec) === canonical(expectedSpec)));

  // Generic readiness/race invariants retain real chart responses, delayed only.
  const replayWait = held();
  const replayPattern = '**/api/runs/' + run.run_history.id + '/replay';
  await page.route(replayPattern, async route => { replayWait.receive(); await replayWait.promise; await route.continue().catch(() => {}); });
  await show.click(); await replayWait.received;
  check('pending replay immediately owns loading ticket', (await page.evaluate(() => window.__screenState())).state === 'loading');
  const loadingInput = await ask('Describe only chart data currently ready.', simple);
  check('pending replay omits stale bars and saved run', !!loadingInput.context?.screen?.loading && !loadingInput.context.screen.bars && !loadingInput.context.screen.saved_run);
  const pendingGeneration = await page.evaluate(() => window.__screenState().gen);
  await page.locator('#reloadBtn').click();
  await page.waitForFunction(g => window.__screenState().gen > g && window.__screenState().state === 'ready', pendingGeneration);
  const winningGeneration = await page.evaluate(() => window.__screenState().gen);
  replayWait.release(); await page.unroute(replayPattern); await page.waitForTimeout(300);
  check('late old replay cannot replace new readiness', await page.evaluate(g => window.__screenState().gen === g && window.__screenState().state === 'ready', winningGeneration));

  turn(C.a, 'Alpha saved question', 'ALPHA_CONVERSATION_SENTINEL');
  turn(C.b, 'Beta saved question', 'BETA_CONVERSATION_SENTINEL');
  await page.reload(); await ready(); await openAssistant();
  const aWait = held(); heldConversations.set(C.a, aWait);
  await page.locator('#asstConversation').selectOption(C.a); await aWait.received;
  await page.locator('#asstConversation').selectOption(C.b);
  await page.getByText('BETA_CONVERSATION_SENTINEL', { exact: true }).waitFor();
  aWait.release(); heldConversations.delete(C.a); await page.waitForTimeout(200);
  check('delayed A cannot overwrite newer conversation B', (await page.locator('#asstConversation').inputValue()) === C.b && !(await page.locator('#asstBody').innerText()).includes('ALPHA_CONVERSATION_SENTINEL'));
  const aAgain = held(); heldConversations.set(C.a, aAgain);
  await page.locator('#asstConversation').selectOption(C.a); await aAgain.received;
  await page.locator('#asstNewChat').click(); aAgain.release(); heldConversations.delete(C.a); await page.waitForTimeout(200);
  check('new chat invalidates pending load', (await page.locator('#asstConversation').inputValue()) === '' && !(await page.locator('#asstBody').innerText()).includes('ALPHA_CONVERSATION_SENTINEL') && (await page.locator('#asstExport').getAttribute('href')) === '#');

  // Recovery/cancel fixtures test UI dispatch, not actual process cancellation.
  nextScenario = input => { const t = turn(C.recovery, input.question, null, 'running', [run.run_history.id]); event(t, 'tool_started', { name: 'get_run', arguments: { run_id: run.run_history.id } }); return t; };
  const beforeRecovery = starts.length;
  await page.locator('#asstInput').fill('Recover this pending turn after reload.'); await page.locator('#asstSend').click();
  await page.locator('#asstStop').waitFor({ state: 'visible' });
  await page.waitForFunction(() => !document.querySelector('#asstStop').disabled);
  await page.reload(); await ready(); await openAssistant(false);
  await page.locator('#asstStop').waitFor({ state: 'visible' });
  check('reload recovers turn without duplicate start', starts.length === beforeRecovery + 1 && (await page.locator('#asstConversation').inputValue()) === C.recovery);
  await page.locator('#asstStop').click(); await settled();
  check('Stop targets recovered turn once', cancelPosts.length === 1 && cancelPosts[0].id === conversations.get(C.recovery).turns[0].id && canonical(cancelPosts[0].body) === '{}');
  const stoppedView = { body: await page.locator('#asstBody').innerText(), runLinks: await page.getByRole('button', { name: 'Show run #' + run.run_history.id + ' on chart', exact: true }).count(), logs: await page.locator('.asst-turn-log').count(), stopHidden: await page.locator('#asstStop').isHidden() };
  check('cancelled turn retains logs and run link', stoppedView.body.includes('Stopped by user; recorded actions remain.') && stoppedView.runLinks > 0 && stoppedView.logs > 0 && stoppedView.stopHidden, stoppedView);
  await page.locator('#asstNewChat').click();
  let staleTurn;
  const latePoll = held();
  nextScenario = input => { staleTurn = turn(C.stale, input.question, null, 'running'); event(staleTurn, 'tool_result', { name: 'preview_strategy', receipt: { ok: true, response: preview } }); return staleTurn; };
  await page.locator('#asstInput').fill('Hold response until after sign out.'); await page.locator('#asstSend').click();
  await page.locator('#asstStrategyCard').waitFor({ state: 'visible' });
  heldPolls.set(staleTurn.id, latePoll); await latePoll.received;
  staleTurn.status = 'completed'; staleTurn.answer = 'STALE_AFTER_LOGOUT_SENTINEL';
  await page.locator('#asstSignOut').click(); await page.locator('#asstSignIn').waitFor({ state: 'visible' });
  check('signout clears pre-existing visible draft action', await page.locator('#asstStrategyCard').isHidden());
  latePoll.release(); heldPolls.delete(staleTurn.id); await page.waitForTimeout(250);
  check('late poll after signout cannot restore answer or preview', !(await page.locator('#asstBody').innerText()).includes('STALE_AFTER_LOGOUT_SENTINEL') && await page.locator('#asstStrategyCard').isHidden() && await page.locator('#asstHistoryTools').isHidden());
  await page.setViewportSize({ width: 390, height: 844 }); await page.waitForTimeout(200);
  check('phone viewport fits horizontally (layout only)', await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1));
  check('no uncaught browser exceptions', report.errors.length === 0, report.errors);
  report.assistant_transport_starts = starts.length;
  report.actual_model_requests = 0; report.actual_auth_requests = 0;
  report.actual_engine_fixture_family = saved.family;
  report.evidence_boundary = 'Scripted Assistant transport verifies UI/state races only. Real engine fixture/replay verifies plumbing, not model interpretation, online research, process cancellation, market performance or physical mobile use.';
} catch (error) {
  report.failure = error.stack || error.message; process.exitCode = 1;
  if (page && process.env.PINELAB_REPORT) await page.screenshot({ path: process.env.PINELAB_REPORT + '.png', fullPage: true }).catch(() => {});
} finally {
  for (const item of [...heldConversations.values(), ...heldPolls.values()]) item.release();
  await browser.close(); report.finished_at = new Date().toISOString();
  if (process.env.PINELAB_REPORT) await writeFile(process.env.PINELAB_REPORT, JSON.stringify(report, null, 2) + '\n');
  console.log(JSON.stringify(report, null, 2));
}
