"""A Summer course is kept under its session's first year, like the Odd
semester before it: Summer 2025-26 is year 2025, though it runs in 2026."""
import io

import xlwt
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.test import TestCase

from applications.academic_procedures.feedback_test_utils import (
    Term, act_as, api_client, make_course, make_faculty, make_user, offer)
from applications.academic_procedures.models import course_registration
from applications.programme_curriculum.models import CourseInstructor

SESSION = '2025-26'
ODD, EVEN, SUMMER = 'Odd Semester', 'Even Semester', 'Summer Semester'
PC = '/programme_curriculum/api/'
AP = '/academic-procedures/api/acad/'


class SummerOfferingYearTests(TestCase):
    def setUp(self):
        self.term = Term(semester_no=2)
        self.course = make_course('EC3011')
        self.term.slot.courses.add(self.course)
        self.faculty = make_faculty('prof1')
        office = make_user('office1')
        act_as(office, 'acadadmin')
        self.office = api_client(office)

    def listed(self):
        response = self.office.get(PC + 'admin_instructor/')
        self.assertEqual(response.status_code, 200, response.content)
        return [(row['academic_year'], row['semester_type'])
                for row in response.json()['course_instructors']]

    def add(self, semester_type):
        response = self.office.post(PC + 'admin_add_course_instructor/', {
            'course_id': self.course.id, 'instructor_id': 'prof1',
            'academic_year': SESSION, 'semester_type': semester_type,
            'section_label': '',
        }, format='json')
        self.assertEqual(response.status_code, 201, response.content)

    def test_a_term_added_in_the_form_is_listed_under_its_own_session(self):
        for semester_type, year in ((ODD, 2025), (EVEN, 2026), (SUMMER, 2025)):
            with self.subTest(semester_type):
                CourseInstructor.objects.all().delete()
                self.add(semester_type)
                self.assertEqual(CourseInstructor.objects.get().year, year)
                self.assertEqual(self.listed(), [(SESSION, semester_type)])

    def test_a_term_uploaded_by_excel_is_listed_under_its_own_session(self):
        book = xlwt.Workbook()
        sheet = book.add_sheet('Sheet1')
        rows = [('Code', 'Version', 'Instructor', 'Year', 'Semester')] + [
            ('EC3011', float(self.course.version), 'prof1', SESSION, semester_type)
            for semester_type in (ODD, EVEN, SUMMER)]
        for i, row in enumerate(rows):
            for j, value in enumerate(row):
                sheet.write(i, j, value)
        content = io.BytesIO()
        book.save(content)

        response = self.office.post(PC + 'admin_add_course_instructor/', {
            'excel_submit': 'true',
            'manual_instructor_xsl': SimpleUploadedFile('i.xls', content.getvalue()),
        })

        self.assertEqual(response.status_code, 201, response.content)
        self.assertCountEqual(
            self.listed(), [(SESSION, ODD), (SESSION, EVEN), (SESSION, SUMMER)])

    def test_the_office_can_register_into_a_summer_section(self):
        section = offer(self.course, self.faculty, 'A', 2025, SUMMER)
        self.term.student('25BCS001')

        listed = self.office.get(AP + 'get_add_courses', {
            'courseslot_id': self.term.slot.id, 'academic_year': SESSION,
            'semester_type': SUMMER})
        self.assertEqual(
            [s['course_instructor_id'] for s in listed.json()[0]['sections']], [section.id])

        response = self.office.post(AP + 'addCourse/', {
            'roll_no': '25BCS001', 'semester_id': self.term.semester.id,
            'courseslot_id': self.term.slot.id, 'course_id': self.course.id,
            'academic_year': SESSION, 'semester_type': SUMMER,
            'registration_type': 'Backlog', 'course_instructor_id': section.id,
        }, format='json')
        self.assertLess(response.status_code, 300, response.content)
        registration = course_registration.objects.get()
        self.assertEqual(registration.course_instructor, section)
        # The registration itself still says when the term runs.
        self.assertEqual(registration.working_year, 2026)

    def test_faculty_can_open_the_roster_of_their_summer_course(self):
        offer(self.course, self.faculty, None, 2025, SUMMER)
        self.term.register(self.term.student('25BCS001'), self.course, SESSION, SUMMER)
        body = {'Role': 'Professor', 'course': self.course.id, 'year': SESSION,
                'semester_type': SUMMER}
        for username, status in (('prof1', 200), ('prof2', 403)):
            with self.subTest(username):
                faculty = (self.faculty if username == 'prof1' else make_faculty(username))
                act_as(faculty.id.user, 'Professor')
                response = api_client(faculty.id.user).post(
                    '/examination/api/download_template/', body, format='json')
                self.assertEqual(response.status_code, status, response.content[:300])

    def test_binding_finds_the_summer_offering(self):
        offering = offer(self.course, self.faculty, None, 2025, SUMMER)
        # Next summer's offering of the same course must not be picked.
        offer(self.course, make_faculty('prof2'), None, 2026, SUMMER)
        registration = self.term.register(
            self.term.student('25BCS001'), self.course, SESSION, SUMMER)

        call_command('bind_course_offerings', stdout=io.StringIO())

        registration.refresh_from_db()
        self.assertEqual(registration.course_instructor, offering)
