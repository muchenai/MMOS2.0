import type { State } from "./api";

export type CatalogPermission = State["catalog"][number];
export const permissionCategories = [
  { key: "projects", name: "项目管理" },
  { key: "customers", name: "客户管理" },
  { key: "finance", name: "开票与回款" },
  { key: "hr", name: "人员与任职" },
  { key: "organization", name: "组织与职位" },
  { key: "iam", name: "账号与权限" },
  { key: "audit", name: "安全审计" },
  { key: "other", name: "其他权限" },
] as const;
type Category = typeof permissionCategories[number]["key"];
const descriptions: Record<string, { category: Category; description: string }> = {
  "annotation.view_project": { category: "projects", description: "查看授权范围内的项目；本人范围按项目 PM 判断，不自动取得编辑能力。" },
  "annotation.change_project": { category: "projects", description: "维护项目进展、管理文档和备注；基础资料维护还受全量管理资格限制，不包含改派 PM 或作废项目。" },
  "annotation.manage_all_projects": { category: "projects", description: "现有粗粒度管理权限，涉及全量项目、需求维护及立项管理等能力；授予前请核对实际职责和影响预览。" },
  "annotation.direct_create_project": { category: "projects", description: "直接立项；还须满足指定部门有效主任职、申请归属与状态等业务条件。" },
  "annotation.manage_customers": { category: "customers", description: "查询和维护客户资料，供需求与项目选择客户使用。" },
  "annotation.view_settlement": { category: "finance", description: "查看授权项目的开票及回款进度；不包含登记或更正。" },
  "annotation.manage_settlement": { category: "finance", description: "登记和更正发票；仍须满足项目可见性、业务状态和金额校验。" },
  "annotation.record_receipt": { category: "finance", description: "登记回款并分配至发票；仍须满足业务范围、金额及重复登记校验。" },
  "hr.manage_people": { category: "hr", description: "人员基础资料维护配置，不包含工资、薪资明细或完整简历权限。" },
  "hr.manage_assignment": { category: "hr", description: "主任职维护配置，涉及部门、职位、主管及任职历史；不等于人员离职处理。" },
  "organization.manage_structure": { category: "organization", description: "部门与职位结构维护配置；组织层级和启停仍受业务约束。" },
  "iam.manage_person_links": { category: "iam", description: "内部人员与登录账号的关联配置；授权本身不会创建登录身份。" },
  "iam.view_permission_management": { category: "iam", description: "查看权限配置与授权来源，不授予发布权限；当前配置发布仍限有效超级管理员。" },
  "audit.view_auditevent": { category: "audit", description: "安全日志查看配置；具体可见范围以业务实际接入及授权校验为准。" },
  "audit.view_all_audit_events": { category: "audit", description: "全量安全日志查看配置，可能包含其他人员的安全操作记录。" },
};

export function permissionInfo(permission: CatalogPermission) {
  const moduleCategory: Record<string, Category> = { annotation: "projects", hr: "hr", organization: "organization", iam: "iam", audit: "audit" };
  return descriptions[permission.code] ?? {
    category: moduleCategory[permission.module] ?? "other",
    description: "已由后端注册；可用范围与接入状态以下方目录信息为准。",
  };
}

export function integrationLabel(status: string) {
  return status === "integrated" ? "已接入" : status === "pending" ? "拟生效配置" : "接入状态待确认";
}
