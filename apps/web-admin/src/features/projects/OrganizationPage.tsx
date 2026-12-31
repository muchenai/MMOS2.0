import { InitialDepartmentsDialog } from '../organization-foundation/InitialDepartmentsDialog';
import { FoundationEditor, StructureDeleteDialog } from '../organization-foundation/FoundationEditor';
import { CompanyPanel } from '../organization-foundation/CompanyPanel';
import { WorkLocationsPage } from '../work-locations/WorkLocationsPage';
import { useCallback, useMemo, useState, type ReactNode } from "react";
import { Alert, Button, Checkbox, Form, Input, Modal, Select, Space, Table, Tabs, Tag, Tree } from "antd";
import { EntityListPage, FilterPanel } from "@mmos/ui";
import { api, type Capabilities, type Schema } from "./api";
import { EMPTY_CAPABILITIES, hasBusinessAccess } from "./permissions";
import { ResourceState } from "./ResourceState";
import { useMutation, useResource } from "./useResource";
import { EnumTag } from "../../shared/presentation/EnumTag";
import { CodeValue } from "../../shared/presentation/DataValue";
import { useClampPage, useUrlSyncedPersistedState } from "../../shared/navigation/usePersistedState";
import "./organization.css";

type Department = Schema["OrganizationOut"];
type Position = Schema["PositionOut"];
type Category = "data" | "parent" | "status";
type Editor = { kind: "department"; row?: Department; category: Category } | { kind: "position"; row?: Position; category: Category };
type OrgTab = "company" | "departments" | "positions" | "locations";
type OrgFoundationState = {
  activeTab: OrgTab;
  departmentSearch: string;
  selectedDepartment?: number;
  positionSearch: string;
  positionDepartment?: number;
  positionStatus?: "ACTIVE" | "INACTIVE";
  positionsPage: number;
};

const DEFAULT_ORG_STATE: OrgFoundationState = {
  activeTab: "departments",
  departmentSearch: "",
  selectedDepartment: undefined,
  positionSearch: "",
  positionDepartment: undefined,
  positionStatus: undefined,
  positionsPage: 1,
};
const ORG_URL_PARAMS = ["department"] as const;

function parsePositiveDepartment(raw: string | null): number | undefined {
  const value = Number(raw);
  return Number.isSafeInteger(value) && value > 0 ? value : undefined;
}

function normalizeOrgState(raw: unknown, fallback: OrgFoundationState): OrgFoundationState {
  if (!raw || typeof raw !== "object") return fallback;
  const candidate = raw as Partial<OrgFoundationState>;
  const activeTab: OrgTab =
    candidate.activeTab === "company" || candidate.activeTab === "positions" || candidate.activeTab === "locations"
      ? candidate.activeTab
      : "departments";
  const selectedDepartment =
    typeof candidate.selectedDepartment === "number" && Number.isSafeInteger(candidate.selectedDepartment) && candidate.selectedDepartment > 0
      ? candidate.selectedDepartment
      : undefined;
  return {
    activeTab,
    departmentSearch: typeof candidate.departmentSearch === "string" ? candidate.departmentSearch : "",
    selectedDepartment,
    positionSearch: typeof candidate.positionSearch === "string" ? candidate.positionSearch : "",
    positionDepartment: typeof candidate.positionDepartment === "number" && Number.isInteger(candidate.positionDepartment) && candidate.positionDepartment > 0 ? candidate.positionDepartment : undefined,
    positionStatus: candidate.positionStatus === "ACTIVE" || candidate.positionStatus === "INACTIVE" ? candidate.positionStatus : undefined,
    positionsPage:
      typeof candidate.positionsPage === "number" && Number.isInteger(candidate.positionsPage) && candidate.positionsPage >= 1
        ? candidate.positionsPage
        : 1,
  };
}

function collectSubtreeIds(rows: Department[], rootId: number): Set<number> {
  const result = new Set<number>([rootId]);
  const childrenMap = new Map<number, number[]>();
  for (const row of rows) {
    if (row.parent_id == null) continue;
    const list = childrenMap.get(row.parent_id);
    if (list) list.push(row.organization_id);
    else childrenMap.set(row.parent_id, [row.organization_id]);
  }
  const queue = [rootId];
  while (queue.length > 0) {
    const current = queue.shift()!;
    for (const childId of childrenMap.get(current) ?? []) {
      if (!result.has(childId)) {
        result.add(childId);
        queue.push(childId);
      }
    }
  }
  return result;
}

