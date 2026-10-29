import { useCallback, useState } from "react";
import { Button, Empty, Segmented, Table, Tabs } from "antd";
import { ReloadOutlined } from "@ant-design/icons";
import { EntityListPage, clickableRow } from "@mmos/ui";
import { todoApi, type TodoTab } from "./api";
import { useResource } from "../projects/useResource";
import { ResourceState } from "../projects/ResourceState";
import { EnumTag } from "../../shared/presentation/EnumTag";
import { formatDateTime } from "../../shared/presentation/dateTime";
import { personName } from "../../shared/presentation/personName";
import { ProjectNotifications } from "./ProjectNotifications";
import { OutputNotices } from "./OutputNotices";
import { ProjectSigningTodos } from "./ProjectSigningTodos";
import { ProjectWorkItems } from "./ProjectWorkItems";

const types: Record<string, string> = {
  PROJECT_INITIATION: "立项审核", PROJECT_SUBPROJECT: "子项目立项审核",
  PROJECT_QUOTATION: "报价审核", PROJECT_QUOTATION_AMENDMENT: "报价修改审核",
  PROJECT_ACCEPTANCE: "验收审核", PROJECT_MONTHLY_ATTENDANCE: "项目出勤审核",
  PROJECT_OUTPUT_BACKFILL: "产出补采审核",
};
const descriptions: Record<TodoTab, string> = {
  PENDING: "需要你审核或处理的事项", HANDLED: "查看处理结果与审核记录", INITIATED: "跟踪你提交的申请进度",
};

function ApprovalList({ tab, navigate }: { tab: TodoTab; navigate: (path: string) => void }) {
  const [page, setPage] = useState(1);
  const state = useResource(useCallback((signal: AbortSignal) => todoApi.list(tab, (page - 1) * 20, signal), [tab, page]), { refreshOnPermissionsChanged: true });
  return <>
    <div className="todo-list-toolbar"><span>{descriptions[tab]}{state.data && <span className="todo-total">共 {state.data.count} 项</span>}</span><Button type="text" icon={<ReloadOutlined />} onClick={state.reload} disabled={state.loading}>刷新</Button></div>
    {!state.data ? <ResourceState error={state.error} reload={state.reload} /> : <Table
      className="todo-table" rowKey="id" size="middle" tableLayout="fixed"
      dataSource={state.data.items} onRow={row => clickableRow(() => navigate(`/todos/${row.id}`))}
      scroll={{ x: tab === "PENDING" ? 660 : 780 }}
      locale={{ emptyText: <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description={tab === "PENDING" ? "当前没有需要你处理的事项" : tab === "HANDLED" ? "暂无已处理记录" : "暂无发起记录"} /> }}
      pagination={{ current: page, pageSize: 20, total: state.data.count, showSizeChanger: false, onChange: setPage }}
      columns={[
        { title: "事项", key: "subject", render: (_, row) => <div className="todo-subject"><span className="todo-subject-title" title={row.title}>{row.title}</span><div className="todo-secondary"><span>{types[row.type] ?? "业务审核"}</span>{row.customer_name && <span>{row.customer_name}</span>}{row.round > 1 && <span>第 {row.round} 次提交</span>}</div></div> },
        { title: "发起人", key: "initiator", width: 160, render: (_, row) => <div className="todo-person"><span>{personName(row.initiator_name)}</span><span className="todo-muted">{row.initiator_department_name || "—"}</span></div> },
        ...(tab !== "PENDING" ? [{ title: tab === "HANDLED" ? "处理结果" : "当前状态", key: "status", width: 110, render: (_: unknown, row: { status: string }) => <EnumTag domain="todo" value={row.status} /> }] : []),
        { title: tab === "HANDLED" ? "处理时间" : "提交时间", key: "time", width: 160, render: (_, row) => <time className="todo-date">{formatDateTime(tab === "HANDLED" ? row.handled_at : row.created_at)}</time> },
        { title: "操作", key: "action", width: 90, render: (_, row) => <Button type="link" onClick={event => { event.stopPropagation(); navigate(`/todos/${row.id}`); }}>{row.can_review ? "处理" : "查看"}</Button> },
      ]}
    />}
  </>;
}

export function TodoList({ navigate, canViewOutputTasks, canManageSigning = false }: { navigate: (path: string) => void; canViewOutputTasks: boolean; canManageSigning?: boolean }) {
  const [selectedTab, setTab] = useState<TodoTab | "NOTIFICATIONS" | "PROJECT_WORK" | "SIGNING">("PENDING");
  const tab = selectedTab === "SIGNING" && !canManageSigning ? "PENDING" : selectedTab;
  const [notice, setNotice] = useState("PROJECT");
  return <div className="todo-center"><EntityListPage title="待办中心" description="集中处理审批，跟进申请与项目动态。">
    <Tabs className="todo-primary-tabs" activeKey={tab} onChange={value => setTab(value as typeof tab)} items={[
      ...(canManageSigning ? [{ key: "SIGNING", label: "签单待办" }] : []), { key: "PROJECT_WORK", label: "项目事项" },
      { key: "PENDING", label: "待我处理" }, { key: "HANDLED", label: "我已处理" }, { key: "INITIATED", label: "我发起的" }, { key: "NOTIFICATIONS", label: <span className="todo-notification-tab">通知</span> },
    ]} />
    {tab === "SIGNING" ? <ProjectSigningTodos navigate={navigate} /> : tab === "PROJECT_WORK" ? <ProjectWorkItems navigate={navigate} /> : tab === "NOTIFICATIONS" ? <div className="todo-notices"><Segmented aria-label="通知类型" value={notice} onChange={setNotice} options={[{ value: "PROJECT", label: "项目通知" }, { value: "OUTPUT", label: "产出通知" }]} />
      {notice === "PROJECT" ? <ProjectNotifications navigate={navigate} /> : <OutputNotices navigate={navigate} canViewTasks={canViewOutputTasks} />}
    </div> : <>{tab === "PENDING" && <><ProjectWorkItems key="pending-startup" pendingStartup navigate={navigate} /><h3>审批待办</h3></>}<ApprovalList key={tab} tab={tab} navigate={navigate} /></>}
  </EntityListPage></div>;
}
