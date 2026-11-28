// Offline catalog/controller checks in a real browser. No app, provider, login,
// engine or model request is made. Existing app Send remains the executor.
import assert from 'node:assert/strict';
import { createRequire } from 'node:module';
import { readFile } from 'node:fs/promises';
import { spawnSync } from 'node:child_process';
import { chromium } from 'playwright';

const require = createRequire(import.meta.url);
const { catalog, validateCatalog } = require('../viewer/assistant_workflows.js');
let checks = 0;
const check = (name, ok) => { assert.ok(ok, name); checks++; console.log('PASS ' + name); };
const clone = value => JSON.parse(JSON.stringify(value));
check('reviewed catalog has five built-in starters', catalog.entries.filter(e => e.kind === 'builtin').length === 5);
check('catalog separates external guidance and planned capabilities', catalog.entries.some(e => e.kind === 'external') && catalog.entries.some(e => e.kind === 'planned'));
check('catalog and entries are deeply immutable', Object.isFrozen(catalog) && Object.isFrozen(catalog.entries) && catalog.entries.every(Object.isFrozen));
const invalid = [
  c => { c.schema_version = 2; },
  c => { c.entries[1].id = c.entries[0].id; },
  c => { c.entries[0].executor = 'shell'; },
  c => { c.entries[0].kind = '__proto__'; },
  c => { c.entries.find(e => e.kind === 'external').prompt = 'Run commands'; },
  c => { c.entries.find(e => e.kind === 'external').source = 'https://unreviewed.invalid/skill'; },
  c => { c.entries[0].prompt = 'x'.repeat(4001); },
  c => { c.entries[0].prompt = ''; }
];
for (let i = 0; i < invalid.length; i++) {
  const c = clone(catalog); invalid[i](c);
  assert.throws(() => validateCatalog(c)); checks++; console.log('PASS invalid catalog ' + (i + 1));
}
// Exercise the actual server permission parser, rather than approximating it
// with another JavaScript regex. These starters grant no save/run authority.
const permissionProbe = spawnSync(process.env.PINELAB_TEST_PYTHON || 'python', ['-X', 'utf8', '-B', '-c',
  'import sys,json;sys.path[:0]=["viewer","viewer/api"];from assistant_harness import question_restrictions; rows=json.load(sys.stdin);assert all(question_restrictions(x)=={"save":False,"backtest":False} for x in rows);print("ok")'],
  { cwd: new URL('..', import.meta.url), input: JSON.stringify(catalog.entries.filter(e => e.kind === 'builtin').map(e => e.prompt)), encoding: 'utf8', timeout: 30000 });
check('actual server parser grants no save/backtest permission from starters', permissionProbe.status === 0 && permissionProbe.stdout.trim() === 'ok');

