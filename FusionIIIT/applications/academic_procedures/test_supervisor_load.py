"""How many scholars each supervisor guides, counted from the thesis proposals."""
import datetime

from applications.academic_procedures.models import ScholarDefence, ThesisProposal
from applications.academic_procedures.test_scholar_list import ScholarFixture
from applications.globals.models import DepartmentInfo, ExtraInfo

URL = '/academic-procedures/api/scholars/supervisor-load/'
NONE = {'pg_single': 0, 'pg_shared': 0, 'phd_single': 0, 'phd_shared': 0}


class SupervisorLoadTests(ScholarFixture):
    """The fixture: sup1 (Rao) guides PhD 23PCSO01 with sup2 (Nair) as
    co-supervisor, and sup2's M.Tech 25MCSA01 still awaits approval."""

    def setUp(self):
        super().setUp()
        for faculty, name in ((self.sup, 'CSE'), (self.other, 'Natural Science')):
            department, _ = DepartmentInfo.objects.get_or_create(name=name)
            ExtraInfo.objects.filter(pk=faculty.pk).update(department=department)

    def body(self, user):
        response = self.client_for(user).get(URL)
        self.assertEqual(response.status_code, 200, response.content)
        return response.json()

    def load(self, faculty, user=None):
        rows = {row['id']: row for row in self.body(user or self.dean)['supervisors']}
        return rows[faculty.pk]

    def counts(self, faculty):
        row = self.load(faculty)
        return {key: row[key] for key in NONE}

    def approve_all(self):
        ThesisProposal.objects.update(status='dean_approved')

    # -- what counts ------------------------------------------------------
    def test_a_co_supervised_scholar_is_shared_for_both(self):
        for faculty in (self.sup, self.other):
            self.assertEqual(self.counts(faculty), {**NONE, 'phd_shared': 1})

    def test_a_scholar_with_one_supervisor_is_single(self):
        self.proposal(self.phd_ece, self.sup)
        self.approve_all()
        self.assertEqual(self.counts(self.sup), {**NONE, 'phd_shared': 1, 'phd_single': 1})
        self.assertEqual(self.counts(self.other), {**NONE, 'phd_shared': 1, 'pg_single': 1})
        self.assertEqual(self.load(self.other)['total'], 2)

    def test_a_supervisor_from_outside_makes_it_shared(self):
        ThesisProposal.objects.filter(student=self.mtech).update(
            external_name='R. Iyer', status='dean_approved')
        self.assertEqual(self.counts(self.other), {**NONE, 'phd_shared': 1, 'pg_shared': 1})

    def test_a_student_entered_as_their_own_external_supervisor_is_not_one(self):
        own = ({'external_name': ' 25mcsa01  SCHOLAR'},
               {'external_name': 'S. Kumar', 'external_email': '25MCSA01@iiitdmj.ac.in'})
        for entry in own:
            ThesisProposal.objects.filter(student=self.mtech).update(
                **{'external_email': '', 'status': 'dean_approved', **entry})
            self.assertEqual(self.counts(self.other), {**NONE, 'phd_shared': 1, 'pg_single': 1})

    def test_a_proposal_not_yet_approved_is_shown_apart(self):
        row = self.load(self.other)
        self.assertEqual((row['total'], row['awaiting']), (1, 1))

    def test_only_the_latest_proposal_counts(self):
        self.proposal(self.phd, self.other)
        self.assertEqual(self.load(self.sup)['total'], 0)
        self.assertEqual(self.counts(self.other), {**NONE, 'phd_single': 1})

    def test_a_defended_scholar_no_longer_counts_but_a_scheduled_one_does(self):
        today = datetime.date.today()
        defence = ScholarDefence.objects.create(
            student=self.phd, defence_date=today + datetime.timedelta(days=5))
        self.assertEqual(self.load(self.sup)['total'], 1)
        defence.defence_date = today
        defence.save()
        self.assertEqual(self.load(self.sup)['total'], 0)

    def test_a_stopped_scholar_no_longer_counts(self):
        ExtraInfo.objects.filter(id=self.phd.pk).update(user_status='WITHDRAWN')
        self.assertEqual(self.load(self.sup)['total'], 0)

    # -- who sees whom ----------------------------------------------------
    def listed(self, user):
        return {row['id'] for row in self.body(user)['supervisors']}

    def test_the_dean_and_the_office_see_all_faculty_with_or_without_scholars(self):
        self.faculty('sup3', 'Meera', 'Das')
        for user in (self.dean, self.office):
            self.assertEqual(self.listed(user), {'sup1', 'sup2', 'sup3'})
        row = self.load(self.sup)
        self.assertEqual((row['name'], row['discipline']), ('Asha Rao', 'CSE'))

    def test_faculty_who_left_are_listed_only_while_they_have_scholars(self):
        gone = self.faculty('gone', 'Old', 'Hand')
        for faculty in (gone, self.sup):
            ExtraInfo.objects.filter(pk=faculty.pk).update(user_status='ARCHIVED')
        self.assertEqual(self.listed(self.dean), {'sup1', 'sup2'})

    def test_an_hod_sees_their_faculty_and_whoever_guides_their_scholars(self):
        self.faculty('sup3', 'Meera', 'Das')  # no department, no scholars
        hod = self.person('hodcse', 'HOD (CSE)')
        self.assertEqual(self.listed(hod), {'sup1', 'sup2'})  # sup2 is Natural Science
        hod_ece = self.person('hodece', 'HOD (ECE)')
        self.assertEqual(self.listed(hod_ece), set())

    def test_an_hod_sees_the_full_load_not_only_their_own_disciplines_part(self):
        self.proposal(self.phd_ece, self.sup)
        hod = self.person('hodece', 'HOD (ECE)')
        self.assertEqual(self.load(self.sup, hod)['total'], 2)

    def test_faculty_see_only_their_own_load(self):
        self.assertEqual(self.listed(self.sup.id.user), {'sup1'})

    def test_everyone_else_is_refused(self):
        self.assertEqual(self.client_for(self.phd.id.user).get(URL).status_code, 403)

    def test_it_says_how_many_scholars_have_no_supervisor_recorded(self):
        self.assertEqual(self.body(self.dean)['unrecorded'], 1)  # 24PECO01
        self.assertEqual(self.body(self.person('h1', 'HOD (CSE)'))['unrecorded'], 0)
        self.assertEqual(self.body(self.person('h2', 'HOD (ECE)'))['unrecorded'], 1)

    # -- the supervisor's consent form ------------------------------------
    def review(self, proposal):
        url = f'/academic-procedures/api/supervisor/thesis/{proposal.pk}/review/'
        return self.client_for(proposal.supervisor.id.user).get(url).json()

    def test_the_consent_form_opens_with_the_load_filled_in(self):
        proposal = ThesisProposal.objects.get(student=self.mtech)
        review = self.review(proposal)
        self.assertEqual(review['load'], {**NONE, 'phd_shared': 1})
        self.assertTrue(review['load_filled'])

    def test_the_form_does_not_count_the_student_being_approved(self):
        proposal = self.proposal(self.phd_ece, self.sup, status='supervisor_pending')
        self.assertEqual(self.review(proposal)['load'], {**NONE, 'phd_shared': 1})

    def test_numbers_the_supervisor_entered_are_kept(self):
        proposal = ThesisProposal.objects.get(student=self.mtech)
        ThesisProposal.objects.filter(pk=proposal.pk).update(phd_single=3)
        review = self.review(proposal)
        self.assertEqual(review['load'], {**NONE, 'phd_single': 3})
        self.assertFalse(review['load_filled'])

    def test_a_proposal_already_forwarded_keeps_its_recorded_zeros(self):
        proposal = ThesisProposal.objects.get(student=self.phd)
        ThesisProposal.objects.filter(pk=proposal.pk).update(supervisor_consented=True)
        self.assertEqual(self.review(proposal)['load'], NONE)
