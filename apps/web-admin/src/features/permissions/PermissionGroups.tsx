import { permissionIsReadOnly } from "./permissionAvailability";
import { useRef, useState, type ReactNode } from "react";
import { useStickyStack } from "@mmos/ui";
import { Checkbox, Collapse, Empty, Input, Space, Table, Tag, Typography } from "antd";
import { integrationLabel, permissionCategories, permissionInfo, type CatalogPermission } from "./permissionCatalog";
import { scopeLabels } from "./api";

export function PermissionDescription({ permission }: { permission: CatalogPermission }) {
  return <div style={{ maxWidth: 440 }}>
    <Typography.Paragraph type="secondary" style={{ margin: "4px 0", fontSize: 12 }}>{permissionInfo(permission).description}</Typography.Paragraph>
    {permission.scope_description && <Typography.Paragraph type="secondary" style={{ margin: "4px 0", fontSize: 12 }}>{permission.scope_description}</Typography.Paragraph>}
    {!!permission.dependency_names?.length && <Typography.Paragraph type="secondary" style={{ margin: "4px 0", fontSize: 12 }}>前置权限：{permission.dependency_names.join("、")}</Typography.Paragraph>}
    {permission.conditions?.map(condition => <div key={condition} style={{ fontSize: 12 }}>{condition}</div>)}
    <Typography.Text type="secondary" style={{ fontSize: 12, overflowWrap: "anywhere" }}>{permission.code}</Typography.Text>
  </div>;
}

export function PermissionStatus({ permission }: { permission: CatalogPermission }) {
  return <Tag color={permission.deprecated ? "default" : permission.integration_status === "integrated" ? "green" : "orange"}>{permission.deprecated ? "历史权限 · 只读" : permission.integration_status === "pending" ? "待接入 · 不可新增授权" : integrationLabel(permission.integration_status)}</Tag>;
}

export function PermissionGroups({ permissions, selectedCodes, onSelectGroup, children }: {
  permissions: CatalogPermission[];
  selectedCodes?: string[];
  onSelectGroup?: (codes: string[], checked: boolean) => void;
  children: (rows: CatalogPermission[]) => ReactNode;
}) {
  const [search, setSearch] = useState("");
  const term = search.trim().toLocaleLowerCase();
  const groups = permissionCategories.map((category) => ({ ...category, rows: permissions.filter((permission) => {
    const info = permissionInfo(permission);
    return info.category === category.key && `${category.name} ${permission.name} ${permission.code} ${info.description}`.toLocaleLowerCase().includes(term);
  }) })).filter((group) => group.rows.length);
  return <Space orientation="vertical" style={{ width: "100%", minWidth: 0 }}>
    <Input type="search" aria-label="搜索权限" placeholder="搜索权限名称、业务分类或权限代码" allowClear value={search} onChange={(event) => setSearch(event.target.value)} />
    <Typography.Text type="secondary">
      共 {permissions.length} 项权限{selectedCodes ? `，已选 ${permissions.filter((item) => selectedCodes.includes(item.code)).length} 项` : ""}
      {term ? `；匹配 ${groups.reduce((count, group) => count + group.rows.length, 0)} 项，分类选择仅作用于筛选结果` : ""}
    </Typography.Text>
    {groups.length ? <Collapse defaultActiveKey={permissionCategories.map((item) => item.key)} items={groups.map((group) => {
      const selectable = group.rows.filter((item) => !permissionIsReadOnly(item));
      const selected = selectable.filter((item) => selectedCodes?.includes(item.code)).length;
      return {
        key: group.key,
        label: <Space><strong>{group.name}</strong><Typography.Text type="secondary">{selectedCodes ? `${selected} / ${group.rows.length} 已选` : `${group.rows.length} 项`}</Typography.Text></Space>,
        extra: onSelectGroup && <span onClick={(event) => event.stopPropagation()} onKeyDown={(event) => event.stopPropagation()}>
          <Checkbox aria-label={`选择${group.name}${term ? "筛选结果" : "全部权限"}`} disabled={!selectable.length} checked={selectable.length > 0 && selected === selectable.length} indeterminate={selected > 0 && selected < selectable.length} onChange={(event) => onSelectGroup(selectable.map((item) => item.code), event.target.checked)}>{term ? "选择筛选结果" : "全选本类"}</Checkbox>
        </span>,
        children: children(group.rows),
      };
    })} /> : <Empty description={permissions.length ? "没有匹配的权限" : "暂无可选权限，请先选择包含权限的角色"} />}
  </Space>;
}

const catalogLayers = [":scope > .ant-space > .ant-space-item:first-child"];

export function PermissionCatalog({ permissions }: { permissions: CatalogPermission[] }) {
  const catalog = useRef<HTMLDivElement>(null);
  useStickyStack(catalog, catalogLayers);
  return <div ref={catalog}><PermissionGroups permissions={permissions}>{(rows) => <Table sticky size="small" rowKey="code" pagination={false} dataSource={rows} scroll={{ x: 600 }} columns={[
    { title: "权限与用途", render: (_, row) => <><strong>{row.name}</strong><PermissionDescription permission={row} /></> },
    { title: "可配置数据范围", render: (_, row) => row.supported_scopes.map((scope) => scopeLabels[scope] ?? scope).join("、") },
    { title: "业务接入", render: (_, row) => <PermissionStatus permission={row} /> },
  ]} />}</PermissionGroups></div>;
}
