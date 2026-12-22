import { memo, useMemo } from "react";
import { Button, Checkbox, Select, Space, Table, Tag, TreeSelect, Typography } from "antd";
import { type Change, type Scope, type State, scopeLabels } from "./api";
import { permissionIsReadOnly } from "./permissionAvailability";
import { defaultPermissionScope, defaultScopeInput } from "./permissionCatalog";
import { PersonSelect } from "./PersonSelect";
import { departmentTree } from "./permissionHelpers";
import { bindingTargetLabel, syncableBindings } from "./permissionLocator";

const EMPTY_SCOPES: Scope[] = [];
const EMPTY_IDS: number[] = [];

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
        if (permission) nextScopes.push(defaultScopeInput(permission));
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
  // Scope lives on each grant, so role permission changes reach existing grants when synced.
  const syncableList = useMemo(() => (draft.id ? syncableBindings(draft.id, data) : []), [draft.id, data]);
  const syncable = syncableList.length;
  const targetBindingCount = selectedBindingIds.length > 0 ? selectedBindingIds.length : syncable;
  const bindingOptions = useMemo(
    () => syncableList.flatMap(binding => (
      binding.id == null
        ? []
        : [{ value: binding.id, label: `${bindingTargetLabel(binding, data)} (#${binding.id})` }]
    )),
    [syncableList, data],
  );
  return <Space orientation="vertical" style={{ width: "100%" }}>
    <Checkbox checked={draft.sync_existing_bindings} onChange={event => update({ sync_existing_bindings: event.target.checked })}>同步新增权限到已有授权</Checkbox>
    {(added.length > 0 || draft.sync_existing_bindings) && syncable > 0 && <Typography.Text type={draft.sync_existing_bindings ? "secondary" : "warning"}>
      {draft.sync_existing_bindings
        ? `将为该角色已有的 ${targetBindingCount} 条有效授权补充或更新所选权限数据范围（未列入项保持原范围不变）；停用、已过期和历史来源的授权不会同步。`
        : `未同步时，该角色已有的 ${syncable} 条有效授权不会获得新增权限。`}
    </Typography.Text>}
    {draft.sync_existing_bindings && <>
      {existingAdjustable.length > 0 && <Select
        mode="multiple"
        allowClear
        showSearch={{ optionFilterProp: "label" }}
        aria-label="选择要同步范围的已有角色权限"
        placeholder="可选：追加同步该角色已有权限的数据范围（仅覆盖所选权限）"
        style={{ width: "100%" }}
        value={selectedExistingCodes}
        options={existingAdjustable.map(item => ({ value: item.code, label: `${item.name}（${item.code}）` }))}
        onChange={(codes: string[]) => setExistingCodes(codes)}
      />}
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
        <Button size="small" onClick={() => applyBatchScope("all")}>设为全部</Button>
      </Space>}
      {syncRows.length > 0 && <Table rowKey="code" size="small" pagination={{ pageSize: 20, hideOnSinglePage: true, showSizeChanger: false }} scroll={{ x: 640 }} dataSource={syncRows} columns={[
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
        { title: "同步数据范围", render: (_, row) => <Select aria-label={`${row.name}同步数据范围`} placeholder="请选择数据范围" style={{ minWidth: 180 }} value={scopeByCode.get(row.code)?.scope} options={row.supported_scopes.map(scope => ({ value: scope, label: scopeLabels[scope] ?? scope }))} onChange={(scope: Scope["scope"]) => setScope(row.code, { scope, department_ids: [], person_ids: [] })} /> },
        { title: "指定目标", render: (_, row) => {
          const value = scopeByCode.get(row.code);
          if (value?.scope === "people") return <PersonSelect label={`${row.name}同步指定人员`} multiple known={data.people} value={value.person_ids} onChange={person_ids => setScope(row.code, { person_ids: (person_ids as number[] | undefined) ?? [] })} />;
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
