from datetime import timedelta

from django.core.management.base import BaseCommand
from django.utils import timezone

from taggit.models import TagHistory


class Command(BaseCommand):
    help = "Clean up old tag history records"

    def add_arguments(self, parser):
        parser.add_argument(
            "--keep-days",
            type=int,
            default=90,
            help="Delete history records older than this many days (default: 90)",
        )
        parser.add_argument(
            "--dry-run",
            action="store_true",
            default=False,
            help="Show how many records would be deleted without actually deleting",
        )

    def handle(self, *args, **options):
        keep_days = options["keep_days"]
        dry_run = options["dry_run"]
        cutoff = timezone.now() - timedelta(days=keep_days)

        qs = TagHistory.objects.filter(timestamp__lt=cutoff)
        count = qs.count()

        if dry_run:
            self.stdout.write(
                self.style.WARNING(
                    f"[DRY RUN] Would delete {count} tag history record(s) "
                    f"older than {keep_days} days."
                )
            )
            return

        deleted, _ = qs.delete()
        self.stdout.write(
            self.style.SUCCESS(
                f"Deleted {deleted} tag history record(s) older than {keep_days} days."
            )
        )
