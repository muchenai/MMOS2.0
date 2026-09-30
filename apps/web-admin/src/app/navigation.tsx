import type { NavigationItem } from "@mmos/ui";
import type { Capabilities } from "../features/projects/api";
import { activeNavigationKey } from "./router";

export interface NavigationContext {
  capabilities: Capabilities;
  canReadAudit: boolean;
}

export function buildNavigation({
  capabilities,
  canReadAudit,
}: NavigationContext): NavigationItem[] {
  const projectItems: NavigationItem[] = [];
  const financeItems: NavigationItem[] = [];
  const hrItems: NavigationItem[] = [];
  const organizationItems: NavigationItem[] = [];
  const systemItems: NavigationItem[] = [
    { key: "/account", label: "我的账号" },
  ];

  if (capabilities.can_view_projects || capabilities.manage_all_projects) {
    projectItems.push({ key: "/requirements", label: "需求列表" });
  }
  if (capabilities.can_view_projects) {
    projectItems.push({ key: "/projects", label: "项目主库" });
    projectItems.push({
      key: "project-management",
      label: "项目管理",
      children: [
        { key: "/applications", label: "立项申请" },
        { key: "/trials", label: "试标管理" },
        { key: "/quotations", label: "报价管理" },
        { key: "/acceptances", label: "验收管理" },
      ],
    });
    if (capabilities.can_view_settlement) {
      financeItems.push({ key: "/invoices", label: "开票台账" }, { key: "/receipts", label: "收款台账" });
    }
  }

  if (capabilities.manage_customers) {
    projectItems.push({ key: "/customers", label: "客户管理" });
  }
  if (capabilities.manage_people) {
    hrItems.push({ key: "/people", label: "人员主库" });
  }
  if (capabilities.manage_organization) organizationItems.push({ key: "/organization", label: "组织与职位维护" });
  if (capabilities.manage_directory_sync) hrItems.push({ key: "/directory-sync", label: "飞书通讯录导入" });
  if (capabilities.manage_person_links) {
    hrItems.push({ key: "/person-links", label: "身份关联" });
  }

  if (canReadAudit) {
    systemItems.push({ key: "/audit", label: "安全审计" });
  }
  if (capabilities.view_permission_management) {
    systemItems.push({ key: "/permissions", label: "权限管理" });
  }
  systemItems.push({ key: "/system", label: "系统说明" });

  return [
    { key: "/", label: "工作台" },
    ...(projectItems.length
      ? [{ key: "project-center", label: "项目中心", children: projectItems }]
      : []),
    ...(financeItems.length
      ? [{ key: "finance-management", label: "财务", children: financeItems }]
      : []),
    ...(hrItems.length
      ? [{ key: "hr-management", label: "人事管理", children: hrItems }]
      : []),
    ...(organizationItems.length
      ? [{ key: "organization-management", label: "组织管理", children: organizationItems }]
      : []),
    { key: "system-management", label: "账号与系统", children: systemItems },
  ];
}

export function findNavigationLabel(
  items: NavigationItem[],
  path: string,
): string {
  if (path === "/settings") return "我的设置";
  const activeKey = activeNavigationKey(path);
  for (const item of items) {
    if (item.key === activeKey) return item.label;
    if (item.children) {
      const childLabel = findNavigationLabel(item.children, activeKey);
      if (childLabel) return childLabel;
    }
  }
  return activeKey === "/" ? "工作台" : "";
}
