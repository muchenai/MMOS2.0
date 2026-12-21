import { useCallback, useEffect, useId, useRef, useState } from "react";
import { Alert, Badge, Button, Empty, Popconfirm, Popover, Space, Spin, Tabs, Tag, Typography } from "antd";
import type { ComponentRef } from "react";
import { BellOutlined, CloseOutlined, RightOutlined } from "@ant-design/icons";
import { formatDateTime } from "../../shared/presentation/dateTime";
import { useMutation } from "../projects/useResource";
import { PERMISSIONS_CHANGED_EVENT } from "../projects/permissions";
import { reminderApi, type NotificationCategory, type ReminderStatus } from "./api";
import { useNotificationFeed } from "./useNotificationFeed";
import "./reminders.css";

const filters = [{ key: "all", label: "全部通知" }, { key: "unread", label: "未读" }, { key: "open", label: "待处理" }, { key: "resolved", label: "已解决" }];
const categories: { value: NotificationCategory; label: string }[] = [{ value: "all", label: "全部" }, { value: "project", label: "项目动态" }, { value: "output", label: "产出同步" }, { value: "operating", label: "经营数据" }, { value: "system", label: "系统运行" }, { value: "delegated", label: "他人代我操作" }];
const emptyText = { open: "暂无待处理通知", all: "暂无通知", unread: "暂无未读通知", resolved: "暂无已解决通知" };
type Notification = Awaited<ReturnType<typeof reminderApi.list>>["items"][number];
const validTarget = (url: string) => url.startsWith("/") && !url.startsWith("//") && !url.includes("\\");

function hasNotificationsQuery() {
  if (typeof window === "undefined") return false;
  return new URLSearchParams(window.location.search).get("todo_category") === "NOTIFICATIONS";
}

function clearNotificationsQuery() {
  if (typeof window === "undefined") return;
  const url = new URL(window.location.href);
  if (url.searchParams.get("todo_category") !== "NOTIFICATIONS") return;
  url.searchParams.delete("todo_category");
  window.history.replaceState(window.history.state, "", url.pathname + url.search + url.hash);
}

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
  const isRead = item.is_read || Boolean(item.is_anomaly && item.resolved_at);
  return <li className={`reminder-item${isRead ? "" : " reminder-unread"}`}>
    <button type="button" className="notification-row" disabled={disabled} aria-label={`${item.title}，${follows ? item.action_label || "查看详情" : "标记已读"}`} onClick={() => read(item, follows)}>
      <span className="reminder-heading">
        <span className="notification-subject" title={item.title}>{!isRead && <span className="notification-unread-dot" aria-label="未读" />}{item.title}</span>
        {item.is_anomaly && <Tag color={item.resolved_at ? "success" : item.severity === "error" ? "error" : "warning"}>{item.resolved_at ? "已解决" : "待处理"}</Tag>}
        {follows && <RightOutlined className="notification-chevron" aria-hidden />}
      </span>
      {item.project_name && <span className="reminder-project" title={item.project_name}>{item.project_name}</span>}
      {item.reason && <span ref={reason} id={reasonId} className={`reminder-reason${expanded ? " reminder-reason-expanded" : ""}`}>{item.reason}</span>}
      <span className="reminder-meta"><span>{categories.find(category => category.value === item.category)?.label}</span><span>{isRead ? "已读" : "未读"}</span><time dateTime={item.last_occurred_at}>{formatDateTime(item.last_occurred_at)}</time></span>
    </button>
    {(overflowing || expanded || !isRead) && <div className="notification-actions">
      {(overflowing || expanded) && <Button type="text" size="small" disabled={disabled} aria-expanded={expanded} aria-controls={reasonId} onClick={() => setExpanded(value => !value)}>{expanded ? "收起内容" : "展开内容"}</Button>}
      {!isRead && <Button type="text" size="small" disabled={disabled} onClick={() => read(item)}>标记已读</Button>}
    </div>}
  </li>;
}

