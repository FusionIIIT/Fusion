"""Give every UG student who has no admission record one built from their
account, so the batches from before Upcoming Batches are managed there too.

    python manage.py sync_admission_records [--batch 2021 2022 ...] [--dry-run]

The rows are written with bulk_create, so no save hook or signal runs: the
status flows (login creation, password email, withdrawal) are not started.
A student who already has a record is skipped, so it is safe to run again.
"""
from collections import Counter

from django.core.management.base import BaseCommand
from django.db import transaction

from applications.academic_information.models import Student
from applications.academic_information.student_status import (
    has_academic_records, normalise_status,
)
from applications.programme_curriculum.api.profile_request import (
    programme_group, student_account_details,
)
from applications.programme_curriculum.models_student_management import (
    PhdStudentBatchUpload, StudentBatchUpload, StudentProfileRequest,
)

# What a submitted profile request holds, copied onto the new record.
REQUEST_FIELDS = (
    'category', 'date_of_birth', 'pwd', 'pwd_category', 'pwd_category_remarks',
    'aadhar_number', 'passport_number', 'personal_email',
    'apaar_id', 'hindi_name', 'minority', 'phone_number',
    'parent_email', 'father_occupation', 'mother_occupation', 'father_mobile',
    'mother_mobile', 'blood_group', 'blood_group_remarks', 'country',
    'nationality', 'income_group', 'income', 'state', 'address', 'resume_link',
    'bank_name', 'bank_account_no', 'ifsc_code',
    'photo_blob', 'photo_mime', 'signature_blob', 'signature_mime',
)


class Command(BaseCommand):
    help = "Create admission records (Upcoming Batches) for UG students who have none."

    def add_arguments(self, parser):
        parser.add_argument('--batch', nargs='+', type=int,
                            help='Only these batch years (default: all)')
        parser.add_argument('--dry-run', action='store_true',
                            help='Report what would be created, write nothing')

    def handle(self, *args, **options):
        taken_rolls, taken_users = _existing_records()
        students = (Student.objects
                    .select_related('id__user', 'batch_id__discipline')
                    .order_by('batch', 'id_id'))
        if options['batch']:
            students = students.filter(batch__in=options['batch'])
        requests = {r.student_id: r for r in
                    StudentProfileRequest.objects.filter(submissions__gt=0)}

        records, skipped, counts = [], [], Counter()
        for student in students:
            extra = student.id
            roll = str(extra.id).upper()
            if roll in taken_rolls or extra.user_id in taken_users:
                continue
            if programme_group(student) != 'UG':
                skipped.append((roll, 'not UG ({})'.format(student.programme)))
                continue
            if not student.batch_id_id or not student.batch_id.discipline_id:
                skipped.append((roll, 'no batch'))
                continue
            rec = _record_for(student, roll, requests.get(student.pk))
            records.append(rec)
            counts[(rec.year, rec.reported_status)] += 1

        for (year, status), n in sorted(counts.items()):
            self.stdout.write('{} {}: {}'.format(year, status, n))
        for roll, why in skipped:
            self.stdout.write('skipped {}: {}'.format(roll, why))
        if options['dry_run']:
            self.stdout.write('would create {}'.format(len(records)))
            return
        with transaction.atomic():
            StudentBatchUpload.objects.bulk_create(records, batch_size=500)
        self.stdout.write('created {}'.format(len(records)))


def _existing_records():
    """Roll numbers (upper case) and user ids that already have a record."""
    rolls, users = set(), set()
    for model in (StudentBatchUpload, PhdStudentBatchUpload):
        for roll, user_id in model.objects.values_list('roll_number', 'user_id'):
            if roll:
                rolls.add(roll.strip().upper())
            if user_id:
                users.add(user_id)
    return rolls, users


def _reported_status(student, roll):
    """Withdrawn students who joined (registrations or grades) were withdrawn
    later, which leaves the admission record reported, as the Student Status
    page does; those who never joined are admission withdrawals."""
    status = normalise_status(student.id.user_status) or 'PRESENT'
    if status == 'WITHDRAWN' and not has_academic_records(roll):
        return 'WITHDRAWAL'
    return 'REPORTED'


def _record_for(student, roll, request=None):
    details = student_account_details(student)
    year = student.batch
    rec = StudentBatchUpload(
        roll_number=roll,
        institute_email='{}@iiitdmj.ac.in'.format(roll.lower()),
        name=details['name'],
        gender=details['gender'],
        category=details['category'],
        pwd=details['pwd'],
        father_name=details['father_name'],
        mother_name=details['mother_name'],
        date_of_birth=details['date_of_birth'] or None,
        address=details['account_address'],
        phone_number=details['account_phone'] or None,
        branch=student.batch_id.discipline.name,
        programme_type='ug',
        year=year,
        academic_year='{}-{:02d}'.format(year, (year + 1) % 100),
        reported_status=_reported_status(student, roll),
        profile_completed=True,
        password_email_sent=True,
        source='account_sync',
        user=student.id.user,
    )
    if request is not None:
        for field in REQUEST_FIELDS:
            value = getattr(request, field)
            if value not in (None, ''):
                setattr(rec, field, value)
    return rec
