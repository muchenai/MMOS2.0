"""检出错放模型、重复注册、字段丢失及历史迁移改写。"""

import hashlib
from pathlib import Path

import pytest
from django.apps import apps
from django.db.migrations.state import ModelState
from django.db.migrations.writer import MigrationWriter
from tests.architecture.ownership_manifest import BASELINE, OWNERSHIP

# Approved explicit model retirements executed via forward DeleteModel migrations.
# ownership_baseline.json and all historical migrations stay immutable.
RETIRED_MODELS = {
    "AuditLog",
    "SensitiveAccessLog",
    "ExportLog",
}
ACTIVE_OWNERSHIP = {name: item for name, item in OWNERSHIP.items() if name not in RETIRED_MODELS}

# Approved project/organization-sync/routing/renewal work authorizes these additive fields only.
# Every frozen original field and migration still must match; unrelated changes fail.
V1_ADDITIONS = {
    "ContractRenewal": {"discovery_key"},
    "Candidate": {
        "source_key",
        "training_department",
        "training_project",
        "work_experience_summary",
    },
    "PendingOnboarding": {
        "person",
        "work_location",
        "work_location_version",
        "work_location_applied_at",
        "next_contract_launch_at",
        "registration_due_at",
    },
    "EmploymentContract": {
        "next_followup_at",
        "render_mode",
        "template_version",
        "dispatch_rule",
        "dispatch_batch",
    },
    "ExternalWorkSubject": {"version", "merged_into"},
    "User": {"is_integration_principal"},
    "FeishuTenant": {"tenant_key", "name"},
    "IntegrationSyncFailure": {
        "batch",
        "item",
        "event",
        "attempt_no",
        "error_code",
        "retryable",
        "occurred_at",
    },
    "PersonnelChange": {
        "source_event",
        "approval_evidence",
        "source_key",
        "company",
        "change_type",
        "effective_at",
        "access_cutoff_at",
        "expected_version",
        "applied_at",
        "error_code",
        "person",
        "assignment",
        "idempotency_key",
        "request_digest",
        "result_version",
    },
    "PersonLifecycleHistory": {
        "person",
        "change",
        "before_employment_status",
        "after_employment_status",
    },
    "ProbationConversion": {"person", "change", "conversion_date"},
    "Resignation": {"person", "change", "last_working_date"},
    "Person": {
        "company",
        "assignment_version",
        "probation_start_date",
        "first_work_date",
        "special_plans",
        "work_experience_summary",
    },
    "EmploymentAssignment": {
        "company",
        "company_name_snapshot",
        "department_name_snapshot",
        "position_name_snapshot",
        "manager_name_snapshot",
    },
    "ProjectQuote": {
        "manual_closure",
        "quoted_efficiency",
        "is_deferred_completion",
        "source",
        "source_application",
        "aidp_project_id",
        "aidp_subproject_id",
        "signing_confirmation_result",
        "signing_confirmed_at",
        "signing_file",
        "signing_required_at_review",
        "previous_quote",
        "submit_idempotency_key",
        "submit_request_hash",
        "project",
        "trial_result_revision",
        "round",
        "pricing_method",
        "unit_price",
        "currency",
        "project_plan",
        "theoretical_output",
        "profit_file",
        "profit_url",
        "version",
        "submitted_at",
        "submitted_by",
        "created_by",
        "updated_by",
        "idempotency_key",
        "request_hash",
        "is_legacy",
    },
    "FileObject": {
        "storage_key",
        "original_name",
        "content_type",
        "size",
        "checksum",
        "uploader",
        "project",
        "purpose",
        "storage_backend",
        "storage_location",
        "owner_kind",
        "owner_reference",
    },
    "ApprovalTask": {
        "progress",
        "instance",
        "initiator",
        "handled_by",
        "round",
        "handled_at",
        "routing_version",
        "assignment_version",
        "quotation_policy_version",
    },
    "Customer": {
        "project_prefix",
        "requires_quotation_signing",
        "customer_full_name",
        "taxpayer_id",
        "payment_terms_days",
        "contact_name",
        "invoice_project_name",
        "tax_classification_code",
        "version",
    },
    "Project": {
        "quoted_efficiency",
        "requires_trial",
        "quotation_timing",
        "company",
        "member_permission_defaults",
        "member_permission_revision",
        "flow_revision",
        "first_started_at",
        "project_origin",
        "historical_import_metadata",
        "project_type",
        "terminal",
        "customer_manager",
        "project_tag",
        "deputy_pm",
        "mentor_pm",
        "execution_plan",
        "commercial_workflow_version",
        "requirement",
        "purpose",
        "pm",
        "parent",
        "remarks",
        "management_document_url",
        "key_progress",
        "business_type",
        "confidentiality_level",
        "risk_level",
        "version",
        "is_legacy",
    },
    "ProjectRequirement": {
        "creation_token",
        "creation_fingerprint",
        "flow_revision",
        "expires_at",
        "unpublished_at",
        "unpublish_source",
        "unpublish_reason",
        "requirement_code",
        "name",
        "source_text",
        "customer",
        "business_type",
        "confidentiality_level",
        "business_tags",
        "domain_knowledge",
        "languages",
        "tool_capabilities",
        "rule_document_url",
        "claim_deadline",
        "personnel_profile",
        "headcount",
        "personnel_level",
        "expected_city",
        "resource_start_date",
        "resource_end_date",
        "target_efficiency",
        "target_accuracy",
        "accepts_part_time",
        "daily_hours",
        "pricing_method",
        "version",
        "is_legacy",
    },
    "ProjectInitiationRequest": {
        "initiation_source",
        "source_requirement",
        "flow_revision",
        "project_type",
        "parent",
        "parent_version",
        "inheritance_snapshot",
        "quotation",
        "project",
        "requirement",
        "responsible_pm",
        "version",
        "actor",
        "idempotency_key",
        "request_hash",
        "snapshot",
    },
    "ProjectTrial": {
        "confirmation_round",
        "evidence_text",
        "evidence_url",
        "failure_category",
        "failure_description",
        "failure_flow",
        "failure_reason_code",
        "failure_revision",
        "responsibility_code",
        "responsibility",
        "project",
        "result",
        "started_at",
        "first_result_at",
        "retrospective_completed_at",
        "failure_reason",
        "retrospective_content",
        "lessons_learned",
        "improvement_actions",
        "material_url",
        "version",
    },
    "RecruitmentDemand": {
        "demand_type",
        "project",
        "trial",
        "initiation_application",
        "requested_by",
        "headcount",
        "requirement_text",
        "dispatch_status",
        "idempotency_key",
        "request_hash",
        "error_code",
        "external_provider",
        "external_request_id",
        "attempt_count",
        "last_error_at",
        "version",
    },
    "IntegrationInboxEvent": {
        "approval_created_at",
        "execution_job",
        "execution_policy_version",
        "transport",
        "config",
        "config_version",
        "app_id",
        "tenant",
        "external_event_id",
        "instance_code",
        "approval_code",
        "approval_status",
        "worker_token",
        "lease_until",
        "next_attempt_at",
        "enqueue_attempts",
        "round_attempt_count",
        "provider",
        "event_key",
        "resource_kind",
        "external_request_id",
        "correlation_key",
        "event_version",
        "payload_hash",
        "verified_at",
        "occurred_at",
        "attempt_count",
        "error_code",
        "last_error_at",
        "processed_at",
    },
    "IntegrationSyncBatch": {
        "schema_version",
        "config",
        "config_version",
        "request_key",
        "tenant",
        "app_id",
        "direction",
        "version",
        "preview_digest",
        "authorization_version",
        "master_data_digest",
        "completed_at",
        "mode",
        "tenant_key",
        "requested_by",
        "confirmed_by",
        "confirmed_at",
        "error_code",
    },
    "ApprovalInstance": {
        "approval_type",
        "object_type",
        "object_id",
        "current_round",
        "decided_at",
    },
    "ApprovalAction": {
        "instance",
        "actor",
        "decision",
        "reason",
        "round",
        "application_version",
        "decided_at",
    },
}

