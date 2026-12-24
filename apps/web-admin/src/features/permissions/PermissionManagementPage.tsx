import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Alert, Button, Collapse, Input, Tag, Modal, Space, Table, Tabs } from "antd";
import { EntityListPage, useStickyStack } from "@mmos/ui";
import { usePersistedState, useUrlSyncedPersistedState } from "../../shared/navigation/usePersistedState";
import { ResourceState } from "../projects/ResourceState";
import { useResource } from "../projects/useResource";
import { type Schema } from "../projects/api";
import { permissionApi, scopeLabels, type Change, type Operation, type Scope, type State } from "./api";
import { PermissionEditor } from "./PermissionEditor";
import { PersonSelect } from "./PersonSelect";
import { AuthorizationHistory } from "./AuthorizationHistory";
import { EnumTag } from "../../shared/presentation/EnumTag";
import { formatDateTime } from "../../shared/presentation/dateTime";
import { PermissionLocator, type LocatorActions, type LocatorFilters } from "./PermissionLocatorPanel";
import { AddToRoleDialog } from "./AddToRoleDialog";
import { AuthorizationBindings } from "./AuthorizationBindings";
import { PermissionDeleteDialog } from "./PermissionDeleteDialog";
import { RoleWorkspace } from "./RoleWorkspace";
import { permissionIsReadOnly } from "./permissionAvailability";
import { OperationDiagnosis } from "./OperationDiagnosis";
import { authorizationChangeRows } from "./authorizationChangeRows";
import { MenuPagesContext, syncableBindings } from "./permissionLocator";
import { defaultScopeInput, type CatalogPermission, type MenuPage } from "./permissionCatalog";
import { buildCopiedRoleName } from "./permissionHelpers";
import { PERMISSION_VIEW_CHANGED_EVENT } from "./viewEvents";

const NO_PAGES: MenuPage[] = [];
const TABS = ["locator", "roles", "bindings", "people", "diagnosis", "events", "archives"];
const PERMISSION_OWNED_PARAMS = ["tab", "q", "page", "code", "kinds", "grantable", "unused", "historical"] as const;

type PermissionsUrlState = {
  tab: string;
  locator: LocatorFilters;
};

const EMPTY_LOCATOR: LocatorFilters = {
  q: "",
  page: "",
  code: "",
  kinds: "",
  grantable: "",
  unused: "",
  historical: "",
};

const DEFAULT_PERMISSIONS_URL: PermissionsUrlState = {
  tab: "locator",
  locator: EMPTY_LOCATOR,
};

function readLocatorFromParams(params: URLSearchParams): LocatorFilters {
  return {
    q: params.get("q") ?? "",
    page: params.get("page") ?? "",
    code: params.get("code") ?? "",
    kinds: params.get("kinds") ?? "",
    grantable: params.get("grantable") ?? "",
    unused: params.get("unused") ?? "",
    historical: params.get("historical") ?? "",
  };
}

function normalizePermissionsUrl(raw: unknown, fallback: PermissionsUrlState): PermissionsUrlState {
  if (!raw || typeof raw !== "object") return fallback;
  const candidate = raw as Record<string, unknown>;
  const rawTab = candidate.tab === "catalog" ? "locator" : candidate.tab;
  const tab = typeof rawTab === "string" && TABS.includes(rawTab) ? rawTab : fallback.tab;
  const rawLocator = candidate.locator && typeof candidate.locator === "object"
    ? (candidate.locator as Record<string, unknown>)
    : undefined;
  const locator: LocatorFilters = {
    q: typeof rawLocator?.q === "string" ? rawLocator.q : "",
    page: typeof rawLocator?.page === "string" ? rawLocator.page : "",
    code: typeof rawLocator?.code === "string" ? rawLocator.code : "",
    kinds: typeof rawLocator?.kinds === "string" ? rawLocator.kinds : "",
    grantable: typeof rawLocator?.grantable === "string" ? rawLocator.grantable : "",
    unused: typeof rawLocator?.unused === "string" ? rawLocator.unused : "",
    historical: typeof rawLocator?.historical === "string" ? rawLocator.historical : "",
  };
  return { tab, locator };
}

type PersonQueryState = { personId?: number; filter: string };
const INITIAL_PERSON_QUERY: PersonQueryState = { personId: undefined, filter: "" };

