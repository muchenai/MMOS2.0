import { legacyCapabilities } from "../test/fixtures";
import { describe, expect, it } from "vitest";
import type { Capabilities } from "../features/projects/api";
import { buildNavigation, findNavigationLabel } from "./navigation";

const base: Capabilities = {
  ...legacyCapabilities,
  can_direct_create_project: false,
  can_view_projects: true,
  can_edit_projects: true,
  manage_all_projects: false,
  manage_customers: false,
  manage_people: false,
  manage_person_links: false,
  person_id: 7,
};

it("shows trial management for a current project member without global trial access", () => {
  const entries = (granted: boolean) => JSON.stringify(buildNavigation({
    capabilities: { ...base, permissions_mode: "GRANULAR", operations: {}, can_view_member_trials: granted },
    canReadAudit: false,
  }));
  expect(entries(true)).toContain('"/trials"');
  expect(entries(false)).not.toContain('"/trials"');
});

it("orders the finance menu as funds, billing and collection, approvals and payments, contracts and position costs", () => {
  const operations = { "annotation.view_customers": true, "annotation.view_project": true, "annotation.view_settlement_invoice": true, "annotation.view_settlement_receipt": true, "annotation.view_cash_journal": true, "annotation.view_bank_accounts": true, "integration.view_finance_approval": true };
  const items = buildNavigation({ capabilities: { ...base, permissions_mode: "GRANULAR", finance_access: true, operations, contracts: { view: true }, position_costs: { view_position_costs: true } }, canReadAudit: false });
  const finance = items.find(item => item.key === "finance-management")?.children ?? [];
  // The finance home is the workbench's 财务首页 tab, not a finance menu item.
  expect(finance.map(item => item.label)).toEqual(["资金", "开票与回款", "审批与付款", "公司合同", "岗位成本"]);
  expect(JSON.stringify(items)).not.toContain('"key":"/finance"');
  expect(finance[0].children?.map(item => [item.key, item.label])).toEqual([["/workbench/cash", "日记账"], ["/finance/banking", "银行账户"]]);
  expect(items.find(item => item.key === "/finance/customers")?.label).toBe("客户管理");
});

it.each([
  ["payment only", { "annotation.view_part_time_settlements_all": true }, "/finance/approvals", [["/finance/approvals/project-payment", "项目付款"]]],
  ["payment and unclassified records", { "annotation.view_part_time_settlements_all": true, "integration.view_finance_approval": true }, undefined, [["/finance/approvals/project-payment", "项目付款"], ["/finance/approvals", "审批记录"]]],
  ["unclassified records only", { "integration.view_finance_approval": true }, "/finance/approvals", undefined],
] as const)("names the approval menu 审批与付款 for %s", (_name, operations, groupKey, children) => {
  const items = buildNavigation({ capabilities: { ...base, permissions_mode: "GRANULAR", finance_access: true, finance_fields: { finance_approval: {} }, operations }, canReadAudit: false });
  const approvals = items.find(item => item.key === "finance-management")?.children?.find(item => item.label === "审批与付款");
  if (groupKey) expect(approvals?.key).toBe(groupKey);
  else expect(approvals?.key.startsWith("/")).toBe(false);
  expect(approvals?.children?.map(item => [item.key, item.label])).toEqual(children);
});

it.each(["LEGACY", "GRANULAR"] as const)("gives PMO billing arrangers their own entry under project management in %s", permissions_mode => {
  const items = buildNavigation({ capabilities: { ...base, permissions_mode, can_view_projects: false, operations: { "annotation.manage_billing_applications": true } }, canReadAudit: false });
  const management = items.find(item => item.key === "project-center")?.children?.find(item => item.key === "project-management")?.children ?? [];
  const keys = management.map(item => item.key);
  expect(keys.indexOf("/billing-applications")).toBe(keys.indexOf("/acceptances") + 1);
  expect(findNavigationLabel(items, "/billing-applications")).toBe("开票安排");
  expect(findNavigationLabel(items, "/billing-applications/9")).toBe("开票安排");
  expect(JSON.stringify(buildNavigation({ capabilities: { ...base, permissions_mode, operations: { "annotation.view_project": true, "annotation.view_acceptance": true } }, canReadAudit: false }))).not.toContain("/billing-applications");
});

