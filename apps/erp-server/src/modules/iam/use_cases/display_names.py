"""Name projections for IDs from records already authorized by the calling service.

This is not identity matching or a public directory endpoint. Inactive accounts
remain readable in history; technical usernames are never used as names.
"""

from ..models import User

MISSING_NAME = "姓名未维护"


def user_display_names(user_ids):
    ids = {value for value in user_ids if value is not None}
    names = dict.fromkeys(ids, MISSING_NAME)
    if not ids:
        return names
    for row in User.objects.filter(pk__in=ids).values(
        "id",
        "userpersonlink__person__name",
        "logingrant__display_name",
        "logingrant__employee_no",
        "first_name",
        "last_name",
    ):
        names[row["id"]] = next(
            (
                value.strip()
                for value in (
                    row["userpersonlink__person__name"],
                    row["logingrant__display_name"]
                    if row["logingrant__display_name"] != row["logingrant__employee_no"]
                    else None,
                    f"{row['first_name']} {row['last_name']}",
                )
                if value and value.strip()
            ),
            MISSING_NAME,
        )
    return names


def attach_user_names(rows, *, id_field="actor_id", name_field="actor_name", names=None):
    rows = list(rows)

    def identifier(row):
        return row.get(id_field) if isinstance(row, dict) else getattr(row, id_field)

    if names is None:
        names = user_display_names(identifier(row) for row in rows)
    for row in rows:
        value = identifier(row)
        name = names.get(value, MISSING_NAME) if value is not None else "系统/未认证"
        if isinstance(row, dict):
            row[name_field] = row.get(name_field) or name
        else:
            setattr(row, name_field, name)
    return rows
