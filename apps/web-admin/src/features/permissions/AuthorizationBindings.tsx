import { useRef, useState } from "react";
import { useStickyStack } from "@mmos/ui";
import { Button, Input, Select, Space, Table, Tabs, Typography } from "antd";
import { EnumTag } from "../../shared/presentation/EnumTag";
import { formatDateTime } from "../../shared/presentation/dateTime";
import { scopeLabels, type Change, type State } from "./api";

const bindingLayers = [":scope > .ant-tabs", ":scope > .authorization-filters"];

type Record = State["bindings"][number];
type Group = { key: string; first: Record; rows: Record[] };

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

export function AuthorizationBindings({ data, canManage, onEdit, onDelete }: {
  data: State; canManage: boolean; onEdit: (record: Change) => void; onDelete: (record: Record) => void;
}) {
  const list = useRef<HTMLDivElement>(null);
  useStickyStack(list, bindingLayers);
  const [source, setSource] = useState("current");
  const [search, setSearch] = useState("");
  const [activeFilter, setActiveFilter] = useState<boolean>();
  const [expanded, setExpanded] = useState<React.Key[]>([]);
  const records = [...data.bindings, ...data.exceptions];
  const legacyCount = records.filter(row => row.is_legacy_source).length;
  const target = (row: Record) => [
    row.department_id == null ? null : data.departments.find(item => item.id === row.department_id)?.name ?? `部门 #${row.department_id}`,
    row.position_id == null ? null : data.positions.find(item => item.id === row.position_id)?.name ?? `职位 #${row.position_id}`,
    row.person_id == null ? null : data.people.find(item => item.id === row.person_id)?.name ?? `人员 #${row.person_id}`,
  ].filter(Boolean).join(" / ") || "名称未维护";
  const role = (row: Record) => row.kind === "exception"
    ? row.effect === "deny" ? "人员明确禁止" : "人员额外授予"
    : data.roles.find(item => item.id === row.role_id)?.name ?? `角色 #${row.role_id}`;
  const rows = records.filter(row => Boolean(row.is_legacy_source) === (source === "legacy")
    && (activeFilter === undefined || row.is_active === activeFilter)
    && `${target(row)} ${role(row)}`.includes(search.trim()));
  const details = (group: Group) => <Table<Record> size="small" pagination={false}
    rowKey={row => `${row.kind}-${row.id}`} dataSource={group.rows} scroll={{ x: 850 }} columns={[
      { title: "记录编号", render: (_, row) => `#${row.id}` },
      { title: "逐操作范围", render: (_, row) => row.scopes?.map((scope, index) => <div key={`${scope.permission_code}-${index}`}>
        {data.catalog.find(item => item.code === scope.permission_code)?.name ?? scope.permission_code}：{scopeLabels[scope.scope] ?? scope.scope}
        {scope.department_ids?.map(id => ` · ${data.departments.find(item => item.id === id)?.name ?? `部门 #${id}`}`)}
        {scope.person_ids?.map(id => ` · ${data.people.find(item => item.id === id)?.name ?? `人员 #${id}`}`)}
      </div>) },
      { title: "有效期", render: (_, row) => `${row.valid_from ? formatDateTime(row.valid_from) : "立即"} — ${row.valid_until ? formatDateTime(row.valid_until) : "长期"}` },
      { title: "状态", render: (_, row) => <EnumTag domain="permissionConfig" value={row.is_active ? "ACTIVE" : "INACTIVE"} /> },
      { title: "变更原因", dataIndex: "reason" },
      { title: "操作", render: (_, row) => row.is_legacy_source
        ? <Typography.Text type="secondary">历史来源只读</Typography.Text>
        : canManage ? <Space wrap><Button onClick={() => onEdit(row)}>管理授权</Button><Button danger onClick={() => onDelete(row)}>删除授权</Button></Space> : "只读" },
    ]} />;

  return <div ref={list}>
    <Tabs activeKey={source} onChange={key => { setSource(key); setExpanded([]); }} items={[
      { key: "current", label: `当前授权配置（${records.length - legacyCount}）` },
      { key: "legacy", label: `历史迁移来源（${legacyCount}）` },
    ]} />
    <Space wrap className="authorization-filters" style={{ width: "100%", marginBlock: 16 }}>
      <Input.Search aria-label="搜索授权对象或角色" placeholder="搜索部门、职位、人员或角色" value={search}
        onChange={e => { setSearch(e.target.value); setExpanded([]); }} />
      <Select aria-label="筛选授权状态" placeholder="全部状态" allowClear style={{ width: 150 }} value={activeFilter}
        onChange={value => { setActiveFilter(value); setExpanded([]); }}
        options={[{ value: true, label: "启用配置" }, { value: false, label: "停用配置" }]} />
    </Space>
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
