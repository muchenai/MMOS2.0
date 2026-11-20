import { expect, it } from "vitest";
import { buildBreadcrumbs } from "./breadcrumbs";

it("places the authorized journal under finance while keeping operating breadcrumbs intact", () => {
  const navigation = [{ key: "finance-management", label: "财务", children: [{ key: "/workbench/cash", label: "日记账" }] }];
  expect(buildBreadcrumbs("/workbench/cash", "MMOS", navigation)).toEqual([{ label: "MMOS", href: "/" }, { label: "财务" }, { label: "日记账" }]);
  expect(buildBreadcrumbs("/workbench/cash/", "MMOS", navigation).map(item => item.label)).toEqual(["MMOS", "财务", "日记账"]);
  expect(buildBreadcrumbs("/workbench/cash", "MMOS", []).map(item => item.label)).toEqual(["MMOS", "页面不存在或无权访问"]);
  expect(buildBreadcrumbs("/workbench/reports/7", "MMOS", []).map(item => item.label)).toEqual(["MMOS", "工作台", "经营周报详情"]);
});
it.each([
  ["/billing-applications/9", "/acceptances", "验收管理", "开票申请详情"],
  ["/finance/billing-applications/9", "/invoices", "开票管理", "开票申请详情"],
  ["/acceptance-groups/7", "/acceptances", "验收管理", "合并验收详情"],
  ["/finance-groups/7", "/invoices", "开票管理", "合并开票事项"],
])("keeps the authorized parent link for %s", (path, parent, label, detail) => {
  expect(buildBreadcrumbs(path, "MMOS", [{ key: parent, label }])).toEqual([
    { label: "MMOS", href: "/" }, { label, href: parent }, { label: detail },
  ]);
  expect(buildBreadcrumbs(path, "MMOS", [])).toEqual([
    { label: "MMOS", href: "/" }, { label: "页面不存在或无权访问" },
  ]);
});

const items = [{ key: "project-center", label: "项目中心", children: [
  { key: "/projects", label: "项目主库" }, { key: "/requirements", label: "需求列表" },
  { key: "/trials", label: "试标管理" }, { key: "/applications", label: "立项申请" },
] }];

it("places historical import under the project master", () => {
  expect(buildBreadcrumbs("/projects/historical-import", "MMOS", items)).toEqual([
    { label: "MMOS", href: "/" }, { label: "项目主库", href: "/projects" }, { label: "历史项目导入" },
  ]);
});

it.each([
  ["/output-attendance", ["MMOS", "产出出勤"], undefined],
  ["/outputs", ["MMOS", "产出出勤"], undefined],
  ["/outputs/projects/12", ["MMOS", "产出出勤", "项目产出"], "/outputs"],
  ["/outputs/projects/12/people/hash", ["MMOS", "产出出勤", "项目产出", "人员历史"], "/outputs"],
  ["/outputs/jobs/3", ["MMOS", "产出出勤", "同步任务"], "/outputs"],
  ["/attendance", ["MMOS", "产出出勤"], undefined],
  ["/attendance/batches", ["MMOS", "产出出勤", "整表批次"], "/attendance"],
  ["/attendance/batches/3", ["MMOS", "产出出勤", "整表批次", "整表批次详情"], "/attendance"],
  ["/attendance/month-changes/3", ["MMOS", "产出出勤", "月度变更详情"], "/attendance"],
  ["/attendance/submissions/3", ["MMOS", "产出出勤", "提报详情"], "/attendance"],
  ["/attendance/projects/12", ["MMOS", "产出出勤", "项目工作台"], "/attendance"],
])("places %s under the combined workspace without a duplicate tab level", (path, labels, parentHref) => {
  const crumbs = buildBreadcrumbs(path as string, "MMOS", [{ key: "/output-attendance", label: "产出出勤" }]);
  expect(crumbs.map(item => item.label)).toEqual(labels);
  expect(crumbs[1].href).toBe(parentHref);
  expect(crumbs.at(-1)?.href).toBeUndefined();
  if ((path as string).includes("/people/")) expect(crumbs[2].href).toBe("/outputs/projects/12");
  if (path === "/attendance/batches/3") expect(crumbs[2].href).toBe("/attendance/batches");
});

it.each(["/applications/subprojects/new", "/applications/subprojects/new/parent/12", "/applications/pmo/subprojects/new"])("labels child creation %s under existing applications", path => {
  expect(buildBreadcrumbs(path, "MMOS", items)).toEqual([{ label: "MMOS", href: "/" }, { label: "立项申请", href: "/applications" }, { label: "子项目立项" }]);
});

