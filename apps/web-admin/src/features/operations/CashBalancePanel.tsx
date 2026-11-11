import type { ReactNode } from "react";
import { formatCashDisplay } from "./cashDisplay";
import { useCallback, useEffect, useState } from "react";
import { Alert, Button, Card, Dropdown, Space, Spin, Typography } from "antd";
import { canReadField } from "../../shared/finance/fieldAccess";
import { ApiError } from "../projects/api";
import { PERMISSIONS_CHANGED_EVENT } from "../projects/permissions";
import { cashBalanceApi } from "./cashBalanceApi";
import { CashOpeningDialog } from "./CashOpeningDialog";
import { CashOpeningHistory } from "./CashOpeningHistory";
import { CashReconciliationDialog } from "./CashReconciliationDialog";
import { useCashResource } from "./useCashResource";
import { OperatingChart } from "./OperatingChart";
import "./cash-balance.css";

type Props = { renderLayout?: (summary: ReactNode, trend: ReactNode) => ReactNode; enabled?: boolean; dateFrom?: string; dateTo?: string; onReviewHistory?: (date?: string) => void };
export function CashBalancePanel({ enabled = false, ...props }: Props) {
  return enabled ? <LoadedBalance {...props} /> : props.renderLayout?.(null, null) ?? null;
}

function LoadedBalance({ dateFrom, dateTo, onReviewHistory, renderLayout }: Omit<Props, "enabled">) {
  const state = useCashResource(useCallback(signal => cashBalanceApi.balance({ date_from: dateFrom, date_to: dateTo }, signal), [dateFrom, dateTo]), `${dateFrom ?? ""}:${dateTo ?? ""}`);
  const [opening, setOpening] = useState(false);
  const [history, setHistory] = useState(false);
  const [reconcile, setReconcile] = useState(false);
  useEffect(() => {
    const close = () => { setOpening(false); setHistory(false); setReconcile(false); };
    window.addEventListener(PERMISSIONS_CHANGED_EVENT, close);
    return () => window.removeEventListener(PERMISSIONS_CHANGED_EVENT, close);
  }, []);
  if (state.error instanceof ApiError && [401, 403, 404].includes(state.error.status)) return renderLayout?.(null, null) ?? null;
  const data = state.data;
  const trend = data?.trend ?? [];
  const readiness = data && canReadField(data.field_access, "readiness") ? data.readiness : null;
  const unknown = readiness === "OPENING_UNCONFIRMED" ? "期初未确认" : "待核对";
  const changed = () => { setOpening(false); state.reload(); window.dispatchEvent(new Event("cash-journal:changed")); };
  const summary = <section className="cash-balance-panel" aria-label="公司总余额">
    <div className="cash-balance-heading"><div><span className="cash-eyebrow">资金概况</span><Typography.Title level={5}>公司资金余额</Typography.Title></div><Space wrap>
      {data?.can_confirm_opening && <Button onClick={() => setOpening(true)}>确认期初余额</Button>}
      {(data?.can_correct_opening || !!data?.opening_version) && <Dropdown trigger={["click"]} menu={{ items: [
        ...(data?.can_correct_opening ? [{ key: "opening", label: "更正期初余额", onClick: () => setOpening(true) }] : []),
        ...(data?.opening_version ? [{ key: "history", label: "期初变更记录", onClick: () => setHistory(true) }] : []),
      ] }}><Button>余额管理</Button></Dropdown>}
      {(data?.can_reconcile_balance || data?.can_view_reconciliations) && <Button onClick={() => setReconcile(true)}>{data.can_reconcile_balance ? "核对余额" : "余额核对记录"}</Button>}
    </Space></div>
    {state.error && <Alert type="error" showIcon title={state.error.message} action={<Button onClick={state.reload}>重试</Button>} />}
    {!data && !state.error && <Spin aria-label="读取公司余额" />}
    {data && <>
      {readiness === "OPENING_UNCONFIRMED" && <Alert type="info" showIcon title="请先确认公司期初余额" />}
      {readiness === "PENDING_REVIEW" && <Alert type="warning" showIcon action={data.can_review_history && onReviewHistory ? <Button onClick={() => onReviewHistory(canReadField(data.field_access, "opening_date") ? data.opening_date ?? undefined : undefined)}>查看待核对流水</Button> : undefined} title={canReadField(data.field_access, "pending_count") ? `${data.pending_count ?? "部分"} 笔历史流水待核对，余额暂不能确定` : "历史流水待核对，余额暂不能确定"} />}
      {data.current_balance != null && canReadField(data.field_access, "current_balance") && data.current_balance.startsWith("-") && <Alert type="warning" showIcon title="公司余额为负，请核对期初和收付记录" />}
      <div className="cash-balance-metrics">{([
        ["current_balance", "当前公司余额"], ["period_opening", "本期期初余额"],
        ["period_income", "本期实际流入"], ["period_expense", "本期实际流出"], ["period_closing", "本期期末余额"],
      ] as const).map(([key, label]) => <div key={key} className={key === "current_balance" ? "cash-balance-metric cash-balance-metric--current" : "cash-balance-metric"}>
        <span>{label}</span><strong>{canReadField(data.field_access, key) ? data[key] == null ? unknown : formatCashDisplay(data[key]) : "无权限"}</strong><small>元 · CNY</small>
      </div>)}</div>
      <Typography.Text type="secondary">公司总余额不随收付款人或业务类别筛选；本期余额按所选日期计算。</Typography.Text>
      {opening && <CashOpeningDialog book={data} onCancel={() => setOpening(false)} onSaved={changed} onDenied={state.deny} onStale={state.reload} />}
      {history && <CashOpeningHistory onClose={() => setHistory(false)} />}
      {reconcile && (data.can_reconcile_balance || data.can_view_reconciliations) && <CashReconciliationDialog canCreate={data.can_reconcile_balance === true} canViewHistory={data.can_view_reconciliations === true} onClose={() => setReconcile(false)} onChanged={state.reload} />}
    </>}
  </section>;
  const balanceTrend = data && canReadField(data.field_access, "trend") && trend.length > 0 && <Card size="small" title="公司余额趋势"><OperatingChart title="公司余额趋势" option={{ tooltip: { trigger: "axis", renderMode: "richText" }, grid: { left: 75, right: 20, top: 20, bottom: 40 }, xAxis: { type: "category", data: trend.map(point => point.date) }, yAxis: { type: "value", name: "元" }, series: [{ type: "line", name: "日末余额", connectNulls: false, showSymbol: false, itemStyle: { color: "#3579f6" }, data: trend.map(point => point.balance == null ? null : Number(point.balance)) }] }} />{data.trend_truncated && <Typography.Text type="secondary">展示最近 366 个余额变动日期</Typography.Text>}</Card>;
  return renderLayout ? renderLayout(summary, balanceTrend) : <>{summary}{balanceTrend}</>;
}
