import uuid
from operator import attrgetter

from django.conf import settings
from django.contrib.contenttypes.fields import GenericRelation
from django.contrib.contenttypes.models import ContentType
from django.core.exceptions import MultipleObjectsReturned
from django.core.paginator import Paginator
from django.db import models, router
from django.db.models import signals
from django.db.models.fields.related import (
    ManyToManyRel,
    OneToOneRel,
    RelatedField,
    lazy_related_operation,
)
from django.db.models.query_utils import PathInfo
from django.utils.functional import cached_property
from django.utils.text import capfirst
from django.utils.translation import gettext_lazy as _

from taggit.forms import TagField
from taggit.models import (
    CommonGenericTaggedItemBase,
    GenericUUIDTaggedItemBase,
    TagHistory,
    TaggedItem,
)
from taggit.signals import get_tag_history_options, tag_history_changed, tag_history_context
from taggit.utils import require_instance_manager


class ExtraJoinRestriction:
    """
    An extra restriction used for contenttype restriction in joins.
    """

    contains_aggregate = False
    contains_over_clause = False

    def __init__(self, alias, col, content_types):
        self.alias = alias
        self.col = col
        self.content_types = content_types

    def as_sql(self, compiler, connection):
        qn = compiler.quote_name_unless_alias
        if len(self.content_types) == 1:
            extra_where = f"{qn(self.alias)}.{qn(self.col)} = %s"
        else:
            extra_where = "{}.{} IN ({})".format(
                qn(self.alias), qn(self.col), ",".join(["%s"] * len(self.content_types))
            )
        return extra_where, self.content_types

    def relabel_aliases(self, change_map):
        self.alias = change_map.get(self.alias, self.alias)

    def clone(self):
        return type(self)(self.alias, self.col, self.content_types[:])


