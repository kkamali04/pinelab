'Offline specification validation, compiler AST, versioned registry and restore integrity tests. All inputs are invented fixtures.'
import json
import os
import shutil
import sys
import tempfile
import unittest.mock as mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "viewer", "api"))
sys.path.insert(0, ROOT)

import strategy_compiler as sc
import strategy_registry as sr
import strategy_spec as ss
import pinelab_backup as pb

FAILURES = []
CHECKS = 0


def check(name, cond, detail=""):
    global CHECKS
    CHECKS += 1
    print(("PASS " if cond else "FAIL ") + name + ("  " + str(detail) if detail else ""))
    if not cond:
        FAILURES.append(name)


def rejects(fn, *a, **kw):
    try:
        fn(*a, **kw)
        return False
    except (ss.SpecError, sc.CompileError, sr.RegistryError, RuntimeError):
        return True


FIXTURE_SPEC = {'spec_version': 1, 'name': 'Synthetic schema fixture', 'direction': 'both', 'indicators': [{'id': 'average', 'kind': 'ema', 'source': 'close', 'length': 7}], 'entry': {'long': {'condition': {'op': 'and', 'terms': [{'op': 'lte', 'left': {'indicator': 'average'}, 'right': {'const': 123.0}}, {'op': 'rising', 'ref': {'indicator': 'average'}, 'bars': 1}]}}, 'short': {'condition': {'op': 'and', 'terms': [{'op': 'gte', 'left': {'indicator': 'average'}, 'right': {'const': 124.0}}, {'op': 'falling', 'ref': {'indicator': 'average'}, 'bars': 1}]}}}, 'exits': {'max_bars': 3, 'end_of_day': True, 'indicator_exit': {'long': {'op': 'cross_above', 'left': {'indicator': 'average'}, 'right': {'const': 123.5}}, 'short': {'op': 'cross_below', 'left': {'indicator': 'average'}, 'right': {'const': 123.5}}}}}


