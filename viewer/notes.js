// notes.js — a per-symbol notes pad, as TradingView has in its right-hand rail.
//
// WHAT THIS IS, STATED NARROWLY
//   Personal research notes, stored in THIS browser, with a button that copies
//   them all out as text so they can be pasted to someone else by hand. That is
//   the whole claim. It is not sync, it is not shared, and a note here is not a
//   safe home for a correction somebody else has to see - if a number is wrong,
//   fix the number.
//
// WHY THIS PANEL AND NOT THE OTHER RAIL ICONS
//   TradingView's rail also carries alerts, news, an economic calendar, hotlists
//   and ideas. None of those are wired up here. That is a statement about what
//   this project has connected, not a claim that they cannot be built.
//
// WHAT KEEPS BITING, AND WHAT NOW GUARDS IT
//   Every guard below exists because something was measured being destroyed:
//   a full quota lost a note while the panel still said "saved"; an unreadable
//   payload read as {} and the next keystroke replaced every other note; blanking
//   the box deleted a note with no undo (twice, during this round's own testing);
//   and switching symbol threw away an edit that had failed to save.
window.PineNotes = (function () {
  const KEY = 'pinelab.notes';
  const TRASH = 'pinelab.notes.lastDeleted';

  let host = null, area = null, label = null;
  let symbol = null;
  let saveTimer = null;

  // "The store is there but I could not read it properly." Distinct from "there
  // are no notes", and conflating the two is what allowed a silent overwrite.
  let unreadable = false;

  // Edits that FAILED to persist, kept per symbol so switching away does not
  // discard them. Cleared only when the same text saves successfully.
  const failedDrafts = new Map();

  const listeners = [];
  function notify() { for (const fn of listeners.slice()) { try { fn(); } catch (e) {} } }

  function getRaw(k) {
    // Reading can throw too (storage disabled entirely), so it is inside the try.
    try { return localStorage.getItem(k); } catch (e) { return undefined; }
  }
  function validNote(n) {
    return !!n && typeof n === 'object' && typeof n.text === 'string'
           && typeof n.at === 'string';
  }

  // Returns only the records that are actually notes. Anything else - a broken
  // payload, a null entry, a text field holding a number - marks the store
  // unreadable, which BLOCKS writing. Readable notes still display; they just
  // cannot be overwritten while something unexplained sits beside them.
  function all() {
    const raw = getRaw(KEY);
    if (raw === undefined) { unreadable = true; return {}; }
    if (raw === null || raw === '') { unreadable = false; return {}; }
    let parsed;
    try { parsed = JSON.parse(raw); } catch (e) { unreadable = true; return {}; }
    if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) {
      unreadable = true; return {};
    }
    const out = {};
    let bad = false;
    for (const k of Object.keys(parsed)) {
      if (validNote(parsed[k])) out[k] = parsed[k]; else bad = true;
    }
    unreadable = bad;
    return out;
  }

  // true only when the bytes are on disk. Never overwrites a store it could not
  // read; keeps the original under a dated key instead, once.
  function writeAll(obj) {
    if (unreadable) {
      const raw = getRaw(KEY);
      if (raw) {
        try {
          const already = Object.keys(localStorage).some((k) => k.startsWith(KEY + '.corrupt.'));
          if (!already) localStorage.setItem(KEY + '.corrupt.' + Date.now(), raw);
        } catch (e) {}
      }
      return false;
    }
    try { localStorage.setItem(KEY, JSON.stringify(obj)); return true; }
    catch (e) { return false; }
  }

  function noteFor(sym) {
    const n = all()[sym];
    return validNote(n) ? n : null;
  }

  function setStamp(text) {
    const s = document.getElementById('noteStamp');
    if (s) s.textContent = text;
  }

  function failMessage() {
    return unreadable
      ? 'NOT SAVED - existing notes are unreadable, nothing overwritten'
      : 'NOT SAVED - browser storage refused the write';
  }

  // Saves the textarea into the CURRENT symbol. Returns true only if it landed.
  function save() {
    if (!symbol || !area) return false;
    const obj = all();
    const text = area.value;
    const prev = obj[symbol];

    if (text.trim() === '') {
      if (!prev) { failedDrafts.delete(symbol); notify(); return true; }
      // Deleting is allowed, but only once the recovery copy is SAFE. If the
      // trash write fails we keep the note rather than destroy it: a delete you
      // cannot undo is worse than a delete that did not happen.
      let parked = false;
      const payload = JSON.stringify({ symbol, text: prev.text, at: prev.at });
      try {
        localStorage.setItem(TRASH, payload);
        // Compare the WHOLE value. Checking that the read-back merely contains
        // the symbol would accept a stale trash entry from an earlier delete.
        parked = getRaw(TRASH) === payload;
      } catch (e) { parked = false; }
      if (!parked) {
        // The blank IS the pending edit. Without recording it, switching away and
        // back silently reinstated the saved note and the deletion you asked for
        // vanished without a word.
        failedDrafts.set(symbol, text);
        setStamp('NOT DELETED - could not store a recovery copy, note kept');
        notify();
        return false;
      }
      delete obj[symbol];
      const okDel = writeAll(obj);
      if (!okDel) {
        failedDrafts.set(symbol, text);
        setStamp(failMessage());
        notify();
        return false;
      }
      failedDrafts.delete(symbol);
      markRail(); notify();
      return true;
    }

    // Preserve the saved-at date when nothing changed. Re-stamping on every blur,
    // symbol switch and unload made "modification date" mean "last time you
    // looked at it", which is worse than no date.
    const at = (prev && prev.text === text) ? prev.at : new Date().toISOString();
    obj[symbol] = { text, at };
    const ok = writeAll(obj);
    if (ok) failedDrafts.delete(symbol);
    else failedDrafts.set(symbol, text);
    markRail();
    if (ok) stamp(); else setStamp(failMessage());
    notify();
    return ok;
  }

  function stamp() {
    const n = noteFor(symbol);
    if (!n) { setStamp('not saved yet'); return; }
    const d = new Date(n.at);
    setStamp(`saved ${d.toLocaleDateString()} ${d.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })}`);
  }

  function markRail() {
    const b = document.querySelector('#rightRail button[data-panel="notes"]');
    if (b) b.classList.toggle('has-note', !!noteFor(symbol));
  }

  function readTrash() {
    const raw = getRaw(TRASH);
    if (!raw) return null;
    try {
      const t = JSON.parse(raw);
      return (t && typeof t.symbol === 'string' && typeof t.text === 'string') ? t : null;
    } catch (e) { return null; }
  }

  return {
    init(panelEl, textareaEl, labelEl) {
      host = panelEl; area = textareaEl; label = labelEl;
      if (!area || area.dataset.wired) return;
      area.dataset.wired = '1';
      area.addEventListener('input', () => {
        clearTimeout(saveTimer);
        saveTimer = setTimeout(save, 400);
      });
      area.addEventListener('blur', () => { clearTimeout(saveTimer); save(); });
      window.addEventListener('beforeunload', () => { clearTimeout(saveTimer); save(); });
    },

    setSymbol(sym) {
      // Flush the outgoing symbol first, or typing then switching writes your
      // text onto the new symbol. If that flush FAILS the text is held in
      // failedDrafts, so the edit survives the switch and comes back with you.
      if (symbol && area) { clearTimeout(saveTimer); save(); }
      symbol = sym;
      if (label) label.textContent = sym || '—';
      const draft = failedDrafts.get(sym);
      if (area) {
        const n = noteFor(sym);
        area.value = (draft !== undefined) ? draft : (n ? n.text : '');
        area.placeholder = `Notes for ${sym || 'this symbol'} - what you saw, what to check next.`;
      }
      markRail();
      if (draft !== undefined) setStamp(failMessage()); else stamp();
      notify();
    },

    onChange(fn) {
      listeners.push(fn);
      return () => { const i = listeners.indexOf(fn); if (i >= 0) listeners.splice(i, 1); };
    },

    // Every note as one text block, for pasting to another person by hand.
    exportAll() {
      const obj = all();
      const syms = Object.keys(obj).sort();
      if (!syms.length) return '';
      const NL = String.fromCharCode(10);
      const lines = ['Pine Lab notes - exported ' + new Date().toISOString(), ''];
      for (const sym of syms) {
        lines.push(`## ${sym}   (saved ${obj[sym].at})`);
        lines.push(obj[sym].text.trim());
        lines.push('');
      }
      return lines.join(NL);
    },

    // Symbols with unsaved edits. An export that quietly omits the edit you are
    // trying to hand over is worse than no export.
    unsaved() { return [...failedDrafts.keys()]; },

    index() {
      const obj = all();
      return Object.keys(obj).sort().map((sym) => ({
        symbol: sym, at: obj[sym].at,
        preview: obj[sym].text.trim().slice(0, 48),
        unsaved: failedDrafts.has(sym),
      }));
    },

    // The single most recent deletion. It carries its OWN symbol, so recovery
    // cannot paste it onto whatever happens to be on screen, and it refuses
    // rather than overwrite a note that exists there now.
    deleted() { const t = readTrash(); return t ? { symbol: t.symbol, text: t.text } : null; },

    recoverDeleted() {
      const t = readTrash();
      if (!t) return { ok: false, reason: 'nothing-deleted' };
      const obj = all();
      if (unreadable) return { ok: false, reason: 'store-unreadable' };
      if (obj[t.symbol]) return { ok: false, reason: 'occupied', symbol: t.symbol };
      // An unsaved replacement is still somebody's text. Overwriting it because it
      // never reached storage would destroy the newer note to restore the older.
      if (failedDrafts.has(t.symbol)) return { ok: false, reason: 'occupied-unsaved', symbol: t.symbol };
      // And text still sitting in the box, typed within the last 400ms and not yet
      // debounced to storage, is occupancy too. failedDrafts only learns about an
      // edit once a save has FAILED; an edit that has not been attempted yet is
      // invisible to it, and restoring over it would swallow what was just typed.
      if (symbol === t.symbol && area && area.value.trim() !== '') {
        return { ok: false, reason: 'occupied-pending', symbol: t.symbol };
      }
      obj[t.symbol] = { text: t.text, at: (typeof t.at === 'string' ? t.at : new Date().toISOString()) };
      if (!writeAll(obj)) return { ok: false, reason: 'write-failed', symbol: t.symbol };
      try { localStorage.removeItem(TRASH); } catch (e) {}
      if (symbol === t.symbol && area) { area.value = t.text; stamp(); }
      markRail(); notify();
      return { ok: true, symbol: t.symbol };
    },

    get symbol() { return symbol; },
    read(sym) { const n = noteFor(sym || symbol); return n ? n.text : null; },
    flush() { clearTimeout(saveTimer); return save(); },
  };
})();
