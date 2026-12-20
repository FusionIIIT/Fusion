from io import StringIO

from django.core.management import call_command
from django.test import TestCase

from applications.academic_procedures.feedback_backfill import backfill_feedback
from applications.academic_procedures.feedback_test_utils import (
    ODD, SESSION, Term, make_course, make_faculty, offer, question)
from applications.academic_procedures.models import (
    FeedbackQuestion, FeedbackResponse, course_registration)
from applications.programme_curriculum.models import CourseInstructor


def run_backfill():
    return backfill_feedback(FeedbackResponse, CourseInstructor, course_registration)


class FeedbackBackfillTests(TestCase):
    def setUp(self):
        FeedbackQuestion.objects.all().delete()
        self.q = question('contents', 'Pace')
        self.ug = Term('UG', 'B.Tech')
        self.course = make_course('CS2003')
        self.ug.register(self.ug.student('25BCS001'), self.course)

    def response(self, **extra):
        return FeedbackResponse.objects.create(
            question=self.q, option=self.q.options.first(), course=self.course,
            section='contents', session=SESSION, semester_type=ODD, **extra)

    def test_level_filled_when_all_registrants_share_a_level(self):
        r = self.response()
        run_backfill()
        r.refresh_from_db()
        self.assertEqual(r.level, 'UG')

    def test_level_left_null_for_mixed_course(self):
        pg = Term('PG', 'M.Tech')
        pg.register(pg.student('26MCS001'), self.course)
        r = self.response()
        run_backfill()
        r.refresh_from_db()
        self.assertIsNone(r.level)

    def test_offering_filled_for_single_offering_course(self):
        offering = offer(self.course, make_faculty('prof1'))
        r = self.response()
        result = run_backfill()
        r.refresh_from_db()
        self.assertEqual(r.course_instructor_id, offering.id)
        self.assertEqual(result['course_instructor'], 1)

    def test_offering_left_null_for_sectioned_course(self):
        offer(self.course, make_faculty('prof1'), section='A')
        offer(self.course, make_faculty('prof2'), section='B')
        r = self.response()
        run_backfill()
        r.refresh_from_db()
        self.assertIsNone(r.course_instructor_id)

    def test_existing_values_untouched(self):
        mine = offer(self.course, make_faculty('prof1'), section='A')
        offer(self.course, make_faculty('prof2'), section='B', year=2025)
        r = self.response(level='PG', course_instructor=mine)
        run_backfill()
        r.refresh_from_db()
        self.assertEqual(r.level, 'PG')
        self.assertEqual(r.course_instructor_id, mine.id)

    def test_backfill_can_be_run_again_as_a_command(self):
        # Rows written by the old code between migrate and restart.
        r = self.response()
        out = StringIO()
        call_command('backfill_feedback', stdout=out)
        r.refresh_from_db()
        self.assertEqual(r.level, 'UG')
        self.assertIn('level', out.getvalue())

