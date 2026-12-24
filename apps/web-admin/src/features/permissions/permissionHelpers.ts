import type { State } from "./api";

export const AUTHORIZATION_ACTION_LABELS: Record<string, string> = {
  "authorization.changed": "权限变更",
  "authorization.deleted": "删除授权",
  "authorization.permissions_converted": "权限模式转换",
  "authorization.permissions_refined": "权限配置细化",
  "authorization.finance_fields_converted": "财务字段权限转换",
  "authorization.pmo_initialized": "PMO 权限初始化",
  "authorization.pmo_policy_configured": "PMO 审核人策略配置",
  "authorization.quotation_bypass_converted": "免审报价权限转换",
  "authorization.quotation_permission_transition": "报价权限策略切换",
  "authorization.diagnosed": "权限诊断",
};

const ROLE_NAME_MAX_LENGTH = 150;
const ROLE_COPY_SUFFIX = "（副本）";

export function buildCopiedRoleName(name: string): string {
  const maxBaseLength = ROLE_NAME_MAX_LENGTH - ROLE_COPY_SUFFIX.length;
  let base = "";
  for (const ch of name) {
    if (base.length + ch.length > maxBaseLength) break;
    base += ch;
  }
  return `${base}${ROLE_COPY_SUFFIX}`;
}

export type DepartmentTreeNode = {
  value: number;
  title: string;
  children: DepartmentTreeNode[];
  disabled: boolean;
};

export function departmentTree(rows: State["departments"]): DepartmentTreeNode[] {
  const ids = new Set(rows.map((row) => row.id));
  const build = (parent: number | null): DepartmentTreeNode[] =>
    rows
      .filter((row) => (parent === null ? row.parent_id == null || !ids.has(row.parent_id) : row.parent_id === parent))
      .map((row) => ({
        value: row.id,
        title: row.name,
        disabled: row.status !== "ACTIVE" || row.organization_type === "COMPANY",
        children: build(row.id),
      }));
  return build(null);
}
