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

export function OperatingSourcesPage({ canManage, navigate }: { canManage: boolean; navigate: (path: string) => void }) {
  if (!canManage) return <Alert type="warning" title="无经营来源维护权限" />;
  return <SourcesWorkspace navigate={navigate} />;
}

function SourcesWorkspace({ navigate }: { navigate: (path: string) => void }) {
  const options = useResource(useCallback((signal) => sourceApi.options(signal), []));
  const [projectId, setProjectId] = useState<number>();
  return <section className="cash-overview" aria-label="经营计算配置">
    <div className="cash-heading"><Typography.Title level={3}>经营计算配置</Typography.Title><Button onClick={() => navigate("/")}>返回工作台</Button></div>
    <Typography.Paragraph type="secondary">已有业务数据直接复用，不重复填写。这里只补充尚无其他维护入口的外包费率、客户包月天数，并统一维护公司工作日历；变更后重算受影响结果。</Typography.Paragraph>
    {!options.data ? <ResourceState error={options.error} reload={options.reload} /> : <Tabs destroyOnHidden items={[
      { key: "project", label: "项目来源", children: <>
        <Select aria-label="选择经营项目" placeholder="请选择需要维护的项目" showSearch optionFilterProp="label" allowClear style={{ width: "100%", maxWidth: 600, marginBottom: 20 }} value={projectId} onChange={setProjectId} options={options.data.projects.map((item) => ({ value: item.id, label: item.label }))} />
        {projectId === undefined ? <Alert type="info" title="请选择需要维护的项目" /> : <ProjectSources key={projectId} projectId={projectId} options={options.data} navigate={navigate} />}
      </> },
      { key: "calendar", label: "公司工作日历", children: <CompanyCalendarEditor companies={options.data.companies} /> },
    ]} />}
  </section>;
}

function ProjectSources({ projectId, options, navigate }: { projectId: number; options: SourceOptions; navigate: (path: string) => void }) {
  const state = useResource(useCallback((signal) => sourceApi.get(projectId, signal), [projectId]));
  const [rate, setRate] = useState<ExternalRate | "new">();
  const [month, setMonth] = useState<MonthDays | "new">();
  if (!state.data) return <ResourceState error={state.error} reload={state.reload} />;
  return <div className="cash-overview">
    <SourceOverview projectId={projectId} data={state.data} navigate={navigate} onSaved={state.reload} onDenied={state.deny} />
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

function SourceOverview({ projectId, data, navigate, onSaved, onDenied }: { projectId: number; data: OperatingSources; navigate: (path: string) => void; onSaved: () => void; onDenied: (error: Error) => void }) {
  const [reviewing, setReviewing] = useState(false);
  const mutation = useMutation(onDenied);
  const hasSource = Boolean(data.logical_source_id && data.source_version);
  const mapping = data.mapping;
  const custom = mapping && (mapping.quantity_unit || !["", "raw:质检通过量"].includes(mapping.qc_passed_field) || !["", "raw:外部人员类型"].includes(mapping.external_person_type_field));
  const stale = mapping && (mapping.source_version !== data.source_version || mapping.logical_source_id !== data.logical_source_id);
  return <Card size="small" title="业务数据来源（只读）">
    <Descriptions size="small" bordered column={1} items={[
      { key: "quote", label: "计价方式与单价", children: "读取最新审核通过的项目报价，不在此重新填写" },
      { key: "people", label: "人员与内部成本", children: "读取人员主库的任职职位及财务中的岗位成本，不在此重复维护" },
      { key: "output", label: "产出数据", children: "读取产出采集结果及其已确认字段映射；缺列需在原产出来源修正后重新同步" },
      { key: "source", label: "逻辑来源", children: data.logical_source_id || "未配置" },
      { key: "version", label: "来源版本", children: data.source_version ?? "未配置" },
      { key: "calendar", label: "工作日历", children: "使用公司统一工作日历，无需每个项目重复选择；历史明确绑定保留" },
    ]} />
    {!hasSource && <Alert type="warning" title="项目尚未配置正式产出来源" description="请进入项目详情的文档维护入口配置产出表，并完成同步。" style={{ marginBlock: 16 }} />}
    {data.mapping && <Alert type="info" title="已有历史经营映射已保留" description={`历史质检字段：${data.mapping.qc_passed_field || "标准质检通过量"}；历史人员类型字段：${data.mapping.external_person_type_field || "标准外部人员类型"}。不会自动覆盖已有口径；来源版本变化后的冲突需核对，不能直接当作最新数据。`} style={{ marginBlock: 16 }} />}
    <Button style={{ marginTop: 16 }} onClick={() => navigate(`/projects/${projectId}`)}>查看项目与维护产出来源</Button>
    {custom && stale && hasSource && <Button style={{ marginInlineStart: 8 }} onClick={() => setReviewing(true)}>复核历史口径</Button>}
    {reviewing && mapping && <Modal open title="复核历史口径" onCancel={mutation.pending ? undefined : () => setReviewing(false)} footer={<Button type="primary" loading={mutation.pending} onClick={() => {
      if (!data.logical_source_id || !data.source_version) return;
      void mutation.run(() => sourceApi.mapping(projectId, {
        logical_source_id: data.logical_source_id!, source_version: data.source_version!, version: mapping.version,
        quantity_unit: mapping.quantity_unit, qc_passed_field: mapping.qc_passed_field,
        external_person_type_field: mapping.external_person_type_field, calendar_company_id: mapping.calendar_company_id,
      }), () => { setReviewing(false); onSaved(); });
    }}>确认沿用历史口径</Button>}>
      <Alert type="warning" title="请先核对新来源字段含义" description="此操作仅将已有历史规则绑定到当前来源版本，并触发重算；不会创建另一份采集配置。含义不一致时请取消，不要直接确认。" />
      <Descriptions column={1} items={[
        { key: "qc", label: "历史质检字段", children: mapping.qc_passed_field || "标准质检通过量" },
        { key: "type", label: "历史人员类型字段", children: mapping.external_person_type_field || "标准外部人员类型" },
        { key: "unit", label: "历史单位", children: mapping.quantity_unit || "按项目计价方式" },
        { key: "source", label: "当前来源", children: data.logical_source_id },
        { key: "version", label: "当前版本", children: data.source_version },
      ]} />
      {mutation.error && <Alert type="error" title={mutation.error.message} />}
    </Modal>}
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
