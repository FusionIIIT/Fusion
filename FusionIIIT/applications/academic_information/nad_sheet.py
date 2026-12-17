"""The NAD (National Academic Depository) upload sheet.

One row per student and semester, in the exact column order of the NAD
template the office uploads: 38 student and semester columns, then one block
of 13 columns per subject (as many blocks as the student with the most
subjects needs), then 6 closing columns. A column is filled only where Fusion
holds the data; the rest stay blank, as in the sheets uploaded before.

Rules agreed with the office (2026-12-17):

- A semester's row lists every course graded in that term (its session and
  Odd/Even type), so a backlog cleared in a later term appears in that term's
  row, not under its original semester.
- RESULT is FAIL when the row has an F or X grade, PASS otherwise.
- SGPA and CGPA are the transcript's SPI and CPI, to one decimal.
- Grade points are Fusion's grade conversion on the ten-point scale.
- TOT_CREDIT leaves out X and CD credits, as the sheets uploaded before did.
- Summer terms have no row.
"""
from collections import defaultdict
from decimal import ROUND_HALF_UP, Decimal

BEFORE_SUBJECTS = [
    'ORG_NAME', 'ACADEMIC_COURSE_ID', 'COURSE_NAME', 'STREAM', 'SESSION', 'REGN_NO', 'RROLL',
    'CNAME', 'GENDER', 'DOB', 'FNAME', 'MNAME', 'PHOTO', 'MRKS_REC_STATUS', 'RESULT', 'YEAR',
    'MONTH', 'PERCENT', 'DOI', 'CERT_NO', 'SEM', 'TOT_CREDIT', 'TOT_CREDIT_POINTS',
    'TOT_GRADE_POINTS', 'PREV_TOT_CREDIT', 'PREV_TOT_GRADE_POINTS', 'GRAND_TOT_CREDIT_POINTS',
    'GRAND_TOT_CREDIT', 'CGPA', 'REMARKS', 'SGPA', 'ABC_ACCOUNT_ID', 'TERM_TYPE', 'TOT_GRADE',
    'TOT_CGPA', 'GRAND_TOT_GRADE_POINTS', 'TOT_CREDIT_HOURS', 'DEPARTMENT',
]
SUBJECT_FIELDS = ['NM', '', '_CREDIT_HOURS', '_CE1_MRKS', '_CE2_MRKS', '_TH_MRKS', '_PR_MRKS',
                  '_TOT', '_GRADE', '_GRADE_POINTS', '_CREDIT', '_CREDIT_POINTS', '_REMARKS']
AFTER_SUBJECTS = ['GRAND_TOT_CREDIT_HOURS', 'GPA', 'ADMISSION_YEAR', 'TGPA', 'NCRF_LEVEL',
                  'GRAND_TOT_CREDITS']

COURSE_NAMES = {
    'B.TECH': 'BACHELOR OF TECHNOLOGY',
    'B.DES': 'BACHELOR OF DESIGN',
    'M.TECH': 'MASTER OF TECHNOLOGY',
    'M.DES': 'MASTER OF DESIGN',
    'PHD': 'DOCTOR OF PHILOSOPHY',
    'PH.D': 'DOCTOR OF PHILOSOPHY',
}
ROMAN = ['I', 'II', 'III', 'IV', 'V', 'VI', 'VII', 'VIII', 'IX', 'X',
         'XI', 'XII', 'XIII', 'XIV', 'XV', 'XVI', 'XVII', 'XVIII', 'XIX', 'XX']
FAILING = {'F', 'X'}
# Grades whose credits the semester's TOT_CREDIT leaves out, as the sheets uploaded before did.
NOT_IN_CREDIT_TOTAL = {'X', 'CD'}


def columns(subject_blocks):
    """The NAD template's header with ``subject_blocks`` subject blocks."""
    subjects = [f'SUB{n}{field}' for n in range(1, subject_blocks + 1)
                for field in SUBJECT_FIELDS]
    return BEFORE_SUBJECTS + subjects + AFTER_SUBJECTS


def _number(value):
    """'8' for 8.0, '8.5' for 8.5, '' for None."""
    if value is None:
        return ''
    value = Decimal(str(value)).normalize()
    return format(value.quantize(Decimal(1)) if value == value.to_integral() else value, 'f')


def _one_decimal(value):
    return str(Decimal(str(value)).quantize(Decimal('0.1'), rounding=ROUND_HALF_UP))


def _session(academic_year):
    """'2023-24' -> '2023-2024'."""
    start = (academic_year or '')[:4]
    return f'{start}-{int(start) + 1}' if start.isdigit() else (academic_year or '')


def _exam_year_month(academic_year, semester_type):
    """Odd semesters are examined in December of the session's first year,
    even ones in May of its second."""
    start = (academic_year or '')[:4]
    if not start.isdigit():
        return '', ''
    if semester_type == 'Even Semester':
        return str(int(start) + 1), 'MAY'
    return start, 'DECEMBER'


def _apaar_ids(rolls):
    from applications.programme_curriculum.models_student_management import (
        PhdStudentBatchUpload,
        StudentBatchUpload,
    )
    ids = {}
    for model in (StudentBatchUpload, PhdStudentBatchUpload):
        for roll, apaar in (model.objects.filter(roll_number__in=rolls)
                            .exclude(apaar_id__isnull=True).exclude(apaar_id='')
                            .values_list('roll_number', 'apaar_id')):
            ids.setdefault(roll.upper(), apaar.strip())
    return ids


