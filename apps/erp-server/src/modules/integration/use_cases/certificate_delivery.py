"""MMOS 2.18.0 闭环 D：证明飞书机器人本人单聊 PDF 推送与本人企业飞书账号唯一核验。"""

from __future__ import annotations

import logging
from typing import Any

from django.conf import settings
from django.db.models import Q
from django.views.decorators.debug import sensitive_variables

from modules.hr.models import Person
from modules.iam.models import FeishuIdentity, UserPersonLink

from ..feishu.apps import business_app, login_app
from ..feishu.bot_client import FeishuBotClient, MessageDeliveryUnconfirmed
from ..feishu.oauth_client import FeishuError
from ..models import FeishuPersonMapping

logger = logging.getLogger("modules.integration.certificate_delivery")


def mask_feishu_receive_id(raw: str) -> str:
    val = str(raw or "").strip()
    if len(val) <= 6:
        return "****" if val else ""
    return f"{val[:4]}****{val[-3:]}"


def _allowed_tenants() -> list[str]:
    raw = getattr(settings, "FEISHU_ALLOWED_TENANT_KEYS", None) or []
    if isinstance(raw, str):
        return [item.strip() for item in raw.split(",") if item.strip()]
    return [str(item).strip() for item in raw if str(item).strip()]


def _fail(code: str, message: str, *, person_id: int) -> dict[str, Any]:
    return {
        "ok": False,
        "error_code": code,
        "error_message": message,
        "person_id": person_id,
        "app_id": "",
        "receive_id_type": "",
        "receive_id": "",
        "receive_id_masked": "",
    }


