"""Profile update requests: students made to submit (or resubmit) their
profile through the first-login popup, with two chances."""
from datetime import date, timedelta

from django.contrib.auth.models import User
from django.db import IntegrityError, transaction
from django.test import TestCase

from applications.academic_information.models import Student
from applications.globals.models import ExtraInfo
from applications.programme_curriculum.models import (
    Batch, Curriculum, Discipline, Programme,
)
from applications.programme_curriculum.models_student_management import (
    StudentProfileRequest,
)


def make_student(roll, programme='B.Tech', batch_year=2023, status='PRESENT',
                 sex='M', phone=None, address='', dob=date(2005, 1, 1)):
    """A student account as the batches before Upcoming Batches have it."""
    category = {'B.Tech': 'UG', 'B.Des': 'UG', 'M.Tech': 'PG',
                'M.Des': 'PG'}.get(programme, 'PHD')
    prog, _ = Programme.objects.get_or_create(
        category=category, name=f'Test {programme}',
        defaults={'programme_begin_year': 2020})
    discipline, _ = Discipline.objects.get_or_create(
        name='Computer Science and Engineering', defaults={'acronym': 'CSE'})
    curriculum, _ = Curriculum.objects.get_or_create(
        programme=prog, name=f'{programme} curriculum',
        defaults={'no_of_semester': 8})
    batch, _ = Batch.objects.get_or_create(
        name=programme, discipline=discipline, year=batch_year,
        defaults={'curriculum': curriculum})
    user = User.objects.create_user(
        username=roll, password='pw', first_name='Asha', last_name='Rao')
    extra = ExtraInfo.objects.create(
        id=roll, user=user, user_type='student', sex=sex, user_status=status,
        phone_no=phone, address=address, date_of_birth=dob)
    return Student.objects.create(
        id=extra, programme=programme, batch=batch_year, batch_id=batch,
        category='OBC', father_name='Ravi Rao', mother_name='Sita Rao',
        curr_semester_no=7)


class ProfileRequestModelTests(TestCase):
    def test_chances_left_counts_down(self):
        request = StudentProfileRequest.objects.create(
            student=make_student('23BCS901'))
        self.assertEqual(request.chances_left, 2)
        request.submissions = 1
        self.assertEqual(request.chances_left, 1)
        request.submissions = 2
        self.assertEqual(request.chances_left, 0)
        request.submissions = 3
        self.assertEqual(request.chances_left, 0)

    def test_one_request_per_student(self):
        student = make_student('23BCS902')
        StudentProfileRequest.objects.create(student=student)
        with self.assertRaises(IntegrityError), transaction.atomic():
            StudentProfileRequest.objects.create(student=student)


class GateTests(TestCase):
    """auth/me holds a requested student at the popup until their first submit."""

    def me(self, student):
        from rest_framework.authtoken.models import Token
        from rest_framework.test import APIClient
        client = APIClient()
        token, _ = Token.objects.get_or_create(user=student.id.user)
        client.credentials(HTTP_AUTHORIZATION='Token ' + token.key)
        response = client.get('/api/auth/me')
        self.assertEqual(response.status_code, 200, response.content)
        return response.json()

    def test_request_with_no_submission_forces_popup(self):
        student = make_student('23BCS911')
        StudentProfileRequest.objects.create(student=student)
        self.assertTrue(self.me(student)['must_complete_profile'])

    def test_completed_admission_record_with_new_request_forces_popup(self):
        from applications.programme_curriculum.models_student_management import (
            StudentBatchUpload,
        )
        student = make_student('25MCS912', programme='M.Tech', batch_year=2025)
        StudentBatchUpload.objects.create(
            name='Asha Rao', father_name='F', mother_name='M', gender='Female',
            category='GEN', address='Somewhere', branch='CSE', programme_type='pg',
            roll_number='25MCS912', user=student.id.user, profile_completed=True)
        StudentProfileRequest.objects.create(student=student)
        self.assertTrue(self.me(student)['must_complete_profile'])

    def test_after_first_submit_popup_not_forced(self):
        student = make_student('23BCS913')
        StudentProfileRequest.objects.create(student=student, submissions=1)
        self.assertFalse(self.me(student)['must_complete_profile'])

    def test_alumnus_with_request_not_forced(self):
        student = make_student('23BCS914')
        StudentProfileRequest.objects.create(student=student)
        ExtraInfo.objects.filter(pk=student.pk).update(user_status='ALUMNI')
        self.assertFalse(self.me(student)['must_complete_profile'])


GET_URL = "/programme_curriculum/api/student/profile_completion/"
SUBMIT_URL = "/programme_curriculum/api/student/profile_completion/submit/"
UPDATE_URL = "/programme_curriculum/api/student/profile_update/"
IMAGE_URL = "/programme_curriculum/api/student/profile_image/"


def _payload(**overrides):
    from applications.programme_curriculum.test_student_profile import _valid_payload
    # request students also confirm their category and date of birth
    return _valid_payload(**{"category": "OBC", "date_of_birth": "2005-01-01",
                             "pwd": "NO", **overrides})


