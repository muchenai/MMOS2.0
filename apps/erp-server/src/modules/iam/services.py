import base64
import hashlib
import logging
import secrets
from datetime import timedelta
from ipaddress import IPv4Address, IPv4Network
from urllib.parse import urlencode, urlsplit
from uuid import uuid4

from django.conf import settings
from django.contrib.auth import login, logout
from django.core.exceptions import PermissionDenied
from django.db import IntegrityError, transaction
from django.db.models import F
from django.utils import timezone
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.debug import sensitive_variables

from modules.audit.services import record_business_operation, record_security_event
from modules.hr.models import Person
from modules.integration.services import (
    AUTHORIZE_URL,
    FeishuError,
    FeishuOAuthClient,
    login_avatar_status,
    queue_grant_avatar,
    queue_login_avatar,
)
from modules.organization.services import lock_structure_mutation

from .cli_admin import (
    cli_operations as cli_operations,
)
from .cli_admin import (
    cli_read as cli_read,
)
from .cli_admin import (
    cli_sensitive_authorize_plan as cli_sensitive_authorize_plan,
)
from .cli_admin import (
    cli_sensitive_execute as cli_sensitive_execute,
)
from .cli_admin import (
    cli_sensitive_prepare as cli_sensitive_prepare,
)
from .cli_admin import (
    cli_sensitive_preview as cli_sensitive_preview,
)
from .cli_admin import (
    cli_sensitive_result as cli_sensitive_result,
)
from .models import FeishuIdentity, LoginGrant, OAuthAttempt, User, UserPersonLink
from .permission_catalog import (  # noqa: F401
    business_permission_dependencies,
    settlement_ledger_operation,
)
from .read_scope import authorization_read_scope as authorization_read_scope
from .read_scope import invalidate_read_scope as invalidate_read_scope
from .read_scope import memoized_read as memoized_authorization_read  # noqa: F401
from .read_scope import read_scope as read_scope
from .use_cases.active_users import active_user as active_user
from .use_cases.assignment_authorization import (  # noqa: F401
    advance_authorization_revision,
    assignment_authorization_impact,
    assignment_authorization_stamp,
    require_assignment_operator,
    require_company_business_permission,
)
from .use_cases.authorization import (  # noqa: F401
    authorization_batch_preview,
    authorization_batch_save,
    authorization_events,
    authorization_explain,
    authorization_legacy,
    authorization_people_options,  # noqa: F401
    authorization_preview,
    authorization_save,
    authorization_state,
    verify_authorization_batch_preview_token,
    verify_authorization_preview_token,
)
from .use_cases.authorization_delete import (  # noqa: F401
    authorization_archives,
    authorization_delete,
    authorization_delete_preview,
)
from .use_cases.bank_import_journal_gaps import bank_import_journal_gaps  # noqa: F401
from .use_cases.business_authorization import (  # noqa: F401
    audit_permission_scope,
    business_all_scope_person_ids,
    business_authorization_summary,
    business_has_permission,
    business_permission_catalog,
    business_permission_scope,
    business_permissions_enabled,
    interactive_user,
    project_member_iam_subjects,
    require_business_permission,
)
from .use_cases.cli_credentials import SCOPES as CLI_SCOPES  # noqa: F401
from .use_cases.cli_credentials import authenticate_access as cli_authenticate_access  # noqa: F401
from .use_cases.cli_credentials import cli_session as cli_session  # noqa: F401
from .use_cases.cli_credentials import consent as cli_consent  # noqa: F401
from .use_cases.cli_credentials import consent_info as cli_consent_info  # noqa: F401
from .use_cases.cli_credentials import create_device as cli_create_device  # noqa: F401
from .use_cases.cli_credentials import exchange as cli_exchange  # noqa: F401
from .use_cases.cli_credentials import grants as cli_grants  # noqa: F401
from .use_cases.cli_credentials import refresh as cli_refresh  # noqa: F401
from .use_cases.cli_credentials import reject_mixed as cli_reject_mixed  # noqa: F401
from .use_cases.cli_credentials import revoke as cli_revoke  # noqa: F401
from .use_cases.company_qualification import (
    company_assignment_options_context as company_assignment_options_context,
)
from .use_cases.company_qualification import (
    company_assignment_qualification as company_assignment_qualification,
)
from .use_cases.company_qualification import (
    company_assignment_qualifications as company_assignment_qualifications,
)
from .use_cases.company_qualification import (
    department_valid as company_department_valid,  # noqa: F401
)
from .use_cases.department_authorization import (
    department_write_authorization as department_write_authorization,
)
from .use_cases.diagnosis_authorization import (  # noqa: F401
    can_diagnose_object_permissions,
    require_permission_diagnosis,
)
from .use_cases.directory_access import (
    revoke_directory_person_access as revoke_directory_person_access,
)
from .use_cases.directory_account_provisioning import (
    directory_account_readiness as directory_account_readiness,
)
from .use_cases.directory_account_provisioning import (
    provision_directory_account as provision_directory_account,
)
from .use_cases.directory_accounts import (  # noqa: F401
    directory_sync_eligible,
    sync_directory_accounts,
)
from .use_cases.display_names import attach_user_names, user_display_names  # noqa: F401
from .use_cases.hr_approval_authorities import configure_hr_approval_authority  # noqa: F401
from .use_cases.hr_roles import initialize_hr_roles  # noqa: F401
from .use_cases.integration_authorization import (
    interactive_login_forbidden,
)
from .use_cases.integration_authorization import (
    require_integration_operation as require_integration_operation,
)
from .use_cases.integration_authorization import (
    require_sync_operation as require_sync_operation,
)
from .use_cases.lifecycle_access import (
    existing_rights_employment as existing_rights_employment,
)
from .use_cases.lifecycle_access import (
    linked_person_access_blocked,
    person_access_ended,
)
from .use_cases.lifecycle_access import (
    revoke_resigned_person_access as revoke_resigned_person_access,
)
from .use_cases.organization_scope import business_object_scope as business_object_scope
from .use_cases.organization_scope import business_read_scope as business_read_scope
from .use_cases.output_notification_authorization import (
    output_notification_candidates,  # noqa: F401
)
from .use_cases.permission_conversion import (  # noqa: F401
    apply_permission_conversion,
    preview_permission_conversion,
)
from .use_cases.person_identity_anchor import person_identity_anchor as person_identity_anchor
from .use_cases.person_links import (  # noqa: F401
    active_person_id,
    active_person_ids,
    link_person,
    person_link_options,
    user_options,
)
from .use_cases.person_login_status import person_login_states as person_login_states
from .use_cases.pmo_policy import configure_pmo_policy as configure_pmo_policy
from .use_cases.project_authorization import (  # noqa: F401
    initialize_pmo_policy,
    project_authorization_summaries,
    project_authorization_summary,
    project_direct_eligibility,
    project_has_permission,
    project_permission_scope,
    project_reviewer_candidates,
    project_reviewer_eligible,
)
from .use_cases.project_pm_candidates import project_pm_candidate_ids  # noqa: F401
from .use_cases.project_roles import initialize_project_roles  # noqa: F401
from .use_cases.quotation_permission_transition import (  # noqa: F401
    apply_quotation_permission_transition,
    preview_quotation_permission_transition,
)
from .use_cases.session_lifetime import (
    initialize_interactive_session,
    maybe_renew_interactive_session,
    session_past_absolute_cap,
)
from .use_cases.system_status_authorization import (  # noqa: F401
    can_view_system_status,
    require_system_status,
)