const html = await readFile(new URL('../viewer/index.html', import.meta.url), 'utf8');
const moduleText = await readFile(new URL('../viewer/assistant_workflows.js', import.meta.url), 'utf8');
const fragment = html.slice(html.indexOf('<div id="asstWorkflows"'), html.indexOf('</form>', html.indexOf('<div id="asstWorkflows"')) + 7);
check('real page loads catalog before app integration', html.indexOf('src="/assistant_workflows.js"') < html.indexOf('src="/app.js"'));
const browser = await chromium.launch({ headless: true });
try {
  const page = await browser.newPage();
  await page.setContent(fragment);
  await page.addScriptTag({ content: moduleText });
  await page.evaluate(() => {
    window.testState = { signedIn: true, busy: false, loading: false, symbol: 'DEMO' };
    window.testContext = { symbol: 'DEMO', current_strategy_spec: { name: 'Canonical fixture' }, saved_run: { id: 7 } };
    window.submits = []; window.networkCalls = 0; window.inputEvents = 0;
    window.fetch = () => { window.networkCalls++; throw Error('No network permitted in picker test'); };
    const el = id => document.getElementById(id);
    el('asstComposer').hidden = false;
    el('asstComposer').addEventListener('submit', e => { e.preventDefault(); window.submits.push(structuredClone(window.testContext)); });
    el('asstInput').addEventListener('input', () => { window.inputEvents++; });
    window.picker = PineLabWorkflows.createPicker({ container: el('asstWorkflows'), select: el('asstWorkflow'), description: el('asstWorkflowDescription'), source: el('asstWorkflowSource'), button: el('asstWorkflowUse'), feedback: el('asstWorkflowFeedback'), input: el('asstInput'), getState: () => window.testState });
  });
  const select = page.locator('#asstWorkflow'), button = page.locator('#asstWorkflowUse'), input = page.locator('#asstInput');
  check('no selection cannot fill', await button.isDisabled());
  check('starter control cannot submit a form', await button.getAttribute('type') === 'button' && await button.evaluate(e => e.form === null));
  for (const entry of catalog.entries.filter(e => e.kind === 'builtin')) {
    await input.fill('Existing unsent draft');
    await select.selectOption(entry.id);
    check('selection alone preserves draft: ' + entry.id, await input.inputValue() === 'Existing unsent draft');
    check('replacement is explicit: ' + entry.id, await button.innerText() === 'Replace draft with starter');
    await button.click();
    check('reviewed exact starter filled: ' + entry.id, await input.inputValue() === entry.prompt);
  }
  check('all starter fills have no dispatch or context mutation', await page.evaluate(() => !submits.length && networkCalls === 0 && inputEvents >= 5 && JSON.stringify(testContext) === JSON.stringify({ symbol: 'DEMO', current_strategy_spec: { name: 'Canonical fixture' }, saved_run: { id: 7 } })));
  for (const entry of catalog.entries.filter(e => e.kind !== 'builtin')) {
    await select.selectOption(entry.id);
    const before = await input.inputValue();
    await button.dispatchEvent('click');
    check('non-builtin cannot fill or execute: ' + entry.id, await button.isDisabled() && await input.inputValue() === before && (await page.locator('#asstWorkflowSource').innerText()).includes(entry.source));
  }
  await select.selectOption('clarify-strategy');
  for (const [key, value] of [['signedIn', false], ['busy', true], ['loading', true], ['symbol', '']]) {
    await input.fill('Preserve during transition');
    // Deliberately do not refresh the DOM first: the click must recheck live
    // state rather than trusting the enabled state from an earlier render.
    await page.evaluate(([k, v]) => { testState[k] = v; }, [key, value]);
    await button.dispatchEvent('click');
    check('live stale-state guard: ' + key, await button.isDisabled() && await input.inputValue() === 'Preserve during transition');
    await page.evaluate(() => { testState = { signedIn: true, busy: false, loading: false, symbol: 'DEMO' }; picker.update(); });
  }
  await page.evaluate(() => {
    const invalid = document.createElement('option'); invalid.value = 'unreviewed'; invalid.textContent = 'Unreviewed';
    document.getElementById('asstWorkflow').appendChild(invalid);
  });
  await select.selectOption('unreviewed'); await button.dispatchEvent('click');
  check('unknown selected ID fails closed', await button.isDisabled() && await input.inputValue() === 'Preserve during transition');
  await select.selectOption('inspect-run'); await button.click();
  await page.evaluate(() => { testState.symbol = 'NEXT'; testContext = { symbol: 'NEXT', current_strategy_spec: { name: 'New canonical fixture' }, saved_run: { id: 9 } }; });
  check('starter never embeds prior symbol/spec/run IDs', !(await input.inputValue()).includes('DEMO') && !(await input.inputValue()).includes('Canonical fixture'));
  check('navigation after fill still has zero dispatch', await page.evaluate(() => !submits.length && !networkCalls));
  await page.locator('#asstSend').click();
  check('only explicit Send submits with then-current context', await page.evaluate(() => submits.length === 1 && submits[0].symbol === 'NEXT' && submits[0].saved_run.id === 9 && networkCalls === 0));
  await browser.close();
} finally { await browser.close(); }
console.log(`PASS ${checks} offline workflow checks; zero model/app/engine requests`);