class RequestEndpointTests(TestCase):
    def setUp(self):
        from rest_framework.authtoken.models import Token
        from applications.programme_curriculum.models_student_management import (
            StudentBatchUpload,
        )
        self.ug = make_student('23BCS921', sex='F', phone=9876543210,
                               address='Old address, Jabalpur')
        self.ug_request = StudentProfileRequest.objects.create(student=self.ug)
        self.pg = make_student('25MCS922', programme='M.Tech', batch_year=2025)
        self.pg_record = StudentBatchUpload.objects.create(
            name='Asha Rao', father_name='Ravi Rao', mother_name='Sita Rao',
            gender='Male', category='OBC', address='PG address',
            branch='Computer Science and Engineering', programme_type='pg',
            roll_number='25MCS922', user=self.pg.id.user, profile_completed=True)
        self.pg_request = StudentProfileRequest.objects.create(student=self.pg)
        self.tokens = {s.pk: Token.objects.create(user=s.id.user).key
                       for s in (self.ug, self.pg)}

    def auth(self, student):
        return {"HTTP_AUTHORIZATION": "Token " + self.tokens[student.pk]}

    def get(self, student):
        return self.client.get(GET_URL, **self.auth(student))

    def post(self, url, student, payload):
        import json
        return self.client.post(url, data=json.dumps(payload),
                                content_type="application/json", **self.auth(student))

    def test_get_without_admission_record_serves_account_details(self):
        response = self.get(self.ug)
        self.assertEqual(response.status_code, 200, response.content)
        data = response.json()["data"]
        self.assertEqual(data["name"], "Asha Rao")
        self.assertEqual(data["roll_number"], "23BCS921")
        self.assertEqual(data["gender"], "Female")
        self.assertEqual(data["category"], "OBC")
        self.assertEqual(data["father_name"], "Ravi Rao")
        self.assertEqual(data["date_of_birth"], "2005-01-01")
        self.assertEqual(data["discipline"], "Computer Science and Engineering")
        self.assertEqual(data["phone_number"], "9876543210")
        self.assertEqual(data["address"], "Old address, Jabalpur")
        self.assertTrue(data["request"])
        self.assertEqual(data["chances_left"], 2)
        self.assertFalse(data["wants_bank_details"])
        self.assertEqual(data["editable"], ["resume_link"])

    def test_get_with_blank_account_details_does_not_fail(self):
        bare = make_student('23BCS923', phone=None, address='')
        StudentProfileRequest.objects.create(student=bare)
        from rest_framework.authtoken.models import Token
        self.tokens[bare.pk] = Token.objects.create(user=bare.id.user).key
        response = self.get(bare)
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(response.json()["data"]["phone_number"], "")
        self.assertEqual(response.json()["data"]["address"], "")

    def test_admission_student_get_reports_chances(self):
        data = self.get(self.pg).json()["data"]
        self.assertTrue(data["request"])
        self.assertEqual(data["chances_left"], 2)
        self.assertTrue(data["wants_bank_details"])

    def test_first_submit_saves_on_request_and_counts(self):
        response = self.post(SUBMIT_URL, self.ug, _payload(phone_number="9111111111",
                                                           address="New address"))
        self.assertEqual(response.status_code, 200, response.content)
        self.ug_request.refresh_from_db()
        self.assertEqual(self.ug_request.submissions, 1)
        self.assertEqual(self.ug_request.aadhar_number, "123456789012")
        self.assertTrue(self.ug_request.photo_blob)
        extra = ExtraInfo.objects.get(pk=self.ug.pk)
        self.assertEqual(str(extra.phone_no), "9111111111")
        self.assertEqual(extra.address, "New address")
        self.ug.refresh_from_db()
        self.assertEqual(self.ug.category, "OBC")
        self.assertEqual(extra.user.first_name, "Asha")
        self.assertEqual(self.get(self.ug).json()["data"]["chances_left"], 1)

    def test_admission_student_submit_saves_on_record_and_counts(self):
        response = self.post(SUBMIT_URL, self.pg, _payload())
        self.assertEqual(response.status_code, 200, response.content)
        self.pg_record.refresh_from_db()
        self.pg_request.refresh_from_db()
        self.assertEqual(self.pg_record.aadhar_number, "123456789012")
        self.assertEqual(self.pg_record.ifsc_code, "SBIN0001234")
        self.assertTrue(self.pg_record.profile_completed)
        self.assertEqual(self.pg_request.submissions, 1)

    def test_third_submit_refused(self):
        self.assertEqual(self.post(SUBMIT_URL, self.ug, _payload()).status_code, 200)
        self.assertEqual(self.post(SUBMIT_URL, self.ug,
                                   _payload(aadhar_number="111111111111")).status_code, 200)
        response = self.post(SUBMIT_URL, self.ug, _payload(aadhar_number="222222222222"))
        self.assertEqual(response.status_code, 403)
        self.assertEqual(response.json()["message"],
                         "No chances left; contact the academic office")
        self.ug_request.refresh_from_db()
        self.assertEqual(self.ug_request.aadhar_number, "111111111111")
        self.assertEqual(self.ug_request.submissions, 2)

    def test_pg_phd_need_bank_details(self):
        response = self.post(SUBMIT_URL, self.pg, _payload(
            bank_name="", bank_account_no="", ifsc_code=""))
        self.assertEqual(response.status_code, 400)
        errors = response.json()["errors"]
        for field in ("bank_name", "bank_account_no", "ifsc_code"):
            self.assertIn(field, errors)
        self.assertIn("ifsc_code", self.post(SUBMIT_URL, self.pg, _payload(
            ifsc_code="SBIN1234567")).json()["errors"])
        self.assertIn("bank_account_no", self.post(SUBMIT_URL, self.pg, _payload(
            bank_account_no="12AB")).json()["errors"])
        self.pg_request.refresh_from_db()
        self.assertEqual(self.pg_request.submissions, 0)

    def test_ug_request_does_not_need_bank_details(self):
        response = self.post(SUBMIT_URL, self.ug, _payload(
            bank_name="", bank_account_no="", ifsc_code=""))
        self.assertEqual(response.status_code, 200, response.content)

    def test_update_allows_only_resume_for_request_students(self):
        ok = self.post(UPDATE_URL, self.ug,
                       {"resume_link": "https://drive.google.com/file/d/abc/view"})
        self.assertEqual(ok.status_code, 200, ok.content)
        self.ug_request.refresh_from_db()
        self.assertEqual(self.ug_request.submissions, 0)
        self.assertEqual(self.ug_request.resume_link,
                         "https://drive.google.com/file/d/abc/view")
        refused = self.post(UPDATE_URL, self.ug, {"phone_number": "9222222222"})
        self.assertEqual(refused.status_code, 400)

    def test_image_refused_for_request_students(self):
        from applications.programme_curriculum.test_student_profile import PNG_1x1
        response = self.post(IMAGE_URL, self.ug, {"kind": "photo", "image": PNG_1x1})
        self.assertEqual(response.status_code, 403)

    def test_submitted_photo_is_served(self):
        self.post(SUBMIT_URL, self.ug, _payload())
        url = self.get(self.ug).json()["data"]["photo"]
        self.assertTrue(url)
        self.assertEqual(self.client.get(url).status_code, 200)


    def test_unsigned_image_link_not_served(self):
        self.post(SUBMIT_URL, self.ug, _payload())
        url = self.get(self.ug).json()["data"]["photo"]
        self.assertIn("?s=", url)
        self.assertEqual(self.client.get(url.split("?")[0]).status_code, 404)
        self.assertEqual(self.client.get(url + "x").status_code, 404)
        other = url.replace("/req/%d/" % self.ug_request.pk,
                            "/req/%d/" % (self.ug_request.pk + 1))
        self.assertEqual(self.client.get(other).status_code, 404)

    def test_stale_second_submit_from_forced_popup_refused(self):
        first = self.post(SUBMIT_URL, self.ug, _payload(submissions=0))
        self.assertEqual(first.status_code, 200, first.content)
        stale = self.post(SUBMIT_URL, self.ug,
                          _payload(submissions=0, aadhar_number="999988887777"))
        self.assertEqual(stale.status_code, 409)
        self.assertEqual(stale.json()["message"],
                         "Your details were already submitted. Reload the page to see them.")
        self.ug_request.refresh_from_db()
        self.assertEqual(self.ug_request.submissions, 1)
        self.assertEqual(self.ug_request.aadhar_number, "123456789012")
        again = self.post(SUBMIT_URL, self.ug,
                          _payload(submissions=1, aadhar_number="999988887777"))
        self.assertEqual(again.status_code, 200, again.content)

    def test_submission_not_counted_when_account_update_fails(self):
        from unittest import mock
        with mock.patch(
                "applications.programme_curriculum.api.views_student_profile"
                "._copy_to_account", side_effect=RuntimeError("boom")):
            with self.assertRaises(RuntimeError):
                self.post(SUBMIT_URL, self.ug, _payload())
        self.ug_request.refresh_from_db()
        self.assertEqual(self.ug_request.submissions, 0)
        self.assertFalse(self.ug_request.aadhar_number)

    def test_admission_student_submit_keeps_account_identity(self):
        # office corrections made on the account after admission
        ExtraInfo.objects.filter(pk=self.pg.pk).update(sex="F")
        Student.objects.filter(pk=self.pg.pk).update(father_name="Ravi Kumar Rao",
                                                     category="SC")
        response = self.post(SUBMIT_URL, self.pg, _payload(phone_number="9333333333"))
        self.assertEqual(response.status_code, 200, response.content)
        self.post(UPDATE_URL, self.pg, {"resume_link": "https://drive.google.com/file/d/x/view"})
        extra = ExtraInfo.objects.get(pk=self.pg.pk)
        student = Student.objects.get(pk=self.pg.pk)
        self.assertEqual(extra.sex, "F")
        self.assertEqual(student.father_name, "Ravi Kumar Rao")
        self.assertEqual(student.category, "OBC")  # as submitted
        self.assertEqual(str(extra.phone_no), "9333333333")
        self.assertEqual(extra.address, _payload()["address"])

    def test_placeholder_account_phone_not_prefilled(self):
        placeholder = make_student('23BCS924', phone=9999999999)
        StudentProfileRequest.objects.create(student=placeholder)
        from rest_framework.authtoken.models import Token
        self.tokens[placeholder.pk] = Token.objects.create(user=placeholder.id.user).key
        self.assertEqual(self.get(placeholder).json()["data"]["phone_number"], "")


    def test_phd_request_student_submits_onto_phd_record(self):
        from rest_framework.authtoken.models import Token
        from applications.programme_curriculum.models_student_management import (
            PhdStudentBatchUpload,
        )
        phd = make_student('22PCS925', programme='PhD', batch_year=2022)
        record = PhdStudentBatchUpload.objects.create(
            name='Asha Rao', discipline='Computer Science and Engineering',
            gender='Male', category='GEN', roll_number='22PCS925',
            user=phd.id.user, profile_completed=True)
        request = StudentProfileRequest.objects.create(student=phd)
        self.tokens[phd.pk] = Token.objects.create(user=phd.id.user).key
        data = self.get(phd).json()["data"]
        self.assertTrue(data["request"])
        self.assertTrue(data["wants_bank_details"])
        response = self.post(SUBMIT_URL, phd, _payload(submissions=0))
        self.assertEqual(response.status_code, 200, response.content)
        record.refresh_from_db()
        request.refresh_from_db()
        self.assertEqual(record.aadhar_number, "123456789012")
        self.assertEqual(record.ifsc_code, "SBIN0001234")
        self.assertEqual(request.submissions, 1)
        photo = self.get(phd).json()["data"]["photo"]
        self.assertIn("/image/phd/%d/photo/" % record.pk, photo)
        self.assertEqual(self.client.get(photo).status_code, 200)


    def test_request_student_updates_category_and_dob(self):
        data = self.get(self.ug).json()["data"]
        self.assertEqual(data["category"], "OBC")
        self.assertEqual(data["date_of_birth"], "2005-01-01")
        response = self.post(SUBMIT_URL, self.ug, _payload(
            category="EWS", date_of_birth="2004-03-15"))
        self.assertEqual(response.status_code, 200, response.content)
        self.ug_request.refresh_from_db()
        self.assertEqual(self.ug_request.category, "EWS")
        self.assertEqual(self.ug_request.date_of_birth, date(2004, 3, 15))
        student = Student.objects.get(pk=self.ug.pk)
        self.assertEqual(student.category, "GEN")
        self.assertTrue(student.is_ews)
        self.assertEqual(ExtraInfo.objects.get(pk=self.ug.pk).date_of_birth,
                         date(2004, 3, 15))
        data = self.get(self.ug).json()["data"]
        self.assertEqual(data["category"], "EWS")
        self.assertEqual(data["date_of_birth"], "2004-03-15")

    def test_admission_request_student_updates_category_and_dob(self):
        # prefilled from the account, where the office's corrections are
        Student.objects.filter(pk=self.pg.pk).update(category="SC")
        self.assertEqual(self.get(self.pg).json()["data"]["category"], "SC")
        response = self.post(SUBMIT_URL, self.pg, _payload(
            category="ST", date_of_birth="2001-07-09"))
        self.assertEqual(response.status_code, 200, response.content)
        self.pg_record.refresh_from_db()
        self.assertEqual(self.pg_record.category, "ST")
        self.assertEqual(self.pg_record.date_of_birth, date(2001, 7, 9))
        self.assertEqual(Student.objects.get(pk=self.pg.pk).category, "ST")
        self.assertEqual(ExtraInfo.objects.get(pk=self.pg.pk).date_of_birth,
                         date(2001, 7, 9))

    def test_category_and_dob_checked(self):
        errors = self.post(SUBMIT_URL, self.ug, _payload(
            category="", date_of_birth="")).json()["errors"]
        self.assertEqual(errors["category"], "Category is required")
        self.assertEqual(errors["date_of_birth"], "Date of birth is required")
        errors = self.post(SUBMIT_URL, self.ug, _payload(
            category="XYZ", date_of_birth="15/03/2004")).json()["errors"]
        self.assertEqual(errors["category"], "Category must be GEN, OBC, SC, ST or EWS")
        self.assertEqual(errors["date_of_birth"], "Enter a valid date of birth (age 15 to 70)")
        errors = self.post(SUBMIT_URL, self.ug, _payload(
            date_of_birth="2099-01-01")).json()["errors"]
        self.assertEqual(errors["date_of_birth"], "Enter a valid date of birth (age 15 to 70)")
        self.ug_request.refresh_from_db()
        self.assertEqual(self.ug_request.submissions, 0)

    def test_request_student_sets_pwd(self):
        data = self.get(self.ug).json()["data"]
        self.assertEqual((data["pwd"], data["pwd_category"]), ("NO", ""))
        Student.objects.filter(pk=self.ug.pk).update(is_pwd=True)
        self.assertEqual(self.get(self.ug).json()["data"]["pwd"], "YES")
        response = self.post(SUBMIT_URL, self.ug, _payload(
            pwd="YES", pwd_category="Any other (remarks)",
            pwd_category_remarks="Low vision in one eye"))
        self.assertEqual(response.status_code, 200, response.content)
        self.ug_request.refresh_from_db()
        self.assertEqual(
            (self.ug_request.pwd, self.ug_request.pwd_category,
             self.ug_request.pwd_category_remarks),
            ("YES", "Any other (remarks)", "Low vision in one eye"))
        self.assertTrue(Student.objects.get(pk=self.ug.pk).is_pwd)
        data = self.get(self.ug).json()["data"]
        self.assertEqual(
            (data["pwd"], data["pwd_category"], data["pwd_category_remarks"]),
            ("YES", "Any other (remarks)", "Low vision in one eye"))

    def test_admission_request_student_sets_pwd(self):
        response = self.post(SUBMIT_URL, self.pg, _payload(
            pwd="YES", pwd_category="Low vision Disability"))
        self.assertEqual(response.status_code, 200, response.content)
        self.pg_record.refresh_from_db()
        self.assertEqual((self.pg_record.pwd, self.pg_record.pwd_category),
                         ("YES", "Low vision Disability"))
        self.assertTrue(Student.objects.get(pk=self.pg.pk).is_pwd)
        # back to No: the category goes with it
        self.post(SUBMIT_URL, self.pg, _payload(
            pwd="NO", pwd_category="Low vision Disability", submissions=1))
        self.pg_record.refresh_from_db()
        self.assertEqual((self.pg_record.pwd, self.pg_record.pwd_category),
                         ("NO", None))
        self.assertFalse(Student.objects.get(pk=self.pg.pk).is_pwd)

    def test_pwd_checked(self):
        cases = (
            ({"pwd": ""}, "pwd", "PWD is required"),
            ({"pwd": "MAYBE"}, "pwd", "PWD must be Yes or No"),
            ({"pwd": "YES"}, "pwd_category", "PWD category is required"),
            ({"pwd": "YES", "pwd_category": "Tired"}, "pwd_category",
             "Choose a PWD category from the list"),
            ({"pwd": "YES", "pwd_category": "Any other (remarks)"},
             "pwd_category_remarks", "Please describe the disability"),
        )
        for overrides, field, message in cases:
            errors = self.post(SUBMIT_URL, self.ug, _payload(**overrides)).json()["errors"]
            self.assertEqual(errors.get(field), message, overrides)
        self.ug_request.refresh_from_db()
        self.assertEqual(self.ug_request.submissions, 0)

    def test_student_without_request_cannot_change_category(self):
        from rest_framework.authtoken.models import Token
        from applications.programme_curriculum.models_student_management import (
            StudentBatchUpload,
        )
        plain = make_student('25BCS926', batch_year=2025)
        record = StudentBatchUpload.objects.create(
            name='Asha Rao', father_name='Ravi Rao', mother_name='Sita Rao',
            gender='Male', category='OBC', address='X', programme_type='ug',
            branch='Computer Science and Engineering', roll_number='25BCS926',
            user=plain.id.user, date_of_birth=date(2006, 1, 1))
        self.tokens[plain.pk] = Token.objects.create(user=plain.id.user).key
        response = self.post(SUBMIT_URL, plain, _payload(
            category="SC", date_of_birth="2001-01-01",
            pwd="YES", pwd_category="Low vision Disability"))
        self.assertEqual(response.status_code, 200, response.content)
        record.refresh_from_db()
        self.assertEqual(record.category, "OBC")
        self.assertEqual((record.pwd, record.pwd_category), ("NO", None))
        self.assertEqual(record.date_of_birth, date(2006, 1, 1))


    def test_unreadable_photo_refused_without_using_a_chance(self):
        response = self.post(SUBMIT_URL, self.ug, _payload(
            photo="data:application/octet-stream;base64,bm90IGFuIGltYWdl"))
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json()["errors"]["photo"],
                         "Photo must be a PNG or JPEG of at most 200 KB")
        self.ug_request.refresh_from_db()
        self.assertEqual(self.ug_request.submissions, 0)

    def test_photo_with_unlabelled_type_is_read_from_its_bytes(self):
        from applications.programme_curriculum.test_student_profile import PNG_1x1
        unlabelled = "data:application/octet-stream;base64," + PNG_1x1.split(",", 1)[1]
        response = self.post(SUBMIT_URL, self.ug, _payload(photo=unlabelled))
        self.assertEqual(response.status_code, 200, response.content)
        self.ug_request.refresh_from_db()
        self.assertEqual(self.ug_request.photo_mime, "image/png")

    def test_placeholder_dob_not_prefilled(self):
        from rest_framework.authtoken.models import Token
        placeholder = make_student('23BCS927', dob=date(1970, 1, 1))
        StudentProfileRequest.objects.create(student=placeholder)
        self.tokens[placeholder.pk] = Token.objects.create(user=placeholder.id.user).key
        self.assertEqual(self.get(placeholder).json()["data"]["date_of_birth"], "")

    def test_admission_record_dob_used_when_account_has_placeholder(self):
        ExtraInfo.objects.filter(pk=self.pg.pk).update(date_of_birth=date(1970, 1, 1))
        StudentBatchUpload = type(self.pg_record)
        StudentBatchUpload.objects.filter(pk=self.pg_record.pk).update(
            date_of_birth=date(2001, 2, 3))
        self.assertEqual(self.get(self.pg).json()["data"]["date_of_birth"], "2001-02-03")

    def test_dob_must_give_a_plausible_age(self):
        today = date.today()
        for dob in (today - timedelta(days=5 * 365), today - timedelta(days=80 * 366)):
            errors = self.post(SUBMIT_URL, self.ug, _payload(
                date_of_birth=dob.isoformat())).json()["errors"]
            self.assertEqual(errors["date_of_birth"],
                             "Enter a valid date of birth (age 15 to 70)")

    def test_mobile_numbers_must_be_ten_digits(self):
        errors = self.post(SUBMIT_URL, self.ug, _payload(
            phone_number="+91 98765 43210", father_mobile="123")).json()["errors"]
        self.assertEqual(errors["phone_number"], "Mobile number must be exactly 10 digits")
        self.assertEqual(errors["father_mobile"], "Father's mobile must be exactly 10 digits")
        errors = self.post(SUBMIT_URL, self.ug, _payload(
            mother_mobile="98765")).json()["errors"]
        self.assertEqual(errors["mother_mobile"], "Mother's mobile must be exactly 10 digits")

    def test_resume_link_update_leaves_the_account_alone(self):
        self.post(SUBMIT_URL, self.pg, _payload(phone_number="9333333333"))
        # the office corrects the account afterwards
        ExtraInfo.objects.filter(pk=self.pg.pk).update(phone_no=9444444444,
                                                       address="Office address")
        ok = self.post(UPDATE_URL, self.pg,
                       {"resume_link": "https://drive.google.com/file/d/y/view"})
        self.assertEqual(ok.status_code, 200, ok.content)
        extra = ExtraInfo.objects.get(pk=self.pg.pk)
        self.assertEqual(extra.phone_no, 9444444444)
        self.assertEqual(extra.address, "Office address")

    def test_phd_on_ug_pg_record_type_asked_for_bank(self):
        from rest_framework.authtoken.models import Token
        StudentBatchUpload = type(self.pg_record)
        phd = make_student('24PCS928', programme='PhD', batch_year=2024)
        StudentBatchUpload.objects.create(
            name='Asha Rao', father_name='Ravi Rao', mother_name='Sita Rao',
            gender='Male', category='OBC', address='X', programme_type='phd',
            branch='Computer Science and Engineering', roll_number='24PCS928',
            user=phd.id.user, profile_completed=True)
        StudentProfileRequest.objects.create(student=phd)
        self.tokens[phd.pk] = Token.objects.create(user=phd.id.user).key
        self.assertTrue(self.get(phd).json()["data"]["wants_bank_details"])

    def test_admission_request_student_sees_account_identity(self):
        User.objects.filter(pk=self.pg.id.user.pk).update(first_name="Asha", last_name="Rani Rao")
        ExtraInfo.objects.filter(pk=self.pg.pk).update(sex="F")
        Student.objects.filter(pk=self.pg.pk).update(father_name="Ravi Kumar Rao",
                                                     mother_name="Sita Devi Rao")
        data = self.get(self.pg).json()["data"]
        self.assertEqual(data["name"], "Asha Rani Rao")
        self.assertEqual(data["gender"], "Female")
        self.assertEqual(data["father_name"], "Ravi Kumar Rao")
        self.assertEqual(data["mother_name"], "Sita Devi Rao")

    def test_identity_in_payload_is_ignored(self):
        response = self.post(SUBMIT_URL, self.pg, _payload(
            name="Someone Else", gender="Female", father_name="Not Ravi",
            mother_name="Not Sita", roll_number="25MCS999"))
        self.assertEqual(response.status_code, 200, response.content)
        self.pg_record.refresh_from_db()
        self.assertEqual(self.pg_record.name, "Asha Rao")
        self.assertEqual(self.pg_record.gender, "Male")
        self.assertEqual(self.pg_record.father_name, "Ravi Rao")
        self.assertEqual(self.pg_record.roll_number, "25MCS922")
        user = User.objects.get(pk=self.pg.id.user.pk)
        self.assertEqual((user.first_name, user.last_name), ("Asha", "Rao"))
        self.assertEqual(ExtraInfo.objects.get(pk=self.pg.pk).sex, "M")
        self.assertEqual(Student.objects.get(pk=self.pg.pk).father_name, "Ravi Rao")


