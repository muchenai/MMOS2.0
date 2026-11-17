import { DateInput } from "@mmos/ui";
import { Button, Col, Form, Input, InputNumber, Row, Select } from "antd";
import type { RecruitmentForm, RecruitmentOptions } from "./api";
import { exclusiveSelection, validHttpUrl, validateRecruitmentDates } from "./formRules";

import { formFields } from "./fields";

const conditional = new Set<string>(["project_overview", "written_test", "test_answer", "test_reviewer_ids", "byte_account", "confidentiality", "network_security", "workplace_details", "face_verification", "own_equipment"]);
const optional = new Set<string>([...conditional, "remarks"]);
const choices = (items: { id: number; name: string }[]) => items.map(item => ({ value: item.id, label: item.name }));

export function RecruitmentRequestForm({ options, initial, projectId, lockProject = true, pending, onSubmit }: {
  options: RecruitmentOptions; initial?: RecruitmentForm; projectId?: number; lockProject?: boolean; pending: boolean;
  onSubmit: (form: RecruitmentForm) => void;
}) {
  const [form] = Form.useForm<RecruitmentForm & { ownership: string }>();
  const submit = (values: RecruitmentForm & { ownership: string }) => {
    const ownership = options.ownerships.find(item => `${item.type}:${item.id}` === (lockProject && projectId ? `PROJECT:${projectId}` : values.ownership));
    if (!ownership || !options.department_id) return;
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
  return <Form form={form} layout="vertical" disabled={pending} onFinish={submit} initialValues={{
    ...initial,
    ownership: initial ? `${initial.ownership_type}:${initial.ownership_id}` : projectId ? `PROJECT:${projectId}` : undefined,
  }}>
    <Row gutter={24}>
      <Col xs={24} md={12}><Form.Item label="申请人"><Input value={options.applicant_name} disabled /></Form.Item></Col>
      <Col xs={24} md={12}><Form.Item label="申请部门"><Input value={options.department_name} disabled /></Form.Item></Col>
      <Col xs={24} md={12}><Form.Item name="work_location_ids" label="工作地点" rules={[{ required: true, message: "请选择工作地点" }]}><Select mode="multiple" showSearch optionFilterProp="label" options={choices(options.work_locations)} /></Form.Item></Col>
      <Col xs={24} md={12}><Form.Item name="position_id" label="岗位" rules={[{ required: true, message: "请选择岗位" }]}><Select showSearch optionFilterProp="label" options={choices(options.positions)} /></Form.Item></Col>
      <Col span={24}>{lockProject && projectId ? <Form.Item label="需求归属" htmlFor="recruitment-project"><Input id="recruitment-project" readOnly value={options.ownerships.find(item => item.type === "PROJECT" && item.id === projectId)?.name ?? initial?.ownership_id?.toString() ?? "当前项目"} /></Form.Item> : <Form.Item name="ownership" label="需求归属" rules={[{ required: true, message: "请选择需求归属" }]}><Select showSearch optionFilterProp="label" options={options.ownerships.map(item => ({ value: `${item.type}:${item.id}`, label: `${item.name}（${item.type === "PROJECT" ? "项目" : "职能部门"}）` }))} /></Form.Item>}</Col>
      {formFields.filter(([name]) => !conditional.has(name) || options.conditional_fields.includes(name)).map(([name, label, kind]) => {
        const required = !optional.has(name) || options.required_conditional_fields.includes(name);
        const input = kind === "number" ? <InputNumber min={1} step={1} changeOnBlur={false} style={{ width: "100%" }} />
          : kind === "select" || kind === "multi" ? <Select showSearch optionFilterProp="label" mode={kind === "multi" ? "multiple" : undefined} options={[...new Set(options.fixed_options[name] ?? [])].map(value => ({ value, label: value }))} />
          : kind === "people" ? <Select mode="multiple" showSearch optionFilterProp="label" options={choices(options.reviewers)} />
          : kind === "date" ? <DateInput /> : <Input.TextArea autoSize={{ minRows: 1, maxRows: 5 }} maxLength={4000} />;
        return <Col xs={24} md={12} key={name}><Form.Item name={name} label={label} dependencies={name === "deadline" ? ["earliest_entry_date"] : undefined}
          normalize={kind === "multi" ? exclusiveSelection : undefined}
          rules={[
            { required, message: `请填写${label}` },
            ...(name === "headcount" ? [{ type: "integer" as const, min: 1, message: "人数必须为大于零的整数" }] : []),
            ...(kind === "url" ? [{ validator: (_: unknown, value?: string) => !value?.trim() || validHttpUrl(value) ? Promise.resolve() : Promise.reject(new Error("请输入有效的 HTTP(S) 链接")) }] : []),
            ...(name === "deadline" ? [{ validator: (_: unknown, value?: string) => {
              const today = new Intl.DateTimeFormat("en-CA", { timeZone: "Asia/Shanghai", year: "numeric", month: "2-digit", day: "2-digit" }).format(new Date());
              const error = value && validateRecruitmentDates(form.getFieldValue("earliest_entry_date") ?? "", value, today);
              return error ? Promise.reject(new Error(error)) : Promise.resolve();
            } }] : []),
            ...(kind === "text" && required ? [{ whitespace: true, message: `请填写${label}` }] : []),
          ]}>{input}</Form.Item></Col>;
      })}
    </Row>
    <Button type="primary" htmlType="submit" loading={pending}>提交招聘提报</Button>
  </Form>;
}
