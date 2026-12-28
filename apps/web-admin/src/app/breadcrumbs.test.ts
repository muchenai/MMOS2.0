import { expect, it } from "vitest";
import { buildBreadcrumbs } from "./breadcrumbs";

it("builds ordinary breadcrumbs without requiring an approval route helper", () => {
  expect(buildBreadcrumbs("/projects", "MMOS", [{ key: "/projects", label: "项目主库" }])).toEqual([
    { label: "MMOS", href: "/" }, { label: "项目主库" },
  ]);
});

it("places the authorized journal under finance while keeping operating breadcrumbs intact", () => {
  const navigation = [{ key: "finance-management", label: "财务", children: [{ key: "/workbench/cash", label: "日记账" }] }];
  expect(buildBreadcrumbs("/workbench/cash", "MMOS", navigation)).toEqual([{ label: "MMOS", href: "/" }, { label: "财务" }, { label: "日记账" }]);
  expect(buildBreadcrumbs("/workbench/cash/", "MMOS", navigation).map(item => item.label)).toEqual(["MMOS", "财务", "日记账"]);
  expect(buildBreadcrumbs("/workbench/cash", "MMOS", []).map(item => item.label)).toEqual(["MMOS", "页面不存在或无权访问"]);
  expect(buildBreadcrumbs("/workbench/reports/7", "MMOS", []).map(item => item.label)).toEqual(["MMOS", "工作台", "经营周报详情"]);
});
it.each([
  ["/billing-applications/9", "/billing-applications", "开票安排", "开票申请详情"],
  ["/finance/billing-applications/9", "/invoices", "开票", "开票申请详情"],
  ["/acceptance-groups/7", "/acceptances", "验收管理", "合并验收详情"],
  ["/finance-groups/7", "/invoices", "开票", "合并开票申请"],
])("keeps the authorized parent link for %s", (path, parent, label, detail) => {
  expect(buildBreadcrumbs(path, "MMOS", [{ key: parent, label }])).toEqual([
    { label: "MMOS", href: "/" }, { label, href: parent }, { label: detail },
  ]);
  expect(buildBreadcrumbs(path, "MMOS", [])).toEqual([
    { label: "MMOS", href: "/" }, { label: "页面不存在或无权访问" },
  ]);
});

it("does not let a PMO billing detail fall back to the acceptance list", () => {
  expect(buildBreadcrumbs("/billing-applications/9", "MMOS", [{ key: "/acceptances", label: "验收管理" }]).map(item => item.label)).toEqual(["MMOS", "页面不存在或无权访问"]);
});

it("shows the unclassified record list as its own level next to project payment", () => {
  const navigation = [{ key: "finance-management", label: "财务", children: [{ key: "finance-approvals-records", label: "审批与付款", children: [
    { key: "/finance/approvals/project-payment", label: "项目付款" }, { key: "/finance/approvals", label: "审批记录" },
  ] }] }];
  expect(buildBreadcrumbs("/finance/approvals", "MMOS", navigation).map(item => item.label)).toEqual(["MMOS", "财务", "审批与付款", "审批记录"]);
  expect(buildBreadcrumbs("/finance/approvals/records/7", "MMOS", navigation)).toEqual([
    { label: "MMOS", href: "/" }, { label: "财务" }, { label: "审批与付款", href: "/finance/approvals" },
    { label: "审批记录", href: "/finance/approvals" }, { label: "审批详情" },
  ]);
  const single = [{ key: "finance-management", label: "财务", children: [{ key: "/finance/approvals", label: "审批与付款" }] }];
  expect(buildBreadcrumbs("/finance/approvals", "MMOS", single).map(item => item.label)).toEqual(["MMOS", "财务", "审批与付款"]);
});

const items = [{ key: "project-center", label: "项目中心", children: [
  { key: "/projects", label: "项目主库" }, { key: "/requirements", label: "需求列表" },
  { key: "/trials", label: "试标管理" }, { key: "/applications", label: "立项申请" },
] }];

it("treats the retired project import URL as an unknown page", () => {
  expect(buildBreadcrumbs("/projects/historical-import", "MMOS", items)).toEqual([
    { label: "MMOS", href: "/" }, { label: "页面不存在或无权访问" },
  ]);
});

