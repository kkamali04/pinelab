"""Self-check for pinelab_http.py's offline-verifiable guards: host/path/
scheme enforcement on fetch_signed(), the no-redirect handler, and
machine_hwid()'s shape. Network calls to the real function are proven
separately, against the deployed project. Run: py tools/pinelab_http_test.py
"""
import pathlib
import re
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import pinelab_http as http  # noqa: E402

# An explicit fixture host, not a production backend default. Network is stubbed below.
http.PROJECT_HOST = "example.invalid"
http.FUNCTION_BASE = "https://example.invalid/functions/v1/pinelab"

PASS, FAIL = [], []


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append(name)
    print(("PASS " if cond else "FAIL ") + name, detail)


def expect_raises(fn, name):
    try:
        fn()
        check(name, False, "expected ValueError, none raised")
    except ValueError as e:
        check(name, True, str(e))


def test_fetch_signed_rejects_wrong_scheme():
    expect_raises(lambda: http.fetch_signed(
        "http://example.invalid/storage/v1/object/sign/releases/x"),
        "fetch_signed_rejects_http")


def test_fetch_signed_rejects_wrong_host():
    expect_raises(lambda: http.fetch_signed(
        "https://evil.example.com/storage/v1/object/sign/releases/x"),
        "fetch_signed_rejects_foreign_host")


def test_fetch_signed_rejects_wrong_path():
    expect_raises(lambda: http.fetch_signed(
        "https://example.invalid/storage/v1/object/public/releases/x"),
        "fetch_signed_rejects_unsigned_path")
    expect_raises(lambda: http.fetch_signed(
        "https://example.invalid/some/other/path"),
        "fetch_signed_rejects_off_bucket_path")


def test_fetch_signed_never_sends_auth_header():
    captured = {}
    real_open = http._OPENER.open

    def spy(req, timeout=None):
        captured["headers"] = {k.lower(): v for k, v in req.header_items()}
        raise SystemExit  # never actually hits the network

    http._OPENER.open = spy
    try:
        try:
            http.fetch_signed(
                "https://example.invalid/storage/v1/"
                "object/sign/releases/prod/1/PineLab.exe?token=abc")
        except SystemExit:
            pass
    finally:
        http._OPENER.open = real_open
    check("fetch_signed_sends_no_authorization_header",
          "authorization" not in captured.get("headers", {"authorization": 1}),
          captured.get("headers"))


def test_no_redirect_handler_returns_none():
    h = http._NoRedirect()
    check("redirect_request_refuses", h.redirect_request(None, None, 302, "", {}, None) is None)


def test_machine_hwid_shape():
    h = http.machine_hwid()
    check("machine_hwid_is_64_lowercase_hex", bool(re.fullmatch(r"[0-9a-f]{64}", h)), h)
    h2 = http.machine_hwid()
    check("machine_hwid_is_stable_within_a_run", h == h2)


def test_api_only_ever_targets_the_function_base():
    captured = {}
    real_open = http._OPENER.open

    def spy(req, timeout=None):
        captured["url"] = req.full_url
        captured["headers"] = {k.lower(): v for k, v in req.header_items()}
        raise SystemExit

    http._OPENER.open = spy
    try:
        try:
            http.api("runs", key="pl_deadbeef_secret", hwid="a" * 64)
        except SystemExit:
            pass
    finally:
        http._OPENER.open = real_open
    check("api_url_is_function_base_plus_route",
          captured["url"] == "https://example.invalid"
                              "/functions/v1/pinelab/runs", captured.get("url"))
    check("api_sends_bearer_key_header",
          captured["headers"].get("authorization") == "Bearer pl_deadbeef_secret")


if __name__ == "__main__":
    test_fetch_signed_rejects_wrong_scheme()
    test_fetch_signed_rejects_wrong_host()
    test_fetch_signed_rejects_wrong_path()
    test_fetch_signed_never_sends_auth_header()
    test_no_redirect_handler_returns_none()
    test_machine_hwid_shape()
    test_api_only_ever_targets_the_function_base()
    print("\n%d PASS, %d FAIL" % (len(PASS), len(FAIL)))
    sys.exit(1 if FAIL else 0)
