import dayjs from "dayjs";
import { useCallback, useEffect, useState } from "react";
import { Alert, Button, DatePicker, Empty, Modal, Segmented, Select, Space, Table, Tabs, Tag } from "antd";
import { ReloadOutlined } from "@ant-design/icons";
import { EntityListPage, clickableRow } from "@mmos/ui";
import { HandlerSummary, ApprovalProgress } from "./ApprovalProgress";
import { TODO_CHANGED, todoApi, type TodoTab } from "./api";
import type { Schema } from "../projects/api";
import { useResource } from "../projects/useResource";
import { ResourceState } from "../projects/ResourceState";
import { EnumTag } from "../../shared/presentation/EnumTag";
import { formatDateTime } from "../../shared/presentation/dateTime";
import { personName } from "../../shared/presentation/personName";
import { ControlledSearchInput } from "../../shared/navigation/ControlledSearchInput";
import { updateFinanceQuery } from "../../shared/navigation/financeNavigation";
import { ProjectSigningTodos } from "./ProjectSigningTodos";
import { ProjectWorkItems } from "./ProjectWorkItems";
import { InvoiceTodos } from "./InvoiceTodos";
import { ManagerTodos, OperatingIssues } from "./OperatingTodoPanels";
import { operatingTodoApi } from "./operatingTodoApi";
import { useTodoChoice, useTodoPageRange, useTodoPagination } from "./useTodoView";

const types: Record<string, string> = {
  RECRUITMENT_REQUEST: "招聘提报审批",
  TRIAL_FAILURE_CONFIRM: "外因确认（历史）",
  PROJECT_INITIATION: "立项审核", PROJECT_SUBPROJECT: "子项目立项审核",
  PROJECT_QUOTATION: "报价审核", PROJECT_QUOTATION_AMENDMENT: "报价修改审核",
  PROJECT_ACCEPTANCE: "验收审核",
  PROJECT_OUTPUT_BACKFILL: "产出补采审核",
  PM_MONTH_ATTENDANCE: "月度出勤审批",
  HR_CONTRACT_RENEWAL: "续签确认",
  HR_PROJECT_TRAINING: "项目培训评定",
  HR_ONBOARDING_FOLLOWUP: "入职跟进",
};
const pendingExtraTypes: { value: string; label: string }[] = [
  { value: "PENDING_QUOTATION", label: "待报价" },
  { value: "PERSONNEL_CONFIRM", label: "人员调配待确认" },
  { value: "PERSONNEL_BACKFILL", label: "实际用人待补办" },
  { value: "PERSONNEL_RETURN", label: "短期使用待归还" },
];
const descriptions: Record<TodoTab, string> = {
  TEAM_HANDLED: "团队已处理", PENDING: "需要你审核或处理的事项", HANDLED: "查看处理结果与审核记录", INITIATED: "跟踪你提交的申请进度",
};

const DENIED_CATEGORY_MESSAGES: Record<"INVOICE" | "OPERATING" | "SIGNING", string> = {
  INVOICE: "当前账号无法查看待开票。请核对财务入口、项目与发票查看权限，以及发票状态字段的完整查看权限。",
  OPERATING: "当前账号无法查看经营核对。请核对经营周报查看及填报/批注权限。",
  SIGNING: "当前账号无法查看签单待办。请核对项目签单管理权限。",
};

type InboxItem = Schema['PendingInboxItem'];
const inboxAction: Record<Exclude<InboxItem['kind'], 'APPROVAL'>, string> = {
  PERSONNEL_CONFIRM: '去确认',
  PERSONNEL_BACKFILL: '去补办',
  PERSONNEL_RETURN: '去归还',
  PROJECT_QUOTATION: '去报价',
};