class LoginRejected(Exception):
    pass


def permission_diagnosis(evaluator, data):
    from .use_cases.permission_diagnosis import diagnose

    return diagnose(evaluator, data)


def permission_diagnosis_options(evaluator, *, object_type, search="", offset=0, limit=20):
    from .use_cases.permission_diagnosis import options

    return options(evaluator, object_type=object_type, search=search, offset=offset, limit=limit)


# 错误类型是公开登录契约；路由不需要了解外部适配器路径。
LOGIN_FAILURES = (LoginRejected, FeishuError)
_PRIVATE_CALLBACK_NETWORKS = tuple(
    IPv4Network(network) for network in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16")
)


def record_login_failure(reason, *, request_id):
    return record_security_event("login_failed", reason, request_id=request_id)


def safe_return_to(value):
    if not isinstance(value, str) or len(value) > 500 or not value.startswith("/"):
        return "/"
    if (
        value.startswith("//")
        or "\\" in value
        or any(ord(ch) < 32 or ord(ch) == 127 for ch in value)
    ):
        return "/"
    if not url_has_allowed_host_and_scheme(value, allowed_hosts=set()):
        return "/"
    if urlsplit(value).path.startswith(("/api/", "/login", "/admin/login", "/admin/logout")):
        return "/"
    return value


