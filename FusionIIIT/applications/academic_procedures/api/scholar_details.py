"""One scholar's thesis record and semester results.

Whoever has the scholar on their Scholar List may open the thesis record.
Grades go to the supervisors, the Dean and the academic office, not to an HOD,
and only once they are announced: a supervisor sees what the student sees.
"""
import datetime

from django.shortcuts import get_object_or_404
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from applications.academic_procedures.external_supervisor import external_co_supervisor
from applications.academic_procedures.models import (
    ComprehensiveExam, OpenSeminar, ProgressSeminarEntry, TeachingCreditAllocation)
from applications.examination.api.views import (
    make_label, result_declared_for, term_result)
from applications.examination.models import Student_grades

from .scholar_list import reader_scope, scholar_row, visible_scholars


def _proposal(student, proposal):
    external = external_co_supervisor(student, proposal)
    return {
        'category': proposal.category,
        'broad_area': proposal.broad_area,
        'research_theme': proposal.research_theme,
        'external_name': external,
        'external_discipline': proposal.external_discipline if external else '',
        'external_institution': proposal.external_institution if external else '',
        'submitted_on': proposal.created_at.date().isoformat(),
        'committee': [
            member.member.id.user.get_full_name() or member.member_id
            for member in proposal.committee.select_related('member__id__user').order_by('id')],
    }


def _registration_grade(registration):
    """'SX' for two announced blocks, a number for a PG final thesis, or None."""
    announced = [e for e in registration.evaluations.all() if e.announced]
    for evaluation in announced:
        if evaluation.numeric_grade is not None:
            return str(evaluation.numeric_grade)
    blocks = sorted((e for e in announced if e.grade), key=lambda e: e.block_number)
    return ''.join(e.grade for e in blocks) or None


def _registrations(student, with_grades):
    registrations = (student.thesis_registrations.select_related('semester')
                     .prefetch_related('evaluations').order_by('semester__semester_no'))
    return [{
        'semester': registration.semester.semester_no,
        'academic_session': registration.academic_session or '',
        'credits': registration.credits,
        'status': registration.get_status_display(),
        'grade': _registration_grade(registration) if with_grades else None,
    } for registration in registrations]


def _latest_attempt(record):
    return record.attempts.order_by('-attempt_number').first()


def _milestones(student, proposal, row):
    """Everything on the way to the defence that Fusion has a record of."""
    found = []

    def add(name, status, date=None, semester=None):
        found.append({'name': name, 'semester': semester, 'status': status,
                      'date': date.isoformat() if date else None})

    for seminar in (ProgressSeminarEntry.objects.filter(thesis__student=student)
                    .exclude(status='draft').select_related('semester')
                    .order_by('semester__semester_no', 'version')):
        add('Progress seminar', seminar.get_status_display(), seminar.seminar_date,
            seminar.semester.semester_no if seminar.semester else None)
    for credit in (TeachingCreditAllocation.objects.filter(student=student)
                   .select_related('semester').order_by('semester__semester_no', 'id')):
        add('Teaching credit', credit.get_result_display() or credit.get_status_display(),
            semester=credit.semester.semester_no)
    exam = ComprehensiveExam.objects.filter(student=student).first()
    if exam:
        attempt = _latest_attempt(exam)
        add('Comprehensive examination', exam.get_status_display(),
            attempt.exam_date if attempt else exam.proposed_exam_date)
    seminar = OpenSeminar.objects.filter(student=student).first()
    if seminar:
        attempt = _latest_attempt(seminar)
        add('Open seminar', seminar.get_status_display(),
            attempt.seminar_date if attempt else seminar.proposed_date)
    submission = getattr(proposal, 'submission', None)
    if submission:
        add('Thesis submission', submission.get_status_display(), submission.submitted_at.date())
    pg_submission = getattr(proposal, 'pg_submission', None)
    if pg_submission:
        add('Thesis submission', 'Submitted', pg_submission.submitted_at.date())
    if row['defence_date']:
        found.append({'name': 'Thesis defence', 'semester': None, 'date': row['defence_date'],
                      'status': ('Defended' if row['defence_date'] <= datetime.date.today().isoformat()
                                 else 'Scheduled')})
    return found


def _results(student):
    """Every term with grades; an unannounced one is named and nothing more."""
    terms = sorted(
        Student_grades.objects.filter(roll_no=student.pk)
        .values_list('semester', 'semester_type').distinct(),
        key=lambda term: (term[0], term[1] == 'Summer Semester'))
    results = []
    for semester, semester_type in terms:
        label = make_label(semester, semester_type or '')
        if result_declared_for(student, semester, semester_type):
            results.append({'label': label, 'announced': True,
                            **term_result(student, semester, semester_type)})
        else:
            results.append({'label': label, 'announced': False})
    return results


@api_view(['GET'])
@permission_classes([IsAuthenticated])
def scholar_details(request, roll_no):
    """GET /scholars/<roll_no>/ -> {scholar, proposal, registrations, milestones, results}

    `results` is null for a reader who may not see grades.
    """
    scope = reader_scope(request.user)
    students, proposals = visible_scholars(scope)
    student = get_object_or_404(students, pk=roll_no)
    proposal = proposals.get(student.pk)
    with_grades = scope.name != 'discipline'
    row = scholar_row(student, proposal, datetime.date.today(), scope.faculty_id)
    return Response({
        'scholar': row,
        'proposal': _proposal(student, proposal) if proposal else None,
        'registrations': _registrations(student, with_grades),
        'milestones': _milestones(student, proposal, row),
        'results': _results(student) if with_grades else None,
    })