FROZEN_PROJECT_STATUS_CHOICES = [
    ("WAITING_TRIAL", "待试标"),
    ("TRIAL", "试标中"),
    ("QUOTING", "报价中"),
    ("ESTABLISHED", "已立项"),
    ("OPERATING", "执行中"),
    ("ACCEPTING", "验收中"),
    ("SETTLING", "结算中"),
    ("CLOSED", "已结项"),
    ("VOIDED", "已作废"),
    ("CANCELLED", "已取消"),
]


def _freeze_original_status_choices(model_name, fields):
    if model_name == "IntegrationInboxEvent":
        field = fields["status"].clone()
        field.choices = None
        fields["status"] = field
        return fields
    names = {
        "Project": ("status",),
        "ProjectStatusHistory": ("from_status", "to_status"),
    }.get(model_name, ())
    for name in names:
        field = fields[name].clone()
        field.choices = FROZEN_PROJECT_STATUS_CHOICES
        if model_name == "Project":
            # annotation.0145 explicitly changed the initial project status.
            # Its complete current field is checked against that migration below.
            field.default = "WAITING_TRIAL"
        fields[name] = field
    return fields


@pytest.mark.parametrize("old_name", ACTIVE_OWNERSHIP)
def test_owned_model_preserves_storage_contract(old_name):
    expected = ACTIVE_OWNERSHIP[old_name]
    registered = list(apps.get_app_config(expected["app"]).get_models())
    model = next((m for m in registered if m.__name__ == expected["name"]), None)
    assert model is not None, f"{old_name} must be owned by {expected['app']}"
    assert model._meta.db_table == expected["table"]
    assert [m for m in apps.get_models() if m._meta.db_table == expected["table"]] == [model]
    fields = ModelState.from_model(model).fields
    additions = V1_ADDITIONS.get(old_name, set())
    assert additions <= fields.keys()
    original_fields = _freeze_original_status_choices(
        old_name,
        {key: value for key, value in fields.items() if key not in additions},
    )
    assert MigrationWriter.serialize(original_fields)[0] == expected["state"]


