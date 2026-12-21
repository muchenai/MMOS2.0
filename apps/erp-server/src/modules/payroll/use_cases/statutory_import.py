"""个税、公积金的纯内存批量预检。只消费调用方已授权的月度快照，不生成账务指令。"""

import re
from collections import Counter, defaultdict
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field, replace
from datetime import date, datetime
from decimal import Context, Decimal, localcontext
from hashlib import sha256

from .statutory_import_workbooks import (
    MAX_FILE_BYTES,
    ImportProblem,
    Template,
    TemplateSheet,
    blank,
    read_template,
)

ZERO = Decimal("0.00")
_FUND = {Template.FUND_CHONGQING, Template.FUND_CHENGDU}
_LABOR_TYPES = {Template.TAX_B2: "非连续劳务", Template.TAX_B3: "连续劳务"}
_TAX_COL = {Template.TAX_A: 50, Template.TAX_B1: 32, Template.TAX_B2: 8, Template.TAX_B3: 14}
_MONEY = re.compile(r"[+-]?(?:[0-9]+|[0-9]{1,3}(?:,[0-9]{3})+)(?:\.[0-9]+)?")
_NUMERIC_ID = re.compile(r"[+-]?(?:[0-9]+\.[0-9]+(?:[eE][+-]?[0-9]+)?|[0-9]+[eE][+-]?[0-9]+)")
MAX_FILES = 16
MAX_BATCH_BYTES = 20 * 1024 * 1024
MAX_CANDIDATES = 20_000


@dataclass(frozen=True, slots=True, kw_only=True)
class StatutoryFile:
    filename: str = field(repr=False)
    content: bytes = field(repr=False)
    entity_id: int


@dataclass(frozen=True, slots=True, kw_only=True)
class StatutoryRules:
    """由受信任调用方映射真实主体 ID，不从文件名、前端别名或人员类型猜测。"""

    chongqing_entity_ids: frozenset[int] = frozenset()  # 沐晨、橙晨（税 A 和重庆公积金）
    weiming_entity_id: int | None = None  # 未明新域（税 B1/B2/B3）
    chengdu_entity_id: int | None = None  # 成都分公司的实际缴存主体
    # §6.2 仅明确封存字面值；未经样表核定的在缴状态默认需复核，不计入金额。
    chongqing_active_statuses: frozenset[str] = frozenset()
    chengdu_active_statuses: frozenset[str] = frozenset()
    tax_types: dict[str, str] = field(
        default_factory=dict
    )  # 受控原件指纹 → 核准税类；A 表本身无此列。
    fund_types: dict[str, str] = field(default_factory=dict)
    # 纯解析器与旧的显式缴存名单保持 NORMAL；持久化入口从财务发布版本覆盖。
    fund_default_type: str = "NORMAL"
    allow_any_entity_template: bool = False

    def __post_init__(self):
        declared = [*self.chongqing_entity_ids, self.weiming_entity_id, self.chengdu_entity_id]
        if any(not _positive_id(i) for i in declared if i is not None):
            raise ImportProblem("invalid_entity_configuration")
        if self.weiming_entity_id is not None and (
            self.weiming_entity_id in self.chongqing_entity_ids
            or self.weiming_entity_id == self.chengdu_entity_id
        ):
            raise ImportProblem("invalid_entity_configuration")


@dataclass(frozen=True, slots=True, kw_only=True, repr=False)
class StatutoryCandidate:
    """一个当月在册算薪/缴存身份投影。税类型使用 §4.3 的三分类，不转换一期通用劳务枚举。"""

    person_id: int
    employee_no: str
    name: str
    document_number: str | None
    month: date
    on_payroll: bool = False  # 是否在本次算薪名单；离职但有补税者也可由上游明确纳入。
    tax_entity_id: int | None = None
    tax_type: str | None = None
    taxable_wage: Decimal | None = None  # 本次试算 AU，不是上月工资或累计收入。
    fund_entity_id: int | None = None
    fund_sealed_only: bool = False
    fund_backpay_receipt: int | None = None
    fund_normal_receipt: int | None = None
    tax_scope_verified: bool = True
    filing: dict | None = None
    requires_labor_filing: bool = False


@dataclass(frozen=True, slots=True, repr=False)
class CandidateHint:
    employee_no: str | None
    document_tail: str | None
    taxable_wage: Decimal | None
    person_id: int


