"""产值同步写入的成员执行角色由 QA 改为 QC（质检员）。

ProjectMember.project_role 中的 "QA" 只由产值同步（output_participation._output_role）写入，
表示做过质检/审核的人；真正的 QA（质控组长）只来自 ProjectRoleAssignment 的显式指派。
改名后两者在项目人员名单中不再混淆。已冻结的月度考勤快照属于历史证据，不改写。
"""

from django.db import migrations


def rename_qa_to_qc(apps, schema_editor):
    members = apps.get_model("annotation", "ProjectMember").objects.using(
        schema_editor.connection.alias
    )
    members.filter(project_role="QA").update(project_role="QC")


def rename_qc_to_qa(apps, schema_editor):
    members = apps.get_model("annotation", "ProjectMember").objects.using(
        schema_editor.connection.alias
    )
    members.filter(project_role="QC").update(project_role="QA")


class Migration(migrations.Migration):
    dependencies = [("annotation", "0174_remove_output_legacy_columns")]
    operations = [migrations.RunPython(rename_qa_to_qc, rename_qc_to_qa)]
