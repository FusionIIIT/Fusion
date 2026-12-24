"""How many scholars each faculty member supervises, counted from thesis proposals.

A scholar counts for the supervisor and for the co-supervisor of their latest
proposal, from the Dean's approval until the defence (or until they stop). They
are 'shared' when a second supervisor guides them, from here or outside, and
'single' otherwise. Proposals still being approved are counted apart.
"""
import datetime
from collections import defaultdict

from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from applications.academic_information.student_status import (
    exclude_locked, is_locked_status)
from applications.academic_procedures.external_supervisor import external_co_supervisor
from applications.globals.models import Faculty
from applications.globals.programme_scope import canonical_programme_name
from applications.programme_curriculum.hod import department_discipline

from .scholar_list import latest_proposals, reader_scope, thesis_scholars

LOAD_KEYS = ('pg_single', 'pg_shared', 'phd_single', 'phd_shared')


def current_scholars():
    """Thesis scholars still being guided: not defended and not stopped."""
    return exclude_locked(thesis_scholars()).exclude(
        defence__defence_date__lte=datetime.date.today(),
    ).select_related('id__user', 'batch_id__discipline')


def _guides(proposal):
    """The faculty ids guiding this proposal (one, or two with a co-supervisor)."""
    return {proposal.supervisor_id, proposal.co_supervisor_id} - {None}


def _load_key(student, proposal):
    level = 'phd' if canonical_programme_name(student.programme) == 'PhD' else 'pg'
    shared = len(_guides(proposal)) > 1 or external_co_supervisor(student, proposal)
    return f"{level}_{'shared' if shared else 'single'}"


def count_loads(students, proposals):
    """{faculty id: {pg_single, pg_shared, phd_single, phd_shared, awaiting}}"""
    loads = defaultdict(lambda: dict.fromkeys(LOAD_KEYS + ('awaiting',), 0))
    for student in students:
        proposal = proposals.get(student.pk)
        if proposal is None:
            continue
        key = _load_key(student, proposal) if proposal.status == 'dean_approved' else 'awaiting'
        for faculty_id in _guides(proposal):
            loads[faculty_id][key] += 1
    return loads


def load_besides(thesis):
    """The supervisor's approved load, leaving out the student of `thesis`."""
    students = current_scholars().exclude(pk=thesis.student_id)
    load = count_loads(students, latest_proposals(students))[thesis.supervisor_id]
    return {key: load[key] for key in LOAD_KEYS}


@api_view(['GET'])
@permission_classes([IsAuthenticated])
def supervisor_load(request):
    """GET /scholars/supervisor-load/ -> {scope, discipline, unrecorded, supervisors}

    An HOD sees the faculty of their department and anyone else guiding a
    scholar of their discipline, always with that person's whole load.
    `unrecorded` is how many scholars in view have no supervisor in Fusion.
    """
    scope, discipline, faculty_id = reader_scope(request.user)
    students = list(current_scholars())
    proposals = latest_proposals(current_scholars())
    loads = count_loads(students, proposals)

    def in_discipline(student):
        batch = student.batch_id
        return bool(batch and batch.discipline and batch.discipline.acronym == discipline)

    in_view = [s for s in students if scope != 'discipline' or in_discipline(s)]
    guiding_here = set()
    if scope == 'discipline':
        for student in in_view:
            if student.pk in proposals:
                guiding_here |= _guides(proposals[student.pk])

    disciplines = {}
    rows = []
    for faculty in Faculty.objects.select_related('id__user', 'id__department').order_by('pk'):
        info = faculty.id
        department = info.department.name if info.department else ''
        if department not in disciplines:
            disciplines[department] = department_discipline(department) or department
        if scope == 'own' and faculty.pk != faculty_id:
            continue
        if (scope == 'discipline' and disciplines[department] != discipline
                and faculty.pk not in guiding_here):
            continue
        # Someone who has left stays listed only while scholars are in their name.
        if faculty.pk not in loads and (
                is_locked_status(info.user_status) or not info.user.is_active):
            continue
        load = loads[faculty.pk]
        rows.append({
            'id': faculty.pk,
            'name': info.user.get_full_name() or faculty.pk,
            'discipline': disciplines[department],
            **load,
            'total': sum(load[key] for key in LOAD_KEYS),
        })
    rows.sort(key=lambda row: (-row['total'], -row['awaiting'], row['name']))
    return Response({
        'scope': scope,
        'discipline': discipline,
        'unrecorded': (0 if scope == 'own'
                       else sum(student.pk not in proposals for student in in_view)),
        'supervisors': rows,
    })