class CommandTests(TestCase):
    def temp_csv(self):
        import os
        import tempfile
        fd, path = tempfile.mkstemp(suffix='.csv')
        os.close(fd)
        self.addCleanup(os.remove, path)
        return path

    def run_command(self, *args):
        from io import StringIO
        from django.core.management import call_command
        out = StringIO()
        call_command('request_profile_update', *args, stdout=out)
        return out.getvalue()

    def test_creates_requests_for_present_students_of_group_and_batch(self):
        wanted = make_student('23BCS931')
        make_student('23BDS932', programme='B.Des')
        alumnus = make_student('23BCS933')
        ExtraInfo.objects.filter(pk=alumnus.pk).update(user_status='ALUMNI')
        make_student('23MCS934', programme='M.Tech')
        make_student('25BCS935', batch_year=2025)
        output = self.run_command('--programme', 'UG', '--batch', '2023')
        self.assertEqual(
            set(StudentProfileRequest.objects.values_list('student_id', flat=True)),
            {wanted.pk, '23BDS932'})
        self.assertIn('created 2', output)

    def test_rerun_is_idempotent_and_keeps_counts(self):
        student = make_student('20PCS941', programme='PhD', batch_year=2020)
        self.run_command('--programme', 'PHD', '--batch', '2020')
        StudentProfileRequest.objects.filter(student=student).update(submissions=1)
        output = self.run_command('--programme', 'PHD', '--batch', '2020')
        self.assertIn('created 0', output)
        self.assertEqual(StudentProfileRequest.objects.count(), 1)
        self.assertEqual(StudentProfileRequest.objects.get().submissions, 1)

    def test_dry_run_creates_nothing(self):
        make_student('26MCS951', programme='M.Tech', batch_year=2026)
        output = self.run_command('--programme', 'PG', '--batch', '2026', '--dry-run')
        self.assertEqual(StudentProfileRequest.objects.count(), 0)
        self.assertIn('would create 1', output)

    def test_grant_chance_adds_one(self):
        student = make_student('23BCS961')
        StudentProfileRequest.objects.create(student=student, submissions=2)
        self.run_command('--grant-chance', '23bcs961')
        request = StudentProfileRequest.objects.get()
        self.assertEqual(request.max_submissions, 3)
        self.assertEqual(request.chances_left, 1)

    def test_export_writes_one_row_per_request(self):
        import csv
        import tempfile
        from applications.programme_curriculum.models_student_management import (
            StudentBatchUpload,
        )
        ug = make_student('23BCS971')
        StudentProfileRequest.objects.create(
            student=ug, submissions=1, aadhar_number='111122223333')
        pg = make_student('25MCS972', programme='M.Tech', batch_year=2025)
        StudentBatchUpload.objects.create(
            name='Asha Rao', father_name='F', mother_name='M', gender='Male',
            category='GEN', address='X', branch='CSE', programme_type='pg',
            roll_number='25MCS972', user=pg.id.user, profile_completed=True,
            aadhar_number='444455556666', bank_account_no='123456789012')
        StudentProfileRequest.objects.create(student=pg, submissions=1)
        path = self.temp_csv()
        self.run_command('--export', path)
        with open(path, newline='', encoding='utf-8-sig') as fh:
            rows = list(csv.DictReader(fh))
        for column in ('roll_number', 'name', 'submissions', 'aadhar_number',
                       'bank_account_no'):
            self.assertIn(column, rows[0])
        by_roll = {row['roll_number']: row for row in rows}
        self.assertEqual(by_roll['23BCS971']['aadhar_number'], '="111122223333"')
        self.assertEqual(by_roll['25MCS972']['aadhar_number'], '="444455556666"')
        self.assertEqual(by_roll['25MCS972']['bank_account_no'], '="123456789012"')

    def test_export_has_category_and_dob(self):
        import csv
        import tempfile
        student = make_student('23BCS982')
        StudentProfileRequest.objects.create(student=student, submissions=1,
                                             category='EWS', date_of_birth=date(2004, 3, 15))
        path = self.temp_csv()
        self.run_command('--export', path)
        with open(path, newline='', encoding='utf-8-sig') as fh:
            row = next(csv.DictReader(fh))
        self.assertEqual(row['category'], 'EWS')
        self.assertEqual(row['date_of_birth'], '2004-03-15')

    def test_export_has_pwd(self):
        import csv
        student = make_student('23BCS983')
        StudentProfileRequest.objects.create(
            student=student, submissions=1, pwd='YES',
            pwd_category='Any other (remarks)', pwd_category_remarks='Low vision')
        path = self.temp_csv()
        self.run_command('--export', path)
        with open(path, newline='', encoding='utf-8-sig') as fh:
            row = next(csv.DictReader(fh))
        self.assertEqual((row['pwd'], row['pwd_category'], row['pwd_category_remarks']),
                         ('YES', 'Any other (remarks)', 'Low vision'))

    def test_export_opens_in_excel_with_hindi_names(self):
        import tempfile
        student = make_student('23BCS981')
        StudentProfileRequest.objects.create(student=student, submissions=1,
                                             hindi_name='आशा राव')
        path = self.temp_csv()
        self.run_command('--export', path)
        with open(path, 'rb') as fh:
            raw = fh.read()
        self.assertTrue(raw.startswith(b'\xef\xbb\xbf'))
        self.assertIn('आशा राव'.encode('utf-8'), raw)

    def test_by_records_who_asked(self):
        from django.core.management.base import CommandError
        office = User.objects.create_user(username='acadadmin', password='pw')
        make_student('23BCS991')
        self.run_command('--programme', 'UG', '--batch', '2023', '--by', 'acadadmin')
        self.assertEqual(StudentProfileRequest.objects.get().requested_by, office)
        with self.assertRaises(CommandError):
            self.run_command('--programme', 'UG', '--batch', '2023', '--by', 'nobody')

    def test_export_keeps_long_numbers_and_neutralises_formulas(self):
        import csv
        student = make_student('23BCS983')
        StudentProfileRequest.objects.create(
            student=student, submissions=1, aadhar_number='123456789012',
            bank_account_no='123456789012345678', phone_number='9876543210',
            address='=HYPERLINK("http://x","y")', father_occupation='+Farmer',
            income=0)
        path = self.temp_csv()
        self.run_command('--export', path)
        with open(path, newline='', encoding='utf-8-sig') as fh:
            row = next(csv.DictReader(fh))
        self.assertEqual(row['aadhar_number'], '="123456789012"')
        self.assertEqual(row['bank_account_no'], '="123456789012345678"')
        self.assertEqual(row['phone_number'], '="9876543210"')
        self.assertEqual(row['address'], "'=HYPERLINK(\"http://x\",\"y\")")
        self.assertEqual(row['father_occupation'], "'+Farmer")
        self.assertEqual(row['income'], '0.00')

    def test_grant_chance_skips_a_locked_student_and_goes_on(self):
        alumnus = make_student('23BCS984')
        StudentProfileRequest.objects.create(student=alumnus, submissions=2)
        ExtraInfo.objects.filter(pk=alumnus.pk).update(user_status='ALUMNI')
        current = make_student('23BCS985')
        StudentProfileRequest.objects.create(student=current, submissions=2)
        output = self.run_command('--grant-chance', '23BCS984', '23BCS985')
        self.assertIn('23BCS984: not a present student, skipped', output)
        self.assertEqual(StudentProfileRequest.objects.get(student=current).chances_left, 1)
        self.assertEqual(StudentProfileRequest.objects.get(student=alumnus).chances_left, 0)

    def test_grant_chance_dry_run_changes_nothing(self):
        student = make_student('23BCS986')
        StudentProfileRequest.objects.create(student=student, submissions=2)
        output = self.run_command('--grant-chance', '23BCS986', '--dry-run')
        self.assertIn('23BCS986: would get one more chance', output)
        self.assertEqual(StudentProfileRequest.objects.get().chances_left, 0)

    def test_padded_present_status_is_included(self):
        student = make_student('23BCS987')
        ExtraInfo.objects.filter(pk=student.pk).update(user_status=' present ')
        self.run_command('--programme', 'UG', '--batch', '2023')
        self.assertTrue(StudentProfileRequest.objects.filter(student=student).exists())


