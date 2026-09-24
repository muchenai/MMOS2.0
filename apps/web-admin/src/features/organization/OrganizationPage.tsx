import { useCallback, useMemo, useState } from "react";
import { Alert, Button, Form, Input, Modal, Select, Space, Table, Tabs, Tag, Tree } from "antd";
import { EntityListPage, PageState } from "@enterprise-erp/ui";
import { useResource } from "../projects/useResource";
import { organizationApi, type Department, type Position } from "./api";

type Editor = { kind: "department" | "position"; id?: number } | null;
type FormValues = {
  code: string;
  name: string;
  parent_id?: number;
  company_id?: number;
  status: string;
};
type OrgTreeNode = { key: number; title: string; children: OrgTreeNode[] };

export function OrganizationPage() {
  const departments = useResource(organizationApi.departments);
  const positions = useResource(organizationApi.positions);
  const [assignmentDepartmentId, setAssignmentDepartmentId] = useState<number>();
  const [assignmentPage, setAssignmentPage] = useState(1);
  const loadAssignments = useCallback(
    (signal: AbortSignal) => organizationApi.assignments(signal, assignmentDepartmentId, (assignmentPage - 1) * 50),
    [assignmentDepartmentId, assignmentPage],
  );
  const assignments = useResource(loadAssignments);
  const [editor, setEditor] = useState<Editor>(null);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");
  const [form] = Form.useForm<FormValues>();
  const companies = departments.data?.filter((item) => item.organization_type === "COMPANY") ?? [];
  const tree = useMemo(() => {
    const items = departments.data ?? [];
    const children = (parentId: number | null): OrgTreeNode[] =>
      items.filter((item) => item.parent_id === parentId).map((item) => ({
        key: item.id,
        title: `${item.organization_name}${item.status !== "ACTIVE" ? "（停用）" : ""}`,
        children: children(item.id),
      }));
    return children(null);
  }, [departments.data]);
  const refresh = useCallback(() => {
    departments.reload();
    positions.reload();
    assignments.reload();
  }, [departments, positions, assignments]);
  function open(kind: "department" | "position", row?: Department | Position) {
    setError("");
    setEditor({ kind, id: row?.id });
    form.setFieldsValue(row ? {
      code: "organization_code" in row ? row.organization_code : row.position_code,
      name: "organization_name" in row ? row.organization_name : row.position_name,
      parent_id: "parent_id" in row ? row.parent_id ?? undefined : undefined,
      company_id: "company_id" in row ? row.company_id : undefined,
      status: row.status,
    } : { code: "", name: "", parent_id: undefined, company_id: undefined, status: "ACTIVE" });
  }
  async function save(values: FormValues) {
    if (!editor) return;
    setSaving(true);
    setError("");
    try {
      if (editor.kind === "department") {
        const body = {
          organization_code: values.code,
          organization_name: values.name,
          parent_id: values.parent_id ?? 0,
          status: values.status,
        };
        if (editor.id) await organizationApi.updateDepartment(editor.id, body);
        else await organizationApi.createDepartment(body);
      } else {
        const body = {
          position_code: values.code,
          position_name: values.name,
          company_id: values.company_id ?? 0,
          status: values.status,
        };
        if (editor.id) await organizationApi.updatePosition(editor.id, body);
        else await organizationApi.createPosition(body);
      }
      setEditor(null);
      refresh();
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "保存失败，请检查输入后重试。");
    } finally {
      setSaving(false);
    }
  }
  return <EntityListPage
    title="组织管理"
    description="公司下维护部门层级与职位目录，并查看当前主任职。停用部门前需先处理在职人员和下级部门。"
    actions={<Button onClick={refresh}>刷新</Button>}
  >
    {departments.loading || positions.loading ? <PageState state="loading" /> :
      departments.error || positions.error ? <PageState state="error" action={<Button onClick={refresh}>重试</Button>} /> :
      <Tabs items={[
        { key: "departments", label: "部门", children: <Space direction="vertical" style={{ width: "100%" }} size="large">
          <Button type="primary" onClick={() => open("department")}>新增部门</Button>
          <div style={{ display: "grid", gridTemplateColumns: "minmax(210px, 1fr) minmax(480px, 2fr)", gap: 24, overflowX: "auto" }}>
            <Tree treeData={tree} defaultExpandAll aria-label="部门树" />
            <Table<Department> rowKey="id" dataSource={departments.data ?? []} pagination={false} scroll={{ x: 520 }} columns={[
              { title: "部门", dataIndex: "organization_name" },
              { title: "编码", dataIndex: "organization_code" },
              { title: "状态", dataIndex: "status", render: (value: string) => <Tag color={value === "ACTIVE" ? "green" : "default"}>{value === "ACTIVE" ? "启用" : "停用"}</Tag> },
              { title: "操作", render: (_, row) => row.organization_type === "DEPARTMENT" ? <Button type="link" onClick={() => open("department", row)}>编辑</Button> : "公司根节点" },
            ]} />
          </div>
        </Space> },
        { key: "positions", label: "职位", children: <Space direction="vertical" style={{ width: "100%" }} size="large">
          <Button type="primary" onClick={() => open("position")}>新增职位</Button>
          <Table<Position> rowKey="id" dataSource={positions.data ?? []} pagination={false} scroll={{ x: 520 }} columns={[
            { title: "职位", dataIndex: "position_name" },
            { title: "编码", dataIndex: "position_code" },
            { title: "所属公司", dataIndex: "company_id", render: (value: number) => companies.find((item) => item.id === value)?.organization_name ?? value },
            { title: "状态", dataIndex: "status", render: (value: string) => value === "ACTIVE" ? "启用" : "停用" },
            { title: "操作", render: (_, row) => <Button type="link" onClick={() => open("position", row)}>编辑</Button> },
          ]} />
        </Space> },
        { key: "assignments", label: "员工任职", children: <Space direction="vertical" style={{ width: "100%" }} size="large">
          <Select
            aria-label="筛选部门"
            allowClear
            placeholder="全部部门"
            style={{ width: 240 }}
            value={assignmentDepartmentId}
            options={(departments.data ?? []).filter((row) => row.organization_type === "DEPARTMENT").map((row) => ({ value: row.id, label: row.organization_name }))}
            onChange={(value) => { setAssignmentDepartmentId(value); setAssignmentPage(1); }}
          />
          {assignments.error ? <PageState state="error" action={<Button onClick={assignments.reload}>重试</Button>} /> :
            <Table rowKey="person_id" loading={assignments.loading} dataSource={assignments.data?.items ?? []}
              pagination={{ current: assignmentPage, pageSize: 50, total: assignments.data?.total ?? 0, onChange: setAssignmentPage, showSizeChanger: false }}
              scroll={{ x: 600 }} columns={[
                { title: "工号", dataIndex: "employee_no", render: (value: string | null) => value ?? "—" },
                { title: "姓名", dataIndex: "name" },
                { title: "主部门", dataIndex: "department_name" },
                { title: "职位", dataIndex: "position_name", render: (value: string | null) => value ?? "—" },
              ]} />}
        </Space> },
      ]} />}
    <Modal title={`${editor?.id ? "编辑" : "新增"}${editor?.kind === "position" ? "职位" : "部门"}`} open={editor !== null} onCancel={() => setEditor(null)} onOk={() => void form.submit()} okText="保存" confirmLoading={saving} destroyOnHidden>
      {error && <Alert type="error" title={error} showIcon style={{ marginBottom: 16 }} />}
      <Form form={form} layout="vertical" onFinish={(values) => void save(values)}>
        <Form.Item name="code" label="编码" rules={[{ required: true }]}><Input /></Form.Item>
        <Form.Item name="name" label="名称" rules={[{ required: true }]}><Input /></Form.Item>
        {editor?.kind === "department" ? <Form.Item name="parent_id" label="上级公司或部门" rules={[{ required: true }]}><Select options={(departments.data ?? []).filter((row) => row.status === "ACTIVE" && row.id !== editor.id).map((row) => ({ value: row.id, label: row.organization_name }))} /></Form.Item> :
          <Form.Item name="company_id" label="所属公司" rules={[{ required: true }]}><Select options={companies.map((row) => ({ value: row.id, label: row.organization_name }))} /></Form.Item>}
        <Form.Item name="status" label="状态"><Select options={[{ value: "ACTIVE", label: "启用" }, { value: "INACTIVE", label: "停用" }]} /></Form.Item>
      </Form>
    </Modal>
  </EntityListPage>;
}