def test_approval_task_routing_fields_match_additive_migration_contract():
    from importlib import import_module

    from django.db import migrations, models

    model = apps.get_model("approval", "ApprovalTask")
    routing = model._meta.get_field("routing_version")
    assert isinstance(routing, models.ForeignKey)
    assert routing.null and routing.blank
    assert routing.remote_field.model._meta.label_lower == "approval.projectapprovalpolicyversion"
    assert routing.remote_field.on_delete is models.PROTECT
    assignment = model._meta.get_field("assignment_version")
    assert assignment.get_internal_type() == "PositiveIntegerField"
    assert assignment.default == 0
    assert not assignment.null
    legacy_task = model()
    assert legacy_task.routing_version_id is None
    assert legacy_task.assignment_version == 0

    migration = import_module("modules.approval.migrations.0005_project_routing").Migration
    declared = {
        operation.name: operation.field
        for operation in migration.operations
        if isinstance(operation, migrations.AddField) and operation.model_name == "approvaltask"
    }
    assert declared.keys() == {"routing_version", "assignment_version"}
    runtime = ModelState.from_model(model).fields
    actual_state = MigrationWriter.serialize({name: runtime[name] for name in declared})[0]
    expected_state = MigrationWriter.serialize(declared)[0]
    assert actual_state == expected_state


def test_renewal_discovery_key_matches_additive_migration_contract():
    from importlib import import_module

    from django.db import migrations, models

    model = apps.get_model("hr", "ContractRenewal")
    field = model._meta.get_field("discovery_key")
    assert isinstance(field, models.CharField)
    assert field.null and field.blank and field.unique
    assert field.max_length == 128
    assert model().discovery_key is None
    migration = import_module("modules.hr.migrations.0061_renewal_discovery_key").Migration
    fields = {
        operation.name: operation.field
        for operation in migration.operations
        if isinstance(operation, migrations.AddField) and operation.model_name == "contractrenewal"
    }
    assert fields.keys() == {"discovery_key"}
    runtime = ModelState.from_model(model).fields
    assert (
        MigrationWriter.serialize({name: runtime[name] for name in fields})[0]
        == (MigrationWriter.serialize(fields)[0])
    )


