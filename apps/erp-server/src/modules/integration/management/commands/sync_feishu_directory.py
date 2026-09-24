from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from modules.hr.services import import_directory_people
from modules.integration.feishu.contact_client import FeishuContactClient
from modules.integration.feishu.identity_preflight import IdentityRecord, validate_snapshot
from modules.integration.feishu.oauth_client import FeishuError


class Command(BaseCommand):
    help = (
        "把当前飞书应用可见部门中的人员写入人员主库。"
        "不创建登录授权，也不把快照中没有的人员视为离职。"
    )

    def handle(self, *args, **options):
        tenants = settings.FEISHU_ALLOWED_TENANT_KEYS
        if len(tenants) != 1:
            raise CommandError("需要且只允许配置一个飞书租户后才能写入人员主库。")
        tenant_key = tenants[0]
        try:
            records = FeishuContactClient().list_directory_users()
            importable = [record for record in records if record["employee_no"] and record["name"]]
            validate_snapshot(
                app_id=settings.FEISHU_CLIENT_ID,
                tenant_key=tenant_key,
                records=[
                    IdentityRecord(tenant_key, record["open_id"], record["employee_no"])
                    for record in importable
                ],
                complete=True,
            )
            result = import_directory_people(records)
        except (FeishuError, ValueError) as exc:
            raise CommandError(str(exc)) from None
        self.stdout.write(
            "seen={seen} created={created} updated={updated} unchanged={unchanged} "
            "skipped_without_employee_no={skipped_without_employee_no} "
            "skipped_invalid={skipped_invalid}".format(seen=len(records), **result)
        )
