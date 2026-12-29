import datetime
import json
import io
import logging
import time
import zipfile
import pandas as pd
from applications.academic_information.student_status import (
    locked_roll_nos, status_label, unlocked_q,
)
from applications.academic_information.semester_drop import not_dropped_q
from applications.academic_information.pg_registration_report import is_pg_or_phd, pg_phd_rows
from io import BytesIO
from xlsxwriter.workbook import Workbook
from django.contrib.auth import get_user_model
from django.contrib.auth.decorators import login_required
import xlsxwriter
from applications.academic_procedures.models import course_registration
from applications.academic_information.utils import (
    allocate, allocation_year_problem, check_for_registration_complete,
    publish_allocations,
)
from applications.globals.models import (HoldsDesignation,Designation)
from django.shortcuts import get_object_or_404
from django.forms.models import model_to_dict
from rest_framework.permissions import IsAuthenticated
from rest_framework.authentication import TokenAuthentication
from rest_framework import status
from rest_framework.decorators import api_view, permission_classes,authentication_classes
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from applications.globals.models import User,ExtraInfo
from applications.academic_information.models import Student, Course, Curriculum, Curriculum_Instructor, Student_attendance, Meeting, Calendar, Holiday, Grades, Spi, Timetable, Exam_timetable
from applications.programme_curriculum.models import Course as Courses, CourseSlot, Batch, Semester, CourseInstructor, ThesisSlot, offering_year
from applications.academic_procedures.models import InitialRegistration, FinalRegistration, Assignment, StipendRequest
from . import serializers
from rest_framework.generics import ListCreateAPIView
from django.views.decorators.csrf import csrf_exempt
from django.http import HttpResponse, JsonResponse
from django.db.models import Q
from applications.globals.decorators import role_required
from applications.globals.programme_scope import ALL_ACAD_ROLES
from applications.globals.api.views import resolve_audience_recipients
from applications.globals.programme_scope import PROGRAMME_NAMES_BY_SCOPE
from applications.notifications_extension.bulk import notify_many
from django.core.cache import cache
from django.db import connection, transaction

logger = logging.getLogger(__name__)


def _student_programme_q(programme_type):
    scope = (programme_type or '').strip().upper()
    names = PROGRAMME_NAMES_BY_SCOPE.get(scope)
    if names:
        return (
            Q(batch_id__curriculum__programme__category=scope)
            | Q(programme__in=names)
        )
    return Q(programme=programme_type)


def _student_programme_sql(programme_type):
    scope = (programme_type or '').strip().upper()
    names = PROGRAMME_NAMES_BY_SCOPE.get(scope)
    if names:
        return (
            " AND (p.category = %s OR s.programme IN %s)",
            [scope, tuple(names)],
        )
    return " AND s.programme = %s", [programme_type]

@api_view(['GET'])
@permission_classes([IsAuthenticated])
@authentication_classes([TokenAuthentication])
def student_api(request):

    if request.method == 'GET':
        student = Student.objects.all()
        student_serialized = serializers.StudentSerializers(student,many=True).data
        resp = {
            'students' : student_serialized,
        }
        return Response(data=resp,status=status.HTTP_200_OK)


@api_view(['GET'])
# @permission_classes([IsAuthenticated])
# @authentication_classes([TokenAuthentication])
def course_api(request):

    if request.method == 'GET':
        course = Course.objects.all()
        course_serialized = serializers.CourseSerializer(course,many=True).data
        resp = {
            'courses' : course_serialized,
        }
        return Response(data=resp,status=status.HTTP_200_OK)
 


@api_view(['GET'])
@permission_classes([IsAuthenticated])
@authentication_classes([TokenAuthentication])
def curriculum_api(request):

    if request.method == 'GET':
        curriculum = Curriculum.objects.all()
        curriculum_serialized = serializers.CurriculumSerializer(curriculum,many=True).data
        resp = {
            'curriculum' : curriculum_serialized,
        }
        return Response(data=resp,status=status.HTTP_200_OK)


@api_view(['GET'])
@permission_classes([IsAuthenticated])
@authentication_classes([TokenAuthentication])
def meeting_api(request):

    if request.method == 'GET':
        meeting = Meeting.objects.all()
        meeting_serialized = serializers.MeetingSerializers(meeting,many=True).data
        resp = {
            'meeting' : meeting_serialized,
        }
        return Response(data=resp,status=status.HTTP_200_OK)


# @api_view(['GET'])
# @permission_classes([IsAuthenticated])
# @authentication_classes([TokenAuthentication])
# def calendar_api(request):

#     if request.method == 'GET':
#         calendar = Calendar.objects.all()
#         calendar_serialized = serializers.CalendarSerializers(calendar,many=True).data
#         resp = {
#             'calendar' :calendar_serialized,
#         }
#         return Response(data=resp,status=status.HTTP_200_OK)
    
# class ListCalendarView(ListCreateAPIView):
#     permission_classes = [IsAuthenticated]
#     authentication_classes=[TokenAuthentication]
#     serializer_class = serializers.CalendarSerializers
#     queryset = Calendar.objects.all()

# @api_view(['PUT'])
# @permission_classes([IsAuthenticated])
# @authentication_classes([TokenAuthentication])
# def update_calendar(request):
#     if request.method == "PUT":
#         id = request.data.get("id")
#         instance = Calendar.objects.get(pk = id)
#         instance.from_date = request.data.get("from_date")
#         instance.to_date = request.data.get("to_date")
#         instance.description = request.data.get("description")
#         instance.save()
        
#         return Response({"message": "Updated successfully!"})

# @api_view(['POST'])
# @permission_classes([IsAuthenticated])
# @authentication_classes([TokenAuthentication])
# def add_calendar(request):
#     if request.method == "POST":
#         from_date = request.data.get("from_date")
#         to_date = request.data.get("to_date")
#         description = request.data.get("description")
#         Calendar.objects.create(from_date=from_date, to_date=to_date, description=description)
        
#         return Response({"message": "Created successfully!"})
    
# @api_view(['DELETE'])
# @permission_classes([IsAuthenticated])
# @authentication_classes([TokenAuthentication])
# def delete_calendar(request):
#     id = request.data.get("id")  # Get the ID from request body

#     try:
#         instance = Calendar.objects.get(pk=id)
#         instance.delete()
#         return Response({"message": "Deleted successfully!"}, status=200)
#     except Calendar.DoesNotExist:
#         return Response({"error": "Calendar entry not found"}, status=404)

@api_view(['GET'])
@permission_classes([IsAuthenticated])
@authentication_classes([TokenAuthentication])
def holiday_api(request):

    if request.method == 'GET':
        holiday = Holiday.objects.all()
        holiday_serialized = serializers.HolidaySerializers(holiday,many=True).data
        resp = {
            'holiday' : holiday_serialized,
        }
        return Response(data=resp,status=status.HTTP_200_OK)


@api_view(['GET'])
@permission_classes([IsAuthenticated])
@authentication_classes([TokenAuthentication])
def timetable_api(request):

    if request.method == 'GET':
        timetable = Timetable.objects.all()
        timetable_serialized = serializers.TimetableSerializers(timetable,many=True).data
        resp = {
            'timetable' : timetable_serialized,
        }
        return Response(data=resp,status=status.HTTP_200_OK)


@api_view(['GET'])
@permission_classes([IsAuthenticated])
@authentication_classes([TokenAuthentication])
def exam_timetable_api(request):

    if request.method == 'GET':
        exam_timetable = Exam_timetable.objects.all()
        exam_timetable_serialized = serializers.Exam_timetableSerializers(exam_timetable,many=True).data
        resp = {
            'exam_timetable' : exam_timetable_serialized,
        }
        return Response(data=resp,status=status.HTTP_200_OK)


@api_view(['GET'])
@permission_classes([IsAuthenticated])
@authentication_classes([TokenAuthentication])
def curriculum_instructor_api(request):

    if request.method == 'GET':
        curriculum_instructor = Curriculum_Instructor.objects.all()
        curriculum_instructor_serialized = serializers.CurriculumInstructorSerializer(curriculum_instructor,many=True).data
        resp = {
            'curriculum_instructor' : curriculum_instructor_serialized,
        }
        return Response(data=resp,status=status.HTTP_200_OK)


@api_view(['GET'])
@permission_classes([IsAuthenticated])
@authentication_classes([TokenAuthentication])
def student_attendance_api(request):

    if request.method == 'GET':
        student_attendance = Student_attendance.objects.all()
        student_attendance_serialized = serializers.Student_attendanceSerializers(student_attendance,many=True).data
        resp = {
            'student_attendance' : student_attendance_serialized,
        }
        return Response(data=resp,status=status.HTTP_200_OK)


@api_view(['GET'])
@permission_classes([IsAuthenticated])
@authentication_classes([TokenAuthentication])
def grades_api(request):

    if request.method == 'GET':
        grades = Grades.objects.all()
        grades_serialized = serializers.GradesSerializers(grades,many=True).data
        resp = {
            'grades' : grades_serialized,
        }
        return Response(data=resp,status=status.HTTP_200_OK)


@api_view(['GET'])
@permission_classes([IsAuthenticated])
@authentication_classes([TokenAuthentication])
def spi_api(request):

    if request.method == 'GET':
        spi = Spi.objects.all()
        spi_serialized = serializers.SpiSerializers(spi,many=True).data
        resp = {
            'spi' : spi_serialized,
        }
        return Response(data=resp,status=status.HTTP_200_OK)

@api_view(['POST'])
@permission_classes([IsAuthenticated])
@authentication_classes([TokenAuthentication])
@role_required(['acadadmin'])
def check_allocation_api(request):
    """
    API to check the allocation status for a given batch, semester, year, and programme_type.
    Uses the utility function to avoid code repetition.
    """
    try:
        batch = request.data.get('batch')
        sem = request.data.get('sem')
        year = request.data.get('year')
        programme_type = request.data.get('programme_type')

        if not batch or not sem or not year:
            return Response(
                {"status": -3, "message": "Batch, semester, and year are required"},
                status=status.HTTP_400_BAD_REQUEST
            )
        
        try:
            batch = int(batch)
            sem = int(sem)
            int(year)
        except ValueError:
            return Response(
                {"status": -3, "message": "Invalid batch, semester or year value"},
                status=status.HTTP_400_BAD_REQUEST
            )

        problem = allocation_year_problem(batch, sem, year, programme_type)
        if problem:
            return Response({"status": -3, "message": problem},
                            status=status.HTTP_400_BAD_REQUEST)

        result = check_for_registration_complete(batch, sem, year, programme_type)

        # Older allocations stopped at FinalRegistration.  Checking one now
        # also publishes any missing course_registration rows, so all academic
        # consumers immediately see the same allocation without a separate
        # Verify Registration step.
        if result.get("status") == 2:
            result["publication"] = publish_allocations(
                batch, sem, year, programme_type)
            result["message"] = "Courses already allocated and published"

        # Map status values to appropriate HTTP codes
        status_code_map = {
            -3: status.HTTP_404_NOT_FOUND,
            -2: status.HTTP_403_FORBIDDEN,
            -1: status.HTTP_200_OK,
             1: status.HTTP_200_OK,
             2: status.HTTP_200_OK,
        }

        return Response(result, status=status_code_map.get(result["status"], status.HTTP_500_INTERNAL_SERVER_ERROR))

    except Exception as e:
        return Response(
            {"status": -3, "message": f"Internal Server Error: {str(e)}"},
            status=status.HTTP_500_INTERNAL_SERVER_ERROR
        )

@api_view(['POST'])
@permission_classes([IsAuthenticated])
@authentication_classes([TokenAuthentication])
@role_required(['acadadmin'])
def start_allocation_api(request):
    if request.method != "POST":
        return JsonResponse({"error": "Invalid request method"}, status=400)

    try:
        data = json.loads(request.body.decode('utf-8'))
        batch = data.get("batch")
        semester = data.get("semester")
        year = data.get("year")
        programme_type = data.get("programme_type")

        if not batch or not semester or not year:
            return JsonResponse({"error": "Missing required fields"}, status=400)

        try:
            batch = int(batch)
            semester = int(semester)
            int(year)
        except (TypeError, ValueError):
            return JsonResponse({"error": "Batch, semester and year must be numbers"}, status=400)

        problem = allocation_year_problem(batch, semester, year, programme_type)
        if problem:
            return JsonResponse({"error": problem}, status=400)

        skip_course_ids = data.get("skip_course_ids") or []
        if not isinstance(skip_course_ids, list):
            return JsonResponse({"error": "skip_course_ids must be a list"}, status=400)
        try:
            skip_course_ids = [int(c) for c in skip_course_ids]
        except (TypeError, ValueError):
            return JsonResponse({"error": "skip_course_ids must be course ids"}, status=400)

        mock_request = type('MockRequest', (), {})()
        mock_request.POST = {'batch': batch, 'sem': semester, 'year': year,
                             'programme_type': programme_type,
                             'skip_course_ids': skip_course_ids}

        return allocate(mock_request)

    except json.JSONDecodeError:
        return JsonResponse({"error": "Invalid JSON format"}, status=400)

    except Exception as e:
        logger.exception("start_allocation_api failed")
        return JsonResponse({"error": f"{type(e).__name__}: {e}"}, status=500)


@api_view(['POST'])
@permission_classes([IsAuthenticated])
@authentication_classes([TokenAuthentication])
@role_required(['acadadmin'])
def add_course_to_slots_api(request):
    """Adds one course to the CourseSlot rows it was flagged as missing from."""
    course_id = request.data.get('course_id')
    slot_ids = request.data.get('slot_ids') or []

    if not course_id or not slot_ids:
        return Response({'status': -1, 'message': 'course_id and slot_ids are required'},
                        status=status.HTTP_400_BAD_REQUEST)
    if not isinstance(slot_ids, list):
        return Response({'status': -1, 'message': 'slot_ids must be a list'},
                        status=status.HTTP_400_BAD_REQUEST)

    try:
        course = Courses.objects.get(id=int(course_id))
    except (Courses.DoesNotExist, TypeError, ValueError):
        return Response({'status': -1, 'message': 'No such course'},
                        status=status.HTTP_404_NOT_FOUND)

    slots = CourseSlot.objects.filter(id__in=[int(s) for s in slot_ids])
    found = {s.id for s in slots}
    missing = [s for s in slot_ids if int(s) not in found]
    if missing:
        return Response({'status': -1, 'message': f'Unknown course slot(s): {missing}'},
                        status=status.HTTP_404_NOT_FOUND)

    added = []
    with transaction.atomic():
        for slot in slots:
            if not slot.courses.filter(id=course.id).exists():
                slot.courses.add(course)
                added.append({'slot_id': slot.id, 'slot_name': slot.name})

    return Response({
        'status': 1,
        'message': f'{course.code} added to {len(added)} slot(s)',
        'course_code': course.code,
        'added': added,
    }, status=status.HTTP_200_OK)


