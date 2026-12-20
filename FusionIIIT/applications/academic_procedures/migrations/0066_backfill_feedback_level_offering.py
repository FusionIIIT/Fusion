from django.db import migrations

from applications.academic_procedures.feedback_backfill import backfill_feedback


def forwards(apps, schema_editor):
    result = backfill_feedback(
        apps.get_model("academic_procedures", "FeedbackResponse"),
        apps.get_model("programme_curriculum", "CourseInstructor"),
        apps.get_model("academic_procedures", "course_registration"),
    )
    print(f"\n  feedback backfill: level on {result['level']} rows, "
          f"offering on {result['course_instructor']} rows")


class Migration(migrations.Migration):

    dependencies = [
        ("academic_procedures", "0065_feedback_draft_and_level"),
    ]

    operations = [
        migrations.RunPython(forwards, migrations.RunPython.noop),
    ]
