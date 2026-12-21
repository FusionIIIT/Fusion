from django.test import TestCase
from rest_framework.test import APIClient

from applications.academic_information.status_test_utils import make_staff, token_for
from applications.examination.models import Student_grades
from applications.examination.test_attendance_sheet import make_course, make_faculty
from applications.programme_curriculum.models import CourseInstructor

YEAR = '2026-27'
ODD = 'Odd Semester'


class GradeSummaryCase(TestCase):
    """One course taught in three sections, plus an offering in another term."""

    def setUp(self):
        self.course = make_course()
        rao = make_faculty('prof1', 'Asha', 'Rao')
        sen = make_faculty('prof2', 'Ravi', 'Sen')
        # One offering per section, two of them taught by the same faculty.
        self.sections = [
            CourseInstructor.objects.create(
                course_id=self.course, instructor_id=faculty,
                year=2026, semester_type=ODD, section_label=label)
            for label, faculty in (('A', rao), ('B', rao), ('C', sen))
        ]
        # Same calendar year, another term: must not count or be named.
        CourseInstructor.objects.create(
            course_id=self.course, instructor_id=make_faculty('prof3', 'Old', 'Term'),
            year=2026, semester_type='Even Semester', section_label='A')
        self.client = APIClient()
        self.client.credentials(
            HTTP_AUTHORIZATION='Token ' + token_for(make_staff('admin1', 'acadadmin')))

    def grade(self, roll_no, grade, offering):
        Student_grades.objects.create(
            course_id=self.course, roll_no=roll_no, grade=grade, year=2026,
            semester=5, batch=2023, academic_year=YEAR, semester_type=ODD,
            course_instructor=offering)

    def summary(self):
        response = self.client.post('/examination/api/grade_summary/', {
            'Role': 'acadadmin', 'academic_year': YEAR, 'semester_type': ODD,
        }, format='json')
        self.assertEqual(response.status_code, 200, response.content)
        return response.json()['grade_summary']


class GradeSummaryTests(GradeSummaryCase):
    """Grade Summary counts each grade once, however many offerings a course has."""

    def test_each_grade_counts_once_across_sections(self):
        a, b, c = self.sections
        self.grade('23BCS001', 'A', a)
        self.grade('23BCS002', 'A', a)
        self.grade('23BCS003', 'B', b)
        self.grade('23BCS004', 'O', c)
        self.grade('23BCS005', 'F', c)
        [row] = self.summary()
        self.assertEqual(row['total_students'], 5)
        self.assertEqual(row['grade_a'], 2)
        self.assertEqual(row['grade_b'], 1)
        self.assertEqual(row['grade_o'], 1)
        self.assertEqual(row['grade_f'], 1)
        self.assertEqual(row['course_instructor'], 'Asha Rao, Ravi Sen')

    def test_names_only_the_offerings_that_graded(self):
        self.grade('23BCS001', 'A', self.sections[2])
        [row] = self.summary()
        self.assertEqual(row['total_students'], 1)
        self.assertEqual(row['course_instructor'], 'Ravi Sen')

    def test_older_grades_fall_back_to_the_terms_offerings(self):
        self.grade('23BCS001', 'A', None)
        self.grade('23BCS002', 'B', None)
        [row] = self.summary()
        self.assertEqual(row['total_students'], 2)
        self.assertEqual(row['course_instructor'], 'Asha Rao, Ravi Sen')

    def test_course_without_an_offering_has_a_blank_instructor(self):
        CourseInstructor.objects.all().delete()
        self.grade('23BCS001', 'A', None)
        [row] = self.summary()
        self.assertEqual(row['total_students'], 1)
        self.assertEqual(row['course_instructor'], '')


class GradeSummarySectionTests(GradeSummaryCase):
    """A course graded under several offerings lists each section's split."""

    def test_sections_split_the_course_and_add_up(self):
        a, b, c = self.sections
        self.grade('23BCS001', 'A', a)
        self.grade('23BCS002', 'A', a)
        self.grade('23BCS003', 'B', b)
        self.grade('23BCS004', 'F', c)
        [row] = self.summary()
        split = [(s['section_label'], s['instructor'], s['total_students']) for s in row['sections']]
        self.assertEqual(split, [('A', 'Asha Rao', 2), ('B', 'Asha Rao', 1), ('C', 'Ravi Sen', 1)])
        self.assertEqual(row['sections'][0]['grade_a'], 2)
        self.assertEqual(row['sections'][2]['grade_f'], 1)
        self.assertEqual(sum(s['total_students'] for s in row['sections']), row['total_students'])

    def test_one_offering_has_no_section_split(self):
        self.grade('23BCS001', 'A', self.sections[0])
        self.grade('23BCS002', 'B', self.sections[0])
        [row] = self.summary()
        self.assertEqual(row['sections'], [])

    def test_older_grades_without_an_offering_have_no_split(self):
        self.grade('23BCS001', 'A', None)
        self.grade('23BCS002', 'B', None)
        [row] = self.summary()
        self.assertEqual(row['sections'], [])

    def test_grades_without_an_offering_form_their_own_group(self):
        self.grade('23BCS001', 'A', self.sections[0])
        self.grade('23BCS002', 'B', None)
        [row] = self.summary()
        split = [(s['section_label'], s['instructor'], s['total_students']) for s in row['sections']]
        self.assertEqual(split, [('A', 'Asha Rao', 1), (None, '', 1)])
