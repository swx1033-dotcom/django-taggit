import logging
import re
from collections import Counter, defaultdict
from functools import lru_cache

from django.apps import apps
from django.conf import settings
from django.contrib.contenttypes.models import ContentType
from django.db import models
from django.db.models import Q
from django.utils.module_loading import import_string

from taggit.models import CommonGenericTaggedItemBase, ItemBase, TagBase

logger = logging.getLogger(__name__)

ENGLISH_STOPWORDS = {
    "a",
    "an",
    "and",
    "are",
    "as",
    "at",
    "be",
    "by",
    "for",
    "from",
    "how",
    "in",
    "is",
    "it",
    "of",
    "on",
    "or",
    "that",
    "the",
    "this",
    "to",
    "with",
}

CHINESE_STOPWORDS = {
    "的",
    "了",
    "和",
    "是",
    "在",
    "及",
    "与",
    "或",
    "一个",
    "一种",
    "以及",
}


class TaggitElasticsearchError(Exception):
    pass


class TaggitElasticsearchConfigurationError(TaggitElasticsearchError):
    pass


class TaggitElasticsearchUnavailable(TaggitElasticsearchError):
    pass


class TagSearchBackend:
    def __init__(self):
        self._client = None

    @property
    def enabled(self):
        return is_search_enabled()

    def get_client(self):
        if not self.enabled:
            raise TaggitElasticsearchUnavailable(
                "Elasticsearch integration is disabled."
            )
        if self._client is None:
            elasticsearch_module = self._get_elasticsearch_module()
            hosts = getattr(settings, "TAGGIT_ES_URLS", None)
            if hosts is None:
                hosts = [getattr(settings, "TAGGIT_ES_URL", "http://localhost:9200")]
            verify_certs = _coerce_bool(
                getattr(settings, "TAGGIT_ES_VERIFY_CERTS", False)
            )
            self._client = elasticsearch_module["Elasticsearch"](
                hosts=hosts,
                request_timeout=getattr(settings, "TAGGIT_ES_TIMEOUT", 10),
                verify_certs=verify_certs,
            )
        return self._client

    def _get_elasticsearch_module(self):
        try:
            from elasticsearch import Elasticsearch
            from elasticsearch import NotFoundError
            from elasticsearch.helpers import bulk
        except ImportError as exc:
            raise TaggitElasticsearchConfigurationError(
                "Install the optional 'elasticsearch' dependency to use taggit Elasticsearch integration."
            ) from exc
        return {
            "Elasticsearch": Elasticsearch,
            "NotFoundError": NotFoundError,
            "bulk": bulk,
        }

    def get_index_strategy(self):
        return getattr(settings, "TAGGIT_ES_INDEX_STRATEGY", "shared")

    def get_index_base(self):
        return getattr(settings, "TAGGIT_ES_INDEX_ALIAS", "taggit-tags")

    def resolve_tag_model(self, tag_or_model):
        model = tag_or_model if isinstance(tag_or_model, type) else tag_or_model.__class__
        return model._meta.concrete_model

    def get_model_label(self, tag_or_model):
        model = self.resolve_tag_model(tag_or_model)
        return model._meta.label_lower

    def get_index_name(self, tag_model=None):
        base_name = self.get_index_base()
        if self.get_index_strategy() == "per_model" and tag_model is not None:
            label = self.get_model_label(tag_model).replace(".", "-")
            return f"{base_name}-{label}"
        return base_name

    def get_document_id(self, tag):
        return f"{self.get_model_label(tag)}:{tag.pk}"

    def get_tenant_key(self, tag):
        resolver_path = getattr(settings, "TAGGIT_ES_TENANT_RESOLVER", None)
        if resolver_path:
            resolver = import_string(resolver_path)
            value = resolver(tag)
            return None if value in (None, "") else str(value)
        tenant_field = getattr(settings, "TAGGIT_ES_TENANT_FIELD", None)
        if tenant_field and hasattr(tag, tenant_field):
            value = getattr(tag, tenant_field)
            return None if value in (None, "") else str(value)
        for candidate in ("tenant_id", "tenant", "tenant_key"):
            if hasattr(tag, candidate):
                value = getattr(tag, candidate)
                return None if value in (None, "") else str(value)
        return None

    def get_through_models(self, tag_or_model):
        tag_model = self.resolve_tag_model(tag_or_model)
        through_models = []
        for relation in tag_model._meta.related_objects:
            related_model = relation.related_model
            if (
                related_model
                and isinstance(related_model, type)
                and issubclass(related_model, ItemBase)
                and not related_model._meta.abstract
                and not related_model._meta.proxy
            ):
                through_models.append(related_model)
        return through_models

    def get_tag_models(self):
        models_list = []
        for model in apps.get_models():
            if (
                isinstance(model, type)
                and issubclass(model, TagBase)
                and not model._meta.abstract
                and not model._meta.proxy
            ):
                models_list.append(model)
        return models_list

    def get_content_type_key(self, app_label, model_name):
        return f"{app_label}.{model_name}"

    def get_active_through_models(self, tag):
        active_models = []
        for through_model in self.get_through_models(tag):
            if through_model._default_manager.filter(tag=tag).exists():
                active_models.append(through_model)
        return active_models

    def get_content_type_keys_for_tag(self, tag):
        keys = set()
        for through_model in self.get_active_through_models(tag):
            if issubclass(through_model, CommonGenericTaggedItemBase):
                content_types = (
                    through_model._default_manager.filter(tag=tag)
                    .values_list("content_type__app_label", "content_type__model")
                    .distinct()
                )
                for app_label, model_name in content_types:
                    keys.add(self.get_content_type_key(app_label, model_name))
            else:
                field = through_model._meta.get_field("content_object")
                related_model = field.remote_field.model._meta.concrete_model
                keys.add(
                    self.get_content_type_key(
                        related_model._meta.app_label,
                        related_model._meta.model_name,
                    )
                )
        return sorted(keys)

    def get_usage_count(self, tag):
        total = 0
        for through_model in self.get_through_models(tag):
            total += through_model._default_manager.filter(tag=tag).count()
        return total

    def build_document(self, tag):
        active_through_models = self.get_active_through_models(tag)
        content_type_keys = self.get_content_type_keys_for_tag(tag)
        return {
            "tag_pk": str(tag.pk),
            "tag_model_label": self.get_model_label(tag),
            "name": tag.name,
            "slug": tag.slug,
            "tenant_key": self.get_tenant_key(tag),
            "usage_count": self.get_usage_count(tag),
            "content_type_keys": content_type_keys,
            "through_models": [
                through_model._meta.label_lower for through_model in active_through_models
            ],
        }

    def get_index_body(self):
        synonyms = list(getattr(settings, "TAGGIT_ES_SYNONYMS", []))
        return {
            "settings": {
                "analysis": {
                    "filter": {
                        "taggit_edge_ngram": {
                            "type": "edge_ngram",
                            "min_gram": 1,
                            "max_gram": 20,
                        },
                        "taggit_cjk_ngram": {
                            "type": "ngram",
                            "min_gram": 1,
                            "max_gram": 2,
                        },
                        "taggit_synonyms": {
                            "type": "synonym_graph",
                            "synonyms": synonyms,
                        },
                    },
                    "analyzer": {
                        "taggit_text_index": {
                            "tokenizer": "standard",
                            "filter": ["lowercase", "asciifolding"],
                        },
                        "taggit_text_search": {
                            "tokenizer": "standard",
                            "filter": ["lowercase", "asciifolding"],
                        },
                        "taggit_prefix_index": {
                            "tokenizer": "standard",
                            "filter": [
                                "lowercase",
                                "asciifolding",
                                "taggit_edge_ngram",
                            ],
                        },
                        "taggit_prefix_search": {
                            "tokenizer": "standard",
                            "filter": ["lowercase", "asciifolding"],
                        },
                        "taggit_cjk_index": {
                            "tokenizer": "keyword",
                            "filter": ["lowercase", "taggit_cjk_ngram"],
                        },
                        "taggit_cjk_search": {
                            "tokenizer": "keyword",
                            "filter": ["lowercase"],
                        },
                        "taggit_synonym": {
                            "tokenizer": "standard",
                            "filter": [
                                "lowercase",
                                "asciifolding",
                                "taggit_synonyms",
                            ],
                        },
                    },
                    "normalizer": {
                        "taggit_keyword": {
                            "type": "custom",
                            "filter": ["lowercase", "asciifolding"],
                        }
                    },
                }
            },
            "mappings": {
                "dynamic": "strict",
                "properties": {
                    "tag_pk": {"type": "keyword"},
                    "tag_model_label": {"type": "keyword"},
                    "name": {
                        "type": "text",
                        "analyzer": "taggit_text_index",
                        "search_analyzer": "taggit_text_search",
                        "fields": {
                            "keyword": {
                                "type": "keyword",
                                "normalizer": "taggit_keyword",
                            },
                            "prefix": {
                                "type": "text",
                                "analyzer": "taggit_prefix_index",
                                "search_analyzer": "taggit_prefix_search",
                            },
                            "cjk": {
                                "type": "text",
                                "analyzer": "taggit_cjk_index",
                                "search_analyzer": "taggit_cjk_search",
                            },
                            "synonym": {
                                "type": "text",
                                "analyzer": "taggit_synonym",
                                "search_analyzer": "taggit_synonym",
                            },
                        },
                    },
                    "slug": {
                        "type": "keyword",
                        "normalizer": "taggit_keyword",
                        "fields": {
                            "text": {
                                "type": "text",
                                "analyzer": "taggit_text_index",
                                "search_analyzer": "taggit_text_search",
                            },
                            "prefix": {
                                "type": "text",
                                "analyzer": "taggit_prefix_index",
                                "search_analyzer": "taggit_prefix_search",
                            },
                            "cjk": {
                                "type": "text",
                                "analyzer": "taggit_cjk_index",
                                "search_analyzer": "taggit_cjk_search",
                            },
                        },
                    },
                    "tenant_key": {"type": "keyword"},
                    "usage_count": {"type": "integer"},
                    "content_type_keys": {"type": "keyword"},
                    "through_models": {"type": "keyword"},
                },
            },
        }

    def ensure_index(self, tag_model=None, recreate=False):
        client = self.get_client()
        index_name = self.get_index_name(tag_model)
        exists = client.indices.exists(index=index_name)
        if exists and recreate:
            client.indices.delete(index=index_name)
            exists = False
        if not exists:
            client.indices.create(index=index_name, body=self.get_index_body())
        return index_name

    def purge_documents_for_model(self, tag_model):
        if not self.enabled:
            return
        client = self.get_client()
        index_name = self.get_index_name(tag_model)
        if not client.indices.exists(index=index_name):
            return
        client.delete_by_query(
            index=index_name,
            body={
                "query": {
                    "term": {
                        "tag_model_label": self.get_model_label(tag_model),
                    }
                }
            },
            conflicts="proceed",
            refresh=True,
        )

    def bulk_index(self, queryset=None, tag_model=None, batch_size=None, recreate=False):
        if not self.enabled:
            return 0
        tag_model = self.resolve_tag_model(tag_model or queryset.model)
        client = self.get_client()
        batch_size = batch_size or getattr(settings, "TAGGIT_ES_BULK_BATCH_SIZE", 500)
        index_name = self.get_index_name(tag_model)
        if self.get_index_strategy() == "shared":
            self.ensure_index(tag_model, recreate=False)
            if recreate:
                self.purge_documents_for_model(tag_model)
        else:
            self.ensure_index(tag_model, recreate=recreate)

        elasticsearch_module = self._get_elasticsearch_module()

        def actions():
            iterator = queryset.iterator(chunk_size=batch_size)
            for tag in iterator:
                yield {
                    "_op_type": "index",
                    "_index": index_name,
                    "_id": self.get_document_id(tag),
                    "_source": self.build_document(tag),
                }

        indexed, _ = elasticsearch_module["bulk"](
            client,
            actions(),
            chunk_size=batch_size,
            refresh="wait_for",
        )
        return indexed

    def rebuild_index(self, tag_model=None, batch_size=None, recreate=True):
        if tag_model is not None:
            tag_models = [self.resolve_tag_model(tag_model)]
        else:
            tag_models = self.get_tag_models()
        if self.get_index_strategy() == "shared" and tag_model is None and recreate:
            self.ensure_index(recreate=True)
        total = 0
        for model in tag_models:
            queryset = model._default_manager.all().order_by("pk")
            total += self.bulk_index(
                queryset=queryset,
                tag_model=model,
                batch_size=batch_size,
                recreate=recreate,
            )
        return total

    def delete_tag(self, tag, refresh=False):
        if not self.enabled:
            return
        client = self.get_client()
        index_name = self.get_index_name(tag)
        if not client.indices.exists(index=index_name):
            return
        try:
            client.delete(
                index=index_name,
                id=self.get_document_id(tag),
                refresh=refresh or "wait_for",
            )
        except self._get_elasticsearch_module()["NotFoundError"]:
            return

    def index_tag(self, tag, refresh=False):
        if not self.enabled:
            return
        index_name = self.ensure_index(tag)
        self.get_client().index(
            index=index_name,
            id=self.get_document_id(tag),
            document=self.build_document(tag),
            refresh=refresh or "wait_for",
        )

    def get_tag_queryset(self, tag_model, filters=None):
        queryset = tag_model._default_manager.all()
        filters = filters or {}
        tenant_key = filters.get("tenant_key")
        if tenant_key is not None:
            tenant_field = getattr(settings, "TAGGIT_ES_TENANT_FIELD", None)
            if tenant_field and hasattr(tag_model, tenant_field):
                queryset = queryset.filter(**{tenant_field: tenant_key})
            elif hasattr(tag_model, "tenant_id"):
                queryset = queryset.filter(tenant_id=tenant_key)
        return queryset

    def fallback_search(self, query, tag_model, limit=20, tenant_key=None):
        queryset = self.get_tag_queryset(tag_model, {"tenant_key": tenant_key})
        results = list(
            queryset.filter(Q(name__icontains=query) | Q(slug__icontains=query))[:limit]
        )
        for result in results:
            result.search_score = None
        return results

    def fallback_recommend(self, keywords, tag_model, limit=10, tenant_key=None):
        queryset = self.get_tag_queryset(tag_model, {"tenant_key": tenant_key})
        predicate = Q()
        for keyword in keywords:
            predicate |= Q(name__icontains=keyword) | Q(slug__icontains=keyword)
        if not predicate:
            return []
        results = list(queryset.filter(predicate).distinct()[:limit])
        for tag in results:
            tag.recommendation_score = None
            tag.matched_terms = [
                keyword for keyword in keywords if keyword.lower() in tag.name.lower()
            ]
        results.sort(key=lambda tag: (-len(tag.matched_terms), tag.name.lower()))
        return results

    def build_filters(self, tag_model=None, tenant_key=None, content_type=None):
        filters = []
        if tag_model is not None:
            filters.append(
                {
                    "term": {
                        "tag_model_label": self.get_model_label(tag_model),
                    }
                }
            )
        if tenant_key is not None:
            filters.append({"term": {"tenant_key": str(tenant_key)}})
        if content_type is not None:
            if isinstance(content_type, ContentType):
                content_type = self.get_content_type_key(
                    content_type.app_label,
                    content_type.model,
                )
            elif isinstance(content_type, tuple):
                content_type = self.get_content_type_key(*content_type)
            filters.append({"term": {"content_type_keys": content_type}})
        return filters

    def build_search_body(self, query, tag_model=None, tenant_key=None, content_type=None, limit=20):
        lowered_query = query.lower()
        return {
            "size": limit,
            "query": {
                "bool": {
                    "filter": self.build_filters(
                        tag_model=tag_model,
                        tenant_key=tenant_key,
                        content_type=content_type,
                    ),
                    "should": [
                        {
                            "prefix": {
                                "name.keyword": {
                                    "value": lowered_query,
                                    "boost": 8,
                                }
                            }
                        },
                        {
                            "match_phrase_prefix": {
                                "name": {
                                    "query": query,
                                    "boost": 7,
                                }
                            }
                        },
                        {
                            "match": {
                                "name.prefix": {
                                    "query": query,
                                    "boost": 6,
                                }
                            }
                        },
                        {
                            "match": {
                                "slug.prefix": {
                                    "query": query,
                                    "boost": 5,
                                }
                            }
                        },
                        {
                            "match": {
                                "name.synonym": {
                                    "query": query,
                                    "boost": 5,
                                }
                            }
                        },
                        {
                            "match": {
                                "name": {
                                    "query": query,
                                    "boost": 4,
                                    "fuzziness": "AUTO",
                                }
                            }
                        },
                        {
                            "match": {
                                "slug.text": {
                                    "query": query,
                                    "boost": 3,
                                    "fuzziness": "AUTO",
                                }
                            }
                        },
                        {
                            "match": {
                                "name.cjk": {
                                    "query": query,
                                    "boost": 3,
                                }
                            }
                        },
                    ],
                    "minimum_should_match": 1,
                }
            },
            "sort": [
                {"_score": "desc"},
                {"usage_count": "desc"},
                {"name.keyword": "asc"},
            ],
        }

    def parse_hit(self, tag_model, hit):
        pk = hit.get("_source", {}).get("tag_pk")
        if pk is None:
            pk = hit["_id"].split(":", 1)[1]
        return pk

    def hydrate_hits(self, tag_model, hits, score_attr):
        pks = [self.parse_hit(tag_model, hit) for hit in hits]
        objects = self.get_tag_queryset(tag_model).in_bulk(pks)
        results = []
        for hit in hits:
            pk = self.parse_hit(tag_model, hit)
            tag = objects.get(pk)
            if tag is None:
                continue
            setattr(tag, score_attr, hit.get("_score"))
            if "highlight" in hit:
                tag.search_highlight = hit["highlight"]
            results.append(tag)
        return results

    def search_tags(self, query, tag_model, limit=20, tenant_key=None, content_type=None):
        if not query:
            return []
        if not self.enabled:
            return self.fallback_search(
                query,
                tag_model=tag_model,
                limit=limit,
                tenant_key=tenant_key,
            )
        body = self.build_search_body(
            query=query,
            tag_model=tag_model,
            tenant_key=tenant_key,
            content_type=content_type,
            limit=limit,
        )
        try:
            self.ensure_index(tag_model)
            response = self.get_client().search(
                index=self.get_index_name(tag_model),
                body=body,
            )
        except Exception as exc:
            logger.warning("taggit Elasticsearch search fallback triggered: %s", exc)
            return self.fallback_search(
                query,
                tag_model=tag_model,
                limit=limit,
                tenant_key=tenant_key,
            )
        hits = response.get("hits", {}).get("hits", [])
        return self.hydrate_hits(tag_model, hits, "search_score")

    def extract_keywords(self, text, limit=8):
        scores = Counter()
        english_tokens = [
            token.lower()
            for token in re.findall(r"[A-Za-z0-9][A-Za-z0-9_-]{1,31}", text)
        ]
        for token in english_tokens:
            if token not in ENGLISH_STOPWORDS:
                scores[token] += 1 + min(len(token), 8) / 10

        for block in re.findall(r"[\u4e00-\u9fff]+", text):
            if block in CHINESE_STOPWORDS:
                continue
            if len(block) <= 3:
                scores[block] += 2 + len(block) / 10
                continue
            for size in (2, 3):
                for index in range(0, len(block) - size + 1):
                    token = block[index : index + size]
                    if token in CHINESE_STOPWORDS:
                        continue
                    scores[token] += 1 + size / 10

        return [token for token, _ in scores.most_common(limit)]

    def recommend_tags(self, text, tag_model, limit=10, tenant_key=None, content_type=None):
        keywords = self.extract_keywords(text, limit=limit)
        if not keywords:
            keywords = [text.strip()] if text.strip() else []
        if not keywords:
            return []
        if not self.enabled:
            return self.fallback_recommend(
                keywords,
                tag_model=tag_model,
                limit=limit,
                tenant_key=tenant_key,
            )

        should = []
        for keyword in keywords:
            should.extend(
                [
                    {"match": {"name.synonym": {"query": keyword, "boost": 6}}},
                    {"match": {"name": {"query": keyword, "boost": 5}}},
                    {"match": {"name.prefix": {"query": keyword, "boost": 4}}},
                    {"match": {"name.cjk": {"query": keyword, "boost": 4}}},
                    {"match": {"slug.text": {"query": keyword, "boost": 2}}},
                ]
            )
        body = {
            "size": limit,
            "query": {
                "bool": {
                    "filter": self.build_filters(
                        tag_model=tag_model,
                        tenant_key=tenant_key,
                        content_type=content_type,
                    ),
                    "should": should,
                    "minimum_should_match": 1,
                }
            },
            "sort": [{"_score": "desc"}, {"usage_count": "desc"}],
        }
        try:
            self.ensure_index(tag_model)
            response = self.get_client().search(
                index=self.get_index_name(tag_model),
                body=body,
            )
        except Exception as exc:
            logger.warning(
                "taggit Elasticsearch recommendation fallback triggered: %s", exc
            )
            return self.fallback_recommend(
                keywords,
                tag_model=tag_model,
                limit=limit,
                tenant_key=tenant_key,
            )

        results = self.hydrate_hits(
            tag_model,
            response.get("hits", {}).get("hits", []),
            "recommendation_score",
        )
        for tag in results:
            tag.matched_terms = [
                keyword for keyword in keywords if keyword.lower() in tag.name.lower()
            ]
        return results

    def get_item_lookup(self, item):
        through_model = item.__class__
        if issubclass(through_model, CommonGenericTaggedItemBase):
            return {
                "content_type_id": item.content_type_id,
                "object_id": item.object_id,
            }
        field = through_model._meta.get_field("content_object")
        return {field.attname: getattr(item, field.attname)}

    def get_related_tag_ids(self, through_model, lookup):
        return set(
            through_model._default_manager.filter(**lookup).values_list("tag_id", flat=True)
        )

    def get_impacted_tag_ids(self, item, previous_snapshot=None):
        through_model = item.__class__
        impacted = {item.tag_id}
        impacted.update(self.get_related_tag_ids(through_model, self.get_item_lookup(item)))
        if previous_snapshot:
            impacted.add(previous_snapshot["tag_id"])
            impacted.update(
                self.get_related_tag_ids(through_model, previous_snapshot["lookup"])
            )
        return {tag_id for tag_id in impacted if tag_id is not None}

    def reindex_tag_ids(self, tag_model, tag_ids, refresh=False):
        if not self.enabled or not tag_ids:
            return
        model = self.resolve_tag_model(tag_model)
        queryset = model._default_manager.filter(pk__in=tag_ids)
        for tag in queryset:
            self.index_tag(tag, refresh=refresh)

    def similar_tags(self, tag, limit=10):
        scores = Counter()
        tenant_key = self.get_tenant_key(tag)
        for through_model in self.get_through_models(tag):
            base_queryset = through_model._default_manager.filter(tag=tag)
            if issubclass(through_model, CommonGenericTaggedItemBase):
                grouped_ids = defaultdict(list)
                for content_type_id, object_id in base_queryset.values_list(
                    "content_type_id", "object_id"
                ):
                    grouped_ids[content_type_id].append(object_id)
                for content_type_id, object_ids in grouped_ids.items():
                    queryset = through_model._default_manager.filter(
                        content_type_id=content_type_id,
                        object_id__in=object_ids,
                    ).exclude(tag=tag)
                    for row in queryset.values("tag_id").annotate(score=models.Count("id")):
                        scores[row["tag_id"]] += row["score"]
            else:
                field = through_model._meta.get_field("content_object")
                object_ids = list(base_queryset.values_list(field.attname, flat=True))
                if not object_ids:
                    continue
                queryset = through_model._default_manager.filter(
                    **{f"{field.attname}__in": object_ids}
                ).exclude(tag=tag)
                for row in queryset.values("tag_id").annotate(score=models.Count("id")):
                    scores[row["tag_id"]] += row["score"]
        if not scores and self.enabled:
            fallback_results = self.search_tags(
                query=tag.name,
                tag_model=tag.__class__,
                limit=limit + 1,
                tenant_key=tenant_key,
            )
            return [result for result in fallback_results if result.pk != tag.pk][:limit]

        ordered_ids = [tag_id for tag_id, _ in scores.most_common(limit * 3)]
        queryset = tag.__class__._default_manager.filter(pk__in=ordered_ids)
        tenant_field = getattr(settings, "TAGGIT_ES_TENANT_FIELD", None)
        if tenant_key is not None:
            if tenant_field and hasattr(tag.__class__, tenant_field):
                queryset = queryset.filter(**{tenant_field: tenant_key})
            elif hasattr(tag.__class__, "tenant_id"):
                queryset = queryset.filter(tenant_id=tenant_key)
        objects = queryset.in_bulk(ordered_ids)
        results = []
        for tag_id, score in scores.most_common(limit * 3):
            candidate = objects.get(tag_id)
            if candidate is None or candidate.pk == tag.pk:
                continue
            candidate.similarity_score = score
            results.append(candidate)
            if len(results) >= limit:
                break
        return results


@lru_cache(maxsize=1)
def get_search_backend():
    return TagSearchBackend()


def is_search_enabled():
    explicit = getattr(settings, "TAGGIT_ES_ENABLED", None)
    if explicit is not None:
        return _coerce_bool(explicit)
    return bool(
        getattr(settings, "TAGGIT_ES_URL", None)
        or getattr(settings, "TAGGIT_ES_URLS", None)
    )


def _coerce_bool(value):
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        return value.lower() in {"1", "true", "yes", "on"}
    return bool(value)
