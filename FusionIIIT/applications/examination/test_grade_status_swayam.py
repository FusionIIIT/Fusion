from django.test import TestCase
from rest_framework.test import APIClient

from applications.academic_information.status_test_utils import (
    make_batch, make_staff, make_student, token_for)
from applications.academic_procedures.models import course_registration
from applications.examination.models import Student_grades
from applications.examination.test_attendance_sheet import make_course, make_faculty
from applications.programme_curriculum.models import (
    Course, CourseInstructor, CourseSlot, Semester)

YEAR = '2026-27'
ODD = 'Odd Semester'


class GradeStatusSwayamAndNoFacultyTests(TestCase):
    """Grade Status marks SWAYAM courses, and its View works for courses no
    faculty is assigned to, whose grades the academic office uploads."""

    def setUp(self):
        batch = make_batch(2023)
        semester = Semester.objects.create(curriculum=batch.curriculum, semester_no=7)
        core = CourseSlot.objects.create(semester=semester, name='DC', type='Core')
        swayam_slot = CourseSlot.objects.create(semester=semester, name='SW', type='Swayam')
        self.regular = make_course()
        self.swayam = Course.objects.create(
            code='SWC131', name='Cloud Computing', credit=3, syllabus='', ref_books='')
        self.unassigned = Course.objects.create(
            code='PR4001', name='Project', credit=4, syllabus='', ref_books='')
        offering = CourseInstructor.objects.create(
            course_id=self.regular, instructor_id=make_faculty('prof1', 'Asha', 'Rao'),
            year=2026, semester_type=ODD, section_label=None)
        student = make_student('23BCS001', batch=batch, semester=7)
        for course, slot, off in ((self.regular, core, offering),
                                  (self.swayam, swayam_slot, None),
                                  (self.unassigned, core, None)):
            course_registration.objects.create(
                student_id=student, semester_id=semester, course_id=course,
                course_slot_id=slot, registration_type='Regular', semester_type=ODD,
                session=YEAR, course_instructor=off)
        # Uploaded by the academic office: no offering on the grade.
        Student_grades.objects.create(
            roll_no='23BCS001', course_id=self.swayam, year=2026, batch=2023,
            academic_year=YEAR, semester_type=ODD, semester=7, grade='A')
        self.client = APIClient()
        self.client.credentials(
            HTTP_AUTHORIZATION='Token ' + token_for(make_staff('admin1', 'acadadmin')))

    def test_rows_say_which_courses_are_swayam(self):
        response = self.client.post('/examination/api/grade_status/', {
            'Role': 'acadadmin', 'academic_year': YEAR, 'semester_type': ODD,
        }, format='json')

        self.assertEqual(response.status_code, 200, response.content)
        flags = {r['course_code']: r['is_swayam'] for r in response.json()['grade_status']}
        self.assertEqual(flags, {'CS8004': False, 'PR4001': False, 'SWC131': True})

    def view(self, course):
        return self.client.post('/examination/api/generate_pdf/', {
            'Role': 'acadadmin', 'course_id': course.id,
            'academic_year': YEAR, 'semester_type': ODD,
        }, format='json')

    def test_view_works_for_a_course_without_faculty(self):
        response = self.view(self.swayam)

        self.assertEqual(response.status_code, 200, response.content[:300])
        self.assertEqual(response['Content-Type'], 'application/pdf')
        self.assertTrue(response.content.startswith(b'%PDF'))

    def test_view_of_a_course_without_faculty_or_grades_says_so(self):
        response = self.view(self.unassigned)

        self.assertEqual(response.status_code, 404)
        self.assertEqual(response.json()['error'],
                         'No grades have been submitted for this course.')
