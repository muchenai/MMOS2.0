import { useCallback } from "react";
import { Alert, Button, Descriptions, Form, Input, Select, Space, Tag, Typography } from "antd";
import { ObjectDetailPage } from "@enterprise-erp/ui";
import { api, type Schema } from "./api";
import { RemoteSelect } from "./RemoteSelect";
import { useMutation, useResource } from "./useResource";
import { ResourceState } from "./ResourceState";

type ApplicationFields = Omit<Schema["ApplicationUpdate"], "version">;

const textFields: { name: keyof ApplicationFields; label: string; required?: boolean }[] = [
  { name: "project_name", label: "项目名称", required: true },
  { name: "main_project_name", label: "主项目名称" },
  { name: "customer_manager", label: "客户经理" },
  { name: "task_type", label: "任务类型", required: true },
  { name: "terminal", label: "终端" },
  { name: "security_level", label: "密级", required: true },
  { name: "pa", label: "PA" },
  { name: "qa_lead", label: "QA 负责人" },
  { name: "deputy_pm", label: "代理 PM" },
  { name: "mentor_pm", label: "带教 PM" },
  { name: "project_tag", label: "项目标记" },
];

export function ApplicationDetail({ id, navigate }: { id: number; navigate: (path: string) => void }) {
  const state = useResource(useCallback((signal: AbortSignal) => api.application(id, signal), [id]));
  const mutation = useMutation(state.deny);
  const [form] = Form.useForm<ApplicationFields>();
  if (!state.data) return <ResourceState error={state.error} reload={state.reload} />;
  const application = state.data;
  const snapshot = application.snapshot as Record<string, unknown>;
  const editable = application.status === "EDITING" || application.status === "RETURNED";
  const initialValues = Object.fromEntries(
    ["project_name", "main_project_name", "customer_id", "customer_manager", "task_type",
      "start_date", "terminal", "security_level", "pa", "qa_lead", "deputy_pm", "mentor_pm",
      "risk_level", "project_tag", "purpose"].map((field) => [
      field, snapshot[field] ?? (field === "project_name" ? snapshot.name : undefined),
    ]),
  ) as ApplicationFields;
  const save = (values: ApplicationFields) =>
    api.updateApplication(id, {
      ...values,
      customer_id: values.customer_id ?? null,
      start_date: values.start_date || null,
      version: application.version,
    });
  const submit = () => {
    void form.validateFields().then((values) =>
      mutation.run(async () => {
        const saved = await save(values);
        try {
          return await api.submitApplication(id, saved.version);
        } catch (error) {
          state.reload();
          throw error;
        }
      }, state.reload),
    ).catch(() => undefined);
  };
  return (
    <ObjectDetailPage
      title={String(snapshot.project_name ?? snapshot.name ?? "立项申请")}
      description={`申请 #${application.id} · 来源需求 #${application.requirement_id}`}
      actions={<Space wrap>
        <Button onClick={() => navigate("/requirements")}>返回需求池</Button>
        <Button onClick={state.reload}>刷新申请</Button>
        {editable && <Button type="primary" loading={mutation.pending} onClick={submit}>提交审核</Button>}
        {editable && <Button danger loading={mutation.pending} onClick={() => void mutation.run(
          () => api.withdrawApplication(id, application.version, "PM 撤回申请"), state.reload,
        )}>撤回申请</Button>}
      </Space>}
    >
      <Descriptions bordered size="small" items={[
        { key: "status", label: "申请状态", children: <Tag>{application.status}</Tag> },
        { key: "application", label: "立项申请编号", children: application.id },
        { key: "requirement", label: "来源需求编号", children: application.requirement_id },
        { key: "project", label: "项目编号", children: application.project_code ?? "审核通过后自动生成" },
        { key: "project-id", label: "项目 ID", children: application.project_id ?? "审核通过后自动生成" },
        { key: "pm", label: "PM", children: String(snapshot.pm_name ?? `#${application.responsible_pm_id}`) },
        { key: "project-status", label: "项目状态", children: application.project_status ?? "立项申请中" },
      ]} />
      {typeof application.review?.reason === "string" && application.review.reason &&
        <Alert type="info" title={`审核意见：${application.review.reason}`} />}
      {mutation.error && <Alert type="error" title={mutation.error.message} />}
      <Typography.Paragraph type="secondary" style={{ marginTop: 20 }}>
        从需求带入的字段可在申请中调整；调整不会修改原需求。带 * 的字段在提交审核时必填。
      </Typography.Paragraph>
      <Form<ApplicationFields>
        key={`${application.id}-${application.version}`}
        form={form}
        layout="vertical"
        initialValues={initialValues}
        disabled={!editable || mutation.pending}
      >
        <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(260px, 1fr))", gap: "0 16px" }}>
          {textFields.slice(0, 2).map(({ name, label, required }) => (
            <Form.Item key={name} name={name} label={label} rules={required ? [{ required: true, whitespace: true }] : undefined}><Input /></Form.Item>
          ))}
          <Form.Item name="customer_id" label="客户" rules={[{ required: true }]}>
            <RemoteSelect kind="customers" initialLabel={String(snapshot.customer_name ?? "")} disabled={!editable || mutation.pending} />
          </Form.Item>
          {textFields.slice(2, 4).map(({ name, label, required }) => (
            <Form.Item key={name} name={name} label={label} rules={required ? [{ required: true, whitespace: true }] : undefined}><Input /></Form.Item>
          ))}
          <Form.Item name="start_date" label="起始日期" rules={[{ required: true }]}><Input type="date" /></Form.Item>
          {textFields.slice(4, 6).map(({ name, label, required }) => (
            <Form.Item key={name} name={name} label={label} rules={required ? [{ required: true, whitespace: true }] : undefined}><Input /></Form.Item>
          ))}
          {textFields.slice(6, 10).map(({ name, label }) => (
            <Form.Item key={name} name={name} label={label}><Input /></Form.Item>
          ))}
          <Form.Item name="risk_level" label="风险等级" rules={[{ required: true }]}>
            <Select options={["低", "中", "高"].map((value) => ({ label: value, value }))} placeholder="选择风险等级" />
          </Form.Item>
          <Form.Item name="project_tag" label="项目标记"><Input /></Form.Item>
        </div>
        <Form.Item name="purpose" label="创建用途" rules={[{ required: true, whitespace: true }]}>
          <Input.TextArea rows={3} maxLength={1000} />
        </Form.Item>
        {editable && <Button loading={mutation.pending} onClick={() => void mutation.run(
          () => save(form.getFieldsValue()), state.reload,
        )}>保存草稿</Button>}
      </Form>
    </ObjectDetailPage>
  );
}
