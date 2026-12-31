"""Feedback Status: which students of a term have submitted course feedback,
and the calendar window that runs over the new year."""
import datetime

from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext

from applications.academic_information.models import Calendar
from applications.academic_procedures.api.views import feedback_window_message
from applications.academic_procedures.feedback_test_utils import (
    ODD, SESSION, Term, act_as, api_client, make_course, make_faculty, make_user, offer)
from applications.academic_procedures.models import FeedbackFilled
from applications.programme_curriculum.models import Semester

URL = '/academic-procedures/api/acad/feedback_status/'
TERM = {'session': SESSION, 'semester_type': ODD}
EVEN = 'Even Semester'


class FeedbackStatusTests(TestCase):
    def setUp(self):
        self.ug = Term('UG', 'B.Tech', semester_no=3)
        self.pg = Term('PG', 'M.Tech', semester_no=1)
        self.course = make_course('CS2003')
        offer(self.course, make_faculty('prof1'))
        self.done = self.ug.student('25BCS001')
        self.pending = self.ug.student('25BCS002')
        self.pg_student = self.pg.student('26MCS001')
        self.ug.register(self.done, self.course)
        self.ug.register(self.pending, self.course)
        self.pg.register(self.pg_student, self.course)
        self.fill(self.done, 3)

    def fill(self, student, semester_no, session=SESSION):
        return FeedbackFilled.objects.create(
            student=student, semester_no=semester_no, session=session)

    def client_as(self, role):
        user = make_user(role.replace(' ', '').replace('(', '').replace(')', '').lower())
        act_as(user, role)
        return api_client(user)

    def rows(self, client=None, **term):
        response = (client or self.client_as('acadadmin')).get(URL, {**TERM, **term})
        self.assertEqual(response.status_code, 200, response.content)
        return {row['roll_no']: row for row in response.json()['students']}

    def statuses(self, *args, **term):
        return {roll: row['status'] for roll, row in self.rows(*args, **term).items()}

    def test_lists_who_has_and_who_has_not_submitted(self):
        rows = self.rows()
        self.assertEqual({roll: row['status'] for roll, row in rows.items()}, {
            '25BCS001': 'submitted', '25BCS002': 'pending', '26MCS001': 'pending'})
        self.assertIsNotNone(rows['25BCS001']['submitted_at'])
        self.assertIsNone(rows['25BCS002']['submitted_at'])
        row = rows['26MCS001']
        self.assertEqual((row['level'], row['programme'], row['discipline'], row['batch'],
                          row['semester']), ('PG', 'M.Tech', 'CSE', 2025, 1))

    def test_feedback_of_another_term_does_not_count(self):
        self.fill(self.pending, 3, session='2025-26')  # an earlier try at semester 3
        self.fill(self.pending, 2)                     # another semester
        self.assertEqual(self.statuses()['25BCS002'], 'pending')

    def test_a_student_already_promoted_keeps_the_term_status(self):
        for student in (self.done, self.pending):
            student.curr_semester_no = 4
            student.save()
        statuses = self.statuses()
        self.assertEqual((statuses['25BCS001'], statuses['25BCS002']), ('submitted', 'pending'))

    def test_a_student_whose_courses_have_no_instructor_has_nothing_to_fill(self):
        student = self.ug.student('25BCS003')
        self.ug.register(student, make_course('PR4001'))
        self.assertEqual(self.statuses()['25BCS003'], 'not_needed')

    def test_a_course_graded_in_numbers_needs_no_feedback(self):
        """PBI gets a faculty member to submit its grades, but nobody teaches it."""
        client, faculty = self.client_as('acadadmin'), make_faculty('prof2')
        for roll, code in (('25BCS003', 'PR4001'), ('25BCS004', 'BTP4001')):
            student = self.ug.student(roll)
            course = make_course(code)
            offer(course, faculty)
            self.ug.register(student, course)
            self.assertEqual(self.statuses(client)[roll], 'not_needed')
        self.ug.register(student, self.course)
        self.assertEqual(self.statuses(client)['25BCS004'], 'pending')

    def test_a_backlog_kept_under_an_old_semester_is_not_the_students_semester(self):
        old = Semester.objects.create(curriculum=self.ug.semester.curriculum, semester_no=1)
        registration = self.ug.register(self.done, make_course('CS1001'))
        registration.semester_id = old
        registration.save()
        row = self.rows()['25BCS001']
        self.assertEqual((row['semester'], row['status']), (3, 'submitted'))

    def test_withdrawn_students_are_left_out(self):
        type(self.pending.id).objects.filter(pk='25BCS002').update(user_status='WITHDRAWN')
        self.assertNotIn('25BCS002', self.statuses())

    def test_another_term_lists_only_its_own_students(self):
        self.assertEqual(self.statuses(semester_type=EVEN), {})

    def test_opens_on_the_term_whose_feedback_is_being_collected(self):
        from applications.academic_procedures.api.views import _current_feedback_term
        response = self.client_as('acadadmin').get(URL)
        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual({k: body[k] for k in ('session', 'semester_type')},
                         _current_feedback_term())

    def test_each_role_sees_its_own_level(self):
        everyone = {'25BCS001', '25BCS002', '26MCS001'}
        for role, expected in (('Dean Academic', everyone), ('Director', everyone),
                               ('Acad UG', {'25BCS001', '25BCS002'}),
                               ('Acad PG', {'26MCS001'}), ('Acad Ph.D.', set())):
            with self.subTest(role):
                self.assertEqual(set(self.rows(self.client_as(role))), expected)

    def test_other_roles_are_refused(self):
        for role in ('student', 'Professor', 'HOD (CSE)'):
            with self.subTest(role):
                self.assertEqual(self.client_as(role).get(URL, TERM).status_code, 403)

    def test_a_bad_term_is_refused(self):
        client = self.client_as('acadadmin')
        for term in ({'session': SESSION}, {'session': 'x', 'semester_type': ODD}):
            with self.subTest(term):
                self.assertEqual(client.get(URL, term).status_code, 400)

    def test_queries_do_not_grow_with_students(self):
        client = self.client_as('acadadmin')
        with CaptureQueriesContext(connection, ) as few:
            client.get(URL, TERM)
        for i in range(10, 20):
            self.ug.register(self.ug.student(f'25BCS0{i}'), self.course)
        with CaptureQueriesContext(connection) as many:
            client.get(URL, TERM)
        self.assertEqual(len(few), len(many))