def t_validator_fuzz():
    ok = ss.validate(ss.parse_json_strict(json.dumps(FIXTURE_SPEC)), mode="save")
    check("valid_spec_accepted", isinstance(ok, dict))

    check("dup_keys_rejected", rejects(ss.parse_json_strict, '{"a":1,"a":2}'))
    check("malformed_json_rejected", rejects(ss.parse_json_strict, "{not json"))
    check("nan_literal_rejected", rejects(ss.parse_json_strict,
          json.dumps(FIXTURE_SPEC).replace("123.0", "NaN")))
    check("infinity_literal_rejected", rejects(ss.parse_json_strict,
          json.dumps(FIXTURE_SPEC).replace("123.0", "Infinity")))
    check("not_an_object_rejected", rejects(ss.parse_json_strict, "[1,2,3]"))
    check("huge_spec_rejected", rejects(ss.parse_json_strict,
          json.dumps({"pad": "x" * (ss.MAX_SPEC_BYTES + 1)})))

    deep = {"op": "gt", "left": {"const": 1}, "right": {"const": 2}}
    for _ in range(ss.MAX_BOOL_DEPTH + 2):
        deep = {"op": "and", "terms": [deep, {"op": "gt", "left": {"const": 1},
                                               "right": {"const": 2}}]}
    bad = json.loads(json.dumps(FIXTURE_SPEC))
    bad["entry"]["long"]["condition"] = deep
    check("depth_bound_rejected", rejects(ss.validate, bad, mode="save"))

    bad = json.loads(json.dumps(FIXTURE_SPEC))
    bad["indicators"][0]["length"] = 999999
    check("out_of_range_length_rejected", rejects(ss.validate, bad, mode="save"))

    bad = json.loads(json.dumps(FIXTURE_SPEC))
    bad["indicators"].append({"id": "m1", "kind": "macd", "source": "close",
                               "fast": 26, "slow": 12, "signal": 9})
    check("macd_fast_slow_cross_field_rejected", rejects(ss.validate, bad, mode="save"))

    bad = json.loads(json.dumps(FIXTURE_SPEC))
    bad["entry"]["long"]["condition"]["terms"][0]["right"]["const"] = (
        "'; DROP TABLE runs; --")
    check("injection_string_in_number_field_rejected", rejects(ss.validate, bad, mode="save"))

    bad = json.loads(json.dumps(FIXTURE_SPEC))
    bad["indicators"][0]["id"] = "__import__"
    check("python_dunder_as_id_rejected", rejects(ss.validate, bad, mode="save"),
          "id regex must reject anything that is not ^[a-z][a-z0-9_]*$ -lite, but "
          "__import__ IS lowercase+underscore, so this documents the real "
          "boundary: identifier SAFETY comes from ast_check()'s allowlist, not "
          "from the id regex alone")
    bad["indicators"][0]["id"] = "average"                                           

    bad = json.loads(json.dumps(FIXTURE_SPEC))
    bad["exits"]["indicator_exit"]["long"] = {"op": "gt", "left": {"const": 1},
                                               "right": {"const": "exec(open(1).read())"}}
    check("injection_payload_in_const_rejected", rejects(ss.validate, bad, mode="save"))

    bad = json.loads(json.dumps(FIXTURE_SPEC))
    bad["unknown_top_level_field"] = 1
    check("unknown_top_level_field_rejected", rejects(ss.validate, bad, mode="save"))

    bad = json.loads(json.dumps(FIXTURE_SPEC))
    del bad["exits"]["end_of_day"]
    bad["exits"]["end_of_day"] = False
    check("end_of_day_off_rejected", rejects(ss.validate, bad, mode="save"))

    bad = json.loads(json.dumps(FIXTURE_SPEC))
    bad["session"] = {"rth_only": True, "time_window": {"start": "09:30", "end": "10:00"}}
    check("custom_time_window_rejected_v1", rejects(ss.validate, bad, mode="save"))

    for op in ("rising", "falling"):
        bad = json.loads(json.dumps(FIXTURE_SPEC))
        bad["entry"]["long"]["condition"] = {
            "op": op, "ref": {"const": 10}, "bars": 1}
        check(f"{op}_constant_rejected_before_compile",
              rejects(sr.preview, json.dumps(bad)))

    bad = json.loads(json.dumps(FIXTURE_SPEC))
    bad["session"] = {"rth_only": False, "time_window": None}
    check("unsupported_extended_hours_rejected", rejects(ss.validate, bad, mode="save"))

    bad = json.loads(json.dumps(FIXTURE_SPEC))
    bad["entry"]["long"]["condition"]["terms"][0]["right"]["const"] = 10 ** 1000
    check("unrepresentable_integer_rejected_as_spec_error",
          rejects(sr.preview, json.dumps(bad)))


def t_ast_gate():
    canon = ss.validate(ss.parse_json_strict(json.dumps(FIXTURE_SPEC)), mode="save")
    src, _ = sc.compile_spec(canon, canon["name"])
    check("fresh_compiled_source_passes_ast_gate", _ok(sc.ast_check, src))

    tampered = src.replace(
        'if strategy.position_size > 0 and sig_exit_long:',
        'if strategy.position_size > 0 and ta.crossover(ind_average, 999.0):')
    check("ta_call_moved_into_if_test_is_rejected",
          rejects(sc.ast_check, tampered))

    tampered2 = src + "\n    __import__('os').system('echo pwned')\n"
    check("appended_forbidden_call_is_rejected", rejects(sc.ast_check, tampered2))

    tampered3 = src.replace("strategy.close_all", "strategy.cancel_everything_else")
    check("unlisted_strategy_call_is_rejected", rejects(sc.ast_check, tampered3))

    tampered4 = src.replace("ta.ema", "ta.supertrend")
    check("unlisted_ta_call_is_rejected", rejects(sc.ast_check, tampered4))


def _ok(fn, *a, **kw):
    try:
        fn(*a, **kw)
        return True
    except Exception:
        return False


