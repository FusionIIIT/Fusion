"""When a student owes course feedback.

Feedback is given once per term: the student's current semester, in the
latest session they are registered for it (so a repeated semester is a new
term), for its regular Odd/Even courses. Summer courses are not part of course
feedback. Shared by the feedback form, which lists the courses and records the
submission, and by the result views, which hold back every result of that
semester (Summer too: its CPI includes the held term's grades) until the form
is filled.

Feedback became a condition for results in 2026-27, so only results from that
academic year on are held: a result declared for an earlier year stays visible
even if its feedback was never filled.
"""
from applications.academic_procedures.models import (
    FeedbackFilled, FeedbackOption, FeedbackQuestion, course_registration,
)
from applications.programme_curriculum.models import CourseInstructor

# First academic year whose results wait for course feedback.
FEEDBACK_REQUIRED_FROM_SESSION = "2026-27"

REGULAR_SEMESTER_TYPES = ("Odd Semester", "Even Semester")
SUMMER = "Summer Semester"
_SESSION_PATTERN = r"^[0-9]{4}-[0-9]{2}$"

# Sections whose questions must be answered for every course (as on the form).
REQUIRED_SECTIONS = ("attendance", "contents", "instructor")


def _session_start_year(session):
    return int(session.split("-")[0])


def current_term_registrations(student):
    """(registrations, session, semester_type) of the student's current term:
    their regular registrations in the current semester, in the latest session
    they have one. Empty registrations and (None, None) if there are none."""
    regs = course_registration.objects.filter(
        student_id=student,
        semester_id__semester_no=student.curr_semester_no,
        semester_type__in=REGULAR_SEMESTER_TYPES,
        session__regex=_SESSION_PATTERN,
    )
    latest = regs.order_by("-session").values_list("session", "semester_type").first()
    if not latest:
        return regs.none(), None, None
    session, semester_type = latest
    return regs.filter(session=session), session, semester_type


def feedback_filled(student):
    """Whether the student has submitted feedback for their current term."""
    _, session, _ = current_term_registrations(student)
    if session is None:
        return False
    return FeedbackFilled.objects.filter(
        student=student, semester_no=student.curr_semester_no, session=session,
    ).exists()


def feedback_courses(student):
    """The current term's courses that have an instructor to give feedback on,
    each with that instructor, as the feedback form lists them."""
    from applications.academic_information.models import resolve_offering
    from applications.examination.api.views import course_instructor_year

    registrations, _, _ = current_term_registrations(student)
    courses = []
    seen = set()
    for reg in registrations.select_related("course_id"):
        course = reg.course_id
        if course.id in seen:
            continue
        seen.add(course.id)
        year = course_instructor_year(reg.session, reg.semester_type)
        # The student's own section instructor, else any offering (no section courses).
        offering = resolve_offering(student, course, year, reg.semester_type) or \
            CourseInstructor.objects.filter(
                course_id=course,
                semester_type=reg.semester_type,
                year=year,
            ).first()
        if not offering:
            continue
        user = offering.instructor_id.id.user
        courses.append({
            "course_id": course.id,
            "code": course.code,
            "name": course.name,
            "instructor_id": offering.id,
            "instructor_name": f"{user.first_name} {user.last_name}".strip(),
        })
    return courses


def feedback_pending(student, semester_no):
    """Whether the student must fill feedback before seeing a result of this
    semester: it is their current semester, its term is in 2026-27 or later,
    the form has something to fill, and they have not filled it. This holds
    every result of the semester, Summer included, because a Summer result's
    CPI counts the held term's grades. Every other semester is never held."""
    try:
        semester_no = int(semester_no)
    except (TypeError, ValueError):
        return False
    if semester_no != student.curr_semester_no:
        return False
    _, session, _ = current_term_registrations(student)
    if session is None or (_session_start_year(session)
                           < _session_start_year(FEEDBACK_REQUIRED_FROM_SESSION)):
        return False
    if feedback_filled(student):
        return False
    if not FeedbackQuestion.objects.exists():
        return False
    return bool(feedback_courses(student))


def result_held_for_feedback(student):
    """Whether a result of the student's current semester (the term's own or
    its Summer) is declared and published to them, but held until they fill
    feedback. Such a student may fill the form outside its calendar window, so
    a missed window never locks a result away."""
    from applications.examination.api.views import _is_result_published_for
    from applications.examination.models import ResultAnnouncement

    _, _, semester_type = current_term_registrations(student)
    if not feedback_pending(student, student.curr_semester_no):
        return False
    announcements = ResultAnnouncement.objects.filter(
        batch=student.batch_id,
        semester=student.curr_semester_no,
        semester_type__in=(semester_type, SUMMER),
        announced=True,
    )
    return any(_is_result_published_for(ann, student.id_id) for ann in announcements)


def missing_feedback(courses, responses):
    """Codes of the ``courses`` whose required questions are not all answered
    with one of that question's own options in ``responses``."""
    required = {
        q.id for q in FeedbackQuestion.objects.filter(section__in=REQUIRED_SECTIONS)
        if q.options.exists()
    }
    valid = set(FeedbackOption.objects.values_list("id", "question_id"))
    answered = set()
    for r in responses:
        try:
            course_id, question_id = int(r["course_id"]), int(r["question_id"])
            option_id = int(r["option_id"])
        except (KeyError, TypeError, ValueError):
            continue
        if (option_id, question_id) in valid:
            answered.add((course_id, question_id))
    return [c["code"] for c in courses
            if any((c["course_id"], q) not in answered for q in required)]


FEEDBACK_REQUIRED = {
    "success": False,
    "require_feedback": True,
    "message": "Please submit your feedback form to access your results.",
}
