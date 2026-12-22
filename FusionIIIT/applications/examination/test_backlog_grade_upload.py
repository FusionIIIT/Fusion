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
from applications.globals.models import Designation, HoldsDesignation
from applications.programme_curriculum.models import (
    CourseInstructor, CourseSlot, Semester)

YEAR = '2026-27'
ODD = 'Odd Semester'


def make_professor(username):
    faculty = make_faculty(username, 'Prof', username)
    user = faculty.id.user
    HoldsDesignation.objects.create(
        user=user, working=user, held_at=timezone.now(),
        designation=Designation.objects.get_or_create(name='Assistant Professor')[0])
    return faculty


class BacklogGradeUploadTests(TestCase):
    """Backlog and improvement students are graded by the teacher of the
    section they were registered into, whatever their own section is."""

    def setUp(self):
        self.course = make_course()
        batch = make_batch(2026)
        semester = Semester.objects.create(curriculum=batch.curriculum, semester_no=1)
        self.slot = CourseSlot.objects.create(semester=semester, name='NS', type='Core')
        self.semester = semester
        self.prof_a = make_professor('profa')
        self.prof_c = make_professor('profc')
        self.offering_a = CourseInstructor.objects.create(
            course_id=self.course, instructor_id=self.prof_a,
            year=2026, semester_type=ODD, section_label='A')
        self.offering_c = CourseInstructor.objects.create(
            course_id=self.course, instructor_id=self.prof_c,
            year=2026, semester_type=ODD, section_label='C')
        self.register('26BCS001', 'A', 'Regular', self.offering_a)

    def register(self, roll, section, registration_type, offering):
        student = make_student(roll, semester=1)
        student.section = section
        student.save()
        course_registration.objects.create(
            student_id=student, semester_id=self.semester, course_id=self.course,
            course_slot_id=self.slot, registration_type=registration_type,
            semester_type=ODD, session=YEAR, course_instructor=offering)

    def upload(self, user, rolls, role='Assistant Professor', **extra):
        client = APIClient()
        client.credentials(HTTP_AUTHORIZATION='Token ' + token_for(user))
        body = 'roll_no,grade,remarks,semester\n' + ''.join(f'{r},B,,1\n' for r in rolls)
        csv_file = SimpleUploadedFile('grades.csv', body.encode(), content_type='text/csv')
        return client.post('/examination/api/upload_grades_prof/', {
            'Role': role, 'course_id': self.course.id, 'academic_year': YEAR,
            'semester_type': ODD, 'programme_type': 'UG', 'csv_file': csv_file,
            **extra,
        }, format='multipart')

    def test_teacher_grades_backlog_and_improvement_students_of_other_sections(self):
        self.register('24BEC026', 'C', 'Backlog', self.offering_a)
        self.register('24BCS206', 'B', 'Improvement', self.offering_a)

        response = self.upload(self.prof_a.id.user, ['26BCS001', '24BEC026', '24BCS206'])

        self.assertEqual(response.status_code, 200, response.content)
        for roll in ('24BEC026', '24BCS206'):
            grade = Student_grades.objects.get(roll_no=roll)
            # Bound to the offering they were registered into, not their home section.
            self.assertEqual(grade.course_instructor, self.offering_a)

    def test_unbound_backlog_student_is_bound_to_the_uploading_teacher(self):
        self.register('24BEC026', 'C', 'Backlog', None)

        response = self.upload(self.prof_a.id.user, ['24BEC026'])

        self.assertEqual(response.status_code, 200, response.content)
        grade = Student_grades.objects.get(roll_no='24BEC026')
        self.assertEqual(grade.course_instructor, self.offering_a)

    def test_teacher_cannot_grade_backlog_student_registered_in_another_section(self):
        self.register('24BEC026', 'C', 'Backlog', self.offering_a)
        self.register('26BEC001', 'C', 'Regular', self.offering_c)
        Student_grades.objects.create(
            roll_no='24BEC026', course_id=self.course, year=2026, batch=2026,
            academic_year=YEAR, semester_type=ODD, semester=1, grade='A',
            reSubmit=False, course_instructor=self.offering_a)

        response = self.upload(self.prof_c.id.user, ['26BEC001', '24BEC026'])

        self.assertEqual(response.status_code, 400)
        self.assertIn('24BEC026 is registered in a section you are not assigned to teach',
                      response.json()['error'])
        self.assertEqual(Student_grades.objects.get(roll_no='24BEC026').grade, 'A')

    def test_unbound_backlog_grade_submitted_by_another_teacher_is_not_overwritten(self):
        self.register('24BEC026', 'C', 'Backlog', None)
        Student_grades.objects.create(
            roll_no='24BEC026', course_id=self.course, year=2026, batch=2026,
            academic_year=YEAR, semester_type=ODD, semester=1, grade='A',
            reSubmit=False, course_instructor=self.offering_c)

        response = self.upload(self.prof_a.id.user, ['24BEC026'])

        self.assertEqual(response.status_code, 400)
        self.assertIn('Grade for 24BEC026 has already been submitted', response.json()['error'])
        self.assertEqual(Student_grades.objects.get(roll_no='24BEC026').grade, 'A')

    def test_acadadmin_section_upload_rejects_backlog_student_registered_elsewhere(self):
        self.register('24BEC026', 'C', 'Backlog', self.offering_c)

        response = self.upload(make_staff('admin1', 'acadadmin'),
                               ['26BCS001', '24BEC026'], role='acadadmin', section='A')

        self.assertEqual(response.status_code, 400)
        self.assertIn('24BEC026 is registered in section C, not A', response.json()['error'])

    def test_regular_student_of_another_section_is_still_rejected(self):
        self.register('26BEC001', 'C', 'Regular', self.offering_c)

        response = self.upload(self.prof_a.id.user, ['26BCS001', '26BEC001'])

        self.assertEqual(response.status_code, 400)
        self.assertIn('26BEC001 is not in a section you are assigned to teach',
                      response.json()['error'])
        self.assertFalse(Student_grades.objects.exists())

    def test_acadadmin_section_upload_accepts_backlog_student_of_another_section(self):
        self.register('24BEC026', 'C', 'Backlog', self.offering_a)

        response = self.upload(make_staff('admin1', 'acadadmin'),
                               ['26BCS001', '24BEC026'], role='acadadmin', section='A')

        self.assertEqual(response.status_code, 200, response.content)
        grade = Student_grades.objects.get(roll_no='24BEC026')
        self.assertEqual(grade.course_instructor, self.offering_a)