function ApprovalList({ tab, navigate }: { tab: TodoTab; navigate: (path: string) => void }) {
  const paging = useTodoPagination(`approval.${tab}`);
  const { offset, pageSize, pagination } = paging;
  const [search, setSearch] = useState("");
  const [taskType, setTaskType] = useState<string>("");
  const [history,setHistory]=useState<{handler?:string;initiator?:string;result?:string;date_from?:string;date_to?:string}>({});
  const [work,setWork]=useState<Schema["TodoOut"]>();
  const handled = tab === "HANDLED" || tab === "TEAM_HANDLED";
  const apply = (patch:typeof history) => {setHistory(current=>({...current,...patch}));pagination.onChange(1,pageSize);};
  const open = (row:InboxItem) => row.approval?.work_item_id ? setWork(row.approval) : navigate(row.target_url);
  const state = useResource(useCallback(async (signal: AbortSignal): Promise<{ count: number; items: InboxItem[] }> => {
    const filters = { ...history, search: search || undefined, task_type: taskType || undefined };
    if (tab === 'PENDING') return todoApi.pendingInbox(offset, pageSize, signal, filters);
    const page = await todoApi.list(tab, offset, signal, pageSize, filters);
    return { count: page.count, items: page.items.map(approval => ({
      key: `${approval.work_item_id ? "WORK" : "APPROVAL"}:${approval.id}`, kind: 'APPROVAL', target_url: `/todos/${approval.id}`,
      title: approval.title, created_at: approval.created_at, approval, project_name: '', person_name: '',
    })) };
  }, [tab, offset, pageSize, search, taskType, history]), { refreshOnPermissionsChanged: true, preserveDataOnReload:true, preserveDataOnError:true });
  const { reload } = state;
  useEffect(() => {
    if (tab !== 'PENDING') return;
    window.addEventListener(TODO_CHANGED, reload);
    return () => window.removeEventListener(TODO_CHANGED, reload);
  }, [tab, reload]);
  useTodoPageRange(state.data?.count, paging);
  const typeOptions = [
    ...Object.entries(types).filter(([value]) =>
      !(tab === "PENDING" && value === "TRIAL_FAILURE_CONFIRM") &&
      !(tab === "TEAM_HANDLED" && value === "HR_CONTRACT_RENEWAL")
    ).map(([value, label]) => ({ value, label })),
    ...(tab === 'PENDING' ? pendingExtraTypes : []),
    ...(handled ? [{value:"PROJECT_SIGNING",label:"签单"},{value:"PENDING_QUOTATION",label:"待报价"},{value:"INVOICE_PENDING",label:"待开票"}] : []),
  ];
  const hasFilters = search !== "" || taskType !== "" || Object.values(history).some(Boolean);
  const resetFilters = () => {
    setSearch("");
    setTaskType("");
    setHistory({});
    pagination.onChange(1, pageSize);
  };
  return <>
    <div className="todo-list-toolbar">
      <span>{descriptions[tab]}{state.data && <span className="todo-total">共 {state.data.count} 项</span>}</span>
      <Space wrap className="todo-toolbar-filters">
        <ControlledSearchInput
          value={search}
          aria-label="搜索审批待办"
          placeholder="搜索事项、客户或人员"
          style={{ width: 220 }}
          onSearch={next => { setSearch(next); pagination.onChange(1, pageSize); }}
        />
        <Select
          aria-label="筛选审批事项类型"
          placeholder="全部类型"
          allowClear
          showSearch
          optionFilterProp="label"
          style={{ width: 168 }}
          value={taskType || undefined}
          options={typeOptions}
          onChange={value => { setTaskType(value ?? ""); pagination.onChange(1, pageSize); }}
        />
        {tab !== "PENDING" && <>
          <ControlledSearchInput value={history.handler ?? ""} aria-label="实际处理人" placeholder="实际处理人" style={{width:180}} onSearch={handler=>apply({handler})}/>
          <ControlledSearchInput value={history.initiator ?? ""} aria-label="发起人筛选" placeholder="发起人" style={{width:156}} onSearch={initiator=>apply({initiator})}/>
          <Select aria-label="处理结果筛选" allowClear placeholder="处理结果" style={{width:132}} value={history.result} onChange={result=>apply({result})}
            options={[["APPROVED","已通过"],["RETURNED","已退回"],["REJECTED","已驳回"],["WITHDRAWN","已撤回"],["CANCELLED","已取消"],["DONE","已处理"],["COMPLETED","已完成"]].map(([value,label])=>({value,label}))}/>
          <DatePicker.RangePicker value={history.date_from && history.date_to ? [dayjs(history.date_from),dayjs(history.date_to)] : null} onChange={(_,dates)=>apply({date_from:dates[0] || undefined,date_to:dates[1] || undefined})}/>
        </>}
        {hasFilters && <Button onClick={resetFilters}>清除条件</Button>}
        <Button type="text" icon={<ReloadOutlined />} onClick={state.reload} disabled={state.loading}>刷新</Button>
      </Space>
    </div>
    {state.data && state.error && <Alert type="warning" title={state.error.message}/>}
    <Modal open={!!work} title={work?.title} width={680} footer={null} onCancel={()=>setWork(undefined)}>{work && <ApprovalProgress task={work}/>}</Modal>
    {!state.data ? <ResourceState error={state.error} reload={state.reload} /> : <Table
      className="todo-table" rowKey="key" size="middle" tableLayout="fixed"
      dataSource={state.data.items} onRow={row => clickableRow(() => open(row))}
      scroll={{ x: tab === "PENDING" ? 835 : 955 }}
      locale={{ emptyText: <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description={hasFilters ? "没有符合筛选条件的事项" : tab === "PENDING" ? "当前没有需要你处理的事项" : handled ? "暂无已处理记录" : "暂无发起记录"} /> }}
      pagination={{ ...pagination, total: state.data.count }}
      columns={[
        { title: "事项", key: "subject", render: (_, { title, approval, project_name, reason_label, period_summary, hours_summary }) => <div className="todo-subject">
          <span className="todo-subject-title" title={title}>{title}</span>
          <div className="todo-secondary">{approval ? <>
            <span>{approval.work_item_id ? approval.current_node_name : types[approval.type] ?? "业务审核"}</span>
            {approval.submitted_by_name && <span>代提人 {approval.submitted_by_name}</span>}{approval.overdue && <Tag color="orange">逾期未评定</Tag>}
            {approval.remaining_count != null && <span>剩余 {approval.remaining_count} 人</span>}
            {approval.customer_name && <span>{approval.customer_name}</span>}{approval.round > 1 && <span>第 {approval.round} 次提交</span>}
          </> : <>
            {project_name && <span>{project_name}</span>}
            {reason_label && <span>{reason_label}</span>}
            {period_summary && <span>{period_summary}</span>}
            {hours_summary && <span>{hours_summary}</span>}
          </>}</div>
        </div> },
        { title: tab === "PENDING" ? "相关人员" : "发起人", key: "person", width: 160, render: (_, { approval, person_name }) => approval
          ? <div className="todo-person"><span>{approval.work_item_id && !approval.initiator_name?.trim() ? "系统自动发起" : personName(approval.initiator_name)}</span><span className="todo-muted">{approval.initiator_department_name || "—"}</span></div>
          : person_name || "—" },
        {title:handled ? "实际处理人" : "审批进度",key:"progress",width:175,render:(_,row)=>row.approval && <HandlerSummary task={row.approval}/>},
        ...(tab !== "PENDING" ? [{ title: handled ? "处理结果" : "当前状态", key: "status", width: 110, render: (_: unknown, row: InboxItem) => row.approval?.work_item_id ? <EnumTag domain="todo" value={row.approval.status === "DONE" ? "DONE" : "CLOSED"} /> : row.approval && <EnumTag domain="todo" value={row.approval.status} /> }] : []),
        { title: tab === "PENDING" ? "待办时间" : handled ? "处理时间" : "提交时间", key: "time", width: 160, render: (_, row) => <time className="todo-date">{formatDateTime(handled ? row.approval?.handled_at : row.created_at)}</time> },
        { title: "操作", key: "action", width: 90, render: (_, row) => <Button type="link" onClick={event => { event.stopPropagation(); open(row); }}>
          {row.kind === 'APPROVAL' ? (row.approval?.can_review ? '处理' : '查看') : inboxAction[row.kind]}
        </Button> },
      ]}
    />}
  </>;
}

