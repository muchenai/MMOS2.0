import { Alert, Checkbox, Select, Space, Table, TreeSelect } from "antd";
import { type Change, type Scope, type State, scopeLabels } from "./api";
import { PersonSelect } from "./PersonSelect";

export function RolePermissionSync({ draft, data, added, update }: { draft: Change; data: State; added: State["catalog"]; update: (patch: Partial<Change>) => void }) {
  const scopes = draft.sync_scopes ?? [];
  const setScope = (code: string, patch: Partial<Scope>) => {
    const current = scopes.find(item => item.permission_code === code);
    update({ sync_scopes: [...scopes.filter(item => item.permission_code !== code), { permission_code: code, scope: "self", department_ids: [], person_ids: [], ...current, ...patch }] });
  };
  return <Space orientation="vertical" style={{ width: "100%" }}>
    <Checkbox checked={draft.sync_existing_bindings} onChange={event => update({ sync_existing_bindings: event.target.checked, sync_scopes: [] })}>同步新增权限到已有授权</Checkbox>
    <Alert type="info" title={draft.sync_existing_bindings ? "为新增权限设置范围，保存后同步到此角色已有的有效人员、部门及职位授权。" : "本次只更新角色可选权限，已有授权不会自动增加权限。"} description="保留原有范围、有效期及人员禁止规则；跳过停用、过期和只读历史授权。移除角色权限会统一收回对应授权。人员刷新页面后可看到更新后的功能。" />
    {draft.sync_existing_bindings && added.length > 0 && <Table rowKey="code" size="small" pagination={false} dataSource={added} columns={[
      { title: "新增权限", dataIndex: "name" },
      { title: "同步数据范围", render: (_, row) => <Select aria-label={`${row.name}同步数据范围`} placeholder="请选择数据范围" style={{ minWidth: 180 }} value={scopes.find(item => item.permission_code === row.code)?.scope} options={row.supported_scopes.map(scope => ({ value: scope, label: scopeLabels[scope] ?? scope }))} onChange={(scope: Scope["scope"]) => setScope(row.code, { scope, department_ids: [], person_ids: [] })} /> },
      { title: "指定目标", render: (_, row) => {
        const value = scopes.find(item => item.permission_code === row.code);
        if (value?.scope === "people") return <PersonSelect label={`${row.name}同步指定人员`} multiple known={data.people} value={value.person_ids} onChange={person_ids => setScope(row.code, { person_ids: person_ids as number[] })} />;
        if (value?.scope === "departments") return <TreeSelect multiple aria-label={`${row.name}同步指定部门`} style={{ minWidth: 200 }} value={value.department_ids} treeData={data.departments.map(item => ({ value: item.id, title: item.name, disabled: item.status !== "ACTIVE" }))} onChange={department_ids => setScope(row.code, { department_ids })} />;
        return "无需指定";
      } },
    ]} />}
  </Space>;
}
