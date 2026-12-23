"""Add, Drop, Replacement and Swayam requests belong to the registered term.

An Even semester is often opened in November or December, before the calendar
year it runs in. Its registrations carry the right session ("2026-27"), so the
request pages must use that session and not one worked out from today's year.
"""
import datetime

from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from applications.academic_information.models import Calendar
from applications.academic_information.status_test_utils import (
    make_batch, make_student, token_for,
)
from applications.academic_procedures.api.views import current_term
from applications.academic_procedures.models import (
    CourseAddRequest, CourseDropRequest, CourseReplacementRequest,
    SwayamReplacementRequest, course_registration,
)
from applications.examination.models import Student_grades
from applications.globals.models import Designation, HoldsDesignation
from applications.programme_curriculum.models import Course, CourseSlot, Semester

EVEN = 'Even Semester'
API = '/academic-procedures/api/'


def session_starting(year):
    return f'{year}-{str(year + 1)[-2:]}'


class CurrentTermRequestTests(TestCase):
    """The student is in semester 8 of the session that starts this year."""

    def setUp(self):
        self.year = datetime.datetime.now().year
        self.session = session_starting(self.year)
        self.batch = make_batch(2023, 'ECE')
        self.sem6 = Semester.objects.create(curriculum=self.batch.curriculum, semester_no=6)
        self.sem8 = Semester.objects.create(curriculum=self.batch.curriculum, semester_no=8)
        self.student = make_student('23BEC030', batch=self.batch, semester=8)
        user = self.student.id.user
        HoldsDesignation.objects.create(
            user=user, working=user, held_at=timezone.now(),
            designation=Designation.objects.get_or_create(name='student')[0])
        self.vision = self.course('CS8015')
        self.wavelet = self.course('EC8025')
        self.oe13 = self.slot('OE13', self.wavelet)
        self.oe14 = self.slot('OE14', self.vision)
        self.client = APIClient()
        self.client.credentials(HTTP_AUTHORIZATION='Token ' + token_for(user))
        for action in ('Add', 'Drop', 'Replace', 'Swayam'):
            today = datetime.date.today()
            Calendar.objects.create(description=f'{action} 8 {self.year}',
                                    from_date=today - datetime.timedelta(days=1),
                                    to_date=today + datetime.timedelta(days=1))

    def course(self, code):
        return Course.objects.create(code=code, name=code, credit=3, syllabus='',
                                     ref_books='', max_seats=10)

    def slot(self, name, *courses, slot_type='Open Elective'):
        slot = CourseSlot.objects.create(semester=self.sem8, name=name, type=slot_type)
        slot.courses.add(*courses)
        return slot

    def register(self, slot, course, student=None, session=None, semester_type=EVEN):
        return course_registration.objects.create(
            student_id=student or self.student, semester_id=self.sem8, course_id=course,
            course_slot_id=slot, registration_type='Regular',
            session=session or self.session, semester_type=semester_type)

    def register_both(self):
        return self.register(self.oe13, self.wavelet), self.register(self.oe14, self.vision)

    def get(self, path):
        response = self.client.get(API + path)
        self.assertEqual(response.status_code, 200, response.content)
        return response.json()

    def drop_list(self):
        return [row['slot'] for row in self.get('stu/registrations_drop/')]

    def test_a_course_with_a_pending_drop_request_leaves_the_drop_page(self):
        registration, _ = self.register_both()
        self.assertEqual(self.drop_list(), ['OE13', 'OE14'])
        response = self.client.post(API + 'stu/drop-course/',
                                    {'registration_id': registration.id}, format='json')
        self.assertEqual(response.status_code, 201, response.content)
        self.assertEqual(self.drop_list(), ['OE14'])
        self.assertEqual([r['slot'] for r in self.get('stu/drop-requests/')], ['OE13'])

    def test_a_rejected_drop_request_puts_the_course_back(self):
        self.register_both()
        CourseDropRequest.objects.create(
            student=self.student, course_slot=self.oe13, course=self.wavelet,
            academic_year=self.session, semester_type=EVEN, status='Rejected')
        self.assertEqual(self.drop_list(), ['OE13', 'OE14'])

    def test_a_pending_request_of_another_term_hides_nothing(self):
        self.register_both()
        CourseDropRequest.objects.create(
            student=self.student, course_slot=self.oe13, course=self.wavelet,
            academic_year=session_starting(self.year - 1), semester_type=EVEN)
        self.assertEqual(self.drop_list(), ['OE13', 'OE14'])

    def test_a_course_with_a_pending_replacement_leaves_the_drop_page(self):
        self.register_both()
        CourseReplacementRequest.objects.create(
            student=self.student, course_slot=self.oe13, old_course=self.wavelet,
            new_course=self.vision, academic_year=self.session, semester_type=EVEN)
        self.assertEqual(self.drop_list(), ['OE14'])

    def test_a_course_with_a_pending_drop_leaves_the_replacement_form(self):
        self.register_both()
        CourseDropRequest.objects.create(
            student=self.student, course_slot=self.oe13, course=self.wavelet,
            academic_year=self.session, semester_type=EVEN)
        self.assertEqual([r['name'] for r in self.get('stu/registered-slots/')], ['OE14'])

    def test_replacement_seats_count_the_registered_term(self):
        other = self.course('CS8033')
        self.oe13.courses.add(other)
        self.register(self.oe13, self.wavelet)
        classmate = make_student('23BEC031', batch=self.batch, semester=8)
        self.register(self.oe13, other, student=classmate)
        # Last year's registrations do not take this term's seats.
        senior = make_student('22BEC031', batch=self.batch, semester=8)
        self.register(self.oe13, other, student=senior, session=session_starting(self.year - 1))
        senior2 = make_student('22BEC032', batch=self.batch, semester=8)
        self.register(self.oe13, other, student=senior2, session=session_starting(self.year - 1))
        (row,) = self.get('stu/registered-slots/')
        self.assertEqual([c['seats_available'] for c in row['new_courses']], [9])

    def test_an_add_request_is_saved_and_listed_under_the_registered_term(self):
        self.register_both()
        failed = self.course('EC2001')
        backlog = self.slot('BL1', failed, slot_type='Backlog')
        Student_grades.objects.create(
            roll_no='23BEC030', course_id=failed, grade='F', semester=4, year=2025, batch=2023,
            academic_year='2024-25', semester_type=EVEN)
        self.assertEqual([s['name'] for s in self.get('stu/add_course_slots/')], ['BL1'])
        response = self.client.post(API + 'stu/add_course/',
                                    {'course_id': failed.id, 'slot_id': backlog.id}, format='json')
        self.assertIn(response.status_code, (200, 201), response.content)
        request = CourseAddRequest.objects.get()
        self.assertEqual((request.academic_year, request.semester_type), (self.session, EVEN))
        self.assertEqual([r['slot'] for r in self.get('stu/add-requests/')], ['BL1'])
        self.assertEqual(self.get('stu/add_course_slots/'), [])

    def test_swayam_requests_are_saved_and_listed_under_the_registered_term(self):
        self.register_both()
        swayam = self.course('SW4001')
        slot = self.slot('SW1', swayam, slot_type='Swayam')
        response = self.client.post(
            API + 'stu/swayam/submit/',
            {'registrations': [{'slot_id': slot.id, 'course_id': swayam.id}]}, format='json')
        self.assertEqual(response.status_code, 201, response.content)
        request = SwayamReplacementRequest.objects.get()
        self.assertEqual((request.academic_year, request.semester_type), (self.session, EVEN))
        self.assertContains(self.client.get(API + 'stu/swayam/requests/'), 'SW4001')

    def test_current_term_is_the_registered_one(self):
        self.register(self.oe13, self.wavelet)
        self.assertEqual(current_term(self.student), (self.session, EVEN))

    def test_current_term_ignores_a_summer_registration(self):
        self.register(self.oe13, self.wavelet, semester_type='Summer Semester')
        self.register(self.oe14, self.vision)
        self.assertEqual(current_term(self.student), (self.session, EVEN))

    def test_current_term_without_registrations_goes_by_the_date(self):
        def on(*date):
            return current_term(self.student, today=datetime.date(*date))
        self.assertEqual(on(2026, 12, 23), ('2026-27', EVEN))
        self.assertEqual(on(2027, 1, 5), ('2026-27', EVEN))
        self.student.curr_semester_no = 7
        self.assertEqual(on(2026, 8, 5), ('2026-27', 'Odd Semester'))
