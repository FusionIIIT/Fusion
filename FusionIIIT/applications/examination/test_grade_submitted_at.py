import datetime

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from applications.academic_information.status_test_utils import (
    make_batch, make_staff, make_student, token_for)
from applications.academic_procedures.models import course_registration
from applications.examination.models import Student_grades
from applications.examination.test_attendance_sheet import (
    make_course, make_faculty)
from applications.programme_curriculum.models import (
    CourseInstructor, CourseSlot, Semester)

YEAR = '2026-27'
ODD = 'Odd Semester'


class GradeSubmittedAtTests(TestCase):
    """The Grade Status page shows when each offering's grades were submitted."""

    def setUp(self):
        self.course = make_course()
        batch = make_batch(2023)
        semester = Semester.objects.create(curriculum=batch.curriculum, semester_no=5)
        slot = CourseSlot.objects.create(semester=semester, name='EL', type='Core')
        self.offering = CourseInstructor.objects.create(
            course_id=self.course, instructor_id=make_faculty('prof1', 'Asha', 'Rao'),
            year=2026, semester_type=ODD, section_label=None)
        self.student = make_student('23BCS001', batch=batch, semester=5)
        course_registration.objects.create(
            student_id=self.student, semester_id=semester, course_id=self.course,
            course_slot_id=slot, registration_type='Regular', semester_type=ODD,
            session=YEAR, course_instructor=self.offering)
        self.client = APIClient()
        self.client.credentials(
            HTTP_AUTHORIZATION='Token ' + token_for(make_staff('admin1', 'acadadmin')))

    def upload(self):
        csv_file = SimpleUploadedFile(
            'grades.csv', b'roll_no,grade,remarks,semester\n23BCS001,A,,5\n', content_type='text/csv')
        return self.client.post('/examination/api/upload_grades_prof/', {
            'Role': 'acadadmin', 'course_id': self.course.id, 'academic_year': YEAR,
            'semester_type': ODD, 'programme_type': 'UG', 'csv_file': csv_file,
        }, format='multipart')

    def status_rows(self):
        response = self.client.post('/examination/api/grade_status/', {
            'Role': 'acadadmin', 'academic_year': YEAR, 'semester_type': ODD,
        }, format='json')
        self.assertEqual(response.status_code, 200, response.content)
        return response.json()['grade_status']

    def test_upload_records_the_submission_time(self):
        before = timezone.now()
        response = self.upload()
        self.assertEqual(response.status_code, 200, response.content)
        grade = Student_grades.objects.get(roll_no='23BCS001')
        self.assertIsNotNone(grade.submitted_at)
        self.assertGreaterEqual(grade.submitted_at, before)
        self.assertLessEqual(grade.submitted_at, timezone.now())

    def test_grade_status_returns_the_submission_time(self):
        self.upload()
        # USE_TZ is False: times are plain IST, sent without an offset.
        Student_grades.objects.update(submitted_at=datetime.datetime(2026, 12, 9, 14, 33))
        [row] = self.status_rows()
        self.assertEqual(row['submitted'], 'Submitted')
        self.assertEqual(row['submitted_at'], '2026-12-09T14:33:00')

    def test_older_grades_have_no_submission_time(self):
        self.upload()
        Student_grades.objects.update(submitted_at=None)
        [row] = self.status_rows()
        self.assertEqual(row['submitted'], 'Submitted')
        self.assertIsNone(row['submitted_at'])

    def test_not_submitted_has_no_submission_time(self):
        [row] = self.status_rows()
        self.assertEqual(row['submitted'], 'Not Submitted')
        self.assertIsNone(row['submitted_at'])
