"""Fill FeedbackResponse.level and .course_instructor on answers stored before
those were recorded, only where the value is certain.

Takes the model classes so the data migration (historical models) and the
tests (real models) run the same code.
"""
from applications.globals.programme_scope import (
    PROGRAMME_NAMES_BY_SCOPE, canonical_programme_name)

LEVELS = ("UG", "PG", "PHD")
_LEVEL_BY_PROGRAMME = {
    canonical_programme_name(name): scope
    for scope, names in PROGRAMME_NAMES_BY_SCOPE.items() for name in names
}


def _instructor_year(session, semester_type):
    """CourseInstructor.year for a term: Odd and Summer under the start year,
    Even under the end year (as examination's course_instructor_year)."""
    start = int(session.split("-")[0].strip())
    return start + 1 if semester_type == "Even Semester" else start


def _registrant_levels(course_registration, course_id, session, semester_type):
    levels = set()
    rows = course_registration.objects.filter(
        course_id_id=course_id, session=session, semester_type=semester_type,
    ).values_list("student_id__batch_id__curriculum__programme__category",
                  "student_id__programme")
    for category, programme in rows:
        level = (category or "").upper()
        if level not in LEVELS:
            level = _LEVEL_BY_PROGRAMME.get(canonical_programme_name(programme))
        levels.add(level)
    return levels


def backfill_feedback(FeedbackResponse, CourseInstructor, course_registration):
    """Returns how many rows got a level and how many got an offering."""
    filled = {"level": 0, "course_instructor": 0}

    terms = (FeedbackResponse.objects.filter(level__isnull=True)
             .values_list("course_id", "session", "semester_type").distinct())
    for course_id, session, semester_type in terms:
        levels = _registrant_levels(course_registration, course_id, session, semester_type)
        if len(levels) == 1 and None not in levels:
            filled["level"] += FeedbackResponse.objects.filter(
                level__isnull=True, course_id=course_id, session=session,
                semester_type=semester_type,
            ).update(level=levels.pop())

    terms = (FeedbackResponse.objects.filter(course_instructor__isnull=True)
             .values_list("course_id", "session", "semester_type").distinct())
    for course_id, session, semester_type in terms:
        try:
            year = _instructor_year(session, semester_type)
        except (ValueError, AttributeError):
            continue
        offerings = list(CourseInstructor.objects.filter(
            course_id_id=course_id, year=year, semester_type=semester_type,
        ).values_list("id", flat=True)[:2])
        if len(offerings) == 1:
            filled["course_instructor"] += FeedbackResponse.objects.filter(
                course_instructor__isnull=True, course_id=course_id, session=session,
                semester_type=semester_type,
            ).update(course_instructor_id=offerings[0])

    return filled
