"""Profile update requests: the gate and the two-chance counter for students
asked to submit, or resubmit, their profile through the first-login popup.

A student with an admission record keeps their details on it; one from the
batches before Upcoming Batches keeps them on the request itself.
"""
from applications.academic_information.student_status import normalise_status
from applications.programme_curriculum.models_student_management import (
    StudentProfileRequest,
)


def request_for_user(user):
    """The open request of a PRESENT student, or None."""
    if user is None or not getattr(user, 'is_authenticated', False):
        return None
    request = (StudentProfileRequest.objects
               .select_related('student__id')
               .filter(student__id__user=user).first())
    if request is None:
        return None
    if (normalise_status(request.student.id.user_status) or 'PRESENT') != 'PRESENT':
        return None
    return request


def request_needs_first_submit(user):
    """True while a requested student has not submitted even once."""
    request = request_for_user(user)
    return request is not None and request.submissions == 0
