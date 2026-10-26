import { Empty, Space, Timeline, Typography } from "antd";
import { formatDateTime } from "../../shared/presentation/dateTime";
import { personName } from "../../shared/presentation/personName";
import type { Acceptance } from "./api";

const actions: Record<string, string> = {
  CREATE: "创建验收", UPDATE: "修改资料", SUBMIT: "提交验收", APPROVE: "审核通过",
  REJECT: "退回验收", CONFIRM: "客户确认", CUSTOMER_REJECT: "客户退回",
  VOID: "作废验收", WITHDRAW: "撤回验收", HANDOFF: "财务交接", RETRY_BILLING: "重试财务交接",
};

export function AcceptanceHistory({ revisions }: { revisions: Acceptance["revisions"] }) {
  return <section aria-label="验收流程记录">
    <Typography.Title level={5}>验收流程记录</Typography.Title>
    {revisions.length === 0 ? <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="暂无验收流程记录" /> : <Timeline items={revisions.map(event => ({
      key: event.id,
      color: ["REJECT", "CUSTOMER_REJECT", "VOID"].includes(event.action) ? "red" : ["APPROVE", "CONFIRM", "HANDOFF"].includes(event.action) ? "green" : "blue",
      title: <Space wrap><Typography.Text strong>{actions[event.action] || event.action}</Typography.Text><Typography.Text type="secondary">{formatDateTime(event.recorded_at)}</Typography.Text></Space>,
      content: <Space orientation="vertical" size={4} style={{ width: "100%", overflowWrap: "anywhere" }}>
        <span>操作人：<Typography.Text>{event.action === "HANDOFF" ? "系统" : personName(event.recorded_by_name)}</Typography.Text></span>
        {event.action === "HANDOFF" && <span>触发人：<Typography.Text>{personName(event.recorded_by_name)}</Typography.Text></span>}
        {event.reason?.trim() && <div style={{ whiteSpace: "pre-wrap" }}>处理意见：<Typography.Text>{event.reason}</Typography.Text></div>}
      </Space>,
    }))} />}
  </section>;
}
