"""The academic office's Thesis Proposals page.

- Edit corrects one proposal. An approved one stays approved, even with a new
  supervisor; before that, a new supervisor or co-supervisor has to consent.
- Allow resubmission hands proposals back to their students, who correct them
  on their own form; the approvals then start again.
- Delete removes a proposal nothing depends on, so the student can start afresh.

Each action needs a reason and is kept in ThesisProposalHistory.
"""
from django.contrib.auth.models import User
from django.db import transaction
from django.db.models import Exists, OuterRef
from django.shortcuts import get_object_or_404
from rest_framework import status
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from applications.academic_information.student_status import is_locked_status, status_label
from applications.academic_procedures import thesis_proposal as rules
from applications.academic_procedures.models import (
    ComprehensiveExam, ComprehensiveExamAttempt, OpenSeminar, OpenSeminarAttempt,
    PGThesisSubmission, ProgressSeminarEntry, ThesisCommitteeChangeRequest, ThesisProposal,
    ThesisProposalChangeRequest, ThesisProposalHistory, ThesisRegistration, ThesisSubmission)
from applications.globals.decorators import role_required
from applications.globals.programme_scope import canonical_programme_name
from applications.notifications_extension.bulk import notify_many

from .scholar_list import PROPOSAL_LABELS
from .supervisor_load import load_besides

MODULE = 'Thesis Proposal'
REASON_LIMIT = ThesisProposalHistory._meta.get_field('reason').max_length

_SAME = {'thesis': OuterRef('pk')}
# What is built on a proposal, in the words of the message that refuses.
DEPENDENTS = {
    'registered': ('thesis registration',
                   ThesisRegistration.objects.filter(thesis_proposal=OuterRef('pk'))),
    'has_seminar': ('progress seminar', ProgressSeminarEntry.objects.filter(**_SAME)),
    'has_submission': ('thesis submission', ThesisSubmission.objects.filter(**_SAME)),
    'has_pg_submission': ('thesis submission', PGThesisSubmission.objects.filter(**_SAME)),
    'has_change_request': ('change request',
                           ThesisProposalChangeRequest.objects.filter(**_SAME)),
    'has_rpc_request': ('RPC change request',
                        ThesisCommitteeChangeRequest.objects.filter(**_SAME)),
    # These two belong to the student, and use the RPC of the proposal.
    'has_exam': ('comprehensive examination in progress',
                 ComprehensiveExam.objects.filter(student=OuterRef('student'))
                 .exclude(status__in=['passed', 'failed_final'])),
    'has_open_seminar': ('open seminar in progress',
                         OpenSeminar.objects.filter(student=OuterRef('student'))
                         .exclude(status='satisfactory')),
}


def _proposals():
    return ThesisProposal.objects.annotate(
        **{f'_{key}': Exists(found) for key, (_, found) in DEPENDENTS.items()}
    ).select_related('student__id__user', 'student__batch_id__discipline',
                     'supervisor__id__user', 'co_supervisor__id__user')


def _dependent(proposal):
    """What is built on it ('thesis registration'), or None."""
    return next((name for key, (name, _) in DEPENDENTS.items()
                 if getattr(proposal, f'_{key}')), None)


def _stopped(proposal):
    value = proposal.student.id.user_status
    return f'The student is {status_label(value).lower()}.' if is_locked_status(value) else None


def resubmission_refusal(proposal):
    if _stopped(proposal):
        return _stopped(proposal)
    if proposal.status == rules.RETURNED:
        return 'Already open for the student to correct.'
    dependent = _dependent(proposal)
    return f'Already has a {dependent}. Use Edit instead.' if dependent else None


def deletion_refusal(proposal):
    if _stopped(proposal):
        return _stopped(proposal)
    if proposal.status == rules.APPROVED:
        return 'Approved by the Dean. Use Edit instead.'
    dependent = _dependent(proposal)
    return f'Already has a {dependent}. Use Edit instead.' if dependent else None


def _name(faculty):
    return (faculty.id.user.get_full_name() or faculty.pk) if faculty else ''


