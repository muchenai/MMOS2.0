import dayjs from "dayjs";
import { useCallback, useMemo, useState } from "react";
import { Alert, Button, Card, DatePicker, Empty, Segmented, Space, Statistic, Table, Typography } from "antd";
import type { EChartsOption } from "echarts";
import { OperatingChart } from "../operations/OperatingChart";
import { ResourceState } from "../projects/ResourceState";
import { useResource } from "../projects/useResource";
import { peopleDashboardApi, type PeopleDashboardDetailsQuery, type PeopleDashboardQuery } from "./peopleDashboardApi";
import "./people-dashboard.css";

const presetOptions = [
  { label: "今天", value: "today" },
  { label: "本周", value: "week" },
  { label: "本月", value: "month" },
  { label: "本年", value: "year" },
  { label: "全部", value: "all" },
  { label: "自定义", value: "custom" },
];

const dimensions = [
  { label: "部门", value: "department" },
  { label: "员工类型", value: "employment_type" },
  { label: "岗位", value: "position" },
];

const eventTypes = [
  { label: "在职", value: "active" },
  { label: "入职", value: "hire" },
  { label: "离职", value: "leave" },
];

type Preset = PeopleDashboardQuery["preset"];

export function PeopleDashboardPage() {
  const [preset, setPreset] = useState<Preset>("month");
  const [range, setRange] = useState<[string, string]>();
  const [dimension, setDimension] = useState<PeopleDashboardQuery["dimension"]>("department");
  const [eventType, setEventType] = useState<PeopleDashboardDetailsQuery["event_type"]>("leave");
  const query = useMemo<PeopleDashboardQuery>(() => ({
    preset: preset === "custom" && !range ? "month" : preset,
    dimension,
    granularity: "month",
    ...(preset === "custom" && range ? { date_from: range[0], date_to: range[1] } : {}),
  }), [dimension, preset, range]);
  const state = useResource(
    useCallback((signal: AbortSignal) => peopleDashboardApi.read(query, signal), [query]),
    { preserveDataOnReload: true, preserveDataOnError: true, refreshOnPermissionsChanged: true },
  );
  const detailsQuery = useMemo<PeopleDashboardDetailsQuery>(() => ({
    ...query,
    event_type: eventType,
    offset: 0,
    limit: 50,
  }), [eventType, query]);
  const details = useResource(
    useCallback((signal: AbortSignal) => peopleDashboardApi.details(detailsQuery, signal), [detailsQuery]),
    { preserveDataOnReload: true, preserveDataOnError: true, refreshOnPermissionsChanged: true },
  );
  const onPreset = (value: string) => {
    const next = value as Preset;
    setPreset(next);
    if (next !== "custom") setRange(undefined);
  };
  const trendOption = useMemo<EChartsOption>(() => ({
    tooltip: { trigger: "axis" },
    legend: { data: ["入职人数", "离职人数"] },
    grid: { left: 55, right: 20, top: 35, bottom: 40 },
    xAxis: { type: "category", data: state.data?.trend.map(item => item.period_start) ?? [] },
    yAxis: { type: "value", name: "人数" },
    series: [
      { name: "入职人数", type: "line", data: state.data?.trend.map(item => item.hire_people) ?? [] },
      { name: "离职人数", type: "line", data: state.data?.trend.map(item => item.leave_people) ?? [] },
    ],
  }), [state.data?.trend]);
  return (
    <div className="people-dashboard-page">
      <div className="erp-page-header">
        <Typography.Title level={2}>人事看板</Typography.Title>
      </div>
      <Card size="small" title="统计期间">
        <Space wrap>
          <Segmented options={presetOptions} value={preset} onChange={onPreset} />
          {preset === "custom" && (
            <DatePicker.RangePicker
              value={range ? [dayjs(range[0]), dayjs(range[1])] : undefined}
              onChange={values => {
                setRange(values?.[0] && values[1]
                  ? [values[0].format("YYYY-MM-DD"), values[1].format("YYYY-MM-DD")]
                  : undefined);
              }}
              disabledDate={value => value.isAfter(dayjs(), "day")}
            />
          )}
          <Segmented options={dimensions} value={dimension} onChange={value => setDimension(value as PeopleDashboardQuery["dimension"])} />
        </Space>
      </Card>
      {!state.data ? <ResourceState error={state.error} reload={state.reload} /> : (
        <>
          {state.error && <Alert type="error" showIcon title="看板刷新失败，显示上次结果" action={<Button onClick={state.reload}>重试</Button>} />}
          {state.data.issues.map(issue => <Alert key={issue.code} type="warning" showIcon title={issue.message} description={"涉及 " + issue.count + " 条记录"} />)}
          {state.data.source_status !== "AVAILABLE" && (
            <Alert type="info" showIcon title="部分来源字段待核实" description="入职日期和员工类型按已确认来源统计，待核实来源不会计入有效入职事实。" />
          )}
          <div className="people-dashboard-cards">
            {([
              ["active", "在职人数"],
              ["hire", "入职人数"],
              ["leave", "离职人数"],
            ] as const).map(([key, label]) => (
              <Button key={key} type="text" onClick={() => setEventType(key)} className="people-dashboard-card">
                <Statistic title={label} value={state.data!.cards[key].people_count} suffix={key === "active" ? undefined : "人次 " + state.data!.cards[key].event_count} />
              </Button>
            ))}
          </div>
          <Card size="small" title="人员结构">
            {state.data.structure.length ? <Table rowKey="key" pagination={false} dataSource={state.data.structure} columns={[
              { title: "分类", dataIndex: "label" },
              { title: "人数", dataIndex: "people_count" },
              { title: "占比", dataIndex: "ratio", render: (value: number) => (value * 100).toFixed(1) + "%" },
              { title: "状态", dataIndex: "state" },
            ]} /> : <Empty description="暂无结构数据" />}
          </Card>
          <Card size="small" title="入离职趋势"><OperatingChart title="入离职趋势" option={trendOption} /></Card>
          <Card size="small" title="人员变动明细">
            <Segmented options={eventTypes} value={eventType} onChange={value => setEventType(value as PeopleDashboardDetailsQuery["event_type"])} />
            {details.error && <Alert type="error" showIcon title="明细刷新失败，显示上次结果" action={<Button onClick={details.reload}>重试</Button>} />}
            {!details.data ? <ResourceState error={details.error} reload={details.reload} /> : <Table
              rowKey={row => row.event_type + "-" + row.person_id + "-" + row.business_date + "-" + (row.source_id ?? "none")}
              dataSource={details.data.items}
              pagination={false}
              scroll={{ x: 1100 }}
              columns={[
                { title: "员工编号", dataIndex: "employee_no" },
                { title: "姓名", dataIndex: "name" },
                { title: "类型", dataIndex: "event_type" },
                { title: "业务日", dataIndex: "business_date" },
                { title: "周期", dataIndex: "period" },
                { title: "在岗天数", dataIndex: "on_duty_days" },
                { title: "部门", dataIndex: "department_name", render: (value: string | null) => value ?? "历史待核实" },
                { title: "岗位", dataIndex: "position_name", render: (value: string | null) => value ?? "历史待核实" },
                { title: "来源", dataIndex: "source_type" },
              ]}
            />}
          </Card>
        </>
      )}
    </div>
  );
}
