import { Checkbox, Select, Space, Table, TreeSelect, Typography } from "antd";
import { type Change, type Scope, type State, scopeLabels } from "./api";
import { defaultPermissionScope } from "./permissionCatalog";
import { PersonSelect } from "./PersonSelect";
import { departmentTree } from "./permissionHelpers";
import { syncableBindings } from "./permissionLocator";

export function RolePermissionSync({ draft, data, added, update }: { draft: Change; data: State; added: State["catalog"]; update: (patch: Partial<Change>) => void }) {
  const scopes = draft.sync_scopes ?? [];
  const setScope = (code: string, patch: Partial<Scope>) => {
    const current = scopes.find(item => item.permission_code === code);
    const permission = added.find(item => item.code === code);
    const next: Scope = { permission_code: code, scope: permission ? defaultPermissionScope(permission) : "all", department_ids: [], person_ids: [], ...current, ...patch };
    update({ sync_scopes: current ? scopes.map(item => item.permission_code === code ? next : item) : [...scopes, next] });
  };
  // Scope lives on each grant, so a permission added to a role reaches existing grants only when synced.
  const syncable = draft.id ? syncableBindings(draft.id, data).length : 0;
  return <Space orientation="vertical" style={{ width: "100%" }}>
    <Checkbox checked={draft.sync_existing_bindings} onChange={event => update({ sync_existing_bindings: event.target.checked })}>同步新增权限到已有授权</Checkbox>
    {added.length > 0 && syncable > 0 && <Typography.Text type={draft.sync_existing_bindings ? "secondary" : "warning"}>
      {draft.sync_existing_bindings
        ? `将为该角色已有的 ${syncable} 条有效授权补充所选数据范围；停用、已过期和历史来源的授权不会补充。`
        : `未同步时，该角色已有的 ${syncable} 条有效授权不会获得新增权限。`}
    </Typography.Text>}
    {draft.sync_existing_bindings && added.length > 0 && <Table rowKey="code" size="small" pagination={false} scroll={{ x: 600 }} dataSource={added} columns={[
      { title: "新增权限", dataIndex: "name" },
      { title: "同步数据范围", render: (_, row) => <Select aria-label={`${row.name}同步数据范围`} placeholder="请选择数据范围" style={{ minWidth: 180 }} value={scopes.find(item => item.permission_code === row.code)?.scope} options={row.supported_scopes.map(scope => ({ value: scope, label: scopeLabels[scope] ?? scope }))} onChange={(scope: Scope["scope"]) => setScope(row.code, { scope, department_ids: [], person_ids: [] })} /> },
      { title: "指定目标", render: (_, row) => {
        const value = scopes.find(item => item.permission_code === row.code);
        if (value?.scope === "people") return <PersonSelect label={`${row.name}同步指定人员`} multiple known={data.people} value={value.person_ids} onChange={person_ids => setScope(row.code, { person_ids: (person_ids as number[] | undefined) ?? [] })} />;
        if (value?.scope === "departments") return <TreeSelect multiple showSearch treeNodeFilterProp="title" treeDefaultExpandAll aria-label={`${row.name}同步指定部门`} style={{ minWidth: 200 }} value={value.department_ids} treeData={departmentTree(data.departments)} onChange={department_ids => setScope(row.code, { department_ids })} />;
        return "无需指定";
      } },
    ]} />}
  </Space>;
}
