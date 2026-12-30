import { useCallback, useMemo, type ReactNode } from "react";
import { Alert, Button, Empty } from "antd";
import type { EChartsOption } from "echarts";
import { SummaryCards, formatSummaryAmount, type SummaryCard } from "@mmos/ui";
import type { Capabilities, Schema } from "../projects/api";
import { useResource } from "../projects/useResource";
import { ResourceState } from "../projects/ResourceState";
import { canReadField, permittedCashQuery, type FieldAccessMap } from "../../shared/finance/fieldAccess";
import { withheld } from "../../shared/finance/totals";
import { settlementApi, type BillingTrend, type ReceivableAging } from "../settlement/api";
import { cashApi } from "../operations/cashApi";
import { financeApprovalApi } from "../finance-approvals/api";
import { canGroupFinanceApprovals } from "../finance-approvals/access";
import { CashOverview } from "../operations/CashOverview";
import { OperatingChart } from "../operations/OperatingChart";
import { financeHomeAccess } from "./access";
import { financeHomeApi } from "./api";
import "./financeHome.css";

type Navigate = (path: string) => void;
type Loaded<T> = { data?: T; error?: Error; reload: () => void };

const PARTIAL_TOTAL = "仅含可查看金额的项目";
const MATTERS_PENDING = "/invoices?invoice_tab=matters&matter_status=PENDING";
const UNALLOCATED_FIELDS = ["income", "expense", "allocation_amount", "unallocated_amount", "status", "inclusion_state", "is_opening"] as const;
const none = () => Promise.resolve(undefined);
/** Server-side list filters require full reads; a card only opens a filter its list can apply. */
const fullRead = (access: FieldAccessMap | undefined, key: string) => access?.[key]?.read === "full";
const nonZero = (value: string | null | undefined) => value != null && /[1-9]/.test(value);
const yuan = (value: string | number) => `${formatSummaryAmount(value)} 元`;
const hints = (...parts: (string | false | undefined)[]) => parts.filter(Boolean).join(" · ") || undefined;
function currentMonth() {
  const today = new Intl.DateTimeFormat("en-CA", { timeZone: "Asia/Shanghai" }).format(new Date());
  return { date_from: `${today.slice(0, 8)}01`, date_to: today };
}

/** The workbench's 财务首页 tab: the tab label names it, so the page carries no header of its own. */
export function FinanceHomePage({ capabilities, navigate }: { capabilities: Capabilities; navigate: Navigate }) {
  return <section className="finance-home" aria-label="财务首页">
    <FinanceHomeBody capabilities={capabilities} navigate={navigate} />
  </section>;
}

