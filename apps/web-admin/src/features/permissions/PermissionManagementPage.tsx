import { useCallback, useState } from "react";
import { Alert, Button, Collapse, Descriptions, Empty, Modal, Space, Table, Tabs, Typography } from "antd";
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
import { AuthorizationBindings } from "./AuthorizationBindings";
import { PermissionDeleteDialog } from "./PermissionDeleteDialog";
import { RoleWorkspace } from "./RoleWorkspace";
import { permissionIsReadOnly } from "./permissionAvailability";
import { OperationDiagnosis } from "./OperationDiagnosis";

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
    { title: "最终范围", render: (_, row) => row.effective_scope === "restricted" && [...row.allows, ...row.denies].some(source => source.scope === "assigned") ? <span>按审批分配与归属条件判定</span> : <EnumTag domain="permissionScope" value={row.effective_scope} /> },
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

export function PermissionManagementPage({ canManage, canDiagnose = false }: { canManage: boolean; canDiagnose?: boolean; permissionsMode?: Schema["Capabilities"]["permissions_mode"] }) {
  const state = useResource(permissionApi.state);
  const [editor, setEditor] = useState<Change>();
  const [deletion, setDeletion] = useState<State["bindings"][number]>();
  const [activeTab, setActiveTab] = useState("roles");
  const [success, setSuccess] = useState("");
  const [event, setEvent] = useState<State["events"][number]>();
  if (editor && !canManage) setEditor(undefined);
  if (deletion && !canManage) setDeletion(undefined);
  if (activeTab === "diagnosis" && !canDiagnose) setActiveTab("roles");
  const data = state.data;
  const create = (kind: Change["kind"]): Change => ({ kind, reason: "", name: "", description: "", include_descendants: false, is_active: true, permission_codes: [], scopes: [], target_type: "person", effect: "allow" });
  const roleDraft = (row: State["roles"][number]): Change => ({ ...create("role"), id: row.id, name: row.name, description: row.description, is_active: row.is_active, permission_codes: row.permission_codes });
  const editRole = (row: State["roles"][number], copy = false) => setEditor({ ...roleDraft(row), id: copy ? null : row.id, name: copy ? `${row.name}（副本）` : row.name, permission_codes: copy ? row.permission_codes.filter((code) => { const definition = data?.catalog.find((item) => item.code === code); return definition && !permissionIsReadOnly(definition); }) : row.permission_codes });
  return <EntityListPage title="权限管理">
    {success && <Alert type="success" showIcon title={success} closable onClose={() => setSuccess("")} style={{ marginBottom: 16 }} />}
    {!data ? <ResourceState error={state.error} reload={state.reload} /> : editor?.kind === "role" ? null : <Tabs activeKey={activeTab} onChange={setActiveTab} items={[
      { key: "roles", label: "角色管理", children: <RoleWorkspace data={data} canManage={canManage} onCreate={() => setEditor(create("role"))} onEditRole={editRole} onToggle={row => setEditor({ ...roleDraft(row), is_active: !row.is_active })} onEditBinding={setEditor} onDeleteBinding={setDeletion} onEvent={setEvent} onHistory={() => setActiveTab("events")} /> },
      { key: "bindings", label: "授权管理", children: <>
        {canManage && <><Button type="primary" onClick={() => setEditor(create("binding"))}>新增授权</Button><Collapse style={{ marginTop: 12 }} items={[{ key: "advanced", label: "高级：人员例外", children: <Button onClick={() => setEditor(create("exception"))}>人员额外授予 / 禁止</Button> }]} /></>}
        <AuthorizationBindings data={data} canManage={canManage} onEdit={setEditor} onDelete={setDeletion} />
      </> },
      { key: "people", label: "人员权限查询", children: <PersonQuery data={data} /> },
      ...(canDiagnose ? [{ key: "diagnosis", label: "操作诊断", children: <OperationDiagnosis knownPeople={data.people} /> }] : []),
      { key: "catalog", label: "权限目录", children: <>
        <Alert type="info" showIcon title="先配置角色权限，再分配角色与数据范围" description="人员授权支持一次多选。编辑角色时，可勾选“同步新增权限到已有授权”并设置新增权限的数据范围。拟生效配置仅保留授权意图，是否实际生效以业务接入状态为准。" style={{ marginBottom: 16 }} />
        <PermissionCatalog permissions={data.catalog} />
      </> },
      { key: "events", label: "变更记录", children: <AuthorizationHistory kind="events" onEvent={setEvent} /> },
      { key: "archives", label: "已删除授权", children: <><Alert type="info" showIcon title="已删除授权永久归档，仅供查看，不支持恢复或修改。" /><AuthorizationHistory kind="archives" onEvent={setEvent} /></> },
    ]} />}
    {editor && data && canManage && <PermissionEditor initial={editor} data={data} onClose={() => setEditor(undefined)} onSaved={() => { setEditor(undefined); state.reload(); }} onDenied={(error) => { setEditor(undefined); state.deny(error); }} />}
    {deletion && data && canManage && <PermissionDeleteDialog initial={deletion} data={data} onClose={() => setDeletion(undefined)} onSaved={() => { setDeletion(undefined); setSuccess("授权已撤销并永久归档"); state.reload(); }} onDenied={(error) => { setDeletion(undefined); state.deny(error); }} />}
    <Modal open={Boolean(event)} title={event?.action === "authorization.deleted" ? "已删除授权原始配置" : "授权变更详情"} onCancel={() => setEvent(undefined)} footer={null}><Typography.Title level={5}>变更前</Typography.Title><pre style={{ whiteSpace: "pre-wrap" }}>{JSON.stringify(event?.action === "authorization.deleted" ? event.before : namedConfiguration(event?.before, event?.person_names ?? {}), null, 2)}</pre><Typography.Title level={5}>变更后</Typography.Title><pre style={{ whiteSpace: "pre-wrap" }}>{JSON.stringify(event?.action === "authorization.deleted" ? event.after : namedConfiguration(event?.after, event?.person_names ?? {}), null, 2)}</pre></Modal>
  </EntityListPage>;
}
