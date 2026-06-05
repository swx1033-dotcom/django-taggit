"""
Example Django settings for Elasticsearch integration.
Add these to your Django settings.py file.
"""

TAGGIT_ES_CONFIG = {
    "hosts": ["http://localhost:9200"],
    "index_prefix": "taggit",
    "timeout": 30,
    "max_retries": 3,
    "retry_on_timeout": True,
    "bulk_chunk_size": 500,
    "synonyms": [
        "python,py => python",
        "javascript,js => javascript",
        "typescript,ts => typescript",
        "machine learning,ml => machine learning",
        "data science,ds => data science",
    ],
    "co_occurrence_window_days": 365,
    "recommendation_top_k": 10,
    "similar_tags_top_k": 20,
}

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "taggit",
    "taggit.elasticsearch_integration",
]
