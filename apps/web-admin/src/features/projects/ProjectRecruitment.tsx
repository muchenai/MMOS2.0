import { useCallback, useRef } from "react";
import { Alert, Button, Card, Form, Input, InputNumber, Space, Table, Tag, Typography } from "antd";
import { erpApi } from "../../shared/api/client";
import { result } from "./api";
import { ResourceState } from "./ResourceState";
import { useMutation, useResource } from "./useResource";

export function ProjectRecruitment({ projectId, canEdit, canRetry = canEdit, operating }: {
  projectId: number; canEdit: boolean; canRetry?: boolean; operating: boolean;
}) {
  const state = useResource(useCallback((signal: AbortSignal) => result(erpApi.GET(
    "/api/v1/annotation-projects/projects/{project_id}/recruitment-demands",
    { params: { path: { project_id: projectId } }, signal },
  )), [projectId]));
  const mutation = useMutation(state.deny);
  const [form] = Form.useForm<{ headcount: number; requirement_text: string }>();
  const attempt = useRef<{ content: string; key: string } | null>(null);
  if (!state.data) return <ResourceState error={state.error} reload={state.reload} />;
  return <Card title="执行招聘" size="small" >
    <Alert type="info" showIcon title="招聘需求同步" description="需求先保存在系统中，是否发送以投递状态为准；外部接口未配置时显示“未配置”。" />
    {canEdit && operating && <Form form={form} layout="vertical" onFinish={(values) => {
      if (!canEdit || !operating) return;
      const content = JSON.stringify(values);
      if (!attempt.current || attempt.current.content !== content)
        attempt.current = { content, key: crypto.randomUUID() };
      void mutation.run(() => result(erpApi.POST(
        "/api/v1/annotation-projects/projects/{project_id}/recruitment-demands",
        { params: { path: { project_id: projectId } }, body: { ...values, idempotency_key: attempt.current!.key } },
      )), () => { attempt.current = null; form.resetFields(); state.reload(); });
    }}>
      <Space wrap align="start">
        <Form.Item name="headcount" label="需求人数" rules={[{ required: true, message: "请输入需求人数" }]}><InputNumber min={1} max={10000} precision={0} disabled={mutation.pending} /></Form.Item>
        <Form.Item name="requirement_text" label="人员要求" rules={[{ required: true, whitespace: true, message: "请填写人员要求" }, { max: 4000 }]}><Input.TextArea rows={2} maxLength={4000} disabled={mutation.pending} style={{ width: 360, maxWidth: "80vw" }} /></Form.Item>
      </Space>
      {mutation.error && <Alert type="error" title={mutation.error.message} />}
      <div><Button type="primary" htmlType="submit" loading={mutation.pending}>提交招聘需求</Button></div>
    </Form>}
    <Table rowKey="demand_id" size="small" pagination={false} dataSource={state.data} columns={[
      { title: "需求", dataIndex: "requirement_text", render: (value: string) => <Typography.Text>{value}</Typography.Text> },
      { title: "人数", dataIndex: "headcount" },
      { title: "已到位", dataIndex: "confirmed_count" },
      { title: "投递", dataIndex: "dispatch_status", render: (value: string) => <Tag>{value === "NOT_CONFIGURED" ? "未配置" : value === "FAILED" ? "失败" : value === "SENT" ? "已发送" : value === "SENDING" ? "发送中" : "待发送"}</Tag> },
      { title: "操作", key: "action", render: (_, row) => row.can_retry && canRetry && operating ? <Button loading={mutation.pending} onClick={() => void mutation.run(() => result(erpApi.POST(
        "/api/v1/annotation-projects/projects/{project_id}/recruitment-demands/{demand_id}/retry",
        { params: { path: { project_id: projectId, demand_id: row.demand_id } } },
      )), state.reload)}>重试</Button> : null },
    ]} />
  </Card>;
}
