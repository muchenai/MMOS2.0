"""Database identity for customer names, including inactive customers."""

from django.db import models
from django.db.models.functions import Lower, Upper

from .project_names import NAME_WHITESPACE


def customer_name_key(expression):
    return Lower(models.Func(expression, models.Value(NAME_WHITESPACE), function="BTRIM"))


def company_taxpayer_key(expression):
    """Normalize copied surrounding whitespace without changing the stored tax text."""
    return Upper(models.Func(expression, models.Value(NAME_WHITESPACE), function="BTRIM"))
