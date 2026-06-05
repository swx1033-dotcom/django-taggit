from contextvars import ContextVar

from django.contrib.contenttypes.models import ContentType
from django.db import transaction
from django.dispatch import receiver

from taggit.models import TagHistory
from taggit.signals import tag_history_changed

_current_request = ContextVar("taggit_current_request", default=None)
_pending_histories = ContextVar("taggit_pending_histories", default=None)
_registered_flushes = ContextVar("taggit_registered_flushes", default=None)


class TaggitHistoryMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        token = _current_request.set(request)
        try:
            return self.get_response(request)
        finally:
            _current_request.reset(token)


def get_current_actor():
    request = _current_request.get()
    user = getattr(request, "user", None)
    if getattr(user, "is_authenticated", False):
        return user
    return None


def _get_pending_histories():
    pending_histories = _pending_histories.get()
    if pending_histories is None:
        pending_histories = {}
        _pending_histories.set(pending_histories)
    return pending_histories


def _get_registered_flushes():
    registered_flushes = _registered_flushes.get()
    if registered_flushes is None:
        registered_flushes = set()
        _registered_flushes.set(registered_flushes)
    return registered_flushes


def flush_tag_history_batch(using):
    pending_histories = dict(_get_pending_histories())
    history_batch = pending_histories.pop(using, [])
    _pending_histories.set(pending_histories)

    registered_flushes = set(_get_registered_flushes())
    registered_flushes.discard(using)
    _registered_flushes.set(registered_flushes)

    if history_batch:
        TagHistory.objects.using(using).bulk_create(history_batch)


@receiver(tag_history_changed)
def record_tag_history(
    sender,
    *,
    action,
    instance,
    affected_tags,
    tags_before,
    tags_after,
    using,
    **kwargs,
):
    actor = get_current_actor()
    content_type = ContentType.objects.db_manager(using).get_for_model(instance)
    history = TagHistory(
        operation_type=action,
        actor=actor,
        content_type=content_type,
        object_id=str(instance.pk),
        affected_tags=affected_tags,
        tags_before=tags_before,
        tags_after=tags_after,
    )

    pending_histories = dict(_get_pending_histories())
    history_batch = list(pending_histories.get(using, []))
    history_batch.append(history)
    pending_histories[using] = history_batch
    _pending_histories.set(pending_histories)

    registered_flushes = set(_get_registered_flushes())
    if using in registered_flushes:
        return

    registered_flushes.add(using)
    _registered_flushes.set(registered_flushes)
    transaction.on_commit(lambda: flush_tag_history_batch(using), using=using)
