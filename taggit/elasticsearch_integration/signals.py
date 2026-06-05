"""
Django signal handlers for automatic Elasticsearch index synchronization.
Connects to Tag model signals to update ES index on create, update, delete.
"""

import logging

from django.db.models.signals import m2m_changed, post_delete, post_save
from django.dispatch import receiver

from taggit.elasticsearch_integration.client import is_es_available
from taggit.elasticsearch_integration.index_manager import IndexManager
from taggit.elasticsearch_integration.serializers import TagDocumentSerializer

logger = logging.getLogger(__name__)


def connect_signals():
    """
    Connect signal handlers for automatic index synchronization.
    Called when the app is ready.
    """
    from taggit.models import Tag, TaggedItem
    
    post_save.connect(on_tag_saved, sender=Tag, dispatch_uid="taggit_es_tag_saved")
    post_delete.connect(on_tag_deleted, sender=Tag, dispatch_uid="taggit_es_tag_deleted")
    
    m2m_changed.connect(
        on_m2m_changed,
        sender=TaggedItem,
        dispatch_uid="taggit_es_m2m_changed",
    )
    
    logger.info("Elasticsearch signal handlers connected.")


def on_tag_saved(sender, instance, created, **kwargs):
    """
    Handle Tag post_save signal.
    Indexes new tags and updates existing tags in Elasticsearch.
    """
    if not is_es_available():
        return
    
    try:
        from taggit.elasticsearch_integration.registry import get_registered_models, get_model_config
        
        registered_models = get_registered_models()
        
        if not registered_models:
            from taggit.elasticsearch_integration.registry import auto_register_tagged_models
            auto_register_tagged_models()
            registered_models = get_registered_models()
        
        for model in registered_models:
            config = get_model_config(model)
            if config:
                index_name = config["index_name"]
                doc = TagDocumentSerializer.serialize(
                    instance,
                    app_label=model._meta.app_label,
                    model_name=model._meta.model_name,
                )
                
                action = {
                    "_index": index_name,
                    "_id": f"{instance.pk}_{model._meta.app_label}_{model._meta.model_name}",
                    "_source": doc,
                }
                
                from taggit.elasticsearch_integration.client import get_es_client
                client = get_es_client()
                client.index(
                    index=index_name,
                    id=action["_id"],
                    body=action["_source"],
                )
                
                logger.debug(f"Indexed tag '{instance.name}' in {index_name}")
        
    except Exception as e:
        logger.error(f"Failed to index tag '{instance.name}': {e}")


def on_tag_deleted(sender, instance, **kwargs):
    """
    Handle Tag post_delete signal.
    Removes tag from Elasticsearch index.
    """
    if not is_es_available():
        return
    
    try:
        from taggit.elasticsearch_integration.registry import get_registered_models, get_model_config
        from taggit.elasticsearch_integration.client import get_es_client
        
        registered_models = get_registered_models()
        client = get_es_client()
        
        for model in registered_models:
            config = get_model_config(model)
            if config:
                index_name = config["index_name"]
                doc_id = f"{instance.pk}_{model._meta.app_label}_{model._meta.model_name}"
                
                try:
                    client.delete(index=index_name, id=doc_id, ignore=[404])
                    logger.debug(f"Deleted tag '{instance.name}' from {index_name}")
                except Exception as e:
                    logger.debug(f"Tag '{instance.name}' not found in {index_name}: {e}")
        
    except Exception as e:
        logger.error(f"Failed to delete tag '{instance.name}' from ES: {e}")


def on_m2m_changed(sender, instance, action, pk_set, model, **kwargs):
    """
    Handle m2m_changed signal for TaggedItem.
    Updates usage counts and ensures tags are indexed when associated with objects.
    """
    if not is_es_available():
        return
    
    if action not in ("post_add", "post_remove", "post_clear"):
        return
    
    try:
        from taggit.models import Tag
        from taggit.elasticsearch_integration.registry import get_registered_models, get_model_config
        from taggit.elasticsearch_integration.client import get_es_client
        
        if action == "post_clear":
            return
        
        if pk_set is None:
            return
        
        tags = Tag.objects.filter(pk__in=pk_set)
        
        for tag in tags:
            on_tag_saved(sender=Tag, instance=tag, created=False)
        
        logger.debug(f"Updated ES index for {len(tags)} tags via m2m_changed ({action})")
        
    except Exception as e:
        logger.error(f"Failed to update ES index via m2m_changed: {e}")
