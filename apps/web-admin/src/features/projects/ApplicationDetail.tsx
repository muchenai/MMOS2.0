import { useCallback, useState } from "react";
import { Alert, Button, Descriptions, Form, Input, Space, Tag } from "antd";
import { ObjectDetailPage } from "@enterprise-erp/ui";
import { api, type Schema } from "./api";
import { useMutation, useResource } from "./useResource";
import { ResourceState } from "./ResourceState";

export function ApplicationDetail({
  id,
  navigate,
}: {
  id: number;
  navigate: (path: string) => void;
}) {
  const state = useResource(
    useCallback((signal: AbortSignal) => api.application(id, signal), [id]),
  );
  const mutation = useMutation(state.deny);
  const [editing, setEditing] = useState(false);
  const refresh = () => {
    setEditing(false);
    state.reload();
  };
  if (!state.data) return <ResourceState error={state.error} reload={refresh} />;
  const application = state.data;
  const snapshot = application.snapshot as Record<string, unknown>;
  const editable = application.status === "EDITING" || application.status === "RETURNED";
  return (
    <ObjectDetailPage
      title={String(snapshot.project_name ?? snapshot.name ?? "立项申请")}
      description={`申请 #${application.id} · 来源需求 ${application.requirement_id}`}
      actions={
        <Space wrap>
          <Button onClick={() => navigate("/available-requirements")}>返回需求池</Button>
          <Button onClick={refresh}>刷新申请</Button>
          {editable && <Button onClick={() => setEditing((value) => !value)}>{editing ? "取消编辑" : "编辑申请"}</Button>}
          {editable && (
            <Button type="primary" loading={mutation.pending} onClick={() => void mutation.run(() => api.submitApplication(id, application.version), refresh)}>
              提交审核
            </Button>
          )}
          {editable && (
            <Button danger loading={mutation.pending} onClick={() => void mutation.run(() => api.withdrawApplication(id, application.version, "PM 撤回申请"), refresh)}>
              撤回申请
            </Button>
          )}
        </Space>
      }
    >
      <Descriptions bordered items={[
        { key: "status", label: "状态", children: <Tag>{application.status}</Tag> },
        { key: "pm", label: "责任 PM", children: application.responsible_pm_id },
        { key: "version", label: "版本", children: application.version },
      ]} />
      {mutation.error && <Alert type="error" title={mutation.error.message} />}
      {editing ? (
        <Form
          layout="vertical"
          initialValues={{
            project_name: snapshot.project_name ?? snapshot.name ?? "",
            purpose: snapshot.purpose ?? "",
          }}
          onFinish={(values: Schema["ApplicationUpdate"]) =>
            void mutation.run(
              () => api.updateApplication(id, { ...values, version: application.version }),
              refresh,
            )
          }
        >
          <Form.Item name="project_name" label="项目名称" rules={[{ required: true }]}><Input /></Form.Item>
          <Form.Item name="purpose" label="创建用途" rules={[{ required: true }]}><Input.TextArea /></Form.Item>
          <Button type="primary" htmlType="submit" loading={mutation.pending}>保存申请</Button>
        </Form>
      ) : (
        <Descriptions bordered column={1} items={[
          { key: "name", label: "项目名称", children: String(snapshot.project_name ?? snapshot.name ?? "") },
          { key: "purpose", label: "创建用途", children: String(snapshot.purpose ?? "") },
        ]} />
      )}
    </ObjectDetailPage>
  );
}