it("preserves the requirement parent for direct section links", () => {
  const navigation = [{ key: "/requirements", label: "需求列表" }];
  expect(buildBreadcrumbs("/requirements/applying", "MMOS", navigation)).toEqual([
    { label: "MMOS", href: "/" }, { label: "需求列表", href: "/requirements" }, { label: "承接中" },
  ]);
});

it.each([
  ['probation', 'PROBATION_CONVERSION', '转正申请'],
  ['transfer', 'POSITION_TRANSFER', '岗位变动申请'],
  ['resignation', 'RESIGNATION', '离职申请'],
])('places the historic %s link beneath the current approval directory', (path, category, label) => {
  const navigation = [{ key: '/hr-approvals', label: '人事审批', children: [{ key: `/hr-approvals/types/${category}`, label }] }];
  expect(buildBreadcrumbs(`/hr-approvals/${path}`, 'MMOS', navigation)).toEqual([
    { label: 'MMOS', href: '/' }, { label: '人事审批', href: '/hr-approvals' }, { label },
  ]);
});

it('labels the historic onboarding link as onboarding rather than an approval type', () => {
  expect(buildBreadcrumbs('/hr-approvals/onboarding', 'MMOS', [{ key: '/hr-approvals', label: '人事审批' }])).toEqual([
    { label: 'MMOS', href: '/' }, { label: '人事审批', href: '/hr-approvals' }, { label: '入职办理' },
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

it.each([["acceptances", "分期验收"], ["finance", "开票与回款"], ["history", "变更记录"], ["stages", "概况"]])("links project section %s to its overview", (key, label) => {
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

it('labels employee CLI routes independently of business permissions', () => {
  expect(buildBreadcrumbs('/cli/authorize', 'MMOS', []).at(-1)?.label).toBe('CLI 设备授权');
  expect(buildBreadcrumbs('/cli/devices', 'MMOS', []).at(-1)?.label).toBe('我的 CLI 委托');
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

it("places project recruitment detail under its project", () => {
  expect(buildBreadcrumbs("/projects/12/recruitment/4", "MMOS", [{ key: "/projects", label: "项目主库" }])).toEqual([
    { label: "MMOS", href: "/" }, { label: "项目主库", href: "/projects" }, { label: "项目详情", href: "/projects/12" }, { label: "招聘提报详情" },
  ]);
});

it('links personnel change details to the personnel register', () => {
  const navigation = [{ key: '/people', label: '人员主库' }];
  expect(buildBreadcrumbs('/personnel-changes/9', 'MMOS', navigation)).toEqual([
    { label: 'MMOS', href: '/' }, { label: '人员主库', href: '/people' }, { label: '人事异动详情' },
  ]);
});

it('uses directory-provided approval names for canonical and legacy routes', () => {
  const path = '/hr-approvals/types/POSITION_TRANSFER';
  const navigation = [{ key: '/hr-approvals', label: '人事审批', children: [{ key: path, label: '岗位变动申请' }] }];
  const expected = [{ label: 'MMOS', href: '/' }, { label: '人事审批', href: '/hr-approvals' }, { label: '岗位变动申请' }];
  expect(buildBreadcrumbs(path, 'MMOS', navigation)).toEqual(expected);
  expect(buildBreadcrumbs('/hr-approvals/transfer', 'MMOS', navigation)).toEqual(expected);
  expect(buildBreadcrumbs('/hr-approvals/types', 'MMOS', navigation).at(-1)?.label).toBe('页面不存在或无权访问');
});

it("shows the creation title without exposing an unauthorized requirement list", () => {
  expect(buildBreadcrumbs("/requirements/new", "MMOS", [])).toEqual([{ label: "MMOS", href: "/" }, { label: "创建需求" }]);
});

it('shows settlement detail ancestry only with authorized module navigation', () => {
  const navigation = [{key: '/finance/approvals', label: '财务审批', children: [{key: '/finance/approvals/project-payment', label: '项目付款'}]}];
  expect(buildBreadcrumbs('/finance/part-time-settlements/7', 'MMOS', navigation)).toEqual([
    {label: 'MMOS', href: '/'}, {label: '财务'}, {label: '财务审批', href: '/finance/approvals'}, {label: '项目付款', href: '/finance/approvals/project-payment'}, {label: '审批详情'}
  ]);
  expect(buildBreadcrumbs('/finance/part-time-settlements/7', 'MMOS', [])).toEqual([{label: 'MMOS', href: '/'}, {label: '页面不存在或无权访问'}]);
});
