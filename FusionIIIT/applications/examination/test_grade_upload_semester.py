import csv
import io

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from rest_framework.test import APIClient

from applications.academic_information.status_test_utils import (
    make_batch, make_student, token_for)
from applications.academic_procedures.models import course_registration
from applications.examination.models import Student_grades
from applications.examination.test_attendance_sheet import make_course
from applications.examination.test_backlog_grade_upload import make_professor
from applications.programme_curriculum.models import (
    CourseInstructor, CourseSlot, Semester)

YEAR = '2026-27'
ODD = 'Odd Semester'
EVEN = 'Even Semester'


class GradeUploadSemesterTests(TestCase):
    """A grade is saved under the semester in the uploaded file, never under
    the student's current semester: a student promoted before the grades are
    in must keep the grade in the semester the course was taken."""

    def setUp(self):
        self.course = make_course()
        batch = make_batch(2023)
        sem7 = Semester.objects.create(curriculum=batch.curriculum, semester_no=7)
        slot = CourseSlot.objects.create(semester=sem7, name='PE', type='Core')
        self.prof = make_professor('profa')
        offering = CourseInstructor.objects.create(
            course_id=self.course, instructor_id=self.prof,
            year=2026, semester_type=ODD, section_label='A')
        for roll in ('23BCS001', '23BCS002'):
            student = make_student(roll, batch=batch, semester=7)
            student.section = 'A'
            student.save()
            course_registration.objects.create(
                student_id=student, semester_id=sem7, course_id=self.course,
                course_slot_id=slot, registration_type='Regular',
                semester_type=ODD, session=YEAR, course_instructor=offering)
            # Promoted before the grades were uploaded.
            student.curr_semester_no = 8
            student.save()

    def upload(self, body):
        client = APIClient()
        client.credentials(HTTP_AUTHORIZATION='Token ' + token_for(self.prof.id.user))
        csv_file = SimpleUploadedFile('grades.csv', body.encode(), content_type='text/csv')
        return client.post('/examination/api/upload_grades_prof/', {
            'Role': 'Assistant Professor', 'course_id': self.course.id,
            'academic_year': YEAR, 'semester_type': ODD, 'programme_type': 'UG',
            'csv_file': csv_file,
        }, format='multipart')

    def test_promoted_student_keeps_the_semester_from_the_file(self):
        response = self.upload('roll_no,grade,remarks,semester\n'
                               '23BCS001,B,,7\n23BCS002,A,,7\n')

        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(
            sorted(Student_grades.objects.values_list('roll_no', 'semester')),
            [('23BCS001', 7), ('23BCS002', 7)])

    def test_empty_semester_cell_is_rejected_not_filled_with_current_semester(self):
        response = self.upload('roll_no,grade,remarks,semester\n'
                               '23BCS001,B,,7\n23BCS002,A,,\n')

        self.assertEqual(response.status_code, 400)
        self.assertIn('Row 2: Semester is missing for 23BCS002', response.json()['error'])
        # The whole upload is rolled back.
        self.assertFalse(Student_grades.objects.exists())

    def test_file_without_semester_column_is_rejected(self):
        response = self.upload('roll_no,grade,remarks\n23BCS001,B,\n')

        self.assertEqual(response.status_code, 400)
        self.assertIn('semester', response.json()['error'])
        self.assertFalse(Student_grades.objects.exists())

    def test_semester_that_does_not_match_the_registration_is_rejected(self):
        response = self.upload('roll_no,grade,remarks,semester\n'
                               '23BCS001,B,,7\n23BCS002,A,,8\n')

        self.assertEqual(response.status_code, 400)
        self.assertIn('Row 2: Semester 8 for 23BCS002 does not match the registered semester 7',
                      response.json()['error'])
        self.assertFalse(Student_grades.objects.exists())

    def test_non_numeric_semester_is_rejected(self):
        response = self.upload('roll_no,grade,remarks,semester\n23BCS001,B,,VII\n')

        self.assertEqual(response.status_code, 400)
        self.assertIn('Row 1: Semester VII for 23BCS001 is not a number', response.json()['error'])
        self.assertFalse(Student_grades.objects.exists())


