import { useCallback, useState } from "react";
import { Alert, Button, Form, Input, Select, Space, Spin } from "antd";
import { ApiError } from "../projects/api";
import { ResourceState } from "../projects/ResourceState";
import { useMutation, useResource } from "../projects/useResource";
import { hrApi, type OnboardingPreparation, type OnboardingPreparationInput } from "./api";
import { onboardingContractTypePreview, onboardingEmploymentTypeOptions } from "./employmentTypeLabels";
import { RegistrationSelect } from "./OnboardingRegistrationOptions";

type FormValues = Omit<OnboardingPreparationInput, "expected_version">;

const intents = [
  { value: "PENDING", label: "待确认" },
  { value: "CONFIRMED", label: "确认入职" },
  { value: "DECLINED", label: "不入职" },
];

export function OnboardingPreparationPanel({ onboardingId, busy, onSaved, onCancel }: {
  onboardingId: number;
  busy: boolean;
  onSaved: () => void;
  onCancel?: () => void;
}) {
  const load = useCallback((signal: AbortSignal) => hrApi.onboardingPreparation(onboardingId, signal), [onboardingId]);
  const state = useResource(load, { refreshOnPermissionsChanged: true });
  const [saved, setSaved] = useState(false);
  return <section className="onboarding-dialog__panel" aria-label="人事维护">
    <h3 className="onboarding-dialog__heading">入职意愿及任职信息</h3>
    {saved && <Alert type="success" showIcon title="人事办理信息已保存" />}
    {state.error ? <ResourceState error={state.error} reload={state.reload} /> : !state.data ? <Spin /> :
      <PreparationForm key={state.data.version} onboardingId={onboardingId} current={state.data}
        busy={busy} reload={() => { setSaved(false); state.reload(); }} deny={state.deny}
        onSaved={() => { setSaved(true); state.reload(); onSaved(); }} onCancel={onCancel} />}
  </section>;
}

function PreparationForm({ onboardingId, current, busy, onSaved, onCancel, reload, deny }: {
  onboardingId: number;
  current: OnboardingPreparation;
  busy: boolean;
  onSaved: () => void;
  onCancel?: () => void;
  reload: () => void;
  deny: (error: Error) => void;
}) {
  const [form] = Form.useForm<FormValues>();
  const departmentId = Form.useWatch("department_id", form) ?? undefined;
  const employmentType = Form.useWatch("employment_type", form);
  const mutation = useMutation(deny);
  const stale = mutation.error instanceof ApiError && mutation.error.status === 409;
  const disabled = busy || mutation.pending || stale;
  const options = {
    onboardingId,
    busy: disabled,
    loadOptions: hrApi.onboardingPreparationOptions,
  };
  return <Form<FormValues> form={form} layout="vertical" disabled={disabled} initialValues={{
    hiring_intent: current.hiring_intent,
    employment_type: current.employment_type ?? undefined,
    department_id: current.department?.id,
    position_id: current.position?.id,
    work_location_id: current.work_location?.id,
    manager_id: current.manager?.id,
  }} onFinish={values => void mutation.run(() => hrApi.saveOnboardingPreparation(onboardingId, {
    ...values,
    expected_version: current.version,
    reason: values.reason.trim(),
    ...(values.employment_type !== undefined || current.employment_type != null
      ? { employment_type: values.employment_type ?? null }
      : {}),
    department_id: values.department_id ?? null,
    position_id: values.position_id ?? null,
    work_location_id: values.work_location_id ?? null,
    manager_id: values.manager_id ?? null,
  }), onSaved)}>
    {current.fields_to_review.length > 0 && <Alert type="warning" showIcon
      title={`原有选项已不可用，请核对 ${current.fields_to_review.join("、")}`} />}
    <Form.Item name="hiring_intent" label="入职意愿" rules={[{ required: true }]}>
      <Select aria-label="入职意愿" options={intents} />
    </Form.Item>
    <Form.Item
      name="employment_type"
      label="用工类型"
      extra={`对应合同类型：${onboardingContractTypePreview(employmentType)}`}
    >
      <Select aria-label="用工类型" allowClear placeholder="请确认用工类型" options={onboardingEmploymentTypeOptions} />
    </Form.Item>
    <Form.Item name="department_id" label="部门">
      <RegistrationSelect {...options} kind="departments" label="部门" initialOption={current.department}
        onChange={() => form.setFieldsValue({ position_id: undefined, manager_id: undefined })} />
    </Form.Item>
    <Form.Item name="position_id" label="岗位">
      <RegistrationSelect key={departmentId} {...options} kind="positions" label="岗位"
        departmentId={departmentId} initialOption={current.position} />
    </Form.Item>
    <Form.Item name="work_location_id" label="工作地点">
      <RegistrationSelect {...options} kind="work_locations" label="工作地点" initialOption={current.work_location} />
    </Form.Item>
    <Form.Item name="manager_id" label="直属经理">
      <RegistrationSelect key={departmentId} {...options} kind="managers" label="直属经理"
        departmentId={departmentId} initialOption={current.manager} />
    </Form.Item>
    <Form.Item name="reason" label="保存原因"
      rules={[{ required: true, whitespace: true, message: "请填写保存原因" }]}>
      <Input.TextArea maxLength={500} placeholder="请填写本次人事办理信息修改或核对原因" />
    </Form.Item>
    <Space
      orientation="vertical"
      style={{
        position: "sticky",
        bottom: 0,
        zIndex: 2,
        width: "100%",
        background: "#fff",
        padding: "10px 0 4px",
        borderTop: "1px solid #f0f0f0",
      }}
    >
      {mutation.error && <Alert type={stale ? "warning" : "error"} showIcon title={mutation.error.message} />}
      <Space wrap>
        <Button type="primary" htmlType="submit" loading={mutation.pending}>保存人事办理信息</Button>
        {onCancel && <Button disabled={mutation.pending} onClick={onCancel}>收起</Button>}
        {stale && <Button disabled={false} onClick={reload}>重新读取</Button>}
      </Space>
    </Space>
  </Form>;
}
