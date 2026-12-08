import { useRef } from "react";
import { useStickyStack } from "@mmos/ui";
import { Button, Collapse, Select, Space, Table, Tabs, Typography } from "antd";
import { ControlledSearchInput } from "../../shared/navigation/ControlledSearchInput";
import { usePersistedState } from "../../shared/navigation/usePersistedState";
import type { Change, State } from "./api";
import { AuthorizationBindings } from "./AuthorizationBindings";
import { PermissionDescription, PermissionStatus } from "./PermissionGroups";
import { EnumTag } from "../../shared/presentation/EnumTag";
import { formatDateTime } from "../../shared/presentation/dateTime";
import "./roleWorkspace.css";

const roleLayers = [":scope > .role-toolbar", ":scope > .ant-tabs > .ant-tabs-nav"];

type RoleWorkspaceState = {
  search: string;
  status: string;
  selected?: number;
};

const VALID_ROLE_STATUSES = ["all", "active", "inactive"];
const INITIAL_ROLE_STATE: RoleWorkspaceState = { search: "", status: "all", selected: undefined };

function normalizeRoleState(raw: unknown, fallback: RoleWorkspaceState): RoleWorkspaceState {
  if (!raw || typeof raw !== "object") return fallback;
  const candidate = raw as Record<string, unknown>;
  return {
    search: typeof candidate.search === "string" ? candidate.search : fallback.search,
    status: typeof candidate.status === "string" && VALID_ROLE_STATUSES.includes(candidate.status) ? candidate.status : fallback.status,
    selected: typeof candidate.selected === "number" && Number.isSafeInteger(candidate.selected) && candidate.selected > 0
      ? candidate.selected
      : undefined,
  };
}

