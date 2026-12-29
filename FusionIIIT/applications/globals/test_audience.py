"""An event or announcement can be for several roles, programmes, batches,
departments or people at once."""
from django.contrib.auth.models import User
from django.test import TestCase
from notifications.models import Notification

from applications.academic_information.models import Calendar
from applications.academic_procedures.feedback_test_utils import (
    Term, act_as, api_client, designate, make_user)
from applications.globals.models import Announcement, DepartmentInfo, Designation

EVENT_URL = '/aims/api/calendar/add/'
ANNOUNCE_URL = '/api/announcements/create/'
NOTIFICATIONS_URL = '/api/notification/'


class AudienceTests(TestCase):
    def setUp(self):
        self.office = make_user('office')
        act_as(self.office, 'acadadmin')
        self.client = api_client(self.office)
        self.ug, self.pg, self.phd = (
            Term(category, programme, acronym=category) for category, programme in
            (('UG', 'B.Tech'), ('PG', 'M.Tech'), ('PHD', 'PhD')))
        for term, roll in ((self.ug, 'ug1'), (self.pg, 'pg1'), (self.phd, 'phd1')):
            term.student(roll)
        self.hod = make_user('hod', 'faculty', 'CSE')
        self.dean = make_user('dean', 'faculty', 'ECE')
        designate(self.hod, 'HOD (CSE)')
        designate(self.dean, 'Dean Academic')

    def event(self, audience_type, targets):
        return self.client.post(EVENT_URL, {
            'description': 'UG Feedback 3 2026', 'from_date': '2026-12-29',
            'to_date': '2026-12-31', 'audience_type': audience_type, 'targets': targets,
        }, format='json')

    def notified(self):
        names = list(Notification.objects.values_list('recipient__username', flat=True))
        self.assertEqual(len(names), len(set(names)))  # each user once
        return set(names)

    def ids(self, model, *names):
        # As strings, like the form sends them.
        return [str(pk) for pk in model.objects.filter(name__in=names).values_list('pk', flat=True)]

    def test_several_of_each_kind(self):
        cases = {
            'role': (self.ids(Designation, 'HOD (CSE)', 'Dean Academic'), {'hod', 'dean'}),
            'programme': (['UG', 'PHD'], {'ug1', 'phd1'}),
            'batch': ([str(self.ug.batch.pk), str(self.pg.batch.pk)], {'ug1', 'pg1'}),
            'department': (self.ids(DepartmentInfo, 'CSE', 'ECE'), {'hod', 'dean'}),
            'individual': ([str(User.objects.get(username=name).pk) for name in ('ug1', 'dean')],
                           {'ug1', 'dean'}),
        }
        for audience_type, (targets, expected) in cases.items():
            with self.subTest(audience_type):
                Notification.objects.all().delete()
                response = self.event(audience_type, targets)
                self.assertEqual(response.status_code, 200, response.content)
                self.assertEqual(self.notified(), expected)
                event = Calendar.objects.latest('id')
                self.assertEqual(event.audience_type, audience_type)
                self.assertEqual({str(t) for t in event.targets}, set(targets))

    def test_someone_in_two_chosen_roles_is_notified_once(self):
        designate(self.hod, 'Dean Academic')
        self.event('role', self.ids(Designation, 'HOD (CSE)', 'Dean Academic'))
        self.assertEqual(self.notified(), {'hod', 'dean'})

    def test_it_shows_under_any_of_the_chosen_roles_only(self):
        self.event('role', self.ids(Designation, 'HOD (CSE)', 'Dean Academic'))
        for user, role in ((self.hod, 'HOD (CSE)'), (self.dean, 'Dean Academic')):
            for acting, count in ((role, 1), ('Professor', 0)):
                with self.subTest(f'{user} as {acting}'):
                    user.extrainfo.last_selected_role = acting
                    user.extrainfo.save()
                    shown = api_client(user).get(NOTIFICATIONS_URL).json()['notifications']
                    self.assertEqual(len(shown), count)

    def test_nothing_or_something_unknown_chosen_is_refused(self):
        for audience_type, targets in (
                ('role', []), ('role', None), ('batch', ['999999']), ('programme', ['MBA']),
                ('department', ['x']), ('nobody', ['1'])):
            with self.subTest(f'{audience_type} {targets}'):
                self.assertEqual(self.event(audience_type, targets).status_code, 400)
        self.assertFalse(Calendar.objects.exists())
        self.assertFalse(Notification.objects.exists())

    def announce(self, client, audience_type, targets):
        return client.post(ANNOUNCE_URL, {
            'title': 'Notice', 'message': 'Hello', 'audience_type': audience_type,
            'targets': targets}, format='json')

    def test_an_announcement_takes_several_too(self):
        response = self.announce(self.client, 'programme', ['PG', 'PHD'])
        self.assertEqual(response.status_code, 201, response.content)
        self.assertEqual(self.notified(), {'pg1', 'phd1'})
        self.assertEqual(Announcement.objects.get().targets, ['PG', 'PHD'])
        self.assertEqual(self.announce(self.client, 'batch', []).status_code, 400)

    def test_a_programme_admin_cannot_reach_another_programme(self):
        admin = make_user('acadug')
        act_as(admin, 'Acad UG')
        client = api_client(admin)
        self.assertEqual(self.announce(client, 'programme', ['UG', 'PG']).status_code, 403)
        self.assertFalse(Announcement.objects.exists())
        self.assertEqual(self.announce(client, 'programme', ['UG']).status_code, 201)
        self.assertEqual(self.notified(), {'ug1'})
