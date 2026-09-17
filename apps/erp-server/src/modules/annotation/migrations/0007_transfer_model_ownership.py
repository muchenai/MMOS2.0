"""搬迁模型状态和权限标签，保留所有物理表及关联主键。

必须完整执行迁移图；禁止在中间状态启动应用或调用 remove_stale_contenttypes。
"""

from django.db import migrations

# 冻结映射：禁止导入运行时模型或配置。
MOVES = (
    ("recruitmentdemand", "hr", "recruitmentdemand"),
    ("recruitmentprofile", "hr", "recruitmentprofile"),
    ("candidate", "hr", "candidate"),
    ("pendingonboarding", "hr", "pendingonboarding"),
    ("candidateapplication", "hr", "candidateapplication"),
    ("interviewrecord", "hr", "interviewrecord"),
    ("candidateskilltag", "hr", "candidateskilltag"),
    ("recruitmentdemandprofile", "hr", "recruitmentdemandprofile"),
    ("personlifecyclehistory", "hr", "personlifecyclehistory"),
    ("employmentcontract", "hr", "employmentcontract"),
    ("personnelchange", "hr", "personnelchange"),
    ("probationconversion", "hr", "probationconversion"),
    ("salaryadjustment", "hr", "salaryadjustment"),
    ("contractrenewal", "hr", "contractrenewal"),
    ("promotiontransfer", "hr", "promotiontransfer"),
    ("identitychange", "hr", "identitychange"),
    ("resignation", "hr", "resignation"),
    ("availabletalent", "hr", "availabletalent"),
    ("salaryprofile", "payroll", "salaryprofile"),
    ("payrollbatch", "payroll", "payrollbatch"),
    ("payrollresult", "payroll", "payrollresult"),
    ("payrollresultitem", "payroll", "payrollresultitem"),
    ("payrollstatement", "payroll", "payrollstatement"),
    ("leaverecord", "hr", "leaverecord"),
    ("timeoffrecord", "hr", "timeoffrecord"),
    ("positioncost", "payroll", "positioncost"),
    ("positioncosthistory", "payroll", "positioncosthistory"),
    ("socialinsurancerecord", "hr", "socialinsurancerecord"),
    ("interninsurance", "hr", "interninsurance"),
    ("fileobject", "integration", "fileobject"),
    ("businessattachment", "integration", "businessattachment"),
    ("feishutenant", "integration", "feishutenant"),
    ("feishuidentity", "iam", "legacyfeishuidentity"),
    ("integrationinboxevent", "integration", "integrationinboxevent"),
    ("integrationsyncbatch", "integration", "integrationsyncbatch"),
    ("integrationsyncfailure", "integration", "integrationsyncfailure"),
    ("approvaldefinition", "approval", "approvaldefinition"),
    ("approvalinstance", "approval", "approvalinstance"),
    ("approvaltask", "approval", "approvaltask"),
    ("approvalaction", "approval", "approvalaction"),
    ("datascoperule", "iam", "datascoperule"),
    ("auditlog", "audit", "auditlog"),
    ("sensitiveaccesslog", "audit", "sensitiveaccesslog"),
    ("exportlog", "audit", "exportlog"),
)
DEFAULT_ACTIONS = ("add", "change", "delete", "view")


def move_content_types(apps, schema_editor, *, reverse=False):
    alias = schema_editor.connection.alias
    content_types = apps.get_model("contenttypes", "ContentType").objects.using(alias)
    permissions = apps.get_model("auth", "Permission").objects.using(alias)
    changes = []
    # 先验证全部冲突，任何异常都不自动合并权限或删除 ContentType。
    for old_model, new_app, new_model in MOVES:
        source = ("annotation", old_model)
        target = (new_app, new_model)
        if reverse:
            source, target = target, source
        existing = content_types.filter(app_label=source[0], model=source[1]).first()
        if existing is None:
            continue  # 空库由 post_migrate 创建当前标签。
        if (
            content_types.filter(app_label=target[0], model=target[1])
            .exclude(pk=existing.pk)
            .exists()
        ):
            raise RuntimeError(f"ContentType conflict: {target[0]}.{target[1]}")
        renamed_permissions = []
        if source[1] != target[1]:
            for action in DEFAULT_ACTIONS:
                permission = permissions.filter(
                    content_type_id=existing.pk, codename=f"{action}_{source[1]}"
                ).first()
                if permission is None:
                    continue
                codename = f"{action}_{target[1]}"
                if (
                    permissions.filter(content_type_id=existing.pk, codename=codename)
                    .exclude(pk=permission.pk)
                    .exists()
                ):
                    raise RuntimeError(f"Permission conflict: {target[0]}.{codename}")
                renamed_permissions.append((permission.pk, codename))
        changes.append((existing.pk, target, renamed_permissions))
    for content_type_id, target, renamed_permissions in changes:
        content_types.filter(pk=content_type_id).update(app_label=target[0], model=target[1])
        for permission_id, codename in renamed_permissions:
            permissions.filter(pk=permission_id).update(codename=codename)


