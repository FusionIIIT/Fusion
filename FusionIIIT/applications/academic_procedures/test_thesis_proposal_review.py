"""A thesis proposal the Dean sends back reaches the HOD, who can act on it again;
old reviews are marked historical."""
import datetime

from dateutil.relativedelta import relativedelta
from django.contrib.auth.models import User
from django.test import TestCase
from notifications.models import Notification
from rest_framework.authtoken.models import Token
from rest_framework.test import APIClient

from applications.academic_information.models import Student
from applications.academic_procedures.models import ThesisProposal
from applications.globals.models import Designation, ExtraInfo, Faculty, HoldsDesignation
from applications.programme_curriculum.models import (
    Batch,
    Curriculum,
    Discipline,
    Programme,
)

BASE = '/academic-procedures/api'


class ThesisProposalTestCase(TestCase):
    def setUp(self):
        programme = Programme.objects.create(category='PG', name='M.Tech', programme_begin_year=2025)
        curriculum = Curriculum.objects.create(programme=programme, name='M.Tech 2025', no_of_semester=4)
        discipline = Discipline.objects.create(name='Computer Science and Engineering', acronym='CSE')
        batch = Batch.objects.create(name='M.Tech AI & ML', discipline=discipline, year=2025,
                                     curriculum=curriculum)
        self.student_user = self.person('25MCS001', 'student', 'student')
        self.student = Student.objects.create(
            id=self.student_user.extrainfo, programme='M.Tech', batch=2025, batch_id=batch,
            category='GEN', curr_semester_no=3)
        self.supervisor = self.faculty('sup1')
        self.co_supervisor = self.faculty('cosup1')
        self.hod = self.person('hodcse', 'faculty', 'HOD (CSE)')
        self.dean = self.person('deanacad', 'faculty', 'Dean Academic')
        self.proposal = ThesisProposal.objects.create(
            student=self.student, supervisor=self.supervisor, co_supervisor=self.co_supervisor,
            supervisor_consented=True, co_supervisor_consented=True, category='Regular',
            broad_area='Machine learning', research_theme='Graph learning', status='hod_approved')

    def person(self, username, user_type, designation):
        user = User.objects.create_user(username=username)
        ExtraInfo.objects.create(id=username, user=user, user_type=user_type, user_status='PRESENT')
        held, _ = Designation.objects.get_or_create(name=designation)
        HoldsDesignation.objects.create(user=user, working=user, designation=held)
        return user

    def faculty(self, username):
        return Faculty.objects.create(id=self.person(username, 'faculty', 'faculty').extrainfo)

    def as_user(self, user):
        client = APIClient()
        token, _ = Token.objects.get_or_create(user=user)
        client.credentials(HTTP_AUTHORIZATION=f'Token {token.key}')
        return client

    def dean_sends_back(self, remarks='Narrow the scope.'):
        return self.as_user(self.dean).post(
            f'{BASE}/dean/thesis/{self.proposal.id}/review/', {'approve': False, 'remarks': remarks},
            format='json')


