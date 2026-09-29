import { useCallback, useState } from "react";
import { Alert, Button, Form, Input, Modal, Select, Space, Table, Tabs, Tree } from "antd";
import { EntityListPage } from "@enterprise-erp/ui";
import { api, type Schema } from "./api";
import { ResourceState } from "./ResourceState";
import { useMutation, useResource } from "./useResource";
import { EnumTag } from "../../shared/presentation/EnumTag";
import { CodeValue } from "../../shared/presentation/DataValue";

type Department = Schema["OrganizationOut"];
type Position = Schema["PositionOut"];
type Editor = { kind: "department"; row?: Department } | { kind: "position"; row?: Position };

function treeData(rows: Department[], parent: number | null = null): { key: number; title: string; children: ReturnType<typeof treeData> }[] {
  return rows.filter((row) => (row.parent_id ?? null) === parent).map((row) => ({
    key: row.organization_id,
    title: `${row.organization_name}${row.status === "INACTIVE" ? "（已停用）" : ""}`,
    children: treeData(rows, row.organization_id),
  }));
}

export function OrganizationPage() {
  const loader = useCallback(async (signal: AbortSignal) => {
    const [departments, positions] = await Promise.all([api.departments(signal), api.positions(signal)]);
    return { departments, positions };
  }, []);
  const state = useResource(loader);
  const [editor, setEditor] = useState<Editor>();
  const [selectedDepartment, setSelectedDepartment] = useState<number | undefined>(() => {
    const value = Number(new URLSearchParams(window.location.search).get("department"));
    return Number.isSafeInteger(value) && value > 0 ? value : undefined;
  });
  const [positionDepartment, setPositionDepartment] = useState<number>();
  const mutation = useMutation(state.deny);
  const departments = state.data?.departments ?? [];
  const positions = state.data?.positions ?? [];
  return <EntityListPage title="组织与职位维护" actions={<Space><Button type="primary" onClick={() => setEditor({ kind: "department" })}>新建部门</Button><Button onClick={() => setEditor({ kind: "position" })}>新建职位</Button></Space>}>
    {!state.data ? <ResourceState error={state.error} reload={state.reload} /> : <Tabs items={[
      { key: "departments", label: "部门", children: <><Tree aria-label="部门树" treeData={treeData(departments)} defaultExpandAll selectedKeys={selectedDepartment ? [selectedDepartment] : []} onSelect={(keys) => setSelectedDepartment(Number(keys[0]) || undefined)} /><Table rowKey="organization_id" dataSource={selectedDepartment ? departments.filter((row) => row.organization_id === selectedDepartment) : departments} pagination={false} columns={[{ title: "部门编码", dataIndex: "organization_code", render: (value: string) => <CodeValue value={value} /> }, { title: "部门名称", dataIndex: "organization_name" }, { title: "状态", dataIndex: "status", render: (value: string) => <EnumTag domain="organization" value={value} /> }, { title: "操作", render: (_, row: Department) => <Button onClick={() => setEditor({ kind: "department", row })}>编辑部门</Button> }]} /></> },
      { key: "positions", label: "职位", children: <><Space style={{ marginBottom: 16 }}><Select aria-label="筛选所属部门" placeholder="全部部门" allowClear showSearch optionFilterProp="label" style={{ width: 280 }} value={positionDepartment} onChange={setPositionDepartment} options={departments.map((row) => ({ value: row.organization_id, label: row.organization_name }))} /><Button onClick={() => setPositionDepartment(undefined)}>重置</Button></Space><Table rowKey="position_id" dataSource={positionDepartment ? positions.filter((row) => row.organization_id === positionDepartment) : positions} columns={[{ title: "职位编码", dataIndex: "position_code", render: (value: string) => <CodeValue value={value} /> }, { title: "职位名称", dataIndex: "position_name" }, { title: "所属部门", dataIndex: "organization_id", render: (id: number) => departments.find((item) => item.organization_id === id)?.organization_name ?? id }, { title: "状态", dataIndex: "status", render: (value: string) => <EnumTag domain="organization" value={value} /> }, { title: "操作", render: (_, row: Position) => <Button onClick={() => setEditor({ kind: "position", row })}>编辑职位</Button> }]} /></> },
    ]} />}
    {editor && <Modal open title={`${editor.row ? "编辑" : "新建"}${editor.kind === "department" ? "部门" : "职位"}`} footer={null} destroyOnHidden onCancel={() => setEditor(undefined)}>
      <Form layout="vertical" initialValues={editor.kind === "department" ? { organization_name: editor.row?.organization_name ?? "", parent_id: editor.row?.parent_id ?? null, status: editor.row?.status ?? "ACTIVE" } : { position_name: editor.row?.position_name ?? "", organization_id: editor.row?.organization_id ?? selectedDepartment, status: editor.row?.status ?? "ACTIVE" }}
        onFinish={(values) => void mutation.run(async () => {
          if (editor.kind === "department") {
            if (editor.row) await api.updateDepartment(editor.row.organization_id, values as Schema["OrganizationInput"]);
            else await api.createDepartment(values as Schema["OrganizationInput"]);
          } else if (editor.row) await api.updatePosition(editor.row.position_id, values as Schema["PositionInput"]);
          else await api.createPosition(values as Schema["PositionInput"]);
        }, () => { setEditor(undefined); state.reload(); })}>
        {editor.kind === "department" ? <><Form.Item name="organization_name" label="部门名称" rules={[{ required: true }]}><Input maxLength={128} /></Form.Item><Form.Item name="parent_id" label="上级部门"><Select allowClear options={departments.filter((item) => item.status === "ACTIVE" && item.organization_id !== editor.row?.organization_id).map((item) => ({ value: item.organization_id, label: item.organization_name }))} /></Form.Item></> : <><Form.Item name="position_name" label="职位名称" rules={[{ required: true }]}><Input maxLength={128} /></Form.Item><Form.Item name="organization_id" label="所属部门" rules={[{ required: true }]}><Select options={departments.filter((item) => item.status === "ACTIVE").map((item) => ({ value: item.organization_id, label: item.organization_name }))} /></Form.Item></>}
        <Form.Item name="status" label="状态"><Select options={[{ value: "ACTIVE", label: "启用" }, { value: "INACTIVE", label: "停用" }]} /></Form.Item>
        {mutation.error && <Alert type="error" title={mutation.error.message} />}
        <Space><Button type="primary" htmlType="submit" loading={mutation.pending}>保存</Button><Button onClick={() => setEditor(undefined)}>取消</Button></Space>
      </Form>
    </Modal>}
  </EntityListPage>;
}
