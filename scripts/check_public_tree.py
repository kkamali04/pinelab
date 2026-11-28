"""Check candidate or staged files without printing any matching credential values.

This bounded scan is not a complete security audit or publication approval.
"""
from __future__ import annotations

import argparse
import hashlib
from pathlib import Path, PurePosixPath
import re
import subprocess

ROOT = Path(__file__).resolve().parent.parent
# Only reviewed original artwork and individually approved app captures qualify.
# All other images and videos remain excluded; changed bytes need review.
DOCUMENTATION_IMAGES = {
    "docs/assets/pinelab-header.png": "3632d1007f6a5bd70c29d7da01d0b6713778cd1151635c800017fdd738b3f66d",
    "docs/assets/screenshots/charts.png": "422f6c8cf79b54ad20099da50e9f3d6a40b923c243c37ace1a9d8cac739c907c",
    "docs/assets/screenshots/backtests.png": "77f28e3876a799d74cbf441509335c90a88e05da585065f1efa7dd279273e74c",
    "docs/assets/screenshots/history.png": "f712281ed03900738666eb32b1a43912eae73dad36f338c922931754bfe19e57",
    "docs/assets/screenshots/assistant.png": "1d8cabc24a10753f72e8edd85a41af5bd6956048ea82586d248057bd50da5030",
    "docs/assets/screenshots/mobile-chart.png": "f148e7419b0250e1d3a824be72a44b57bbb4da79e91e99c7c71b5d6901663a1e",
    "docs/assets/screenshots/mobile-results.png": "bf4dd01b8bf22ea139eb1c8f171a4fdd36606c0e328e4503c530ef7092532f2a",
    "docs/assets/screenshots/mobile-assistant.png": "3b5ab44a8b81b6ad638acc787dc772eed6ad6f211c753c558ab739553bf0fa49",
}
BANNED_DIRS = {"private", "transcripts", "recovery", "handoff", "research", "tv-export",
               "tv-spec", "reference", ".claude", ".codex"}
BANNED_SUFFIXES = (".jsonl", ".db", ".sqlite", ".sqlite3", ".har", ".pem", ".key", ".pkl",
                   ".bundle", ".zip", ".tar.gz", ".ohlcv", ".csv", ".png", ".jpg", ".jpeg", ".gif", ".mp4", ".webm")
PATTERNS = {
    "private-key block": re.compile(rb"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----"),
    "GitHub token-like value": re.compile(rb"(?<![A-Za-z0-9_])gh[pousr]_[A-Za-z0-9]{20,}"),
    "fine-grained token-like value": re.compile(rb"github_pat_[A-Za-z0-9_]{25,}"),
    "OpenAI token-like value": re.compile(rb"(?<![A-Za-z0-9_])sk-(?:proj-|svcacct-)?[A-Za-z0-9_-]{24,}"),
    "AWS access-key-like value": re.compile(rb"\b(?:AKIA|ASIA)[A-Z0-9]{16}\b"),
    "embedded JWT-like value": re.compile(rb"\beyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{20,}\.[A-Za-z0-9_-]{20,}"),
    "signed storage URL": re.compile(rb"/storage/v1/object/(?:sign|upload/sign)/[^\s\"']+\?token=[^\s\"']{16,}"),
}


def git(*args):
    return subprocess.check_output(["git", *args], cwd=ROOT, stderr=subprocess.PIPE)


def inspect(rel: str, raw: bytes):
    path = PurePosixPath(rel)
    failures = []
    if any(p in BANNED_DIRS for p in path.parts):
        failures.append((0, "private/history directory"))
    reviewed_image = DOCUMENTATION_IMAGES.get(rel)
    if reviewed_image and hashlib.sha256(raw).hexdigest() != reviewed_image:
        failures.append((0, "documentation image bytes differ from reviewed asset"))
    if (rel.lower().endswith(BANNED_SUFFIXES) and not reviewed_image) or ".db-" in path.name:
        failures.append((0, "private/state/archive file type"))
    if path.name.startswith(".env") and path.name != ".env.example":
        failures.append((0, "real environment file"))
    if path.name in {"auth.json", "credentials.json"}:
        failures.append((0, "credential-state filename"))
    for label, pattern in PATTERNS.items():
        for match in pattern.finditer(raw):
            failures.append((raw[:match.start()].count(b"\n") + 1, label))
    # Never carry the original owner backend into a source release by accident.
    original_host = (b"fzbdyoyf" + b"zemsovqxttbv.supabase.co")
    if original_host in raw:
        failures.append((0, "legacy owner backend"))
    return failures


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--staged", action="store_true", help="scan exact index blobs, not working files")
    args = parser.parse_args()
    actual_root = Path(git("rev-parse", "--show-toplevel").decode().strip()).resolve()
    if actual_root != ROOT.resolve():
        raise SystemExit("Run this check in the separate public repository")
    if args.staged:
        names = git("diff", "--cached", "--name-only", "--diff-filter=ACMR", "-z").decode().split("\0")
    else:
        names = git("ls-files", "--cached", "--others", "--exclude-standard", "-z").decode().split("\0")
    checked, failures = 0, []
    for rel in sorted(set(filter(None, names))):
        p = ROOT / rel
        if p.is_symlink():
            failures.append((rel, 0, "symlink requires explicit publication review")); continue
        if args.staged:
            raw = git("show", ":" + rel)
        elif p.is_file():
            raw = p.read_bytes()
        else:
            continue
        checked += 1
        failures.extend((rel, line, label) for line, label in inspect(rel, raw))
    for rel, line, label in failures:
        print(f"FAIL {rel}:{line}: {label} (value withheld)")
    print(f"public-tree check: {checked} files, {len(failures)} findings; staged={args.staged}")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
