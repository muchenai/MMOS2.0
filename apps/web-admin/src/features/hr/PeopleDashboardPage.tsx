import dayjs, { type Dayjs } from "dayjs";
import { useCallback, useEffect, useMemo, useState, type ReactNode } from "react";
import { Alert, Button, DatePicker, Empty, Modal, Segmented, Select, Spin, Table, Tag, Typography } from "antd";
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
  employmentStructure, eventLabels, foldStructure, granularityFor, hireColor, issueObjectText, leaveColor, percent, periodLabel,
  presetRange, scopeText, stateLabel, type EventType,
} from "./peopleDashboardPresentation";
import { usePersistedState } from "../../shared/navigation/usePersistedState";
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
const sourceNotices = {
  hire_date: "入职日期来源待核实，暂不统计入职人数和人次。",
  training_day_one: "培训首日来源待核实，暂不统计入职人数和人次。",
  employment_type: "员工类型按档案现有取值归类，来源尚未与飞书逐值核实。",
};
const granularityText = { day: "按日", week: "按周", month: "按月" } as const;
const cardMeta: { key: EventType; title: string; icon: ReactNode }[] = [
  { key: "active", title: "在职人数", icon: <TeamOutlined /> },
  { key: "hire", title: "当期入职", icon: <UserAddOutlined /> },
  { key: "leave", title: "当期离职", icon: <UserDeleteOutlined /> },
];
const axisText = "#64748B";
const gridLine = "#E3E9F2";
const tooltipBase = { appendTo: "body", confine: true, className: "people-dashboard-tooltip" } as const;
const shanghaiDate = new Intl.DateTimeFormat("sv-SE", { timeZone: "Asia/Shanghai" });

type Preset = PeopleDashboardQuery["preset"];
type StructureGroup = { key: string; label: string };
type PeopleDashboardFilters = {
  preset: Preset;
  range?: [string, string];
  dimension: PeopleDashboardQuery["dimension"];
};

const VALID_PRESETS = new Set<Preset>(["today", "week", "month", "year", "all", "custom"]);
const VALID_DIMENSIONS = new Set<PeopleDashboardQuery["dimension"]>(["department", "employment_type", "position"]);
const DEFAULT_DASHBOARD_FILTERS: PeopleDashboardFilters = {
  preset: "month",
  range: undefined,
  dimension: "department",
};

function isIsoDay(value: unknown): value is string {
  return typeof value === "string" && /^\d{4}-\d{2}-\d{2}$/.test(value) && dayjs(value).isValid();
}

function normalizeDashboardFilters(raw: unknown, fallback: PeopleDashboardFilters): PeopleDashboardFilters {
  if (!raw || typeof raw !== "object") return fallback;
  const candidate = raw as Partial<PeopleDashboardFilters>;
  const preset: Preset =
    typeof candidate.preset === "string" && VALID_PRESETS.has(candidate.preset as Preset)
      ? (candidate.preset as Preset)
      : fallback.preset;
  const dimension: PeopleDashboardQuery["dimension"] =
    typeof candidate.dimension === "string" && VALID_DIMENSIONS.has(candidate.dimension as PeopleDashboardQuery["dimension"])
      ? (candidate.dimension as PeopleDashboardQuery["dimension"])
      : fallback.dimension;
  const range: [string, string] | undefined =
    Array.isArray(candidate.range) &&
    candidate.range.length === 2 &&
    isIsoDay(candidate.range[0]) &&
    isIsoDay(candidate.range[1]) &&
    candidate.range[0] <= candidate.range[1]
      ? [candidate.range[0], candidate.range[1]]
      : undefined;
  return { preset, range, dimension };
}

const day = (value: Dayjs) => value.format("YYYY-MM-DD");

