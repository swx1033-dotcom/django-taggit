"""
Management command to rebuild Elasticsearch indices.
Usage: python manage.py rebuild_index [--model APP.MODEL] [--force]
"""

import logging

from django.core.management.base import BaseCommand, CommandError

from taggit.elasticsearch_integration.client import is_es_available
from taggit.elasticsearch_integration.index_manager import IndexManager
from taggit.elasticsearch_integration.bulk_indexer import BulkIndexer
from taggit.elasticsearch_integration.registry import get_registered_models, auto_register_tagged_models

logger = logging.getLogger(__name__)


class Command(BaseCommand):
    help = "Rebuild Elasticsearch indices for taggit tags."

    def add_arguments(self, parser):
        parser.add_argument(
            "--model",
            type=str,
            help="Rebuild index for a specific model (format: app_label.model_name)",
        )
        parser.add_argument(
            "--force",
            action="store_true",
            help="Skip confirmation prompt",
        )
        parser.add_argument(
            "--chunk-size",
            type=int,
            default=500,
            help="Number of documents per bulk request (default: 500)",
        )

    def handle(self, *args, **options):
        if not is_es_available():
            raise CommandError("Elasticsearch is not available. Please check your configuration.")

        force = options["force"]
        chunk_size = options["chunk_size"]
        model_arg = options.get("model")

        auto_register_tagged_models()
        registered_models = get_registered_models()

        if not registered_models:
            self.stdout.write(self.style.WARNING("No models registered for Elasticsearch indexing."))
            self.stdout.write("Make sure your models use TaggableManager and the app is loaded.")
            return

        if model_arg:
            try:
                app_label, model_name = model_arg.split(".")
            except ValueError:
                raise CommandError("Model must be in format: app_label.model_name")

            from django.apps import apps
            try:
                model = apps.get_model(app_label, model_name)
            except LookupError:
                raise CommandError(f"Model {app_label}.{model_name} not found.")

            if model not in registered_models:
                raise CommandError(f"Model {app_label}.{model_name} is not registered for ES indexing.")

            models_to_rebuild = [model]
        else:
            models_to_rebuild = registered_models

        if not force:
            self.stdout.write("This will rebuild Elasticsearch indices for the following models:")
            for model in models_to_rebuild:
                self.stdout.write(f"  - {model._meta.app_label}.{model._meta.model_name}")
            self.stdout.write("")

            confirm = input("Are you sure you want to continue? [y/N]: ")
            if confirm.lower() not in ("y", "yes"):
                self.stdout.write("Aborted.")
                return

        total_results = {}

        for model in models_to_rebuild:
            app_label = model._meta.app_label
            model_name = model._meta.model_name

            self.stdout.write(f"\nRebuilding index for {app_label}.{model_name}...")

            try:
                IndexManager.rebuild_index(app_label, model_name)
                self.stdout.write(self.style.SUCCESS(f"  Index recreated successfully."))

                result = BulkIndexer.bulk_index_for_model(model, chunk_size=chunk_size)
                total_results[f"{app_label}.{model_name}"] = result

                self.stdout.write(self.style.SUCCESS(
                    f"  Indexed {result['indexed']} tags. "
                    f"Errors: {result.get('errors', 0)}"
                ))

            except Exception as e:
                self.stdout.write(self.style.ERROR(f"  Failed: {e}"))
                total_results[f"{app_label}.{model_name}"] = {"error": str(e)}

        self.stdout.write("\n" + "=" * 50)
        self.stdout.write(self.style.SUCCESS("Rebuild complete!"))
        self.stdout.write("=" * 50)

        for model_name, result in total_results.items():
            status = "OK" if "error" not in result else "FAILED"
            self.stdout.write(f"  {model_name}: {status}")