@dataclass(frozen=True, slots=True)
class RowCheck:
    number: int
    issue: str | None = None
    person_id: int | None = None
    sealed: bool = False
    # 源表事实用于授权财务复核；有阻断时下方试算取数属性不返回任何金额。
    reported_tax: Decimal | None = field(default=None, repr=False)
    reported_personal: Decimal | None = field(default=None, repr=False)
    reported_employer: Decimal | None = field(default=None, repr=False)
    candidates: tuple[CandidateHint, ...] = field(default=(), repr=False)
    candidate_count: int = 0
    reported_wage: Decimal | None = field(default=None, repr=False)
    income_project: str = ""
    filing_hints: dict = field(default_factory=dict, repr=False)
    # 仅标记当时身份完整、分项和人员整月金额均核对通过的候选。
    selectable_ids: tuple[int, ...] = field(default=(), repr=False)

    @property
    def tax(self) -> Decimal | None:
        return self.reported_tax if not self.issue else None

    @property
    def personal_fund(self) -> Decimal | None:
        if self.issue:
            return None
        return ZERO if self.sealed else self.reported_personal

    @property
    def employer_fund(self) -> Decimal | None:
        if self.issue:
            return None
        return ZERO if self.sealed else self.reported_employer


@dataclass(frozen=True, slots=True, repr=False)
class PreviewTotals:
    tax: Decimal
    personal_fund: Decimal
    employer_fund: Decimal


def _totals(rows: Iterable[RowCheck]) -> PreviewTotals:
    tax = personal = employer = ZERO
    with localcontext(Context(prec=28)):
        for row in rows:
            if not row.issue and not row.sealed:
                tax += row.tax or ZERO
                personal += row.personal_fund or ZERO
                employer += row.employer_fund or ZERO
    return PreviewTotals(tax, personal, employer)


@dataclass(frozen=True, slots=True)
class FileCheck:
    index: int  # 批内顺序，从 1 开始；不把可能含证件号的文件名带入诊断。
    entity_id: int
    fingerprint: str | None
    template: Template | None = None
    issue: str | None = None
    rows: tuple[RowCheck, ...] = field(default=(), repr=False)
    fund_type: str = ""

    @property
    def totals(self) -> PreviewTotals:
        return _totals(self.rows)


@dataclass(frozen=True, slots=True)
class StatutoryPrecheck:
    month: date
    files: tuple[FileCheck, ...]

    @property
    def clear(self) -> bool:
        return all(not f.issue and all(not r.issue for r in f.rows) for f in self.files)

    @property
    def totals(self) -> PreviewTotals:
        return _totals(r for f in self.files for r in f.rows)


def _text(value: object) -> str:
    if not isinstance(value, str):
        return ""
    text = value.strip()
    return text if 0 < len(text) <= 128 and not text.startswith(("#", "=")) and text != "-" else ""


def _document(value: object) -> str:
    # 数字单元格无法证明没丢前导零；纯文本统一全角括号与大写后缀（如 18 位 x、港澳台证及护照）。
    text = _text(value)
    if not text or _NUMERIC_ID.fullmatch(text) or any(c in "*•…" or c.isspace() for c in text):
        return ""
    return text.replace("（", "(").replace("）", ")").upper()


def _money(value: object, *, dash_zero: bool = False) -> Decimal:
    if dash_zero and value == "-":
        return ZERO
    if isinstance(value, bool) or not isinstance(value, (str, int, float, Decimal)):
        raise ImportProblem("invalid_amount")
    text = str(value).strip()
    if len(text) > 48 or not _MONEY.fullmatch(text):
        raise ImportProblem("invalid_amount")
    amount = Decimal(text.replace(",", ""))
    # 限值亦保证批量合计不超 Decimal 精度。分以下非零的输入不可静默舍入。
    if abs(amount) >= 10**12 or amount != amount.quantize(Decimal("0.01")):
        raise ImportProblem("invalid_amount")
    return amount.quantize(Decimal("0.01"))


def _period(value: object) -> date | None:
    if isinstance(value, (date, datetime)):
        return date(value.year, value.month, 1)
    if not isinstance(value, (str, int)) or isinstance(value, bool):
        return None
    match = re.fullmatch(r"([1-9][0-9]{3})(?:[-/]?([0-9]{2})|年([0-9]{1,2})月)", str(value).strip())
    if not match:
        return None
    year, month, cn_month = match.groups()
    number = int(month or cn_month)
    return date(int(year), number, 1) if 1 <= number <= 12 else None


