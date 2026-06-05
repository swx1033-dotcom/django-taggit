from datetime import timedelta

from django.core.management.base import BaseCommand
from django.utils import timezone

from taggit.models import TagHistory


class Command(BaseCommand):
    help = "Remove tag history older than the configured retention window"

    def add_arguments(self, parser):
        parser.add_argument(
            "--keep-days",
            type=int,
            default=90,
            dest="keep_days",
        )

    def handle(self, *args, **options):
        keep_days = options["keep_days"]
        cutoff = timezone.now() - timedelta(days=keep_days)
        deleted_count, _ = TagHistory.objects.filter(timestamp__lt=cutoff).delete()
        self.stdout.write(
            f"Successfully removed {deleted_count} tag history records older than {keep_days} days"
        )
