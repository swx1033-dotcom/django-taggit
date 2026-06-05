"""
Custom signals for django-taggit.
"""

import django.dispatch

# Signal sent when tags are changed
tags_changed = django.dispatch.Signal(
    providing_args=[
        "instance",
        "action",
        "tags",
        "previous_tags",
        "next_tags",
        "user",
    ]
)
