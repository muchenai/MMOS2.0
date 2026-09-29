import { describe, expect, it } from "vitest";
import { buildBreadcrumbs } from "./breadcrumbs";

const items = [
  { key: "/", label: "工作台" },
  {
    key: "project-center",
    label: "项目中心",
    children: [
      { key: "/requirements", label: "需求列表" },
      { key: "/projects", label: "项目主库" },
      {
        key: "project-management",
        label: "项目管理",
        children: [
          { key: "/applications", label: "立项申请" },
          { key: "/trials", label: "试标管理" },
          { key: "/quotations", label: "报价管理" },
          { key: "/acceptances", label: "验收管理" },
          { key: "/invoices", label: "开票管理" },
        ],
      },
      { key: "/customers", label: "客户管理" },
    ],
  },
  {
    key: "hr-management",
    label: "人事管理",
    children: [
      { key: "/people", label: "人员主库" },
      { key: "/directory-sync", label: "飞书通讯录导入" },
      { key: "/person-links", label: "身份关联" },
    ],
  },
  { key: "organization-management", label: "组织管理", children: [
    { key: "/organization", label: "组织与职位维护" },
  ] },
  { key: "system-management", label: "账号与系统", children: [
    { key: "/account", label: "我的账号" },
    { key: "/audit", label: "安全审计" },
    { key: "/permissions", label: "权限管理" },
    { key: "/system", label: "系统说明" },
  ] },
];
const fullAccess = { canCreateRequirement: true, canCreateProject: true };

describe("buildBreadcrumbs", () => {
  it("builds the requirement create hierarchy", () => {
    expect(buildBreadcrumbs("/requirements/new", items, fullAccess)).toEqual([
      { label: "Enterprise ERP", href: "/" },
      { label: "需求列表", href: "/requirements" },
      { label: "创建需求" },
    ]);
  });

  it("uses the list route for numeric detail pages", () => {
    expect(buildBreadcrumbs("/requirements/18", items, fullAccess)).toEqual([
      { label: "Enterprise ERP", href: "/" },
      { label: "需求列表", href: "/requirements" },
      { label: "需求详情" },
    ]);
  });

  it("hides inaccessible requirement creation", () => {
    expect(buildBreadcrumbs("/requirements/new", items, { ...fullAccess, canCreateRequirement: false })).toEqual([
      { label: "Enterprise ERP", href: "/" },
    ]);
  });

  it("supports a project create route even when its parent is absent", () => {
    expect(buildBreadcrumbs("/projects/new", [{ key: "/", label: "工作台" }], fullAccess)).toEqual([
      { label: "Enterprise ERP", href: "/" },
      { label: "创建项目" },
    ]);
  });

  it("hides inaccessible project creation", () => {
    expect(buildBreadcrumbs("/projects/new", items, { ...fullAccess, canCreateProject: false })).toEqual([
      { label: "Enterprise ERP", href: "/" },
    ]);
  });

  it("returns only the brand for unknown paths", () => {
    expect(buildBreadcrumbs("/unregistered", items, fullAccess)).toEqual([
      { label: "Enterprise ERP", href: "/" },
    ]);
  });

  it.each([
    ["/", "工作台"],
    ["/requirements", "需求列表"],
    ["/projects", "项目主库"],
    ["/applications", "立项申请"],
    ["/trials", "试标管理"],
    ["/todos", "待办中心"],
    ["/quotations", "报价管理"],
    ["/acceptances", "验收管理"],
    ["/invoices", "开票管理"],
    ["/customers", "客户管理"],
    ["/people", "人员主库"],
    ["/person-links", "身份关联"],
    ["/organization", "组织与职位维护"],
    ["/directory-sync", "飞书通讯录导入"],
    ["/account", "我的账号"],
    ["/system", "系统说明"],
    ["/audit", "安全审计"],
    ["/permissions", "权限管理"],
  ])("maps registered single-level route %s", (path, label) => {
    const result = buildBreadcrumbs(path, items, fullAccess);
    expect(result.at(-1)).toEqual({ label });
    expect(result[0]).toEqual({ label: "Enterprise ERP", href: "/" });
  });

  it.each([
    ["/projects/18", "/projects", "项目主库", "项目详情"],
    ["/applications/18", "/applications", "立项申请", "申请详情"],
    ["/trials/18", "/trials", "试标管理", "试标详情"],
    ["/todos/18", "/todos", "待办中心", "待办详情"],
  ])("maps numeric detail route %s to its list", (path, parent, label, detail) => {
    expect(buildBreadcrumbs(path, items, fullAccess)).toEqual([
      { label: "Enterprise ERP", href: "/" },
      { label, href: parent },
      { label: detail },
    ]);
  });

  it("normalizes trailing slashes", () => {
    expect(buildBreadcrumbs("/requirements/", items, fullAccess)).toEqual([
      { label: "Enterprise ERP", href: "/" },
      { label: "需求列表" },
    ]);
  });

  it("does not expose a parent absent from navigable items", () => {
    expect(buildBreadcrumbs("/requirements/18", [{ key: "/", label: "工作台" }], fullAccess)).toEqual([
      { label: "Enterprise ERP", href: "/" },
    ]);
  });
});
