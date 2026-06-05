import logging

from django.conf import settings

logger = logging.getLogger(__name__)

DEFAULT_HOSTS = ["http://localhost:9200"]
DEFAULT_TIMEOUT = 30
DEFAULT_CHUNK_SIZE = 2000


def _get_es_hosts():
    return getattr(settings, "TAGGIT_ES_HOSTS", DEFAULT_HOSTS)


def _get_timeout():
    return getattr(settings, "TAGGIT_ES_TIMEOUT", DEFAULT_TIMEOUT)


def _get_chunk_size():
    return getattr(settings, "TAGGIT_ES_CHUNK_SIZE", DEFAULT_CHUNK_SIZE)


class ElasticsearchClient:
    _instance = None

    def __init__(self, hosts=None, timeout=None):
        from elasticsearch import Elasticsearch

        self._hosts = hosts or _get_es_hosts()
        self._timeout = timeout or _get_timeout()
        self._es = None
        self._configured = bool(getattr(settings, "TAGGIT_ES_HOSTS", None))

    @classmethod
    def instance(cls):
        if cls._instance is None:
            cls._instance = cls()
        return cls._instance

    @property
    def enabled(self):
        return self._configured

    @property
    def es(self):
        if self._es is None:
            from elasticsearch import Elasticsearch

            self._es = Elasticsearch(
                hosts=self._hosts,
                request_timeout=self._timeout,
            )
        return self._es

    def ping(self):
        if not self.enabled:
            return False
        try:
            return self.es.ping()
        except Exception:
            return False

    def get_index_name(self):
        return getattr(settings, "TAGGIT_ES_INDEX_NAME", "taggit_tags")

    def index_exists(self):
        if not self.enabled:
            return False
        return self.es.indices.exists(index=self.get_index_name())

    def create_index(self, force=False):
        if not self.enabled:
            return False
        index_name = self.get_index_name()
        if self.index_exists():
            if force:
                self.es.indices.delete(index=index_name)
            else:
                logger.info("Index %s already exists, skipping creation.", index_name)
                return False
        self.es.indices.create(index=index_name, body=INDEX_MAPPING)
        logger.info("Index %s created successfully.", index_name)
        return True

    def delete_index(self):
        if not self.enabled:
            return False
        if self.index_exists():
            self.es.indices.delete(index=self.get_index_name())
            logger.info("Index %s deleted.", self.get_index_name())
            return True
        return False

    def bulk_index(self, actions, chunk_size=None):
        if not self.enabled or not actions:
            return 0
        from elasticsearch.helpers import bulk

        chunk_size = chunk_size or _get_chunk_size()
        success, errors = bulk(
            self.es,
            actions,
            chunk_size=chunk_size,
            raise_on_error=False,
            refresh=False,
        )
        if errors:
            logger.warning("Bulk indexing completed with %d errors.", len(errors))
        return success

    def refresh(self):
        if not self.enabled:
            return
        self.es.indices.refresh(index=self.get_index_name())

    def index_document(self, doc_id, body):
        if not self.enabled:
            return None
        return self.es.index(
            index=self.get_index_name(),
            id=doc_id,
            body=body,
            refresh=True,
        )

    def update_document(self, doc_id, body):
        if not self.enabled:
            return None
        return self.es.update(
            index=self.get_index_name(),
            id=doc_id,
            body={"doc": body},
            refresh=True,
        )

    def delete_document(self, doc_id):
        if not self.enabled:
            return None
        try:
            return self.es.delete(
                index=self.get_index_name(),
                id=doc_id,
                refresh=True,
            )
        except Exception:
            logger.debug("Document %s not found for deletion.", doc_id)
            return None

    def search(self, body):
        if not self.enabled:
            return {"hits": {"total": 0, "hits": []}}
        return self.es.search(index=self.get_index_name(), body=body)

    def mget(self, doc_ids):
        if not self.enabled:
            return {"docs": []}
        return self.es.mget(
            index=self.get_index_name(),
            body={"ids": doc_ids},
        )

    @staticmethod
    def document_from_tag(tag):
        from django.contrib.contenttypes.models import ContentType

        tag_obj = tag
        content_types_data = []
        try:
            through = tag._meta.get_field(
                "taggit_taggeditem_items"
            ).related_model
            tagged_items = through._default_manager.filter(tag=tag).select_related(
                "content_type"
            )
            ct_set = set()
            for item in tagged_items:
                ct_key = (item.content_type.app_label, item.content_type.model)
                if ct_key not in ct_set:
                    ct_set.add(ct_key)
                    content_types_data.append({
                        "app_label": item.content_type.app_label,
                        "model": item.content_type.model,
                    })
        except Exception:
            pass

        return {
            "name": tag.name,
            "slug": tag.slug,
            "usage_count": tag.taggit_taggeditem_items.count() if hasattr(
                tag, "taggit_taggeditem_items"
            ) else 0,
            "content_types": content_types_data,
        }


INDEX_MAPPING = {
    "settings": {
        "index": {
            "number_of_shards": 1,
            "number_of_replicas": 0,
            "refresh_interval": "1s",
        },
        "analysis": {
            "filter": {
                "english_stop": {"type": "stop", "stopwords": "_english_"},
                "english_stemmer": {"type": "stemmer", "language": "english"},
                "synonym_filter": {
                    "type": "synonym",
                    "synonyms_path": "analysis/synonyms.txt",
                },
                "edge_ngram_filter": {
                    "type": "edge_ngram",
                    "min_gram": 1,
                    "max_gram": 20,
                },
            },
            "analyzer": {
                "tag_analyzer": {
                    "type": "custom",
                    "tokenizer": "standard",
                    "filter": [
                        "lowercase",
                        "english_stop",
                        "english_stemmer",
                    ],
                },
                "tag_analyzer_with_synonyms": {
                    "type": "custom",
                    "tokenizer": "standard",
                    "filter": [
                        "lowercase",
                        "english_stop",
                        "synonym_filter",
                        "english_stemmer",
                    ],
                },
                "tag_prefix_analyzer": {
                    "type": "custom",
                    "tokenizer": "standard",
                    "filter": [
                        "lowercase",
                        "edge_ngram_filter",
                    ],
                },
                "ik_max_word_analyzer": {
                    "type": "custom",
                    "tokenizer": "ik_max_word",
                    "filter": ["lowercase"],
                },
                "ik_smart_analyzer": {
                    "type": "custom",
                    "tokenizer": "ik_smart",
                    "filter": ["lowercase"],
                },
            },
        },
    },
    "mappings": {
        "dynamic": "strict",
        "properties": {
            "name": {
                "type": "text",
                "analyzer": "tag_analyzer",
                "search_analyzer": "tag_analyzer_with_synonyms",
                "fields": {
                    "raw": {"type": "keyword"},
                    "prefix": {
                        "type": "text",
                        "analyzer": "tag_prefix_analyzer",
                        "search_analyzer": "standard",
                    },
                    "ik_max": {
                        "type": "text",
                        "analyzer": "ik_max_word_analyzer",
                    },
                    "ik_smart": {
                        "type": "text",
                        "analyzer": "ik_smart_analyzer",
                    },
                },
            },
            "slug": {"type": "keyword"},
            "usage_count": {"type": "integer"},
            "content_types": {
                "type": "nested",
                "properties": {
                    "app_label": {"type": "keyword"},
                    "model": {"type": "keyword"},
                },
            },
        },
    },
}


TAG_SYNONYMS = [
    "django, python web framework",
    "js, javascript",
    "ai, artificial intelligence, ml, machine learning",
    "db, database",
    "api, rest, restful",
]