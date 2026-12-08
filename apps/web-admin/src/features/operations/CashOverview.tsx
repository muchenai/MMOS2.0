import { BankAccountBalancePanel } from "../banking/BankAccountBalancePanel";
import { formatCashDisplay } from "./cashDisplay";
import { PERMISSIONS_CHANGED_EVENT } from "../projects/permissions";
import { canReadField, permittedCashQuery, type FieldAccessMap } from "../../shared/finance/fieldAccess";
import { useCallback, useEffect, useMemo, useState } from "react";
import dayjs from "dayjs";
import { Alert, Button, Card, Drawer, Select, Space, Spin, Tooltip, Typography } from "antd";
import type { EChartsOption } from "echarts";
import { usePersistedState } from "../../shared/navigation/usePersistedState";
import { cashApi, type CashEntriesQuery, type CashQuery } from "./cashApi";
import { canQueryCashEntries } from "./cashQueryAccess";
import { CashFilters } from "./CashFilters";
import { cashPeriodDates } from "./cashDates";
import { CashRecords } from "./CashRecords";
import { OperatingChart } from "./OperatingChart";
import { useCashResource } from "./useCashResource";
import "./cash.css";

const compositionColors = ["#3579F6", "#24A6AE", "#7A6DD0", "#8B6DD9", "#6A849E"];
const categoryLabels: Record<string, string> = {
  INVOICE: "发票应收",
  EXPENSE_CLAIM: "费用报销",
  CORPORATE_PAYMENT: "对公付款",
  LOAN_REQUEST: "借款",
  PROJECT_PAYMENT: "项目付款",
};
const formatCategoryLabel = (category: string) => categoryLabels[category] ?? category;
const exclusionLabels: Record<string, string> = { opening: "期初", zero: "零收支", invalid_date: "日期无效", invalid_amount: "金额无效", negative_amount: "负金额", both_directions: "同时有收入与支出", voided: "已作废", pending_review: "待核对", excluded: "不计入资金" };

type CashOverviewPersistedState = {
  query: CashQuery;
  presetName: string;
};

const initialCashOverviewState: CashOverviewPersistedState = {
  query: { grain: "day" },
  presetName: "all",
};

function inferPresetName(query: CashQuery): string {
  if (!query.date_from && !query.date_to) return "all";
  const today = dayjs(
    new Intl.DateTimeFormat("en-CA", {
      timeZone: "Asia/Shanghai",
      year: "numeric",
      month: "2-digit",
      day: "2-digit",
    }).format(new Date()),
  );
  const todayStr = today.format("YYYY-MM-DD");
  if (query.date_to === todayStr) {
    if (query.date_from === todayStr) return "today";
    if (query.date_from === today.startOf("month").format("YYYY-MM-DD")) return "month";
    if (query.date_from === today.startOf("year").format("YYYY-MM-DD")) return "year";
  }
  return "custom";
}

function normalizeCashOverviewState(
  raw: unknown,
  fallback: CashOverviewPersistedState,
): CashOverviewPersistedState {
  if (!raw || typeof raw !== "object") return fallback;
  const obj = raw as Record<string, unknown>;
  const rawQuery = obj.query && typeof obj.query === "object" ? (obj.query as Record<string, unknown>) : undefined;
  const query: CashQuery = {
    grain: rawQuery?.grain === "month" ? "month" : "day",
    ...(typeof rawQuery?.date_from === "string" && rawQuery.date_from ? { date_from: rawQuery.date_from } : {}),
    ...(typeof rawQuery?.date_to === "string" && rawQuery.date_to ? { date_to: rawQuery.date_to } : {}),
    ...(typeof rawQuery?.payer === "string" && rawQuery.payer ? { payer: rawQuery.payer } : {}),
  };
  const presetName =
    typeof obj.presetName === "string" && ["all", "today", "month", "year", "custom"].includes(obj.presetName)
      ? obj.presetName
      : inferPresetName(query);
  return { query, presetName };
}

