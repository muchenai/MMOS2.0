"""§9.2 员工版正向列白名单。输出是各端共用的投影，不接受任意字段透传。"""

import re
from decimal import Decimal, InvalidOperation

from erp_server.cli_helpers import facts_digest

GROUPS = (
    (
        "基础信息",
        (
            ("C", "员工编号"),
            ("E", "姓名"),
            ("F", "合同归属"),
            ("location", "工作地点"),
            ("G", "人员类型"),
            ("H", "部门"),
            ("I", "职位"),
            ("J", "报税类型"),
            ("K", "合同开始时间"),
        ),
    ),
    (
        "出勤天数",
        (
            ("L", "应出勤天数"),
            ("M", "工作日出勤天数"),
            ("N", "法定节假日"),
            ("O", "计薪天数"),
            ("P", "加班天数"),
            ("Q", "带薪天数"),
        ),
    ),
    ("变动信息", (("R", "本月薪资变动"), ("S", "变动薪资开始日期"), ("T", "变动前出勤天数"))),
    (
        "工资标准",
        (
            ("U", "变动后基础底薪"),
            ("V", "变动后能力补贴"),
            ("W", "变动后管理补贴"),
            ("X", "当前基础底薪"),
            ("Y", "当前能力补贴"),
            ("Z", "当前管理补贴"),
        ),
    ),
    (
        "当月基础薪资",
        (
            ("AA", "实际基础底薪"),
            ("AB", "实际能力补贴"),
            ("AC", "实际管理补贴"),
            ("AD", "加班工资"),
            ("AE", "带薪工资"),
        ),
    ),
    (
        "浮动薪资",
        (
            ("AF", "绩效提成"),
            ("AG", "其他额外发放金额"),
            ("AH", "项目利润提成"),
            ("AI", "职能绩效"),
            ("AJ", "内推奖励"),
        ),
    ),
    (
        "补贴",
        (
            ("AK", "专项补贴"),
            ("AL", "通勤补贴"),
            ("AM", "待岗补贴"),
            ("AN", "稳岗补贴"),
            ("AO", "培训补贴"),
            ("AP", "见习补贴"),
        ),
    ),
    ("补发与扣款", (("AQ", "离职赔偿金"), ("AR", "补发"), ("AT", "扣款"))),
    (
        "报税、代缴与实发",
        (
            ("AU", "报税工资"),
            ("AV", "个人所得税"),
            ("AW", "养老保险"),
            ("AX", "医疗保险"),
            ("AY", "失业保险"),
            ("AZ", "公积金"),
            ("BA", "代缴小计"),
            ("BB", "实发工资"),
        ),
    ),
    ("发薪信息（脱敏）", (("BC", "银行卡尾号"), ("BD", "开户行"))),
)
NUMERIC = (
    frozenset("LMNOPQTUVWXYZ")
    | {f"A{suffix}" for suffix in "ABCDEFGHIJKLMNOPQRSTUVWXYZ"}
    | {"BA", "BB"}
)
NO_CHANGE = {"", "无", "无变动", "未变动", "否", "NONE", "NO_CHANGE", "0"}
EMPLOYMENT_TYPE_LABELS = {
    "FULL_TIME": "全职",
    "INTERN": "实习生",
    "STUDENT_INTERN": "在校实习生",
    "GRADUATE_INTERN": "往届实习生",
    "FORMER_INTERN": "往届实习生",
    "PART_TIME": "兼职劳务",
    "PART_TIME_LABOR": "兼职劳务",
    "REHIRED_RETIREE": "劳务返聘",
    "REEMPLOYED": "劳务返聘",
    "PROBATION": "试用期",
}


def text(value):
    return "" if value is None else str(value).strip()


def number_text(value):
    if not text(value):
        return ""
    try:
        amount = Decimal(str(value))
    except InvalidOperation:
        raise ValueError("锁账数值格式异常") from None
    if not amount.is_finite():
        raise ValueError("锁账数值不是有限数")
    # 不调用 normalize（会受全局精度影响），不拿展示精度作变动比对。
    result = format(amount, "f")
    return (result.rstrip("0").rstrip(".") if "." in result else result) if amount else "0"


def project(row):
    cols = row["columns"]
    tail = text(row.get("bank_last4"))
    bank = " ".join(filter(None, (text(row.get("bank_name")), text(row.get("branch_name")))))
    raw_g = text(cols.get("G"))
    override = {
        "C": row["employee_no"],
        "E": row["name"],
        "G": EMPLOYMENT_TYPE_LABELS.get(raw_g, raw_g),
        "location": row.get("work_location"),
        "H": row.get("department") or cols.get("H"),
        "BC": tail if re.fullmatch(r"[0-9]{4}", tail) else "",
        "BD": bank,
    }
    changed = text(cols.get("R")).upper() not in NO_CHANGE
    groups = []
    for title, fields in GROUPS:
        items = []
        for key, label in fields:
            if not changed and key in {"R", "S", "T", "U", "V", "W"}:
                continue
            raw = override.get(key, cols.get(key))
            value = number_text(raw) if key in NUMERIC else text(raw)
            if value and not (key in NUMERIC and value == "0"):
                items.append({"key": key, "label": label, "value": value})
        if items:
            groups.append({"title": title, "items": items})
    return groups, number_text(cols.get("AS")) or "0"


def fingerprints(groups):
    by_group = {g["title"]: facts_digest(g["items"]) for g in groups}
    return by_group, facts_digest(by_group)