it("opens acceptance management for project delegates without company billing access", () => {
  const capabilities: Capabilities = { ...base, permissions_mode: "GRANULAR", operations: { "annotation.view_project": true } };
  const items = (granted: boolean) => JSON.stringify(buildNavigation({
    capabilities: { ...capabilities, can_initiate_member_acceptance: granted }, canReadAudit: false,
  }));
  expect(items(false)).not.toContain("/acceptances");
  expect(items(true)).toContain("/acceptances");
  expect(items(true)).not.toContain("/billing-applications");
});

it("exposes banking only to explicit banking readers with finance access", () => {
  const capabilities = { ...base, finance_access: true, operations: { "annotation.view_bank_accounts": true } };
  expect(JSON.stringify(buildNavigation({ capabilities, canReadAudit: false }))).toContain('/finance/banking');
  expect(JSON.stringify(buildNavigation({ capabilities: { ...capabilities, finance_access: false }, canReadAudit: false }))).not.toContain('/finance/banking');
  expect(JSON.stringify(buildNavigation({ capabilities: { ...capabilities, operations: { "annotation.manage_bank_accounts": true } }, canReadAudit: false }))).not.toContain('/finance/banking');
});

it("keeps customer management and project navigation when finance access is denied", () => {
  const capabilities: Capabilities = { ...base, permissions_mode: "GRANULAR", finance_access: false, operations: { "annotation.view_project": true, "annotation.view_customers": true, "annotation.view_settlement_invoice": true, "annotation.view_cash_journal": true } };
  const items = buildNavigation({ capabilities, canReadAudit: false });
  expect(items.some(item => item.key === "finance-management")).toBe(false);
  expect(JSON.stringify(items)).toContain("/projects");
  expect(findNavigationLabel(items, "/finance/customers")).toBe("客户管理");
});

it.each(["annotation.view_customers", "annotation.create_customer"])("opens customer management with only %s", code => {
  const capabilities: Capabilities = { ...base, permissions_mode: "GRANULAR", finance_access: false, operations: { [code]: true } };
  const items = buildNavigation({ capabilities, canReadAudit: false });
  expect(findNavigationLabel(items, "/finance/customers")).toBe("客户管理");
  expect(items.some(item => item.key === "finance-management")).toBe(false);
});

it.each(['integration.manage_project_incentive_sync', 'integration.retry_project_incentive_sync', 'annotation.link_project_incentive_plans'])('opens project settings for incentive operation %s alone', code => {
  const capabilities = { ...base, permissions_mode: 'GRANULAR' as const, operations: { [code]: true } };
  expect(JSON.stringify(buildNavigation({ capabilities, canReadAudit: false }))).toContain('/project-group-settings');
  expect(JSON.stringify(buildNavigation({ capabilities: { ...capabilities, operations: {} }, canReadAudit: false }))).not.toContain('/project-group-settings');
});

it.each(['annotation.view_project_output', 'annotation.configure_output_person_types'])('opens project settings for the independent output-type operation %s', code => {
  const items = buildNavigation({ capabilities: { ...base, permissions_mode: 'GRANULAR', operations: { [code]: true } }, canReadAudit: false });
  expect(JSON.stringify(items)).toContain('/project-group-settings');
  expect(JSON.stringify(buildNavigation({ capabilities: { ...base, operations: { [code]: false } }, canReadAudit: false }))).not.toContain('/project-group-settings');
});