def _development_http_callback_allowed(hostname):
    if (
        not settings.DEBUG
        or hostname not in settings.FEISHU_DEV_HTTP_CALLBACK_HOSTS
        or hostname not in settings.ALLOWED_HOSTS
    ):
        return False
    try:
        address = IPv4Address(hostname)
    except ValueError:
        return False
    return any(address in network for network in _PRIVATE_CALLBACK_NETWORKS)


def sso_configured():
    try:
        uri = urlsplit(settings.FEISHU_REDIRECT_URI)
        hostname = uri.hostname
        _ = uri.port  # Reject malformed or out-of-range ports before enabling SSO.
    except ValueError:
        return False
    valid_uri = uri.scheme == "https" or (
        not settings.SESSION_COOKIE_SECURE
        and uri.scheme == "http"
        and (hostname in {"localhost", "127.0.0.1"} or _development_http_callback_allowed(hostname))
    )
    return bool(
        settings.FEISHU_SSO_ENABLED
        and settings.FEISHU_CLIENT_ID
        and settings.FEISHU_CLIENT_SECRET
        and settings.FEISHU_ALLOWED_TENANT_KEYS
        and valid_uri
        and uri.netloc
        and not uri.username
        and not uri.password
        and not uri.query
        and not uri.fragment
        and uri.path == "/api/v1/iam/feishu/callback"
    )


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


@sensitive_variables()
def start_login(request, return_to="/"):
    if not sso_configured():
        raise LoginRejected("sso_unavailable")
    browser = request.session.get("sso_browser") or secrets.token_urlsafe(32)
    request.session["sso_browser"] = browser
    state, verifier = secrets.token_urlsafe(32), secrets.token_urlsafe(48)
    challenge = (
        base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    )
    OAuthAttempt.objects.create(
        state_hash=digest(state),
        browser_hash=digest(browser),
        code_verifier=verifier,
        return_to=safe_return_to(return_to),
        expires_at=timezone.now() + timedelta(minutes=10),
    )
    record_security_event("login_started", request_id=request.request_id)
    return (
        AUTHORIZE_URL
        + "?"
        + urlencode(
            {
                "client_id": settings.FEISHU_CLIENT_ID,
                "response_type": "code",
                "redirect_uri": settings.FEISHU_REDIRECT_URI,
                "state": state,
                "code_challenge": challenge,
                "code_challenge_method": "S256",
                "scope": " ".join(settings.FEISHU_OAUTH_SCOPES),
            }
        )
    )


@sensitive_variables()
def consume_attempt(request, state):
    browser = request.session.get("sso_browser", "")
    if not state or len(state) > 256 or not browser:
        raise LoginRejected("state_invalid")
    with transaction.atomic():
        attempt = OAuthAttempt.objects.select_for_update().filter(state_hash=digest(state)).first()
        if (
            not attempt
            or attempt.consumed_at
            or attempt.expires_at <= timezone.now()
            or not secrets.compare_digest(attempt.browser_hash, digest(browser))
        ):
            raise LoginRejected("state_invalid")
        verifier, return_to = attempt.code_verifier, attempt.return_to
        attempt.code_verifier = ""
        attempt.consumed_at = timezone.now()
        attempt.save(update_fields=["code_verifier", "consumed_at"])
    return verifier, return_to