def _employee_no(value: object, *, doc: str | None = None) -> str | None:
    # 复核提示接受合规员工编号（含 2.8.1 历史非 MCE 编号），但拒绝空白、身份证号或本人证件号。
    if not isinstance(value, str):
        return None
    clean = value.strip()
    if not clean or len(clean) > 64:
        return None
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}", clean):
        return None
    if re.fullmatch(r"\d{15}|\d{17}[\dXx]", clean):
        return None
    if doc and clean.upper() == doc.upper():
        return None
    return clean


def _positive_id(value: object) -> bool:
    return type(value) is int and value > 0


def _hint(candidate: StatutoryCandidate) -> CandidateHint:
    doc = _document(candidate.document_number)
    wage = candidate.taxable_wage
    return CandidateHint(
        _employee_no(candidate.employee_no, doc=doc),
        doc[-4:] if len(doc) > 4 else None,
        wage if isinstance(wage, Decimal) and wage.is_finite() else None,
        candidate.person_id,
    )


def filing_match(candidate, entity, template, project, wage, tax_class=None):
    """人员、版本、主体和项目均明确后才核对收入，金额不能用于猜测人员或税类。"""
    filing = candidate.filing
    if filing is None:
        if template in _LABOR_TYPES and candidate.requires_labor_filing:
            return "filing_unconfirmed", {}
        return None, {}
    tax_type = _LABOR_TYPES.get(template, "工资薪金" if template == Template.TAX_B1 else tax_class)
    parts = [
        p
        for p in filing["parts"]
        if p["entity_id"] == entity
        and (not tax_type or p["tax_type"] == tax_type)
        and (not project or p["project"] == project)
    ]
    au = filing["au"]
    total = sum((p["amount"] for p in filing["parts"]), ZERO)
    hint = {
        "version": filing["version"],
        "difference": format(total - au, ".2f") if au is not None else None,
    }
    compensation = [
        {
            "id": p["id"],
            "tax_type": p["tax_type"],
            "project": p["project"],
            "amount": format(p["amount"], ".2f"),
        }
        for p in filing["parts"]
        if p["entity_id"] == entity and p["tax_type"] == "一次性补偿"
    ]
    if compensation:
        hint["compensation"] = compensation
    if len(parts) == 1:
        part = parts[0]
        hint.update(
            part_id=part["id"],
            amount=format(part["amount"], ".2f"),
            project=part["project"] or part["tax_type"],
        )
    if au is not None and total != au:
        return "filing_total_mismatch", hint
    if not filing["valid"] or au is None:
        return "filing_unconfirmed", hint
    if not parts:
        return "filing_project_missing", hint
    if len(parts) != 1:
        if template != Template.TAX_A:
            return "filing_part_ambiguous", hint
        hint["parts"] = [
            {
                "id": p["id"],
                "amount": format(p["amount"], ".2f"),
                "tax_type": p["tax_type"],
                "project": p["project"],
            }
            for p in parts
        ]
        return "filing_part_ambiguous", hint
    if wage is not None and wage != part["amount"]:
        return "filing_part_mismatch", hint
    return None, hint


