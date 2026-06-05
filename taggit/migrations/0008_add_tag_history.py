import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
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
                (
                    "object_id",
                    models.CharField(
                        db_index=True, max_length=255, verbose_name="object ID"
                    ),
                ),
                (
                    "tag_relname",
                    models.CharField(
                        help_text="The related_name of the tag through model",
                        max_length=255,
                        verbose_name="tag relation name",
                    ),
                ),
                (
                    "timestamp",
                    models.DateTimeField(auto_now_add=True, db_index=True),
                ),
                (
                    "operation_type",
                    models.CharField(
                        choices=[
                            ("added", "Added"),
                            ("removed", "Removed"),
                            ("cleared", "Cleared"),
                            ("set", "Set"),
                            ("undo", "Undo"),
                        ],
                        max_length=20,
                        verbose_name="operation type",
                    ),
                ),
                ("tags", models.JSONField(default=list, verbose_name="tags")),
                (
                    "previous_tags",
                    models.JSONField(
                        default=list,
                        help_text="Tags before the operation (for undo support)",
                        verbose_name="previous tags",
                    ),
                ),
                (
                    "operator",
                    models.CharField(
                        blank=True,
                        default="",
                        max_length=255,
                        verbose_name="operator",
                    ),
                ),
                (
                    "content_type",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="taggit_tag_history",
                        to="contenttypes.contenttype",
                        verbose_name="content type",
                    ),
                ),
            ],
            options={
                "verbose_name": "tag history",
                "verbose_name_plural": "tag histories",
                "ordering": ["-timestamp"],
            },
        ),
        migrations.AddIndex(
            model_name="taghistory",
            index=models.Index(
                fields=["content_type", "object_id", "tag_relname", "-timestamp"],
                name="taggit_taghistory_lookup_idx",
            ),
        ),
    ]