class NationalityAndIdentityTests(RequestEndpointTests):
    """The form's "Are you an Indian student?" switch, and the parent names
    and personal email a student fills in when Fusion holds none."""

    FOREIGN = dict(is_indian=False, passport_number="p1234567", aadhar_number="",
                   apaar_id="", state="", hindi_name="", country="Nepal",
                   nationality="Nepali")

    def test_get_reports_nationality_and_open_fields(self):
        data = self.get(self.ug).json()["data"]
        self.assertTrue(data["is_indian"])
        self.assertEqual(data["passport_number"], "")
        # the account has both parent names; no email is held anywhere
        self.assertEqual(data["open_fields"], ["personal_email"])
        self.pg_record.nationality = "Nepali"
        self.pg_record.save()
        self.assertFalse(self.get(self.pg).json()["data"]["is_indian"])

    def test_indian_student_saves_india(self):
        response = self.post(SUBMIT_URL, self.pg, _payload(
            country="Nepal", nationality="Nepali", passport_number="P1234567"))
        self.assertEqual(response.status_code, 200, response.content)
        self.pg_record.refresh_from_db()
        self.assertEqual((self.pg_record.country, self.pg_record.nationality),
                         ("India", "Indian"))
        self.assertIsNone(self.pg_record.passport_number)

    def test_foreign_student_gives_passport_not_aadhaar(self):
        response = self.post(SUBMIT_URL, self.pg, _payload(**self.FOREIGN))
        self.assertEqual(response.status_code, 200, response.content)
        self.pg_record.refresh_from_db()
        self.assertEqual(self.pg_record.passport_number, "P1234567")
        self.assertEqual((self.pg_record.country, self.pg_record.nationality),
                         ("Nepal", "Nepali"))
        for field in ("aadhar_number", "apaar_id", "state", "hindi_name"):
            self.assertIsNone(getattr(self.pg_record, field), field)

    def test_foreign_student_checked(self):
        response = self.post(SUBMIT_URL, self.pg, _payload(**{
            **self.FOREIGN, "passport_number": "", "nationality": "Indian"}))
        self.assertEqual(response.status_code, 400)
        errors = response.json()["errors"]
        self.assertIn("passport_number", errors)
        self.assertIn("nationality", errors)
        self.assertNotIn("aadhar_number", errors)
        self.assertNotIn("apaar_id", errors)
        self.assertNotIn("state", errors)
        self.assertNotIn("hindi_name", errors)
        bad = self.post(SUBMIT_URL, self.pg, _payload(**{**self.FOREIGN,
                                                         "passport_number": "AB-12"}))
        self.assertIn("passport_number", bad.json()["errors"])

    def test_is_indian_given_as_text(self):
        response = self.post(SUBMIT_URL, self.pg, _payload(**{**self.FOREIGN,
                                                              "is_indian": "no"}))
        self.assertEqual(response.status_code, 200, response.content)
        self.pg_record.refresh_from_db()
        self.assertEqual(self.pg_record.passport_number, "P1234567")

    def test_foreign_student_phone_may_be_longer(self):
        ok = self.post(SUBMIT_URL, self.pg, _payload(
            **self.FOREIGN, phone_number="9779812345678", father_mobile="9779812345679"))
        self.assertEqual(ok.status_code, 200, ok.content)
        too_long = self.post(SUBMIT_URL, self.pg, _payload(
            **self.FOREIGN, phone_number="1234567890123456"))
        self.assertIn("phone_number", too_long.json()["errors"])
        indian = self.post(SUBMIT_URL, self.ug, _payload(phone_number="9779812345678"))
        self.assertIn("phone_number", indian.json()["errors"])

    def test_foreign_request_student_category_is_gen(self):
        response = self.post(SUBMIT_URL, self.ug, _payload(**self.FOREIGN, category=""))
        self.assertEqual(response.status_code, 200, response.content)
        self.ug_request.refresh_from_db()
        self.assertEqual(self.ug_request.category, "GEN")
        self.assertEqual(self.ug_request.passport_number, "P1234567")
        self.assertEqual(Student.objects.get(pk=self.ug.pk).category, "GEN")

    def test_empty_parent_names_open_and_required(self):
        Student.objects.filter(pk=self.pg.pk).update(father_name="", mother_name=None)
        StudentBatchUpload = type(self.pg_record)
        StudentBatchUpload.objects.filter(pk=self.pg_record.pk).update(
            father_name="", mother_name="")
        data = self.get(self.pg).json()["data"]
        self.assertEqual(data["open_fields"],
                         ["father_name", "mother_name", "personal_email"])
        missing = self.post(SUBMIT_URL, self.pg, _payload())
        self.assertEqual(missing.status_code, 400)
        self.assertIn("father_name", missing.json()["errors"])
        self.assertIn("mother_name", missing.json()["errors"])
        response = self.post(SUBMIT_URL, self.pg, _payload(
            father_name="Ravi Rao", mother_name="Sita Rao"))
        self.assertEqual(response.status_code, 200, response.content)
        student = Student.objects.get(pk=self.pg.pk)
        self.assertEqual((student.father_name, student.mother_name),
                         ("Ravi Rao", "Sita Rao"))
        self.pg_record.refresh_from_db()
        self.assertEqual(self.pg_record.father_name, "Ravi Rao")
        self.assertEqual(self.pg_record.personal_email, "student@example.com")

    def test_filled_parent_names_stay_open_on_second_chance(self):
        Student.objects.filter(pk=self.ug.pk).update(father_name="", mother_name="")
        self.assertEqual(self.post(SUBMIT_URL, self.ug, _payload(
            father_name="Ravi Rao", mother_name="Sita Rao")).status_code, 200)
        data = self.get(self.ug).json()["data"]
        self.assertEqual(data["open_fields"],
                         ["father_name", "mother_name", "personal_email"])
        self.assertEqual(data["father_name"], "Ravi Rao")
        self.assertEqual(data["personal_email"], "student@example.com")
        response = self.post(SUBMIT_URL, self.ug, _payload(
            father_name="Ravi Kumar Rao", mother_name="Sita Rao", submissions=1))
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(Student.objects.get(pk=self.ug.pk).father_name, "Ravi Kumar Rao")

    def test_office_parent_names_stay_frozen(self):
        # make_student's account has both names, put there by the office
        response = self.post(SUBMIT_URL, self.ug, _payload(father_name="Someone Else"))
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(Student.objects.get(pk=self.ug.pk).father_name, "Ravi Rao")

    def test_personal_email_open_when_empty_and_not_institute(self):
        missing = self.post(SUBMIT_URL, self.ug, _payload(personal_email=""))
        self.assertIn("personal_email", missing.json()["errors"])
        institute = self.post(SUBMIT_URL, self.ug,
                              _payload(personal_email="23BCS921@IIITDMJ.ac.in"))
        self.assertIn("personal_email", institute.json()["errors"])
        invalid = self.post(SUBMIT_URL, self.ug, _payload(personal_email="not-an-email"))
        self.assertIn("personal_email", invalid.json()["errors"])
        self.pg_record.personal_email = "office@example.com"
        self.pg_record.save()
        self.assertNotIn("personal_email", self.get(self.pg).json()["data"]["open_fields"])
        kept = self.post(SUBMIT_URL, self.pg, _payload(personal_email="other@example.com"))
        self.assertEqual(kept.status_code, 200, kept.content)
        self.pg_record.refresh_from_db()
        self.assertEqual(self.pg_record.personal_email, "office@example.com")


