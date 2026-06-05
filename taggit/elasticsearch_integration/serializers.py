"""
Serializers for converting Tag and TaggedItem models to Elasticsearch documents.
"""

from django.contrib.contenttypes.models import ContentType
from django.utils import timezone


class TagDocumentSerializer:
    """
    Serializes Tag instances for Elasticsearch indexing.
    """

    @classmethod
    def serialize(cls, tag, app_label=None, model_name=None, content_type_id=None):
        """
        Serialize a Tag instance to a dictionary for Elasticsearch.
        
        Args:
            tag: Tag instance
            app_label: App label for multi-tenant isolation
            model_name: Model name for multi-tenant isolation
            content_type_id: Content type ID for the tagged model
        """
        usage_count = cls._get_usage_count(tag, app_label, model_name)
        
        doc = {
            "tag_id": str(tag.pk),
            "name": tag.name,
            "slug": tag.slug,
            "app_label": app_label or "global",
            "model_name": model_name or "global",
            "content_type_id": str(content_type_id) if content_type_id else None,
            "usage_count": usage_count,
            "created_at": getattr(tag, "created_dt", None) or timezone.now().isoformat(),
            "updated_at": timezone.now().isoformat(),
            "synonyms": getattr(tag, "synonyms", ""),
            "metadata": {
                "model": tag._meta.model_name,
                "app": tag._meta.app_label,
            },
        }
        
        return doc

    @classmethod
    def serialize_bulk(cls, tags, app_label=None, model_name=None, content_type_id=None):
        """
        Serialize multiple Tag instances for bulk indexing.
        
        Returns:
            List of (action, doc) tuples for bulk API
        """
        actions = []
        for tag in tags:
            doc = cls.serialize(tag, app_label, model_name, content_type_id)
            action = {
                "_index": cls._get_index_name(app_label, model_name),
                "_id": f"{tag.pk}_{app_label}_{model_name}",
                "_source": doc,
            }
            actions.append(action)
        return actions

    @staticmethod
    def _get_usage_count(tag, app_label=None, model_name=None):
        """Get the usage count for a tag."""
        try:
            from taggit.models import TaggedItem
            qs = TaggedItem.objects.filter(tag=tag)
            if app_label and model_name:
                try:
                    ct = ContentType.objects.get(app_label=app_label, model=model_name)
                    qs = qs.filter(content_type=ct)
                except ContentType.DoesNotExist:
                    pass
            return qs.count()
        except Exception:
            return 0

    @staticmethod
    def _get_index_name(app_label, model_name):
        """Get index name for the tag."""
        from taggit.elasticsearch_integration.conf import get_index_name
        return get_index_name(app_label, model_name)