it.each(["LEGACY", "GRANULAR"] as const)("shows the finance journal only with its explicit read operation in %s", permissions_mode => {
  const cashOnly: Capabilities = { ...base, permissions_mode, can_view_projects: false, operations: { "annotation.view_cash_journal": true } };
  const items = buildNavigation({ capabilities: cashOnly, canReadAudit: false });
  const funds = items.find(item => item.key === "finance-management")?.children?.find(item => item.key === "finance-funds");
  expect(funds?.label).toBe("资金");
  expect(funds?.children).toContainEqual(expect.objectContaining({ key: "/workbench/cash", label: "日记账" }));
  expect(findNavigationLabel(items, "/workbench/cash")).toBe("日记账");
  expect(items.find(item => item.key === "/")?.label).toBe("工作台");
  expect(JSON.stringify(buildNavigation({ capabilities: { ...cashOnly, operations: { "annotation.view_cash_journal": false } }, canReadAudit: false }))).not.toContain("/workbench/cash");
});

const deniedCashOperations: Record<string, boolean>[] = [
  { "annotation.view_project": true, "annotation.view_settlement_invoice": true, "annotation.create_settlement_receipt": true },
  { "annotation.manage_cash_journal": true },
  {},
];
it.each(deniedCashOperations)("does not infer journal read access from project, billing or maintenance rights %j", operations => {
  const items = buildNavigation({ capabilities: { ...base, can_view_settlement: true, can_record_receipt: true, manage_all_projects: true, manage_customers: true, operations }, canReadAudit: false });
  expect(JSON.stringify(items)).not.toContain("/workbench/cash");
});

it("places scoped external people under HR for project readers without granting full HR access", () => {
  const items = buildNavigation({ capabilities: { ...base, permissions_mode: "GRANULAR", operations: { "annotation.view_project": true, "annotation.view_external_people": true } }, canReadAudit: false });
  expect(items.find(item => item.key === "hr-management")?.children).toContainEqual(expect.objectContaining({ key: "/external-people", label: "外部人员库" }));
  expect(JSON.stringify(items)).not.toContain('"key":"/people"');
  expect(findNavigationLabel(items, "/external-people/3")).toBe("外部人员库");
});

it("nests the project roster under management and places the allocation pool before settings", () => {
  const capabilities: Capabilities = {
    ...base, permissions_mode: "GRANULAR",
    operations: { "annotation.read_personnel_schedule": true, "integration.configure_project_groups": true },
  };
  const center = buildNavigation({ capabilities, canReadAudit: false }).find(item => item.key === "project-center");
  expect(center?.children?.map(item => item.key)).toEqual(["project-management", "/project-intern-pool", "/project-group-settings"]);
  expect(center?.children?.find(item => item.key === "project-management")?.children).toContainEqual(
    expect.objectContaining({ key: "/project-people", label: "在项人员" }),
  );
});

it.each([
  [false, false], [true, false], [false, true], [true, true],
])("uses one personnel menu for directory %s and scheduling %s", (directory, scheduling) => {
  const capabilities: Capabilities = {
    ...base, permissions_mode: "GRANULAR", can_view_projects: directory,
    operations: { "annotation.read_personnel_schedule": scheduling },
  };
  const items = buildNavigation({ capabilities, canReadAudit: false });
  const center = items.find(item => item.key === "project-center");
  const management = center?.children?.find(item => item.key === "project-management");
  const personnel = management?.children?.filter(item =>
    item.key === "/project-people" || item.key === "/project-personnel") ?? [];
  expect(personnel.map(item => [item.key, item.label])).toEqual(
    directory || scheduling ? [["/project-people", "在项人员"]] : [],
  );
  expect(center?.children?.find(item => item.key === "/project-intern-pool")?.label).toBe(scheduling ? "可用人员" : undefined);
});