class PopupIdentityTests(TestCase):
    """A 2025-onwards student at the first-login popup, without a request."""

    def test_empty_father_name_filled_reaches_account(self):
        import json
        from rest_framework.authtoken.models import Token
        from applications.programme_curriculum.models_student_management import (
            StudentBatchUpload,
        )
        student = make_student('25BCS931', batch_year=2025)
        Student.objects.filter(pk=student.pk).update(father_name="", mother_name="")
        record = StudentBatchUpload.objects.create(
            name='Asha Rao', father_name='', mother_name='Sita Rao', gender='Male',
            category='OBC', address='A', branch='Computer Science and Engineering',
            programme_type='ug', roll_number='25BCS931', user=student.id.user,
            profile_completed=False)
        auth = {"HTTP_AUTHORIZATION": "Token " + Token.objects.create(user=student.id.user).key}
        data = self.client.get(GET_URL, **auth).json()["data"]
        self.assertEqual(data["open_fields"], ["father_name", "personal_email"])
        response = self.client.post(SUBMIT_URL, data=json.dumps(_payload(
            father_name="Ravi Rao", mother_name="Not Sita")),
            content_type="application/json", **auth)
        self.assertEqual(response.status_code, 200, response.content)
        record.refresh_from_db()
        self.assertEqual((record.father_name, record.mother_name), ("Ravi Rao", "Sita Rao"))
        self.assertEqual(Student.objects.get(pk=student.pk).father_name, "Ravi Rao")


