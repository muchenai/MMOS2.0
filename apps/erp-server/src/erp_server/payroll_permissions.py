"""二期各闭环独立授权。不能由旧岗位、人事角色、菜单组或读取权限自动推导。"""

# codename、中文动作、菜单对象、动作名、读取前置条件。
PAYROLL_COMPLETION = (
    (
        "import_salary_arrears",
        "按标准补发表导入月薪补发",
        "monthly_salary_trial",
        "import_arrears",
        "view_monthly_salary_trial",
    ),
    (
        "prepare_monthly_salary",
        "固化月薪试算并送审",
        "salary_closing",
        "prepare",
        "view_monthly_salary_trial",
    ),
    (
        "lock_monthly_salary",
        "飞书终审后锁定工资月",
        "salary_closing",
        "lock",
        "view_monthly_salary_trial",
    ),
    (
        "reopen_monthly_salary",
        "反锁并更正工资月",
        "salary_closing",
        "reopen",
        "view_monthly_salary_trial",
    ),
    (
        "correct_statutory_tax",
        "按反锁工资版本更正确认整月税单",
        "monthly_salary_trial",
        "correct_tax",
        "view_monthly_salary_trial",
    ),
    (
        "waive_monthly_income_tax",
        "确认有依据的个税豁免",
        "salary_closing",
        "waive",
        "view_monthly_salary_trial",
    ),
    ("view_funding_estimates", "查看备资预估", "funding_estimates", "view", None),
    (
        "generate_funding_estimates",
        "生成独立备资快照",
        "funding_estimates",
        "generate",
        "view_funding_estimates",
    ),
    (
        "export_funding_estimates",
        "导出备资预估",
        "funding_estimates",
        "export",
        "view_funding_estimates",
    ),
    (
        "export_salary_approval_attachment",
        "导出飞书薪资审批附件",
        "funding_estimates",
        "approval_attachment",
        "view_monthly_salary_trial",
    ),
    ("view_profit_commissions", "查看项目利润提成", "profit_commissions", "view", None),
    (
        "manage_profit_commissions",
        "试算与复核项目利润提成",
        "profit_commissions",
        "manage",
        "view_profit_commissions",
    ),
    (
        "confirm_profit_commissions",
        "确认提成和历史亏损结转",
        "profit_commissions",
        "confirm",
        "view_profit_commissions",
    ),
    (
        "export_profit_commissions",
        "导出项目利润提成",
        "profit_commissions",
        "export",
        "view_profit_commissions",
    ),
    ("view_housing_fund", "查看公积金档案与实缴", "benefit_coverage", "fund_view", None),
    (
        "manage_housing_fund",
        "办理公积金增减员与回执",
        "benefit_coverage",
        "fund_manage",
        "view_housing_fund",
    ),
    ("view_intern_liability", "查看实习生责任险", "benefit_coverage", "liability_view", None),
    (
        "manage_intern_liability",
        "办理责任险增减员和账单",
        "benefit_coverage",
        "liability_manage",
        "view_intern_liability",
    ),
    (
        "confirm_liability_bills",
        "确认责任险月缴退费账单",
        "benefit_coverage",
        "bill_confirm",
        "view_intern_liability",
    ),
    ("view_payslips", "查看个人脱敏工资条", "payslip_desk", "view", None),
    (
        "manage_payslips",
        "生成、核对工资条及登记送达与异议",
        "payslip_desk",
        "manage",
        "view_payslips",
    ),
    ("export_payslips", "导出个人或批量脱敏工资条", "payslip_desk", "export", "view_payslips"),
    (
        "export_salary_settlement",
        "受控导出已锁账发薪与报税底表",
        "payslip_desk",
        "settlement_export",
        "view_monthly_salary_trial",
    ),
    ("view_payslip_summary", "仅查看工资条汇总", "payslip_desk", "summary", None),
)
COMPLETION_CODES = frozenset(f"payroll.{r[0]}" for r in PAYROLL_COMPLETION)
COMPLETION_DEPS = {
    f"payroll.{r[0]}": (f"payroll.{r[4]}",) if r[4] else () for r in PAYROLL_COMPLETION
}
COMPLETION_DEPS["payroll.correct_statutory_tax"] += ("payroll.confirm_statutory_imports",)
