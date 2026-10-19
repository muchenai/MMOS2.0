"""Cross-boundary regressions from the final person-link review."""

import pytest

from granular_helpers import grant_operation
from modules.iam.models import FeishuIdentity, PermissionScope, User, UserPersonLink
from modules.integration import services
from modules.integration.models import FeishuPersonMapping, PersonIdentityLinkBatch
from test_person_link_api import ROOT, session_client
from test_person_link_execution import confirm
from test_person_link_preview import case as preview_case  # noqa: F401
from test_person_link_preview import upstream as preview_upstream  # noqa: F401

pytestmark = pytest.mark.django_db


@pytest.fixture
def case(request):
    return request.getfixturevalue("preview_case")


@pytest.fixture
def upstream(request):
    return request.getfixturevalue("preview_upstream")


def anchor(case, **overrides):
    user = User.objects.create(username="anchor-user")
    UserPersonLink.objects.create(user=user, person=case.person, created_by=case.actor)
    fields = dict(
        user=user,
        app_id="granular-tests",
        tenant_key="test-tenant",
        employee_no="E-001",
        open_id="iam-login-open",
        feishu_user_id="stable-one",
    )
    return FeishuIdentity.objects.create(**(fields | overrides))


def preview(case, key="final-preview", profiles=None):
    value = services.create_person_link_preview(
        case.actor, person_ids=[case.person.pk], profiles=profiles or ["hr"], idempotency_key=key
    )
    services.read_person_link_preview(value["id"])
    return PersonIdentityLinkBatch.objects.get(pk=value["id"])


def test_iam_only_anchor_drives_each_app_lookup(case, upstream):
    anchor(case)
    batch = preview(case, profiles=["login", "hr"])
    assert batch.items.get().classification == "READY"
    assert not any(r.url.path.endswith("find_by_department") for r in upstream.calls)
    assert {row["candidate"]["open_id"] for row in batch.items.get().profiles.values()} == {
        "ou_granular-tests",
        "ou_hr-tests",
    }


@pytest.mark.parametrize(
    "change",
    [
        dict(employee_no="WRONG"),
        dict(tenant_key="foreign"),
        dict(is_active=False),
        dict(feishu_user_id=""),
    ],
)
def test_invalid_current_iam_anchor_never_falls_back_to_employee_number(case, upstream, change):
    anchor(case, **change)
    batch = preview(case)
    assert batch.items.get().classification == "BLOCKED"
    assert not upstream.calls


def test_iam_anchor_mismatch_cannot_fall_back(case, upstream):
    anchor(case, feishu_user_id="stable-two")
    batch = preview(case)
    assert batch.items.get().error_code == "EMPLOYEE_NO_MISMATCH"
    assert not any(r.url.path.endswith("find_by_department") for r in upstream.calls)


@pytest.mark.parametrize("phase", ["preview_io", "after_preview", "execution_io"])
def test_iam_anchor_change_invalidates_frozen_source(case, upstream, phase):
    identity = anchor(case)
    for code in ("integration.manage_mapping", "hr.edit_person"):
        grant_operation(case.owner, code)

    def change():
        FeishuIdentity.objects.filter(pk=identity.pk).update(feishu_user_id="changed")

    if phase == "preview_io":
        upstream.during = change
    batch = preview(case)
    if phase == "preview_io":
        assert batch.items.get().error_code == "STALE_PREVIEW"
    elif phase == "after_preview":
        from ninja.errors import HttpError

        change()
        with pytest.raises(HttpError, match="STALE_PREVIEW"):
            confirm(case, batch)
    else:
        confirm(case, batch)
        upstream.during = change
        services.execute_person_link_batch(batch.pk)
        assert batch.items.get().error_code == "STALE_PREVIEW"
    assert not FeishuPersonMapping.objects.exists()


def test_preview_http_strips_technical_evidence_without_fresh_manage_scope(case, upstream):
    batch = preview(case)
    client = session_client(case.actor)
    url = f"{ROOT}/previews/{batch.pk}/items"

    def candidate():
        response = client.get(url)
        assert response.status_code == 200
        return response.json()["items"][0]["profiles"]["hr"]["candidate"]

    ordinary = candidate()
    assert ordinary["name"] == "Alice"
    assert not {"user_id", "open_id", "union_id", "app_id", "tenant_key"} & ordinary.keys()
    assert ordinary.get("technical") is None
    grant_operation(case.owner, "integration.manage_mapping")
    assert candidate()["technical"]["open_id"] == "ou_hr-tests"
    PermissionScope.objects.filter(permission__codename="manage_mapping").delete()
    assert candidate().get("technical") is None
    # Internal evidence remains available for a later authorized confirmation.
    assert batch.items.get().profiles["hr"]["candidate"]["open_id"] == "ou_hr-tests"


