#!/usr/bin/env python
"""Fake --run child implementing the shared run-mode contract, for
pinelab_supervisor tests. NOT the real app - the real app is owned by the
RUN MODE builder (pinelab_app.py). Launched via PINELAB_TEST_LAUNCH_PREFIX
(the current interpreter), never in production.

Modes:
  good       posts the correct {nonce, manifest_sha256} and exits 0.
  bad-nonce  posts a WRONG nonce (same digest) - supervisor must refuse it.
  bad-digest posts a WRONG manifest_sha256 (same nonce) - same refusal.
  hang       never posts; sleeps until killed.
  crash      exits nonzero immediately, before posting anything.
"""
import argparse
import json
import os
import socket
import sys
import time
import urllib.request


def main():
    # The real contract is exactly --run --nonce --manifest-sha256
    # --supervisor-port --probe-port, with no room for an extra flag, so the
    # test picks this fake child's behavior via env vars instead: either one
    # mode for every launch in the run (PINELAB_FAKE_CHILD_MODE), or a
    # per-version map keyed by manifest_sha256 (PINELAB_FAKE_CHILD_MODE_MAP,
    # a path to a small JSON file) so a fallback-to-last_good scenario can
    # make the failing candidate and the good fallback behave differently
    # within the SAME supervisor run().
    default_mode = os.environ.get("PINELAB_FAKE_CHILD_MODE", "good")
    p = argparse.ArgumentParser()
    p.add_argument("--run", action="store_true")
    p.add_argument("--nonce", required=True)
    p.add_argument("--manifest-sha256", required=True)
    p.add_argument("--supervisor-port", type=int, required=True)
    p.add_argument("--probe-port", type=int, required=True)
    p.add_argument("--mode", default=None,
                    choices=["good", "bad-nonce", "bad-digest", "hang", "crash"])
    args = p.parse_args()

    if args.mode is None:
        mode_map_path = os.environ.get("PINELAB_FAKE_CHILD_MODE_MAP")
        mode_map = {}
        if mode_map_path and os.path.exists(mode_map_path):
            with open(mode_map_path, "r", encoding="utf-8") as f:
                mode_map = json.load(f)
        args.mode = mode_map.get(args.manifest_sha256, default_mode)

    if args.mode == "crash":
        sys.exit(7)
    if args.mode == "hang":
        # Really binds the probe port (like the real engine/viewer would)
        # so the supervisor's post-kill "ports freed" check is real, not
        # assumed.
        srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        srv.bind(("127.0.0.1", args.probe_port))
        srv.listen(1)
        time.sleep(3600)
        return

    nonce = "wrong-nonce" if args.mode == "bad-nonce" else args.nonce
    digest = "0" * 64 if args.mode == "bad-digest" else args.manifest_sha256
    body = json.dumps({"nonce": nonce, "manifest_sha256": digest, "version": "fake"}).encode()
    req = urllib.request.Request(
        "http://127.0.0.1:%d/health" % args.supervisor_port, data=body,
        headers={"Content-Type": "application/json"}, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            print("child: health status=%s" % resp.status)
    except Exception as exc:
        print("child: health post failed: %s" % exc)
    # Stay briefly alive so the supervisor can observe it running, like the
    # real app would (bind 8787 etc after commit). Exit after a short grace
    # period so "good" runs don't linger as zombies in test sweeps.
    time.sleep(2)


if __name__ == "__main__":
    main()
