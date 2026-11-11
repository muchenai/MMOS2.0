from datetime import timedelta
from unittest.mock import Mock

import pytest
from django.utils import timezone

from modules.hr.models import Person
from modules.hr.models.recruitment_requests import RecruitmentDelivery, RecruitmentRequest
from modules.hr.use_cases import recruitment_delivery
from modules.iam.models import User
from modules.organization.models import Organization, Position

pytestmark = pytest.mark.django_db
real_notify = recruitment_delivery.notify_recruitment_delivery_failure


@pytest.fixture
def delivery_fixture(settings, monkeypatch):
    settings.FEISHU_RECRUITMENT_WRITE_ENABLED = True
    department = Organization.objects.create(
        organization_code="R-DEP", organization_name="人才开发部"
    )
    position = Position.objects.create(position_code="R-POS", position_name="招聘经理")
    person = Person.objects.create(
        name="招聘测试", employee_no="R-001", organization=department, position=position
    )
    actor = User.objects.create_user(username="recruit-delivery")
    now = timezone.now()
    request = RecruitmentRequest.objects.create(
        applicant=actor,
        applicant_person=person,
        department=department,
        position=position,
        ownership_type="DEPARTMENT",
        ownership_id=department.pk,
        headcount=1,
        deadline=timezone.localdate() + timedelta(days=1),
        status="ACTIVE",
        assignment_version=1,
        assigned_at=now,
        hr_person=person,
        hr_snapshot={"id": person.pk, "name": person.name},
        idempotency_key="delivery-test",
        request_hash="abc",
        submitted_at=now,
        latest_submitted_at=now,
        snapshot={"form": {}, "applicant": {"id": person.pk}, "submitted_at": now.isoformat()},
    )
    job = RecruitmentDelivery.objects.create(
        request=request,
        version=1,
        assignment_version=1,
        operation="CREATE",
        hr_snapshot=request.hr_snapshot,
    )
    prepare = Mock(return_value={"对接招聘HR": "招聘测试", "人事是否同步（叶）": "是"})
    send = Mock(return_value={"record_id": "recABC", "external_number": "HC-001"})
    monkeypatch.setattr(recruitment_delivery, "prepare_recruitment_delivery", prepare)
    monkeypatch.setattr(recruitment_delivery, "send_recruitment_delivery", send)
    monkeypatch.setattr(recruitment_delivery, "notify_recruitment_delivery_failure", Mock())
    return request, job, prepare, send


def test_successful_create_replay_never_creates_twice(delivery_fixture):
    request, job, _, send = delivery_fixture
    recruitment_delivery.dispatch_recruitment_delivery(job.pk)
    recruitment_delivery.dispatch_recruitment_delivery(job.pk)
    request.refresh_from_db()
    job.refresh_from_db()
    assert request.external_record_id == "recABC"
    assert job.status == "SUCCEEDED"
    assert send.call_count == 1
    assert send.call_args.kwargs["client_token"] == str(job.client_token)


def test_expired_uncreated_demand_never_calls_external(delivery_fixture):
    request, job, prepare, send = delivery_fixture
    request.deadline = timezone.localdate() - timedelta(days=1)
    request.save(update_fields=["deadline"])
    recruitment_delivery.dispatch_recruitment_delivery(job.pk)
    request.refresh_from_db()
    job.refresh_from_db()
    assert request.status == "ENDED"
    assert job.status == "STOPPED"
    prepare.assert_not_called()
    send.assert_not_called()


def test_unknown_create_is_not_automatically_retried(delivery_fixture):
    from modules.integration.services import RecruitmentDeliveryError

    _, job, _, send = delivery_fixture
    send.side_effect = RecruitmentDeliveryError("unknown", "同步结果未确认", unknown=True)
    recruitment_delivery.dispatch_recruitment_delivery(job.pk)
    recruitment_delivery.dispatch_recruitment_delivery(job.pk)
    job.refresh_from_db()
    assert job.status == "UNKNOWN"
    assert send.call_count == 1


def test_pre_end_assignment_updates_existing_record_after_end(delivery_fixture):
    request, job, _, send = delivery_fixture
    request.external_record_id = "recEXISTING"
    request.status = "ENDED"
    request.ended_at = timezone.now()
    request.save()
    job.operation = "UPDATE_HR"
    job.record_id = "recEXISTING"
    job.save()
    send.return_value = {"record_id": "recEXISTING", "external_number": ""}
    recruitment_delivery.dispatch_recruitment_delivery(job.pk)
    job.refresh_from_db()
    request.refresh_from_db()
    assert job.status == "SUCCEEDED"
    assert request.status == "ENDED"
    assert send.call_args.kwargs["record_id"] == "recEXISTING"


