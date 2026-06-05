from contextlib import contextmanager
from contextvars import ContextVar

from django.dispatch import Signal


tag_history_changed = Signal()

_tag_history_options = ContextVar("taggit_history_options", default=None)


def get_tag_history_options():
    return _tag_history_options.get() or {}


@contextmanager
def tag_history_context(**options):
    current_options = {**get_tag_history_options(), **options}
    token = _tag_history_options.set(current_options)
    try:
        yield
    finally:
        _tag_history_options.reset(token)