@pytest.mark.parametrize(
    ("app_label", "model_name", "migration_name", "field_names"),
    [
        (
            "annotation",
            "Customer",
            "0070_customer_financial_details",
            {"customer_full_name", "taxpayer_id", "payment_terms_days"},
        ),
        (
            "annotation",
            "Project",
            "0073_revision7_startup_foundation",
            {"flow_revision", "first_started_at"},
        ),
        (
            "annotation",
            "ProjectRequirement",
            "0073_revision7_startup_foundation",
            {"flow_revision"},
        ),
        (
            "annotation",
            "ProjectInitiationRequest",
            "0073_revision7_startup_foundation",
            {"flow_revision"},
        ),
        ("annotation", "ProjectTrial", "0074_revision7_trial_responsibility", {"responsibility"}),
        (
            "annotation",
            "ProjectTrialResultRevision",
            "0074_revision7_trial_responsibility",
            {"responsibility"},
        ),
        ("annotation", "Project", "0117_company_project_links", {"company"}),
        (
            "annotation",
            "Project",
            "0143_project_member_permissions",
            {"member_permission_defaults"},
        ),
        (
            "annotation",
            "Project",
            "0144_project_member_permission_revision",
            {"member_permission_revision"},
        ),
        ("annotation", "Project", "0178_retire_trial_failure_confirmation", {"status"}),
        ("annotation", "Project", "0177_quoted_efficiency", {"quoted_efficiency"}),
        (
            "annotation",
            "ProjectQuote",
            "0181_manual_closure_and_supplementary_quotation",
            {"manual_closure"},
        ),
        ("annotation", "ProjectQuote", "0177_quoted_efficiency", {"quoted_efficiency"}),
        (
            "annotation",
            "Project",
            "0173_project_lifecycle_219",
            {"requires_trial", "quotation_timing"},
        ),
        (
            "annotation",
            "ProjectInitiationRequest",
            "0173_project_lifecycle_219",
            {"initiation_source", "source_requirement"},
        ),
        ("annotation", "ProjectQuote", "0173_project_lifecycle_219", {"is_deferred_completion"}),
        ("approval", "ApprovalTask", "0007_project_lifecycle_219", {"progress"}),
        (
            "annotation",
            "ProjectRequirement",
            "0127_requirement_creation_idempotency",
            {"creation_token", "creation_fingerprint"},
        ),
        ("hr", "Candidate", "0027_candidate_source_key", {"source_key"}),
        (
            "hr",
            "Candidate",
            "0032_candidate_training_scope",
            {"training_department", "training_project"},
        ),
        (
            "hr",
            "PendingOnboarding",
            "0022_onboarding_work_location",
            {"person", "work_location", "work_location_version"},
        ),
        (
            "hr",
            "PendingOnboarding",
            "0023_onboarding_location_application",
            {"work_location_applied_at"},
        ),
        (
            "hr",
            "PendingOnboarding",
            "0036_contract_launch_recovery_and_offer_material",
            {"next_contract_launch_at"},
        ),
        ("hr", "PendingOnboarding", "0045_formal_registration_due", {"registration_due_at"}),
        (
            "hr",
            "Person",
            "0064_personnel_dates_and_plans",
            {"probation_start_date", "first_work_date", "special_plans"},
        ),
        (
            "hr",
            "Candidate",
            "0070_work_experience_extraction",
            {"work_experience_summary"},
        ),
        (
            "hr",
            "Person",
            "0070_work_experience_extraction",
            {"work_experience_summary"},
        ),
        (
            "hr",
            "EmploymentContract",
            "0029_employment_contract_followup_and_original_permission",
            {"next_followup_at"},
        ),
    ],
)
def test_approved_fields_match_migration_contract(
    app_label, model_name, migration_name, field_names
):
    from importlib import import_module

    from django.db import migrations

    model = apps.get_model(app_label, model_name)
    migration = import_module(f"modules.{app_label}.migrations.{migration_name}").Migration
    operation_type = (
        migrations.AlterField
        if migration_name == "0178_retire_trial_failure_confirmation"
        else migrations.AddField
    )
    declared = {
        operation.name: operation.field
        for operation in migration.operations
        if isinstance(operation, operation_type) and operation.model_name == model_name.lower()
    }
    assert declared.keys() == field_names
    runtime = ModelState.from_model(model).fields
    assert (
        MigrationWriter.serialize({name: runtime[name] for name in field_names})[0]
        == (MigrationWriter.serialize(declared)[0])
    )
    if "flow_revision" in field_names:
        assert model().flow_revision == 1  # Existing records never opt into revision7 implicitly.
    if "first_started_at" in field_names:
        assert model().first_started_at is None


