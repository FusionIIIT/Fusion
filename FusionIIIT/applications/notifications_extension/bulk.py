"""Send one notification to many users at once."""
from django.contrib.contenttypes.models import ContentType
from django.utils import timezone
from notifications.models import Notification


def notify_many(sender, recipients, verb, description, **data):
    """What notify.send does, but in a few inserts. notify.send saves one row
    per user, so an event for everyone kept the page waiting on thousands of
    writes."""
    actor_type = ContentType.objects.get_for_model(sender)
    now = timezone.now()
    Notification.objects.bulk_create([
        Notification(
            recipient_id=user_id, actor_content_type=actor_type, actor_object_id=sender.pk,
            verb=str(verb), description=description, timestamp=now, data=data)
        for user_id in recipients.values_list('pk', flat=True)
    ], batch_size=1000)
