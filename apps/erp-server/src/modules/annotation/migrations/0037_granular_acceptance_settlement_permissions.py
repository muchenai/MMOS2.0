from django.db import migrations


class Migration(migrations.Migration):
    dependencies = [
        ("annotation", "0036_merge_business_permission_branches"),
    ]

    operations = [
        migrations.AlterModelOptions(
            name="project",
            options={
                "permissions": [
                    ("manage_all_projects", "PMO 全量管理项目和需求"),
                    ("direct_create_project", "直接立项"),
                    ("view_project_history", "查看项目历史"),
                    ("edit_project_basics", "维护基础资料"),
                    ("update_project_progress", "更新项目进展"),
                    ("reassign_project", "改派 PM"),
                    ("void_project", "作废项目"),
                    ("view_settlement_summary", "查看财务汇总"),
                    ("establish_project", "确认立项"),
                    ("start_project_execution", "开始执行"),
                    ("request_final_acceptance", "发起最终验收"),
                    ("reopen_project_execution", "退回执行"),
                    ("start_project_settlement", "进入结算"),
                    ("close_project", "结项"),
                ],
            },
        ),
        migrations.AlterModelOptions(
            name="acceptancebatch",
            options={
                "permissions": [
                    ("view_acceptance", "查看验收"),
                    ("create_acceptance", "新建验收"),
                    ("edit_acceptance", "编辑验收"),
                    ("submit_acceptance", "提交验收"),
                    ("approve_acceptance", "内部审核通过"),
                    ("return_acceptance", "内部审核退回"),
                    ("confirm_acceptance", "登记客户通过"),
                    ("return_customer_acceptance", "登记客户退回"),
                    ("void_acceptance", "作废验收"),
                    ("view_acceptance_history", "查看验收历史"),
                ],
            },
        ),
        migrations.AlterModelOptions(
            name="settlementinvoice",
            options={
                "permissions": [
                    ("view_settlement", "查看开票回款进度"),
                    ("manage_settlement", "登记和更正发票"),
                    ("record_receipt", "登记和分配回款"),
                    ("view_settlement_invoice", "查看发票台账"),
                    ("create_settlement_invoice", "登记发票"),
                    ("reverse_settlement_invoice", "冲销发票"),
                ],
            },
        ),
        migrations.AlterModelOptions(
            name="settlementreceipt",
            options={
                "permissions": [
                    ("view_settlement_receipt", "查看回款台账"),
                    ("create_settlement_receipt", "登记回款"),
                    ("allocate_settlement_receipt", "分配回款"),
                    ("reverse_settlement_receipt", "冲销回款"),
                ],
            },
        ),
        migrations.AlterModelOptions(
            name="settlementreceivable",
            options={"permissions": [("view_settlement_receivable", "查看应收台账")]},
        ),
        migrations.AlterModelOptions(
            name="receiptallocation",
            options={"permissions": [("reverse_settlement_allocation", "冲销回款分配")]},
        ),
    ]