def proposal_row(proposal):
    student = proposal.student
    batch = student.batch_id
    return {
        'id': proposal.id,
        'roll_no': student.pk,
        'name': student.id.user.get_full_name() or student.pk,
        'programme': canonical_programme_name(student.programme),
        'discipline': batch.discipline.acronym if batch and batch.discipline else '',
        'admission_year': batch.year if batch else student.batch,
        **{field: getattr(proposal, field) or '' for field in rules.LABELS},
        'supervisor': _name(proposal.supervisor),
        'co_supervisor': _name(proposal.co_supervisor),
        'status': proposal.status,
        'status_label': PROPOSAL_LABELS.get(proposal.status, proposal.status),
        'submitted_on': proposal.created_at.date().isoformat(),
        'updated_on': proposal.updated_at.date().isoformat(),
        'locked': bool(_stopped(proposal)),
        'resubmission_refusal': resubmission_refusal(proposal),
        'deletion_refusal': deletion_refusal(proposal),
    }


def _refuse(message, code=status.HTTP_400_BAD_REQUEST):
    return Response({'error': message}, status=code)


def _reason(request):
    reason = str(request.data.get('reason') or '').strip()
    if not reason:
        raise rules.InvalidDetails('Give the reason.')
    if len(reason) > REASON_LIMIT:
        raise rules.InvalidDetails(f'The reason can have at most {REASON_LIMIT} characters.')
    return reason


def _for_update(**lookup):
    """Locked, so a supervisor's or the Dean's step cannot land in between."""
    return _proposals().select_for_update(of=('self',)).filter(**lookup).order_by('pk')


def _tell(sender, usernames, verb, description):
    notify_many(sender, User.objects.filter(username__in=usernames, is_active=True),
                verb, description, url='', module=MODULE)


@api_view(['GET'])
@permission_classes([IsAuthenticated])
@role_required(['acadadmin'])
def thesis_proposals(request):
    """GET /acadadmin/thesis-proposals/ -> {proposals}: each student's latest."""
    latest = {}
    for proposal in _proposals().order_by('created_at', 'id'):
        latest[proposal.student_id] = proposal
    return Response({'proposals': [proposal_row(latest[roll]) for roll in sorted(latest)]})


def _supervisor_change_refusal(proposal):
    """Why the guides cannot change just now: someone is deciding on them."""
    if proposal.change_requests.filter(
            status__in=['pending_consents', 'hod_pending', 'dean_pending']).exists():
        return ("The student's own request to change the proposal is still being decided. "
                'The supervisors can be changed after that.')
    student = proposal.student_id
    if (ComprehensiveExamAttempt.objects.filter(exam__student=student, status='rpc_pending').exists()
            or OpenSeminarAttempt.objects.filter(
                open_seminar__student=student, status='rpc_pending').exists()
            or ProgressSeminarEntry.objects.filter(thesis=proposal, status='rpc_pending').exists()):
        return ('The RPC is reviewing an examination or a seminar of this student. '
                'The supervisors can be changed after that.')
    return None


@api_view(['PATCH', 'DELETE'])
@permission_classes([IsAuthenticated])
@role_required(['acadadmin'])
def thesis_proposal(request, pk):
    """PATCH {reason, <fields to change>} or DELETE {reason} one proposal."""
    try:
        reason = _reason(request)
        with transaction.atomic():
            proposal = get_object_or_404(_for_update(pk=pk))
            if request.method == 'DELETE':
                return _delete(request, proposal, reason)
            return _edit(request, proposal, reason)
    except rules.InvalidDetails as e:
        return _refuse(str(e))


def _edit(request, proposal, reason):
    if _stopped(proposal):
        return _refuse(_stopped(proposal))
    details = rules.clean_details(proposal.student, request.data, current=proposal)
    changes = rules.describe_changes(proposal, details)
    if not changes:
        return _refuse('Nothing was changed.')
    changed = rules.changed_fields(proposal, details)
    supervisor_changed = 'supervisor_id' in changed
    guides_changed = supervisor_changed or 'co_supervisor_id' in changed
    if guides_changed and _supervisor_change_refusal(proposal):
        return _refuse(_supervisor_change_refusal(proposal))

    before = rules.guides(proposal)
    was = proposal.status
    new_guides = rules.set_details(proposal, details)
    message = 'Saved.'
    if proposal.status == rules.APPROVED:
        if supervisor_changed:
            for field, count in load_besides(proposal).items():
                setattr(proposal, field, count)
        if guides_changed:
            message = 'Saved. The proposal stays approved.'
            members = proposal.committee.count()
            if 0 < members < 3:
                message += (f' The RPC now has {members} members and needs 3; the supervisor '
                            'can propose more.')
    elif proposal.status != rules.RETURNED and guides_changed:
        if new_guides or supervisor_changed:
            rules.restart_consent(proposal, supervisor_changed)
            message = 'Saved. It is now with the supervisor for consent.'
        else:
            proposal.co_supervisor_consented = False
    proposal.save()
    if proposal.status != was:
        changes.append({'field': 'Status', 'old': PROPOSAL_LABELS.get(was, was),
                        'new': PROPOSAL_LABELS[proposal.status]})
    ThesisProposalHistory.objects.create(
        student=proposal.student, proposal=proposal, action='edited', reason=reason,
        changes=changes, done_by=request.user)

    student = proposal.student.id.user.get_full_name() or proposal.student_id
    fields = ', '.join(change['field'] for change in changes)
    _tell(request.user, {proposal.student.id.user.username} | before | rules.guides(proposal),
          'Thesis proposal changed by the academic office',
          f"The academic office changed {student}'s thesis proposal ({fields}). Reason: {reason}")
    if guides_changed and proposal.status == rules.WITH_SUPERVISOR:
        _tell(request.user, rules.guides(proposal), 'New thesis proposal awaiting your review',
              f"{student}'s thesis proposal needs your consent.")
    return Response({'message': message, 'proposal': proposal_row(_proposals().get(pk=proposal.pk))})


