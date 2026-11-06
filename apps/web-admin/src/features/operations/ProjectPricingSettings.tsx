import { amountAllowed } from './amountVisibility';
import { useCallback, useState } from "react";
import { Alert, Button, Descriptions, Form, Input, Modal, Select, Table } from "antd";
import { DateInput, DetailPageHeader } from "@mmos/ui";
import { Typography } from "antd";
import type { Schema } from "../projects/api";
import { useMutation, useResource } from "../projects/useResource";
import { ResourceState } from "../projects/ResourceState";
import { sourceApi, type ExternalRate, type MonthDays, type OperatingSources } from "./sourceApi";
import "./project-pricing.css";

const costMethodLabel = (method: string) => method === "计件" ? "计件（元/件）" : method === "包时" ? "包时（元/小时）" : `${method}（历史小时单价）`;
const numericRules = [{ required: true, message: "请填写数值" }, { pattern: /^\d{1,18}(\.\d{1,6})?$/, message: "请输入非负数字，最多6位小数" }];
const stageLabels: Record<string, string> = { TRIAL: "试标", PRODUCTION: "生产" };

function conflictingRates(rates: ExternalRate[], personTypeLabel: (value: string) => string) {
  const groups = new Map<string, Set<string>>();
  for (const row of rates) {
    const key = `${personTypeLabel(row.person_type)} · ${stageLabels[row.work_stage] ?? row.work_stage} · ${row.effective_from}`;
    if (!groups.has(key)) groups.set(key, new Set());
    groups.get(key)!.add(row.pricing_method);
  }
  return [...groups].filter(([, methods]) => methods.size > 1).map(([key]) => key);
}
type Props = { projectId: number; navigate: (path: string) => void; canViewQuote?: boolean; allowManage?: boolean; standalone?: boolean };
export function ProjectPricingSettings(props: Props) {
  return <PricingLoader key={props.projectId} {...props} />;
}
function PricingLoader(props: Props) {
  const state = useResource(useCallback((signal) => sourceApi.get(props.projectId, signal), [props.projectId]), { refreshOnPermissionsChanged: true });
  const [saved, setSaved] = useState(false);
  if (!state.data) return <ResourceState error={state.error} reload={state.reload} />;
  return <>
    {props.standalone && <DetailPageHeader title={`${state.data.project_name} · 项目计费参数`} back={{ label: "返回工作台", onClick: () => props.navigate("/") }} description={`${state.data.project_code} · 此入口仅展示经营权限内的参数，不开放其他项目资料。`} />}
    <PricingContents {...props} data={state.data} saved={saved} onSaved={() => { setSaved(true); state.reload(); }} onDenied={state.deny} />
  </>;
}
function PricingContents({ projectId, navigate, canViewQuote, allowManage = true, data, saved, onSaved, onDenied }: Props & { data: OperatingSources; saved: boolean; onSaved: () => void; onDenied: (error: Error) => void }) {
  const [rate, setRate] = useState<ExternalRate | "new">();
  const [month, setMonth] = useState<MonthDays | "new">();
  const canManageRates = allowManage && data.can_manage_external_rates === true;
  const canManageDays = allowManage && data.can_manage_month_days === true;
  const monthly = (data.pricing_method ?? data.approved_quote?.pricing_method) === "包月";
  const typeOptions = data.person_type_options ?? data.person_types.map(value => ({ value, label: value, enabled: true }));
  const personTypeLabel = (value: string) => { const option = typeOptions.find(item => item.value === value); return option ? `${option.label}${option.enabled ? '' : '（已停用）'}` : value; };
  const conflicts = conflictingRates(data.rates.filter(row => row.work_stage !== "TRIAL"), personTypeLabel);
  return <section className="project-pricing" aria-label="项目计费参数">
    {saved && <Alert type="success" showIcon title="已保存，相关经营结果已进入重算队列" />}
    <section aria-label="客户计价">
      <header><h3>客户计价</h3>{canViewQuote && data.approved_quote && <Button onClick={() => navigate(`/quotations/${projectId}`)}>查看报价</Button>}</header>
      {!amountAllowed(data, 'value') ? <p className="project-pricing-note">无产值及报价金额查看权限</p> : data.approved_quote ? <Descriptions bordered size="small" column={{ xs: 1, sm: 2 }} items={[
        { key: "method", label: "计价方式", children: data.approved_quote.pricing_method },
        { key: "price", label: "客户单价（元）", children: data.approved_quote.unit_price ?? "未填写" },
      ]} /> : <Alert type="info" title="暂无有效的已通过报价" description="可在报价前维护外包成本费率；收入和成本的计算状态请查看经营结果。" />}
      <p className="project-pricing-note">客户报价用于产值；外包与兼职按各自成本结算方式计算，不跟随客户计价方式。</p>
    </section>
    <section aria-label="外包与兼职费率">
      <header><h3>外包与兼职费率</h3>{canManageRates && <Button onClick={() => setRate("new")}>新增费率</Button>}</header>
      <p className="project-pricing-note">生产记录按人员类型和工作日期使用当日已生效的最新生产费率：包时按出勤工时、计件按产出量计算，另加独立试标成本，与客户报价方式无关。试标记录直接取来源表试标成本金额；保留的试标费率不参与当前试标计算。</p>
      {conflicts.length > 0 && <Alert type="warning" showIcon title="同一人员类型、工作阶段和生效日期存在多种成本方式" description={<><p>{conflicts.join("；")}</p><p>冲突期间的成本无法确定。可新增更晚生效日期的费率，明确后续成本方式；历史冲突需单独核对。</p></>} />}
      {data.rates.some((row) => ["包天", "包月"].includes(row.pricing_method)) && <p className="project-pricing-note">历史包天、包月费率仍按单价 × 小时数计算，单价单位为元/小时，不作天数或月度换算。</p>}
      {!amountAllowed(data, 'cost') ? <p className="project-pricing-note">无成本费率查看权限</p> : <Table<ExternalRate> bordered rowKey="id" size="small" pagination={false} scroll={{ x: 760 }} dataSource={data.rates} columns={[
        { title: "人员类型", dataIndex: "person_type", render: personTypeLabel },
        { title: "工作阶段", dataIndex: "work_stage", render: (value: string) => <>{stageLabels[value] ?? value}{value === "TRIAL" && <div className="project-pricing-note">不参与当前试标计算</div>}</> },
        { title: "成本结算方式", dataIndex: "pricing_method", render: costMethodLabel },
        { title: "生效日期", dataIndex: "effective_from" }, { title: "成本单价", dataIndex: "unit_rate", align: "right", render: (value: string, row) => <span>{value}<span className="project-pricing-note"> {row.pricing_method === "计件" ? "元/件" : "元/小时"}</span></span> },
        ...(canManageRates ? [{ title: "操作", render: (_: unknown, row: ExternalRate) => <Button type="link" onClick={() => setRate(row)}>修改费率</Button> }] : []),
      ]} />}
    </section>
    {(monthly || data.monthly_days.length > 0) && <section aria-label="客户包月要求天数">
      <header><h3>客户包月要求天数</h3>{canManageDays && monthly && <Button onClick={() => setMonth("new")}>新增月份天数</Button>}</header>
      {!monthly && <p className="project-pricing-note">当前不是包月计价，以下为保留的历史月份记录。</p>}
      <Table<MonthDays> bordered rowKey="id" size="small" pagination={false} scroll={{ x: 360 }} dataSource={data.monthly_days} columns={[
        { title: "月份", dataIndex: "month", render: (value: string) => value.slice(0, 7) },
        { title: "客户要求天数", dataIndex: "required_days", align: "right" },
        ...(canManageDays ? [{ title: "操作", render: (_: unknown, row: MonthDays) => <Button type="link" onClick={() => setMonth(row)}>修改天数</Button> }] : []),
      ]} />
    </section>}
    {canManageRates && rate !== undefined && <RateEditor projectId={projectId} row={rate === "new" ? undefined : rate} options={data} onClose={() => setRate(undefined)} onSaved={onSaved} onDenied={onDenied} />}
    {canManageDays && month !== undefined && <MonthEditor projectId={projectId} row={month === "new" ? undefined : month} onClose={() => setMonth(undefined)} onSaved={onSaved} onDenied={onDenied} />}
  </section>;
}

