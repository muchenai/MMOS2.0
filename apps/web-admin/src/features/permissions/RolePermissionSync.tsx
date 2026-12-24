import { memo, useMemo } from "react";
import { Button, Checkbox, Select, Space, Table, Tag, TreeSelect, Typography } from "antd";
import { type Change, type Scope, type State, scopeLabels } from "./api";
import { permissionIsReadOnly } from "./permissionAvailability";
import { defaultPermissionScope, defaultScopeInput } from "./permissionCatalog";
import { PersonSelect } from "./PersonSelect";
import { departmentTree } from "./permissionHelpers";
import { bindingTargetLabel, permissionLocation, syncableBindings, useMenuPages } from "./permissionLocator";

const EMPTY_SCOPES: Scope[] = [];
const EMPTY_IDS: number[] = [];

function summarizeBindingScopes(code: string, bindings: State["bindings"]): { summary: string; uniformScope?: Scope["scope"] } {
  if (!bindings.length) return { summary: "暂无有效授权" };
  const counts = new Map<string, number>();
  let configured = 0;
  for (const binding of bindings) {
    const scope = binding.scopes?.find(item => item.permission_code === code)?.scope;
    if (scope) {
      configured += 1;
      counts.set(scope, (counts.get(scope) ?? 0) + 1);
    }
  }
  const unconfigured = bindings.length - configured;
  const parts = [...counts.entries()].map(([scope, count]) => `${scopeLabels[scope] ?? scope}（${count}）`);
  if (unconfigured > 0) parts.push(`未配置（${unconfigured}）`);
  const uniformScope = counts.size === 1 && unconfigured === 0
    ? ([...counts.keys()][0] as Scope["scope"])
    : undefined;
  return { summary: parts.join("、"), uniformScope };
}

