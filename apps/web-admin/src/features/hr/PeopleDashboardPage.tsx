import dayjs, { type Dayjs } from "dayjs";
import { useCallback, useEffect, useMemo, useState, type ReactNode } from "react";
import { Alert, Button, DatePicker, Empty, Modal, Segmented, Select, Spin, Table, Tag } from "antd";
import { ApiError } from "../projects/api";
import { PERMISSIONS_CHANGED_EVENT } from "../projects/permissions";
import { RightOutlined, TeamOutlined, UserAddOutlined, UserDeleteOutlined } from "@ant-design/icons";
import type { EChartsOption } from "echarts";
import { OperatingChart } from "../operations/OperatingChart";
import { ResourceState } from "../projects/ResourceState";
import { useResource } from "../projects/useResource";
import { peopleDashboardApi, type PeopleDashboardQuery } from "./peopleDashboardApi";
import { PeopleDashboardDetails, type DetailsRequest } from "./PeopleDashboardDetails";
import {
  eventLabels, foldStructure, granularityFor, hireColor, leaveColor, percent, periodLabel, stateLabel, type EventType,
} from "./peopleDashboardPresentation";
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
const granularityText = { day: "按日", week: "按周", month: "按月" } as const;
const cardMeta: { key: EventType; title: string; icon: ReactNode }[] = [
  { key: "active", title: "在职人数", icon: <TeamOutlined /> },
  { key: "hire", title: "当期入职", icon: <UserAddOutlined /> },
  { key: "leave", title: "当期离职", icon: <UserDeleteOutlined /> },
];
const axisText = "#64748B";
const gridLine = "#E3E9F2";

type Preset = PeopleDashboardQuery["preset"];
const day = (value: Dayjs) => value.format("YYYY-MM-DD");
const scopeText = (from: string, to: string) => from === to ? from : `${from} 至 ${to}`;

