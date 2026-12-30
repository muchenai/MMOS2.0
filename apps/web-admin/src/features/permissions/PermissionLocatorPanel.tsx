import { useMemo, type ReactNode } from "react";
import { Alert, Button, Checkbox, Descriptions, Drawer, Empty, Input, Space, Table, Tag, Tree, Typography } from "antd";
import { scopeLabels, type State } from "./api";
import type { CatalogPermission, MenuPage } from "./permissionCatalog";
import { permissionIsReadOnly } from "./permissionAvailability";
import { PermissionStatus } from "./PermissionGroups";
import {
  BINDING_STATE_LABELS, KIND_ORDER, UNMAPPED_NAME, UNMAPPED_PAGE, bindingTargetLabel, matchPermission, pageName,
  permissionLocation, permissionUsage, searchTerms, sortForLocator, usageCounts, useMenuPages,
  type BindingState, type ExceptionUsage, type PageIndex,
} from "./permissionLocator";
import { useSearchParam } from "./urlState";
import "./permissionLocator.css";

type Binding = State["bindings"][number];
export type LocatorFilters = {
  q: string;
  page: string;
  code: string;
  kinds: string;
  grantable: string;
  unused: string;
  historical: string;
};
export type LocatorActions = {
  addToRole: (permission: CatalogPermission) => void;
  grantException: (permission: CatalogPermission, effect: "allow" | "deny") => void;
  fillScope: (binding: Binding, permission: CatalogPermission) => void;
};

const SECTION = "section:";
const KIND_LABELS: Record<string, string> = { entry: "页面入口", operation: "业务操作", scope_extension: "范围扩展", field: "字段权限", module_gate: "模块门槛", delegation: "项目成员授权上限" };
const BINDING_COLORS: Record<BindingState, string> = { effective: "success", future: "processing", missing_scope: "error", inactive: "default", expired: "default", role_inactive: "warning", legacy: "default" };
const EXCEPTION_STATES: Record<ExceptionUsage["state"], [string, string]> = { effective: ["生效中", "success"], future: ["未到生效时间", "processing"], inactive: ["已停用", "default"], expired: ["已过期", "default"], legacy: ["历史来源 · 只读", "default"] };
const kindLabel = (permission: CatalogPermission) => permission.kind_label || KIND_LABELS[permission.kind ?? "operation"];
const scopesText = (permission: CatalogPermission) => permission.supported_scopes.map(scope => scopeLabels[scope] ?? scope).join("、");
const pagesOf = (permission: CatalogPermission) => [permission.page_key || UNMAPPED_PAGE, ...(permission.also_on_pages ?? [])];
// Real deep link so "open in new tab" and copied links land on the same permission.
const permissionLink = (code: string) => `/permissions?tab=locator&code=${encodeURIComponent(code)}`;

function CodeTag({ code, catalog, onSelect }: { code: string; catalog: ReadonlyMap<string, CatalogPermission>; onSelect: (code: string) => void }) {
  return <Tag className="permission-locator-code" role="button" tabIndex={0} onClick={() => onSelect(code)} onKeyDown={event => { if (event.key === "Enter") onSelect(code); }}>{catalog.get(code)?.name ?? code}</Tag>;
}

function PageSummary({ page, catalog, onSelect }: { page: MenuPage; catalog: ReadonlyMap<string, CatalogPermission>; onSelect: (code: string) => void }) {
  return <section className="permission-locator-page" aria-label="页面入口条件">
    <Typography.Title level={5} style={{ margin: 0 }}>{pageName(page)}{page.route && <Typography.Text type="secondary" style={{ fontSize: 12, marginInlineStart: 8 }}>{page.route}</Typography.Text>}</Typography.Title>
    {page.entry?.length ? <div>
      <Typography.Text type="secondary">满足任一组即可在左侧菜单看到此页面：</Typography.Text>
      <ol>{page.entry.map(group => <li key={group.join("+")}>{group.map((code, index) => <span key={code}>{index > 0 && <Typography.Text type="secondary"> 且 </Typography.Text>}<CodeTag code={code} catalog={catalog} onSelect={onSelect} /></span>)}</li>)}</ol>
    </div> : <Typography.Text type="secondary">此页面不需要单独的入口权限。</Typography.Text>}
    {page.note && <Typography.Paragraph type="secondary" style={{ margin: 0 }}>{page.note}</Typography.Paragraph>}
    <Typography.Paragraph type="secondary" style={{ margin: 0, fontSize: 12 }}>入口条件仅供查找，实际菜单以当前系统运行规则为准。</Typography.Paragraph>
  </section>;
}

