"""Test fixtures shared by the course feedback tests (not used by app code)."""
import datetime

from django.contrib.auth.models import User
from rest_framework.authtoken.models import Token
from rest_framework.test import APIClient

from applications.academic_information.models import Calendar, Student
from applications.academic_procedures.models import (
    FeedbackOption, FeedbackQuestion, course_registration)
from applications.globals.models import (
    DepartmentInfo, Designation, ExtraInfo, Faculty, HoldsDesignation)
from applications.programme_curriculum.models import (
    Batch, Course, CourseInstructor, CourseSlot, Curriculum, Discipline,
    Programme, Semester)

ODD = 'Odd Semester'
SESSION = '2026-27'


def designate(user, name):
    HoldsDesignation.objects.create(
        user=user, working=user,
        designation=Designation.objects.get_or_create(name=name)[0])


def act_as(user, role):
    """Hold `role` and make it the acting role."""
    designate(user, role)
    user.extrainfo.last_selected_role = role
    user.extrainfo.save()


def api_client(user):
    client = APIClient()
    client.credentials(HTTP_AUTHORIZATION=f'Token {Token.objects.get_or_create(user=user)[0].key}')
    return client


def make_user(username, user_type='staff', department=None, first='', last=''):
    user = User.objects.create_user(username=username, first_name=first, last_name=last)
    dept = DepartmentInfo.objects.get_or_create(name=department)[0] if department else None
    ExtraInfo.objects.create(id=username, user=user, user_type=user_type,
                             user_status='PRESENT', department=dept)
    return user


def make_faculty(username, department='CSE'):
    user = make_user(username, 'faculty', department, first=username.title(), last='Prof')
    return Faculty.objects.create(id=user.extrainfo)


class Term:
    """One programme's semester with a slot to register courses in."""

    def __init__(self, category='UG', programme='B.Tech', semester_no=3, acronym='CSE'):
        prog = Programme.objects.create(category=category, name=programme, programme_begin_year=2025)
        curriculum = Curriculum.objects.create(programme=prog, name=f'{programme} 2025', no_of_semester=8)
        discipline = Discipline.objects.get_or_create(
            acronym=acronym, defaults={'name': f'{acronym} discipline'})[0]
        self.programme = programme
        self.batch = Batch.objects.create(name=programme, discipline=discipline, year=2025,
                                          curriculum=curriculum)
        self.semester = Semester.objects.create(curriculum=curriculum, semester_no=semester_no)
        self.slot = CourseSlot.objects.create(semester=self.semester, name=f'S{category}',
                                              type='Professional Core')
        self.semester_no = semester_no

    def student(self, roll):
        user = make_user(roll, 'student')
        designate(user, 'student')
        return Student.objects.create(id=user.extrainfo, programme=self.programme, batch=2025,
                                      batch_id=self.batch, category='GEN',
                                      curr_semester_no=self.semester_no)

    def register(self, student, course, session=SESSION, semester_type=ODD):
        return course_registration.objects.create(
            student_id=student, semester_id=self.semester, course_id=course,
            course_slot_id=self.slot, registration_type='Regular',
            semester_type=semester_type, session=session)


def make_course(code, name=None):
    return Course.objects.create(code=code, name=name or f'Course {code}', credit=4,
                                 syllabus='', ref_books='')


def offer(course, faculty, section=None, year=2026, semester_type=ODD):
    return CourseInstructor.objects.create(course_id=course, instructor_id=faculty, year=year,
                                           semester_type=semester_type, section_label=section)


def open_window(level='UG', sem=3):
    today = datetime.date.today()
    Calendar.objects.create(description=f'{level} Feedback {sem} {today.year}',
                            from_date=today - datetime.timedelta(days=1),
                            to_date=today + datetime.timedelta(days=1))


def question(section, text, options=('Good', 'Poor'), order=1):
    q = FeedbackQuestion.objects.create(section=section, text=text, order=order)
    for i, label in enumerate(options, start=1):
        FeedbackOption.objects.create(question=q, text=label, order=i)
    return q
