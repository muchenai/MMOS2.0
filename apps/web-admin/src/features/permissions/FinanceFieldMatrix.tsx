import { financeReadCodes } from "./financeMatrixSelection";
import { Button, Checkbox, Collapse, Input, Select, Space, Table, Typography } from "antd";
import { memo, useMemo, useState } from "react";
import type { Scope } from "./api";
import { scopeLabels } from "./api";
import { permissionIsReadOnly } from "./permissionAvailability";
import { defaultScopeInput, type CatalogPermission } from "./permissionCatalog";
import { PermissionDescription } from "./PermissionGroups";

// Fixed matrix columns; resource and field labels come from the backend catalogue.
const actionLabels: Record<string, string> = { view: "完整查看", mask: "脱敏查看", edit: "修改", export: "原件访问" };
const AUTO_EXPAND_FINANCE_LIMIT = 24;
const AUTO_EXPAND_RESOURCE_LIMIT = 2;
type Props = { permissions: CatalogPermission[]; selectedCodes: string[]; scopes?: Scope[]; deny?: boolean; searchTerm?: string; bulkSelect?: boolean; onChange: (codes: string[], scopes?: Scope[]) => void };
const fieldLabel = (permission: CatalogPermission) => permission.finance_field_name || permission.name.split(" · ").slice(1, -1).join(" · ") || permission.finance_field!;

