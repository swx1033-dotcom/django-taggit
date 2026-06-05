"""
Tag recommendation and similar tag query functionality.
"""

import logging
import re
from collections import Counter

from django.contrib.contenttypes.models import ContentType

from taggit.elasticsearch_integration.client import get_es_client, is_es_available
from taggit.elasticsearch_integration.conf import get_index_name, get_es_config
from taggit.elasticsearch_integration.search import TagSearchEngine

logger = logging.getLogger(__name__)


class TagRecommender:
    """
    Recommends tags based on text input by extracting keywords
    and finding matching tags in Elasticsearch.
    """

    @classmethod
    def recommend_from_text(
        cls,
        text,
        app_label=None,
        model_name=None,
        limit=None,
        min_score=0.5,
    ):
        """
        Given a text, extract keywords and recommend matching tags.
        
        Args:
            text: Input text to extract keywords from
            app_label: Filter by app label
            model_name: Filter by model name
            limit: Maximum number of recommendations
            min_score: Minimum relevance score threshold
            
        Returns:
            List of recommended tag documents with scores
        """
        if not text or not text.strip():
            return []
        
        if limit is None:
            config = get_es_config()
            limit = config.get("recommendation_top_k", 10)
        
        keywords = cls._extract_keywords(text)
        
        if not keywords:
            return []
        
        all_recommendations = []
        seen_ids = set()
        
        for keyword in keywords:
            result = TagSearchEngine.search(
                keyword,
                app_label=app_label,
                model_name=model_name,
                limit=limit,
                fuzzy=True,
                prefix=True,
            )
            
            for hit in result.get("hits", []):
                tag_id = hit["tag_id"]
                if tag_id not in seen_ids:
                    seen_ids.add(tag_id)
                    hit["matched_keyword"] = keyword
                    all_recommendations.append(hit)
        
        all_recommendations.sort(key=lambda x: x.get("_score", 0), reverse=True)
        
        return [
            rec for rec in all_recommendations[:limit]
            if rec.get("_score", 0) >= min_score
        ]

    @classmethod
    def _extract_keywords(cls, text):
        """
        Extract keywords from text.
        Supports both English and Chinese text.
        """
        text = text.strip()
        if not text:
            return []
        
        keywords = []
        
        chinese_chars = re.findall(r"[\u4e00-\u9fff]+", text)
        keywords.extend(chinese_chars)
        
        english_words = re.findall(r"[a-zA-Z]{2,}", text.lower())
        keywords.extend(english_words)
        
        alphanumeric = re.findall(r"[\u4e00-\u9fff\w]{2,}", text)
        for term in alphanumeric:
            if term not in keywords:
                keywords.append(term)
        
        stopwords = cls._get_stopwords()
        keywords = [kw for kw in keywords if kw not in stopwords]
        
        return list(dict.fromkeys(keywords))[:20]

    @staticmethod
    def _get_stopwords():
        """Get common stopwords for keyword extraction."""
        return {
            "the", "a", "an", "and", "or", "but", "in", "on", "at", "to",
            "for", "of", "with", "by", "is", "are", "was", "were", "be",
            "been", "being", "have", "has", "had", "do", "does", "did",
            "will", "would", "could", "should", "may", "might", "must",
            "this", "that", "these", "those", "it", "its", "i", "you",
            "he", "she", "we", "they", "me", "him", "her", "us", "them",
            "my", "your", "his", "our", "their", "what", "which", "who",
            "when", "where", "why", "how", "not", "no", "yes", "so",
            "if", "then", "than", "too", "very", "just", "about",
            "的", "了", "在", "是", "我", "有", "和", "就", "不", "人",
            "都", "一", "一个", "上", "也", "很", "到", "说", "要",
            "去", "你", "会", "着", "没有", "看", "好", "自己", "这",
        }