@pytest.mark.parametrize("change", ["link", "app", "duplicate", "mapping"])
def test_anchor_link_app_and_ambiguous_stable_identity_fail_closed(
    case, upstream, settings, change
):
    identity = anchor(case)
    if change == "duplicate":
        other = User.objects.create(username="ambiguous-anchor")
        FeishuIdentity.objects.create(
            user=other,
            app_id=identity.app_id,
            tenant_key=identity.tenant_key,
            open_id="other-open",
            employee_no="E-OTHER",
            feishu_user_id="stable-one",
        )
        assert preview(case).items.get().error_code == "IDENTITY_CONFLICT"
        assert not upstream.calls
        return
    if change == "mapping":
        FeishuPersonMapping.objects.create(
            person=case.person,
            tenant=case.tenant,
            app_id="old-directory",
            open_id="old-open",
            user_id="stable-two",
            employee_no_snapshot="E-001",
        )
        assert preview(case).items.get().error_code == "IDENTITY_CONFLICT"
        assert not upstream.calls
        return
    for code in ("integration.manage_mapping", "hr.edit_person"):
        grant_operation(case.owner, code)
    batch = preview(case)
    confirm(case, batch)
    if change == "link":
        upstream.during = lambda: UserPersonLink.objects.filter(person=case.person).delete()
    else:
        # HR-only configuration stays identical while the authoritative login app changes.
        settings.FEISHU_CLIENT_ID = "replacement-login-app"
    services.execute_person_link_batch(batch.pk)
    assert batch.items.get().error_code == (
        "PERMISSION_CHANGED" if change == "app" else "STALE_PREVIEW"
    )
    assert not FeishuPersonMapping.objects.exists()


def test_preview_http_projects_manage_scope_per_person(case, upstream):
    from modules.hr.models import Person

    second = Person.objects.create(company=case.company, name="Other", employee_no="E-002")
    FeishuPersonMapping.objects.create(
        person=second,
        tenant=case.tenant,
        app_id="granular-tests",
        open_id="second-login",
        user_id="stable-two",
        employee_no_snapshot="E-002",
    )
    grant = grant_operation(case.owner, "integration.manage_mapping", "people")
    grant.people.add(case.person)
    value = services.create_person_link_preview(
        case.actor,
        person_ids=[case.person.pk, second.pk],
        profiles=["hr"],
        idempotency_key="partial-scope",
    )
    services.read_person_link_preview(value["id"])
    response = session_client(case.actor).get(f"{ROOT}/previews/{value['id']}/items")
    assert response.status_code == 200
    rows = {r["person_id"]: r for r in response.json()["items"]}
    assert (
        rows[case.person.pk]["profiles"]["hr"]["candidate"]["technical"]["user_id"] == "stable-one"
    )
    candidate = rows[second.pk]["profiles"]["hr"]["candidate"]
    assert candidate["name"] == "Other"
    assert candidate["technical"] is None
    assert "stable-two" not in response.content.decode()


def test_http_unchanged_confirmation_renews_verification_without_mapping_mutation(
    case, upstream, monkeypatch
):
    from datetime import timedelta

    from django.utils import timezone

    from modules.audit.models import BusinessOperation
    from test_person_link_acceptance import fingerprint_models

    for code in ("integration.manage_mapping", "hr.edit_person"):
        grant_operation(case.owner, code)
    mapping = FeishuPersonMapping.objects.create(
        person=case.person,
        tenant=case.tenant,
        app_id="hr-tests",
        open_id="ou_hr-tests",
        user_id="stable-one",
        employee_no_snapshot="E-001",
    )
    client = session_client(case.actor)
    url = f"{ROOT}/people/{case.person.pk}"
    assert client.get(url).json()["links"]["hr"]["state"] == "REVIEW_REQUIRED"
    before = fingerprint_models()
    saved = FeishuPersonMapping.objects.values().get(pk=mapping.pk)
    verified = None
    clock = timezone.now()
    for index in range(2):
        clock += timedelta(seconds=2)
        monkeypatch.setattr(timezone, "now", lambda frozen=clock: frozen)
        response = client.post(
            ROOT + "/previews",
            dict(person_ids=[case.person.pk], profiles=["hr"], idempotency_key=f"verify-{index}"),
            content_type="application/json",
        )
        assert response.status_code == 202
        batch_id = response.json()["id"]
        services.read_person_link_preview(batch_id)
        batch = client.get(f"{ROOT}/previews/{batch_id}").json()
        item = client.get(f"{ROOT}/previews/{batch_id}/items").json()["items"][0]
        assert item["classification"] == "UNCHANGED"
        response = client.post(
            f"{ROOT}/previews/{batch_id}/confirm",
            dict(
                version=batch["version"], item_ids=[item["id"]], idempotency_key=f"confirm-{index}"
            ),
            content_type="application/json",
        )
        assert response.status_code == 202
        services.execute_person_link_batch(batch_id)
        state = client.get(url).json()["links"]["hr"]
        assert state["state"] == "LINKED"
        assert state["verified_at"] != verified
        verified = state["verified_at"]
        assert FeishuPersonMapping.objects.values().get(pk=mapping.pk) == saved
    assert not BusinessOperation.objects.filter(action="feishu_mapping.saved").exists()
    assert BusinessOperation.objects.filter(action="person_identity_link.applied").count() == 2
    assert fingerprint_models() == before