export const FinanceFieldMatrix = memo(function FinanceFieldMatrix({ permissions, selectedCodes, scopes, deny = false, searchTerm, bulkSelect = false, onChange }: Props) {
  const [search, setSearch] = useState("");
  const [manualActiveKeys, setManualActiveKeys] = useState<string[] | null>(null);
  const financial = useMemo(
    () => permissions.filter(p => p.finance_resource && p.finance_field && p.finance_action),
    [permissions],
  );
  const permissionByCode = useMemo(
    () => new Map(financial.map(p => [p.code, p])),
    [financial],
  );
  const selectedSet = useMemo(() => new Set(selectedCodes), [selectedCodes]);
  const scopeByCode = useMemo(
    () => (scopes ? new Map(scopes.map(s => [s.permission_code, s])) : undefined),
    [scopes],
  );
  // Every resource present in the data gets a panel, in catalogue order (no hardcoded subset).
  const resources = useMemo(
    () => [...new Map(financial.map(p => [p.finance_resource!, p.finance_resource_label || p.finance_resource!])).entries()],
    [financial],
  );
  const term = search.trim().toLowerCase();
  const hasActiveSearch = searchTerm !== undefined ? searchTerm.trim().length > 0 : term.length > 0;
  const resourceGroups = useMemo(() => {
    const allByResourceField = new Map<string, Map<string, CatalogPermission[]>>();
    for (const p of financial) {
      let byField = allByResourceField.get(p.finance_resource!);
      if (!byField) {
        byField = new Map();
        allByResourceField.set(p.finance_resource!, byField);
      }
      const list = byField.get(p.finance_field!);
      if (list) list.push(p);
      else byField.set(p.finance_field!, [p]);
    }
    const filtered = searchTerm === undefined && term
      ? financial.filter(p => `${p.name} ${p.code} ${p.finance_resource_label ?? ""} ${p.finance_field_name ?? ""}`.toLowerCase().includes(term))
      : financial;
    const matchedFieldsByResource = new Map<string, Set<string>>();
    for (const p of filtered) {
      let fields = matchedFieldsByResource.get(p.finance_resource!);
      if (!fields) {
        fields = new Set();
        matchedFieldsByResource.set(p.finance_resource!, fields);
      }
      fields.add(p.finance_field!);
    }
    return resources.flatMap(([resource, label]) => {
      const matchedFields = matchedFieldsByResource.get(resource);
      if (!matchedFields?.size) return [];
      const byField = allByResourceField.get(resource)!;
      const rows = [...matchedFields].map(field => ({ field, permissions: byField.get(field) ?? [] }));
      const selectable = rows.flatMap(row => row.permissions).filter(p => !permissionIsReadOnly(p));
      return [{ resource, label, rows, selectable }];
    });
  }, [financial, resources, searchTerm, term]);

  const update = (removed: string[], added: string[]) => {
    const removedSet = new Set(removed);
    const uniqueAdded = [...new Set(added)];
    const codes = [
      ...selectedCodes.filter(code => !removedSet.has(code)),
      ...uniqueAdded.filter(code => !selectedSet.has(code) || removedSet.has(code)),
    ];
    const keptScopes = scopes?.filter(s => !removedSet.has(s.permission_code));
    const keptCodes = new Set(keptScopes?.map(s => s.permission_code));
    const nextScopes = scopes && [
      ...keptScopes!,
      ...uniqueAdded
        .filter(code => !keptCodes.has(code))
        .map(code => scopeByCode?.get(code) ?? defaultScopeInput(permissionByCode.get(code)!)),
    ];
    onChange([...new Set(codes)], nextScopes);
  };
  if (!financial.length) return null;

  const hasCustomerFields = resources.some(([resource]) => resource === "customer");
  const fieldGroup = hasCustomerFields ? "字段" : "财务字段";
  const allResourceKeys = resourceGroups.map(group => group.resource);
  const autoExpandAll = hasActiveSearch || (financial.length <= AUTO_EXPAND_FINANCE_LIMIT && resourceGroups.length <= AUTO_EXPAND_RESOURCE_LIMIT);
  const activeKeys = hasActiveSearch
    ? allResourceKeys
    : manualActiveKeys ?? (autoExpandAll ? allResourceKeys : []);
  const allExpanded = allResourceKeys.length > 0 && activeKeys.length >= allResourceKeys.length;

  return <section className="finance-field-matrix" aria-label={`${fieldGroup}矩阵`}>
    {searchTerm === undefined && <Input.Search aria-label={`搜索${fieldGroup}`} placeholder="搜索字段名称或权限代码" value={search} onChange={e => setSearch(e.target.value)} allowClear />}
    <Space wrap style={{ width: "100%", justifyContent: "space-between", marginBlock: 4 }}>
      <Typography.Paragraph type="secondary" style={{ margin: 0 }}>
        {hasCustomerFields ? "客户字段需对应的客户操作权限，无需财务入口。其他字段仍需财务入口和业务权限。" : "字段访问还需模块、页面及依赖权限；各动作独立设置范围。"}
      </Typography.Paragraph>
      {resourceGroups.length > 1 && !hasActiveSearch && <Button size="small" type="link" onClick={() => setManualActiveKeys(allExpanded ? [] : allResourceKeys)}>
        {allExpanded ? `收起全部${fieldGroup}` : `展开全部${fieldGroup}（${resourceGroups.length} 组）`}
      </Button>}
    </Space>
    <Collapse
      activeKey={activeKeys}
      onChange={(keys) => setManualActiveKeys(Array.isArray(keys) ? keys.map(String) : keys ? [String(keys)] : [])}
      items={resourceGroups.map(({ resource, label, rows, selectable }) => {
        const resourceSelected = selectable.filter(p => selectedSet.has(p.code)).length;
        return {
          key: resource,
          label: `${label}（${rows.length}）`,
          extra: bulkSelect ? <span onClick={e => e.stopPropagation()} onKeyDown={e => e.stopPropagation()}>
            <Checkbox
              aria-label={`选择${label}全部字段权限`}
              disabled={!selectable.length}
              checked={selectable.length > 0 && resourceSelected === selectable.length}
              indeterminate={resourceSelected > 0 && resourceSelected < selectable.length}
              onChange={e => update(e.target.checked ? [] : selectable.map(p => p.code), e.target.checked ? selectable.map(p => p.code) : [])}
            >全选本组</Checkbox>
          </span> : undefined,
          children: <Table rowKey="field" size="small" pagination={{ pageSize: 20, hideOnSinglePage: true, showSizeChanger: false }} dataSource={rows} scroll={{ x: 800 }} expandable={{ expandedRowRender: row => <Space orientation="vertical" className="finance-action-scopes">{row.permissions.map(p => {
          const value = scopeByCode?.get(p.code);
          return <div key={p.code}><Typography.Text strong>{p.finance_action_label || actionLabels[p.finance_action!]}</Typography.Text>{scopes && <Select aria-label={`${row.field} ${actionLabels[p.finance_action!]}范围`} disabled={!value || permissionIsReadOnly(p)} value={value?.scope} options={p.supported_scopes.map(scope => ({ value: scope, label: scopeLabels[scope] ?? scope }))} onChange={scope => onChange(selectedCodes, scopes.map(s => s.permission_code === p.code ? { ...s, scope, department_ids: [], person_ids: [] } : s))} />}<PermissionDescription permission={p} /></div>;
        })}</Space> }} columns={[
          { title: "字段", width: "clamp(140px, 20vw, 210px)", render: (_, row) => <><strong>{fieldLabel(row.permissions[0])}</strong><div className="finance-field-key">{row.field}</div></> },
          { title: deny ? "禁止读取" : "读取", width: 200, render: (_, row) => {
            const reads = row.permissions.filter(p => ["view", "mask"].includes(p.finance_action!));
            const chosen = reads.filter(p => selectedSet.has(p.code));
            const value = chosen.length > 1 ? deny ? "deny-all" : "mixed" : chosen[0]?.finance_action === "view" ? "full" : chosen.length ? "masked" : "none";
            return <Select aria-label={`${row.field}读取`} value={value} disabled={reads.every(permissionIsReadOnly)} options={[{ value: "none", label: "未配置" }, { value: "full", label: deny ? "仅禁止完整查看" : "完整查看", disabled: !reads.some(p => p.finance_action === "view") }, ...(reads.some(p => p.finance_action === "mask") ? [{ value: "masked", label: deny ? "仅禁止脱敏查看" : "脱敏查看" }] : []), ...(deny ? [{ value: "deny-all", label: "禁止查看" }] : [{ value: "mixed", label: "按动作配置", disabled: true }])]} onChange={choice => update(reads.map(p => p.code), financeReadCodes(reads, choice))} />;
          } },
          ...["edit", "export"].map(action => ({ title: actionLabels[action], width: 95, render: (_: unknown, row: typeof rows[number]) => {
            const p = row.permissions.find(p => p.finance_action === action);
            return p ? <Checkbox aria-label={`${row.field} ${actionLabels[action]}`} disabled={permissionIsReadOnly(p)} checked={selectedSet.has(p.code)} onChange={e => update([p.code], e.target.checked ? [p.code] : [])} /> : "—";
          } })),
          { title: "数据范围与依赖", render: (_, row) => {
            const values = scopeByCode ? row.permissions.map(p => scopeByCode.get(p.code)).filter((s): s is Scope => Boolean(s)) : [];
            return <span>{new Set(values.map(s => s.scope)).size > 1 ? "各动作范围不同" : scopes ? scopeLabels[values[0]?.scope] ?? "未配置" : "分配角色时配置范围"}<div className="finance-field-key">展开查看逐动作范围和前置条件</div></span>;
          } },
        ]} />,
        };
      })}
    />
  </section>;
});