def _semester_type(sem):
    return "Even Semester" if int(sem) % 2 == 0 else "Odd Semester"


def _academic_year_label(year, sem_type):
    y = int(year)
    if sem_type == "Even Semester":
        return f"{y - 1}-{str(y)[2:]}"
    return f"{y}-{str(y + 1)[2:]}"


def _get_instructor_name(course_id, year_int, sem_type):
    ci = CourseInstructor.objects.filter(
        course_id=course_id, year=year_int, semester_type=sem_type
    ).select_related('instructor_id__id__user').first()
    if ci:
        return f"{ci.instructor_id.id.user.first_name} {ci.instructor_id.id.user.last_name}".strip() or "TBA"
    return "TBA"


@api_view(['POST'])
@permission_classes([IsAuthenticated])
@authentication_classes([TokenAuthentication])
@role_required(['acadadmin'])
def get_allocation_results(request):
    batch = request.data.get('batch')
    sem = request.data.get('sem')
    year = request.data.get('year')
    programme_type = request.data.get('programme_type', 'UG')

    if not batch or not sem:
        return Response({"status": -1, "message": "batch and sem are required"}, status=status.HTTP_400_BAD_REQUEST)

    try:
        batch = int(batch)
        sem = int(sem)
        year_int = int(year) if year else None
    except (ValueError, TypeError):
        return Response({"status": -1, "message": "Invalid batch, sem, or year"}, status=status.HTTP_400_BAD_REQUEST)

    sem_type = _semester_type(sem)
    academic_year = _academic_year_label(year_int, sem_type) if year_int else ""

    filters = Q(semester_id__semester_no=sem) & Q(student_id__batch=batch)
    if programme_type:
        filters &= Q(student_id__batch_id__curriculum__programme__category=programme_type)

    registrations = FinalRegistration.objects.filter(filters).select_related(
        'student_id__id__user',
        'student_id__batch_id__discipline',
        'course_id',
    ).order_by('student_id__id__id')

    student_map = {}
    course_map = {}

    for reg in registrations:
        s = reg.student_id
        sid = s.id.id
        full_name = f"{s.id.user.first_name} {s.id.user.last_name}".strip() or s.id.user.username
        email = s.id.user.email or ""
        try:
            discipline = s.batch_id.discipline.acronym if s.batch_id and s.batch_id.discipline else "General"
        except Exception:
            discipline = "General"

        c = reg.course_id
        cid = c.id

        if sid not in student_map:
            student_map[sid] = {"student_id": sid, "student_name": full_name, "batch": s.batch, "courses": []}
        student_map[sid]["courses"].append({
            "id": cid, "code": c.code, "name": c.name,
        })

        if cid not in course_map:
            instructor = _get_instructor_name(cid, year_int, sem_type) if year_int else "TBA"
            course_map[cid] = {
                "course_db_id": cid,
                "course_code": c.code,
                "course_name": c.name,
                "instructor": instructor,
                "students": [],
            }
        course_map[cid]["students"].append({
            "roll_no": sid,
            "full_name": full_name,
            "discipline": discipline,
            "email": email,
            "registration_type": reg.registration_type,
        })

    return Response({
        "status": 1,
        "semester_type": sem_type,
        "academic_year": academic_year,
        "programme_type": programme_type,
        "student_wise": list(student_map.values()),
        "course_wise": list(course_map.values()),
    })


def _build_allocation_excel(course, students, sem_type, academic_year, programme_type, instructor):
    from openpyxl import Workbook as OXWorkbook
    from openpyxl.styles import Font, PatternFill, Alignment, Border, Side

    wb = OXWorkbook()
    ws = wb.active
    ws.title = "Student List"

    for i, w in enumerate([8, 15, 30, 15, 35, 18, 15], 1):
        ws.column_dimensions[chr(64 + i)].width = w

    header_font = Font(bold=True, color="FFFFFF")
    header_fill = PatternFill(start_color="366092", end_color="366092", fill_type="solid")
    thin = Side(style="thin")
    thin_border = Border(left=thin, right=thin, top=thin, bottom=thin)

    ws.merge_cells('A1:G1')
    ws['A1'] = "PDPM INDIAN INSTITUTE OF INFORMATION TECHNOLOGY, DESIGN AND MANUFACTURING JABALPUR"
    ws['A1'].font = Font(bold=True, size=9)
    ws['A1'].alignment = Alignment(horizontal="center")

    ws.merge_cells('A2:G2')
    ws['A2'] = f"{sem_type.upper()}, {academic_year}"
    ws['A2'].font = Font(bold=True, size=12)
    ws['A2'].alignment = Alignment(horizontal="center")

    for row_num, text in enumerate([
        f"Course No: {course.code}",
        f"Course Title: {course.name}",
        f"Instructor: {instructor}",
        f"List Type: All Enrolled Students ({programme_type} Only)",
    ], start=3):
        ws.merge_cells(f'A{row_num}:G{row_num}')
        ws[f'A{row_num}'] = text
        ws[f'A{row_num}'].alignment = Alignment(horizontal="left", vertical="center")

    headers = ['Sl. No', 'Roll No', 'Name', 'Discipline', 'Email', 'Reg. Type', 'Signature']
    for col, hdr in enumerate(headers, 1):
        cell = ws.cell(row=8, column=col, value=hdr)
        cell.font = header_font
        cell.fill = header_fill
        cell.alignment = Alignment(horizontal="center")

    for idx, stu in enumerate(students, 1):
        ws.append([idx, stu['roll_no'], stu['full_name'], stu['discipline'], stu['email'], stu['registration_type'], ''])

    for row in range(8, ws.max_row + 1):
        for col in range(1, 8):
            ws.cell(row=row, column=col).border = thin_border

    buf = BytesIO()
    wb.save(buf)
    buf.seek(0)
    return buf


def _fetch_course_students(batch, sem, course_db_id, programme_type):
    filters = (
        Q(semester_id__semester_no=sem)
        & Q(student_id__batch=batch)
        & Q(course_id=course_db_id)
    )
    if programme_type:
        filters &= Q(student_id__batch_id__curriculum__programme__category=programme_type)

    regs = FinalRegistration.objects.filter(filters).select_related(
        'student_id__id__user', 'student_id__batch_id__discipline', 'course_id'
    ).order_by('student_id__id__id')

    students = []
    for reg in regs:
        s = reg.student_id
        try:
            discipline = s.batch_id.discipline.acronym if s.batch_id and s.batch_id.discipline else "General"
        except Exception:
            discipline = "General"
        students.append({
            "roll_no": s.id.id,
            "full_name": f"{s.id.user.first_name} {s.id.user.last_name}".strip() or s.id.user.username,
            "discipline": discipline,
            "email": s.id.user.email or "",
            "registration_type": reg.registration_type,
        })
    return regs, students