@transaction.atomic
def resolve_identity(profile):
    lock_structure_mutation()
    if profile.tenant_key not in settings.FEISHU_ALLOWED_TENANT_KEYS:
        raise LoginRejected("tenant_denied")
    grant = (
        LoginGrant.objects.select_for_update()
        .filter(
            tenant_key=profile.tenant_key,
            employee_no=profile.employee_no,
            is_active=True,
        )
        .first()
    )
    if not grant:
        raise LoginRejected("employee_not_provisioned")
    user = User.objects.select_for_update().get(pk=grant.user_id)
    if (
        not user.is_active
        or interactive_login_forbidden(user.pk)
        or person_access_ended(user.pk)
        or linked_person_access_blocked(user.pk)
    ):
        raise LoginRejected("account_inactive")
    identity = FeishuIdentity.objects.filter(
        app_id=settings.FEISHU_CLIENT_ID,
        tenant_key=profile.tenant_key,
        open_id=profile.open_id,
    ).first()
    if identity:
        if (
            not identity.is_active
            or identity.user_id != user.pk
            or identity.employee_no != profile.employee_no
        ):
            raise LoginRejected("identity_conflict")
        update_fields = []
        if not identity.feishu_user_id and (profile.user_id or "").strip():
            identity.feishu_user_id = profile.user_id.strip()
            update_fields.append("feishu_user_id")
        if not identity.union_id and (profile.union_id or "").strip():
            identity.union_id = profile.union_id.strip()
            update_fields.append("union_id")
        if update_fields:
            update_fields.append("updated_at")
            identity.save(update_fields=update_fields)
    else:
        try:
            with transaction.atomic():
                identity = FeishuIdentity.objects.create(
                    user=user,
                    app_id=settings.FEISHU_CLIENT_ID,
                    tenant_key=profile.tenant_key,
                    open_id=profile.open_id,
                    union_id=profile.union_id,
                    feishu_user_id=profile.user_id,
                    employee_no=profile.employee_no,
                )
        except IntegrityError:
            raise LoginRejected("identity_conflict") from None
    _sync_person_link_and_mapping_on_sso(user, grant, identity)
    return user, identity


def _sync_person_link_and_mapping_on_sso(user, grant, identity):
    """Auto-link uniquely matching pre-provisioned Person and sync same-app mapping on SSO login."""
    from modules.integration.services import sync_person_mapping_from_sso

    logger = logging.getLogger(__name__)
    person_id = None
    existing = UserPersonLink.objects.filter(user=user).first()
    if existing is not None:
        person_id = existing.person_id
    elif (
        not user.is_integration_principal
        and not user.integration_authorities.exists()
        and grant.employee_no
        and identity.is_active
        and identity.employee_no == grant.employee_no
        and identity.tenant_key == grant.tenant_key
        and not FeishuIdentity.objects.filter(
            user=user, is_active=True, app_id=settings.FEISHU_CLIENT_ID
        )
        .exclude(tenant_key=grant.tenant_key, employee_no=grant.employee_no)
        .exists()
    ):
        candidates = list(
            Person.objects.select_for_update()
            .filter(
                employee_no=grant.employee_no,
                status="ACTIVE",
                person_type="INTERNAL",
            )
            .exclude(employment_status__in=("LEFT", "LEAVING"))
            .order_by("pk")[:2]
        )
        if len(candidates) == 1:
            person = candidates[0]
            if not UserPersonLink.objects.filter(person=person).exists():
                try:
                    with transaction.atomic():
                        link = UserPersonLink.objects.create(
                            user=user, person=person, created_by=user
                        )
                except IntegrityError:
                    existing = UserPersonLink.objects.filter(user=user).first()
                    person_id = existing.person_id if existing is not None else None
                else:
                    person_id = person.pk
                    record_business_operation(
                        actor=user,
                        action="person_link.auto_created_on_sso",
                        object_type="person_link",
                        object_id=link.pk,
                        after={"user_id": user.pk, "person_id": person.pk},
                        reason="飞书 SSO 登录按已预开通工号自动关联",
                    )
                    advance_authorization_revision()
    if person_id is None:
        return
    try:
        with transaction.atomic():
            result = sync_person_mapping_from_sso(person_id, actor=user, lock_structure=False)
    except Exception:
        logger.warning("SSO login person mapping sync failed person_id=%s", person_id)
        return
    if result.status == "conflict":
        logger.warning(
            "SSO login person mapping sync conflict person_id=%s reason=%s",
            person_id,
            result.reason,
        )