it.each([
  ["/output-attendance", ["MMOS", "产出出勤"], undefined],
  ["/outputs", ["MMOS", "产出出勤"], undefined],
  ["/outputs/projects/12", ["MMOS", "产出出勤", "项目产出"], "/outputs"],
  ["/outputs/projects/12/people/hash", ["MMOS", "产出出勤", "项目产出", "人员历史"], "/outputs"],
  ["/outputs/jobs/3", ["MMOS", "产出出勤", "同步任务"], "/outputs"],
  ["/attendance", ["MMOS", "产出出勤"], undefined],
  ["/attendance/month-changes/3", ["MMOS", "产出出勤", "提报详情"], "/attendance"],
  ["/attendance/submissions/3", ["MMOS", "产出出勤"], undefined],
  ["/attendance/projects/12/month/2026-10", ["MMOS", "产出出勤"], undefined],
  ["/attendance/batches", ["MMOS", "产出出勤"], undefined],
  ["/attendance/batches/7", ["MMOS", "产出出勤"], undefined],
])("places %s under the combined workspace without a duplicate tab level", (path, labels, parentHref) => {
  const crumbs = buildBreadcrumbs(path as string, "MMOS", [{ key: "/output-attendance", label: "产出出勤" }]);
  expect(crumbs.map(item => item.label)).toEqual(labels);
  expect(crumbs[1].href).toBe(parentHref);
  expect(crumbs.at(-1)?.href).toBeUndefined();
  if ((path as string).includes("/people/")) expect(crumbs[2].href).toBe("/outputs/projects/12");
});

it("preserves the selected PM, month and filters in the month change breadcrumb", () => {
  const query = "?owner=4&month=2026-10&tab=history&history_page=2";
  const crumbs = buildBreadcrumbs("/attendance/month-changes/7", "MMOS", [{ key: "/output-attendance", label: "产出出勤" }], query);
  expect(crumbs[1].href).toBe(`/attendance${query}`);
});

it.each(["/applications/subprojects/new", "/applications/subprojects/new/parent/12", "/applications/pmo/subprojects/new"])("labels child creation %s under existing applications", path => {
  expect(buildBreadcrumbs(path, "MMOS", items)).toEqual([{ label: "MMOS", href: "/" }, { label: "立项申请", href: "/applications" }, { label: "子项目立项" }]);
});

it("labels unified direct initiation /applications/new and its historical /projects/new alias under applications", () => {
  expect(buildBreadcrumbs("/applications/new", "MMOS", items)).toEqual([
    { label: "MMOS", href: "/" },
    { label: "立项申请", href: "/applications" },
    { label: "直接立项" },
  ]);
  expect(buildBreadcrumbs("/applications/new/", "MMOS", items)).toEqual([
    { label: "MMOS", href: "/" },
    { label: "立项申请", href: "/applications" },
    { label: "直接立项" },
  ]);
  expect(buildBreadcrumbs("/applications/new", "MMOS", [])).toEqual([
    { label: "MMOS", href: "/" },
    { label: "页面不存在或无权访问" },
  ]);
  expect(buildBreadcrumbs("/projects/new", "MMOS", items, "", { unifiedDirectInitiation: true })).toEqual([
    { label: "MMOS", href: "/" },
    { label: "立项申请", href: "/applications" },
    { label: "直接立项" },
  ]);
  expect(
    buildBreadcrumbs("/projects/new", "MMOS", [{ key: "/projects", label: "项目主库" }], "", {
      unifiedDirectInitiation: true,
    }),
  ).toEqual([
    { label: "MMOS", href: "/" },
    { label: "项目主库", href: "/projects" },
    { label: "创建项目" },
  ]);
});

it("appends role configuration breadcrumb when editing a role under permissions", () => {
  const nav = [{ key: "/permissions", label: "权限管理" }];
  expect(buildBreadcrumbs("/permissions", "MMOS", nav, "?tab=roles&view=role-config")).toEqual([
    { label: "MMOS", href: "/" },
    { label: "权限管理", href: "/permissions?tab=roles" },
    { label: "角色配置" },
  ]);
  expect(buildBreadcrumbs("/permissions", "MMOS", nav, "?tab=roles")).toEqual([
    { label: "MMOS", href: "/" },
    { label: "权限管理" },
  ]);
});

