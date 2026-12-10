import { permissionIsReadOnly } from "./permissionAvailability";
import { memo, useMemo, useState, type ReactNode } from "react";
import { Button, Checkbox, Collapse, Empty, Input, Space, Tag, Typography } from "antd";
import { integrationLabel, type CatalogPermission } from "./permissionCatalog";
import { groupByPage, matchPermission, permissionLocation, searchTerms, useMenuPages } from "./permissionLocator";

const secondary = { margin: "4px 0", fontSize: 12 } as const;
const AUTO_EXPAND_ROW_LIMIT = 24;
const AUTO_EXPAND_GROUP_LIMIT = 3;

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

export const PermissionGroups = memo(function PermissionGroups({ permissions, selectedCodes, onSelectGroup, children }: {
  permissions: CatalogPermission[];
  selectedCodes?: string[];
  onSelectGroup?: (codes: string[], checked: boolean) => void;
  children: (rows: CatalogPermission[]) => ReactNode;
}) {
  const [search, setSearch] = useState("");
  const [manualActiveKeys, setManualActiveKeys] = useState<string[] | null>(null);
  const { menuPages, pages } = useMenuPages();
  const terms = useMemo(() => searchTerms(search), [search]);
  const selectedSet = useMemo(() => new Set(selectedCodes ?? []), [selectedCodes]);
  const groups = useMemo(
    () => groupByPage(permissions.filter(permission => matchPermission(permission, terms, pages)), menuPages),
    [permissions, terms, pages, menuPages],
  );
  const matchedCount = useMemo(() => groups.reduce((count, group) => count + group.rows.length, 0), [groups]);
  const matchedSelectable = useMemo(
    () => groups.flatMap(group => group.rows).filter((item) => !permissionIsReadOnly(item)),
    [groups],
  );
  const matchedSelected = useMemo(
    () => matchedSelectable.filter((item) => selectedSet.has(item.code)).length,
    [matchedSelectable, selectedSet],
  );
  const totalSelected = useMemo(
    () => (selectedCodes ? permissions.filter((item) => selectedSet.has(item.code)).length : 0),
    [permissions, selectedCodes, selectedSet],
  );
  const allGroupKeys = useMemo(() => groups.map((group) => group.key), [groups]);
  const autoExpandAll = terms.length > 0 || (matchedCount <= AUTO_EXPAND_ROW_LIMIT && groups.length <= AUTO_EXPAND_GROUP_LIMIT);
  const activeKeys = terms.length > 0
    ? allGroupKeys
    : manualActiveKeys ?? (autoExpandAll ? allGroupKeys : []);
  const allExpanded = allGroupKeys.length > 0 && activeKeys.length >= allGroupKeys.length;
  return <Space orientation="vertical" style={{ width: "100%", minWidth: 0 }}>
    <Input type="search" aria-label="搜索权限" placeholder="搜索权限名称、菜单页面、说明或代码，多个关键词用空格分隔" allowClear value={search} onChange={(event) => setSearch(event.target.value)} />
    <Space wrap style={{ width: "100%", justifyContent: "space-between" }}>
      <Typography.Text type="secondary">
        共 {permissions.length} 项权限{selectedCodes ? `，已选 ${totalSelected} 项` : ""}
        {terms.length ? `；匹配 ${matchedCount} 项，分组选择仅作用于筛选结果` : ""}
      </Typography.Text>
      <Space wrap size="small">
        {groups.length > 1 && terms.length === 0 && <Button size="small" type="link" onClick={() => setManualActiveKeys(allExpanded ? [] : allGroupKeys)}>
          {allExpanded ? "收起全部分组" : `展开全部分组（${groups.length}）`}
        </Button>}
        {onSelectGroup && terms.length > 0 && <Checkbox aria-label="选择当前匹配的非财务权限" disabled={!matchedSelectable.length} checked={matchedSelectable.length > 0 && matchedSelected === matchedSelectable.length} indeterminate={matchedSelected > 0 && matchedSelected < matchedSelectable.length} onChange={(event) => onSelectGroup(matchedSelectable.map((item) => item.code), event.target.checked)}>全选匹配结果</Checkbox>}
      </Space>
    </Space>
    {groups.length ? <Collapse
      activeKey={activeKeys}
      onChange={(keys) => setManualActiveKeys(Array.isArray(keys) ? keys.map(String) : keys ? [String(keys)] : [])}
      items={groups.map((group) => {
        const selectable = group.rows.filter((item) => !permissionIsReadOnly(item));
        const selected = selectable.filter((item) => selectedSet.has(item.code)).length;
        return {
          key: group.key,
          label: <Space><strong>{group.name}</strong><Typography.Text type="secondary">{selectedCodes ? `${selected} / ${group.rows.length} 已选` : `${group.rows.length} 项`}</Typography.Text></Space>,
          extra: onSelectGroup && <span onClick={(event) => event.stopPropagation()} onKeyDown={(event) => event.stopPropagation()}>
            <Checkbox aria-label={`选择${group.name}${terms.length ? "筛选结果" : "全部权限"}`} disabled={!selectable.length} checked={selectable.length > 0 && selected === selectable.length} indeterminate={selected > 0 && selected < selectable.length} onChange={(event) => onSelectGroup(selectable.map((item) => item.code), event.target.checked)}>{terms.length ? "选择筛选结果" : "全选本页"}</Checkbox>
          </span>,
          children: children(group.rows),
        };
      })}
    /> : <Empty description={permissions.length ? "没有匹配的权限" : "暂无可选权限，请先选择包含权限的角色"} />}
  </Space>;
});
