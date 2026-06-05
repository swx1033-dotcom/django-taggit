from django.apps import AppConfig as BaseConfig
from django.utils.translation import gettext_lazy as _


class TaggitAppConfig(BaseConfig):
    name = "taggit"
    verbose_name = _("Taggit")
    default_auto_field = "django.db.models.AutoField"

    def ready(self):
        from taggit.signals import tag_changed
        from taggit.handlers import tag_changed_handler

        tag_changed.connect(tag_changed_handler)