@sensitive_variables()
def complete_login(request, *, state, code, error=""):
    if not sso_configured():
        raise LoginRejected("sso_unavailable")
    verifier, return_to = consume_attempt(request, state)
    if error:
        raise LoginRejected("access_denied")
    if not code or len(code) > 2048:
        raise LoginRejected("code_missing")
    profile = FeishuOAuthClient().fetch_profile(code, verifier)
    with transaction.atomic():
        user, identity = resolve_identity(profile)
        record_security_event("login_succeeded", actor=user, request_id=request.request_id)
        login(request, user, backend="django.contrib.auth.backends.ModelBackend")
        request.session["iam_identity_id"] = identity.pk
        request.session["iam_auth_version"] = user.auth_version
        initialize_interactive_session(request.session)
        queue_login_avatar(identity.pk)
    return safe_return_to(return_to)


def validate_interactive_identity(user, identity_id, auth_version):
    # 普通 Django admin/password session 不能作为业务 API 的认证旁路。
    identity = FeishuIdentity.objects.filter(
        pk=identity_id,
        user=user,
        is_active=True,
        user__is_integration_principal=False,
        user__integration_authorities__isnull=True,
        app_id=settings.FEISHU_CLIENT_ID,
        tenant_key__in=settings.FEISHU_ALLOWED_TENANT_KEYS,
    ).first()
    grant = LoginGrant.objects.filter(user=user, is_active=True).first()
    return not (
        not settings.FEISHU_SSO_ENABLED
        or not identity
        or not grant
        or not user.is_active
        or user.auth_version != auth_version
        or grant.employee_no != identity.employee_no
        or grant.tenant_key != identity.tenant_key
        or person_access_ended(user.pk)
        or linked_person_access_blocked(user.pk)
    )


def current_actor(request, *, renew=True):
    user = request.user
    if not user.is_authenticated:
        return None
    if not validate_interactive_identity(
        user, request.session.get("iam_identity_id"), request.session.get("iam_auth_version")
    ):
        record_security_event("session_revoked", actor=user, request_id=request.request_id)
        logout(request)
        return None
    if session_past_absolute_cap(request.session):
        logout(request)
        return None
    if renew:
        maybe_renew_interactive_session(request)
    return user


def avatar_file(actor, identity_id, *, version, person_id):
    from django.http import Http404

    from modules.hr.services import visible_directory_people
    from modules.integration.services import open_avatar

    if person_id is not None and not visible_directory_people(actor).filter(pk=person_id).exists():
        raise Http404
    return open_avatar(identity_id=identity_id, version=version, person_id=person_id)


def session_info(request):
    user = current_actor(request, renew=False)
    grant = LoginGrant.objects.get(user=user) if user else None
    return {
        "authenticated": bool(user),
        "sso_enabled": settings.FEISHU_SSO_ENABLED,
        "configured": sso_configured(),
        "user": {
            "id": user.pk,
            "display_name": user_display_names([user.pk])[user.pk],
            **login_avatar_status(request.session["iam_identity_id"], user.last_login),
            "employee_no": grant.employee_no,
            "permissions": sorted(user.get_all_permissions()),
        }
        if user
        else None,
    }


def end_session(request):
    record_security_event("logout", actor=request.user, request_id=request.request_id)
    logout(request)


@transaction.atomic
def provision_access(*, tenant_key, employee_no, display_name, administrator=False):
    if not all(
        isinstance(value, str) and value.strip()
        for value in (tenant_key, employee_no, display_name)
    ):
        raise ValueError("Tenant, employee number and display name are required")
    if len(tenant_key) > 128 or len(employee_no) > 64 or len(display_name) > 128:
        raise ValueError("Identity field exceeds maximum length")
    lock_structure_mutation()
    # 不自动更新既有授权或抢占已使用的工号。
    user = User(
        username=f"feishu_{uuid4().hex}", is_staff=administrator, is_superuser=administrator
    )
    user.set_unusable_password()
    user.save()
    grant = LoginGrant.objects.create(
        user=user,
        tenant_key=tenant_key.strip(),
        employee_no=employee_no.strip(),
        display_name=display_name.strip(),
    )
    # 可信 CLI 的操作者不是该新员工；不伪造“员工给自己开权限”。
    record_security_event("access_provisioned", target_user=user)
    queue_grant_avatar(grant.pk)
    return grant


