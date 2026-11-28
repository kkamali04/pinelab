"""Build-time constants for PineLab.exe.

Committed here with DEV/TEST defaults so this module always exists and every
in-repo run (dev server, test suite) behaves permissively. A REAL release
build never ships this committed version: `packaging/build.ps1` overwrites
this exact file with the real release's values immediately before invoking
PyInstaller, so they are compiled into the frozen exe as plain module
attributes - never read from the process environment at runtime (see
pinelab_supervisor.py's trust-anchor and channel selection, R binding #6) -
and restores this committed version afterward so a build never leaves the
working tree dirty.

RELEASE_NO: int       - this build's own release number: the floor a FRESH
                         install (no journal file at all) trusts itself at.
VERSION: str          - this build's version string.
CHANNEL: str          - "prod" or "test". Selects which compiled-in ed25519
                         public key (pinelab_supervisor.PROD_PUBKEY_HEX /
                         TEST_PUBKEY_HEX) this build trusts incoming
                         releases against, and which channel it promotes.
ALLOW_TEST_KEY: bool  - True only for a non-prod build. A real "prod" build
                         written by build.ps1 hardcodes this False; no
                         environment variable can flip it back on in a
                         frozen exe, because there is no env lookup left to
                         change at that point - the value IS the compiled
                         source of this module.
TEST_PUBKEY_HEX: str  - B6: a REAL test-channel build embeds its actual
                         test signing key's public half here (build.ps1's
                         -TestPubkeyHex). Left empty in this committed dev
                         default on purpose: pinelab_supervisor.py then
                         falls back to PINELAB_TEST_PUBKEY_OVERRIDE for a
                         NON-FROZEN dev/test run only (how the test suite
                         injects an ephemeral per-run keypair) - that
                         fallback is structurally unreachable in any
                         frozen exe, test or prod, regardless of this
                         value or of ALLOW_TEST_KEY, because a frozen
                         build is never allowed to take a trust key from
                         its process environment.
"""
RELEASE_NO = 1
VERSION = "0.0.0-dev"
CHANNEL = "test"
ALLOW_TEST_KEY = True
TEST_PUBKEY_HEX = ""
