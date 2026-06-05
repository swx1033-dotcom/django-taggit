from django.apps import apps
from django.core.management.base import BaseCommand, CommandError

from taggit.elasticsearch import (
    TaggitElasticsearchConfigurationError,
    TaggitElasticsearchUnavailable,
    get_search_backend,
)


class Command(BaseCommand):
    help = "Rebuild Elasticsearch indices for taggit tags"

    def add_arguments(self, parser):
        parser.add_argument(
            "--tag-model",
            dest="tag_model",
            help="Limit rebuilding to a specific tag model, e.g. taggit.Tag or tests.TenantTag",
        )
        parser.add_argument(
            "--batch-size",
            type=int,
            default=500,
            help="Bulk indexing batch size",
        )
        parser.add_argument(
            "--no-recreate",
            action="store_true",
            help="Keep existing index mappings and only upsert documents",
        )

    def handle(self, *args, **options):
        backend = get_search_backend()
        try:
            if not backend.enabled:
                raise TaggitElasticsearchUnavailable(
                    "Elasticsearch integration is disabled. Set TAGGIT_ES_ENABLED=1 or configure TAGGIT_ES_URL."
                )
            tag_model = None
            if options["tag_model"]:
                try:
                    tag_model = apps.get_model(options["tag_model"])
                except LookupError as exc:
                    raise CommandError(
                        f"Unknown tag model '{options['tag_model']}'"
                    ) from exc
            indexed_count = backend.rebuild_index(
                tag_model=tag_model,
                batch_size=options["batch_size"],
                recreate=not options["no_recreate"],
            )
        except (
            TaggitElasticsearchConfigurationError,
            TaggitElasticsearchUnavailable,
        ) as exc:
            raise CommandError(str(exc)) from exc

        model_label = tag_model._meta.label_lower if tag_model is not None else "all tag models"
        self.stdout.write(
            self.style.SUCCESS(
                f"Successfully indexed {indexed_count} tags for {model_label}."
            )
        )