it("appends sync records and settings breadcrumbs under /directory-sync (R27-02)", () => {
  const nav = [{ key: "/directory-sync", label: "飞书同步中心" }];
  expect(buildBreadcrumbs("/directory-sync", "MMOS", nav, "?section=records")).toEqual([
    { label: "MMOS", href: "/" },
    { label: "飞书同步中心", href: "/directory-sync" },
    { label: "同步记录" },
  ]);
  expect(buildBreadcrumbs("/directory-sync", "MMOS", nav, "?section=settings")).toEqual([
    { label: "MMOS", href: "/" },
    { label: "飞书同步中心", href: "/directory-sync" },
    { label: "同步配置" },
  ]);
  expect(buildBreadcrumbs("/directory-sync", "MMOS", nav, "")).toEqual([
    { label: "MMOS", href: "/" },
    { label: "飞书同步中心" },
  ]);
});

it("preserves the requirement parent for direct section links", () => {
  const navigation = [{ key: "/requirements", label: "需求列表" }];
  expect(buildBreadcrumbs("/requirements/applying", "MMOS", navigation)).toEqual([
    { label: "MMOS", href: "/" }, { label: "需求列表", href: "/requirements" }, { label: "承接中" },
  ]);
});

it.each([['onboarding', '入职'], ['probation', '转正'], ['transfer', '调岗'], ['resignation', '离职']])('places the %s approval section below the approval workspace', (path, label) => {
  expect(buildBreadcrumbs(`/hr-approvals/${path}`, 'MMOS', [{ key: '/hr-approvals', label: '人事审批', children: [{ key: `/hr-approvals/${path}`, label }] }])).toEqual([
    { label: 'MMOS', href: '/' }, { label: '人事审批' }, { label },
  ]);
});

it("labels the standalone quotation form and links back to quotation management", () => {
  expect(buildBreadcrumbs("/quotations/12/edit", "MMOS", [{ key: "/quotations", label: "报价管理" }])).toEqual([
    { label: "MMOS", href: "/" }, { label: "报价管理", href: "/quotations" }, { label: "项目报价" },
  ]);
});
it.each([["amend", "修改报价"], ["adjustments", "报价财务差额"], ["amendments/8", "报价修改记录"]])("keeps the actual quotation parent for %s", (suffix, label) => {
  expect(buildBreadcrumbs(`/quotations/12/${suffix}`, "MMOS", [{ key: "/quotations", label: "报价管理" }])).toEqual([
    { label: "MMOS", href: "/" }, { label: "报价管理", href: "/quotations" }, { label: "报价详情", href: "/quotations/12" }, { label },
  ]);
});

it("preserves project and quotation parents for signing deep links", () => {
  expect(buildBreadcrumbs("/projects/12/signing", "MMOS", items)).toEqual([
    { label: "MMOS", href: "/" }, { label: "项目主库", href: "/projects" },
    { label: "项目详情", href: "/projects/12" }, { label: "客户标识与签单" },
  ]);
  expect(buildBreadcrumbs("/quotations/12/history/21", "MMOS", [{ key: "/quotations", label: "报价管理" }])).toEqual([
    { label: "MMOS", href: "/" }, { label: "报价管理", href: "/quotations" },
    { label: "报价详情", href: "/quotations/12" }, { label: "历史报价" },
  ]);
});

