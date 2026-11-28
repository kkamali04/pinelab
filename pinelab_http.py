"""Local Pine Lab runtime and service integration."""
import hashlib
import os
import json
import urllib.error
import urllib.request
from urllib.parse import urlsplit

PROJECT_HOST = os.environ.get("PINELAB_PROJECT_HOST", "").strip()
FUNCTION_BASE = ("https://%s/functions/v1/pinelab" % PROJECT_HOST) if PROJECT_HOST else ""
STORAGE_SIGN_PREFIX = "/storage/v1/object/sign/releases/"


USERDATA_SIGN_PREFIX = "/storage/v1/object/sign/userdata/"


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """Returning None from redirect_request makes urllib raise the 3xx as an
    HTTPError instead of following it - see cpython urllib.request docs on
    HTTPRedirectHandler.redirect_request. That is what "redirects disabled"
    means here: the caller sees the 3xx status, credentials go nowhere else.
    """

    def redirect_request(self, *a, **k):
        return None


_OPENER = urllib.request.build_opener(_NoRedirect)


def _do(req, timeout):
    try:
        with _OPENER.open(req, timeout=timeout) as resp:
            raw = resp.read()
            return resp.status, (json.loads(raw) if raw else {})
    except urllib.error.HTTPError as e:
        raw = e.read()
        try:
            body = json.loads(raw) if raw else {}
        except Exception:
            body = {"error": "non-JSON response", "status": e.code}
        return e.code, body


def api(route: str, method: str = "GET", body: dict | None = None, *,
        key: str, hwid: str, timeout: float = 30) -> tuple[int, dict]:
    if not PROJECT_HOST:
        return 503, {"error": "Optional cloud services are not configured"}
    url = "%s/%s" % (FUNCTION_BASE, route.lstrip("/"))
    data = json.dumps(body).encode("utf-8") if body is not None else None
    headers = {
        "authorization": "Bearer %s" % key,
        "x-pinelab-hwid": hwid,
        "content-type": "application/json",
    }
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    return _do(req, timeout)


def fetch_signed(url: str, timeout: float = 120) -> bytes:
    parts = urlsplit(url)
    if parts.scheme != "https":
        raise ValueError("signed URL must be https, got %r" % parts.scheme)
    if parts.hostname != PROJECT_HOST:
        raise ValueError("signed URL host must be %r, got %r"
                          % (PROJECT_HOST, parts.hostname))
    if not parts.path.startswith((STORAGE_SIGN_PREFIX, USERDATA_SIGN_PREFIX)):
        raise ValueError("signed URL path must start with %r or %r, got %r"
                          % (STORAGE_SIGN_PREFIX, USERDATA_SIGN_PREFIX, parts.path))
    req = urllib.request.Request(url, method="GET")  
    with _OPENER.open(req, timeout=timeout) as resp:
        return resp.read()


UPLOAD_SIGN_PREFIX = "/storage/v1/object/upload/sign/userdata/"


def upload_signed(url: str, data: bytes, timeout: float = 120) -> int:
    """Local Pine Lab runtime and service integration."""
    parts = urlsplit(url)
    if parts.scheme != "https":
        raise ValueError("signed upload URL must be https, got %r" % parts.scheme)
    if parts.hostname != PROJECT_HOST:
        raise ValueError("signed upload URL host must be %r, got %r"
                          % (PROJECT_HOST, parts.hostname))
    if not parts.path.startswith(UPLOAD_SIGN_PREFIX):
        raise ValueError("signed upload URL path must start with %r, got %r"
                          % (UPLOAD_SIGN_PREFIX, parts.path))
    req = urllib.request.Request(
        url, data=data, method="PUT",
        headers={"content-type": "application/octet-stream"})
    try:
        with _OPENER.open(req, timeout=timeout) as resp:
            return resp.status
    except urllib.error.HTTPError as e:
        return e.code


def machine_hwid() -> str:
    import winreg
    with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE,
                         r"SOFTWARE\Microsoft\Cryptography") as k:
        guid = winreg.QueryValueEx(k, "MachineGuid")[0]
    return hashlib.sha256(("pinelab-hwid-v1:" + guid).encode("utf-8")).hexdigest()
