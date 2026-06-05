"""
Signal handlers for django-taggit history.
"""

from django.contrib.contenttypes.models import ContentType

from taggit.models import TagHistory


def record_tag_history(sender, instance, action, tags, previous_tags, next_tags, user=None, **kwargs):
    """
    Record tag change history.
    
    Args:
        sender: The model class that sent the signal.
        instance: The instance whose tags were changed.
        action: The action performed ('added', 'removed', 'cleared', 'set').
        tags: List of tags affected by this action.
        previous_tags: List of tags before the action.
        next_tags: List of tags after the action.
        user: The user who performed the action (optional).
    """
    content_type = ContentType.objects.get_for_model(instance)
    
    TagHistory.objects.create(
        action=action,
        user=user,
        content_type=content_type,
        object_id=str(instance.pk),
        tags=tags,
        previous_tags=previous_tags,
        next_tags=next_tags,
    )
