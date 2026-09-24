import type { NavigationItem } from "@enterprise-erp/ui";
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
  const projectItems: NavigationItem[] = [{ key: "/", label: "工作台" }];
  const managementItems: NavigationItem[] = [];
  const peopleItems: NavigationItem[] = [];
  const systemItems: NavigationItem[] = [
    { key: "/account", label: "我的账号" },
  ];

  if (capabilities.manage_all_projects) {
    projectItems.push({ key: "/requirements", label: "需求列表" });
  }
  if (capabilities.can_view_projects) {
    projectItems.push({ key: "/available-requirements", label: "可承接需求" });
    managementItems.push(
      {
        key: "/applications",
        label: capabilities.manage_all_projects ? "立项审核" : "我的申请",
      },
      {
        key: "/trials",
        label: capabilities.manage_all_projects ? "试标管理" : "我的试标",
      },
      { key: "/todos", label: "待办" },
    );
    projectItems.push({ key: "/projects", label: "项目主库" });
  }
  if (managementItems.length) {
    projectItems.push({
      key: "project-management",
      label: "项目管理",
      children: managementItems,
    });
  }
  if (capabilities.manage_customers) {
    projectItems.push({ key: "/customers", label: "客户管理" });
  }

  if (capabilities.manage_people) {
    peopleItems.push({ key: "/people", label: "人员维护" });
  }
  if (capabilities.manage_person_links) {
    peopleItems.push({ key: "/person-links", label: "身份关联" });
  }

  if (canReadAudit) {
    systemItems.push({ key: "/audit", label: "安全审计" });
  }
  systemItems.push({ key: "/system", label: "系统说明" });

  return [
    { key: "project", label: "项目", children: projectItems },
    ...(peopleItems.length
      ? [{ key: "people", label: "人事", children: peopleItems }]
      : []),
    { key: "system", label: "系统", children: systemItems },
  ];
}

export function findNavigationLabel(
  items: NavigationItem[],
  path: string,
): string {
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
