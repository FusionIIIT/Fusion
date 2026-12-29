"""Adding a calendar event answers quickly even when it notifies everyone."""
import io
from unittest import mock

import pandas as pd
from django.contrib.auth.models import User
from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from notifications.models import Notification

from applications.academic_information.models import Calendar
from applications.academic_procedures.feedback_test_utils import act_as, api_client, make_user

ADD_URL = '/aims/api/calendar/add/'
EVENT = {'description': 'UG Feedback 3 2026', 'from_date': '2026-12-29',
         'to_date': '2026-12-31', 'audience_type': 'all'}


class CalendarEventTests(TestCase):
    def setUp(self):
        self.user = make_user('office')
        act_as(self.user, 'acadadmin')
        self.client = api_client(self.user)

    def add(self, **changes):
        return self.client.post(ADD_URL, {**EVENT, **changes}, format='json')

    def test_everyone_is_notified_without_a_query_each(self):
        User.objects.bulk_create([User(username=f'u{i}') for i in range(300)])
        with CaptureQueriesContext(connection) as queries:
            self.assertEqual(self.add().status_code, 200)
        self.assertLess(len(queries), 30)
        self.assertEqual(Notification.objects.count(), User.objects.count())

        notification = Notification.objects.get(recipient=self.user)
        self.assertEqual((notification.actor, notification.verb, notification.description),
                         (self.user, 'UG Feedback 3 2026', '2026-12-29 to 2026-12-31'))
        self.assertEqual(notification.data,
                         {'url': '', 'module': 'Academic Calendar', 'role': None})
        self.assertTrue(notification.unread)

    def test_a_failure_leaves_no_event_behind(self):
        # Otherwise trying again would add the event twice.
        self.client.raise_request_exception = False
        with mock.patch('applications.academic_information.api.views.notify_many',
                        side_effect=RuntimeError):
            self.assertEqual(self.add().status_code, 500)
        self.assertFalse(Calendar.objects.exists())

    def test_spaces_around_the_name_are_dropped(self):
        # Windows are found by the exact name, so " UG Feedback 3 2026" opened nothing.
        self.add(description=' UG Feedback  3 2026 ')
        event = Calendar.objects.get()
        self.assertEqual(event.description, 'UG Feedback 3 2026')

        self.client.put('/aims/api/calendar/update/', {
            **EVENT, 'id': event.id, 'description': ' UG Feedback 5 2026'}, format='json')
        event.refresh_from_db()
        self.assertEqual(event.description, 'UG Feedback 5 2026')

    def test_an_imported_name_is_cleaned_too(self):
        sheet = io.BytesIO()
        pd.DataFrame([{**EVENT, 'description': 'PG Feedback 1 2026 '}]).to_excel(sheet, index=False)
        sheet.seek(0)
        sheet.name = 'calendar.xlsx'
        response = self.client.post('/aims/api/calendar/import/', {'file': sheet},
                                    format='multipart')
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(Calendar.objects.get().description, 'PG Feedback 1 2026')
