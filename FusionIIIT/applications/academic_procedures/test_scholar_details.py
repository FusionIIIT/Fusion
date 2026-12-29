"""One scholar's thesis record and announced results, for their supervisors."""
import datetime
import json

from rest_framework.test import APIRequestFactory, force_authenticate

from applications.academic_procedures.models import (
    CommitteeMember, ComprehensiveExam, ComprehensiveExamAttempt, ScholarDefence,
    TeachingCreditAllocation, ThesisEvaluation, ThesisRegistration, ThesisProposal)
from applications.academic_procedures.test_scholar_list import ScholarFixture
from applications.examination.api.views import CheckResultView
from applications.examination.models import ResultAnnouncement, Student_grades
from applications.globals.models import ExtraInfo
from applications.programme_curriculum.models import Course, Semester, ThesisSlot


class ScholarDetailsTests(ScholarFixture):
    """The fixture: sup1 (Rao) guides PhD 23PCSO01 with sup2 (Nair) as
    co-supervisor; sup2 also has M.Tech 25MCSA01."""

    def setUp(self):
        super().setUp()
        self.semesters = {}
        self.grade(self.mtech, 1, 'Odd Semester', 'CS5001', 'A', announced=True)
        self.grade(self.mtech, 2, 'Even Semester', 'CS5002', 'B', announced=False)

    def semester(self, student, number):
        key = (student.pk, number)
        if key not in self.semesters:
            self.semesters[key], _ = Semester.objects.get_or_create(
                curriculum=student.batch_id.curriculum, semester_no=number)
        return self.semesters[key]

    def grade(self, student, number, term, code, grade, announced):
        course = Course.objects.create(
            code=code, name=f'Course {code}', credit=4, syllabus='', ref_books='')
        Student_grades.objects.create(
            course_id=course, semester=number, year=2025, roll_no=student.pk, grade=grade,
            batch=2025, academic_year='2025-26', semester_type=term)
        ResultAnnouncement.objects.create(
            batch=student.batch_id, semester=number, semester_type=term, announced=announced)

    def thesis_registration(self, student, number, *blocks):
        """blocks: (grade, announced) of each 3-credit block."""
        semester = self.semester(student, number)
        registration = ThesisRegistration.objects.create(
            student=student, semester=semester, credits=3 * max(len(blocks), 1),
            status='verified', academic_session='2025-26',
            thesis_slot=ThesisSlot.objects.create(semester=semester, name='TH'))
        for number_, (grade, announced) in enumerate(blocks, 1):
            ThesisEvaluation.objects.create(
                registration=registration, block_number=number_, grade=grade, announced=announced)
        return registration

    def get(self, user, roll):
        return self.client_for(user).get(f'/academic-procedures/api/scholars/{roll}/')

    def details(self, user, roll):
        response = self.get(user, roll)
        self.assertEqual(response.status_code, 200, response.content)
        return response.json()

    # -- who may open whom ------------------------------------------------
    def test_both_supervisors_the_hod_the_dean_and_the_office_may_open_a_scholar(self):
        hod = self.person('hodcse', 'HOD (CSE)')
        for user in (self.sup.id.user, self.other.id.user, hod, self.dean, self.office):
            self.assertEqual(self.details(user, '23PCSO01')['scholar']['roll_no'], '23PCSO01')

    def test_a_scholar_not_on_the_readers_list_is_not_found(self):
        hod_ece = self.person('hodece', 'HOD (ECE)')
        for user in (self.sup.id.user, hod_ece):
            self.assertEqual(self.get(user, '25MCSA01').status_code, 404)

    def test_an_earlier_supervisor_loses_access(self):
        self.proposal(self.phd, self.other)
        self.assertEqual(self.get(self.sup.id.user, '23PCSO01').status_code, 404)

    def test_students_are_refused_even_for_themselves(self):
        self.assertEqual(self.get(self.phd.id.user, '23PCSO01').status_code, 403)

    # -- grades -----------------------------------------------------------
    def test_an_announced_semester_shows_what_the_student_sees(self):
        term = self.details(self.other.id.user, '25MCSA01')['results'][0]
        request = APIRequestFactory().post(
            '/x/', {'semester_no': 1, 'semester_type': 'Odd Semester'}, format='json')
        force_authenticate(request, user=self.mtech.id.user)
        own = json.loads(CheckResultView.as_view()(request).content)
        self.assertEqual((term['label'], term['academic_year'], term['announced']),
                         ('Semester 1', '2025-26', True))
        for key in ('spi', 'cpi', 'su', 'tu'):
            self.assertEqual(float(term[key]), float(own[key]), key)
        shown = [[(c['coursecode'], c['coursename'], c['credits'], c['grade'], float(c['points']))
                  for c in courses] for courses in (term['courses'], own['courses'])]
        self.assertEqual(shown[0], shown[1])
        self.assertEqual(shown[0], [('CS5001', 'Course CS5001', 4, 'A', 9.0)])
        self.assertEqual(term['spi'], 9.0)

    def test_an_unannounced_semester_is_named_without_its_grades(self):
        term = self.details(self.other.id.user, '25MCSA01')['results'][1]
        self.assertEqual(term, {'label': 'Semester 2', 'announced': False})

    def test_a_result_announced_for_chosen_students_only_stays_hidden_from_the_rest(self):
        ResultAnnouncement.objects.filter(semester=1).update(per_student_selection=True)
        term = self.details(self.other.id.user, '25MCSA01')['results'][0]
        self.assertFalse(term['announced'])

    def test_an_hod_sees_the_thesis_record_but_no_grades(self):
        self.thesis_registration(self.mtech, 3, ('S', True))
        body = self.details(self.person('hodcse', 'HOD (CSE)'), '25MCSA01')
        self.assertIsNone(body['results'])
        self.assertIsNone(body['registrations'][0]['grade'])

    def test_only_announced_thesis_blocks_show_a_grade(self):
        self.thesis_registration(self.phd, 5, ('S', True), ('X', True))
        self.thesis_registration(self.phd, 6, ('S', False))
        rows = self.details(self.sup.id.user, '23PCSO01')['registrations']
        self.assertEqual([(r['semester'], r['credits'], r['status'], r['grade']) for r in rows],
                         [(5, 6, 'Verified', 'SX'), (6, 3, 'Verified', None)])

    # -- the thesis record ------------------------------------------------
    def test_the_proposal_with_its_external_supervisor_and_committee(self):
        proposal = ThesisProposal.objects.get(student=self.phd)
        ThesisProposal.objects.filter(pk=proposal.pk).update(
            external_name='R. Iyer', external_institution='IIT Bombay')
        CommitteeMember.objects.create(thesis=proposal, member=self.sup)
        found = self.details(self.sup.id.user, '23PCSO01')['proposal']
        self.assertEqual(
            (found['category'], found['broad_area'], found['research_theme'], found['committee'],
             found['external_name'], found['external_institution']),
            ('Regular', 'Area', 'Theme', ['Asha Rao'], 'R. Iyer', 'IIT Bombay'))

    def test_the_students_own_details_are_not_an_external_supervisor(self):
        ThesisProposal.objects.filter(student=self.phd).update(
            external_name='Scholar 23PCSO01', external_institution='IIITDM Jabalpur')
        body = self.details(self.sup.id.user, '23PCSO01')
        self.assertIsNone(body['scholar']['external_co_supervisor'])
        self.assertEqual((body['proposal']['external_name'], body['proposal']['external_institution']),
                         ('', ''))

    def test_supervisor_registration_refuses_the_students_own_details(self):
        def submit(**external):
            return self.client_for(self.phd_ece.id.user).post(
                '/academic-procedures/api/stu/thesis-proposal/',
                {'supervisor_id': 'sup1', 'category': 'Regular', 'broad_area': 'Area',
                 'research_theme': 'Theme', **external}, format='json')

        for external in ({'external_name': 'scholar 24peco01'},
                         {'external_name': 'Me', 'external_email': '24peco01@iiitdmj.ac.in'}):
            response = submit(**external)
            self.assertEqual(response.status_code, 400)
            self.assertIn('cannot be you', response.json()['error'])
        self.assertFalse(ThesisProposal.objects.filter(student=self.phd_ece).exists())
        self.assertEqual(
            submit(external_name='R. Iyer', external_email='iyer@iitb.ac.in').status_code, 400)
        self.assertEqual(
            submit(external_name='R. Iyer', external_email='iyer@iitb.ac.in',
                   external_discipline='CSE', external_institution='IIT Bombay').status_code, 201)

    def test_a_scholar_without_a_proposal_opens_too(self):
        body = self.details(self.dean, '24PECO01')
        self.assertIsNone(body['proposal'])
        self.assertEqual((body['registrations'], body['milestones'], body['results']), ([], [], []))

    def test_milestones_come_with_their_date_and_standing(self):
        exam = ComprehensiveExam.objects.create(
            student=self.phd, supervisor=self.sup, entry_qualification='masters', status='passed')
        ComprehensiveExamAttempt.objects.create(
            exam=exam, attempt_number=1, status='passed', exam_date=datetime.date(2025, 2, 3))
        TeachingCreditAllocation.objects.create(
            student=self.phd, semester=self.semester(self.phd, 4), status='completed',
            result='satisfactory')
        ScholarDefence.objects.create(student=self.phd, defence_date=datetime.date(2026, 5, 20))
        rows = self.details(self.sup.id.user, '23PCSO01')['milestones']
        self.assertEqual([(r['name'], r['semester'], r['date'], r['status']) for r in rows], [
            ('Teaching credit', 4, None, 'Satisfactory'),
            ('Comprehensive examination', None, '2025-02-03', 'Passed'),
            ('Thesis defence', None, '2026-05-20', 'Defended'),
        ])
