"""外部快照完整性及字段白名单；不读写业务数据库。"""

from ..feishu.oauth_client import FeishuError


def validate_snapshot(snapshot):
    if (
        not isinstance(snapshot, dict)
        or not isinstance(snapshot.get("scope"), dict)
        or snapshot["scope"].get("complete") is not True
    ):
        raise FeishuError("snapshot_incomplete")
    users, departments = snapshot.get("users"), snapshot.get("departments")
    if not isinstance(users, list) or not isinstance(departments, list):
        raise FeishuError("snapshot_incomplete")
    for rows, fields in [
        (users, ("open_id", "name", "employee_no", "status", "job_title")),
        (departments, ("external_id", "name", "parent_external_id")),
    ]:
        for row in rows:
            if not isinstance(row, dict) or any(
                not isinstance(row.get(field), str) for field in fields
            ):
                raise FeishuError("upstream_invalid")
            if any(len(row[field]) > (64 if field == "employee_no" else 128) for field in fields):
                raise FeishuError("upstream_invalid")
        key = fields[0]
        if any(not row[key] or any(c.isspace() for c in row[key]) for row in rows) or len(
            {row[key] for row in rows}
        ) != len(rows):
            raise FeishuError("identity_conflict")
    ids = {r["external_id"] for r in departments}
    parents = {r["external_id"]: r["parent_external_id"] for r in departments}
    for start in ids:
        path, cursor = set(), start
        while cursor != "0":
            if cursor in path or cursor not in parents:
                raise FeishuError("snapshot_incomplete")
            path.add(cursor)
            cursor = parents[cursor]
    scoped_ids = {}
    for field in ("user_ids", "department_ids"):
        values = snapshot["scope"].get(field)
        if not isinstance(values, list) or not all(
            isinstance(i, str) and i and len(i) <= 128 and not any(c.isspace() for c in i)
            for i in values
        ):
            raise FeishuError("snapshot_incomplete")
        scoped_ids[field] = sorted(set(values))
    if not set(scoped_ids["user_ids"]) <= {u["open_id"] for u in users}:
        raise FeishuError("snapshot_incomplete")
    for user in users:
        if not isinstance(user.get("department_ids"), list) or not all(
            isinstance(i, str) and i in ids for i in user["department_ids"]
        ):
            raise FeishuError("snapshot_incomplete")
        if user["status"] not in {"ACTIVE", "INACTIVE"}:
            raise FeishuError("upstream_invalid")
        for field in ("user_id", "union_id"):
            if field in user and (not isinstance(user[field], str) or len(user[field]) > 128):
                raise FeishuError("identity_incomplete")
    # 仅保存业务预览需要的白名单；原始响应、手机号、Token 不进入快照。
    return dict(
        scope={"complete": True, **scoped_ids},
        departments=[
            {f: r[f] for f in ("external_id", "name", "parent_external_id")} for r in departments
        ],
        users=[
            {
                f: r[f]
                for f in (
                    "open_id",
                    "name",
                    "employee_no",
                    "status",
                    "job_title",
                    "department_ids",
                    "user_id",
                    "union_id",
                )
                if f in r
            }
            for r in users
        ],
    )