class PassportOnUpcomingBatchesTests(TestCase):
    def test_admin_edit_saves_and_shows_passport(self):
        import json
        from rest_framework.test import APIClient
        from applications.academic_information.status_test_utils import (
            make_staff, token_for,
        )
        from applications.programme_curriculum.models_student_management import (
            StudentBatchUpload,
        )
        record = StudentBatchUpload.objects.create(
            name='Asha Rao', father_name='F', mother_name='M', gender='Male',
            category='GEN', address='A', branch='Computer Science and Engineering',
            programme_type='ug', roll_number='25BCS941')
        client = APIClient()
        client.credentials(HTTP_AUTHORIZATION='Token ' + token_for(make_staff()))
        response = client.put(
            f'/programme_curriculum/api/admin_student/{record.id}/update/',
            data=json.dumps({'passportNumber': 'P7654321'}),
            content_type='application/json')
        self.assertEqual(response.status_code, 200, response.content)
        record.refresh_from_db()
        self.assertEqual(record.passport_number, 'P7654321')
        shown = client.get(f'/programme_curriculum/api/admin_student/{record.id}/')
        self.assertEqual(shown.status_code, 200, shown.content)
        self.assertEqual(shown.json()['student']['passportNumber'], 'P7654321')


class PassportExportTests(TestCase):
    def test_export_has_passport_and_email(self):
        import csv
        import os
        import tempfile
        from django.core.management import call_command
        student = make_student('23BCS984')
        StudentProfileRequest.objects.create(
            student=student, submissions=1, passport_number='P1234567',
            personal_email='a@example.com')
        fd, path = tempfile.mkstemp(suffix='.csv')
        os.close(fd)
        self.addCleanup(os.remove, path)
        call_command('request_profile_update', '--export', path, stdout=open(os.devnull, 'w'))
        with open(path, newline='', encoding='utf-8-sig') as fh:
            row = next(csv.DictReader(fh))
        self.assertEqual(row['passport_number'], 'P1234567')
        self.assertEqual(row['personal_email'], 'a@example.com')


