import { useCallback, useRef, useState } from "react";
import { Alert, Button, Collapse, Input, Tag, Modal, Space, Table, Tabs } from "antd";
import { EntityListPage, useStickyStack } from "@mmos/ui";
import { ResourceState } from "../projects/ResourceState";
import { useResource } from "../projects/useResource";
import { type Schema } from "../projects/api";
import { permissionApi, scopeLabels, type Change, type Operation, type Scope, type State } from "./api";
import { PermissionEditor } from "./PermissionEditor";
import { PersonSelect } from "./PersonSelect";
import { AuthorizationHistory } from "./AuthorizationHistory";
import { EnumTag } from "../../shared/presentation/EnumTag";
import { formatDateTime } from "../../shared/presentation/dateTime";
import { PermissionLocator, type LocatorActions } from "./PermissionLocatorPanel";
import { AddToRoleDialog } from "./AddToRoleDialog";
import { AuthorizationBindings } from "./AuthorizationBindings";
import { PermissionDeleteDialog } from "./PermissionDeleteDialog";
import { RoleWorkspace } from "./RoleWorkspace";
import { permissionIsReadOnly } from "./permissionAvailability";
import { OperationDiagnosis } from "./OperationDiagnosis";
import { authorizationChangeRows } from "./authorizationChangeRows";
import { MenuPagesContext, syncableBindings } from "./permissionLocator";
import type { CatalogPermission, MenuPage } from "./permissionCatalog";
import { useSearchParam, writeSearchParams } from "./urlState";

const NO_PAGES: MenuPage[] = [];
const TABS = ["locator", "roles", "bindings", "people", "diagnosis", "events", "archives"];
const LOCATOR_PARAMS = { code: null, q: null, page: null, kinds: null, grantable: null, unused: null };

// ?tab= deep links; "catalog" is the former read-only catalogue tab replaced by the locator.
function usePermissionTab(canDiagnose: boolean): [string, (tab: string) => void] {
  const [requested, setRequested] = useSearchParam("tab");
  const tab = requested === "catalog" ? "locator" : requested;
  const active = TABS.includes(tab) && (tab !== "diagnosis" || canDiagnose) ? tab : "locator";
  return [active, next => {
    if (next !== "locator") writeSearchParams(LOCATOR_PARAMS);
    setRequested(next);
  }];
}

const permissionLayers = [
  ":scope > .erp-table-region > .ant-tabs > .ant-tabs-nav",
  ":scope > .erp-table-region > .role-editor-workspace > .role-toolbar",
];
const personQueryLayers = [":scope > .permission-person-filter", ":scope > .permission-operation-filter"];

