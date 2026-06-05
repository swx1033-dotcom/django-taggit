import logging

from django.apps import apps
from django.db import transaction
from django.db.models.signals import post_delete, post_save, pre_save

from taggit.elasticsearch import get_search_backend, is_search_enabled
from taggit.models import ItemBase, TagBase

logger = logging.getLogger(__name__)


class TaggedItemSnapshot:
    def __init__(self, tag_id, lookup):
        self.tag_id = tag_id
        self.lookup = lookup


_signal_registration_complete = False


def register_signal_handlers():
    global _signal_registration_complete
    if _signal_registration_complete:
        return
    for model in apps.get_models():
        if not isinstance(model, type) or model._meta.abstract:
            continue
        if issubclass(model, TagBase):
            post_save.connect(handle_tag_save, sender=model, weak=False)
            post_delete.connect(handle_tag_delete, sender=model, weak=False)
        elif issubclass(model, ItemBase):
            pre_save.connect(cache_item_snapshot, sender=model, weak=False)
            post_save.connect(handle_tagged_item_save, sender=model, weak=False)
            post_delete.connect(handle_tagged_item_delete, sender=model, weak=False)
    _signal_registration_complete = True


def cache_item_snapshot(sender, instance, **kwargs):
    if not instance.pk:
        instance._taggit_es_previous = None
        return
    try:
        previous = sender._default_manager.get(pk=instance.pk)
    except sender.DoesNotExist:
        instance._taggit_es_previous = None
        return
    backend = get_search_backend()
    instance._taggit_es_previous = TaggedItemSnapshot(
        tag_id=previous.tag_id,
        lookup=backend.get_item_lookup(previous),
    )


def handle_tag_save(sender, instance, **kwargs):
    if not is_search_enabled():
        return
    transaction.on_commit(lambda: _safe_index_tag(instance))


def handle_tag_delete(sender, instance, **kwargs):
    if not is_search_enabled():
        return
    transaction.on_commit(lambda: _safe_delete_tag(instance))


def handle_tagged_item_save(sender, instance, **kwargs):
    if not is_search_enabled():
        return
    previous = getattr(instance, "_taggit_es_previous", None)
    transaction.on_commit(lambda: _safe_reindex_related_tags(instance, previous))


def handle_tagged_item_delete(sender, instance, **kwargs):
    if not is_search_enabled():
        return
    transaction.on_commit(lambda: _safe_reindex_related_tags(instance, None))


def _safe_index_tag(tag):
    try:
        get_search_backend().index_tag(tag)
    except Exception:
        logger.exception("Unable to index tag '%s' into Elasticsearch", tag)


def _safe_delete_tag(tag):
    try:
        get_search_backend().delete_tag(tag)
    except Exception:
        logger.exception("Unable to delete tag '%s' from Elasticsearch", tag)


def _safe_reindex_related_tags(item, previous):
    try:
        backend = get_search_backend()
        snapshot = None
        if previous is not None:
            snapshot = {"tag_id": previous.tag_id, "lookup": previous.lookup}
        impacted_ids = backend.get_impacted_tag_ids(item, previous_snapshot=snapshot)
        backend.reindex_tag_ids(item.__class__.tag_model(), impacted_ids)
    except Exception:
        logger.exception(
            "Unable to synchronize Elasticsearch after tagged item change '%s'",
            item,
        )