function normalizePersonQuery(raw: unknown, fallback: PersonQueryState): PersonQueryState {
  if (!raw || typeof raw !== "object") return fallback;
  const candidate = raw as Record<string, unknown>;
  return {
    personId: typeof candidate.personId === "number" && Number.isSafeInteger(candidate.personId) && candidate.personId > 0
      ? candidate.personId
      : undefined,
    filter: typeof candidate.filter === "string" ? candidate.filter : fallback.filter,
  };
}

const permissionLayers = [
  ":scope > .erp-table-region > .permission-tabs-shell:not([hidden]) > .ant-tabs > .ant-tabs-nav",
  ":scope > .erp-table-region > .role-editor-workspace > .role-toolbar",
];
const personQueryLayers = [":scope > .permission-person-filter", ":scope > .permission-operation-filter"];

export function OperationTable({ rows, data, compact = false }: { rows: Operation[]; data: State; compact?: boolean }) {
  const catalogNameByCode = useMemo(() => new Map(data.catalog.map(item => [item.code, item.name])), [data.catalog]);
  const departmentNameById = useMemo(() => new Map(data.departments.map(row => [row.id, row.name])), [data.departments]);
  const personNameById = useMemo(() => new Map(data.people.map(row => [row.id, row.name])), [data.people]);
  const source = (items: Schema["AuthorizationSource"][]) => items.length ? items.map((item, index) => <div key={index}>
    <strong>{item.source}</strong> · {scopeLabels[item.scope] ?? item.scope}
    {item.department_ids.map((id) => ` · ${departmentNameById.get(id) ?? `部门 #${id}`}`)}
    {item.person_ids.map((id) => ` · ${item.person_names?.[id] ?? personNameById.get(id) ?? "姓名未维护"}`)}
    {item.valid_until ? ` · 截止 ${formatDateTime(item.valid_until)}` : " · 长期"}
  </div>) : "无";
  const [expanded, setExpanded] = useState<string[]>([]);
  const label = (code: string) => catalogNameByCode.get(code) ?? code;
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
  return <Table size="small" rowKey="permission_code" pagination={{ pageSize: 20, hideOnSinglePage: true, showSizeChanger: false }} scroll={{ x: 750 }} dataSource={rows} columns={[
    { title: "操作", dataIndex: "permission_code", render: (code: string) => label(code) },
    { title: "最终范围", render: (_, row) => row.effective_scope === "restricted" && [...row.allows, ...row.denies].some(source => source.scope === "assigned") ? <span>按审批分配与归属条件判定</span> : <EnumTag domain="permissionScope" value={row.effective_scope} /> },
    { title: "授予范围与来源", render: (_, row) => source(row.allows) },
    { title: "明确禁止范围与来源", render: (_, row) => source(row.denies) },
    { title: "配置计算规则", render: (_, row) => row.denies.length ? "授予范围并集扣除禁止范围" : row.allows.length ? "授予范围并集" : "默认拒绝" },
  ]} />;
}

function PersonQuery({ data, legacy }: { data: State; legacy: boolean }) {
  const query = useRef<HTMLDivElement>(null);
  useStickyStack(query, personQueryLayers);
  const [personQuery, setPersonQuery] = usePersistedState<PersonQueryState>(
    "system.permissions.people",
    INITIAL_PERSON_QUERY,
    { normalize: normalizePersonQuery },
  );
  const { personId, filter } = personQuery;
  const loader = useCallback((signal: AbortSignal) => personId ? permissionApi.explain(personId, signal) : Promise.resolve(null), [personId]);
  const state = useResource(loader);
  const person = state.data?.person_id === personId ? state.data : null;
  const names = new Map(data.catalog.map(item => [item.code, item.name]));
  return <div ref={query} className="permission-person-query">
    <div className="permission-person-filter"><div className="permission-picker"><PersonSelect compact label="查询人员" value={personId} known={data.people}
      onChange={value => setPersonQuery({ personId: value as number | undefined, filter: "" })} /></div></div>
    {state.error && <ResourceState error={state.error} reload={state.reload} />}
    {personId && !person && !state.error && <ResourceState reload={state.reload} />}
    {person && <>
      {legacy && <Alert type="warning" showIcon title="当前使用兼容授权，下表为细粒度配置范围" />}
      {person.status !== "ready" && <EnumTag domain="permissionPerson" value={person.status} />}
      {!person.login_ready && <Alert type="warning" showIcon title="未完成登录关联" />}
      {person.is_superuser && <Alert type="info" showIcon title="超级管理员不受普通禁止规则限制" />}
      <div className="permission-operation-filter"><Input className="permission-picker" aria-label="筛选操作" placeholder="按操作名称筛选" allowClear value={filter} onChange={e => setPersonQuery(prev => ({ ...prev, filter: e.target.value }))} /></div>
      <OperationTable key={person.person_id} compact rows={person.operations.filter(row => {
        const term = filter.trim().toLowerCase();
        if (!term) return true;
        const displayName = (names.get(row.permission_code) ?? row.permission_code).toLowerCase();
        return displayName.includes(term) || row.permission_code.toLowerCase().includes(term);
      })} data={data} />
    </>}
  </div>;
}

export function PermissionManagementPage({ canManage, canDiagnose = false, permissionsMode, navigate }: { canManage: boolean; canDiagnose?: boolean; permissionsMode?: Schema["Capabilities"]["permissions_mode"]; navigate?: (path: string) => void }) {
  const state = useResource(permissionApi.state);
  const [editor, setEditor] = useState<Change>();
  const [preset, setPreset] = useState<Partial<Change>>();
  const [adding, setAdding] = useState<CatalogPermission>();
  const [deletion, setDeletion] = useState<State["bindings"][number]>();
  const [urlState, setUrlState] = useUrlSyncedPersistedState<PermissionsUrlState>({
    slotKey: "system.permissions",
    defaultValue: DEFAULT_PERMISSIONS_URL,
    ownedParams: PERMISSION_OWNED_PARAMS,
    readFromUrl: (params, fallback) => {
      const rawTab = params.get("tab") ?? "";
      const mapped = rawTab === "catalog" ? "locator" : rawTab;
      const tab = TABS.includes(mapped) ? mapped : fallback.tab;
      return { tab, locator: readLocatorFromParams(params) };
    },
    writeToUrl: (value, params) => {
      const resolvedTab = TABS.includes(value.tab) && (value.tab !== "diagnosis" || canDiagnose) ? value.tab : "locator";
      if (resolvedTab !== "locator") {
        params.set("tab", resolvedTab);
        return;
      }
      if (value.locator.q) params.set("q", value.locator.q);
      if (value.locator.page) params.set("page", value.locator.page);
      if (value.locator.code) params.set("code", value.locator.code);
      if (value.locator.kinds) params.set("kinds", value.locator.kinds);
      if (value.locator.grantable) params.set("grantable", value.locator.grantable);
      if (value.locator.unused) params.set("unused", value.locator.unused);
      if (value.locator.historical) params.set("historical", value.locator.historical);
    },
    normalize: normalizePermissionsUrl,
  });
  const activeTab = TABS.includes(urlState.tab) && (urlState.tab !== "diagnosis" || canDiagnose) ? urlState.tab : "locator";
  const setActiveTab = useCallback((next: string) => {
    setUrlState(prev => ({
      tab: next,
      locator: next === "locator" ? prev.locator : { ...prev.locator, code: "", historical: "" },
    }));
  }, [setUrlState]);
  const updateLocator = useCallback((patch: Partial<LocatorFilters>) => {
    setUrlState(prev => ({ ...prev, locator: { ...prev.locator, ...patch } }));
  }, [setUrlState]);
  const [success, setSuccess] = useState("");
  const [event, setEvent] = useState<State["events"][number]>();
  const closeEditor = useCallback(() => { setEditor(undefined); setPreset(undefined); }, []);
  const roleEditorOpen = editor?.kind === "role";
  useEffect(() => {
    const url = new URL(window.location.href);
    const currentView = url.searchParams.get("view");
    if (roleEditorOpen) {
      if (currentView !== "role-config") {
        url.searchParams.set("view", "role-config");
        window.history.replaceState(window.history.state, "", `${url.pathname}${url.search}${url.hash}`);
      }
      window.dispatchEvent(new Event(PERMISSION_VIEW_CHANGED_EVENT));
    } else if (currentView === "role-config") {
      url.searchParams.delete("view");
      window.history.replaceState(window.history.state, "", `${url.pathname}${url.search}${url.hash}`);
      window.dispatchEvent(new Event(PERMISSION_VIEW_CHANGED_EVENT));
    }
    return () => {
      const leaveUrl = new URL(window.location.href);
      if (leaveUrl.searchParams.get("view") === "role-config") {
        leaveUrl.searchParams.delete("view");
        window.history.replaceState(window.history.state, "", `${leaveUrl.pathname}${leaveUrl.search}${leaveUrl.hash}`);
        window.dispatchEvent(new Event(PERMISSION_VIEW_CHANGED_EVENT));
      }
    };
  }, [roleEditorOpen]);
  useEffect(() => {
    const onPopState = () => {
      if (new URLSearchParams(window.location.search).get("view") !== "role-config") {
        setEditor(prev => (prev?.kind === "role" ? undefined : prev));
        setPreset(undefined);
      }
    };
    window.addEventListener("popstate", onPopState);
    return () => window.removeEventListener("popstate", onPopState);
  }, []);
  if (editor && !canManage) closeEditor();
  if (adding && !canManage) setAdding(undefined);
  if (deletion && !canManage) setDeletion(undefined);
  const data = state.data;
  const create = (kind: Change["kind"]): Change => ({ kind, reason: "", name: "", description: "", include_descendants: false, is_active: true, permission_codes: [], scopes: [], target_type: "person", effect: "allow" });
  const roleDraft = (row: State["roles"][number]): Change => ({ ...create("role"), id: row.id, name: row.name, description: row.description, is_active: row.is_active, permission_codes: row.permission_codes });
  const openPreset = (initial: Change, next: Partial<Change>) => { setPreset(next); setEditor(initial); };
  // Same default the editors already use for a newly ticked permission; reviewed in the editor and preview.
  const scopeFor = (permission: CatalogPermission): Scope => defaultScopeInput(permission);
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
  const editRole = (row: State["roles"][number], copy = false) => setEditor({ ...roleDraft(row), id: copy ? null : row.id, name: copy ? buildCopiedRoleName(row.name) : row.name, permission_codes: copy ? row.permission_codes.filter((code) => { const definition = data?.catalog.find((item) => item.code === code); return definition && !permissionIsReadOnly(definition); }) : row.permission_codes });
  return <MenuPagesContext.Provider value={data?.menu_pages ?? NO_PAGES}><EntityListPage title="权限管理" showHeader={false} className="erp-sticky-list" stickyLayers={permissionLayers}>
    {success && <Alert type="success" showIcon title={success} closable onClose={() => setSuccess("")} style={{ marginBottom: 16 }} />}
    {!data ? <ResourceState error={state.error} reload={state.reload} /> : <div className="permission-tabs-shell" hidden={editor?.kind === "role"}><Tabs activeKey={activeTab} onChange={setActiveTab} items={[
      { key: "locator", label: "找权限", children: <PermissionLocator data={data} canManage={canManage} legacy={permissionsMode === "LEGACY"} actions={locatorActions} filters={urlState.locator} onFiltersChange={updateLocator} suspended={editor?.kind === "role"} /> },
      { key: "roles", label: "角色管理", children: <RoleWorkspace data={data} canManage={canManage} onCreate={() => setEditor(create("role"))} onEditRole={editRole} onToggle={row => setEditor({ ...roleDraft(row), is_active: !row.is_active })} onEditBinding={setEditor} onDeleteBinding={setDeletion} onEvent={setEvent} onHistory={() => setActiveTab("events")} /> },
      { key: "bindings", label: "授权管理", children: <>
        <AuthorizationBindings
          data={data}
          canManage={canManage}
          onEdit={setEditor}
          onDelete={setDeletion}
          actions={canManage && <Button type="primary" onClick={() => setEditor(create("binding"))}>新增授权</Button>}
        />
        <Space orientation="vertical" style={{ width: "100%", marginTop: 12 }}>
          {canManage && <Collapse items={[{ key: "advanced", label: "高级：人员例外", children: <Button onClick={() => setEditor(create("exception"))}>人员额外授予 / 禁止</Button> }]} />}
          <Collapse items={[{ key: "legacy", label: "兼容授权（只读）", children: <AuthorizationHistory kind="legacy" /> }]} />
        </Space>
      </> },
      { key: "people", label: "人员权限查询", children: <PersonQuery data={data} legacy={permissionsMode === "LEGACY"} /> },
      ...(canDiagnose ? [{ key: "diagnosis", label: "操作诊断", children: <OperationDiagnosis knownPeople={data.people} navigate={navigate} locate={{ codes: new Set(data.catalog.map(item => item.code)), open: code => setUrlState(prev => ({ tab: "locator", locator: { ...prev.locator, code } })) }} /> }] : []),
      { key: "events", label: "变更记录", children: <AuthorizationHistory kind="events" onEvent={setEvent} /> },
      { key: "archives", label: "已删除授权", children: <><Alert type="info" showIcon title="已删除授权永久归档，仅供查看，不支持恢复或修改。" /><AuthorizationHistory kind="archives" onEvent={setEvent} /></> },
    ]} /></div>}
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
