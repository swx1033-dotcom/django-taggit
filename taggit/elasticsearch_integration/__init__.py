"""
django-taggit Elasticsearch Integration Module

Provides full-text search, intelligent tag recommendation, and similar tag queries
powered by Elasticsearch.

Features:
- Automatic index synchronization via Django signals
- Full-text search with Chinese/English tokenization, prefix/fuzzy matching, synonym expansion
- Tag recommendation from text input
- Similar tag queries based on co-occurrence matrix
- Bulk indexing operations for large datasets
- Multi-tenant support (separate indices per app/model)
- Management commands for index maintenance
"""

default_app_config = "taggit.elasticsearch_integration.apps.ElasticsearchIntegrationConfig"
