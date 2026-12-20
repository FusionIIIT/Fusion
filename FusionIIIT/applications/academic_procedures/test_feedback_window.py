import datetime

from django.contrib.auth.models import User
from django.test import TestCase
from rest_framework.authtoken.models import Token
from rest_framework.test import APIClient

from applications.academic_information.models import Calendar, Student
from applications.academic_procedures.models import (
    FeedbackFilled, FeedbackOption, FeedbackQuestion, FeedbackResponse,
    course_registration)
from applications.examination.test_attendance_sheet import make_faculty
from applications.globals.models import Designation, ExtraInfo, HoldsDesignation
from applications.programme_curriculum.models import (
    Batch, Course, CourseInstructor, CourseSlot, Curriculum, Discipline,
    Programme, Semester)

QUESTIONS_URL = '/academic-procedures/api/stu/feedback_questions/'
SUBMIT_URL = '/academic-procedures/api/stu/feedback_submit/'
SAVE_URL = '/academic-procedures/api/stu/feedback_save/'


class FeedbackWindowTests(TestCase):
    """Course feedback is open only inside the "<UG|PG|PhD> Feedback <sem> <year>"
    Academic Calendar event for the student's level and current semester."""

    def setUp(self):
        programme = Programme.objects.create(category='UG', name='B.Tech', programme_begin_year=2025)
        curriculum = Curriculum.objects.create(programme=programme, name='B.Tech 2025', no_of_semester=8)
        discipline = Discipline.objects.create(name='Computer Science and Engineering', acronym='CSE')
        batch = Batch.objects.create(name='B.Tech', discipline=discipline, year=2025, curriculum=curriculum)
        semester = Semester.objects.create(curriculum=curriculum, semester_no=3)
        slot = CourseSlot.objects.create(semester=semester, name='CS3', type='Professional Core')
        self.course = Course.objects.create(code='CS2003', name='Data Structures', credit=4,
                                            syllabus='', ref_books='')
        CourseInstructor.objects.create(course_id=self.course, instructor_id=make_faculty('prof1', 'A', 'B'),
                                        year=2026, semester_type='Odd Semester')

        user = User.objects.create_user(username='25BCS001')
        extra = ExtraInfo.objects.create(id='25BCS001', user=user, user_type='student',
                                         user_status='PRESENT')
        HoldsDesignation.objects.create(
            user=user, working=user, designation=Designation.objects.get_or_create(name='student')[0])
        self.student = Student.objects.create(id=extra, programme='B.Tech', batch=2025, batch_id=batch,
                                              category='GEN', curr_semester_no=3)
        course_registration.objects.create(
            student_id=self.student, semester_id=semester, course_id=self.course, course_slot_id=slot,
            registration_type='Regular', semester_type='Odd Semester', session='2026-27')

        FeedbackQuestion.objects.all().delete()  # only this test's question
        self.question = FeedbackQuestion.objects.create(section='contents', text='Pace', order=1)
        self.option = FeedbackOption.objects.create(question=self.question, text='Excellent', order=1)

        self.client = APIClient()
        self.client.credentials(HTTP_AUTHORIZATION=f'Token {Token.objects.create(user=user).key}')

    def open_window(self, start_offset=-1, end_offset=1, sem=3, level='UG'):
        today = datetime.date.today()
        Calendar.objects.create(description=f'{level} Feedback {sem} {today.year}',
                                from_date=today + datetime.timedelta(days=start_offset),
                                to_date=today + datetime.timedelta(days=end_offset))

    def submit(self, responses=None):
        if responses is None:
            responses = [{'question_id': self.question.id, 'option_id': self.option.id,
                          'course_id': self.course.id, 'text_answer': ''}]
        # The form saves the course first, then submits the whole form.
        self.client.post(SAVE_URL, {'course_id': self.course.id, 'has_lab': False,
                                    'responses': responses}, format='json')
        return self.client.post(SUBMIT_URL, {}, format='json')

    def test_closed_without_calendar_event(self):
        data = self.client.get(QUESTIONS_URL).json()
        self.assertFalse(data['open'])
        self.assertIn(f'UG Feedback 3 {datetime.date.today().year}', data['message'])
        self.assertEqual(data['courses'], [])

        response = self.submit()
        self.assertEqual(response.status_code, 403)
        self.assertFalse(FeedbackFilled.objects.exists())
        self.assertFalse(FeedbackResponse.objects.exists())

    def test_closed_before_the_window_starts(self):
        self.open_window(start_offset=2, end_offset=5)
        data = self.client.get(QUESTIONS_URL).json()
        self.assertFalse(data['open'])
        self.assertIn('will open', data['message'])
        self.assertEqual(self.submit().status_code, 403)

    def test_closed_after_the_window_ends(self):
        self.open_window(start_offset=-5, end_offset=-1)
        data = self.client.get(QUESTIONS_URL).json()
        self.assertFalse(data['open'])
        self.assertIn('has closed', data['message'])
        self.assertEqual(self.submit().status_code, 403)

    def test_event_for_another_semester_does_not_open_it(self):
        self.open_window(sem=5)
        self.assertFalse(self.client.get(QUESTIONS_URL).json()['open'])

    def test_open_inside_the_window(self):
        self.open_window()
        data = self.client.get(QUESTIONS_URL).json()
        self.assertTrue(data['open'])
        self.assertEqual([c['code'] for c in data['courses']], ['CS2003'])

        response = self.submit()
        self.assertEqual(response.status_code, 201, response.content)
        self.assertEqual(FeedbackResponse.objects.count(), 1)
        self.assertTrue(FeedbackFilled.objects.filter(student=self.student, semester_no=3).exists())

    def test_empty_submission_does_not_lock_the_student(self):
        self.open_window()
        response = self.submit(responses=[])
        self.assertEqual(response.status_code, 400)
        self.assertFalse(FeedbackFilled.objects.exists())

    def test_an_event_for_another_level_does_not_open_it(self):
        # "PG Feedback 3" and "PhD Feedback 3" must not open semester 3 for UG.
        self.open_window(level='PG')
        self.open_window(level='PhD')
        self.assertFalse(self.client.get(QUESTIONS_URL).json()['open'])

    def test_an_unprefixed_event_does_not_open_it(self):
        today = datetime.date.today()
        Calendar.objects.create(description=f'Feedback 3 {today.year}',
                                from_date=today - datetime.timedelta(days=1),
                                to_date=today + datetime.timedelta(days=1))
        self.assertFalse(self.client.get(QUESTIONS_URL).json()['open'])

    def test_pg_and_phd_students_use_their_own_event(self):
        for programme, category, level in (('M.Tech', 'PG', 'PG'), ('PhD', 'PHD', 'PhD')):
            with self.subTest(level=level):
                Calendar.objects.all().delete()
                programme_row = self.student.batch_id.curriculum.programme
                programme_row.category = category
                programme_row.save()
                self.student.programme = programme
                self.student.save()

                self.open_window(level='UG')
                data = self.client.get(QUESTIONS_URL).json()
                self.assertFalse(data['open'])
                self.assertIn(f'{level} Feedback 3 {datetime.date.today().year}', data['message'])

                self.open_window(level=level)
                self.assertTrue(self.client.get(QUESTIONS_URL).json()['open'])