def _terms(grades):
    """Each regular semester's term, {semester_no: (semester_type, academic_year)}:
    the type the transcript gives the semester and the first session its own
    grades were filed in."""
    from applications.academic_information.api.views import _semester_term

    graded = {(g.semester, g.semester_type) for g in grades
              if g.semester and g.semester_type != 'Summer Semester'}
    terms = {}
    for number in sorted({n for n, _ in graded}):
        semester_type = _semester_term(graded, number)
        years = sorted(g.academic_year for g in grades
                       if g.semester == number and g.semester_type == semester_type
                       and g.academic_year)
        terms[number] = (semester_type, years[0] if years else None)
    return terms


def nad_rows(students, semester_no=None):
    """(columns, rows) of the NAD sheet for ``students`` (a Student queryset)."""
    from applications.examination.api.views import (
        calculate_cpi_for_student,
        calculate_spi_for_student,
        grade_conversion,
    )
    from django.db.models import Q

    from applications.academic_procedures.models import course_replacement
    from applications.examination.models import Student_grades

    students = list(students.select_related('id__user', 'batch_id__discipline')
                    .order_by('id_id'))
    rolls = [s.id_id for s in students]
    grades_of = defaultdict(list)
    for grade in (Student_grades.objects.filter(roll_no__in=rolls)
                  .select_related('course_id').order_by('id')):
        grades_of[grade.roll_no].append(grade)
    apaar = _apaar_ids(rolls)

    # Loaded once for all the students instead of once per CPI.
    replacements = defaultdict(list)
    for rep in course_replacement.objects.filter(
        Q(old_course_registration__student_id__in=rolls) |
        Q(new_course_registration__student_id__in=rolls)
    ).select_related('old_course_registration__course_id',
                     'new_course_registration__course_id'):
        for roll in {rep.old_course_registration.student_id_id,
                     rep.new_course_registration.student_id_id}:
            replacements[roll].append(rep)

    credits_before = {}
    records = []
    for student in students:
        grades = grades_of.get(student.id_id, [])
        terms = _terms(grades)
        user, extra = student.id.user, student.id
        programme = (student.programme or '').strip().upper()
        acronym = student.batch_id.discipline.acronym if student.batch_id_id else ''
        ordered = sorted(terms.items())
        for index, (number, (semester_type, academic_year)) in enumerate(ordered):
            if semester_no and number != semester_no:
                continue
            spi, _, _ = calculate_spi_for_student(student, number, semester_type)
            cpi, credits_so_far, points_so_far = calculate_cpi_for_student(
                student, number, semester_type, replacements=replacements[student.id_id])
            previous_credits = None
            if index:
                # Credits behind the CPI at the end of the previous semester.
                prev_number, (prev_type, _) = ordered[index - 1]
                previous_credits = credits_before.get((student.id_id, prev_number))
                if previous_credits is None:
                    previous_credits = calculate_cpi_for_student(
                        student, prev_number, prev_type,
                        replacements=replacements[student.id_id])[1]
            credits_before[(student.id_id, number)] = credits_so_far
            if academic_year:
                in_term = [g for g in grades if g.academic_year == academic_year
                           and g.semester_type == semester_type]
            else:
                in_term = [g for g in grades if g.semester == number
                           and g.semester_type == semester_type]

            subjects, total_credit, total_points = [], Decimal(0), Decimal(0)
            for g in in_term:
                grade = (g.grade or '').strip()
                credit = Decimal(str(g.course_id.credit))
                points = Decimal(str(grade_conversion.get(grade, 0))) * 10
                if grade not in NOT_IN_CREDIT_TOTAL:
                    total_credit += credit
                total_points += credit * points
                subjects.append([g.course_id.name, g.course_id.code, '', '', '', '', '', '',
                                 grade, _number(points), _number(credit),
                                 _number(credit * points), ''])

            year, month = _exam_year_month(academic_year, semester_type)
            dob = extra.date_of_birth
            row = {
                'ACADEMIC_COURSE_ID': programme,
                'COURSE_NAME': COURSE_NAMES.get(programme, ''),
                'STREAM': acronym,
                'SESSION': _session(academic_year),
                'RROLL': student.id_id,
                'CNAME': f'{user.first_name} {user.last_name}'.strip().upper(),
                'GENDER': (extra.sex or '').strip().upper()[:1],
                'DOB': dob.strftime('%d-%m-%Y') if dob else '',
                'FNAME': (student.father_name or '').strip().upper(),
                'MNAME': (student.mother_name or '').strip().upper(),
                'MRKS_REC_STATUS': 'O',
                'RESULT': 'FAIL' if any((g.grade or '').strip() in FAILING
                                        for g in in_term) else 'PASS',
                'YEAR': year,
                'MONTH': month,
                'SEM': ROMAN[number - 1] if number <= len(ROMAN) else str(number),
                'TOT_CREDIT': _number(total_credit),
                'TOT_CREDIT_POINTS': _number(total_points),
                'PREV_TOT_CREDIT': _number(previous_credits),
                'GRAND_TOT_CREDIT_POINTS': _number(points_so_far),
                'GRAND_TOT_CREDIT': _number(credits_so_far),
                'CGPA': _one_decimal(cpi),
                'SGPA': _one_decimal(spi),
                'ABC_ACCOUNT_ID': apaar.get(student.id_id.upper(), ''),
                'DEPARTMENT': acronym,
                'ADMISSION_YEAR': str(student.batch or ''),
            }
            records.append((row, subjects))

    blocks = max((len(subjects) for _, subjects in records), default=0)
    header = columns(blocks)
    rows = []
    for row, subjects in records:
        cells = [row.get(c, '') for c in BEFORE_SUBJECTS]
        for n in range(blocks):
            cells += subjects[n] if n < len(subjects) else [''] * len(SUBJECT_FIELDS)
        cells += [row.get(c, '') for c in AFTER_SUBJECTS]
        rows.append(cells)
    return header, rows