it("derives a four-level stage trail from a directly opened URL", () => {
  expect(buildBreadcrumbs("/projects/12/stages/acceptance/", "MMOS", items)).toEqual([
    { label: "MMOS", href: "/" }, { label: "项目主库", href: "/projects" },
    { label: "项目详情", href: "/projects/12" }, { label: "验收" },
  ]);
});
it.each([
  ["/projects/new", "/projects", "创建项目"],
  ["/projects/12", "/projects", "项目详情"],
  ["/requirements/new", "/requirements", "创建需求"],
  ["/requirements/3", "/requirements", "需求详情"],
  ["/applications/4", "/applications", "立项申请详情"],
  ["/trials/5", "/trials", "试标详情"],
  ["/todos/6", "/todos", "待办详情"],
])("gives %s its actual parent route", (path, parent, label) => {
  const crumbs = buildBreadcrumbs(path, "MMOS", items);
  expect(crumbs.at(-2)?.href).toBe(parent);
  expect(crumbs.at(-1)).toEqual({ label });
});
it.each(["/projects/12/stages/missing", "/projects/12/garbage", "/trials/new", "/unknown"])("does not invent parents for unsupported URL %s", (path) => {
  expect(buildBreadcrumbs(path, "MMOS", items)).toEqual([
    { label: "MMOS", href: "/" }, { label: "页面不存在或无权访问" },
  ]);
});
it("does not expose unavailable business parents", () => {
  expect(buildBreadcrumbs("/projects/12/stages/trial", "MMOS", []).filter((item) => item.href)).toEqual([{ label: "MMOS", href: "/" }]);
});
it("supports home and personal pages without business capabilities", () => {
  expect(buildBreadcrumbs("/", "MMOS", []).at(-1)).toEqual({ label: "工作台" });
  expect(buildBreadcrumbs("/settings", "MMOS", []).at(-1)).toEqual({ label: "我的设置" });
});

it.each([["acceptances", "阶段验收"], ["finance", "开票与回款"], ["history", "变更记录"], ["stages", "概况"]])("links project section %s to its overview", (key, label) => {
  expect(buildBreadcrumbs(`/projects/12/${key}`, "MMOS", [{ key: "/projects", label: "项目主库" }])).toEqual([
    { label: "MMOS", href: "/" }, { label: "项目主库", href: "/projects" }, { label: "项目详情", href: "/projects/12" }, { label },
  ]);
});

it("labels output collection without generic project visibility", () => {
  expect(buildBreadcrumbs("/outputs", "MMOS", [{ key: "/outputs", label: "产出收集" }])).toEqual([{ label: "MMOS", href: "/" }, { label: "产出收集" }]);
});

it.each([['/outputs/projects/12', '项目产出'], ['/outputs/jobs/3', '同步任务']])('labels valid output route %s with its independent parent', (path, label) => {
  expect(buildBreadcrumbs(path, 'MMOS', [{ key: '/outputs', label: '产出收集' }])).toEqual([{ label: 'MMOS', href: '/' }, { label: '产出收集', href: '/outputs' }, { label }]);
});
it('links person output history to its project output without generic project visibility', () => {
  expect(buildBreadcrumbs('/outputs/projects/12/people/external%3A12%3A%E5%BC%A0', 'MMOS', [{ key: '/outputs', label: '产出收集' }])).toEqual([{ label: 'MMOS', href: '/' }, { label: '产出收集', href: '/outputs' }, { label: '项目产出', href: '/outputs/projects/12' }, { label: '人员历史' }]);
});

it("places customer management at the top level for current and legacy links", () => {
  const navigation = [{ key: "/finance/customers", label: "客户管理" }];
  for (const path of ["/customers", "/finance/customers"]) {
    expect(buildBreadcrumbs(path, "MMOS", navigation)).toEqual([
      { label: "MMOS", href: "/" }, { label: "客户管理" },
    ]);
  }
  expect(buildBreadcrumbs("/finance/customers/7", "MMOS", navigation)).toEqual([
    { label: "MMOS", href: "/" }, { label: "客户管理", href: "/finance/customers" }, { label: "客户详情" },
  ]);
});

it("places position costs under finance", () => {
  expect(buildBreadcrumbs("/position-costs", "MMOS", [{ key: "finance-management", label: "财务", children: [{ key: "/position-costs", label: "岗位成本" }] }]).map(item => item.label)).toEqual(["MMOS", "财务", "岗位成本"]);
});

it("uses the granted runtime status label for its breadcrumb", () => {
  expect(buildBreadcrumbs("/system-status", "MMOS", [{ key: "/system-status", label: "运行状态" }])).toEqual([{ label: "MMOS", href: "/" }, { label: "运行状态" }]);
});

