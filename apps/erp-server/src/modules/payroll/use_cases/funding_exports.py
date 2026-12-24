"""备资及飞书核对工作簿：生成字节后审计指纹，不保存明文文件、不提供银行代发底表。"""

import base64
import hashlib
import re
from decimal import Decimal, localcontext
from io import BytesIO

from django.db import transaction
from django.shortcuts import get_object_or_404
from django.views.decorators.debug import sensitive_variables
from ninja.errors import HttpError
from openpyxl import Workbook
from openpyxl.cell import WriteOnlyCell
from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
from openpyxl.styles import Font, PatternFill
from openpyxl.utils import get_column_letter

from .. import services
from ..models import PayrollSensitiveAuditLog
from ..models.funding import FundingEstimate, FundingNotice
from .funding_estimates import current_locked
from .funding_notices import create_notices
from .funding_totals import (
    ATTACH,
    EXPORT,
    EXTRAS,
    bank_groups,
    complete_sum,
    dec,
    delta,
    formal_groups,
    previous,
    with_actual,
)
from .monthly_adjustments import draft_month
from .monthly_salary_trial import COLUMNS
from .payroll_access import require_payroll_permission
from .payroll_audit import record_payroll_sensitive_audit

MIME = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
COLUMN_TITLES = [
    "备注",
    "序号",
    "员工编号",
    "招聘入职编号",
    "姓名",
    "合同归属",
    "人员类型",
    "部门",
    "职位",
    "报税类型",
    "合同开始时间",
    "应出勤",
    "工作日出勤",
    "法定节假日",
    "计薪天数",
    "加班天数",
    "带薪天数",
    "薪资变动",
    "变动开始",
    "变动前出勤",
    "转正底薪",
    "转正能力",
    "转正管理",
    "当前底薪",
    "当前能力",
    "当前管理",
    "实际底薪",
    "实际能力",
    "实际管理",
    "加班工资",
    "带薪工资",
    "绩效提成",
    "额外发放",
    "利润提成",
    "职能绩效",
    "内推奖励",
    "专项补贴",
    "通勤补贴",
    "待岗补贴",
    "稳岗补贴",
    "培训补贴",
    "见习补贴",
    "离职赔偿",
    "补发",
    "补发应报税",
    "扣款",
    "报税工资",
    "个税",
    "养老",
    "医疗",
    "失业",
    "公积金",
    "代缴小计",
    "实发工资",
    "银行卡",
    "开户行",
    "证件号",
    "手机号",
]
METRICS = dict(zip(COLUMNS, COLUMN_TITLES, strict=True))


def _row(sheet, values):
    # 名称等业务文本始终写成文本单元格，不执行以等号开头的字符串。
    cells = []
    for value in values:
        if isinstance(value, str):
            cell = WriteOnlyCell(sheet, value=ILLEGAL_CHARACTERS_RE.sub("", value)[:32767])
            cell.data_type = "s"
        else:
            cell = WriteOnlyCell(sheet, value=value)
            if isinstance(value, Decimal):
                cell.number_format = "#,##0.00####;[Red]-#,##0.00####;0.00"
        cells.append(cell)
    sheet.append(cells)


def _sheet(wb, name, headers):
    sheet = wb.create_sheet(name)
    _row(sheet, headers)
    for idx, cell in enumerate(sheet[1], 1):
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = PatternFill("solid", fgColor="254A61")
        sheet.column_dimensions[get_column_letter(idx)].width = max(
            15, min(50, len(str(cell.value)) * 2 + 3)
        )
    sheet.freeze_panes = "B2"
    return sheet


def _book(title, month):
    wb = Workbook()
    wb.remove(wb.active)
    cover = _sheet(wb, "封面", [title, "核对说明"])
    cover.column_dimensions["B"].width = 88
    _row(cover, ["工资归属月", month.strftime("%Y-%m")])
    _row(cover, ["用途", "仅供备资或飞书审批核对；不是银行代发或税务申报文件。"])
    return wb, cover


def _export(wb, *, actor, action, object_type, object_id, filename, info):
    stream = BytesIO()
    wb.save(stream)
    raw = stream.getvalue()
    sha = hashlib.sha256(raw).hexdigest()
    data = {**info, "filename": filename, "mime_type": MIME}
    log = record_payroll_sensitive_audit(
        actor=actor,
        action=action,
        object_type=object_type,
        object_id=object_id,
        detail=data,
        export_sha256=sha,
    )
    return {
        "audit_id": log.pk,
        "filename": filename,
        "mime_type": MIME,
        "sha256": sha,
        "digest": info.get("digest"),
        "content_base64": base64.b64encode(raw).decode("ascii"),
    }


