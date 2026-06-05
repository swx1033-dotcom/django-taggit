from datetime import timedelta
from io import StringIO

from django.core.management import call_command
from django.test import TestCase
from django.utils import timezone

from taggit.models import Tag, TagHistory
from tests.models import Food, HousePet


class RemoveOrphanedTagsTests(TestCase):
    def setUp(self):
        self.orphan_tag1 = Tag.objects.create(name="Orphan1")
        self.orphan_tag2 = Tag.objects.create(name="Orphan2")
        self.used_tag = Tag.objects.create(name="Used")

        self.food_item = Food.objects.create(name="Apple")
        self.pet_item = HousePet.objects.create(name="Fido")

        self.food_item.tags.add(self.used_tag)
        self.pet_item.tags.add(self.used_tag)

    def test_remove_orphaned_tags(self):
        self.assertEqual(Tag.objects.count(), 3)
        self.assertEqual(Tag.objects.filter(taggit_taggeditem_items=None).count(), 2)

        call_command("remove_orphaned_tags")

        self.assertEqual(Tag.objects.count(), 1)
        self.assertEqual(Tag.objects.filter(taggit_taggeditem_items=None).count(), 0)
        self.assertTrue(Tag.objects.filter(name="Used").exists())
        self.assertFalse(Tag.objects.filter(name="Orphan1").exists())
        self.assertFalse(Tag.objects.filter(name="Orphan2").exists())

    def test_no_orphaned_tags(self):
        self.assertEqual(Tag.objects.count(), 3)
        self.assertEqual(Tag.objects.filter(taggit_taggeditem_items=None).count(), 2)

        self.food_item.tags.add(self.orphan_tag1)
        self.food_item.tags.add(self.orphan_tag2)

        call_command("remove_orphaned_tags")

        self.assertEqual(Tag.objects.count(), 3)
        self.assertEqual(Tag.objects.filter(taggit_taggeditem_items=None).count(), 0)
        self.assertTrue(Tag.objects.filter(name="Used").exists())
        self.assertTrue(Tag.objects.filter(name="Orphan1").exists())
        self.assertTrue(Tag.objects.filter(name="Orphan2").exists())


class CleanupTagHistoryCommandTests(TestCase):
    def test_cleanup_tag_history(self):
        food = Food.objects.create(name="Pear")
        food.tags.add("fresh")
        old_history = food.tags.history().first()
        TagHistory.objects.filter(pk=old_history.pk).update(
            timestamp=timezone.now() - timedelta(days=120)
        )

        food.tags.add("sweet")
        new_history = food.tags.history().first()

        out = StringIO()
        call_command("cleanup_tag_history", "--keep-days", "90", stdout=out)

        self.assertFalse(TagHistory.objects.filter(pk=old_history.pk).exists())
        self.assertTrue(TagHistory.objects.filter(pk=new_history.pk).exists())
        self.assertIn("Successfully removed 1 tag history records older than 90 days", out.getvalue())
