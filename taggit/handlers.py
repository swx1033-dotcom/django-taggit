from django.dispatch import receiver
from django.contrib.contenttypes.models import ContentType
from taggit.signals import tags_changed
from taggit.models import TagHistory
from taggit.middleware import get_current_user

@receiver(tags_changed)
def record_tag_history(sender, action, instance, tags, **kwargs):
    user = get_current_user()
    if user and not user.is_authenticated:
        user = None
        
    ct = ContentType.objects.get_for_model(instance)
    
    # We use bulk_create to reduce write overhead, even if it's a single object,
    # as it bypasses save() signals and is faster. If in the future we batch multiple
    # history records, bulk_create is already in place.
    TagHistory.objects.bulk_create([
        TagHistory(
            action=action,
            user=user,
            content_type=ct,
            object_id=str(instance.pk),
            tags=tags
        )
    ])
