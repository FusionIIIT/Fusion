"""When a student owes course feedback.

Feedback is given once per term: a semester of the student's, in the latest
session they are registered for it (so a repeated semester is a new term), for
its regular Odd/Even courses. The functions take that semester as semester_no
and mean the current one without it; the form may be for the one before, for a
student already promoted (see feedback_semester in api/views.py). Summer courses are not part of course
feedback. Shared by the feedback form, which lists the courses and records the
submission, and by the result views, which hold back every result of that
semester (Summer too: its CPI includes the held term's grades) until the form
is filled. A promotion does not release a result: the semester before the
current one is held as well.

Feedback became a condition for results in 2026-27, so only results from that
academic year on are held: a result declared for an earlier year stays visible
even if its feedback was never filled.
"""
from collections import defaultdict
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


def current_term_registrations(student, semester_no=None):
    """(registrations, session, semester_type) of the student's term in the
    semester: their regular registrations in it, in the latest session they
    have one. Empty registrations and (None, None) if there are none."""
    regs = course_registration.objects.filter(
        student_id=student,
        semester_id__semester_no=semester_no or student.curr_semester_no,
        semester_type__in=REGULAR_SEMESTER_TYPES,
        session__regex=_SESSION_PATTERN,
    )
    latest = regs.order_by("-session").values_list("session", "semester_type").first()
    if not latest:
        return regs.none(), None, None
    session, semester_type = latest
    return regs.filter(session=session), session, semester_type


def feedback_filled(student, semester_no=None):
    """Whether the student has submitted feedback for the semester's term."""
    semester_no = semester_no or student.curr_semester_no
    _, session, _ = current_term_registrations(student, semester_no)
    if session is None:
        return False
    return FeedbackFilled.objects.filter(
        student=student, semester_no=semester_no, session=session,
    ).exists()


def feedback_courses(student, semester_no=None):
    """The courses of the semester's term that have an instructor to give feedback on,
    each with that instructor, as the feedback form lists them. Project work
    graded in numbers (PBI, BTP) is not taught, so it is left out even when a
    faculty member is assigned to submit its grades."""
    from applications.academic_information.models import resolve_offering
    from applications.examination.api.views import course_instructor_year, graded_in_numbers

    registrations, _, _ = current_term_registrations(student, semester_no)
    courses = []
    seen = set()
    for reg in registrations.select_related("course_id"):
        course = reg.course_id
        if course.id in seen or graded_in_numbers(course.code):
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
    semester: it is their current semester or the one before, its term is in
    2026-27 or later, the form has something to fill, and they have not filled
    it. This holds every result of the semester, Summer included, because a
    Summer result's CPI counts the held term's grades. Older semesters are
    never held."""
    try:
        semester_no = int(semester_no)
    except (TypeError, ValueError):
        return False
    if semester_no not in (student.curr_semester_no, student.curr_semester_no - 1):
        return False
    _, session, _ = current_term_registrations(student, semester_no)
    if session is None or (_session_start_year(session)
                           < _session_start_year(FEEDBACK_REQUIRED_FROM_SESSION)):
        return False
    if feedback_filled(student, semester_no):
        return False
    if not FeedbackQuestion.objects.exists():
        return False
    return bool(feedback_courses(student, semester_no))


def result_held_for_feedback(student, semester_no):
    """Whether a result of the student's semester (the term's own or its
    Summer) is declared and published to them, but held until they fill
    feedback. Such a student may fill the form outside its calendar window, so
    a missed window never locks a result away."""
    from applications.examination.api.views import _is_result_published_for
    from applications.examination.models import ResultAnnouncement

    _, _, semester_type = current_term_registrations(student, semester_no)
    if not feedback_pending(student, semester_no):
        return False
    announcements = ResultAnnouncement.objects.filter(
        batch=student.batch_id,
        semester=semester_no,
        semester_type__in=(semester_type, SUMMER),
        announced=True,
    )
    return any(_is_result_published_for(ann, student.id_id) for ann in announcements)


SECTION_LABELS = {
    "attendance": "Attendance",
    "contents": "Course Contents",
    "instructor": "Course Instructor",
    "tutorial": "Tutorials",
    "lab": "Lab Instructor",
}


def level_category(student):
    """'UG', 'PG' or 'PHD' for the student (the programme_scope categories),
    from their programme's category, else from the programme name; None if
    neither says."""
    from applications.globals.programme_scope import (
        PROGRAMME_NAMES_BY_SCOPE, canonical_programme_name)
    try:
        category = (student.batch_id.curriculum.programme.category or "").upper()
    except AttributeError:
        category = ""
    if category in PROGRAMME_NAMES_BY_SCOPE:
        return category
    name = canonical_programme_name(student.programme)
    return next((scope for scope, names in PROGRAMME_NAMES_BY_SCOPE.items()
                 if name in {canonical_programme_name(n) for n in names}), None)


def feedback_catalog():
    """The questions and options, loaded once for checking many answers:
    {"sections": {question_id: section}, "valid": {(option_id, question_id)},
    "required": {section: [question_id with options]}}."""
    sections = dict(FeedbackQuestion.objects.values_list("id", "section"))
    valid = set(FeedbackOption.objects.values_list("id", "question_id"))
    with_options = {question_id for _, question_id in valid}
    required = defaultdict(list)
    for question_id, section in sections.items():
        if question_id in with_options:
            required[section].append(question_id)
    return {"sections": sections, "valid": valid, "required": dict(required)}


def clean_answers(responses, catalog=None):
    """The answers worth keeping from a posted list: known questions only, an
    option only if it (still) belongs to that question, one answer per question."""
    catalog = catalog or feedback_catalog()
    cleaned = {}
    for r in responses or []:
        try:
            question_id = int(r.get("question_id"))
        except (AttributeError, TypeError, ValueError):
            continue
        if question_id not in catalog["sections"]:
            continue
        try:
            option_id = int(r.get("option_id")) if r.get("option_id") is not None else None
        except (TypeError, ValueError):
            option_id = None
        if option_id is not None and (option_id, question_id) not in catalog["valid"]:
            option_id = None
        text = str(r.get("text_answer") or "").strip()
        if option_id is None and not text:
            continue
        cleaned[question_id] = {"question_id": question_id, "option_id": option_id,
                                "text_answer": text}
    return list(cleaned.values())


def missing_sections(answers, has_lab, catalog=None):
    """Labels of the sections whose required questions (those with options)
    are not all answered with an option: attendance, contents and instructor
    always, lab too while the course is marked as having one."""
    catalog = catalog or feedback_catalog()
    sections = REQUIRED_SECTIONS + (("lab",) if has_lab else ())
    answered = {a["question_id"] for a in answers if a.get("option_id") is not None}
    return [SECTION_LABELS[section] for section in sections
            if any(q not in answered for q in catalog["required"].get(section, ()))]


def missing_feedback(courses, drafts_by_course, catalog=None):
    """Codes of the listed ``courses`` without a complete saved draft. A draft
    is checked against the questions as they are now (an option deleted since
    it was saved no longer counts)."""
    catalog = catalog or feedback_catalog()
    missing = []
    for c in courses:
        draft = drafts_by_course.get(c["course_id"])
        if draft is None or missing_sections(
                clean_answers(draft.answers, catalog), draft.has_lab, catalog):
            missing.append(c["code"])
    return missing


FEEDBACK_REQUIRED = {
    "success": False,
    "require_feedback": True,
    "message": "Please submit your feedback form to access your results.",
}
