import datetime
from io import StringIO
from unittest import mock

from django.core.management import call_command
from django.db import IntegrityError, connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from applications.academic_procedures.feedback import missing_feedback

from applications.academic_procedures.feedback_test_utils import (
    ODD, SESSION, Term, api_client, make_course, make_faculty, offer, open_window, question)
from applications.academic_procedures.models import (
    FeedbackDraft, FeedbackFilled, FeedbackQuestion, FeedbackResponse)

QUESTIONS_URL = '/academic-procedures/api/stu/feedback_questions/'
SAVE_URL = '/academic-procedures/api/stu/feedback_save/'
SUBMIT_URL = '/academic-procedures/api/stu/feedback_submit/'


class CourseWiseFeedbackTests(TestCase):
    """The form is filled one course at a time: each course is saved as a
    draft, and a final submit turns every draft into anonymous answers."""

    def setUp(self):
        FeedbackQuestion.objects.all().delete()
        self.attendance = question('attendance', 'Attendance', order=1)
        self.contents = question('contents', 'Pace', order=1)
        self.remarks = question('contents', 'Remarks', options=(), order=2)
        self.instructor = question('instructor', 'Clarity', order=1)
        self.tutorial = question('tutorial', 'Tutorials useful', order=1)
        self.lab = question('lab', 'Lab support', order=1)

        self.term = Term('UG', 'B.Tech')
        self.student = self.term.student('25BCS001')
        prof = make_faculty('prof1')
        self.cs3 = make_course('CS2003')
        self.cs4 = make_course('CS2004')
        for course in (self.cs3, self.cs4):
            offer(course, prof)
            self.term.register(self.student, course)
        self.client = api_client(self.student.id.user)
        open_window()

    def answers(self, *questions, text=''):
        out = [{'question_id': q.id, 'option_id': q.options.first().id, 'text_answer': ''}
               for q in questions]
        if text:
            out.append({'question_id': self.remarks.id, 'option_id': None, 'text_answer': text})
        return out

    def required(self):
        return [self.attendance, self.contents, self.instructor]

    def save(self, course, responses=None, has_lab=True):
        if responses is None:
            responses = self.answers(*self.required(), self.lab)
        return self.client.post(SAVE_URL, {'course_id': course.id, 'has_lab': has_lab,
                                           'responses': responses}, format='json')

    def test_save_rejects_missing_required_section(self):
        response = self.save(self.cs3, self.answers(self.attendance, self.contents, self.lab))
        self.assertEqual(response.status_code, 400)
        self.assertIn('Course Instructor', response.json()['detail'])
        self.assertFalse(FeedbackDraft.objects.exists())

    def test_save_requires_lab_when_switch_on(self):
        response = self.save(self.cs3, self.answers(*self.required()), has_lab=True)
        self.assertEqual(response.status_code, 400)
        self.assertIn('Lab Instructor', response.json()['detail'])

    def test_save_skips_lab_when_switch_off(self):
        response = self.save(self.cs3, self.answers(*self.required()), has_lab=False)
        self.assertEqual(response.status_code, 201, response.content)
        draft = FeedbackDraft.objects.get()
        self.assertFalse(draft.has_lab)
        self.assertEqual(draft.session, SESSION)
        self.assertEqual(draft.semester_type, ODD)

    def test_save_twice_replaces_draft(self):
        self.save(self.cs3)
        self.save(self.cs3, self.answers(*self.required(), self.lab, text='second'))
        draft = FeedbackDraft.objects.get()
        self.assertIn('second', [a['text_answer'] for a in draft.answers])

    def test_save_ignores_an_option_of_another_question(self):
        responses = self.answers(*self.required(), self.lab)
        responses[0]['option_id'] = self.lab.options.first().id  # not attendance's
        response = self.save(self.cs3, responses)
        self.assertEqual(response.status_code, 400)
        self.assertIn('Attendance', response.json()['detail'])

    def test_questions_return_saved_drafts(self):
        self.save(self.cs3, self.answers(*self.required()), has_lab=False)
        data = self.client.get(QUESTIONS_URL).json()
        self.assertEqual(list(data['drafts']), [str(self.cs3.id)])
        self.assertFalse(data['drafts'][str(self.cs3.id)]['has_lab'])

    def test_submit_needs_every_course_saved(self):
        self.save(self.cs3)
        response = self.client.post(SUBMIT_URL, {}, format='json')
        self.assertEqual(response.status_code, 400)
        self.assertIn('CS2004', response.json()['detail'])
        self.assertFalse(FeedbackFilled.objects.exists())
        self.assertFalse(FeedbackResponse.objects.exists())

    def test_submit_writes_anonymous_responses_and_clears_drafts(self):
        self.save(self.cs3, self.answers(*self.required(), self.lab, text='good'))
        self.save(self.cs4)
        response = self.client.post(SUBMIT_URL, {}, format='json')
        self.assertEqual(response.status_code, 201, response.content)
        self.assertEqual(FeedbackResponse.objects.count(), 5 + 4)
        self.assertEqual(set(FeedbackResponse.objects.values_list('level', flat=True)), {'UG'})
        self.assertFalse(FeedbackResponse.objects.filter(course_instructor__isnull=True).exists())
        self.assertEqual(FeedbackResponse.objects.get(question=self.remarks).text_answer, 'good')
        self.assertEqual(FeedbackDraft.objects.count(), 0)
        self.assertTrue(FeedbackFilled.objects.filter(student=self.student, session=SESSION).exists())

    def test_lab_answers_not_written_when_switch_off(self):
        self.save(self.cs3, self.answers(*self.required(), self.lab), has_lab=False)
        self.save(self.cs4)
        self.assertEqual(self.client.post(SUBMIT_URL, {}, format='json').status_code, 201)
        self.assertFalse(FeedbackResponse.objects.filter(course=self.cs3, section='lab').exists())
        self.assertTrue(FeedbackResponse.objects.filter(course=self.cs4, section='lab').exists())

    def test_dropped_course_draft_ignored_and_new_course_blocks(self):
        dropped = make_course('CS2005')
        self.assertEqual(self.save(dropped).status_code, 400)  # not one of the listed courses
        FeedbackDraft.objects.create(student=self.student, session=SESSION, semester_type=ODD,
                                     course=dropped, answers=self.answers(*self.required()))
        added = make_course('CS2006')
        offer(added, make_faculty('prof2'))
        self.term.register(self.student, added)
        self.save(self.cs3)
        self.save(self.cs4)

        response = self.client.post(SUBMIT_URL, {}, format='json')
        self.assertEqual(response.status_code, 400)
        self.assertIn('CS2006', response.json()['detail'])

        self.save(added)
        self.assertEqual(self.client.post(SUBMIT_URL, {}, format='json').status_code, 201)
        self.assertFalse(FeedbackResponse.objects.filter(course=dropped).exists())
        self.assertFalse(FeedbackDraft.objects.exists())

    def test_save_after_filled_is_409(self):
        self.save(self.cs3)
        self.save(self.cs4)
        self.client.post(SUBMIT_URL, {}, format='json')
        self.assertEqual(self.save(self.cs3).status_code, 409)

    def test_save_when_closed_is_403(self):
        from applications.academic_information.models import Calendar
        Calendar.objects.all().delete()
        self.assertEqual(self.save(self.cs3).status_code, 403)
        self.assertFalse(FeedbackDraft.objects.exists())

    def test_option_deleted_after_save_blocks_submit_instead_of_failing(self):
        self.save(self.cs3)
        self.save(self.cs4)
        self.instructor.options.first().delete()
        response = self.client.post(SUBMIT_URL, {}, format='json')
        self.assertEqual(response.status_code, 400, response.content)
        self.assertIn('CS2003', response.json()['detail'])
        self.assertFalse(FeedbackResponse.objects.exists())
        self.assertFalse(FeedbackFilled.objects.exists())

    def test_losing_a_double_submit_is_409_not_500(self):
        self.save(self.cs3)
        self.save(self.cs4)
        with mock.patch.object(FeedbackFilled.objects, 'create', side_effect=IntegrityError):
            response = self.client.post(SUBMIT_URL, {}, format='json')
        self.assertEqual(response.status_code, 409)
        self.assertFalse(FeedbackResponse.objects.exists())

    def test_concurrent_first_save_retries_instead_of_failing(self):
        real = FeedbackDraft.objects.update_or_create
        calls = []

        def racing(*args, **kwargs):
            calls.append(1)
            if len(calls) == 1:
                raise IntegrityError('duplicate key')
            return real(*args, **kwargs)

        with mock.patch.object(FeedbackDraft.objects, 'update_or_create', side_effect=racing):
            response = self.save(self.cs3)
        self.assertEqual(response.status_code, 201, response.content)
        self.assertEqual(FeedbackDraft.objects.count(), 1)

    def test_save_that_lands_after_submit_leaves_no_draft(self):
        # The submit committed between this save's check and its write.
        from applications.academic_procedures.api import views
        with mock.patch.object(views, '_feedback_blocked', side_effect=[None, mock.DEFAULT]) as m:
            m.return_value = views.Response({'detail': 'Already filled.'}, status=409)
            response = self.save(self.cs3)
        self.assertEqual(response.status_code, 409)
        self.assertFalse(FeedbackDraft.objects.exists())

    def test_completeness_check_queries_do_not_grow_with_courses(self):
        self.save(self.cs3)
        self.save(self.cs4)
        drafts = {d.course_id: d for d in FeedbackDraft.objects.all()}
        one = [{'course_id': self.cs3.id, 'code': 'CS2003'}]
        two = one + [{'course_id': self.cs4.id, 'code': 'CS2004'}]
        with CaptureQueriesContext(connection) as q1:
            self.assertEqual(missing_feedback(one, drafts), [])
        with CaptureQueriesContext(connection) as q2:
            self.assertEqual(missing_feedback(two, drafts), [])
        self.assertEqual(len(q2), len(q1))

    def test_purge_command_removes_stale_drafts_only(self):
        self.save(self.cs3)
        self.save(self.cs4)
        FeedbackDraft.objects.filter(course=self.cs3).update(
            updated_at=timezone.now() - datetime.timedelta(days=31))
        out = StringIO()
        call_command('purge_feedback_drafts', stdout=out)
        self.assertEqual(list(FeedbackDraft.objects.values_list('course_id', flat=True)),
                         [self.cs4.id])
        self.assertIn('1', out.getvalue())