export function RoleWorkspace({ data, canManage, onCreate, onEditRole, onToggle, onEditBinding, onDeleteBinding, onEvent, onHistory }: {
  data: State; canManage: boolean; onCreate: () => void;
  onEditRole: (role: State["roles"][number], copy?: boolean) => void;
  onToggle: (role: State["roles"][number]) => void;
  onEditBinding: (change: Change) => void; onDeleteBinding: (binding: State["bindings"][number]) => void;
  onEvent: (event: State["events"][number]) => void; onHistory: () => void;
}) {
  const workspace = useRef<HTMLDivElement>(null);
  useStickyStack(workspace, roleLayers);
  const [roleState, setRoleState] = usePersistedState<RoleWorkspaceState>("system.permissions.roles", INITIAL_ROLE_STATE, { normalize: normalizeRoleState });
  const { search, status, selected } = roleState;
  const setSearch = (value: string) => setRoleState(prev => ({ ...prev, search: value }));
  const setStatus = (value: string) => setRoleState(prev => ({ ...prev, status: value }));
  const setSelected = (value: number | undefined) => setRoleState(prev => ({ ...prev, selected: value }));
  const role = data.roles.find(row => row.id === selected);
  const deprecatedCodes = new Set(data.catalog.filter(item => item.deprecated).map(item => item.code));
  const activeCount = (codes: string[]) => codes.filter(code => !deprecatedCodes.has(code)).length;
  const belongsToRole = (snapshot: unknown) => {
    if (!role || !snapshot || typeof snapshot !== "object" || !("configuration" in snapshot)) return false;
    const config = snapshot.configuration;
    if (!config || typeof config !== "object") return false;
    return ("permission_codes" in config && "id" in config && config.id === role.id) || ("role_id" in config && config.role_id === role.id);
  };
  if (role) {
    const rolePermissions = data.catalog.filter(item => role.permission_codes.includes(item.code));
    const activePermissions = rolePermissions.filter(item => !item.deprecated);
    const deprecatedPermissions = rolePermissions.filter(item => item.deprecated);
    return <div ref={workspace}>
      <div className="role-toolbar"><Button onClick={() => setSelected(undefined)}>返回角色列表</Button><Typography.Title level={4} style={{ margin: 0 }}>{role.name}</Typography.Title><EnumTag domain="permissionConfig" value={role.is_active ? "ACTIVE" : "INACTIVE"} />{canManage && <Button type="primary" onClick={() => onEditRole(role)}>编辑角色</Button>}</div>
      <Typography.Paragraph type="secondary">{role.description || "未填写角色说明"}</Typography.Paragraph>
      <Tabs items={[
        { key: "permissions", label: `角色权限（${activePermissions.length}）`, children: <>
          <Table sticky rowKey="code" scroll={{ x: 560 }} dataSource={activePermissions} columns={[{ title: "权限名称与用途", render: (_, row) => <><Typography.Text strong>{row.name}</Typography.Text><PermissionDescription permission={row} /></> }, { title: "接入状态", render: (_, row) => <PermissionStatus permission={row} /> }]} />
          {deprecatedPermissions.length > 0 && <Collapse size="small" style={{ marginTop: 12 }} items={[{
            key: "deprecated",
            label: `历史权限 · 只读（${deprecatedPermissions.length} 项）`,
            children: <Table rowKey="code" size="small" pagination={false} scroll={{ x: 560 }} dataSource={deprecatedPermissions} columns={[{ title: "权限名称与用途", render: (_, row) => <><Typography.Text strong>{row.name}</Typography.Text><PermissionDescription permission={row} /></> }, { title: "接入状态", render: (_, row) => <PermissionStatus permission={row} /> }]} />,
          }]} />}
        </> },
        { key: "bindings", label: "授权对象", children: <>{canManage && <Button onClick={() => onEditBinding({ kind: "binding", name: "", description: "", effect: "allow", include_descendants: false, role_id: role.id, target_type: "person", reason: "", is_active: true, scopes: [], person_ids: [] })}>分配此角色</Button>}<AuthorizationBindings persist={false} data={{ ...data, bindings: data.bindings.filter(item => item.role_id === role.id), exceptions: [] }} canManage={canManage} onEdit={onEditBinding} onDelete={onDeleteBinding} /></> },
        { key: "history", label: "变更记录", children: <><Typography.Paragraph type="secondary">最近 200 条变更中的本角色记录。<Button type="link" onClick={onHistory}>查询完整变更记录</Button></Typography.Paragraph><Table sticky rowKey="id" scroll={{ x: 600 }} dataSource={data.events.filter(event => belongsToRole(event.before) || belongsToRole(event.after))} columns={[{ title: "时间", dataIndex: "created_at", render: formatDateTime }, { title: "操作人", dataIndex: "actor_name" }, { title: "原因", dataIndex: "reason" }, { title: "详情", render: (_, event) => <Button type="link" onClick={() => onEvent(event)}>变更前后</Button> }]} /></> },
      ]} />
    </div>;
  }
  const hasActiveFilters = search !== "" || status !== "all";
  return <div ref={workspace}><div className="role-toolbar"><ControlledSearchInput aria-label="搜索角色" placeholder="搜索角色名称或说明" value={search} onDraftChange={setSearch} onSearch={setSearch} /><Select id="role-workspace-status" aria-label="角色状态" value={status} onChange={setStatus} options={[{ value: "all", label: "全部状态" }, { value: "active", label: "启用" }, { value: "inactive", label: "停用" }]} />{hasActiveFilters && <Button onClick={() => setRoleState(prev => ({ ...prev, search: "", status: "all" }))}>清除条件</Button>}{canManage && <Button type="primary" onClick={onCreate}>新建角色</Button>}</div>
    <Table sticky rowKey="id" scroll={{ x: 850 }} dataSource={data.roles.filter(row => `${row.name} ${row.description}`.toLowerCase().includes(search.trim().toLowerCase()) && (status === "all" || row.is_active === (status === "active")))} columns={[
      { title: "角色", render: (_, row) => <><Button type="link" style={{ padding: 0 }} onClick={() => setSelected(row.id)}>{row.name}</Button><Typography.Paragraph type="secondary" style={{ margin: 0 }}>{row.description || "—"}</Typography.Paragraph></> },
      { title: "权限数", render: (_, row) => activeCount(row.permission_codes) },
      { title: "授权记录数", render: (_, row) => data.bindings.filter(item => item.role_id === row.id).length },
      { title: "状态", render: (_, row) => <EnumTag domain="permissionConfig" value={row.is_active ? "ACTIVE" : "INACTIVE"} /> },
      { title: "操作", render: (_, row) => <Space><Button type="link" onClick={() => setSelected(row.id)}>查看</Button>{canManage && <><Button type="link" onClick={() => onEditRole(row)}>编辑</Button><Button type="link" onClick={() => onEditRole(row, true)}>复制</Button><Button type="link" onClick={() => onToggle(row)}>{row.is_active ? "停用" : "启用"}</Button></>}</Space> },
    ]} />
  </div>;
}
