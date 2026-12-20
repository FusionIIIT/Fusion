"""Who may read course feedback, and the counts they see.

Answers never carry the student. Each reader sees a slice of them, decided by
the role they are acting in:

- acadadmin, studentacadadmin, Dean Academic, Director: every course;
- an HOD: courses taught by faculty of their department (by section, for a
  sectioned course), plus answers of those courses not tied to a section;
- Acad UG / Acad PG / Acad Ph.D.: answers given by students of that level.

No group is hidden for being small: a course answered by one student shows
that student's (anonymous) answers to everyone in scope.
"""
from collections import defaultdict
from dataclasses import dataclass, field

from django.db.models import Count, Exists, OuterRef, Q

from applications.academic_procedures.feedback_backfill import instructor_year
from applications.academic_procedures.models import FeedbackQuestion, FeedbackResponse
from applications.globals.decorators import active_designation
from applications.globals.models import DepartmentInfo
from applications.globals.programme_scope import SCOPE_BY_ROLE
from applications.programme_curriculum.hod import (
    _acronyms_by_key, department_discipline, hod_role_discipline)
from applications.programme_curriculum.models import CourseInstructor

ALL_COURSE_ROLES = ("acadadmin", "studentacadadmin", "dean academic", "director")
SECTION_ORDER = ("contents", "instructor", "attendance", "tutorial", "lab")
_TERM_RANK = {"Odd Semester": 0, "Even Semester": 1, "Summer Semester": 2}


@dataclass(frozen=True)
class ReportScope:
    kind: str  # "all", "hod" or "level"
    disciplines: frozenset = field(default_factory=frozenset)
    levels: frozenset = field(default_factory=frozenset)


def report_scope(user):
    """The slice of feedback `user` may read in their acting role, or None."""
    role = active_designation(user)
    if not role:
        return None
    if role in ALL_COURSE_ROLES:
        return ReportScope("all")
    discipline = hod_role_discipline(role)
    if discipline is not None:
        # Only the post they are acting in, not every HOD post they hold.
        return ReportScope("hod", disciplines=frozenset({discipline}))
    for name, level in SCOPE_BY_ROLE.items():
        if role == name.lower():
            return ReportScope("level", levels=frozenset({level}))
    return None


UNSECTIONED = Q(section_label__isnull=True) | Q(section_label="")


def shared_offerings(offerings):
    """`offerings` plus every other unsectioned offering of the same course and
    term as an unsectioned one in it: co-teachers of one class share its
    answers, which are stored against whichever offering the form picked."""
    siblings = CourseInstructor.objects.filter(UNSECTIONED).filter(Exists(
        offerings.filter(UNSECTIONED).filter(
            course_id=OuterRef("course_id"), year=OuterRef("year"),
            semester_type=OuterRef("semester_type"))))
    return CourseInstructor.objects.filter(
        Q(id__in=offerings.values("id")) | Q(id__in=siblings.values("id")))


def _hod_offerings(scope, session=None, semester_type=None):
    by_key = _acronyms_by_key()
    departments = [name for name in DepartmentInfo.objects.values_list("name", flat=True)
                   if department_discipline(name, by_key) in scope.disciplines]
    offerings = CourseInstructor.objects.filter(
        instructor_id__id__department__name__in=departments)
    if session:
        offerings = offerings.filter(year=instructor_year(session, semester_type),
                                     semester_type=semester_type)
    return shared_offerings(offerings)


def scoped_responses(scope, session=None, semester_type=None):
    """FeedbackResponse rows `scope` may read, in one term if given."""
    responses = FeedbackResponse.objects.all()
    if session:
        responses = responses.filter(session=session, semester_type=semester_type)
    if scope.kind == "level":
        return responses.filter(level__in=scope.levels)
    if scope.kind == "hod":
        offerings = _hod_offerings(scope, session, semester_type)
        return responses.filter(
            Q(course_instructor__in=offerings)
            | Q(course_instructor__isnull=True, course_id__in=offerings.values("course_id")))
    return responses


def _instructor_name(offering):
    user = offering.instructor_id.id.user
    return f"{user.first_name} {user.last_name}".strip()


def course_rows(scope, session, semester_type):
    """One row per course answered in the term, split per section for a
    sectioned course: {course_id, code, name, instructor, section,
    course_instructor_id} where course_instructor_id is None for the whole
    course and "none" for answers not tied to a section."""
    responses = scoped_responses(scope, session, semester_type)
    answered = dict(responses.values_list("course_id", "course__code").distinct())
    if not answered:
        return []
    names = dict(responses.values_list("course_id", "course__name").distinct())
    unsectioned = set(responses.filter(course_instructor__isnull=True)
                      .values_list("course_id", flat=True).distinct())
    offerings = defaultdict(list)
    for offering in (CourseInstructor.objects
                     .filter(course_id__in=answered,
                             year=instructor_year(session, semester_type),
                             semester_type=semester_type)
                     .select_related("instructor_id__id__user")
                     .order_by("section_label", "id")):
        offerings[offering.course_id_id].append(offering)
    in_scope = (set(_hod_offerings(scope, session, semester_type).values_list("id", flat=True))
                if scope.kind == "hod" else None)

    rows = []
    for course_id, code in sorted(answered.items(), key=lambda kv: kv[1]):
        base = {"course_id": course_id, "code": code, "name": names[course_id]}
        course_offerings = offerings[course_id]
        if len(course_offerings) > 1 and any(o.section_label for o in course_offerings):
            for o in course_offerings:
                if in_scope is not None and o.id not in in_scope:
                    continue
                rows.append({**base, "instructor": _instructor_name(o),
                             "section": o.section_label or "", "course_instructor_id": o.id})
            if course_id in unsectioned:
                rows.append({**base, "instructor": "Section not recorded", "section": "",
                             "course_instructor_id": "none"})
        else:
            shown = [o for o in course_offerings if in_scope is None or o.id in in_scope]
            instructors = []
            for o in shown or course_offerings:
                name = _instructor_name(o)
                if name and name not in instructors:
                    instructors.append(name)
            rows.append({**base, "instructor": ", ".join(instructors), "section": "",
                         "course_instructor_id": None})
    return rows


