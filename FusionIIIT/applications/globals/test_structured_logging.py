"""Fusion writes errors as JSON lines for the System Admin's Logs page.

- The formatter masks secrets and carries the request's method, path, user, IP and id.
- Server errors (django.request) go through it.
- A failed login is logged with the username and never the password.
- Every handler in examination and academic_procedures that answers 5xx logs the
  exception first, so its traceback reaches the Logs page.
"""
import ast
import json
import logging
import os
import sys

from django.test import RequestFactory, SimpleTestCase, TestCase

from Fusion.jsonlog import JsonFormatter

APPS_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))  # .../applications
CHECKED_APPS = ("examination", "academic_procedures")
LOG_LEVEL_METHODS = {"debug", "info", "warning", "error", "critical", "log"}


def _record(msg="boom", args=(), exc_info=None, **extra):
    record = logging.LogRecord("applications.test", logging.ERROR, __file__, 1, msg, args, exc_info)
    for key, value in extra.items():
        setattr(record, key, value)
    return record


class JsonFormatterTests(SimpleTestCase):
    def test_formatter_masks_and_has_request_fields(self):
        request = RequestFactory().get(
            "/api/x/?course=CS3011&token=s3cr3t", HTTP_X_REQUEST_ID="r1", HTTP_X_REAL_IP="1.2.3.4"
        )
        try:
            raise ValueError("password=hunter2 Authorization: Bearer abcdefghijklmnopqrstuvwxyz")
        except ValueError:
            record = _record(request=request, status_code=500, exc_info=sys.exc_info())
        line = JsonFormatter(app="fusion").format(record)
        self.assertEqual(len(line.splitlines()), 1)
        out = json.loads(line)
        self.assertEqual(out["app"], "fusion")
        self.assertEqual(out["level"], "error")
        self.assertEqual(out["logger"], "applications.test")
        self.assertEqual(out["message"], "boom")
        self.assertEqual(out["method"], "GET")
        self.assertEqual(out["path"], "/api/x/?course=CS3011&token=***")
        self.assertEqual(out["request_id"], "r1")
        self.assertEqual(out["ip"], "1.2.3.4")
        self.assertEqual(out["status"], 500)
        self.assertEqual(out["user"], "")
        self.assertEqual(out["exc_type"], "ValueError")
        self.assertIn("Traceback", out["traceback"])
        self.assertNotIn("hunter2", line)
        self.assertNotIn("abcdefghijklmnopqrstuvwxyz", line)
        self.assertNotIn("s3cr3t", line)

    def test_formatter_never_raises(self):
        out = JsonFormatter(app="fusion").format(_record(msg="%d items", args=("x",)))
        self.assertTrue(out.startswith("jsonlog-fallback"))

    def test_django_request_errors_use_json_formatter(self):
        handlers = logging.getLogger("django.request").handlers
        self.assertTrue(handlers, "django.request has no handler")
        self.assertIsInstance(handlers[0].formatter, JsonFormatter)
        self.assertEqual(handlers[0].formatter.app, "fusion")


class LoginLoggingTests(TestCase):
    def test_login_failure_is_logged_without_password(self):
        with self.assertLogs("applications.globals.auth", "WARNING") as logs:
            response = self.client.post(
                "/api/auth/login/", {"username": "nobody21", "password": "Wr0ngPass!"}
            )
        self.assertEqual(response.status_code, 400)
        record = logs.records[0]
        self.assertEqual(record.getMessage(), "login failed")
        self.assertEqual(record.username, "nobody21")
        line = JsonFormatter(app="fusion").format(record)
        self.assertNotIn("Wr0ngPass!", line)
        self.assertEqual(json.loads(line)["username"], "nobody21")


def _is_5xx(node):
    """True for 500..599 written as a number or as status.HTTP_5xx_*."""
    if isinstance(node, ast.Constant) and isinstance(node.value, int):
        return 500 <= node.value <= 599
    if isinstance(node, ast.Num):  # Python 3.7 and older
        return 500 <= node.n <= 599
    name = node.attr if isinstance(node, ast.Attribute) else getattr(node, "id", "")
    return name.startswith("HTTP_5")


def _own_nodes(handler):
    """Nodes in the handler's body, not counting nested functions and nested except blocks."""
    stack = list(handler.body)
    while stack:
        node = stack.pop()
        yield node
        for child in ast.iter_child_nodes(node):
            if not isinstance(child, (ast.ExceptHandler, ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
                stack.append(child)


def _returns_5xx(handler):
    for node in _own_nodes(handler):
        if isinstance(node, ast.Return) and isinstance(node.value, ast.Call):
            if any(k.arg == "status" and _is_5xx(k.value) for k in node.value.keywords):
                return True
    return False


def _logs_traceback(handler):
    """logger.exception(...), or a logger.<level>(..., exc_info=True) call that already carries it."""
    for node in _own_nodes(handler):
        if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)):
            continue
        owner = node.func.value
        if not (isinstance(owner, ast.Name) and owner.id == "logger"):
            continue
        if node.func.attr == "exception":
            return True
        if node.func.attr in LOG_LEVEL_METHODS and any(
            k.arg == "exc_info" and isinstance(k.value, ast.Constant) and k.value.value is True
            for k in node.keywords
        ):
            return True
    return False