class ReviewFixTests(RequestEndpointTests):
    def test_parent_name_over_70_characters_refused(self):
        Student.objects.filter(pk=self.ug.pk).update(father_name="")
        long_name = "Venkata Satya Surya Narayana Murthy Garu " * 2
        long_name = long_name.strip()[:71]
        self.assertEqual(len(long_name), 71)
        response = self.post(SUBMIT_URL, self.ug, _payload(father_name=long_name))
        self.assertEqual(response.status_code, 400, response.content)
        self.assertIn("70", response.json()["errors"]["father_name"])
        self.ug_request.refresh_from_db()
        self.assertEqual(self.ug_request.submissions, 0)
        fits = long_name[:70].strip()
        ok = self.post(SUBMIT_URL, self.ug, _payload(father_name=fits))
        self.assertEqual(ok.status_code, 200, ok.content)
        self.assertEqual(Student.objects.get(pk=self.ug.pk).father_name, fits)

    def test_account_parent_name_columns_hold_70(self):
        for field in ("father_name", "mother_name"):
            self.assertEqual(Student._meta.get_field(field).max_length, 70)

    def test_office_correction_closes_a_field_the_student_filled(self):
        Student.objects.filter(pk=self.ug.pk).update(father_name="")
        self.assertEqual(self.post(SUBMIT_URL, self.ug, _payload(
            father_name="Ramesh Kumr")).status_code, 200)
        self.assertIn("father_name", self.get(self.ug).json()["data"]["open_fields"])
        Student.objects.filter(pk=self.ug.pk).update(father_name="Ramesh Kumar")
        data = self.get(self.ug).json()["data"]
        self.assertNotIn("father_name", data["open_fields"])
        response = self.post(SUBMIT_URL, self.ug, _payload(
            father_name="Someone Else", submissions=1))
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(Student.objects.get(pk=self.ug.pk).father_name, "Ramesh Kumar")