export function PeopleDashboardPage() {
  const [filters, setFilters] = usePersistedState<PeopleDashboardFilters>(
    "workbench.peopleDashboard",
    DEFAULT_DASHBOARD_FILTERS,
    { normalize: normalizeDashboardFilters },
  );
  const { preset, range, dimension } = filters;
  // A reversed pick stays on screen as an error; it never replaces the queried range.
  const [invalidRange, setInvalidRange] = useState<[string, string]>();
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
    useCallback(async (signal: AbortSignal) => ({ query, result: await peopleDashboardApi.read(query, signal) }), [query]),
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
  if (denied && lastData) setLastData(undefined);
  const displayed = denied ? undefined : state.data ?? lastData;
  const data = displayed?.result;
  const period = data?.period;
  const anchor = period?.available_until ?? shanghaiDate.format(new Date());
  const previous = displayed?.query;
  const periodChanged = !previous || previous.preset !== query.preset || previous.date_from !== query.date_from || previous.date_to !== query.date_to;
  const periodPending = !state.error && periodChanged;
  const refreshing = Boolean(data) && !state.error && (state.loading || previous !== query);
  const shownGranularity = previous?.granularity ?? granularity;
  const allPending = periodPending && preset === "all";
  const shownRange: [string, string] | undefined = periodPending ? custom ?? presetRange(query.preset, anchor)
    : period ? [period.date_from, period.date_to] : undefined;

  const pickerRange = invalidRange ?? shownRange;

  const changePreset = (value: Preset) => {
    setInvalidRange(undefined);
    setFilters(prev => ({
      ...prev,
      preset: value,
      range: value !== "custom" ? undefined : (prev.range ?? shownRange),
    }));
  };
  const applyRange = (next: [string, string]) => {
    setInvalidRange(undefined);
    setFilters(prev => ({ ...prev, preset: "custom", range: next }));
  };
  const changeDate = (index: 0 | 1, value: Dayjs | null) => {
    if (!value || !pickerRange) return;
    const next: [string, string] = index === 0 ? [day(value), pickerRange[1]] : [pickerRange[0], day(value)];
    if (next[0] > next[1]) setInvalidRange(next);
    else applyRange(next);
  };
  const lastDay = dayjs(anchor);

  // A dimension switch returns an identical trend in a new array; key the chart on
  // content so the trend is not torn down and redrawn for it.
  const trendKey = JSON.stringify(data?.trend ?? []);
  const trendOption = useMemo<EChartsOption>(() => {
    const points = JSON.parse(trendKey) as NonNullable<typeof data>["trend"];
    return {
      color: [hireColor, leaveColor],
      tooltip: { ...tooltipBase, trigger: "axis" },
      legend: { left: 0, top: 0, icon: "circle", itemWidth: 8, itemHeight: 8, textStyle: { color: axisText }, data: ["入职", "离职"] },
      grid: { left: 36, right: 12, top: 36, bottom: 28 },
      xAxis: { type: "category", boundaryGap: false, data: points.map(item => periodLabel(item.period_start, shownGranularity)), axisLine: { lineStyle: { color: gridLine } }, axisTick: { show: false }, axisLabel: { color: axisText, hideOverlap: true } },
      yAxis: { type: "value", minInterval: 1, axisLabel: { color: axisText }, splitLine: { lineStyle: { color: gridLine, type: "dashed" } } },
      series: [
        { name: "入职", type: "line", symbol: "circle", symbolSize: 8, lineStyle: { width: 2 }, data: points.map(item => item.hire_people) },
        { name: "离职", type: "line", symbol: "circle", symbolSize: 8, lineStyle: { width: 2, type: "dashed" }, data: points.map(item => item.leave_people) },
      ],
    };
  }, [trendKey, shownGranularity]);

  const employment = data?.dimension === "employment_type";
  const structure = useMemo(() => employment ? employmentStructure(data?.structure ?? []) : foldStructure(data?.structure ?? []), [data?.structure, employment]);
  // Label the structure by the dimension the shown data was computed for, not the
  // one just requested, so a pending switch never pairs new titles with old groups.
  const shownDimension = data?.dimension ?? dimension;
  const dimensionLabel = dimensions.find(item => item.value === shownDimension)!.label;
  const structureRefreshing = refreshing && dimension !== shownDimension;
  const pieOption = useMemo<EChartsOption>(() => ({
    tooltip: { ...tooltipBase, trigger: "item", formatter: "{b}：{c} 人（{d}%）" },
    series: [{
      type: "pie", radius: ["52%", "80%"], center: ["50%", "50%"], avoidLabelOverlap: true,
      label: { show: false }, itemStyle: { borderColor: "#fff", borderWidth: 2 },
      data: structure.slices.map(slice => ({ name: slice.label, value: slice.people_count, itemStyle: { color: slice.color } })),
    }],
  }), [structure.slices]);
  const barOption = useMemo<EChartsOption>(() => {
    const zoom = structure.bars.length > 10;
    return {
      tooltip: { ...tooltipBase, trigger: "axis", axisPointer: { type: "shadow" } },
      grid: { left: 44, right: 12, top: 24, bottom: zoom ? 84 : 64 },
      // A pending group whose label does not already say so is named with its state.
      xAxis: { type: "category", data: structure.bars.map(group => group.label), axisTick: { show: false }, axisLine: { lineStyle: { color: gridLine } }, axisLabel: { color: axisText, interval: 0, rotate: 30, width: 72, overflow: "truncate" } },
      yAxis: { type: "value", minInterval: 1, axisLabel: { color: axisText }, splitLine: { lineStyle: { color: gridLine, type: "dashed" } } },
      ...(zoom ? { dataZoom: [{ type: "slider", startValue: 0, endValue: 9, height: 14, bottom: 6, brushSelect: false }, { type: "inside" }] } : {}),
      series: [{
        name: "人数", type: "bar", barMaxWidth: 28, itemStyle: { borderRadius: [4, 4, 0, 0] },
        label: { show: true, position: "top", color: axisText },
        data: structure.bars.map(group => ({ value: group.people_count, itemStyle: { color: group.color } })),
      }],
    };
  }, [structure.bars]);

  const notices = data ? [
    ...data.issues.map(issue => ({
      key: `${issue.code}:${issue.message}`,
      text: `${issue.message}（涉及 ${issue.count} 条记录）`,
      objects: issue.objects.map(issueObjectText),
      unlisted: issue.objects.length ? Math.max(issue.count - issue.objects.length, 0) : 0,
    })),
    ...Object.entries(sourceNotices)
      .filter(([field]) => data.source_field_status[field] === "NEEDS_CONFIRMATION")
      .map(([key, text]) => ({ key, text, objects: [], unlisted: 0 })),
  ] : [];
  const displayedQuery = data && {
    preset: "custom" as const,
    date_from: data.period.date_from,
    date_to: data.period.date_to,
    dimension: data.dimension,
  };
  const openCard = (eventType: EventType) => {
    if (!displayedQuery) return;
    setDetailsRequest({ eventType, query: displayedQuery });
  };
  const openTrendPoint = (index: number, seriesName?: string) => {
    const point = data?.trend[index];
    if (!point) return;
    const next: [string, string] = [point.period_start, point.period_end];
    // The cards and structure follow the clicked period, not only the drill-down.
    applyRange(next);
    setDetailsRequest({
      eventType: seriesName === "离职" ? "leave" : "hire",
      query: { ...displayedQuery, preset: "custom", date_from: next[0], date_to: next[1] },
    });
  };
  // Group keys belong to the dimension the shown structure was computed for.
  const openGroup = (group: StructureGroup) => {
    if (!displayedQuery) return;
    setStructureOpen(false);
    setDetailsRequest({
      eventType: "active",
      query: displayedQuery,
      group: { key: group.key, label: `${dimensionLabel}：${group.label}` },
    });
  };
  // Folded slices hold several groups, so they open the full list to pick one from.
  const selectSlice = (index: number) => {
    const slice = structure.slices[index];
    if (!slice) return;
    if (slice.key === "other" || slice.key === "pending") setStructureOpen(true);
    else openGroup(slice);
  };
  const selectBar = (index: number) => {
    const group = structure.bars[index];
    if (group) openGroup(group);
  };

  return (
    <div className="people-dashboard-page" aria-label="人事看板">
      <section className="people-dashboard-toolbar" aria-label="统计期间">
        <span className="people-dashboard-toolbar-label">统计期间</span>
        <Select aria-label="统计期间" className="people-dashboard-preset" options={presetOptions} value={preset} onChange={changePreset} />
        <DatePicker aria-label="开始日期" disabled={allPending} placeholder={allPending ? "计算中…" : "开始日期"} allowClear={false} value={pickerRange ? dayjs(pickerRange[0]) : null}
          status={invalidRange ? "error" : undefined}
          onChange={value => changeDate(0, value)} disabledDate={value => value.isAfter(lastDay, "day")} />
        <span className="people-dashboard-toolbar-sep">至</span>
        <DatePicker aria-label="结束日期" disabled={allPending} allowClear={false} value={pickerRange ? dayjs(pickerRange[1]) : allPending ? dayjs(anchor) : null}
          status={invalidRange ? "error" : undefined}
          onChange={value => changeDate(1, value)} disabledDate={value => value.isAfter(lastDay, "day")} />
        {invalidRange && <Typography.Text type="danger" role="alert">结束日期不能早于开始日期</Typography.Text>}
        {periodPending ? <span className="people-dashboard-asof" role="status"><Spin size="small" /> 正在加载…{period && ` 当前显示 ${scopeText(period.date_from, period.date_to)} 的结果`}</span>
          : data && <span className="people-dashboard-asof">统计时点 {data.period.date_to} · 更新于 {dayjs(data.computed_at).format("MM-DD HH:mm")}</span>}
      </section>
      {!data ? <ResourceState error={state.error} reload={state.reload} /> : <>
        {state.error && <Alert type="error" showIcon title="看板刷新失败，显示上次结果" action={<Button onClick={state.reload}>重试</Button>} />}
        {notices.length > 0 && <Alert type="warning" showIcon className="people-dashboard-notice"
          title={`数据有 ${notices.length} 项待核实`}
          description={noticesOpen ? <ul>{notices.map(item => (
            <li key={item.key}>
              {item.text}
              {item.objects.length > 0 && <ul className="people-dashboard-notice-objects" aria-label={`${item.text}涉及记录`}>
                {item.objects.map((text, index) => <li key={index}>{text}</li>)}
                {item.unlisted > 0 && <li>另有 {item.unlisted} 条未列出</li>}
              </ul>}
            </li>
          ))}</ul> : undefined}
          action={<Button type="link" size="small" aria-expanded={noticesOpen} onClick={() => setNoticesOpen(open => !open)}>{noticesOpen ? "收起" : "查看详情"}</Button>} />}

        <div className="people-dashboard-cards" aria-busy={periodPending}>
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

        <section className="people-dashboard-panel" aria-label="入离职趋势" aria-busy={periodPending}>
          <header className="people-dashboard-panel-head">
            <h3>入离职趋势</h3>
            <span>{granularityText[shownGranularity]} · 单位：人</span>
          </header>
          <OperatingChart title="入离职趋势" option={trendOption} height={280} onSelect={(_, index, seriesName) => openTrendPoint(index, seriesName)} />
          <p className="people-dashboard-hint">点击数据点，查看该期间的入职或离职明细。</p>
        </section>

        <section className="people-dashboard-structure" aria-label="人员结构" aria-busy={structureRefreshing || periodPending}>
          <header className="people-dashboard-section-head">
            <div>
              <h3>人员结构</h3>
              {employment && data.source_field_status.employment_type === "NEEDS_CONFIRMATION" && <Tag>按档案现有取值归类，员工类型来源待核实</Tag>}
              <span>{data.period.date_to} · 按{dimensionLabel}统计 · 点击图形查看该分组的在职明细</span>
            </div>
            <Segmented aria-label="结构维度" options={dimensions} value={dimension} onChange={value => setFilters(prev => ({ ...prev, dimension: value as PeopleDashboardQuery["dimension"] }))} />
          </header>
          <Spin spinning={structureRefreshing} description="正在切换统计维度">
          {!data.structure.length ? <div className="people-dashboard-panel"><Empty description="暂无结构数据" /></div> : (
            <div className="people-dashboard-structure-grid">
              <section className="people-dashboard-panel" aria-label={`${dimensionLabel}占比`}>
                <header className="people-dashboard-panel-head"><h4>{dimensionLabel}占比</h4><span>合计 {structure.total} 人</span></header>
                <div className="people-dashboard-donut">
                  <OperatingChart title={`${dimensionLabel}占比`} option={pieOption} height={200} onSelect={(_, index) => selectSlice(index)} />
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
                  <span>{employment ? "每项对应右图同名分组；浅灰为未识别或未填写" : structure.slices.some(slice => slice.key === "pending") ? "浅灰为待核实/未填写记录" : "按人数排序，前 5 项单列"}</span>
                  <Button type="link" size="small" onClick={() => setStructureOpen(true)}>查看全部 {data.structure.length} 项<RightOutlined /></Button>
                </footer>
              </section>
              <section className="people-dashboard-panel" aria-label={`${dimensionLabel}人数对比`}>
                <header className="people-dashboard-panel-head"><h4>{dimensionLabel}人数对比</h4><span>共 {structure.bars.length} 类{structure.pending.length ? `（含 ${structure.pending.length} 类待核实，浅灰）` : ""} · 单位：人</span></header>
                <OperatingChart title={`${dimensionLabel}人数对比`} option={barOption} height={260} onSelect={(_, index) => selectBar(index)} />
              </section>
            </div>
          )}
          </Spin>
        </section>

        <Modal
          open={structureOpen}
          className="people-dashboard-structure-modal"
          title={`全部${dimensionLabel}（${data.structure.length} 项）`}
          footer={<Button onClick={() => setStructureOpen(false)}>关闭</Button>}
          onCancel={() => setStructureOpen(false)}
          destroyOnHidden
          width={640}
        >
          <Table size="small" rowKey="key" pagination={false} scroll={{ y: 392 }} dataSource={[...data.structure].sort((a, b) => b.people_count - a.people_count)} columns={[
            { title: dimensionLabel, dataIndex: "label" },
            { title: "人数", dataIndex: "people_count", align: "right", width: 90 },
            { title: "占比", dataIndex: "ratio", align: "right", width: 90, render: percent },
            { title: "状态", dataIndex: "state", width: 110, render: (value: Parameters<typeof stateLabel>[0]) => value === "VALID" ? stateLabel(value) : <Tag>{stateLabel(value)}</Tag> },
            { title: "操作", key: "action", width: 96, render: (_: unknown, group: StructureGroup) => <Button type="link" size="small" aria-label={`查看${group.label}明细`} onClick={() => openGroup(group)}>查看明细</Button> },
          ]} />
        </Modal>
      </>}
      {detailsRequest && <PeopleDashboardDetails key={JSON.stringify(detailsRequest)} request={detailsRequest} onClose={() => setDetailsRequest(undefined)} />}
    </div>
  );
}
