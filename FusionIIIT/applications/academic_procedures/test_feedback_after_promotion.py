"""A student already moved to the next semester still gives feedback on the
semester whose feedback is being collected."""
import datetime
from unittest import mock

from django.test import TestCase

from applications.academic_information.models import Calendar
from applications.academic_procedures.api import views
from applications.academic_procedures.feedback_test_utils import (
    ODD, SESSION, Term, api_client, make_course, make_faculty, offer, open_window, question)
from applications.academic_procedures.models import FeedbackDraft, FeedbackFilled, FeedbackQuestion, \
    FeedbackResponse
from applications.programme_curriculum.models import Semester

BASE = '/academic-procedures/api/stu/feedback_'
EVEN = 'Even Semester'


class FeedbackAfterPromotionTests(TestCase):
    def setUp(self):
        self.term = Term(semester_no=7)
        self.student = self.term.student('23BCS001')
        self.old = make_course('CS4001')
        self.new = make_course('CS4002')
        offer(self.old, make_faculty('prof1'))
        offer(self.new, make_faculty('prof2'), year=2027, semester_type=EVEN)
        self.registration = self.term.register(self.student, self.old)
        # Promoted, and registered for semester 8 as well.
        self.term.semester = Semester.objects.create(
            curriculum=self.term.semester.curriculum, semester_no=8)
        self.term.register(self.student, self.new, semester_type=EVEN)
        self.student.curr_semester_no = 8
        self.student.save()
        FeedbackQuestion.objects.all().delete()
        self.question = question('contents', 'Pace')
        self.client = api_client(self.student.id.user)
        self.collecting(ODD)

    def collecting(self, semester_type, session=SESSION):
        patcher = mock.patch.object(views, '_current_feedback_term', return_value={
            'session': session, 'semester_type': semester_type})
        patcher.start()
        self.addCleanup(patcher.stop)

    def form(self):
        return self.client.get(f'{BASE}questions/').json()

    def codes(self, form):
        return [course['code'] for course in form['courses']]

    def test_the_form_is_for_the_semester_being_collected(self):
        open_window(sem=7)
        form = self.form()
        self.assertTrue(form['open'])
        self.assertEqual((form['semester_no'], self.codes(form)), (7, ['CS4001']))

    def test_saving_and_submitting_record_that_semester(self):
        open_window(sem=7)
        answers = [{'question_id': self.question.id,
                    'option_id': self.question.options.first().id}]
        saved = self.client.post(f'{BASE}save/', {
            'course_id': self.old.id, 'has_lab': False, 'responses': answers}, format='json')
        self.assertEqual(saved.status_code, 201, saved.content)
        self.assertEqual(list(self.form()['drafts']), [str(self.old.id)])
        self.assertEqual(self.client.post(f'{BASE}submit/', {}, format='json').status_code, 201)

        filled = FeedbackFilled.objects.get()
        self.assertEqual((filled.semester_no, filled.session), (7, SESSION))
        response = FeedbackResponse.objects.get()
        self.assertEqual((response.course_id, response.session, response.semester_type),
                         (self.old.id, SESSION, ODD))
        self.assertFalse(FeedbackDraft.objects.exists())
        self.assertTrue(self.form()['filled'])
        self.assertEqual(
            self.client.post(f'{BASE}submit/', {}, format='json').status_code, 409)

    def test_the_new_semesters_courses_cannot_be_answered_yet(self):
        open_window(sem=7)
        saved = self.client.post(f'{BASE}save/', {
            'course_id': self.new.id, 'has_lab': False, 'responses': []}, format='json')
        self.assertEqual(saved.status_code, 400)

    def test_outside_the_window_the_message_is_about_that_semester(self):
        form = self.form()
        self.assertFalse(form['open'])
        self.assertIn('UG Feedback 7 ', form['message'])
        self.assertEqual(self.client.post(f'{BASE}submit/', {}, format='json').status_code, 403)

    def test_the_new_semesters_own_window_comes_first(self):
        # Semester 8's window opens while the Odd term is still the one collected last.
        FeedbackFilled.objects.create(student=self.student, semester_no=7, session=SESSION)
        open_window(sem=8)
        form = self.form()
        self.assertTrue(form['open'])
        self.assertFalse(form['filled'])
        self.assertEqual((form['semester_no'], self.codes(form)), (8, ['CS4002']))

    def test_once_the_next_term_is_collected_the_form_moves_on(self):
        self.collecting(EVEN)
        open_window(sem=7)
        self.assertIn('UG Feedback 8 ', self.form()['message'])

    def test_a_previous_semester_of_an_earlier_year_stays_closed(self):
        # A window for this year's semester 7 is not for last year's students.
        self.registration.session = '2025-26'
        self.registration.save()
        open_window(sem=7)
        self.assertFalse(self.form()['open'])

    def test_a_student_not_promoted_is_not_sent_back(self):
        self.student.curr_semester_no = 7
        self.student.save()
        open_window(sem=7)
        self.assertEqual(self.form()['semester_no'], 7)

    def test_works_over_the_new_year(self):
        Calendar.objects.create(description='UG Feedback 7 2026',
                                from_date=datetime.date(2026, 12, 28),
                                to_date=datetime.date(2027, 1, 8))
        mock.patch.stopall()
        for now in (datetime.datetime(2026, 12, 29, 12), datetime.datetime(2027, 1, 5, 12)):
            with self.subTest(now):
                self.assertEqual(views.feedback_semester(self.student, now), 7)
                self.assertIsNone(views.feedback_window_message(self.student, 7, now))
