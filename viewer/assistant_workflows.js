/* Reviewed prompt starters for the existing bounded app agent. No executors,
 * provider adapters or remote skill loading are installed by this catalog. */
(function (root) {
  'use strict';
  const catalog = {
    schema_version: 1,
    catalog_version: '2026-11-22.1',
    reviewed_on: '2026-11-22',
    entries: [
      {
        id: 'clarify-strategy', kind: 'builtin', title: 'Clarify / create a strategy',
        description: 'Turn an idea into precise supported rules before saving or testing.',
        prompt: 'Help me create a supported strategy for my current chart. Ask me for any missing direction, exact entry trigger, and exit/risk rules instead of inventing them. Then preview the canonical rules and explain the actual execution assumptions. Preview only; do not save or run anything yet.',
        source: ''
      },
      {
        id: 'inspect-run', kind: 'builtin', title: 'Inspect the current retained run',
        description: 'Read the selected saved result, actual trades and provenance.',
        prompt: 'Inspect the retained run currently selected on my chart using its actual stored receipt and trades. Explain its rules, original metric units, data and execution assumptions, notable losses and evidence limits. If no retained run is selected, ask me to open one from History. Do not save or run anything.',
        source: ''
      },
      {
        id: 'compare-runs', kind: 'builtin', title: 'Discover / compare retained runs',
        description: 'Find existing results on this chart symbol; compare compatible evidence.',
        prompt: 'Discover existing retained runs for my current chart symbol. If the pair to compare is unclear, show a short list of actual run IDs and strategy names and ask me which two. Inspect the selected receipts and compare only compatible inputs and execution contracts. Explain missing evidence honestly. Do not rerun strategies to discover results, and do not save or run anything.',
        source: ''
      },
      {
        id: 'three-variants', kind: 'builtin', title: 'Plan a three-variant comparison',
        description: 'Freeze one tunable and three exact candidates, then request runs when ready.',
        prompt: 'Help me plan a bounded three-variant exploratory comparison of the selected canonical strategy on my current chart. Preview only: ask for the base strategy, one tunable, and its exact three values if any are missing. Freeze exactly three candidates and explain the unchanged execution assumptions. Do not save or run anything yet. Explain that cached-history results are exploratory/in sample, not a held-out profitability test. I will explicitly request the runs when ready.',
        source: ''
      },
      {
        id: 'learn-concept', kind: 'builtin', title: 'Explain / teach a concept',
        description: 'Learn from the strategy or result in front of you, with evidence and limits.',
        prompt: 'Help me understand one concept in the strategy or retained result on my current chart. Ask which concept if it is unclear. Explain it in plain language using actual app evidence and a clearly labeled hypothetical example where useful; distinguish the example from observed results. Explain the strongest limitation and give me one short teach-back question. Do not claim current web research, and do not save or run anything.',
        source: ''
      },
      {
        id: 'external-setup', kind: 'external', title: 'Set up with your coding agent',
        description: 'External-agent skill: open this repository in your usual coding agent and ask it to read the setup skill. This picker does not run installation commands.',
        prompt: '', source: 'skills/pinelab-setup/SKILL.md'
      },
      {
        id: 'external-research', kind: 'external', title: 'Rigorous research / experiment record',
        description: 'External-agent skill: source research, explicit hypotheses, search accounting and trial records. Available tools depend on your external agent; these skills are not automatically executed here.',
        prompt: '', source: 'skills/pinelab-experiments/SKILL.md'
      },
      {
        id: 'external-tutor', kind: 'external', title: 'Practice with a structured tutor',
        description: 'External-agent skill: short diagnostics, one question at a time, observed learning evidence and review. This does not install an embedded tutor mode or learning database.',
        prompt: '', source: 'skills/pinelab-tutor/SKILL.md'
      },
      {
        id: 'overnight', kind: 'planned', title: 'Durable overnight studies',
        description: 'Planned: no cross-restart overnight study controller or protected train/validation/holdout execution is installed. Use a small bounded comparison and preserve its receipts.',
        prompt: '', source: 'docs/ROADMAP.md'
      },
      {
        id: 'providers-research', kind: 'planned', title: 'Claude / embedded web research',
        description: 'Planned: the embedded provider is ChatGPT. This catalog adds neither a Claude adapter nor browser, shell or arbitrary-code tools.',
        prompt: '', source: 'docs/ROADMAP.md'
      }
    ]
  };
  const kinds = Object.freeze({ builtin: 'Built-in prompt starters', external: 'External-agent skills', planned: 'Planned capabilities' });
  const sources = new Set(['', 'skills/pinelab-setup/SKILL.md', 'skills/pinelab-experiments/SKILL.md', 'skills/pinelab-tutor/SKILL.md', 'docs/ROADMAP.md']);
  const exact = (value, keys) => value && typeof value === 'object' && !Array.isArray(value)
    && Object.keys(value).sort().join('|') === [...keys].sort().join('|');
  function validateCatalog(value) {
    if (!exact(value, ['schema_version', 'catalog_version', 'reviewed_on', 'entries'])
        || value.schema_version !== 1 || !/^\d{4}-\d{2}-\d{2}\.\d+$/.test(value.catalog_version)
        || !/^\d{4}-\d{2}-\d{2}$/.test(value.reviewed_on)
        || !Array.isArray(value.entries) || !value.entries.length || value.entries.length > 20) {
      throw new Error('Unsupported workflow catalog');
    }
    const ids = new Set();
    for (const entry of value.entries) {
      if (!exact(entry, ['id', 'kind', 'title', 'description', 'prompt', 'source'])
          || typeof entry.id !== 'string' || !/^[a-z][a-z0-9-]{1,49}$/.test(entry.id) || ids.has(entry.id)
          || !Object.hasOwn(kinds, entry.kind)
          || typeof entry.title !== 'string' || !entry.title.trim() || entry.title.length > 80
          || typeof entry.description !== 'string' || !entry.description.trim() || entry.description.length > 600
          || typeof entry.prompt !== 'string' || entry.prompt.length > 4000
          || !sources.has(entry.source)
          || (entry.kind === 'builtin' ? !entry.prompt.trim() || entry.source !== '' : entry.prompt !== '' || !entry.source)) {
        throw new Error('Invalid workflow catalog entry');
      }
      ids.add(entry.id);
    }
    return value;
  }
  function freeze(value) {
    if (value && typeof value === 'object') { Object.values(value).forEach(freeze); Object.freeze(value); }
    return value;
  }
  freeze(validateCatalog(catalog));

  // Deliberately has no submit, fetch, tool or context callback. A click fills
  // text only. The normal Send handler captures the then-current chart/spec.
  function createPicker({ container, select, description, source, button, feedback, input, getState }) {
    if (![container, select, description, source, button, feedback, input].every(Boolean) || typeof getState !== 'function') {
      throw new Error('Incomplete workflow picker');
    }
    const doc = select.ownerDocument;
    select.textContent = '';
    const placeholder = doc.createElement('option');
    placeholder.value = ''; placeholder.textContent = 'Choose a workflow…'; select.appendChild(placeholder);
    for (const [kind, label] of Object.entries(kinds)) {
      const group = doc.createElement('optgroup'); group.label = label;
      for (const entry of catalog.entries.filter(e => e.kind === kind)) {
        const option = doc.createElement('option'); option.value = entry.id; option.textContent = entry.title; group.appendChild(option);
      }
      select.appendChild(group);
    }
    container.dataset.catalogVersion = catalog.catalog_version;
    container.hidden = false;
    const selected = () => catalog.entries.find(entry => entry.id === select.value);
    function reason(state) {
      if (!state || state.signedIn !== true) return 'Connect ChatGPT to use a built-in starter.';
      if (state.busy) return 'Wait for the current Assistant operation to finish.';
      if (state.loading) return 'Wait for the chart and chat history to finish loading.';
      if (!state.symbol) return 'Choose a chart symbol first.';
      return '';
    }
    function update() {
      const entry = selected(), state = getState();
      select.disabled = !!state?.busy;
      const blocked = reason(state);
      button.disabled = !entry || entry.kind !== 'builtin' || !!blocked;
      button.textContent = input.value.trim() ? 'Replace draft with starter' : 'Use starter';
      description.textContent = entry ? `${kinds[entry.kind]} · ${entry.description}`
        : 'Built-in starters prepare a message for review. External skills and planned capabilities are labeled separately.';
      source.textContent = entry?.source ? `Repository file: ${entry.source}` : '';
      source.hidden = !entry?.source;
      feedback.textContent = entry?.kind === 'builtin' && blocked ? blocked
        : entry && entry.kind !== 'builtin' ? 'Guidance only; this is not an embedded executable workflow.'
        : 'Fills the composer only. Review or edit, then press Send. No action starts from this picker.';
    }
    function fill() {
      // Recheck live state even if a stale render left the button enabled.
      const entry = selected(), blocked = reason(getState());
      if (!entry || entry.kind !== 'builtin' || blocked) { update(); return false; }
      input.value = entry.prompt;
      input.dispatchEvent(new doc.defaultView.Event('input', { bubbles: true }));
      input.focus({ preventScroll: true });
      update();
      feedback.textContent = 'Starter added. Review or edit it, then press Send when ready.';
      return true;
    }
    select.addEventListener('change', update);
    button.addEventListener('click', fill);
    input.addEventListener('input', update);
    update();
    return Object.freeze({ update });
  }
  const api = Object.freeze({ catalog, validateCatalog, createPicker });
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  else root.PineLabWorkflows = api;
})(typeof window === 'undefined' ? globalThis : window);
