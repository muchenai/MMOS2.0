import { useMemo, useRef, useState, type ReactNode } from "react";
import { useStickyStack } from "@mmos/ui";
import { Button, Select, Space, Table, Tabs, Typography } from "antd";
import { ControlledSearchInput } from "../../shared/navigation/ControlledSearchInput";
import { usePersistedState } from "../../shared/navigation/usePersistedState";
import { EnumTag } from "../../shared/presentation/EnumTag";
import { formatDateTime } from "../../shared/presentation/dateTime";
import { scopeLabels, type Change, type State } from "./api";
import { bindingTargetLabel } from "./permissionLocator";

const bindingLayers = [":scope > .ant-tabs", ":scope > .authorization-filters"];

type Record = State["bindings"][number];
type Group = { key: string; first: Record; rows: Record[] };
type BindingsViewState = {
  source: "current" | "legacy";
  search: string;
  activeFilter?: boolean;
};
const INITIAL_BINDINGS_STATE: BindingsViewState = { source: "current", search: "", activeFilter: undefined };

function normalizeBindingsState(raw: unknown, fallback: BindingsViewState): BindingsViewState {
  if (!raw || typeof raw !== "object") return fallback;
  const candidate = raw as { [key: string]: unknown };
  return {
    source: candidate.source === "legacy" ? "legacy" : "current",
    search: typeof candidate.search === "string" ? candidate.search : fallback.search,
    activeFilter: typeof candidate.activeFilter === "boolean" ? candidate.activeFilter : undefined,
  };
}

function groupRecords(rows: Record[]): Group[] {
  const groups = new Map<string, Group>();
  for (const row of rows) {
    // Group by stable identity, never by a display name. Individual scopes,
    // validity periods and enabled flags remain on the original records.
    const key = JSON.stringify([row.kind, row.target_type, row.department_id,
      row.position_id, row.person_id, row.role_id, row.include_descendants,
      row.kind === "exception" ? row.effect : null, Boolean(row.is_legacy_source)]);
    const group = groups.get(key);
    if (group) group.rows.push(row);
    else groups.set(key, { key, first: row, rows: [row] });
  }
  return [...groups.values()];
}

