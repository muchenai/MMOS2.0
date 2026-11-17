import { FinanceFieldMatrix } from "./FinanceFieldMatrix";
import { permissionIsReadOnly } from "./permissionAvailability";
import { useState } from "react";
import { Button, Checkbox, Input, Modal, Space, Table, Typography } from "antd";
import { permissionCategories, permissionInfo, type CatalogPermission } from "./permissionCatalog";
import { PermissionDescription, PermissionStatus } from "./PermissionGroups";
import "./roleWorkspace.css";

export function RolePermissionPicker({ permissions, selectedCodes, onChange }: { permissions: CatalogPermission[]; selectedCodes: string[]; onChange: (codes: string[]) => void }) {
  const [open, setOpen] = useState(false);
  const [pending, setPending] = useState<string[]>([]);
  const [search, setSearch] = useState("");
  const [category, setCategory] = useState("all");
  const rows = permissions.filter(row => (category === "all" || permissionInfo(row).category === category) && `${row.name} ${row.code} ${permissionInfo(row).description}`.toLowerCase().includes(search.trim().toLowerCase()));
  const selectable = rows.filter(row => !permissionIsReadOnly(row));
  const toggle = (codes: string[], checked: boolean) => setPending(value => checked ? [...new Set([...value, ...codes])] : value.filter(code => !codes.includes(code)));
  return <><Button onClick={() => { setPending([...selectedCodes]); setSearch(""); setCategory("all"); setOpen(true); }}>添加权限</Button>
    {open && <Modal aria-labelledby="role-picker-title" title={<span id="role-picker-title">添加角色权限</span>} open width={1200} style={{ maxWidth: "calc(100vw - 32px)" }} styles={{ body: { maxHeight: "65vh", overflowY: "auto", minWidth: 0 } }} onCancel={() => setOpen(false)} footer={<Space><Typography.Text>已选择 {pending.length} 项</Typography.Text><Button aria-label="取消" onClick={() => setOpen(false)}>取消</Button><Button type="primary" onClick={() => { onChange(pending); setOpen(false); }}>加入待保存配置</Button></Space>}>
      <Input type="search" aria-label="搜索权限" placeholder="搜索权限名称、代码或说明" value={search} onChange={event => setSearch(event.target.value)} allowClear />
      <div className="role-permission-picker">
        <nav aria-label="权限分类">{[{ key: "all", name: "全部" }, ...permissionCategories].map(item => <Button key={item.key} type={category === item.key ? "primary" : "text"} onClick={() => setCategory(item.key)}>{item.name}</Button>)}</nav>
        <div className="role-permission-picker-table"><FinanceFieldMatrix searchTerm={search} permissions={rows} selectedCodes={pending} onChange={setPending} />{rows.some(row => !row.finance_field) && <Table rowKey="code" size="small" dataSource={rows.filter(row => !row.finance_field)} pagination={{ pageSize: 10, showSizeChanger: false }} scroll={{ x: 520 }} columns={[
          { title: <Checkbox aria-label="选择当前筛选结果" disabled={!selectable.length} checked={!!selectable.length && selectable.every(row => pending.includes(row.code))} indeterminate={selectable.some(row => pending.includes(row.code)) && !selectable.every(row => pending.includes(row.code))} onChange={event => toggle(selectable.map(row => row.code), event.target.checked)} />, render: (_, row) => <Checkbox aria-label={row.name} disabled={permissionIsReadOnly(row)} checked={pending.includes(row.code)} onChange={event => toggle([row.code], event.target.checked)} />, width: 44 },
          { title: "权限名称与用途", render: (_, row) => <><Typography.Text strong>{row.name}</Typography.Text><PermissionDescription permission={row} /></> },
          { title: "接入状态", render: (_, row) => <PermissionStatus permission={row} />, width: 140 },
        ]} />}</div>
      </div>
    </Modal>}</>;
}
