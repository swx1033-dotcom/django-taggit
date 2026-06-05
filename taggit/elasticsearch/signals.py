import logging

from django.db.models.signals import m2m_changed, post_delete, post_save

from taggit.models import Tag, TaggedItem

from .client import ElasticsearchClient

logger = logging.getLogger(__name__)


def _should_sync():
    return ElasticsearchClient.instance().enabled


def tag_post_save(sender, instance, created, **kwargs):
    if not _should_sync():
        return
    try:
        client = ElasticsearchClient.instance()
        doc = client.document_from_tag(instance)
        doc_id = str(instance.pk)
        if created:
            client.index_document(doc_id, doc)
        else:
            client.update_document(doc_id, doc)
    except Exception:
        logger.exception("Failed to sync tag %s to Elasticsearch", instance.pk)


def tag_post_delete(sender, instance, **kwargs):
    if not _should_sync():
        return
    try:
        client = ElasticsearchClient.instance()
        client.delete_document(str(instance.pk))
    except Exception:
        logger.exception("Failed to delete tag %s from Elasticsearch", instance.pk)


def tagged_item_changed(sender, instance, action, **kwargs):
    if not _should_sync():
        return
    if action not in ("post_add", "post_remove", "post_clear"):
        return
    try:
        client = ElasticsearchClient.instance()
        tag_ids = kwargs.get("pk_set")
        if tag_ids:
            for tag_id in tag_ids:
                try:
                    tag = Tag.objects.get(pk=tag_id)
                    doc = client.document_from_tag(tag)
                    client.update_document(str(tag_id), doc)
                except Tag.DoesNotExist:
                    client.delete_document(str(tag_id))
    except Exception:
        logger.exception("Failed to sync tagged items change to Elasticsearch")


def register_signals():
    post_save.connect(tag_post_save, sender=Tag, dispatch_uid="taggit_es_tag_save")
    post_delete.connect(tag_post_delete, sender=Tag, dispatch_uid="taggit_es_tag_delete")
    m2m_changed.connect(
        tagged_item_changed,
        sender=TaggedItem,
        dispatch_uid="taggit_es_tagged_item_change",
    )
    logger.info("Elasticsearch signals registered for django-taggit.")