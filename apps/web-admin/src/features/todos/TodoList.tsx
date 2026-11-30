import { useCallback } from "react";
import { Button, Empty, Segmented, Table, Tabs, Tag } from "antd";
import { ReloadOutlined } from "@ant-design/icons";
import { EntityListPage, clickableRow } from "@mmos/ui";
import { todoApi, type TodoTab } from "./api";
import { useResource } from "../projects/useResource";
import { ResourceState } from "../projects/ResourceState";
import { EnumTag } from "../../shared/presentation/EnumTag";
import { formatDateTime } from "../../shared/presentation/dateTime";
import { personName } from "../../shared/presentation/personName";
import { ProjectSigningTodos } from "./ProjectSigningTodos";
import { ProjectWorkItems } from "./ProjectWorkItems";
import { InvoiceTodos } from "./InvoiceTodos";
import { ManagerTodos, OperatingIssues } from "./OperatingTodoPanels";
import { operatingTodoApi } from "./operatingTodoApi";
import { useTodoChoice, useTodoPageRange, useTodoPagination } from "./useTodoView";

const types: Record<string, string> = {
  RECRUITMENT_REQUEST: "招聘提报审批",
  PROJECT_INITIATION: "立项审核", PROJECT_SUBPROJECT: "子项目立项审核",
  PROJECT_QUOTATION: "报价审核", PROJECT_QUOTATION_AMENDMENT: "报价修改审核",
  PROJECT_ACCEPTANCE: "验收审核", PROJECT_MONTHLY_ATTENDANCE: "项目出勤审核",
  PROJECT_OUTPUT_BACKFILL: "产出补采审核",
  PM_MONTH_ATTENDANCE: "月度出勤审批",
  HR_CONTRACT_RENEWAL: "续签确认",
  HR_PROJECT_TRAINING: "项目培训评定",
  HR_ONBOARDING_FOLLOWUP: "入职跟进",
};
const descriptions: Record<TodoTab, string> = {
  PENDING: "需要你审核或处理的事项", HANDLED: "查看处理结果与审核记录", INITIATED: "跟踪你提交的申请进度",
};

function ApprovalList({ tab, navigate }: { tab: TodoTab; navigate: (path: string) => void }) {
  const paging = useTodoPagination(`approval.${tab}`);
  const { offset, pageSize, pagination } = paging;
  const state = useResource(useCallback((signal: AbortSignal) => todoApi.list(tab, offset, signal, pageSize), [tab, offset, pageSize]), { refreshOnPermissionsChanged: true });
  useTodoPageRange(state.data?.count, paging);
  return <>
    <div className="todo-list-toolbar"><span>{descriptions[tab]}{state.data && <span className="todo-total">共 {state.data.count} 项</span>}</span><Button type="text" icon={<ReloadOutlined />} onClick={state.reload} disabled={state.loading}>刷新</Button></div>
    {!state.data ? <ResourceState error={state.error} reload={state.reload} /> : <Table
      className="todo-table" rowKey="id" size="middle" tableLayout="fixed"
      dataSource={state.data.items} onRow={row => clickableRow(() => navigate(`/todos/${row.id}`))}
      scroll={{ x: tab === "PENDING" ? 660 : 780 }}
      locale={{ emptyText: <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description={tab === "PENDING" ? "当前没有需要你处理的事项" : tab === "HANDLED" ? "暂无已处理记录" : "暂无发起记录"} /> }}
      pagination={{ ...pagination, total: state.data.count }}
      columns={[
        { title: "事项", key: "subject", render: (_, row) => <div className="todo-subject"><span className="todo-subject-title" title={row.title}>{row.title}</span><div className="todo-secondary"><span>{types[row.type] ?? "业务审核"}</span>{row.overdue && <Tag color="orange">逾期未评定</Tag>}{row.remaining_count != null && <span>剩余 {row.remaining_count} 人</span>}{row.customer_name && <span>{row.customer_name}</span>}{row.round > 1 && <span>第 {row.round} 次提交</span>}</div></div> },
        { title: "发起人", key: "initiator", width: 160, render: (_, row) => <div className="todo-person"><span>{personName(row.initiator_name)}</span><span className="todo-muted">{row.initiator_department_name || "—"}</span></div> },
        ...(tab !== "PENDING" ? [{ title: tab === "HANDLED" ? "处理结果" : "当前状态", key: "status", width: 110, render: (_: unknown, row: { status: string }) => <EnumTag domain="todo" value={row.status} /> }] : []),
        { title: tab === "HANDLED" ? "处理时间" : "提交时间", key: "time", width: 160, render: (_, row) => <time className="todo-date">{formatDateTime(tab === "HANDLED" ? row.handled_at : row.created_at)}</time> },
        { title: "操作", key: "action", width: 90, render: (_, row) => <Button type="link" onClick={event => { event.stopPropagation(); navigate(`/todos/${row.id}`); }}>{row.can_review ? "处理" : "查看"}</Button> },
      ]}
    />}
  </>;
}

