"""Internal read-only identity evidence; never an account-detail HTTP projection."""

from django.conf import settings

from ..models import FeishuIdentity, UserPersonLink


def person_identity_anchor(person_id, *, employee_no, tenant_key, lock=False):
    """Return the unique current-login-app anchor, or fail closed for a broken link.

    Callers must already authorize Person access. ``lock`` is only used inside a
    caller-owned commit transaction, following the organization structure lock.
    LoginGrant/User activity is deliberately not an HR identity requirement.
    """
    links = UserPersonLink.objects.filter(person_id=person_id)
    if lock:
        links = links.select_for_update()
    link = links.first()
    app_id = settings.FEISHU_CLIENT_ID
    basis = dict(app_id=app_id, tenant_key=tenant_key, link=None, identities=[])
    if link is None:
        return basis | dict(user_id=None, error_code="")
    basis["link"] = dict(id=link.pk, user_id=link.user_id)
    rows = FeishuIdentity.objects.filter(user_id=link.user_id, app_id=app_id).order_by("pk")
    if lock:
        rows = rows.select_for_update()
    evidence = list(
        rows.values("id", "tenant_key", "employee_no", "is_active", "feishu_user_id", "open_id")
    )
    basis["identities"] = evidence
    valid = (
        app_id
        and tenant_key in settings.FEISHU_ALLOWED_TENANT_KEYS
        and len(evidence) == 1
        and evidence[0]["is_active"]
        and evidence[0]["tenant_key"] == tenant_key
        and evidence[0]["employee_no"] == employee_no
        and employee_no
        and evidence[0]["feishu_user_id"]
    )
    if not valid:
        return basis | dict(user_id=None, error_code="IDENTITY_ANCHOR_INVALID")
    stable = evidence[0]["feishu_user_id"]
    if (
        FeishuIdentity.objects.filter(
            app_id=app_id, tenant_key=tenant_key, is_active=True, feishu_user_id=stable
        )
        .exclude(user_id=link.user_id)
        .exists()
    ):
        return basis | dict(user_id=None, error_code="IDENTITY_CONFLICT")
    return basis | dict(user_id=stable, error_code="")
