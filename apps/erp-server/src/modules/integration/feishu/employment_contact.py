"""按已映射 open_id 读取账号状态；缺失结果不等于离职。"""

from time import monotonic, sleep

import httpx

from .oauth_client import TENANT_TOKEN_URL, FeishuError, identifier, object_field

STATUS_FLAGS = ("is_activated", "is_frozen", "is_resigned", "is_exited", "is_unjoin")


def _read(adapter, client, method, url, **kwargs):
    for attempt in range(3):
        try:
            return adapter._json(client, method, url, **kwargs)
        except FeishuError as error:
            if str(error) != "feishu_unavailable" or attempt == 2:
                raise
            sleep(attempt + 1)


def fetch_employment_states(adapter, open_ids):
    if (
        not isinstance(open_ids, list)
        or any(
            not isinstance(value, str)
            or not value.startswith("ou_")
            or any(c.isspace() for c in value)
            for value in open_ids
        )
        or len(open_ids) != len(set(open_ids))
    ):
        raise FeishuError("identity_conflict")
    if not open_ids:
        return {}
    adapter.app.require_credentials()
    result = {}
    started = monotonic()
    with httpx.Client(timeout=20, follow_redirects=False, transport=adapter.transport) as client:
        token = _read(
            adapter,
            client,
            "POST",
            TENANT_TOKEN_URL,
            json={
                "app_id": adapter.app.app_id,
                "app_secret": adapter.app.app_secret,
            },
        )
        headers = {"Authorization": f"Bearer {identifier(token, 'tenant_access_token', 4096)}"}
        for offset in range(0, len(open_ids), 50):
            if monotonic() - started > 120:
                raise FeishuError("employment_read_expired")
            requested = open_ids[offset : offset + 50]
            body = _read(
                adapter,
                client,
                "GET",
                "https://open.feishu.cn/open-apis/contact/v3/users/batch",
                headers=headers,
                params={"user_id_type": "open_id", "user_ids": requested},
            )
            rows = object_field(body, "data").get("items")
            if not isinstance(rows, list):
                raise FeishuError("snapshot_incomplete")
            for row in rows:
                if not isinstance(row, dict):
                    raise FeishuError("upstream_invalid")
                open_id = identifier(row, "open_id")
                if open_id not in requested or open_id in result:
                    raise FeishuError("identity_conflict")
                status = row.get("status")
                if not isinstance(status, dict) or any(
                    type(status.get(k)) is not bool for k in STATUS_FLAGS
                ):
                    raise FeishuError("identity_incomplete")
                result[open_id] = {
                    "employee_no": identifier(row, "employee_no", 64),
                    "status": {key: status[key] for key in STATUS_FLAGS},
                }
    return result
