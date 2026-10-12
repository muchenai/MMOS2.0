import { Alert, Table } from "antd";
import type { Schema } from "./api";

const scopeNames: Record<Schema["AssignmentOperationImpact"]["effective_scope"], string> = {
  none: "无权限", self: "本人", all: "全部", all_except_self: "全部（本人除外）",
  restricted: "限定部门 / 人员范围",
};

const potentialScopeNames: Record<Schema["AssignmentPotentialPermission"]["scope"], string> = {
  self: "本人", all: "全部", department: "本部门", department_tree: "本部门及下级",
  departments: "指定部门", people: "指定人员",
};

export function AssignmentImpact({ impact }: { impact: Schema["CompanyAssignmentPreview"] }) {
  const before = new Map(impact.operations_before.map((row) => [row.permission_code, row.effective_scope]));
  const after = new Map(impact.operations_after.map((row) => [row.permission_code, row.effective_scope]));
  const codes = [...new Set([...before.keys(), ...after.keys()])].sort();
  return <>
    <Alert type="warning" showIcon title="确认任职变更影响" description={`登录条件${impact.login_ready ? "已满足" : "尚未满足"}；任职变更不会自动开通登录账号。修改表单后需要重新预览。`} />
    <Table size="small" pagination={false} rowKey="permission_code" scroll={{ x: 440 }}
      dataSource={codes.map((code) => ({ permission_code: code, before: scopeNames[before.get(code) ?? "none"], after: scopeNames[after.get(code) ?? "none"] }))}
      columns={[{ title: "权限", dataIndex: "permission_code" }, { title: "变更前范围", dataIndex: "before" }, { title: "变更后范围", dataIndex: "after" }]} />
    {!impact.login_ready && impact.potential_permissions.length > 0 && <Table size="small" pagination={false} rowKey="permission_code"
      dataSource={impact.potential_permissions} columns={[{ title: "满足登录条件后可能生效的权限", dataIndex: "permission_code" }, { title: "范围", dataIndex: "scope", render: (scope: Schema["AssignmentPotentialPermission"]["scope"]) => potentialScopeNames[scope] }]} />}
  </>;
}
