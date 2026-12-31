"""Which students of a term have submitted course feedback.

Only whether and when a student submitted, never what they answered: the
answers are stored without the student.
"""
from collections import defaultdict

from django.utils import timezone

from applications.academic_information.models import Student
from applications.academic_procedures.feedback import level_category
from applications.academic_procedures.feedback_backfill import instructor_year
from applications.academic_procedures.models import FeedbackFilled, course_registration
from applications.programme_curriculum.models import CourseInstructor

SUBMITTED = "submitted"
PENDING = "pending"
# None of the student's courses is on the form (no instructor, or project work
# graded in numbers), so it is empty.
NOT_NEEDED = "not_needed"


def _local_iso(moment):
    if timezone.is_aware(moment):
        moment = timezone.localtime(moment)
    return moment.isoformat(timespec="minutes")


def student_statuses(scope, session, semester_type):
    """One row per student registered in the term that `scope` (a ReportScope of
    kind "all" or "level") covers, ordered by roll number."""
    from applications.examination.api.views import graded_in_numbers

    courses = defaultdict(lambda: defaultdict(set))  # student -> semester -> courses
    for student_id, semester_no, course_id in (
            course_registration.objects
            .filter(session=session, semester_type=semester_type)
            .exclude(student_id__id__user_status__iexact="WITHDRAWN")
            .values_list("student_id", "semester_id__semester_no", "course_id")):
        courses[student_id][semester_no].add(course_id)

    # The same courses as feedback_courses puts on the form.
    taught = {
        course_id for course_id, code in CourseInstructor.objects.filter(
            year=instructor_year(session, semester_type), semester_type=semester_type,
        ).values_list("course_id", "course_id__code")
        if not graded_in_numbers(code)}
    filled = {
        (student_id, semester_no): filled_at
        for student_id, semester_no, filled_at in FeedbackFilled.objects
        .filter(session=session).values_list("student_id", "semester_no", "filled_at")}

    students = (Student.objects
                .filter(pk__in=course_registration.objects.filter(
                    session=session, semester_type=semester_type).values("student_id"))
                .select_related("id__user", "batch_id__discipline",
                                "batch_id__curriculum__programme")
                .order_by("pk"))
    rows = []
    for student in students:
        semesters = courses.get(student.pk)
        level = level_category(student)
        if not semesters or (scope.kind == "level" and level not in scope.levels):
            continue
        # The form is for the student's current semester. Once they have moved
        # on, that was the highest one they registered for in the term.
        current = student.curr_semester_no
        semester_no = current if current in semesters else max(semesters)
        filled_at = filled.get((student.pk, semester_no))
        if filled_at:
            status = SUBMITTED
        elif semesters[semester_no] & taught:
            status = PENDING
        else:
            status = NOT_NEEDED
        user = student.id.user
        batch = student.batch_id
        rows.append({
            "roll_no": student.pk,
            "name": f"{user.first_name} {user.last_name}".strip(),
            "level": level,
            "programme": student.programme,
            "discipline": batch.discipline.acronym if batch and batch.discipline else "",
            "batch": student.batch,
            "semester": semester_no,
            "status": status,
            "submitted_at": _local_iso(filled_at) if filled_at else None,
        })
    return rows
