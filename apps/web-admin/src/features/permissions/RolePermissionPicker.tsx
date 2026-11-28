import { FinanceFieldMatrix } from "./FinanceFieldMatrix";
import { permissionIsReadOnly } from "./permissionAvailability";
import { useState } from "react";
import { Button, Checkbox, Input, Modal, Space, Table, Tag, Typography } from "antd";
import type { CatalogPermission } from "./permissionCatalog";
import { groupByPage, matchPermission, menuSections, permissionLocation, searchTerms, useMenuPages } from "./permissionLocator";
import { PermissionDescription, PermissionStatus } from "./PermissionGroups";
import "./roleWorkspace.css";

type Filter = { section?: string; page?: string };

export function RolePermissionPicker({ permissions, selectedCodes, onChange }: { permissions: CatalogPermission[]; selectedCodes: string[]; onChange: (codes: string[]) => void }) {
  const [open, setOpen] = useState(false);
  const [pending, setPending] = useState<string[]>([]);
  const [search, setSearch] = useState("");
  const [filter, setFilter] = useState<Filter>({});
  const { menuPages, pages } = useMenuPages();
  const groups = groupByPage(permissions, menuPages);
  const sections = menuSections(groups);
  const terms = searchTerms(search);
  const groupOf = new Map(groups.flatMap(group => group.rows.map(row => [row.code, group] as const)));
  const inFilter = (row: CatalogPermission) => {
    const group = groupOf.get(row.code);
    return (!filter.section || group?.section === filter.section) && (!filter.page || group?.key === filter.page);
  };
  const rows = groups.flatMap(group => group.rows).filter(row => inFilter(row) && matchPermission(row, terms, pages));
  const selectable = rows.filter(row => !permissionIsReadOnly(row));
  const toggle = (codes: string[], checked: boolean) => setPending(value => checked ? [...new Set([...value, ...codes])] : value.filter(code => !codes.includes(code)));
  const navButton = (key: string, label: string, active: boolean, next: Filter, indent = false) =>
    <Button key={key} type={active ? "primary" : "text"} className={indent ? "role-permission-page" : undefined} onClick={() => setFilter(next)}>{label}</Button>;
  return <><Button onClick={() => { setPending([...selectedCodes]); setSearch(""); setFilter({}); setOpen(true); }}>添加权限</Button>
    {open && <Modal aria-labelledby="role-picker-title" title={<span id="role-picker-title">添加角色权限</span>} open width={1200} style={{ maxWidth: "calc(100vw - 32px)" }} styles={{ body: { maxHeight: "65vh", overflowY: "auto", minWidth: 0 } }} onCancel={() => setOpen(false)} footer={<Space><Typography.Text>已选择 {pending.length} 项</Typography.Text><Button aria-label="取消" onClick={() => setOpen(false)}>取消</Button><Button type="primary" onClick={() => { onChange(pending); setOpen(false); }}>加入待保存配置</Button></Space>}>
      <Input type="search" aria-label="搜索权限" placeholder="搜索权限名称、菜单页面、说明或代码，多个关键词用空格分隔" value={search} onChange={event => setSearch(event.target.value)} allowClear />
      <div className="role-permission-picker">
        <nav aria-label="菜单位置">
          {navButton("all", "全部", !filter.section, {})}
          {sections.map(section => <div key={section.name} style={{ display: "contents" }}>
            {navButton(section.name, section.name, filter.section === section.name && !filter.page, { section: section.name })}
            {filter.section === section.name && section.pages.length > 1 && section.pages.map(group =>
              navButton(group.key, group.page?.menu_path.slice(1).join(" › ") || group.name, filter.page === group.key, { section: section.name, page: group.key }, true))}
          </div>)}
        </nav>
        <div className="role-permission-picker-table"><FinanceFieldMatrix searchTerm={search} permissions={rows} selectedCodes={pending} onChange={setPending} />{rows.some(row => !row.finance_field) && <Table rowKey="code" size="small" dataSource={rows.filter(row => !row.finance_field)} pagination={{ pageSize: 10, showSizeChanger: false }} scroll={{ x: 640 }} columns={[
          { title: <Checkbox aria-label="选择当前筛选结果" disabled={!selectable.length} checked={!!selectable.length && selectable.every(row => pending.includes(row.code))} indeterminate={selectable.some(row => pending.includes(row.code)) && !selectable.every(row => pending.includes(row.code))} onChange={event => toggle(selectable.map(row => row.code), event.target.checked)} />, render: (_, row) => <Checkbox aria-label={row.name} disabled={permissionIsReadOnly(row)} checked={pending.includes(row.code)} onChange={event => toggle([row.code], event.target.checked)} />, width: 44 },
          { title: "权限名称与用途", render: (_, row) => <><Typography.Text strong>{row.name}</Typography.Text>{row.kind_label && <Tag style={{ marginInlineStart: 8 }}>{row.kind_label}</Tag>}<PermissionDescription permission={row} /></> },
          ...(pages.size ? [{ title: "所在位置", width: 180, render: (_: unknown, row: CatalogPermission) => { const location = permissionLocation(row, pages); return <>{location.name}{location.area && <Typography.Paragraph type="secondary" style={{ margin: 0, fontSize: 12 }}>{location.area}</Typography.Paragraph>}</>; } }] : []),
          { title: "接入状态", render: (_, row) => <PermissionStatus permission={row} />, width: 140 },
        ]} />}</div>
      </div>
    </Modal>}</>;
}
