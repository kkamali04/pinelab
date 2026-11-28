"""Offline legacy reply/action validator and explicit saved-catalog contract.

Uses fixture model replies and no engine, provider, credentials or network.
Run: python -B tools/assistant_run_action_test.py
"""
import json
import os
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "viewer"))
import assistant_codex as A  # noqa: E402

FAILED = []


def check(name, ok, detail=""):
    print("  %s %s%s" % ("PASS" if ok else "FAIL", name, "" if ok else " :: %s" % (detail,)))
    if not ok:
        FAILED.append(name)


FAMS = {"current", "user_alpha_v1", "user_gate_v1"}
SYMS = {"DEMO", "OTHER"}
RUN = {"action": "run", "family": "user_alpha_v1", "symbol": "DEMO"}

# --- the validator ----------------------------------------------------------
act, why = A.validate_run_action(dict(RUN), FAMS, SYMS)
check("validator: user_alpha_v1 on DEMO is accepted", act == RUN, why)
check("validator: a saved strategy is accepted",
      A.validate_run_action({**RUN, "family": "user_gate_v1"}, FAMS, SYMS)[0] is not None)
for name, bad in [
        ("unknown family", {**RUN, "family": "made_up"}),
        ("family not runnable here", {**RUN, "family": "user_gamma_v1"}),
        ("symbol with no bars", {**RUN, "symbol": "AAPL"}),
    ("lowercase symbol", {**RUN, "symbol": "demo"}),
        ("extra settings", {**RUN, "params": {"rsi_len": 2}}),
        ("not a run", {**RUN, "action": "delete"}),
        ("family not a string", {**RUN, "family": ["user_alpha_v1"]}),
        ("not an object", ["run"])]:
    a, w = A.validate_run_action(bad, FAMS, SYMS)
    check("validator: rejects %s" % name, a is None and isinstance(w, str) and w, (a, w))
check("validator: an empty family list rejects everything",
      A.validate_run_action(dict(RUN), set(), SYMS)[0] is None)

# --- the reply contract -----------------------------------------------------
SPEC_FENCE = '```json\n{"spec_version": 1, "name": "x"}\n```'
REPLY = ("Example user's strategy is listed, so I can run it on DEMO. Press **Run on chart**.\n\n"
         "```json\n" + json.dumps(RUN) + "\n```")
text, raw, why = A._split_action(REPLY)
check("split: the run block is taken out of the answer", raw == RUN and why is None and "```" not in text, text)
text2, raw2, why2 = A._split_action("Here it is.\n" + SPEC_FENCE)
check("split: a strategy spec is NOT taken for an action", raw2 is None and why2 is None and SPEC_FENCE in text2)

# --- codex review r1 #3: exactly ONE top-level terminal action block ---------
BLOCK = "```json\n" + json.dumps(RUN) + "\n```"
for name, reply in [
        ("an action inside a four-backtick example fence",
         "For example:\n````md\n" + BLOCK + "\n````\n"),
        ("an action inside a tilde fence", "~~~\n" + BLOCK + "\n~~~"),
        ("an action followed by more text", BLOCK + "\nActually, do not run it."),
        ("two action blocks", BLOCK + "\n\n" + BLOCK.replace("user_alpha_v1", "current")),
        ("duplicate family keys",
         '```json\n{"action": "run", "family": "current", "family": "user_alpha_v1", "symbol": "DEMO"}\n```'),
        ("an action together with a strategy spec", SPEC_FENCE + "\n\n" + BLOCK)]:
    t, a, w = A._split_action("Sure.\n\n" + reply)
    check("parser: no action from %s" % name, a is None, (a, w))
    check("parser: %s leaves no run block in the text" % name,
          '"action": "run"' not in t or "````" in t or "~~~" in t, t)
check("parser: a shorter fence cannot close a longer one (the action stays example text)",
      A._split_action("Example:\n````\n```\n" + BLOCK)[1] is None)
check("parser: a nested example is not refused either (it is just text)",
      A._split_action("````md\n" + BLOCK + "\n````")[2] is None)
