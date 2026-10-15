"""One database expression for project-name identity."""

from django.db import models
from django.db.models.functions import Lower

# Python str.strip whitespace, frozen for database identity and migrations.
NAME_WHITESPACE = (
    " \t\n\r\v\f\x1c\x1d\x1e\x1f\x85\xa0\u1680\u2000\u2001\u2002\u2003\u2004"
    "\u2005\u2006\u2007\u2008\u2009\u200a\u2028\u2029\u202f\u205f\u3000"
)


def project_name_key(expression):
    return Lower(models.Func(expression, models.Value(NAME_WHITESPACE), function="BTRIM"))