export function PeopleDashboardPage() {
  const [preset, setPreset] = useState<Preset>("month");
  const [range, setRange] = useState<[string, string]>();
  const [dimension, setDimension] = useState<PeopleDashboardQuery["dimension"]>("department");
  const [detailsRequest, setDetailsRequest] = useState<DetailsRequest>();
  const [noticesOpen, setNoticesOpen] = useState(false);
  const [structureOpen, setStructureOpen] = useState(false);
  const custom = preset === "custom" && range ? range : undefined;
  const granularity = granularityFor(custom ? "custom" : preset, custom);
  const query = useMemo<PeopleDashboardQuery>(() => ({
    preset: custom ? "custom" : preset === "custom" ? "month" : preset,
    dimension,
    granularity,
    ...(custom ? { date_from: custom[0], date_to: custom[1] } : {}),
  }), [custom, dimension, granularity, preset]);
  const state = useResource(
    useCallback((signal: AbortSignal) => peopleDashboardApi.read(query, signal), [query]),
    { preserveDataOnReload: true, preserveDataOnError: true, refreshOnPermissionsChanged: true },
  );
  // useResource clears its data whenever the query changes, which would blank the
  // whole dashboard for a dimension or period switch. Keep the last result on screen
  // while the next one loads, but never across a permission change or a denial.
  const [lastData, setLastData] = useState(state.data);
  if (state.data && state.data !== lastData) setLastData(state.data);
  useEffect(() => {
    const clear = () => setLastData(undefined);
    window.addEventListener(PERMISSIONS_CHANGED_EVENT, clear);
    return () => window.removeEventListener(PERMISSIONS_CHANGED_EVENT, clear);
  }, []);
  const denied = state.error instanceof ApiError && [401, 403, 404].includes(state.error.status);
  const data = state.data ?? (denied ? undefined : lastData);
  const refreshing = state.loading && Boolean(data);
  const period = data?.period;
  const shownRange: [string, string] | undefined = custom ?? (period ? [period.date_from, period.date_to] : undefined);

  const changePreset = (value: Preset) => {
    setPreset(value);
    if (value !== "custom") setRange(undefined);
    else if (!range && shownRange) setRange(shownRange);
  };
  const changeDate = (index: 0 | 1, value: Dayjs | null) => {
    if (!value || !shownRange) return;
    const next: [string, string] = index === 0 ? [day(value), shownRange[1]] : [shownRange[0], day(value)];
    setRange(next[0] <= next[1] ? next : [next[index], next[index]]);
    setPreset("custom");
  };
  const lastDay = dayjs(period?.available_until);

  // A dimension switch returns an identical trend in a new array; key the chart on
  // content so the trend is not torn down and redrawn for it.
  const trendKey = JSON.stringify(data?.trend ?? []);
  const trendOption = useMemo<EChartsOption>(() => {
    const points = JSON.parse(trendKey) as NonNullable<typeof data>["trend"];
    return {
      color: [hireColor, leaveColor],
      tooltip: { trigger: "axis" },
      legend: { left: 0, top: 0, icon: "circle", itemWidth: 8, itemHeight: 8, textStyle: { color: axisText }, data: ["入职", "离职"] },
      grid: { left: 36, right: 12, top: 36, bottom: 28 },
      xAxis: { type: "category", boundaryGap: false, data: points.map(item => periodLabel(item.period_start, granularity)), axisLine: { lineStyle: { color: gridLine } }, axisTick: { show: false }, axisLabel: { color: axisText, hideOverlap: true } },
      yAxis: { type: "value", minInterval: 1, axisLabel: { color: axisText }, splitLine: { lineStyle: { color: gridLine, type: "dashed" } } },
      series: [
        { name: "入职", type: "line", symbol: "circle", symbolSize: 8, lineStyle: { width: 2 }, data: points.map(item => item.hire_people) },
        { name: "离职", type: "line", symbol: "circle", symbolSize: 8, lineStyle: { width: 2, type: "dashed" }, data: points.map(item => item.leave_people) },
      ],
    };
  }, [trendKey, granularity]);

  const structure = useMemo(() => foldStructure(data?.structure ?? []), [data?.structure]);
  // Label the structure by the dimension the shown data was computed for, not the
  // one just requested, so a pending switch never pairs new titles with old groups.
  const shownDimension = data?.dimension ?? dimension;
  const dimensionLabel = dimensions.find(item => item.value === shownDimension)!.label;
  const structureRefreshing = refreshing && dimension !== shownDimension;
  const pieOption = useMemo<EChartsOption>(() => ({
    tooltip: { trigger: "item", formatter: "{b}：{c} 人（{d}%）" },
    series: [{
      type: "pie", radius: ["52%", "80%"], center: ["50%", "50%"], avoidLabelOverlap: true,
      label: { show: false }, itemStyle: { borderColor: "#fff", borderWidth: 2 },
      data: structure.slices.map(slice => ({ name: slice.label, value: slice.people_count, itemStyle: { color: slice.color } })),
    }],
  }), [structure.slices]);
  const barOption = useMemo<EChartsOption>(() => {
    const zoom = structure.valid.length > 10;
    return {
      tooltip: { trigger: "axis", axisPointer: { type: "shadow" } },
      grid: { left: 44, right: 12, top: 24, bottom: zoom ? 84 : 64 },
      xAxis: { type: "category", data: structure.valid.map(group => group.label), axisTick: { show: false }, axisLine: { lineStyle: { color: gridLine } }, axisLabel: { color: axisText, interval: 0, rotate: 30, width: 72, overflow: "truncate" } },
      yAxis: { type: "value", minInterval: 1, axisLabel: { color: axisText }, splitLine: { lineStyle: { color: gridLine, type: "dashed" } } },
      ...(zoom ? { dataZoom: [{ type: "slider", startValue: 0, endValue: 9, height: 14, bottom: 6, brushSelect: false }, { type: "inside" }] } : {}),
      series: [{
        name: "人数", type: "bar", barMaxWidth: 28, itemStyle: { color: hireColor, borderRadius: [4, 4, 0, 0] },
        label: { show: true, position: "top", color: axisText },
        data: structure.valid.map(group => group.people_count),
      }],
    };
  }, [structure.valid]);

  const notices = data ? [
    ...data.issues.map(issue => ({ key: issue.code, text: `${issue.message}（涉及 ${issue.count} 条记录）` })),
    ...(data.source_status !== "AVAILABLE" ? [{ key: "source", text: "部分来源字段待核实：入职日期和员工类型按已确认来源统计，待核实来源不计入有效入职。" }] : []),
  ] : [];
  const openCard = (eventType: EventType) => {
    if (!period) return;
    setDetailsRequest({ eventType, query, scope: scopeText(period.date_from, period.date_to) });
  };
  const openTrendPoint = (index: number, seriesName?: string) => {
    const point = data?.trend[index];
    if (!point) return;
    setDetailsRequest({
      eventType: seriesName === "离职" ? "leave" : "hire",
      query: { ...query, preset: "custom", date_from: point.period_start, date_to: point.period_end },
      scope: scopeText(point.period_start, point.period_end),
    });
  };

  return (
    <div className="people-dashboard-page" aria-label="人事看板">
      <section className="people-dashboard-toolbar" aria-label="统计期间">
        <span className="people-dashboard-toolbar-label">统计期间</span>
        <Select aria-label="统计期间" className="people-dashboard-preset" options={presetOptions} value={preset} onChange={changePreset} />
        <DatePicker aria-label="开始日期" allowClear={false} value={shownRange ? dayjs(shownRange[0]) : null}
          onChange={value => changeDate(0, value)} disabledDate={value => value.isAfter(lastDay, "day")} />
        <span className="people-dashboard-toolbar-sep">至</span>
        <DatePicker aria-label="结束日期" allowClear={false} value={shownRange ? dayjs(shownRange[1]) : null}
          onChange={value => changeDate(1, value)} disabledDate={value => value.isAfter(lastDay, "day")} />
        {data && <span className="people-dashboard-asof">统计时点 {data.period.date_to} · 更新于 {dayjs(data.computed_at).format("MM-DD HH:mm")}</span>}
      </section>
      {!data ? <ResourceState error={state.error} reload={state.reload} /> : <>
        {state.error && <Alert type="error" showIcon title="看板刷新失败，显示上次结果" action={<Button onClick={state.reload}>重试</Button>} />}
        {notices.length > 0 && <Alert type="warning" showIcon className="people-dashboard-notice"
          title={`数据有 ${notices.length} 项待核实，相关记录未计入有效统计`}
          description={noticesOpen ? <ul>{notices.map(item => <li key={item.key}>{item.text}</li>)}</ul> : undefined}
          action={<Button type="link" size="small" aria-expanded={noticesOpen} onClick={() => setNoticesOpen(open => !open)}>{noticesOpen ? "收起" : "查看详情"}</Button>} />}

        <div className="people-dashboard-cards">
          {cardMeta.map(card => {
            const value = data.cards[card.key];
            return (
              <section key={card.key} className={`people-dashboard-card people-dashboard-card--${card.key}`} aria-label={card.title}>
                <div className="people-dashboard-card-title"><span className="people-dashboard-card-icon" aria-hidden>{card.icon}</span>{card.title}</div>
                <div className="people-dashboard-card-value">
                  <strong>{value.people_count}</strong><span>人</span>
                  {card.key !== "active" && <small>人次 {value.event_count}</small>}
                </div>
                <div className="people-dashboard-card-footer">
                  <span>{card.key === "active" ? `统计时点 ${data.period.date_to}` : scopeText(data.period.date_from, data.period.date_to)}</span>
                  <Button type="link" size="small" onClick={() => openCard(card.key)}>查看{eventLabels[card.key]}明细<RightOutlined /></Button>
                </div>
              </section>
            );
          })}
        </div>

        <section className="people-dashboard-panel" aria-label="入离职趋势">
          <header className="people-dashboard-panel-head">
            <h3>入离职趋势</h3>
            <span>{granularityText[granularity]} · 单位：人</span>
          </header>
          <OperatingChart title="入离职趋势" option={trendOption} height={280} onSelect={(_, index, seriesName) => openTrendPoint(index, seriesName)} />
          <p className="people-dashboard-hint">点击数据点，查看该期间的入职或离职明细。</p>
        </section>

        <section className="people-dashboard-structure" aria-label="人员结构" aria-busy={structureRefreshing}>
          <header className="people-dashboard-section-head">
            <div>
              <h3>人员结构</h3>
              <span>{data.period.date_to} · 按{dimensionLabel}统计</span>
            </div>
            <Segmented aria-label="结构维度" options={dimensions} value={dimension} onChange={value => setDimension(value as PeopleDashboardQuery["dimension"])} />
          </header>
          <Spin spinning={structureRefreshing} description="正在切换统计维度">
          {!data.structure.length ? <div className="people-dashboard-panel"><Empty description="暂无结构数据" /></div> : (
            <div className="people-dashboard-structure-grid">
              <section className="people-dashboard-panel" aria-label={`${dimensionLabel}占比`}>
                <header className="people-dashboard-panel-head"><h4>{dimensionLabel}占比</h4><span>合计 {structure.total} 人</span></header>
                <div className="people-dashboard-donut">
                  <OperatingChart title={`${dimensionLabel}占比`} option={pieOption} height={200} />
                  <ul className="people-dashboard-legend" aria-label={`${dimensionLabel}占比明细`}>
                    {structure.slices.map(slice => (
                      <li key={slice.key} title={slice.note}>
                        <i style={{ background: slice.color }} aria-hidden />
                        <span className="people-dashboard-legend-label">{slice.label}</span>
                        <b>{slice.people_count}</b>
                        <span className="people-dashboard-legend-ratio">{percent(slice.ratio)}</span>
                      </li>
                    ))}
                  </ul>
                </div>
                <footer className="people-dashboard-panel-foot">
                  <span>{structure.slices.some(slice => slice.key === "pending") ? "浅灰为待核实/未填写记录" : "按人数排序，前 5 项单列"}</span>
                  <Button type="link" size="small" onClick={() => setStructureOpen(true)}>查看全部 {data.structure.length} 项<RightOutlined /></Button>
                </footer>
              </section>
              <section className="people-dashboard-panel" aria-label={`${dimensionLabel}人数对比`}>
                <header className="people-dashboard-panel-head"><h4>{dimensionLabel}人数对比</h4><span>共 {structure.valid.length} 类 · 单位：人</span></header>
                {structure.valid.length ? <OperatingChart title={`${dimensionLabel}人数对比`} option={barOption} height={260} /> : <Empty description="暂无可核实的分类" />}
              </section>
            </div>
          )}
          </Spin>
        </section>

        <Modal open={structureOpen} title={`全部${dimensionLabel}（${data.structure.length} 项）`} footer={null} onCancel={() => setStructureOpen(false)} destroyOnHidden width={640}>
          <Table size="small" rowKey="key" pagination={false} scroll={{ y: 420 }} dataSource={[...data.structure].sort((a, b) => b.people_count - a.people_count)} columns={[
            { title: dimensionLabel, dataIndex: "label" },
            { title: "人数", dataIndex: "people_count", align: "right", width: 90 },
            { title: "占比", dataIndex: "ratio", align: "right", width: 90, render: percent },
            { title: "状态", dataIndex: "state", width: 110, render: (value: Parameters<typeof stateLabel>[0]) => value === "VALID" ? stateLabel(value) : <Tag>{stateLabel(value)}</Tag> },
          ]} />
        </Modal>
      </>}
      {detailsRequest && <PeopleDashboardDetails key={JSON.stringify(detailsRequest)} request={detailsRequest} onClose={() => setDetailsRequest(undefined)} />}
    </div>
  );
}