function FinanceHomeBody({ capabilities, navigate }: { capabilities: Capabilities; navigate: Navigate }) {
  const { journal, balance, banks, invoices, receipts, receivables, approvals } = financeHomeAccess(capabilities);
  const fields = capabilities.finance_fields;
  const month = useMemo(() => currentMonth(), []);
  // Without readable periods the overview ignores dates, and its total would not be this month's.
  const monthFilterable = Boolean(permittedCashQuery(month, fields?.cash, fields?.cash_overview).date_from);
  const mattersListable = invoices && fullRead(fields?.invoice, "status") && fullRead(fields?.invoice, "amount");

  const monthCash = useResource(useCallback((signal: AbortSignal) => journal && monthFilterable ? financeHomeApi.cashOverview({ ...month, grain: "day" }, signal) : none(), [journal, monthFilterable, month]));
  const journalTodo = useResource(useCallback((signal: AbortSignal) => journal ? cashApi.summary(signal) : none(), [journal]));
  const balances = useResource(useCallback((signal: AbortSignal) => banks ? financeHomeApi.bankBalances(signal) : none(), [banks]));
  const due = useResource(useCallback((signal: AbortSignal) => receivables ? settlementApi.receivableSummary(signal) : none(), [receivables]));
  const billing = useResource(useCallback((signal: AbortSignal) => invoices ? settlementApi.invoiceSummary(signal) : none(), [invoices]));
  const matters = useResource(useCallback((signal: AbortSignal) => mattersListable ? financeHomeApi.pendingMatters(signal) : none(), [mattersListable]));
  const payments = useResource(useCallback((signal: AbortSignal) => approvals ? financeApprovalApi.summary({}, signal) : none(), [approvals]));
  const aging = useResource(useCallback((signal: AbortSignal) => receivables ? settlementApi.receivableAging(signal) : none(), [receivables]));
  const trend = useResource(useCallback((signal: AbortSignal) => invoices || receipts ? settlementApi.billingTrend(signal) : none(), [invoices, receipts]));

  const figures: SummaryCard[] = [];
  if (banks) figures.push(bankTotalCard(balances, navigate));
  if (journal) {
    const { net, income, expense } = monthCash.data ?? {};
    figures.push({
      key: "month", label: "本月净收支", kind: "amount", unit: "元", value: net,
      status: net == null || !nonZero(net) ? undefined : net.startsWith("-") ? "negative" : "positive",
      unavailable: monthFilterable ? withheld(monthCash) : "无权限",
      hint: monthCash.data && (income != null || expense != null) ? `收入 ${income == null ? "—" : yuan(income)} / 支出 ${expense == null ? "—" : yuan(expense)}` : undefined,
      onClick: () => navigate(`/workbench/cash?from=${month.date_from}&to=${month.date_to}`),
    });
  }
  if (receivables) {
    const { outstanding_amount: outstanding, overdue_amount: overdue, partial } = due.data ?? {};
    figures.push({
      key: "receivables", label: "应收待收", kind: "amount", unit: "元", value: outstanding, unavailable: withheld(due),
      hint: hints(overdue != null && `其中逾期 ${yuan(overdue)}`, partial && PARTIAL_TOTAL),
      // Orange only flags money actually overdue; zero stays neutral.
      hintStatus: nonZero(overdue) ? "warning" : undefined,
      onClick: outstanding != null && fullRead(fields?.receivable, "outstanding_amount") ? () => navigate("/receipts?receipt_tab=receivables&receivable_scope=outstanding") : undefined,
    });
  }
  if (invoices) {
    const { pending_amount: pending, partial } = billing.data ?? {};
    figures.push({
      key: "invoices", label: "待开票金额", kind: "amount", unit: "元", value: pending, unavailable: withheld(billing),
      hint: partial ? PARTIAL_TOTAL : undefined,
      onClick: pending != null && mattersListable ? () => navigate(MATTERS_PENDING) : undefined,
    });
  }

  const todos: SummaryCard[] = [];
  if (mattersListable) todos.push({ key: "matters", label: "待开票申请", unit: "项", value: matters.data?.count, unavailable: withheld(matters), status: matters.data?.count ? "warning" : undefined, onClick: () => navigate(MATTERS_PENDING) });
  if (journal) {
    const { pending_review_count: pending, unallocated_income_amount: income, unallocated_expense_amount: expense } = journalTodo.data ?? {};
    const unavailable = withheld(journalTodo);
    const canFilterUnallocated = UNALLOCATED_FIELDS.every(key => fullRead(fields?.cash, key));
    todos.push(
      { key: "review", label: "待核对流水", unit: "笔", value: pending, unavailable, status: pending ? "warning" : undefined, onClick: pending != null && canReadField(fields?.cash, "inclusion_state") ? () => navigate("/workbench/cash?state=PENDING_REVIEW") : undefined },
      { key: "unallocated-income", label: "未关联收入", kind: "amount", unit: "元", value: income, unavailable, onClick: income != null && canFilterUnallocated ? () => navigate("/workbench/cash?direction=income&unallocated_only=1") : undefined },
      { key: "unallocated-expense", label: "未关联支出", kind: "amount", unit: "元", value: expense, unavailable, onClick: expense != null && canFilterUnallocated ? () => navigate("/workbench/cash?direction=expense&unallocated_only=1") : undefined },
    );
  }
  if (banks) todos.push(differenceCard(balances, navigate));
  if (approvals) {
    const { unpaid_count: count, unpaid_amount: amount } = payments.data ?? {};
    const grouped = canGroupFinanceApprovals(capabilities);
    todos.push({ key: "payments", label: "待付款审批", unit: "单", value: count, unavailable: withheld(payments), hint: hints(amount != null && `待付 ${yuan(amount)}`, grouped && "各审批类型合计"), status: count ? "warning" : undefined, onClick: () => navigate(grouped ? "/finance/approvals?scope=all" : "/finance/approvals") });
  }

  const failedSummaryReloads = [monthCash, journalTodo, balances, due, billing, matters, payments]
    .filter((resource) => Boolean(resource.error))
    .map((resource) => resource.reload);
  const charts = receivables || invoices || receipts;
  if (!figures.length && !todos.length && !charts && !journal) return <Empty className="finance-home-empty" description="当前账号暂无可显示的财务汇总" />;
  return <div className="finance-home-body">
    {failedSummaryReloads.length > 0 && (
      <Alert
        type="error"
        showIcon
        title="部分财务汇总卡片未能加载"
        description="其余已加载的数据不受影响，可点击重试重新获取失败项。"
        action={<Button size="small" onClick={() => failedSummaryReloads.forEach((reload) => reload())}>重试失败项</Button>}
      />
    )}
    {figures.length > 0 && <section className="finance-home-figures" aria-label="资金与应收"><SummaryCards items={figures} /></section>}
    {todos.length > 0 && <section className="finance-home-section" aria-label="待我处理">
      <h2 className="finance-home-heading">待我处理</h2>
      <SummaryCards items={todos} />
    </section>}
    {charts && <div className="finance-home-charts">
      {receivables && <AgingChart state={aging} />}
      {(invoices || receipts) && <BillingTrendChart state={trend} />}
    </div>}
    {journal && <CashOverview canViewJournal canViewBalance={balance} canViewBankAccounts={false}
      cashAccess={fields?.cash} overviewAccess={fields?.cash_overview} balanceAccess={fields?.cash_balance}
      canManage={capabilities.operations?.["annotation.manage_cash_journal"] === true}
      canAllocate={capabilities.operations?.["annotation.allocate_cash_entry"] === true} navigate={navigate} />}
  </div>;
}

