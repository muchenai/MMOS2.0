import { useCallback, useEffect, useState } from "react";
import { Alert, Button, Flex, Form, Input, InputNumber, Modal, Select, Space, Typography, message } from "antd";
import { contractScenariosApi } from "../contracts/contractScenariosApi";
import { ApiError } from "../projects/api";
import { ResourceState } from "../projects/ResourceState";
import { useMutation, useResource } from "../projects/useResource";
import { externalPeopleApi } from "./api";

export function ProjectExternalPeopleTools({ projectId, onDenied, onApplied }: { projectId: number; onDenied: (error: Error) => void; onApplied: () => void }) {
  const state = useResource(useCallback((signal: AbortSignal) => externalPeopleApi.reconcileCapabilities(projectId, signal), [projectId]), { refreshOnPermissionsChanged: true });
  const [open, setOpen] = useState(false);
  const [ptOpen, setPtOpen] = useState(false);
  const capabilityDenied = state.error instanceof ApiError && [403, 404].includes(state.error.status);
  useEffect(() => {
    if (state.error instanceof ApiError && state.error.status === 401) onDenied(state.error);
  }, [state.error, onDenied]);
  if (capabilityDenied) return null;
  return <Flex wrap gap={8}>
    {state.data?.can_reconcile && <Button onClick={() => setOpen(true)}>历史外部人员补齐</Button>}
    {state.data?.can_submit_part_time_exception && <Button onClick={() => setPtOpen(true)}>提报纯兼职例外签约</Button>}
    {state.error && <ResourceState error={state.error} reload={state.reload} />}
    {open && state.data?.can_reconcile && <ReconcileDialog key={projectId} projectId={projectId} onClose={() => setOpen(false)} onDenied={error => { setOpen(false); state.deny(error); if (error instanceof ApiError && error.status === 401) onDenied(error); }} onApplied={() => { setOpen(false); onApplied(); }} />}
    {ptOpen && state.data?.can_submit_part_time_exception && <PartTimeExceptionSubmitDialog key={`pt-${projectId}`} projectId={projectId} onClose={() => setPtOpen(false)} onDenied={error => { setPtOpen(false); state.deny(error); if (error instanceof ApiError && error.status === 401) onDenied(error); }} />}
  </Flex>;
}

interface PartTimeSubmitFormValues {
  external_subject_id?: number;
  signer_name: string;
  signer_mobile?: string;
  signer_id_number?: string;
  signer_address?: string;
  pay_unit: "DAILY" | "HOURLY" | "MONTHLY";
  salary_amount?: number;
  reason: string;
}