def _checked_trees():
    for app in CHECKED_APPS:
        for root, _dirs, files in os.walk(os.path.join(APPS_DIR, app)):
            for name in sorted(files):
                if name.endswith(".py"):
                    path = os.path.join(root, name)
                    with open(path, encoding="utf-8") as fh:
                        yield os.path.relpath(path, APPS_DIR), ast.parse(fh.read(), filename=path)


def _logs_traceback_stmt(stmt):
    """A statement of a handler body that calls the logger (see _logs_traceback)."""
    holder = ast.ExceptHandler(type=None, name=None, body=[stmt])
    return _logs_traceback(holder)


def _assigns_logger(node):
    return isinstance(node, ast.Assign) and any(getattr(t, "id", None) == "logger" for t in node.targets)


class SwallowedErrorsAreLoggedTests(SimpleTestCase):
    maxDiff = None

    def test_every_5xx_handler_logs_the_exception(self):
        missing = []
        checked = 0
        for rel, tree in _checked_trees():
            for node in ast.walk(tree):
                if isinstance(node, ast.ExceptHandler) and _returns_5xx(node):
                    checked += 1
                    if not _logs_traceback(node):
                        missing.append("%s:%d" % (rel, node.lineno))
        self.assertGreater(checked, 0, "no 5xx handlers found; is the walk looking in the right place?")
        self.assertEqual(
            missing, [], "%d of %d except blocks answer 5xx without logging the exception:\n%s"
            % (len(missing), checked, "\n".join(missing)),
        )

    def test_handlers_use_a_logger_that_is_always_bound(self):
        # A function that assigns its own `logger` in a nested block makes `logger` local
        # everywhere in it: a handler running before that line would raise UnboundLocalError.
        unsafe = []
        for rel, tree in _checked_trees():
            for func in ast.walk(tree):
                if not isinstance(func, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    continue
                handlers = [h for h in ast.walk(func) if isinstance(h, ast.ExceptHandler) and _returns_5xx(h)
                            and _logs_traceback(h)]
                for handler in handlers:
                    for node in ast.walk(func):
                        if not _assigns_logger(node):
                            continue
                        before_handler = node in func.body and node.lineno < handler.lineno
                        first_in_handler = node in handler.body and node is next(
                            (n for n in handler.body if _assigns_logger(n) or _logs_traceback_stmt(n)), None)
                        if not (before_handler or first_in_handler):
                            unsafe.append("%s:%d (%s)" % (rel, handler.lineno, func.name))
                            break
        self.assertEqual(unsafe, [], "handlers whose `logger` may be unbound:\n" + "\n".join(unsafe))


class RequestContextTests(SimpleTestCase):
    """logger.exception("x failed") in a view carries the request's path and id."""

    def test_records_inside_a_request_get_its_fields(self):
        from django.conf import settings
        from Fusion.jsonlog import RequestContextMiddleware

        self.assertIn("Fusion.jsonlog.RequestContextMiddleware", settings.MIDDLEWARE)
        fmt = JsonFormatter(app="fusion")
        seen = {}

        def view(request):
            seen["inside"] = json.loads(fmt.format(_record()))
            return "response"

        request = RequestFactory().get("/api/exam/?otp=1", HTTP_X_REQUEST_ID="rq-7")
        self.assertEqual(RequestContextMiddleware(view)(request), "response")
        self.assertEqual(seen["inside"]["path"], "/api/exam/?otp=***")
        self.assertEqual(seen["inside"]["request_id"], "rq-7")
        self.assertNotIn("path", json.loads(fmt.format(_record())))


class MaskingSpeedTests(SimpleTestCase):
    """Masking runs inside Fusion's error path, so hostile input must not make it slow."""

    def test_mask_text_is_fast_on_hostile_input(self):
        import time
        from Fusion.jsonlog import mask_text
        for hostile in ("a-" * 100000, "pass" * 50000, "eyJ-" * 50000, "token " * 30000,
                        "x_password_y" * 15000, '"' * 200000):
            started = time.perf_counter()
            mask_text(hostile)
            self.assertLess(time.perf_counter() - started, 0.5, hostile[:12])

    def test_masking_still_finds_secrets_after_long_text(self):
        from Fusion.jsonlog import mask_text
        out = mask_text("a-" * 5000 + " password=hunter2 X-Auth-Token: abc123 'secret_key': 's3'")
        self.assertNotIn("hunter2", out)
        self.assertNotIn("abc123", out)
        self.assertNotIn("s3'", out)
