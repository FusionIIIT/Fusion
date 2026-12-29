"""The thesis scholars a faculty member, an HOD, the Dean or the office may see.

A scholar is any PhD student, and a PG student who has reached thesis work.
Who is listed depends on the role the reader is acting in:

- Dean Academic, acadadmin: every scholar;
- an HOD: scholars of that HOD's discipline;
- any other faculty member: scholars they supervise or co-supervise.

The supervisor comes from the scholar's latest ThesisProposal, which the student
creates on the Thesis Proposal page.
"""
import datetime
from typing import NamedTuple, Optional

from django.db.models import Exists, OuterRef, Q
from django.shortcuts import get_object_or_404
from rest_framework import status
from rest_framework.decorators import api_view, permission_classes
from rest_framework.exceptions import PermissionDenied
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from applications.academic_information.models import Student
from applications.academic_information.student_status import is_locked_status, status_label
from applications.academic_procedures.external_supervisor import external_co_supervisor
from applications.academic_procedures.models import (
    ScholarDefence, ThesisRegistration, ThesisProposal)
from applications.globals.decorators import active_designation, role_required
from applications.globals.models import Faculty
from applications.globals.programme_scope import (
    PROGRAMME_NAMES_BY_SCOPE, STUDENT_CATEGORY_PATH, canonical_programme_name)
from applications.programme_curriculum.hod import hod_role_discipline

ALL_SCHOLAR_ROLES = ('dean academic', 'acadadmin')

# The PG thesis starts in semester 3; one allotted earlier shows up through
# its registration.
PG_THESIS_SEMESTER = 3

# A date further ahead than this is a typing mistake, not a plan.
FURTHEST_DEFENCE = datetime.timedelta(days=366)

ONGOING = 'Ongoing'
SUBMITTED = 'Thesis submitted'
APPROVED_FOR_DEFENCE = 'Approved for defence'
DEFENCE_SCHEDULED = 'Defence scheduled'
DEFENDED = 'Defended'

PROPOSAL_LABELS = {
    'supervisor_pending': 'Awaiting supervisor',
    'hod_pending': 'Awaiting HOD',
    'hod_rejected': 'Sent back by HOD',
    'hod_approved': 'Awaiting Dean',
    'dean_pending': 'Awaiting Dean',
    'dean_rejected': 'Sent back by Dean',
    'dean_approved': 'Approved',
    'returned_to_student': 'With student to correct',
}


def _programme_q(category):
    return (Q(**{STUDENT_CATEGORY_PATH: category})
            | Q(programme__in=PROGRAMME_NAMES_BY_SCOPE[category]))


def thesis_scholars():
    """Every PhD student, and every PG student who has reached thesis work."""
    registered = ThesisRegistration.objects.filter(student=OuterRef('pk'))
    proposed = ThesisProposal.objects.filter(student=OuterRef('pk'))
    return Student.objects.annotate(
        _thesis_registered=Exists(registered), _thesis_proposed=Exists(proposed),
    ).filter(
        _programme_q('PHD')
        | (_programme_q('PG') & (Q(curr_semester_no__gte=PG_THESIS_SEMESTER)
                                 | Q(_thesis_registered=True) | Q(_thesis_proposed=True))))


def latest_proposals(students):
    """Each student's latest thesis proposal, keyed by roll number."""
    proposals = (ThesisProposal.objects.filter(student__in=students.values('pk'))
              .select_related('supervisor__id__user', 'co_supervisor__id__user',
                              'submission', 'pg_submission')
              .order_by('created_at', 'id'))
    return {proposal.student_id: proposal for proposal in proposals}


def academic_year(date):
    """'2025-26' for any date from July 2025 to June 2026."""
    start = date.year if date.month >= 7 else date.year - 1
    return f'{start}-{(start + 1) % 100:02d}'


def scholar_status(user_status, proposal, defence_date, today):
    """Where the scholar stands, furthest stage first."""
    if is_locked_status(user_status):
        return status_label(user_status)
    if defence_date:
        return DEFENDED if defence_date <= today else DEFENCE_SCHEDULED
    submission = getattr(proposal, 'submission', None)
    if submission is not None:
        return (APPROVED_FOR_DEFENCE if submission.status == 'approved_for_defense'
                else SUBMITTED)
    if getattr(proposal, 'pg_submission', None) is not None:
        return SUBMITTED
    return ONGOING


def _name(faculty):
    return faculty.id.user.get_full_name() or faculty.id_id


