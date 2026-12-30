"""Output-specific authorization, schema validation and versioned source replacement."""

from datetime import timedelta
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit
from uuid import uuid4

from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.db.models import F, Q
from django.shortcuts import get_object_or_404
from django.utils import timezone
from ninja.errors import HttpError

from modules.annotation.project_roles import assignment_people, is_project_operator, operator_filter
from modules.iam.services import (
    active_person_id,
    business_authorization_summary,
    business_permissions_enabled,
    project_authorization_summary,
)
from modules.iam.services import (
    business_permission_scope as business_permission_scope,
)
from modules.integration import services as integration
from modules.integration.models import FileObject

from ..models import (
    Project,
    ProjectOutputConfiguration,
    ProjectOutputConfigurationEvent,
    ProjectOutputSyncJob,
)
from .member_permissions import member_allows, member_project_ids
from .output_mapping import preview_mapping
from .output_source_validation import (
    OUTPUT_REQUIRED_COLUMNS,
    SOURCE_ERROR_MESSAGES,
    validate_output_headers,
)
from .project_read_authorization import ProjectReadAuthorization

VIEW = "annotation.view_project_output_configuration"
MANAGE = "annotation.manage_project_output_configuration"

LEASE_SECONDS = 120


def _scope(actor, write=False, authorization=None, granular=None):
    if not actor.is_active or actor.is_integration_principal:
        return "none"
    granular = business_permissions_enabled() if granular is None else granular
    if authorization is None:
        authorization = (
            business_authorization_summary(actor)
            if granular
            else project_authorization_summary(actor, permission_codes=(VIEW, MANAGE))
        )["scopes"]
    scopes = [authorization.get(MANAGE, "none")]
    if granular:
        if not write:
            scopes.append(authorization.get(VIEW, "none"))
    else:
        change = authorization.get("annotation.change_project", "none")
        scopes.append("self" if change != "none" else "none")
        if not write:
            scopes.extend(
                [
                    authorization.get(VIEW, "none"),
                    authorization.get("annotation.manage_all_projects", "none"),
                ]
            )
    if "all" in scopes or "self" in scopes and "all_except_self" in scopes:
        return "all"
    return next((v for v in scopes if v != "none"), "none")


def source_scope_filter(scope, person, member_ids, *, granular):
    delegated = Q(pk__in=member_ids)
    if scope == "all":
        return Q()
    if scope == "self" and person:
        return (Q(pm_id=person) if granular else operator_filter(person)) | delegated
    if scope == "all_except_self":
        return ~operator_filter(person) | delegated
    return delegated


def source_scope_allows(scope, person, project, delegated, *, granular):
    if delegated or scope == "all":
        return True
    if scope == "all_except_self":
        return not is_project_operator(project, person)
    return (
        scope == "self"
        and person is not None
        and (project.pm_id == person if granular else is_project_operator(project, person))
    )


def output_allowed(
    actor,
    project,
    *,
    write=False,
    authorization=None,
    person_id=None,
    member_ids=None,
    granular=None,
):
    if isinstance(authorization, ProjectReadAuthorization):
        # The caller owns this snapshot for one read, including a missing person link.
        granular = authorization.granular
        scope = _scope(actor, write, authorization.scopes, granular=granular)
        person = authorization.person_id
        delegated = "output_config" in authorization.member_permissions_for_project(
            actor, project.pk
        )
    else:
        granular = business_permissions_enabled() if granular is None else granular
        scope = _scope(actor, write, authorization, granular=granular)
        person = person_id if person_id is not None else active_person_id(actor)
        delegated = granular and (
            project.pk in member_ids
            if member_ids is not None
            else member_allows(actor, project, "output_config")
        )
    return source_scope_allows(scope, person, project, delegated, granular=granular)


def output_project(actor, project_id, *, write=False, lock=False):
    if lock:
        from modules.organization.services import lock_structure_mutation

        lock_structure_mutation()
    rows = Project.objects.select_for_update(no_key=True) if lock else Project.objects
    project = get_object_or_404(rows, pk=project_id)
    if not output_allowed(actor, project, write=write):
        raise PermissionDenied
    return project