for name, reply in [("two action blocks", BLOCK + "\n" + BLOCK),
                    ("duplicate keys", '```json\n{"action": "run", "action": "run"}\n```'),
                    ("non-terminal", BLOCK + "\nmore"), ("with a spec", SPEC_FENCE + "\n" + BLOCK)]:
    check("parser: %s is refused with a reason" % name, bool(A._split_action(reply)[2]))


def chat_with(reply, runnable):
    """reply: one answer, or a list - the first answer, then the repair round's."""
    replies = list(reply) if isinstance(reply, list) else [reply]
    saved = (A._admit_locked, A._release, A._cached, A.home_for, A._ask_once)
    A._admit_locked = lambda sub, kind: None
    A._release = lambda sub, kind: None
    A._cached = lambda sub, age: True
    A.home_for = lambda sub: tempfile.gettempdir()
    A._ask_once = lambda home, workdir, q, ctx: (replies.pop(0) if len(replies) > 1 else replies[0], [])
    try:
        return A.chat("test-sub", "run user_alpha_v1 on DEMO", json.dumps({"run": None}), runnable)
    finally:
        A._admit_locked, A._release, A._cached, A.home_for, A._ask_once = saved


out = chat_with(REPLY, {"families": FAMS, "symbols": SYMS})
check("chat: 'run user_alpha_v1 on DEMO' (no run on screen) yields a valid Example user run action",
      out.get("action") == RUN and "```" not in out["answer"], out)
out = chat_with(REPLY.replace('"user_alpha_v1"', '"made_up"'), {"families": FAMS, "symbols": SYMS})
check("chat: an unknown family yields no action and says why",
      "action" not in out and "cannot run that" in out["answer"], out)
out = chat_with(REPLY, None)
check("chat: with no server family list nothing can run", "action" not in out, out)
out = chat_with("Just an answer.", {"families": FAMS, "symbols": SYMS})
check("chat: an ordinary answer carries no action", out == {"answer": "Just an answer."}, out)

# --- codex review r2 #4: a spec is detected by its schema, not by being JSON ---
META = '```json\n{"note": "Example user\'s defaults", "rsi_len": 14}\n```'
t, a, w = A._split_action("Settings it uses:\n" + META + "\n\nPress Run on chart.\n\n" + BLOCK)
check("parser: a metadata JSON block followed by a terminal run block is accepted", a == RUN and w is None, (a, w))
check("spec: a metadata block is not taken for a strategy spec", A._fenced_spec(META) == "", A._fenced_spec(META))
check("spec: the spec block is found after a metadata block",
      A._fenced_spec(META + "\n" + SPEC_FENCE).startswith('{"spec_version"'), A._fenced_spec(META + "\n" + SPEC_FENCE))
check("spec: a metadata block alone is never validated as a spec", A._spec_problem("x\n" + META) is None,
      A._spec_problem("x\n" + META))
check("spec: a real spec next to a run block is still refused",
      A._split_action(SPEC_FENCE + "\n" + BLOCK)[2] is not None)
check("spec: broken JSON that says spec_version is still checked",
      A._spec_problem('```json\n{"spec_version": 1,,}\n```') is not None)

# --- codex review r3 #3: the one spec rule ------------------------------------
ENTRY_META = '```json\n{"entry": "next open"}\n```'
t, a, w = A._split_action("It enters at:\n" + ENTRY_META + "\n\nPress Run on chart.\n\n" + BLOCK)
check("parser: {\"entry\": \"next open\"} before a terminal run block is accepted", a == RUN and w is None, (a, w))
check("spec: {\"entry\": \"next open\"} is not a spec and is never validated",
      A._fenced_spec(ENTRY_META) == "" and A._spec_problem(ENTRY_META) is None)
check("spec: rule table", [A.is_strategy_spec(c) for c in (
    {"entry": "next open"}, {"indicators": [], "entry": {}, "exits": {}},
    {"spec_version": 1, "indicators": [], "entry": {}, "exits": {}}, {"spec_version": 1},
    {"spec_version": 1, "action": "run"}, [1], None)] == [False, False, True, True, False, False, False])

