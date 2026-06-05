from django.apps import AppConfig


class ElasticsearchIntegrationConfig(AppConfig):
    name = "taggit.elasticsearch_integration"
    verbose_name = "Taggit Elasticsearch Integration"

    def ready(self):
        """Connect signal handlers when the app is ready."""
        from taggit.elasticsearch_integration import signals as es_signals

        es_signals.connect_signals()