function collectMatchedTreeData(rows: Department[], query: string) {
  const trimmed = query.trim().toLowerCase();
  if (!trimmed) {
    return { rows, matchedIds: new Set<number>(), expandIds: undefined as number[] | undefined };
  }
  const byId = new Map(rows.map(row => [row.organization_id, row]));
  const matchedIds = new Set<number>();
  const visibleIds = new Set<number>();
  for (const row of rows) {
    if (
      row.organization_name.toLowerCase().includes(trimmed) ||
      row.organization_code.toLowerCase().includes(trimmed)
    ) {
      matchedIds.add(row.organization_id);
      let cursor: Department | undefined = row;
      while (cursor && !visibleIds.has(cursor.organization_id)) {
        visibleIds.add(cursor.organization_id);
        cursor = cursor.parent_id != null ? byId.get(cursor.parent_id) : undefined;
      }
    }
  }
  return {
    rows: rows.filter(row => visibleIds.has(row.organization_id)),
    matchedIds,
    expandIds: Array.from(visibleIds),
  };
}

function treeData(
  rows: Department[],
  parent: number | null = null,
  matchedIds?: Set<number>,
): { key: number; title: ReactNode; children: ReturnType<typeof treeData> }[] {
  // 局部范围可能不包含上级；只用已授权记录组成可见子树，不补查隐藏祖先。
  const visibleIds = new Set(rows.map((row) => row.organization_id));
  return rows
    .filter((row) => parent === null ? row.company_id !== null && !visibleIds.has(row.parent_id ?? 0) : row.parent_id === parent)
    .map((row) => {
      const label = `${row.organization_name}${row.status === "INACTIVE" ? "（已停用）" : ""}`;
      return {
        key: row.organization_id,
        title: matchedIds?.has(row.organization_id) ? <span className="org-tree-node--matched">{label}</span> : label,
        children: treeData(rows, row.organization_id, matchedIds),
      };
    });
}

