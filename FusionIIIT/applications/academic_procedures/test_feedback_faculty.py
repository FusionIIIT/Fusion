from unittest import mock
import datetime

from django.test import TestCase

from applications.academic_procedures.api import views

from applications.academic_procedures.feedback_test_utils import (
    ODD, SESSION, act_as, api_client, make_course, make_faculty, offer, question)
from applications.academic_procedures.models import FeedbackQuestion, FeedbackResponse

COURSES_URL = '/academic-procedures/api/inst/courses/'
STATS_URL = '/academic-procedures/api/inst/stats/all/'
TERMS_URL = '/academic-procedures/api/inst/feedback_terms/'
TERM = {'session': SESSION, 'semester_type': ODD}


class FacultyFeedbackTests(TestCase):
    def setUp(self):
        FeedbackQuestion.objects.all().delete()
        self.clarity = question('instructor', 'Clarity', options=('Good', 'Poor'))
        self.pace = question('contents', 'Pace', options=('Good', 'Poor'))
        self.prof1 = make_faculty('prof1')
        self.prof2 = make_faculty('prof2')
        self.course = make_course('CS2003', 'Data Structures')
        self.a = offer(self.course, self.prof1, section='A')
        self.b = offer(self.course, self.prof2, section='B')
        act_as(self.prof1.id.user, 'faculty')
        self.client = api_client(self.prof1.id.user)

    def answer(self, offering, q=None, option='Good', session=SESSION, semester_type=ODD):
        q = q or self.clarity
        return FeedbackResponse.objects.create(
            question=q, option=q.options.get(text=option), course=self.course,
            course_instructor=offering, section=q.section, session=session,
            semester_type=semester_type, level='UG')

    def stats(self, offering):
        return self.client.get(STATS_URL, {**TERM, 'course_id': self.course.id,
                                           'course_instructor': offering.id})

    def test_faculty_sees_only_own_section(self):
        self.answer(self.a, option='Good')
        self.answer(self.b, option='Poor')
        self.answer(self.b, option='Poor')
        data = self.stats(self.a).json()
        self.assertEqual(data['respondents'], 1)
        self.assertEqual(data['sections'][0]['questions'][0]['counts'], {'Good': 1, 'Poor': 0})

    def test_faculty_two_sections_lists_both(self):
        c = offer(self.course, self.prof1, section='C')
        rows = self.client.get(COURSES_URL, TERM).json()
        self.assertEqual([(r['section'], r['course_instructor_id']) for r in rows],
                         [('A', self.a.id), ('C', c.id)])
        self.answer(c)
        self.assertEqual(self.stats(c).json()['respondents'], 1)

    def test_faculty_other_offering_403(self):
        self.answer(self.b)
        self.assertEqual(self.stats(self.b).status_code, 403)

    def test_null_offering_shown_for_single_offering_course_only(self):
        self.answer(None)
        self.assertEqual(self.stats(self.a).json(), {'detail': 'No responses found till now.'})
        self.b.delete()
        self.assertEqual(self.stats(self.a).json()['respondents'], 1)

    def test_only_instructor_section_returned(self):
        self.answer(self.a)
        self.answer(self.a, q=self.pace)
        data = self.stats(self.a).json()
        self.assertEqual([s['section'] for s in data['sections']], ['instructor'])

    def test_terms_default_to_latest_with_responses(self):
        self.answer(self.a)
        old = offer(self.course, self.prof1, section='A', year=2026, semester_type='Even Semester')
        self.answer(old, session='2025-26', semester_type='Even Semester')
        self.assertEqual(self.client.get(TERMS_URL).json()['terms'][0],
                         {'session': SESSION, 'semester_type': ODD})

    def test_terms_fall_back_to_the_current_term(self):
        with mock.patch.object(views, '_current_feedback_term',
                               return_value={'session': '2026-27', 'semester_type': ODD}):
            terms = self.client.get(TERMS_URL).json()['terms']
        self.assertEqual(terms, [{'session': '2026-27', 'semester_type': ODD}])

    def test_terms_open_on_the_current_term_even_without_responses(self):
        old = offer(self.course, self.prof1, section='A', year=2026, semester_type='Even Semester')
        self.answer(old, session='2025-26', semester_type='Even Semester')
        with mock.patch.object(views, '_current_feedback_term',
                               return_value={'session': '2026-27', 'semester_type': ODD}):
            terms = self.client.get(TERMS_URL).json()['terms']
        self.assertEqual(terms, [{'session': '2026-27', 'semester_type': ODD},
                                 {'session': '2025-26', 'semester_type': 'Even Semester'}])

    def test_current_feedback_term_is_the_term_last_finished(self):
        # Odd feedback is filled in December and January, Even in May/June.
        cases = {
            datetime.date(2026, 12, 20): ('2026-27', ODD),
            datetime.date(2027, 1, 15): ('2026-27', ODD),
            datetime.date(2027, 4, 30): ('2026-27', ODD),
            datetime.date(2027, 5, 20): ('2026-27', 'Even Semester'),
            datetime.date(2027, 9, 1): ('2026-27', 'Even Semester'),
            datetime.date(2027, 11, 30): ('2026-27', 'Even Semester'),
        }
        for day, (session, semester_type) in cases.items():
            with self.subTest(day=day):
                self.assertEqual(views._current_feedback_term(day),
                                 {'session': session, 'semester_type': semester_type})

    def test_co_teachers_of_an_unsectioned_course_both_see_it(self):
        # Two instructors share one class (no sections): answers are stored
        # against the first offering, and both must see them.
        shared = make_course('CS8033', 'Deep Learning')
        first = offer(shared, self.prof2)
        mine = offer(shared, self.prof1)
        FeedbackResponse.objects.create(
            question=self.clarity, option=self.clarity.options.get(text='Good'), course=shared,
            course_instructor=first, section='instructor', session=SESSION, semester_type=ODD,
            level='UG')
        data = self.client.get(STATS_URL, {**TERM, 'course_id': shared.id,
                                           'course_instructor': mine.id}).json()
        self.assertEqual(data.get('respondents'), 1, data)