function PartTimeExceptionSubmitDialog({
  projectId,
  onClose,
  onDenied,
}: {
  projectId: number;
  onClose: () => void;
  onDenied: (error: Error) => void;
}) {
  const [form] = Form.useForm<PartTimeSubmitFormValues>();
  const mutation = useMutation(onDenied);
  const loadExternalPeople = useCallback(
    (signal: AbortSignal) =>
      externalPeopleApi.list({ search: "", project_id: projectId, offset: 0, limit: 50 }, signal),
    [projectId],
  );
  const extState = useResource(loadExternalPeople, { refreshOnPermissionsChanged: true });
  const extItems = extState.data?.items ?? [];

  async function handleSubmit(values: PartTimeSubmitFormValues) {
    await mutation.run(
      () =>
        contractScenariosApi.submitPartTimeExceptions({
          project_id: projectId,
          items: [
            {
              external_subject_id: values.external_subject_id ?? null,
              signer_name: values.signer_name.trim(),
              signer_mobile: values.signer_mobile?.trim() ?? "",
              signer_id_number: values.signer_id_number?.trim() ?? "",
              signer_address: values.signer_address?.trim() ?? "",
              pay_unit: values.pay_unit,
              salary_amount: values.salary_amount ?? null,
              reason: values.reason.trim(),
            },
          ],
        }),
      res => {
        if (res.created_count > 0) {
          message.success("已提报至人事审核（纯兼职例外签约需由人事核实并发起签署）");
          onClose();
        } else if (res.duplicate_count > 0) {
          message.warning(res.results?.[0]?.message || "该项目已存在同一人员待审提报");
        } else {
          message.error(res.results?.[0]?.message || "提报失败，请检查填写内容");
        }
      },
    );
  }

  return (
    <Modal
      open
      title="提报纯兼职例外签约"
      okText="提交人事审核"
      cancelText="取消"
      confirmLoading={mutation.pending}
      onCancel={() => {
        if (!mutation.pending) onClose();
      }}
      onOk={() => form.submit()}
    >
      <Alert
        type="info"
        showIcon
        style={{ marginBottom: 12 }}
        title="仅提报待人事审核，无直接发合同或电子签章权限"
        description="纯兼职默认免签；提报后将进入人事「兼职例外待审」队列，由人事核实身份与首签甲方后再决定是否发放兼职协议，不会创建内部候选人或员工档案。"
      />
      {extState.error && (
        <Alert type="error" showIcon title={extState.error.message} style={{ marginBottom: 12 }} />
      )}
      {mutation.error && (
        <Alert type="error" showIcon title={mutation.error.message} style={{ marginBottom: 12 }} />
      )}
      <Form
        form={form}
        layout="vertical"
        disabled={mutation.pending}
        initialValues={{ pay_unit: "DAILY" }}
        onFinish={handleSubmit}
      >
        <Form.Item label="从本项目外部人员库选择（可选）" name="external_subject_id">
          <Select
            allowClear
            showSearch
            optionFilterProp="label"
            loading={extState.loading}
            placeholder="选择本项目外部人员，或下方直接手填"
            options={extItems.map(item => ({
              value: item.id,
              label: `${item.display_name}（${item.subject_code}）`,
            }))}
            onChange={val => {
              const found = extItems.find(item => item.id === val);
              if (found) {
                form.setFieldValue("signer_name", found.display_name);
              }
            }}
          />
        </Form.Item>
        <Form.Item
          label="签署人姓名"
          name="signer_name"
          rules={[{ required: true, whitespace: true, message: "请填写签署人姓名" }]}
        >
          <Input maxLength={128} />
        </Form.Item>
        <Form.Item label="手机号（供人事核实）" name="signer_mobile">
          <Input maxLength={32} />
        </Form.Item>
        <Form.Item label="身份证号（供人事核实）" name="signer_id_number">
          <Input maxLength={64} />
        </Form.Item>
        <Form.Item label="通讯地址" name="signer_address">
          <Input maxLength={255} />
        </Form.Item>
        <Space wrap>
          <Form.Item label="计薪方式" name="pay_unit">
            <Select
              style={{ width: 140 }}
              options={[
                { value: "DAILY", label: "日薪" },
                { value: "HOURLY", label: "时薪" },
                { value: "MONTHLY", label: "月薪" },
              ]}
            />
          </Form.Item>
          <Form.Item label="报酬金额" name="salary_amount">
            <InputNumber min={1} precision={2} style={{ width: 160 }} />
          </Form.Item>
        </Space>
        <Form.Item
          label="申请例外签约原因"
          name="reason"
          rules={[{ required: true, whitespace: true, message: "请填写申请原因" }]}
        >
          <Input.TextArea rows={3} maxLength={500} placeholder="说明需要破例签署兼职协议的业务原因" />
        </Form.Item>
      </Form>
    </Modal>
  );
}

function ReconcileDialog({ projectId, onClose, onDenied, onApplied }: { projectId: number; onClose: () => void; onDenied: (error: Error) => void; onApplied: () => void }) {
  const [preview, setPreview] = useState<Awaited<ReturnType<typeof externalPeopleApi.reconcile>>>();
  const mutation = useMutation(onDenied);
  return <Modal open title="历史外部人员补齐" footer={null} onCancel={onClose}>
    <Typography.Paragraph>仅补齐当前项目已有的有效外部产出记录。先预览数量，确认后才应用。</Typography.Paragraph>
    {preview && <Alert type="info" showIcon title={`新建 ${preview.created} 人，关联 ${preview.linked} 条，跳过 ${preview.skipped} 条`} style={{ marginBottom: 16 }} />}
    {mutation.error && <Alert type="error" showIcon title={mutation.error.message} style={{ marginBottom: 16 }} />}
    <Space wrap>
      <Button loading={mutation.pending} disabled={mutation.pending} onClick={() => { setPreview(undefined); void mutation.run(() => externalPeopleApi.reconcile(projectId, { apply: false }), setPreview); }}>预览补齐</Button>
      {preview?.preview_token && !mutation.error && <Button type="primary" loading={mutation.pending} disabled={mutation.pending} onClick={() => {
        const previewToken = preview.preview_token;
        if (!previewToken) return;
        void mutation.run(() => externalPeopleApi.reconcile(projectId, { apply: true, preview_token: previewToken }), result => { if (result.applied) onApplied(); else setPreview(result); });
      }}>确认应用补齐</Button>}
      <Button onClick={onClose}>取消</Button>
    </Space>
  </Modal>;
}