def _projects(actor, *, authorization=None, person_id=None, member_ids=None, granular=None):
    granular = business_permissions_enabled() if granular is None else granular
    scope = _scope(actor, authorization=authorization, granular=granular)
    member_ids = member_project_ids(actor, "output_config") if member_ids is None else member_ids
    if scope == "none" and not member_ids:
        raise PermissionDenied
    rows = (
        Project.objects.select_related("pm")
        .prefetch_related("role_assignments__person")
        .order_by("-created_at", "-project_id")
    )
    person = person_id if person_id is not None else active_person_id(actor)
    return rows.filter(source_scope_filter(scope, person, member_ids, granular=granular))


def _result(
    actor,
    project,
    row,
    *,
    authorization=None,
    person_id=None,
    latest_job=None,
    member_ids=None,
    granular=None,
):
    locator = row.locator if row else {}
    status = row.source_status if row else "UNCONFIGURED"
    if latest_job is None:
        latest_job = (
            ProjectOutputSyncJob.objects.filter(
                project=project, logical_source_id=row.logical_source_id if row else ""
            )
            .order_by("-requested_at", "-pk")
            .values("status", "source_version", "schema_attempts")
            .first()
            or {}
        )
    attempts = (
        latest_job.get("schema_attempts", [])
        if row and latest_job.get("source_version") == row.version
        else []
    )
    schema = attempts[-1] if attempts else {}
    mapping_state = (
        preview_mapping(row.present_columns, row.field_mapping)
        if row
        else {
            "required_columns": list(OUTPUT_REQUIRED_COLUMNS),
            "missing_required_columns": list(OUTPUT_REQUIRED_COLUMNS) + ["工号", "人员类型"],
        }
    )
    return dict(
        project_id=project.pk,
        quantity_basis=row.quantity_basis if row else "OUTPUT",
        metric_version=row.metric_version if row else 0,
        version=row.version if row else 0,
        table_url=row.table_url if row else "",
        kind=row.kind if row else "FEISHU",
        status=status,
        collection_status=latest_job.get("status", "NOT_CONNECTED"),
        schema_status=schema.get("status", "NOT_READ"),
        schema_error_code=schema.get("error_code", ""),
        can_edit=output_allowed(
            actor,
            project,
            write=True,
            authorization=authorization,
            person_id=person_id,
            member_ids=member_ids,
            granular=granular,
        ),
        sync_ready=bool(row and status == "CONFIGURED" and row.validated_at),
        logical_source_id=row.logical_source_id if row else "",
        resource_kind=locator.get("kind", ""),
        document_id=locator.get("document_id", ""),
        table_id=locator.get("table_id", ""),
        view_id=locator.get("view_id", ""),
        field_mapping=row.field_mapping if row else {},
        present_columns=row.present_columns if row else [],
        missing_columns=row.missing_columns if row else [],
        required_columns=mapping_state["required_columns"],
        missing_required_columns=mapping_state["missing_required_columns"],
        file_id=row.file_id if row else None,
        file_name=row.file_name if row else "",
        sheet_name=row.sheet_name if row else "",
        validated_at=row.validated_at if row else None,
        sync_effective_from=row.sync_effective_from if row else None,
    )


def output_configuration(actor, project_id):
    granular = business_permissions_enabled()
    scopes = (
        business_authorization_summary(actor)
        if granular
        else project_authorization_summary(actor, permission_codes=(VIEW, MANAGE))
    )["scopes"]
    person_id = active_person_id(actor)
    project = get_object_or_404(Project, pk=project_id)
    member_ids = member_project_ids(actor, "output_config") if granular else set()
    if not output_allowed(
        actor,
        project,
        authorization=scopes,
        person_id=person_id,
        member_ids=member_ids,
        granular=granular,
    ):
        raise PermissionDenied
    row = ProjectOutputConfiguration.objects.filter(project=project).first()
    return _result(
        actor,
        project,
        row,
        authorization=scopes,
        person_id=person_id,
        member_ids=member_ids,
        granular=granular,
    )