export function OperationTable({ rows, data, compact = false }: { rows: Operation[]; data: State; compact?: boolean }) {
  const source = (items: Schema["AuthorizationSource"][]) => items.length ? items.map((item, index) => <div key={index}>
    <strong>{item.source}</strong> · {scopeLabels[item.scope] ?? item.scope}
    {item.department_ids.map((id) => ` · ${data.departments.find((row) => row.id === id)?.name ?? `部门 #${id}`}`)}
    {item.person_ids.map((id) => ` · ${item.person_names?.[id] ?? data.people.find((row) => row.id === id)?.name ?? "姓名未维护"}`)}
    {item.valid_until ? ` · 截止 ${formatDateTime(item.valid_until)}` : " · 长期"}
  </div>) : "无";
  const [expanded, setExpanded] = useState<string[]>([]);
  const label = (code: string) => data.catalog.find(item => item.code === code)?.name ?? code;
  if (compact) return <Table<Operation> size="small" rowKey="permission_code" dataSource={rows}
    locale={{ emptyText: "暂无匹配权限" }} pagination={{ pageSize: 15, hideOnSinglePage: true, showSizeChanger: false }}
    expandable={{ expandedRowKeys: expanded, showExpandColumn: false, expandedRowRender: row =>
      <div className="permission-source-detail">
        {!!row.allows.length && <section><strong>授予来源</strong>{source(row.allows)}</section>}
        {!!row.denies.length && <section><strong>禁止来源</strong>{source(row.denies)}</section>}
      </div> }}
    columns={[
      { title: "操作", render: (_, row) => label(row.permission_code) },
      { title: "有效范围", render: (_, row) => <Space wrap>
        {row.effective_scope === "restricted" && [...row.allows, ...row.denies].some(item => item.scope === "assigned")
          ? "按审批分配与归属条件判定" : <EnumTag domain="permissionScope" value={row.effective_scope} />}
        {!!row.denies.length && <Tag color="warning">有限制</Tag>}
      </Space> },
      { title: "授权详情", width: 88, render: (_, row) => row.allows.length || row.denies.length
        ? <Button type="link" size="small" aria-expanded={expanded.includes(row.permission_code)} onClick={() => setExpanded(old =>
            old.includes(row.permission_code) ? old.filter(code => code !== row.permission_code) : [...old, row.permission_code])}>
            {expanded.includes(row.permission_code) ? "收起" : "展开"}
          </Button> : "—" },
    ]} />;
  return <Table size="small" rowKey="permission_code" pagination={false} scroll={{ x: 750 }} dataSource={rows} columns={[
    { title: "操作", dataIndex: "permission_code", render: (code: string) => data.catalog.find((row) => row.code === code)?.name ?? code },
    { title: "最终范围", render: (_, row) => row.effective_scope === "restricted" && [...row.allows, ...row.denies].some(source => source.scope === "assigned") ? <span>按审批分配与归属条件判定</span> : <EnumTag domain="permissionScope" value={row.effective_scope} /> },
    { title: "授予范围与来源", render: (_, row) => source(row.allows) },
    { title: "明确禁止范围与来源", render: (_, row) => source(row.denies) },
    { title: "配置计算规则", render: (_, row) => row.denies.length ? "授予范围并集扣除禁止范围" : row.allows.length ? "授予范围并集" : "默认拒绝" },
  ]} />;
}

function PersonQuery({ data, legacy }: { data: State; legacy: boolean }) {
  const query = useRef<HTMLDivElement>(null);
  useStickyStack(query, personQueryLayers);
  const [personId, setPersonId] = useState<number>();
  const loader = useCallback((signal: AbortSignal) => personId ? permissionApi.explain(personId, signal) : Promise.resolve(null), [personId]);
  const state = useResource(loader);
  const [filter, setFilter] = useState("");
  const person = state.data?.person_id === personId ? state.data : null;
  const names = new Map(data.catalog.map(item => [item.code, item.name]));
  return <div ref={query} className="permission-person-query">
    <div className="permission-person-filter"><div className="permission-picker"><PersonSelect compact label="查询人员" value={personId} known={data.people}
      onChange={value => { setPersonId(value as number); setFilter(""); }} /></div></div>
    {state.error && <ResourceState error={state.error} reload={state.reload} />}
    {personId && !person && !state.error && <ResourceState reload={state.reload} />}
    {person && <>
      {legacy && <Alert type="warning" showIcon title="当前使用兼容授权，下表为细粒度配置范围" />}
      {person.status !== "ready" && <EnumTag domain="permissionPerson" value={person.status} />}
      {!person.login_ready && <Alert type="warning" showIcon title="未完成登录关联" />}
      {person.is_superuser && <Alert type="info" showIcon title="超级管理员不受普通禁止规则限制" />}
      <div className="permission-operation-filter"><Input className="permission-picker" aria-label="筛选操作" placeholder="按操作名称筛选" allowClear value={filter} onChange={e => setFilter(e.target.value)} /></div>
      <OperationTable key={person.person_id} compact rows={person.operations.filter(row =>
        (names.get(row.permission_code) ?? row.permission_code).includes(filter.trim()))} data={data} />
    </>}
  </div>;
}

export function PermissionManagementPage({ canManage, canDiagnose = false, permissionsMode }: { canManage: boolean; canDiagnose?: boolean; permissionsMode?: Schema["Capabilities"]["permissions_mode"] }) {
  const state = useResource(permissionApi.state);
  const [editor, setEditor] = useState<Change>();
  const [preset, setPreset] = useState<Partial<Change>>();
  const [adding, setAdding] = useState<CatalogPermission>();
  const [deletion, setDeletion] = useState<State["bindings"][number]>();
  const [activeTab, setActiveTab] = usePermissionTab(canDiagnose);
  const [success, setSuccess] = useState("");
  const [event, setEvent] = useState<State["events"][number]>();
  const closeEditor = () => { setEditor(undefined); setPreset(undefined); };
  if (editor && !canManage) closeEditor();
  if (adding && !canManage) setAdding(undefined);
  if (deletion && !canManage) setDeletion(undefined);
  const data = state.data;
  const create = (kind: Change["kind"]): Change => ({ kind, reason: "", name: "", description: "", include_descendants: false, is_active: true, permission_codes: [], scopes: [], target_type: "person", effect: "allow" });
  const roleDraft = (row: State["roles"][number]): Change => ({ ...create("role"), id: row.id, name: row.name, description: row.description, is_active: row.is_active, permission_codes: row.permission_codes });
  const openPreset = (initial: Change, next: Partial<Change>) => { setPreset(next); setEditor(initial); };
  // Same default the editors already use for a newly ticked permission; reviewed in the editor and preview.
  const scopeFor = (permission: CatalogPermission): Scope => ({ permission_code: permission.code, scope: permission.supported_scopes[0] as Scope["scope"], department_ids: [], person_ids: [] });
  const locatorActions: LocatorActions | undefined = canManage ? {
    addToRole: setAdding,
    grantException: (permission, effect) => openPreset(create("exception"), { effect, scopes: [scopeFor(permission)], reason: `${effect === "deny" ? "明确禁止" : "额外授予"}：${permission.name}` }),
    fillScope: (binding, permission) => openPreset(binding, { scopes: [...(binding.scopes ?? []), scopeFor(permission)], reason: `补充权限范围：${permission.name}` }),
  } : undefined;
  const addToRole = (role: State["roles"][number], permission_codes: string[]) => {
    const permission = adding;
    setAdding(undefined);
    if (!permission || !data) return;
    openPreset(roleDraft(role), { permission_codes, sync_existing_bindings: syncableBindings(role.id, data).length > 0, reason: `加入权限：${permission.name}` });
  };
  const editRole = (row: State["roles"][number], copy = false) => setEditor({ ...roleDraft(row), id: copy ? null : row.id, name: copy ? `${row.name}（副本）` : row.name, permission_codes: copy ? row.permission_codes.filter((code) => { const definition = data?.catalog.find((item) => item.code === code); return definition && !permissionIsReadOnly(definition); }) : row.permission_codes });
  return <MenuPagesContext.Provider value={data?.menu_pages ?? NO_PAGES}><EntityListPage title="权限管理" showHeader={false} className="erp-sticky-list" stickyLayers={permissionLayers}>
    {success && <Alert type="success" showIcon title={success} closable onClose={() => setSuccess("")} style={{ marginBottom: 16 }} />}
    {!data ? <ResourceState error={state.error} reload={state.reload} /> : editor?.kind === "role" ? null : <Tabs activeKey={activeTab} onChange={setActiveTab} items={[
      { key: "locator", label: "找权限", children: <PermissionLocator data={data} canManage={canManage} legacy={permissionsMode === "LEGACY"} actions={locatorActions} /> },
      { key: "roles", label: "角色管理", children: <RoleWorkspace data={data} canManage={canManage} onCreate={() => setEditor(create("role"))} onEditRole={editRole} onToggle={row => setEditor({ ...roleDraft(row), is_active: !row.is_active })} onEditBinding={setEditor} onDeleteBinding={setDeletion} onEvent={setEvent} onHistory={() => setActiveTab("events")} /> },
      { key: "bindings", label: "授权管理", children: <>
        {canManage && <><Button type="primary" onClick={() => setEditor(create("binding"))}>新增授权</Button><Collapse style={{ marginTop: 12 }} items={[{ key: "advanced", label: "高级：人员例外", children: <Button onClick={() => setEditor(create("exception"))}>人员额外授予 / 禁止</Button> }]} /></>}
        <AuthorizationBindings data={data} canManage={canManage} onEdit={setEditor} onDelete={setDeletion} />
        <Collapse items={[{ key: "legacy", label: "兼容授权（只读）", children: <AuthorizationHistory kind="legacy" /> }]} />
      </> },
      { key: "people", label: "人员权限查询", children: <PersonQuery data={data} legacy={permissionsMode === "LEGACY"} /> },
      ...(canDiagnose ? [{ key: "diagnosis", label: "操作诊断", children: <OperationDiagnosis knownPeople={data.people} locate={{ codes: new Set(data.catalog.map(item => item.code)), open: code => { setActiveTab("locator"); writeSearchParams({ code }); } }} /> }] : []),
      { key: "events", label: "变更记录", children: <AuthorizationHistory kind="events" onEvent={setEvent} /> },
      { key: "archives", label: "已删除授权", children: <><Alert type="info" showIcon title="已删除授权永久归档，仅供查看，不支持恢复或修改。" /><AuthorizationHistory kind="archives" onEvent={setEvent} /></> },
    ]} />}
    {adding && data && canManage && <AddToRoleDialog permission={adding} data={data} onCancel={() => setAdding(undefined)} onNext={addToRole} />}
    {editor && data && canManage && <PermissionEditor initial={editor} preset={preset} data={data} onClose={closeEditor} onSaved={() => { if (preset) setSuccess("权限配置已保存，找权限中的使用情况已刷新。"); closeEditor(); state.reload(); }} onDenied={(error) => { closeEditor(); state.deny(error); }} />}
    {deletion && data && canManage && <PermissionDeleteDialog initial={deletion} data={data} onClose={() => setDeletion(undefined)} onSaved={() => { setDeletion(undefined); setSuccess("授权已撤销并永久归档"); state.reload(); }} onDenied={(error) => { setDeletion(undefined); state.deny(error); }} />}
    <Modal open={Boolean(event)} title={event?.action === "authorization.deleted" ? "已删除授权原始配置" : "授权变更详情"} width={900} onCancel={() => setEvent(undefined)} footer={null}>
      {event && <Table size="small" rowKey="key" pagination={false} scroll={{ x: 650 }} dataSource={authorizationChangeRows(event.before, event.after, event.person_names ?? {}, Object.fromEntries((data?.catalog ?? []).map(item => [item.code, item.name])))} columns={[
        { title: "字段", dataIndex: "field" }, { title: "变更前", dataIndex: "before" }, { title: "变更后", dataIndex: "after" },
      ]} />}
    </Modal>
  </EntityListPage></MenuPagesContext.Provider>;
}