@transaction.atomic
def disable_access(*, user_id, actor):
    if not isinstance(actor, User) or actor._state.adding:
        raise PermissionDenied
    lock_structure_mutation()
    actor = interactive_user(actor)
    if not actor or not actor.is_superuser:
        raise PermissionDenied
    # 与登录一致：先锁授权记录，再锁用户，避免反向加锁死锁。
    grant = LoginGrant.objects.select_for_update().get(user_id=user_id)
    user = User.objects.select_for_update().get(pk=user_id)
    LoginGrant.objects.filter(pk=grant.pk).update(is_active=False, updated_at=timezone.now())
    User.objects.filter(pk=user.pk).update(is_active=False, auth_version=F("auth_version") + 1)
    record_security_event("access_disabled", actor=actor, target_user=user)


from .finance_field_catalog import mask_finance_value  # noqa: E402, F401
from .use_cases.application_authorization import (  # noqa: E402, F401
    APPLICATION_OPERATIONS,
    application_authorization,
    application_entry_allowed,
    application_has_permission,
    application_scope_allows,
    application_scope_filter,
    routing_identity_ready,
)
from .use_cases.finance_authorization import (  # noqa: E402, F401
    FinanceAuthorization,
    finance_authorization,
    finance_field_access,
    finance_workspace_allowed,
    require_finance_fields,
    require_finance_resource,
    require_finance_workspace,
)
from .use_cases.finance_permission_conversion import (  # noqa: E402, F401
    apply_finance_field_permissions,
    preview_finance_field_permissions,
)
from .use_cases.permission_refinement_conversion import (  # noqa: E402, F401
    apply_permission_refinements,
    preview_permission_refinements,
)
from .use_cases.quotation_bypass_conversion import (  # noqa: E402, F401
    apply_quotation_bypass_conversion,
    preview_quotation_bypass_conversion,
)


def cli_validate_grant(grant_id):
    """Revalidate the original plan grant through the public IAM boundary."""
    from .models import CliGrant
    from .use_cases.cli_credentials import valid_grant

    grant = CliGrant.objects.select_related("actor").filter(pk=grant_id).first()
    if grant is None:
        from erp_server.cli import CliError

        raise CliError("AUTHENTICATION_REQUIRED")
    return valid_grant(grant)


def company_existing_department_valid(department_id, company_id, context):
    """已有业务关系检查；新业务选择请继续使用company_department_valid。"""
    from .use_cases.company_qualification import existing_department_valid

    return existing_department_valid(department_id, company_id, context)


def active_users_by_feishu_employee_number(tenant_key, employee_numbers):
    """Resolve only the pre-provisioned company tenant and exact employee numbers."""
    grants = LoginGrant.objects.filter(
        tenant_key=tenant_key,
        employee_no__in=employee_numbers,
        is_active=True,
        user__is_active=True,
    ).select_related("user")
    return {grant.employee_no: grant.user for grant in grants}


from .use_cases.part_time_settlement_access import (  # noqa: E402
    part_time_settlement_actor as part_time_settlement_actor,
)
from .use_cases.part_time_settlement_access import (  # noqa: E402
    part_time_settlement_all_allowed as part_time_settlement_all_allowed,
)


def is_training_checkout_callback(request, state):
    """The shared Feishu redirect URI also carries HR training checkout OAuth states."""
    from modules.hr import services as hr_services

    return hr_services.is_training_checkout_callback(request, state)


def complete_training_checkout_oauth(request, *, state, code, error=""):
    from modules.hr import services as hr_services

    return hr_services.complete_checkout_oauth(request, state=state, code=code, error=error)


from .use_cases.lifecycle_access import (  # noqa: E402
    access_ended_person_ids as access_ended_person_ids,
)
