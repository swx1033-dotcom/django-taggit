# Django-Taggit History Feature

This document describes the new tag history functionality added to django-taggit.

## Features

1. **Tag History Model**: Records all tag changes with timestamp, action, user, and affected tags
2. **Automatic History Recording**: Uses Django signals to record changes on add/remove/clear/set
3. **History API**: `obj.tags.history()` - retrieves tag history with pagination and date filtering
4. **Undo Feature**: `obj.tags.undo(step=N)` - reverts last N tag changes
5. **Diff Feature**: `obj.tags.diff(history_id1, history_id2)` - compares two tag states
6. **Cleanup Command**: `python manage.py cleanup_tag_history --keep-days=90` - removes old records
7. **Admin Integration**: TagHistory model registered in Django admin

## Setup

1. Add `taggit` to your `INSTALLED_APPS` (should already be there)
2. Run migrations to create the TagHistory table:
   ```bash
   python manage.py makemigrations taggit
   python manage.py migrate
   ```

## Usage Examples

### Basic Tag Operations (with user tracking)
```python
# Adding tags
my_object.tags.add("django", "python", user=request.user)

# Removing tags
my_object.tags.remove("python", user=request.user)

# Setting tags
my_object.tags.set(["django", "web"], user=request.user)

# Clearing tags
my_object.tags.clear(user=request.user)
```

### History API
```python
# Get all history for an object
history = my_object.tags.history()

# Get paginated history
page = my_object.tags.history(page=1, per_page=20)

# Get history within date range
from datetime import datetime, timedelta
start_date = datetime.now() - timedelta(days=7)
history = my_object.tags.history(start=start_date)
```

### Undo Feature
```python
# Undo last change
undone = my_object.tags.undo(step=1, user=request.user)

# Undo last 3 changes
undone = my_object.tags.undo(step=3, user=request.user)
```

### Diff Feature
```python
# Get diff between two history entries
history1 = my_object.tags.history().first()
history2 = my_object.tags.history().last()
diff = my_object.tags.diff(history1=history1, history2=history2)

# Or by ID
diff = my_object.tags.diff(history_id1=1, history_id2=5)

# Result format: {'added': ['tag1', 'tag2'], 'removed': ['tag3']}
```

### Cleanup Command
```bash
# Remove records older than 90 days (default)
python manage.py cleanup_tag_history

# Remove records older than 30 days
python manage.py cleanup_tag_history --keep-days=30

# Dry run to see what would be deleted
python manage.py cleanup_tag_history --keep-days=90 --dry-run
```

## Model Reference: TagHistory

| Field | Type | Description |
|-------|------|-------------|
| `timestamp` | DateTime | When the change occurred |
| `action` | CharField | Action type: added/removed/cleared/set |
| `user` | ForeignKey | User who made the change (optional) |
| `content_type` | ForeignKey | Content type of the tagged object |
| `object_id` | CharField | ID of the tagged object |
| `tags` | JSONField | List of tags affected by the action |
| `previous_tags` | JSONField | Tags before the change |
| `next_tags` | JSONField | Tags after the change |

## Performance Considerations

- Uses Django's bulk operations for cleanup
- TagHistory table has indexes on common query fields
- History API supports pagination for large datasets