function PermissionDetail({ permission, data, pages, catalog, canManage, actions, onSelect }: {
  permission: CatalogPermission; data: State; pages: PageIndex; catalog: ReadonlyMap<string, CatalogPermission>;
  canManage: boolean; actions?: LocatorActions; onSelect: (code: string) => void;
}) {
  const location = permissionLocation(permission, pages);
  const usage = permissionUsage(permission.code, data);
  const editable = canManage && actions && !permissionIsReadOnly(permission);
  const person = (id?: number | null) => data.people.find(row => row.id === id)?.name ?? (id ? `人员 #${id}` : "—");
  const scopeText = (scope?: { scope: string }) => scope ? scopeLabels[scope.scope] ?? scope.scope : "—";
  const missing = usage.bindings.filter(row => row.state === "missing_scope").length;
  const rows: [string, ReactNode][] = [
    ["菜单位置", <>{location.name}{location.area && <Typography.Text type="secondary"> · {location.area}</Typography.Text>}</>],
    ["也用于", location.also.length ? location.also.join("、") : "—"],
    ["用途说明", permission.description || "—"],
    ["可配置数据范围", scopesText(permission)],
    ["范围说明", permission.scope_description || "—"],
    ["前置权限", permission.dependencies?.length ? <Space wrap>{permission.dependencies.map(code => <CodeTag key={code} code={code} catalog={catalog} onSelect={onSelect} />)}</Space> : "无"],
    ["业务条件", permission.conditions?.length ? <ul className="permission-locator-list">{permission.conditions.map(text => <li key={text}>{text}</li>)}</ul> : "—"],
  ];
  return <Space orientation="vertical" size="large" style={{ width: "100%" }}>
    <Space wrap>{permission.high_risk && <Tag color="red">高风险</Tag>}<Tag color="blue">{kindLabel(permission)}</Tag><PermissionStatus permission={permission} /><Typography.Text copyable type="secondary">{permission.code}</Typography.Text></Space>
    {permission.kind === "entry" && <Alert type="info" showIcon title={`这是「${location.name}」的页面入口权限，满足该页面的任一入口条件组后菜单才会显示。`} />}
    <Descriptions size="small" bordered column={1} items={rows.map(([label, children]) => ({ key: label, label, children }))} />
    {editable && <Space wrap aria-label="开通操作">
      <Button type="primary" onClick={() => actions.addToRole(permission)}>加入角色</Button>
      <Button onClick={() => actions.grantException(permission, "allow")}>给某人额外授予</Button>
      <Button danger onClick={() => actions.grantException(permission, "deny")}>明确禁止某人</Button>
    </Space>}
    {canManage && permissionIsReadOnly(permission) && <Alert type="warning" showIcon title="该权限为历史或待接入项，不能新增授权。" />}
    <section aria-label="使用情况">
      <Typography.Title level={5}>使用情况</Typography.Title>
      <Typography.Paragraph type="secondary" style={{ fontSize: 12 }}>按当前配置计算；某人最终能否操作还受组织匹配和明确禁止影响，以「人员权限查询」为准。</Typography.Paragraph>
      <Typography.Text strong>包含此权限的角色（{usage.roles.length}）</Typography.Text>
      <div className="permission-locator-roles">{usage.roles.length ? usage.roles.map(role => <Tag key={role.id} color={role.is_active ? "geekblue" : "default"}>{role.name}{role.is_active ? "" : "（已停用）"}</Tag>) : <Typography.Text type="secondary">尚未被任何角色包含</Typography.Text>}</div>
      {missing > 0 && <Alert type="warning" showIcon style={{ marginBlock: 8 }} title={`有 ${missing} 条授权的角色包含此权限，但未配置此权限的数据范围，对这些授权对象不生效。`} />}
      <Table<typeof usage.bindings[number]> size="small" rowKey={row => row.binding.id ?? `${row.role.id}-${bindingTargetLabel(row.binding, data)}`} pagination={{ pageSize: 8, hideOnSinglePage: true }} dataSource={usage.bindings} locale={{ emptyText: "没有通过角色获得此权限的授权" }} scroll={{ x: 560 }} columns={[
        { title: "授权对象", render: (_, row) => bindingTargetLabel(row.binding, data) },
        { title: "角色", render: (_, row) => row.role.name },
        { title: "此权限范围", render: (_, row) => scopeText(row.scope) },
        { title: "状态", render: (_, row) => <Tag color={BINDING_COLORS[row.state]}>{BINDING_STATE_LABELS[row.state]}</Tag> },
        ...(editable ? [{ title: "操作", render: (_: unknown, row: typeof usage.bindings[number]) => row.state === "missing_scope" ? <Button size="small" onClick={() => actions.fillScope(row.binding, permission)}>补范围</Button> : null }] : []),
      ]} />
      <Typography.Text strong style={{ display: "block", marginTop: 12 }}>人员例外（{usage.exceptions.length}）</Typography.Text>
      <Table<ExceptionUsage> size="small" rowKey={row => `${row.exception.id}-${row.scope.permission_code}`} pagination={{ pageSize: 8, hideOnSinglePage: true }} dataSource={usage.exceptions} locale={{ emptyText: "没有针对此权限的人员例外" }} scroll={{ x: 480 }} columns={[
        { title: "人员", render: (_, row) => person(row.exception.person_id) },
        { title: "类型", render: (_, row) => row.exception.effect === "deny" ? <Tag color="red">明确禁止</Tag> : <Tag color="green">额外授予</Tag> },
        { title: "范围", render: (_, row) => scopeText(row.scope) },
        { title: "状态", render: (_, row) => <Tag color={EXCEPTION_STATES[row.state][1]}>{EXCEPTION_STATES[row.state][0]}</Tag> },
      ]} />
    </section>
  </Space>;
}

