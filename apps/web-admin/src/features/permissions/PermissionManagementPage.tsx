import { useCallback, useState } from "react";
import { Alert, Button, Collapse, Descriptions, Empty, Input, Modal, Select, Space, Table, Tabs, Typography } from "antd";
import { EntityListPage } from "@mmos/ui";
import { ResourceState } from "../projects/ResourceState";
import { useResource } from "../projects/useResource";
import { type Schema } from "../projects/api";
import { permissionApi, scopeLabels, type Change, type Operation, type State } from "./api";
import { PermissionEditor } from "./PermissionEditor";
import { PersonSelect } from "./PersonSelect";
import { AuthorizationHistory } from "./AuthorizationHistory";
import { EnumTag } from "../../shared/presentation/EnumTag";
import { formatDateTime } from "../../shared/presentation/dateTime";
import { PermissionCatalog } from "./PermissionGroups";

function namedConfiguration(value: unknown, names: Record<string, string>): unknown {
  if (Array.isArray(value)) return value.map((item) => namedConfiguration(item, names));
  if (!value || typeof value !== "object") return value;
  return Object.fromEntries(Object.entries(value).map(([key, item]) => {
    if (key === "person_id") return ["人员", item == null ? "—" : names[String(item)] || "姓名未维护"];
    if (key === "person_ids" && Array.isArray(item)) return ["范围内人员", item.map((id) => names[String(id)] || "姓名未维护")];
    return [key, namedConfiguration(item, names)];
  }));
}

