from django.core.management.base import BaseCommand
from django.utils import timezone
from datetime import timedelta
from taggit.models import TagHistory

class Command(BaseCommand):
    help = 'Clean up old tag history records'

    def add_arguments(self, parser):
        parser.add_argument(
            '--keep-days',
            type=int,
            default=90,
            help='Number of days to keep tag history'
        )

    def handle(self, *args, **options):
        keep_days = options['keep_days']
        cutoff_date = timezone.now() - timedelta(days=keep_days)
        
        # We can delete them in bulk
        deleted_count, _ = TagHistory.objects.filter(timestamp__lt=cutoff_date).delete()
        
        self.stdout.write(
            self.style.SUCCESS(f'Successfully deleted {deleted_count} tag history records older than {keep_days} days')
        )