type CashOverviewProps = { canViewBankAccounts?: boolean; cashAccess?: FieldAccessMap; overviewAccess?: FieldAccessMap; balanceAccess?: FieldAccessMap; canViewBalance?: boolean; canViewJournal?: boolean; canManage: boolean; canAllocate?: boolean; navigate: (path: string) => void };
export function CashOverview(props: CashOverviewProps) {
  return props.canViewJournal === false ? <BalanceOnlyOverview access={props.balanceAccess} enabled={props.canViewBalance === true} canViewBankAccounts={props.canViewBankAccounts} navigate={props.navigate} /> : <LoadedCashOverview {...props} />;
}
function BalanceOnlyOverview({ access, canViewBankAccounts, navigate }: { access?: FieldAccessMap; enabled: boolean; canViewBankAccounts?: boolean; navigate: (path: string) => void }) {
  const [persisted, setPersisted] = usePersistedState<CashOverviewPersistedState>(
    "finance.home.cashOverview",
    initialCashOverviewState,
    { normalize: normalizeCashOverviewState },
  );
  const { query } = persisted;
  const setQuery = (next: CashQuery) => setPersisted({ query: next, presetName: inferPresetName(next) });
  const setPresetName = (presetName: string) => setPersisted((previous) => ({ ...previous, presetName }));
  const dates = canReadField(access, "date_from") && canReadField(access, "date_to");
  return <section className="cash-overview" aria-label="财务概览"><CashFilters showPresets presetName={persisted.presetName} onPresetChange={setPresetName} showClear={Boolean(query.date_from || query.date_to)} onClear={() => setPersisted(initialCashOverviewState)} canFilterDates={dates} canFilterPayer={false} value={query} onChange={setQuery} showGrain={false} />{canViewBankAccounts && <BankAccountBalancePanel dateFrom={dates ? query.date_from : undefined} dateTo={dates ? query.date_to : undefined} navigate={navigate} />}</section>;
}
function LoadedCashOverview({ canViewBankAccounts = false, cashAccess, overviewAccess, canManage, canAllocate = false, navigate }: CashOverviewProps) {
  const [persisted, setPersisted, resetPersisted] = usePersistedState<CashOverviewPersistedState>(
    "finance.home.cashOverview",
    initialCashOverviewState,
    { normalize: normalizeCashOverviewState },
  );
  const { query } = persisted;
  const setQuery = useCallback(
    (next: CashQuery) => setPersisted({ query: next, presetName: inferPresetName(next) }),
    [setPersisted],
  );
  const [drill, setDrill] = useState<{ title: string; query: CashEntriesQuery }>();
  const effectiveQuery = useMemo(() => permittedCashQuery(query, cashAccess, overviewAccess ?? {}), [query, cashAccess, overviewAccess]);
  useEffect(() => {
    const clear = () => { setDrill(undefined); resetPersisted(); };
    window.addEventListener(PERMISSIONS_CHANGED_EVENT, clear);
    return () => window.removeEventListener(PERMISSIONS_CHANGED_EVENT, clear);
  }, [resetPersisted]);
  const key = JSON.stringify(effectiveQuery);
  const state = useCashResource(useCallback((signal) => cashApi.overview(effectiveQuery, signal), [effectiveQuery]), key);
  const data = state.data;
  const listQuery = useMemo<CashEntriesQuery>(() => ({ date_from: effectiveQuery.date_from, date_to: effectiveQuery.date_to, payer: effectiveQuery.payer, effective_only: true }), [effectiveQuery]);
  const canFilterDates = cashAccess?.business_date?.read === "full" && overviewAccess?.period?.read === "full";
  const canFilterPayer = cashAccess?.payer?.read === "full" && overviewAccess?.payer?.read === "full";
  const canList = canQueryCashEntries(listQuery, cashAccess)
    && (!(listQuery.date_from || listQuery.date_to) || (canFilterDates && data?.field_access?.period?.read === "full"))
    && (listQuery.payer == null || (canFilterPayer && data?.field_access?.payer?.read === "full"));
  const canDrill = (changes: CashEntriesQuery) => canList && canQueryCashEntries({ ...listQuery, ...changes }, cashAccess)
    && (!(changes.date_from || changes.date_to) || (canFilterDates && data?.field_access?.period?.read === "full"))
    && (changes.payer == null || (canFilterPayer && data?.field_access?.payer?.read === "full"))
    && (changes.category == null || (overviewAccess?.category?.read === "full" && data?.field_access?.category?.read === "full"));
  const openDrill = (title: string, changes: CashEntriesQuery) => { if (canDrill(changes)) setDrill({ title, query: { ...listQuery, ...changes } }); };
  const trend: EChartsOption = { tooltip: { trigger: "axis", renderMode: "richText" }, legend: { top: 0, data: ["收入", "支出", "净额"].filter((_, index) => canReadField(data?.field_access, ["income", "expense", "net"][index])) }, grid: { left: 65, right: 20, bottom: 50, top: 45 }, xAxis: { type: "category", data: data?.trend.map((point) => point.period ?? "") ?? [] }, yAxis: { type: "value", name: "元" }, series: [
    { name: "收入", type: "bar" as const, barMaxWidth: 40, itemStyle: { color: "#3579F6" }, data: data?.trend.map((point) => point.income == null ? null : Number(point.income)) ?? [] },
    { name: "支出", type: "bar" as const, barMaxWidth: 40, itemStyle: { color: "#24A6AE" }, data: data?.trend.map((point) => point.expense == null ? null : Number(point.expense)) ?? [] },
    { name: "净额", type: "line" as const, itemStyle: { color: "#7A6DD0" }, data: data?.trend.map((point) => point.net == null ? null : Number(point.net)) ?? [] },
  ].filter((_, index) => canReadField(data?.field_access, ["income", "expense", "net"][index])) };
  const compositionItems = (data?.composition ?? [])
    .filter(item => item.amount != null && item.category != null)
    .map((item, index) => ({
      code: item.category!,
      name: formatCategoryLabel(item.category!),
      amount: item.amount!,
      value: Number(item.amount),
      itemStyle: { color: compositionColors[index % compositionColors.length] },
    }));
  const composition: EChartsOption = {
    tooltip: { trigger: "item", renderMode: "richText", formatter: "{b}: {c} 元 ({d}%)" },
    series: [{ type: "pie", radius: ["40%", "65%"], label: { show: false }, data: compositionItems }],
  };
  const payers: EChartsOption = { tooltip: { trigger: "axis", renderMode: "richText" }, grid: { left: 110, right: 28, bottom: 35, top: 15 }, xAxis: { type: "value", name: "元" }, yAxis: { type: "category", inverse: true, axisLabel: { width: 90, overflow: "truncate" }, data: data?.payers.map((item) => item.label ?? "") ?? [] }, series: [{ type: "bar", barMaxWidth: 32, itemStyle: { color: "#3579F6" }, data: data?.payers.filter(item => item.amount != null && item.label != null).map((item) => Number(item.amount)) ?? [] }] };
  // The journal reads `from`/`to`, so it opens on the period being analysed instead of its own default.
  const journalDates = new URLSearchParams({ ...(effectiveQuery.date_from ? { from: effectiveQuery.date_from } : {}), ...(effectiveQuery.date_to ? { to: effectiveQuery.date_to } : {}) }).toString();
  const journalPath = journalDates ? `/workbench/cash?${journalDates}` : "/workbench/cash";
  const setPresetName = useCallback(
    (presetName: string) => setPersisted((previous) => ({ ...previous, presetName })),
    [setPersisted],
  );
  const hasFilters = Boolean(effectiveQuery.date_from || effectiveQuery.date_to || effectiveQuery.payer);
  return <section aria-label="财务概览" className="cash-overview">
    <CashFilters showPresets presetName={persisted.presetName} onPresetChange={setPresetName} showClear={hasFilters} onClear={() => { resetPersisted(); setDrill(undefined); }} canFilterDates={canFilterDates} canFilterPayer={canFilterPayer} showGrain={false} value={effectiveQuery} onChange={(value) => { setQuery(value); setDrill(undefined); }} actions={<><Button onClick={state.reload}>刷新财务数据</Button><Button type={canManage ? "primary" : "default"} onClick={() => navigate(journalPath)}>{canManage ? "维护日记账" : "查看日记账"}</Button></>} />
    <div className="cash-analysis-heading"><div><Typography.Title level={4}>收支分析</Typography.Title><Typography.Text type="secondary">{effectiveQuery.date_from || "最早登记"} 至 {effectiveQuery.date_to || "最新登记"}</Typography.Text></div></div>
    {state.error && <Alert type="error" showIcon title={state.error.message} description={data ? `保留上次成功数据，更新时间 ${new Date(data.computed_at ?? "").toLocaleString("zh-CN", { timeZone: "Asia/Shanghai" })}。` : "财务数据尚未成功读取。"} action={<Button onClick={state.reload}>重试</Button>} />}
    {!data && !state.error && <Spin aria-label="正在读取财务概览" />}
    {data && <>
      <div className="cash-kpis">{([{ key: "income", title: "实际收入", value: data.income }, { key: "expense", title: "实际支出", value: data.expense }, { key: "net", title: "收支净额", value: data.net }] as const).map((metric) => <button className={`cash-kpi cash-kpi--${metric.key}${Number(metric.value) < 0 ? " cash-kpi--negative" : ""}`} key={metric.key} disabled={!canReadField(data.field_access, metric.key) || !canDrill({ direction: metric.key })} onClick={() => openDrill(`${metric.title}明细`, { direction: metric.key })}><span>{metric.title}（元）</span><strong>{canReadField(data.field_access, metric.key) ? formatCashDisplay(metric.value) : "无权限"}</strong><small>{canDrill({ direction: metric.key }) ? "查看原始流水" : "明细无权限"}</small></button>)}</div>
      <Typography.Paragraph className="cash-source-note" type="secondary">{data.count} 笔有效交易 · 更新于 {new Date(data.computed_at ?? "").toLocaleString("zh-CN", { timeZone: "Asia/Shanghai" })} · <Tooltip title={data.source_note}><button className="cash-info-button" type="button">统计口径</button></Tooltip></Typography.Paragraph>
      {data.exclusions.length > 0 && <Alert showIcon type="warning" title={`有 ${data.exclusions.length} 笔记录未计入实际收支`} description={<Space wrap>{Object.entries(data.exclusions.reduce<Record<string, number>>((totals, row) => ({ ...totals, [row.reason ?? "未知"]: (totals[row.reason ?? "未知"] ?? 0) + 1 }), {})).map(([reason, count]) => <span key={reason}>{exclusionLabels[reason] ?? reason}：{count}笔</span>)}<Button type="link" onClick={() => navigate(journalPath)}>查看原始日记账</Button></Space>} />}
      <div className="cash-trend-grid">{canReadField(data.field_access, "period") && ["income", "expense", "net"].some(key => canReadField(data.field_access, key)) && <Card size="small" title="实际收支趋势" extra={<Select aria-label="现金趋势粒度" value={effectiveQuery.grain ?? "day"} onChange={grain => { setQuery({ ...effectiveQuery, grain }); setDrill(undefined); }} options={[{ value: "day", label: "按日" }, { value: "month", label: "按自然月" }]} />}><OperatingChart title="实际收支趋势" option={trend} onSelect={canList && canFilterDates && data.field_access?.period?.read === "full" ? (period) => openDrill(`${period} 收支明细`, { direction: "net", ...cashPeriodDates(period, effectiveQuery) }) : undefined} /></Card>}</div>
      <div className="cash-charts">{canReadField(data.field_access, "category_amount") && canReadField(data.field_access, "category") && <Card size="small" title="支出业务构成"><div className="cash-composition"><OperatingChart title="支出业务构成" option={composition} onSelect={canDrill({ category: "", direction: "expense" }) ? (_label, index) => { const item = compositionItems[index]; if (item) openDrill(`${item.name}明细`, { category: item.code, direction: "expense" }); } : undefined} /><ul className="cash-composition-list">{compositionItems.map(item => {
        const total = data.composition.reduce((sum, part) => sum + Number(part.amount ?? 0), 0);
        const percent = total > 0 ? `${(Number(item.amount) / total * 100).toFixed(1)}%` : "—";
        return <li key={item.code}><button disabled={!canDrill({ category: item.code, direction: "expense" })} onClick={() => openDrill(`${item.name}明细`, { category: item.code, direction: "expense" })}><span className="cash-composition-label"><span className="cash-composition-swatch" aria-hidden="true" style={{ backgroundColor: item.itemStyle.color }} />{item.name}</span><span className="cash-composition-value"><strong>{formatCashDisplay(item.amount)}</strong> <small>{percent}</small></span></button></li>;
      })}</ul></div></Card>}{canReadField(data.field_access, "payer_amount") && canReadField(data.field_access, "payer") && <Card size="small" title="付款人收入排行"><OperatingChart title="付款人收入排行" option={payers} onSelect={canDrill({ payer: "", direction: "income" }) ? (_label, index) => { const payer = data.payers[index]; if (payer?.payer != null) openDrill(`${payer.label}收入明细`, { payer: payer.payer, direction: "income" }); } : undefined} /></Card>}</div>
    </>}
    <Drawer title={<span id="cash-drill-title">{drill?.title}</span>} aria-labelledby="cash-drill-title" open={Boolean(drill)} onClose={() => setDrill(undefined)} size={1100} destroyOnHidden>
      {drill && canDrill(drill.query) && <><Typography.Paragraph type="secondary">{drill.query.date_from || "最早登记"} 至 {drill.query.date_to || "最新登记"} · {drill.query.payer ?? "全部收付款方"}</Typography.Paragraph><CashRecords query={drill.query} canManage={canAllocate} onChanged={state.reload} /></>}
    </Drawer>
    {canViewBankAccounts && <BankAccountBalancePanel dateFrom={effectiveQuery.date_from} dateTo={effectiveQuery.date_to} canDrill={cashAccess?.bank_account_id?.read === "full"} navigate={navigate} />}
  </section>;
}
