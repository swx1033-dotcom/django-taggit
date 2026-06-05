import threading

from django.contrib.contenttypes.models import ContentType

from taggit.models import TagHistory
from taggit.utils import get_current_actor

_batch_context = threading.local()


def _is_batch_mode():
    return getattr(_batch_context, "active", False)


def _get_batch_buffer():
    if not hasattr(_batch_context, "buffer"):
        _batch_context.buffer = []
    return _batch_context.buffer


def _flush_batch_buffer():
    buffer = _get_batch_buffer()
    if buffer:
        TagHistory.objects.bulk_create(buffer)
        buffer.clear()


class batch_history:
    def __enter__(self):
        _batch_context.active = True
        if not hasattr(_batch_context, "buffer"):
            _batch_context.buffer = []
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        try:
            if exc_type is None:
                _flush_batch_buffer()
        finally:
            _batch_context.active = False
            _batch_context.buffer = []
        return False


def record_tag_history(sender, **kwargs):
    instance = kwargs.get("instance")
    action = kwargs.get("action")
    tags = kwargs.get("tags", [])
    snapshot_before = kwargs.get("snapshot_before", [])
    snapshot_after = kwargs.get("snapshot_after", [])

    if instance is None or action is None:
        return

    content_type = ContentType.objects.get_for_model(instance)

    actor = get_current_actor()
    if actor is None:
        actor = ""

    record = TagHistory(
        action=action,
        actor=actor,
        content_type=content_type,
        object_id=str(instance.pk),
        tags=tags,
        snapshot_before=snapshot_before,
        snapshot_after=snapshot_after,
    )

    if _is_batch_mode():
        _get_batch_buffer().append(record)
    else:
        record.save()
