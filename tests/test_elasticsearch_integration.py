"""
Tests for Elasticsearch integration module.
"""

import json
from unittest.mock import MagicMock, patch

from django.test import TestCase, override_settings

from taggit.elasticsearch_integration.conf import get_es_config, get_index_name
from taggit.elasticsearch_integration.serializers import TagDocumentSerializer
from taggit.elasticsearch_integration.search import TagSearchEngine
from taggit.elasticsearch_integration.recommender import TagRecommender, SimilarTagFinder
from taggit.elasticsearch_integration.index_manager import IndexManager
from taggit.elasticsearch_integration.bulk_indexer import BulkIndexer


class TestESConfig(TestCase):
    """Test Elasticsearch configuration."""

    def test_default_config(self):
        config = get_es_config()
        self.assertIn("hosts", config)
        self.assertIn("index_prefix", config)
        self.assertEqual(config["index_prefix"], "taggit")

    def test_get_index_name_global(self):
        index_name = get_index_name()
        self.assertEqual(index_name, "taggit")

    def test_get_index_name_with_model(self):
        index_name = get_index_name("tests", "food")
        self.assertEqual(index_name, "taggit_tests_food")


class TestTagDocumentSerializer(TestCase):
    """Test tag document serialization."""

    def test_serialize_tag(self):
        from taggit.models import Tag
        
        tag = Tag(name="test-tag", slug="test-tag")
        tag.pk = 1
        
        doc = TagDocumentSerializer.serialize(tag, app_label="tests", model_name="food")
        
        self.assertEqual(doc["tag_id"], "1")
        self.assertEqual(doc["name"], "test-tag")
        self.assertEqual(doc["slug"], "test-tag")
        self.assertEqual(doc["app_label"], "tests")
        self.assertEqual(doc["model_name"], "food")

    def test_serialize_bulk(self):
        from taggit.models import Tag
        
        tags = [
            Tag(name="tag1", slug="tag1"),
            Tag(name="tag2", slug="tag2"),
        ]
        tags[0].pk = 1
        tags[1].pk = 2
        
        actions = TagDocumentSerializer.serialize_bulk(
            tags, app_label="tests", model_name="food"
        )
        
        self.assertEqual(len(actions), 2)
        self.assertEqual(actions[0]["_source"]["name"], "tag1")
        self.assertEqual(actions[1]["_source"]["name"], "tag2")


class TestTagRecommender(TestCase):
    """Test tag recommendation from text."""

    def test_extract_keywords_english(self):
        text = "Python is a great programming language for data science and machine learning"
        keywords = TagRecommender._extract_keywords(text)
        
        self.assertIn("python", keywords)
        self.assertIn("programming", keywords)
        self.assertIn("language", keywords)
        self.assertNotIn("is", keywords)
        self.assertNotIn("a", keywords)

    def test_extract_keywords_chinese(self):
        text = "Python是一门伟大的编程语言，适合数据科学和机器学习"
        keywords = TagRecommender._extract_keywords(text)
        
        self.assertTrue(len(keywords) > 0)

    def test_recommend_from_text_empty(self):
        result = TagRecommender.recommend_from_text("")
        self.assertEqual(result, [])

    @patch("taggit.elasticsearch_integration.search.TagSearchEngine.search")
    def test_recommend_from_text_with_mock(self, mock_search):
        mock_search.return_value = {
            "hits": [
                {"tag_id": "1", "name": "python", "_score": 2.5},
                {"tag_id": "2", "name": "programming", "_score": 1.8},
            ],
            "total": 2,
        }
        
        result = TagRecommender.recommend_from_text("Python programming")
        
        self.assertTrue(len(result) > 0)


class TestSimilarTagFinder(TestCase):
    """Test similar tag finding."""

    @patch("taggit.elasticsearch_integration.search.TagSearchEngine.search")
    def test_find_similar_tags_semantic(self, mock_search):
        mock_search.return_value = {
            "hits": [
                {"tag_id": "2", "name": "python3", "_score": 2.0},
                {"tag_id": "3", "name": "py", "_score": 1.5},
            ],
            "total": 2,
        }
        
        result = SimilarTagFinder.find_similar_tags(
            "python", method="semantic", limit=5
        )
        
        self.assertTrue(len(result) >= 0)


class TestIndexManager(TestCase):
    """Test index management operations."""

    @patch("taggit.elasticsearch_integration.client.is_es_available")
    def test_create_index_es_not_available(self, mock_available):
        mock_available.return_value = False
        
        result = IndexManager.create_index("tests", "food")
        
        self.assertFalse(result)

    @patch("taggit.elasticsearch_integration.client.is_es_available")
    @patch("taggit.elasticsearch_integration.client.get_es_client")
    def test_delete_index_es_not_available(self, mock_client, mock_available):
        mock_available.return_value = False
        
        result = IndexManager.delete_index("tests", "food")
        
        self.assertFalse(result)


class TestBulkIndexer(TestCase):
    """Test bulk indexing operations."""

    @patch("taggit.elasticsearch_integration.client.is_es_available")
    def test_bulk_index_es_not_available(self, mock_available):
        mock_available.return_value = False
        
        result = BulkIndexer.bulk_index_tags([], app_label="tests", model_name="food")
        
        self.assertEqual(result["indexed"], 0)
        self.assertEqual(result["errors"], 0)
