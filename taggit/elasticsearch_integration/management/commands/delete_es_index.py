"""
Management command to delete Elasticsearch indices.
Usage: python manage.py delete_es_index [--model APP.MODEL] [--all]
"""

from django.core.management.base import BaseCommand, CommandError

from taggit.elasticsearch_integration.client import is_es_available
from taggit.elasticsearch_integration.index_manager import IndexManager
from taggit.elasticsearch_integration.registry import get_registered_models, auto_register_tagged_models


class Command(BaseCommand):
    help = "Delete Elasticsearch indices for taggit tags."

    def add_arguments(self, parser):
        parser.add_argument(
            "--model",
            type=str,
            help="Delete index for a specific model (format: app_label.model_name)",
        )
        parser.add_argument(
            "--all",
            action="store_true",
            help="Delete all taggit indices",
        )
        parser.add_argument(
            "--force",
            action="store_true",
            help="Skip confirmation prompt",
        )

    def handle(self, *args, **options):
        if not is_es_available():
            raise CommandError("Elasticsearch is not available. Please check your configuration.")

        force = options.get("force", False)
        model_arg = options.get("model")
        delete_all = options.get("all", False)

        if not force:
            self.stdout.write(self.style.WARNING("WARNING: This will delete Elasticsearch indices."))
            self.stdout.write("All indexed tag data will be lost.")
            confirm = input("Are you sure you want to continue? [y/N]: ")
            if confirm.lower() not in ("y", "yes"):
                self.stdout.write("Aborted.")
                return

        if model_arg:
            try:
                app_label, model_name = model_arg.split(".")
            except ValueError:
                raise CommandError("Model must be in format: app_label.model_name")

            if IndexManager.delete_index(app_label, model_name):
                self.stdout.write(self.style.SUCCESS(
                    f"Index deleted for {app_label}.{model_name}"
                ))
            else:
                self.stdout.write(self.style.WARNING(
                    f"Index not found for {app_label}.{model_name}"
                ))

        elif delete_all:
            auto_register_tagged_models()
            registered_models = get_registered_models()

            for model in registered_models:
                app_label = model._meta.app_label
                model_name = model._meta.model_name

                if IndexManager.delete_index(app_label, model_name):
                    self.stdout.write(self.style.SUCCESS(
                        f"Index deleted for {app_label}.{model_name}"
                    ))
                else:
                    self.stdout.write(self.style.WARNING(
                        f"Index not found for {app_label}.{model_name}"
                    ))

            self.stdout.write(self.style.SUCCESS("All indices deleted."))

        else:
            self.stdout.write("Please specify --model or --all.")