@sensitive_variables()
def verify_unique_active_hr_feishu_recipient(
    person_id: int,
    *,
    allow_left_person: bool = False,
) -> dict[str, Any]:
    """严格核验员工本人唯一、已激活且未停用的企业飞书账号（严禁手填/改派/共用）。

    登录身份只用来确认账号已绑定、未停用且工号一致；登录只在登录应用下建立身份。
    HR 机器人用的接收标识只取 HR 应用的人员映射：open_id 按应用区分，登录应用的 open_id
    不能交给 HR 机器人。user_id 在租户内稳定，可在两个应用之间交叉核对。
    HR 应用与登录应用是同一个应用时，登录身份就是 HR 应用身份，映射仍为可选。
    """

    person = Person.objects.filter(pk=person_id, status="ACTIVE").first()
    if person is None:
        return _fail("PERSON_NOT_FOUND", "员工档案不存在或已停用", person_id=person_id)
    if (person.person_type or "").upper() != "INTERNAL":
        return _fail(
            "PERSON_NOT_INTERNAL",
            "仅支持向已建档内部员工的企业飞书账号推送证明",
            person_id=person_id,
        )
    if not allow_left_person and (person.employment_status or "").upper() == "LEFT":
        return _fail(
            "PERSON_ALREADY_LEFT",
            "该员工已离职，非离职证明场景不得按在职账号推送",
            person_id=person_id,
        )

    hr_app = business_app("hr")
    hr_app_id = (hr_app.app_id or "").strip()
    allowed_tenants = _allowed_tenants()
    if not hr_app_id or not allowed_tenants:
        return _fail(
            "FEISHU_HR_APP_UNCONFIGURED",
            "系统未配置 HR 飞书应用或允许租户，无法核验企业飞书账号",
            person_id=person_id,
        )

    # 1. 核验系统账号关联与启用状态
    links = list(UserPersonLink.objects.select_related("user").filter(person_id=person.pk))
    if not links:
        return _fail(
            "FEISHU_ACCOUNT_UNBOUND",
            "该员工尚未绑定系统用户与企业飞书账号，禁止推送",
            person_id=person_id,
        )
    if len(links) > 1:
        return _fail(
            "FEISHU_ACCOUNT_SHARED",
            "该员工关联了多个系统登录账号，身份不唯一，已拦截",
            person_id=person_id,
        )
    user = links[0].user
    if not user.is_active:
        return _fail(
            "FEISHU_ACCOUNT_DISABLED",
            "该员工系统/企业飞书登录账号已停用，保留待核对，禁止推送",
            person_id=person_id,
        )

    # 2. 核验本人飞书登录身份（有效、已激活、属于允许租户）
    identity_app_id = (login_app().app_id or "").strip() or hr_app_id
    identity_is_hr_app = identity_app_id == hr_app_id
    all_identities = list(
        FeishuIdentity.objects.filter(
            user_id=user.pk,
            app_id=identity_app_id,
            tenant_key__in=allowed_tenants,
        )
    )
    active_identities = [ident for ident in all_identities if ident.is_active]
    if all_identities and not active_identities:
        return _fail(
            "FEISHU_ACCOUNT_DISABLED",
            "该员工的企业飞书身份已停用，禁止推送（请转线下或待核对）",
            person_id=person_id,
        )
    if not active_identities:
        return _fail(
            "FEISHU_ACCOUNT_UNACTIVATED",
            "该员工尚未激活本企业 HR 飞书身份，禁止推送"
            if identity_is_hr_app
            else "该员工尚未通过企业飞书登录激活系统账号，禁止推送",
            person_id=person_id,
        )
    if len(active_identities) > 1:
        return _fail(
            "FEISHU_ACCOUNT_AMBIGUOUS",
            "该员工存在多条有效企业飞书身份记录，无法唯一确定本人账号",
            person_id=person_id,
        )
    identity = active_identities[0]

    # 3. 核验 HR 应用 FeishuPersonMapping（强校验工号与身份一致性；多条拦截）
    #    HR 应用独立于登录应用时，接收标识只能来自这条映射，因此必须存在。
    mappings = list(
        FeishuPersonMapping.objects.select_related("tenant").filter(
            person_id=person.pk,
            app_id=hr_app_id,
            tenant__tenant_key__in=allowed_tenants,
            tenant__status="ACTIVE",
        )
    )
    if len(mappings) > 1:
        return _fail(
            "FEISHU_MAPPING_AMBIGUOUS",
            "该员工存在多条 HR 飞书通讯录映射，身份不唯一，已拦截",
            person_id=person_id,
        )
    mapping = mappings[0] if mappings else None
    if mapping is None and not identity_is_hr_app:
        return _fail(
            "FEISHU_MAPPING_MISSING",
            "该员工缺少 HR 飞书通讯录映射，无法确定 HR 应用内的本人账号，禁止推送",
            person_id=person_id,
        )
    # user_id 只在一个租户内唯一：跨应用核对时，两条记录必须属于同一租户。
    if not identity_is_hr_app and identity.tenant_key != mapping.tenant.tenant_key:
        return _fail(
            "FEISHU_IDENTITY_MISMATCH",
            "飞书登录身份与 HR 通讯录人员映射不属于同一企业租户，请先核对账号归属",
            person_id=person_id,
        )
    emp_no = (person.employee_no or "").strip()
    if mapping is not None:
        if (
            emp_no
            and mapping.employee_no_snapshot
            and mapping.employee_no_snapshot.strip() != emp_no
        ):
            return _fail(
                "FEISHU_EMPLOYEE_NO_MISMATCH",
                "飞书人员映射工号与人员主库工号不一致，请先核对后再发送",
                person_id=person_id,
            )
        # open_id 只在同一应用内可比；跨应用时比对租户内稳定的 user_id。
        if (
            identity_is_hr_app
            and identity.open_id
            and mapping.open_id
            and identity.open_id != mapping.open_id
        ):
            return _fail(
                "FEISHU_IDENTITY_MISMATCH",
                "飞书登录身份与通讯录人员映射 open_id 不一致，请先核对账号归属",
                person_id=person_id,
            )
        ident_uid = (identity.feishu_user_id or "").strip()
        map_uid = (mapping.user_id or "").strip()
        if ident_uid and map_uid and ident_uid != map_uid:
            return _fail(
                "FEISHU_IDENTITY_MISMATCH",
                "飞书登录身份与通讯录人员映射 user_id 不一致，请先核对账号归属",
                person_id=person_id,
            )
    if emp_no and identity.employee_no and identity.employee_no.strip() != emp_no:
        return _fail(
            "FEISHU_EMPLOYEE_NO_MISMATCH",
            "飞书登录身份工号与人员主库工号不一致，请先核对后再发送",
            person_id=person_id,
        )

    # 4. 选定唯一接收标识（优先 user_id，否则使用本 HR 应用校验通过的 open_id）
    #    HR 应用独立时只取 HR 映射；登录身份的 user_id 只参与上面的交叉核对。
    if identity_is_hr_app:
        candidate_user_id = (
            (mapping.user_id if mapping and mapping.user_id else "")
            or (identity.feishu_user_id or "")
        ).strip()
        candidate_open_id = (
            (mapping.open_id if mapping and mapping.open_id else "") or (identity.open_id or "")
        ).strip()
    else:
        candidate_user_id = (mapping.user_id or "").strip()
        candidate_open_id = (mapping.open_id or "").strip()

    import re as _re

    if candidate_user_id and not candidate_user_id.startswith(("ou_", "on_", "oc_")):
        receive_id_type = "user_id"
        receive_id = candidate_user_id
    elif candidate_open_id and candidate_open_id.startswith("ou_"):
        receive_id_type = "open_id"
        receive_id = candidate_open_id
    else:
        return _fail(
            "FEISHU_RECIPIENT_INVALID",
            "员工企业飞书账号缺少有效的单聊接收标识（user_id / open_id）",
            person_id=person_id,
        )
    if not _re.fullmatch(r"[a-zA-Z0-9_-]{1,128}", receive_id):
        return _fail(
            "FEISHU_RECIPIENT_INVALID",
            "员工企业飞书单聊接收标识格式非法，禁止推送",
            person_id=person_id,
        )

    # 5. 共用账号强拦截：确认无其他用户或人员共用同一 user_id 或 open_id
    #    open_id 只与 HR 应用比对；user_id 在租户内稳定，同时比对登录应用，
    #    HR 应用独立时只看接收账号所在的租户。登录身份上的 user_id 即使不作接收标识，
    #    也参与共用拦截（两者都有时已由上面的交叉核对保证相同）。
    id_apps = sorted({hr_app_id, identity_app_id})
    user_id_tenants = allowed_tenants if identity_is_hr_app else [mapping.tenant.tenant_key]
    shared_user_ids = sorted(
        {uid for uid in (candidate_user_id, (identity.feishu_user_id or "").strip()) if uid}
    )
    shared_ident_q = Q()
    if candidate_open_id:
        shared_ident_q |= Q(
            app_id=hr_app_id, open_id=candidate_open_id, tenant_key__in=allowed_tenants
        )
    if shared_user_ids:
        shared_ident_q |= Q(
            app_id__in=id_apps,
            feishu_user_id__in=shared_user_ids,
            tenant_key__in=user_id_tenants,
        )
    if (
        shared_ident_q
        and FeishuIdentity.objects.filter(shared_ident_q, is_active=True)
        .exclude(user_id=user.pk)
        .exists()
    ):
        return _fail(
            "FEISHU_ACCOUNT_SHARED",
            "检测到该企业飞书账号被其他员工共用，禁止推送个人证明",
            person_id=person_id,
        )

    shared_map_q = Q()
    if candidate_open_id:
        shared_map_q |= Q(
            app_id=hr_app_id, open_id=candidate_open_id, tenant__tenant_key__in=allowed_tenants
        )
    if shared_user_ids:
        shared_map_q |= Q(
            app_id__in=id_apps,
            user_id__in=shared_user_ids,
            tenant__tenant_key__in=user_id_tenants,
        )
    if (
        shared_map_q
        and FeishuPersonMapping.objects.filter(shared_map_q).exclude(person_id=person.pk).exists()
    ):
        return _fail(
            "FEISHU_ACCOUNT_SHARED",
            "检测到该企业飞书通讯录映射被其他人员档案共用，禁止推送个人证明",
            person_id=person_id,
        )

    return {
        "ok": True,
        "error_code": "",
        "error_message": "",
        "person_id": person.pk,
        "app_id": hr_app_id,
        "receive_id_type": receive_id_type,
        "receive_id": receive_id,
        "receive_id_masked": mask_feishu_receive_id(receive_id),
    }


