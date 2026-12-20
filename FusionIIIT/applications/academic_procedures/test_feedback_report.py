from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext

from applications.academic_procedures.feedback_test_utils import (
    ODD, SESSION, act_as, api_client, designate, make_course, make_faculty, make_user, offer,
    question)
from applications.academic_procedures.models import FeedbackQuestion, FeedbackResponse
from applications.programme_curriculum.hod import department_discipline
from applications.programme_curriculum.models import Discipline

COURSES_URL = '/academic-procedures/api/acad/feedback_courses/'
STATS_URL = '/academic-procedures/api/acad/stats/all/'
TERM_URL = '/academic-procedures/api/acad/stats/term/'
TERMS_URL = '/academic-procedures/api/acad/feedback_terms/'
TERM = {'session': SESSION, 'semester_type': ODD}


class FeedbackReportScopeTests(TestCase):
    def setUp(self):
        FeedbackQuestion.objects.all().delete()
        for acronym, name in (('CSE', 'Computer Science and Engineering'),
                              ('ME', 'Mechanical Engineering'),
                              ('NS', 'Natural Sciences')):
            Discipline.objects.create(acronym=acronym, name=name)
        self.q = question('instructor', 'Clarity', options=('Good', 'Average', 'Poor'))
        self.good, self.average, self.poor = self.q.options.all()

        self.cse_prof = make_faculty('cseprof', 'CSE')
        self.me_prof = make_faculty('meprof', 'ME')
        self.ns_prof = make_faculty('nsprof', 'Natural Science')
        self.cs = make_course('CS2003', 'Data Structures')
        self.me = make_course('ME2001', 'Thermodynamics')
        self.ns = make_course('NS1001', 'Physics')
        self.cs_off = offer(self.cs, self.cse_prof)
        self.me_off = offer(self.me, self.me_prof)
        self.ns_off = offer(self.ns, self.ns_prof)

    def answer(self, course, offering, option=None, level='UG', text='', session=SESSION,
               semester_type=ODD):
        return FeedbackResponse.objects.create(
            question=self.q, option=option if option is not None or text else self.good,
            text_answer=text, course=course, course_instructor=offering, section='instructor',
            session=session, semester_type=semester_type, level=level)

    def client_as(self, role, username=None, department=None):
        user = make_user(username or role.replace(' ', '').replace('(', '').replace(')', '').lower(),
                         department=department)
        act_as(user, role)
        return api_client(user)

    def codes(self, client):
        response = client.get(COURSES_URL, TERM)
        self.assertEqual(response.status_code, 200, response.content)
        return sorted(row['code'] for row in response.json())

    def test_dean_director_acadadmin_see_all_courses(self):
        for offering, course in ((self.cs_off, self.cs), (self.me_off, self.me)):
            self.answer(course, offering)
        for role in ('acadadmin', 'Dean Academic', 'Director'):
            with self.subTest(role=role):
                self.assertEqual(self.codes(self.client_as(role)), ['CS2003', 'ME2001'])

    def test_hod_sees_only_department_courses(self):
        self.answer(self.cs, self.cs_off)
        self.answer(self.me, self.me_off)
        client = self.client_as('HOD (CSE)')
        self.assertEqual(self.codes(client), ['CS2003'])
        self.assertEqual(client.get(STATS_URL, {**TERM, 'course_id': self.me.id}).status_code, 403)

    def test_hod_ns_matches_natural_science_department(self):
        self.answer(self.ns, self.ns_off)
        self.assertEqual(self.codes(self.client_as('HOD (NS)')), ['NS1001'])

    def test_hod_sectioned_course_lists_only_own_sections_and_403s_others(self):
        self.cs_off.section_label = 'A'
        self.cs_off.save()
        other = offer(self.cs, self.me_prof, section='B')
        self.answer(self.cs, self.cs_off)
        self.answer(self.cs, other)
        client = self.client_as('HOD (CSE)')
        rows = client.get(COURSES_URL, TERM).json()
        self.assertEqual([(r['code'], r['section']) for r in rows], [('CS2003', 'A')])
        self.assertEqual(client.get(STATS_URL, {**TERM, 'course_id': self.cs.id,
                                                'course_instructor': other.id}).status_code, 403)
        mine = client.get(STATS_URL, {**TERM, 'course_id': self.cs.id,
                                      'course_instructor': self.cs_off.id}).json()
        self.assertEqual(mine['respondents'], 1)

    def test_hod_of_a_co_teacher_sees_the_shared_course(self):
        # CS2003 is co-taught (no sections) by CSE and ME faculty; answers sit
        # on the CSE offering. The ME HOD still sees the course.
        offer(self.cs, self.me_prof)
        self.answer(self.cs, self.cs_off)
        client = self.client_as('HOD (ME)')
        self.assertIn('CS2003', self.codes(client))
        stats = client.get(STATS_URL, {**TERM, 'course_id': self.cs.id}).json()
        self.assertEqual(stats.get('respondents'), 1, stats)

    def test_hod_sees_only_the_post_they_are_acting_in(self):
        # Head of CSE and acting head of ME, working as HOD (CSE): CSE only.
        self.answer(self.cs, self.cs_off)
        self.answer(self.me, self.me_off)
        user = make_user('twohats')
        designate(user, 'HOD (ME)')
        act_as(user, 'HOD (CSE)')
        self.assertEqual(self.codes(api_client(user)), ['CS2003'])

    def test_hod_report_queries_do_not_grow_with_departments(self):
        self.answer(self.cs, self.cs_off)
        client = self.client_as('HOD (CSE)')

        def queries():
            with CaptureQueriesContext(connection) as ctx:
                self.assertEqual(client.get(TERM_URL, TERM).status_code, 200)
            return len(ctx)

        before = queries()
        for n in range(8):
            make_faculty(f'extra{n}', f'Department {n}')
        self.assertEqual(queries(), before)

    def test_comments_are_not_in_submission_order(self):
        # Listed alphabetically, so one student's comments do not sit at the
        # same position across questions and courses.
        for text in ('zebra notes', 'Apple pie', 'mango'):
            self.answer(self.cs, self.cs_off, text=text)
        stats = self.client_as('acadadmin').get(STATS_URL, {**TERM, 'course_id': self.cs.id}).json()
        self.assertEqual(stats['sections'][0]['questions'][0]['comments'],
                         ['Apple pie', 'mango', 'zebra notes'])

    def test_programme_admin_sees_only_their_level(self):
        self.answer(self.cs, self.cs_off, level='UG')
        self.answer(self.cs, self.cs_off, level='PG', option=self.poor)
        self.answer(self.me, self.me_off, level='UG')
        client = self.client_as('Acad PG')
        self.assertEqual(self.codes(client), ['CS2003'])
        stats = client.get(STATS_URL, {**TERM, 'course_id': self.cs.id}).json()
        counts = stats['sections'][0]['questions'][0]['counts']
        self.assertEqual(counts, {'Good': 0, 'Average': 0, 'Poor': 1})
        self.assertEqual(client.get(STATS_URL, {**TERM, 'course_id': self.me.id}).status_code, 403)

    def test_faculty_role_gets_403_on_admin_endpoints(self):
        user = self.cse_prof.id.user
        act_as(user, 'faculty')
        client = api_client(user)
        for url, params in ((COURSES_URL, TERM), (TERM_URL, TERM), (TERMS_URL, {}),
                            (STATS_URL, {**TERM, 'course_id': self.cs.id})):
            with self.subTest(url=url):
                self.assertEqual(client.get(url, params).status_code, 403)

    def test_stats_counts_and_respondents(self):
        self.answer(self.cs, self.cs_off, option=self.good)
        self.answer(self.cs, self.cs_off, option=self.good)
        self.answer(self.cs, self.cs_off, option=self.average)
        self.answer(self.cs, self.cs_off, text='Very clear')
        stats = self.client_as('acadadmin').get(STATS_URL, {**TERM, 'course_id': self.cs.id}).json()
        q = stats['sections'][0]['questions'][0]
        self.assertEqual(stats['respondents'], 3)
        self.assertEqual(q['counts'], {'Good': 2, 'Average': 1, 'Poor': 0})
        self.assertEqual(q['comments'], ['Very clear'])
        self.assertEqual(stats['sections'][0]['section'], 'instructor')

    def test_single_response_is_shown(self):
        self.answer(self.cs, self.cs_off)
        stats = self.client_as('Director').get(STATS_URL, {**TERM, 'course_id': self.cs.id}).json()
        self.assertEqual(stats['respondents'], 1)
        self.assertEqual(stats['sections'][0]['questions'][0]['counts']['Good'], 1)

    def test_term_report_returns_every_scoped_course_with_stats(self):
        self.answer(self.cs, self.cs_off)
        self.answer(self.me, self.me_off, option=self.poor)
        data = self.client_as('Dean Academic').get(TERM_URL, TERM).json()
        by_code = {c['code']: c for c in data['courses']}
        self.assertEqual(sorted(by_code), ['CS2003', 'ME2001'])
        self.assertEqual(by_code['ME2001']['stats']['sections'][0]['questions'][0]['counts']['Poor'], 1)
        self.assertEqual(by_code['ME2001']['instructor'], 'Meprof Prof')

    def test_feedback_terms_newest_first(self):
        self.answer(self.cs, self.cs_off, session='2025-26', semester_type='Odd Semester')
        self.answer(self.cs, self.cs_off, session='2025-26', semester_type='Even Semester')
        self.answer(self.cs, self.cs_off)
        terms = self.client_as('acadadmin').get(TERMS_URL).json()['terms']
        self.assertEqual(terms, [
            {'session': '2026-27', 'semester_type': 'Odd Semester'},
            {'session': '2025-26', 'semester_type': 'Even Semester'},
            {'session': '2025-26', 'semester_type': 'Odd Semester'},
        ])


class DepartmentDisciplineTests(TestCase):
    def setUp(self):
        for acronym, name in (('NS', 'Natural Sciences'), ('MT', 'Mechatronics'),
                              ('CSE', 'Computer Science and Engineering')):
            Discipline.objects.create(acronym=acronym, name=name)

    def test_department_names_map_to_discipline_acronyms(self):
        self.assertEqual(department_discipline('Natural Science'), 'NS')
        self.assertEqual(department_discipline('Mechatronics'), 'MT')
        self.assertEqual(department_discipline('MT'), 'MT')
        self.assertEqual(department_discipline('CSE'), 'CSE')
        self.assertIsNone(department_discipline('Academics'))
        self.assertIsNone(department_discipline(None))