def export_receipt(actor, *, audit_id, attachment):
    user = require_payroll_permission(actor, ATTACH if attachment else EXPORT)
    # CLI 重放仅给原操作者返回原文件指纹；绝不从新版重做旧附件。
    log = get_object_or_404(
        PayrollSensitiveAuditLog,
        pk=audit_id,
        actor=user,
        action="funding.approval_export" if attachment else "funding.forecast_export",
    )
    return {
        "audit_id": log.pk,
        "filename": log.detail_json["filename"],
        "mime_type": MIME,
        "sha256": log.export_sha256,
        "digest": log.detail_json.get("digest"),
        "content_base64": None,
    }


@sensitive_variables()
@transaction.atomic
def export_estimate(actor, *, estimate_id):
    user = require_payroll_permission(actor, EXPORT)
    s = get_object_or_404(FundingEstimate.objects.defer("evidence"), pk=estimate_id)
    locked = current_locked(s.month)
    wb, cover = _book("实发薪资备资预估", s.month)
    _row(cover, ["快照", f"V{s.version} / #{s.pk}"])
    _row(
        cover,
        [
            "计算口径",
            "现金应发不含 AS；实发＝现金应发－代扣。已知小计只反映已就绪来源，空白不是零。",
        ],
    )
    _row(cover, ["上月锁账基线", s.summary["previous_version"]])
    _row(cover, ["当月当前锁账版本", locked["version"] if locked else "未锁或已反锁"])
    groups = with_actual(s.summary, locked)
    optional = list(groups[0]["extras"])
    summary = _sheet(
        wb,
        "备资汇总",
        [
            "范围",
            "人数",
            "齐备人数",
            "应发预估",
            "代扣预估",
            "实发预估",
            "已知应发小计",
            "已知代扣小计",
            "可估行实发小计",
            "上月实发",
            "环比增减",
            "环比（%）",
            "本月已锁实发",
            "正式减预估",
            *[EXTRAS[k] for k in optional],
        ],
    )
    sources = _sheet(wb, "来源及待补", ["范围", "分类", "说明", "数量"])
    components = _sheet(wb, "已就绪构成", ["范围", "项目", "已知金额小计"])
    for g in groups:
        _row(
            summary,
            [
                g["name"],
                g["people"],
                g["ready_people"],
                *[
                    dec(g[k])
                    for k in (
                        "gross",
                        "withheld",
                        "net",
                        "known_gross",
                        "known_withheld",
                        "known_net",
                        "prior_net",
                        "change",
                        "change_percent",
                        "actual_net",
                        "variance",
                    )
                ],
                *[dec(g["extras"][k]) for k in optional],
            ],
        )
        for label, values in (("取数来源", g["sources"]), ("待补", g["pending"])):
            for reason, count in sorted(values.items()):
                _row(sources, [g["name"], label, reason, count])
        for col, amount in sorted(g["components"].items()):
            _row(components, [g["name"], METRICS[col], dec(amount)])
    return _export(
        wb,
        actor=user,
        action="funding.forecast_export",
        object_type="FundingEstimate",
        object_id=s.pk,
        filename=f"funding-{s.month:%Y-%m}-V{s.version}.xlsx",
        info={
            "month": str(s.month),
            "version": s.version,
            "scope": "company_and_entities",
            "people": groups[0]["people"],
        },
    )


def _approval_number(row, col):
    columns = row["columns"]
    return dec(columns.get(col))


def _approval_summary(wb, current, prior):
    summary = _sheet(
        wb,
        "分主体汇总",
        [
            "发薪主体",
            "核对行数",
            "报税工资 AU",
            "补发应报税 AS",
            "现金应发 AU−AS",
            "代扣 BA",
            "实发 BB",
        ],
    )
    change = _sheet(
        wb,
        "与上月实发环比",
        ["发薪主体", "本月试算实发", "上月已锁实发", "增减额", "增减率（%）", "说明"],
    )
    grouped = bank_groups(current["rows"])
    groups = [
        ("company", "全公司", current["rows"]),
        *((k, rs[0].get("entity_name") or "发薪主体待核对", rs) for k, rs in grouped.items()),
    ]
    last = formal_groups(prior)
    for k, ref in last.items():
        if k != "company" and k not in grouped:
            groups.append((k, ref["name"], []))
    for key, name, rows in groups:
        vals = [
            complete_sum(_approval_number(r, col) for r in rows) if rows else Decimal(0)
            for col in ("AU", "AS", "BA", "BB")
        ]
        au, arrears, ba, bb = vals
        _row(
            summary,
            [
                name,
                len(rows),
                au,
                arrears,
                au - arrears if au is not None and arrears is not None else None,
                ba,
                bb,
            ],
        )
        prior_net = last.get(key, {}).get("net", "0.00" if prior else None)
        diff, rate = delta(bb, prior_net)
        note = (
            "无上月有效锁账版本"
            if prior is None
            else (
                "上月为零，不计算增减率"
                if dec(prior_net) == 0
                else ("按两期实发核对" if diff is not None else "本期或上期金额待核")
            )
        )
        _row(change, [name, bb, dec(prior_net), dec(diff), dec(rate), note])


