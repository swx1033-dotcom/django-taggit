"""
Model registry for Elasticsearch integration.
Tracks which models should have their tags indexed.
"""

from django.apps import apps

_registered_models = {}


def register_model(model, index_name=None, serializer_class=None):
    """
    Register a model for Elasticsearch indexing.
    
    Args:
        model: Django model class with TaggableManager
        index_name: Optional custom index name. Auto-generated if not provided.
        serializer_class: Optional custom serializer class for indexing data.
    """
    from taggit.elasticsearch_integration.conf import get_index_name
    
    if index_name is None:
        index_name = get_index_name(model._meta.app_label, model._meta.model_name)
    
    _registered_models[model] = {
        "index_name": index_name,
        "serializer_class": serializer_class,
    }


def unregister_model(model):
    """Unregister a model from Elasticsearch indexing."""
    _registered_models.pop(model, None)


def get_registered_models():
    """Get all registered models."""
    return list(_registered_models.keys())


def get_model_config(model):
    """Get configuration for a registered model."""
    return _registered_models.get(model)


def is_registered(model):
    """Check if a model is registered for Elasticsearch indexing."""
    return model in _registered_models


def auto_register_tagged_models():
    """
    Automatically discover and register all models that use TaggableManager.
    Should be called during app initialization.
    """
    for model in apps.get_models():
        for field in model._meta.get_fields():
            if hasattr(field, "through") and hasattr(field, "model"):
                if field.__class__.__name__ == "TaggableManager":
                    register_model(model)
                    break