const TODO_CATEGORIES = ['APPROVAL', 'INVOICE', 'OPERATING', 'PROJECT_WORK', 'SIGNING'] as const;
type TodoCategory = (typeof TODO_CATEGORIES)[number];

function readExplicitTodoCategory(): TodoCategory | null {
  if (typeof window === 'undefined') return null;
  const value = new URLSearchParams(window.location.search).get('todo_category');
  return value && (TODO_CATEGORIES as readonly string[]).includes(value) ? (value as TodoCategory) : null;
}

export type TodoListProps = {
  navigate: (path: string) => void;
  canManageSigning?: boolean;
  canViewInvoiceTasks?: boolean;
  canSearchInvoiceTasks?: boolean;
  canProcessInvoices?: boolean;
  permissionsLoading?: boolean;
};

export function TodoList({ navigate, canManageSigning, canViewInvoiceTasks, canSearchInvoiceTasks = false, canProcessInvoices = false, permissionsLoading }: TodoListProps) {
  const permissions = useResource(useCallback((signal: AbortSignal) => operatingTodoApi.capabilities(signal), []), { refreshOnPermissionsChanged: true });
  const caps = permissions.data;
  const canOperate = !!caps?.can_view && !(caps.is_finance && !(caps.can_submit || caps.can_comment));
  const canSupervise = canOperate && !!caps?.can_supervise;
  const canOperateResolved = permissions.loading ? undefined : canOperate;
  const canManageSigningResolved = permissionsLoading ? undefined : Boolean(canManageSigning);
  const hasExplicitCategory = readExplicitTodoCategory() !== null;
  const [scope, setScope] = useTodoChoice('scope', 'mine', ['mine', 'managers'], undefined, { forceInitial: hasExplicitCategory });
  const [managerTab, setManagerTab] = useTodoChoice('supervision', 'operating', ['operating', 'business']);
  const [category, setCategory] = useTodoChoice<TodoCategory>('category', 'APPROVAL', TODO_CATEGORIES, 'todo_category');
  const [tab, setTab] = useTodoChoice<TodoTab>('approval', 'PENDING', ['PENDING', 'HANDLED', 'TEAM_HANDLED', 'INITIATED']);
  const [work, setWork] = useTodoChoice<'PENDING' | 'ALL' | 'STARTUP'>('work', 'PENDING', ['PENDING', 'ALL', 'STARTUP']);
  const [deniedCategory, setDeniedCategory] = useState<'INVOICE' | 'OPERATING' | 'SIGNING' | null>(null);
  useEffect(() => {
    const onPopState = () => {
      if (readExplicitTodoCategory() !== null) setScope('mine');
    };
    window.addEventListener('popstate', onPopState);
    return () => window.removeEventListener('popstate', onPopState);
  }, [setScope]);
  const changeCategory = useCallback((next: TodoCategory) => {
    setDeniedCategory(null);
    if (next !== 'INVOICE') {
      updateFinanceQuery({ invoice_todo_search: undefined, invoice_todo_page: undefined });
    }
    setCategory(next);
  }, [setCategory]);
  const unauthorizedCategory: 'INVOICE' | 'OPERATING' | 'SIGNING' | null =
    category === 'INVOICE' && canViewInvoiceTasks === false ? 'INVOICE'
    : category === 'OPERATING' && canOperateResolved === false ? 'OPERATING'
    : category === 'SIGNING' && canManageSigningResolved === false ? 'SIGNING'
    : null;
  if (unauthorizedCategory && deniedCategory !== unauthorizedCategory) {
    setDeniedCategory(unauthorizedCategory);
  }
  useEffect(() => {
    if (!unauthorizedCategory) return;
    if (unauthorizedCategory === 'INVOICE') {
      updateFinanceQuery({ invoice_todo_search: undefined, invoice_todo_page: undefined });
    }
    setCategory('APPROVAL');
  }, [unauthorizedCategory, setCategory]);
  const active = (category === 'SIGNING' && !canManageSigning) || (category === 'OPERATING' && !canOperate) || (category === 'INVOICE' && !canViewInvoiceTasks) ? 'APPROVAL' : category;
  const supervising = scope === 'managers' && canSupervise && active !== 'INVOICE';
  const loadSummary = !supervising;
  const summaryState = useResource(
    useCallback(
      (signal: AbortSignal) => (loadSummary ? todoApi.countSummary(signal) : Promise.resolve(null)),
      [loadSummary],
    ),
    { refreshOnPermissionsChanged: true },
  );
  const { reload: reloadSummary } = summaryState;
  useEffect(() => {
    if (!loadSummary) return;
    window.addEventListener(TODO_CHANGED, reloadSummary);
    return () => window.removeEventListener(TODO_CHANGED, reloadSummary);
  }, [loadSummary, reloadSummary]);
  const summary = summaryState.data;
  const hasSummaryCounts = !!summary && typeof summary.approval === 'number';
  const shownDenied = unauthorizedCategory ?? deniedCategory;
  return <div className="todo-center"><EntityListPage title="待办中心" showHeader={false}>
    {shownDenied && <Alert type="info" showIcon closable onClose={() => setDeniedCategory(null)} title={DENIED_CATEGORY_MESSAGES[shownDenied]} style={{ marginBottom: 12 }} />}
    {hasSummaryCounts && !supervising && (
      <div className="todo-distribution" role="region" aria-label="待办分类分布">
        <span className="todo-distribution-total">当前待办共 {summary.count} 项：</span>
        <Button type={active === 'APPROVAL' ? 'primary' : 'default'} size="small" onClick={() => changeCategory('APPROVAL')}>
          审批待办 {summary.approval}
        </Button>
        {canViewInvoiceTasks && (
          <Button type={active === 'INVOICE' ? 'primary' : 'default'} size="small" onClick={() => changeCategory('INVOICE')}>
            待开票 {summary.invoice ?? 0}
          </Button>
        )}
        {canOperate && (
          <Button type={active === 'OPERATING' ? 'primary' : 'default'} size="small" onClick={() => changeCategory('OPERATING')}>
            经营核对 {summary.operating}
          </Button>
        )}
        <Button type={active === 'PROJECT_WORK' ? 'primary' : 'default'} size="small" onClick={() => changeCategory('PROJECT_WORK')}>
          项目事项 {summary.project_work}
        </Button>
        {canManageSigning && (
          <Button type={active === 'SIGNING' ? 'primary' : 'default'} size="small" onClick={() => changeCategory('SIGNING')}>
            签单待办 {summary.signing}
          </Button>
        )}
        {(summary.quotation ?? 0) > 0 && (
          <span className="todo-distribution-personnel">
            （含待报价 {summary.quotation}）
          </span>
        )}
        {(summary.personnel_confirm > 0 || summary.personnel_backfill > 0 || summary.personnel_return > 0) && (
          <span className="todo-distribution-personnel">
            （含人员调配：待确认 {summary.personnel_confirm} · 待补办 {summary.personnel_backfill} · 待归还 {summary.personnel_return}）
          </span>
        )}
      </div>
    )}
    <Tabs className="todo-primary-tabs"
      activeKey={supervising ? managerTab : active}
      onChange={value => {
        if (supervising) setManagerTab(value as typeof managerTab);
        else changeCategory(value as TodoCategory);
      }}
      tabBarExtraContent={canSupervise && <Segmented
        aria-label="待办范围"
        value={supervising ? 'managers' : 'mine'}
        options={[{ value: 'mine', label: '我的待办' }, { value: 'managers', label: '项目经理督办' }]}
        onChange={value => {
          setScope(value === 'managers' ? 'managers' : 'mine');
          if (value === 'managers') changeCategory('APPROVAL');
        }}
      />}
      items={supervising ? [{ key: 'operating', label: '经营核对' }, { key: 'business', label: '业务待办' }] : [
        { key: 'APPROVAL', label: '审批待办' }, ...(canViewInvoiceTasks ? [{ key: 'INVOICE', label: '待开票' }] : []), ...(canOperate ? [{ key: 'OPERATING', label: '经营核对' }] : []),
        { key: 'PROJECT_WORK', label: '项目事项' }, ...(canManageSigning ? [{ key: 'SIGNING', label: '签单待办' }] : []),
      ]} />
    {supervising ? <ManagerTodos navigate={navigate} showBusiness={managerTab === 'business'} /> : <>
      {active === 'APPROVAL' && <><Tabs className="todo-secondary-tabs" activeKey={tab} onChange={value => setTab(value as TodoTab)} items={[{ key: 'PENDING', label: '待我处理' }, { key: 'HANDLED', label: '我已处理' }, { key: 'TEAM_HANDLED', label: '团队已处理' }, { key: 'INITIATED', label: '我发起的' }]} /><ApprovalList key={tab} tab={tab} navigate={navigate} /></>}
      {active === 'INVOICE' && <InvoiceTodos key={canSearchInvoiceTasks ? 'search' : 'browse'} navigate={navigate} canSearch={canSearchInvoiceTasks} canProcess={canProcessInvoices} permissionsLoading={permissionsLoading} />}
      {active === 'OPERATING' && <OperatingIssues navigate={navigate} compact />}
      {active === 'PROJECT_WORK' && <><Tabs className="todo-secondary-tabs" activeKey={work} onChange={value => setWork(value as typeof work)} items={[{ key: 'PENDING', label: '待处理事项' }, { key: 'ALL', label: '全部事项' }, { key: 'STARTUP', label: '项目资料待办' }]} /><ProjectWorkItems key={work} mode={work} navigate={navigate} compact /></>}
      {active === 'SIGNING' && <ProjectSigningTodos navigate={navigate} />}
    </>}
  </EntityListPage></div>;
}
