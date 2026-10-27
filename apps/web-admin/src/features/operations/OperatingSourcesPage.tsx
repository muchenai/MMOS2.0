import { useCallback, useState } from "react";
import { Alert, Button, Card, Descriptions, Form, Input, Modal, Select, Table, Tabs, Typography } from "antd";
import { DateInput } from "@mmos/ui";
import type { Schema } from "../projects/api";
import { useMutation, useResource } from "../projects/useResource";
import { ResourceState } from "../projects/ResourceState";
import { sourceApi, type ExternalRate, type MonthDays, type OperatingSources, type SourceOptions } from "./sourceApi";
import { CompanyCalendarEditor } from "./CompanyCalendarEditor";
import "./cash.css";

const numericRules = [{ required: true, message: "请填写数值" }, { pattern: /^\d{1,18}(\.\d{1,6})?$/, message: "请输入非负数字，最多6位小数" }];
const normalizedLabels: Record<string, string> = { effective_quantity: "标准化有效量", output_quantity: "标准化产出量", inspected_quantity: "标准化被抽检量", target_quantity: "标准化目标量", rework_quantity: "标准化返修量" };

export function OperatingSourcesPage({ canManage, navigate }: { canManage: boolean; navigate: (path: string) => void }) {
  if (!canManage) return <Alert type="warning" title="无经营来源维护权限" />;
  return <SourcesWorkspace navigate={navigate} />;
}

function SourcesWorkspace({ navigate }: { navigate: (path: string) => void }) {
  const options = useResource(useCallback((signal) => sourceApi.options(signal), []));
  const [projectId, setProjectId] = useState<number>();
  return <section className="cash-overview" aria-label="经营来源维护">
    <div className="cash-heading"><Typography.Title level={3}>经营来源维护</Typography.Title><Button onClick={() => navigate("/")}>返回工作台</Button></div>
    <Typography.Paragraph type="secondary">维护已确认的外包费率、客户包月天数、产出字段映射和公司工作日历。保存后自动触发受影响经营结果重算。</Typography.Paragraph>
    {!options.data ? <ResourceState error={options.error} reload={options.reload} /> : <Tabs destroyOnHidden items={[
      { key: "project", label: "项目来源", children: <>
        <Select aria-label="选择经营项目" placeholder="请选择需要维护的项目" showSearch optionFilterProp="label" allowClear style={{ width: "100%", maxWidth: 600, marginBottom: 20 }} value={projectId} onChange={setProjectId} options={options.data.projects.map((item) => ({ value: item.id, label: item.label }))} />
        {projectId === undefined ? <Alert type="info" title="请选择需要维护的项目" /> : <ProjectSources key={projectId} projectId={projectId} options={options.data} />}
      </> },
      { key: "calendar", label: "公司工作日历", children: <CompanyCalendarEditor companies={options.data.companies} /> },
    ]} />}
  </section>;
}

function ProjectSources({ projectId, options }: { projectId: number; options: SourceOptions }) {
  const state = useResource(useCallback((signal) => sourceApi.get(projectId, signal), [projectId]));
  const [rate, setRate] = useState<ExternalRate | "new">();
  const [month, setMonth] = useState<MonthDays | "new">();
  if (!state.data) return <ResourceState error={state.error} reload={state.reload} />;
  return <div className="cash-overview">
    <MappingForm projectId={projectId} data={state.data} options={options} onSaved={state.reload} onDenied={state.deny} />
    <Card size="small" title="外包与兼职费率" extra={<Button onClick={() => setRate("new")}>新增费率</Button>}><Table<ExternalRate> rowKey="id" size="small" pagination={false} scroll={{ x: 700 }} dataSource={state.data.rates} columns={[
      { title: "人员类型", dataIndex: "person_type" }, { title: "计价方式", dataIndex: "pricing_method" }, { title: "生效日期", dataIndex: "effective_from" }, { title: "单价", dataIndex: "unit_rate", align: "right" }, { title: "版本", dataIndex: "version" }, { title: "操作", render: (_, row) => <Button onClick={() => setRate(row)}>修改费率</Button> },
    ]} /></Card>
    <Card size="small" title="客户包月要求天数" extra={<Button onClick={() => setMonth("new")}>新增月份天数</Button>}><Table<MonthDays> rowKey="id" size="small" pagination={false} dataSource={state.data.monthly_days} columns={[
      { title: "月份", dataIndex: "month", render: (value: string) => value.slice(0, 7) }, { title: "客户要求天数", dataIndex: "required_days", align: "right" }, { title: "版本", dataIndex: "version" }, { title: "操作", render: (_, row) => <Button onClick={() => setMonth(row)}>修改天数</Button> },
    ]} /></Card>
    {rate !== undefined && <RateEditor projectId={projectId} row={rate === "new" ? undefined : rate} options={options} onClose={() => setRate(undefined)} onSaved={state.reload} onDenied={state.deny} />}
    {month !== undefined && <MonthEditor projectId={projectId} row={month === "new" ? undefined : month} onClose={() => setMonth(undefined)} onSaved={state.reload} onDenied={state.deny} />}
  </div>;
}