class WindowOverTheNewYearTests(TestCase):
    """"UG Feedback 3 2026" from 20 December to 10 January stays open in 2027."""

    def setUp(self):
        self.student = Term(semester_no=3).student('25BCS001')

    def event(self, name, start, end):
        Calendar.objects.create(description=name, from_date=start, to_date=end)

    def message(self, *now):
        return feedback_window_message(self.student, now=datetime.datetime(*now))

    def test_the_event_runs_until_its_own_end_date(self):
        self.event('UG Feedback 3 2026', datetime.date(2026, 12, 20), datetime.date(2027, 1, 10))
        self.assertIsNone(self.message(2026, 12, 31, 23, 0))
        self.assertIsNone(self.message(2027, 1, 1, 0, 5))
        self.assertIsNone(self.message(2027, 1, 10, 18, 0))
        self.assertIn('has closed', self.message(2027, 1, 11, 9, 0))

    def test_an_event_that_ended_last_year_is_not_this_years(self):
        self.event('UG Feedback 3 2026', datetime.date(2026, 12, 1), datetime.date(2026, 12, 10))
        self.assertIn('"UG Feedback 3 2027"', self.message(2027, 1, 5))

    def test_a_running_event_wins_over_one_that_has_not_started(self):
        self.event('UG Feedback 3 2026', datetime.date(2026, 12, 20), datetime.date(2027, 1, 10))
        self.event('UG Feedback 3 2027', datetime.date(2027, 12, 1), datetime.date(2027, 12, 20))
        self.assertIsNone(self.message(2027, 1, 5))
        self.assertIn('will open on 2027-12-01', self.message(2027, 6, 1))

    def test_an_event_named_for_next_year_does_not_open_early(self):
        self.event('UG Feedback 3 2027', datetime.date(2026, 12, 20), datetime.date(2027, 1, 10))
        self.assertIn('not open yet', self.message(2026, 12, 25))
        self.assertIsNone(self.message(2027, 1, 5))