class _Roster:
    def __init__(self, month: date, candidates: Sequence[StatutoryCandidate]):
        self.tax_docs = defaultdict(list)
        self.salary_docs = defaultdict(list)
        self.conflicting_tax_docs = set()
        self.fund_docs = defaultdict(list)
        self.tax_names = defaultdict(list)
        self.unknown_types = set()
        self.hints: dict[int, CandidateHint] = {}
        for c in candidates:
            if c.month != month:
                continue
            doc, name = _document(c.document_number), _text(c.name)
            if c.on_payroll is True and c.tax_entity_id is not None:
                types = (
                    {p["tax_type"] for p in c.filing["parts"] if p["entity_id"] == c.tax_entity_id}
                    if c.filing
                    else {c.tax_type}
                )
                if doc:
                    key = (c.tax_entity_id, doc)
                    claims = self.tax_docs[key]
                    if claims and claims[0].person_id != c.person_id:
                        self.conflicting_tax_docs.add(key)
                    claims.append(c)
                    if "工资薪金" in types:
                        self.salary_docs[key].append(c)
                for tax_type in types:
                    self.tax_names[c.tax_entity_id, tax_type, name].append(c)
                if not c.filing and c.tax_type not in {"工资薪金", "非连续劳务", "连续劳务"}:
                    self.unknown_types.add((c.tax_entity_id, name))
            if c.fund_entity_id is not None and doc:
                self.fund_docs[c.fund_entity_id, doc].append(c)

    def review_hints(self, pool) -> tuple[CandidateHint, ...]:
        hints = []
        for c in pool[:20]:
            if id(c) not in self.hints:
                self.hints[id(c)] = _hint(c)
            hints.append(self.hints[id(c)])
        return tuple(hints)

    def match(self, template, entity_id, name, doc, wage, project) -> tuple[str | None, Sequence]:
        if template in _LABOR_TYPES:
            pool = self.tax_names.get((entity_id, _LABOR_TYPES[template], name), ())
            matching = [
                c
                for c in pool
                if not c.filing
                or any(
                    p["entity_id"] == entity_id
                    and p["tax_type"] == _LABOR_TYPES[template]
                    and p["project"] == project
                    for p in c.filing["parts"]
                )
            ]
            if pool and not matching:
                return "filing_project_missing", pool
            pool = matching
            if (entity_id, name) in self.unknown_types:
                # 未确认类型者不得自动绑定，也不在对应劳务类型的候选提示中暴露。
                return "tax_type_unconfirmed", pool
        else:
            key = (entity_id, doc)
            index = self.fund_docs if template in _FUND else self.tax_docs
            pool = index.get(key, ())
            if template == Template.TAX_B1 and pool:
                if key in self.conflicting_tax_docs:
                    return "ambiguous_person", pool
                pool = self.salary_docs.get(key, ())
                if not pool:
                    return "tax_type_mismatch", ()
        if not pool:
            return "person_not_found", ()
        if len(pool) != 1:
            return "ambiguous_person", pool
        (c,) = pool
        if template not in _FUND and not c.tax_scope_verified:
            return "tax_scope_unconfirmed", pool
        if (
            not _positive_id(c.person_id)
            or not _employee_no(c.employee_no, doc=_document(c.document_number))
            or not _document(c.document_number)
        ):
            return "candidate_identity_incomplete", pool
        if _text(c.name) != name:
            return "name_mismatch", pool
        if (
            template in _LABOR_TYPES
            and (entity_id, _document(c.document_number)) in self.conflicting_tax_docs
        ):
            return "duplicate_identity_document", pool
        if (
            template in _LABOR_TYPES
            and not c.filing
            and not c.requires_labor_filing
            and (
                not isinstance(c.taxable_wage, Decimal)
                or not c.taxable_wage.is_finite()
                or wage != c.taxable_wage
            )
        ):
            return "taxable_wage_mismatch", pool
        return None, pool


def _allowed(template: Template, entity: int, rules: StatutoryRules) -> bool:
    if not _positive_id(entity):
        return False
    if template in {Template.TAX_A, Template.FUND_CHONGQING}:
        return entity in rules.chongqing_entity_ids or (
            rules.allow_any_entity_template and not rules.chongqing_entity_ids
        )
    if template == Template.FUND_CHENGDU:
        return entity == rules.chengdu_entity_id or (
            rules.allow_any_entity_template and rules.chengdu_entity_id is None
        )
    if template in _LABOR_TYPES:
        # 无证件号劳务表不能靠姓名和金额跨主体猜测归属。
        return entity == rules.weiming_entity_id
    return entity == rules.weiming_entity_id or (
        rules.allow_any_entity_template and rules.weiming_entity_id is None
    )


def _cell(row: tuple, index: int):
    return row[index] if index < len(row) else None


def _source_rows(sheet: TemplateSheet):
    rows, end = sheet.rows, len(sheet.rows)
    if sheet.template == Template.TAX_A:
        # 两行必须都有签章/监制标志，而且不能带有职工身份或税额。不能按倒数两行盲删。
        tail = rows[-2:]
        if len(tail) != 2 or not all(
            any(isinstance(v, str) and label in v for v in row)
            and all(blank(_cell(row, i)) for i in (1, 3, 50))
            for row, label in zip(tail, ("签章", "监制"), strict=True)
        ):
            raise ImportProblem("tax_a_footer_unconfirmed")
        end -= 2
    elif sheet.template == Template.FUND_CHONGQING and end:
        # 只认末行单独的验证码；混有明细时按普通行处理，不能吞掉扣款或核验记录。
        values = [v for v in rows[-1] if not blank(v)]
        if (
            len(values) == 1
            and isinstance(values[0], str)
            and re.fullmatch(r"验证码\s*[:：]\s*\S+", values[0].strip())
        ):
            end -= 1
    for number in range(sheet.first_data_row, end + 1):
        row = rows[number - 1]
        if not all(blank(cell) for cell in row):
            yield number, row


