import { FinanceFieldMatrix } from "./FinanceFieldMatrix";
import { permissionIsReadOnly } from "./permissionAvailability";
import { memo, useCallback, useMemo, useState } from "react";
import { Button, Checkbox, Input, Modal, Space, Table, Tag, Typography } from "antd";
import type { CatalogPermission } from "./permissionCatalog";
import { groupByPage, matchPermission, menuSections, permissionLocation, searchTerms, useMenuPages } from "./permissionLocator";
import { PermissionDescription, PermissionStatus } from "./PermissionGroups";
import "./roleWorkspace.css";

type Filter = { section?: string; page?: string };

export const RolePermissionPicker = memo(function RolePermissionPicker({ permissions, selectedCodes, onChange }: { permissions: CatalogPermission[]; selectedCodes: string[]; onChange: (codes: string[]) => void }) {
  const [open, setOpen] = useState(false);
  const [pending, setPending] = useState<string[]>([]);
  const [search, setSearch] = useState("");
  const [filter, setFilter] = useState<Filter>({});
  const { menuPages, pages } = useMenuPages();
  const visiblePermissions = useMemo(() => permissions.filter(row => !row.deprecated), [permissions]);
  const deprecatedCodes = useMemo(() => new Set(permissions.filter(row => row.deprecated).map(row => row.code)), [permissions]);
  const groups = useMemo(() => groupByPage(visiblePermissions, menuPages), [visiblePermissions, menuPages]);
  const sections = useMemo(() => menuSections(groups), [groups]);
  const terms = useMemo(() => searchTerms(search), [search]);
  const groupOf = useMemo(() => new Map(groups.flatMap(group => group.rows.map(row => [row.code, group] as const))), [groups]);
  const rows = useMemo(
    () => groups.flatMap(group => group.rows).filter(row => {
      const group = groupOf.get(row.code);
      return (!filter.section || group?.section === filter.section)
        && (!filter.page || group?.key === filter.page)
        && matchPermission(row, terms, pages);
    }),
    [groups, groupOf, filter.section, filter.page, terms, pages],
  );
  const allSelectable = useMemo(() => visiblePermissions.filter(row => !permissionIsReadOnly(row)), [visiblePermissions]);
  const selectable = useMemo(() => rows.filter(row => !permissionIsReadOnly(row)), [rows]);
  const nonFinanceRows = useMemo(() => rows.filter(row => !row.finance_field), [rows]);
  const nonFinanceSelectable = useMemo(() => nonFinanceRows.filter(row => !permissionIsReadOnly(row)), [nonFinanceRows]);
  const pendingSet = useMemo(() => new Set(pending), [pending]);
  const isFiltered = Boolean(filter.section || filter.page || terms.length);
  const selectedInFilter = useMemo(() => selectable.filter(row => pendingSet.has(row.code)).length, [selectable, pendingSet]);
  const allSelected = allSelectable.length > 0 && allSelectable.every(row => pendingSet.has(row.code));
  const removableSelected = allSelectable.some(row => pendingSet.has(row.code));
  const hiddenSelectedCount = useMemo(() => pending.filter(code => deprecatedCodes.has(code)).length, [pending, deprecatedCodes]);
  const visibleSelectedCount = pending.length - hiddenSelectedCount;
  const toggle = useCallback((codes: string[], checked: boolean) => {
    const codeSet = new Set(codes);
    setPending(value => checked ? [...new Set([...value, ...codes])] : value.filter(code => !codeSet.has(code)));
  }, []);
  const navButton = (key: string, label: string, active: boolean, next: Filter, indent = false) =>
    <Button key={key} type={active ? "primary" : "text"} className={indent ? "role-permission-page" : undefined} onClick={() => setFilter(next)}>{label}</Button>;
  return <><Button onClick={() => { setPending([...selectedCodes]); setSearch(""); setFilter({}); setOpen(true); }}>添加权限</Button>
    {open && <Modal aria-labelledby="role-picker-title" title={<span id="role-picker-title">添加角色权限</span>} open width={1200} style={{ maxWidth: "calc(100vw - 32px)" }} styles={{ body: { maxHeight: "65vh", overflowY: "auto", minWidth: 0 } }} onCancel={() => setOpen(false)} footer={<Space><Typography.Text>已选择 {visibleSelectedCount} 项{hiddenSelectedCount > 0 ? `（另保留 ${hiddenSelectedCount} 项历史权限）` : ""}</Typography.Text><Button aria-label="取消" onClick={() => setOpen(false)}>取消</Button><Button type="primary" onClick={() => { onChange(pending); setOpen(false); }}>加入待保存配置</Button></Space>}>
      <Input type="search" aria-label="搜索权限" placeholder="搜索权限名称、菜单页面、说明或代码，多个关键词用空格分隔" value={search} onChange={event => setSearch(event.target.value)} allowClear />
      <div className="role-picker-bulk-bar">
        <Checkbox
          aria-label="选择当前筛选结果"
          disabled={!selectable.length}
          checked={selectable.length > 0 && selectedInFilter === selectable.length}
          indeterminate={selectedInFilter > 0 && selectedInFilter < selectable.length}
          onChange={event => toggle(selectable.map(row => row.code), event.target.checked)}
        >
          {isFiltered ? `全选当前筛选结果（已选 ${selectedInFilter} / ${selectable.length}）` : `全选全部可授予权限（已选 ${selectedInFilter} / ${selectable.length}）`}
        </Checkbox>
        <Space wrap size="small">
          {isFiltered && <Button size="small" disabled={!allSelectable.length || allSelected} onClick={() => toggle(allSelectable.map(row => row.code), true)}>一键全选全部权限</Button>}
          <Button size="small" disabled={!removableSelected} onClick={() => toggle(allSelectable.map(row => row.code), false)}>清空已选</Button>
        </Space>
      </div>
      <div className="role-permission-picker">
        <nav aria-label="菜单位置">
          {navButton("all", "全部", !filter.section, {})}
          {sections.map(section => <div key={section.name} style={{ display: "contents" }}>
            {navButton(section.name, section.name, filter.section === section.name && !filter.page, { section: section.name })}
            {filter.section === section.name && section.pages.length > 1 && section.pages.map(group =>
              navButton(group.key, group.page?.menu_path.slice(1).join(" › ") || group.name, filter.page === group.key, { section: section.name, page: group.key }, true))}
          </div>)}
        </nav>
        <div className="role-permission-picker-table"><FinanceFieldMatrix searchTerm={search} permissions={rows} selectedCodes={pending} bulkSelect onChange={setPending} />{nonFinanceRows.length > 0 && <Table rowKey="code" size="small" dataSource={nonFinanceRows} pagination={{ pageSize: 10, showSizeChanger: false }} scroll={{ x: 640 }} columns={[
          { title: <Checkbox aria-label="选择当前常规权限" disabled={!nonFinanceSelectable.length} checked={nonFinanceSelectable.length > 0 && nonFinanceSelectable.every(row => pendingSet.has(row.code))} indeterminate={nonFinanceSelectable.some(row => pendingSet.has(row.code)) && !nonFinanceSelectable.every(row => pendingSet.has(row.code))} onChange={event => toggle(nonFinanceSelectable.map(row => row.code), event.target.checked)} />, render: (_, row) => <Checkbox aria-label={row.name} disabled={permissionIsReadOnly(row)} checked={pendingSet.has(row.code)} onChange={event => toggle([row.code], event.target.checked)} />, width: 44 },
          { title: "权限名称与用途", render: (_, row) => <><Typography.Text strong>{row.name}</Typography.Text>{row.high_risk && <Tag color="red" style={{ marginInlineStart: 8 }}>高风险</Tag>}{row.kind_label && <Tag style={{ marginInlineStart: 8 }}>{row.kind_label}</Tag>}<PermissionDescription permission={row} /></> },
          ...(pages.size ? [{ title: "所在位置", width: 180, render: (_: unknown, row: CatalogPermission) => { const location = permissionLocation(row, pages); return <>{location.name}{location.area && <Typography.Paragraph type="secondary" style={{ margin: 0, fontSize: 12 }}>{location.area}</Typography.Paragraph>}</>; } }] : []),
          { title: "接入状态", render: (_, row) => <PermissionStatus permission={row} />, width: 140 },
        ]} />}</div>
      </div>
    </Modal>}</>;
});
