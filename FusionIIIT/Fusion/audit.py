"""Tell the database who is acting, and log every login and write.

The System Admin installs an audit trigger on Fusion's tables (its
ops/audit.sql). The trigger records each changed row with the values read here
from the database connection:

- fusion.actor, fusion.role, fusion.role_verified, fusion.request_id: set by
  AuditContextMiddleware for the length of one write request, then cleared;
- application_name: "fusion_web" for the website, "fusion_cmd:<command>" for a
  manage.py command (tag_connection, on every new connection).

The middleware also writes one JSON line per write request (logger
applications.audit) for the System Admin's User activity page. Never the body.

Nothing here may break a request: every failure is logged and ignored.
"""
import json
import logging
import os
import sys

from django.db import connection

logger = logging.getLogger("applications.audit")
WRITE_METHODS = ("POST", "PUT", "PATCH", "DELETE")
KEYS = ("fusion.actor", "fusion.role", "fusion.role_verified", "fusion.request_id")
MAX_ROLE_BODY = 64 * 1024  # only small JSON bodies are read for a Role field


def application_name(argv=None):
    argv = sys.argv if argv is None else argv
    if argv and os.path.basename(argv[0]) == "manage.py" and len(argv) > 1 and argv[1] != "runserver":
        return ("fusion_cmd:" + argv[1])[:63]
    return "fusion_web"


def tag_connection(sender, connection, **kwargs):
    """connection_created receiver: name the client so the audit can tell scripts from the website."""
    if connection.vendor != "postgresql":
        return
    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT set_config('application_name', %s, false)", [application_name()])
    except Exception:
        logger.warning("Could not set application_name for the audit", exc_info=True)


def _token_user(request):
    header = request.META.get("HTTP_AUTHORIZATION", "")
    parts = header.split()
    if len(parts) != 2 or parts[0].lower() != "token":
        return None
    from rest_framework.authtoken.models import Token

    token = Token.objects.select_related("user").filter(key=parts[1]).first()
    return token.user if token else None


def _acting_user(request):
    user = _token_user(request)
    if user is not None:
        return user
    session_user = getattr(request, "user", None)
    if session_user is not None and getattr(session_user, "is_authenticated", False):
        return session_user
    return None


def _claimed_role(request):
    role = request.META.get("HTTP_X_FUSION_ROLE", "")
    if role:
        return role.strip()[:100]
    content_type = request.META.get("CONTENT_TYPE", "")
    try:
        if content_type.startswith("application/json"):
            # Never touch a big body: reading it here would load uploads into memory.
            if int(request.META.get("CONTENT_LENGTH") or 0) > MAX_ROLE_BODY:
                return ""
            data = json.loads(request.body or b"{}")
            if isinstance(data, dict):
                return str(data.get("Role") or data.get("role") or "").strip()[:100]
        elif content_type.startswith("application/x-www-form-urlencoded"):
            return str(request.POST.get("Role") or request.POST.get("role") or "").strip()[:100]
    except Exception:
        return ""
    return ""


def resolve_role(user, claimed):
    """(role, verified): verified is None when no role was claimed."""
    if not claimed:
        return "", None
    if claimed.lower() == "student":
        extra = getattr(user, "extrainfo", None)
        return claimed, bool(extra is not None and str(extra.user_type).lower() == "student")
    from applications.globals.decorators import held_designations

    return claimed, claimed.lower() in held_designations(user)


def _set(values):
    if connection.vendor != "postgresql":
        return
    with connection.cursor() as cursor:
        cursor.execute("SELECT " + ", ".join("set_config(%s, %s, false)" for _ in KEYS),
                       [item for pair in zip(KEYS, values) for item in pair])


class AuditContextMiddleware:
    """Placed after AuthenticationMiddleware so a session user is known too."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if request.method not in WRITE_METHODS:
            return self.get_response(request)
        actor, role, verified = "", "", None
        tagged = False
        try:
            user = _acting_user(request)
            if user is not None:
                actor = user.get_username()
                role, verified = resolve_role(user, _claimed_role(request))
            verified_text = "" if verified is None else ("true" if verified else "false")
            _set([actor, role, verified_text, (request.META.get("HTTP_X_REQUEST_ID") or "")[:64]])
            tagged = True
        except Exception:
            logger.warning("Audit context not set", exc_info=True)
        status = 500
        try:
            response = self.get_response(request)
            status = response.status_code
            return response
        finally:
            if tagged:
                try:
                    _set(["", "", "", ""])
                except Exception:
                    logger.warning("Audit context not cleared", exc_info=True)
            if actor:  # anonymous writes (the login form) are covered by the auth lines
                try:
                    logger.info("write", extra={
                        "request": request, "status_code": status, "action": "write",
                        "role": role, "role_verified": verified, "username": actor,
                    })
                except Exception:
                    pass
