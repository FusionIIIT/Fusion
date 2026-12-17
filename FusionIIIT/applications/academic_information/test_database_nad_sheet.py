import datetime

from django.contrib.auth.models import User
from django.test import Client, TestCase
from django.utils import timezone
from rest_framework.authtoken.models import Token

from applications.academic_information.models import Student
from applications.examination.models import Student_grades
from applications.globals.models import Designation, ExtraInfo, HoldsDesignation
from applications.programme_curriculum.models import (
    Batch,
    Course,
    Curriculum,
    Discipline,
    Programme,
)
from applications.programme_curriculum.models_student_management import StudentBatchUpload

URL = '/aims/api/database/nad-sheet/'

FIRST = ['ORG_NAME', 'ACADEMIC_COURSE_ID', 'COURSE_NAME', 'STREAM', 'SESSION', 'REGN_NO',
         'RROLL', 'CNAME', 'GENDER', 'DOB', 'FNAME', 'MNAME', 'PHOTO', 'MRKS_REC_STATUS',
         'RESULT', 'YEAR', 'MONTH', 'PERCENT', 'DOI', 'CERT_NO', 'SEM', 'TOT_CREDIT',
         'TOT_CREDIT_POINTS', 'TOT_GRADE_POINTS', 'PREV_TOT_CREDIT', 'PREV_TOT_GRADE_POINTS',
         'GRAND_TOT_CREDIT_POINTS', 'GRAND_TOT_CREDIT', 'CGPA', 'REMARKS', 'SGPA',
         'ABC_ACCOUNT_ID', 'TERM_TYPE', 'TOT_GRADE', 'TOT_CGPA', 'GRAND_TOT_GRADE_POINTS',
         'TOT_CREDIT_HOURS', 'DEPARTMENT']
LAST = ['GRAND_TOT_CREDIT_HOURS', 'GPA', 'ADMISSION_YEAR', 'TGPA', 'NCRF_LEVEL',
        'GRAND_TOT_CREDITS']


def block(n):
    return [f'SUB{n}NM', f'SUB{n}', f'SUB{n}_CREDIT_HOURS', f'SUB{n}_CE1_MRKS',
            f'SUB{n}_CE2_MRKS', f'SUB{n}_TH_MRKS', f'SUB{n}_PR_MRKS', f'SUB{n}_TOT',
            f'SUB{n}_GRADE', f'SUB{n}_GRADE_POINTS', f'SUB{n}_CREDIT',
            f'SUB{n}_CREDIT_POINTS', f'SUB{n}_REMARKS']