class NoSlotRegistrationSemesterTests(TestCase):
    """A registration without a course slot (SWAYAM courses) takes its semester
    from the registration itself, in the template and on upload."""

    def setUp(self):
        self.course = make_course()
        batch = make_batch(2022)
        sem5 = Semester.objects.create(curriculum=batch.curriculum, semester_no=5)
        self.prof = make_professor('profa')
        offering = CourseInstructor.objects.create(
            course_id=self.course, instructor_id=self.prof,
            year=2024, semester_type=ODD, section_label=None)
        student = make_student('22BCS001', batch=batch, semester=8)
        course_registration.objects.create(
            student_id=student, semester_id=sem5, course_id=self.course,
            course_slot_id=None, registration_type='Regular',
            semester_type=ODD, session='2024-25', course_instructor=offering)
        self.client = APIClient()
        self.client.credentials(HTTP_AUTHORIZATION='Token ' + token_for(self.prof.id.user))

    def test_template_and_upload_use_the_registration_semester(self):
        template = self.client.post('/examination/api/download_template/', {
            'Role': 'Assistant Professor', 'course': self.course.id, 'year': '2024-25',
            'semester_type': ODD, 'programme_type': 'UG'}, format='json')
        self.assertEqual(template.status_code, 200, template.content)
        rows = list(csv.DictReader(io.StringIO(template.content.decode())))
        self.assertEqual([(r['roll_no'], r['semester']) for r in rows], [('22BCS001', '5')])

        csv_file = SimpleUploadedFile(
            'grades.csv', b'roll_no,grade,remarks,semester\n22BCS001,S,,5\n',
            content_type='text/csv')
        response = self.client.post('/examination/api/upload_grades_prof/', {
            'Role': 'Assistant Professor', 'course_id': self.course.id,
            'academic_year': '2024-25', 'semester_type': ODD, 'programme_type': 'UG',
            'csv_file': csv_file}, format='multipart')

        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(Student_grades.objects.get(roll_no='22BCS001').semester, 5)


class SlotSemesterDiffersFromRegistrationTests(TestCase):
    """A backlog registration can sit in a slot of another semester (a BL slot
    of semester 4 while the student retakes the course in semester 6). Every
    such grade on record carries the registration's semester, so the template
    and the upload use the registration's semester, not the slot's."""

    def setUp(self):
        self.course = make_course()
        batch = make_batch(2022)
        sem4 = Semester.objects.create(curriculum=batch.curriculum, semester_no=4)
        sem6 = Semester.objects.create(curriculum=batch.curriculum, semester_no=6)
        bl_slot = CourseSlot.objects.create(semester=sem4, name='BL7', type='Backlog')
        self.prof = make_professor('profa')
        offering = CourseInstructor.objects.create(
            course_id=self.course, instructor_id=self.prof,
            year=2025, semester_type=EVEN, section_label=None)
        student = make_student('22BSM068', batch=batch, semester=8)
        course_registration.objects.create(
            student_id=student, semester_id=sem6, course_id=self.course,
            course_slot_id=bl_slot, registration_type='Backlog',
            semester_type=EVEN, session='2024-25', course_instructor=offering)
        self.client = APIClient()
        self.client.credentials(HTTP_AUTHORIZATION='Token ' + token_for(self.prof.id.user))

    def upload(self, semester):
        csv_file = SimpleUploadedFile(
            'grades.csv', f'roll_no,grade,remarks,semester\n22BSM068,B,,{semester}\n'.encode(),
            content_type='text/csv')
        return self.client.post('/examination/api/upload_grades_prof/', {
            'Role': 'Assistant Professor', 'course_id': self.course.id,
            'academic_year': '2024-25', 'semester_type': EVEN, 'programme_type': 'UG',
            'csv_file': csv_file}, format='multipart')

    def test_template_writes_the_registration_semester(self):
        template = self.client.post('/examination/api/download_template/', {
            'Role': 'Assistant Professor', 'course': self.course.id, 'year': '2024-25',
            'semester_type': EVEN, 'programme_type': 'UG'}, format='json')
        self.assertEqual(template.status_code, 200, template.content)
        rows = list(csv.DictReader(io.StringIO(template.content.decode())))
        self.assertEqual([r['semester'] for r in rows], ['6'])

    def test_upload_saves_the_registration_semester(self):
        response = self.upload(6)

        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(Student_grades.objects.get(roll_no='22BSM068').semester, 6)

    def test_upload_rejects_the_slot_semester(self):
        response = self.upload(4)

        self.assertEqual(response.status_code, 400)
        self.assertIn('does not match the registered semester 6', response.json()['error'])
        self.assertFalse(Student_grades.objects.exists())