it("uses the calendar permission in granular mode and ignores the legacy source grant", () => {
  const granular = { ...base, permissions_mode: "GRANULAR" as const };
  const menu = (operations: Capabilities["operations"]) =>
    buildNavigation({ capabilities: { ...granular, operations }, canReadAudit: false });
  expect(JSON.stringify(menu({ "organization.manage_operating_calendar": true }))).toContain("/company-calendar");
  expect(JSON.stringify(menu({ "annotation.manage_operating_sources": true }))).not.toContain("/company-calendar");
});

it("places company calendar under organization using its existing independent permission", () => {
  const items = buildNavigation({ capabilities: { ...base, operations: { "annotation.manage_operating_sources": true } }, canReadAudit: false });
  expect(items.find(item => item.key === "organization-management")?.children).toContainEqual(expect.objectContaining({ key: "/company-calendar", label: "公司工作日历" }));
  expect(JSON.stringify(buildNavigation({ capabilities: { ...base, operations: {} }, canReadAudit: false }))).not.toContain("/company-calendar");
});

it('shows position costs under finance only with its explicit capability', () => {
  const items = buildNavigation({ capabilities: { ...base, position_costs: { view_current_position_cost_summary: true } }, canReadAudit: false });
  expect(items.find(item => item.key === 'finance-management')?.children).toContainEqual(expect.objectContaining({ key: '/position-costs', label: '岗位成本' }));
  expect(items.find(item => item.key === 'organization-management')?.children ?? []).not.toContainEqual(expect.objectContaining({ key: '/position-costs' }));
  expect(JSON.stringify(buildNavigation({ capabilities: { ...base, manage_position_costs: true, position_costs: {} }, canReadAudit: false }))).not.toContain('/position-costs');
});

it.each(["LEGACY", "GRANULAR"] as const)("gates group settings by the explicit operation in %s", mode => {
  const caps = { ...base, permissions_mode: mode, operations: { "integration.configure_project_groups": true } };
  const items = buildNavigation({ capabilities: caps, canReadAudit: false });
  expect(items.find(item => item.key === "project-center")?.children).toContainEqual(expect.objectContaining({
    key: "/project-group-settings", label: "项目配置",
  }));
  expect(items.filter(item => item.key !== "project-center").some(item =>
    item.children?.some(child => child.key === "/project-group-settings"),
  )).toBe(false);
  expect(findNavigationLabel(items, "/project-group-settings")).toBe("项目配置");
  expect(JSON.stringify(buildNavigation({ capabilities: { ...caps, operations: {} }, canReadAudit: false }))).not.toContain("项目配置");
});

