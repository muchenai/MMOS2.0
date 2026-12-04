from dataclasses import replace

import pytest

from modules.integration.feishu.approval_client import ApprovalInstanceDetail
from modules.integration.feishu.approval_field_mapping import MAPPINGS


def instance(kind="PROBATION_CONVERSION", controls=None):
    return ApprovalInstanceDetail(
        instance_code="synthetic-instance",
        approval_code=MAPPINGS[kind].approval_code,
        status="APPROVED",
        reverted=False,
        initiator_open_id="ou_delegate",
        controls=tuple(controls or []),
    )


def employee(**values):
    return {
        "id": MAPPINGS["PROBATION_CONVERSION"].fields["applicant"],
        "type": "contact",
        "value": ["subject-user"],
        "open_ids": ["ou_subject"],
        **values,
    }


def resolve(detail):
    from modules.integration.feishu.approval_subject import resolve_approval_subject

    return resolve_approval_subject(detail)


def test_probation_targets_explicit_employee_not_delegate():
    subject = resolve(instance(controls=[employee()]))
    assert subject.open_id == "ou_subject"
    assert subject.user_id == "subject-user"
    assert subject.source == "FORM_CONTACT"
    assert subject.widget_id == employee()["id"]


@pytest.mark.parametrize(
    "controls",
    [
        [],
        [employee(open_ids=[])],
        [employee(open_ids=["ou_one", "ou_two"], value=["one", "two"])],
        [employee(open_ids=["ou_subject"], value=["one", "two"])],
        [employee(open_ids="ou_subject")],
        [employee(open_ids=["张三"])],
        [employee(open_ids=["on_union"])],
        [employee(type="input")],
        [employee(), employee()],
        [employee(id="unconfigured-widget")],
    ],
)
def test_missing_ambiguous_or_wrong_type_subject_has_no_initiator_fallback(controls):
    from modules.integration.feishu.approval_subject import ApprovalSubjectError

    with pytest.raises(ApprovalSubjectError):
        resolve(instance(controls=controls))


def test_optional_contact_user_id_is_not_inferred_from_open_id():
    subject = resolve(instance(controls=[employee(value=[])]))
    assert subject.open_id == "ou_subject"
    assert subject.user_id is None


def test_resignation_uses_confirmed_self_application_policy_not_handover_person():
    handover = dict(
        id=MAPPINGS["RESIGNATION"].fields["handover_person"],
        type="contact",
        value=["handover"],
        open_ids=["ou_handover"],
    )
    subject = resolve(instance("RESIGNATION", [handover]))
    assert subject.open_id == "ou_delegate"
    assert subject.source == "SELF_APPLICANT"
    assert subject.widget_id == ""
    assert subject.user_id is None


def test_transfer_without_explicit_employee_cannot_assume_initiator():
    from modules.integration.feishu.approval_subject import ApprovalSubjectError

    with pytest.raises(ApprovalSubjectError, match="approval_subject_invalid"):
        resolve(instance("POSITION_TRANSFER"))


@pytest.mark.parametrize("status,reverted", [("PENDING", False), ("APPROVED", True)])
def test_unapproved_or_reverted_instance_is_not_an_actionable_subject(status, reverted):
    from modules.integration.feishu.approval_subject import ApprovalSubjectError

    with pytest.raises(ApprovalSubjectError):
        resolve(replace(instance(controls=[employee()]), status=status, reverted=reverted))


def test_unknown_definition_cannot_borrow_resignation_policy():
    from modules.integration.feishu.approval_subject import ApprovalSubjectError

    with pytest.raises(ApprovalSubjectError):
        resolve(replace(instance("RESIGNATION"), approval_code="unknown"))


def test_subject_repr_does_not_expose_external_identity():
    value = resolve(instance(controls=[employee()]))
    assert "ou_subject" not in repr(value)
    assert "subject-user" not in repr(value)


def test_resolve_subject_supports_verified_user_id_lookup_when_open_ids_absent():
    from modules.integration.feishu.approval_subject import resolve_approval_subject

    subject = resolve_approval_subject(
        instance(controls=[employee(open_ids=[], value=["2cg1aa1c"])]),
        resolve_user_id=lambda uid: "ou_resolved_from_uid" if uid == "2cg1aa1c" else "",
    )
    assert subject.open_id == "ou_resolved_from_uid"
    assert subject.user_id == "2cg1aa1c"