it.each(["/recruitment-requests/1", "/recruitment-requests/125/"])("labels authorized recruitment detail %s with its list parent", path => {
  const navigation = [{ key: "recruitment", label: "招聘", children: [{ key: "/recruitment-requests", label: "招聘提报" }] }];
  expect(buildBreadcrumbs(path, "MMOS", navigation)).toEqual([
    { label: "MMOS", href: "/" }, { label: "招聘提报", href: "/recruitment-requests" }, { label: "招聘提报详情" },
  ]);
  expect(buildBreadcrumbs(path, "MMOS", [])).toEqual([
    { label: "MMOS", href: "/" }, { label: "页面不存在或无权访问" },
  ]);
});

it("labels personnel changes from its menu group instead of a missing route", () => {
  const navigation = [{ key: "hr-personnel-changes", label: "人事变动", children: [{ key: "/hr/onboarding", label: "入职清单" }] }];
  expect(buildBreadcrumbs("/personnel-changes", "MMOS", navigation)).toEqual([
    { label: "MMOS", href: "/" }, { label: "人事变动" },
  ]);
  expect(buildBreadcrumbs("/personnel-changes/9", "MMOS", navigation)).toEqual([
    { label: "MMOS", href: "/" }, { label: "人事变动" }, { label: "人事异动详情" },
  ]);
  expect(buildBreadcrumbs("/personnel-changes", "MMOS", []).map(item => item.label)).toEqual([
    "MMOS", "页面不存在或无权访问",
  ]);
});

it("shows the creation title without exposing an unauthorized requirement list", () => {
  expect(buildBreadcrumbs("/requirements/new", "MMOS", [])).toEqual([{ label: "MMOS", href: "/" }, { label: "创建需求" }]);
});

it("builds breadcrumbs for onboarding detail and external person detail pages", () => {
  const navigation = [{
    key: "hr",
    label: "人事管理",
    children: [
      { key: "/hr/onboarding", label: "入职清单" },
      { key: "/external-people", label: "外部人员库" },
    ],
  }];
  expect(buildBreadcrumbs("/hr/onboarding/35", "MMOS", navigation)).toEqual([
    { label: "MMOS", href: "/" },
    { label: "入职清单", href: "/hr/onboarding" },
    { label: "入职办理" },
  ]);
  expect(buildBreadcrumbs("/external-people/10746", "MMOS", navigation)).toEqual([
    { label: "MMOS", href: "/" },
    { label: "外部人员库", href: "/external-people" },
    { label: "外部人员详情" },
  ]);
});

it("builds breadcrumbs for project personnel and external-metrics sections", () => {
  expect(buildBreadcrumbs("/projects/12/personnel", "MMOS", items)).toEqual([
    { label: "MMOS", href: "/" },
    { label: "项目主库", href: "/projects" },
    { label: "项目详情", href: "/projects/12" },
    { label: "项目人员" },
  ]);
  expect(buildBreadcrumbs("/projects/12/external-metrics", "MMOS", items)).toEqual([
    { label: "MMOS", href: "/" },
    { label: "项目主库", href: "/projects" },
    { label: "项目详情", href: "/projects/12" },
    { label: "产量" },
  ]);
  expect(
    buildBreadcrumbs("/projects/12/external-metrics", "MMOS", [
      { key: "/external-people", label: "外部人员库" },
    ]),
  ).toEqual([
    { label: "MMOS", href: "/" },
    { label: "外部人员库", href: "/external-people" },
    { label: "产量" },
  ]);
});

it.each([
  ["/cli/devices", "我的 CLI 委托"],
  ["/cli/files", "我的 CLI 文件清理"],
  ["/cli/authorize", "CLI 设备授权"],
  ["/cli/plans/plan-123", "CLI 计划确认"],
])("places %s under 我的账号 instead of unknown page", (path, label) => {
  expect(buildBreadcrumbs(path, "MMOS", [{ key: "/account", label: "我的账号" }])).toEqual([
    { label: "MMOS", href: "/" },
    { label: "我的账号", href: "/account" },
    { label },
  ]);
});
