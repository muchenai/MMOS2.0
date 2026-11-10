import { financeReadCodes } from "./financeMatrixSelection";
import { Checkbox, Collapse, Input, Select, Space, Table, Typography } from "antd";
import { useState } from "react";
import type { Scope } from "./api";
import { scopeLabels } from "./api";
import { permissionIsReadOnly } from "./permissionAvailability";
import type { CatalogPermission } from "./permissionCatalog";
import { PermissionDescription } from "./PermissionGroups";

const resourceLabels: Record<string, string> = { customer: "客户资料", cash: "日记账", cash_overview: "财务概览", invoice: "发票与开票事项", receipt: "回款", receivable: "应收", contract: "合同", finance_approval: "财务审批", position_cost: "岗位成本" };
const actionLabels: Record<string, string> = { view: "完整查看", mask: "脱敏查看", edit: "修改", export: "原件访问" };
type Props = { permissions: CatalogPermission[]; selectedCodes: string[]; scopes?: Scope[]; deny?: boolean; searchTerm?: string; onChange: (codes: string[], scopes?: Scope[]) => void };
export function FinanceFieldMatrix({ permissions, selectedCodes, scopes, deny = false, searchTerm, onChange }: Props) {
  const [search, setSearch] = useState("");
  const financial = permissions.filter(p => p.finance_resource && p.finance_field && p.finance_action);
  const term = search.trim().toLowerCase();
  const filtered = searchTerm === undefined ? financial.filter(p => `${p.name} ${p.code} ${resourceLabels[p.finance_resource!]}`.toLowerCase().includes(term)) : financial;
  const update = (removed: string[], added: string[]) => {
    const codes = [...selectedCodes.filter(code => !removed.includes(code)), ...added.filter(code => !selectedCodes.includes(code) || removed.includes(code))];
    const nextScopes = scopes && [...scopes.filter(s => !removed.includes(s.permission_code)), ...added.map(code => scopes.find(s => s.permission_code === code) ?? { permission_code: code, scope: permissions.find(p => p.code === code)!.supported_scopes[0] as Scope["scope"], department_ids: [], person_ids: [] })];
    onChange([...new Set(codes)], nextScopes);
  };
  if (!financial.length) return null;
  return <section className="finance-field-matrix" aria-label="财务字段矩阵">
    {searchTerm === undefined && <Input.Search aria-label="搜索财务字段" placeholder="搜索字段名称或权限代码" value={search} onChange={e => setSearch(e.target.value)} allowClear />}
    <Typography.Paragraph type="secondary">按字段配置授权。实际访问还需财务模块、原页面权限及字段依赖，数据范围按每个动作分别保存。</Typography.Paragraph>
    <Collapse defaultActiveKey={Object.keys(resourceLabels)} items={Object.entries(resourceLabels).flatMap(([resource, label]) => {
      const rows = [...new Set(filtered.filter(p => p.finance_resource === resource).map(p => p.finance_field!))].map(field => ({ field, permissions: financial.filter(p => p.finance_resource === resource && p.finance_field === field) }));
      return rows.length ? [{ key: resource, label: `${label}（${rows.length}）`, children: <Table rowKey="field" size="small" pagination={false} dataSource={rows} scroll={{ x: 800 }} expandable={{ expandedRowRender: row => <Space orientation="vertical" className="finance-action-scopes">{row.permissions.map(p => {
        const value = scopes?.find(s => s.permission_code === p.code);
        return <div key={p.code}><Typography.Text strong>{actionLabels[p.finance_action!]}</Typography.Text>{scopes && <Select aria-label={`${row.field} ${actionLabels[p.finance_action!]}范围`} disabled={!value || permissionIsReadOnly(p)} value={value?.scope} options={p.supported_scopes.map(scope => ({ value: scope, label: scopeLabels[scope] ?? scope }))} onChange={scope => onChange(selectedCodes, scopes.map(s => s.permission_code === p.code ? { ...s, scope, department_ids: [], person_ids: [] } : s))} />}<PermissionDescription permission={p} /></div>;
      })}</Space> }} columns={[
        { title: "字段", width: "clamp(140px, 20vw, 210px)", render: (_, row) => <><strong>{row.permissions[0].name.split(" · ").slice(1, -1).join(" · ") || row.field}</strong><div className="finance-field-key">{row.field}</div></> },
        { title: deny ? "禁止读取" : "读取", width: 200, render: (_, row) => {
          const reads = row.permissions.filter(p => ["view", "mask"].includes(p.finance_action!));
          const chosen = reads.filter(p => selectedCodes.includes(p.code));
          const value = chosen.length > 1 ? deny ? "deny-all" : "mixed" : chosen[0]?.finance_action === "view" ? "full" : chosen.length ? "masked" : "none";
          return <Select aria-label={`${row.field}读取`} value={value} disabled={reads.every(permissionIsReadOnly)} options={[{ value: "none", label: "未配置" }, { value: "full", label: deny ? "仅禁止完整查看" : "完整查看", disabled: !reads.some(p => p.finance_action === "view") }, ...(reads.some(p => p.finance_action === "mask") ? [{ value: "masked", label: deny ? "仅禁止脱敏查看" : "脱敏查看" }] : []), ...(deny ? [{ value: "deny-all", label: "禁止查看" }] : [{ value: "mixed", label: "按动作配置", disabled: true }])]} onChange={choice => update(reads.map(p => p.code), financeReadCodes(reads, choice))} />;
        } },
        ...["edit", "export"].map(action => ({ title: actionLabels[action], width: 95, render: (_: unknown, row: typeof rows[number]) => {
          const p = row.permissions.find(p => p.finance_action === action);
          return p ? <Checkbox aria-label={`${row.field} ${actionLabels[action]}`} disabled={permissionIsReadOnly(p)} checked={selectedCodes.includes(p.code)} onChange={e => update([p.code], e.target.checked ? [p.code] : [])} /> : "—";
        } })),
        { title: "数据范围与依赖", render: (_, row) => {
          const values = scopes?.filter(s => row.permissions.some(p => p.code === s.permission_code)) ?? [];
          return <span>{new Set(values.map(s => s.scope)).size > 1 ? "各动作范围不同" : scopes ? scopeLabels[values[0]?.scope] ?? "未配置" : "分配角色时配置范围"}<div className="finance-field-key">展开查看逐动作范围和前置条件</div></span>;
        } },
      ]} /> }] : [];
    })} />
  </section>;
}
