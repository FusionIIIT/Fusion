"""The pre-registration report of a PG or PhD batch reads what those students
actually do: course requests, course registrations, thesis registration and
the thesis proposal (supervisor). They never pre-register."""
from io import BytesIO

import openpyxl
from django.test import TestCase
from rest_framework.test import APIClient

from applications.academic_information.status_test_utils import make_staff, make_student, token_for
from applications.academic_procedures.models import (
    PhDCourseRegistrationRequest,
    ThesisRegistration,
    ThesisProposal,
    course_registration,
)
from applications.globals.models import DepartmentInfo, ExtraInfo, Faculty
from applications.programme_curriculum.models import (
    Batch,
    Course,
    CourseSlot,
    Curriculum,
    Discipline,
    Programme,
    Semester,
    ThesisSlot,
)

URL = '/aims/api/generate_preregistration_report/'


class PgPreRegistrationReportTests(TestCase):
    def setUp(self):
        programme = Programme.objects.create(category='PG', name='M.Tech', programme_begin_year=2025)
        curriculum = Curriculum.objects.create(programme=programme, name='M.Tech AI', no_of_semester=4)
        discipline = Discipline.objects.create(name='Computer Science and Engineering', acronym='CSE')
        self.b2026 = Batch.objects.create(name='M.Tech AI & ML', year=2026, discipline=discipline,
                                          curriculum=curriculum)
        self.b2025 = Batch.objects.create(name='M.Tech AI & ML', year=2025, discipline=discipline,
                                          curriculum=curriculum)
        # Semester 2: two course slots, no thesis. Semester 4: thesis only.
        self.sem2 = Semester.objects.create(curriculum=curriculum, semester_no=2)
        self.sem4 = Semester.objects.create(curriculum=curriculum, semester_no=4)
        self.oe1 = CourseSlot.objects.create(semester=self.sem2, name='OE12', type='Open Elective')
        self.oe2 = CourseSlot.objects.create(semester=self.sem2, name='OE13', type='Open Elective')
        self.th4 = ThesisSlot.objects.create(semester=self.sem4, name='TH4')
        self.c1 = Course.objects.create(code='CS5001', name='Deep Learning', credit=3,
                                        syllabus='', ref_books='')
        self.c2 = Course.objects.create(code='CS5002', name='Vision', credit=3,
                                        syllabus='', ref_books='')

        self.registered = self.pg('26MCSA01', self.b2026, 2)
        course_registration.objects.create(
            student_id=self.registered, semester_id=self.sem2, course_id=self.c1,
            course_slot_id=self.oe1, session='2026-27', semester_type='Even Semester')
        self.request(self.registered, self.oe2, self.c2, 'Pending')
        self.pg('26MCSA02', self.b2026, 2)  # nothing at all
        self.approved_only = self.pg('26MCSA03', self.b2026, 2)
        self.request(self.approved_only, self.oe1, self.c1, 'Approved')
        rejected = self.pg('26MCSA04', self.b2026, 2)
        self.request(rejected, self.oe1, self.c1, 'Rejected')

        make_staff('tfac1', 'Assistant Professor')
        faculty = Faculty.objects.create(id=ExtraInfo.objects.get(pk='tfac1'))
        self.thesis_done = self.pg('25MCSA01', self.b2025, 4)
        ThesisRegistration.objects.create(student=self.thesis_done, thesis_slot=self.th4,
                                          semester=self.sem4, status='verified')
        self.proposal(self.thesis_done, faculty, 'dean_approved')
        pending_thesis = self.pg('25MCSA02', self.b2025, 4)
        ThesisRegistration.objects.create(student=pending_thesis, thesis_slot=self.th4,
                                          semester=self.sem4, status='pending')
        self.proposal(pending_thesis, faculty, 'hod_pending')
        self.pg('25MCSA03', self.b2025, 4)  # no thesis, no proposal

        office = make_staff()
        self.client = APIClient()
        self.client.credentials(HTTP_AUTHORIZATION='Token ' + token_for(office))

    def pg(self, roll, batch, semester):
        student = make_student(roll, batch=batch, semester=semester)
        type(student).objects.filter(pk=student.pk).update(programme='M.Tech')
        ExtraInfo.objects.filter(pk=roll).update(
            department=DepartmentInfo.objects.get_or_create(name='CSE')[0])
        student.refresh_from_db()
        return student

    def request(self, student, slot, course, status):
        PhDCourseRegistrationRequest.objects.create(
            student=student, semester=slot.semester, academic_year='2026-27',
            semester_type='Even Semester', course_slot=slot, course=course, status=status)

    def proposal(self, student, faculty, status):
        ThesisProposal.objects.create(student=student, supervisor=faculty, category='Regular',
                                   broad_area='AI', research_theme='Theme', status=status)

    def preview(self, batch, semester):
        response = self.client.post(URL, {'semester_no': semester, 'batch_branch': batch.id,
                                          'preview_only': True}, format='json')
        self.assertEqual(response.status_code, 200, response.content)
        return response.json()

    def by_roll(self, data):
        rows = {}
        for row in data['students']:
            rows.setdefault(row['roll_no'], []).append(row)
        return rows

    def test_the_report_says_it_is_a_pg_registration_report(self):
        data = self.preview(self.b2026, 2)
        self.assertTrue(data['pg_phd'])
        self.assertEqual(data['title'], 'Registration: M.Tech AI & ML CSE 2026 Semester: 2')
        self.assertEqual(data['max_choices'], 1)

    def test_course_registrations_and_requests_count_as_registered(self):
        rows = self.by_roll(self.preview(self.b2026, 2))
        mine = {r['course_slot']: r for r in rows['26MCSA01']}
        self.assertEqual({r['status'] for r in mine.values()}, {'Registered'})
        self.assertEqual(mine['OE12']['choices'], ['CS5001-Deep Learning'])
        self.assertEqual(mine['OE13']['choices'], ['CS5002-Vision (approval pending)'])

    def test_an_approved_request_without_a_registration_is_flagged(self):
        rows = self.by_roll(self.preview(self.b2026, 2))
        mine = {r['course_slot']: r for r in rows['26MCSA03']}
        self.assertEqual(mine['OE12']['status'], 'Registered')
        self.assertEqual(mine['OE12']['choices'],
                         ['CS5001-Deep Learning (approved, not in registrations)'])
        self.assertEqual(mine['OE13']['choices'], ['Not chosen'])

    def test_nothing_or_only_rejected_requests_is_not_registered(self):
        rows = self.by_roll(self.preview(self.b2026, 2))
        for roll in ('26MCSA02', '26MCSA04'):
            self.assertEqual([r['status'] for r in rows[roll]], ['Not Registered'], roll)

    def test_a_semester_without_a_thesis_slot_shows_no_thesis_or_supervisor(self):
        rows = self.by_roll(self.preview(self.b2026, 2))
        self.assertEqual({(r['thesis'], r['supervisor']) for rs in rows.values() for r in rs},
                         {('-', '-')})

    def test_a_thesis_only_semester_counts_the_thesis_registration(self):
        rows = self.by_roll(self.preview(self.b2025, 4))
        done, pending, none = rows['25MCSA01'], rows['25MCSA02'], rows['25MCSA03']
        self.assertEqual([(r['status'], r['thesis'], r['supervisor']) for r in done],
                         [('Registered', 'Registered', 'Approved by Dean')])
        self.assertEqual([(r['status'], r['thesis'], r['supervisor']) for r in pending],
                         [('Registered', 'Registered, pending verification',
                           'Submitted, pending with HOD')])
        self.assertEqual([(r['status'], r['thesis'], r['supervisor']) for r in none],
                         [('Not Registered', 'Not registered', 'Not registered')])

    def test_the_not_registered_filter_keeps_only_those(self):
        response = self.client.post(URL, {'semester_no': 2, 'batch_branch': self.b2026.id,
                                          'preview_only': True,
                                          'status_filter': 'Not Registered'}, format='json')
        self.assertEqual(sorted({r['roll_no'] for r in response.json()['students']}),
                         ['26MCSA02', '26MCSA04'])

    def test_the_excel_file_has_course_thesis_and_supervisor_columns(self):
        response = self.client.post(URL, {'semester_no': 4, 'batch_branch': self.b2025.id},
                                    format='json')
        self.assertEqual(response.status_code, 200)
        sheet = openpyxl.load_workbook(BytesIO(response.content)).active
        self.assertEqual(sheet['A2'].value, 'Registration : M.Tech AI & ML CSE 2025 Semester : 4')
        header = [c.value for c in sheet[3]]
        self.assertEqual(header[:10], ['Sl. No', 'Roll No', 'Name', 'Discipline', 'Status',
                                       'TimeStamp', 'Course Slot ID', 'Course', 'Thesis',
                                       'Supervisor'])
        values = {str(c.value) for row in sheet.iter_rows(min_row=4) for c in row}
        self.assertTrue({'25MCSA03', 'Not registered', 'Approved by Dean'} <= values)

    def test_an_admission_withdrawal_is_left_out(self):
        from applications.programme_curriculum.models_student_management import StudentBatchUpload
        StudentBatchUpload.objects.create(
            name='Withdrew', father_name='F', mother_name='M', gender='Male', category='GEN',
            address='Somewhere', branch='Computer Science and Engineering',
            programme_type='pg', roll_number='26MCSA02', reported_status='WITHDRAWAL')
        self.assertNotIn('26MCSA02', self.by_roll(self.preview(self.b2026, 2)))

    def test_a_semester_with_nothing_to_register_says_so(self):
        Semester.objects.create(curriculum=self.b2026.curriculum, semester_no=3)
        response = self.client.post(URL, {'semester_no': 3, 'batch_branch': self.b2026.id,
                                          'preview_only': True}, format='json')
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json()['detail'],
                         'Semester 3 of M.Tech AI & ML CSE 2026 has no course or thesis '
                         'slots, so there is nothing to register.')