export function AuthorizationBindings({ data, canManage, onEdit, onDelete, persist = true, actions }: {
  data: State; canManage: boolean; onEdit: (record: Change) => void; onDelete: (record: Record) => void; persist?: boolean; actions?: ReactNode;
}) {
  const list = useRef<HTMLDivElement>(null);
  useStickyStack(list, bindingLayers);
  const [bindingState, setBindingState] = usePersistedState<BindingsViewState>(
    "system.permissions.bindings",
    INITIAL_BINDINGS_STATE,
    { normalize: normalizeBindingsState, enabled: persist },
  );
  const { source, search, activeFilter } = bindingState;
  const [expanded, setExpanded] = useState<React.Key[]>([]);
  const catalogNameByCode = useMemo(() => new Map(data.catalog.map(item => [item.code, item.name])), [data.catalog]);
  const departmentNameById = useMemo(() => new Map(data.departments.map(item => [item.id, item.name])), [data.departments]);
  const personNameById = useMemo(() => new Map(data.people.map(item => [item.id, item.name])), [data.people]);
  const roleNameById = useMemo(() => new Map(data.roles.map(item => [item.id, item.name])), [data.roles]);
  const records = useMemo(() => [...data.bindings, ...data.exceptions], [data.bindings, data.exceptions]);
  const legacyCount = useMemo(() => records.filter(row => row.is_legacy_source).length, [records]);
  const target = (row: Record) => bindingTargetLabel(row, data);
  const role = (row: Record) => row.kind === "exception"
    ? row.effect === "deny" ? "人员明确禁止" : "人员额外授予"
    : roleNameById.get(row.role_id ?? -1) ?? `角色 #${row.role_id}`;
  const searchTerm = search.trim().toLowerCase();
  const rows = records.filter(row => Boolean(row.is_legacy_source) === (source === "legacy")
    && (activeFilter === undefined || row.is_active === activeFilter)
    && (!searchTerm || `${target(row)} ${role(row)}`.toLowerCase().includes(searchTerm)));
  const details = (group: Group) => <Table<Record> size="small" pagination={false}
    rowKey={row => `${row.kind}-${row.id}`} dataSource={group.rows} scroll={{ x: 850 }} columns={[
      { title: "记录编号", render: (_, row) => `#${row.id}` },
      { title: "逐操作范围", render: (_, row) => row.scopes?.map((scope, index) => <div key={`${scope.permission_code}-${index}`}>
        {catalogNameByCode.get(scope.permission_code) ?? scope.permission_code}：{scopeLabels[scope.scope] ?? scope.scope}
        {scope.department_ids?.map(id => ` · ${departmentNameById.get(id) ?? `部门 #${id}`}`)}
        {scope.person_ids?.map(id => ` · ${personNameById.get(id) ?? `人员 #${id}`}`)}
      </div>) },
      { title: "有效期", render: (_, row) => `${row.valid_from ? formatDateTime(row.valid_from) : "立即"} — ${row.valid_until ? formatDateTime(row.valid_until) : "长期"}` },
      { title: "状态", render: (_, row) => <EnumTag domain="permissionConfig" value={row.is_active ? "ACTIVE" : "INACTIVE"} /> },
      { title: "变更原因", dataIndex: "reason" },
      { title: "操作", render: (_, row) => row.is_legacy_source
        ? <Typography.Text type="secondary">历史来源只读</Typography.Text>
        : canManage ? <Space wrap><Button onClick={() => onEdit(row)}>管理授权</Button><Button danger onClick={() => onDelete(row)}>删除授权</Button></Space> : "只读" },
    ]} />;

  const changeSearch = (value: string) => {
    setBindingState(prev => ({ ...prev, search: value }));
    setExpanded([]);
  };
  const hasActiveFilters = search !== "" || activeFilter !== undefined;

  return <div ref={list}>
    <Tabs activeKey={source} onChange={key => { setBindingState(prev => ({ ...prev, source: key === "legacy" ? "legacy" : "current" })); setExpanded([]); }} items={[
      { key: "current", label: `当前授权配置（${records.length - legacyCount}）` },
      { key: "legacy", label: `历史迁移来源（${legacyCount}）` },
    ]} />
    <div className="authorization-filters">
      <Space wrap>
        <ControlledSearchInput aria-label="搜索授权对象或角色" placeholder="搜索部门、职位、人员或角色" style={{ width: 300, maxWidth: "100%" }} value={search}
          onDraftChange={changeSearch} onSearch={changeSearch} />
        <Select id="authorization-binding-status" aria-label="筛选授权状态" placeholder="全部状态" allowClear style={{ width: 150 }} value={activeFilter}
          onChange={value => { setBindingState(prev => ({ ...prev, activeFilter: value })); setExpanded([]); }}
          options={[{ value: true, label: "启用配置" }, { value: false, label: "停用配置" }]} />
        {hasActiveFilters && <Button onClick={() => { setBindingState(prev => ({ ...prev, search: "", activeFilter: undefined })); setExpanded([]); }}>清除条件</Button>}
      </Space>
      {actions && <Space wrap>{actions}</Space>}
    </div>
    <Table<Group> sticky rowKey="key" dataSource={groupRecords(rows)} scroll={{ x: 700 }}
      locale={{ emptyText: "暂无符合条件的授权" }}
      expandable={{ columnWidth: 80, expandedRowKeys: expanded, onExpandedRowsChange: keys => setExpanded([...keys]),
        expandedRowRender: details,
        expandIcon: ({ expanded: open, onExpand, record }) => <Button type="text" aria-expanded={open}
          aria-label={`${open ? "收起" : "展开"}授权明细：${target(record.first)} · ${role(record.first)} · ${record.first.include_descendants ? "包含下级" : "不含下级"}`}
          onClick={event => onExpand(record, event)}>{open ? "收起" : "展开"}</Button>,
      }} columns={[
        { title: "授权对象", render: (_, group) => target(group.first) },
        { title: "角色 / 来源", render: (_, group) => role(group.first) },
        { title: "包含下级成员", render: (_, group) => group.first.include_descendants ? "是" : "否" },
        { title: "授权记录", render: (_, group) => `${group.rows.length} 条记录` },
        { title: "配置状态", render: (_, group) => `启用 ${group.rows.filter(row => row.is_active).length} / 停用 ${group.rows.filter(row => !row.is_active).length}` },
      ]} />
  </div>;
}