def forwards(apps, schema_editor):
    move_content_types(apps, schema_editor)


def backwards(apps, schema_editor):
    move_content_types(apps, schema_editor, reverse=True)


class Migration(migrations.Migration):
    atomic = True
    dependencies = [
        ("annotation", "0006_integrationinboxevent_event_id_and_more"),
        ("hr", "0002_move_owned_models"),
        ("payroll", "0001_move_owned_models"),
        ("approval", "0001_move_owned_models"),
        ("integration", "0001_move_owned_models"),
        ("iam", "0003_move_owned_models"),
        ("audit", "0003_move_owned_models"),
    ]
    operations = [
        migrations.SeparateDatabaseAndState(
            database_operations=[],
            state_operations=[
                migrations.DeleteModel(name="RecruitmentDemand"),
                migrations.DeleteModel(name="RecruitmentProfile"),
                migrations.DeleteModel(name="Candidate"),
                migrations.DeleteModel(name="PendingOnboarding"),
                migrations.DeleteModel(name="CandidateApplication"),
                migrations.DeleteModel(name="InterviewRecord"),
                migrations.DeleteModel(name="CandidateSkillTag"),
                migrations.DeleteModel(name="RecruitmentDemandProfile"),
                migrations.DeleteModel(name="PersonLifecycleHistory"),
                migrations.DeleteModel(name="EmploymentContract"),
                migrations.DeleteModel(name="PersonnelChange"),
                migrations.DeleteModel(name="ProbationConversion"),
                migrations.DeleteModel(name="SalaryAdjustment"),
                migrations.DeleteModel(name="ContractRenewal"),
                migrations.DeleteModel(name="PromotionTransfer"),
                migrations.DeleteModel(name="IdentityChange"),
                migrations.DeleteModel(name="Resignation"),
                migrations.DeleteModel(name="AvailableTalent"),
                migrations.DeleteModel(name="SalaryProfile"),
                migrations.DeleteModel(name="PayrollBatch"),
                migrations.DeleteModel(name="PayrollResult"),
                migrations.DeleteModel(name="PayrollResultItem"),
                migrations.DeleteModel(name="PayrollStatement"),
                migrations.DeleteModel(name="LeaveRecord"),
                migrations.DeleteModel(name="TimeOffRecord"),
                migrations.DeleteModel(name="PositionCost"),
                migrations.DeleteModel(name="PositionCostHistory"),
                migrations.DeleteModel(name="SocialInsuranceRecord"),
                migrations.DeleteModel(name="InternInsurance"),
                migrations.DeleteModel(name="FileObject"),
                migrations.DeleteModel(name="BusinessAttachment"),
                migrations.DeleteModel(name="FeishuTenant"),
                migrations.DeleteModel(name="FeishuIdentity"),
                migrations.DeleteModel(name="IntegrationInboxEvent"),
                migrations.DeleteModel(name="IntegrationSyncBatch"),
                migrations.DeleteModel(name="IntegrationSyncFailure"),
                migrations.DeleteModel(name="ApprovalDefinition"),
                migrations.DeleteModel(name="ApprovalInstance"),
                migrations.DeleteModel(name="ApprovalTask"),
                migrations.DeleteModel(name="ApprovalAction"),
                migrations.DeleteModel(name="DataScopeRule"),
                migrations.DeleteModel(name="AuditLog"),
                migrations.DeleteModel(name="SensitiveAccessLog"),
                migrations.DeleteModel(name="ExportLog"),
            ],
        ),
        migrations.RunPython(forwards, backwards),
    ]
