"""
Index management operations: create, delete, rebuild indices.
"""

import logging

from elasticsearch.exceptions import NotFoundError

from taggit.elasticsearch_integration.client import get_es_client, get_index_mapping, is_es_available
from taggit.elasticsearch_integration.conf import get_index_name, get_all_index_names

logger = logging.getLogger(__name__)


class IndexManager:
    """Manages Elasticsearch index lifecycle operations."""

    @classmethod
    def create_index(cls, app_label=None, model_name=None, ignore_existing=True):
        """
        Create an Elasticsearch index with proper mapping.
        
        Args:
            app_label: App label for multi-tenant isolation
            model_name: Model name for multi-tenant isolation
            ignore_existing: If True, don't raise error if index exists
        """
        if not is_es_available():
            logger.warning("Elasticsearch is not available. Cannot create index.")
            return False
        
        client = get_es_client()
        index_name = get_index_name(app_label, model_name)
        mapping = get_index_mapping()
        
        try:
            client.indices.create(index=index_name, body=mapping)
            logger.info(f"Created Elasticsearch index: {index_name}")
            return True
        except Exception as e:
            if "resource_already_exists_exception" in str(e).lower() and ignore_existing:
                logger.info(f"Index {index_name} already exists, skipping creation.")
                return True
            else:
                logger.error(f"Failed to create index {index_name}: {e}")
                raise

    @classmethod
    def delete_index(cls, app_label=None, model_name=None, ignore_missing=True):
        """
        Delete an Elasticsearch index.
        
        Args:
            app_label: App label for multi-tenant isolation
            model_name: Model name for multi-tenant isolation
            ignore_missing: If True, don't raise error if index doesn't exist
        """
        if not is_es_available():
            logger.warning("Elasticsearch is not available. Cannot delete index.")
            return False
        
        client = get_es_client()
        index_name = get_index_name(app_label, model_name)
        
        try:
            client.indices.delete(index=index_name)
            logger.info(f"Deleted Elasticsearch index: {index_name}")
            return True
        except NotFoundError:
            if ignore_missing:
                logger.info(f"Index {index_name} does not exist, skipping deletion.")
                return True
            raise
        except Exception as e:
            logger.error(f"Failed to delete index {index_name}: {e}")
            raise

    @classmethod
    def rebuild_index(cls, app_label=None, model_name=None):
        """
        Rebuild an index by deleting and recreating it.
        
        Args:
            app_label: App label for multi-tenant isolation
            model_name: Model name for multi-tenant isolation
        """
        cls.delete_index(app_label, model_name, ignore_missing=True)
        return cls.create_index(app_label, model_name, ignore_existing=True)

    @classmethod
    def rebuild_all_indices(cls):
        """Rebuild all registered indices."""
        results = {}
        
        for index_name in get_all_index_names():
            try:
                cls.delete_index_by_name(index_name, ignore_missing=True)
                cls.create_index_by_name(index_name, ignore_existing=True)
                results[index_name] = "success"
            except Exception as e:
                results[index_name] = f"error: {e}"
        
        return results

    @classmethod
    def create_index_by_name(cls, index_name, ignore_existing=True):
        """Create an index by its full name."""
        if not is_es_available():
            return False
        
        client = get_es_client()
        mapping = get_index_mapping()
        
        try:
            client.indices.create(index=index_name, body=mapping)
            logger.info(f"Created Elasticsearch index: {index_name}")
            return True
        except Exception as e:
            if "resource_already_exists_exception" in str(e).lower() and ignore_existing:
                return True
            raise

    @classmethod
    def delete_index_by_name(cls, index_name, ignore_missing=True):
        """Delete an index by its full name."""
        if not is_es_available():
            return False
        
        client = get_es_client()
        
        try:
            client.indices.delete(index=index_name)
            logger.info(f"Deleted Elasticsearch index: {index_name}")
            return True
        except NotFoundError:
            if ignore_missing:
                return True
            raise

    @classmethod
    def index_exists(cls, app_label=None, model_name=None):
        """Check if an index exists."""
        if not is_es_available():
            return False
        
        client = get_es_client()
        index_name = get_index_name(app_label, model_name)
        
        return client.indices.exists(index=index_name)

    @classmethod
    def get_index_stats(cls, app_label=None, model_name=None):
        """Get statistics for an index."""
        if not is_es_available():
            return None
        
        client = get_es_client()
        index_name = get_index_name(app_label, model_name)
        
        try:
            stats = client.indices.stats(index=index_name)
            return stats
        except NotFoundError:
            return None
