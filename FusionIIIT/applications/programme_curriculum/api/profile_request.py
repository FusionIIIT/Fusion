"""Profile update requests: the gate and the two-chance counter for students
asked to submit, or resubmit, their profile through the first-login popup.

A student with an admission record keeps their details on it; one from the
batches before Upcoming Batches keeps them on the request itself.
"""
from datetime import date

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


# Student.programme spellings per group.
PROGRAMME_GROUPS = {
    'UG': {'B.Tech', 'B.Des'},
    'PG': {'M.Tech', 'M.Des'},
    'PHD': {'PhD', 'Ph.D'},
}

GENDER_BY_SEX = {'M': 'Male', 'F': 'Female', 'O': 'Other'}

# ExtraInfo.phone_no's default: an account that never had a number shows it
PLACEHOLDER_PHONE = 9999999999
# ExtraInfo.date_of_birth's default, likewise for a birth date never given
PLACEHOLDER_DOB = date(1970, 1, 1)
# a student's age, in years, that a birth date has to give
STUDENT_AGE_RANGE = (15, 70)


def years_before(day, years):
    """The same calendar day `years` years before `day` (29 Feb -> 28 Feb)."""
    try:
        return day.replace(year=day.year - years)
    except ValueError:
        return day.replace(year=day.year - years, day=28)


def plausible_birth_date(dob, today=None):
    """True when dob gives a student's age (15 to 70) and is not the default."""
    today = today or date.today()
    youngest, oldest = STUDENT_AGE_RANGE
    return (dob is not None and dob != PLACEHOLDER_DOB
            and years_before(today, oldest) <= dob <= years_before(today, youngest))


def programme_group(student):
    """'UG', 'PG' or 'PHD' for a student's programme; '' when unrecognised."""
    programme = (student.programme or '').strip()
    for group, names in PROGRAMME_GROUPS.items():
        if programme in names:
            return group
    return ''


def account_details(request):
    """A request student's details as their account has them: the read-only
    ones for a student with no admission record, and the category, date of
    birth, PWD, phone and address the popup pre-fills for every request
    student."""
    return student_account_details(request.student)


def student_account_details(student):
    """A student's admission details as their account has them, in the
    admission record's terms (gender as Male/Female, EWS as a category, PWD
    as YES/NO); placeholder phones and dates are left blank."""
    extra = student.id
    user = extra.user
    batch = student.batch_id
    discipline = batch.discipline.name if batch and batch.discipline_id else ''
    return {
        'roll_number': user.username,
        'name': (user.get_full_name() or '').strip(),
        'discipline': discipline,
        'specialization': student.specialization or '',
        'gender': GENDER_BY_SEX.get((extra.sex or '').strip().upper(), ''),
        # the account keeps EWS as GEN plus a flag; the form shows it as EWS
        'category': ('EWS' if student.is_ews and student.category == 'GEN'
                     else student.category or ''),
        'pwd': 'YES' if student.is_pwd else 'NO',
        'father_name': student.father_name or '',
        'mother_name': student.mother_name or '',
        # a default or impossible date is left for the student to give
        'date_of_birth': (extra.date_of_birth.isoformat()
                          if plausible_birth_date(extra.date_of_birth) else ''),
        'admission_mode': '',
        'account_phone': (str(extra.phone_no)
                          if extra.phone_no and extra.phone_no != PLACEHOLDER_PHONE else ''),
        'account_address': (extra.address or '').strip(),
    }
