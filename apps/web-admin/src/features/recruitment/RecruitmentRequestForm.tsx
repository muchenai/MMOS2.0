import { useState } from "react";
import { DateInput } from "@mmos/ui";
import { Alert, Button, Col, Form, Input, InputNumber, Row, Select, Space } from "antd";
import type { RecruitmentForm, RecruitmentOptions } from "./api";
import { exclusiveSelection, validHttpUrl, validateRecruitmentDates } from "./formRules";

import { formFields } from "./fields";

const conditional = new Set<string>(["project_overview", "written_test", "test_answer", "test_reviewer_ids", "byte_account", "confidentiality", "network_security", "workplace_details", "face_verification", "own_equipment"]);
const optional = new Set<string>([...conditional, "remarks"]);
const choices = (items: { id: number; name: string }[]) => items.map(item => ({ value: item.id, label: item.name }));
const normalizeDeptName = (name: string) => name === "智能产品方案部" ? "AI产品与应用部" : name;

export function RecruitmentRequestForm({ options, initial, projectId, lockProject = true, pending, onSubmit, onCancel, onDirtyChange }: {
  options: RecruitmentOptions; initial?: RecruitmentForm; projectId?: number; lockProject?: boolean; pending: boolean;
  onSubmit: (form: RecruitmentForm) => void;
  onCancel?: () => void;
  onDirtyChange?: (dirty: boolean) => void;
}) {
  const [form] = Form.useForm<RecruitmentForm & { ownership: string }>();
  const [ownershipError, setOwnershipError] = useState("");
  const watchedOwnership = Form.useWatch("ownership", form);
  const currentOwnershipKey = lockProject && projectId ? `PROJECT:${projectId}` : (watchedOwnership ?? (initial ? `${initial.ownership_type}:${initial.ownership_id}` : projectId ? `PROJECT:${projectId}` : ""));
  const availablePositions = currentOwnershipKey.startsWith("DEPARTMENT:")
    ? options.positions.filter(pos => pos.department_id == null || pos.department_id === Number(currentOwnershipKey.split(":")[1]))
    : options.positions;
  const submit = (values: RecruitmentForm & { ownership: string }) => {
    const ownership = options.ownerships.find(item => `${item.type}:${item.id}` === (lockProject && projectId ? `PROJECT:${projectId}` : values.ownership));
    if (!ownership || !options.department_id) {
      setOwnershipError("当前需求归属已失效或无权访问，请重新选择需求归属后再提交");
      return;
    }
    setOwnershipError("");
    const normalized = { ...values, department_id: options.department_id, ownership_type: ownership.type, ownership_id: ownership.id };
    for (const [name, , kind] of formFields) {
      if (conditional.has(name) && !options.conditional_fields.includes(name)) {
        Object.assign(normalized, { [name]: kind === "people" ? [] : "" });
      }
    }
    const { ownership: selectedOwnership, ...payload } = normalized;
    void selectedOwnership;
    onSubmit(payload);
  };
  return <Form form={form} layout="vertical" disabled={pending} onValuesChange={() => onDirtyChange?.(form.isFieldsTouched())} onFinish={submit} initialValues={{
    ...initial,
    ownership: initial ? `${initial.ownership_type}:${initial.ownership_id}` : projectId ? `PROJECT:${projectId}` : undefined,
  }}>
    {ownershipError && <Alert type="error" showIcon title={ownershipError} style={{ marginBottom: 16 }} />}
    <Row gutter={24}>
      <Col xs={24} md={12}><Form.Item label="申请人"><Input value={options.applicant_name} disabled /></Form.Item></Col>
      <Col xs={24} md={12}><Form.Item label="申请部门"><Input value={normalizeDeptName(options.department_name)} disabled /></Form.Item></Col>
      <Col xs={24} md={12}><Form.Item name="work_location_ids" label="工作地点" rules={[{ required: true, message: "请选择工作地点" }]}><Select mode="multiple" showSearch optionFilterProp="label" placeholder="请选择工作地点" options={choices(options.work_locations)} /></Form.Item></Col>
      <Col xs={24} md={12}><Form.Item name="position_id" label="岗位" rules={[{ required: true, message: "请选择岗位" }]}><Select showSearch optionFilterProp="label" placeholder="请选择岗位" options={choices(availablePositions)} /></Form.Item></Col>
      <Col span={24}>{lockProject && projectId ? <Form.Item label="需求归属" htmlFor="recruitment-project"><Input id="recruitment-project" readOnly value={options.ownerships.find(item => item.type === "PROJECT" && item.id === projectId)?.name ?? initial?.ownership_id?.toString() ?? "当前项目"} /></Form.Item> : <Form.Item name="ownership" label="需求归属" rules={[{ required: true, message: "请选择需求归属" }]}><Select showSearch optionFilterProp="label" placeholder="请选择需求归属" onChange={value => {
        setOwnershipError("");
        const currentPos = form.getFieldValue("position_id");
        if (typeof value === "string" && value.startsWith("DEPARTMENT:") && currentPos) {
          const deptId = Number(value.split(":")[1]);
          const matched = options.positions.find(p => p.id === currentPos);
          if (matched && matched.department_id != null && matched.department_id !== deptId) {
            form.setFieldValue("position_id", undefined);
          }
        }
      }} options={options.ownerships.map(item => ({ value: `${item.type}:${item.id}`, label: `${normalizeDeptName(item.name)}（${item.type === "PROJECT" ? "项目" : "职能部门"}）` }))} /></Form.Item>}</Col>
      {formFields.filter(([name]) => !conditional.has(name) || options.conditional_fields.includes(name)).map(([name, label, kind, placeholder]) => {
        const required = !optional.has(name) || options.required_conditional_fields.includes(name);
        const input = kind === "number" ? <InputNumber step={1} changeOnBlur={false} aria-valuemin={1} aria-valuemax={9999} placeholder={placeholder} style={{ width: "100%" }} />
          : kind === "select" || kind === "multi" ? <Select allowClear={!required} showSearch optionFilterProp="label" mode={kind === "multi" ? "multiple" : undefined} placeholder={placeholder} options={[...new Set(options.fixed_options[name] ?? [])].map(value => ({ value, label: value }))} />
          : kind === "people" ? <Select mode="multiple" showSearch optionFilterProp="label" placeholder={placeholder} options={choices(options.reviewers)} />
          : kind === "date" ? <DateInput placeholder={placeholder} />
          : kind === "url" ? <Input maxLength={4000} placeholder={placeholder} />
          : <Input.TextArea autoSize={{ minRows: 1, maxRows: 5 }} maxLength={4000} placeholder={placeholder} />;
        return <Col xs={24} md={12} key={name}><Form.Item name={name} label={label} dependencies={name === "deadline" ? ["earliest_entry_date"] : undefined}
          normalize={kind === "multi" ? exclusiveSelection : undefined}
          rules={[
            { required, message: `请填写${label}` },
            ...(name === "headcount" ? [
              { type: "integer" as const, min: 1, message: "人数必须为大于零的整数" },
              { type: "number" as const, max: 9999, message: "人数不能超过 9999" },
            ] : []),
            ...(kind === "url" ? [{ validator: (_: unknown, value?: string) => !value?.trim() || validHttpUrl(value) ? Promise.resolve() : Promise.reject(new Error("请输入有效的 HTTP(S) 链接")) }] : []),
            ...(name === "deadline" ? [{ validator: (_: unknown, value?: string) => {
              const today = new Intl.DateTimeFormat("en-CA", { timeZone: "Asia/Shanghai", year: "numeric", month: "2-digit", day: "2-digit" }).format(new Date());
              const error = value && validateRecruitmentDates(form.getFieldValue("earliest_entry_date") ?? "", value, today);
              return error ? Promise.reject(new Error(error)) : Promise.resolve();
            } }] : []),
            ...((kind === "text" || kind === "url") && required ? [{ whitespace: true, message: `请填写${label}` }] : []),
          ]}>{input}</Form.Item></Col>;
      })}
    </Row>
    <Space>
      <Button type="primary" htmlType="submit" loading={pending}>提交招聘提报</Button>
      {onCancel && <Button disabled={pending} onClick={onCancel}>取消</Button>}
    </Space>
  </Form>;
}
