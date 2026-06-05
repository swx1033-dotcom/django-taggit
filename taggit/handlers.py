import threading

from django.db import models

from taggit.models import TagHistory

_local = threading.local()


def get_current_operator():
    return getattr(_local, "operator", "")


def set_current_operator(operator):
    _local.operator = operator or ""


def record_tag_history(
    sender,
    instance,
    through,
    tag_relname,
    operation_type,
    tags,
    previous_tags,
    operator,
    **kwargs,
):
    from django.contrib.contenttypes.models import ContentType

    content_type = ContentType.objects.get_for_model(instance)
    object_id = str(instance.pk)

    TagHistory.objects.create(
        content_type=content_type,
        object_id=object_id,
        tag_relname=tag_relname,
        timestamp=kwargs.get("timestamp"),
        operation_type=operation_type,
        tags=list(tags) if tags else [],
        previous_tags=list(previous_tags) if previous_tags else [],
        operator=operator or get_current_operator(),
    )


def tag_changed_handler(sender, **kwargs):
    record_tag_history(sender=sender, **kwargs)