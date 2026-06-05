from unittest.mock import Mock, patch

from django.test import SimpleTestCase, TestCase, override_settings

from taggit.elasticsearch import TagSearchBackend
from taggit.models import Tag
from tests.models import Food, TenantModel, TenantTag, TenantTaggedItem


class TagSearchBackendKeywordTests(SimpleTestCase):
    def test_extract_keywords_handles_mixed_language(self):
        backend = TagSearchBackend()

        keywords = backend.extract_keywords("AI 驱动的人工智能推荐系统 for books", limit=8)

        self.assertIn("ai", keywords)
        self.assertTrue(any(keyword in keywords for keyword in ["人工", "智能", "推荐"]))


class TagSearchBackendDatabaseTests(TestCase):
    @override_settings(TAGGIT_ES_ENABLED=False)
    def test_similar_tags_returns_cooccurrence_rank(self):
        apple = Food.objects.create(name="apple")
        pear = Food.objects.create(name="pear")
        berry = Food.objects.create(name="berry")

        apple.tags.add("red", "sweet")
        pear.tags.add("red", "sweet")
        berry.tags.add("red", "fresh")

        red = Tag.objects.get(name="red")

        similar = red.similar_tags(limit=2)

        self.assertEqual([tag.name for tag in similar], ["sweet", "fresh"])
        self.assertEqual(similar[0].similarity_score, 2)
        self.assertEqual(similar[1].similarity_score, 1)

    @override_settings(TAGGIT_ES_ENABLED=False, TAGGIT_ES_TENANT_FIELD="tenant_id")
    def test_build_document_includes_multitenant_metadata(self):
        tenant_tag = TenantTag.objects.create(
            name="人工智能", slug="人工智能", tenant_id=7
        )
        tenant_object = TenantModel.objects.create(name="paper")
        TenantTaggedItem.objects.create(content_object=tenant_object, tag=tenant_tag)

        backend = TagSearchBackend()
        document = backend.build_document(tenant_tag)

        self.assertEqual(document["tenant_key"], "7")
        self.assertEqual(document["usage_count"], 1)
        self.assertEqual(document["tag_model_label"], "tests.tenanttag")
        self.assertIn("tests.tenantmodel", document["content_type_keys"])
        self.assertIn("tests.tenanttaggeditem", document["through_models"])

    @override_settings(TAGGIT_ES_ENABLED=True, TAGGIT_ES_URL="http://example.com")
    def test_search_tags_hydrates_hits_in_elasticsearch_order(self):
        apple = Tag.objects.create(name="apple", slug="apple")
        banana = Tag.objects.create(name="banana", slug="banana")
        backend = TagSearchBackend()
        fake_client = Mock()
        fake_client.indices.exists.return_value = True
        fake_client.search.return_value = {
            "hits": {
                "hits": [
                    {
                        "_id": f"taggit.tag:{banana.pk}",
                        "_score": 9.0,
                        "_source": {"tag_pk": str(banana.pk)},
                    },
                    {
                        "_id": f"taggit.tag:{apple.pk}",
                        "_score": 7.0,
                        "_source": {"tag_pk": str(apple.pk)},
                    },
                ]
            }
        }

        with patch.object(backend, "ensure_index", return_value="taggit-tags"), patch.object(
            backend, "get_client", return_value=fake_client
        ):
            results = backend.search_tags("ban", tag_model=Tag, limit=2)

        self.assertEqual([tag.name for tag in results], ["banana", "apple"])
        self.assertEqual(results[0].search_score, 9.0)
        self.assertEqual(results[1].search_score, 7.0)

        _, kwargs = fake_client.search.call_args
        should_clauses = kwargs["body"]["query"]["bool"]["should"]
        self.assertTrue(any("name.synonym" in clause.get("match", {}) for clause in should_clauses))
        self.assertTrue(any("name.prefix" in clause.get("match", {}) for clause in should_clauses))
        self.assertTrue(
            any(
                clause.get("match", {}).get("name", {}).get("fuzziness") == "AUTO"
                for clause in should_clauses
                if "match" in clause
            )
        )

    @override_settings(TAGGIT_ES_ENABLED=False)
    def test_recommend_from_text_falls_back_without_elasticsearch(self):
        Tag.objects.create(name="artificial intelligence", slug="artificial-intelligence")
        Tag.objects.create(name="machine learning", slug="machine-learning")

        recommendations = Tag.recommend_from_text(
            "This article explains artificial intelligence and AI systems",
            limit=2,
        )

        self.assertEqual(recommendations[0].name, "artificial intelligence")
        self.assertIn("artificial", recommendations[0].matched_terms)