def _questions(sections=None):
    questions = FeedbackQuestion.objects.prefetch_related("options").order_by("order", "id")
    if sections:
        questions = questions.filter(section__in=sections)
    rank = {s: i for i, s in enumerate(SECTION_ORDER)}
    return sorted(questions, key=lambda q: (rank.get(q.section, len(rank)), q.order, q.id))


def _aggregate(responses):
    """Option counts and comments keyed by (course_id, course_instructor_id)."""
    counts = defaultdict(lambda: defaultdict(int))
    for row in (responses.filter(option__isnull=False)
                .values("course_id", "course_instructor_id", "question_id", "option_id")
                .annotate(n=Count("id")).order_by()):
        key = (row["course_id"], row["course_instructor_id"])
        counts[key][(row["question_id"], row["option_id"])] += row["n"]
    comments = defaultdict(list)
    for course_id, offering_id, question_id, text in (
            responses.filter(option__isnull=True).exclude(text_answer="")
            .values_list("course_id", "course_instructor_id", "question_id", "text_answer")
            .order_by("id")):
        comments[(course_id, offering_id)].append((question_id, text))
    return counts, comments


def _build(questions, counts, comments):
    """{respondents, sections} from merged counts {(question, option): n} and
    comments [(question, text)]. A section appears only if it was answered."""
    texts = defaultdict(list)
    for question_id, text in comments:
        texts[question_id].append(text)
    # Alphabetical, not in submission order: one student's comments must not
    # line up across questions and courses.
    for listed in texts.values():
        listed.sort(key=str.casefold)
    sections, respondents = [], 0
    for question in questions:
        options = list(question.options.all())
        q_counts = {o.text: counts.get((question.id, o.id), 0) for o in options}
        if options:
            respondents = max(respondents, sum(q_counts.values()))
        entry = {"question_id": question.id, "text": question.text,
                 "counts": q_counts, "comments": texts.get(question.id, [])}
        if not sections or sections[-1]["section"] != question.section:
            sections.append({"section": question.section, "questions": [], "_answered": False})
        sections[-1]["questions"].append(entry)
        if any(q_counts.values()) or entry["comments"]:
            sections[-1]["_answered"] = True
    return {
        "respondents": respondents,
        "sections": [{"section": s["section"], "questions": s["questions"]}
                     for s in sections if s.pop("_answered")],
    }


def _merge(groups, keys):
    counts, comments = defaultdict(int), []
    for key in keys:
        for pair, n in groups[0].get(key, {}).items():
            counts[pair] += n
        comments.extend(groups[1].get(key, []))
    return counts, comments


def course_stats(responses, sections=None):
    """Counts and comments over `responses`: {"respondents": int, "sections":
    [{"section", "questions": [{"question_id", "text", "counts", "comments"}]}]}."""
    groups = _aggregate(responses)
    keys = set(groups[0]) | set(groups[1])
    return _build(_questions(sections), *_merge(groups, keys))


def _row_keys(row, keys):
    if row["course_instructor_id"] is None:
        return [k for k in keys if k[0] == row["course_id"]]
    offering = None if row["course_instructor_id"] == "none" else row["course_instructor_id"]
    return [k for k in keys if k == (row["course_id"], offering)]


def term_report(scope, session, semester_type):
    """Every course_rows row of the term with its "stats" (as course_stats)."""
    groups = _aggregate(scoped_responses(scope, session, semester_type))
    keys = set(groups[0]) | set(groups[1])
    questions = _questions()
    return [{**row, "stats": _build(questions, *_merge(groups, _row_keys(row, keys)))}
            for row in course_rows(scope, session, semester_type)]


def feedback_terms_for(responses):
    """Distinct [{session, semester_type}] of `responses`, newest first."""
    def key(term):
        session, semester_type = term
        try:
            start = int(session.split("-")[0])
        except (AttributeError, ValueError):
            start = -1
        return (start, _TERM_RANK.get(semester_type, -1))
    terms = set(responses.values_list("session", "semester_type").distinct())
    return [{"session": s, "semester_type": t}
            for s, t in sorted(terms, key=key, reverse=True)]


def stats_allowed(scope, session, semester_type, course_id, course_instructor=None):
    """Whether `scope` may read this course of the term, and for an HOD this
    section of it (one taught by their department)."""
    if not any(row["course_id"] == course_id
               for row in course_rows(scope, session, semester_type)):
        return False
    if scope.kind != "hod" or course_instructor in (None, "", "none"):
        return True
    return _hod_offerings(scope, session, semester_type).filter(
        id=course_instructor, course_id=course_id).exists()
