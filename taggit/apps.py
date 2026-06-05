from django.apps import AppConfig as BaseConfig
from django.conf import settings
from django.utils.translation import gettext_lazy as _


class TaggitAppConfig(BaseConfig):
    name = "taggit"
    verbose_name = _("Taggit")
    default_auto_field = "django.db.models.AutoField"

    def ready(self):
        if not getattr(settings, "TAGGIT_ES_AUTO_SYNC", False):
            return
        from taggit.elasticsearch.signals import register_signals

        register_signals()
