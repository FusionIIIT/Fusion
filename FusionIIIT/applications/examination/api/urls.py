
from django.conf.urls import url
from . import attendance_views, views


urlpatterns = [

    url(r'^attendance-sheet/courses/$', attendance_views.attendance_courses, name='attendance_sheet_courses'),
    url(r'^attendance-sheet/overview/$', attendance_views.attendance_overview, name='attendance_sheet_overview'),
    url(r'^attendance-sheet/save/$', attendance_views.attendance_save, name='attendance_sheet_save'),
    url(r'^attendance-sheet/copy/$', attendance_views.attendance_copy, name='attendance_sheet_copy'),
    url(r'^attendance-sheet/$', attendance_views.attendance_sheet, name='attendance_sheet'),

    url(r'^exam_view/', views.exam_view, name='exam_view'),
    url(r'^download_template/', views.download_template, name='download_template'),
    url(r'^check_course_students/', views.check_course_students, name='check_course_students'),
    # Removed: acadadmin proxy grade-submission endpoints (submitGrades / upload_grades).
    # Grades are submitted only by the assigned faculty per section via
    # upload_grades_prof (UploadGradesProfAPI); acadadmin's role is verify/moderate.
    url(r'^update_grades/', views.UpdateGradesAPI.as_view(), name='update_grades'),
    url(r'^update_enter_grades/', views.UpdateEnterGradesAPI.as_view(), name='update_enter_grades'),
    url(r'^moderate_student_grades/', views.ModerateStudentGradesAPI.as_view(), name='moderate_student_grades'),
    url(r'^generate_transcript/', views.GenerateTranscript.as_view(), name='generate_transcript'),
    url(r'^generate_transcript_form/', views.GenerateTranscriptForm.as_view(), name='generate_transcript_form'),
    url(r'^generate_result/', views.GenerateResultAPI.as_view(), name='generate_result'),
    url(r'^submit/', views.SubmitAPI.as_view(), name='submit'),
    url(r'^download_excel/', views.DownloadExcelAPI.as_view(), name='download_excel'),
    url(r'^submitGradesProf/', views.SubmitGradesProfAPI.as_view(), name='submitGradesProf'),
    url(r'^upload_grades_prof/', views.UploadGradesProfAPI.as_view(), name='upload_grades_prof'),
    url(r'^allow_grade_resubmission/', views.AllowGradeResubmissionAPI.as_view(), name='allow_grade_resubmission'),
    url(r'^generate_pdf/', views.GeneratePDFAPI.as_view(), name='generate_pdf'),
    url(r'^generate_student_result_pdf/', views.GenerateStudentResultPDFAPI.as_view(), name='generate_student_result_pdf'),
    url(r'^downloadGrades/', views.DownloadGradesAPI.as_view(), name='downloadGrades'),
    url(r'verify_grades_dean/',views.VerifyGradesDeanView.as_view(),name='verify_grades_dean'),
    url(r'update_enter_grades_dean/',views.UpdateEnterGradesDeanView.as_view(),name='update_enter_grades_dean'),
    url(r'validate_dean/',views.ValidateDeanView.as_view(),name='validate_dean'),
    url(r'validate_dean_submit/',views.ValidateDeanSubmitView.as_view(),name='validate_dean_submit'),
    url(r'check_result/',views.CheckResultView.as_view(),name='check_result'),
    url(r'preview_grades/',views.PreviewGradesAPI.as_view(),name='preview_grades'),
    url(r'result-announcements/', views.ResultAnnouncementListAPI.as_view(), name="result-announcements"),
    url(r'update-announcement/', views.UpdateAnnouncementAPI.as_view(), name="update-announcement"),
    url(r'create-announcement/', views.CreateAnnouncementAPI.as_view(), name="create-announcement"),
    url(r'^announcement-students/$', views.AnnouncementStudentsAPI.as_view(), name="announcement-students"),
    url(r'^publish-result-selected/$', views.PublishResultSelectedAPI.as_view(), name="publish-result-selected"),
    url(r'unique-course-reg-years/', views.UniqueRegistrationYearsView.as_view(), name="unique-course-reg-years"),
    url(r'unique-stu-grades-years/', views.UniqueStudentGradeYearsView.as_view(), name="unique-stu-grades-years"),
    url(r'^student/result_semesters/$', views.StudentSemesterListView.as_view(), name='get_student_semesters'),
    url(r'^student/credit_summary/$', views.StudentCreditSummaryView.as_view(), name='student_credit_summary'),
    url(r'^grade_status/', views.GradeStatusAPI.as_view(), name='grade_status'),
    url(r'^grade_summary/', views.GradeSummaryAPI.as_view(), name='grade_summary'),
    url(r'^generate_gradesheet_data/', views.GenerateGradeSheetData.as_view(), name='generate_gradesheet_data'),
    url(r'^generate_gradesheet_form/', views.GenerateGradeSheetForm.as_view(), name='generate_gradesheet_form'),
    url(r'^generate_full_gradesheet_form/', views.GenerateFullGradeSheetForm.as_view(), name='generate_full_gradesheet_form'),
    url(r'^generate_full_gradesheet_data/', views.GenerateFullGradeSheetData.as_view(), name='generate_full_gradesheet_data'),
    url(r'^grade_validation/', views.GradeValidationView.as_view(), name='grade_validation'),
    url(r'^submit_phd_milestone_grades/', views.SubmitPhDMilestoneGradesAPI.as_view(), name='submit_phd_milestone_grades'),
]