describe("buildNavigation", () => {
  it('hides /directory-sync from navigation even when sync or HR approval configuration grants exist', () => {
    const configure = JSON.stringify(buildNavigation({ capabilities: { ...base, permissions_mode: 'GRANULAR', operations: { 'integration.configure_hr_approvals': true } }, canReadAudit: false }));
    expect(configure).not.toContain('directory-sync');
    expect(configure).not.toContain('飞书同步中心');
    const read = JSON.stringify(buildNavigation({ capabilities: { ...base, permissions_mode: 'GRANULAR', manage_directory_sync: false, operations: { 'integration.view_sync': true } }, canReadAudit: false }));
    expect(read).not.toContain('directory-sync');
    expect(read).not.toContain('飞书同步中心');
    const coarse = JSON.stringify(buildNavigation({ capabilities: { ...base, manage_directory_sync: true }, canReadAudit: false }));
    expect(coarse).not.toContain('directory-sync');
  });
  it("shows PM project routes without PMO administration routes", () => {
    const items = buildNavigation({ capabilities: base, canReadAudit: false });
    const serialized = JSON.stringify(items);

    expect(serialized).toContain("项目主库");
    expect(serialized).toContain("需求列表");
    expect(serialized).not.toContain("全部需求");
    expect(serialized).not.toContain("可承接");
    expect(serialized).not.toContain("承接中");
    expect(serialized).not.toContain("已承接");
    expect(serialized).not.toContain("已下架");
    expect(serialized).not.toContain("可承接需求");
    expect(serialized).not.toContain("客户管理");
    expect(serialized).toContain("客户台账");
    expect(items).toContainEqual(expect.objectContaining({ key: "/finance/customers", label: "客户台账" }));
    expect(items.flatMap(item => item.children ?? []).some(item => item.key === "/finance/customers")).toBe(false);
  });

  it("shows independent administrative capabilities", () => {
    const items = buildNavigation({
      capabilities: {
        ...base,
        can_direct_create_project: false,
        can_view_projects: false,
        manage_people: true,
        manage_person_links: true,
      },
      canReadAudit: true,
    });
    const serialized = JSON.stringify(items);

    expect(serialized).toContain("人员主库");
    expect(serialized).not.toContain("身份关联");
    expect(serialized).toContain("安全审计");
    expect(serialized).not.toContain("项目主库");
  });

  it("groups customers, people, and organization under their own sections", () => {
    const items = buildNavigation({
      capabilities: {
        ...base,
        can_view_projects: false,
        manage_customers: true,
        manage_people: true,
        operations: { "hr.view_onboarding_candidates": true, "hr.view_onboarding_cases": true },
        manage_directory_sync: true,
        manage_person_links: true,
        manage_organization: true,
      },
      canReadAudit: false,
    });
    expect(items.find((item) => item.key === "project-center")?.children?.map((item) => item.key)).toEqual(["project-management"]);
    expect(items).toContainEqual(expect.objectContaining({ key: "/finance/customers", label: "客户管理" }));
    expect(items.some(item => item.key === "finance-management")).toBe(false);
    expect(findNavigationLabel(items, "/finance/customers/7")).toBe("客户管理");
    expect(items.find((item) => item.key === "hr-management")?.label).toBe("人事管理");
    expect(items.find((item) => item.key === "hr-management")?.children?.map((item) => item.key)).toEqual([
      "/hr/candidates",
      "hr-personnel-changes",
      "/hr/contracts",
      "/people",
    ]);
    const changes = items.find(item => item.key === "hr-management")?.children?.find(item => item.key === "hr-personnel-changes");
    expect(changes?.children?.map(item => item.key)).toEqual(["/hr/onboarding"]);
    expect(findNavigationLabel(items, "/hr/onboarding/7")).toBe("入职清单");
    expect(items.find((item) => item.key === "organization-management")?.label).toBe("组织管理");
    expect(items.find((item) => item.key === "organization-management")?.children?.map((item) => item.key)).toEqual(["/organization"]);
    expect(items.some((item) => item.key === "base-data")).toBe(false);
  });

  it("shows organization and directory administration only with their permissions", () => {
    const denied = JSON.stringify(buildNavigation({ capabilities: base, canReadAudit: false }));
    expect(denied).not.toContain("组织与职位维护");
    expect(denied).not.toContain("飞书通讯录导入");
    const allowed = JSON.stringify(buildNavigation({
      capabilities: { ...base, manage_organization: true, manage_directory_sync: true },
      canReadAudit: false,
    }));
    expect(allowed).toContain("组织与职位维护");
    expect(allowed).not.toContain("飞书通讯录导入");
  });

  it("finds a child label for deep detail paths", () => {
    const items = buildNavigation({ capabilities: base, canReadAudit: false });

    expect(findNavigationLabel(items, "/projects/18")).toBe("项目主库");
  });

  it("places ledgers under finance for an authorized project viewer", () => {
    const items = buildNavigation({ capabilities: { ...base, can_view_settlement: true }, canReadAudit: false });
    const center = items.find((item) => item.key === "project-center");
    const stages = center?.children?.find((item) => item.key === "project-management");

    expect(stages?.label).toBe("项目管理");
    expect(stages?.children?.map((item) => [item.key, item.label])).toEqual([
      ["/applications", "立项申请"],
      ["/trials", "试标管理"],
      ["/quotations", "报价管理"],
      ["/output-attendance", "产出出勤"],
      ["/acceptances", "验收管理"],
      ["/project-people", "在项人员"],
    ]);
    const finance = items.find((item) => item.key === "finance-management");
    expect(finance?.label).toBe("财务");
    expect(finance?.children?.map((item) => [item.key, item.label])).toEqual([["finance-billing", "开票与回款"]]);
    expect(finance?.children?.[0].children?.map((item) => [item.key, item.label])).toEqual([
      ["/invoices", "开票"],
      ["/receipts", "回款"],
    ]);
    expect(findNavigationLabel(items, "/invoices")).toBe("开票");
    expect(findNavigationLabel(items, "/trials/3")).toBe("试标管理");
  });

  it("hides project stages without project viewing permission", () => {
    const items = buildNavigation({
      capabilities: { ...base, can_direct_create_project: false,
      can_view_projects: false, manage_all_projects: true },
      canReadAudit: false,
    });
    const center = items.find((item) => item.key === "project-center");

    expect(center?.children?.find((item) => item.key === "project-management")?.children?.map(({ key, label }) => ({ key, label }))).toEqual([{ key: "/output-attendance", label: "产出出勤" }]);
    expect(items.some((item) => item.key === "finance-management")).toBe(false);
  });
});
it("keeps a single sidebar requirement entry for managers", () => {
  const items = buildNavigation({ capabilities: { ...base, manage_all_projects: true }, canReadAudit: false });
  const entry = items.find(item => item.key === "project-center")?.children?.find(item => item.key === "/requirements");
  expect(entry && { key: entry.key, label: entry.label }).toEqual({ key: "/requirements", label: "需求列表" });
  expect(findNavigationLabel(items, "/requirements/applying")).toBe("需求列表");
});
it("requires finance viewing permission in addition to project viewing permission", () => {
  const names = (capabilities: Capabilities) => JSON.stringify(buildNavigation({ capabilities, canReadAudit: false }));
  expect(names(base)).not.toContain("/invoices");
  expect(names({ ...base, can_view_settlement: true })).toContain("/receipts");
  expect(names({ ...base, can_view_projects: false, can_view_settlement: true })).not.toContain("/receipts");
});