def test_old_assignment_cannot_overwrite_new_hr(delivery_fixture):
    request, job, _, send = delivery_fixture
    request.assignment_version = 2
    request.save(update_fields=["assignment_version"])
    recruitment_delivery.dispatch_recruitment_delivery(job.pk)
    job.refresh_from_db()
    assert job.status == "STOPPED"
    send.assert_not_called()


def test_global_write_switch_blocks_worker(delivery_fixture, settings):
    _, job, _, send = delivery_fixture
    settings.FEISHU_RECRUITMENT_WRITE_ENABLED = False
    recruitment_delivery.dispatch_recruitment_delivery(job.pk)
    job.refresh_from_db()
    assert job.status == "PENDING"
    send.assert_not_called()


def test_failure_notifies_once_with_functional_applicant(delivery_fixture, monkeypatch):
    from modules.integration import services

    request, job, _, _ = delivery_fixture
    job.status = "FAILED"
    job.error_message = "岗位选项缺失：标注员"
    job.save()
    send_notice = Mock()
    monkeypatch.setattr(services, "send_recruitment_failure_notification", send_notice)
    real_notify(job.pk)
    real_notify(job.pk)
    assert send_notice.call_count == 1
    assert send_notice.call_args.args[0] == request.applicant_person_id
    assert "岗位选项缺失" in send_notice.call_args.args[1]
    job.refresh_from_db()
    assert job.notification_status == "SENT"


def test_last_moment_expiry_is_checked_by_send_callback(delivery_fixture):
    from modules.integration.services import RecruitmentDeliveryError

    request, job, _, send = delivery_fixture

    def delayed_send(*args, **kwargs):
        request.deadline = timezone.localdate() - timedelta(days=1)
        request.save(update_fields=["deadline"])
        assert kwargs["before_send"]() is False
        raise RecruitmentDeliveryError("delivery_stopped", "招聘已结束")

    send.side_effect = delayed_send
    recruitment_delivery.dispatch_recruitment_delivery(job.pk)
    job.refresh_from_db()
    assert job.status == "STOPPED"
    assert job.started_at is None


def test_record_id_is_persisted_before_readback_and_known_result_recovers(
    delivery_fixture, monkeypatch
):
    from modules.integration import services
    from modules.integration.services import RecruitmentDeliveryError

    request, job, _, send = delivery_fixture

    def create_then_readback_fails(*args, **kwargs):
        assert kwargs["before_send"]()
        kwargs["on_written"]("recKNOWN")
        request.refresh_from_db()
        assert request.external_record_id == "recKNOWN"
        raise RecruitmentDeliveryError(
            "readback_failed", "回读暂不可用", unknown=True, record_id="recKNOWN"
        )

    send.side_effect = create_then_readback_fails
    recruitment_delivery.dispatch_recruitment_delivery(job.pk)
    job.refresh_from_db()
    assert job.status == "UNKNOWN"
    read = Mock(return_value={"record_id": "recKNOWN", "external_number": "HC-001"})
    monkeypatch.setattr(services, "read_recruitment_delivery", read)
    recruitment_delivery.recover_recruitment_deliveries()
    job.refresh_from_db()
    assert job.status == "SUCCEEDED"
    assert send.call_count == 1
    assert read.call_args.kwargs["record_id"] == "recKNOWN"


def test_known_hr_update_timeout_can_retry_same_record_after_mismatch(
    delivery_fixture, monkeypatch
):
    from modules.integration import services
    from modules.integration.services import RecruitmentDeliveryError

    request, job, _, send = delivery_fixture
    request.external_record_id = "recEXISTING"
    request.save()
    job.operation = "UPDATE_HR"
    job.record_id = "recEXISTING"
    job.status = "UNKNOWN"
    job.attempt_count = 8
    job.save()
    read = Mock(
        side_effect=RecruitmentDeliveryError(
            "readback_mismatch", "HR尚未更新", unknown=True, record_id="recEXISTING"
        )
    )
    monkeypatch.setattr(services, "read_recruitment_delivery", read)
    recruitment_delivery.recover_recruitment_deliveries()
    job.refresh_from_db()
    assert read.call_count == 1
    assert job.status == "FAILED"
    assert job.record_id == "recEXISTING"
    send.assert_not_called()
