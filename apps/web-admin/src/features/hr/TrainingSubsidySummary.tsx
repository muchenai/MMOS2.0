import { Alert, Button, Descriptions, Space } from "antd";
import { formatDateTime } from "../../shared/presentation/dateTime";
import { useMutation } from "../projects/useResource";
import { hrApi } from "./api";
import type { components } from "@mmos/api-client";

type Subsidy = components["schemas"]["TrainingSubsidyView"];

const states: Record<Subsidy["state"], string> = {
  missing_days: "缺少有效培训天数",
  not_generated: "尚未生成应发",
  failed: "培训应发生成失败",
  generated: "应发已生成",
  downstream_locked: "原应发已被下游使用，更正待核对",
  review_required: "培训结果已更正，原应发待核对",
};
const bases: Record<Subsidy["basis"], string> = {
  day_one: "首日淘汰的实际天数",
  day_two: "次日淘汰的实际天数",
  day_three: "第三天淘汰的实际天数",
  corrected: "人事确认的实际培训天数",
  confirmed_exit: "已确认未激活退出",
  project_elimination: "项目淘汰的核定天数",
};

export function TrainingSubsidySummary({ subsidy, candidateId, reload, busy, showAmounts = true }: {
  subsidy: Subsidy; candidateId?: number | null; reload: () => void; busy?: boolean; showAmounts?: boolean;
}) {
  const action = useMutation();
  const money = subsidy.money;
  return <section aria-label="培训补贴应发">
    <Space orientation="vertical">
      <Descriptions title="培训补贴应发" size="small" column={1} items={[
        { label: "应发状态", children: states[subsidy.state] },
        { label: "形成依据", children: bases[subsidy.basis] },
        ...(subsidy.updated_at ? [{ label: "更新时间", children: formatDateTime(subsidy.updated_at) }] : []),
        ...(money ? [{ label: "培训天数", children: money.days + " 天" }] : []),
        ...(money && showAmounts ? [
          { label: "单价", children: money.unit_rate + " 元／人天" },
          { label: subsidy.state === "generated" ? "应发金额" : "已保存应发", children: money.amount + " 元" },
        ] : []),
      ]} />
      {subsidy.can_retry && candidateId != null && <Button loading={action.pending} disabled={busy}
        onClick={() => void action.run(
          () => hrApi.recordLocalTrainingAction(candidateId, { action: "retry_subsidy" }), reload,
        )}>重试生成培训应发</Button>}
      {action.error && <Alert type="error" title={action.error.message} />}
      {showAmounts && money && money.history.some(row => row.before) && <details>
        <summary>查看补贴更正历史</summary>
        <ul>{money.history.filter(row => row.before).map(row => <li key={row.recorded_at}>
          {formatDateTime(row.recorded_at)} · 操作人 {row.actor_name || "系统处理"} · {row.before?.days} 天／
          {row.before?.amount} 元 → {row.after.days} 天／{row.after.amount} 元 · {row.reason || bases[row.after.basis]}
        </li>)}</ul>
      </details>}
    </Space>
  </section>;
}