export function OrganizationPage({ capabilities = EMPTY_CAPABILITIES }: { capabilities?: Capabilities }) {
  const can = (action: string) => hasBusinessAccess(capabilities, `organization.${action}`);
  const viewDepartments = can("view_departments");
  const viewPositions = can("view_positions");
  const state = useResource(useCallback(async (signal: AbortSignal) => {
    const [departments, positions] = await Promise.all([viewDepartments ? api.departments(signal) : Promise.resolve([]), viewPositions ? api.positions(signal) : Promise.resolve([])]);
    return { departments, positions };
  }, [viewDepartments, viewPositions]), { refreshOnPermissionsChanged: true });
  const [initializing, setInitializing] = useState(false);
  const [orgState, setOrgState] = useUrlSyncedPersistedState<OrgFoundationState>({
    slotKey: "org.foundation",
    defaultValue: DEFAULT_ORG_STATE,
    ownedParams: ORG_URL_PARAMS,
    hasExplicitUrl: (params) => parsePositiveDepartment(params.get("department")) !== undefined,
    readFromUrl: (params, fallback) => ({
      ...fallback,
      activeTab: "departments",
      selectedDepartment: parsePositiveDepartment(params.get("department")),
    }),
    writeToUrl: (value, params) => {
      if (value.selectedDepartment !== undefined) {
        params.set("department", String(value.selectedDepartment));
      }
    },
    normalize: normalizeOrgState,
  });
  const { activeTab, departmentSearch, selectedDepartment, positionSearch, positionDepartment, positionStatus, positionsPage } = orgState;
  const [includeSubdepartments, setIncludeSubdepartments] = useState(true);
  const [customExpandedKeys, setCustomExpandedKeys] = useState<number[] | null>(null);
  if (initializing && (!state.data || !can("create_department"))) setInitializing(false);
  const [editor, setEditor] = useState<Editor>();
  const [deleting, setDeleting] = useState<{ kind: 'department' | 'position'; id: number; name: string; version: number }>();
  if (deleting && (!state.data || !can(`delete_${deleting.kind}`))) setDeleting(undefined);
  const editorAllowed = !editor || can(editor.category === "status"
    ? `set_${editor.kind}_status`
    : editor.category === "parent" ? "reparent_department"
    : `${editor.row ? "edit" : "create"}_${editor.kind}`);
  if (editor && (!editorAllowed || !state.data)) setEditor(undefined);
  const departments = useMemo(() => state.data?.departments ?? [], [state.data?.departments]);
  const positions = useMemo(() => state.data?.positions ?? [], [state.data?.positions]);
  const positionDepartmentOptions = useMemo(() => {
    const map = new Map<number, string>();
    for (const dept of departments) {
      map.set(dept.organization_id, dept.organization_name);
    }
    for (const pos of positions) {
      if (pos.department_id && pos.department_name && !map.has(pos.department_id)) {
        map.set(pos.department_id, pos.department_name);
      }
    }
    return Array.from(map.entries()).map(([value, label]) => ({ value, label }));
  }, [departments, positions]);
  const hasPositionFilters = Boolean(positionSearch || positionDepartment != null || positionStatus);
  const allDepartmentKeys = useMemo(() => departments.map(row => row.organization_id), [departments]);
  const treeMatched = useMemo(() => collectMatchedTreeData(departments, departmentSearch), [departments, departmentSearch]);
  const expandedKeys = treeMatched.expandIds ?? customExpandedKeys ?? allDepartmentKeys;
  const selectedDeptRecord = departments.find(row => row.organization_id === selectedDepartment);
  const selectedDeptScope = useMemo(
    () => selectedDepartment
      ? (includeSubdepartments ? collectSubtreeIds(departments, selectedDepartment) : new Set([selectedDepartment]))
      : undefined,
    [departments, includeSubdepartments, selectedDepartment],
  );
  const matches = (query: string, ...values: string[]) =>
    values.some(value => value.toLowerCase().includes(query.trim().toLowerCase()));
  const filteredPositions = positions.filter(row =>
    matches(positionSearch, row.position_code, row.position_name) &&
    (positionDepartment == null || row.department_id === positionDepartment) &&
    (!positionStatus || row.status === positionStatus),
  );
  const handleClampPositionsPage = useCallback((nextPage: number) => {
    setOrgState(prev => (prev.positionsPage === nextPage ? prev : { ...prev, positionsPage: nextPage }));
  }, [setOrgState]);
  useClampPage(state.data && viewPositions ? filteredPositions.length : undefined, positionsPage, 10, handleClampPositionsPage);
  const open = (value: Editor) => setEditor(value);
  const departmentActions = (_: unknown, row: Department) => <Space size={4} wrap>
    {can("edit_department") && <Button size="small" type="link" onClick={() => open({ kind: "department", row, category: "data" })}>编辑部门</Button>}
    {can("reparent_department") && <Button size="small" type="link" onClick={() => open({ kind: "department", row, category: "parent" })}>调整部门层级</Button>}
    {can("set_department_status") && <Button size="small" type="link" onClick={() => open({ kind: "department", row, category: "status" })}>启停部门</Button>}
    {can("delete_department") && <Button size="small" type="link" danger onClick={() => setDeleting({ kind: 'department', id: row.organization_id, name: row.organization_name, version: row.version })}>删除部门</Button>}
  </Space>;
  const positionActions = (_: unknown, row: Position) => <Space size={4} wrap>
    {can("edit_position") && <Button size="small" type="link" onClick={() => open({ kind: "position", row, category: "data" })}>编辑职位</Button>}
    {can("set_position_status") && <Button size="small" type="link" onClick={() => open({ kind: "position", row, category: "status" })}>启停职位</Button>}
    {can("delete_position") && <Button size="small" type="link" danger onClick={() => setDeleting({ kind: 'position', id: row.position_id, name: row.position_name, version: row.version })}>删除职位</Button>}
  </Space>;
  const tabItems = [
    ...(can("view_companies") ? [{ key: "company", label: "公司", children: <CompanyPanel canCreate={can("create_company")} canEdit={can("edit_company")} canSetStatus={can("set_company_status")} onChanged={state.reload} /> }] : []),
    ...(viewDepartments ? [{ key: "departments", label: "部门", children: <div className="org-departments-split">
      <aside className="org-tree-panel" aria-label="部门结构树">
        <Input allowClear aria-label="搜索部门" placeholder="搜索部门名称或编号" value={departmentSearch} onChange={event => {
          setOrgState(prev => ({ ...prev, departmentSearch: event.target.value, selectedDepartment: undefined }));
        }} />
        <div className="org-tree-panel__header">
          <span className="org-tree-panel__title">部门结构</span>
          {departments.length > 0 && (
            <Button size="small" type="link" onClick={() => setCustomExpandedKeys(expandedKeys.length > 0 ? [] : null)}>
              {expandedKeys.length > 0 ? "全部收起" : "全部展开"}
            </Button>
          )}
        </div>
        <div className="org-tree-panel__scroll">
          <Tree
            aria-label="部门树"
            blockNode
            treeData={treeData(treeMatched.rows, null, treeMatched.matchedIds)}
            expandedKeys={expandedKeys}
            onExpand={keys => { if (!departmentSearch.trim()) setCustomExpandedKeys(keys.map(Number)); }}
            selectedKeys={selectedDepartment ? [selectedDepartment] : []}
            onSelect={keys => setOrgState(prev => ({ ...prev, selectedDepartment: Number(keys[0]) || undefined }))}
          />
        </div>
      </aside>
      <div className="org-table-panel">
        <div className="org-table-toolbar">
          <Space wrap size={8}>
            {selectedDeptRecord ? (
              <>
                <Tag color="blue" style={{ marginInlineEnd: 0 }}>当前选中：{selectedDeptRecord.organization_name}</Tag>
                <Checkbox checked={includeSubdepartments} onChange={event => setIncludeSubdepartments(event.target.checked)}>
                  含子部门
                </Checkbox>
              </>
            ) : (
              <span>全部部门（共 {departments.length} 个）</span>
            )}
            {(selectedDepartment !== undefined || departmentSearch) && <Button size="small" onClick={() => {
              setOrgState(prev => ({ ...prev, selectedDepartment: undefined, departmentSearch: "" }));
            }}>查看全部部门</Button>}
          </Space>
          <Space wrap size={8}>
            {can("create_department") && <Button onClick={() => setInitializing(true)}>初始部门方案</Button>}
            {can("create_department") && <Button type="primary" onClick={() => open({ kind: "department", category: "data" })}>新建部门</Button>}
          </Space>
        </div>
        <Table className="org-departments-table" tableLayout="fixed" scroll={{ x: 1120 }} rowKey="organization_id" dataSource={departments.filter(row =>
          (!selectedDeptScope || selectedDeptScope.has(row.organization_id)) &&
          matches(departmentSearch, row.organization_code, row.organization_name))} pagination={false} columns={[
          { title: "部门编码", dataIndex: "organization_code", width: 184, render: (value: string) => <CodeValue value={value} /> },
          { title: "部门名称", dataIndex: "organization_name", width: 160, ellipsis: true },
          { title: "所属公司", dataIndex: "company_name", width: 152, ellipsis: true, render: (name: string | null | undefined) => name ?? "公司归属待确认" },
          { title: "经理账号", width: 120, ellipsis: true, render: (_: unknown, row: Department) =>
            row.manager_display_name || (row.manager_user_id ? "已配置，姓名待核对" : "未配置") },
          { title: "排序", dataIndex: "sort_order", width: 72 },
          { title: "备注", dataIndex: "remarks", width: 132, ellipsis: true },
          { title: "状态", dataIndex: "status", width: 84, render: (value: string) => <EnumTag domain="organization" value={value} /> },
          { title: "操作", width: 216, fixed: "right", render: departmentActions },
        ]} />
      </div>
    </div> }] : []),
    ...(viewPositions ? [{ key: "positions", label: "职位", children: <>
      <div className="org-positions-toolbar">
        <FilterPanel onClear={hasPositionFilters ? () => setOrgState(prev => ({
          ...prev,
          positionSearch: "",
          positionDepartment: undefined,
          positionStatus: undefined,
          positionsPage: 1,
        })) : undefined}>
          <Input aria-label="搜索职位" placeholder="职位名称或编号" allowClear value={positionSearch} onChange={event => setOrgState(prev => ({ ...prev, positionSearch: event.target.value, positionsPage: 1 }))} />
          <Select<number>
            aria-label="筛选所属部门"
            placeholder="所属部门"
            allowClear
            showSearch
            optionFilterProp="label"
            style={{ minWidth: 160 }}
            value={positionDepartment}
            onChange={value => setOrgState(prev => ({ ...prev, positionDepartment: value, positionsPage: 1 }))}
            options={positionDepartmentOptions}
          />
          <Select<"ACTIVE" | "INACTIVE">
            aria-label="筛选职位状态"
            placeholder="状态"
            allowClear
            style={{ width: 120 }}
            value={positionStatus}
            onChange={value => setOrgState(prev => ({ ...prev, positionStatus: value, positionsPage: 1 }))}
            options={[{ value: "ACTIVE", label: "启用" }, { value: "INACTIVE", label: "停用" }]}
          />
        </FilterPanel>
        {can("create_position") && <Button type="primary" onClick={() => open({ kind: "position", category: "data" })}>新建职位</Button>}
      </div>
      <Table tableLayout="fixed" scroll={{ x: 1256 }} rowKey="position_id" dataSource={filteredPositions} pagination={{ current: positionsPage, pageSize: 10, showSizeChanger: false, onChange: nextPage => setOrgState(prev => ({ ...prev, positionsPage: nextPage })) }} columns={[
        { title: "职位编码", dataIndex: "position_code", width: 156, render: (value: string) => <CodeValue value={value} /> },
        { title: "职位名称", dataIndex: "position_name", width: 156, ellipsis: true },
        { title: "所属部门", dataIndex: "department_name", width: 140, ellipsis: true, render: (name: string | null) => name ?? "部门待核对" },
        { title: "有效性", dataIndex: "validity_mode", width: 92, render: (value: string) => ({ DATE_RANGE: "时间段", ALWAYS_ENABLED: "永久启用", ALWAYS_DISABLED: "永久停用" }[value] ?? "待核对") },
        { title: "启用时间", dataIndex: "valid_from", width: 112, onCell: () => ({ style: { whiteSpace: "nowrap" } }), render: (value: string | null | undefined) => value || "—" },
        { title: "截止日期", dataIndex: "valid_until", width: 112, onCell: () => ({ style: { whiteSpace: "nowrap" } }), render: (value: string | null | undefined) => value || "—" },
        { title: "所属公司", dataIndex: "company_name", width: 168, ellipsis: true, render: (name: string | null) => name ?? "公司归属待确认" },
        { title: "状态", dataIndex: "status", width: 84, render: (value: string) => <EnumTag domain="organization" value={value} /> },
        { title: "操作", width: 236, fixed: "right", onCell: () => ({ style: { whiteSpace: "nowrap" } }), render: positionActions },
      ]} />
    </> }] : []),
    ...(can("view_work_locations") ? [{ key: "locations", label: "工作地点", children: <WorkLocationsPage capabilities={capabilities} embedded /> }] : []),
  ];
  const resolvedTab = tabItems.some(tab => tab.key === activeTab) ? activeTab : tabItems[0]?.key;
  return <EntityListPage title="组织与职位维护" showHeader={false}>
    {!state.data ? <ResourceState error={state.error} reload={state.reload} /> : <Tabs activeKey={resolvedTab} onChange={key => setOrgState(prev => ({ ...prev, activeTab: key as OrgTab }))} items={tabItems} />}
    {initializing && state.data && <InitialDepartmentsDialog onClose={() => setInitializing(false)} onSaved={() => { setInitializing(false); state.reload(); }} onDenied={error => { setInitializing(false); state.deny(error); }} />}
    {deleting && state.data && <StructureDeleteDialog {...deleting} canSetStatus={can(`set_${deleting.kind}_status`)}
      onClose={() => setDeleting(undefined)} onSaved={() => { setDeleting(undefined); state.reload(); }} onDenied={error => { setDeleting(undefined); state.deny(error); }} />}
    {editor && state.data && editor.category === 'data' && <FoundationEditor key={`${editor.kind}-${editor.row ? editor.kind === 'department' ? editor.row.organization_id : editor.row.position_id : 'new'}`}
      kind={editor.kind} department={editor.kind === 'department' ? editor.row : undefined} position={editor.kind === 'position' ? editor.row : undefined} selectedDepartment={selectedDepartment}
      canSetStatus={can(editor.kind === 'department' ? 'set_department_status' : 'set_position_status')}
      onClose={() => setEditor(undefined)} onSaved={() => { setEditor(undefined); state.reload(); }} onDenied={error => { setEditor(undefined); state.deny(error); }} />}
    {editor && state.data && editor.category !== 'data' && <OrganizationEditor key={`${editor.kind}-${editor.row ? editor.kind === "department" ? editor.row.organization_id : editor.row.position_id : "new"}-${editor.category}`} editor={editor} selectedDepartment={selectedDepartment}
      canSetStatus={can(editor.kind === "department" ? "set_department_status" : "set_position_status")}
      onClose={() => setEditor(undefined)} onSaved={() => { setEditor(undefined); state.reload(); }} onDenied={(error) => { setEditor(undefined); state.deny(error); }} />}
  </EntityListPage>;
}

