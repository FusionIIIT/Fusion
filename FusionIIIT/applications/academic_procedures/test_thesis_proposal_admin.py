"""The academic office edits, hands back and deletes thesis proposals."""
from django.contrib.auth.models import User
from django.db import connection
from django.test.utils import CaptureQueriesContext
from notifications.models import Notification

from applications.academic_procedures.models import (
    CommitteeMember, ComprehensiveExam, OpenSeminar, OpenSeminarAttempt, ThesisProposal,
    ThesisProposalChangeRequest, ThesisProposalHistory, ThesisRegistration)
from applications.academic_procedures.test_scholar_list import ScholarFixture
from applications.globals.models import ExtraInfo
from applications.programme_curriculum.models import Semester, ThesisSlot

BASE = '/academic-procedures/api'
URL = f'{BASE}/acadadmin/thesis-proposals/'
EXTERNAL = {'external_name': 'R. Iyer', 'external_email': 'iyer@iitb.ac.in',
            'external_discipline': 'CSE', 'external_institution': 'IIT Bombay'}


class ThesisProposalAdminFixture(ScholarFixture):
    """sup1 (Rao) with sup2 (Nair) guide PhD 23PCSO01 (approved); sup2 guides
    M.Tech 25MCSA01 (awaiting sup2)."""

    def setUp(self):
        super().setUp()
        self.third = self.faculty('sup3', 'Meera', 'Iyengar')
        self.approved = ThesisProposal.objects.get(student=self.phd)
        self.waiting = ThesisProposal.objects.get(student=self.mtech)

    def edit(self, proposal, user=None, reason='Corrected', **fields):
        return self.client_for(user or self.office).patch(
            f'{URL}{proposal.pk}/', {'reason': reason, **fields}, format='json')

    def delete(self, proposal, user=None, reason='By mistake'):
        return self.client_for(user or self.office).delete(
            f'{URL}{proposal.pk}/', {'reason': reason}, format='json')

    def hand_back(self, *proposals, user=None, reason='Wrong supervisor'):
        return self.client_for(user or self.office).post(
            f'{URL}resubmission/', {'ids': [p.pk for p in proposals], 'reason': reason},
            format='json')

    def submit(self, student, **fields):
        return self.client_for(student.id.user).post(f'{BASE}/stu/thesis-proposal/', {
            'supervisor_id': 'sup1', 'category': 'Regular', 'broad_area': 'Area',
            'research_theme': 'Theme', **fields}, format='json')

    def committee(self, proposal, *members):
        for member in members:
            CommitteeMember.objects.create(thesis=proposal, member=member)

    def register(self, proposal):
        semester = Semester.objects.create(
            curriculum=proposal.student.batch_id.curriculum, semester_no=3)
        return ThesisRegistration.objects.create(
            student=proposal.student, semester=semester, thesis_proposal=proposal,
            thesis_slot=ThesisSlot.objects.create(semester=semester, name='TH'))

    def told(self):
        return set(Notification.objects.values_list('recipient__username', flat=True))


class ListTests(ThesisProposalAdminFixture):
    def rows(self):
        response = self.client_for(self.office).get(URL)
        self.assertEqual(response.status_code, 200, response.content)
        return {row['roll_no']: row for row in response.json()['proposals']}

    def test_only_the_academic_office_may_use_any_of_it(self):
        for user in (self.dean, self.sup.id.user, self.phd.id.user, self.person('pg', 'acadadmin_pg')):
            client = self.client_for(user)
            for response in (client.get(URL), client.get(f'{URL}history/'),
                             self.edit(self.waiting, user, broad_area='X'),
                             self.delete(self.waiting, user), self.hand_back(self.waiting, user=user)):
                self.assertEqual(response.status_code, 403)
        self.assertEqual(ThesisProposal.objects.count(), 2)

    def test_it_lists_the_details_and_what_may_be_done(self):
        rows = self.rows()
        self.assertEqual(set(rows), {'23PCSO01', '25MCSA01'})
        row = rows['23PCSO01']
        self.assertEqual((row['supervisor'], row['co_supervisor'], row['status_label']),
                         ('Asha Rao', 'Vijay Nair', 'Approved'))
        self.assertIn('Approved by the Dean', row['deletion_refusal'])
        self.assertIsNone(row['resubmission_refusal'])
        self.assertIsNone(rows['25MCSA01']['deletion_refusal'])

    def test_the_number_of_queries_does_not_grow_with_the_students(self):
        self.rows()  # fills the caches
        with CaptureQueriesContext(connection) as two:
            self.rows()
        self.proposal(self.phd_ece, self.sup)
        with CaptureQueriesContext(connection) as three:
            self.assertEqual(len(self.rows()), 3)
        self.assertEqual(len(two), len(three))


