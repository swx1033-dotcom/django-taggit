"""
Django management command to clean up old tag history records.
"""

from django.core.management.base import BaseCommand, CommandError
from django.utils.translation import gettext_lazy as _

from taggit.models import TagHistory


class Command(BaseCommand):
    help = _("Clean up old tag history records.")

    def add_arguments(self, parser):
        parser.add_argument(
            "--keep-days",
            type=int,
            default=90,
            help=_("Number of days to keep history records (default: 90)"),
        )
        parser.add_argument(
            "--dry-run",
            action="store_true",
            help=_("Show what would be deleted without actually deleting"),
        )

    def handle(self, *args, **options):
        keep_days = options["keep_days"]
        dry_run = options["dry_run"]
        
        if keep_days < 1:
            raise CommandError(_("--keep-days must be at least 1"))
        
        # Get queryset of old records
        old_records = TagHistory.objects.older_than(keep_days)
        count = old_records.count()
        
        if dry_run:
            self.stdout.write(
                self.style.SUCCESS(
                    _("Would delete %(count)d tag history records older than %(days)d days")
                    % {"count": count, "days": keep_days}
                )
            )
        else:
            # Delete in bulk for performance
            deleted, _ = old_records.delete()
            self.stdout.write(
                self.style.SUCCESS(
                    _("Successfully deleted %(count)d tag history records older than %(days)d days")
                    % {"count": deleted, "days": keep_days}
                )
            )
