"""
Elasticsearch configuration and settings management.
"""

from django.conf import settings


# Default Elasticsearch settings
DEFAULT_ES_CONFIG = {
    "hosts": ["http://localhost:9200"],
    "index_prefix": "taggit",
    "timeout": 30,
    "max_retries": 3,
    "retry_on_timeout": True,
    "bulk_chunk_size": 500,
    "analyzer": {
        "chinese_english": {
            "tokenizer": "ik_max_word",
            "filter": ["lowercase", "stop"],
        },
        "english_only": {
            "tokenizer": "standard",
            "filter": ["lowercase", "stop", "porter_stem"],
        },
    },
    "synonyms": [],
    "co_occurrence_window_days": 365,
    "recommendation_top_k": 10,
    "similar_tags_top_k": 20,
}


def get_es_config():
    """
    Get merged Elasticsearch configuration.
    User settings in TAGGIT_ES_CONFIG override defaults.
    """
    config = DEFAULT_ES_CONFIG.copy()
    user_config = getattr(settings, "TAGGIT_ES_CONFIG", {})
    config.update(user_config)
    return config


def get_index_name(app_label=None, model_name=None):
    """
    Generate index name with multi-tenant support.
    
    Format: {prefix}_{app_label}_{model_name}
    If app_label and model_name are None, returns the base prefix.
    """
    config = get_es_config()
    prefix = config.get("index_prefix", "taggit")
    
    if app_label and model_name:
        return f"{prefix}_{app_label}_{model_name}".lower()
    elif app_label:
        return f"{prefix}_{app_label}".lower()
    
    return prefix.lower()


def get_all_index_names():
    """Get all possible index names based on registered models."""
    from taggit.elasticsearch_integration.registry import get_registered_models
    
    indices = set()
    config = get_es_config()
    prefix = config.get("index_prefix", "taggit").lower()
    indices.add(prefix)
    
    for model in get_registered_models():
        index_name = get_index_name(model._meta.app_label, model._meta.model_name)
        indices.add(index_name)
    
    return list(indices)
