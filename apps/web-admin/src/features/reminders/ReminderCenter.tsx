import { useCallback, useEffect, useRef, useState } from "react";
import { Alert, Badge, Button, Drawer, Empty, Pagination, Space, Spin, Tabs, Tag, Typography } from "antd";
import { BellOutlined } from "@ant-design/icons";
import { formatDateTime } from "../../shared/presentation/dateTime";
import { useMutation, useResource } from "../projects/useResource";
import { PERMISSIONS_CHANGED_EVENT } from "../projects/permissions";
import { reminderApi, type ReminderStatus } from "./api";
import "./reminders.css";

const filters: { key: ReminderStatus; label: string }[] = [
  { key: "open", label: "未处理" }, { key: "all", label: "全部" },
  { key: "unread", label: "未读" }, { key: "resolved", label: "已解决" },
];
const emptyText = { open: "暂无未处理提醒", all: "暂无提醒", unread: "暂无未读提醒", resolved: "暂无已解决提醒" };

function ReminderList({ navigate, onRead }: { navigate: (path: string) => void; onRead: () => void }) {
  const [status, setStatus] = useState<ReminderStatus>("open");
  const [offset, setOffset] = useState(0);
  const state = useResource(useCallback((signal: AbortSignal) => reminderApi.list(status, offset, signal), [status, offset]), { refreshOnPermissionsChanged: true });
  const mutation = useMutation(state.deny);
  const changed = () => { setOffset(0); state.reload(); onRead(); };
  return <>
    <div className="reminder-toolbar">
      <Typography.Text type="secondary">已读不代表问题已解决</Typography.Text>
      <Button type="link" disabled={!state.data?.unread_count} loading={mutation.pending} onClick={() => void mutation.run(reminderApi.readAll, changed)}>全部标记已读</Button>
    </div>
    <Tabs activeKey={status} items={filters} onChange={key => { setStatus(key as ReminderStatus); setOffset(0); }} />
    {mutation.error && <Alert type="error" showIcon title={mutation.error.message} />}
    {state.error ? <Alert type="error" showIcon title={state.error.message} action={<Button onClick={state.reload}>重试</Button>} />
      : state.loading ? <div className="reminder-loading" role="status" aria-label="正在加载提醒"><Spin /></div>
      : !state.data?.items.length ? <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description={emptyText[status]}>{offset > 0 && <Button onClick={() => setOffset(0)}>返回第一页</Button>}</Empty>
      : <ul className="reminder-list">{state.data.items.map(item => <li key={item.id} className="reminder-item">
        <div className="reminder-heading"><Typography.Text strong>{item.title}</Typography.Text><Tag color={item.resolved_at ? "success" : item.severity === "error" ? "error" : "warning"}>{item.resolved_at ? "已解决" : "未处理"}</Tag></div>
        {item.project_name && <div className="reminder-project">{item.project_name}</div>}
        <p className="reminder-reason">{item.reason}</p>
        <div className="reminder-meta"><span>{item.is_read ? "已读" : "未读"}</span><time dateTime={item.last_occurred_at}>{formatDateTime(item.last_occurred_at)}</time></div>
        <Space wrap>
          {item.target_url && item.target_url.startsWith("/") && !item.target_url.startsWith("//") && <Button type="link" onClick={() => navigate(item.target_url)}>{item.action_label || "查看详情"}</Button>}
          {!item.is_read && <Button type="text" disabled={mutation.pending} onClick={() => void mutation.run(() => reminderApi.read(item.id), changed)}>标记已读</Button>}
        </Space>
      </li>)}</ul>}
    {Boolean(state.data?.count) && <Pagination className="reminder-pagination" size="small" current={offset / 20 + 1} pageSize={20} total={state.data?.count} showSizeChanger={false} onChange={page => setOffset((page - 1) * 20)} />}
  </>;
}

export function ReminderCenter({ navigate }: { navigate: (path: string) => void }) {
  const [open, setOpen] = useState(false);
  const [count, setCount] = useState<number>();
  const refresh = useRef<() => void>(() => undefined);
  useEffect(() => {
    let active = true;
    let controller: AbortController | undefined;
    const poll = () => {
      if (document.visibilityState !== "visible" || controller) return;
      const request = new AbortController();
      controller = request;
      void reminderApi.count(request.signal).then(data => { if (active && !request.signal.aborted) setCount(data.unread_count); }, () => { if (active && !request.signal.aborted) setCount(undefined); }).finally(() => { if (controller === request) controller = undefined; });
    };
    const invalidate = () => { controller?.abort(); controller = undefined; setCount(undefined); poll(); };
    refresh.current = invalidate;
    poll();
    const timer = window.setInterval(poll, 60000);
    document.addEventListener("visibilitychange", poll);
    window.addEventListener(PERMISSIONS_CHANGED_EVENT, invalidate);
    return () => { active = false; controller?.abort(); window.clearInterval(timer); document.removeEventListener("visibilitychange", poll); window.removeEventListener(PERMISSIONS_CHANGED_EVENT, invalidate); refresh.current = () => undefined; };
  }, []);
  return <>
    <Badge count={count ?? 0} overflowCount={99}><Button icon={<BellOutlined />} aria-label={`提醒${count === undefined ? "" : `，${count} 条未读`}`} title="提醒中心" onClick={() => { setOpen(true); refresh.current(); }} /></Badge>
    <Drawer title="提醒中心" open={open} onClose={() => setOpen(false)} size="min(480px, 100vw)" destroyOnHidden styles={{ body: { padding: "12px 20px 24px" } }}>
      {open && <ReminderList navigate={path => { setOpen(false); navigate(path); }} onRead={() => refresh.current()} />}
    </Drawer>
  </>;
}
