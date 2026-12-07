"""Profile update requests: students made to submit (or resubmit) their
profile through the first-login popup, with two chances."""
from datetime import date

from django.contrib.auth.models import User
from django.db import IntegrityError, transaction
from django.test import TestCase

from applications.academic_information.models import Student
from applications.globals.models import ExtraInfo
from applications.programme_curriculum.models import (
    Batch, Curriculum, Discipline, Programme,
)
from applications.programme_curriculum.models_student_management import (
    StudentProfileRequest,
)


def make_student(roll, programme='B.Tech', batch_year=2023, status='PRESENT',
                 sex='M', phone=None, address='', dob=date(2005, 1, 1)):
    """A student account as the batches before Upcoming Batches have it."""
    category = {'B.Tech': 'UG', 'B.Des': 'UG', 'M.Tech': 'PG',
                'M.Des': 'PG'}.get(programme, 'PHD')
    prog, _ = Programme.objects.get_or_create(
        category=category, name=f'Test {programme}',
        defaults={'programme_begin_year': 2020})
    discipline, _ = Discipline.objects.get_or_create(
        name='Computer Science and Engineering', defaults={'acronym': 'CSE'})
    curriculum, _ = Curriculum.objects.get_or_create(
        programme=prog, name=f'{programme} curriculum',
        defaults={'no_of_semester': 8})
    batch, _ = Batch.objects.get_or_create(
        name=programme, discipline=discipline, year=batch_year,
        defaults={'curriculum': curriculum})
    user = User.objects.create_user(
        username=roll, password='pw', first_name='Asha', last_name='Rao')
    extra = ExtraInfo.objects.create(
        id=roll, user=user, user_type='student', sex=sex, user_status=status,
        phone_no=phone, address=address, date_of_birth=dob)
    return Student.objects.create(
        id=extra, programme=programme, batch=batch_year, batch_id=batch,
        category='OBC', father_name='Ravi Rao', mother_name='Sita Rao',
        curr_semester_no=7)


class ProfileRequestModelTests(TestCase):
    def test_chances_left_counts_down(self):
        request = StudentProfileRequest.objects.create(
            student=make_student('23BCS901'))
        self.assertEqual(request.chances_left, 2)
        request.submissions = 1
        self.assertEqual(request.chances_left, 1)
        request.submissions = 2
        self.assertEqual(request.chances_left, 0)
        request.submissions = 3
        self.assertEqual(request.chances_left, 0)

    def test_one_request_per_student(self):
        student = make_student('23BCS902')
        StudentProfileRequest.objects.create(student=student)
        with self.assertRaises(IntegrityError), transaction.atomic():
            StudentProfileRequest.objects.create(student=student)
