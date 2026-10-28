import { useCallback, useMemo, useState } from "react";
import { Alert, Button, Card, Drawer, Space, Spin, Typography } from "antd";
import type { EChartsOption } from "echarts";
import { cashApi, type CashEntriesQuery } from "./cashApi";
import { CashFilters } from "./CashFilters";
import { cashPeriodDates, initialCashQuery } from "./cashDates";
import { CashRecords } from "./CashRecords";
import { OperatingChart } from "./OperatingChart";
import { useCashResource } from "./useCashResource";
import "./cash.css";

const exclusionLabels: Record<string, string> = { opening: "期初", zero: "零收支", invalid_date: "日期无效", invalid_amount: "金额无效", negative_amount: "负金额", both_directions: "同时有收入与支出", voided: "已作废" };

export function CashOverview({ canManage, navigate }: { canManage: boolean; navigate: (path: string) => void }) {
  const [query, setQuery] = useState(initialCashQuery);
  const [drill, setDrill] = useState<{ title: string; query: CashEntriesQuery }>();
  const key = JSON.stringify(query);
  const state = useCashResource(useCallback((signal) => cashApi.overview(query, signal), [query]), key);
  const data = state.data;
  const listQuery = useMemo<CashEntriesQuery>(() => ({ date_from: query.date_from, date_to: query.date_to, payer: query.payer, effective_only: true }), [query]);
  const openDrill = (title: string, changes: CashEntriesQuery) => setDrill({ title, query: { ...listQuery, ...changes } });
  const trend: EChartsOption = { tooltip: { trigger: "axis", renderMode: "richText" }, legend: { top: 0, data: ["收入", "支出", "净额"] }, grid: { left: 65, right: 20, bottom: 50, top: 45 }, xAxis: { type: "category", data: data?.trend.map((point) => point.period) ?? [] }, yAxis: { type: "value", name: "元" }, series: [
    { name: "收入", type: "bar", barMaxWidth: 40, itemStyle: { color: "#3579F6" }, data: data?.trend.map((point) => Number(point.income)) ?? [] },
    { name: "支出", type: "bar", barMaxWidth: 40, itemStyle: { color: "#39A579" }, data: data?.trend.map((point) => Number(point.expense)) ?? [] },
    { name: "净额", type: "line", itemStyle: { color: "#E6A23C" }, data: data?.trend.map((point) => Number(point.net)) ?? [] },
  ] };
  const composition: EChartsOption = { color: ["#3579F6", "#39A579", "#E6A23C", "#8B6DD9", "#6A849E"], legend: { type: "scroll", bottom: 0 }, tooltip: { trigger: "item", renderMode: "richText", formatter: "{b}: {c} 元 ({d}%)" }, series: [{ type: "pie", radius: ["40%", "65%"], center: ["50%", "43%"], label: { show: false }, data: data?.composition.map((item) => ({ name: item.category, value: Number(item.amount) })) ?? [] }] };
  const payers: EChartsOption = { tooltip: { trigger: "axis", renderMode: "richText" }, grid: { left: 110, right: 28, bottom: 35, top: 15 }, xAxis: { type: "value", name: "元" }, yAxis: { type: "category", inverse: true, axisLabel: { width: 90, overflow: "truncate" }, data: data?.payers.map((item) => item.label) ?? [] }, series: [{ type: "bar", barMaxWidth: 32, itemStyle: { color: "#3579F6" }, data: data?.payers.map((item) => Number(item.amount)) ?? [] }] };
  return <section aria-label="财务概览" className="cash-overview">
    <div className="cash-heading"><div><Typography.Title level={3}>财务概览</Typography.Title><Typography.Text type="secondary">按业务发生日期统计实际现金收支</Typography.Text></div><Space wrap><Button onClick={state.reload}>刷新财务数据</Button><Button type={canManage ? "primary" : "default"} onClick={() => navigate("/workbench/cash")}>{canManage ? "维护日记账" : "查看日记账"}</Button></Space></div>
    <CashFilters value={query} onChange={(value) => { setQuery(value); setDrill(undefined); }} />
    {state.error && <Alert type="error" showIcon title={state.error.message} description={data ? `保留上次成功数据，更新时间 ${new Date(data.computed_at).toLocaleString("zh-CN", { timeZone: "Asia/Shanghai" })}。` : "财务数据尚未成功读取。"} action={<Button onClick={state.reload}>重试</Button>} />}
    {!data && !state.error && <Spin aria-label="正在读取财务概览" />}
    {data && <>
      <div className="cash-kpis">{([{ key: "income", title: "实际收入", value: data.income }, { key: "expense", title: "实际支出", value: data.expense }, { key: "net", title: "收支净额", value: data.net }] as const).map((metric) => <button className={`cash-kpi cash-kpi--${metric.key}${Number(metric.value) < 0 ? " cash-kpi--negative" : ""}`} key={metric.key} onClick={() => openDrill(`${metric.title}明细`, { direction: metric.key })}><span>{metric.title}（元）</span><strong>{metric.value}</strong><small>查看原始流水</small></button>)}</div>
      <Typography.Paragraph className="cash-source-note" type="secondary">{data.count} 笔有效交易 · 更新于 {new Date(data.computed_at).toLocaleString("zh-CN", { timeZone: "Asia/Shanghai" })} · {data.source_note}</Typography.Paragraph>
      {data.coverage === "no_records" && <Alert showIcon type="info" title="当前范围没有有效登记记录" description="零汇总只表示当前没有命中的有效流水，不代表业务已经核实。" />}
      {data.exclusions.length > 0 && <Alert showIcon type="warning" title={`有 ${data.exclusions.length} 笔记录未计入实际收支`} description={<Space wrap>{Object.entries(data.exclusions.reduce<Record<string, number>>((totals, row) => ({ ...totals, [row.reason]: (totals[row.reason] ?? 0) + 1 }), {})).map(([reason, count]) => <span key={reason}>{exclusionLabels[reason] ?? reason}：{count}笔</span>)}<Button type="link" onClick={() => navigate("/workbench/cash")}>查看原始日记账</Button></Space>} />}
      <Card size="small" title="实际收支趋势"><OperatingChart title="实际收支趋势" option={trend} onSelect={(period) => openDrill(`${period} 收支明细`, { direction: "net", ...cashPeriodDates(period, query) })} /></Card>
      <div className="cash-charts"><Card size="small" title="支出业务构成"><OperatingChart title="支出业务构成" option={composition} onSelect={(category) => openDrill(`${category}明细`, { category, direction: "expense" })} /></Card><Card size="small" title="付款人收入排行"><OperatingChart title="付款人收入排行" option={payers} onSelect={(_label, index) => { const payer = data.payers[index]; if (payer) openDrill(`${payer.label}收入明细`, { payer: payer.payer, direction: "income" }); }} /></Card></div>
      <Card title="现金收支明细" size="small"><CashRecords query={listQuery} canManage={canManage} onChanged={state.reload} /></Card>
    </>}
    <Drawer title={<span id="cash-drill-title">{drill?.title}</span>} aria-labelledby="cash-drill-title" open={Boolean(drill)} onClose={() => setDrill(undefined)} size={1100} destroyOnHidden>
      {drill && <><Typography.Paragraph type="secondary">{drill.query.date_from || "最早登记"} 至 {drill.query.date_to || "最新登记"} · {drill.query.payer ?? "全部收付款人"}</Typography.Paragraph>{drill.query.category && <Alert type="info" title="所选分类分配金额不等于整笔流水金额；此处保留命中的原始记录。" style={{ marginBottom: 16 }} />}<CashRecords query={drill.query} canManage={canManage} onChanged={state.reload} /></>}
    </Drawer>
  </section>;
}
