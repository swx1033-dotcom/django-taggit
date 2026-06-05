from datetime import datetime, timedelta

from django.core.management.base import BaseCommand
from django.utils import timezone

from taggit.models import TagHistory


class Command(BaseCommand):
    help = "Delete tag history entries older than the specified number of days"

    def add_arguments(self, parser):
        parser.add_argument(
            "--keep-days",
            type=int,
            default=90,
            help="Delete history entries older than this many days (default: 90)",
        )
        parser.add_argument(
            "--dry-run",
            action="store_true",
            help="Show what would be deleted without actually deleting",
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
                    "DRY RUN: Would delete {} tag history entries older than {} "
                    "days (before {})".format(count, keep_days, cutoff.strftime("%Y-%m-%d"))
                )
            )
        else:
            deleted, _ = qs.delete()
            self.stdout.write(
                self.style.SUCCESS(
                    "Successfully deleted {} tag history entries older than {} "
                    "days".format(deleted, keep_days)
                )
            )