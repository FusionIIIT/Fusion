"""The PG/Ph.D. enrolment lists show the same rows the dashboard counts.

The dashboard card for each queue counts pending rows within the acting
admin's programme scope; the list the card opens must apply the same scope,
or an Acad PG admin sees Ph.D. rows the card never counted.
"""
from django.contrib.auth.models import User
from django.test import TestCase
from rest_framework.test import APIClient

from applications.academic_information.models import Student
from applications.academic_information.status_test_utils import make_staff, token_for
from applications.academic_procedures.models import (
    ProgressSeminarRegistration,
    TeachingCreditRegistration,
    ThesisRegistration,
)
from applications.globals.models import ExtraInfo
from applications.programme_curriculum.models import (
    Batch,
    Curriculum,
    Discipline,
    Programme,
    SeminarSlot,
    Semester,
    TeachingCreditSlot,
    ThesisSlot,
)

LISTS = {
    'thesisEnrolments': '/academic-procedures/api/acadadmin/thesis-enrollments/',
    'progressSeminars': '/academic-procedures/api/acadadmin/progress-seminar-enrollments/',
    'teachingCredits': '/academic-procedures/api/acadadmin/teaching-credit-enrollments/',
}


class PendingListScopeTests(TestCase):
    def setUp(self):
        discipline = Discipline.objects.create(name='Computer Science', acronym='CSE')
        self.pg = self.enrol(discipline, 'PG', 'M.Tech', '25PCS001')
        self.phd = self.enrol(discipline, 'PHD', 'PhD', '24PCSO01')

    def enrol(self, discipline, category, programme_name, roll):
        programme = Programme.objects.create(category=category, name=programme_name,
                                             programme_begin_year=2024)
        curriculum = Curriculum.objects.create(programme=programme, name=roll,
                                               no_of_semester=10)
        semester = Semester.objects.create(curriculum=curriculum, semester_no=3)
        batch = Batch.objects.create(name=programme_name, discipline=discipline, year=2024,
                                     curriculum=curriculum)
        user = User.objects.create_user(username=roll)
        extra = ExtraInfo.objects.create(id=roll, user=user, user_type='student',
                                         user_status='PRESENT')
        student = Student.objects.create(id=extra, programme=programme_name, batch=2024,
                                         batch_id=batch, category='GEN', curr_semester_no=3)
        ThesisRegistration.objects.create(
            student=student, semester=semester, status='pending',
            thesis_slot=ThesisSlot.objects.create(semester=semester, name='TH'))
        ProgressSeminarRegistration.objects.create(
            student=student, semester=semester, status='pending',
            progress_seminar_slot=SeminarSlot.objects.create(semester=semester, name='PS'))
        TeachingCreditRegistration.objects.create(
            student=student, semester=semester, status='pending',
            teaching_credit_slot=TeachingCreditSlot.objects.create(semester=semester, name='TC'))
        return roll

    def get(self, user, url, **params):
        client = APIClient()
        client.credentials(HTTP_AUTHORIZATION='Token ' + token_for(user))
        response = client.get(url, params)
        self.assertEqual(response.status_code, 200, response.content)
        return response.json()

    def rolls(self, body):
        return sorted(row['student']['id'] for row in body['registrations'])

    def test_scoped_admin_sees_only_their_programme(self):
        admin = make_staff('acadpg', 'Acad PG')
        for key, url in LISTS.items():
            self.assertEqual(self.rolls(self.get(admin, url, status='pending')), [self.pg], key)

    def test_list_matches_dashboard_count(self):
        admin = make_staff('acadpg', 'Acad PG')
        counts = self.get(admin, '/academic-procedures/api/acad/pending-counts/')['counts']
        for key, url in LISTS.items():
            self.assertEqual(len(self.rolls(self.get(admin, url, status='pending'))), counts[key], key)

    def test_unscoped_admin_sees_everyone(self):
        admin = make_staff('admin1', 'acadadmin')
        for key, url in LISTS.items():
            self.assertEqual(self.rolls(self.get(admin, url, status='pending')),
                             sorted([self.pg, self.phd]), key)


class SwayamCountSplitTests(TestCase):
    """The dashboard shows Swayam replacement and extra-credit requests as two
    cards, one per tab of the Swayam page."""

    def test_counts_each_request_type(self):
        from applications.academic_information.status_test_utils import make_student
        from applications.academic_procedures.models import SwayamReplacementRequest
        from applications.programme_curriculum.models import Course, CourseSlot

        student = make_student('22BCS001')
        semester = Semester.objects.create(curriculum=student.batch_id.curriculum, semester_no=7)
        slot = CourseSlot.objects.create(semester=semester, name='SW', type='Professional Elective')
        course = Course.objects.create(code='SW101', name='Swayam', credit=3, syllabus='',
                                       ref_books='')

        def request(kind, status='Pending'):
            SwayamReplacementRequest.objects.create(
                student=student, semester=semester, academic_year='2026-27',
                semester_type='Odd Semester', request_type=kind, status=status,
                new_course=course, new_course_slot=slot)

        request('Swayam_Replace')
        request('Swayam_Replace')
        request('Swayam_Replace', status='Approved')
        request('Extra_Credits')

        client = APIClient()
        client.credentials(HTTP_AUTHORIZATION='Token ' + token_for(make_staff('admin1')))
        counts = client.get('/academic-procedures/api/acad/pending-counts/').json()['counts']

        self.assertEqual(counts['swayamReplace'], 2)
        self.assertEqual(counts['swayamExtra'], 1)
        self.assertEqual(counts['swayam'], 3)
