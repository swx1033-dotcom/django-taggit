from django.db.models.signals import post_save, post_delete
from django.dispatch import receiver
from taggit.models import Tag, TaggedItem
from taggit.elasticsearch import ElasticsearchBackend
import logging

logger = logging.getLogger(__name__)

# Initialize backend lazily or handle missing ES gracefully
try:
    es_backend = ElasticsearchBackend()
except Exception as e:
    logger.error(f"Failed to initialize Elasticsearch backend: {e}")
    es_backend = None

@receiver(post_save, sender=Tag)
def tag_saved(sender, instance, **kwargs):
    if es_backend:
        try:
            es_backend.index_tag(instance)
        except Exception as e:
            logger.error(f"Error indexing tag {instance.id}: {e}")

@receiver(post_delete, sender=Tag)
def tag_deleted(sender, instance, **kwargs):
    if es_backend:
        try:
            es_backend.delete_tag(instance)
        except Exception as e:
            logger.error(f"Error deleting tag {instance.id} from index: {e}")

@receiver(post_save, sender=TaggedItem)
def tagged_item_saved(sender, instance, **kwargs):
    if es_backend:
        try:
            es_backend.update_tagged_item(instance.content_type_id, instance.object_id)
        except Exception as e:
            logger.error(f"Error updating tagged item {instance.id}: {e}")

@receiver(post_delete, sender=TaggedItem)
def tagged_item_deleted(sender, instance, **kwargs):
    if es_backend:
        try:
            es_backend.update_tagged_item(instance.content_type_id, instance.object_id)
        except Exception as e:
            logger.error(f"Error updating tagged item {instance.id}: {e}")