def format_certificate_delivery_filename(certificate_type: str, person_name: str) -> str:
    safe_type = str(certificate_type or "证明").replace("/", "_").replace("\\", "_").strip()
    safe_name = str(person_name or "员工").replace("/", "_").replace("\\", "_").strip()
    return f"{safe_type}-{safe_name}.pdf"


def format_certificate_delivery_text(certificate_type: str, person_name: str) -> str:
    safe_type = str(certificate_type or "证明").strip()
    safe_name = str(person_name or "员工").strip()
    return f"{safe_name}，你的{safe_type}已开具，请查收本人证明并妥善保管。"


@sensitive_variables()
def deliver_certificate_pdf_via_feishu_bot(
    *,
    receive_id: str,
    receive_id_type: str,
    person_name: str,
    certificate_type: str,
    pdf_bytes: bytes,
    delivery_key: str,
    transport=None,
) -> dict[str, str]:
    """经 HR 飞书机器人向本人单聊推送证明通知文本 + 成品 PDF 附件（§6.4）。

    - 文件名固定为「{证明类型}-{姓名}.pdf」；
    - 文本正文严禁包含薪资、身份证号或他人信息；
    - 遇超时/5xx/429/无 om_ message_id 抛 MessageDeliveryUnconfirmed（外层置 RESULT_PENDING）；
    - 遇 4xx 明确业务拒收抛出 FeishuError（外层置 FAILED）。
    """

    if receive_id_type not in {"user_id", "open_id"}:
        raise FeishuError("bot_recipient_invalid")

    client = FeishuBotClient("hr", transport=transport)
    file_name = format_certificate_delivery_filename(certificate_type, person_name)
    text_body = format_certificate_delivery_text(certificate_type, person_name)

    file_key = client.upload_file(pdf_bytes, file_name, file_type="pdf")
    try:
        # 先发 PDF 成品文件消息：文件获确认 om_ 后，绝不因后续提醒文本失败重试发 PDF
        file_msg_id = client.send_file(
            receive_id,
            file_key,
            message_key=f"{delivery_key}:file",
            receive_id_type=receive_id_type,
        )
    except MessageDeliveryUnconfirmed as exc:
        exc.file_key = file_key  # type: ignore[attr-defined]
        raise
    except FeishuError as exc:
        exc.file_key = file_key  # type: ignore[attr-defined]
        raise

    text_msg_id = ""
    try:
        text_msg_id = client.send_text(
            receive_id,
            text_body,
            message_key=f"{delivery_key}:text",
            receive_id_type=receive_id_type,
            allow_open_id=(receive_id_type == "open_id"),
        )
    except (MessageDeliveryUnconfirmed, FeishuError) as exc:
        logger.warning(
            "certificate_feishu_text_after_file_failed delivery_key=%s message_id=%s err=%s",
            delivery_key,
            file_msg_id,
            str(exc),
        )
    logger.info(
        "certificate_feishu_delivered delivery_key=%s receive_id_type=%s message_id=%s",
        delivery_key,
        receive_id_type,
        file_msg_id,
    )
    return {
        "file_key": file_key,
        "text_message_id": text_msg_id,
        "message_id": file_msg_id,
        "file_name": file_name,
    }
