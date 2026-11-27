import { permissionIsReadOnly } from "./permissionAvailability";
import { useRef, useState, type ReactNode } from "react";
import { useStickyStack } from "@mmos/ui";
import { Checkbox, Collapse, Empty, Input, Space, Table, Tag, Typography } from "antd";
import { integrationLabel, type CatalogPermission } from "./permissionCatalog";
import { groupByPage, matchPermission, permissionLocation, searchTerms, UNMAPPED_PAGE, useMenuPages } from "./permissionLocator";
import { scopeLabels } from "./api";

const secondary = { margin: "4px 0", fontSize: 12 } as const;

export function PermissionLocationText({ permission }: { permission: CatalogPermission }) {
  const { pages } = useMenuPages();
  if (!pages.size) return null;
  const location = permissionLocation(permission, pages);
  return <Typography.Paragraph type="secondary" style={secondary}>
    位置：{location.name}{location.area ? ` · ${location.area}` : ""}{location.also.length ? `；也用于 ${location.also.join("、")}` : ""}
  </Typography.Paragraph>;
}

export function PermissionDescription({ permission }: { permission: CatalogPermission }) {
  return <div style={{ maxWidth: 440 }}>
    {permission.description && <Typography.Paragraph type="secondary" style={secondary}>{permission.description}</Typography.Paragraph>}
    <PermissionLocationText permission={permission} />
    {permission.scope_description && <Typography.Paragraph type="secondary" style={secondary}>{permission.scope_description}</Typography.Paragraph>}
    {!!permission.dependency_names?.length && <Typography.Paragraph type="secondary" style={secondary}>前置权限：{permission.dependency_names.join("、")}</Typography.Paragraph>}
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
  const { menuPages, pages } = useMenuPages();
  const terms = searchTerms(search);
  const groups = groupByPage(permissions.filter(permission => matchPermission(permission, terms, pages)), menuPages);
  return <Space orientation="vertical" style={{ width: "100%", minWidth: 0 }}>
    <Input type="search" aria-label="搜索权限" placeholder="搜索权限名称、菜单页面、说明或代码，多个关键词用空格分隔" allowClear value={search} onChange={(event) => setSearch(event.target.value)} />
    <Typography.Text type="secondary">
      共 {permissions.length} 项权限{selectedCodes ? `，已选 ${permissions.filter((item) => selectedCodes.includes(item.code)).length} 项` : ""}
      {terms.length ? `；匹配 ${groups.reduce((count, group) => count + group.rows.length, 0)} 项，分组选择仅作用于筛选结果` : ""}
    </Typography.Text>
    {groups.length ? <Collapse defaultActiveKey={[...menuPages.map((page) => page.key), UNMAPPED_PAGE]} items={groups.map((group) => {
      const selectable = group.rows.filter((item) => !permissionIsReadOnly(item));
      const selected = selectable.filter((item) => selectedCodes?.includes(item.code)).length;
      return {
        key: group.key,
        label: <Space><strong>{group.name}</strong><Typography.Text type="secondary">{selectedCodes ? `${selected} / ${group.rows.length} 已选` : `${group.rows.length} 项`}</Typography.Text></Space>,
        extra: onSelectGroup && <span onClick={(event) => event.stopPropagation()} onKeyDown={(event) => event.stopPropagation()}>
          <Checkbox aria-label={`选择${group.name}${terms.length ? "筛选结果" : "全部权限"}`} disabled={!selectable.length} checked={selectable.length > 0 && selected === selectable.length} indeterminate={selected > 0 && selected < selectable.length} onChange={(event) => onSelectGroup(selectable.map((item) => item.code), event.target.checked)}>{terms.length ? "选择筛选结果" : "全选本页"}</Checkbox>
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
    { title: "类型", width: 110, render: (_, row) => row.kind_label ? <Tag>{row.kind_label}</Tag> : "—" },
    { title: "可配置数据范围", render: (_, row) => row.supported_scopes.map((scope) => scopeLabels[scope] ?? scope).join("、") },
    { title: "业务接入", render: (_, row) => <PermissionStatus permission={row} /> },
  ]} />}</PermissionGroups></div>;
}
