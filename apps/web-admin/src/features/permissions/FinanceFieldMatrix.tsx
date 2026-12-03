import { financeReadCodes } from "./financeMatrixSelection";
import { Checkbox, Collapse, Input, Select, Space, Table, Typography } from "antd";
import { useState } from "react";
import type { Scope } from "./api";
import { scopeLabels } from "./api";
import { permissionIsReadOnly } from "./permissionAvailability";
import type { CatalogPermission } from "./permissionCatalog";
import { PermissionDescription } from "./PermissionGroups";

// Fixed matrix columns; resource and field labels come from the backend catalogue.
const actionLabels: Record<string, string> = { view: "完整查看", mask: "脱敏查看", edit: "修改", export: "原件访问" };
type Props = { permissions: CatalogPermission[]; selectedCodes: string[]; scopes?: Scope[]; deny?: boolean; searchTerm?: string; bulkSelect?: boolean; onChange: (codes: string[], scopes?: Scope[]) => void };
const fieldLabel = (permission: CatalogPermission) => permission.finance_field_name || permission.name.split(" · ").slice(1, -1).join(" · ") || permission.finance_field!;
export function FinanceFieldMatrix({ permissions, selectedCodes, scopes, deny = false, searchTerm, bulkSelect = false, onChange }: Props) {
  const [search, setSearch] = useState("");
  const financial = permissions.filter(p => p.finance_resource && p.finance_field && p.finance_action);
  // Every resource present in the data gets a panel, in catalogue order (no hardcoded subset).
  const resources = [...new Map(financial.map(p => [p.finance_resource!, p.finance_resource_label || p.finance_resource!])).entries()];
  const term = search.trim().toLowerCase();
  const filtered = searchTerm === undefined ? financial.filter(p => `${p.name} ${p.code} ${p.finance_resource_label ?? ""} ${p.finance_field_name ?? ""}`.toLowerCase().includes(term)) : financial;
  const update = (removed: string[], added: string[]) => {
    const uniqueAdded = [...new Set(added)];
    const codes = [...selectedCodes.filter(code => !removed.includes(code)), ...uniqueAdded.filter(code => !selectedCodes.includes(code) || removed.includes(code))];
    const keptScopes = scopes?.filter(s => !removed.includes(s.permission_code));
    const keptCodes = new Set(keptScopes?.map(s => s.permission_code));
    const nextScopes = scopes && [
      ...keptScopes!,
      ...uniqueAdded
        .filter(code => !keptCodes.has(code))
        .map(code => scopes.find(s => s.permission_code === code) ?? { permission_code: code, scope: permissions.find(p => p.code === code)!.supported_scopes[0] as Scope["scope"], department_ids: [], person_ids: [] }),
    ];
    onChange([...new Set(codes)], nextScopes);
  };
  if (!financial.length) return null;
  return <section className="finance-field-matrix" aria-label="财务字段矩阵">
    {searchTerm === undefined && <Input.Search aria-label="搜索财务字段" placeholder="搜索字段名称或权限代码" value={search} onChange={e => setSearch(e.target.value)} allowClear />}
    <Typography.Paragraph type="secondary">字段访问还需模块、页面及依赖权限；各动作独立设置范围。</Typography.Paragraph>
    <Collapse key={resources.map(([resource]) => resource).join()} defaultActiveKey={resources.map(([resource]) => resource)} items={resources.flatMap(([resource, label]) => {
      const rows = [...new Set(filtered.filter(p => p.finance_resource === resource).map(p => p.finance_field!))].map(field => ({ field, permissions: financial.filter(p => p.finance_resource === resource && p.finance_field === field) }));
      const resourceSelectable = rows.flatMap(row => row.permissions).filter(p => !permissionIsReadOnly(p));
      const resourceSelected = resourceSelectable.filter(p => selectedCodes.includes(p.code)).length;
      return rows.length ? [{
        key: resource,
        label: `${label}（${rows.length}）`,
        extra: bulkSelect ? <span onClick={e => e.stopPropagation()} onKeyDown={e => e.stopPropagation()}>
          <Checkbox
            aria-label={`选择${label}全部字段权限`}
            disabled={!resourceSelectable.length}
            checked={resourceSelectable.length > 0 && resourceSelected === resourceSelectable.length}
            indeterminate={resourceSelected > 0 && resourceSelected < resourceSelectable.length}
            onChange={e => update(e.target.checked ? [] : resourceSelectable.map(p => p.code), e.target.checked ? resourceSelectable.map(p => p.code) : [])}
          >全选本组</Checkbox>
        </span> : undefined,
        children: <Table rowKey="field" size="small" pagination={false} dataSource={rows} scroll={{ x: 800 }} expandable={{ expandedRowRender: row => <Space orientation="vertical" className="finance-action-scopes">{row.permissions.map(p => {
        const value = scopes?.find(s => s.permission_code === p.code);
        return <div key={p.code}><Typography.Text strong>{p.finance_action_label || actionLabels[p.finance_action!]}</Typography.Text>{scopes && <Select aria-label={`${row.field} ${actionLabels[p.finance_action!]}范围`} disabled={!value || permissionIsReadOnly(p)} value={value?.scope} options={p.supported_scopes.map(scope => ({ value: scope, label: scopeLabels[scope] ?? scope }))} onChange={scope => onChange(selectedCodes, scopes.map(s => s.permission_code === p.code ? { ...s, scope, department_ids: [], person_ids: [] } : s))} />}<PermissionDescription permission={p} /></div>;
      })}</Space> }} columns={[
        { title: "字段", width: "clamp(140px, 20vw, 210px)", render: (_, row) => <><strong>{fieldLabel(row.permissions[0])}</strong><div className="finance-field-key">{row.field}</div></> },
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
