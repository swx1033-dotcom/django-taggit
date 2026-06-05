"""
Management command to create Elasticsearch indices.
Usage: python manage.py create_es_index [--model APP.MODEL]
"""

from django.core.management.base import BaseCommand, CommandError

from taggit.elasticsearch_integration.client import is_es_available
from taggit.elasticsearch_integration.index_manager import IndexManager
from taggit.elasticsearch_integration.registry import get_registered_models, auto_register_tagged_models


class Command(BaseCommand):
    help = "Create Elasticsearch indices for taggit tags."

    def add_arguments(self, parser):
        parser.add_argument(
            "--model",
            type=str,
            help="Create index for a specific model (format: app_label.model_name)",
        )
        parser.add_argument(
            "--all",
            action="store_true",
            help="Create indices for all registered models",
        )

    def handle(self, *args, **options):
        if not is_es_available():
            raise CommandError("Elasticsearch is not available. Please check your configuration.")

        auto_register_tagged_models()
        registered_models = get_registered_models()

        if not registered_models:
            self.stdout.write(self.style.WARNING("No models registered for Elasticsearch indexing."))
            return

        model_arg = options.get("model")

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

            if IndexManager.create_index(app_label, model_name):
                self.stdout.write(self.style.SUCCESS(
                    f"Index created for {app_label}.{model_name}"
                ))
            else:
                self.stdout.write(self.style.WARNING(
                    f"Index already exists for {app_label}.{model_name}"
                ))

        elif options.get("all"):
            for model in registered_models:
                app_label = model._meta.app_label
                model_name = model._meta.model_name

                if IndexManager.create_index(app_label, model_name):
                    self.stdout.write(self.style.SUCCESS(
                        f"Index created for {app_label}.{model_name}"
                    ))
                else:
                    self.stdout.write(self.style.WARNING(
                        f"Index already exists for {app_label}.{model_name}"
                    ))

        else:
            for model in registered_models:
                app_label = model._meta.app_label
                model_name = model._meta.model_name

                if IndexManager.create_index(app_label, model_name):
                    self.stdout.write(self.style.SUCCESS(
                        f"Index created for {app_label}.{model_name}"
                    ))
                else:
                    self.stdout.write(self.style.WARNING(
                        f"Index already exists for {app_label}.{model_name}"
                    ))