def output_sources(actor, *, search="", state="", offset=0, limit=20):
    if state not in {"", "UNCONFIGURED", "CONFIGURED", "DISABLED", "NEEDS_VALIDATION"}:
        raise HttpError(422, "来源状态无效")
    granular = business_permissions_enabled()
    scopes = (
        business_authorization_summary(actor)
        if granular
        else project_authorization_summary(actor, permission_codes=(VIEW, MANAGE))
    )["scopes"]
    person_id = active_person_id(actor)
    member_ids = member_project_ids(actor, "output_config") if granular else set()
    projects = _projects(
        actor, authorization=scopes, person_id=person_id, member_ids=member_ids, granular=granular
    )
    if search:
        projects = projects.filter(
            Q(project_name__icontains=search) | Q(project_code__icontains=search)
        )
    if state == "UNCONFIGURED":
        projects = projects.filter(
            Q(projectoutputconfiguration__isnull=True)
            | Q(projectoutputconfiguration__source_status="UNCONFIGURED")
        )
    elif state:
        projects = projects.filter(projectoutputconfiguration__source_status=state)
    count = projects.count()
    selected = list(projects[offset : offset + limit])
    configs = {
        r.project_id: r for r in ProjectOutputConfiguration.objects.filter(project__in=selected)
    }
    items = []
    latest = {
        job["project_id"]: job
        for job in ProjectOutputSyncJob.objects.filter(
            project__in=selected,
            logical_source_id=F("project__projectoutputconfiguration__logical_source_id"),
        )
        .order_by("project_id", "-requested_at", "-pk")
        .distinct("project_id")
        .values("project_id", "status", "source_version", "schema_attempts")
    }
    for p in selected:
        result = _result(
            actor,
            p,
            configs.get(p.pk),
            authorization=scopes,
            person_id=person_id,
            latest_job=latest.get(p.pk, {}),
            member_ids=member_ids,
            granular=granular,
        )
        result.update(
            project_code=p.project_code,
            project_name=p.project_name,
            pm_name=p.pm.name if p.pm else "",
            pa_name=assignment_people(p)["pa_name"],
        )
        items.append(result)
    return dict(count=count, items=items)


def output_source_project_options(actor, *, search=""):
    page = output_sources(actor, search=search, limit=100)
    return dict(
        count=page["count"],
        items=[
            {k: r[k] for k in ("project_id", "project_code", "project_name", "can_edit")}
            for r in page["items"]
        ],
    )


def _version(row, expected):
    if expected != (row.version if row else 0):
        raise HttpError(409, "产出配置已更新，请刷新重试")


def _state(row):
    return dict(
        version=row.version,
        kind=row.kind,
        status=row.source_status,
        logical_source_id=row.logical_source_id,
        table_url=row.table_url,
        locator=row.locator,
        file_id=row.file_id,
        file_checksum=row.file_checksum,
        sheet_name=row.sheet_name,
        field_mapping=row.field_mapping,
        present_columns=row.present_columns,
        missing_columns=row.missing_columns,
        validated_at=row.validated_at.isoformat() if row.validated_at else None,
        sync_effective_from=(
            row.sync_effective_from.isoformat() if row.sync_effective_from else None
        ),
    )


def _record_validation_failure(actor, project_id, kind, error):
    from modules.audit.services import record_business_operation

    code = str(error) if str(error) in SOURCE_ERROR_MESSAGES else "source_validation_failed"
    record_business_operation(
        actor=actor,
        action="project.output_source_validation_failed",
        object_type="project",
        object_id=project_id,
        after={
            "source_kind": kind,
            "error_code": code,
            "missing_columns": [
                name
                for name in getattr(error, "missing_columns", ())
                if name in integration.OUTPUT_COLUMNS
            ],
        },
        reason=SOURCE_ERROR_MESSAGES[code],
    )


