"""Fusion tells the database who is acting, and logs logins and writes.

The System Admin's audit trigger reads fusion.actor / fusion.role /
fusion.role_verified / fusion.request_id from the database connection, and its
Logs page reads the JSON action lines.
"""
import json
from unittest.mock import patch

from django.contrib.auth.models import User
from django.db import connection
from django.http import JsonResponse
from django.test import TestCase, override_settings
from django.urls import path
from django.views.decorators.csrf import csrf_exempt
from rest_framework.authtoken.models import Token

from applications.globals.models import Designation, ExtraInfo, HoldsDesignation
from Fusion.audit import tag_connection

KEYS = ("fusion.actor", "fusion.role", "fusion.role_verified", "fusion.request_id")


def _settings():
    with connection.cursor() as c:
        c.execute("SELECT " + ", ".join("current_setting(%s, true)" for _ in KEYS), list(KEYS))
        return dict(zip(("actor", "role", "verified", "request_id"), c.fetchone()))


@csrf_exempt
def settings_view(request):
    return JsonResponse(_settings())


@csrf_exempt
def failing_view(request):
    raise RuntimeError("view failed")


urlpatterns = [
    path("t/settings/", settings_view),
    path("t/fail/", failing_view),
]


def _faculty(username="fac1", roles=("HOD (CSE)",)):
    user = User.objects.create_user(username=username, password="Pass!2345")
    ExtraInfo.objects.create(id=username, user=user, user_type="faculty")
    for name in roles:
        HoldsDesignation.objects.create(
            user=user, working=user, designation=Designation.objects.get_or_create(name=name)[0])
    return user, Token.objects.create(user=user)


@override_settings(ROOT_URLCONF=__name__)
class AuditContextTests(TestCase):
    def setUp(self):
        self.user, self.token = _faculty()
        Designation.objects.get_or_create(name="Dean Academic")

    def post(self, url="/t/settings/", data=None, **headers):
        return self.client.post(url, data=json.dumps(data or {}), content_type="application/json",
                                HTTP_AUTHORIZATION=f"Token {self.token.key}", **headers)

    def test_write_sets_actor_and_role_from_token_and_header(self):
        resp = self.post(HTTP_X_FUSION_ROLE="HOD (CSE)", HTTP_X_REQUEST_ID="r1")
        self.assertEqual(resp.json(), {"actor": "fac1", "role": "HOD (CSE)", "verified": "true", "request_id": "r1"})

    def test_role_not_held_is_marked_unverified(self):
        resp = self.post(HTTP_X_FUSION_ROLE="Dean Academic")
        self.assertEqual((resp.json()["role"], resp.json()["verified"]), ("Dean Academic", "false"))

    def test_role_falls_back_to_body_role_field(self):
        resp = self.post(data={"Role": "HOD (CSE)"})
        self.assertEqual((resp.json()["role"], resp.json()["verified"]), ("HOD (CSE)", "true"))

    def test_student_role_checked_against_user_type(self):
        student = User.objects.create_user(username="23bcs001")
        ExtraInfo.objects.create(id="23bcs001", user=student, user_type="student")
        token = Token.objects.create(user=student)
        resp = self.client.post("/t/settings/", HTTP_AUTHORIZATION=f"Token {token.key}", HTTP_X_FUSION_ROLE="student")
        self.assertEqual((resp.json()["actor"], resp.json()["verified"]), ("23bcs001", "true"))

    def test_get_request_sets_nothing(self):
        resp = self.client.get("/t/settings/", HTTP_AUTHORIZATION=f"Token {self.token.key}",
                               HTTP_X_FUSION_ROLE="HOD (CSE)")
        self.assertFalse(resp.json()["actor"])  # never set on this connection (NULL) or cleared ("")

    def test_settings_reset_after_response(self):
        self.post(HTTP_X_FUSION_ROLE="HOD (CSE)", HTTP_X_REQUEST_ID="r1")
        self.assertEqual(_settings(), {"actor": "", "role": "", "verified": "", "request_id": ""})

    def test_settings_reset_when_view_raises(self):
        self.client.raise_request_exception = False
        resp = self.post("/t/fail/", HTTP_X_FUSION_ROLE="HOD (CSE)")
        self.assertEqual(resp.status_code, 500)
        self.assertEqual(_settings(), {"actor": "", "role": "", "verified": "", "request_id": ""})

    def test_write_logs_action_line(self):
        with self.assertLogs("applications.audit", "INFO") as logs:
            self.post(HTTP_X_FUSION_ROLE="HOD (CSE)")
        [record] = logs.records
        self.assertEqual((record.action, record.role, record.role_verified, record.status_code, record.username),
                         ("write", "HOD (CSE)", True, 200, "fac1"))

    def test_anonymous_write_logs_no_action_line(self):
        import logging
        with self.assertLogs("applications.audit", "INFO") as logs:
            logging.getLogger("applications.audit").info("marker")
            self.client.post("/t/settings/")
        self.assertEqual([r.getMessage() for r in logs.records], ["marker"])

    def test_application_name_for_command(self):
        with patch("sys.argv", ["manage.py", "sync_admission_records"]):
            tag_connection(sender=None, connection=connection)
        with connection.cursor() as c:
            c.execute("SHOW application_name")
            self.assertEqual(c.fetchone()[0], "fusion_cmd:sync_admission_records")
        with patch("sys.argv", ["gunicorn", "Fusion.wsgi"]):
            tag_connection(sender=None, connection=connection)
        with connection.cursor() as c:
            c.execute("SHOW application_name")
            self.assertEqual(c.fetchone()[0], "fusion_web")


class LoginLogoutLoggingTests(TestCase):
    def test_login_ok_and_logout_logged(self):
        user, _ = _faculty(username="fac2", roles=())
        with self.assertLogs("applications.globals.auth", "INFO") as logs:
            resp = self.client.post("/api/auth/login/", {"username": "fac2", "password": "Pass!2345"})
            self.assertEqual(resp.status_code, 200)
            token = resp.json()["token"]
            self.client.post("/api/auth/logout/", HTTP_AUTHORIZATION=f"Token {token}")
        by_message = {r.getMessage(): r for r in logs.records}
        self.assertEqual(by_message["login ok"].action, "login")
        self.assertEqual(by_message["login ok"].username, "fac2")
        self.assertEqual(by_message["logout"].action, "logout")

    def test_login_failed_carries_action(self):
        with self.assertLogs("applications.globals.auth", "WARNING") as logs:
            self.client.post("/api/auth/login/", {"username": "nobody", "password": "x"})
        self.assertEqual(logs.records[0].action, "login_failed")