class ThesisProposalSendBackTests(ThesisProposalTestCase):
    def test_the_dean_sends_a_proposal_back_with_remarks_and_everyone_is_told(self):
        response = self.dean_sends_back()

        self.assertEqual(response.status_code, 200)
        self.proposal.refresh_from_db()
        self.assertEqual(self.proposal.status, 'dean_rejected')
        self.assertEqual(self.proposal.dean_remarks, 'Narrow the scope.')
        for user in (self.hod, self.student_user, self.supervisor.id.user, self.co_supervisor.id.user):
            self.assertTrue(Notification.objects.filter(recipient=user).exists(), user.username)

    def test_a_proposal_without_a_co_supervisor_is_sent_back_too(self):
        self.proposal.co_supervisor = None
        self.proposal.co_supervisor_consented = False
        self.proposal.save()

        response = self.dean_sends_back()

        self.assertEqual(response.status_code, 200)
        for user in (self.hod, self.student_user, self.supervisor.id.user):
            self.assertTrue(Notification.objects.filter(recipient=user).exists(), user.username)
        self.assertFalse(Notification.objects.filter(recipient=self.co_supervisor.id.user).exists())

    def test_the_hods_send_back_tells_the_co_supervisor_who_must_consent_again(self):
        self.dean_sends_back()
        Notification.objects.all().delete()

        self.as_user(self.hod).post(f'{BASE}/hod/thesis/{self.proposal.id}/review/',
                                    {'approve': False, 'remarks': 'Revise.'}, format='json')

        for user in (self.student_user, self.supervisor.id.user, self.co_supervisor.id.user):
            self.assertTrue(Notification.objects.filter(recipient=user).exists(), user.username)

    def test_the_deans_rejected_tab_lists_what_they_sent_back(self):
        self.dean_sends_back()

        data = self.as_user(self.dean).get(f'{BASE}/dean/dashboard/').json()

        self.assertEqual([t['id'] for t in data['rejected']], [self.proposal.id])
        self.assertEqual(data['pending'], [])

    def test_the_hod_sees_it_pending_and_can_approve_it_back_to_the_dean(self):
        self.dean_sends_back()
        hod = self.as_user(self.hod)
        self.assertEqual([t['id'] for t in hod.get(f'{BASE}/hod/dashboard/').json()['pending']],
                         [self.proposal.id])

        response = hod.post(f'{BASE}/hod/thesis/{self.proposal.id}/review/', {'approve': True},
                            format='json')

        self.assertEqual(response.status_code, 200)
        self.proposal.refresh_from_db()
        self.assertEqual(self.proposal.status, 'hod_approved')
        pending = self.as_user(self.dean).get(f'{BASE}/dean/dashboard/').json()['pending']
        self.assertEqual([t['id'] for t in pending], [self.proposal.id])

    def test_the_hod_can_send_it_on_to_the_supervisor(self):
        self.dean_sends_back()

        response = self.as_user(self.hod).post(
            f'{BASE}/hod/thesis/{self.proposal.id}/review/',
            {'approve': False, 'remarks': 'Revise as the Dean asked.'}, format='json')

        self.assertEqual(response.status_code, 200)
        self.proposal.refresh_from_db()
        self.assertEqual(self.proposal.status, 'hod_rejected')
        self.assertEqual(self.proposal.hod_remarks, 'Revise as the Dean asked.')
        self.assertFalse(self.proposal.supervisor_consented)
        self.assertFalse(self.proposal.co_supervisor_consented)

    def test_the_hod_cannot_act_on_a_proposal_back_with_the_supervisor(self):
        self.proposal.status = 'hod_rejected'
        self.proposal.supervisor_consented = False
        self.proposal.save()

        response = self.as_user(self.hod).post(
            f'{BASE}/hod/thesis/{self.proposal.id}/review/', {'approve': True}, format='json')

        self.assertEqual(response.status_code, 403)
        self.proposal.refresh_from_db()
        self.assertEqual(self.proposal.status, 'hod_rejected')

    def test_another_disciplines_hod_cannot_act_on_it(self):
        self.dean_sends_back()
        other_hod = self.person('hodece', 'faculty', 'HOD (ECE)')

        response = self.as_user(other_hod).post(
            f'{BASE}/hod/thesis/{self.proposal.id}/review/', {'approve': True}, format='json')

        self.assertEqual(response.status_code, 403)
        self.proposal.refresh_from_db()
        self.assertEqual(self.proposal.status, 'dean_rejected')


