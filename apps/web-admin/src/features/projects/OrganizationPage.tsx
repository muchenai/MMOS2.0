import { useCallback, useState } from "react";
import { Alert, Button, Form, Input, Modal, Select, Space, Table, Tabs, Tree } from "antd";
import { EntityListPage } from "@mmos/ui";
import { api, type Capabilities, type Schema } from "./api";
import { EMPTY_CAPABILITIES, hasBusinessAccess } from "./permissions";
import { ResourceState } from "./ResourceState";
import { useMutation, useResource } from "./useResource";
import { EnumTag } from "../../shared/presentation/EnumTag";
import { CodeValue } from "../../shared/presentation/DataValue";

type Department = Schema["OrganizationOut"];
type Position = Schema["PositionOut"];
type Category = "data" | "parent" | "status";
type Editor = { kind: "department"; row?: Department; category: Category } | { kind: "position"; row?: Position; category: Category };

function treeData(rows: Department[], parent: number | null = null): { key: number; title: string; children: ReturnType<typeof treeData> }[] {
  return rows.filter((row) => (row.parent_id ?? null) === parent).map((row) => ({ key: row.organization_id, title: `${row.organization_name}${row.status === "INACTIVE" ? "（已停用）" : ""}`, children: treeData(rows, row.organization_id) }));
}

export function OrganizationPage({ capabilities = EMPTY_CAPABILITIES }: { capabilities?: Capabilities }) {
  const can = (action: string) => hasBusinessAccess(capabilities, `organization.${action}`);
  const viewDepartments = can("view_departments");
  const viewPositions = can("view_positions");
  const state = useResource(useCallback(async (signal: AbortSignal) => {
    const [departments, positions] = await Promise.all([viewDepartments ? api.departments(signal) : Promise.resolve([]), viewPositions ? api.positions(signal) : Promise.resolve([])]);
    return { departments, positions };
  }, [viewDepartments, viewPositions]), { refreshOnPermissionsChanged: true });
  const [editor, setEditor] = useState<Editor>();
  const editorAllowed = !editor || can(editor.category === "status"
    ? `set_${editor.kind}_status`
    : editor.category === "parent" ? "reparent_department"
    : `${editor.row ? "edit" : "create"}_${editor.kind}`);
  const [selectedDepartment, setSelectedDepartment] = useState<number | undefined>(() => {
    const value = Number(new URLSearchParams(window.location.search).get("department"));
    return Number.isSafeInteger(value) && value > 0 ? value : undefined;
  });
  const [positionDepartment, setPositionDepartment] = useState<number>();
  if (editor && (!editorAllowed || !state.data)) setEditor(undefined);
  const departments = state.data?.departments ?? [];
  const positions = state.data?.positions ?? [];
  const open = (value: Editor) => setEditor(value);
  const departmentActions = (_: unknown, row: Department) => <Space wrap>
    {can("edit_department") && <Button onClick={() => open({ kind: "department", row, category: "data" })}>编辑部门</Button>}
    {can("reparent_department") && <Button onClick={() => open({ kind: "department", row, category: "parent" })}>调整部门层级</Button>}
    {can("set_department_status") && <Button onClick={() => open({ kind: "department", row, category: "status" })}>启停部门</Button>}
  </Space>;
  const positionActions = (_: unknown, row: Position) => <Space wrap>
    {can("edit_position") && <Button onClick={() => open({ kind: "position", row, category: "data" })}>编辑职位</Button>}
    {can("set_position_status") && <Button onClick={() => open({ kind: "position", row, category: "status" })}>启停职位</Button>}
  </Space>;
  const filterOptions = viewDepartments ? departments.map((row) => ({ value: row.organization_id, label: row.organization_name })) : [...new Set(positions.map((row) => row.organization_id))].map((id) => ({ value: id, label: `部门 #${id}` }));
  return <EntityListPage title="组织与职位维护" actions={<Space>
    {viewDepartments && can("create_department") && <Button type="primary" onClick={() => open({ kind: "department", category: "data" })}>新建部门</Button>}
    {viewPositions && can("create_position") && <Button onClick={() => open({ kind: "position", category: "data" })}>新建职位</Button>}
  </Space>}>
    {!state.data ? <ResourceState error={state.error} reload={state.reload} /> : <Tabs items={[
      ...(viewDepartments ? [{ key: "departments", label: "部门", children: <>
        <Tree aria-label="部门树" treeData={treeData(departments)} defaultExpandAll selectedKeys={selectedDepartment ? [selectedDepartment] : []} onSelect={(keys) => setSelectedDepartment(Number(keys[0]) || undefined)} />
        <Table rowKey="organization_id" dataSource={selectedDepartment ? departments.filter((row) => row.organization_id === selectedDepartment) : departments} pagination={false} columns={[
          { title: "部门编码", dataIndex: "organization_code", render: (value: string) => <CodeValue value={value} /> }, { title: "部门名称", dataIndex: "organization_name" },
          { title: "状态", dataIndex: "status", render: (value: string) => <EnumTag domain="organization" value={value} /> }, { title: "操作", render: departmentActions },
        ]} />
      </> }] : []),
      ...(viewPositions ? [{ key: "positions", label: "职位", children: <>
        <Space style={{ marginBottom: 16 }}><Select aria-label="筛选所属部门" placeholder="全部部门" allowClear showSearch optionFilterProp="label" style={{ width: 280 }} value={positionDepartment} onChange={setPositionDepartment} options={filterOptions} /><Button onClick={() => setPositionDepartment(undefined)}>重置</Button></Space>
        <Table rowKey="position_id" dataSource={positionDepartment ? positions.filter((row) => row.organization_id === positionDepartment) : positions} columns={[
          { title: "职位编码", dataIndex: "position_code", render: (value: string) => <CodeValue value={value} /> }, { title: "职位名称", dataIndex: "position_name" },
          { title: "所属部门", dataIndex: "organization_id", render: (id: number) => departments.find((item) => item.organization_id === id)?.organization_name ?? `部门 #${id}` },
          { title: "状态", dataIndex: "status", render: (value: string) => <EnumTag domain="organization" value={value} /> }, { title: "操作", render: positionActions },
        ]} />
      </> }] : []),
    ]} />}
    {editor && state.data && <OrganizationEditor key={`${editor.kind}-${editor.row ? editor.kind === "department" ? editor.row.organization_id : editor.row.position_id : "new"}-${editor.category}`} editor={editor} selectedDepartment={selectedDepartment}
      canSetStatus={can(editor.kind === "department" ? "set_department_status" : "set_position_status")}
      onClose={() => setEditor(undefined)} onSaved={() => { setEditor(undefined); state.reload(); }} onDenied={(error) => { setEditor(undefined); state.deny(error); }} />}
  </EntityListPage>;
}

