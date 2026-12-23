from django.core.management.base import BaseCommand, CommandError

from modules.payroll import services as payroll_services

from ...services import scan_or_backfill_person_identities


class Command(BaseCommand):
    help = (
        "只读核对或幂等回填内部员工加密证件主档（PayrollPersonIdentity）。"
        "默认以 --dry-run 运行，严禁输出任何明文姓名、手机号或身份证号。"
    )

    def add_arguments(self, parser):
        parser.add_argument(
            "--dry-run",
            action="store_true",
            default=False,
            help="仅扫描并输出聚合统计（默认行为）。",
        )
        parser.add_argument(
            "--apply",
            action="store_true",
            default=False,
            help="仅补齐尚无加密证件主档的内部员工记录（不覆盖已有记录，不删除原 JSON）。",
        )

    def handle(self, *args, **options):
        dry_run = bool(options["dry_run"])
        apply = bool(options["apply"])
        if dry_run and apply:
            raise CommandError("不能同时指定 --dry-run 与 --apply")
        if apply and not payroll_services.payroll_identity_storage_ready():
            raise CommandError("员工证件加密密钥尚未配置，无法执行 --apply 回填")

        summary = scan_or_backfill_person_identities(apply=apply)
        self.stdout.write(
            "mode={mode} total_internal={total_internal} existing={existing_count} "
            "backfillable={backfillable_count} missing={missing_count} "
            "conflicts={conflict_count} applied={applied_count} skipped={skipped_count}".format(
                **summary
            )
        )
        self.stdout.write(f"已有加密证件主档数: {summary['existing_count']}")
        self.stdout.write(f"可从入职材料或花名册回填数: {summary['backfillable_count']}")
        self.stdout.write(f"缺失数: {summary['missing_count']}")
        self.stdout.write(f"冲突数: {summary['conflict_count']}")
        if apply:
            self.stdout.write(f"本次成功回填数: {summary['applied_count']}")
        for item in summary["conflicts"]:
            self.stdout.write(
                f"conflict person_id={item['person_id']} "
                f"employee_no={item['employee_no_masked']} reason={item['reason']}"
            )