def save_output_source(
    actor, project_id, data, *, _project_for_update=None, _before_publish=None, on_publish=None
):
    mapping = data.get("field_mapping", {})
    if mapping and data.get("mapping_confirmed") is not True:
        raise HttpError(422, "请显式确认字段映射")
    kind = data.get("kind", "FEISHU")
    if kind not in {"FEISHU", "FILE"}:
        raise HttpError(422, "来源类型无效")
    url = data.get("table_url", "").strip()
    disable = kind == "FEISHU" and not url
    token = uuid4().hex
    # Reserve a bounded lease under a short project lock, then release before external IO.
    # This command owns its transaction boundaries. In particular, failure
    # audit must not be enrolled in a caller's subsequently rolled-back atomic.
    # Django permits its own TestCase wrapper, but rejects real nested callers.
    with transaction.atomic(durable=True):
        project = (
            _project_for_update()
            if _project_for_update
            else output_project(actor, project_id, write=True, lock=True)
        )
        row = ProjectOutputConfiguration.objects.filter(project=project).first()
        _version(row, data["version"])
        now = timezone.now()
        if (
            row
            and row.validation_token
            and row.validation_expires_at
            and row.validation_expires_at > now
        ):
            raise HttpError(409, "来源正在校验，请稍后重试")
        if not row:
            row = ProjectOutputConfiguration.objects.create(
                project=project, updated_by=actor, version=0, source_status="UNCONFIGURED"
            )
        row.validation_token = token
        row.validation_expires_at = now + timedelta(seconds=LEASE_SECONDS)
        row.save(update_fields=["validation_token", "validation_expires_at"])
    publishing_receipt = False
    try:
        locator = {}
        file = None
        snapshot = None
        if not disable:
            if kind == "FEISHU":
                resolved = integration.resolve_project_output_source(url)
                # Pin the verified resource so subsequent reads use the same sheet or view.
                parts = urlsplit(url)
                query = dict(parse_qsl(parts.query))
                query.update(
                    {"sheet": resolved.table_id}
                    if resolved.kind == "SHEETS"
                    else {"table": resolved.table_id, "view": resolved.view_id}
                )
                url = urlunsplit(parts._replace(query=urlencode(query)))
                locator = {
                    k: getattr(resolved, k) for k in ("kind", "document_id", "table_id", "view_id")
                }
                snapshot = integration.read_project_table_source(
                    resolved, schema_only=True, field_mapping=mapping
                )
            else:
                file = FileObject.objects.filter(
                    pk=data.get("file_id"), project_id=project_id, purpose="OUTPUT", status="READY"
                ).first()
                if not file:
                    raise HttpError(422, "请选择本项目可用的产出文件")
                snapshot = integration.inspect_project_output_file(
                    file.storage_key,
                    file.original_name,
                    sheet_name=data.get("sheet_name", ""),
                    field_mapping=mapping,
                    file_id=file.pk,
                )
                locator = {"kind": "FILE"}
            if snapshot.errors or not snapshot.complete:
                raise integration.ProjectTableSourceError("source_validation_failed")
        try:
            mapping_preview = preview_mapping(snapshot.headers if snapshot else (), mapping)
        except HttpError:
            # Mapping errors are controlled local validation failures. Preserve
            # their precise safe response, but never audit raw source labels.
            _record_validation_failure(
                actor,
                project_id,
                kind,
                integration.ProjectTableSourceError("invalid_field_mapping"),
            )
            raise
        if not disable:
            validate_output_headers(mapping_preview["mapped_columns"])
        with transaction.atomic():
            project = (
                _project_for_update()
                if _project_for_update
                else output_project(actor, project_id, write=True, lock=True)
            )
            row = ProjectOutputConfiguration.objects.get(project=project)
            _version(row, data["version"])
            if row.validation_token != token or row.validation_expires_at <= timezone.now():
                raise HttpError(409, "来源校验已失效，请重试")
            if (
                file
                and not FileObject.objects.filter(
                    pk=file.pk,
                    project_id=project_id,
                    purpose="OUTPUT",
                    status="READY",
                    checksum=file.checksum,
                ).exists()
            ):
                raise HttpError(409, "产出文件已变更，请重试")
            before = _state(row)
            row.source_status = "DISABLED" if disable else "CONFIGURED"
            if not disable:
                source_identity = (
                    kind,
                    locator,
                    file.pk if file else None,
                    data.get("sheet_name", ""),
                )
                old_identity = (row.kind, row.locator, row.file_id, row.sheet_name)
                if not row.logical_source_id or source_identity != old_identity and not disable:
                    row.logical_source_id = uuid4().hex
                row.kind = kind
                row.table_url = url if kind == "FEISHU" else ""
                row.locator = locator
                row.file = file
                row.file_name = file.original_name if file else ""
                row.file_checksum = file.checksum if file else ""
                row.sheet_name = data.get("sheet_name", "") if kind == "FILE" else ""
                row.field_mapping = dict(mapping)
                row.present_columns = list(snapshot.headers) if snapshot else []
                row.missing_columns = mapping_preview["missing_columns"] if snapshot else []
                row.validated_at = timezone.now() if snapshot else None
                if "sync_effective_from" in data:
                    row.sync_effective_from = data["sync_effective_from"]
            row.version += 1
            row.updated_by = actor
            row.validation_token = ""
            row.validation_expires_at = None
            row.save()
            from .. import services
            from .personnel_reconciliation import capture_project_output

            if (
                before["status"] != row.source_status
                or before["logical_source_id"] != row.logical_source_id
            ):
                capture_project_output(project_id)
            services.cancel_unstarted_output_sync(project_id, actor_id=actor.pk)
            ProjectOutputConfigurationEvent.objects.create(
                configuration=row,
                actor=actor,
                before_url=before["table_url"],
                after_url=row.table_url,
                before_state=before,
                after_state=_state(row),
                source_version=row.version,
            )
            from modules.audit.services import record_business_operation

            from .output_binding import publish_output_binding

            record_business_operation(
                actor=actor,
                action="project.output_configured",
                object_type="project",
                object_id=project_id,
                before={"version": row.version - 1},
                after={"version": row.version},
            )
            if _before_publish:
                _before_publish(project)
            publish_output_binding(actor, project, row)
            result = _result(actor, project, row)
            if on_publish:
                publishing_receipt = True
                return on_publish(result)
            return result
    except (PermissionDenied, HttpError):
        raise
    except integration.ProjectTableSourceError as error:
        # All configuration atomic blocks have exited before this write.
        # One event per save attempt; preview and adapter retries never call it.
        _record_validation_failure(actor, project_id, kind, error)
        raise HttpError(
            422,
            SOURCE_ERROR_MESSAGES.get(str(error), "来源暂时无法完成校验，请检查访问权限和表格结构"),
        ) from None
    except Exception as error:
        if publishing_receipt:
            raise
        _record_validation_failure(actor, project_id, kind, error)
        raise HttpError(422, "来源暂时无法完成校验，请检查访问权限和表格结构") from None
    finally:
        # Only the holder can release its lease; expired holders cannot clear a replacement.
        ProjectOutputConfiguration.objects.filter(
            project_id=project_id, validation_token=token
        ).update(validation_token="", validation_expires_at=None)


