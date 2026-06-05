import logging

logger = logging.getLogger(__name__)


class TagSearch:

    def __init__(self, client=None):
        from .client import ElasticsearchClient

        self._client = client or ElasticsearchClient.instance()

    @property
    def client(self):
        return self._client

    @property
    def enabled(self):
        return self.client.enabled and self.client.ping()

    def search(
        self,
        query,
        size=20,
        content_type_filters=None,
        prefix_match=True,
        fuzzy_match=True,
        fuzzy_fuzziness="AUTO",
    ):
        if not self.enabled or not query:
            return {"results": [], "total": 0}

        must_clauses = []
        should_clauses = []

        exact_match = {
            "term": {
                "name.raw": {
                    "value": query,
                    "boost": 10.0,
                }
            }
        }
        must_clauses.append(exact_match)

        if prefix_match:
            prefix_clause = {
                "match_phrase_prefix": {
                    "name": {
                        "query": query,
                        "boost": 3.0,
                        "max_expansions": 50,
                    }
                }
            }
            should_clauses.append(prefix_clause)

        text_match = {
            "match": {
                "name": {
                    "query": query,
                    "boost": 2.0,
                    "operator": "or",
                }
            }
        }
        should_clauses.append(text_match)

        if fuzzy_match:
            fuzzy_clause = {
                "match": {
                    "name": {
                        "query": query,
                        "fuzziness": fuzzy_fuzziness,
                        "boost": 1.0,
                    }
                }
            }
            should_clauses.append(fuzzy_clause)

        # Chinese support
        chinese_clause = {
            "multi_match": {
                "query": query,
                "fields": ["name.ik_max^2", "name.ik_smart^1.5"],
                "type": "best_fields",
                "boost": 2.0,
            }
        }
        should_clauses.append(chinese_clause)

        body = {
            "query": {
                "bool": {
                    "must": must_clauses,
                    "should": should_clauses,
                    "minimum_should_match": 0,
                }
            },
            "size": size,
        }

        if content_type_filters:
            self._apply_content_type_filter(body, content_type_filters)

        return self._execute_search(body)

    def prefix_search(self, prefix, size=20, content_type_filters=None):
        if not self.enabled or not prefix:
            return {"results": [], "total": 0}

        body = {
            "query": {
                "bool": {
                    "should": [
                        {
                            "prefix": {
                                "name.raw": {
                                    "value": prefix,
                                    "boost": 5.0,
                                }
                            }
                        },
                        {
                            "match_phrase_prefix": {
                                "name": {
                                    "query": prefix,
                                    "boost": 3.0,
                                }
                            }
                        },
                        {
                            "match_phrase_prefix": {
                                "name.prefix": {
                                    "query": prefix,
                                    "boost": 2.0,
                                }
                            }
                        },
                    ],
                    "minimum_should_match": 1,
                }
            },
            "size": size,
        }

        if content_type_filters:
            self._apply_content_type_filter(body, content_type_filters)

        return self._execute_search(body)

    def fuzzy_search(
        self, query, fuzziness="AUTO", size=20, content_type_filters=None
    ):
        if not self.enabled or not query:
            return {"results": [], "total": 0}

        body = {
            "query": {
                "fuzzy": {
                    "name.raw": {
                        "value": query,
                        "fuzziness": fuzziness,
                        "prefix_length": 1,
                    }
                }
            },
            "size": size,
        }

        if content_type_filters:
            self._apply_content_type_filter(body, content_type_filters)

        return self._execute_search(body)

    def recommend_tags_from_text(self, text, max_tags=10, content_type_filters=None):
        if not self.enabled or not text:
            return {"results": [], "total": 0}

        body = {
            "query": {
                "bool": {
                    "should": [
                        {
                            "match": {
                                "name": {
                                    "query": text,
                                    "operator": "or",
                                    "boost": 2.0,
                                }
                            }
                        },
                        {
                            "match": {
                                "name.ik_max": {
                                    "query": text,
                                    "boost": 1.5,
                                }
                            }
                        },
                        {
                            "match_phrase": {
                                "name": {
                                    "query": text,
                                    "slop": 3,
                                    "boost": 3.0,
                                }
                            }
                        },
                    ],
                    "minimum_should_match": 1,
                }
            },
            "size": max_tags,
            "sort": [
                {"usage_count": {"order": "desc"}},
                "_score",
            ],
            "highlight": {
                "fields": {
                    "name": {
                        "fragment_size": 100,
                        "number_of_fragments": 1,
                    }
                }
            },
        }

        if content_type_filters:
            self._apply_content_type_filter(body, content_type_filters)

        return self._execute_search(body)

    def similar_tags(self, tag_id, size=10, content_type_filters=None):
        if not self.enabled:
            return {"results": [], "total": 0}

        from taggit.models import Tag, TaggedItem

        try:
            source_tag = Tag.objects.get(pk=tag_id)
        except Tag.DoesNotExist:
            return {"results": [], "total": 0}

        tagged_items = TaggedItem.objects.filter(tag=source_tag).values_list(
            "object_id", "content_type_id"
        )

        if not tagged_items:
            co_tag_ids = []
        else:
            object_ids = [item[0] for item in tagged_items]
            content_type_ids = {item[1] for item in tagged_items}
            co_tagged = (
                TaggedItem.objects.filter(
                    object_id__in=object_ids,
                    content_type_id__in=content_type_ids,
                )
                .exclude(tag_id=tag_id)
                .values_list("tag_id", flat=True)
                .distinct()
            )
            co_tag_ids = list(co_tagged)

        if not co_tag_ids:
            return {"results": [], "total": 0}

        body = {
            "query": {
                "bool": {
                    "must": [
                        {
                            "ids": {
                                "values": [str(tid) for tid in co_tag_ids],
                            }
                        }
                    ],
                    "must_not": [
                        {"ids": {"values": [str(tag_id)]}},
                    ],
                }
            },
            "size": size,
            "sort": [
                {"usage_count": {"order": "desc"}},
            ],
        }

        if content_type_filters:
            self._apply_content_type_filter(body, content_type_filters)

        return self._execute_search(body)

    def similar_tags_by_name(self, tag_name, size=10, content_type_filters=None):
        if not self.enabled or not tag_name:
            return {"results": [], "total": 0}

        from taggit.models import Tag

        try:
            tag = Tag.objects.get(name=tag_name)
            return self.similar_tags(tag.pk, size=size, content_type_filters=content_type_filters)
        except Tag.DoesNotExist:
            return {"results": [], "total": 0}

    def get_tag(self, tag_id):
        if not self.enabled:
            return None
        try:
            response = self.client.mget([str(tag_id)])
            docs = response.get("docs", [])
            if docs and docs[0].get("found"):
                return self._format_hit(docs[0])
        except Exception:
            logger.exception("Failed to get tag %s from ES", tag_id)
        return None

    def get_tags(self, tag_ids):
        if not self.enabled or not tag_ids:
            return []
        try:
            response = self.client.mget([str(tid) for tid in tag_ids])
            docs = response.get("docs", [])
            return [self._format_hit(doc) for doc in docs if doc.get("found")]
        except Exception:
            logger.exception("Failed to get tags from ES")
            return []

    def _apply_content_type_filter(self, body, content_type_filters):
        nested_filters = []
        for f in content_type_filters:
            must_terms = []
            if "app_label" in f:
                must_terms.append(
                    {"term": {"content_types.app_label": f["app_label"]}}
                )
            if "model" in f:
                must_terms.append(
                    {"term": {"content_types.model": f["model"]}}
                )
            if len(must_terms) > 1:
                nested_filters.append({"bool": {"must": must_terms}})
            elif len(must_terms) == 1:
                nested_filters.append(must_terms[0])
        if nested_filters:
            body["query"]["bool"]["filter"] = [
                {
                    "nested": {
                        "path": "content_types",
                        "query": {
                            "bool": {
                                "should": nested_filters,
                                "minimum_should_match": 1,
                            }
                        },
                    }
                }
            ]

    def _execute_search(self, body):
        try:
            response = self.client.search(body)
            hits = response.get("hits", {})
            total = hits.get("total", {})
            if isinstance(total, dict):
                total = total.get("value", 0)
            results = [self._format_hit(hit) for hit in hits.get("hits", [])]
            return {"results": results, "total": total}
        except Exception:
            logger.exception("Elasticsearch search failed")
            return {"results": [], "total": 0}

    @staticmethod
    def _format_hit(hit):
        source = hit.get("_source", {})
        return {
            "id": hit.get("_id"),
            "name": source.get("name", ""),
            "slug": source.get("slug", ""),
            "usage_count": source.get("usage_count", 0),
            "content_types": source.get("content_types", []),
            "score": hit.get("_score"),
            "highlight": hit.get("highlight", {}),
        }