"""Who sees which thesis scholars, and the date of defence the office records."""
import datetime

from django.contrib.auth.models import User
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import connection, transaction
from django.test import SimpleTestCase, TestCase
from django.test.utils import CaptureQueriesContext
from rest_framework.authtoken.models import Token
from rest_framework.test import APIClient

from applications.academic_information.models import Student
from applications.academic_procedures.api.scholar_list import academic_year, scholar_status
from applications.academic_procedures.models import (
    ScholarDefence, ThesisSubmission, ThesisProposal)
from applications.globals.models import Designation, ExtraInfo, Faculty, HoldsDesignation
from applications.programme_curriculum.models import Batch, Curriculum, Discipline, Programme

URL = '/academic-procedures/api/scholars/'
TODAY = datetime.date.today()


class ScholarFixture(TestCase):
    """Two supervisors and three scholars; also used by the supervisor load tests."""

    def setUp(self):
        self.cse = Discipline.objects.create(name='Computer Science and Engineering', acronym='CSE')
        self.ece = Discipline.objects.create(
            name='Electronics and Communication Engineering', acronym='ECE')
        self.batches = {}
        self.sup = self.faculty('sup1', 'Asha', 'Rao')
        self.other = self.faculty('sup2', 'Vijay', 'Nair')
        self.phd = self.student('23PCSO01', 'PhD', self.cse, 2023, 7)
        self.phd_ece = self.student('24PECO01', 'PhD', self.ece, 2024, 5)
        self.mtech = self.student('25MCSA01', 'M.Tech', self.cse, 2025, 3)
        self.proposal(self.phd, self.sup, co_supervisor=self.other)
        self.proposal(self.mtech, self.other, status='supervisor_pending')
        self.dean = self.person('deanacad', 'Dean Academic')
        self.office = self.person('acad', 'acadadmin')

    # -- people -----------------------------------------------------------
    def person(self, username, *designations, first='', last='', user_type='faculty'):
        user = User.objects.create_user(username=username, first_name=first, last_name=last)
        ExtraInfo.objects.create(id=username, user=user, user_type=user_type, user_status='PRESENT')
        for name in designations:
            self.give(user, name)
        return user

    def give(self, user, name):
        held, _ = Designation.objects.get_or_create(name=name)
        HoldsDesignation.objects.create(user=user, working=user, designation=held)

    def act_as(self, user, role):
        ExtraInfo.objects.filter(user=user).update(last_selected_role=role)

    def faculty(self, username, first, last):
        user = self.person(username, 'Professor', first=first, last=last)
        return Faculty.objects.create(id=user.extrainfo)

    def student(self, roll, programme, discipline, year, semester):
        key = (programme, discipline.acronym, year)
        if key not in self.batches:
            prog, _ = Programme.objects.get_or_create(
                category='PHD' if programme == 'PhD' else 'PG' if programme[0] == 'M' else 'UG',
                name=programme, programme_begin_year=2020)
            curriculum = Curriculum.objects.create(
                programme=prog, name=' '.join(map(str, key)), no_of_semester=12)
            self.batches[key] = Batch.objects.create(
                name=programme, discipline=discipline, year=year, curriculum=curriculum)
        user = self.person(roll, 'student', first='Scholar', last=roll, user_type='student')
        return Student.objects.create(
            id=user.extrainfo, programme=programme, batch=year, batch_id=self.batches[key],
            category='GEN', curr_semester_no=semester)

    def proposal(self, student, supervisor, co_supervisor=None, status='dean_approved'):
        return ThesisProposal.objects.create(
            student=student, supervisor=supervisor, co_supervisor=co_supervisor,
            category='Regular', broad_area='Area', research_theme='Theme', status=status)

    # -- requests ---------------------------------------------------------
    def client_for(self, user):
        client = APIClient()
        token, _ = Token.objects.get_or_create(user=user)
        client.credentials(HTTP_AUTHORIZATION=f'Token {token.key}')
        return client