def test_trial_result_revision_has_structured_ownership_contract():
    model = apps.get_model("annotation", "ProjectTrialResultRevision")
    assert model._meta.db_table == "project_trial_result_revision"
    assert {
        "trial",
        "revision",
        "result",
        "failure_reason",
        "lessons_learned",
        "improvement_actions",
        "material_url",
        "is_correction",
        "reason",
        "recorded_by",
        "recorded_at",
    } <= {field.name for field in model._meta.fields}


def test_quotation_policy_version_is_an_independent_additive_task_reference():
    from importlib import import_module

    from django.db import migrations, models

    model = apps.get_model("approval", "ApprovalTask")
    field = model._meta.get_field("quotation_policy_version")
    assert isinstance(field, models.ForeignKey)
    assert field.null and field.blank
    assert field.remote_field.model._meta.label_lower == "approval.quotationapprovalpolicyversion"
    assert field.remote_field.on_delete is models.PROTECT
    assert model().quotation_policy_version_id is None
    assert model().routing_version_id is None
    migration = import_module(
        "modules.approval.migrations.0006_quotationapprovalpolicy_and_more"
    ).Migration
    additions = {
        operation.name: operation.field
        for operation in migration.operations
        if isinstance(operation, migrations.AddField) and operation.model_name == "approvaltask"
    }
    assert additions.keys() == {"quotation_policy_version"}
    runtime = ModelState.from_model(model).fields
    assert (
        MigrationWriter.serialize({name: runtime[name] for name in additions})[0]
        == (MigrationWriter.serialize(additions)[0])
    )
    assert not any(
        isinstance(operation, migrations.DeleteModel | migrations.RemoveField)
        for operation in migration.operations
    )


def test_historical_migrations_are_unchanged():
    root = Path(__file__).resolve().parents[3]
    for item in BASELINE["migrations"]:
        # CRLF/LF conversion is Git's normal checkout behavior, not a migration edit.
        contents = (root / item["path"]).read_bytes().replace(b"\r\n", b"\n")
        assert hashlib.sha256(contents).hexdigest() == item["hash"], item["path"]


def test_active_login_identity_remains_separate():
    active = apps.get_model("iam", "FeishuIdentity")
    assert active._meta.db_table == "iam_feishuidentity"
    assert {"app_id", "tenant_key", "open_id", "employee_no"} <= {
        field.name for field in active._meta.fields
    }


@pytest.mark.parametrize(
    "old_name", [name for name, item in ACTIVE_OWNERSHIP.items() if "details" in item["state"]]
)
def test_legacy_model_display_does_not_expose_json(old_name):
    expected = ACTIVE_OWNERSHIP[old_name]
    model = apps.get_model(expected["app"], expected["name"])
    row = model(pk=123, details={"secret": "never-display"})
    assert str(row) == f"{expected['name']}:123"


def test_retired_audit_legacy_models_are_deleted_via_migration():
    from importlib import import_module

    from django.db import migrations

    audit_model_names = {model.__name__ for model in apps.get_app_config("audit").get_models()}
    assert RETIRED_MODELS.isdisjoint(audit_model_names)
    for model in apps.get_models():
        assert model._meta.db_table not in {"audit_log", "sensitive_access_log", "export_log"}

    migration = import_module("modules.audit.migrations.0009_delete_legacy_audit_models").Migration
    assert migration.dependencies == [
        ("audit", "0008_auditevent_client_source_auditevent_command_id_and_more"),
    ]
    deleted = {
        operation.name
        for operation in migration.operations
        if isinstance(operation, migrations.DeleteModel)
    }
    assert deleted == RETIRED_MODELS