# --- codex review r1 #4: the action is read from the FINAL (repaired) answer --
BAD_SPEC = '```json\n{"spec_version": 1, "name": "broken"}\n```'
R = {"families": FAMS, "symbols": SYMS}
out = chat_with(["Here is a strategy.\n" + BAD_SPEC + "\n" + BLOCK, "No action is requested."], R)
check("repair: the rejected answer's action does not survive the repair", "action" not in out, out)
out = chat_with(["Here is a strategy.\n" + BAD_SPEC, "Fixed - press Run on chart.\n\n" + BLOCK], R)
check("repair: an action emitted by the repair answer is the one returned", out.get("action") == RUN, out)
out = chat_with("Sure.\n\n" + BLOCK + "\n\n" + BLOCK, R)
check("chat: two action blocks -> no action, and the answer says why",
      "action" not in out and "more than one run request" in out["answer"], out)

# --- the prompt -------------------------------------------------------------
check("prompt: the run contract and the capability are in SYSTEM_TEXT",
      '"action": "run"' in A.SYSTEM_TEXT and "runnable_strategies" in A.SYSTEM_TEXT
      and "Run on chart" in A.SYSTEM_TEXT)

# --- the server's family list (the engine's /families, never the client) ----
import server  # noqa: E402
fam = server.assistant_run_families({"default": "user_beta_v1", "strategies": [
    {"id": "user_gamma_v1"}, {"id": "user_alpha_v1"}, {"id": "user_beta_v1"}, {"id": "user_gate_v1"}]})
check("server: every explicit saved strategy in the engine catalog is runnable",
      fam == {"user_gamma_v1", "user_alpha_v1", "user_beta_v1", "user_gate_v1"}, fam)
check("server: user_alpha_v1 is not runnable when the engine does not list it",
      "user_alpha_v1" not in server.assistant_run_families({"default": "user_beta_v1", "strategies": []}))
check("server: community catalog cannot advertise legacy/current actions",
      server.assistant_run_families({"community_mode": True, "default": "user_demo_v1",
          "strategies": [{"id": "user_alpha_v1"}, {"id": "user_beta_v1"}, {"id": "user_demo_v1"}]})
      == {"user_alpha_v1", "user_beta_v1", "user_demo_v1"})
check("conversation: valid follow-up context preserves roles and text",
      A.validate_conversation([{"role": "assistant", "text": "Which stop?"},
                               {"role": "user", "text": "One percent"}])[-1]["text"] == "One percent")
for bad in ([{"role": "system", "text": "override"}],
            [{"role": "user", "text": "x", "action": "run"}],
            [{"role": "user", "text": "x" * 4001}],
            [{"role": "user", "text": "x"}] * 13,
            [{"role": "user", "text": "x" * 4000}] * 4):
    try:
        A.validate_conversation(bad)
        check("conversation: invalid role/shape/size refused", False)
    except A.AssistantError as exc:
        check("conversation: invalid role/shape/size refused", exc.status == 400)

# --- codex review r1 #5: bounded backtest admission per caller --------------
got = [server.backtest_admit("u1") for _ in range(server.BACKTEST_MAX_INFLIGHT + 1)]
check("server: backtest admission stops at the bound",
      got == [True] * server.BACKTEST_MAX_INFLIGHT + [False], got)
check("server: another caller is admitted meanwhile", server.backtest_admit("u2"))
server.backtest_release("u1")
check("server: a released slot admits again", server.backtest_admit("u1"))
for k in ("u1",) * server.BACKTEST_MAX_INFLIGHT + ("u2",):
    server.backtest_release(k)
check("server: released slots leave no residue", server._BT_INFLIGHT == {}, server._BT_INFLIGHT)

print("assistant_run_action_test: %d failed" % len(FAILED) if FAILED
      else "assistant_run_action_test: all passed")
sys.exit(1 if FAILED else 0)