class ScholarListTests(ScholarFixture):
    def listed(self, user):
        response = self.client_for(user).get(URL)
        self.assertEqual(response.status_code, 200, response.content)
        return {row['roll_no']: row for row in response.json()['scholars']}

    def save_date(self, user, roll, value):
        return self.client_for(user).post(
            f'/academic-procedures/api/acadadmin/scholars/{roll}/defence-date/',
            {'defence_date': value}, format='json')

    # -- who sees whom ----------------------------------------------------
    def test_the_dean_and_the_office_see_every_scholar(self):
        for user in (self.dean, self.office):
            self.assertEqual(set(self.listed(user)), {'23PCSO01', '24PECO01', '25MCSA01'})

    def test_an_hod_sees_only_their_discipline(self):
        hod = self.person('hodcse', 'HOD (CSE)')
        self.assertEqual(set(self.listed(hod)), {'23PCSO01', '25MCSA01'})

    def test_an_hod_role_naming_the_discipline_in_full_works_too(self):
        hod = self.person('hodece', 'HOD (Electronics and Communication Engineering)')
        self.assertEqual(set(self.listed(hod)), {'24PECO01'})

    def test_someone_with_two_hod_posts_sees_the_one_they_are_acting_in(self):
        hod = self.person('twohods', 'HOD (CSE)', 'HOD (ECE)')
        self.act_as(hod, 'HOD (ECE)')
        self.assertEqual(set(self.listed(hod)), {'24PECO01'})

    def test_faculty_see_the_scholars_they_supervise_or_co_supervise(self):
        mine = self.listed(self.sup.id.user)
        self.assertEqual({r: row['my_role'] for r, row in mine.items()}, {'23PCSO01': 'Supervisor'})
        theirs = self.listed(self.other.id.user)
        self.assertEqual({r: row['my_role'] for r, row in theirs.items()},
                         {'23PCSO01': 'Co-supervisor', '25MCSA01': 'Supervisor'})

    def test_an_hod_acting_as_professor_sees_their_own_scholars(self):
        self.give(self.sup.id.user, 'HOD (ECE)')
        self.act_as(self.sup.id.user, 'Professor')
        self.assertEqual(set(self.listed(self.sup.id.user)), {'23PCSO01'})

    def test_a_scholar_whose_new_proposal_has_another_supervisor_leaves_the_old_list(self):
        self.proposal(self.phd, self.other)
        self.assertEqual(self.listed(self.sup.id.user), {})
        self.assertEqual(self.listed(self.dean)['23PCSO01']['supervisor'], 'Vijay Nair')

    def test_students_and_staff_are_refused(self):
        staff = self.person('clerk', 'staff', user_type='staff')
        for user in (self.phd.id.user, staff):
            self.assertEqual(self.client_for(user).get(URL).status_code, 403)
        self.assertEqual(APIClient().get(URL).status_code, 401)

    # -- who counts as a scholar ------------------------------------------
    def test_ug_and_first_year_pg_students_are_not_scholars(self):
        self.student('26BCS001', 'B.Tech', self.cse, 2026, 7)
        self.student('26MCSA01', 'M.Tech', self.cse, 2026, 1)
        early = self.student('26MCSA02', 'M.Tech', self.cse, 2026, 2)
        self.proposal(early, self.sup)
        self.assertEqual(set(self.listed(self.dean)),
                         {'23PCSO01', '24PECO01', '25MCSA01', '26MCSA02'})

    def test_a_scholar_without_a_supervisor_is_still_listed(self):
        row = self.listed(self.dean)['24PECO01']
        self.assertIsNone(row['supervisor'])
        self.assertIsNone(row['proposal_status'])
        self.assertEqual(row['status'], 'Ongoing')

    def test_a_row_carries_what_the_page_shows(self):
        row = self.listed(self.dean)['23PCSO01']
        self.assertEqual(
            {k: row[k] for k in ('name', 'programme', 'discipline', 'admission_year', 'supervisor',
                                 'co_supervisor', 'proposal_status', 'defence_date', 'locked')},
            {'name': 'Scholar 23PCSO01', 'programme': 'PhD', 'discipline': 'CSE',
             'admission_year': 2023, 'supervisor': 'Asha Rao', 'co_supervisor': 'Vijay Nair',
             'proposal_status': 'Approved', 'defence_date': None, 'locked': False})

    def test_a_submitted_thesis_shows_and_so_does_its_approval_for_defence(self):
        submission = ThesisSubmission.objects.create(
            thesis=ThesisProposal.objects.get(student=self.phd),
            synopsis=SimpleUploadedFile('s.pdf', b'x'), thesis_report=SimpleUploadedFile('t.pdf', b'x'))
        self.addCleanup(submission.synopsis.delete, save=False)
        self.addCleanup(submission.thesis_report.delete, save=False)
        self.assertEqual(self.listed(self.dean)['23PCSO01']['status'], 'Thesis submitted')
        ThesisSubmission.objects.update(status='approved_for_defense')
        self.assertEqual(self.listed(self.dean)['23PCSO01']['status'], 'Approved for defence')

    def test_the_number_of_queries_does_not_grow_with_the_list(self):
        client = self.client_for(self.dean)

        def queries():
            with CaptureQueriesContext(connection) as seen:
                self.assertEqual(client.get(URL).status_code, 200)
            return len(seen)

        before = queries()
        for n in range(2, 7):
            self.proposal(self.student(f'23PCSO0{n}', 'PhD', self.cse, 2023, 7), self.sup, self.other)
        self.assertEqual(queries(), before)

    # -- the date of defence ----------------------------------------------
    def test_the_office_records_changes_and_clears_the_date(self):
        response = self.save_date(self.office, '23PCSO01', '2026-05-20')
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(response.json()['defence_year'], '2025-26')
        self.assertEqual(response.json()['status'], 'Defended')
        self.assertEqual(ScholarDefence.objects.get().recorded_by, self.office)

        self.save_date(self.office, '23PCSO01', '2026-07-01')
        self.assertEqual(self.listed(self.dean)['23PCSO01']['defence_year'], '2026-27')

        response = self.save_date(self.office, '23PCSO01', '')
        self.assertEqual((response.json()['defence_date'], response.json()['status']),
                         (None, 'Ongoing'))
        self.assertFalse(ScholarDefence.objects.exists())

    def test_a_scholar_without_a_proposal_can_have_a_date(self):
        self.assertEqual(self.save_date(self.office, '24PECO01', '2026-05-20').status_code, 200)

    def test_a_coming_date_is_a_scheduled_defence(self):
        coming = (TODAY + datetime.timedelta(days=10)).isoformat()
        self.assertEqual(self.save_date(self.office, '23PCSO01', coming).json()['status'],
                         'Defence scheduled')

    def test_impossible_dates_are_refused(self):
        far = (TODAY + datetime.timedelta(days=400)).isoformat()
        for value in ('20-05-2026', '2026-02-30', '2022-05-20', far):
            self.assertEqual(self.save_date(self.office, '23PCSO01', value).status_code, 400, value)
        self.assertFalse(ScholarDefence.objects.exists())

    def test_only_the_office_records_dates(self):
        hod = self.person('hodcse', 'HOD (CSE)')
        for user in (self.dean, hod, self.sup.id.user, self.phd.id.user):
            self.assertEqual(self.save_date(user, '23PCSO01', '2026-05-20').status_code, 403)

    def test_a_student_who_is_not_a_scholar_has_no_defence(self):
        self.student('26BCS001', 'B.Tech', self.cse, 2026, 1)
        self.assertEqual(self.save_date(self.office, '26BCS001', '2026-05-20').status_code, 404)

    def test_a_stopped_scholar_is_shown_but_cannot_be_changed(self):
        self.save_date(self.office, '23PCSO01', '2026-05-20')
        ExtraInfo.objects.filter(id='23PCSO01').update(user_status='ALUMNI')
        row = self.listed(self.dean)['23PCSO01']
        self.assertEqual((row['status'], row['defence_date'], row['locked']),
                         ('Alumni', '2026-05-20', True))
        for value in ('2026-05-21', ''):
            # A refused delete rolls back the transaction it ran in.
            with transaction.atomic():
                self.assertEqual(self.save_date(self.office, '23PCSO01', value).status_code, 409)
        self.assertEqual(ScholarDefence.objects.get().defence_date, datetime.date(2026, 5, 20))


class ScholarRulesTests(SimpleTestCase):
    def test_the_academic_year_starts_in_july(self):
        self.assertEqual(academic_year(datetime.date(2026, 6, 30)), '2025-26')
        self.assertEqual(academic_year(datetime.date(2026, 7, 1)), '2026-27')
        self.assertEqual(academic_year(datetime.date(2099, 12, 1)), '2099-00')

    def test_a_defence_held_today_counts_as_defended(self):
        self.assertEqual(scholar_status('PRESENT', None, TODAY, TODAY), 'Defended')
