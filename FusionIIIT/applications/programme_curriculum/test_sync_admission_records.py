"""sync_admission_records: students from before Upcoming Batches get an
admission record built from their account, so the office manages them there."""
from datetime import date
from io import StringIO

from django.contrib.auth.models import User
from django.core.management import call_command
from django.test import TestCase

from applications.academic_information.models import Student
from applications.examination.models import Student_grades
from applications.globals.models import ExtraInfo
from applications.programme_curriculum.models import Course
from applications.programme_curriculum.models_student_management import (
    PhdStudentBatchUpload, StudentBatchUpload, StudentProfileRequest,
)
from applications.programme_curriculum.test_profile_request import make_student


def run(*args):
    out = StringIO()
    call_command('sync_admission_records', *args, stdout=out)
    return out.getvalue()


def record(roll):
    return StudentBatchUpload.objects.get(roll_number=roll)


class SyncAdmissionRecordsTests(TestCase):
    def grade(self, roll):
        course, _ = Course.objects.get_or_create(
            code='CS1001', defaults={'name': 'Programming', 'credit': 4})
        Student_grades.objects.create(course_id=course, semester=1, year=2023,
                                      roll_no=roll, grade='B', batch=2023)

    def test_present_student_gets_reported_record_from_account(self):
        student = make_student('23BCS101', sex='F', phone=9876543210,
                               address='12 Civil Lines, Jabalpur', dob=date(2005, 1, 1))
        Student.objects.filter(pk=student.pk).update(category='GEN', is_ews=True, is_pwd=True)
        self.assertIn('created 1', run())
        rec = record('23BCS101')
        self.assertEqual(
            (rec.name, rec.gender, rec.category, rec.pwd, rec.father_name, rec.mother_name),
            ('Asha Rao', 'Female', 'EWS', 'YES', 'Ravi Rao', 'Sita Rao'))
        self.assertEqual((rec.date_of_birth, rec.phone_number, rec.address),
                         (date(2005, 1, 1), '9876543210', '12 Civil Lines, Jabalpur'))
        self.assertEqual(
            (rec.branch, rec.year, rec.academic_year, rec.programme_type),
            ('Computer Science and Engineering', 2023, '2023-24', 'ug'))
        self.assertEqual(
            (rec.reported_status, rec.profile_completed, rec.password_email_sent, rec.source),
            ('REPORTED', True, True, 'account_sync'))
        self.assertEqual(rec.user, student.id.user)
        self.assertEqual(rec.institute_email, '23bcs101@iiitdmj.ac.in')

    def test_alumnus_reported_and_withdrawn_by_records(self):
        make_student('21BCS102', batch_year=2021)
        make_student('23BCS103')
        self.grade('23BCS103')
        never_joined = make_student('23BCS104')
        # locked statuses cannot be saved through the model, so set directly
        ExtraInfo.objects.filter(pk='21BCS102').update(user_status='ALUMNI')
        ExtraInfo.objects.filter(pk__in=['23BCS103', '23BCS104']).update(
            user_status=' withdrawn ')
        run()
        self.assertEqual(record('21BCS102').reported_status, 'REPORTED')
        # left after joining: withdrawn on the account, reported on admission
        self.assertEqual(record('23BCS103').reported_status, 'REPORTED')
        self.assertEqual(record('23BCS104').reported_status, 'WITHDRAWAL')
        # no flow runs: the login is left as it was
        self.assertTrue(User.objects.get(pk=never_joined.id.user.pk).is_active)

    def test_placeholders_left_blank(self):
        make_student('23BCS105', phone=9999999999, dob=date(1970, 1, 1))
        run()
        rec = record('23BCS105')
        self.assertIsNone(rec.date_of_birth)
        self.assertIsNone(rec.phone_number)

    def test_existing_records_skipped_and_rerun_creates_nothing(self):
        has_ug = make_student('25BCS106', batch_year=2025)
        StudentBatchUpload.objects.create(
            name='A', father_name='F', mother_name='M', gender='Male', category='GEN',
            address='X', branch='CSE', programme_type='ug', roll_number='25bcs106')
        phd = make_student('2021PCS107', programme='PhD', batch_year=2021)
        PhdStudentBatchUpload.objects.create(
            name='B', discipline='CSE', gender='Male', category='GEN', user=phd.id.user)
        make_student('23BCS108')
        out = run()
        self.assertIn('created 1', out)
        self.assertFalse(StudentBatchUpload.objects.filter(roll_number='25BCS106').exists())
        self.assertFalse(StudentBatchUpload.objects.filter(user=phd.id.user).exists())
        self.assertEqual(StudentBatchUpload.objects.filter(user=has_ug.id.user).count(), 0)
        self.assertIn('created 0', run())

    def test_submitted_request_copied_to_record(self):
        submitted = make_student('23BCS109')
        StudentProfileRequest.objects.create(
            student=submitted, submissions=1, aadhar_number='123456789012',
            bank_name='SBI', bank_account_no='123456789', ifsc_code='SBIN0001234',
            photo_blob=b'\x89PNG', photo_mime='image/png', pwd='YES',
            pwd_category='Locomotor Disability', category='SC',
            date_of_birth=date(2004, 3, 15), address='New address')
        pending = make_student('23BCS110')
        StudentProfileRequest.objects.create(student=pending, aadhar_number='999988887777')
        run()
        rec = record('23BCS109')
        self.assertEqual(
            (rec.aadhar_number, rec.bank_name, rec.bank_account_no, rec.ifsc_code),
            ('123456789012', 'SBI', '123456789', 'SBIN0001234'))
        self.assertEqual((bytes(rec.photo_blob), rec.photo_mime), (b'\x89PNG', 'image/png'))
        self.assertEqual((rec.pwd, rec.pwd_category, rec.category, rec.date_of_birth,
                          rec.address),
                         ('YES', 'Locomotor Disability', 'SC', date(2004, 3, 15),
                          'New address'))
        self.assertIsNone(record('23BCS110').aadhar_number)

    def test_dry_run_writes_nothing(self):
        make_student('23BCS111')
        out = run('--dry-run')
        self.assertIn('2023 REPORTED: 1', out)
        self.assertIn('would create 1', out)
        self.assertFalse(StudentBatchUpload.objects.exists())

    def test_batch_filter(self):
        make_student('23BCS112')
        make_student('24BCS113', batch_year=2024)
        run('--batch', '2024')
        self.assertEqual(list(StudentBatchUpload.objects.values_list('roll_number', flat=True)),
                         ['24BCS113'])

    def test_student_without_batch_skipped(self):
        student = make_student('23BCS114')
        Student.objects.filter(pk=student.pk).update(batch_id=None)
        out = run()
        self.assertIn('23BCS114', out)
        self.assertIn('no batch', out)
        self.assertFalse(StudentBatchUpload.objects.exists())

    def test_popup_not_forced_after_sync(self):
        from applications.programme_curriculum.api.profile_request import (
            request_needs_first_submit,
        )
        student = make_student('23BCS115')
        run()
        user = student.id.user
        self.assertFalse(StudentBatchUpload.objects.filter(
            user=user, profile_completed=False).exists())
        self.assertFalse(request_needs_first_submit(user))

    def test_office_edit_keeps_the_account_name_split(self):
        """Older accounts often hold the whole name in first_name; an edit
        that leaves the name alone must not re-split it."""
        from applications.programme_curriculum.api.account_sync import (
            sync_account_from_admission,
        )
        student = make_student('23BCS116')
        User.objects.filter(pk=student.id.user.pk).update(
            first_name='AABHASH BIJALWAN', last_name='')
        run()
        rec = record('23BCS116')
        self.assertEqual(rec.name, 'AABHASH BIJALWAN')
        sync_account_from_admission(rec)
        user = User.objects.get(pk=student.id.user.pk)
        self.assertEqual((user.first_name, user.last_name), ('AABHASH BIJALWAN', ''))
        # a real change still reaches the account
        rec.name = 'AABHASH KUMAR BIJALWAN'
        sync_account_from_admission(rec)
        user = User.objects.get(pk=student.id.user.pk)
        self.assertEqual(user.get_full_name(), 'AABHASH KUMAR BIJALWAN')