class EditTests(ThesisProposalAdminFixture):
    def test_a_spelling_correction_keeps_the_approvals(self):
        ThesisProposal.objects.filter(pk=self.waiting.pk).update(
            status='hod_pending', supervisor_consented=True)
        response = self.edit(self.waiting, broad_area='Vision', **EXTERNAL)
        self.assertEqual(response.status_code, 200, response.content)
        self.waiting.refresh_from_db()
        self.assertEqual(
            (self.waiting.broad_area, self.waiting.external_name, self.waiting.status,
             self.waiting.supervisor_consented, self.waiting.research_theme),
            ('Vision', 'R. Iyer', 'hod_pending', True, 'Theme'))

    def test_a_new_supervisor_of_an_approved_proposal_applies_at_once(self):
        self.committee(self.approved, self.sup, self.other)
        exam = ComprehensiveExam.objects.create(
            student=self.phd, supervisor=self.sup, co_supervisor=self.other,
            entry_qualification='masters', status='in_progress')
        response = self.edit(self.approved, supervisor_id='sup3')
        self.assertEqual(response.status_code, 200, response.content)
        self.assertIn('stays approved', response.json()['message'])
        self.assertIn('has 2 members', response.json()['message'])
        self.approved.refresh_from_db()
        exam.refresh_from_db()
        self.assertEqual((self.approved.status, self.approved.supervisor_id), ('dean_approved', 'sup3'))
        self.assertEqual(set(self.approved.committee.values_list('member_id', flat=True)),
                         {'sup3', 'sup2'})
        self.assertEqual((exam.supervisor_id, exam.co_supervisor_id), ('sup3', 'sup2'))
        self.assertEqual(self.told(), {'23PCSO01', 'sup1', 'sup2', 'sup3'})

    def test_a_finished_examination_keeps_its_supervisor(self):
        exam = ComprehensiveExam.objects.create(
            student=self.phd, supervisor=self.sup, entry_qualification='masters', status='passed')
        self.edit(self.approved, supervisor_id='sup3')
        exam.refresh_from_db()
        self.assertEqual(exam.supervisor_id, 'sup1')

    def test_the_registration_follows_to_the_new_supervisor(self):
        registration = self.register(self.approved)
        self.edit(self.approved, supervisor_id='sup3')
        self.assertTrue(ThesisRegistration.objects.filter(
            pk=registration.pk, thesis_proposal__supervisor=self.third).exists())

    def test_the_approved_load_becomes_the_new_supervisors(self):
        self.proposal(self.phd_ece, self.third)
        ThesisProposal.objects.filter(pk=self.approved.pk).update(pg_single=7)
        self.edit(self.approved, supervisor_id='sup3')
        self.approved.refresh_from_db()
        self.assertEqual((self.approved.pg_single, self.approved.phd_single), (0, 1))

    def test_before_approval_a_new_supervisor_has_to_consent(self):
        ThesisProposal.objects.filter(pk=self.waiting.pk).update(
            status='hod_pending', supervisor_consented=True, pg_single=4)
        self.edit(self.waiting, supervisor_id='sup3')
        self.waiting.refresh_from_db()
        self.assertEqual(
            (self.waiting.status, self.waiting.supervisor_consented, self.waiting.pg_single),
            ('supervisor_pending', False, 0))
        self.assertTrue(Notification.objects.filter(
            recipient=self.third.id.user, verb='New thesis proposal awaiting your review').exists())
        change = ThesisProposalHistory.objects.get()
        self.assertIn({'field': 'Status', 'old': 'Awaiting HOD', 'new': 'Awaiting supervisor'},
                      change.changes)

    def test_removing_a_co_supervisor_leaves_it_where_it_is(self):
        ThesisProposal.objects.filter(pk=self.approved.pk).update(status='hod_pending')
        self.committee(self.approved, self.sup, self.other, self.third)
        self.edit(self.approved, co_supervisor_id=None)
        self.approved.refresh_from_db()
        self.assertEqual((self.approved.status, self.approved.co_supervisor_id), ('hod_pending', None))
        self.assertEqual(set(self.approved.committee.values_list('member_id', flat=True)),
                         {'sup1', 'sup3'})

    def test_the_two_supervisors_can_be_swapped(self):
        self.committee(self.approved, self.sup, self.other)
        self.edit(self.approved, supervisor_id='sup2', co_supervisor_id='sup1')
        self.approved.refresh_from_db()
        self.assertEqual((self.approved.supervisor_id, self.approved.co_supervisor_id), ('sup2', 'sup1'))
        self.assertEqual(self.approved.committee.count(), 2)

    def test_what_is_refused(self):
        User.objects.filter(username='sup3').update(is_active=False)
        for fields, message in (
                ({}, 'Nothing was changed'),
                ({'broad_area': ' '}, 'Broad Area'),
                ({'broad_area': 'x' * 201}, 'at most 200'),
                ({'category': 'Other'}, 'category'),
                ({'supervisor_id': 'nobody'}, 'Invalid supervisor'),
                ({'supervisor_id': 'sup3'}, 'not an active faculty'),
                ({'co_supervisor_id': 'sup2'}, 'must be different'),
                ({'external_name': 'R. Iyer'}, 'all four'),
                ({**EXTERNAL, 'external_email': 'iyer'}, 'valid email'),
                ({'broad_area': 'Vision', 'reason': ' '}, 'Give the reason'),
                ({'broad_area': 'Vision', 'reason': 'x' * 501}, 'at most 500')):
            response = self.edit(self.waiting, **fields)
            self.assertEqual(response.status_code, 400, fields)
            self.assertIn(message, response.json()['error'])
        self.assertFalse(ThesisProposalHistory.objects.exists())

    def test_a_retired_supervisor_does_not_stop_another_correction(self):
        User.objects.filter(username='sup1').update(is_active=False)
        self.assertEqual(self.edit(self.approved, broad_area='Vision').status_code, 200)

    def test_old_incomplete_external_details_do_not_stop_another_correction(self):
        ThesisProposal.objects.filter(pk=self.waiting.pk).update(external_name='R. Iyer')
        self.assertEqual(self.edit(self.waiting, broad_area='Vision').status_code, 200)

    def test_supervisors_wait_for_a_decision_under_way(self):
        ThesisProposalChangeRequest.objects.create(thesis=self.approved, new_broad_area='X')
        self.assertIn('still being decided',
                      self.edit(self.approved, supervisor_id='sup3').json()['error'])
        ThesisProposalChangeRequest.objects.all().delete()
        seminar = OpenSeminar.objects.create(
            student=self.phd, supervisor=self.sup, status='in_progress')
        OpenSeminarAttempt.objects.create(
            open_seminar=seminar, attempt_number=1, status='rpc_pending')
        self.assertIn('RPC is reviewing', self.edit(self.approved, supervisor_id='sup3').json()['error'])
        self.assertEqual(self.edit(self.approved, broad_area='Vision').status_code, 200)

    def test_a_stopped_student_is_left_as_is(self):
        ExtraInfo.objects.filter(id='23PCSO01').update(user_status='ALUMNI')
        self.assertEqual(self.edit(self.approved, broad_area='Vision').status_code, 400)
        response = self.hand_back(self.approved, self.waiting)
        self.assertEqual([r['roll_no'] for r in response.json()['refused']], ['23PCSO01'])