def t_registry():
    home = tempfile.mkdtemp(prefix="pinelab_strategy_registry_test_")
    try:
        os.environ["PINELAB_HOME"] = home
        import importlib
        importlib.reload(sr)

        res = sr.save_spec(json.dumps(FIXTURE_SPEC))
        check("save_returns_v1", res["family"].endswith("_v1"), res["family"])

        res2 = sr.save_spec(json.dumps(FIXTURE_SPEC))
        check("second_save_same_name_is_v2", res2["family"].endswith("_v2"), res2["family"])
        check("v1_still_present_after_v2_saved",
              os.path.isfile(os.path.join(sr.STRATEGY_DIR, res["family"] + ".json")))

        names = sr.list_user_families()
        check("list_contains_both_versions",
              res["family"] in names and res2["family"] in names, names)

        loaded = sr.load_spec(res["family"])
        check("loaded_spec_matches_saved", loaded["name"] == FIXTURE_SPEC["name"])

        path = sr.ensure_script(res["family"])
        original = path.read_text(encoding="utf-8")
        path.write_text(original.replace("strategy.close_all", "os.system"), encoding="utf-8")
        regenerated_path = sr.ensure_script(res["family"])
        regenerated = regenerated_path.read_text(encoding="utf-8")
        check("dropped_in_edit_is_never_loaded_P2",
              "os.system" not in regenerated and regenerated == original)

        tmap = sr.tunable_map(res["family"])
        length_name = next(k for k in tmap if k.endswith("_length"))
        check("good_override_revalidates", _ok(
            sr.revalidate_effective, res["family"], {length_name: 21}))
        check("bad_override_is_refused", rejects(
            sr.revalidate_effective, res["family"], {length_name: 999999}))

        preview = sr.preview(json.dumps(FIXTURE_SPEC))
        check("preview_does_not_write_a_new_version",
              sorted(sr.list_user_families()) == sorted(names))
    finally:
        shutil.rmtree(home, ignore_errors=True)
        os.environ.pop("PINELAB_HOME", None)


def t_backup():
    check("hostile_family_refused", rejects(pb._validate_strategy_family, "../../etc/passwd"))
    check("missing_version_suffix_refused", rejects(pb._validate_strategy_family, "user_abc"))
    check("valid_family_accepted", _ok(pb._validate_strategy_family, "user_abc_v1"))

    data = json.dumps(FIXTURE_SPEC).encode("utf-8")
    sha = pb._sha256_bytes(data)
    home = tempfile.mkdtemp(prefix="pinelab_strategy_backup_test_")
    try:
        with mock.patch.object(pb, "_download_and_verify", lambda *a: data), \
             mock.patch.object(pb, "RestoreLeaseRenewer",
                                lambda *a, **k: mock.MagicMock(
                                    __enter__=lambda s: None, __exit__=lambda s, *a: None)), \
             mock.patch.object(pb, "_free_bytes", lambda p: 10 ** 12):
            manifest = {"manifest_sha256": "x", "manifest": {"entries": [
                {"type": "strategy", "family": "user_backup_test_v1",
                 "sha256": sha, "size": len(data)}]}}
            res = pb.perform_restore(home, "k", "h", 1, manifest)
        check("restore_reports_the_family", res.get("strategies_restored") == ["user_backup_test_v1"])
        restored_path = os.path.join(home, "strategies", "user_backup_test_v1.json")
        restored = json.loads(open(restored_path, encoding="utf-8").read())
        check("restored_spec_matches_backed_up_spec",
              restored == json.loads(data.decode("utf-8")))

        with mock.patch.object(pb, "_free_bytes", lambda p: 10 ** 12):
            bad_manifest = {"manifest_sha256": "x", "manifest": {"entries": [
                {"type": "strategy", "family": "../../escaped", "sha256": "a" * 64, "size": 10}]}}
            check("hostile_manifest_entry_refused_before_any_download",
                  rejects(pb.perform_restore, home, "k", "h", 2, bad_manifest))
    finally:
        shutil.rmtree(home, ignore_errors=True)


def main():
    t_validator_fuzz()
    t_ast_gate()
    t_registry()
    t_backup()
    print("\n%d checks run, %d failed" % (CHECKS, len(FAILURES)))
    if FAILURES:
        print("FAILED:", FAILURES)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