class ConsentTests(ThesisProposalTestCase):
    """One consent from each supervisor sends the proposal to the HOD."""

    def setUp(self):
        super().setUp()
        self.member = self.faculty('rpc1')
        self.reset(supervisor_consented=False, co_supervisor_consented=False)

    def reset(self, **fields):
        ThesisProposal.objects.filter(pk=self.proposal.pk).update(status='supervisor_pending', **fields)

    def post(self, faculty, **body):
        response = self.as_user(faculty.id.user).post(
            f'{BASE}/supervisor/thesis/{self.proposal.id}/review/', body, format='json')
        self.proposal.refresh_from_db()
        return response

    def supervisor_consents(self, **body):
        return self.post(self.supervisor, **{
            'supervisor_consented': True, 'committee': ['rpc1'], 'pg_single': 2,
            'research_theme': 'Graph learning', **body})

    def co_supervisor_consents(self):
        return self.post(self.co_supervisor, co_supervisor_consented=True,
                         research_theme='Graph learning')

    def hod_notices(self):
        return Notification.objects.filter(recipient=self.hod).count()

    def test_the_co_supervisor_then_the_supervisor(self):
        self.co_supervisor_consents()
        self.assertEqual(self.proposal.status, 'supervisor_pending')
        response = self.supervisor_consents()
        self.assertEqual(response.status_code, 200)
        self.assertEqual((self.proposal.status, self.proposal.pg_single), ('hod_pending', 2))
        self.assertEqual(self.proposal.committee.count(), 3)
        self.assertEqual(self.hod_notices(), 1)

    def test_the_supervisor_then_the_co_supervisor(self):
        self.supervisor_consents()
        self.assertEqual(self.proposal.status, 'supervisor_pending')
        self.assertIn('forwarded to HOD', self.co_supervisor_consents().json()['message'])
        self.assertEqual(self.proposal.status, 'hod_pending')
        self.assertEqual(self.hod_notices(), 1)

    def test_a_changed_theme_needs_the_co_supervisor_again(self):
        self.co_supervisor_consents()
        Notification.objects.all().delete()
        response = self.supervisor_consents(research_theme='Graph networks')
        self.assertIn('has to consent again', response.json()['message'])
        self.assertEqual((self.proposal.status, self.proposal.co_supervisor_consented),
                         ('supervisor_pending', False))
        self.assertTrue(Notification.objects.filter(recipient=self.co_supervisor.id.user).exists())

    def test_an_incomplete_rpc_is_refused_and_can_be_completed(self):
        self.co_supervisor_consents()
        self.assertEqual(self.supervisor_consents(committee=[]).status_code, 400)
        self.assertEqual(self.proposal.status, 'supervisor_pending')
        self.supervisor_consents()
        self.assertEqual(self.proposal.status, 'hod_pending')

    def test_an_rpc_left_short_after_both_consented_can_still_be_completed(self):
        self.reset(supervisor_consented=True, co_supervisor_consented=True)
        self.supervisor_consents()
        self.assertEqual((self.proposal.status, self.proposal.committee.count()), ('hod_pending', 3))

    def test_a_supervisor_alone_needs_no_one_else(self):
        self.reset(co_supervisor=None)
        self.faculty('rpc2')
        self.supervisor_consents(committee=['rpc1', 'rpc2'])
        self.assertEqual(self.proposal.status, 'hod_pending')


class HistoricalReviewTests(ThesisProposalTestCase):
    """Every review list marks what nobody has acted on for six months."""

    def age(self, **delta):
        ThesisProposal.objects.filter(pk=self.proposal.pk).update(
            status='dean_approved',
            updated_at=datetime.datetime.now() - relativedelta(**delta))

    def reviews(self):
        lists = ((self.supervisor.id.user, 'supervisor', 'forwarded'),
                 (self.co_supervisor.id.user, 'supervisor', 'forwarded'),
                 (self.hod, 'hod', 'approved'), (self.dean, 'dean', 'approved'))
        return [self.as_user(user).get(f'{BASE}/{page}/dashboard/').json()[tab]
                for user, page, tab in lists]

    def test_the_last_six_months_are_recent(self):
        self.age(months=6, days=-1)
        self.assertEqual([[t['historical'] for t in found] for found in self.reviews()],
                         [[False]] * 4)

    def test_older_ones_are_historical_and_still_listed(self):
        self.age(months=6, days=1)
        self.assertEqual([[t['historical'] for t in found] for found in self.reviews()],
                         [[True]] * 4)

    def test_acting_on_an_old_one_makes_it_recent(self):
        self.age(months=9)
        ThesisProposal.objects.update(status='hod_approved')
        self.dean_sends_back()
        [sent_back] = self.as_user(self.dean).get(f'{BASE}/dean/dashboard/').json()['rejected']
        self.assertFalse(sent_back['historical'])
        self.assertEqual(sent_back['updated_on'], datetime.date.today().isoformat())

    def test_faculty_are_named_without_their_login(self):
        User.objects.filter(username='sup1').update(first_name='DR. ASHA', last_name='RAO')
        [found] = self.as_user(self.dean).get(f'{BASE}/dean/dashboard/').json()['pending']
        self.assertEqual(found['supervisor']['name'], 'DR. ASHA RAO')

    def test_the_student_form_answers_at_its_new_and_its_old_address(self):
        student = self.as_user(self.student_user)
        for address in ('stu/thesis-proposal/', 'stu/thesis/'):
            self.assertEqual(student.get(f'{BASE}/{address}').json()['id'], self.proposal.id)
