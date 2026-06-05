import logging

from django.core.management.base import BaseCommand

from taggit.models import Tag

logger = logging.getLogger(__name__)


class Command(BaseCommand):
    help = "Rebuild the Elasticsearch index for django-taggit tags"

    def add_arguments(self, parser):
        parser.add_argument(
            "--chunk-size",
            type=int,
            default=2000,
            help="Number of documents per bulk request (default: 2000)",
        )
        parser.add_argument(
            "--force",
            action="store_true",
            default=False,
            help="Delete and recreate the index before rebuilding",
        )
        parser.add_argument(
            "--no-refresh",
            action="store_true",
            default=False,
            help="Skip refreshing the index after rebuild",
        )
        parser.add_argument(
            "--quiet",
            action="store_true",
            default=False,
            help="Suppress progress output",
        )

    def handle(self, *args, **options):
        from taggit.elasticsearch.client import ElasticsearchClient

        client = ElasticsearchClient.instance()

        if not client.enabled:
            self.stdout.write(
                self.style.ERROR(
                    "Elasticsearch is not configured. "
                    "Set TAGGIT_ES_HOSTS in your Django settings."
                )
            )
            return

        if not client.ping():
            self.stdout.write(
                self.style.ERROR(
                    "Could not connect to Elasticsearch at %s" % client._hosts
                )
            )
            return

        chunk_size = options["chunk_size"]
        force = options["force"]
        quiet = options["quiet"]

        if force:
            if not quiet:
                self.stdout.write("Deleting existing index...")
            client.delete_index()

        if not quiet:
            self.stdout.write("Creating index with mapping...")
        client.create_index(force=force)

        if not quiet:
            self.stdout.write("Indexing tags...")

        total = Tag.objects.count()
        if total == 0:
            if not quiet:
                self.stdout.write(self.style.SUCCESS("No tags to index."))
            return

        indexed = 0
        actions = []
        for tag in Tag.objects.iterator(chunk_size=chunk_size):
            doc = client.document_from_tag(tag)
            actions.append({
                "_index": client.get_index_name(),
                "_id": str(tag.pk),
                "_source": doc,
            })
            if len(actions) >= chunk_size:
                client.bulk_index(actions, chunk_size=chunk_size)
                indexed += len(actions)
                if not quiet:
                    self.stdout.write(
                        f"  Indexed {indexed}/{total} tags..."
                    )
                actions = []

        if actions:
            client.bulk_index(actions, chunk_size=chunk_size)
            indexed += len(actions)
            if not quiet:
                self.stdout.write(
                    f"  Indexed {indexed}/{total} tags..."
                )

        if not options["no_refresh"]:
            if not quiet:
                self.stdout.write("Refreshing index...")
            client.refresh()

        if not quiet:
            self.stdout.write(
                self.style.SUCCESS(
                    f"Successfully indexed {indexed} tags."
                )
            )