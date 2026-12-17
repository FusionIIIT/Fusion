from django.conf.urls import url

from . import views

urlpatterns = [

    # url(r'^courses',views.course_api,name='course-get-api'),

    # url(r'^curriculum',views.curriculum_api,name='curriculum-get-api'),

    # url(r'^curriculum_instructor',views.curriculum_instructor_api,name='curriculum_instructor-get-api'),

    # url(r'^students',views.student_api,name='student-get-api'),

    # url(r'^meeting',views.meeting_api,name='meeting-get-api'),

    # url(r'^calendar',views.ListCalendarView.as_view(),name='calendar-get-api'),
    # url(r'^update-calendar',views.update_calendar,name='calendar-update-api'),
    # url(r'^add-calendar',views.add_calendar,name='calendar-add-api'),
    # url(r'^delete-calendar',views.delete_calendar,name='calendar-delete-api'),
    url(r'^check-allocation$', views.check_allocation_api, name='check-allocation-api'),
    url(r'^start-allocation$', views.start_allocation_api, name='start-allocation-api'),
    url(r'^add-course-to-slots$', views.add_course_to_slots_api, name='add-course-to-slots-api'),
    url(r'^allocation-results$', views.get_allocation_results, name='allocation-results-api'),
    url(r'^allocation-results/export$', views.export_allocation_course, name='allocation-results-export-api'),
    url(r'^allocation-results/export-all$', views.export_all_allocation_courses, name='allocation-results-export-all-api'),
    url(r'^generatexlsheet$', views.generate_xlsheet_api, name='generate-xlsheet-api'),
    url(r'^available-courses/$', views.available_courses, name='available_courses'),
    url(r'^database/filters/$', views.database_report_filters,
        name='database_report_filters'),
    url(r'^database/course-registrations/$', views.database_course_registrations,
        name='database_course_registrations'),
    url(r'^database/backlog-registrations/$', views.database_backlog_registrations,
        name='database_backlog_registrations'),
    url(r'^database/student-credit-totals/$', views.database_student_credit_totals,
        name='database_student_credit_totals'),
    url(r'^database/course-registration-counts/$', views.database_course_registration_counts,
        name='database_course_registration_counts'),
    url(r'^database/swayam-registrations/$', views.database_swayam_registrations,
        name='database_swayam_registrations'),
    url(r'^database/semester-registrations/$', views.database_semester_registrations,
        name='database_semester_registrations'),
    url(r'^database/credits-earned/$', views.database_credits_earned,
        name='database_credits_earned'),
    url(r'^database/active-backlogs/$', views.database_active_backlogs,
        name='database_active_backlogs'),
    url(r'^database/report-courses/$', views.database_report_courses,
        name='database_report_courses'),
    url(r'^database/core-course-grades/$', views.database_course_grades,
        name='database_core_course_grades'),
    url(r'^database/batch-wise-student-count/$', views.database_batch_wise_student_count,
        name='database_batch_wise_student_count'),
    url(r'^database/branch-wise-student-count/$', views.database_branch_wise_student_count,
        name='database_branch_wise_student_count'),
    url(r'^database/remaining-core-grades/$', views.database_course_grades,
        name='database_remaining_core_grades'),
    url(r'^database/spi-cpi/$', views.database_spi_cpi,
        name='database_spi_cpi'),
    url(r'^database/nad-sheet/$', views.database_nad_sheet,
        name='database_nad_sheet'),
    url(r'^student-status/$', views.student_status, name='student_status'),
    url(r'^student-status/withdraw/$', views.withdraw_student, name='withdraw_student'),
    url(r'^student-status/readmit/$', views.readmit_student, name='readmit_student'),
    url(r'^student-status/drop/$', views.record_semester_drop, name='record_semester_drop'),
    url(r'^student-status/drop/cancel/$', views.cancel_semester_drop,
        name='cancel_semester_drop'),
    url(r'^database/category-wise-student-count/$',
        views.database_category_wise_student_count,
        name='database_category_wise_student_count'),
    url(r'^export-all-courses-zip/$', views.export_all_courses_zip, name='export-all-courses-zip'),
    url(r'^generate_preregistration_report',views.generate_preregistration_report, name = "generate_preregistration_report"),
    url(r'^calendar/$',        views.list_calendar,   name='list_calendar'),
    url(r'^calendar/add/$',    views.add_calendar,    name='add_calendar'),
    url(r'^calendar/update/$', views.update_calendar, name='update_calendar'),
    url(r'^calendar/delete/$', views.delete_calendar, name='delete_calendar'),
    url(r'^calendar/clear/$',  views.clear_calendar,  name='clear_calendar'),
    url(r'^calendar/export/$', views.export_calendar, name='export_calendar'),
    url(r'^calendar/import/$', views.import_calendar, name='import_calendar'),

    # Section assignment (Academics > Section Assignment)
    url(r'^section/batches/$',  views.section_batches,  name='section_batches'),
    url(r'^section/students/$', views.section_students, name='section_students'),
    url(r'^section/assign/$',   views.assign_section,   name='assign_section'),
    url(r'^section/in-use/$',   views.sections_in_use,  name='sections_in_use'),


    # url(r'^holiday',views.holiday_api,name='holiday-get-api'),

    # url(r'^timetable',views.timetable_api,name='timetable-get-api'),

    # url(r'^exam_timetable',views.exam_timetable_api,name='exam_timetable-get-api'),

    # url(r'^student_attendance',views.student_attendance_api,name='student_attendance-get-api'),

    # url(r'^grades',views.grades_api,name='grades-get-api'),

    # url(r'^spi',views.spi_api,name='spi-get-api')
]