function RateEditor({ projectId, row, options, onClose, onSaved, onDenied }: { projectId: number; row?: ExternalRate; options: Pick<OperatingSources, "person_types" | "person_type_options" | "pricing_methods" | "work_stages">; onClose: () => void; onSaved: () => void; onDenied: (error: Error) => void }) {
  const [form] = Form.useForm<Schema["ExternalRateInput"]>();
  const method = Form.useWatch("pricing_method", form) ?? row?.pricing_method ?? "包时";
  const legacy = Boolean(row && !["计件", "包时"].includes(row.pricing_method));
  const methods = [...new Set([...options.pricing_methods.filter(value => ["计件", "包时"].includes(value)), ...(row ? [row.pricing_method] : [])])];
  const mutation = useMutation(onDenied);
  const stage = Form.useWatch("work_stage", form) ?? row?.work_stage ?? "PRODUCTION";
  const types = (options.person_type_options ?? options.person_types.map(value => ({ value, label: value, enabled: true }))).map(option => ({ value: option.value, label: `${option.label}${option.enabled ? '' : '（已停用）'}`, disabled: !option.enabled }));
  if (row && !types.some(option => option.value === row.person_type)) types.push({ value: row.person_type, label: `${row.person_type}（历史类型）`, disabled: true });
  return <Modal open title={row ? "修改外包费率" : "新增外包费率"} onCancel={mutation.pending ? undefined : onClose} footer={<Button type="primary" loading={mutation.pending} onClick={() => form.submit()}>保存费率</Button>}>
    {mutation.error && <Alert type="error" title={mutation.error.message} />}
    <Form form={form} layout="vertical" initialValues={row ?? { work_stage: "PRODUCTION", pricing_method: "包时" }} onFinish={(values) => { void mutation.run(() => sourceApi.rate(projectId, { ...values, version: row?.version ?? null }), () => { onClose(); onSaved(); }); }}>
      <Form.Item name="person_type" label="人员类型" rules={[{ required: true }]} extra="显示当前类型名称，保存时使用固定计费键；停用类型仅保留历史费率。"><Select disabled={Boolean(row)} options={types} /></Form.Item>
      <Form.Item name="work_stage" label="工作阶段" rules={[{ required: true }]}><Select disabled={Boolean(row)} options={options.work_stages.map((value) => ({ value, label: stageLabels[value] ?? value }))} /></Form.Item>
      <Form.Item name="pricing_method" label="成本结算方式" rules={[{ required: true }]}><Select disabled={Boolean(row)} options={methods.map((value) => ({ value, label: costMethodLabel(value) }))} /></Form.Item>
      <Form.Item name="effective_from" label="生效日期" rules={[{ required: true }]}><DateInput disabled={Boolean(row)} /></Form.Item>
      <Form.Item name="unit_rate" label={`成本单价（${method === "计件" ? "元/件" : "元/小时"}）`} extra={stage === "TRIAL" ? "不参与当前试标计算；试标成本直接取来源表金额，此处保留费率配置。" : method === "计件" ? "单位：元/件。费率成本 = 单价 × 产出量。" : "单位：元/小时。费率成本 = 单价 × 出勤工时。"} rules={numericRules} validateTrigger="onBlur"><Input inputMode="decimal" /></Form.Item>
      <Typography.Text type="secondary">{legacy ? "历史费率按小时单价保存，仅可修改原记录金额；请勿填入日价或月价，不进行金额换算。" : "改变阶段、成本结算方式或生效日期请新增费率；历史记录保留。同一人员类型、阶段和生效日期只能选择一种成本方式。"}</Typography.Text>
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