function OrganizationEditor({ editor, selectedDepartment, canSetStatus, onClose, onSaved, onDenied }: { editor: Editor; selectedDepartment?: number; canSetStatus: boolean; onClose: () => void; onSaved: () => void; onDenied: (error: Error) => void }) {
  const needsOptions = editor.category === "parent" || !editor.row;
  const operation = editor.kind === "department" ? editor.category === "parent" ? "reparent_department" as const : "create_department" as const : undefined;
  const departmentId = editor.kind === "department" && editor.category === "parent" ? editor.row?.organization_id : undefined;
  const options = useResource(useCallback((signal: AbortSignal) => needsOptions ? api.departmentOptions(signal, operation ? { operation, ...(departmentId ? { department_id: departmentId } : {}) } : undefined) : Promise.resolve([]), [needsOptions, operation, departmentId]));
  const mutation = useMutation(onDenied);
  const root = options.data?.find((item) => item.kind === "COMPANY");
  const companyId = editor.row?.company_id ?? root?.company_id ?? options.data?.[0]?.company_id;
  const companyName = editor.row?.company_name ?? root?.name;
  const preferredParent = editor.kind === "department" ? editor.row?.parent_id ?? selectedDepartment : undefined;
  const initialValues = { name: editor.kind === "department" ? editor.row?.organization_name : editor.row?.position_name, parent_id: editor.kind === "department" ? options.data?.find((row) => row.id === preferredParent)?.id ?? root?.id ?? options.data?.[0]?.id : undefined, status: editor.row?.status ?? "ACTIVE" };
  const label = editor.category === "status" ? `启停${editor.kind === "department" ? "部门" : "职位"}` : editor.category === "parent" ? "调整部门层级" : `${editor.row ? "编辑" : "新建"}${editor.kind === "department" ? "部门" : "职位"}`;
  return <Modal open title={label} footer={null} destroyOnHidden onCancel={() => { if (!mutation.pending) onClose(); }}>
    {options.loading || options.error ? <ResourceState error={options.error} reload={options.reload} /> : !companyId ? <Alert type="warning" title="公司归属尚未确认，请先完成升级回填再维护。" /> : <Form layout="vertical" initialValues={initialValues} onFinish={(values: { name: string; parent_id: number; status: "ACTIVE" | "INACTIVE" }) => void mutation.run(async () => {
      if (editor.row) {
        const common = { company_id: companyId, expected_version: editor.row.version };
        if (editor.kind === "department") return api.updateDepartment(editor.row.organization_id, { ...common, ...(editor.category === "status" ? { status: values.status } : editor.category === "parent" ? { parent_id: values.parent_id } : { name: values.name }) });
        return api.updatePosition(editor.row.position_id, { ...common, ...(editor.category === "status" ? { status: values.status } : { name: values.name }) });
      }
      const common = { name: values.name, company_id: companyId, status: canSetStatus ? values.status : "ACTIVE" as const };
      if (editor.kind === "department") return api.createDepartment({ ...common, parent_id: values.parent_id });
      throw new Error("职位新增请使用完整职位表单");
    }, onSaved)}>
      <Form.Item label="所属公司"><span>{companyName ?? "本公司"}</span></Form.Item>
      {editor.category === "data" && <Form.Item name="name" label={editor.kind === "department" ? "部门名称" : "职位名称"} rules={[{ required: true }]}><Input maxLength={128} disabled={mutation.pending} /></Form.Item>}
      {editor.category === "parent" && <Alert type="info" style={{ marginBottom: 16 }} title="调整后，该部门及所有下级部门将一起移动，相关权限范围也会同步变化。" />}
      {needsOptions && editor.kind === "department" && <Form.Item name="parent_id" label="上级部门" rules={[{ required: true }]}><Select showSearch optionFilterProp="label" disabled={mutation.pending} options={(options.data ?? []).filter((item) => item.id !== editor.row?.organization_id).map((item) => ({ value: item.id, label: item.name }))} /></Form.Item>}
      {(editor.category === "status" || (!editor.row && canSetStatus)) && <Form.Item name="status" label="状态" rules={[{ required: true }]}><Select disabled={mutation.pending} options={[{ value: "ACTIVE", label: "启用" }, { value: "INACTIVE", label: "停用" }]} /></Form.Item>}
      {mutation.error && <Alert type="error" style={{ marginBottom: 16 }} title={mutation.error.message} />}
      <Space style={{ marginTop: 8 }}><Button type="primary" htmlType="submit" loading={mutation.pending}>保存</Button><Button onClick={onClose} disabled={mutation.pending}>取消</Button></Space>
    </Form>}
  </Modal>;
}
