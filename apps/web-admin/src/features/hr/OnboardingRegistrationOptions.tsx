import { useCallback, useDeferredValue, useState } from "react";
import { Form, Select } from "antd";
import { useResource } from "../projects/useResource";
import { hrApi, type LocalRegistrationInput, type LocalRegistrationOptionKind } from "./api";
import { onboardingContractTypePreview, onboardingEmploymentTypeOptions } from "./employmentTypeLabels";

type Option = { value: number; label: string };

export function RegistrationSelect({
  onboardingId, kind, departmentId, label, value, onChange, busy,
  loadOptions = hrApi.localRegistrationOptions, initialOption,
}: {
  onboardingId: number;
  kind: LocalRegistrationOptionKind;
  departmentId?: number;
  label: string;
  value?: number;
  busy: boolean;
  onChange?: (value?: number) => void;
  loadOptions?: typeof hrApi.localRegistrationOptions;
  initialOption?: { id: number; label: string } | null;
}) {
  const [search, setSearch] = useState("");
  const [selected, setSelected] = useState<Option>();
  const deferredSearch = useDeferredValue(search);
  const disabled = (kind === "positions" || kind === "managers") && !departmentId;
  const load = useCallback((signal: AbortSignal) =>
    disabled ? Promise.resolve([]) :
      loadOptions(onboardingId, kind, departmentId, deferredSearch.trim(), signal),
    [loadOptions, onboardingId, kind, departmentId, deferredSearch, disabled]);
  const result = useResource(load, { refreshOnPermissionsChanged: true });
  const options = result.data?.map(row => ({ value: row.id, label: row.label })) ?? [];
  const current = selected?.value === value && selected
    ? selected : initialOption?.id === value && initialOption
      ? { value: initialOption.id, label: initialOption.label } : undefined;
  if (current && !options.some(option => option.value === value)) options.unshift(current);
  return <Select<number, Option> aria-label={label} allowClear disabled={disabled || busy}
    placeholder={disabled ? "请先选择部门" : `输入名称搜索${label}`}
    value={value} options={options} loading={result.loading}
    status={result.error ? "error" : undefined}
    notFoundContent={result.loading ? "正在查询…" : result.error ? "无法读取选项" : "没有符合条件的选项"}
    showSearch={{ filterOption: false, onSearch: setSearch }}
    onChange={(next, option) => {
      setSelected(!Array.isArray(option) ? option : undefined);
      setSearch("");
      onChange?.(next);
    }} />;
}

export function OnboardingRegistrationOptions({ onboardingId, busy }: { onboardingId: number; busy: boolean }) {
  const form = Form.useFormInstance<LocalRegistrationInput>();
  const departmentId = Form.useWatch("department_id", form);
  const employmentType = Form.useWatch("employment_type", form);
  return <>
    <Form.Item
      name="employment_type"
      label="用工类型"
      extra={`对应合同类型：${onboardingContractTypePreview(employmentType)}`}
    >
      <Select aria-label="用工类型" allowClear placeholder="请确认用工类型" options={onboardingEmploymentTypeOptions} />
    </Form.Item>
    <Form.Item name="department_id" label="部门" rules={[{ required: true, message: "请选择部门" }]}>
      <RegistrationSelect onboardingId={onboardingId} busy={busy} kind="departments" label="部门"
        onChange={() => form.setFieldsValue({ position_id: undefined, manager_id: undefined })} />
    </Form.Item>
    <Form.Item name="position_id" label="岗位" rules={[{ required: true, message: "请选择岗位" }]}>
      <RegistrationSelect key={departmentId} onboardingId={onboardingId} busy={busy} kind="positions"
        departmentId={departmentId} label="岗位" />
    </Form.Item>
    <Form.Item name="work_location_id" label="工作地点" rules={[{ required: true, message: "请选择工作地点" }]}>
      <RegistrationSelect onboardingId={onboardingId} busy={busy} kind="work_locations" label="工作地点" />
    </Form.Item>
    <Form.Item name="manager_id" label="直属经理" rules={[{ required: true, message: "请选择直属经理" }]}>
      <RegistrationSelect key={departmentId} onboardingId={onboardingId} busy={busy} kind="managers"
        departmentId={departmentId} label="直属经理" />
    </Form.Item>
  </>;
}
