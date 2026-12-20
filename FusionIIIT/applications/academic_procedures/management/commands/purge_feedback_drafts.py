"""Delete course feedback drafts not saved for a while. A draft holds a
student's answers under their name until they submit; a student who never
submits would otherwise keep one forever. Feedback windows last days, so a
draft untouched for 30 days belongs to a window that has closed."""
import datetime

from django.core.management.base import BaseCommand
from django.utils import timezone

from applications.academic_procedures.models import FeedbackDraft


class Command(BaseCommand):
    help = "Delete feedback drafts not saved in the last --days days (default 30)."

    def add_arguments(self, parser):
        parser.add_argument("--days", type=int, default=30)

    def handle(self, *args, **options):
        cutoff = timezone.now() - datetime.timedelta(days=options["days"])
        deleted, _ = FeedbackDraft.objects.filter(updated_at__lt=cutoff).delete()
        self.stdout.write(f"Deleted {deleted} feedback drafts older than {options['days']} days.")
