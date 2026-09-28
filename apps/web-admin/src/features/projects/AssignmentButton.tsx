import { useCallback, useState } from "react";
import { Alert, Button, Form, Input, Modal, Select, Space, Table } from "antd";
import { api, type Schema } from "./api";
import { ResourceState } from "./ResourceState";
import { useMutation, useResource } from "./useResource";
import { RemoteSelect } from "./RemoteSelect";

export function AssignmentButton({ person, onChanged }: { person: { id: number; name: string }; onChanged?: () => void }) {
  const [open, setOpen] = useState(false);
  return <><Button onClick={() => setOpen(true)}>任职管理</Button>{open && <AssignmentDialog person={person} onChanged={onChanged} onClose={() => setOpen(false)} />}</>;
}

function AssignmentDialog({ person, onChanged, onClose }: { person: { id: number; name: string }; onChanged?: () => void; onClose: () => void }) {
  const [form] = Form.useForm<Schema["AssignmentInput"]>();
  const loader = useCallback(async (signal: AbortSignal) => {
    const [history, departments, positions] = await Promise.all([
      api.assignmentHistory(person.id, signal), api.departments(signal), api.positions(signal),
    ]);
    return { history, departments, positions };
  }, [person.id]);
  const state = useResource(loader);
  const mutation = useMutation(state.deny);
  const [departmentId, setDepartmentId] = useState<number>();
  return <Modal title={`${person.name} · 任职管理`} open footer={null} width={760} onCancel={onClose} destroyOnHidden>
    {!state.data ? <ResourceState error={state.error} reload={state.reload} /> : <>
      <Form form={form} layout="vertical" initialValues={{ organization_id: undefined, position_id: null, manager_id: null, reason: "" }}
        onFinish={(values) => void mutation.run(() => api.changeAssignment(person.id, values), () => { form.resetFields(); state.reload(); onChanged?.(); })}>
        <Form.Item name="organization_id" label="部门" rules={[{ required: true, message: "请选择部门" }]}>
          <Select options={state.data.departments.filter((item) => item.status === "ACTIVE").map((item) => ({ value: item.organization_id, label: item.organization_name }))}
            onChange={(value: number) => { setDepartmentId(value); form.setFieldValue("position_id", null); }} />
        </Form.Item>
        <Form.Item name="position_id" label="职位"><Select allowClear options={state.data.positions.filter((item) => item.status === "ACTIVE" && item.organization_id === departmentId).map((item) => ({ value: item.position_id, label: item.position_name }))} /></Form.Item>
        <Form.Item name="manager_id" label="主管"><RemoteSelect kind="hrPeople" excludeId={person.id} /></Form.Item>
        <Form.Item name="reason" label="变更原因" rules={[{ required: true, whitespace: true, message: "请填写变更原因" }]}><Input.TextArea maxLength={500} showCount /></Form.Item>
        {mutation.error && <Alert type="error" title={mutation.error.message} />}
        <Space><Button type="primary" htmlType="submit" loading={mutation.pending}>保存任职</Button><Button onClick={onClose}>关闭</Button></Space>
      </Form>
      <Table rowKey="assignment_id" style={{ marginTop: 24 }} dataSource={state.data.history.items} pagination={false} scroll={{ x: 650 }}
        columns={[{ title: "生效日期", dataIndex: "effective_from" }, { title: "结束日期", dataIndex: "effective_to", render: (value: string | null) => value ?? "当前" },
          { title: "部门", dataIndex: "organization_name" }, { title: "职位", dataIndex: "position_name" }, { title: "主管", dataIndex: "manager_name" }, { title: "原因", dataIndex: "change_reason" }]} />
    </>}
  </Modal>;
}