def scholar_row(student, proposal, today, faculty_id=None):
    info = student.id
    batch = student.batch_id
    discipline = batch.discipline if batch else None
    defence = getattr(student, 'defence', None)
    defence_date = defence.defence_date if defence else None
    programme = canonical_programme_name(student.programme)
    return {
        'roll_no': info.id,
        'name': info.user.get_full_name() or info.id,
        'programme': programme,
        'discipline': discipline.acronym if discipline else '',
        'admission_year': batch.year if batch else student.batch,
        'semester': student.curr_semester_no,
        'supervisor': _name(proposal.supervisor) if proposal else None,
        'co_supervisor': _name(proposal.co_supervisor) if proposal and proposal.co_supervisor else None,
        'external_co_supervisor': (external_co_supervisor(student, proposal) or None) if proposal else None,
        'my_role': (None if not (proposal and faculty_id)
                    else 'Supervisor' if proposal.supervisor_id == faculty_id
                    else 'Co-supervisor'),
        'research_theme': proposal.research_theme if proposal else '',
        'proposal_status': PROPOSAL_LABELS.get(proposal.status, proposal.status) if proposal else None,
        'status': scholar_status(info.user_status, proposal, defence_date, today),
        'defence_date': defence_date.isoformat() if defence_date else None,
        'defence_year': academic_year(defence_date) if defence_date else None,
        'locked': is_locked_status(info.user_status),
    }


class ReaderScope(NamedTuple):
    """Whose scholars someone may see: 'all', one 'discipline' or their 'own'."""
    name: str
    discipline: Optional[str] = None
    faculty_id: Optional[str] = None


def reader_scope(user):
    """The scope of the role `user` is acting in; PermissionDenied if none."""
    role = active_designation(user)
    if role in ALL_SCHOLAR_ROLES:
        return ReaderScope('all')
    # Only the HOD post they are acting in, not every post they hold.
    discipline = hod_role_discipline(role)
    if discipline is not None:
        return ReaderScope('discipline', discipline=discipline)
    faculty_id = Faculty.objects.filter(id__user=user).values_list('pk', flat=True).first()
    if faculty_id is None:
        raise PermissionDenied('Only faculty, HODs, the Dean and the academic office '
                               'can see thesis scholars.')
    return ReaderScope('own', faculty_id=faculty_id)


def visible_scholars(scope):
    """(scholars, {roll number: latest proposal}) for a ReaderScope."""
    students = thesis_scholars().select_related('id__user', 'batch_id__discipline', 'defence')
    if scope.name == 'discipline':
        students = students.filter(batch_id__discipline__acronym=scope.discipline)
    elif scope.name == 'own':
        guided = Q(supervisor_id=scope.faculty_id) | Q(co_supervisor_id=scope.faculty_id)
        students = students.filter(
            pk__in=ThesisProposal.objects.filter(guided).values('student_id'))
    proposals = latest_proposals(students)
    if scope.name == 'own':
        # Not those they supervised on an earlier proposal only.
        students = students.filter(pk__in=[
            roll for roll, proposal in proposals.items()
            if scope.faculty_id in (proposal.supervisor_id, proposal.co_supervisor_id)])
    return students, proposals


@api_view(['GET'])
@permission_classes([IsAuthenticated])
def scholar_list(request):
    """GET /scholars/ -> {scope, discipline, scholars} for the acting role."""
    scope = reader_scope(request.user)
    students, proposals = visible_scholars(scope)
    today = datetime.date.today()
    return Response({
        'scope': scope.name,
        'discipline': scope.discipline,
        'scholars': [scholar_row(student, proposals.get(student.pk), today, scope.faculty_id)
                     for student in students.order_by('pk')],
    })


@api_view(['POST'])
@permission_classes([IsAuthenticated])
@role_required(['acadadmin'])
def set_defence_date(request, roll_no):
    """POST /acadadmin/scholars/<roll_no>/defence-date/ {defence_date}

    An empty date removes the recorded one. A stopped student (alumni,
    withdrawn, ...) is refused by the record lock, like any other change.
    """
    student = get_object_or_404(
        thesis_scholars().select_related('id__user', 'batch_id__discipline'), pk=roll_no)
    today = datetime.date.today()
    raw = request.data.get('defence_date')
    if raw in (None, ''):
        recorded = ScholarDefence.objects.filter(student=student).first()
        if recorded:
            recorded.delete()
    else:
        try:
            defence_date = datetime.datetime.strptime(str(raw), '%Y-%m-%d').date()
        except ValueError:
            return Response({'error': 'Enter the date of defence as YYYY-MM-DD.'},
                            status=status.HTTP_400_BAD_REQUEST)
        admitted = student.batch_id.year if student.batch_id else student.batch
        if defence_date.year < admitted:
            return Response({'error': f'{roll_no} was admitted in {admitted}; the date of '
                                      f'defence cannot be before that.'},
                            status=status.HTTP_400_BAD_REQUEST)
        if defence_date > today + FURTHEST_DEFENCE:
            return Response({'error': 'The date of defence cannot be more than a year ahead.'},
                            status=status.HTTP_400_BAD_REQUEST)
        ScholarDefence.objects.update_or_create(
            student=student,
            defaults={'defence_date': defence_date, 'recorded_by': request.user})

    student = Student.objects.select_related(
        'id__user', 'batch_id__discipline', 'defence').get(pk=student.pk)
    proposal = latest_proposals(Student.objects.filter(pk=student.pk)).get(student.pk)
    return Response(scholar_row(student, proposal, today))