def _approval_detail(wb, rows):
    sheet = _sheet(wb, "58列核对", [f"{col} {METRICS[col]}" for col in COLUMNS])
    fee_sheet = _sheet(wb, "费款所属月", ["员工编号", "个税费款月", "五险费款月", "公积金费款月"])
    for row in rows:
        periods = row.get("fee_months", {})
        _row(fee_sheet, [row["employee_no"], *(periods.get(k) for k in ("tax", "social", "fund"))])
        vals = []
        for c in COLUMNS:
            value = row["columns"].get(c)
            if c in ("A", "BC", "BD", "BE", "BF"):
                value = "已隐藏" if value else None
            elif c == "B" or c in COLUMNS[11:17] or c in COLUMNS[19:54]:
                value = dec(value)
            vals.append(value)
        _row(sheet, vals)


@sensitive_variables()
@transaction.atomic
def approval_attachment(actor, *, month):
    user = require_payroll_permission(actor, ATTACH)
    month = draft_month(month)
    current = services.calculated_salary_snapshot(month)
    if not current or not re.fullmatch(r"[a-f0-9]{64}", current.get("digest") or ""):
        raise HttpError(409, "请先完成本月算薪核对，再导出审批用工资表")
    digest = current["digest"]
    wb, cover = _book("飞书薪资审批汇总附件", month)
    _row(cover, ["固化试算编号", current["id"]])
    _row(cover, ["待锁版本 / 草稿修订", f"V{current['version']} / R{current['revision']}"])
    _row(cover, ["飞书终审关联摘要 SHA-256", digest])
    _row(cover, ["敏感字段", "内外部备注、卡证、开户行及电话不随审批附件流转；58 列保留位置。"])
    prior = current_locked(previous(month))
    _row(cover, ["上月有效锁账版本", prior["version"] if prior else None])
    with localcontext(prec=48):
        _approval_summary(wb, current, prior)
        variance = _sheet(
            wb,
            "与备资预估偏差",
            ["备资版本", "发薪主体", "预估实发", "试算实发", "试算减预估", "说明"],
        )
        estimates = (
            FundingEstimate.objects.filter(month=month)
            .only("version", "summary")
            .order_by("version")
        )
        actual = formal_groups(current)
        if not estimates:
            _row(
                variance,
                [
                    None,
                    "全公司",
                    None,
                    dec(actual.get("company", {}).get("net")),
                    None,
                    "未生成预估快照",
                ],
            )
        for s in estimates:
            for g in with_actual(s.summary, current, amounts=actual):
                _row(
                    variance,
                    [
                        s.version,
                        g["name"],
                        dec(g["net"]),
                        dec(g["actual_net"]),
                        dec(g["variance"]),
                        "按完整口径比较" if g["variance"] is not None else "缺数，不计算偏差",
                    ],
                )
    _approval_detail(wb, current["rows"])
    latest = services.calculated_salary_snapshot(month)
    if not latest or (latest["id"], latest["version"], latest["revision"], latest["digest"]) != (
        current["id"],
        current["version"],
        current["revision"],
        digest,
    ):
        raise HttpError(409, "试算已变化，须重新导出当期核对附件")
    out = _export(
        wb,
        actor=user,
        action="funding.approval_export",
        object_type="CalculatedSalarySnapshot",
        object_id=current["id"],
        filename=f"salary-approval-{month:%Y-%m}-V{current['version']}-R{current['revision']}.xlsx",
        info={
            "month": str(month),
            "version": current["version"],
            "revision": current["revision"],
            "digest": digest,
            "scope": "all_calculated_rows",
            "rows": len(current["rows"]),
        },
    )
    create_notices(month, FundingNotice.Kind.APPROVAL, digest)
    return out