def _row_check(
    sheet, number, row, entity, month, rules, roster, fund_type="", tax_class=None
) -> RowCheck:
    template = sheet.template
    fund = template in _FUND
    cq = template == Template.FUND_CHONGQING
    name = _text(_cell(row, 3 if fund else 1))
    if not name:
        raise ImportProblem("invalid_name")
    doc = None
    if template not in _LABOR_TYPES:
        doc = _document(_cell(row, (4 if cq else 5) if fund else 3))
        if not doc:
            raise ImportProblem("invalid_document")
    tax = personal = employer = wage = None
    project = ""
    sealed = False
    if fund:
        employer = _money(_cell(row, 8 if cq else 14))
        personal = _money(_cell(row, 9 if cq else 15))
        total = _money(_cell(row, 7 if cq else 16))
        if min(personal, employer, total) < 0 or employer + personal != total:
            raise ImportProblem("fund_amount_mismatch")
        if not cq and _period(_cell(row, 9)) != month:
            raise ImportProblem("fund_month_mismatch")
        status = _text(_cell(row, 5 if cq else 7))
        if status == "封存":
            sealed = True
        elif not status or status not in (
            rules.chongqing_active_statuses if cq else rules.chengdu_active_statuses
        ):
            raise ImportProblem("fund_status_unconfirmed")
    else:
        tax = _money(_cell(row, _TAX_COL[template]), dash_zero=template == Template.TAX_A)
        if sheet.remuneration_index is not None:
            wage = _money(_cell(row, sheet.remuneration_index))
            project = _text(_cell(row, 4 if template == Template.TAX_B2 else 3))
            from .filing_templates import PROJECTS

            if project not in PROJECTS[_LABOR_TYPES[template]]:
                raise ImportProblem("filing_project_missing")
    issue, pool = roster.match(template, entity, name, doc, wage, project)
    filing_hints, verified = {}, set()
    if not fund and issue in (None, "ambiguous_person"):
        for c in pool[:20]:
            error, hint = filing_match(c, entity, template, project, wage, tax_class)
            if hint:
                filing_hints[str(c.person_id)] = hint
            if not error and (c.filing or c.taxable_wage == wage):
                verified.add(c.person_id)
            if not issue:
                issue = error
                project = project or hint.get("project", "")
        if not issue and tax_class and not pool[0].filing and pool[0].tax_type != tax_class:
            issue = "tax_type_mismatch"
    if not issue and fund:
        if fund_type == "BACKPAY" and (
            not pool[0].fund_backpay_receipt or sealed or not (personal or employer)
        ):
            issue = "fund_backpay_receipt_unconfirmed"
        elif fund_type == "NORMAL" and not sealed and pool[0].fund_sealed_only:
            issue = "inactive_fund_overpayment"
    if issue:
        selectable = ()
        if issue == "ambiguous_person" and template in _LABOR_TYPES:
            selectable = tuple(
                c.person_id
                for c in pool[:20]
                if c.tax_scope_verified
                and _positive_id(c.person_id)
                and _employee_no(c.employee_no, doc=_document(c.document_number))
                and _document(c.document_number)
                and (entity, _document(c.document_number)) not in roster.conflicting_tax_docs
                and c.person_id in verified
            )
        return RowCheck(
            number,
            issue,
            person_id=pool[0].person_id if issue == "filing_part_ambiguous" else None,
            income_project=project,
            filing_hints=filing_hints,
            sealed=sealed,
            reported_tax=tax,
            reported_wage=wage,
            reported_personal=personal,
            reported_employer=employer,
            candidates=roster.review_hints(pool),
            candidate_count=len(pool),
            selectable_ids=selectable,
        )
    return RowCheck(
        number,
        person_id=pool[0].person_id,
        income_project=project,
        filing_hints=filing_hints,
        sealed=sealed,
        reported_tax=tax,
        reported_wage=wage,
        reported_personal=personal,
        reported_employer=employer,
        candidates=roster.review_hints(pool),
        candidate_count=1,
    )