class ResubmissionTests(ThesisProposalAdminFixture):
    def test_several_students_get_their_forms_back(self):
        response = self.hand_back(self.approved, self.waiting)
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual([row['status'] for row in response.json()['allowed']],
                         ['returned_to_student'] * 2)
        self.assertEqual(self.told(), {'23PCSO01', '25MCSA01'})
        form = self.client_for(self.mtech.id.user).get(f'{BASE}/stu/thesis-proposal/').json()
        self.assertEqual((form['status'], form['return_reason'], form['broad_area']),
                         ('returned_to_student', 'Wrong supervisor', 'Area'))

    def test_one_with_a_registration_is_named_and_the_rest_go_through(self):
        self.register(self.approved)
        body = self.hand_back(self.approved, self.waiting).json()
        self.assertEqual([row['roll_no'] for row in body['allowed']], ['25MCSA01'])
        self.assertEqual(body['refused'], [
            {'roll_no': '23PCSO01',
             'reason': 'Already has a thesis registration. Use Edit instead.'}])

    def test_a_registration_not_made_on_this_proposal_does_not_matter(self):
        registration = self.register(self.approved)
        ThesisRegistration.objects.filter(pk=registration.pk).update(thesis_proposal=None)
        self.assertEqual(len(self.hand_back(self.approved).json()['allowed']), 1)

    def test_nobody_reviews_it_until_the_student_resubmits(self):
        self.hand_back(self.waiting)
        supervisor = self.client_for(self.other.id.user)
        listed = supervisor.get(f'{BASE}/supervisor/dashboard/').json()
        self.assertNotIn(self.waiting.pk, [t['id'] for t in listed['pending'] + listed['forwarded']])
        self.assertEqual(supervisor.post(
            f'{BASE}/supervisor/thesis/{self.waiting.pk}/review/', {'supervisor_consented': True},
            format='json').status_code, 403)

    def test_the_correction_starts_the_approvals_again(self):
        self.committee(self.waiting, self.other, self.third)
        ThesisProposal.objects.filter(pk=self.waiting.pk).update(
            hod_remarks='Old', pg_single=3, supervisor_consented=True)
        self.hand_back(self.waiting)
        response = self.submit(self.mtech, broad_area='Vision')
        self.assertEqual(response.status_code, 201, response.content)
        self.waiting.refresh_from_db()
        self.assertEqual(
            (self.waiting.status, self.waiting.supervisor_id, self.waiting.broad_area,
             self.waiting.hod_remarks, self.waiting.pg_single, self.waiting.supervisor_consented),
            ('supervisor_pending', 'sup1', 'Vision', '', 0, False))
        self.assertEqual(set(self.waiting.committee.values_list('member_id', flat=True)),
                         {'sup1', 'sup3'})
        self.assertEqual(ThesisProposal.objects.filter(student=self.mtech).count(), 1)
        self.assertEqual(ThesisProposalHistory.objects.first().action, 'resubmitted')

    def test_a_submitted_form_stays_closed_until_then(self):
        self.assertEqual(self.submit(self.mtech, broad_area='Vision').status_code, 403)
        self.waiting.refresh_from_db()
        self.assertEqual(self.waiting.broad_area, 'Area')

    def test_bad_requests(self):
        client = self.client_for(self.office)
        for body in ({}, {'ids': [], 'reason': 'x'}, {'ids': ['a'], 'reason': 'x'},
                     {'ids': [self.waiting.pk]}):
            self.assertEqual(
                client.post(f'{URL}resubmission/', body, format='json').status_code, 400)


class DeleteTests(ThesisProposalAdminFixture):
    def test_a_deleted_proposal_stays_in_the_history_and_a_new_one_can_follow(self):
        response = self.delete(self.waiting)
        self.assertEqual(response.status_code, 200, response.content)
        self.assertFalse(ThesisProposal.objects.filter(student=self.mtech).exists())
        self.assertEqual(self.told(), {'25MCSA01', 'sup2'})
        record = self.client_for(self.office).get(f'{URL}history/').json()['history'][0]
        self.assertEqual((record['roll_no'], record['action'], record['reason']),
                         ('25MCSA01', 'Deleted', 'By mistake'))
        self.assertIn({'field': 'Supervisor', 'old': 'Vijay Nair', 'new': ''}, record['changes'])
        self.assertEqual(self.submit(self.mtech).status_code, 201)

    def test_an_approved_or_used_proposal_is_not_deleted(self):
        self.assertIn('Approved by the Dean', self.delete(self.approved).json()['error'])
        self.register(self.waiting)
        self.assertIn('thesis registration', self.delete(self.waiting).json()['error'])
        self.assertEqual(ThesisProposal.objects.count(), 2)
