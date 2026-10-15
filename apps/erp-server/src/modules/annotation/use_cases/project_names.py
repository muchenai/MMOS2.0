from contextlib import contextmanager

from django.db import IntegrityError, transaction
from django.db.models import Value
from ninja.errors import HttpError

from ..models import Project
from ..project_names import NAME_WHITESPACE, project_name_key

CONFLICT = "项目名称已存在，请使用其他名称"


def validate_project_name(name, *, exclude_id=None):
    name = name.strip(NAME_WHITESPACE)
    if not name:
        raise HttpError(422, "项目名称不能为空")
    matches = Project.objects.alias(name_key=project_name_key("project_name")).filter(
        name_key=project_name_key(Value(name))
    )
    if exclude_id is not None:
        matches = matches.exclude(pk=exclude_id)
    if matches.exists():
        # Do not disclose the identity of projects outside the actor's scope.
        raise HttpError(409, CONFLICT)
    return name


@contextmanager
def project_name_write():
    try:
        with transaction.atomic():
            yield
    except IntegrityError as exc:
        if (
            getattr(getattr(exc.__cause__, "diag", None), "constraint_name", None)
            == "project_name_normalized_uq"
        ):
            raise HttpError(409, CONFLICT) from None
        raise