class _TaggableManager(models.Manager):
    # TODO investigate whether we can use a RelatedManager instead of all this stuff
    # to take advantage of all the Django goodness
    def __init__(self, through, model, instance, prefetch_cache_name, ordering=None):
        super().__init__()
        self.through = through
        self.model = model
        self.instance = instance
        self.prefetch_cache_name = prefetch_cache_name

        if ordering is not None:
            self.ordering = ordering
        elif instance:
            # When working off an instance (i.e. instance.tags.all())
            # we default to ordering by the PK of the through table
            #
            # (This ordering does not apply for queries at the model
            #  level, i.e. Model.tags.all())
            related_name = self.through.tag.field.related_query_name()
            self.ordering = [f"{related_name}__pk"]
        else:
            self.ordering = []

    def is_cached(self, instance):
        return self.prefetch_cache_name in instance._prefetched_objects_cache

    def get_queryset(self, extra_filters=None):
        try:
            return self.instance._prefetched_objects_cache[self.prefetch_cache_name]
        except (AttributeError, KeyError):
            kwargs = extra_filters if extra_filters else {}
            return self.through.tags_for(self.model, self.instance, **kwargs).order_by(
                *self.ordering
            )

    def get_prefetch_queryset(self, instances, queryset=None):
        if queryset is None:
            return self.get_prefetch_querysets(instances)
        else:
            return self.get_prefetch_querysets(instances, [queryset])

    def get_prefetch_querysets(self, instances, querysets=None):
        if querysets is not None:
            # this queryset is meant to be used for filtering down the prefetch
            # this work has not been done yet.
            #
            # Some hint from Django: asserting that len(querysets) == 1 if it's not None
            # and then using that to filter down the qs
            raise ValueError("Custom querysets can't be used for this lookup.")

        instance = instances[0]
        db = self._db or router.db_for_read(type(instance), instance=instance)

        fieldname = (
            "object_id"
            if issubclass(self.through, CommonGenericTaggedItemBase)
            else "content_object"
        )
        fk = self.through._meta.get_field(fieldname)
        query = {
            "%s__%s__in"
            % (self.through.tag_relname(), fk.name): {
                obj._get_pk_val() for obj in instances
            }
        }
        source_col = fk.name
        qs = (
            self.get_queryset(query)
            .using(db)
            .annotate(
                _prefetch_related_val=models.F(
                    f"{self.through.tag_relname()}__{source_col}"
                )
            )
        )

        if issubclass(self.through, GenericUUIDTaggedItemBase):

            def uuid_rel_obj_attr(v):
                value = attrgetter("_prefetch_related_val")(v)
                if value is not None and not isinstance(value, uuid.UUID):
                    input_form = "int" if isinstance(value, int) else "hex"
                    value = uuid.UUID(**{input_form: value})
                return value

            rel_obj_attr = uuid_rel_obj_attr
        else:
            rel_obj_attr = attrgetter("_prefetch_related_val")

        return (
            qs,
            rel_obj_attr,
            lambda obj: obj._get_pk_val(),
            False,
            self.prefetch_cache_name,
            False,
        )

    def _lookup_kwargs(self):
        return self.through.lookup_kwargs(self.instance)

    def _remove_prefetched_objects(self):
        prefetch_cache = getattr(self.instance, "_prefetched_objects_cache", None)
        if prefetch_cache:
            prefetch_cache.pop(self.prefetch_cache_name, None)

    def _history_suppressed(self):
        return get_tag_history_options().get("suppress", False)

    def _current_tags(self, using):
        return list(
            self.through.tags_for(self.model, self.instance)
            .using(using)
            .order_by("name", "pk")
        )

    def _serialize_tag(self, tag):
        data = {"id": str(tag.pk), "name": tag.name}
        if hasattr(tag, "slug"):
            data["slug"] = tag.slug
        return data

    def _serialize_tags(self, tags):
        seen_ids = set()
        serialized = []
        for tag in sorted(tags, key=lambda value: (value.name, str(value.pk))):
            tag_data = self._serialize_tag(tag)
            if tag_data["id"] in seen_ids:
                continue
            seen_ids.add(tag_data["id"])
            serialized.append(tag_data)
        return serialized

    def _snapshot_to_tag_model_instances(self, snapshot, using):
        tag_model = self.through.tag_model()
        pk_field = tag_model._meta.pk
        tag_ids = [pk_field.to_python(item["id"]) for item in snapshot]
        tags_by_id = tag_model._default_manager.using(using).in_bulk(tag_ids)
        return [tags_by_id[tag_id] for tag_id in tag_ids if tag_id in tags_by_id]

    def _diff_snapshots(self, left, right):
        left_ids = {item["id"] for item in left}
        right_ids = {item["id"] for item in right}
        return {
            "added": [item for item in right if item["id"] not in left_ids],
            "removed": [item for item in left if item["id"] not in right_ids],
        }

    def _emit_history(self, *, action, affected_tags, tags_before, tags_after, using):
        if self._history_suppressed() or tags_before == tags_after:
            return

        tag_history_changed.send(
            sender=self.through,
            action=action,
            instance=self.instance,
            manager=self,
            affected_tags=affected_tags,
            tags_before=tags_before,
            tags_after=tags_after,
            using=using,
        )

    @require_instance_manager
    def add(self, *tags, through_defaults=None, tag_kwargs=None, **kwargs):
        self._remove_prefetched_objects()
        if tag_kwargs is None:
            tag_kwargs = {}
        db = router.db_for_write(self.through, instance=self.instance)

        current_tags = self._current_tags(db)
        current_tag_ids = {tag.pk for tag in current_tags}
        tags_before = self._serialize_tags(current_tags)
        tag_objs = self._to_tag_model_instances(tags, tag_kwargs)
        added_tags = [tag for tag in tag_objs if tag.pk not in current_tag_ids]
        new_ids = {tag.pk for tag in added_tags}

        signals.m2m_changed.send(
            sender=self.through,
            action="pre_add",
            instance=self.instance,
            reverse=False,
            model=self.through.tag_model(),
            pk_set=new_ids,
            using=db,
        )

        if added_tags:
            through_defaults = through_defaults or {}
            lookup_kwargs = self._lookup_kwargs()
            self.through._default_manager.using(db).bulk_create(
                [
                    self.through(tag=tag, **lookup_kwargs, **through_defaults)
                    for tag in added_tags
                ],
                ignore_conflicts=True,
            )

        signals.m2m_changed.send(
            sender=self.through,
            action="post_add",
            instance=self.instance,
            reverse=False,
            model=self.through.tag_model(),
            pk_set=new_ids,
            using=db,
        )

        self._emit_history(
            action=TagHistory.ACTION_ADDED,
            affected_tags=self._serialize_tags(added_tags),
            tags_before=tags_before,
            tags_after=self._serialize_tags(current_tags + added_tags),
            using=db,
        )

    def _to_tag_model_instances(self, tags, tag_kwargs):
        """
        Takes an iterable containing either strings, tag objects, or a mixture
        of both and returns a list of tag objects while preserving order.
        """
        db = router.db_for_write(self.through, instance=self.instance)

        case_insensitive = getattr(settings, "TAGGIT_CASE_INSENSITIVE", False)
        manager = self.through.tag_model()._default_manager.using(db)

        # tags can be instances of our through models, or strings

        tag_strs = [tag for tag in tags if isinstance(tag, str)]
        # This map from tag names to tags lets us handle deduplication
        # without doing extra queries along the way, all while relying on
        # data we were going to pull out of the database anyways
        # existing_tags_for_str[tag_name] = tag
        existing_tags_for_str = {}
        # we are going to first try and lookup existing tags (in a single query)
        if case_insensitive:
            # Some databases can do case-insensitive comparison with IN, which
            # would be faster, but we can't rely on it or easily detect it
            existing = []
            tags_to_create = []
            for name in tag_strs:
                try:
                    tag = manager.get(name__iexact=name, **tag_kwargs)
                    existing_tags_for_str[name] = tag
                except self.through.tag_model().DoesNotExist:
                    tags_to_create.append(name)
                except MultipleObjectsReturned:
                    tag = (
                        manager.filter(name__iexact=name, **tag_kwargs)
                        .order_by("pk")
                        .first()
                    )
                    existing_tags_for_str[name] = tag
        else:
            # Django is smart enough to not actually query if tag_strs is empty
            # but importantly, this is a single query for all potential tags
            existing = manager.filter(name__in=tag_strs, **tag_kwargs)
            # we're going to end up doing this query anyways, so here is fine
            for t in existing:
                existing_tags_for_str[t.name] = t

        result = []
        # this set is used for deduplicating tags
        seen_tags = set()
        for t in tags:
            if isinstance(t, self.through.tag_model()):
                if t not in seen_tags:
                    seen_tags.add(t)
                    result.append(t)
            elif isinstance(t, str):
                # we are using a string, so either the tag exists (and we have the lookup)
                # or we need to create the value

                existing_tag = existing_tags_for_str.get(t, None)
                if existing_tag is None:
                    # we need to create a tag
                    # (we use get_or_create to handle potential races)
                    if case_insensitive:
                        lookup = {"name__iexact": t, **tag_kwargs}
                    else:
                        lookup = {"name": t, **tag_kwargs}
                    existing_tag, _ = manager.get_or_create(
                        **lookup, defaults={"name": t}
                    )
                # we now have an existing tag for this string

                # confirm if we've seen it or not (this is where case insensitivity comes
                # into play)
                if existing_tag not in seen_tags:
                    seen_tags.add(existing_tag)
                    result.append(existing_tag)
            else:
                raise ValueError(
                    "Cannot add {} ({}). Expected {} or str.".format(
                        t, type(t), type(self.through.tag_model())
                    )
                )

        return result

    @require_instance_manager
    def names(self):
        return self.get_queryset().values_list("name", flat=True)

    @require_instance_manager
    def slugs(self):
        return self.get_queryset().values_list("slug", flat=True)

    @require_instance_manager
    def set(self, tags, *, through_defaults=None, **kwargs):
        """
        Set the object's tags to the given n tags. If the clear kwarg is True
        then all existing tags are removed (using `.clear()`) and the new tags
        added. Otherwise, only those tags that are not present in the args are
        removed and any new tags added.

        Any kwarg apart from 'clear' will be passed when adding tags.

        """
        db = router.db_for_write(self.through, instance=self.instance)

        clear = kwargs.pop("clear", False)
        tag_kwargs = kwargs.pop("tag_kwargs", {})
        current_tags = self._current_tags(db)
        tags_before = self._serialize_tags(current_tags)
        current_tag_ids = {tag.pk for tag in current_tags}
        objs = self._to_tag_model_instances(tags, tag_kwargs)
        new_tag_ids = {tag.pk for tag in objs}
        add_objs = [tag for tag in objs if tag.pk not in current_tag_ids]
        remove_objs = [tag for tag in current_tags if tag.pk not in new_tag_ids]
        tags_after = self._serialize_tags(objs)
        diff = self._diff_snapshots(tags_before, tags_after)

        with tag_history_context(suppress=True):
            if clear:
                self.clear()
                self.add(*objs, through_defaults=through_defaults, **kwargs)
            else:
                self.remove(*remove_objs)
                self.add(*add_objs, through_defaults=through_defaults, **kwargs)

        self._emit_history(
            action=TagHistory.ACTION_SET,
            affected_tags=diff["added"] + diff["removed"],
            tags_before=tags_before,
            tags_after=tags_after,
            using=db,
        )

    @require_instance_manager
    def remove(self, *tags):
        if not tags:
            return

        self._remove_prefetched_objects()
        db = router.db_for_write(self.through, instance=self.instance)
        current_tags = self._current_tags(db)
        tags_before = self._serialize_tags(current_tags)
        tag_names = {tag for tag in tags if isinstance(tag, str)}
        tag_ids = {
            tag.pk for tag in tags if isinstance(tag, self.through.tag_model())
        }
        invalid_tags = [
            tag
            for tag in tags
            if not isinstance(tag, str) and not isinstance(tag, self.through.tag_model())
        ]
        if invalid_tags:
            invalid_tag = invalid_tags[0]
            raise ValueError(
                "Cannot remove {} ({}). Expected {} or str.".format(
                    invalid_tag,
                    type(invalid_tag),
                    type(self.through.tag_model()),
                )
            )

        removed_tags = [
            tag for tag in current_tags if tag.name in tag_names or tag.pk in tag_ids
        ]
        old_ids = {tag.pk for tag in removed_tags}
        qs = self.through._default_manager.using(db).filter(**self._lookup_kwargs())
        if old_ids:
            qs = qs.filter(tag_id__in=old_ids)
        else:
            qs = qs.none()

        signals.m2m_changed.send(
            sender=self.through,
            action="pre_remove",
            instance=self.instance,
            reverse=False,
            model=self.through.tag_model(),
            pk_set=old_ids,
            using=db,
        )
        qs.delete()
        signals.m2m_changed.send(
            sender=self.through,
            action="post_remove",
            instance=self.instance,
            reverse=False,
            model=self.through.tag_model(),
            pk_set=old_ids,
            using=db,
        )

        self._emit_history(
            action=TagHistory.ACTION_REMOVED,
            affected_tags=self._serialize_tags(removed_tags),
            tags_before=tags_before,
            tags_after=self._serialize_tags(
                [tag for tag in current_tags if tag.pk not in old_ids]
            ),
            using=db,
        )

    @require_instance_manager
    def clear(self):
        self._remove_prefetched_objects()
        db = router.db_for_write(self.through, instance=self.instance)
        current_tags = self._current_tags(db)
        tags_before = self._serialize_tags(current_tags)

        signals.m2m_changed.send(
            sender=self.through,
            action="pre_clear",
            instance=self.instance,
            reverse=False,
            model=self.through.tag_model(),
            pk_set=None,
            using=db,
        )

        self.through._default_manager.using(db).filter(**self._lookup_kwargs()).delete()

        signals.m2m_changed.send(
            sender=self.through,
            action="post_clear",
            instance=self.instance,
            reverse=False,
            model=self.through.tag_model(),
            pk_set=None,
            using=db,
        )

        self._emit_history(
            action=TagHistory.ACTION_CLEARED,
            affected_tags=tags_before,
            tags_before=tags_before,
            tags_after=[],
            using=db,
        )

    @require_instance_manager
    def history(self, *, page=None, per_page=50, start=None, end=None):
        db = router.db_for_read(TagHistory, instance=self.instance)
        queryset = TagHistory.objects.using(db).for_instance(self.instance)
        queryset = queryset.within_range(start=start, end=end)
        if page is None:
            return queryset
        return Paginator(queryset, per_page).get_page(page)

    @require_instance_manager
    def undo(self, step=1):
        if step < 1:
            raise ValueError("step must be greater than or equal to 1")

        histories = list(self.history()[:step])
        if len(histories) < step:
            raise ValueError("Cannot undo more tag history entries than exist")

        db = router.db_for_write(self.through, instance=self.instance)
        current_snapshot = self._serialize_tags(self._current_tags(db))
        target_snapshot = histories[-1].tags_before
        target_tags = self._snapshot_to_tag_model_instances(target_snapshot, db)
        diff = self._diff_snapshots(current_snapshot, target_snapshot)

        with tag_history_context(suppress=True):
            self.set(target_tags)

        self._emit_history(
            action=TagHistory.ACTION_UNDO,
            affected_tags=diff["added"] + diff["removed"],
            tags_before=current_snapshot,
            tags_after=target_snapshot,
            using=db,
        )
        return self.get_queryset()

    @require_instance_manager
    def diff(self, history_id1, history_id2):
        queryset = self.history().filter(pk__in=[history_id1, history_id2])
        histories = {history.pk: history for history in queryset}
        if history_id1 not in histories or history_id2 not in histories:
            raise TagHistory.DoesNotExist("One or more tag history entries do not exist")

        history1 = histories[history_id1]
        history2 = histories[history_id2]
        diff = self._diff_snapshots(history1.tags_after, history2.tags_after)
        return {
            "from_history_id": history_id1,
            "to_history_id": history_id2,
            "added": diff["added"],
            "removed": diff["removed"],
        }

    def most_common(self, min_count=None, extra_filters=None):
        queryset = (
            self.get_queryset(extra_filters)
            .annotate(num_times=models.Count(self.through.tag_relname()))
            .order_by("-num_times")
        )
        if min_count:
            queryset = queryset.filter(num_times__gte=min_count)

        return queryset

    @require_instance_manager
    def similar_objects(self):
        lookup_kwargs = self._lookup_kwargs()
        lookup_keys = sorted(lookup_kwargs)
        qs = self.through.objects.values(*lookup_kwargs.keys())
        qs = qs.annotate(n=models.Count("pk"))
        qs = qs.exclude(**lookup_kwargs)
        qs = qs.filter(tag__in=self.all())
        qs = qs.order_by("-n")

        # TODO: This all feels like a bit of a hack.
        items = {}
        if len(lookup_keys) == 1:
            # Can we do this without a second query by using a select_related()
            # somehow?
            f = self.through._meta.get_field(lookup_keys[0])
            remote_field = f.remote_field
            rel_model = remote_field.model
            objs = rel_model._default_manager.filter(
                **{
                    "%s__in"
                    % remote_field.field_name: [r["content_object"] for r in qs]
                }
            )
            actual_remote_field_name = f.target_field.get_attname()
            for obj in objs:
                items[(getattr(obj, actual_remote_field_name),)] = obj
        else:
            preload = {}
            for result in qs:
                preload.setdefault(result["content_type"], set())
                preload[result["content_type"]].add(result["object_id"])

            for ct, obj_ids in preload.items():
                ct = ContentType.objects.get_for_id(ct)
                for obj in ct.model_class()._default_manager.filter(pk__in=obj_ids):
                    items[(ct.pk, obj.pk)] = obj

        results = []
        for result in qs:
            obj = items[tuple(result[k] for k in lookup_keys)]
            obj.similar_tags = result["n"]
            results.append(obj)
        return results


