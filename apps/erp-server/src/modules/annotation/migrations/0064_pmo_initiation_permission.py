from django.db import migrations


class Migration(migrations.Migration):
    dependencies = [("annotation", "0063_merge_quotation_amendments_and_output")]
    operations = [
        migrations.AlterModelOptions(
            name="projectinitiationrequest",
            options={
                "permissions": [
                    ("assign_application_pm", "PMO发起立项并指定PM"),
                    ("create_subproject", "创建子项目申请"),
                    ("view_application", "查看申请"),
                    ("edit_application", "编辑申请"),
                    ("submit_application", "提交审核"),
                    ("withdraw_application", "撤回本人申请"),
                    ("force_withdraw_application", "强制撤回申请"),
                    ("approve_application", "审核通过"),
                    ("return_application", "审核退回"),
                ]
            },
        )
    ]
