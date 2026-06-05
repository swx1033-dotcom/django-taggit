import logging
from django.conf import settings
from elasticsearch import Elasticsearch
from elasticsearch.helpers import bulk
from django.contrib.contenttypes.models import ContentType

logger = logging.getLogger(__name__)

class ElasticsearchBackend:
    def __init__(self):
        # Configure ES connection from Django settings, fallback to localhost
        es_url = getattr(settings, "ELASTICSEARCH_URL", "http://localhost:9200")
        self.es = Elasticsearch(es_url)
        self.tags_index = getattr(settings, "ELASTICSEARCH_TAGS_INDEX", "taggit_tags")
        self.items_index = getattr(settings, "ELASTICSEARCH_ITEMS_INDEX", "taggit_items")

    def setup_indices(self):
        """Create indices with proper settings and mappings for text analysis."""
        # Settings with custom analyzers: Chinese/English, fuzzy, prefix, synonyms
        settings_config = {
            "analysis": {
                "filter": {
                    "synonym_filter": {
                        "type": "synonym",
                        "synonyms": getattr(settings, "ELASTICSEARCH_SYNONYMS", [])
                    },
                    "edge_ngram_filter": {
                        "type": "edge_ngram",
                        "min_gram": 1,
                        "max_gram": 20
                    }
                },
                "analyzer": {
                    "tag_analyzer": {
                        "type": "custom",
                        "tokenizer": "ik_max_word", # Using IK for Chinese, fallback to standard if not installed
                        "filter": ["lowercase", "synonym_filter"]
                    },
                    "tag_prefix_analyzer": {
                        "type": "custom",
                        "tokenizer": "standard",
                        "filter": ["lowercase", "edge_ngram_filter"]
                    }
                }
            }
        }

        # Tag index mapping
        tags_mapping = {
            "properties": {
                "id": {"type": "integer"},
                "name": {
                    "type": "text",
                    "analyzer": "tag_analyzer",
                    "fields": {
                        "prefix": {
                            "type": "text",
                            "analyzer": "tag_prefix_analyzer",
                            "search_analyzer": "standard"
                        },
                        "keyword": {
                            "type": "keyword"
                        }
                    }
                },
                "slug": {"type": "keyword"}
            }
        }

        # Items index mapping (for co-occurrence and multi-tenant)
        items_mapping = {
            "properties": {
                "app_label": {"type": "keyword"},
                "model_name": {"type": "keyword"},
                "object_id": {"type": "keyword"},
                "tags": {"type": "keyword"}  # Array of tag names
            }
        }

        if not self.es.indices.exists(index=self.tags_index):
            try:
                self.es.indices.create(index=self.tags_index, settings=settings_config, mappings=tags_mapping)
            except Exception as e:
                logger.warning(f"Could not create tags index with ik_max_word. Retrying with standard. Error: {e}")
                settings_config["analysis"]["analyzer"]["tag_analyzer"]["tokenizer"] = "standard"
                self.es.indices.create(index=self.tags_index, settings=settings_config, mappings=tags_mapping)
                
        if not self.es.indices.exists(index=self.items_index):
            self.es.indices.create(index=self.items_index, mappings=items_mapping)

    def index_tag(self, tag):
        doc = {
            "id": tag.id,
            "name": tag.name,
            "slug": tag.slug,
        }
        self.es.index(index=self.tags_index, id=tag.id, document=doc)

    def delete_tag(self, tag):
        try:
            self.es.delete(index=self.tags_index, id=tag.id)
        except Exception:
            pass

    def update_tagged_item(self, content_type_id, object_id):
        """Update the document representing a tagged item for co-occurrence."""
        from taggit.models import TaggedItem
        
        # Get all tags for this object
        tags = TaggedItem.objects.filter(
            content_type_id=content_type_id, 
            object_id=object_id
        ).values_list('tag__name', flat=True)
        
        ct = ContentType.objects.get_for_id(content_type_id)
        doc_id = f"{ct.app_label}_{ct.model}_{object_id}"
        
        if not tags:
            # No tags left, delete the document
            try:
                self.es.delete(index=self.items_index, id=doc_id)
            except Exception:
                pass
            return

        doc = {
            "app_label": ct.app_label,
            "model_name": ct.model,
            "object_id": str(object_id),
            "tags": list(tags)
        }
        self.es.index(index=self.items_index, id=doc_id, document=doc)

    def search_tags(self, query, app_label=None, model_name=None, fuzzy=False):
        """
        Search tags with prefix and fuzzy matching.
        Optionally filter by multi-tenant app_label/model_name by checking items index first.
        """
        es_query = {
            "bool": {
                "should": [
                    {"match": {"name": {"query": query, "boost": 2}}},
                    {"match": {"name.prefix": {"query": query}}}
                ]
            }
        }
        
        if fuzzy:
            es_query["bool"]["should"].append({
                "match": {
                    "name": {
                        "query": query,
                        "fuzziness": "AUTO"
                    }
                }
            })

        # Multi-tenant filter: if app_label is provided, we first find tag names used in that app
        if app_label:
            aggs_query = {
                "size": 0,
                "query": {
                    "term": {"app_label": app_label}
                },
                "aggs": {
                    "app_tags": {"terms": {"field": "tags", "size": 1000}}
                }
            }
            if model_name:
                aggs_query["query"] = {
                    "bool": {
                        "must": [
                            {"term": {"app_label": app_label}},
                            {"term": {"model_name": model_name}}
                        ]
                    }
                }
            
            res = self.es.search(index=self.items_index, body=aggs_query)
            valid_tags = [bucket["key"] for bucket in res["aggregations"]["app_tags"]["buckets"]]
            es_query["bool"]["filter"] = {"terms": {"name.keyword": valid_tags}}

        result = self.es.search(index=self.tags_index, query=es_query)
        return [hit["_source"] for hit in result["hits"]["hits"]]

    def recommend_tags_for_text(self, text, max_tags=5):
        """Extract keywords from text and recommend existing tags."""
        # Use ES _analyze API to extract tokens
        analyze_res = self.es.indices.analyze(
            index=self.tags_index,
            body={
                "analyzer": "tag_analyzer",
                "text": text
            }
        )
        tokens = [t["token"] for t in analyze_res["tokens"]]
        
        if not tokens:
            return []

        # Query existing tags matching these tokens
        query = {
            "terms": {
                "name.keyword": tokens
            }
        }
        result = self.es.search(index=self.tags_index, query=query, size=max_tags)
        return [hit["_source"] for hit in result["hits"]["hits"]]

    def get_similar_tags(self, tag_name, app_label=None, model_name=None, max_tags=5):
        """
        Find similar tags using tag co-occurrence matrix.
        We query the items_index for documents containing the target tag,
        and aggregate the other tags in those documents.
        """
        query_bool = {
            "must": [{"term": {"tags": tag_name}}]
        }
        
        if app_label:
            query_bool["must"].append({"term": {"app_label": app_label}})
        if model_name:
            query_bool["must"].append({"term": {"model_name": model_name}})
            
        query = {
            "size": 0,
            "query": {"bool": query_bool},
            "aggs": {
                "co_occurring_tags": {
                    "terms": {
                        "field": "tags",
                        "size": max_tags + 1,  # +1 because the target tag itself will be included
                        "exclude": tag_name
                    }
                }
            }
        }
        res = self.es.search(index=self.items_index, body=query)
        buckets = res.get("aggregations", {}).get("co_occurring_tags", {}).get("buckets", [])
        return [{"name": b["key"], "score": b["doc_count"]} for b in buckets]
