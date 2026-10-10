import { useCallback } from "react";
import { Alert } from "antd";
import { CheckCircleOutlined, ClockCircleOutlined, CloseCircleOutlined, FormOutlined, HistoryOutlined } from "@ant-design/icons";
import { SummaryCards, type SummaryCard } from "@mmos/ui";
import { api } from "./api";
import { useResource } from "./useResource";

export function ApplicationSummary() {
  const state = useResource(useCallback(async (signal: AbortSignal) => api.applicationSummary(signal), []), { refreshOnPermissionsChanged: true });
  return <SummarySection error={state.error} items={[
    { label: "待审核", value: state.data?.pending, icon: <ClockCircleOutlined />, tone: "blue" },
    { label: "我的草稿", value: state.data?.my_drafts, icon: <FormOutlined />, tone: "amber" },
    { label: "需重新提交", value: state.data?.my_returned, icon: <CloseCircleOutlined />, tone: "red" },
  ]} />;
}

export function TrialSummary() {
  const state = useResource(useCallback(async (signal: AbortSignal) => api.trialSummary(signal), []), { refreshOnPermissionsChanged: true });
  return <SummarySection error={state.error} items={[
    { label: "试标中", value: state.data?.in_progress, icon: <ClockCircleOutlined />, tone: "blue" },
    { label: "复盘中", value: state.data?.retrospective, icon: <HistoryOutlined />, tone: "amber" },
    { label: "试标成功", value: state.data?.succeeded, icon: <CheckCircleOutlined />, tone: "green" },
    { label: "试标失败", value: state.data?.failed, icon: <CloseCircleOutlined />, tone: "red" },
  ]} />;
}

function SummarySection({ items, error }: { items: SummaryCard[]; error?: Error }) {
  return <section className={`workflow-summary workflow-summary-${items.length}`} aria-label="权限范围内统计">
    <SummaryCards items={items} />
    {error && <Alert className="commercial-summary-error" type="warning" showIcon title="统计暂时无法加载，请稍后重新进入页面。" />}
  </section>;
}