class DatabaseNadSheetTests(TestCase):
    """The NAD upload sheet: one row per student and semester, in the exact
    column order of the NAD template, filled where Fusion has the data."""

    def setUp(self):
        admin = User.objects.create_user(username='nad_admin')
        HoldsDesignation.objects.create(
            user=admin, working=admin, held_at=timezone.now(),
            designation=Designation.objects.create(name='acadadmin'))
        self.client = Client(HTTP_AUTHORIZATION=f'Token {Token.objects.create(user=admin).key}')

        programme = Programme.objects.create(category='UG', name='B.Tech', programme_begin_year=2023)
        curriculum = Curriculum.objects.create(programme=programme, name='B.Tech 2023', no_of_semester=8)
        self.cse = Batch.objects.create(
            name='B.Tech', year=2023, curriculum=curriculum,
            discipline=Discipline.objects.create(name='Computer Science and Engineering',
                                                 acronym='CSE'))
        self.ece = Batch.objects.create(
            name='B.Tech', year=2023, curriculum=curriculum,
            discipline=Discipline.objects.create(name='Electronics', acronym='ECE'))
        self.courses = {code: Course.objects.create(code=code, name=name, credit=credit,
                                                    syllabus='', ref_books='')
                        for code, name, credit in (
                            ('NS1001', 'Mathematics-I', 4), ('CS1001', 'Introduction to Profession', 1),
                            ('NS1002', 'Engineering Mechanics', 4),
                            ('CS2003', 'Data Structures', 4))}

        # Semester 1 (2023-24 Odd): B+ in NS1001, S in CS1001, F in NS1002.
        # Semester 3 (2024-25 Odd): A in CS2003, and NS1002 cleared with a C
        # in the same term (filed under semester 1, as Fusion files a retake).
        self.student('23BCS001', 'aadarsh', 'nayak', self.cse, 'M', datetime.date(2005, 6, 20), [
            (1, 'Odd Semester', '2023-24', 'NS1001', 'B+'),
            (1, 'Odd Semester', '2023-24', 'CS1001', 'S'),
            (1, 'Odd Semester', '2023-24', 'NS1002', 'F'),
            (3, 'Odd Semester', '2024-25', 'CS2003', 'A'),
            (1, 'Odd Semester', '2024-25', 'NS1002', 'C'),
        ])
        Student.objects.filter(pk='23BCS001').update(father_name='Ravi Nayak', mother_name='Sita Nayak')
        StudentBatchUpload.objects.create(
            name='Aadarsh Nayak', father_name='F', mother_name='M', gender='Male', category='GEN',
            address='Somewhere', branch='Computer Science and Engineering', programme_type='ug',
            roll_number='23BCS001', reported_status='REPORTED', apaar_id='491783784641')
        self.student('23BEC001', 'asha', 'rao', self.ece, 'F', datetime.date(2005, 1, 2), [
            (2, 'Even Semester', '2023-24', 'NS1001', 'A'),
            (2, 'Even Semester', '2023-24', 'NS1002', 'CD'),
        ])

    def student(self, roll, first, last, batch, sex, dob, grades):
        user = User.objects.create_user(username=roll, first_name=first, last_name=last)
        extra = ExtraInfo.objects.create(id=roll, user=user, user_type='student', sex=sex,
                                         date_of_birth=dob)
        Student.objects.create(id=extra, programme='B.Tech', batch=batch.year, batch_id=batch,
                               category='GEN', curr_semester_no=4)
        for semester, semester_type, academic_year, code, grade in grades:
            Student_grades.objects.create(
                course_id=self.courses[code], semester=semester, semester_type=semester_type,
                roll_no=roll, grade=grade, batch=batch.year, year=int(academic_year[:4]),
                academic_year=academic_year)

    def sheet(self, **params):
        response = self.client.get(URL, params)
        self.assertEqual(response.status_code, 200, response.content)
        data = response.json()
        return data['columns'], [dict(zip(data['columns'], row)) for row in data['rows']]

    def test_columns_are_the_nad_template_with_as_many_subject_blocks_as_needed(self):
        columns, _ = self.sheet(batch=2023)
        # 23BCS001's semester 1 has three subjects; no row has more.
        self.assertEqual(columns, FIRST + block(1) + block(2) + block(3) + LAST)

    def test_one_row_per_student_and_semester_with_their_details(self):
        _, rows = self.sheet(batch=2023)
        self.assertEqual([(r['RROLL'], r['SEM']) for r in rows],
                         [('23BCS001', 'I'), ('23BCS001', 'III'), ('23BEC001', 'II')])
        first = rows[0]
        self.assertEqual({k: first[k] for k in (
            'ORG_NAME', 'ACADEMIC_COURSE_ID', 'COURSE_NAME', 'STREAM', 'DEPARTMENT', 'SESSION',
            'CNAME', 'GENDER', 'DOB', 'FNAME', 'MNAME', 'MRKS_REC_STATUS', 'YEAR', 'MONTH',
            'ABC_ACCOUNT_ID', 'ADMISSION_YEAR', 'PHOTO', 'REGN_NO')}, {
            'ORG_NAME': '', 'ACADEMIC_COURSE_ID': 'B.TECH', 'COURSE_NAME': 'BACHELOR OF TECHNOLOGY',
            'STREAM': 'CSE', 'DEPARTMENT': 'CSE', 'SESSION': '2023-2024',
            'CNAME': 'AADARSH NAYAK', 'GENDER': 'M', 'DOB': '20-06-2005',
            'FNAME': 'RAVI NAYAK', 'MNAME': 'SITA NAYAK', 'MRKS_REC_STATUS': 'O',
            'YEAR': '2023', 'MONTH': 'DECEMBER', 'ABC_ACCOUNT_ID': '491783784641',
            'ADMISSION_YEAR': '2023', 'PHOTO': '', 'REGN_NO': ''})
        # An even semester is examined in May of the session's second year.
        self.assertEqual((rows[2]['SESSION'], rows[2]['YEAR'], rows[2]['MONTH'], rows[2]['GENDER'],
                          rows[2]['ABC_ACCOUNT_ID']), ('2023-2024', '2024', 'MAY', 'F', ''))

    def test_subjects_with_grade_points_on_the_ten_point_scale(self):
        _, rows = self.sheet(batch=2023, semester=1)
        row = rows[0]
        self.assertEqual([(row[f'SUB{n}NM'], row[f'SUB{n}'], row[f'SUB{n}_GRADE'],
                           row[f'SUB{n}_GRADE_POINTS'], row[f'SUB{n}_CREDIT'],
                           row[f'SUB{n}_CREDIT_POINTS']) for n in (1, 2, 3)], [
            ('Mathematics-I', 'NS1001', 'B+', '8', '4', '32'),
            ('Introduction to Profession', 'CS1001', 'S', '0', '1', '0'),
            ('Engineering Mechanics', 'NS1002', 'F', '2', '4', '8'),
        ])
        self.assertEqual((row['TOT_CREDIT'], row['TOT_CREDIT_POINTS']), ('9', '40'))

    def test_a_semester_with_an_f_is_fail_and_others_pass(self):
        _, rows = self.sheet(batch=2023)
        self.assertEqual([r['RESULT'] for r in rows], ['FAIL', 'PASS', 'PASS'])

    def test_a_backlog_cleared_later_is_in_the_row_of_the_term_it_was_passed(self):
        _, rows = self.sheet(batch=2023, semester=3)
        row = rows[0]
        self.assertEqual(row['SESSION'], '2024-2025')
        self.assertEqual([(row['SUB1'], row['SUB1_GRADE']), (row['SUB2'], row['SUB2_GRADE'])],
                         [('CS2003', 'A'), ('NS1002', 'C')])
        # Two subjects in the only row: two subject blocks.
        self.assertNotIn('SUB3', row)

    def test_sgpa_and_cgpa_are_the_transcript_figures_to_one_decimal(self):
        _, rows = self.sheet(batch=2023)
        # Semester 1 SPI: (8*4 + 2*4) / 8 = 5.0. Semester 3 SPI 9.0.
        self.assertEqual((rows[0]['SGPA'], rows[1]['SGPA'], rows[2]['SGPA']), ('5.0', '9.0', '9.0'))
        self.assertTrue(all(r['CGPA'] for r in rows))

    def test_filters(self):
        self.assertEqual({r['RROLL'] for r in self.sheet(batch=2023, batch_id=self.ece.id)[1]},
                         {'23BEC001'})
        self.assertEqual(self.sheet(batch=2023, semester=5)[1], [])
        for params in ({}, {'batch': 'x'}, {'batch': 2023, 'semester': '0'},
                       {'batch': 2023, 'programme_type': 'MBA'}):
            self.assertEqual(self.client.get(URL, params).status_code, 400, params)

    def test_cd_and_x_credits_are_not_in_the_semester_total(self):
        _, rows = self.sheet(batch=2023, semester=2)
        # A (4 credits) counts; CD in NS1002 (4 credits) does not.
        self.assertEqual((rows[0]['TOT_CREDIT'], rows[0]['RESULT']), ('4', 'PASS'))
