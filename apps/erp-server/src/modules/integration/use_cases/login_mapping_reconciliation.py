"""Read-only check: login-app FeishuIdentity rows versus the linked person's mapping.

Until FeishuIdentity is retired, the same identifiers live in both tables. This reports
how far they drift apart. It returns counts and internal person IDs only.
"""

from collections import Counter

from django.conf import settings

from modules.iam.models import FeishuIdentity, UserPersonLink

from ..models import FeishuPersonMapping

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

    identities = FeishuIdentity.objects.filter(app_id=app_id).values(
        "user_id", "tenant_key", "open_id", "feishu_user_id", "union_id", "employee_no", "is_active"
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
    differences = {key: value for key, value in counts.items() if key.endswith("_differs")}
    return {
        "login_app_configured": True,
        "counts": dict(sorted(counts.items())),
        "consistent": not differences,
        "sample_person_ids": {key: value for key, value in sorted(samples.items()) if value},
    }
