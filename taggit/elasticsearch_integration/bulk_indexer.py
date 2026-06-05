"""
Bulk indexing operations for large datasets.
"""

import logging

from django.contrib.contenttypes.models import ContentType

from taggit.elasticsearch_integration.client import get_es_client, is_es_available
from taggit.elasticsearch_integration.conf import get_index_name, get_es_config
from taggit.elasticsearch_integration.serializers import TagDocumentSerializer

logger = logging.getLogger(__name__)


class BulkIndexer:
    """
    Handles bulk indexing operations for efficient indexing of large datasets.
    """

    @classmethod
    def bulk_index_tags(
        cls,
        tags,
        app_label=None,
        model_name=None,
        content_type_id=None,
        chunk_size=None,
    ):
        """
        Bulk index a list of tags into Elasticsearch.
        
        Args:
            tags: QuerySet or list of Tag instances
            app_label: App label for multi-tenant isolation
            model_name: Model name for multi-tenant isolation
            content_type_id: Content type ID for the tagged model
            chunk_size: Number of documents per bulk request
            
        Returns:
            Dict with indexing statistics
        """
        if not is_es_available():
            logger.warning("Elasticsearch is not available. Bulk indexing skipped.")
            return {"indexed": 0, "errors": 0}
        
        if chunk_size is None:
            config = get_es_config()
            chunk_size = config.get("bulk_chunk_size", 500)
        
        index_name = get_index_name(app_label, model_name)
        client = get_es_client()
        
        if hasattr(tags, "iterator"):
            tags = list(tags)
        
        total_indexed = 0
        total_errors = 0
        
        for i in range(0, len(tags), chunk_size):
            chunk = tags[i:i + chunk_size]
            
            actions = TagDocumentSerializer.serialize_bulk(
                chunk,
                app_label=app_label,
                model_name=model_name,
                content_type_id=content_type_id,
            )
            
            try:
                if actions:
                    success, errors = cls._execute_bulk(client, actions)
                    total_indexed += success
                    total_errors += len(errors)
                    
                    logger.info(
                        f"Bulk indexed {len(chunk)} tags to {index_name}. "
                        f"Success: {success}, Errors: {len(errors)}"
                    )
            except Exception as e:
                logger.error(f"Bulk indexing failed for chunk {i}: {e}")
                total_errors += len(chunk)
        
        return {
            "indexed": total_indexed,
            "errors": total_errors,
            "total": len(tags),
        }

    @classmethod
    def bulk_index_for_model(cls, model, chunk_size=None):
        """
        Bulk index all tags associated with a specific model.
        
        Args:
            model: Django model class with TaggableManager
            chunk_size: Number of documents per bulk request
            
        Returns:
            Dict with indexing statistics
        """
        from taggit.models import Tag
        
        content_type = ContentType.objects.get_for_model(model)
        
        tagged_items = model._meta.get_field("tags").through.objects.filter(
            content_type=content_type
        ).select_related("tag")
        
        tags = set()
        for item in tagged_items:
            tags.add(item.tag)
        
        tags = list(tags)
        
        return cls.bulk_index_tags(
            tags,
            app_label=model._meta.app_label,
            model_name=model._meta.model_name,
            content_type_id=content_type.pk,
            chunk_size=chunk_size,
        )

    @classmethod
    def bulk_index_all(cls, chunk_size=None):
        """
        Bulk index all tags for all registered models.
        
        Returns:
            Dict with per-model indexing statistics
        """
        from taggit.elasticsearch_integration.registry import get_registered_models
        from taggit.models import Tag
        
        results = {}
        
        registered_models = get_registered_models()
        
        if not registered_models:
            all_tags = Tag.objects.all()
            result = cls.bulk_index_tags(all_tags, chunk_size=chunk_size)
            results["global"] = result
            return results
        
        for model in registered_models:
            try:
                result = cls.bulk_index_for_model(model, chunk_size=chunk_size)
                results[f"{model._meta.app_label}.{model._meta.model_name}"] = result
            except Exception as e:
                logger.error(f"Failed to index tags for {model}: {e}")
                results[f"{model._meta.app_label}.{model._meta.model_name}"] = {
                    "indexed": 0,
                    "errors": -1,
                    "error": str(e),
                }
        
        return results

    @classmethod
    def delete_by_query(cls, app_label=None, model_name=None, query=None):
        """
        Delete documents from index by query.
        
        Args:
            app_label: App label for multi-tenant isolation
            model_name: Model name for multi-tenant isolation
            query: Elasticsearch query dict. If None, deletes all documents.
            
        Returns:
            Number of deleted documents
        """
        if not is_es_available():
            return 0
        
        client = get_es_client()
        index_name = get_index_name(app_label, model_name)
        
        if not client.indices.exists(index=index_name):
            return 0
        
        try:
            if query:
                response = client.delete_by_query(
                    index=index_name,
                    body={"query": query},
                )
            else:
                response = client.delete_by_query(
                    index=index_name,
                    body={"query": {"match_all": {}}},
                )
            
            deleted = response.get("deleted", 0)
            logger.info(f"Deleted {deleted} documents from {index_name}")
            return deleted
            
        except Exception as e:
            logger.error(f"Delete by query failed for {index_name}: {e}")
            return 0

    @staticmethod
    def _execute_bulk(client, actions):
        """
        Execute a bulk indexing request.
        
        Returns:
            Tuple of (success_count, errors_list)
        """
        from elasticsearch.helpers import bulk
        
        try:
            success, errors = bulk(client, actions, raise_on_error=False)
            return success, errors
        except Exception as e:
            logger.error(f"Bulk operation failed: {e}")
            return 0, actions