def preview_output_source(actor, project_id, data):
    output_project(actor, project_id, write=True)
    _version(
        ProjectOutputConfiguration.objects.filter(project_id=project_id).first(), data["version"]
    )
    try:
        if data.get("kind", "FEISHU") == "FEISHU":
            locator = integration.resolve_project_output_source(data.get("table_url", "").strip())
            snapshot = integration.read_project_table_source(
                locator, schema_only=True, field_mapping=data.get("field_mapping", {})
            )
        elif data.get("kind") == "FILE":
            file = FileObject.objects.filter(
                pk=data.get("file_id"), project_id=project_id, purpose="OUTPUT", status="READY"
            ).first()
            if not file:
                raise HttpError(422, "请选择本项目可用的产出文件")
            snapshot = integration.inspect_project_output_file(
                file.storage_key,
                file.original_name,
                sheet_name=data.get("sheet_name", ""),
                field_mapping=data.get("field_mapping", {}),
                file_id=file.pk,
            )
        else:
            raise HttpError(422, "来源类型无效")
        if snapshot.errors or not snapshot.complete:
            raise HttpError(422, "来源暂时无法完成校验，请检查访问权限和表格结构")
        return {
            **preview_mapping(snapshot.headers, data.get("field_mapping", {})),
            "read_mode": getattr(snapshot, "read_mode", "STANDARD"),
        }
    except HttpError:
        raise
    except integration.ProjectTableSourceError as error:
        raise HttpError(
            422,
            SOURCE_ERROR_MESSAGES.get(
                str(error), "来源预检失败，请检查权限、准确子表或视图及字段结构"
            ),
        ) from None
    except Exception:
        raise HttpError(422, "来源预检失败，请检查权限、准确子表或视图及字段结构") from None


def output_source_options(actor, project_id, url):
    output_project(actor, project_id, write=True)
    try:
        return dict(options=integration.project_table_source_options(url.strip()))
    except integration.ProjectTableSourceError as error:
        raise HttpError(
            422, SOURCE_ERROR_MESSAGES.get(str(error), "来源选项读取失败，请检查链接与访问权限")
        ) from None
    except Exception:
        raise HttpError(422, "来源选项读取失败，请检查链接与访问权限") from None