export function OperationTable({ rows, data }: { rows: Operation[]; data: State }) {
  const source = (items: Schema["AuthorizationSource"][]) => items.length ? items.map((item, index) => <div key={index}>
    <strong>{item.source}</strong> · {scopeLabels[item.scope] ?? item.scope}
    {item.department_ids.map((id) => ` · ${data.departments.find((row) => row.id === id)?.name ?? `部门 #${id}`}`)}
    {item.person_ids.map((id) => ` · ${item.person_names?.[id] ?? data.people.find((row) => row.id === id)?.name ?? "姓名未维护"}`)}
    {item.valid_until ? ` · 截止 ${formatDateTime(item.valid_until)}` : " · 长期"}
  </div>) : "无";
  return <Table size="small" rowKey="permission_code" pagination={false} scroll={{ x: 750 }} dataSource={rows} columns={[
    { title: "操作", dataIndex: "permission_code", render: (code: string) => data.catalog.find((row) => row.code === code)?.name ?? code },
    { title: "最终范围", render: (_, row) => <EnumTag domain="permissionScope" value={row.effective_scope} /> },
    { title: "授予范围与来源", render: (_, row) => source(row.allows) },
    { title: "明确禁止范围与来源", render: (_, row) => source(row.denies) },
    { title: "配置计算规则", render: (_, row) => row.denies.length ? "授予范围并集扣除禁止范围" : row.allows.length ? "授予范围并集" : "默认拒绝" },
  ]} />;
}

function PersonQuery({ data }: { data: State }) {
  const [personId, setPersonId] = useState<number>();
  const loader = useCallback((signal: AbortSignal) => personId ? permissionApi.explain(personId, signal) : Promise.resolve(null), [personId]);
  const state = useResource(loader);
  return <Space orientation="vertical" style={{ width: "100%" }}>
    <PersonSelect label="查询人员" value={personId} onChange={(value) => setPersonId(value as number)} known={data.people} />
    {state.error && <ResourceState error={state.error} reload={state.reload} />}
    {state.data && state.data.person_id === personId ? <><Alert type="info" title={state.data.notice} /><Descriptions items={[
      { key: "status", label: "人员状态", children: <EnumTag domain="permissionPerson" value={state.data.status} /> },
      { key: "login", label: "登录关联", children: state.data.login_ready ? "已关联" : "已配置，尚未生效：未完成有效登录关联" },
      { key: "superuser", label: "特殊主体", children: state.data.is_superuser ? "超级管理员不参与普通禁止规则" : "普通主体" },
    ]} /><OperationTable rows={state.data.operations} data={data} /></> : !personId && <Empty description="选择人员查看权限与各授权来源" />}
    <Collapse items={[{ key: "legacy", label: "当前兼容授权（实时 Django 授权，只读盘点）", children: <><Alert type="info" title="此列表是当前 Group 和直接授权；迁移批次来源快照才是切换前历史依据。客户、身份关联和审计继续使用各自现有规则。" /><AuthorizationHistory kind="legacy" /></> }]} />
  </Space>;
}

export function PermissionManagementPage({ canManage, permissionsMode }: { canManage: boolean; permissionsMode?: Schema["Capabilities"]["permissions_mode"] }) {
  const state = useResource(permissionApi.state);
  const [editor, setEditor] = useState<Change>();
  const [event, setEvent] = useState<State["events"][number]>();
  const [search, setSearch] = useState("");
  const [activeFilter, setActiveFilter] = useState<boolean>();
  if (editor && !canManage) setEditor(undefined);
  const data = state.data;
  const create = (kind: Change["kind"]): Change => ({ kind, reason: "", name: "", description: "", include_descendants: false, is_active: true, permission_codes: [], scopes: [], target_type: "person", effect: "allow" });
  const roleDraft = (row: State["roles"][number]): Change => ({ ...create("role"), id: row.id, name: row.name, description: row.description, is_active: row.is_active, permission_codes: row.permission_codes });
  const editRole = (row: State["roles"][number], copy = false) => setEditor({ ...roleDraft(row), id: copy ? null : row.id, name: copy ? `${row.name}（副本）` : row.name, permission_codes: copy ? row.permission_codes.filter((code) => !data?.catalog.find((item) => item.code === code)?.deprecated) : row.permission_codes });
  const target = (row: Change) => [data?.departments.find((item) => item.id === row.department_id)?.name, data?.positions.find((item) => item.id === row.position_id)?.name, data?.people.find((item) => item.id === row.person_id)?.name].filter(Boolean).join(" / ") || "名称未维护";
  return <EntityListPage title="权限管理">
    <Alert type="info" title={permissionsMode === "GRANULAR" ? "当前环境：GRANULAR · 已使用细粒度业务权限" : permissionsMode === "LEGACY" ? "当前环境：LEGACY · 仍使用兼容业务权限" : "当前权限模式尚未读取"} description="目录中的“已接入”表示该动作已实现；是否生效以当前环境模式为准。新权限默认未选中。" style={{ marginBottom: 16 }} />
    {data?.notice && <Alert type="info" title={data.notice} style={{ marginBottom: 16 }} />}
    {!data ? <ResourceState error={state.error} reload={state.reload} /> : <Tabs items={[
      { key: "roles", label: "角色管理", children: <>
        {canManage && <Button type="primary" onClick={() => setEditor(create("role"))}>新建角色</Button>}
        <Table rowKey="id" dataSource={data.roles} columns={[
          { title: "名称", dataIndex: "name" }, { title: "说明", dataIndex: "description" },
          { title: "状态", render: (_, row) => <EnumTag domain="permissionConfig" value={row.is_active ? "ACTIVE" : "INACTIVE"} /> },
          { title: "操作权限", render: (_, row) => row.permission_codes.map((code) => data.catalog.find((item) => item.code === code)?.name ?? code).join("、") || "无" },
          { title: "版本", dataIndex: "version" },
          ...(canManage ? [{ title: "管理", render: (_: unknown, row: State["roles"][number]) => <Space><Button onClick={() => editRole(row)}>编辑</Button><Button onClick={() => editRole(row, true)}>复制</Button><Button onClick={() => setEditor({ ...roleDraft(row), is_active: !row.is_active })}>{row.is_active ? "停用" : "启用"}</Button></Space> }] : []),
        ]} />
      </> },
      { key: "bindings", label: "授权管理", children: <>
        {canManage && <Space><Button type="primary" onClick={() => setEditor(create("binding"))}>新增授权</Button><Button onClick={() => setEditor(create("exception"))}>人员额外授予 / 禁止</Button></Space>}
        <Space wrap style={{ marginBlock: 16 }}><Input.Search aria-label="搜索授权对象或角色" placeholder="搜索部门、职位、人员或角色" value={search} onChange={(e) => setSearch(e.target.value)} /><Select aria-label="筛选授权状态" placeholder="全部状态" allowClear style={{ width: 150 }} value={activeFilter} onChange={setActiveFilter} options={[{ value: true, label: "启用配置" }, { value: false, label: "停用配置" }]} /></Space>
        <Table rowKey={(row) => `${row.kind}-${row.id}`} dataSource={[...data.bindings, ...data.exceptions].filter((row) => (activeFilter === undefined || row.is_active === activeFilter) && `${target(row)} ${data.roles.find((role) => role.id === row.role_id)?.name ?? ""}`.includes(search))} scroll={{ x: 950 }} columns={[
          { title: "授权对象", render: (_, row) => target(row) },
          { title: "来源", render: (_, row) => row.kind === "exception" ? <EnumTag domain="permissionEffect" value={row.effect} /> : data.roles.find((role) => role.id === row.role_id)?.name },
          { title: "包含下级成员", render: (_, row) => row.include_descendants ? "是" : "否" },
          { title: "逐操作范围", render: (_, row) => row.scopes?.map((scope) => <div key={scope.permission_code}>{data.catalog.find((item) => item.code === scope.permission_code)?.name ?? scope.permission_code}：{scopeLabels[scope.scope]}</div>) },
          { title: "有效期", render: (_, row) => `${row.valid_from ? formatDateTime(row.valid_from) : "立即"} — ${row.valid_until ? formatDateTime(row.valid_until) : "长期"}` },
          { title: "状态", render: (_, row) => <EnumTag domain="permissionConfig" value={row.is_active ? "ACTIVE" : "INACTIVE"} /> },
          { title: "迁移来源", render: (_, row) => row.is_legacy_source ? "只读迁移来源" : "当前授权配置" },
          ...(canManage ? [{ title: "操作", render: (_: unknown, row: State["bindings"][number]) => row.is_legacy_source ? <Typography.Text type="secondary">历史来源只读</Typography.Text> : <Button onClick={() => setEditor(row)}>管理授权</Button> }] : []),
        ]} />
      </> },
      { key: "people", label: "人员权限查询", children: <PersonQuery data={data} /> },
      { key: "catalog", label: "权限目录", children: <>
        <Alert type="info" showIcon title="先配置角色权限，再分配角色与数据范围" description="已接入表示业务会使用此配置校验；拟生效配置仅保留授权意图，不能据此认定已有实际业务权限。角色新增权限不会自动为既有授权增加数据范围。" style={{ marginBottom: 16 }} />
        <PermissionCatalog permissions={data.catalog} />
      </> },
      { key: "events", label: "变更记录", children: <AuthorizationHistory kind="events" onEvent={setEvent} /> },
    ]} />}
    {editor && data && canManage && <PermissionEditor initial={editor} data={data} onClose={() => setEditor(undefined)} onSaved={() => { setEditor(undefined); state.reload(); }} onDenied={(error) => { setEditor(undefined); state.deny(error); }} />}
    <Modal open={Boolean(event)} title="授权变更详情" onCancel={() => setEvent(undefined)} footer={null}><Typography.Title level={5}>变更前</Typography.Title><pre style={{ whiteSpace: "pre-wrap" }}>{JSON.stringify(namedConfiguration(event?.before, event?.person_names ?? {}), null, 2)}</pre><Typography.Title level={5}>变更后</Typography.Title><pre style={{ whiteSpace: "pre-wrap" }}>{JSON.stringify(namedConfiguration(event?.after, event?.person_names ?? {}), null, 2)}</pre></Modal>
  </EntityListPage>;
}
