import { useCallback, useEffect, useRef, useState } from "react";
import { Alert, Badge, Button, Checkbox, Empty, Popover, Select, Space, Spin, Tabs, Tag, Typography } from "antd";
import type { ComponentRef } from "react";
import { BellOutlined, CloseOutlined } from "@ant-design/icons";
import { formatDateTime } from "../../shared/presentation/dateTime";
import { useMutation } from "../projects/useResource";
import { PERMISSIONS_CHANGED_EVENT } from "../projects/permissions";
import { reminderApi, type NotificationCategory, type ReminderStatus } from "./api";
import { useNotificationFeed } from "./useNotificationFeed";
import "./reminders.css";

const filters = [{ key: "all", label: "全部" }, { key: "unread", label: "未读" }, { key: "open", label: "待处理" }];
const categories = [{ value: "all", label: "全部分类" }, { value: "project", label: "项目动态" }, { value: "output", label: "产出同步" }, { value: "operating", label: "经营数据" }, { value: "system", label: "系统运行" }];
const emptyText = { open: "暂无待处理通知", all: "暂无通知", unread: "暂无未读通知", resolved: "暂无已解决通知" };
type Notification = Awaited<ReturnType<typeof reminderApi.list>>["items"][number];
const validTarget = (url: string) => url.startsWith("/") && !url.startsWith("//") && !url.includes("\\");

function NotificationList({ navigate, onRead, close }: { navigate: (path: string) => void; onRead: () => void; close: () => void }) {
  const [status, setStatus] = useState<ReminderStatus>("all");
  const [category, setCategory] = useState<NotificationCategory>("all");
  const state = useNotificationFeed(status, category);
  const mutation = useMutation(state.deny);
  const changed = () => { state.reload(); onRead(); };
  const read = (item: Notification, follow = false) => {
    if (mutation.pending || state.loading) return;
    const revision = state.generation.current;
    const done = () => {
      if (revision !== state.generation.current) { changed(); return; }
      if (follow && validTarget(item.target_url)) { onRead(); navigate(item.target_url); }
      else changed();
    };
    // Even an already-read destination is re-authorized by the read endpoint.
    void mutation.run(() => reminderApi.read(item.id), done);
  };
  return <section role="dialog" aria-label="通知中心" className="notification-center">
    <div className="notification-header">
      <div className="notification-title"><Typography.Title level={5}>通知中心</Typography.Title><Space size={0}><Button type="link" disabled={!state.data?.unread_count || state.loading} loading={mutation.pending} onClick={() => void mutation.run(reminderApi.readAll, changed)}>全部已读</Button><Button type="text" icon={<CloseOutlined />} aria-label="关闭通知中心" onClick={close} /></Space></div>
      <Tabs activeKey={status === "resolved" ? "all" : status} items={filters.map(item => ({ ...item, disabled: mutation.pending }))} onChange={key => setStatus(key as ReminderStatus)} />
      <div className="notification-filters"><Select disabled={mutation.pending} aria-label="通知分类" value={category} options={categories} onChange={value => { setCategory(value); if (status === "resolved") setStatus("all"); }} getPopupContainer={node => node.parentElement!} /><Typography.Text type="secondary">已读不代表问题已解决</Typography.Text></div>
      {["output", "operating", "system"].includes(category) && <Checkbox disabled={mutation.pending} checked={status === "resolved"} onChange={event => setStatus(event.target.checked ? "resolved" : "all")}>仅已解决</Checkbox>}
    </div>
    <div className="notification-body" aria-busy={state.loading}>
      {mutation.error && <Alert type="error" showIcon title={mutation.error.message} />}
      {state.error ? <Alert type="error" showIcon title={state.error.message} action={<Button onClick={state.reload}>重试</Button>} />
        : !state.data ? <div className="reminder-loading" role="status" aria-label="正在加载通知"><Spin /></div>
        : !state.data.items.length ? <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description={emptyText[status]} />
        : <ul className="reminder-list">{state.data.items.map(item => <li key={item.id} className={`reminder-item${item.is_read ? "" : " reminder-unread"}`}>
          <button className="notification-row" disabled={mutation.pending || state.loading} onClick={() => read(item, validTarget(item.target_url))}>
            <span className="reminder-heading"><span className="notification-subject">{!item.is_read && <span className="notification-unread-dot" aria-label="未读" />}{item.title}</span>{item.is_anomaly && <Tag color={item.resolved_at ? "success" : item.severity === "error" ? "error" : "warning"}>{item.resolved_at ? "已解决" : "待处理"}</Tag>}</span>
            {item.project_name && <span className="reminder-project">{item.project_name}</span>}
            <span className="reminder-reason">{item.reason}</span>
            <span className="reminder-meta"><span>{item.is_read ? "已读" : "未读"}</span><time dateTime={item.last_occurred_at}>{formatDateTime(item.last_occurred_at)}</time></span>
          </button>
          <Space size={4}>{validTarget(item.target_url) && <Button type="link" disabled={mutation.pending || state.loading} onClick={() => read(item, true)}>{item.action_label || "查看详情"}</Button>}{!item.is_read && <Button type="text" disabled={mutation.pending || state.loading} onClick={() => read(item)}>标记已读</Button>}</Space>
        </li>)}</ul>}
      {state.hasMore && <Button block type="text" className="notification-load-more" loading={state.loading} disabled={mutation.pending} onClick={state.loadMore}>加载更多</Button>}
    </div>
  </section>;
}

export function ReminderCenter({ navigate }: { navigate: (path: string) => void }) {
  const [open, setOpen] = useState(() => new URLSearchParams(window.location.search).get("todo_category") === "NOTIFICATIONS");
  const [count, setCount] = useState<number>();
  const refresh = useRef<() => void>(() => undefined);
  const bell = useRef<ComponentRef<typeof Button>>(null);
  const close = useCallback(() => { setOpen(false); bell.current?.focus(); }, []);
  useEffect(() => {
    if (!open) return;
    const escape = (event: KeyboardEvent) => { if (event.key === "Escape") { event.preventDefault(); close(); } };
    document.addEventListener("keydown", escape);
    return () => document.removeEventListener("keydown", escape);
  }, [open, close]);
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
  return <Badge count={count ?? 0} overflowCount={99}><Popover placement="bottomRight" arrow={false} trigger="click" open={open} onOpenChange={next => { setOpen(next); if (next) refresh.current(); }} destroyOnHidden classNames={{ root: "notification-popover" }} styles={{ container: { padding: 0 } }} content={<NotificationList navigate={path => { close(); navigate(path); }} onRead={() => refresh.current()} close={close} />}>
    <Button ref={bell} icon={<BellOutlined />} aria-label={`通知${count === undefined ? "" : `，${count} 条未读`}`} aria-expanded={open} aria-haspopup="dialog" title="通知中心" />
  </Popover></Badge>;
}