export const RolePermissionSync = memo(function RolePermissionSync({
  draft,
  data,
  added,
  rolePermissions,
  update,
}: {
  draft: Change;
  data: State;
  added: State["catalog"];
  rolePermissions?: State["catalog"];
  update: (patch: Partial<Change>) => void;
}) {
  const { pages } = useMenuPages();
  const scopes = draft.sync_scopes ?? EMPTY_SCOPES;
  const selectedBindingIds = draft.sync_binding_ids ?? EMPTY_IDS;
  const scopeByCode = useMemo(() => new Map(scopes.map(item => [item.permission_code, item])), [scopes]);
  const addedCodeSet = useMemo(() => new Set(added.map(item => item.code)), [added]);
  const allCandidates = useMemo(() => rolePermissions ?? added, [rolePermissions, added]);
  const candidateByCode = useMemo(() => new Map(allCandidates.map(item => [item.code, item])), [allCandidates]);
  const existingAdjustable = useMemo(
    () => allCandidates.filter(item => !addedCodeSet.has(item.code) && !permissionIsReadOnly(item)),
    [allCandidates, addedCodeSet],
  );
  const selectedExistingCodes = useMemo(
    () => scopes.map(item => item.permission_code).filter(code => !addedCodeSet.has(code)),
    [scopes, addedCodeSet],
  );
  const syncRows = useMemo(() => {
    const selectedSet = new Set(scopes.map(item => item.permission_code));
    const ordered: State["catalog"] = [];
    const seen = new Set<string>();
    for (const item of added) {
      ordered.push(item);
      seen.add(item.code);
    }
    for (const item of allCandidates) {
      if (!seen.has(item.code) && selectedSet.has(item.code)) {
        ordered.push(item);
        seen.add(item.code);
      }
    }
    return ordered;
  }, [added, allCandidates, scopes]);
  const departmentTreeData = useMemo(() => departmentTree(data.departments), [data.departments]);
  // Scope lives on each grant, so role permission changes reach existing grants when synced.
  const syncableList = useMemo(() => (draft.id ? syncableBindings(draft.id, data) : []), [draft.id, data]);
  const syncable = syncableList.length;
  const targetBindings = useMemo(() => {
    if (!selectedBindingIds.length) return syncableList;
    const selectedSet = new Set(selectedBindingIds);
    return syncableList.filter(binding => binding.id != null && selectedSet.has(binding.id));
  }, [selectedBindingIds, syncableList]);
  const targetBindingCount = targetBindings.length;
  const currentScopeByCode = useMemo(
    () => new Map(allCandidates.map(item => [item.code, summarizeBindingScopes(item.code, targetBindings)])),
    [allCandidates, targetBindings],
  );
  const setScope = (code: string, patch: Partial<Scope>) => {
    const current = scopeByCode.get(code);
    const permission = candidateByCode.get(code);
    const next: Scope = {
      permission_code: code,
      scope: permission ? defaultPermissionScope(permission) : "all",
      department_ids: [],
      person_ids: [],
      ...current,
      ...patch,
    };
    update({ sync_scopes: current ? scopes.map(item => item.permission_code === code ? next : item) : [...scopes, next] });
  };
  const setExistingCodes = (nextExistingCodes: string[]) => {
    const keepSet = new Set([...addedCodeSet, ...nextExistingCodes]);
    const nextScopes: Scope[] = [];
    for (const scope of scopes) {
      if (keepSet.has(scope.permission_code)) {
        nextScopes.push(scope);
      }
    }
    const existingScopeSet = new Set(nextScopes.map(item => item.permission_code));
    for (const code of nextExistingCodes) {
      if (!existingScopeSet.has(code)) {
        const permission = candidateByCode.get(code);
        if (permission) {
          const uniform = currentScopeByCode.get(code)?.uniformScope;
          if (uniform && permission.supported_scopes.includes(uniform) && uniform !== "departments" && uniform !== "people") {
            nextScopes.push({ permission_code: code, scope: uniform, department_ids: [], person_ids: [] });
          } else {
            nextScopes.push(defaultScopeInput(permission));
          }
        }
      }
    }
    update({ sync_scopes: nextScopes });
  };
  const applyBatchScope = (targetScope: Scope["scope"]) => {
    const nextScopes = syncRows.map(row => {
      const current = scopeByCode.get(row.code) ?? defaultScopeInput(row);
      if (!row.supported_scopes.includes(targetScope)) return current;
      return { permission_code: row.code, scope: targetScope, department_ids: [], person_ids: [] };
    });
    update({ sync_scopes: nextScopes });
  };
  const bindingOptions = useMemo(
    () => syncableList.flatMap(binding => (
      binding.id == null
        ? []
        : [{ value: binding.id, label: `${bindingTargetLabel(binding, data)} (#${binding.id})` }]
    )),
    [syncableList, data],
  );
  const existingOptions = useMemo(() => {
    const nameCount = new Map<string, number>();
    for (const item of existingAdjustable) {
      nameCount.set(item.name, (nameCount.get(item.name) ?? 0) + 1);
    }
    return existingAdjustable.map(item => {
      const location = pages.size ? permissionLocation(item, pages).name : "";
      const duplicate = (nameCount.get(item.name) ?? 0) > 1;
      const label = duplicate && location ? `${item.name}（${location}）` : item.name;
      return { value: item.code, label };
    });
  }, [existingAdjustable, pages]);
  const supportsDepartment = useMemo(
    () => syncRows.some(row => row.supported_scopes.includes("department")),
    [syncRows],
  );
  return <Space orientation="vertical" style={{ width: "100%" }}>
    <Checkbox checked={draft.sync_existing_bindings} onChange={event => update({ sync_existing_bindings: event.target.checked })}>
      同步权限及数据范围变更到已有授权
    </Checkbox>
    {syncable > 0 && <Typography.Text type={draft.sync_existing_bindings || added.length === 0 ? "secondary" : "warning"}>
      {draft.sync_existing_bindings
        ? `将为该角色已有的 ${targetBindingCount} 条有效授权补充或更新所选权限数据范围（未列入项保持原范围不变）；停用、已过期和历史来源的授权不会同步。`
        : added.length > 0
          ? `未同步时，该角色已有的 ${syncable} 条有效授权不会获得新增权限；勾选后也可一并调整已有权限的数据范围。`
          : `该角色当前有 ${syncable} 条有效授权，勾选后可选择已有权限同步调整数据范围并预览影响。`}
    </Typography.Text>}
    {draft.sync_existing_bindings && <>
      {existingAdjustable.length > 0 && <Space orientation="vertical" size={6} style={{ width: "100%" }}>
        <Space wrap style={{ width: "100%", justifyContent: "space-between" }}>
          <Typography.Text strong>选择需同步数据范围的已有角色权限</Typography.Text>
          <Space size="small">
            {selectedExistingCodes.length < existingAdjustable.length && <Button size="small" onClick={() => setExistingCodes(existingAdjustable.map(item => item.code))}>全选已有权限</Button>}
            {selectedExistingCodes.length > 0 && <Button size="small" onClick={() => setExistingCodes([])}>清空已选已有权限</Button>}
          </Space>
        </Space>
        <Select
          mode="multiple"
          allowClear
          showSearch={{ optionFilterProp: "label" }}
          aria-label="选择要同步范围的已有角色权限"
          placeholder="选择该角色已有权限以统一调整已有授权的数据范围（仅覆盖所选权限）"
          style={{ width: "100%" }}
          value={selectedExistingCodes}
          options={existingOptions}
          onChange={(codes: string[]) => setExistingCodes(codes)}
        />
      </Space>}
      {bindingOptions.length > 0 && <Select
        mode="multiple"
        allowClear
        showSearch={{ optionFilterProp: "label" }}
        aria-label="指定同步授权对象"
        placeholder={`可选：仅同步指定有效授权（留空则默认同步全部 ${syncable} 条有效授权）`}
        style={{ width: "100%" }}
        value={selectedBindingIds}
        options={bindingOptions}
        onChange={(ids: number[]) => update({ sync_binding_ids: ids })}
      />}
      {syncRows.length > 0 && <Space wrap>
        <Typography.Text type="secondary">批量设置支持该范围的待同步项：</Typography.Text>
        <Button size="small" onClick={() => applyBatchScope("self")}>设为本人 / 本人负责</Button>
        {supportsDepartment && <Button size="small" onClick={() => applyBatchScope("department")}>设为本部门</Button>}
        <Button size="small" onClick={() => applyBatchScope("all")}>设为全部</Button>
      </Space>}
      {syncRows.length > 0 && <Table rowKey="code" size="small" pagination={{ pageSize: 20, hideOnSinglePage: true, showSizeChanger: false }} scroll={{ x: 760 }} dataSource={syncRows} columns={[
        {
          title: "同步权限",
          render: (_, row) => (
            <Space size={6}>
              <span>{row.name}</span>
              <Tag color={addedCodeSet.has(row.code) ? "blue" : "default"}>
                {addedCodeSet.has(row.code) ? "新增" : "已有"}
              </Tag>
            </Space>
          ),
        },
        {
          title: "当前授权范围",
          render: (_, row) => (
            <Typography.Text type="secondary">
              {addedCodeSet.has(row.code) ? "尚未分配" : (currentScopeByCode.get(row.code)?.summary ?? "—")}
            </Typography.Text>
          ),
        },
        { title: "目标数据范围", render: (_, row) => <Select aria-label={`${row.name}同步数据范围`} placeholder="请选择数据范围" style={{ minWidth: 180 }} value={scopeByCode.get(row.code)?.scope} options={row.supported_scopes.map(scope => ({ value: scope, label: scopeLabels[scope] ?? scope }))} onChange={(scope: Scope["scope"]) => setScope(row.code, { scope, department_ids: [], person_ids: [] })} /> },
        { title: "指定目标", render: (_, row) => {
          const value = scopeByCode.get(row.code);
          if (value?.scope === "people") return <PersonSelect compact label={`${row.name}同步指定人员`} multiple known={data.people} value={value.person_ids} onChange={person_ids => setScope(row.code, { person_ids: (person_ids as number[] | undefined) ?? [] })} />;
          if (value?.scope === "departments") return <TreeSelect multiple showSearch treeNodeFilterProp="title" treeDefaultExpandAll aria-label={`${row.name}同步指定部门`} style={{ minWidth: 200 }} value={value.department_ids} treeData={departmentTreeData} onChange={department_ids => setScope(row.code, { department_ids })} />;
          return "无需指定";
        } },
        {
          title: "操作",
          width: 72,
          render: (_, row) => addedCodeSet.has(row.code)
            ? <Typography.Text type="secondary">必选</Typography.Text>
            : <Button type="link" size="small" onClick={() => setExistingCodes(selectedExistingCodes.filter(code => code !== row.code))}>移除</Button>,
        },
      ]} />}
    </>}
  </Space>;
});
