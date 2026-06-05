from contextlib import contextmanager
from datetime import timedelta
from unittest import skipIf

from django.contrib.auth import get_user_model
from django.http import HttpResponse
from django.test import RequestFactory, TestCase, override_settings
from django.utils import timezone

from taggit import models as taggit_models
from taggit.handlers import TaggitHistoryMiddleware
from taggit.models import TagHistory
from tests.models import TestModel


@contextmanager
def disable_unidecode():
    """
    Disable unidecode temporarily
    """
    old_installed_value = taggit_models.unidecode_installed
    taggit_models.unidecode_installed = False
    try:
        yield
    finally:
        taggit_models.unidecode_installed = old_installed_value


class TestTaggableManager(TestCase):
    def test_duplicates(self):
        sample_obj = TestModel.objects.create()
        sample_obj.tags.set(["green", "green"])
        desired_result = ["green"]
        self.assertEqual(desired_result, [tag.name for tag in sample_obj.tags.all()])


class TestTagHistory(TestCase):
    def test_history_records_operations_and_diff(self):
        sample_obj = TestModel.objects.create()

        sample_obj.tags.add("green", "red")
        add_history = sample_obj.tags.history().first()
        self.assertEqual(add_history.operation_type, TagHistory.ACTION_ADDED)
        self.assertEqual(
            {tag["name"] for tag in add_history.affected_tags}, {"green", "red"}
        )

        sample_obj.tags.remove("green")
        remove_history = sample_obj.tags.history().first()
        self.assertEqual(remove_history.operation_type, TagHistory.ACTION_REMOVED)
        self.assertEqual(
            [tag["name"] for tag in remove_history.affected_tags], ["green"]
        )

        sample_obj.tags.set(["blue"])
        set_history = sample_obj.tags.history().first()
        self.assertEqual(set_history.operation_type, TagHistory.ACTION_SET)
        self.assertEqual(
            {tag["name"] for tag in set_history.affected_tags}, {"blue", "red"}
        )

        diff = sample_obj.tags.diff(add_history.pk, set_history.pk)
        self.assertEqual([tag["name"] for tag in diff["added"]], ["blue"])
        self.assertEqual(
            {tag["name"] for tag in diff["removed"]}, {"green", "red"}
        )

        sample_obj.tags.clear()
        clear_history = sample_obj.tags.history().first()
        self.assertEqual(clear_history.operation_type, TagHistory.ACTION_CLEARED)
        self.assertEqual([tag["name"] for tag in clear_history.affected_tags], ["blue"])
        self.assertEqual(sample_obj.tags.history().count(), 4)

    def test_history_supports_pagination_and_time_range(self):
        sample_obj = TestModel.objects.create()
        now = timezone.now()

        sample_obj.tags.add("green")
        history1 = sample_obj.tags.history().first()
        TagHistory.objects.filter(pk=history1.pk).update(
            timestamp=now - timedelta(days=3)
        )

        sample_obj.tags.add("red")
        history2 = sample_obj.tags.history().first()
        TagHistory.objects.filter(pk=history2.pk).update(
            timestamp=now - timedelta(days=1)
        )

        sample_obj.tags.add("blue")
        history3 = sample_obj.tags.history().first()
        TagHistory.objects.filter(pk=history3.pk).update(timestamp=now)

        page = sample_obj.tags.history(page=1, per_page=2)
        self.assertEqual(page.paginator.count, 3)
        self.assertEqual(len(page.object_list), 2)

        filtered = sample_obj.tags.history(
            start=now - timedelta(days=2),
            end=now - timedelta(hours=12),
        )
        self.assertEqual(list(filtered.values_list("pk", flat=True)), [history2.pk])

    def test_undo_restores_previous_snapshot_and_records_history(self):
        sample_obj = TestModel.objects.create()

        sample_obj.tags.add("red")
        sample_obj.tags.set(["blue", "green"])
        sample_obj.tags.remove("green")

        sample_obj.tags.undo(step=2)

        self.assertEqual([tag.name for tag in sample_obj.tags.all()], ["red"])
        undo_history = sample_obj.tags.history().first()
        self.assertEqual(undo_history.operation_type, TagHistory.ACTION_UNDO)
        self.assertEqual([tag["name"] for tag in undo_history.tags_after], ["red"])

    def test_history_records_actor_from_request(self):
        sample_obj = TestModel.objects.create()
        user = get_user_model().objects.create_user(
            username="tag-history-user",
            password="secret",
        )
        request = RequestFactory().get("/")
        request.user = user

        def get_response(request):
            sample_obj.tags.add("green")
            return HttpResponse()

        response = TaggitHistoryMiddleware(get_response)(request)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(sample_obj.tags.history().first().actor, user)


class TestSlugification(TestCase):
    def test_unicode_slugs(self):
        """
        Confirm the preservation of unicode in slugification by default
        """
        sample_obj = TestModel.objects.create()
        sample_obj.tags.add("あい うえお")
        self.assertEqual([tag.slug for tag in sample_obj.tags.all()], ["あい-うえお"])

    def test_old_slugs_wo_unidecode(self):
        """
        Test that the setting that gives us the old slugification behavior
        is in place
        """
        with (
            disable_unidecode(),
            override_settings(TAGGIT_STRIP_UNICODE_WHEN_SLUGIFYING=True),
        ):
            sample_obj = TestModel.objects.create()
            sample_obj.tags.add("aあい うえおb")
            self.assertEqual([tag.slug for tag in sample_obj.tags.all()], ["a-b"])

    @skipIf(
        not taggit_models.unidecode_installed,
        "This test requires unidecode to be installed",
    )
    def test_old_slugs_with_unidecode(self):
        """
        Test that the setting that gives us the old slugification behavior
        is in place
        """
        with override_settings(TAGGIT_STRIP_UNICODE_WHEN_SLUGIFYING=True):
            sample_obj = TestModel.objects.create()
            sample_obj.tags.add("あい うえお")
            self.assertEqual([tag.slug for tag in sample_obj.tags.all()], ["ai-ueo"])


class TestPrefetchCache(TestCase):
    def setUp(self) -> None:
        sample_obj = TestModel.objects.create()
        sample_obj.tags.set(["1", "2", "3"])

    def test_cache_clears_on_add(self):
        """
        Test that the prefetch cache gets cleared on tag addition
        """
        sample_obj = TestModel.objects.prefetch_related("tags").get()
        self.assertTrue(sample_obj.tags.is_cached(sample_obj))

        sample_obj.tags.add("4")
        self.assertFalse(sample_obj.tags.is_cached(sample_obj))

    def test_cache_clears_on_remove(self):
        """
        Test that the prefetch cache gets cleared on tag removal
        """
        sample_obj = TestModel.objects.prefetch_related("tags").get()
        self.assertTrue(sample_obj.tags.is_cached(sample_obj))

        sample_obj.tags.remove("3")
        self.assertFalse(sample_obj.tags.is_cached(sample_obj))

    def test_cache_clears_on_clear(self):
        """
        Test that the prefetch cache gets cleared when tags are cleared
        """
        sample_obj = TestModel.objects.prefetch_related("tags").get()
        self.assertTrue(sample_obj.tags.is_cached(sample_obj))

        sample_obj.tags.clear()
        self.assertFalse(sample_obj.tags.is_cached(sample_obj))
