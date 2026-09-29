import type { NavigationItem } from "@enterprise-erp/ui";
import { normalizePath } from "./router";

export type BreadcrumbEntry = { label: string; href?: string };
export type BreadcrumbAccess = {
  canCreateRequirement: boolean;
  canCreateProject: boolean;
};

const BRAND: BreadcrumbEntry = { label: "Enterprise ERP", href: "/" };
const PAGE_LABELS: Record<string, string> = {
  "/requirements": "需求列表",
  "/projects": "项目主库",
  "/applications": "立项申请",
  "/trials": "试标管理",
  "/todos": "待办中心",
  "/quotations": "报价管理",
  "/acceptances": "验收管理",
  "/invoices": "开票管理",
  "/customers": "客户管理",
  "/people": "人员主库",
  "/person-links": "身份关联",
  "/organization": "组织与职位维护",
  "/directory-sync": "飞书通讯录导入",
  "/account": "我的账号",
  "/system": "系统说明",
  "/audit": "安全审计",
  "/permissions": "权限管理",
};
const DETAIL_ROUTES = [
  { pattern: /^\/requirements\/\d+$/, parent: "/requirements", label: "需求详情" },
  { pattern: /^\/projects\/\d+$/, parent: "/projects", label: "项目详情" },
  { pattern: /^\/applications\/\d+$/, parent: "/applications", label: "申请详情" },
  { pattern: /^\/trials\/\d+$/, parent: "/trials", label: "试标详情" },
  { pattern: /^\/todos\/\d+$/, parent: "/todos", label: "待办详情" },
] as const;

function hasMenuRoute(items: NavigationItem[], route: string): boolean {
  return items.some((item) => item.key === route ||
    (item.children ? hasMenuRoute(item.children, route) : false));
}

function canVisit(items: NavigationItem[], route: string): boolean {
  return route === "/todos" || hasMenuRoute(items, route);
}

export function buildBreadcrumbs(
  path: string,
  items: NavigationItem[],
  access: BreadcrumbAccess,
): BreadcrumbEntry[] {
  const route = normalizePath(path);
  if (route === "/") return [BRAND, { label: "工作台" }];

  if (route === "/requirements/new") {
    if (!access.canCreateRequirement || !canVisit(items, "/requirements")) return [BRAND];
    return [BRAND, { label: PAGE_LABELS["/requirements"], href: "/requirements" }, { label: "创建需求" }];
  }

  if (route === "/projects/new") {
    if (!access.canCreateProject) return [BRAND];
    if (!canVisit(items, "/projects")) return [BRAND, { label: "创建项目" }];
    return [BRAND, { label: PAGE_LABELS["/projects"], href: "/projects" }, { label: "创建项目" }];
  }

  const detail = DETAIL_ROUTES.find(({ pattern }) => pattern.test(route));
  if (detail) {
    if (!canVisit(items, detail.parent)) return [BRAND];
    return [BRAND, { label: PAGE_LABELS[detail.parent], href: detail.parent }, { label: detail.label }];
  }

  const label = route === "/" ? "工作台" : PAGE_LABELS[route];
  return label && canVisit(items, route) ? [BRAND, { label }] : [BRAND];
}