function MappingForm({ projectId, data, options, onSaved, onDenied }: { projectId: number; data: OperatingSources; options: SourceOptions; onSaved: () => void; onDenied: (error: Error) => void }) {
  const [form] = Form.useForm<Schema["SourceMappingInput"]>();
  const mutation = useMutation(onDenied);
  const hasSource = Boolean(data.logical_source_id && data.source_version);
  const rawOptions = (fields: string[]) => fields.map((field) => ({ value: `raw:${field}`, label: `${field}${data.present_columns.includes(field) ? "" : "（当前来源缺列）"}`, disabled: !data.present_columns.includes(field) }));
  return <Card size="small" title="产出来源与字段映射">
    {!hasSource ? <Alert type="warning" title="项目尚未配置正式产出来源" description="先在项目产出配置中确认来源，再维护经营映射。" /> : <>
      <Descriptions size="small" column={1} items={[{ key: "source", label: "逻辑来源", children: data.logical_source_id }, { key: "version", label: "来源版本", children: data.source_version }, { key: "mapping", label: "映射版本", children: data.mapping?.version ?? "未配置" }]} />
      <Alert type="info" showIcon title="请按实际含义选择字段与单位" description="产出参考量单位与项目计价要求不一致时，经营结果会标记缺失。不会按列名自动认定质检通过量或外包人员类型。" style={{ marginBlock: 16 }} />
      {mutation.error && <Alert type="error" title={mutation.error.message} />}
      <Form form={form} layout="vertical" initialValues={data.mapping ?? { quantity_unit: "", qc_passed_field: "", external_person_type_field: "", calendar_company_id: null }} onFinish={(values) => {
        if (!data.logical_source_id || !data.source_version) return;
        void mutation.run(() => sourceApi.mapping(projectId, { ...values, logical_source_id: data.logical_source_id!, source_version: data.source_version!, version: data.mapping?.version ?? null, qc_passed_field: values.qc_passed_field ?? "", external_person_type_field: values.external_person_type_field ?? "", quantity_unit: values.quantity_unit ?? "", calendar_company_id: values.calendar_company_id ?? null }), onSaved);
      }}>
        <Form.Item name="quantity_unit" label="产出参考量单位"><Select allowClear options={options.quantity_units.map((value) => ({ value, label: value }))} placeholder="未确认" /></Form.Item>
        <Form.Item name="qc_passed_field" label="质检通过量字段"><Select allowClear options={[...options.normalized_quantity_fields.map((field) => ({ value: `normalized:${field}`, label: normalizedLabels[field] ?? field })), ...rawOptions(options.raw_quantity_fields)]} placeholder="未映射" /></Form.Item>
        <Form.Item name="external_person_type_field" label="外部人员类型字段"><Select allowClear options={rawOptions(options.external_type_fields)} placeholder="未映射" /></Form.Item>
        <Form.Item name="calendar_company_id" label="所属公司工作日历"><Select allowClear options={options.companies.map((item) => ({ value: item.id, label: item.label }))} placeholder="请选择明确的日历归属" /></Form.Item>
        <Button htmlType="submit" type="primary" loading={mutation.pending}>保存来源映射</Button>
      </Form>
    </>}
  </Card>;
}

function RateEditor({ projectId, row, options, onClose, onSaved, onDenied }: { projectId: number; row?: ExternalRate; options: SourceOptions; onClose: () => void; onSaved: () => void; onDenied: (error: Error) => void }) {
  const [form] = Form.useForm<Schema["ExternalRateInput"]>();
  const mutation = useMutation(onDenied);
  return <Modal open title={row ? "修改外包费率" : "新增外包费率"} onCancel={mutation.pending ? undefined : onClose} footer={<Button type="primary" loading={mutation.pending} onClick={() => form.submit()}>保存费率</Button>}>
    {mutation.error && <Alert type="error" title={mutation.error.message} />}
    <Form form={form} layout="vertical" initialValues={row} onFinish={(values) => { void mutation.run(() => sourceApi.rate(projectId, { ...values, version: row?.version ?? null }), () => { onClose(); onSaved(); }); }}>
      <Form.Item name="person_type" label="人员类型" rules={[{ required: true }]}><Select disabled={Boolean(row)} options={options.person_types.map((value) => ({ value, label: value }))} /></Form.Item>
      <Form.Item name="pricing_method" label="计价方式" rules={[{ required: true }]}><Select disabled={Boolean(row)} options={options.pricing_methods.map((value) => ({ value, label: value }))} /></Form.Item>
      <Form.Item name="effective_from" label="生效日期" rules={[{ required: true }]}><DateInput disabled={Boolean(row)} /></Form.Item>
      <Form.Item name="unit_rate" label="外包单价" rules={numericRules}><Input inputMode="decimal" /></Form.Item>
      <Typography.Text type="secondary">改变生效日期请新增一条费率；历史生效记录保留。</Typography.Text>
    </Form>
  </Modal>;
}

function MonthEditor({ projectId, row, onClose, onSaved, onDenied }: { projectId: number; row?: MonthDays; onClose: () => void; onSaved: () => void; onDenied: (error: Error) => void }) {
  const [form] = Form.useForm<Schema["MonthDaysInput"]>();
  const mutation = useMutation(onDenied);
  return <Modal open title="客户包月要求天数" onCancel={mutation.pending ? undefined : onClose} footer={<Button type="primary" loading={mutation.pending} onClick={() => form.submit()}>保存天数</Button>}>
    {mutation.error && <Alert type="error" title={mutation.error.message} />}
    <Form form={form} layout="vertical" initialValues={row} onFinish={(values) => { void mutation.run(() => sourceApi.monthDays(projectId, { ...values, version: row?.version ?? null }), () => { onClose(); onSaved(); }); }}>
      <Form.Item name="month" label="月份（月首日期）" rules={[{ required: true }, { validator: (_, value: string) => value?.endsWith("-01") ? Promise.resolve() : Promise.reject(new Error("请选择该月第一天")) }]}><DateInput disabled={Boolean(row)} /></Form.Item>
      <Form.Item name="required_days" label="客户要求天数" rules={[...numericRules, { validator: (_, value: string) => Number(value) > 0 ? Promise.resolve() : Promise.reject(new Error("客户要求天数必须大于0")) }]}><Input inputMode="decimal" /></Form.Item>
    </Form>
  </Modal>;
}
