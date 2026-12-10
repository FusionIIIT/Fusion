"""Ask students to submit (or resubmit) their profile through the popup.

    manage.py request_profile_update --programme UG --batch 2023 2024 [--by acadadmin]
    manage.py request_profile_update --programme PHD --batch 2020 2021 2022 2023 2024 2025 2026
    manage.py request_profile_update --programme PG --batch 2025 2026 [--dry-run]
    manage.py request_profile_update --export profiles.csv [--programme PG --batch 2025]
    manage.py request_profile_update --grant-chance 23BCS265 23BCS266 [--dry-run] [--by acadadmin]

Each PRESENT student of the group and batch gets one request; running it again
creates nothing new and leaves submissions as they are. A request holds the
gate and the two-chance counter; see api/profile_request.py.
"""
import csv

from django.contrib.auth.models import User
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from applications.academic_information.models import Student
from applications.academic_information.student_status import normalise_status, status_in_q
from applications.programme_curriculum.api.profile_request import PROGRAMME_GROUPS
from applications.programme_curriculum.models_student_management import (
    PhdStudentBatchUpload, StudentBatchUpload, StudentProfileRequest,
)

# digits Excel would turn into 1.23E+11 or round past 15 places
TEXT_FIELDS = {'aadhar_number', 'apaar_id', 'passport_number', 'bank_account_no', 'phone_number',
               'father_mobile', 'mother_mobile'}

EXPORT_FIELDS = [
    'category', 'date_of_birth', 'pwd', 'pwd_category', 'pwd_category_remarks',
    'aadhar_number', 'passport_number', 'personal_email',
    'apaar_id', 'hindi_name', 'minority', 'phone_number',
    'parent_email', 'father_occupation', 'mother_occupation', 'father_mobile',
    'mother_mobile', 'blood_group', 'blood_group_remarks', 'country', 'nationality',
    'income_group', 'income', 'state', 'address', 'resume_link',
    'bank_name', 'bank_account_no', 'ifsc_code',
]


class Command(BaseCommand):
    help = "Ask students to submit their profile (two chances), export the answers, or grant a chance."

    def add_arguments(self, parser):
        parser.add_argument('--programme', choices=sorted(PROGRAMME_GROUPS))
        parser.add_argument('--batch', nargs='+', type=int, default=[])
        parser.add_argument('--dry-run', action='store_true')
        parser.add_argument('--by', metavar='USERNAME',
                            help='who asked for the resubmission (kept on each request)')
        parser.add_argument('--export', metavar='PATH')
        parser.add_argument('--grant-chance', nargs='+', metavar='ROLL', default=[])

    def handle(self, *args, **opts):
        if opts['grant_chance']:
            return self._grant(opts['grant_chance'], opts['dry_run'], opts['by'])
        if opts['export']:
            return self._export(opts['export'], opts['programme'], opts['batch'])
        if not opts['programme'] or not opts['batch']:
            raise CommandError('Give --programme and --batch (or --export / --grant-chance).')
        by = None
        if opts['by']:
            by = User.objects.filter(username=opts['by']).first()
            if by is None:
                raise CommandError(f"No user named {opts['by']}.")
        self._request(opts['programme'], opts['batch'], opts['dry_run'], by)

    def _students(self, group, batches):
        qs = Student.objects.select_related('id').filter(
            status_in_q('id__', ['PRESENT']), programme__in=PROGRAMME_GROUPS[group])
        if batches:
            qs = qs.filter(batch__in=batches)
        return qs

    def _request(self, group, batches, dry_run, by=None):
        with transaction.atomic():
            for batch in batches:
                students = self._students(group, [batch])
                existing = set(StudentProfileRequest.objects.filter(
                    student__in=students).values_list('student_id', flat=True))
                new = [s for s in students if s.pk not in existing]
                if dry_run:
                    self.stdout.write(f'{group} {batch}: would create {len(new)}, '
                                      f'already requested {len(existing)}')
                    continue
                StudentProfileRequest.objects.bulk_create(
                    [StudentProfileRequest(student=s, requested_by=by) for s in new])
                self.stdout.write(f'{group} {batch}: created {len(new)}, '
                                  f'already requested {len(existing)}')

    def _grant(self, rolls, dry_run=False, by=None):
        for roll in rolls:
            request = (StudentProfileRequest.objects.select_related('student__id')
                       .filter(student_id=roll.strip().upper()).first())
            if request is None:
                self.stdout.write(f'{roll}: no profile request, skipped')
                continue
            if (normalise_status(request.student.id.user_status) or 'PRESENT') != 'PRESENT':
                self.stdout.write(f'{roll}: not a present student, skipped')
                continue
            if request.chances_left > 0:
                self.stdout.write(f'{roll}: still has {request.chances_left} chance(s), unchanged')
                continue
            if dry_run:
                self.stdout.write(f'{roll}: would get one more chance')
                continue
            request.max_submissions += 1
            request.save(update_fields=['max_submissions'])
            self.stdout.write(f'{roll}: one more chance given'
                              + (f' (by {by})' if by else ''))

    def _export(self, path, group, batches):
        requests = StudentProfileRequest.objects.select_related('student__id__user')
        if group:
            requests = requests.filter(student__programme__in=PROGRAMME_GROUPS[group])
        if batches:
            requests = requests.filter(student__batch__in=batches)
        header = (['roll_number', 'name', 'programme', 'batch', 'submissions',
                   'max_submissions', 'first_submitted_at', 'last_submitted_at']
                  + EXPORT_FIELDS)
        # utf-8-sig: Excel reads the Hindi names right only with the BOM
        with open(path, 'w', newline='', encoding='utf-8-sig') as fh:
            writer = csv.writer(fh)
            writer.writerow(header)
            count = 0
            for request in requests.order_by('student_id'):
                student = request.student
                user = student.id.user
                holder = (StudentBatchUpload.objects.filter(user=user).first()
                          or PhdStudentBatchUpload.objects.filter(user=user).first()
                          or request)
                writer.writerow(
                    [student.pk, user.get_full_name(), student.programme, student.batch,
                     request.submissions, request.max_submissions,
                     request.first_submitted_at or '', request.last_submitted_at or '']
                    + [_cell(field, getattr(holder, field, None)) for field in EXPORT_FIELDS])
                count += 1
        self.stdout.write(f'exported {count} rows to {path}')


def _cell(field, value):
    """One export cell as Excel should show it: long digit strings kept as
    text, and anything a student typed that Excel would run as a formula
    made plain text."""
    if value is None:
        return ''
    text = str(value)
    if field in TEXT_FIELDS and text.isdigit():
        return '="{}"'.format(text)
    if text[:1] in ('=', '+', '-', '@', '\t', '\r'):
        return "'" + text
    return text