it("shows granular invoice and receipt ledgers without project viewing permission", () => {
  const items = buildNavigation({ capabilities: { ...base, permissions_mode: "GRANULAR", can_view_projects: false, finance_access: true, operations: { "annotation.view_settlement_invoice": true, "annotation.view_settlement_receivable": true } }, canReadAudit: false });
  const billing = items.find((item) => item.key === "finance-management")?.children?.find((item) => item.key === "finance-billing");
  expect(billing?.children?.map((item) => item.key)).toEqual(["/invoices", "/receipts"]);
  expect(JSON.stringify(items)).not.toContain("项目主库");
});

it("shows output collection for independent source access without project access", () => {
  const items = buildNavigation({ capabilities: { ...base, permissions_mode: "GRANULAR", can_view_projects: false, operations: { "annotation.view_project_output_configuration": true } }, canReadAudit: false });
  expect(JSON.stringify(items)).toContain("产出出勤");
  expect(JSON.stringify(items)).not.toContain("项目主库");
});

it("places a single output-attendance entry between quotation and acceptance", () => {
  const items = buildNavigation({ capabilities: { ...base, operations: { "annotation.view_monthly_attendance": true } }, canReadAudit: false });
  const center = items.find(item => item.key === "project-center");
  const management = center?.children?.find(item => item.key === "project-management")?.children ?? [];
  const keys = management.map(item => item.key);
  expect(keys.indexOf("/output-attendance")).toBe(keys.indexOf("/quotations") + 1);
  expect(keys.indexOf("/acceptances")).toBe(keys.indexOf("/output-attendance") + 1);
  expect(JSON.stringify(items)).not.toContain('"key":"/attendance"');
  expect(JSON.stringify(items)).not.toContain('"key":"/outputs"');
  expect(findNavigationLabel(items, "/attendance/month-changes/3")).toBe("产出出勤");
});