def _check_file(source, base: FileCheck, month, rules, roster) -> FileCheck:
    try:
        sheet = read_template(source.filename, source.content)
        base = replace(base, template=sheet.template)
        if not _allowed(sheet.template, source.entity_id, rules):
            raise ImportProblem("entity_mismatch")
        if sheet.template in _FUND:
            base = replace(
                base, fund_type=rules.fund_types.get(base.fingerprint, rules.fund_default_type)
            )
        checks = []
        for number, row in _source_rows(sheet):
            try:
                checks.append(
                    _row_check(
                        sheet,
                        number,
                        row,
                        source.entity_id,
                        month,
                        rules,
                        roster,
                        base.fund_type,
                        rules.tax_types.get(base.fingerprint),
                    )
                )
            except ImportProblem as exc:
                # 即使明细不完整也保留封存核验标志，绝不按在缴处理。
                sealed = (
                    sheet.template == Template.FUND_CHONGQING and _text(_cell(row, 5)) == "封存"
                ) or (sheet.template == Template.FUND_CHENGDU and _text(_cell(row, 7)) == "封存")
                checks.append(RowCheck(number, str(exc), sealed=sealed))
        if not checks:
            raise ImportProblem("empty_details")
        return replace(base, rows=tuple(checks))
    except ImportProblem as exc:
        return replace(base, issue=str(exc))


def _flag_duplicates(files: list[FileCheck]) -> tuple[FileCheck, ...]:
    # 批内同人同月的多张税单（包括跨主体）只提示分拆/合并，任何一张都不进净合计。
    def key(file, row):
        return (file.entity_id if file.template in _FUND else None, file.fund_type, row.person_id)

    counts = Counter(key(f, r) for f in files for r in f.rows if r.person_id is not None)
    flagged = []
    for f in files:
        issue = "duplicate_fund_record" if f.template in _FUND else "multiple_tax_slips"
        rows = tuple(
            replace(row, issue=issue) if not row.issue and counts[key(f, row)] > 1 else row
            for row in f.rows
        )
        flagged.append(replace(f, rows=rows))
    return tuple(flagged)


def inspect_statutory_template(filename: str, content: bytes) -> dict:
    """仅做本地样板格式核验，不查询名单、不返回任何工号、证件、金额或原始单元格。"""
    sheet = read_template(filename, content)
    count = sum(1 for _ in _source_rows(sheet))
    if not count:
        raise ImportProblem("empty_details")
    return {
        "template": sheet.template.value,
        "detail_rows": count,
        "sha256": sha256(content).hexdigest(),
    }


def precheck_statutory_import(
    *,
    month: date,
    files: Sequence[StatutoryFile],
    candidates: Sequence[StatutoryCandidate],
    rules: StatutoryRules,
    fee_month: date | None = None,
) -> StatutoryPrecheck:
    """候选、AU 属工资月；网厅应缴年月对实际费款月。纯预览仍不产生扣款。"""
    if type(month) is not date or month.day != 1:
        raise ImportProblem("invalid_month")
    if fee_month is not None and (type(fee_month) is not date or fee_month.day != 1):
        raise ImportProblem("invalid_month")
    if not 1 <= len(files) <= MAX_FILES or len(candidates) > MAX_CANDIDATES:
        raise ImportProblem("batch_limit_exceeded")
    if sum(len(f.content) for f in files) > MAX_BATCH_BYTES:
        raise ImportProblem("batch_limit_exceeded")
    roster = _Roster(month, candidates)
    fingerprints = [
        sha256(f.content).hexdigest() if 0 < len(f.content) <= MAX_FILE_BYTES else None
        for f in files
    ]
    freq = Counter(fingerprints)
    checked = []
    for i, (source, digest) in enumerate(zip(files, fingerprints, strict=True), 1):
        base = FileCheck(i, source.entity_id, digest)
        if digest is None:
            checked.append(replace(base, issue="file_size_invalid"))
        elif freq[digest] > 1:
            checked.append(replace(base, issue="duplicate_file"))
        else:
            with localcontext(Context(prec=28)):
                checked.append(_check_file(source, base, fee_month or month, rules, roster))
    return StatutoryPrecheck(month, _flag_duplicates(checked))