def _delete(request, proposal, reason):
    refusal = deletion_refusal(proposal)
    if refusal:
        return _refuse(refusal)
    student = proposal.student
    name = student.id.user.get_full_name() or student.pk
    row = proposal_row(proposal)
    shown = {**row, 'supervisor_id': row['supervisor'], 'co_supervisor_id': row['co_supervisor']}
    ThesisProposalHistory.objects.create(
        student=student, action='deleted', reason=reason, done_by=request.user,
        changes=[{'field': label, 'old': shown[field], 'new': ''}
                 for field, label in rules.LABELS.items() if shown[field]])
    told = {student.id.user.username} | rules.guides(proposal)
    proposal.delete()
    _tell(request.user, told, 'Thesis proposal deleted by the academic office',
          f"The academic office deleted {name}'s thesis proposal. Reason: {reason}")
    return Response({'message': 'Deleted. The student can submit a new proposal.'})


@api_view(['POST'])
@permission_classes([IsAuthenticated])
@role_required(['acadadmin'])
def allow_resubmission(request):
    """POST {ids, reason} -> {allowed: [rows], refused: [{roll_no, reason}]}

    Those that cannot be handed back are named; the others still are.
    """
    ids = request.data.get('ids')
    if not isinstance(ids, list) or not ids or not all(type(i) is int for i in ids):
        return _refuse('Select at least one student.')
    try:
        reason = _reason(request)
    except rules.InvalidDetails as e:
        return _refuse(str(e))

    allowed, refused = [], []
    with transaction.atomic():
        for proposal in _for_update(pk__in=ids):
            refusal = resubmission_refusal(proposal)
            if refusal:
                refused.append({'roll_no': proposal.student_id, 'reason': refusal})
                continue
            was = proposal.status
            proposal.status = rules.RETURNED
            proposal.supervisor_consented = False
            proposal.co_supervisor_consented = False
            proposal.save()
            ThesisProposalHistory.objects.create(
                student=proposal.student, proposal=proposal, action='resubmission_allowed',
                reason=reason, done_by=request.user,
                changes=[{'field': 'Status', 'old': PROPOSAL_LABELS.get(was, was),
                          'new': PROPOSAL_LABELS[rules.RETURNED]}])
            allowed.append(proposal.pk)
        students = ThesisProposal.objects.filter(pk__in=allowed)
        _tell(request.user, students.values('student__id__user__username'),
              'Correct your thesis proposal and submit it again',
              f'The academic office opened your thesis proposal for correction. Reason: {reason}')
    rows = {p.pk: proposal_row(p) for p in _proposals().filter(pk__in=allowed)}
    return Response({'allowed': [rows[pk] for pk in allowed], 'refused': refused})


@api_view(['GET'])
@permission_classes([IsAuthenticated])
@role_required(['acadadmin'])
def thesis_proposal_history(request):
    """GET /acadadmin/thesis-proposals/history/ -> {history}, newest first."""
    records = ThesisProposalHistory.objects.select_related('student__id__user', 'done_by')
    return Response({'history': [{
        'id': record.id,
        'done_at': record.done_at.isoformat(),
        'roll_no': record.student_id,
        'name': record.student.id.user.get_full_name() or record.student_id,
        'action': record.get_action_display(),
        'changes': record.changes,
        'reason': record.reason,
        'done_by': ((record.done_by.get_full_name() or record.done_by.username)
                    if record.done_by else ''),
    } for record in records]})