export function PermissionLocator({ data, canManage, legacy, actions, filters, onFiltersChange, suspended = false }: {
  data: State; canManage: boolean; legacy?: boolean; actions?: LocatorActions;
  filters?: LocatorFilters; onFiltersChange?: (patch: Partial<LocatorFilters>) => void; suspended?: boolean;
}) {
  const { menuPages, pages } = useMenuPages();
  const [urlQuery, setUrlQuery] = useSearchParam("q");
  const [urlPageFilter, setUrlPageFilter] = useSearchParam("page");
  const [urlCode, setUrlCode] = useSearchParam("code");
  const [urlKinds, setUrlKinds] = useSearchParam("kinds");
  const [urlOnlyGrantable, setUrlOnlyGrantable] = useSearchParam("grantable");
  const [urlOnlyUnused, setUrlOnlyUnused] = useSearchParam("unused");
  const [urlShowHistorical, setUrlShowHistorical] = useSearchParam("historical");
  const controlled = filters !== undefined && onFiltersChange !== undefined;
  const query = controlled ? filters.q : urlQuery;
  const pageFilter = controlled ? filters.page : urlPageFilter;
  const code = controlled ? filters.code : urlCode;
  const kinds = controlled ? filters.kinds : urlKinds;
  const onlyGrantable = controlled ? filters.grantable : urlOnlyGrantable;
  const onlyUnused = controlled ? filters.unused : urlOnlyUnused;
  const showHistorical = controlled ? filters.historical : urlShowHistorical;
  const setQuery = (value: string) => (controlled ? onFiltersChange({ q: value }) : setUrlQuery(value));
  const setPageFilter = (value: string) => (controlled ? onFiltersChange({ page: value }) : setUrlPageFilter(value));
  const setCode = (value: string) => (controlled ? onFiltersChange({ code: value }) : setUrlCode(value));
  const setKinds = (value: string) => (controlled ? onFiltersChange({ kinds: value }) : setUrlKinds(value));
  const setOnlyGrantable = (value: string) => (controlled ? onFiltersChange({ grantable: value }) : setUrlOnlyGrantable(value));
  const setOnlyUnused = (value: string) => (controlled ? onFiltersChange({ unused: value }) : setUrlOnlyUnused(value));
  const setShowHistorical = (value: string) => (controlled ? onFiltersChange({ historical: value }) : setUrlShowHistorical(value));
  const catalog = useMemo(() => new Map(data.catalog.map(item => [item.code, item])), [data.catalog]);
  const counts = useMemo(() => usageCounts(data), [data]);
  const selectedKinds = kinds ? kinds.split(",") : [];
  const terms = searchTerms(query);
  const filtered = data.catalog.filter(item => matchPermission(item, terms, pages)
    && (Boolean(showHistorical) || !item.deprecated)
    && (!selectedKinds.length || selectedKinds.includes(item.kind ?? "operation"))
    && (!onlyGrantable || !permissionIsReadOnly(item))
    && (!onlyUnused || !counts.get(item.code)?.roles));
  const inPage = (item: CatalogPermission, key: string) => key.startsWith(SECTION)
    ? pagesOf(item).some(page => (pages.get(page)?.section ?? UNMAPPED_NAME) === key.slice(SECTION.length))
    : pagesOf(item).includes(key);
  const rows = sortForLocator(pageFilter ? filtered.filter(item => inPage(item, pageFilter)) : filtered, pages);
  const sections = [...new Set([...menuPages.map(page => page.section), UNMAPPED_NAME])];
  const tree = sections.flatMap(section => {
    const sectionPages = section === UNMAPPED_NAME ? [] : menuPages.filter(page => page.section === section);
    const children = sectionPages.flatMap(page => {
      const count = filtered.filter(item => pagesOf(item).includes(page.key)).length;
      return count || pageFilter === page.key ? [{ key: page.key, title: `${page.menu_path.slice(1).join(" › ") || page.menu_path[0]}（${count}）` }] : [];
    });
    const count = filtered.filter(item => inPage(item, `${SECTION}${section}`)).length;
    const isSelected = pageFilter === `${SECTION}${section}` || sectionPages.some(page => page.key === pageFilter);
    if (!count && !isSelected) return [];
    // A single-page section (工作台, 客户管理) selects that page directly.
    if (sectionPages.length === 1 && children.length === 1) return [{ key: sectionPages[0].key, title: `${section}（${count}）` }];
    return [{ key: `${SECTION}${section}`, title: `${section}（${count}）`, children }];
  });
  const selected = code ? catalog.get(code) : undefined;
  const selectedPage = pageFilter && !pageFilter.startsWith(SECTION) ? pages.get(pageFilter) : undefined;
  const toggleKind = (kind: string, checked: boolean) => setKinds((checked ? [...selectedKinds, kind] : selectedKinds.filter(item => item !== kind)).join(","));
  return <div className="permission-locator-root">
    {legacy && <Alert type="warning" showIcon title="当前使用兼容授权，以下为细粒度配置，不代表运行时实际判定。" style={{ marginBottom: 12 }} />}
    <div className="permission-locator-filters">
      <Input type="search" allowClear aria-label="找权限" placeholder="输入页面、按钮或业务名称找权限，如「银行 余额」；多个关键词用空格分隔" value={query} onChange={event => setQuery(event.target.value)} />
      <Space wrap size={4} aria-label="按类型筛选">
        {KIND_ORDER.map(kind => <Tag.CheckableTag key={kind} checked={selectedKinds.includes(kind)} onChange={checked => toggleKind(kind, checked)}>{KIND_LABELS[kind]}</Tag.CheckableTag>)}
      </Space>
      <Space wrap>
        <Checkbox checked={Boolean(onlyGrantable)} onChange={event => setOnlyGrantable(event.target.checked ? "1" : "")}>仅可新增授权</Checkbox>
        <Checkbox checked={Boolean(onlyUnused)} onChange={event => setOnlyUnused(event.target.checked ? "1" : "")}>仅未被任何角色包含</Checkbox>
        <Checkbox checked={Boolean(showHistorical)} onChange={event => setShowHistorical(event.target.checked ? "1" : "")}>显示历史权限</Checkbox>
      </Space>
    </div>
    <div className="permission-locator">
      <nav className="permission-locator-tree" aria-label="按菜单查找">
        <Button type={pageFilter ? "text" : "primary"} block onClick={() => setPageFilter("")}>全部菜单（{filtered.length}）</Button>
        <Tree blockNode defaultExpandAll key={tree.map(node => node.key).join()} selectedKeys={pageFilter ? [pageFilter] : []} treeData={tree} onSelect={keys => setPageFilter(String(keys[0] ?? ""))} />
      </nav>
      <div className="permission-locator-main">
        {selectedPage && <PageSummary page={selectedPage} catalog={catalog} onSelect={setCode} />}
        <Typography.Text type="secondary">{terms.length || pageFilter || selectedKinds.length ? `找到 ${rows.length} 项权限` : `共 ${rows.length} 项权限；按菜单或关键词缩小范围`}</Typography.Text>
        {rows.length ? <Table<CatalogPermission> size="small" rowKey="code" dataSource={rows} scroll={{ x: 1120 }}
          pagination={{ pageSize: 20, showSizeChanger: false, hideOnSinglePage: true }}
          onRow={row => ({ onClick: () => setCode(row.code) })} rowClassName={row => row.code === code ? "permission-locator-selected" : ""} columns={[
            { title: "权限", width: 280, render: (_, row) => <><Typography.Link href={permissionLink(row.code)} onClick={event => { event.preventDefault(); event.stopPropagation(); setCode(row.code); }}>{row.name}</Typography.Link>{row.high_risk && <Tag color="red" style={{ marginInlineStart: 8 }}>高风险</Tag>}<div className="permission-locator-key">{row.code}</div></> },
            { title: "类型", width: 120, render: (_, row) => <Tag>{kindLabel(row)}</Tag> },
            { title: "菜单位置", width: 190, render: (_, row) => { const location = permissionLocation(row, pages); return <>{location.name}{location.area && <div className="permission-locator-key">{location.area}</div>}{!!location.also.length && <div className="permission-locator-key">也用于 {location.also.length} 个页面</div>}</>; } },
            { title: "可配置范围", width: 170, render: (_, row) => scopesText(row) },
            { title: "被引用", width: 210, render: (_, row) => { const value = counts.get(row.code); return value?.roles || value?.exceptions ? <span className="permission-locator-usage">{value.roles} 角色 · {value.bindings} 授权 · {value.exceptions} 例外</span> : <Tag color="warning">未被角色包含</Tag>; } },
            { title: "状态", width: 150, render: (_, row) => <PermissionStatus permission={row} /> },
          ]} /> : <Empty description="没有匹配的权限，换个关键词或清除筛选试试" />}
      </div>
    </div>
    <Drawer open={Boolean(selected) && !suspended} size={Math.min(640, window.innerWidth)} title={selected?.name} onClose={() => setCode("")} destroyOnHidden>
      {selected && <PermissionDetail key={selected.code} permission={selected} data={data} pages={pages} catalog={catalog} canManage={canManage} actions={actions} onSelect={setCode} />}
    </Drawer>
  </div>;
}
