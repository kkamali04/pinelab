#!/usr/bin/env python
"""Gates for pinelab_supervisor's manifest signature verification (R1.1 /
R1.12): good signature accepted, wrong key (test vs prod) refused, bad/
missing signature refused, tampered field refused, unknown channel fails
closed. Exit 0 only if every gate passes.

Usage: python tools/pinelab_manifest_test.py
"""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import pinelab_supervisor as sup  # noqa: E402

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives import serialization

FAILURES = []


def check(name, cond, detail=""):
    status = "PASS" if cond else "FAIL"
    print("[%s] %s %s" % (status, name, detail))
    if not cond:
        FAILURES.append(name)
    return cond


def pubkey_hex(priv):
    return priv.public_key().public_bytes(
        serialization.Encoding.Raw, serialization.PublicFormat.Raw).hex()


def base_manifest(channel="prod"):
    return {"product": "PineLab", "channel": channel, "arch": "win_amd64",
            "release_no": 2, "version": "0.1.1", "exe_sha256": "a" * 64,
            "exe_size": 12345, "min_schema": 1, "max_schema": 1}


def main():
    test_priv = Ed25519PrivateKey.generate()
    prod_priv = Ed25519PrivateKey.generate()
    wrong_priv = Ed25519PrivateKey.generate()
    pubkeys = {"prod": pubkey_hex(prod_priv), "test": pubkey_hex(test_priv)}

    # good signature, correct key for the manifest's channel
    m = base_manifest("prod")
    sig = prod_priv.sign(sup.canonical_manifest_bytes(m)).hex()
    check("good_sig_accepted", sup.verify_manifest(m, sig, pubkeys))

    m_test = base_manifest("test")
    sig_test = test_priv.sign(sup.canonical_manifest_bytes(m_test)).hex()
    check("good_test_sig_accepted", sup.verify_manifest(m_test, sig_test, pubkeys))

    # wrong key: a test-channel manifest signed with a key that isn't the
    # compiled-in test key (e.g. the prod key, or any other keypair)
    bad_sig = prod_priv.sign(sup.canonical_manifest_bytes(m_test)).hex()
    check("wrong_key_test_channel_signed_by_prod_key_refused",
          not sup.verify_manifest(m_test, bad_sig, pubkeys))
    bad_sig2 = wrong_priv.sign(sup.canonical_manifest_bytes(m)).hex()
    check("wrong_key_unrelated_keypair_refused", not sup.verify_manifest(m, bad_sig2, pubkeys))

    # a "PROD build" never compiled a test key in (placeholder, too short)
    prod_build_pubkeys = {"prod": pubkeys["prod"], "test": "PLACEHOLDER-FILL-FOR-TEST-CHANNEL"}
    check("prod_build_rejects_test_signed_manifest",
          not sup.verify_manifest(m_test, sig_test, prod_build_pubkeys))

    # bad / missing signature
    check("corrupted_signature_refused",
          not sup.verify_manifest(m, sig[:-2] + ("00" if sig[-2:] != "00" else "11"), pubkeys))
    check("missing_signature_refused", not sup.verify_manifest(m, "", pubkeys))
    check("non_hex_signature_refused", not sup.verify_manifest(m, "not-hex-at-all", pubkeys))

    # tampered field after signing - signature no longer matches
    tampered = dict(m)
    tampered["exe_sha256"] = "b" * 64
    check("tampered_field_refused", not sup.verify_manifest(tampered, sig, pubkeys))
    tampered_release = dict(m)
    tampered_release["release_no"] = 999
    check("tampered_release_no_refused", not sup.verify_manifest(tampered_release, sig, pubkeys))

    # unknown channel fails closed (no KeyError, no accidental True)
    unknown = base_manifest("staging")
    check("unknown_channel_fails_closed", not sup.verify_manifest(unknown, sig, pubkeys))

    # H1 (security audit 2026-10-08): an all-zero / small-order "test" key
    # must verify NOTHING, even a self-consistent forged signature over that
    # exact degenerate key - never silently treated as a usable trust
    # anchor. zero_pubkeys simulates the OLD fallback value directly (the
    # fix removes the fallback in pinelab_supervisor.py itself; this gate
    # also proves the independent defense-in-depth check in
    # verify_manifest_bytes rejects a degenerate key even if one is ever
    # passed in explicitly).
    all_zero = "0" * 64
    check("h1_allzero_key_flagged_degenerate", sup.pubkey_hex_is_degenerate(all_zero))
    check("h1_real_prod_key_not_flagged_degenerate",
          not sup.pubkey_hex_is_degenerate(pubkeys["prod"]))
    zero_pubkeys = {"prod": pubkeys["prod"], "test": all_zero}
    m_zero_channel = base_manifest("test")
    # The forged (R, s=0) signature mathematically self-consistent with the
    # all-zero point's order-4 torsion subgroup (see repro in the audit) -
    # must still be refused because the key itself is rejected before any
    # verify() call is attempted.
    forged_sig_hex = (
        "ecffffffffffffffffffffffffffffffffffffffffffffffffffffffffffff7f"
        + "00" * 32
    )
    check("h1_forged_sig_over_allzero_key_refused",
          not sup.verify_manifest(m_zero_channel, forged_sig_hex, zero_pubkeys))
    check("h1_allzero_key_also_refuses_a_genuinely_unsigned_blank_sig",
          not sup.verify_manifest(m_zero_channel, "00" * 64, zero_pubkeys))
    # And the other 3 small-order points in that same torsion subgroup
    # (identity, the order-2 point, and -A) are flagged too.
    for other_degenerate in (
        "01" + "00" * 31,                                              # identity
        "ecffffffffffffffffffffffffffffffffffffffffffffffffffffffffffff7f",  # order-2 point
        "00" * 31 + "80",                                               # -A (order 4)
    ):
        check("h1_small_order_point_flagged_%s" % other_degenerate[:8],
              sup.pubkey_hex_is_degenerate(other_degenerate))

    # H1: a build with ALLOW_TEST_KEY=True but no real test key configured
    # (pinelab_build.TEST_PUBKEY_HEX="" and no env override - the exact
    # misconfigured-build scenario the audit flagged) must end up with
    # TEST_PUBKEY_HEX = None, never the old "0"*64 fallback, so the "test"
    # channel verifies nothing instead of trusting a degenerate key.
    import importlib
    import pinelab_build as bld
    saved_allow, saved_test_hex = bld.ALLOW_TEST_KEY, bld.TEST_PUBKEY_HEX
    saved_env = os.environ.pop("PINELAB_TEST_PUBKEY_OVERRIDE", None)
    try:
        bld.ALLOW_TEST_KEY = True
        bld.TEST_PUBKEY_HEX = ""
        importlib.reload(sup)
        check("h1_no_zero_fallback_when_unconfigured", sup.TEST_PUBKEY_HEX is None)
        check("h1_unconfigured_test_channel_verifies_nothing",
              not sup.verify_manifest(m_zero_channel, forged_sig_hex,
                                       {"prod": pubkeys["prod"], "test": sup.TEST_PUBKEY_HEX}))
    finally:
        bld.ALLOW_TEST_KEY, bld.TEST_PUBKEY_HEX = saved_allow, saved_test_hex
        if saved_env is not None:
            os.environ["PINELAB_TEST_PUBKEY_OVERRIDE"] = saved_env
        importlib.reload(sup)

    if FAILURES:
        print("FAILED: %s" % ", ".join(FAILURES))
        return 1
    print("ALL GATES PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main())