function OrganizationEditor({ editor, selectedDepartment, canSetStatus, onClose, onSaved, onDenied }: { editor: Editor; selectedDepartment?: number; canSetStatus: boolean; onClose: () => void; onSaved: () => void; onDenied: (error: Error) => void }) {
  const needsOptions = editor.category === "parent" || (editor.category === "data" && (!editor.row || editor.kind === "position"));
  const options = useResource(useCallback((signal: AbortSignal) => needsOptions ? api.departmentOptions(signal) : Promise.resolve([]), [needsOptions]));
  const mutation = useMutation(onDenied);
  const initialValues = editor.kind === "department" ? { organization_name: editor.row?.organization_name, parent_id: editor.row?.parent_id ?? null, status: editor.row?.status ?? "ACTIVE" } : { position_name: editor.row?.position_name, organization_id: editor.row?.organization_id ?? selectedDepartment, status: editor.row?.status ?? "ACTIVE" };
  const label = editor.category === "status" ? `启停${editor.kind === "department" ? "部门" : "职位"}` : editor.category === "parent" ? "调整部门层级" : `${editor.row ? "编辑" : "新建"}${editor.kind === "department" ? "部门" : "职位"}`;
  return <Modal open title={label} footer={null} destroyOnHidden onCancel={onClose}>
    {options.error ? <ResourceState error={options.error} reload={options.reload} /> : <Form layout="vertical" initialValues={initialValues} onFinish={(values: Schema["OrganizationInput"] & Schema["PositionInput"]) => void mutation.run(async () => {
      if (editor.kind === "department") {
        if (editor.row) return api.updateDepartment(editor.row.organization_id, editor.category === "status" ? { status: values.status } : editor.category === "parent" ? { parent_id: values.parent_id ?? null } : { organization_name: values.organization_name });
        return api.createDepartment({ organization_name: values.organization_name, parent_id: values.parent_id ?? null, status: canSetStatus ? values.status : "ACTIVE" });
      }
      if (editor.row) return api.updatePosition(editor.row.position_id, editor.category === "status" ? { status: values.status } : { position_name: values.position_name, organization_id: values.organization_id });
      return api.createPosition({ position_name: values.position_name, organization_id: values.organization_id, status: canSetStatus ? values.status : "ACTIVE" });
    }, onSaved)}>
      {editor.category === "data" && <Form.Item name={editor.kind === "department" ? "organization_name" : "position_name"} label={editor.kind === "department" ? "部门名称" : "职位名称"} rules={[{ required: true }]}><Input maxLength={128} /></Form.Item>}
      {needsOptions && <Form.Item name={editor.kind === "department" ? "parent_id" : "organization_id"} label={editor.kind === "department" ? "上级部门" : "所属部门"} rules={editor.kind === "position" ? [{ required: true }] : undefined}><Select loading={options.loading} allowClear={editor.kind === "department"} options={(options.data ?? []).filter((item) => editor.kind !== "department" || item.id !== editor.row?.organization_id).map((item) => ({ value: item.id, label: item.name }))} /></Form.Item>}
      {(editor.category === "status" || (!editor.row && canSetStatus)) && <Form.Item name="status" label="状态" rules={[{ required: true }]}><Select options={[{ value: "ACTIVE", label: "启用" }, { value: "INACTIVE", label: "停用" }]} /></Form.Item>}
      {mutation.error && <Alert type="error" title={mutation.error.message} />}
      <Space><Button type="primary" htmlType="submit" disabled={options.loading} loading={mutation.pending}>保存</Button><Button onClick={onClose}>取消</Button></Space>
    </Form>}
  </Modal>;
}