@api_view(['POST'])
@permission_classes([IsAuthenticated])
@authentication_classes([TokenAuthentication])
@role_required(['acadadmin'])
def export_allocation_course(request):
    batch = request.data.get('batch')
    sem = request.data.get('sem')
    year = request.data.get('year')
    programme_type = request.data.get('programme_type', 'UG')
    course_db_id = request.data.get('course_db_id')

    if not all([batch, sem, course_db_id]):
        return Response({"error": "batch, sem, and course_db_id are required"}, status=status.HTTP_400_BAD_REQUEST)

    try:
        batch = int(batch)
        sem = int(sem)
        year_int = int(year) if year else None
        course_db_id = int(course_db_id)
    except (ValueError, TypeError):
        return Response({"error": "Invalid parameters"}, status=status.HTTP_400_BAD_REQUEST)

    sem_type = _semester_type(sem)
    academic_year = _academic_year_label(year_int, sem_type) if year_int else str(year_int)

    regs, students = _fetch_course_students(batch, sem, course_db_id, programme_type)
    if not regs.exists():
        return Response({"error": "No allocation data found"}, status=status.HTTP_404_NOT_FOUND)

    course = regs.first().course_id
    instructor = _get_instructor_name(course_db_id, year_int, sem_type) if year_int else "TBA"

    buf = _build_allocation_excel(course, students, sem_type, academic_year, programme_type, instructor)
    filename = f"{batch}_Sem{sem}_{course.code}.xlsx"
    response = HttpResponse(buf.getvalue(), content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
    response['Content-Disposition'] = f'attachment; filename="{filename}"'
    return response


@api_view(['POST'])
@permission_classes([IsAuthenticated])
@authentication_classes([TokenAuthentication])
@role_required(['acadadmin'])
def export_all_allocation_courses(request):
    import zipfile

    batch = request.data.get('batch')
    sem = request.data.get('sem')
    year = request.data.get('year')
    programme_type = request.data.get('programme_type', 'UG')

    if not all([batch, sem]):
        return Response({"error": "batch and sem are required"}, status=status.HTTP_400_BAD_REQUEST)

    try:
        batch = int(batch)
        sem = int(sem)
        year_int = int(year) if year else None
    except (ValueError, TypeError):
        return Response({"error": "Invalid parameters"}, status=status.HTTP_400_BAD_REQUEST)

    sem_type = _semester_type(sem)
    academic_year = _academic_year_label(year_int, sem_type) if year_int else str(year_int)

    filters = Q(semester_id__semester_no=sem) & Q(student_id__batch=batch)
    if programme_type:
        filters &= Q(student_id__batch_id__curriculum__programme__category=programme_type)

    course_ids = FinalRegistration.objects.filter(filters).values_list('course_id', flat=True).distinct()

    zip_buf = BytesIO()
    with zipfile.ZipFile(zip_buf, 'w', zipfile.ZIP_DEFLATED) as zf:
        for cid in course_ids:
            regs, students = _fetch_course_students(batch, sem, cid, programme_type)
            if not regs.exists():
                continue
            course = regs.first().course_id
            instructor = _get_instructor_name(cid, year_int, sem_type) if year_int else "TBA"
            xl_buf = _build_allocation_excel(course, students, sem_type, academic_year, programme_type, instructor)
            zf.writestr(f"{batch}_Sem{sem}_{course.code}.xlsx", xl_buf.getvalue())

    zip_buf.seek(0)
    zip_filename = f"{batch}_Sem{sem}_AllCourses.zip"
    response = HttpResponse(zip_buf.getvalue(), content_type='application/zip')
    response['Content-Disposition'] = f'attachment; filename="{zip_filename}"'
    return response


def parse_academic_year(academic_year, semester_type):
    """
    Parse academic_year string (e.g., "2024-25") and determine the working_year based on semester type.
    For Odd Semester, working_year = first part (e.g., 2024).
    For Even Semester, working_year = second part prefixed by '20' (e.g., 2025 if academic_year is "2024-25").
    The session is set to the academic_year string.
    """
    parts = academic_year.split("-")
    if len(parts) != 2:
        raise ValueError("Invalid academic year format. Expected format like '2024-25'.")
    first_year = parts[0].strip()
    second_year = parts[1].strip()
    if semester_type == "Odd Semester":
        working_year = int(first_year)
    elif semester_type == "Even Semester":
        working_year = int("20" + second_year)
    else:
        # For any other semester type (e.g., Summer Semester) use the first year by default.
        working_year = int("20"+second_year)
    return working_year


# Who may open Generate Student List: the course roll list preview, its Excel
# download and the all-courses ZIP. Students may view any course's roll list.
ROLL_LIST_ROLES = [
    'acadadmin', 'Associate Professor', 'Professor', 'Assistant Professor',
    'Dean Academic', 'Student',
]


@api_view(['POST'])
@authentication_classes([TokenAuthentication])
@permission_classes([IsAuthenticated])
@role_required(ROLL_LIST_ROLES)
def generate_xlsheet_api(request):
    try:
        start_time = time.time()
        
        # Get parameters
        course_id = int(request.data.get('course'))
        academic_year = request.data.get('academic_year')
        semester_type = request.data.get('semester_type')
        list_type = request.data.get('list_type', '').strip()
        programme_type = request.data.get('programme_type', '').strip()
        section = (request.data.get('section') or '').strip().upper()
        preview_only = request.data.get('preview_only', False)

        if not list_type:
            list_type = None
        if not programme_type:
            programme_type = None
        
        if not all([course_id, academic_year, semester_type]):
            return Response({
                'error': 'Missing required parameters: course, academic_year, semester_type'
            }, status=status.HTTP_400_BAD_REQUEST)
        cache_key = f"student_list_{course_id}_{academic_year.replace('-', '_')}_{semester_type.replace(' ', '_')}_{(list_type or 'all').replace(' ', '_')}_{(programme_type or 'all').replace(' ', '_')}_{section or 'allsec'}"
        
        cached_data = cache.get(cache_key)
        if cached_data and not preview_only:
            students, course_info = cached_data
        else:
            sql = """
            SELECT DISTINCT
                u.username as roll_no,
                u.first_name,
                u.last_name,
                CONCAT(u.first_name, ' ', u.last_name) as full_name,
                COALESCE(d.acronym, 'General') as discipline,
                u.email,
                cr.registration_type,
                c.code as course_code,
                c.name as course_name,
                s.programme,
                COALESCE(ci.section_label, s.section) as section
            FROM course_registration cr
            INNER JOIN globals_extrainfo ei ON cr.student_id_id = ei.id
            INNER JOIN auth_user u ON ei.user_id = u.id
            LEFT JOIN academic_information_student s ON ei.id = s.id_id
            LEFT JOIN programme_curriculum_batch b ON s.batch_id_id = b.id
            LEFT JOIN programme_curriculum_curriculum cur ON b.curriculum_id = cur.id
            LEFT JOIN programme_curriculum_programme p ON cur.programme_id = p.id
            LEFT JOIN programme_curriculum_discipline d ON b.discipline_id = d.id
            INNER JOIN programme_curriculum_course c ON cr.course_id_id = c.id
            LEFT JOIN programme_curriculum_courseinstructor ci ON cr.course_instructor_id = ci.id
            WHERE cr.session = %s
                AND cr.semester_type = %s
                AND cr.course_id_id = %s
            """

            params = [academic_year, semester_type, course_id]
            
            # Add list_type filter if specified
            if list_type:
                if list_type.lower() == 'backlog_improvement':
                    sql += " AND cr.registration_type IN ('Backlog', 'Improvement')"
                else:
                    sql += " AND cr.registration_type = %s"
                    params.append(list_type)
            
            # Add programme_type filter if specified
            if programme_type:
                programme_sql, programme_params = _student_programme_sql(programme_type)
                sql += programme_sql
                params.extend(programme_params)

            # Section = the course offering's section (course_instructor), else home section.
            if section:
                sql += " AND COALESCE(ci.section_label, s.section) = %s"
                params.append(section)

            sql += " ORDER BY u.username"
            try:
                with connection.cursor() as cursor:
                    start_sql = time.time()

                    cursor.execute(sql, params)
                    columns = [col[0] for col in cursor.description]
                    raw_results = cursor.fetchall()
                    students = []
                    for row in raw_results:
                        data = dict(zip(columns, row))
                        students.append({
                            'roll_no': data['roll_no'],
                            'first_name': data['first_name'],
                            'last_name': data['last_name'],
                            'full_name': data['full_name'],
                            'discipline': data['discipline'],
                            'section': data.get('section') or '',
                            'email': data['email'],
                            'registration_type': data['registration_type'],
                            'programme': data.get('programme', '')
                        })
                    
                    sql_time = time.time() - start_sql

                    reg_types = set(student['registration_type'] for student in students)

                    if raw_results:
                        course_info = {
                            'code': raw_results[0][7],  # course_code
                            'name': raw_results[0][8]   # course_name
                        }
                    else:
                        cursor.execute("SELECT code, name FROM programme_curriculum_course WHERE id = %s", [course_id])
                        result = cursor.fetchone()
                        course_info = {'code': result[0], 'name': result[1]} if result else {'code': 'N/A', 'name': 'Unknown'}
            except Exception as e:
                # Debug: logger.error(f"SQL Error in generate_xlsheet_api: {str(e)}")
                return Response({
                    'error': f'Database query failed: {str(e)}',
                    'sql_debug': sql,
                    'params': params
                }, status=500)
            
            cache.set(cache_key, (students, course_info), 300)

        if not list_type:
            list_type_display = "All Enrolled Students"
        elif list_type.lower() == 'backlog_improvement':
            list_type_display = "Backlog & Improvement Students"
        else:
            list_type_display = f"{list_type} Students"
        
        # Add programme type to display name
        if programme_type:
            if programme_type.upper() == 'UG':
                list_type_display += " (UG Only)"
            elif programme_type.upper() == 'PG':
                list_type_display += " (PG Only)"
            else:
                list_type_display += f" ({programme_type} Only)"

        if section:
            list_type_display += f" — Section {section}"

        processing_time = time.time() - start_time
        if preview_only:
            preview_students = students[:350] if len(students) > 350 else students
            
            return Response({
                'students': preview_students,
                'course_info': {
                    'code': course_info['code'],
                    'name': course_info['name'],
                    'academic_year': academic_year,
                    'semester_type': semester_type,
                    'list_type': list_type_display,
                    'total_count': len(students),
                    'preview_count': len(preview_students),
                    'processing_time_ms': round(processing_time * 1000, 2)
                }
            }, status=status.HTTP_200_OK)
        
        # OPTIMIZATION 7: Fast Excel generation with minimal formatting
        from openpyxl import Workbook
        from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
        
        wb = Workbook()
        ws = wb.active
        ws.title = "Student List"
        
        column_widths = [8, 15, 30, 15, 10, 35, 18, 15]
        for i, width in enumerate(column_widths, 1):
            ws.column_dimensions[chr(64 + i)].width = width
        
        # Minimal header formatting (single operation)
        header_font = Font(bold=True, color="FFFFFF")
        header_fill = PatternFill(start_color="366092", end_color="366092", fill_type="solid")
        thin_border = Border(
            left=Side(style="thin"),
            right=Side(style="thin"),
            top=Side(style="thin"),
            bottom=Side(style="thin"),
        )
        
        # Add title rows efficiently
        ws.merge_cells('A1:H1')
        ws['A1'] = "PDPM INDIAN INSTITUTE OF INFORMATION TECHNOLOGY, DESIGN AND MANUFACTURING JABALPUR"
        ws['A1'].font = Font(bold=True, size=9)
        ws['A1'].alignment = Alignment(horizontal="center")
        
        ws.merge_cells('A2:H2')
        ws['A2'] = f"{semester_type.upper()}, {academic_year}"
        ws['A2'].font = Font(bold=True, size=12)
        ws['A2'].alignment = Alignment(horizontal="center")
        
        # Get instructor information
        year_parts = academic_year.split('-')
        if semester_type == "Even Semester":
            year_int = int(year_parts[0]) + 1 
        else:
            year_int = int(year_parts[0])
        
        instructor_name = "TBA"
        _ci_qs = CourseInstructor.objects.filter(course_id=course_id, year=year_int, semester_type=semester_type)
        # When a section is selected, show that section's faculty; else the first offering.
        course_instructor = (_ci_qs.filter(section_label=section).first() if section else None) or _ci_qs.first()
        if course_instructor:
            instructor_name = f"{course_instructor.instructor_id.id.user.first_name} {course_instructor.instructor_id.id.user.last_name}".strip()
        
        # Course details merged into single full-width cells (no borders on metadata rows).
        ws.merge_cells('A3:H3')
        ws['A3'] = f"Course No: {course_info['code']}"
        ws.merge_cells('A4:H4')
        ws['A4'] = f"Course Title: {course_info['name']}"
        ws.merge_cells('A5:H5')
        ws['A5'] = f"Instructor: {instructor_name}"
        ws.merge_cells('A6:H6')
        ws['A6'] = f"List Type: {list_type_display}"

        for row in range(3, 7):
            ws[f'A{row}'].alignment = Alignment(horizontal="left", vertical="center")

        headers = ['Sl. No', 'Roll No', 'Name', 'Discipline', 'Section', 'Email', 'Reg. Type', 'Signature']
        for col, header in enumerate(headers, 1):
            cell = ws.cell(row=8, column=col, value=header)
            cell.font = header_font
            cell.fill = header_fill
            cell.alignment = Alignment(horizontal="center")

        for idx, student in enumerate(students, 1):
            row_data = [
                idx,
                student['roll_no'],
                student['full_name'],
                student['discipline'],
                student.get('section', '') or '—',
                student['email'],
                student['registration_type'],
                ''  # Signature
            ]
            ws.append(row_data)

        # Add borders only to the student list table section (header + data rows).
        last_table_row = ws.max_row
        for row in range(8, last_table_row + 1):
            for col in range(1, 9):
                ws.cell(row=row, column=col).border = thin_border

        from io import BytesIO
        output = BytesIO()
        wb.save(output)
        output.seek(0)
        
        response = HttpResponse(
            output.getvalue(),
            content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
        )

        if not list_type:
            filename_suffix = "All_Enrolled_Students"
        elif list_type.lower() == 'backlog_improvement':
            filename_suffix = "Backlog_Improvement_Students"
        else:
            filename_suffix = f"{list_type.replace(' ', '_')}_Students"

        if programme_type:
            if programme_type.upper() == 'UG':
                filename_suffix += "_UG"
            elif programme_type.upper() == 'PG':
                filename_suffix += "_PG"
            else:
                filename_suffix += f"_{programme_type.replace(' ', '_')}"
        
        if section:
            filename_suffix += f"_Section_{section}"
        filename = f"{course_info['code']}_{filename_suffix}_CourseList.xlsx"
        response['Content-Disposition'] = f'attachment; filename="{filename}"'
        
        total_time = time.time() - start_time
        response['X-Processing-Time'] = f"{round(total_time * 1000, 2)}ms"
        response['X-Student-Count'] = str(len(students))
        
        return response
        
    except Exception as e:
        try:
            error_time = time.time() - start_time
        except:
            error_time = 0
            
        import traceback
        traceback.print_exc()
        
        return Response({
            'error': f'Error: {str(e)}',
            'error_type': str(type(e)),
            'processing_time_ms': round(error_time * 1000, 2)
        }, status=status.HTTP_500_INTERNAL_SERVER_ERROR)

@api_view(['POST'])
@permission_classes([IsAuthenticated])
@authentication_classes([TokenAuthentication])
@role_required(['acadadmin'])
def generate_preregistration_report(request):
    """
    to generate preresgistration report after pre-registration

    @param:
        request - contains metadata about the requested page

    @variables:
        sem - get current semester from current time
        now - get current time
        year - getcurrent year
        batch - gets the batch from form
        sem - stores the next semester
        obj - All the registration details appended into one
        data - Formated data for context
        m - counter for Sl. No (in formated data)
        z - temporary array to add data to variable data
        k -temporary array to add data to formatted array/variable
        output - io Bytes object to write to xlsx file
        book - workbook of xlsx file
        title - formatting variable of title the workbook
        subtitle - formatting variable of subtitle the workbook
        normaltext - formatting variable for normal text
        sheet - xlsx sheet to be rendered
        titletext - formatting variable of title text
        dep - temporary variables
        z - temporary variables for final output
        b - temporary variables for final output
        c - temporary variables for final output
        st - temporary variables for final output

    """
        
    if request.method == "POST":
        sem = request.data.get('semester_no')
        batch_id = request.data.get('batch_branch')
        preview_only = request.data.get('preview_only', False)
        status_filter = request.data.get('status_filter', None)  # "Registered" | "Not Registered" | None

        if not sem or not batch_id:
            return Response({'detail': 'semester_no and batch_branch are required.'}, status=400)

        batch = Batch.objects.filter(id=batch_id).first()
        if not batch:
            return Response({'detail': 'Batch not found.'}, status=404)

        obj = InitialRegistration.objects.filter(student_id__batch_id=batch_id, semester_id__semester_no=sem)



        registered_students = set()
        unregistered_students = set()

        # registered students contains objects of type InitialRegistration
        for stu in obj:
            registered_students.add(stu.student_id)

        # Locked students and those who dropped this semester are not expected
        # to pre-register for it.
        students = Student.objects.filter(
            unlocked_q('id__'), not_dropped_q('', sem), batch_id=batch_id)

        # PG and PhD students never pre-register: their report reads course
        # requests and registrations, thesis registration and thesis proposal.
        pg_phd = is_pg_or_phd(batch)
        if pg_phd:
            semester = Semester.objects.filter(
                curriculum=batch.curriculum, semester_no=sem).first()
            if not semester:
                return Response({'detail': f'Semester {sem} is not in this batch\'s curriculum.'},
                                status=400)
            if not (CourseSlot.objects.filter(semester=semester).exists()
                    or ThesisSlot.objects.filter(semester=semester).exists()):
                # Later PhD semesters have no slots: "Not Registered" would mislead.
                return Response({'detail': (
                    f'Semester {sem} of {batch.name} {batch.discipline.acronym} {batch.year} '
                    'has no course or thesis slots, so there is nothing to register.')},
                    status=400)
            data = pg_phd_rows(students.select_related('id__user', 'id__department'), semester)
            max_width = 1
        else:
            for stu in students:
                if stu not in registered_students:
                    unregistered_students.add(stu)
        

            # for stu in obj:
            #     registered_students.add(stu.student_id)
            # students = Student.objects.filter(batch_id = batch_id)
            # for stu in students:
            #     if stu not in registered_students:
            #         unregistered_students.add(stu)



            data = []
            m = 1
            for i in unregistered_students:
                # z is a row in excel
                z = []
                z.append(m)
                m += 1
                z.append(i.id.user.username)
                z.append(str(i.id.user.first_name)+" "+str(i.id.user.last_name))
                z.append(i.id.department.name)
                z.append('Not Registered')
                data.append(z)

            sem_id = Semester.objects.get(curriculum = batch.curriculum, semester_no = sem)
            course_slots = CourseSlot.objects.all().filter(semester = sem_id)
            max_width = 1
            for student in registered_students:
                #z = []
                # z.append(m)
                # m += 1
                # z.append(i.id.user.username)
                # z.append(str(i.id.user.first_name)+" "+str(i.id.user.last_name))
                # z.append(i.id.department.name)
                # z.append('Registered')
                # data.append(z)
                current_student_registered_courses = InitialRegistration.objects.filter(student_id=student, semester_id__semester_no=sem).all()
                timestamp = current_student_registered_courses.first().timestamp
                #print("current student is ",student.id.user.username)
                #print("timstamp value ",timestamp)
                for slot in course_slots:
                    #print("current slot belongs to ",slot)
                    z = []
                    z.append(m)
                    z.append(student.id.user.username)
                    z.append(str(student.id.user.first_name)+" "+str(student.id.user.last_name))
                    z.append(student.id.department.name)
                    z.append('Registered')
                    z.append(str(timestamp))
                    z.append(str(slot.name))
                
                    choices_of_current_student = InitialRegistration.objects.filter(student_id=student, semester_id__semester_no=sem,course_slot_id = slot).all()
                    max_width = max(max_width,len(choices_of_current_student))

                    for choice in range(1,len(choices_of_current_student)+1):
                        try:
                            current_choice = InitialRegistration.objects.get(student_id=student, semester_id__semester_no=sem, course_slot_id=slot, priority=choice)
                            z.append(str(current_choice.course_id.code) + "-" + str(current_choice.course_id.name))
                        except :
                            z.append("No registration found")
                        # current_choice = InitialRegistration.objects.get(student_id=student, semester_id__semester_no=sem,course_slot_id = slot,priority = choice)
                        # # #print("current choice is ",current_choice)
                        # z.append(str(current_choice.course_id.code)+"-"+str(current_choice.course_id.name))
                
                    data.append(z)
                    m+=1

        # Sort all rows by roll_no (index 1) ascending
        data.sort(key=lambda r: r[1] if len(r) > 1 else '')

        # Apply status filter for export (index 4 holds status string)
        VALID_FILTERS = {"Registered", "Not Registered"}
        if status_filter in VALID_FILTERS:
            data = [r for r in data if (r[4] if len(r) > 4 else '') == status_filter]

        # --- JSON preview mode ---
        if preview_only:
            preview_rows = []
            for row in data:
                if pg_phd:
                    preview_rows.append({
                        'roll_no': row[1], 'name': row[2], 'department': row[3],
                        'status': row[4], 'timestamp': row[5], 'course_slot': row[6],
                        'choices': [row[7]] if row[7] else [],
                        'thesis': row[8], 'supervisor': row[9],
                    })
                    continue
                entry = {
                    'roll_no': row[1] if len(row) > 1 else '',
                    'name': row[2] if len(row) > 2 else '',
                    'department': row[3] if len(row) > 3 else '',
                    'status': row[4] if len(row) > 4 else '',
                    'timestamp': row[5] if len(row) > 5 else '',
                    'course_slot': row[6] if len(row) > 6 else '',
                    'choices': row[7:] if len(row) > 7 else [],
                }
                preview_rows.append(entry)
            return Response({
                'title': "{}: {} {} {} Semester: {}".format(
                    'Registration' if pg_phd else 'Pre-registration',
                    batch.name, batch.discipline.acronym, batch.year, sem
                ),
                'batch_name': "{} {} {}".format(batch.name, batch.discipline.acronym, batch.year),
                'semester': sem,
                'max_choices': max_width,
                # PG/PhD rows: one course per slot row, plus thesis and supervisor.
                'pg_phd': pg_phd,
                'students': preview_rows,
            })

        # --- XLSX export mode ---
        output = BytesIO()

        book = xlsxwriter.Workbook(output,{'in_memory':True})
        title = book.add_format({'bold': True,
                                    'font_size': 22,
                                    'align': 'center',
                                    'valign': 'vcenter'})
        subtitle = book.add_format({'bold': True,
                                    'font_size': 15,
                                    'align': 'center',
                                    'valign': 'vcenter'})
        normaltext = book.add_format({'bold': False,
                                    'font_size': 15,
                                    'align': 'center',
                                    'valign': 'vcenter'})
        sheet = book.add_worksheet()

        # add semester too in title text
        title_text = (("Registration : " if pg_phd else "Pre-registeration : ")+ batch.name + str(" ") + batch.discipline.acronym + str(" ") + str(batch.year) + " Semester : "+str(sem))
        # ??
        sheet.set_default_row(25)
        characters = "ABCDEFGHIJKLMNOPQRSTUVWXYZ"
        # text, formatting
        sheet.merge_range('A2:E2', title_text, title)
        sheet.write_string('A3',"Sl. No",subtitle)
        sheet.write_string('B3',"Roll No",subtitle)
        sheet.write_string('C3',"Name",subtitle)
        sheet.write_string('D3',"Discipline",subtitle)
        sheet.write_string('E3','Status',subtitle)
        sheet.write_string('F3','TimeStamp',subtitle)
        sheet.write_string('G3','Course Slot ID',subtitle)
        if pg_phd:
            for column, heading in (('H', 'Course'), ('I', 'Thesis'), ('J', 'Supervisor')):
                sheet.write_string(column + '3', heading, subtitle)
        else:
            for choice_num  in range(7,7+max_width):
                sheet.write_string(characters[choice_num]+'3','Choice '+str(choice_num-6),subtitle)

        
        # Width of column
        sheet.set_column('A:A',20)
        sheet.set_column('B:B',20)
        sheet.set_column('C:C',50)
        sheet.set_column('D:D',15)
        sheet.set_column('E:E',20)
        sheet.set_column('F:F',40)
        sheet.set_column('G:G',30)
        sheet.set_column('H:H',70)
        sheet.set_column('I:I',70)
        sheet.set_column('J:J',70)
        sheet.set_column('K:K',70)
        sheet.set_column('L:L',70)
        sheet.set_column('M:M',70)
        #rows numbers
        k = 4
        # SERIAL numbers S.no 1,2,3...
        num = 1
        for i in data:
            sheet.write_number('A'+str(k),num,normaltext)
            num+=1
            z,b,c = str(i[0]),i[1],i[2]
            if(len(i) > 5):
                a,b,c,d,e,f,g = str(i[0]),str(i[1]),str(i[2]),str(i[3]),str(i[4]),str(i[5]),str(i[6])
                temp = str(i[3]).split()
                sheet.write_string('B'+str(k),b,normaltext)
                sheet.write_string('C'+str(k),c,normaltext)
                sheet.write_string('D'+str(k),d,normaltext)
                sheet.write_string('E'+str(k),e,normaltext)
                sheet.write_string('F'+str(k),f,normaltext)
                sheet.write_string('G'+str(k),g,normaltext)
                characters = "ABCDEFGHIJKLMNOPQRSTUVWXYZ"
                # for character in characters
                for temp_num in range(7,len(i)):
                    sheet.write_string(characters[temp_num]+str(k),str(i[temp_num]),normaltext)
            else:
                a,b,c,d,e= str(i[0]),str(i[1]),str(i[2]),str(i[3]),str(i[4])
                temp = str(i[3]).split()
                sheet.write_string('B'+str(k),b,normaltext)
                sheet.write_string('C'+str(k),c,normaltext)
                sheet.write_string('D'+str(k),d,normaltext)
                sheet.write_string('E'+str(k),e,normaltext)

            k+=1
        book.close()
        # ?? 
        output.seek(0)
        response = HttpResponse(output.read(),content_type = 'application/vnd.ms-excel')
        st = 'attachment; filename = ' + batch.name + batch.discipline.acronym + str(batch.year) + '-preresgistration.xlsx'
        response['Content-Disposition'] = st
        return response


@api_view(['GET'])
@permission_classes([IsAuthenticated])
@authentication_classes([TokenAuthentication])

def list_calendar(request):
    events = Calendar.objects.all().values('id', 'description', 'from_date', 'to_date', 'from_time', 'to_time')
    return Response(list(events))

def _event_name(value):
    """Windows are found by the event's exact name, so stray spaces matter."""
    return ' '.join(str(value or '').split())


@api_view(['POST'])
@permission_classes([IsAuthenticated])
@authentication_classes([TokenAuthentication])
@role_required(['acadadmin'])
@transaction.atomic
def add_calendar(request):
    audience_type = request.data.get('audience_type', 'all')
    calendar_event = Calendar.objects.create(
        description=_event_name(request.data.get('description')),
        from_date=request.data.get('from_date'),
        to_date=request.data.get('to_date'),
        from_time=request.data.get('from_time') or None,
        to_time=request.data.get('to_time') or None,
        audience_type=audience_type,
        target_role_id=request.data.get('target_role'),
        target_department_id=request.data.get('target_department'),
        target_batch_id=request.data.get('target_batch'),
    )
    if audience_type == 'individual':
        calendar_event.target_users.set(request.data.get('target_users', []))

    recipients = resolve_audience_recipients(calendar_event)
    notify_many(
        sender=request.user,
        recipients=recipients,
        verb=calendar_event.description,
        description=f"{calendar_event.from_date} to {calendar_event.to_date}",
        url='',
        module='Academic Calendar',
        role=calendar_event.target_role.name if audience_type == 'role' and calendar_event.target_role else None,
    )
    return Response({'message': 'Created successfully!'})

@api_view(['PUT'])
@permission_classes([IsAuthenticated])
@authentication_classes([TokenAuthentication])
@role_required(['acadadmin'])
def update_calendar(request):
    try:
        cal = Calendar.objects.get(pk=request.data.get('id'))
    except Calendar.DoesNotExist:
        return Response({'error': 'Not found'}, status=404)
    cal.description = _event_name(request.data.get('description'))
    cal.from_date = request.data.get('from_date')
    cal.to_date = request.data.get('to_date')
    cal.from_time = request.data.get('from_time') or None
    cal.to_time = request.data.get('to_time') or None
    cal.save()
    return Response({'message': 'Updated successfully!'})

@api_view(['DELETE'])
@permission_classes([IsAuthenticated])
@authentication_classes([TokenAuthentication])
@role_required(['acadadmin'])
def delete_calendar(request):
    try:
        cal = Calendar.objects.get(pk=request.data.get('id'))
        cal.delete()
        return Response({'message': 'Deleted successfully!'})
    except Calendar.DoesNotExist:
        return Response({'error': 'Not found'}, status=404)

@api_view(['DELETE'])
@permission_classes([IsAuthenticated])
@authentication_classes([TokenAuthentication])
@role_required(['acadadmin'])
def clear_calendar(request):
    Calendar.objects.all().delete()
    return Response({'message': 'All events deleted!'})

@api_view(['GET'])
@permission_classes([IsAuthenticated])
@authentication_classes([TokenAuthentication])
@role_required(['acadadmin'])
def export_calendar(request):
    qs = Calendar.objects.all().values('description', 'from_date', 'to_date')
    df = pd.DataFrame(list(qs))
    buf = io.BytesIO()
    with pd.ExcelWriter(buf, engine='xlsxwriter') as writer:
        df.to_excel(writer, index=False)
    buf.seek(0)
    resp = HttpResponse(
        buf.read(),
        content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
    )
    resp['Content-Disposition'] = 'attachment; filename="calendar.xlsx"'
    return resp

@api_view(['POST'])
@permission_classes([IsAuthenticated])
@authentication_classes([TokenAuthentication])
@role_required(['acadadmin'])
def import_calendar(request):
    file = request.FILES.get('file')
    if not file:
        return Response({'error': 'Excel file required'}, status=400)
    df = pd.read_excel(file)
    errors = []
    for _, row in df.iterrows():
        try:
            Calendar.objects.create(
                description=_event_name(row['description']),
                from_date=row['from_date'],
                to_date=row['to_date'],
            )
        except Exception as e:
            errors.append(str(e))
    if errors:
        return Response({'errors': errors}, status=400)
    return Response({'message': 'Imported successfully!'})


@api_view(['GET'])
@permission_classes([IsAuthenticated])
@role_required([
    'acadadmin',
    'Associate Professor',
    'Professor',
    'Assistant Professor',
    'Dean Academic',
    'Student',
])
def available_courses(request):
    """
    GET /api/available-courses/?academic_year=2024-25&semester_type=Odd+Semester&programme_type=UG
    Returns unique courses for which the student has registrations.
    """
    year = request.query_params.get('academic_year')
    sem  = request.query_params.get('semester_type')
    programme_type = request.query_params.get('programme_type')  # Get programme_type filter
    if not year or not sem:
        return Response({"detail": "academic_year and semester_type required"}, status=400)

    regs = course_registration.objects.filter(session=year, semester_type=sem)

    if programme_type:
        student_ids_with_programme = Student.objects.filter(
            _student_programme_q(programme_type)
        ).values_list('id', flat=True)
        regs = regs.filter(student_id__in=student_ids_with_programme)
    
    course_ids = regs.values_list('course_id', flat=True).distinct()
    courses = Courses.objects.filter(id__in=course_ids)

    # Per-course sections = distinct Student.section of its enrolled students (empty => UI hides filter).
    from collections import defaultdict
    section_map = defaultdict(set)
    for cid, sec in regs.values_list('course_id', 'student_id__section'):
        if sec:
            section_map[cid].add(sec)

    data = []
    # Calculate correct year based on semester type
    year_parts = year.split('-')
    if sem == "Even Semester":
        year_int = int(year_parts[0]) + 1  # Even semester is in second year (e.g., 2026 for 2025-26)
    else:
        year_int = int(year_parts[0])  # Odd/Summer semester is in first year (e.g., 2025 for 2025-26)
    
    for c in courses:
        # A course can be taught by several faculty, one offering per section,
        # so report them per section instead of picking whichever comes first.
        instructors_by_section = {}
        names = []
        for off in CourseInstructor.objects.filter(
                course_id=c, year=year_int, semester_type=sem
        ).select_related('instructor_id__id__user'):
            user = off.instructor_id.id.user
            name = f"{user.first_name} {user.last_name}".strip() or str(off.instructor_id_id)
            if off.section_label:
                instructors_by_section.setdefault(off.section_label, name)
            if name not in names:
                names.append(name)

        data.append({
            "id": c.id,
            "code": c.code,
            "name": c.name,
            "instructor": ", ".join(names) if names else "TBA",
            "instructors_by_section": instructors_by_section,
            "sections": sorted(section_map.get(c.id, set())),
        })
    return Response(data)


DATABASE_REPORT_ROLES = ['acadadmin', 'Dean Academic', 'Acad UG', 'Acad PG', 'Acad Ph.D.']


def _branch(student):
    """The student's branch as recorded on their batch, not read off the roll number."""
    return student.batch_id.discipline.acronym if student.batch_id_id else ''


@api_view(['GET'])
@permission_classes([IsAuthenticated])
@authentication_classes([TokenAuthentication])
@role_required(DATABASE_REPORT_ROLES)
def database_report_filters(request):
    """The session, semester type and batch values that actually have registrations."""
    from applications.globals.programme_scope import scopes_for, scope_via_student

    regs = scope_via_student(
        course_registration.objects.all(), scopes_for(request.user), 'student_id')
    sessions = sorted(
        {v for v in regs.values_list('session', flat=True).distinct() if v},
        reverse=True)
    batches = sorted(
        {v for v in regs.values_list('student_id__batch', flat=True).distinct() if v},
        reverse=True)
    semester_types = sorted(
        {v for v in regs.values_list('semester_type', flat=True).distinct() if v})
    semesters = sorted(
        {v for v in regs.values_list('semester_id__semester_no', flat=True).distinct()
         if v})
    scopes = scopes_for(request.user)
    categories = ['UG', 'PG', 'PHD'] if scopes is None else [
        c for c in ('UG', 'PG', 'PHD') if c in scopes]
    return Response({
        'sessions': sessions,
        'semester_types': semester_types,
        'batches': batches,
        'semesters': semesters,
        'programme_categories': categories,
        'ug_batches': _ug_curriculum_batches() if 'UG' in categories else [],
        'discipline_batches': _curriculum_batches(Batch.objects.filter(
            curriculum__programme__category__in=categories)),
    })


UG_BATCH_NAMES = ('B.Tech', 'B.Des')


def _ug_curriculum_batches():
    return _curriculum_batches(Batch.objects.filter(name__in=UG_BATCH_NAMES))


def _curriculum_batches(batches):
    """Each of ``batches`` that has a curriculum, labelled by programme and
    discipline, for picking one discipline of a year. The curriculum is named
    only when a discipline has more than one batch that year."""
    from collections import Counter
    batches = list(batches.filter(
        curriculum__isnull=False,
    ).select_related('discipline', 'curriculum__programme').order_by('-year', 'name', 'discipline__acronym'))
    seen = Counter((b.year, b.name, b.discipline.acronym) for b in batches)
    options = []
    for b in batches:
        label = f'{b.name} {b.discipline.acronym}'
        # "M.Tech AI & ML - Computer Science and Engineering CSE 2026", as the
        # Transcript page names a batch, for pickers that list every year.
        full_label = f'{b.name} - {b.discipline.name} {b.discipline.acronym} {b.year}'
        if seen[(b.year, b.name, b.discipline.acronym)] > 1:
            label += f' ({b.curriculum})'
            full_label += f' ({b.curriculum})'
        # UG, PG or PHD, so a report can offer only the disciplines of a chosen programme.
        category = (b.curriculum.programme.category or '').upper()
        options.append({'id': b.id, 'year': b.year, 'label': label,
                        'full_label': full_label, 'category': category})
    return options


@api_view(['GET'])
@permission_classes([IsAuthenticated])
@authentication_classes([TokenAuthentication])
@role_required(DATABASE_REPORT_ROLES)
def database_course_registrations(request):
    """One row per course registration for a session and semester type.

    ``session`` and ``semester_type`` are required. ``batch`` (a year),
    ``programme_type`` (UG, PG or PHD) and ``batch_id`` (one programme batch,
    e.g. M.Tech AI & ML CSE 2026) are optional and each narrows the rows.
    """
    from applications.examination.api.views import PROGRAMME_TYPE_BUCKETS
    from applications.globals.programme_scope import scopes_for, scope_via_student

    session = (request.query_params.get('session') or '').strip()
    semester_type = (request.query_params.get('semester_type') or '').strip()
    batch = (request.query_params.get('batch') or '').strip()
    programme_type = (request.query_params.get('programme_type') or '').strip().upper()
    batch_id = (request.query_params.get('batch_id') or '').strip()
    missing = [name for name, value in (
        ('session', session), ('semester_type', semester_type)
    ) if not value]
    if missing:
        return Response({'detail': f"Required: {', '.join(missing)}."}, status=400)

    regs = course_registration.objects.filter(session=session, semester_type=semester_type)
    if batch:
        if not batch.isdigit():
            return Response({'detail': f"Batch '{batch}' is not a year."}, status=400)
        regs = regs.filter(student_id__batch=int(batch))
    if programme_type:
        if programme_type not in PROGRAMME_TYPE_BUCKETS:
            return Response(
                {'detail': f"Programme '{programme_type}' is not UG, PG or PHD."}, status=400)
        regs = regs.filter(student_id__programme__in=PROGRAMME_TYPE_BUCKETS[programme_type])
    if batch_id:
        chosen = Batch.objects.filter(
            id=batch_id if batch_id.isdigit() else None,
            **({'year': int(batch)} if batch else {})).first()
        if not chosen:
            return Response({'detail': f"No programme batch '{batch_id}'"
                                       + (f" in {batch}." if batch else ".")}, status=400)
        regs = regs.filter(student_id__batch_id=chosen)

    regs = scope_via_student(
        regs, scopes_for(request.user), 'student_id',
    ).select_related(
        'student_id__id__user', 'student_id__batch_id__discipline',
        'course_id', 'course_slot_id'
    ).order_by('student_id__id_id', 'course_slot_id__name', 'course_id__code')

    rows = []
    for reg in regs:
        student = reg.student_id
        user = student.id.user
        rows.append({
            'roll_no': student.id_id,
            'student_name': f'{user.first_name} {user.last_name}'.strip(),
            'branch': _branch(student),
            'batch': student.batch,
            'programme': student.programme,
            'course_slot': reg.course_slot_id.name if reg.course_slot_id else '',
            'course_code': reg.course_id.code,
            'course_name': reg.course_id.name,
            'course_credit': reg.course_id.credit,
            'registration_type': reg.registration_type,
        })

    return Response({
        'count': len(rows),
        'students': len({r['roll_no'] for r in rows}),
        'credits': sum(r['course_credit'] or 0 for r in rows),
        'rows': rows,
    })


@api_view(['GET'])
@permission_classes([IsAuthenticated])
@authentication_classes([TokenAuthentication])
@role_required(DATABASE_REPORT_ROLES)
def database_backlog_registrations(request):
    """Registrations sitting in a backlog slot for a session and semester type."""
    from applications.globals.programme_scope import scopes_for, scope_via_student

    session = (request.query_params.get('session') or '').strip()
    semester_type = (request.query_params.get('semester_type') or '').strip()
    missing = [name for name, value in (
        ('session', session), ('semester_type', semester_type)
    ) if not value]
    if missing:
        return Response({'detail': f"Required: {', '.join(missing)}."}, status=400)

    regs = scope_via_student(
        course_registration.objects.filter(
            session=session, semester_type=semester_type,
            course_slot_id__name__startswith='BL'),
        scopes_for(request.user), 'student_id',
    ).select_related(
        'student_id__id__user', 'student_id__batch_id__discipline',
        'course_id', 'course_slot_id', 'semester_id')

    rows = []
    for reg in regs:
        user = reg.student_id.id.user
        rows.append({
            'roll_no': reg.student_id_id,
            'name': f'{user.first_name} {user.last_name}'.strip(),
            'branch': _branch(reg.student_id),
            'semester': reg.semester_id.semester_no if reg.semester_id else '',
            'course_slot': reg.course_slot_id.name if reg.course_slot_id else '',
            'course_code': reg.course_id.code,
            'course_name': reg.course_id.name,
            'registration_type': reg.registration_type,
        })
    rows.sort(key=lambda r: (r['name'], r['course_code']))

    return Response({
        'count': len(rows),
        'students': len({r['roll_no'] for r in rows}),
        'rows': rows,
    })


@api_view(['GET'])
@permission_classes([IsAuthenticated])
@authentication_classes([TokenAuthentication])
@role_required(DATABASE_REPORT_ROLES)
def database_student_credit_totals(request):
    """Credits each student registered in a session and semester type, batch-wise."""
    from django.db.models import Sum
    from applications.globals.programme_scope import scopes_for, scope_via_student

    session = (request.query_params.get('session') or '').strip()
    semester_type = (request.query_params.get('semester_type') or '').strip()
    batch = (request.query_params.get('batch') or '').strip()
    missing = [name for name, value in (
        ('session', session), ('semester_type', semester_type), ('batch', batch)
    ) if not value]
    if missing:
        return Response({'detail': f"Required: {', '.join(missing)}."}, status=400)
    try:
        batch_year = int(batch)
    except ValueError:
        return Response({'detail': f"Batch '{batch}' is not a year."}, status=400)

    totals = scope_via_student(
        course_registration.objects.filter(
            session=session, semester_type=semester_type,
            student_id__batch_id__year=batch_year),
        scopes_for(request.user), 'student_id',
    ).values(
        'student_id__id_id',
        'student_id__id__user__first_name',
        'student_id__id__user__last_name',
        'student_id__batch_id__discipline__acronym',
    ).annotate(
        total_credits=Sum('course_id__credit')
    ).order_by('student_id__id_id')

    rows = [{
        'roll_no': row['student_id__id_id'],
        'student_name': '{} {}'.format(
            row['student_id__id__user__first_name'],
            row['student_id__id__user__last_name']).strip(),
        'branch': row['student_id__batch_id__discipline__acronym'] or '',
        'total_credits': row['total_credits'] or 0,
    } for row in totals]

    return Response({
        'count': len(rows),
        'students': len(rows),
        'credits': sum(r['total_credits'] for r in rows),
        'rows': rows,
    })


@api_view(['GET'])
@permission_classes([IsAuthenticated])
@authentication_classes([TokenAuthentication])
@role_required(DATABASE_REPORT_ROLES)
def database_course_registration_counts(request):
    """How many students registered in each course for a session and semester type."""
    from django.db.models import Count
    from applications.globals.programme_scope import (
        STUDENT_CATEGORY_PATH, scopes_for, scope_via_student)

    session = (request.query_params.get('session') or '').strip()
    semester_type = (request.query_params.get('semester_type') or '').strip()
    missing = [name for name, value in (
        ('session', session), ('semester_type', semester_type)
    ) if not value]
    if missing:
        return Response({'detail': f"Required: {', '.join(missing)}."}, status=400)

    programme = (request.query_params.get('programme') or '').strip().upper()
    if programme in ('', 'ALL'):
        programme = None
    elif programme not in ('UG', 'PG', 'PHD'):
        return Response({'detail': f"Unknown programme '{programme}'."}, status=400)

    regs = scope_via_student(
        course_registration.objects.filter(
            session=session, semester_type=semester_type),
        scopes_for(request.user), 'student_id')
    if programme:
        # iexact because one legacy programme spells the category 'PhD'
        regs = regs.filter(**{
            'student_id__%s__iexact' % STUDENT_CATEGORY_PATH: programme})

    counts = regs.values(
        'course_id_id', 'course_id__code', 'course_id__name'
    ).annotate(
        registered=Count('id')
    ).order_by('-registered', 'course_id__code')

    rows = [{
        'course_code': row['course_id__code'],
        'course_name': row['course_id__name'],
        'registered': row['registered'],
    } for row in counts]

    return Response({
        'count': len(rows),
        'registrations': sum(r['registered'] for r in rows),
        'rows': rows,
    })


@api_view(['GET'])
@permission_classes([IsAuthenticated])
@authentication_classes([TokenAuthentication])
@role_required(DATABASE_REPORT_ROLES)
def database_swayam_registrations(request):
    """Swayam course registrations for a session, by term or by slot semester parity."""
    from django.db.models import F, IntegerField, Q, Value
    from django.db.models.functions import Mod
    from applications.globals.programme_scope import scopes_for, scope_via_student

    session = (request.query_params.get('session') or '').strip()
    semester_type = (request.query_params.get('semester_type') or '').strip()
    missing = [name for name, value in (
        ('session', session), ('semester_type', semester_type)
    ) if not value]
    if missing:
        return Response({'detail': f"Required: {', '.join(missing)}."}, status=400)

    batch = (request.query_params.get('batch') or '').strip()
    batch_year = None
    if batch and batch.upper() != 'ALL':
        try:
            batch_year = int(batch)
        except ValueError:
            return Response({'detail': f"Batch '{batch}' is not a year."}, status=400)

    regs = scope_via_student(
        course_registration.objects.filter(
            session=session, course_id__code__startswith='SW'),
        scopes_for(request.user), 'student_id')
    if batch_year is not None:
        regs = regs.filter(student_id__batch=batch_year)

    # A term also picks up slots of that parity, which is how registrations
    # recorded under a neighbouring term still surface.
    parity = {'Odd Semester': 1, 'Even Semester': 0}.get(semester_type)
    if parity is None:
        regs = regs.filter(semester_type=semester_type)
    else:
        regs = regs.annotate(
            slot_parity=Mod(F('course_slot_id__semester__semester_no'),
                            Value(2, output_field=IntegerField()),
                            output_field=IntegerField())
        ).filter(Q(semester_type=semester_type) | Q(slot_parity=parity))

    regs = regs.select_related(
        'student_id__id__user', 'student_id__batch_id__discipline',
        'course_id', 'course_slot_id__semester')

    rows = []
    for reg in regs:
        user = reg.student_id.id.user
        slot = reg.course_slot_id
        rows.append({
            'roll_no': reg.student_id_id,
            'student_name': f'{user.first_name} {user.last_name}'.strip(),
            'branch': _branch(reg.student_id),
            'course_code': reg.course_id.code,
            'course_name': reg.course_id.name,
            'semester_no': slot.semester.semester_no if slot else None,
        })
    rows.sort(key=lambda r: (r['semester_no'] is None, r['semester_no'] or 0,
                             r['course_code'], str(r['roll_no'])))

    return Response({
        'count': len(rows),
        'students': len({r['roll_no'] for r in rows}),
        'without_slot': sum(1 for r in rows if r['semester_no'] is None),
        'rows': rows,
    })


@api_view(['GET'])
@permission_classes([IsAuthenticated])
@authentication_classes([TokenAuthentication])
@role_required(DATABASE_REPORT_ROLES)
def database_semester_registrations(request):
    """What a batch registered in one semester, one row per student and course code."""
    from applications.globals.programme_scope import scopes_for, scope_via_student

    batch = (request.query_params.get('batch') or '').strip()
    semester = (request.query_params.get('semester') or '').strip()
    missing = [name for name, value in (
        ('batch', batch), ('semester', semester)
    ) if not value]
    if missing:
        return Response({'detail': f"Required: {', '.join(missing)}."}, status=400)
    try:
        batch_year = int(batch)
    except ValueError:
        return Response({'detail': f"Batch '{batch}' is not a year."}, status=400)
    try:
        semester_no = int(semester)
    except ValueError:
        return Response({'detail': f"Semester '{semester}' is not a number."}, status=400)

    regs = scope_via_student(
        course_registration.objects.filter(
            student_id__batch=batch_year, semester_id__semester_no=semester_no),
        scopes_for(request.user), 'student_id',
    ).select_related('student_id__id__user', 'student_id__batch_id__discipline',
                     'course_id', 'semester_id')

    rows = []
    for reg in regs:
        user = reg.student_id.id.user
        rows.append({
            'id': reg.id,
            'roll_no': reg.student_id_id,
            'semester': reg.semester_id.semester_no,
            'student_name': f'{user.first_name} {user.last_name}'.strip(),
            'branch': _branch(reg.student_id),
            'course_code': reg.course_id.code,
            'course_name': reg.course_id.name,
            'credit': reg.course_id.credit,
            'semester_type': reg.semester_type,
            'registration_type': reg.registration_type,
        })
    # the id breaks ties so a repeated registration always resolves the same way
    rows.sort(key=lambda r: (str(r['roll_no']), r['semester'], r['course_code'], r['id']))

    deduped, seen = [], set()
    for row in rows:
        key = (row['roll_no'], row['semester'], row['course_code'])
        if key in seen:
            continue
        seen.add(key)
        deduped.append({k: v for k, v in row.items() if k != 'id'})

    return Response({
        'count': len(deduped),
        'students': len({r['roll_no'] for r in deduped}),
        'credits': sum(r['credit'] or 0 for r in deduped),
        'duplicates_removed': len(rows) - len(deduped),
        'rows': deduped,
    })


def _credits_earned_row(student):
    """One student's regular / backlog-improvement / swayam credit split.
    Runs _build_grade_validation_semesters's ~26 queries per call, so the view
    fans this out across a thread pool rather than running it per student in
    series -- each call opens its own DB connection, so it must close it."""
    from django.db import connection
    from applications.examination.api.views import (
        _build_grade_validation_semesters, grade_conversion,
    )

    NON_EARN = {"F", "I", "X", "AU", "CD", "—", ""}
    try:
        try:
            _, semesters_data = _build_grade_validation_semesters(student)
            graded_sems = [s for s in semesters_data if not s.get('is_registered_only')]

            best_by_code = {}
            for gs in graded_sems:
                for c in gs.get('courses', []):
                    code = str(c.get('code', '')).strip().upper()
                    if not code or c.get('superseded'):
                        continue
                    grade = (c.get('grade') or '').strip()
                    if grade in NON_EARN:
                        continue
                    prev = best_by_code.get(code)
                    if prev is None or (grade_conversion.get(grade, -1)
                                        > grade_conversion.get(prev[0], -1)):
                        best_by_code[code] = (
                            grade, float(c.get('credits') or 0), c.get('remark', 'Regular'))

            regular = backlog_imp = swayam = 0.0
            for code, (grade, credit, remark) in best_by_code.items():
                if code.startswith('SW'):
                    swayam += credit
                elif remark in ('Backlog', 'Improvement'):
                    backlog_imp += credit
                else:
                    regular += credit

            user = student.id.user
            return {
                'roll_no': student.id_id,
                'student_name': f'{user.first_name} {user.last_name}'.strip(),
                'branch': _branch(student),
                'regular_credits': regular,
                'backlog_improvement_credits': backlog_imp,
                'swayam_credits': swayam,
                'total_credits_earned': regular + backlog_imp + swayam,
            }
        except Exception:
            import traceback as _tb
            try:
                with open('/tmp/fusion_credits_earned_error.log', 'a') as _f:
                    _f.write(f'roll_no={student.id_id}\n{_tb.format_exc()}\n')
            except Exception:
                pass
            try:
                user = student.id.user
                student_name = f'{user.first_name} {user.last_name}'.strip()
            except Exception:
                student_name = str(student.id_id)
            return {
                'roll_no': student.id_id,
                'student_name': student_name,
                'branch': _branch(student),
                'regular_credits': 0.0,
                'backlog_improvement_credits': 0.0,
                'swayam_credits': 0.0,
                'total_credits_earned': 0.0,
                'error': True,
            }
    finally:
        connection.close()


def _bulk_credits_earned_rows(students):
    """_credits_earned_row for many students from a handful of batch-wide
    queries instead of ~26 per student. Only for students without PG/PhD
    thesis or seminar credits, which _build_grade_validation_semesters adds."""
    from collections import defaultdict
    from applications.academic_procedures.models import course_replacement
    from applications.examination.api.views import (
        grade_conversion, superseded_course_codes,
    )
    from applications.examination.models import Student_grades

    NON_EARN = {"F", "I", "X", "AU", "CD", "—", ""}
    FAILING_GRADES = {"F", "I", "X", "AU", "CD"}
    rolls = [s.id_id for s in students]

    grades_by_roll = defaultdict(list)
    for g in Student_grades.objects.filter(
            roll_no__in=rolls).select_related('course_id'):
        grades_by_roll[g.roll_no].append(g)

    replacements_by_roll = defaultdict(list)
    for rep in course_replacement.objects.filter(
        Q(old_course_registration__student_id__in=rolls) |
        Q(new_course_registration__student_id__in=rolls)
    ).select_related('old_course_registration__course_id',
                     'new_course_registration__course_id'):
        for roll in {rep.old_course_registration.student_id_id,
                     rep.new_course_registration.student_id_id}:
            replacements_by_roll[roll].append(rep)

    def history_order(g):
        # Semester by semester, summer after the regular term of the same
        # number, as _build_grade_validation_semesters walks the history. A
        # repeat can be filed under the same semester as the original, so the
        # year decides which attempt came first.
        s_type = g.semester_type or ''
        return (g.semester or 0, 'summer' in s_type.lower(),
                g.semester_type is None, s_type, g.course_id.code or '',
                g.year, g.id)

    rows = []
    for student in students:
        grades = sorted(grades_by_roll[student.id_id], key=history_order)
        superseded = superseded_course_codes(
            student, {(g.course_id.code or '').strip() for g in grades},
            replacements=replacements_by_roll[student.id_id])

        first_grade, best_by_code = {}, {}
        for g in grades:
            grade = (g.grade or '').strip()
            if g.course_id_id in first_grade:
                prev = first_grade[g.course_id_id]
                remark = 'Backlog' if prev in FAILING_GRADES else 'Improvement'
            else:
                remark = 'Regular'
                first_grade[g.course_id_id] = g.grade or ''

            code = (g.course_id.code or '').strip()
            if not code or code in superseded or grade in NON_EARN:
                continue
            code = code.upper()
            prev = best_by_code.get(code)
            if prev is None or (grade_conversion.get(grade, -1)
                                > grade_conversion.get(prev[0], -1)):
                credit = g.course_id.credit
                best_by_code[code] = (
                    grade, float(credit) if credit is not None else 0.0, remark)

        regular = backlog_imp = swayam = 0.0
        for code, (grade, credit, remark) in best_by_code.items():
            if code.startswith('SW'):
                swayam += credit
            elif remark in ('Backlog', 'Improvement'):
                backlog_imp += credit
            else:
                regular += credit

        user = student.id.user
        rows.append({
            'roll_no': student.id_id,
            'student_name': f'{user.first_name} {user.last_name}'.strip(),
            'branch': _branch(student),
            'regular_credits': regular,
            'backlog_improvement_credits': backlog_imp,
            'swayam_credits': swayam,
            'total_credits_earned': regular + backlog_imp + swayam,
        })
    return rows


@api_view(['GET'])
@permission_classes([IsAuthenticated])
@authentication_classes([TokenAuthentication])
@role_required(DATABASE_REPORT_ROLES)
def database_credits_earned(request):
    """Each student's earned credits to date, split regular / backlog-improvement / swayam."""
    from concurrent.futures import ThreadPoolExecutor
    from applications.examination.api.views import PROGRAMME_TYPE_BUCKETS
    from applications.globals.programme_scope import scopes_for, scope_students

    batch = (request.query_params.get('batch') or '').strip()
    if not batch:
        return Response({'detail': 'Required: batch.'}, status=400)
    try:
        batch_year = int(batch)
    except ValueError:
        return Response({'detail': f"Batch '{batch}' is not a year."}, status=400)

    students = list(scope_students(
        Student.objects.filter(batch=batch_year),
        scopes_for(request.user),
    ).select_related('id__user', 'batch_id__discipline').order_by('id_id'))

    # PG/PhD students also earn thesis and seminar credits, which only the full
    # per-student history adds, so they keep the slow path; there are few.
    thesis_programmes = set(PROGRAMME_TYPE_BUCKETS['PHD'] + PROGRAMME_TYPE_BUCKETS['PG'])
    with_thesis = [s for s in students if s.programme in thesis_programmes]
    rows = _bulk_credits_earned_rows(
        [s for s in students if s.programme not in thesis_programmes])
    if with_thesis:
        with ThreadPoolExecutor(max_workers=4) as pool:
            rows += list(pool.map(_credits_earned_row, with_thesis))
    rows.sort(key=lambda r: str(r['roll_no']))

    return Response({
        'count': len(rows),
        'students': len(rows),
        'credits': sum(r['total_credits_earned'] for r in rows),
        'rows': rows,
    })


def _picked_courses(raw):
    """The ``courses`` query parameter, comma-separated course codes, as report
    columns in the order given. Versions of a code share one column. Returns
    the columns and the codes no course has."""
    from django.db.models.functions import Upper
    wanted = []
    for part in raw.split(','):
        code = part.strip().upper()
        if code and code not in wanted:
            wanted.append(code)
    known = {}
    for course in Courses.objects.annotate(code_upper=Upper('code')).filter(
            code_upper__in=wanted).order_by('-version', 'id'):
        known.setdefault(course.code_upper, course)
    columns = {code: {'key': f'grade_{code}', 'code': known[code].code.strip(),
                      'name': known[code].name}
               for code in wanted if code in known}
    return columns, [code for code in wanted if code not in known]


@api_view(['GET'])
@permission_classes([IsAuthenticated])
@authentication_classes([TokenAuthentication])
@role_required(DATABASE_REPORT_ROLES)
def database_course_grades(request):
    """Credits earned by each student of a batch, with their best grade in each
    course of ``courses`` (comma-separated codes), one column per course in the
    order given.

    ``batch_id`` narrows it to one discipline; otherwise every undergraduate
    discipline of the ``batch`` year is listed. Serves both the common-courses
    and the remaining-core-courses reports, which differ only in the courses
    the user picks.
    """
    from applications.examination.api.views import grade_conversion
    from applications.globals.programme_scope import scopes_for, scope_students
    from applications.examination.models import Student_grades

    batch_id = (request.query_params.get('batch_id') or '').strip()
    year = (request.query_params.get('batch') or '').strip()
    batches = Batch.objects.filter(
        name__in=UG_BATCH_NAMES, curriculum__isnull=False,
    ).select_related('discipline')
    if batch_id:
        batches = list(batches.filter(id=batch_id if batch_id.isdigit() else None))
        if not batches:
            return Response({'detail': f"No undergraduate batch '{batch_id}'."}, status=400)
        b = batches[0]
        label = f'{b.name} {b.discipline.acronym} {b.year}'
    elif year:
        if not year.isdigit():
            return Response({'detail': f"Batch '{year}' is not a year."}, status=400)
        batches = list(batches.filter(year=int(year)))
        if not batches:
            return Response({'detail': f"No undergraduate batches in {year}."}, status=400)
        label = f'All disciplines {year}'
    else:
        return Response({'detail': 'Required: batch or batch_id.'}, status=400)

    courses, unknown = _picked_courses(request.query_params.get('courses') or '')
    if unknown:
        return Response({'detail': f"No course with code {', '.join(unknown)}."},
                        status=400)
    if not courses:
        return Response({'detail': 'Pick at least one course.'}, status=400)

    students = list(scope_students(
        Student.objects.filter(batch_id__in=batches), scopes_for(request.user),
    ).select_related('id__user', 'batch_id__discipline').order_by('id_id'))
    rows = _bulk_credits_earned_rows(students)

    # The best attempt at each course, the latest one when attempts tie.
    best = {}
    for g in Student_grades.objects.filter(
        roll_no__in=[s.id_id for s in students],
    ).select_related('course_id').order_by('semester', 'year', 'id'):
        code = (g.course_id.code or '').strip().upper()
        if code not in courses:
            continue
        grade = (g.grade or '').strip()
        key = (g.roll_no, code)
        if key not in best or (grade_conversion.get(grade, -1)
                               >= grade_conversion.get(best[key], -1)):
            best[key] = grade

    for row in rows:
        for code, course in courses.items():
            row[course['key']] = best.get((row['roll_no'], code)) or '-'

    return Response({
        'count': len(rows),
        'students': len(rows),
        'batch': label,
        'courses': list(courses.values()),
        'rows': rows,
    })


@api_view(['GET'])
@permission_classes([IsAuthenticated])
@authentication_classes([TokenAuthentication])
@role_required(DATABASE_REPORT_ROLES)
def database_report_courses(request):
    """Every course code, for picking a grade report's columns. Versions of a
    code are one entry, named as its latest version."""
    seen = {}
    for course in Courses.objects.order_by('-version', 'id'):
        code = (course.code or '').strip()
        if code and code.upper() not in seen:
            seen[code.upper()] = {'code': code, 'name': course.name}
    return Response({'courses': sorted(seen.values(), key=lambda c: c['code'].upper())})


def _instructor_name(faculty):
    user = faculty.id.user
    return f'{user.first_name} {user.last_name}'.strip() or str(faculty.id_id)


@api_view(['GET'])
@permission_classes([IsAuthenticated])
@authentication_classes([TokenAuthentication])
@role_required(DATABASE_REPORT_ROLES)
def database_active_backlogs(request):
    """Courses a student failed and has not cleared since, across the whole programme.

    A course stays a backlog until some attempt at that code earns a passing
    grade, or a graded replacement supersedes it. Each row describes the first
    failed attempt: its semester, grade and the instructor who taught it.
    """
    from collections import defaultdict
    from applications.academic_information.models import pick_offering
    from applications.examination.api.views import (
        REMARK_KIND_BY_GRADE, grade_conversion, superseded_course_codes,
    )
    from applications.globals.programme_scope import scopes_for, scope_students
    from applications.examination.models import Student_grades

    batch = (request.query_params.get('batch') or '').strip()
    students = Student.objects.all()
    if batch and batch.upper() != 'ALL':
        try:
            students = students.filter(batch=int(batch))
        except ValueError:
            return Response({'detail': f"Batch '{batch}' is not a year."}, status=400)
    students = scope_students(students, scopes_for(request.user))
    students_by_roll = {
        s.id_id: s for s in students.select_related('id__user', 'batch_id__discipline')}

    backlog_grades = {g for g, kind in REMARK_KIND_BY_GRADE.items() if kind == 'BL'}
    grades = Student_grades.objects.filter(
        roll_no__in=list(students_by_roll),
    ).select_related(
        'course_id', 'course_instructor__instructor_id__id__user',
    ).order_by('roll_no', 'semester', 'year', 'id')

    attempts = defaultdict(lambda: defaultdict(list))  # roll -> code -> grades
    for g in grades:
        code = (g.course_id.code or '').strip().upper()
        attempts[g.roll_no][code].append(g)

    offerings_cache = {}

    def instructor_for(student, g):
        if g.course_instructor:
            return _instructor_name(g.course_instructor.instructor_id)
        key = (g.course_id_id, g.year, g.semester_type)
        if key not in offerings_cache:
            offerings_cache[key] = list(CourseInstructor.objects.filter(
                course_id_id=g.course_id_id, year=offering_year(g.year, g.semester_type),
                semester_type=g.semester_type,
            ).select_related('instructor_id__id__user'))
        offerings = offerings_cache[key]
        offering = pick_offering(student, offerings)
        if offering:
            return _instructor_name(offering.instructor_id)
        # Ambiguous offerings: name everyone who taught it that term. Terms
        # before offerings were recorded have none at all.
        return ', '.join(dict.fromkeys(
            _instructor_name(o.instructor_id) for o in offerings)) or 'Not recorded'

    rows = []
    for roll_no, by_code in attempts.items():
        failed = {}
        for code, tries in by_code.items():
            graded = [(t.grade or '').strip() for t in tries]
            if any(gr in grade_conversion and gr not in backlog_grades for gr in graded):
                continue
            first_fail = next((t for t, gr in zip(tries, graded) if gr in backlog_grades), None)
            if first_fail:
                failed[code] = first_fail
        if not failed:
            continue

        student = students_by_roll[roll_no]
        superseded = {c.upper() for c in superseded_course_codes(student, {
            (t.course_id.code or '').strip() for tries in by_code.values() for t in tries})}
        user = student.id.user
        for code, g in failed.items():
            if code in superseded:
                continue
            rows.append({
                'batch': student.batch,
                'roll_no': roll_no,
                'student_name': f'{user.first_name} {user.last_name}'.strip(),
                'branch': _branch(student),
                'semester': g.semester,
                'course_code': g.course_id.code,
                'course_name': g.course_id.name,
                'grade': (g.grade or '').strip(),
                'instructor': instructor_for(student, g),
            })
    rows.sort(key=lambda r: (r['batch'] or 0, str(r['roll_no']),
                             r['semester'], r['course_code']))

    return Response({
        'count': len(rows),
        'students': len({r['roll_no'] for r in rows}),
        'rows': rows,
    })


@api_view(['POST'])
@permission_classes([IsAuthenticated])
@authentication_classes([TokenAuthentication])
@role_required(ROLL_LIST_ROLES)
def export_all_courses_zip(request):
    """
    POST /aims/api/export-all-courses-zip/
    Exports all courses matching the given filters as individual Excel sheets packaged into a ZIP.
    Body: { academic_year, semester_type, programme_type (opt), list_type (opt) }
    """
    from openpyxl import Workbook as OpenpyxlWorkbook
    from openpyxl.styles import Font, PatternFill, Alignment, Border, Side

    academic_year = request.data.get('academic_year')
    semester_type = request.data.get('semester_type')
    programme_type = request.data.get('programme_type', '').strip() or None
    list_type = request.data.get('list_type', '').strip() or None

    if not academic_year or not semester_type:
        return Response({'error': 'academic_year and semester_type are required'}, status=status.HTTP_400_BAD_REQUEST)

    # Determine integer year for instructor lookup
    year_parts = academic_year.split('-')
    year_int = int(year_parts[0]) + 1 if semester_type == 'Even Semester' else int(year_parts[0])

    # Build base query for course_registration
    regs = course_registration.objects.filter(session=academic_year, semester_type=semester_type)
    if programme_type:
        stu_ids = Student.objects.filter(
            _student_programme_q(programme_type)
        ).values_list('id', flat=True)
        regs = regs.filter(student_id__in=stu_ids)

    course_ids = regs.values_list('course_id', flat=True).distinct()
    courses = Courses.objects.filter(id__in=course_ids).order_by('code')

    if not courses.exists():
        return Response({'error': 'No courses found for the given filters'}, status=status.HTTP_404_NOT_FOUND)

    # Shared styles
    header_font  = Font(bold=True, color='FFFFFF')
    header_fill  = PatternFill(start_color='366092', end_color='366092', fill_type='solid')
    center_align = Alignment(horizontal='center', vertical='center')
    left_align   = Alignment(horizontal='left', vertical='center')
    thin = Side(style='thin')
    thin_border  = Border(left=thin, right=thin, top=thin, bottom=thin)

    col_widths = [8, 15, 30, 15, 10, 35, 18, 15]

    # List-type display label
    if not list_type:
        list_type_display = 'All Enrolled Students'
    elif list_type.lower() == 'backlog_improvement':
        list_type_display = 'Backlog & Improvement Students'
    else:
        list_type_display = f'{list_type} Students'
    if programme_type:
        list_type_display += f' ({programme_type.upper()} Only)'

    zip_buffer = BytesIO()
    with zipfile.ZipFile(zip_buffer, 'w', zipfile.ZIP_DEFLATED) as zf:
        for course_obj in courses:
            sql = """
                SELECT DISTINCT
                    u.username as roll_no,
                    CONCAT(u.first_name, ' ', u.last_name) as full_name,
                    COALESCE(d.acronym, 'General') as discipline,
                    COALESCE(ci.section_label, s.section) as section,
                    u.email,
                    cr.registration_type
                FROM course_registration cr
                INNER JOIN globals_extrainfo ei ON cr.student_id_id = ei.id
                INNER JOIN auth_user u ON ei.user_id = u.id
                LEFT JOIN academic_information_student s ON ei.id = s.id_id
                LEFT JOIN programme_curriculum_batch b ON s.batch_id_id = b.id
                LEFT JOIN programme_curriculum_curriculum cur ON b.curriculum_id = cur.id
                LEFT JOIN programme_curriculum_programme p ON cur.programme_id = p.id
                LEFT JOIN programme_curriculum_discipline d ON b.discipline_id = d.id
                LEFT JOIN programme_curriculum_courseinstructor ci ON cr.course_instructor_id = ci.id
                WHERE cr.session = %s AND cr.semester_type = %s AND cr.course_id_id = %s
            """
            params = [academic_year, semester_type, course_obj.id]

            if list_type:
                if list_type.lower() == 'backlog_improvement':
                    sql += " AND cr.registration_type IN ('Backlog', 'Improvement')"
                else:
                    sql += ' AND cr.registration_type = %s'
                    params.append(list_type)

            if programme_type:
                programme_sql, programme_params = _student_programme_sql(programme_type)
                sql += programme_sql
                params.extend(programme_params)

            sql += ' ORDER BY u.username'

            with connection.cursor() as cursor:
                cursor.execute(sql, params)
                cols = [c[0] for c in cursor.description]
                students = [dict(zip(cols, row)) for row in cursor.fetchall()]

            # Instructor. This export covers whole courses rather than one
            # section, so a course with several offerings names them all.
            names = []
            for off in CourseInstructor.objects.filter(
                    course_id=course_obj, year=year_int, semester_type=semester_type
            ).select_related('instructor_id__id__user'):
                user = off.instructor_id.id.user
                name = f'{user.first_name} {user.last_name}'.strip()
                if off.section_label:
                    name = f'{name} ({off.section_label})'
                if name and name not in names:
                    names.append(name)
            instructor_name = ', '.join(names) if names else 'TBA'

            # Build workbook
            wb = OpenpyxlWorkbook()
            ws = wb.active
            ws.title = 'Student List'

            for i, w in enumerate(col_widths, 1):
                ws.column_dimensions[chr(64 + i)].width = w

            ws.merge_cells('A1:H1')
            ws['A1'] = 'PDPM INDIAN INSTITUTE OF INFORMATION TECHNOLOGY, DESIGN AND MANUFACTURING JABALPUR'
            ws['A1'].font = Font(bold=True, size=9)
            ws['A1'].alignment = center_align

            ws.merge_cells('A2:H2')
            ws['A2'] = f'{semester_type.upper()}, {academic_year}'
            ws['A2'].font = Font(bold=True, size=12)
            ws['A2'].alignment = center_align

            ws.merge_cells('A3:H3')
            ws['A3'] = f'Course No: {course_obj.code}'
            ws.merge_cells('A4:H4')
            ws['A4'] = f'Course Title: {course_obj.name}'
            ws.merge_cells('A5:H5')
            ws['A5'] = f'Instructor: {instructor_name}'
            ws.merge_cells('A6:H6')
            ws['A6'] = f'List Type: {list_type_display}'

            for row in range(3, 7):
                ws[f'A{row}'].alignment = left_align

            headers = ['Sl. No', 'Roll No', 'Name', 'Discipline', 'Section', 'Email', 'Reg. Type', 'Signature']
            for col, hdr in enumerate(headers, 1):
                cell = ws.cell(row=8, column=col, value=hdr)
                cell.font = header_font
                cell.fill = header_fill
                cell.alignment = center_align

            for idx, stu in enumerate(students, 1):
                ws.append([idx, stu['roll_no'], stu['full_name'], stu['discipline'],
                           stu.get('section') or '—', stu['email'], stu['registration_type'], ''])

            last_row = ws.max_row
            for r in range(8, last_row + 1):
                for c in range(1, 9):
                    ws.cell(row=r, column=c).border = thin_border

            # Save workbook into ZIP
            xls_buf = BytesIO()
            wb.save(xls_buf)
            xls_buf.seek(0)
            safe_name = course_obj.name.replace('/', '-').replace('\\', '-')
            filename = f'{course_obj.code}_{safe_name}.xlsx'
            zf.writestr(filename, xls_buf.getvalue())

    zip_buffer.seek(0)
    zip_filename = f'{academic_year.replace("-", "_")}_{semester_type.replace(" ", "_")}_All_Courses.zip'
    response = HttpResponse(zip_buffer.getvalue(), content_type='application/zip')
    response['Content-Disposition'] = f'attachment; filename="{zip_filename}"'
    return response

    return Response(data)


# Section assignment (Academics > Section Assignment): acadadmin sets Student.section manually.

@api_view(['GET'])
@permission_classes([IsAuthenticated])
@authentication_classes([TokenAuthentication])
@role_required(['acadadmin'])
def section_batches(request):
    """Running batches, for the Batch and Discipline dropdowns."""
    batches = (Batch.objects.filter(running_batch=True)
               .select_related('discipline')
               .order_by('-year', 'name'))
    result = []
    for b in batches:
        disc = b.discipline
        result.append({
            'id': b.id,
            'year': b.year,
            'name': b.name,
            'discipline_name': disc.name if disc else '',
            'discipline_acronym': disc.acronym if disc else '',
            'label': f"{b.name} {disc.acronym if disc else ''} {b.year}".strip(),
        })
    return Response(result)


@api_view(['GET'])
@permission_classes([IsAuthenticated])
@authentication_classes([TokenAuthentication])
@role_required(['acadadmin'])
def section_students(request):
    """Students of one batch (?batch_id=) with their assigned section, by roll no."""
    batch_id = request.query_params.get('batch_id')
    if not batch_id:
        return Response({'detail': 'batch_id required.'},
                        status=status.HTTP_400_BAD_REQUEST)

    students = (Student.objects
                .filter(batch_id__id=batch_id)
                .select_related('id', 'id__user')
                .order_by('id_id'))

    result = []
    for idx, st in enumerate(students, start=1):
        user = getattr(st.id, 'user', None)
        full_name = ''
        if user:
            full_name = (f"{user.first_name} {user.last_name}").strip() or user.username
        result.append({
            'sno': idx,
            'roll_no': st.id_id,
            'name': full_name,
            'section': st.section or '',
        })
    return Response(result)


@api_view(['GET'])
@permission_classes([IsAuthenticated])
@authentication_classes([TokenAuthentication])
def sections_in_use(request):
    """Every section the institute actually uses, so one list feeds each dropdown.

    A section exists because it was assigned to a student or because an offering
    teaches it, and the office invents its own labels, so neither a fixed A-F
    list nor one of the two tables alone would be complete.
    """
    from applications.programme_curriculum.models import CourseInstructor

    labels = set()
    for value in (Student.objects
                  .exclude(section__isnull=True).exclude(section='')
                  .values_list('section', flat=True).distinct()):
        labels.add(str(value).strip().upper())
    for value in (CourseInstructor.objects
                  .exclude(section_label__isnull=True).exclude(section_label='')
                  .values_list('section_label', flat=True).distinct()):
        labels.add(str(value).strip().upper())
    labels.discard('')

    def order(label):
        # A, B ... then A1, A2 ... so plain letters lead and numbered follow
        head = ''.join(c for c in label if not c.isdigit())
        tail = ''.join(c for c in label if c.isdigit())
        return (head, int(tail) if tail else -1)

    return Response({'sections': sorted(labels, key=order)})


@api_view(['POST'])
@permission_classes([IsAuthenticated])
@authentication_classes([TokenAuthentication])
@role_required(['acadadmin'])
def assign_section(request):
    """Bulk-set section for {"roll_numbers": [...], "section": "A"}; empty section clears it."""
    roll_numbers = request.data.get('roll_numbers') or []
    section = (request.data.get('section') or '').strip().upper()

    if not roll_numbers:
        return Response({'detail': 'roll_numbers required.'},
                        status=status.HTTP_400_BAD_REQUEST)
    if section and (len(section) > 8 or not section.isalnum()):
        return Response({'detail': 'section must be up to 8 letters or digits.'},
                        status=status.HTTP_400_BAD_REQUEST)

    # A locked student's (alumni, ...) section stays as it is.
    skipped = sorted(locked_roll_nos(roll_numbers))
    updated = (Student.objects
               .filter(id_id__in=[r for r in roll_numbers if r not in skipped])
               .update(section=section or None))
    detail = f'Section updated for {updated} student(s).'
    if skipped:
        detail += f' {len(skipped)} alumni or stopped student(s) left unchanged.'
    return Response({'detail': detail,
                     'updated': updated,
                     'skipped': skipped,
                     'section': section or None})

# Counts start from the 2020 batch. Gender is recorded reliably only from the
# 2025 batch on, so earlier batches show their total alone.
STUDENT_COUNT_FROM_BATCH = 2020
GENDER_COUNTED_FROM_BATCH = 2025


def _student_counts(request, group_by):
    """Students per group, with male and female counts for batches whose gender
    data can be trusted. Scoped to the programmes the user may see."""
    from django.db.models import Count, Q
    from applications.globals.programme_scope import scopes_for, scope_students

    students = scope_students(
        Student.objects.filter(batch__gte=STUDENT_COUNT_FROM_BATCH),
        scopes_for(request.user),
    )
    rows = []
    for count in students.values(*group_by).annotate(
        male=Count('id', filter=Q(id__sex='M')),
        female=Count('id', filter=Q(id__sex='F')),
        total=Count('id'),
    ).order_by(*group_by):
        if count['batch'] < GENDER_COUNTED_FROM_BATCH:
            count['male'] = count['female'] = None
        rows.append(count)
    return rows


@api_view(['GET'])
@permission_classes([IsAuthenticated])
@authentication_classes([TokenAuthentication])
@role_required(DATABASE_REPORT_ROLES)
def database_batch_wise_student_count(request):
    """Students in each batch, with male and female counts from the 2025 batch on."""
    return Response({'rows': [
        {'batch': c['batch'], 'male': c['male'], 'female': c['female'],
         'total': c['total']}
        for c in _student_counts(request, ('batch',))
    ]})


@api_view(['GET'])
@permission_classes([IsAuthenticated])
@authentication_classes([TokenAuthentication])
@role_required(DATABASE_REPORT_ROLES)
def database_branch_wise_student_count(request):
    """Students in each programme and discipline of every batch, with male and
    female counts from the 2025 batch on."""
    return Response({'rows': [
        {'batch': c['batch'],
         'branch': f"{c['programme'] or 'Unknown'} "
                   f"{c['batch_id__discipline__acronym'] or 'General'}",
         'male': c['male'], 'female': c['female'], 'total': c['total']}
        for c in _student_counts(
            request, ('batch', 'programme', 'batch_id__discipline__acronym'))
    ]})


def _batch_students(request):
    """The students a batch report covers, and an error response if its filters
    are wrong.

    ``batch`` (a year) is required. ``programme_type`` (UG, PG or PHD) narrows it
    to that kind of programme and ``batch_id`` to one programme and discipline of
    that year. Scoped to the programmes the user may see.
    """
    from applications.examination.api.views import PROGRAMME_TYPE_BUCKETS
    from applications.globals.programme_scope import scopes_for, scope_students

    year = (request.query_params.get('batch') or '').strip()
    programme_type = (request.query_params.get('programme_type') or '').strip().upper()
    batch_id = (request.query_params.get('batch_id') or '').strip()
    if not year:
        return None, Response({'detail': 'Required: batch.'}, status=400)
    if not year.isdigit():
        return None, Response({'detail': f"Batch '{year}' is not a year."}, status=400)
    if programme_type and programme_type not in PROGRAMME_TYPE_BUCKETS:
        return None, Response(
            {'detail': f"Programme '{programme_type}' is not UG, PG or PHD."}, status=400)

    students = Student.objects.filter(batch=int(year))
    if programme_type:
        students = students.filter(programme__in=PROGRAMME_TYPE_BUCKETS[programme_type])
    if batch_id:
        batch = Batch.objects.filter(
            id=batch_id if batch_id.isdigit() else None, year=int(year)).first()
        if not batch:
            return None, Response(
                {'detail': f"No discipline batch '{batch_id}' in {year}."}, status=400)
        students = students.filter(batch_id=batch)
    return scope_students(students, scopes_for(request.user)), None


def _discipline_label(student):
    """"B.Tech CSE": the programme and discipline of the student's batch."""
    if student.batch_id_id:
        return f'{student.batch_id.name} {student.batch_id.discipline.acronym}'
    return student.programme


# Gender as ExtraInfo.sex stores it, trimmed: some rows carry "F " or nothing.
GENDERS = {'M': 'Male', 'F': 'Female', 'O': 'Other'}


@api_view(['GET'])
@permission_classes([IsAuthenticated])
@authentication_classes([TokenAuthentication])
@role_required(DATABASE_REPORT_ROLES)
def database_category_wise_student_count(request):
    """Students of a batch in each category, one row per programme and discipline.

    Filters as the SPI and CPI report (``batch`` required, ``programme_type`` and
    ``batch_id`` optional), and ``gender`` (M, F or O) optionally.

    EWS is a flag on a student rather than a category, so a student with it is
    counted under EWS only, and General, OBC, SC and ST count the rest: the five
    add up to the total, with any other stored category under ``other``. PwD
    is counted across all categories. ``no_gender`` is how many students of the
    selection, before any gender filter, have no gender recorded.
    """
    from collections import OrderedDict
    from django.db.models.functions import Trim, Upper

    gender = (request.query_params.get('gender') or '').strip().upper()
    if gender and gender not in GENDERS:
        return Response({'detail': f"Gender '{gender}' is not M, F or O."}, status=400)

    students, error = _batch_students(request)
    if error:
        return error
    students = students.annotate(gender=Upper(Trim('id__sex')))
    no_gender = students.filter(Q(gender='') | Q(gender__isnull=True)).count()
    if gender:
        students = students.filter(gender=gender)

    rows = OrderedDict()
    for student in (students.select_related('batch_id__discipline')
                    .order_by('batch_id__name', 'batch_id__discipline__acronym',
                              'programme', 'id_id')):
        label = _discipline_label(student)
        row = rows.setdefault(label, {
            'discipline': label, 'gen': 0, 'ews': 0, 'obc': 0, 'sc': 0, 'st': 0,
            'other': 0, 'total': 0, 'pwd': 0})
        if student.is_ews:
            row['ews'] += 1
        else:
            category = (student.category or '').strip().lower()
            row[category if category in ('gen', 'obc', 'sc', 'st') else 'other'] += 1
        row['pwd'] += 1 if student.is_pwd else 0
        row['total'] += 1

    return Response({
        'rows': list(rows.values()),
        'students': sum(r['total'] for r in rows.values()),
        'no_gender': no_gender,
    })


def _semester_term(terms, semester_no):
    """The semester type of ``semester_no`` among a student's graded (semester,
    type) terms: the Odd or Even one its number implies, or the only other one
    when grades were filed under that."""
    types = sorted(t for n, t in terms if n == semester_no)
    expected = 'Odd Semester' if semester_no % 2 else 'Even Semester'
    if expected in types:
        return expected
    return types[0] if types else None


@api_view(['GET'])
@permission_classes([IsAuthenticated])
@authentication_classes([TokenAuthentication])
@role_required(DATABASE_REPORT_ROLES)
def database_spi_cpi(request):
    """Each student's SPI and CPI for one semester, from the same calculation
    the transcript uses.

    ``batch`` (a year) is required. ``programme_type`` (UG, PG or PHD)
    narrows it to that kind of programme, and ``batch_id`` to one programme
    and discipline of that year. ``semester`` picks the semester; without it,
    each student's latest graded term is used, as the transcript's last row:
    a summer term graded after the latest semester is that term, labelled as
    the transcript labels it ("Summer 2"). A chosen semester gives the figures
    at the end of that semester, before any summer term. A PG or PhD semester
    graded only through its thesis, progress seminar or teaching credit counts
    as a semester with grades.

    TU and TP are the total credits and total points behind the CPI, as the
    examination result sheet shows them (calculate_cpi_for_student).
    """
    from collections import defaultdict
    from applications.academic_procedures.models import (
        ProgressSeminarEntry, TeachingCreditAllocation, ThesisRegistration,
        course_replacement,
    )
    from applications.examination.api.views import (
        PROGRAMME_TYPE_BUCKETS, _phd_extra_records,
        calculate_cpi_for_student, calculate_spi_for_student,
        format_semester_display,
    )
    from applications.examination.models import Student_grades

    students, error = _batch_students(request)
    if error:
        return error
    semester = (request.query_params.get('semester') or '').strip()
    if semester and not (semester.isdigit() and int(semester) > 0):
        return Response({'detail': f"Semester '{semester}' is not a semester number."},
                        status=400)
    semester_no = int(semester) if semester else None
    if semester_no:
        # A student who dropped the chosen semester has no figures for it.
        students = students.filter(not_dropped_q('', semester_no))
    students = list(students.select_related('id__user', 'batch_id__discipline')
                    .order_by('id_id'))

    rolls = [s.id_id for s in students]
    terms, summers = defaultdict(set), defaultdict(set)
    for roll, number, semester_type in (
            Student_grades.objects
            .filter(roll_no__in=rolls, semester__isnull=False)
            .values_list('roll_no', 'semester', 'semester_type').distinct()):
        if semester_type == 'Summer Semester':
            summers[roll].add(number)
        else:
            terms[roll].add((number, semester_type))

    # A PG or PhD semester can be graded only through its thesis, progress
    # seminar or teaching credit; the transcript gives such a semester its own
    # row, so it counts here too, typed by its number as the transcript types
    # it. Candidate semesters come from three queries for the whole batch, and
    # _phd_extra_records keeps those with a grade, as the transcript does.
    thesis_students = {s.id_id: s for s in students if s.programme in
                       PROGRAMME_TYPE_BUCKETS['PHD'] + PROGRAMME_TYPE_BUCKETS['PG']}
    if thesis_students:
        candidates = defaultdict(set)
        for queryset, roll_field in (
            (ThesisRegistration.objects.filter(student__in=list(thesis_students)), 'student'),
            (ProgressSeminarEntry.objects.filter(thesis__student__in=list(thesis_students)),
             'thesis__student'),
            (TeachingCreditAllocation.objects.filter(student__in=list(thesis_students)), 'student'),
        ):
            for roll, number in queryset.values_list(roll_field, 'semester__semester_no'):
                if number is not None:
                    candidates[roll].add(number)
        for roll, numbers in candidates.items():
            graded = {n for n, _ in terms[roll]}
            for number in sorted(numbers - graded):
                if _phd_extra_records(thesis_students[roll], number):
                    terms[roll].add(
                        (number, 'Odd Semester' if number % 2 else 'Even Semester'))

    # Loaded once for the batch instead of once per student's CPI.
    replacements = defaultdict(list)
    for rep in course_replacement.objects.filter(
        Q(old_course_registration__student_id__in=rolls) |
        Q(new_course_registration__student_id__in=rolls)
    ).select_related('old_course_registration__course_id',
                     'new_course_registration__course_id'):
        for roll in {rep.old_course_registration.student_id_id,
                     rep.new_course_registration.student_id_id}:
            replacements[roll].append(rep)

    rows = []
    for student in students:
        own = terms.get(student.id_id, set())
        number = semester_no or max((n for n, _ in own), default=None)
        semester_type = _semester_term(own, number) if number else None
        label = number
        # A summer term comes after the regular semester of its number, so
        # when it is the latest graded term it is the one shown, with its CPI.
        summer = max(summers.get(student.id_id, ()), default=None)
        if not semester_no and summer is not None and (number is None or summer >= number):
            number, semester_type = summer, 'Summer Semester'
            label = format_semester_display(number, semester_type)
        user = student.id.user
        row = {
            'roll_no': student.id_id,
            'student_name': f'{user.first_name} {user.last_name}'.strip(),
            'discipline': _discipline_label(student),
            'semester': label if semester_type else None,
            'spi': None,
            'cpi': None,
            'tu': None,
            'tp': None,
            'status': status_label(student.id.user_status) or 'Present',
        }
        if semester_type:
            spi, _, _ = calculate_spi_for_student(student, number, semester_type)
            cpi, tu, tp = calculate_cpi_for_student(
                student, number, semester_type, replacements=replacements[student.id_id])
            row['spi'], row['cpi'] = float(spi), float(cpi)
            row['tu'], row['tp'] = float(tu), float(tp)
        rows.append(row)

    return Response({
        'count': len(rows),
        'students': len(rows),
        'with_grades': sum(1 for r in rows if r['spi'] is not None),
        'rows': rows,
    })


@api_view(['GET'])
@permission_classes([IsAuthenticated])
@authentication_classes([TokenAuthentication])
@role_required(DATABASE_REPORT_ROLES)
def database_nad_sheet(request):
    """The NAD upload sheet for a batch: one row per student and semester in
    the NAD template's column order (see nad_sheet.py).

    Filters as the SPI and CPI report: ``batch`` (a year) is required;
    ``programme_type`` (UG, PG or PHD), ``batch_id`` (one programme and
    discipline) and ``semester`` are optional. Without a semester every graded
    semester of each student has a row.
    """
    from applications.academic_information.nad_sheet import nad_rows

    students, error = _batch_students(request)
    if error:
        return error
    semester = (request.query_params.get('semester') or '').strip()
    if semester and not (semester.isdigit() and int(semester) > 0):
        return Response({'detail': f"Semester '{semester}' is not a semester number."},
                        status=400)
    semester_no = int(semester) if semester else None
    if semester_no:
        students = students.filter(not_dropped_q('', semester_no))
    header, rows = nad_rows(students, semester_no)
    return Response({'columns': header, 'rows': rows, 'count': len(rows),
                     'students': len({row[header.index('RROLL')] for row in rows})})


# --- Student status: withdraw and re-admit --------------------------------

def _status_student(request, roll_no):
    """The student named by ``roll_no`` if the user's programmes cover them."""
    from applications.globals.programme_scope import scopes_for, student_in_scope

    student = (Student.objects
               .select_related('id__user', 'batch_id__discipline',
                               'batch_id__curriculum__programme')
               .filter(id_id=(roll_no or '').strip().upper()).first())
    if student is None or not student_in_scope(student, scopes_for(request.user)):
        return None
    return student


def _status_body(student):
    from applications.academic_information.models import StudentStatusHistory
    from applications.academic_information.student_status import normalise_status
    from applications.academic_information.withdrawal import (
        withdrawal_blockers, withdrawal_cleanup,
    )

    from applications.academic_information.models import SemesterDrop
    from applications.programme_curriculum.models import Semester

    user = student.id.user
    history = (StudentStatusHistory.objects.filter(student=student)
               .select_related('performed_by'))
    drops = (SemesterDrop.objects.filter(student=student)
             .select_related('recorded_by', 'cancelled_by'))
    username = lambda u: u.username if u is not None else None  # noqa: E731
    return {
        'roll_no': student.id_id,
        'name': f'{user.first_name} {user.last_name}'.strip(),
        'discipline': _discipline_label(student),
        'batch': student.batch,
        'semester': student.curr_semester_no,
        'status': normalise_status(student.id.user_status) or 'PRESENT',
        'blockers': withdrawal_blockers(student),
        # Left over from a semester never entered; withdrawing removes these.
        'withdrawal_removes': withdrawal_cleanup(student),
        'history': [{
            'action': h.action,
            'previous_status': h.previous_status,
            'new_status': h.new_status,
            'reason': h.reason,
            'semester_no': h.semester_no,
            'performed_by': h.performed_by.username if h.performed_by_id else None,
            'created_at': h.created_at.isoformat(),
        } for h in history],
        # The semesters a drop can be recorded for, and the drops (live and cancelled).
        'semesters': sorted(Semester.objects.filter(curriculum_id=student.batch_id.curriculum_id)
                            .values_list('semester_no', flat=True))
                     if student.batch_id_id else [],
        'drops': [{
            'id': d.id,
            'semester_no': d.semester_no,
            'academic_year': d.academic_year,
            'reason': d.reason,
            'recorded_by': username(d.recorded_by),
            'recorded_at': d.recorded_at.isoformat(),
            'cancelled_by': username(d.cancelled_by),
            'cancelled_at': d.cancelled_at.isoformat() if d.cancelled_at else None,
            'cancel_reason': d.cancel_reason,
        } for d in drops],
    }


def _not_found():
    return Response({'detail': 'No student with that roll number in your programmes.'},
                    status=status.HTTP_404_NOT_FOUND)


@api_view(['GET'])
@permission_classes([IsAuthenticated])
@authentication_classes([TokenAuthentication])
@role_required(list(ALL_ACAD_ROLES))
def student_status(request):
    """A student's status, what blocks a withdrawal, and its history."""
    student = _status_student(request, request.query_params.get('roll_no'))
    if student is None:
        return _not_found()
    return Response(_status_body(student))


def _change_status(request, change):
    from applications.academic_information.withdrawal import WithdrawalRefused

    student = _status_student(request, request.data.get('roll_no'))
    if student is None:
        return _not_found()
    try:
        change(student, request.data.get('reason'), request.user)
    except WithdrawalRefused as refused:
        body = {'detail': str(refused.detail)}
        if refused.blockers:
            body['blockers'] = refused.blockers
        return Response(body, status=status.HTTP_400_BAD_REQUEST)
    student.id.refresh_from_db()
    return Response(_status_body(student))


@api_view(['POST'])
@permission_classes([IsAuthenticated])
@authentication_classes([TokenAuthentication])
@role_required(list(ALL_ACAD_ROLES))
def withdraw_student(request):
    """Withdraw a student: read-only from now on, records kept."""
    from applications.academic_information.withdrawal import withdraw
    return _change_status(request, withdraw)


@api_view(['POST'])
@permission_classes([IsAuthenticated])
@authentication_classes([TokenAuthentication])
@role_required(list(ALL_ACAD_ROLES))
def readmit_student(request):
    """Re-admit a student withdrawn by mistake."""
    from applications.academic_information.withdrawal import readmit
    return _change_status(request, readmit)


def _change_drop(request, change):
    from applications.academic_information.semester_drop import DropRefused

    student = _status_student(request, request.data.get('roll_no'))
    if student is None:
        return _not_found()
    try:
        change(student)
    except DropRefused as refused:
        body = {'detail': str(refused.detail)}
        if refused.blockers:
            body['blockers'] = refused.blockers
        return Response(body, status=status.HTTP_400_BAD_REQUEST)
    return Response(_status_body(student))


@api_view(['POST'])
@permission_classes([IsAuthenticated])
@authentication_classes([TokenAuthentication])
@role_required(list(ALL_ACAD_ROLES))
def record_semester_drop(request):
    """Record that a student dropped a semester."""
    from applications.academic_information.semester_drop import record_drop
    data = request.data
    return _change_drop(request, lambda student: record_drop(
        student, data.get('semester_no'), data.get('academic_year'), data.get('reason'),
        request.user))


@api_view(['POST'])
@permission_classes([IsAuthenticated])
@authentication_classes([TokenAuthentication])
@role_required(list(ALL_ACAD_ROLES))
def cancel_semester_drop(request):
    """Cancel a drop recorded by mistake; it is kept as cancelled."""
    from applications.academic_information.semester_drop import cancel_drop
    data = request.data
    return _change_drop(request, lambda student: cancel_drop(
        student, data.get('drop_id'), data.get('reason'), request.user))