type BankBalances = Schema["BankBalancesOut"];
const TOTAL_FIELDS = ["total_balance", "current_balance", "opening_amount", "opening_date"];
function bankTotalCard(state: Loaded<BankBalances | undefined>, navigate: Navigate): SummaryCard {
  const data = state.data;
  // The server totals only fully readable, confirmed balances of every account.
  const readable = TOTAL_FIELDS.every(key => fullRead(data?.field_access, key));
  return {
    key: "banks", label: "账户总余额", kind: "amount", unit: "元", value: data?.total_balance,
    unavailable: state.error ? "未能加载" : !data ? undefined : !readable ? "无权限" : data.items.length ? "待完善" : "暂无账户",
    hint: data && readable && data.items.length && data.total_balance == null ? "有账户尚未确认期初余额" : undefined,
    onClick: () => navigate("/finance/banking"),
  };
}
function differenceCard(state: Loaded<BankBalances | undefined>, navigate: Navigate): SummaryCard {
  const items = state.data?.items ?? [];
  const readable = items.filter(item => canReadField(item.field_access, "difference"));
  // Differences come from each account's latest balance check.
  const differing = readable.filter(item => nonZero(item.difference));
  const stale = differing.filter(item => item.is_stale === true).length;
  return {
    key: "differences", label: "余额有差额的账户", unit: "个",
    value: state.data && (readable.length || !items.length) ? differing.length : null,
    unavailable: state.error ? "未能加载" : state.data ? "无权限" : undefined,
    status: differing.length ? "warning" : undefined,
    hint: hints(readable.length > 0 && readable.length < items.length && "仅含可查看差额的账户", stale > 0 && `其中 ${stale} 个核对后有新流水或变更`),
    onClick: () => navigate("/finance/banking"),
  };
}

