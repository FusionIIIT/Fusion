"""One JSON object per log line on stderr, read from journald by the System Admin's log collector.

The same line format as the System Admin's api/logs/jsonlog.py, with app "fusion".
Secrets are masked here; the collector masks again before storing anything.
The formatter never raises: logging must not turn into a failed request.
"""
import contextvars
import datetime
import json
import logging
import re
import traceback as tb

MASK = "***"
MAX_MESSAGE = 2000
MAX_TRACEBACK = 20000

_SECRET_NAME = re.compile(r"pass|pwd|token|otp|secret|key|auth|session|csrf|code", re.I)
# "Authorization: Bearer xyz" / "Cookie: a=b; c=d" -> header value masked to end of line.
_HEADER = re.compile(r"(?i)\b(authorization|proxy-authorization|cookie|set-cookie)(\s*[:=]\s*)[^\r\n]*")
# name=value / name: value / "name": "value" pairs. The name is matched only at the start
# of a word and at most 64 characters long, so the scan stays linear on hostile input
# (an unanchored [\w-]* here took seconds on 16 KB of "a-a-a-..."); whether the name looks
# secret is checked in Python. "=" ends an unquoted value, so "a=b=c" is three names.
_PAIR = re.compile(
    r"""(?x)
    (?<![\w-])["']?(?P<name>[\w-]{1,64})["']?
    (?P<sep>\s{0,8}[:=]\s{0,8})
    (?P<value>"[^"\r\n]*"|'[^'\r\n]*'|[^\s&,;}'"=]+)
    """
)
_SECRET_PAIR_NAME = re.compile(r"pass|pwd|token|otp|secret|api[_-]?key|session|csrf|auth", re.I)
_JWT = re.compile(r"(?<![\w-])eyJ[\w-]+\.[\w-]+\.[\w-]+")
# "Bearer <x>" / "Basic <x>", and DRF's "Token <40 hex>" (only long values, so prose survives).
_BEARER = re.compile(r"(?i)\b(bearer|basic|token)\s+(?=[\w\-.~+/]{16,})[\w\-.~+/]+=*")


def mask_text(text):
    """Return ``text`` with header values, secret pairs, bearer tokens and JWTs masked."""
    if text is None:
        return ""
    if not isinstance(text, str):
        text = str(text)
    text = _HEADER.sub(lambda m: m.group(1) + m.group(2) + MASK, text)
    text = _JWT.sub(MASK, text)
    text = _BEARER.sub(lambda m: m.group(1) + " " + MASK, text)
    return _mask_pairs(text)


def _mask_pairs(text):
    out, done, pos = [], 0, 0
    while True:
        match = _PAIR.search(text, pos)
        if not match:
            break
        if _SECRET_PAIR_NAME.search(match.group("name")):
            out.append(text[done:match.start("value")])
            out.append(MASK)
            done = pos = match.end()
        else:
            pos = match.end("sep")  # the value may itself start the next pair
    out.append(text[done:])
    return "".join(out)



def mask_url(url):
    """Mask the values of query parameters whose names look secret; keep order and the rest."""
    if not url or "?" not in url:
        return url or ""
    base, _, query = url.partition("?")
    parts = []
    for piece in query.split("&"):
        name, eq, _value = piece.partition("=")
        parts.append(name + "=" + MASK if eq and _SECRET_NAME.search(name) else piece)
    return base + "?" + "&".join(parts)


def client_ip(meta):
    """nginx sets X-Real-IP; fall back to the first X-Forwarded-For hop, then the socket."""
    real = (meta.get("HTTP_X_REAL_IP") or "").strip()
    if real:
        return real
    forwarded = (meta.get("HTTP_X_FORWARDED_FOR") or "").split(",")[0].strip()
    return forwarded or meta.get("REMOTE_ADDR", "") or ""


def _request_fields(request):
    meta = getattr(request, "META", None) or {}
    try:
        full = request.get_full_path()
    except Exception:
        full = getattr(request, "path", "") or ""
    user = ""
    try:
        # Only a user already resolved for this request; never trigger a lookup here.
        resolved = getattr(request, "_cached_user", None) or request.__dict__.get("user")
        if resolved is not None and getattr(resolved, "is_authenticated", False):
            user = resolved.get_username()
    except Exception:
        user = ""
    return {
        "method": getattr(request, "method", "") or "",
        "path": mask_url(full),
        "user": user,
        "ip": client_ip(meta),
        "request_id": (meta.get("HTTP_X_REQUEST_ID") or "")[:64],
    }


# The request being served, so a log call made without `request=` (for example
# logger.exception("x failed") in a view) still carries its method, path, user, IP and id.
_current_request = contextvars.ContextVar("log_request", default=None)


class RequestContextMiddleware:
    """Remember the current request for the JSON formatter. Listed first in MIDDLEWARE."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        token = _current_request.set(request)
        try:
            return self.get_response(request)
        finally:
            _current_request.reset(token)


class JsonFormatter(logging.Formatter):
    def __init__(self, app="fusion", *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.app = app

    def format(self, record):
        try:
            return self._format(record)
        except Exception:
            try:
                raw = str(record.msg)
            except Exception:
                raw = "<unprintable log message>"
            return "jsonlog-fallback: " + mask_text(raw).replace("\n", " ")[:MAX_MESSAGE]

    def _format(self, record):
        ts = datetime.datetime.fromtimestamp(record.created, tz=datetime.timezone.utc)
        out = {
            "ts": ts.isoformat(timespec="milliseconds").replace("+00:00", "Z"),
            "level": record.levelname.lower(),
            "logger": record.name,
            # Cut before masking as well as after: the masks are linear, but a huge
            # message still costs time inside the request that logged it.
            "message": mask_text(record.getMessage()[:MAX_MESSAGE + 200])[:MAX_MESSAGE],
            "app": self.app,
        }
        request = getattr(record, "request", None) or _current_request.get()
        if request is not None:
            out.update(_request_fields(request))
            status = getattr(record, "status_code", None)
            if isinstance(status, int):
                out["status"] = status
        username = getattr(record, "username", None)
        if username is not None:
            out["username"] = str(username)[:150]
        # User activity fields (Fusion/audit.py and the login view).
        for key in ("action", "role"):
            value = getattr(record, key, None)
            if value:
                out[key] = str(value)[:100]
        verified = getattr(record, "role_verified", None)
        if isinstance(verified, bool):
            out["role_verified"] = verified
        if record.exc_info and record.exc_info[0] is not None:
            exc_type, exc_value, exc_tb = record.exc_info
            out["exc_type"] = getattr(exc_type, "__name__", str(exc_type))
            out["exc_message"] = mask_text(str(exc_value)[:MAX_MESSAGE + 200])[:MAX_MESSAGE]
            text = "".join(tb.format_exception(exc_type, exc_value, exc_tb))
            out["traceback"] = mask_text(text[-(MAX_TRACEBACK + 200):])[-MAX_TRACEBACK:]
        return json.dumps(out, ensure_ascii=False, default=str)
