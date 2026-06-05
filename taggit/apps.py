from django.apps import AppConfig as BaseConfig
from django.utils.translation import gettext_lazy as _


class TaggitAppConfig(BaseConfig):
    name = "taggit"
    verbose_name = _("Taggit")
    default_auto_field = "django.db.models.AutoField"

    def ready(self):
        """Connect signal handlers when the app is ready."""
        from taggit.handlers import record_tag_history
        from taggit.signals import tags_changed
        
        tags_changed.connect(record_tag_history)
