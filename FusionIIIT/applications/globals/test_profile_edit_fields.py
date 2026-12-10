"""The profile edit (PUT /api/profile_update/ with "profilesubmit") changes
only the fields a person may change about themselves: never their gender,
status, user type or title; a student's date of birth, address and phone
only while no admission record or profile request holds them."""
from datetime import date

from django.contrib.auth.models import User
from django.test import TestCase
from rest_framework.test import APIClient

from applications.academic_information.status_test_utils import (
    make_staff, make_student, token_for,
)
from applications.globals.models import ExtraInfo
from applications.programme_curriculum.models_student_management import (
    StudentBatchUpload, StudentProfileRequest,
)

URL = '/api/profile_update/'
CONTACT = {'date_of_birth': '2003-04-05', 'address': 'New address', 'phone_no': 9123456789}


class ProfileEditFieldsTests(TestCase):
    def put(self, user, fields):
        client = APIClient()
        client.credentials(HTTP_AUTHORIZATION='Token ' + token_for(user))
        return client.put(URL, {'profilesubmit': fields}, format='json')

    def test_student_without_record_edits_bio_and_contact(self):
        student = make_student('21BCS101')
        response = self.put(student.id.user, {'about_me': 'Hello', **CONTACT})
        self.assertEqual(response.status_code, 200, response.content)
        extra = ExtraInfo.objects.get(pk=student.pk)
        self.assertEqual(extra.about_me, 'Hello')
        self.assertEqual(extra.date_of_birth, date(2003, 4, 5))
        self.assertEqual(extra.address, 'New address')
        self.assertEqual(extra.phone_no, 9123456789)

    def test_nobody_changes_gender_status_type_or_title(self):
        student = make_student('21BCS102')
        for field, value in (('sex', 'F'), ('user_status', 'NEW'),
                             ('user_type', 'faculty'), ('title', 'Dr.'), ('id', 'X')):
            response = self.put(student.id.user, {field: value})
            self.assertEqual(response.status_code, 400, (field, response.content))
            self.assertIn(field, response.json()['error'])
        extra = ExtraInfo.objects.get(pk=student.pk)
        self.assertEqual((extra.sex, extra.user_status, extra.user_type),
                         ('M', 'PRESENT', 'student'))

    def test_student_with_admission_record_edits_only_bio(self):
        student = make_student('25BCS103')
        StudentBatchUpload.objects.create(
            name='A B', father_name='F', mother_name='M', gender='Male',
            category='GEN', address='X', branch='CSE', programme_type='ug',
            roll_number='25BCS103', user=student.id.user)
        refused = self.put(student.id.user, {'date_of_birth': '2003-04-05'})
        self.assertEqual(refused.status_code, 400)
        ok = self.put(student.id.user, {'about_me': 'Hi'})
        self.assertEqual(ok.status_code, 200, ok.content)

    def test_student_with_profile_request_edits_only_bio(self):
        student = make_student('23BCS104')
        StudentProfileRequest.objects.create(student=student)
        for field, value in CONTACT.items():
            self.assertEqual(self.put(student.id.user, {field: value}).status_code, 400)
        self.assertEqual(self.put(student.id.user, {'about_me': 'Hi'}).status_code, 200)

    def test_staff_edit_their_own_contact_details(self):
        make_staff('staff105')
        user = User.objects.get(username='staff105')
        response = self.put(user, {'about_me': 'Office', **CONTACT})
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(ExtraInfo.objects.get(user=user).date_of_birth, date(2003, 4, 5))
        self.assertEqual(self.put(user, {'sex': 'F'}).status_code, 400)
        self.assertEqual(self.put(user, {'user_type': 'faculty'}).status_code, 400)
