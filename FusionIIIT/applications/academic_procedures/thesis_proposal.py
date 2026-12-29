"""The details on a thesis proposal: who may guide it, what must be filled in,
and what a change of supervisor does to the approvals.

Shared by the student's form and the academic office's Thesis Proposals page.
"""
from django.core.exceptions import ValidationError
from django.core.validators import validate_email

from applications.academic_procedures.external_supervisor import is_own_entry
from applications.academic_procedures.models import (
    CommitteeMember, ComprehensiveExam, OpenSeminar, ThesisProposal)
from applications.globals.models import Faculty

APPROVED = 'dean_approved'
RETURNED = 'returned_to_student'
WITH_SUPERVISOR = 'supervisor_pending'

EXTERNAL_FIELDS = ('external_name', 'external_email', 'external_discipline', 'external_institution')
LABELS = {
    'category': 'Category',
    'broad_area': 'Broad Area',
    'research_theme': 'Research Theme',
    'supervisor_id': 'Supervisor',
    'co_supervisor_id': 'Co-Supervisor',
    'external_name': 'External Co-Supervisor',
    'external_email': 'External Email',
    'external_discipline': 'External Discipline',
    'external_institution': 'External Institution',
}
REQUIRED = ('category', 'broad_area', 'research_theme', 'supervisor_id')
LOADS = ('pg_single', 'pg_shared', 'phd_single', 'phd_shared')


class InvalidDetails(ValueError):
    """The message is shown to whoever filled the form."""


def _text(value):
    return '' if value is None else str(value).strip()


def _check_lengths(details):
    for field, value in details.items():
        limit = (None if field in ('supervisor_id', 'co_supervisor_id')
                 else ThesisProposal._meta.get_field(field).max_length)
        if limit and len(value) > limit:
            raise InvalidDetails(f'{LABELS[field]} can have at most {limit} characters.')


def _check_external(student, details):
    filled = [field for field in EXTERNAL_FIELDS if details[field]]
    if not filled:
        return
    if is_own_entry(student, details['external_name'], details['external_email']):
        raise InvalidDetails(
            'The external co-supervisor cannot be you. Leave that section empty '
            'unless someone outside the institute guides your thesis.')
    if len(filled) < len(EXTERNAL_FIELDS):
        raise InvalidDetails('Give the name, email, discipline and institution of the '
                             'external co-supervisor, or leave all four empty.')
    try:
        validate_email(details['external_email'])
    except ValidationError:
        raise InvalidDetails('Enter a valid email address for the external co-supervisor.')


def _check_faculty(faculty_id, label):
    faculty = Faculty.objects.select_related('id__user').filter(pk=faculty_id).first()
    if faculty is None:
        raise InvalidDetails(f'Invalid {label}')
    if not faculty.id.user.is_active:
        raise InvalidDetails(f'Selected {label} is not an active faculty member')


def clean_details(student, data, current=None):
    """Every detail of the proposal, taken from `data` and checked.

    With `current`, a field missing from `data` keeps its value, and what is
    not changed is not checked again: an approved proposal may name a
    supervisor who has since retired.
    """
    details = {field: _text(data[field] if field in data else getattr(current, field, ''))
               for field in LABELS}
    details['co_supervisor_id'] = details['co_supervisor_id'] or None

    missing = [LABELS[field] for field in REQUIRED if not details[field]]
    if missing:
        raise InvalidDetails(f"Missing required field(s): {', '.join(missing)}")
    _check_lengths(details)

    changed = set(details) if current is None else set(changed_fields(current, details))
    categories = dict(ThesisProposal._meta.get_field('category').choices)
    if 'category' in changed and details['category'] not in categories:
        raise InvalidDetails('Choose Regular, Sponsored or External as the category.')
    if details['co_supervisor_id'] == details['supervisor_id']:
        raise InvalidDetails('Co-supervisor must be different from supervisor')
    if 'supervisor_id' in changed:
        _check_faculty(details['supervisor_id'], 'supervisor')
    if 'co_supervisor_id' in changed and details['co_supervisor_id']:
        _check_faculty(details['co_supervisor_id'], 'co-supervisor')
    if changed.intersection(EXTERNAL_FIELDS):
        _check_external(student, details)
    return details


def changed_fields(proposal, details):
    return [field for field in LABELS
            if _text(getattr(proposal, field)) != _text(details[field])]


def guides(proposal):
    """The faculty ids guiding it: the supervisor and any co-supervisor."""
    return {proposal.supervisor_id, proposal.co_supervisor_id} - {None}


def _names(faculty_ids):
    found = Faculty.objects.select_related('id__user').filter(pk__in=[i for i in faculty_ids if i])
    return {faculty.pk: faculty.id.user.get_full_name() or faculty.pk for faculty in found}


def describe_changes(proposal, details):
    """[{field, old, new}] in words, for the history and the notifications."""
    changed = changed_fields(proposal, details)
    people = [value for field in ('supervisor_id', 'co_supervisor_id')
              for value in (getattr(proposal, field), details[field])]
    names = _names(people)

    def shown(field, value):
        return names.get(value, value or '') if field.endswith('supervisor_id') else value or ''

    return [{'field': LABELS[field], 'old': shown(field, getattr(proposal, field)),
             'new': shown(field, details[field])} for field in changed]


def set_details(proposal, details):
    """Put `details` on the proposal, without saving it.

    When the guides change, the RPC and any examination still under way follow
    them. Returns the guides who are new to it.
    """
    before = guides(proposal)
    posts = (proposal.supervisor_id, proposal.co_supervisor_id)
    for field, value in details.items():
        setattr(proposal, field, value)
    after = guides(proposal)
    if before != after and proposal.committee.exists():
        proposal.committee.filter(member_id__in=before - after).delete()
        for faculty_id in after:
            CommitteeMember.objects.get_or_create(thesis=proposal, member_id=faculty_id)
    if posts != (proposal.supervisor_id, proposal.co_supervisor_id):
        for record in ongoing_examinations(proposal.student_id):
            record.update(supervisor_id=proposal.supervisor_id,
                          co_supervisor_id=proposal.co_supervisor_id)
    return after - before


def ongoing_examinations(student_id):
    """The student's comprehensive exam and open seminar, if not finished."""
    return (
        ComprehensiveExam.objects.filter(student_id=student_id)
        .exclude(status__in=['passed', 'failed_final']),
        OpenSeminar.objects.filter(student_id=student_id).exclude(status='satisfactory'),
    )


def restart_consent(proposal, supervisor_changed):
    """Send it to the supervisor, who with any co-supervisor consents afresh."""
    proposal.status = WITH_SUPERVISOR
    proposal.supervisor_consented = False
    proposal.co_supervisor_consented = False
    if supervisor_changed:
        # The load on the form is the supervisor's; the review page offers a new count.
        for field in LOADS:
            setattr(proposal, field, 0)
