"""A build trusts ONLY its own compiled channel (codex round-4 P1).

A prod build must refuse a test-signed release even when a test key is
present, and a test-channel build must refuse prod-channel manifests.
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey  # noqa: E402
from cryptography.hazmat.primitives import serialization  # noqa: E402
import pinelab_build  # noqa: E402
import pinelab_supervisor as sup  # noqa: E402

fails = 0


def check(name, ok):
    global fails
    fails += not ok
    print(("PASS " if ok else "FAIL ") + name)


key = Ed25519PrivateKey.generate()
pub = key.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw).hex()
sup.TEST_PUBKEY_HEX = pub                      # simulate a present test key
m = json.dumps({"product": sup.PRODUCT, "channel": "test", "release_no": 2}).encode()
sig = key.sign(m)

pinelab_build.CHANNEL = "test"
check("test build accepts its own test-signed manifest", sup.verify_manifest_bytes(m, sig))
pinelab_build.CHANNEL = "prod"
check("prod build refuses a test-signed manifest even with a test key present",
      not sup.verify_manifest_bytes(m, sig))
p = json.dumps({"product": sup.PRODUCT, "channel": "prod", "release_no": 2}).encode()
check("prod build refuses a prod manifest not signed by the prod key",
      not sup.verify_manifest_bytes(p, key.sign(p)))
print("ALL PASS" if not fails else "%d FAIL" % fails)
sys.exit(1 if fails else 0)
