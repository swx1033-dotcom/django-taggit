from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
        ("contenttypes", "0002_remove_content_type_name"),
        ("taggit", "0007_alter_taggeditem_options"),
    ]

    operations = [
        migrations.CreateModel(
            name="TagHistory",
            fields=[
                (
                    "id",
                    models.AutoField(
                        auto_created=True,
                        primary_key=True,
                        serialize=False,
                        verbose_name="ID",
                    ),
                ),
                ("timestamp", models.DateTimeField(auto_now_add=True, db_index=True)),
                (
                    "operation_type",
                    models.CharField(
                        choices=[
                            ("added", "added"),
                            ("removed", "removed"),
                            ("cleared", "cleared"),
                            ("set", "set"),
                            ("undo", "undo"),
                        ],
                        max_length=20,
                    ),
                ),
                (
                    "object_id",
                    models.TextField(db_index=True, verbose_name="object ID"),
                ),
                ("affected_tags", models.JSONField(default=list)),
                ("tags_before", models.JSONField(default=list)),
                ("tags_after", models.JSONField(default=list)),
                (
                    "actor",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=models.SET_NULL,
                        related_name="taggit_tag_histories",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                (
                    "content_type",
                    models.ForeignKey(
                        on_delete=models.CASCADE,
                        related_name="taggit_tag_histories",
                        to="contenttypes.contenttype",
                    ),
                ),
            ],
            options={
                "verbose_name": "tag history",
                "verbose_name_plural": "tag histories",
                "ordering": ["-timestamp", "-pk"],
            },
        ),
        migrations.AddIndex(
            model_name="taghistory",
            index=models.Index(
                fields=["content_type", "object_id", "timestamp"],
                name="taggit_tagg_content_2fedf2_idx",
            ),
        ),
    ]