class CompletedPopupTests(TestCase):
    def test_completed_student_without_request_cannot_resubmit(self):
        import json
        from rest_framework.authtoken.models import Token
        from applications.programme_curriculum.models_student_management import (
            StudentBatchUpload,
        )
        student = make_student('25BCS951', batch_year=2025)
        record = StudentBatchUpload.objects.create(
            name='Asha Rao', father_name='Ravi Rao', mother_name='Sita Rao',
            gender='Male', category='OBC', address='A',
            branch='Computer Science and Engineering', programme_type='ug',
            roll_number='25BCS951', user=student.id.user, profile_completed=True,
            aadhar_number='123456789012', personal_email='a@example.com')
        auth = {"HTTP_AUTHORIZATION": "Token " + Token.objects.create(user=student.id.user).key}
        response = self.client.post(SUBMIT_URL, data=json.dumps(_payload(
            is_indian=False, passport_number="ABCDEF", nationality="Nepali",
            country="Nepal")), content_type="application/json", **auth)
        self.assertEqual(response.status_code, 409, response.content)
        record.refresh_from_db()
        self.assertEqual(record.aadhar_number, '123456789012')
        self.assertIsNone(record.passport_number)


class AddStudentPassportTests(TestCase):
    def test_add_single_student_keeps_passport(self):
        import json
        from rest_framework.test import APIClient
        from applications.academic_information.status_test_utils import (
            make_staff, token_for,
        )
        from applications.programme_curriculum.models_student_management import (
            StudentBatchUpload,
        )
        make_student('24BCS961', batch_year=2026)  # a programme, curriculum and batch
        client = APIClient()
        client.credentials(HTTP_AUTHORIZATION='Token ' + token_for(make_staff()))
        response = client.post(
            '/programme_curriculum/api/admin_add_single_student/',
            data=json.dumps({
                'programme_type': 'ug', 'academic_year': 2026, 'name': 'Asha Rao',
                'father_name': 'Ravi Rao', 'mother_name': 'Sita Rao', 'gender': 'Female',
                'category': 'GEN', 'address': 'Kathmandu', 'jee_app_no': 'J0001',
                'branch': 'Computer Science and Engineering', 'nationality': 'Nepali',
                'country': 'Nepal', 'pwd': 'NO', 'passportNumber': 'P1234567'}),
            content_type='application/json')
        self.assertIn(response.status_code, (200, 201), response.content)
        self.assertEqual(StudentBatchUpload.objects.get(name='Asha Rao').passport_number,
                         'P1234567')
