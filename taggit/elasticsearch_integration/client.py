"""
Elasticsearch client wrapper with connection management.
"""

import logging
from functools import lru_cache

from elasticsearch import Elasticsearch
from elasticsearch.exceptions import ConnectionError, NotFoundError

from taggit.elasticsearch_integration.conf import get_es_config

logger = logging.getLogger(__name__)


@lru_cache(maxsize=1)
def get_es_client():
    """
    Get or create Elasticsearch client instance.
    Uses lru_cache to maintain a singleton connection pool.
    """
    config = get_es_config()
    hosts = config.get("hosts", ["http://localhost:9200"])
    
    client = Elasticsearch(
        hosts=hosts,
        timeout=config.get("timeout", 30),
        max_retries=config.get("max_retries", 3),
        retry_on_timeout=config.get("retry_on_timeout", True),
    )
    
    try:
        if not client.ping():
            logger.warning("Elasticsearch connection failed. Search features will be disabled.")
    except ConnectionError as e:
        logger.warning(f"Elasticsearch connection error: {e}. Search features will be disabled.")
    
    return client


def is_es_available():
    """Check if Elasticsearch is available and responsive."""
    try:
        client = get_es_client()
        return client.ping()
    except Exception:
        return False


def get_index_mapping():
    """
    Get the standard index mapping for taggit tags.
    Supports Chinese/English tokenization, prefix matching, fuzzy search, and synonyms.
    """
    config = get_es_config()
    synonyms = config.get("synonyms", [])
    
    synonym_filter = {
        "type": "synonym",
        "synonyms": synonyms,
    } if synonyms else None
    
    mapping = {
        "mappings": {
            "properties": {
                "tag_id": {"type": "keyword"},
                "name": {
                    "type": "text",
                    "analyzer": "taggit_analyzer",
                    "fields": {
                        "keyword": {"type": "keyword"},
                        "suggest": {
                            "type": "completion",
                            "analyzer": "taggit_analyzer",
                        },
                        "pinyin": {
                            "type": "text",
                            "analyzer": "standard",
                        },
                    },
                },
                "slug": {"type": "keyword"},
                "app_label": {"type": "keyword"},
                "model_name": {"type": "keyword"},
                "content_type_id": {"type": "keyword"},
                "usage_count": {"type": "integer"},
                "created_at": {"type": "date"},
                "updated_at": {"type": "date"},
                "synonyms": {
                    "type": "text",
                    "analyzer": "taggit_analyzer",
                },
                "metadata": {
                    "type": "object",
                    "enabled": False,
                },
            }
        },
        "settings": {
            "number_of_shards": 1,
            "number_of_replicas": 0,
            "analysis": {
                "analyzer": {
                    "taggit_analyzer": {
                        "type": "custom",
                        "tokenizer": "ik_max_word",
                        "filter": ["lowercase", "stop"] + (["synonym_filter"] if synonyms else []),
                    },
                    "taggit_search_analyzer": {
                        "type": "custom",
                        "tokenizer": "ik_smart",
                        "filter": ["lowercase", "stop"] + (["synonym_filter"] if synonyms else []),
                    },
                },
                "tokenizer": {
                    "ik_max_word": {
                        "type": "ik_max_word",
                    },
                    "ik_smart": {
                        "type": "ik_smart",
                    },
                },
            },
        },
    }
    
    if synonym_filter:
        mapping["settings"]["analysis"]["filter"] = {
            "synonym_filter": synonym_filter
        }
    
    return mapping