class TaggableManager(RelatedField):
    # Field flags
    many_to_many = True
    many_to_one = False
    one_to_many = False
    one_to_one = False

    _related_name_counter = 0

    def __init__(
        self,
        verbose_name=_("Tags"),
        help_text=_("A comma-separated list of tags."),
        through=None,
        blank=False,
        related_name=None,
        to=None,
        ordering=None,
        manager=_TaggableManager,
    ):
        self.through = through or TaggedItem

        rel = ManyToManyRel(self, to, related_name=related_name, through=self.through)

        super().__init__(
            verbose_name=verbose_name,
            help_text=help_text,
            blank=blank,
            null=True,
            serialize=False,
            rel=rel,
        )

        self.ordering = ordering
        self.swappable = False
        self.manager = manager

    def __get__(self, instance, model):
        if instance is not None and instance.pk is None:
            raise ValueError(
                "%s objects need to have a primary key value "
                "before you can access their tags." % model.__name__
            )
        return self.manager(
            through=self.through,
            model=model,
            instance=instance,
            prefetch_cache_name=self.name,
            ordering=self.ordering,
        )

    def deconstruct(self):
        """
        Deconstruct the object, used with migrations.
        """
        name, path, args, kwargs = super().deconstruct()
        # Remove forced kwargs.
        for kwarg in ("serialize", "null"):
            del kwargs[kwarg]
        # Add arguments related to relations.
        # Ref: https://github.com/jazzband/django-taggit/issues/206#issuecomment-37578676
        rel = self.remote_field
        if isinstance(rel.through, str):
            kwargs["through"] = rel.through
        elif not rel.through._meta.auto_created:
            kwargs["through"] = "{}.{}".format(
                rel.through._meta.app_label, rel.through._meta.object_name
            )

        related_model = rel.model
        if isinstance(related_model, str):
            kwargs["to"] = related_model
        else:
            kwargs["to"] = "{}.{}".format(
                related_model._meta.app_label, related_model._meta.object_name
            )

        return name, path, args, kwargs

    def contribute_to_class(self, cls, name):
        self.set_attributes_from_name(name)
        self.model = cls
        self.opts = cls._meta

        cls._meta.add_field(self)
        setattr(cls, name, self)
        if not cls._meta.abstract:
            if isinstance(self.remote_field.model, str):

                def resolve_related_class(cls, model, field):
                    field.remote_field.model = model

                lazy_related_operation(
                    resolve_related_class, cls, self.remote_field.model, field=self
                )
            if isinstance(self.through, str):

                def resolve_related_class(cls, model, field):
                    self.through = model
                    self.remote_field.through = model
                    self.post_through_setup(cls)

                lazy_related_operation(
                    resolve_related_class, cls, self.through, field=self
                )
            else:
                self.post_through_setup(cls)

    def get_internal_type(self):
        return "ManyToManyField"

    def post_through_setup(self, cls):
        self.use_gfk = self.through is None or issubclass(
            self.through, CommonGenericTaggedItemBase
        )

        if not self.remote_field.model:
            self.remote_field.model = self.through._meta.get_field(
                "tag"
            ).remote_field.model

        if self.use_gfk:
            tagged_items = GenericRelation(self.through)
            tagged_items.contribute_to_class(cls, "tagged_items")

        for rel in cls._meta.local_many_to_many:
            if rel == self or not isinstance(rel, TaggableManager):
                continue
            if rel.through == self.through:
                raise ValueError(
                    "You can't have two TaggableManagers with the"
                    " same through model."
                )

    def save_form_data(self, instance, value):
        getattr(instance, self.name).set(value)

    def formfield(self, form_class=TagField, **kwargs):
        defaults = {
            "label": capfirst(self.verbose_name),
            "help_text": self.help_text,
            "required": not self.blank,
        }
        defaults.update(kwargs)
        return form_class(**defaults)

    def value_from_object(self, obj):
        if obj.pk is None:
            return []
        qs = self.through.objects.select_related("tag").filter(
            **self.through.lookup_kwargs(obj)
        )
        return [ti.tag for ti in qs]

    def m2m_reverse_name(self):
        return self.through._meta.get_field("tag").column

    def m2m_reverse_field_name(self):
        return self.through._meta.get_field("tag").name

    def m2m_target_field_name(self):
        return self.model._meta.pk.name

    def m2m_reverse_target_field_name(self):
        return self.remote_field.model._meta.pk.name

    def m2m_column_name(self):
        if self.use_gfk:
            return self.through._meta.private_fields[0].fk_field
        return self.through._meta.get_field("content_object").column

    def m2m_db_table(self):
        return self.through._meta.db_table

    def bulk_related_objects(self, new_objs, using):
        return []

    def _get_mm_case_path_info(self, direct=False, filtered_relation=None):
        pathinfos = []
        linkfield1 = self.through._meta.get_field("content_object")
        linkfield2 = self.through._meta.get_field(self.m2m_reverse_field_name())
        if not filtered_relation:
            # Django >= 4.1 provides cached path_infos and reverse_path_infos properties
            # to use in preference to get_path_info / get_reverse_path_info when not
            # passing a filtered_relation
            if direct:
                join1infos = linkfield1.reverse_path_infos
                join2infos = linkfield2.path_infos
            else:
                join1infos = linkfield2.reverse_path_infos
                join2infos = linkfield1.path_infos
        else:
            if direct:
                join1infos = linkfield1.get_reverse_path_info(
                    filtered_relation=filtered_relation
                )
                join2infos = linkfield2.get_path_info(
                    filtered_relation=filtered_relation
                )
            else:
                join1infos = linkfield2.get_reverse_path_info(
                    filtered_relation=filtered_relation
                )
                join2infos = linkfield1.get_path_info(
                    filtered_relation=filtered_relation
                )
        pathinfos.extend(join1infos)
        pathinfos.extend(join2infos)
        return pathinfos

    def _get_gfk_case_path_info(self, direct=False, filtered_relation=None):
        pathinfos = []
        from_field = self.model._meta.pk
        opts = self.through._meta
        linkfield = self.through._meta.get_field(self.m2m_reverse_field_name())
        if direct:
            join1infos = [
                PathInfo(
                    self.model._meta,
                    opts,
                    [from_field],
                    self.remote_field,
                    True,
                    False,
                    filtered_relation,
                )
            ]
            if not filtered_relation:
                join2infos = linkfield.path_infos
            else:
                join2infos = linkfield.get_path_info(
                    filtered_relation=filtered_relation
                )
        else:
            if not filtered_relation:
                join1infos = linkfield.reverse_path_infos
            else:
                join1infos = linkfield.get_reverse_path_info(
                    filtered_relation=filtered_relation
                )
            join2infos = [
                PathInfo(
                    opts,
                    self.model._meta,
                    [from_field],
                    self,
                    True,
                    False,
                    filtered_relation,
                )
            ]
        pathinfos.extend(join1infos)
        pathinfos.extend(join2infos)
        return pathinfos

    def get_path_info(self, filtered_relation=None):
        if self.use_gfk:
            return self._get_gfk_case_path_info(
                direct=True, filtered_relation=filtered_relation
            )
        else:
            return self._get_mm_case_path_info(
                direct=True, filtered_relation=filtered_relation
            )

    @cached_property
    def path_infos(self):
        return self.get_path_info()

    def get_reverse_path_info(self, filtered_relation=None):
        if self.use_gfk:
            return self._get_gfk_case_path_info(
                direct=False, filtered_relation=filtered_relation
            )
        else:
            return self._get_mm_case_path_info(
                direct=False, filtered_relation=filtered_relation
            )

    @cached_property
    def reverse_path_infos(self):
        return self.get_reverse_path_info()

    def get_joining_columns(self, reverse_join=False):
        # RemovedInDjango60Warning
        # https://github.com/django/django/commit/8b1ff0da4b162e87edebd94e61f2cd153e9e159d
        if reverse_join:
            return ((self.model._meta.pk.column, "object_id"),)
        else:
            return (("object_id", self.model._meta.pk.column),)

    def get_joining_fields(self, reverse_join=False):
        if reverse_join:
            return (
                (
                    self.model._meta.pk,
                    self.remote_field.through._meta.get_field("object_id"),
                ),
            )
        else:
            return (
                (
                    self.remote_field.through._meta.get_field("object_id"),
                    self.model._meta.pk,
                ),
            )

    def get_extra_restriction(self, alias, related_alias):
        extra_col = self.through._meta.get_field("content_type").column
        content_type_ids = [
            ContentType.objects.get_for_model(subclass).pk
            for subclass in _get_subclasses(self.model)
        ]
        return ExtraJoinRestriction(related_alias, extra_col, content_type_ids)

    def get_reverse_joining_columns(self):
        # RemovedInDjango60Warning
        # https://github.com/django/django/commit/8b1ff0da4b162e87edebd94e61f2cd153e9e159d
        return self.get_joining_columns(reverse_join=True)

    def get_reverse_joining_fields(self):
        return self.get_joining_fields(reverse_join=True)

    @property
    def related_fields(self):
        return [(self.through._meta.get_field("object_id"), self.model._meta.pk)]

    @property
    def foreign_related_fields(self):
        return [self.related_fields[0][1]]


def _get_subclasses(model):
    subclasses = [model]
    for field in model._meta.get_fields():
        if isinstance(field, OneToOneRel) and getattr(
            field.field.remote_field, "parent_link", None
        ):
            subclasses.extend(_get_subclasses(field.related_model))
    return subclasses
