import { useCallback } from "react";
import { Alert, Button, Card, Form, Input, Space } from "antd";
import { erpApi } from "../../shared/api/client";
import { result } from "./api";
import { useResource, useMutation } from "./useResource";
import { ResourceState } from "./ResourceState";

export function ProjectOutputConfig({ projectId }: { projectId: number }) {
  const state = useResource(useCallback((signal: AbortSignal) => result(erpApi.GET("/api/v1/annotation-projects/projects/{project_id}/output-config", { params: { path: { project_id: projectId } }, signal })), [projectId]));
  const mutation = useMutation(state.deny);
  if (!state.data) return <ResourceState error={state.error} reload={state.reload} />;
  const config = state.data;
  return <Card title="产出数据配置" size="small">
    <Alert type="info" showIcon title="飞书多维表格采集尚未接入" description="每个项目可配置独立的产出表格。后续确定日期、产出及记录更新字段后启用采集；7 天提醒按自然日计算，无产出时从开始执行日期起算。" />
    <Form key={config.version} layout="vertical" initialValues={{ table_url: config.table_url }} onFinish={(values: { table_url: string }) => void mutation.run(() => result(erpApi.PUT("/api/v1/annotation-projects/projects/{project_id}/output-config", { params: { path: { project_id: projectId } }, body: { version: config.version, table_url: values.table_url || "" } })), state.reload)}>
      <Form.Item name="table_url" label="飞书产出表格链接" rules={[{ max: 2000, message: "链接不能超过 2000 字" }]}><Input disabled={!config.can_edit || mutation.pending} placeholder="https://…feishu.cn/base/…" /></Form.Item>
      {mutation.error && <Alert type="error" title={mutation.error.message} />}
      <Space>{config.can_edit && <Button htmlType="submit" loading={mutation.pending}>保存产出配置</Button>}<Button onClick={state.reload}>刷新配置</Button></Space>
    </Form>
  </Card>;
}
