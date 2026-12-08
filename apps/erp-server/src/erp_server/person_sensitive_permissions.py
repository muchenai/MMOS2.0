"""人员实薪和收款资料的独立权限，由 HR 模型和 IAM 目录共同登记。"""

PERSON_SENSITIVE_PERMISSIONS = (
    ("view_person_salary", "查看员工实薪"),
    ("record_renewal_salary", "登记续签实薪"),
    ("view_person_bank_summary", "查看员工收款资料摘要"),
    ("view_person_bank_details", "查看员工收款资料明细"),
)
PERSON_SENSITIVE_CODES = frozenset(f"hr.{code}" for code, _ in PERSON_SENSITIVE_PERMISSIONS)
