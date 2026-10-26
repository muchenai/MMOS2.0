"""Database identity for customer names, including inactive customers."""

from django.db import models
from django.db.models.functions import Lower

from .project_names import NAME_WHITESPACE


def customer_name_key(expression):
    return Lower(models.Func(expression, models.Value(NAME_WHITESPACE), function="BTRIM"))
