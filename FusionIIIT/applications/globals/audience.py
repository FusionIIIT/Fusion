"""Who an announcement or a calendar event is for: an audience type and its
targets, any number of them (ids, or UG / PG / PHD for a programme)."""
from django.contrib.auth.models import User

from applications.globals.models import DepartmentInfo, Designation
from applications.globals.programme_scope import STUDENT_CATEGORY_PATH
from applications.programme_curriculum.models import Batch

PROGRAMMES = ('UG', 'PG', 'PHD')

# type: (what one target is called, its model, how a user matches)
_TYPES = {
    'role': ('role', Designation, 'current_designation__designation__in'),
    'programme': ('programme', None, 'extrainfo__student__' + STUDENT_CATEGORY_PATH + '__in'),
    'batch': ('batch', Batch, 'extrainfo__student__batch_id__in'),
    'department': ('department', DepartmentInfo, 'extrainfo__department__in'),
    'individual': ('user', User, 'pk__in'),
}


def clean_targets(audience_type, targets):
    """The targets without repeats; ValueError if none is given or one does not
    exist. Everyone has none."""
    if audience_type == 'all':
        return []
    if audience_type not in _TYPES:
        raise ValueError('Please choose an audience.')
    noun, model, _ = _TYPES[audience_type]
    if not isinstance(targets, list) or not targets:
        raise ValueError(f'Please select at least one {noun}.')
    if model is None:
        cleaned = {str(target).upper() for target in targets}
        known = set(PROGRAMMES)
    else:
        try:
            cleaned = {int(target) for target in targets}
        except (TypeError, ValueError):
            raise ValueError(f'Please select a valid {noun}.')
        known = set(model.objects.filter(pk__in=cleaned).values_list('pk', flat=True))
    if cleaned - known:
        raise ValueError(f'Please select a valid {noun}.')
    return sorted(cleaned)


def audience_users(audience_type, targets):
    """The users in the audience, each once."""
    if audience_type == 'all':
        return User.objects.all()
    return User.objects.filter(**{_TYPES[audience_type][2]: targets}).distinct()


def target_role_names(audience_type, targets):
    """Tagged on the notification, so it is shown under these roles."""
    if audience_type != 'role':
        return None
    return list(Designation.objects.filter(pk__in=targets).order_by('name')
                .values_list('name', flat=True))
