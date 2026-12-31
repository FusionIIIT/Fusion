"""A published result for the student's current semester, or the one before,
waits for that semester's course feedback. Older terms, unpublished results
and a form with nothing to fill are never held back."""
import json
from unittest import mock

from django.contrib.auth.models import User
from django.test import TestCase
from rest_framework.test import APIRequestFactory, force_authenticate

from applications.academic_information.models import Student
from applications.academic_procedures.feedback import feedback_courses
from applications.academic_procedures.models import (
    FeedbackFilled, FeedbackQuestion, course_registration,
)
from applications.examination.api import views
from applications.examination.models import ResultAnnouncement
from applications.globals.models import ExtraInfo, Faculty
from applications.examination.models import Student_grades
from applications.programme_curriculum.models import (
    Batch, Course, CourseInstructor, Curriculum, Discipline, Programme,
    Semester,
)


class FeedbackGateTests(TestCase):
    def setUp(self):
        programme = Programme.objects.create(
            category='UG', name='Test B.Tech', programme_begin_year=2026)
        discipline = Discipline.objects.create(
            name='Test Computer Science', acronym='TCSE')
        curriculum = Curriculum.objects.create(
            programme=programme, name='Test Curriculum', no_of_semester=8)
        self.batch = Batch.objects.create(
            name='B.Tech', discipline=discipline, year=2026,
            curriculum=curriculum)
        semesters = {n: Semester.objects.create(curriculum=curriculum, semester_no=n)
                     for n in (1, 2)}

        user = User.objects.create_user(username='26TCS001')
        extra = ExtraInfo.objects.create(
            id='26TCS001', user=user, user_type='student')
        self.student = Student.objects.create(
            id=extra, programme='B.Tech', batch=2026, batch_id=self.batch,
            category='GEN', curr_semester_no=2)
        self.user = user

        faculty_user = User.objects.create_user(
            username='TFAC001', first_name='Test', last_name='Faculty')
        faculty = Faculty.objects.create(id=ExtraInfo.objects.create(
            id='TFAC001', user=faculty_user, user_type='faculty'))

        for semester_no, semester_type, year, code in (
                (1, 'Odd Semester', 2026, 'TT1001'),
                (2, 'Even Semester', 2027, 'TT2001')):
            course = Course.objects.create(
                code=code, name=code, credit=4, syllabus='', ref_books='',
                max_seats=60)
            CourseInstructor.objects.create(
                course_id=course, instructor_id=faculty, year=year,
                semester_type=semester_type)
            course_registration.objects.create(
                student_id=self.student, semester_id=semesters[semester_no],
                course_id=course, session='2026-27',
                semester_type=semester_type, working_year=year)
            Student_grades.objects.create(
                course_id=course, semester=semester_no, year=year,
                roll_no='26TCS001', grade='A', batch=2026,
                academic_year='2026-27', semester_type=semester_type)
            ResultAnnouncement.objects.create(
                batch=self.batch, semester=semester_no,
                semester_type=semester_type, announced=True)

        # Only this test's question (the database seeds the real ones).
        FeedbackQuestion.objects.all().delete()
        FeedbackQuestion.objects.create(
            section='contents', text='Was it clear?', order=1)
        self.factory = APIRequestFactory()
        # Semester 1's feedback was given, so only semester 2 is in question.
        self.first = FeedbackFilled.objects.create(
            student=self.student, semester_no=1, session='2026-27')
        # Whatever today's date, semester 2's feedback is the one collected.
        patcher = mock.patch(
            'applications.academic_procedures.api.views._current_feedback_term',
            return_value={'session': '2026-27', 'semester_type': 'Even Semester'})
        patcher.start()
        self.addCleanup(patcher.stop)

    def check_result(self, semester_no, semester_type):
        request = self.factory.post('/x/', {
            'semester_no': semester_no, 'semester_type': semester_type},
            format='json')
        force_authenticate(request, user=self.user)
        return json.loads(views.CheckResultView.as_view()(request).content)

    def credit_summary_semesters(self):
        request = self.factory.get('/x/')
        force_authenticate(request, user=self.user)
        data = views.StudentCreditSummaryView.as_view()(request).data
        return [sem['semester_no'] for sem in data['semesters']]

    def test_a_course_graded_in_numbers_holds_nothing(self):
        """A PBI-only semester, with a faculty member to submit its grades."""
        self.assertTrue(self.check_result(2, 'Even Semester')['require_feedback'])
        Course.objects.filter(code='TT2001').update(code='PR4001')
        self.assertEqual(feedback_courses(self.student, 2), [])
        self.assertTrue(self.check_result(2, 'Even Semester')['success'])

    def test_pbi_beside_a_taught_course_asks_only_about_that_course(self):
        pbi = Course.objects.create(
            code='PR4002', name='PBI', credit=12, syllabus='', ref_books='', max_seats=60)
        taught = CourseInstructor.objects.get(course_id__code='TT2001')
        CourseInstructor.objects.create(
            course_id=pbi, instructor_id=taught.instructor_id, year=2027,
            semester_type='Even Semester')
        course_registration.objects.create(
            student_id=self.student, course_id=pbi, session='2026-27',
            semester_id=Semester.objects.get(semester_no=2),
            semester_type='Even Semester', working_year=2027)
        self.assertEqual([c['code'] for c in feedback_courses(self.student, 2)], ['TT2001'])
        self.assertTrue(self.check_result(2, 'Even Semester')['require_feedback'])

    def test_a_code_added_for_numeric_grades_is_left_out_of_feedback(self):
        """One list decides both, so a new PBI code cannot miss one of them."""
        Course.objects.filter(code='TT2001').update(code='PR4003')
        with mock.patch.object(views, 'SPECIAL_NUMERIC_GRADE_CODES', {'PR4003'}):
            self.assertTrue(views.is_valid_grade('8.5', 'PR4003'))
            self.assertFalse(views.is_valid_grade('A', 'PR4003'))
            self.assertEqual(feedback_courses(self.student, 2), [])

    def test_an_older_semester_is_never_held_back(self):
        self.first.delete()
        Student.objects.filter(pk=self.student.pk).update(curr_semester_no=3)
        self.assertTrue(self.check_result(1, 'Odd Semester')['success'])

    def test_a_promotion_does_not_release_the_result(self):
        # Semester 2 is current; semester 1 was left without feedback.
        self.first.delete()
        self.assertTrue(self.check_result(1, 'Odd Semester')['require_feedback'])
        self.assertEqual(self.credit_summary_semesters(), [])

        # The form opens for semester 1 without a calendar window, whatever
        # term is being collected by then, and submitting releases the result.
        ResultAnnouncement.objects.filter(semester=2).update(announced=False)
        client = self.feedback_client()
        form = client.get('/academic-procedures/api/stu/feedback_questions/').json()
        self.assertEqual((form['open'], form['semester_no']), (True, 1))
        self.assertEqual(self.submit_feedback(client, self.answer_all(client)).status_code, 201)
        self.assertTrue(self.check_result(1, 'Odd Semester')['success'])

    def test_both_semesters_held_are_answered_one_after_the_other(self):
        self.first.delete()
        client = self.feedback_client()
        for semester_no in (2, 1):
            form = client.get('/academic-procedures/api/stu/feedback_questions/').json()
            self.assertEqual((form['open'], form['semester_no']), (True, semester_no))
            self.assertEqual(
                self.submit_feedback(client, self.answer_all(client)).status_code, 201)
        self.assertEqual(self.credit_summary_semesters(), [1, 2])

    def test_the_current_semester_waits_for_feedback(self):
        result = self.check_result(2, 'Even Semester')
        self.assertFalse(result['success'])
        self.assertTrue(result['require_feedback'])

        FeedbackFilled.objects.create(student=self.student, semester_no=2, session='2026-27')
        self.assertTrue(self.check_result(2, 'Even Semester')['success'])

    def test_an_unpublished_result_says_so_before_asking_for_feedback(self):
        ResultAnnouncement.objects.filter(semester=2).update(announced=False)
        result = self.check_result(2, 'Even Semester')
        self.assertEqual(result['message'], 'Results not announced yet.')
        self.assertNotIn('require_feedback', result)

    def test_a_form_with_nothing_to_fill_does_not_block(self):
        FeedbackQuestion.objects.all().delete()
        self.assertTrue(self.check_result(2, 'Even Semester')['success'])

        FeedbackQuestion.objects.create(
            section='contents', text='Was it clear?', order=1)
        CourseInstructor.objects.filter(semester_type='Even Semester').delete()
        self.assertTrue(self.check_result(2, 'Even Semester')['success'])

    def test_the_result_sheet_follows_the_same_rule(self):
        def sheet(payload):
            request = self.factory.post('/x/', payload, format='json')
            force_authenticate(request, user=self.user)
            return views.GenerateStudentResultPDFAPI.as_view()(request)

        held = sheet({'semester_no': 2, 'semester_type': 'Even Semester'})
        self.assertEqual(held.status_code, 403)
        self.assertTrue(json.loads(held.content)['require_feedback'])
        self.assertEqual(sheet({'semester_type': 'Even Semester'}).status_code, 400)

        FeedbackFilled.objects.create(student=self.student, semester_no=2, session='2026-27')
        released = sheet({'semester_no': 2, 'semester_type': 'Even Semester'})
        self.assertEqual(released['Content-Type'], 'application/pdf')

    def test_the_credit_summary_holds_back_the_same_semester(self):
        self.assertEqual(self.credit_summary_semesters(), [1])
        FeedbackFilled.objects.create(student=self.student, semester_no=2, session='2026-27')
        self.assertEqual(self.credit_summary_semesters(), [1, 2])

    # --- Held only from 2026-27 on -------------------------------------------

    def test_a_result_from_before_2026_27_is_never_held(self):
        # e.g. an alumnus still at semester 8 of 2025-26, who never filled
        # feedback: feedback was not required then.
        course_registration.objects.filter(semester_id__semester_no=2).update(
            session='2025-26', working_year=2026)
        CourseInstructor.objects.filter(semester_type='Even Semester').update(year=2026)
        Student_grades.objects.filter(semester=2).update(academic_year='2025-26', year=2026)
        from applications.academic_procedures.feedback import feedback_courses
        self.assertTrue(feedback_courses(self.student))  # there is something to fill
        self.assertTrue(self.check_result(2, 'Even Semester')['success'])
        self.assertEqual(self.credit_summary_semesters(), [1, 2])

    # --- Late feedback unlocks a held result ---------------------------------

    def feedback_client(self):
        from django.utils import timezone
        from rest_framework.test import APIClient
        from applications.globals.models import Designation, HoldsDesignation
        HoldsDesignation.objects.create(
            user=self.user, working=self.user, held_at=timezone.now(),
            designation=Designation.objects.get_or_create(name='student')[0])
        client = APIClient()
        client.force_authenticate(user=self.user)
        return client

    def test_a_held_student_can_fill_feedback_outside_the_window(self):
        client = self.feedback_client()   # no "Feedback 2 <year>" calendar event
        form = client.get('/academic-procedures/api/stu/feedback_questions/').json()
        self.assertTrue(form['open'])
        self.assertEqual([c['code'] for c in form['courses']], ['TT2001'])

        question = FeedbackQuestion.objects.get(text='Was it clear?')
        option = question.options.create(text='Excellent', order=1)
        response = self.submit_feedback(client, [{
            'question_id': question.id, 'option_id': option.id,
            'course_id': form['courses'][0]['course_id'], 'text_answer': ''}])
        self.assertEqual(response.status_code, 201, response.content)
        self.assertTrue(self.check_result(2, 'Even Semester')['success'])

    def test_without_a_held_result_the_window_still_applies(self):
        ResultAnnouncement.objects.filter(semester=2).update(announced=False)
        client = self.feedback_client()
        form = client.get('/academic-procedures/api/stu/feedback_questions/').json()
        self.assertFalse(form['open'])
        self.assertEqual(client.post('/academic-procedures/api/stu/feedback_submit/',
                                     {'responses': []}, format='json').status_code, 403)

    # --- Review fixes ---------------------------------------------------------

    def submit_feedback(self, client, responses):
        # The form saves each course, then submits the whole form.
        by_course = {}
        for r in responses:
            by_course.setdefault(r.get('course_id'), []).append(r)
        for course_id, answers in by_course.items():
            client.post('/academic-procedures/api/stu/feedback_save/',
                        {'course_id': course_id, 'has_lab': False, 'responses': answers},
                        format='json')
        return client.post('/academic-procedures/api/stu/feedback_submit/', {}, format='json')

    def answer_all(self, client):
        question = FeedbackQuestion.objects.get(text='Was it clear?')
        option = question.options.first() or question.options.create(text='Excellent', order=1)
        form = client.get('/academic-procedures/api/stu/feedback_questions/').json()
        return [{'question_id': question.id, 'option_id': option.id,
                 'course_id': c['course_id'], 'text_answer': ''} for c in form['courses']]

    def test_a_bogus_or_partial_submission_does_not_release_the_result(self):
        client = self.feedback_client()
        question = FeedbackQuestion.objects.get(text='Was it clear?')
        question.options.create(text='Excellent', order=1)
        course_id = Course.objects.get(code='TT2001').id
        for responses in (
                [{'question_id': 999999, 'option_id': None, 'course_id': course_id}],
                [{'question_id': question.id, 'option_id': None, 'course_id': course_id,
                  'text_answer': 'ok'}]):
            self.assertEqual(self.submit_feedback(client, responses).status_code, 400)
        self.assertFalse(FeedbackFilled.objects.filter(semester_no=2).exists())
        self.assertTrue(self.check_result(2, 'Even Semester')['require_feedback'])

    def add_summer_term(self):
        summer = Course.objects.create(code='TT2S01', name='TT2S01', credit=2,
                                       syllabus='', ref_books='', max_seats=60)
        faculty = CourseInstructor.objects.first().instructor_id
        CourseInstructor.objects.create(course_id=summer, instructor_id=faculty,
                                        year=2026, semester_type='Summer Semester')
        course_registration.objects.create(
            student_id=self.student, semester_id=Semester.objects.get(semester_no=2),
            course_id=summer, session='2026-27', semester_type='Summer Semester',
            working_year=2027)
        Student_grades.objects.create(
            course_id=summer, semester=2, year=2027, roll_no='26TCS001', grade='B',
            batch=2026, academic_year='2026-27', semester_type='Summer Semester')
        ResultAnnouncement.objects.create(
            batch=self.batch, semester=2, semester_type='Summer Semester', announced=True)

    def test_the_summer_result_is_held_with_the_term_and_never_blocks_the_form(self):
        # A Summer result's CPI counts the held Even grades, so it waits too.
        self.add_summer_term()
        client = self.feedback_client()   # no calendar window
        form = client.get('/academic-procedures/api/stu/feedback_questions/').json()
        self.assertTrue(form['open'])
        self.assertEqual([c['code'] for c in form['courses']], ['TT2001'])
        self.assertTrue(self.check_result(2, 'Summer Semester')['require_feedback'])
        self.assertTrue(self.check_result(2, 'Even Semester')['require_feedback'])
        self.assertEqual(self.credit_summary_semesters(), [1])

        self.assertEqual(self.submit_feedback(client, self.answer_all(client)).status_code, 201)
        self.assertTrue(self.check_result(2, 'Summer Semester')['success'])
        self.assertTrue(self.check_result(2, 'Even Semester')['success'])

    def test_a_declared_summer_result_alone_lets_the_held_student_fill_feedback(self):
        self.add_summer_term()
        ResultAnnouncement.objects.filter(semester=2, semester_type='Even Semester').update(
            announced=False)
        client = self.feedback_client()
        self.assertTrue(client.get('/academic-procedures/api/stu/feedback_questions/').json()['open'])

    def test_a_registration_without_a_session_does_not_break_result_pages(self):
        course_registration.objects.create(
            student_id=self.student, semester_id=Semester.objects.get(semester_no=2),
            course_id=Course.objects.get(code='TT1001'), session=None,
            semester_type='Even Semester')
        self.assertEqual(self.credit_summary_semesters(), [1])
        self.assertTrue(self.check_result(2, 'Even Semester')['require_feedback'])

    def test_a_repeated_semester_is_a_new_term(self):
        # Semester 2 first attempted in 2025-26 (feedback filled then), now
        # repeated in 2026-27 with the same course.
        FeedbackFilled.objects.create(student=self.student, semester_no=2, session='2025-26')
        course_registration.objects.filter(session='2026-27', semester_type='Even Semester').update(
            registration_type='Backlog')
        course_registration.objects.create(
            student_id=self.student, semester_id=Semester.objects.get(semester_no=2),
            course_id=Course.objects.get(code='TT2001'), session='2025-26',
            semester_type='Even Semester', working_year=2026)
        self.assertTrue(self.check_result(2, 'Even Semester')['require_feedback'])

        client = self.feedback_client()
        self.assertEqual(self.submit_feedback(client, self.answer_all(client)).status_code, 201)
        self.assertTrue(FeedbackFilled.objects.filter(
            student=self.student, semester_no=2, session='2026-27').exists())
        self.assertTrue(self.check_result(2, 'Even Semester')['success'])
