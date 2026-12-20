"""Fill `level` and `course_instructor` on course feedback answers that lack
them, where the value is certain. Migration 0066 did this once; run this after
a deploy for answers written by the old code between migrate and restart.
Safe to run again: rows already filled are left alone."""
from django.core.management.base import BaseCommand

from applications.academic_procedures.feedback_backfill import backfill_feedback
from applications.academic_procedures.models import FeedbackResponse, course_registration
from applications.programme_curriculum.models import CourseInstructor


class Command(BaseCommand):
    help = "Fill level and offering on course feedback answers where certain."

    def handle(self, *args, **options):
        counts = backfill_feedback(FeedbackResponse, CourseInstructor, course_registration)
        self.stdout.write(f"Feedback backfill: level set on {counts['level']} rows, "
                          f"offering set on {counts['course_instructor']} rows.")
