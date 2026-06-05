from django.apps import AppConfig as BaseConfig
from django.utils.translation import gettext_lazy as _


class TaggitAppConfig(BaseConfig):
    name = "taggit"
    verbose_name = _("Taggit")
    default_auto_field = "django.db.models.AutoField"

    def ready(self):
        from taggit.handlers import record_tag_history
        from taggit.signals import tag_action

        tag_action.connect(record_tag_history)
