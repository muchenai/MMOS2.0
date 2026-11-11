import { useCallback, useEffect, useId, useRef, useState } from "react";
import { Alert, Badge, Button, Empty, Popover, Space, Spin, Tabs, Tag, Typography } from "antd";
import type { ComponentRef } from "react";
import { BellOutlined, CloseOutlined, RightOutlined } from "@ant-design/icons";
import { formatDateTime } from "../../shared/presentation/dateTime";
import { useMutation } from "../projects/useResource";
import { PERMISSIONS_CHANGED_EVENT } from "../projects/permissions";
import { reminderApi, type NotificationCategory, type ReminderStatus } from "./api";
import { useNotificationFeed } from "./useNotificationFeed";
import "./reminders.css";

const filters = [{ key: "all", label: "全部通知" }, { key: "unread", label: "未读" }, { key: "open", label: "待处理" }, { key: "resolved", label: "已解决" }];
const categories: { value: NotificationCategory; label: string }[] = [{ value: "all", label: "全部" }, { value: "project", label: "项目动态" }, { value: "output", label: "产出同步" }, { value: "operating", label: "经营数据" }, { value: "system", label: "系统运行" }];
const emptyText = { open: "暂无待处理通知", all: "暂无通知", unread: "暂无未读通知", resolved: "暂无已解决通知" };
type Notification = Awaited<ReturnType<typeof reminderApi.list>>["items"][number];
const validTarget = (url: string) => url.startsWith("/") && !url.startsWith("//") && !url.includes("\\");

function NotificationItem({ item, disabled, read }: { item: Notification; disabled: boolean; read: (item: Notification, follow?: boolean) => void }) {
  const [expanded, setExpanded] = useState(false);
  const [overflowing, setOverflowing] = useState(false);
  const reason = useRef<HTMLSpanElement>(null);
  const reasonId = useId();
  useEffect(() => {
    const element = reason.current;
    if (!element || expanded) return;
    const measure = () => setOverflowing(element.scrollHeight > element.clientHeight + 1);
    measure();
    const observer = new ResizeObserver(measure);
    observer.observe(element);
    return () => observer.disconnect();
  }, [expanded, item.reason]);
  const follows = validTarget(item.target_url);
  return <li className={`reminder-item${item.is_read ? "" : " reminder-unread"}`}>
    <button type="button" className="notification-row" disabled={disabled} aria-label={`${item.title}，${follows ? item.action_label || "查看详情" : "标记已读"}`} onClick={() => read(item, follows)}>
      <span className="reminder-heading">
        <span className="notification-subject" title={item.title}>{!item.is_read && <span className="notification-unread-dot" aria-label="未读" />}{item.title}</span>
        {item.is_anomaly && <Tag color={item.resolved_at ? "success" : item.severity === "error" ? "error" : "warning"}>{item.resolved_at ? "已解决" : "待处理"}</Tag>}
        {follows && <RightOutlined className="notification-chevron" aria-hidden />}
      </span>
      {item.project_name && <span className="reminder-project" title={item.project_name}>{item.project_name}</span>}
      {item.reason && <span ref={reason} id={reasonId} className={`reminder-reason${expanded ? " reminder-reason-expanded" : ""}`}>{item.reason}</span>}
      <span className="reminder-meta"><span>{categories.find(category => category.value === item.category)?.label}</span><span>{item.is_read ? "已读" : "未读"}</span><time dateTime={item.last_occurred_at}>{formatDateTime(item.last_occurred_at)}</time></span>
    </button>
    {(overflowing || expanded || !item.is_read) && <div className="notification-actions">
      {(overflowing || expanded) && <Button type="text" size="small" disabled={disabled} aria-expanded={expanded} aria-controls={reasonId} onClick={() => setExpanded(value => !value)}>{expanded ? "收起内容" : "展开内容"}</Button>}
      {!item.is_read && <Button type="text" size="small" disabled={disabled} onClick={() => read(item)}>标记已读</Button>}
    </div>}
  </li>;
}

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
      <div className="notification-title"><Typography.Title level={5}>通知中心</Typography.Title><Space size={0}><Button type="link" title="将所有可见分类的通知标为已读" disabled={!state.data?.unread_count || state.loading} loading={mutation.pending} onClick={() => void mutation.run(reminderApi.readAll, changed)}>全部标为已读</Button><Button type="text" icon={<CloseOutlined />} aria-label="关闭通知中心" onClick={close} /></Space></div>
      <div className="notification-categories" role="group" aria-label="通知分类">{categories.map(option => <button type="button" key={option.value} aria-label={option.value === "all" ? "全部分类" : option.label} aria-pressed={category === option.value} disabled={mutation.pending} onClick={() => { setCategory(option.value); if (option.value === "project" && status === "resolved") setStatus("all"); }}>{option.label}</button>)}</div>
      <Tabs className="notification-status" activeKey={status} tabBarGutter={20} items={filters.filter(item => category !== "project" || item.key !== "resolved").map(item => ({ ...item, disabled: mutation.pending }))} onChange={key => setStatus(key as ReminderStatus)} />
    </div>
    <div className="notification-body" aria-busy={state.loading}>
      {mutation.error && <Alert type="error" showIcon title={mutation.error.message} />}
      {state.error ? <Alert type="error" showIcon title={state.error.message} action={<Button onClick={state.reload}>重试</Button>} />
        : !state.data ? <div className="reminder-loading" role="status" aria-label="正在加载通知"><Spin /></div>
        : !state.data.items.length ? <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description={emptyText[status]} />
        : <ul className="reminder-list">{state.data.items.map(item => <NotificationItem key={item.id} item={item} disabled={mutation.pending || state.loading} read={read} />)}</ul>}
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
