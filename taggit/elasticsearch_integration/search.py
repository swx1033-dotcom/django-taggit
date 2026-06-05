"""
Search functionality for tags with full-text search, prefix matching, fuzzy matching, and synonym expansion.
"""

import logging

from taggit.elasticsearch_integration.client import get_es_client, is_es_available
from taggit.elasticsearch_integration.conf import get_index_name, get_es_config
from taggit.elasticsearch_integration.registry import get_registered_models

logger = logging.getLogger(__name__)


class TagSearchEngine:
    """
    Elasticsearch-based search engine for tags.
    Supports Chinese/English tokenization, prefix/fuzzy matching, and synonym expansion.
    """

    @classmethod
    def search(
        cls,
        query,
        app_label=None,
        model_name=None,
        limit=20,
        offset=0,
        fuzzy=False,
        prefix=False,
        use_synonyms=True,
    ):
        """
        Search tags with full-text search capabilities.
        
        Args:
            query: Search query string
            app_label: Filter by app label (multi-tenant)
            model_name: Filter by model name (multi-tenant)
            limit: Maximum number of results
            offset: Pagination offset
            fuzzy: Enable fuzzy matching for typos
            prefix: Enable prefix matching
            use_synonyms: Enable synonym expansion
            
        Returns:
            List of matching tag documents with scores
        """
        if not is_es_available():
            logger.warning("Elasticsearch is not available. Returning empty results.")
            return {"hits": [], "total": 0}
        
        client = get_es_client()
        index_name = get_index_name(app_label, model_name)
        
        if not client.indices.exists(index=index_name):
            logger.warning(f"Index {index_name} does not exist.")
            return {"hits": [], "total": 0}
        
        should_clauses = []
        
        should_clauses.append({
            "match": {
                "name": {
                    "query": query,
                    "boost": 3.0,
                    "analyzer": "taggit_analyzer",
                }
            }
        })
        
        should_clauses.append({
            "match_phrase": {
                "name": {
                    "query": query,
                    "boost": 5.0,
                    "analyzer": "taggit_analyzer",
                }
            }
        })
        
        should_clauses.append({
            "match": {
                "synonyms": {
                    "query": query,
                    "boost": 2.0,
                    "analyzer": "taggit_analyzer",
                }
            }
        })
        
        if prefix:
            should_clauses.append({
                "match_phrase_prefix": {
                    "name": {
                        "query": query,
                        "boost": 2.5,
                    }
                }
            })
        
        if fuzzy:
            should_clauses.append({
                "fuzzy": {
                    "name": {
                        "value": query,
                        "fuzziness": "AUTO",
                        "boost": 1.5,
                    }
                }
            })
        
        must_clauses = []
        if app_label:
            must_clauses.append({"term": {"app_label": app_label}})
        if model_name:
            must_clauses.append({"term": {"model_name": model_name}})
        
        bool_query = {
            "bool": {
                "should": should_clauses,
                "minimum_should_match": 1,
            }
        }
        
        if must_clauses:
            bool_query["bool"]["must"] = must_clauses
        
        search_body = {
            "query": bool_query,
            "from": offset,
            "size": limit,
            "sort": [
                {"_score": {"order": "desc"}},
                {"usage_count": {"order": "desc"}},
            ],
            "highlight": {
                "fields": {
                    "name": {
                        "pre_tags": ["<em>"],
                        "post_tags": ["</em>"],
                    }
                }
            }
        }
        
        try:
            response = client.search(index=index_name, body=search_body)
            
            hits = []
            for hit in response["hits"]["hits"]:
                result = hit["_source"]
                result["_score"] = hit["_score"]
                if "highlight" in hit:
                    result["highlight"] = hit["highlight"]
                hits.append(result)
            
            return {
                "hits": hits,
                "total": response["hits"]["total"]["value"],
                "took": response.get("took", 0),
            }
        except Exception as e:
            logger.error(f"Search failed: {e}")
            return {"hits": [], "total": 0}

    @classmethod
    def autocomplete(cls, prefix, app_label=None, model_name=None, limit=10):
        """
        Autocomplete/suggest tags based on prefix.
        
        Args:
            prefix: Prefix string to match
            app_label: Filter by app label
            model_name: Filter by model name
            limit: Maximum number of suggestions
            
        Returns:
            List of suggested tag names
        """
        if not is_es_available():
            return []
        
        client = get_es_client()
        index_name = get_index_name(app_label, model_name)
        
        if not client.indices.exists(index=index_name):
            return []
        
        suggest_body = {
            "tag_suggest": {
                "prefix": prefix,
                "completion": {
                    "field": "name.suggest",
                    "size": limit,
                    "skip_duplicates": True,
                },
            }
        }
        
        try:
            response = client.search(index=index_name, body={"suggest": suggest_body})
            
            suggestions = []
            if "suggest" in response:
                for option in response["suggest"]["tag_suggest"][0].get("options", []):
                    suggestions.append(option["_source"]["name"])
            
            return suggestions
        except Exception as e:
            logger.error(f"Autocomplete failed: {e}")
            return []

    @classmethod
    def search_by_multiple_tags(cls, tag_names, app_label=None, model_name=None, limit=20):
        """
        Search for tags similar to the given tag names.
        
        Args:
            tag_names: List of tag names to find similar tags for
            app_label: Filter by app label
            model_name: Filter by model name
            limit: Maximum number of results
            
        Returns:
            List of similar tag documents
        """
        if not tag_names:
            return {"hits": [], "total": 0}
        
        queries = []
        for tag_name in tag_names:
            result = cls.search(
                tag_name,
                app_label=app_label,
                model_name=model_name,
                limit=limit,
                fuzzy=True,
                prefix=True,
            )
            queries.extend(result.get("hits", []))
        
        seen_ids = set()
        unique_results = []
        for hit in queries:
            if hit["tag_id"] not in seen_ids:
                seen_ids.add(hit["tag_id"])
                unique_results.append(hit)
        
        return {
            "hits": unique_results[:limit],
            "total": len(unique_results),
        }
