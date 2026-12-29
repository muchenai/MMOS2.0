import { useCallback } from "react";
import { Alert, Button, Form, Input, Space } from "antd";
import { customerCompaniesApi } from "./customerCompaniesApi";
import { CompanySelect } from "./CompanySelect";
import { companyLabel } from "./customerContactDefinitions";
import { useMutation, useResource } from "./useResource";
import { ResourceState } from "./ResourceState";
import type { Schema } from "./api";

export function ProjectCompanyEditor({ projectId, customerId, onSaved, onCancel, onDenied }: { projectId: number; customerId: number; onSaved: () => void; onCancel?: () => void; onDenied: (error: Error) => void }) {
  const state = useResource(useCallback((signal: AbortSignal) => customerCompaniesApi.project(projectId, signal), [projectId]), { refreshOnPermissionsChanged: true });
  const mutation = useMutation(onDenied);
  if (!state.data) return <ResourceState error={state.error} reload={state.reload} />;
  if (!state.data.can_change_company) return <Alert type="warning" title="当前无公司主体更正权限" />;
  return <Form layout="vertical" initialValues={{ company_id: state.data.company_id, reason: "" }} disabled={mutation.pending} onFinish={(fields: Schema["ProjectCompanyUpdate"]) => void mutation.run(() => customerCompaniesApi.correctProject(projectId, { company_id: fields.company_id ?? null, version: state.data!.project_version, reason: fields.reason.trim() }), onSaved)}>
    <Space orientation="vertical" style={{ width: "100%", marginBottom: 16 }}>
      <span>当前主体：{companyLabel(state.data.company_snapshot)}</span>
      <Alert type="warning" showIcon title="更换主体会清空不属于新主体的项目联系人" description="存在验收或开票记录时，请先完成对应业务的更正处理。" />
    </Space>
    <Form.Item name="company_id" label="目标公司主体"><CompanySelect customerId={customerId} projectId={projectId} initialLabel={companyLabel(state.data.company_snapshot)} /></Form.Item>
    <Form.Item name="reason" label="更正依据" rules={[{ required: true, whitespace: true, message: "请填写核对依据" }, { max: 2000 }]}><Input.TextArea rows={3} maxLength={2000} placeholder="填写合同、业务记录或核实结果" /></Form.Item>
    {mutation.error && <Alert type="error" title={mutation.error.message} showIcon style={{ marginBottom: 16 }} />}
    <div className="customer-modal-actions">
      {onCancel && <Button disabled={mutation.pending} onClick={onCancel}>取消</Button>}
      <Button type="primary" htmlType="submit" loading={mutation.pending}>保存公司主体</Button>
    </div>
  </Form>;
}
