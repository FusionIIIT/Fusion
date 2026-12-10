"""When a student owes course feedback.

The feedback form records the student's current semester only, so that is the
only term feedback can gate: an older term could never be unlocked. Shared by
the form, which lists the courses, and by the result views, which hold back the
current term's result until the form is filled.

Feedback became a condition for results in 2026-27, so only results from that
academic year on are held: a result declared for an earlier year stays visible
even if its feedback was never filled.
"""
from applications.academic_procedures.models import (
    FeedbackFilled, FeedbackQuestion, course_registration,
)
from applications.programme_curriculum.models import CourseInstructor

# First academic year whose results wait for course feedback.
FEEDBACK_REQUIRED_FROM_SESSION = "2026-27"


def _current_term(student):
    """(session, semester_type) of the student's latest registration in their
    current semester, or (None, None) if they have none."""
    reg = (course_registration.objects
           .filter(student_id=student, semester_id__semester_no=student.curr_semester_no)
           .exclude(session__isnull=True)
           .order_by("-session")
           .values_list("session", "semester_type")
           .first())
    return reg or (None, None)


def feedback_courses(student):
    """The current semester's courses that have an instructor to give feedback
    on, each with that instructor, as the feedback form lists them."""
    from applications.academic_information.models import resolve_offering
    from applications.examination.api.views import parse_academic_year

    registrations = course_registration.objects.filter(
        student_id=student,
        semester_id__semester_no=student.curr_semester_no,
    ).select_related("course_id")

    courses = []
    for reg in registrations:
        course = reg.course_id
        academic_year, _ = parse_academic_year(reg.session, reg.semester_type)
        # The student's own section instructor, else any offering (no section courses).
        offering = resolve_offering(student, course, academic_year, reg.semester_type) or \
            CourseInstructor.objects.filter(
                course_id=course,
                semester_type=reg.semester_type,
                year=academic_year,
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
    """Whether the student must fill feedback before seeing this term's result:
    it is their current semester, that semester is in 2026-27 or later, the
    form has something to fill, and they have not filled it. Every other term
    is never held back."""
    try:
        semester_no = int(semester_no)
    except (TypeError, ValueError):
        return False
    if semester_no != student.curr_semester_no:
        return False
    session, _ = _current_term(student)
    if not session or session < FEEDBACK_REQUIRED_FROM_SESSION:
        return False
    if FeedbackFilled.objects.filter(student=student, semester_no=semester_no).exists():
        return False
    if not FeedbackQuestion.objects.exists():
        return False
    return bool(feedback_courses(student))


def result_held_for_feedback(student):
    """Whether the student's current-semester result is declared and published
    to them, but held until they fill feedback. Such a student may fill the
    form outside its calendar window, so a missed window never locks a result
    away for good."""
    from applications.examination.api.views import _is_result_published_for
    from applications.examination.models import ResultAnnouncement

    if not feedback_pending(student, student.curr_semester_no):
        return False
    _, semester_type = _current_term(student)
    ann = ResultAnnouncement.objects.filter(
        batch=student.batch_id,
        semester=student.curr_semester_no,
        semester_type=semester_type,
        announced=True,
    ).first()
    return ann is not None and _is_result_published_for(ann, student.id_id)


FEEDBACK_REQUIRED = {
    "success": False,
    "require_feedback": True,
    "message": "Please submit your feedback form to access your results.",
}
