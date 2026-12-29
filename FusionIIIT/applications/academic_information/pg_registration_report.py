"""Rows of the pre-registration report for a PG or PhD batch.

PG and PhD students never pre-register. They send course requests that the
office approves into course registrations, register the semester's thesis
slot, and submit a thesis proposal with their supervisor. So for those batches
the report reads those instead of pre-registration choices:

- Registered: a course registration or a pending/approved course request in
  the semester. A semester with no course slots (a thesis-only semester) counts
  the thesis registration instead.
- Course: one column per slot row, with the course chosen and whether it is
  still waiting for approval.
- Thesis and Supervisor: only for a semester that has a thesis slot.

Students withdrawn at admission are left out, as are (by the caller's query)
withdrawn or graduated students and those who dropped the semester.

Each row has the same positions as the UG report's rows (S. No., roll, name,
department, status, timestamp, slot, course) followed by thesis and supervisor,
so the status filter and the Excel writer work on both.
"""

THESIS_STATUS = {
    'verified': 'Registered',
    'pending': 'Registered, pending verification',
    'rejected': 'Rejected',
}

PROPOSAL_STATUS = {
    'supervisor_pending': 'Submitted, pending with supervisor',
    'hod_pending': 'Submitted, pending with HOD',
    'hod_rejected': 'Rejected by HOD, back with supervisor',
    'dean_pending': 'Submitted, pending with Dean',
    'dean_rejected': 'Rejected by Dean, back with HOD',
    'dean_approved': 'Approved by Dean',
    'returned_to_student': 'With student to correct and resubmit',
}

NOT_APPLICABLE = '-'


def is_pg_or_phd(batch):
    """Whether the batch's curriculum is a PG or PhD programme."""
    if batch.curriculum_id and batch.curriculum.programme_id:
        return (batch.curriculum.programme.category or '').upper() in ('PG', 'PHD')
    return (batch.name or '').startswith(('M.', 'PhD', 'Ph.D'))


def _admission_withdrawals():
    """Roll numbers withdrawn at admission (UG/PG and PhD admission lists)."""
    from applications.programme_curriculum.models_student_management import (
        PhdStudentBatchUpload,
        StudentBatchUpload,
    )
    rolls = set()
    for model in (StudentBatchUpload, PhdStudentBatchUpload):
        rolls.update(r.upper() for r in model.objects.filter(
            reported_status='WITHDRAWAL').exclude(roll_number__isnull=True)
            .values_list('roll_number', flat=True) if r)
    return rolls


def _when(moment):
    from django.utils import timezone
    if timezone.is_aware(moment):
        moment = timezone.localtime(moment)
    return moment.strftime('%Y-%m-%d %H:%M')


def _course(course):
    return f'{course.code}-{course.name}'


def _department(student):
    department = getattr(student.id, 'department', None)
    return department.name if department else ''


def pg_phd_rows(students, semester):
    """Report rows for ``students`` in ``semester`` (a curriculum Semester)."""
    from applications.academic_procedures.models import (
        PhDCourseRegistrationRequest,
        ThesisRegistration,
        ThesisProposal,
        course_registration,
    )
    from applications.programme_curriculum.models import CourseSlot, ThesisSlot

    slots = list(CourseSlot.objects.filter(semester=semester).order_by('name'))
    has_thesis = ThesisSlot.objects.filter(semester=semester).exists()
    rows = []
    withdrawn = _admission_withdrawals()

    for student in sorted(students, key=lambda s: s.id_id):
        if student.id_id.upper() in withdrawn:
            continue
        user = student.id.user
        name = f'{user.first_name} {user.last_name}'.strip()
        # Courses by slot: registered ones, then requests not yet registered.
        by_slot, times = {}, []
        registered = set()
        for reg in course_registration.objects.filter(
                student_id=student, semester_id=semester).select_related('course_id'):
            by_slot.setdefault(reg.course_slot_id_id, []).append(_course(reg.course_id))
            registered.add((reg.course_slot_id_id, reg.course_id_id))
        for req in PhDCourseRegistrationRequest.objects.filter(
                student=student, semester=semester, status__in=('Pending', 'Approved'),
        ).select_related('course').order_by('requested_at'):
            times.append(req.requested_at)
            if (req.course_slot_id, req.course_id) in registered:
                continue
            note = ('approval pending' if req.status == 'Pending'
                    else 'approved, not in registrations')
            by_slot.setdefault(req.course_slot_id, []).append(f'{_course(req.course)} ({note})')

        thesis = supervisor = NOT_APPLICABLE
        thesis_registered = False
        if has_thesis:
            reg = ThesisRegistration.objects.filter(student=student, semester=semester).first()
            thesis = THESIS_STATUS.get(reg.status, reg.status) if reg else 'Not registered'
            thesis_registered = bool(reg) and reg.status != 'rejected'
            if reg:
                times.append(reg.registered_on)
            proposal = ThesisProposal.objects.filter(student=student).order_by('-created_at').first()
            supervisor = (PROPOSAL_STATUS.get(proposal.status, proposal.status) if proposal
                          else 'Not registered')

        is_registered = bool(by_slot) if slots else thesis_registered
        base = [0, student.id_id, name, _department(student)]
        if not is_registered:
            rows.append(base + ['Not Registered', '', '', '', thesis, supervisor])
            continue

        timestamp = _when(min(times)) if times else ''
        slot_names = {slot.id: slot.name for slot in slots}
        for slot in slots:
            course = '; '.join(by_slot.get(slot.id, [])) or 'Not chosen'
            rows.append(base + ['Registered', timestamp, slot.name, course, thesis, supervisor])
        # Courses outside the semester's own slots (e.g. a backlog slot).
        for slot_id, courses in by_slot.items():
            if slot_id not in slot_names:
                rows.append(base + ['Registered', timestamp, '', '; '.join(courses),
                                    thesis, supervisor])
        if not slots:
            rows.append(base + ['Registered', timestamp, '', '', thesis, supervisor])
    return rows