function NotificationList({ navigate, onRead, close, badgeCount }: { navigate: (path: string) => void; onRead: () => void; close: () => void; badgeCount?: number }) {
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
  const totalUnread = state.data?.unread_count ?? badgeCount;
  const scopeUnread = category === "all"
    ? (state.data?.unread_count ?? 0)
    : (state.data?.category_unread_count ?? state.data?.unread_count ?? 0);
  const categoryLabel = categories.find(option => option.value === category)?.label ?? "全部";
  const readAllConfirmTitle = category === "all"
    ? `确认将全部 ${scopeUnread} 条未读通知标为已读？`
    : `确认将「${categoryLabel}」分类下的 ${scopeUnread} 条未读通知标为已读？`;
  const readAllConfirmDesc = category === "all"
    ? "将清空所有可见分类的未读状态。"
    : "仅标记当前分类为已读，其他分类未读通知不受影响。";
  const retry = () => {
    mutation.reset();
    if (state.data) state.loadMore();
    else state.reload();
  };
  return <section role="dialog" aria-label="通知中心" className="notification-center">
    <div className="notification-header">
      <div className="notification-title">
        <div className="notification-title-heading">
          <Typography.Title level={5}>通知中心</Typography.Title>
          {totalUnread !== undefined && (
            <span className="notification-unread-total">
              {totalUnread > 0 ? `未读 ${totalUnread} 条` : "暂无未读"}
            </span>
          )}
        </div>
        <Space size={12} className="notification-header-actions">
          <Popconfirm
            title={readAllConfirmTitle}
            description={readAllConfirmDesc}
            okText="确认标为已读"
            cancelText="取消"
            disabled={!scopeUnread || state.loading || mutation.pending}
            getPopupContainer={trigger => trigger.closest(".notification-center") as HTMLElement ?? document.body}
            onConfirm={() => void mutation.run(() => reminderApi.readAll(category), changed)}
          >
            <Button
              type="link"
              title={category === "all" ? "将所有可见分类的通知标为已读" : `将「${categoryLabel}」分类的通知标为已读`}
              disabled={!scopeUnread || state.loading}
              loading={mutation.pending}
            >
              全部标为已读
            </Button>
          </Popconfirm>
          <Button type="text" icon={<CloseOutlined />} aria-label="关闭通知中心" onClick={close} />
        </Space>
      </div>
      <div className="notification-categories" role="group" aria-label="通知分类">{categories.map(option => <button type="button" key={option.value} aria-label={option.value === "all" ? "全部分类" : option.label} aria-pressed={category === option.value} disabled={mutation.pending} onClick={() => { mutation.reset(); setCategory(option.value); }}>{option.label}</button>)}</div>
      <Tabs className="notification-status" activeKey={status} tabBarGutter={20} items={filters.map(item => ({ ...item, disabled: mutation.pending }))} onChange={key => { mutation.reset(); setStatus(key as ReminderStatus); }} />
    </div>
    <div className="notification-body" aria-busy={state.loading}>
      {mutation.error && !state.error && <Alert type="error" showIcon title={mutation.error.message} />}
      {state.error && <Alert type="error" showIcon title={state.error.message} action={<Button onClick={retry}>重试</Button>} />}
      {!state.data ? (!state.error && <div className="reminder-loading" role="status" aria-label="正在加载通知"><Spin /></div>)
        : !state.data.items.length ? <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description={emptyText[status]} />
        : <ul className="reminder-list">{state.data.items.map(item => <NotificationItem key={item.id} item={item} disabled={mutation.pending || state.loading} read={read} />)}</ul>}
      {state.hasMore && <Button block type="text" className="notification-load-more" loading={state.loading} disabled={mutation.pending} onClick={state.loadMore}>加载更多</Button>}
    </div>
  </section>;
}

export function ReminderCenter({ navigate, locationSearch }: { navigate: (path: string) => void; locationSearch?: string }) {
  const [open, setOpen] = useState(() => hasNotificationsQuery());
  const [prevLocationSearch, setPrevLocationSearch] = useState(locationSearch);
  if (locationSearch !== prevLocationSearch) {
    setPrevLocationSearch(locationSearch);
    if (hasNotificationsQuery()) {
      setOpen(true);
    }
  }
  const [count, setCount] = useState<number>();
  const refresh = useRef<() => void>(() => undefined);
  const bell = useRef<ComponentRef<typeof Button>>(null);
  const close = useCallback(() => {
    clearNotificationsQuery();
    setOpen(false);
    bell.current?.focus();
  }, []);
  useEffect(() => {
    if (hasNotificationsQuery()) {
      refresh.current();
    }
  }, [locationSearch]);
  useEffect(() => {
    const onPopState = () => {
      if (hasNotificationsQuery()) {
        setOpen(true);
        refresh.current();
      }
    };
    window.addEventListener("popstate", onPopState);
    return () => window.removeEventListener("popstate", onPopState);
  }, []);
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
    const refreshCount = () => { controller?.abort(); controller = undefined; poll(); };
    const invalidateOnPermissionChange = () => { controller?.abort(); controller = undefined; setCount(undefined); poll(); };
    refresh.current = refreshCount;
    poll();
    const timer = window.setInterval(poll, 60000);
    document.addEventListener("visibilitychange", poll);
    window.addEventListener(PERMISSIONS_CHANGED_EVENT, invalidateOnPermissionChange);
    return () => { active = false; controller?.abort(); window.clearInterval(timer); document.removeEventListener("visibilitychange", poll); window.removeEventListener(PERMISSIONS_CHANGED_EVENT, invalidateOnPermissionChange); refresh.current = () => undefined; };
  }, []);
  return <Badge count={count ?? 0} overflowCount={99} offset={[-2, 2]}><Popover placement="bottomRight" arrow={false} trigger="click" open={open} onOpenChange={next => { if (!next) clearNotificationsQuery(); setOpen(next); if (next) refresh.current(); }} destroyOnHidden classNames={{ root: "notification-popover" }} styles={{ container: { padding: 0 } }} content={<NotificationList navigate={path => { close(); navigate(path); }} onRead={() => refresh.current()} close={close} badgeCount={count} />}>
    <Button ref={bell} icon={<BellOutlined />} aria-label={`通知${count === undefined ? "" : `，${count} 条未读`}`} aria-expanded={open} aria-haspopup="dialog" title="通知中心" />
  </Popover></Badge>;
}
