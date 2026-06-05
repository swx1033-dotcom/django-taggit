from django.core.management.base import BaseCommand
from taggit.models import Tag, TaggedItem
from taggit.elasticsearch import ElasticsearchBackend
from elasticsearch.helpers import bulk
from django.contrib.contenttypes.models import ContentType
import logging

logger = logging.getLogger(__name__)

class Command(BaseCommand):
    help = 'Rebuilds the Elasticsearch index for django-taggit.'

    def handle(self, *args, **options):
        self.stdout.write("Initializing Elasticsearch backend...")
        backend = ElasticsearchBackend()
        
        self.stdout.write("Setting up indices...")
        backend.setup_indices()

        # 1. Bulk index Tags
        self.stdout.write("Bulk indexing tags...")
        tags = Tag.objects.all()
        tag_actions = [
            {
                "_index": backend.tags_index,
                "_id": tag.id,
                "_source": {
                    "id": tag.id,
                    "name": tag.name,
                    "slug": tag.slug,
                }
            }
            for tag in tags
        ]
        if tag_actions:
            success, _ = bulk(backend.es, tag_actions)
            self.stdout.write(self.style.SUCCESS(f"Successfully indexed {success} tags."))
        else:
            self.stdout.write("No tags to index.")

        # 2. Bulk index TaggedItems (Grouped by content_type and object_id)
        self.stdout.write("Bulk indexing tagged items...")
        
        # To avoid N+1 queries or memory issues, we can fetch all tagged items, 
        # or process them in chunks. For simplicity in design, we process all items.
        # Group tags by (content_type_id, object_id)
        items_map = {}
        for item in TaggedItem.objects.select_related('tag').iterator(chunk_size=1000):
            key = (item.content_type_id, item.object_id)
            if key not in items_map:
                items_map[key] = []
            items_map[key].append(item.tag.name)

        content_types = {ct.id: ct for ct in ContentType.objects.all()}
        
        item_actions = []
        for (ct_id, obj_id), tag_names in items_map.items():
            ct = content_types.get(ct_id)
            if not ct:
                continue
            doc_id = f"{ct.app_label}_{ct.model}_{obj_id}"
            item_actions.append({
                "_index": backend.items_index,
                "_id": doc_id,
                "_source": {
                    "app_label": ct.app_label,
                    "model_name": ct.model,
                    "object_id": str(obj_id),
                    "tags": tag_names
                }
            })

        if item_actions:
            success, _ = bulk(backend.es, item_actions)
            self.stdout.write(self.style.SUCCESS(f"Successfully indexed {success} tagged item documents."))
        else:
            self.stdout.write("No tagged items to index.")

        self.stdout.write(self.style.SUCCESS("Rebuild index complete."))