it("keeps a reviewer-only account out of the attendance workspace menu", () => {
  const items = buildNavigation({ capabilities: { ...base, permissions_mode: "GRANULAR", operations: { "annotation.review_monthly_attendance": true } }, canReadAudit: false });
  expect(JSON.stringify(items)).not.toContain('"key":"/output-attendance"');
});

it("offers the combined entry to attendance-only accounts", () => {
  const items = buildNavigation({ capabilities: { ...base, permissions_mode: "GRANULAR", can_view_projects: false, operations: { "annotation.submit_monthly_attendance": true } }, canReadAudit: false });
  expect(items.find(item => item.key === "project-center")?.children?.[0].children?.map(({ key, label }) => ({ key, label }))).toEqual([{ key: "/output-attendance", label: "产出出勤" }]);
  expect(items.some(item => item.key === "hr-management")).toBe(false);
});

it.each(['view', 'configure', 'sync', 'retry', 'history'])('shows contracts for independent %s capability only', capability => {
  const allowed = buildNavigation({ capabilities: { ...base, contracts: { [capability]: true } }, canReadAudit: false });
  expect(allowed.find(item => item.key === 'finance-management')?.children).toContainEqual(expect.objectContaining({ key: '/contracts' }));
  const denied = buildNavigation({ capabilities: { ...base, contracts: {}, manage_position_costs: true, operations: { 'annotation.view_project': true } }, canReadAudit: false });
  expect(JSON.stringify(denied)).not.toContain('/contracts');
});

it("shows runtime status only for its explicit operation and never infers it from audit", () => {
  expect(JSON.stringify(buildNavigation({ capabilities: { ...base, operations: { "iam.view_system_status": true } }, canReadAudit: false }))).toContain('/system-status');
  expect(JSON.stringify(buildNavigation({ capabilities: { ...base, operations: {} }, canReadAudit: true }))).not.toContain('/system-status');
});
it("does not show external people with project permission alone", () => {
  expect(JSON.stringify(buildNavigation({ capabilities: { ...base, permissions_mode: "GRANULAR", operations: { "annotation.view_project": true } }, canReadAudit: false }))).not.toContain('/external-people');
});

it("shows the onboarding list for hr.view_onboarding_cases without candidate scope permission", () => {
  const items = buildNavigation({
    capabilities: {
      ...base,
      permissions_mode: "GRANULAR",
      can_view_projects: false,
      operations: {
        "hr.view_onboarding_cases": true,
        "hr.manage_onboarding_candidate_scope": false,
        "hr.view_onboarding_candidates": false,
      },
    },
    canReadAudit: false,
  });
  const hr = items.find((item) => item.key === "hr-management");
  const changes = hr?.children?.find((item) => item.key === "hr-personnel-changes");
  expect(changes?.children?.map((item) => item.key)).toEqual(["/hr/onboarding"]);
  expect(findNavigationLabel(items, "/hr/onboarding")).toBe("入职清单");
  expect(JSON.stringify(items)).not.toContain("/hr/candidates");
});

it("shows recruitment requests navigation for read-only hr.view_recruitment_requests", () => {
  const items = buildNavigation({
    capabilities: {
      ...base,
      permissions_mode: "GRANULAR",
      can_view_projects: false,
      operations: {
        "hr.view_recruitment_requests": true,
      },
    },
    canReadAudit: false,
  });
  const recruitment = items.find((item) => item.key === "recruitment");
  expect(recruitment?.children).toContainEqual(expect.objectContaining({ key: "/recruitment-requests", label: "招聘提报" }));
  expect(findNavigationLabel(items, "/recruitment-requests")).toBe("招聘提报");
});
