"""Read-only check: login-app FeishuIdentity rows versus person mappings.

Until FeishuIdentity is retired, the same identifiers live in both tables. This reports
how far they drift apart, in two passes:
- identity-driven: each active login identity against its linked person's mapping;
- mapping-driven: each login-app mapping through the store's own identity validation,
  so anything the store would refuse to write over (including inactive or unlinked
  identities) is reported too.
It returns counts and internal person IDs only. The mapping-driven pass costs about seven
small read queries per login-app mapping, so it is meant for manual checks, not hot paths.
"""

from collections import Counter

from django.conf import settings

from modules.iam.models import FeishuIdentity, UserPersonLink

from ..models import FeishuPersonMapping
from .person_mapping_store import PersonMappingConflict, validate_person_mapping_identity

# (FeishuIdentity field, FeishuPersonMapping field, compared name)
_EXACT = (("open_id", "open_id", "open_id"), ("employee_no", "employee_no_snapshot", "employee_no"))
_OPTIONAL = (("feishu_user_id", "user_id", "user_id"), ("union_id", "union_id", "union_id"))


def _clean(value):
    return (value or "").strip()


def reconcile_login_mappings(*, sample_limit=20):
    app_id = _clean(getattr(settings, "FEISHU_CLIENT_ID", ""))
    if not app_id:
        return {"login_app_configured": False}
    link_by_user = dict(UserPersonLink.objects.values_list("user_id", "person_id"))
    mappings = {
        (row["tenant__tenant_key"], row["person_id"]): row
        for row in FeishuPersonMapping.objects.filter(app_id=app_id).values(
            "person_id",
            "tenant__tenant_key",
            "open_id",
            "user_id",
            "union_id",
            "employee_no_snapshot",
        )
    }
    counts = Counter()
    samples = {}

    def note(key, person_id):
        counts[key] += 1
        bucket = samples.setdefault(key, [])
        if person_id is not None and len(bucket) < sample_limit:
            bucket.append(person_id)

    identities = (
        FeishuIdentity.objects.filter(app_id=app_id)
        .order_by("pk")
        .values(
            "user_id",
            "tenant_key",
            "open_id",
            "feishu_user_id",
            "union_id",
            "employee_no",
            "is_active",
        )
    )
    for identity in identities:
        if not identity["is_active"]:
            counts["inactive_identities"] += 1
            continue
        counts["active_identities"] += 1
        person_id = link_by_user.get(identity["user_id"])
        if person_id is None:
            note("identity_without_person_link", None)
            continue
        mapping = mappings.get((identity["tenant_key"], person_id))
        if mapping is None:
            note("linked_without_login_mapping", person_id)
            continue
        counts["paired"] += 1
        for identity_field, mapping_field, name in _EXACT:
            if _clean(identity[identity_field]) != _clean(mapping[mapping_field]):
                note(f"{name}_differs", person_id)
        for identity_field, mapping_field, name in _OPTIONAL:
            left, right = _clean(identity[identity_field]), _clean(mapping[mapping_field])
            if left and right and left != right:
                note(f"{name}_differs", person_id)
            elif left and not right:
                note(f"{name}_missing_on_mapping", person_id)
            elif right and not left:
                note(f"{name}_missing_on_identity", person_id)
    # A mapping row carries app_id and tenant, so it can stand in for the sync config.
    login_mappings = (
        FeishuPersonMapping.objects.filter(app_id=app_id)
        .select_related("tenant", "person")
        .order_by("pk")
    )
    for row in login_mappings:
        counts["login_mappings"] += 1
        data = {"open_id": row.open_id, "user_id": row.user_id, "union_id": row.union_id}
        try:
            validate_person_mapping_identity(row, row.person, data)
        except PersonMappingConflict as exc:
            note(f"store_rejects_{exc.code}", row.person_id)
    inconsistent = [
        key for key in counts if key.endswith("_differs") or key.startswith("store_rejects_")
    ]
    return {
        "login_app_configured": True,
        "counts": dict(sorted(counts.items())),
        "consistent": not inconsistent,
        "sample_person_ids": {key: value for key, value in sorted(samples.items()) if value},
    }