export function TodoList({ navigate, canManageSigning = false, canViewInvoiceTasks = false, canProcessInvoices = false }: { navigate: (path: string) => void; canManageSigning?: boolean; canViewInvoiceTasks?: boolean; canProcessInvoices?: boolean }) {
  const permissions = useResource(useCallback((signal: AbortSignal) => operatingTodoApi.capabilities(signal), []), { refreshOnPermissionsChanged: true });
  const caps = permissions.data;
  const canOperate = !!caps?.can_view && !(caps.is_finance && !(caps.can_submit || caps.can_comment));
  const canSupervise = canOperate && !!caps?.can_supervise;
  const [scope, setScope] = useTodoChoice('scope', 'mine', ['mine', 'managers']);
  const [managerTab, setManagerTab] = useTodoChoice('supervision', 'operating', ['operating', 'business']);
  const [category, setCategory] = useTodoChoice('category', 'APPROVAL', ['APPROVAL', 'INVOICE', 'OPERATING', 'PROJECT_WORK', 'SIGNING'], 'todo_category');
  const [tab, setTab] = useTodoChoice<TodoTab>('approval', 'PENDING', ['PENDING', 'HANDLED', 'INITIATED']);
  const [work, setWork] = useTodoChoice('work', 'ALL', ['ALL', 'STARTUP']);
  const active = (category === 'SIGNING' && !canManageSigning) || (category === 'OPERATING' && !canOperate) || (category === 'INVOICE' && !canViewInvoiceTasks) ? 'APPROVAL' : category;
  const supervising = scope === 'managers' && canSupervise && active !== 'INVOICE';
  return <div className="todo-center"><EntityListPage title="待办中心" showHeader={false}>
    <Tabs className="todo-primary-tabs"
      activeKey={supervising ? managerTab : active}
      onChange={value => {
        if (supervising) setManagerTab(value as typeof managerTab);
        else setCategory(value as typeof category);
      }}
      tabBarExtraContent={canSupervise && <Segmented
        aria-label="待办范围"
        value={supervising ? 'managers' : 'mine'}
        options={[{ value: 'mine', label: '我的待办' }, { value: 'managers', label: '项目经理督办' }]}
        onChange={value => {
          setScope(value === 'managers' ? 'managers' : 'mine');
          if (value === 'managers') setCategory('APPROVAL');
        }}
      />}
      items={supervising ? [{ key: 'operating', label: '经营核对' }, { key: 'business', label: '业务待办' }] : [
        { key: 'APPROVAL', label: '审批待办' }, ...(canViewInvoiceTasks ? [{ key: 'INVOICE', label: '待开票' }] : []), ...(canOperate ? [{ key: 'OPERATING', label: '经营核对' }] : []),
        { key: 'PROJECT_WORK', label: '项目事项' }, ...(canManageSigning ? [{ key: 'SIGNING', label: '签单待办' }] : []),
      ]} />
    {supervising ? <ManagerTodos navigate={navigate} showBusiness={managerTab === 'business'} /> : <>
      {active === 'APPROVAL' && <><Tabs className="todo-secondary-tabs" activeKey={tab} onChange={value => setTab(value as TodoTab)} items={[{ key: 'PENDING', label: '待我处理' }, { key: 'HANDLED', label: '我已处理' }, { key: 'INITIATED', label: '我发起的' }]} /><ApprovalList key={tab} tab={tab} navigate={navigate} /></>}
      {active === 'INVOICE' && <InvoiceTodos navigate={navigate} canProcess={canProcessInvoices} />}
      {active === 'OPERATING' && <OperatingIssues navigate={navigate} compact />}
      {active === 'PROJECT_WORK' && <><Tabs className="todo-secondary-tabs" activeKey={work} onChange={value => setWork(value as typeof work)} items={[{ key: 'ALL', label: '全部事项' }, { key: 'STARTUP', label: '项目资料待办' }]} /><ProjectWorkItems key={work} pendingStartup={work === 'STARTUP'} navigate={navigate} compact /></>}
      {active === 'SIGNING' && <ProjectSigningTodos navigate={navigate} />}
    </>}
  </EntityListPage></div>;
}
