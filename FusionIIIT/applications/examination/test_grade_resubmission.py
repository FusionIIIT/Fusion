from django.test import TestCase
from rest_framework.test import APIClient

from applications.academic_information.status_test_utils import make_staff, token_for
from applications.examination.models import Student_grades
from applications.examination import test_backlog_grade_upload as backlog
from applications.examination.test_backlog_grade_upload import ODD, YEAR
from applications.programme_curriculum.models import CourseInstructor


class GradeResubmissionTests(TestCase):
    """Dean Academic / acadadmin reopen one section of a submitted course; only
    that section's instructor may upload again, and the new upload needs the
    Dean's verification again."""

    # Same course, two sections (A: profa, C: profc) and helpers as the backlog tests.
    register = backlog.BacklogGradeUploadTests.register
    upload = backlog.BacklogGradeUploadTests.upload

    def setUp(self):
        backlog.BacklogGradeUploadTests.setUp(self)
        self.register('26BEC001', 'C', 'Regular', self.offering_c)
        self.assertEqual(self.upload(self.prof_a.id.user, ['26BCS001']).status_code, 200)
        self.assertEqual(self.upload(self.prof_c.id.user, ['26BEC001']).status_code, 200)
        Student_grades.objects.update(verified=True)
        self.dean = make_staff('dean1', 'Dean Academic')

    def post(self, user, url, body):
        client = APIClient()
        client.credentials(HTTP_AUTHORIZATION='Token ' + token_for(user))
        return client.post(url, body, format='json')

    def allow(self, user, offering, **extra):
        body = {'course_id': self.course.id, 'academic_year': YEAR, 'semester_type': ODD,
                'course_instructor_id': offering.id if offering else None, **extra}
        return self.post(user, '/examination/api/allow_grade_resubmission/', body)

    def grade_status(self, user):
        response = self.post(user, '/examination/api/grade_status/', {
            'Role': 'Dean Academic', 'academic_year': YEAR, 'semester_type': ODD})
        self.assertEqual(response.status_code, 200, response.content)
        return {row['section_label']: row for row in response.json()['grade_status']}

    def test_dean_opens_one_section_and_only_its_instructor_can_upload_again(self):
        response = self.allow(self.dean, self.offering_a)

        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(response.json()['opened'], 1)
        self.assertTrue(Student_grades.objects.get(roll_no='26BCS001').reSubmit)
        self.assertFalse(Student_grades.objects.get(roll_no='26BEC001').reSubmit)

        self.assertEqual(self.upload(self.prof_a.id.user, ['26BCS001']).status_code, 200)
        blocked = self.upload(self.prof_c.id.user, ['26BEC001'])
        self.assertEqual(blocked.status_code, 400)
        self.assertIn('ALREADY BEEN SUBMITTED', blocked.json()['error'])

    def test_reupload_locks_again_and_needs_verification(self):
        self.allow(self.dean, self.offering_a)
        self.upload(self.prof_a.id.user, ['26BCS001'])

        grade = Student_grades.objects.get(roll_no='26BCS001')
        self.assertFalse(grade.reSubmit)
        self.assertFalse(grade.verified)
        # The other section keeps its verification.
        self.assertTrue(Student_grades.objects.get(roll_no='26BEC001').verified)
        self.assertEqual(self.upload(self.prof_a.id.user, ['26BCS001']).status_code, 400)

    def test_grade_status_shows_which_section_is_open(self):
        before = self.grade_status(self.dean)
        self.assertFalse(before['A']['resubmit_open'])

        self.allow(self.dean, self.offering_a)

        after = self.grade_status(self.dean)
        self.assertTrue(after['A']['resubmit_open'])
        self.assertFalse(after['C']['resubmit_open'])

    def test_acadadmin_may_allow_resubmission(self):
        response = self.allow(make_staff('admin0', 'acadadmin'), self.offering_c)

        self.assertEqual(response.status_code, 200, response.content)
        self.assertTrue(Student_grades.objects.filter(reSubmit=True).exists())

    def test_other_academic_roles_may_not_allow_resubmission(self):
        # These roles see the Grade Status page too, but only the Dean Academic
        # and acadadmin may reopen grades, even calling the API directly.
        for i, role in enumerate(['studentacadadmin', 'Acad UG', 'Acad PG', 'Acad Ph.D.'], start=1):
            response = self.allow(make_staff(f'admin{i}', role), self.offering_c)

            self.assertEqual(response.status_code, 403, role)
        self.assertFalse(Student_grades.objects.filter(reSubmit=True).exists())

    def test_role_header_does_not_grant_dean(self):
        admin = make_staff('admin9', 'Acad UG')
        client = APIClient()
        client.credentials(HTTP_AUTHORIZATION='Token ' + token_for(admin), HTTP_X_FUSION_ROLE='Dean Academic')
        body = {'course_id': self.course.id, 'academic_year': YEAR, 'semester_type': ODD,
                'course_instructor_id': self.offering_c.id, 'Role': 'Dean Academic'}

        response = client.post('/examination/api/allow_grade_resubmission/', body, format='json')

        self.assertEqual(response.status_code, 403)
        self.assertFalse(Student_grades.objects.filter(reSubmit=True).exists())

    def test_faculty_cannot_allow_resubmission(self):
        response = self.allow(self.prof_a.id.user, self.offering_a)

        self.assertEqual(response.status_code, 403)
        self.assertFalse(Student_grades.objects.get(roll_no='26BCS001').reSubmit)

    def test_section_is_required_when_the_course_has_offerings(self):
        response = self.allow(self.dean, None)

        self.assertEqual(response.status_code, 400)
        self.assertFalse(Student_grades.objects.filter(reSubmit=True).exists())

    def test_section_of_another_course_is_rejected(self):
        other = CourseInstructor.objects.create(
            course_id=self.make_other_course(), instructor_id=self.prof_a,
            year=2026, semester_type=ODD, section_label='A')

        response = self.allow(self.dean, other)

        self.assertEqual(response.status_code, 400)

    def make_other_course(self):
        from applications.programme_curriculum.models import Course
        return Course.objects.create(code='CS9999', name='Other', credit=3,
                                     syllabus='', ref_books='')

    def test_section_without_grades_is_rejected(self):
        Student_grades.objects.filter(course_instructor=self.offering_c).delete()

        response = self.allow(self.dean, self.offering_c)

        self.assertEqual(response.status_code, 400)
        self.assertIn('No submitted grades', response.json()['error'])

    def test_allowing_twice_reports_it_is_already_open(self):
        self.allow(self.dean, self.offering_a)
        response = self.allow(self.dean, self.offering_a)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()['opened'], 0)
        self.assertIn('already open', response.json()['message'])

    def test_grade_without_offering_follows_the_students_section(self):
        Student_grades.objects.update(course_instructor=None)

        self.allow(self.dean, self.offering_a)

        self.assertTrue(Student_grades.objects.get(roll_no='26BCS001').reSubmit)
        self.assertFalse(Student_grades.objects.get(roll_no='26BEC001').reSubmit)

    def test_single_offering_course_opens_grades_without_offering(self):
        self.offering_c.delete()
        Student_grades.objects.update(course_instructor=None)

        self.allow(self.dean, self.offering_a)

        self.assertTrue(Student_grades.objects.get(roll_no='26BCS001').reSubmit)
        self.assertTrue(Student_grades.objects.get(roll_no='26BEC001').reSubmit)

    def test_verifying_no_longer_reopens_the_course(self):
        grade = Student_grades.objects.get(roll_no='26BCS001')
        response = self.post(self.dean, '/examination/api/moderate_student_grades/', {
            'Role': 'Dean Academic', 'student_ids': ['26BCS001'], 'semester_ids': [grade.semester],
            'course_ids': [self.course.id], 'grades': ['A'], 'remarks': ['re-check'],
            'allow_resubmission': 'YES', 'academic_year': YEAR, 'semester_type': ODD})

        self.assertEqual(response.status_code, 200)
        grade.refresh_from_db()
        self.assertEqual(grade.grade, 'A')
        self.assertTrue(grade.verified)
        self.assertFalse(grade.reSubmit)

    def test_backlog_student_of_another_section_goes_with_the_section_that_graded_them(self):
        # 24BEC026 belongs to section C but registered for the backlog in A.
        self.register('24BEC026', 'C', 'Backlog', self.offering_a)
        Student_grades.objects.filter(roll_no='26BCS001').update(reSubmit=True)
        self.assertEqual(
            self.upload(self.prof_a.id.user, ['26BCS001', '24BEC026']).status_code, 200)

        # Reopening C (the student's home section) does not reopen their grade...
        self.allow(self.dean, self.offering_c)
        self.assertFalse(Student_grades.objects.get(roll_no='24BEC026').reSubmit)

        # ...reopening A does, and A's teacher can grade them again.
        self.allow(self.dean, self.offering_a)
        self.assertTrue(Student_grades.objects.get(roll_no='24BEC026').reSubmit)
        response = self.upload(self.prof_a.id.user, ['26BCS001', '24BEC026'])
        self.assertEqual(response.status_code, 200, response.content)

    def test_course_without_sections(self):
        # An elective: one offering with no section label.
        self.offering_c.delete()
        CourseInstructor.objects.filter(id=self.offering_a.id).update(section_label='')
        Student_grades.objects.update(course_instructor=self.offering_a)

        response = self.allow(self.dean, self.offering_a)

        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(response.json()['opened'], 2)

    def test_upload_reports_the_offering_it_graded(self):
        # The Submit Grades page downloads this section's grade sheet with it.
        self.allow(self.dean, self.offering_a)

        response = self.upload(self.prof_a.id.user, ['26BCS001'])

        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(response.json()['course_instructor_ids'], [self.offering_a.id])