class SimilarTagFinder:
    """
    Finds semantically similar tags based on co-occurrence patterns.
    """

    @classmethod
    def find_similar_tags(
        cls,
        tag_name,
        app_label=None,
        model_name=None,
        limit=None,
        method="co_occurrence",
    ):
        """
        Find tags similar to the given tag.
        
        Args:
            tag_name: The source tag name to find similar tags for
            app_label: Filter by app label
            model_name: Filter by model name
            limit: Maximum number of similar tags
            method: Method to use ('co_occurrence' or 'semantic')
            
        Returns:
            List of similar tag documents with similarity scores
        """
        if limit is None:
            config = get_es_config()
            limit = config.get("similar_tags_top_k", 20)
        
        if method == "co_occurrence":
            return cls._find_by_co_occurrence(tag_name, app_label, model_name, limit)
        elif method == "semantic":
            return cls._find_by_semantic(tag_name, app_label, model_name, limit)
        else:
            return cls._find_by_co_occurrence(tag_name, app_label, model_name, limit)

    @classmethod
    def _find_by_co_occurrence(cls, tag_name, app_label, model_name, limit):
        """
        Find similar tags based on co-occurrence matrix.
        Tags that frequently appear together on the same objects are considered similar.
        """
        try:
            from taggit.models import Tag, TaggedItem
            
            try:
                source_tag = Tag.objects.get(name__iexact=tag_name)
            except Tag.DoesNotExist:
                return []
            
            tagged_items = TaggedItem.objects.filter(tag=source_tag)
            
            if app_label and model_name:
                try:
                    ct = ContentType.objects.get(app_label=app_label, model=model_name)
                    tagged_items = tagged_items.filter(content_type=ct)
                except ContentType.DoesNotExist:
                    pass
            
            object_ids = set(tagged_items.values_list("object_id", flat=True))
            
            if not object_ids:
                return []
            
            from django.db.models import Count
            
            co_occurring_tags = (
                TaggedItem.objects
                .filter(object_id__in=object_ids)
                .exclude(tag=source_tag)
                .values("tag__name")
                .annotate(count=Count("tag"))
                .order_by("-count")[:limit * 2]
            )
            
            similar_tags = []
            for item in co_occurring_tags:
                tag_name_val = item["tag__name"]
                count = item["count"]
                
                result = TagSearchEngine.search(
                    tag_name_val,
                    app_label=app_label,
                    model_name=model_name,
                    limit=1,
                )
                
                if result.get("hits"):
                    hit = result["hits"][0]
                    hit["co_occurrence_count"] = count
                    hit["similarity_score"] = count / len(object_ids)
                    similar_tags.append(hit)
            
            similar_tags.sort(key=lambda x: x.get("similarity_score", 0), reverse=True)
            
            return similar_tags[:limit]
            
        except Exception as e:
            logger.error(f"Co-occurrence search failed: {e}")
            return []

    @classmethod
    def _find_by_semantic(cls, tag_name, app_label, model_name, limit):
        """
        Find similar tags based on semantic similarity using Elasticsearch.
        Uses fuzzy matching and synonym expansion.
        """
        result = TagSearchEngine.search(
            tag_name,
            app_label=app_label,
            model_name=model_name,
            limit=limit,
            fuzzy=True,
            prefix=True,
            use_synonyms=True,
        )
        
        hits = result.get("hits", [])
        
        try:
            from taggit.models import Tag
            source_tag = Tag.objects.get(name__iexact=tag_name)
            hits = [h for h in hits if h["tag_id"] != str(source_tag.pk)]
        except Tag.DoesNotExist:
            pass
        
        return hits[:limit]

    @classmethod
    def get_tag_co_occurrence_matrix(cls, app_label=None, model_name=None, top_n=50):
        """
        Build a co-occurrence matrix for the top N most used tags.
        
        Returns:
            Dict mapping tag pairs to co-occurrence counts.
        """
        try:
            from taggit.models import Tag, TaggedItem
            from django.db.models import Count
            
            top_tags = Tag.objects.annotate(
                usage_count=Count("taggit_taggeditem_items")
            ).order_by("-usage_count")[:top_n]
            
            matrix = {}
            
            for tag in top_tags:
                tagged_items = TaggedItem.objects.filter(tag=tag)
                
                if app_label and model_name:
                    try:
                        ct = ContentType.objects.get(app_label=app_label, model=model_name)
                        tagged_items = tagged_items.filter(content_type=ct)
                    except ContentType.DoesNotExist:
                        pass
                
                object_ids = list(tagged_items.values_list("object_id", flat=True))
                
                if not object_ids:
                    continue
                
                co_tags = (
                    TaggedItem.objects
                    .filter(object_id__in=object_ids)
                    .exclude(tag=tag)
                    .values("tag__name")
                    .annotate(count=Count("tag"))
                )
                
                for item in co_tags:
                    pair = tuple(sorted([tag.name, item["tag__name"]]))
                    matrix[pair] = matrix.get(pair, 0) + item["count"]
            
            return matrix
            
        except Exception as e:
            logger.error(f"Failed to build co-occurrence matrix: {e}")
            return {}
