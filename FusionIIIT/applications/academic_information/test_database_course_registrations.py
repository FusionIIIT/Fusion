from django.contrib.auth.models import User
from django.test import Client, TestCase
from django.utils import timezone
from rest_framework.authtoken.models import Token

from applications.academic_information.models import Student
from applications.academic_procedures.models import course_registration
from applications.globals.models import Designation, ExtraInfo, HoldsDesignation
from applications.programme_curriculum.models import (
    Batch,
    Course,
    Curriculum,
    Discipline,
    Programme,
    Semester,
)

URL = '/aims/api/database/course-registrations/'
TERM = {'session': '2026-27', 'semester_type': 'Odd Semester'}


class DatabaseCourseRegistrationsTests(TestCase):
    """Course registrations of a term: session and semester type are required;
    batch year, programme type and programme batch each narrow it."""

    def setUp(self):
        admin = User.objects.create_user(username='course_reg_admin')
        HoldsDesignation.objects.create(
            user=admin, working=admin, held_at=timezone.now(),
            designation=Designation.objects.create(name='acadadmin'))
        self.client = Client(HTTP_AUTHORIZATION=f'Token {Token.objects.create(user=admin).key}')

        cse = Discipline.objects.create(name='Computer Science and Engineering', acronym='CSE')
        ug = Curriculum.objects.create(
            programme=Programme.objects.create(category='UG', name='B.Tech', programme_begin_year=2024),
            name='B.Tech 2024', no_of_semester=8)
        pg = Curriculum.objects.create(
            programme=Programme.objects.create(category='PG', name='M.Tech', programme_begin_year=2026),
            name='M.Tech AI 2026', no_of_semester=4)
        self.btech = Batch.objects.create(name='B.Tech', year=2024, curriculum=ug, discipline=cse)
        self.mtech = Batch.objects.create(name='M.Tech AI & ML', year=2026, curriculum=pg, discipline=cse)
        course = Course.objects.create(code='CS101', name='Programming', credit=4,
                                       syllabus='', ref_books='')

        self.register('24BCS001', 'B.Tech', self.btech, course)
        self.register('26MCSA01', 'M.Tech', self.mtech, course)
        # Another term: never in this report.
        self.register('24BCS002', 'B.Tech', self.btech, course, session='2025-26')

    def register(self, roll, programme, batch, course, session='2026-27', semester_no=1):
        user = User.objects.create_user(username=roll, first_name='Student', last_name=roll)
        student = Student.objects.create(
            id=ExtraInfo.objects.create(id=roll, user=user, user_type='student'),
            programme=programme, batch=batch.year, batch_id=batch, category='GEN')
        semester, _ = Semester.objects.get_or_create(curriculum=batch.curriculum, semester_no=semester_no)
        course_registration.objects.create(
            student_id=student, semester_id=semester, course_id=course,
            session=session, semester_type='Odd Semester')

    def rolls(self, **params):
        response = self.client.get(URL, {**TERM, **params})
        self.assertEqual(response.status_code, 200, response.content)
        return {row['roll_no'] for row in response.json()['rows']}

    def test_batch_is_optional(self):
        self.assertEqual(self.rolls(), {'24BCS001', '26MCSA01'})

    def test_each_row_gives_the_semester_registered_in(self):
        """The registration's own semester, not the one the student is in now."""
        course = Course.objects.get(code='CS101')
        self.register('24BCS003', 'B.Tech', self.btech, course, semester_no=5)
        Student.objects.filter(id='24BCS003').update(curr_semester_no=6)
        rows = self.client.get(URL, TERM).json()['rows']
        self.assertEqual({r['roll_no']: r['semester'] for r in rows},
                         {'24BCS001': 1, '26MCSA01': 1, '24BCS003': 5})

    def test_a_batch_year_narrows_the_term(self):
        self.assertEqual(self.rolls(batch=2026), {'26MCSA01'})

    def test_a_programme_type_narrows_the_term(self):
        self.assertEqual(self.rolls(programme_type='PG'), {'26MCSA01'})
        self.assertEqual(self.rolls(programme_type='ug'), {'24BCS001'})
        self.assertEqual(self.rolls(programme_type='PHD'), set())

    def test_a_programme_batch_narrows_the_term_without_a_year(self):
        self.assertEqual(self.rolls(batch_id=self.mtech.id), {'26MCSA01'})

    def test_filters_combine(self):
        self.assertEqual(self.rolls(batch=2024, programme_type='PG'), set())
        self.assertEqual(self.rolls(batch=2026, batch_id=self.mtech.id), {'26MCSA01'})

    def test_bad_filters_are_refused(self):
        for params in ({'session': '2026-27'}, {'semester_type': 'Odd Semester'},
                       {**TERM, 'batch': 'x'}, {**TERM, 'programme_type': 'MBA'},
                       {**TERM, 'batch_id': 'x'}, {**TERM, 'batch_id': 999999},
                       {**TERM, 'batch': 2024, 'batch_id': self.mtech.id}):
            self.assertEqual(self.client.get(URL, params).status_code, 400, params)

    def test_the_filters_name_each_programme_batch_in_full(self):
        response = self.client.get('/aims/api/database/filters/')
        self.assertEqual(response.status_code, 200, response.content)
        labels = {b['id']: b['full_label'] for b in response.json()['discipline_batches']}
        self.assertEqual(labels[self.mtech.id],
                         'M.Tech AI & ML - Computer Science and Engineering CSE 2026')
        self.assertEqual(labels[self.btech.id],
                         'B.Tech - Computer Science and Engineering CSE 2024')