function ChartPanel({ title, note, children }: { title: string; note?: string; children: ReactNode }) {
  return <section className="finance-home-chart" aria-label={title}>
    <h2 className="finance-home-heading">{title}</h2>
    {note && <p className="finance-home-note">{note}</p>}
    {children}
  </section>;
}
const axisAmount = (value: unknown) => yuan(String(value));

const AGING_LABELS: Record<Schema["SettlementAgingBucket"]["key"], string> = {
  current: "未到期", "1_30": "1–30 天", "31_60": "31–60 天", "61_90": "61–90 天", over_90: "90 天以上",
};
function AgingChart({ state }: { state: Loaded<ReceivableAging | undefined> }) {
  const buckets = state.data?.buckets;
  const option = useMemo<EChartsOption | undefined>(() => buckets && {
    tooltip: { trigger: "axis", renderMode: "richText", valueFormatter: axisAmount },
    grid: { left: 72, right: 20, top: 20, bottom: 30 },
    xAxis: { type: "category", data: buckets.map(bucket => AGING_LABELS[bucket.key]) },
    yAxis: { type: "value", name: "元" },
    series: [{
      name: "应收余额", type: "bar", barMaxWidth: 40,
      data: buckets.map(bucket => bucket.amount == null ? null : { value: Number(bucket.amount), itemStyle: { color: bucket.key === "current" ? "#3579F6" : "#E8833A" } }),
    }],
  }, [buckets]);
  const readable = buckets?.some(bucket => bucket.amount != null);
  return <ChartPanel title="应收账龄" note={readable && state.data?.partial ? PARTIAL_TOTAL : undefined}>
    {!state.data ? <ResourceState error={state.error} reload={state.reload} errorTitle="应收账龄未能加载" />
      : readable && option ? <OperatingChart title="应收账龄" option={option} height={260} />
        : <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="无权限查看账龄金额" />}
  </ChartPanel>;
}

const TREND_SERIES = [
  { key: "issued_amount", name: "开票", color: "#3579F6" },
  { key: "received_amount", name: "回款", color: "#24A6AE" },
] as const;
function BillingTrendChart({ state }: { state: Loaded<BillingTrend | undefined> }) {
  const months = state.data?.months;
  // A ledger the account cannot list arrives as an all-empty column and is left out.
  const series = useMemo(() => TREND_SERIES.filter(item => months?.some(month => month[item.key] != null)), [months]);
  const option = useMemo<EChartsOption | undefined>(() => months && {
    tooltip: { trigger: "axis", renderMode: "richText", valueFormatter: axisAmount },
    legend: { top: 0, data: series.map(item => item.name) },
    grid: { left: 72, right: 20, top: 36, bottom: 30 },
    xAxis: { type: "category", data: months.map(month => month.month) },
    yAxis: { type: "value", name: "元" },
    series: series.map(item => ({
      name: item.name, type: "bar" as const, barMaxWidth: 32, itemStyle: { color: item.color },
      data: months.map(month => month[item.key] == null ? null : Number(month[item.key])),
    })),
  }, [months, series]);
  return <ChartPanel title="开票与回款月度对比" note={series.length && state.data?.partial ? PARTIAL_TOTAL : undefined}>
    {!state.data ? <ResourceState error={state.error} reload={state.reload} errorTitle="开票与回款对比未能加载" />
      : series.length && option ? <OperatingChart title="开票与回款月度对比" option={option} height={260} />
        : <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="无权限查看开票与回款金额" />}
  </ChartPanel>;
}
