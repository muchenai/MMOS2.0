import { useCallback, useEffect, useRef, useState } from 'react';
import type { ReactNode } from 'react';
import { Alert, Button, Card, DatePicker, Drawer, Input, Modal, Select, Space, Table, Tabs } from 'antd';
import { HolderOutlined } from '@ant-design/icons';
import dayjs from 'dayjs';
import type { TableColumnsType } from 'antd';
import { ResourceState } from '../projects/ResourceState';
import { useResource } from '../projects/useResource';
import { schedulingApi, type Project, type Query, type Row, type View } from './api';
import { mergePageSelection } from './selection';
import { label } from './labels';
import type { Operation } from './SchedulingActionModal';
import { eligibleTarget, targetActions } from './access';
import { personnelColumn, periodColumn, renderPersonnelIdentity, requestColumns, reviewColumns, statusColumn } from './SchedulingRequests';
import { restColumns } from './InternRestRecords';
import { SchedulingDetail } from './SchedulingDetail';

const titles: Record<View, string> = {
  roster: '在项人员',
  fulltime: '选择待分配人员',
  intern: '选择待分配人员',
  requests: '换项与借调申请',
  rests: '调休记录',
  cases: '产出核实与补办',
  history: '通知与日志',
};
const listColumns: TableColumnsType<Row> = [
  personnelColumn,
  {
    title: '人员类型',
    width: 130,
    render: (_, r) => (
      <>
        {label(r.classification)}
        {r.classification_reason && <small>{label(r.classification_reason)}</small>}
      </>
    ),
  },
  periodColumn,
  { title: '所属 / 前任 PM', dataIndex: 'manager_name', width: 130 },
  statusColumn,
];
// The roster status is the person's full-time release plan, matching its filter title.
const rosterColumns: TableColumnsType<Row> = [...listColumns.slice(0, -1), { ...statusColumn, title: '可用计划' }];
const logs: TableColumnsType<Row> = [
  personnelColumn,
  { title: '业务动作', dataIndex: 'kind', width: 170, render: label },
  { title: '项目', dataIndex: 'project_name', width: 170 },
  { title: '实际办理人', dataIndex: 'actor_name', width: 145 },
  { title: '授权人', dataIndex: 'authorizer_name', width: 110 },
  { title: '代表 PM', dataIndex: 'manager_name', width: 100 },
  { title: '记录时间', dataIndex: 'recorded_at', width: 215 },
  { title: '本人投递', render: (_, r) => r.status === 'PENDING' ? '待投递' : label(r.status), width: 110 },
  { title: '投递次数', dataIndex: 'delivery_attempts', width: 90 },
];
const columnsFor = (v: View) =>
  v === 'requests'
    ? requestColumns
    : v === 'rests'
      ? restColumns
      : v === 'cases'
        ? reviewColumns
        : v === 'history'
          ? logs
          : v === 'roster'
            ? rosterColumns
            : listColumns;
const statusOptions = (v: View) =>
  v === 'roster'
    ? ['PUBLISHED', 'UNPUBLISHED']
    : v === 'cases'
      ? ['OPEN', 'PENDING_CONFIRMATION']
      : v === 'intern'
        ? ['ACTIVE', 'CLAIMED']
        : v === 'fulltime'
          ? ['PUBLISHED']
          : v === 'history'
            ? ['PENDING', 'SENT', 'FAILED', 'CANCELLED', 'NO_DELIVERY']
            : [
                'PENDING',
                'CONFIRMED',
                'ACTIVE',
                'REJECTED',
                'CANCELLED',
                'RETURNED',
                'ENDED',
                'CLAIMED',
                'RESTORED',
              ];
const choices = (values: string[]) => values.map((value) => ({ value, label: label(value) }));
const dateTitles: Record<Exclude<View, 'history'>, string> = {
  roster: '预计可用日期',
  fulltime: '预计可用日期',
  intern: '调休开始日期',
  requests: '申请计划开始日期',
  rests: '调休 / 提取开始日期',
  cases: '核实期间起始日期',
};
const dragActions: Partial<Record<View, string>> = { roster: 'transfer', fulltime: 'transfer', intern: 'claim' };
const batchGrants: Partial<Record<View, Record<string, string>>> = {
  roster: { publish: 'release', rest: 'leave', withdraw: 'release' },
  fulltime: { transfer: 'request', loan: 'request', withdraw: 'release' },
  intern: { claim: 'extract' },
  requests: { decide_transfer: 'confirm', decide_loan: 'confirm' },
};

function FilterField({ title, wide, children }: { title: string; wide?: boolean; children: ReactNode }) {
  return (
    <div className={wide ? 'ps-filter ps-filter-wide' : 'ps-filter'}>
      <span className="ps-filter-title">{title}</span>
      {children}
    </div>
  );
}

type Props = {
  revision: number;
  workspaceReady: boolean;
  pool: boolean;
  view: View;
  setView: (view: View) => void;
  projects: Project[];
  open: (op: Operation) => void;
  navigate: (url: string) => void;
  initialProject?: number;
  caseId?: number;
  arrangementId?: number;
  canReadPerson: boolean;
  onDenied: (e: Error) => void;
};
export function PersonnelLists(props: Props) {
  const { view, projects, pool, setView } = props;
  const [projectScope, setProjectScope] = useState<number | 'published' | undefined>(props.initialProject);
  const [filters, setFilters] = useState<Partial<Query>>({});
  const [batch, setBatch] = useState<string | null>(null);
  const [drag, setDrag] = useState<Row[]>([]);
  const [managers, setManagers] = useState<{ id: number; name: string }[]>([]);
  const update = (patch: Partial<Query>) => {
    setFilters((f) => ({ ...f, ...patch }));
    setDrag([]);
  };
  const selectProjectScope = (scope?: number | 'published') => {
    setProjectScope(scope);
    setDrag([]);
  };
  const project = typeof projectScope === 'number' ? projectScope : undefined;
  const publishedShortcut = projectScope === 'published';
  const query: Query = {
    view,
    project_id: project,
    case_id: props.caseId,
    arrangement_id: props.arrangementId,
    ...filters,
    status: publishedShortcut ? 'PUBLISHED' : filters.status,
  };
  const list = ['roster', 'intern', 'fulltime'].includes(view);
  const dragAction = dragActions[view];
  const statusTitle = view === 'roster' ? '可用计划' : view === 'intern' ? '调休状态' : '状态';
  const pmTitle = view === 'intern' ? '前任 PM' : '所属 PM';
  const canDrop = (p: Project) =>
    !!dragAction &&
    drag.length > 0 &&
    drag.every((r) => r.actions.includes(dragAction)) &&
    eligibleTarget(p, dragAction, drag);
  const hasDragTarget = dragAction && projects.some((p) => eligibleTarget(p, dragAction, []));
  return (
    <>
      {pool && list && (
        <Tabs
          activeKey={view}
          onChange={(v) => setView(v === 'intern' ? 'intern' : 'fulltime')}
          items={[
            { key: 'intern', label: '调休实习生' },
            { key: 'fulltime', label: '全职员工' },
          ]}
        />
      )}
      <div className={list ? 'ps-columns' : 'ps-panel'}>
        {list && (
          <aside className="ps-projects" aria-label={pool ? '目标项目' : '当前身份项目'}>
            <div className="ps-project-heading">
              <h3>{pool ? '目标项目' : '当前身份项目'}</h3>
              <p>当前身份可查看的项目</p>
              {hasDragTarget && <p>拖入人员后填写办理日期</p>}
            </div>
            <Button
              type={projectScope === undefined ? 'primary' : 'text'}
              aria-pressed={projectScope === undefined}
              onClick={() => selectProjectScope()}
            >
              全部项目
            </Button>
            {view === 'roster' && (
              <Button
                type={publishedShortcut ? 'primary' : 'text'}
                aria-pressed={publishedShortcut}
                onClick={() => selectProjectScope('published')}
              >
                已发布可用计划
              </Button>
            )}
            {projects.map((p) => (
              <Button
                key={p.id}
                className="ps-project-button"
                type={project === p.id ? 'primary' : 'text'}
                aria-pressed={project === p.id}
                onClick={() => selectProjectScope(p.id)}
                onDragOver={(e) => {
                  if (canDrop(p)) e.preventDefault();
                }}
                onDrop={(e) => {
                  e.preventDefault();
                  if (dragAction && canDrop(p))
                    props.open({
                      action: dragAction,
                      rows: drag,
                      target: p.id,
                    });
                  setDrag([]);
                }}
              >
                <span className="ps-project-name">{p.name}</span>
                <span className="ps-project-meta">{p.project_code || '编号待核实'}{p.pm_name && ` · PM ${p.pm_name}`}</span>
              </Button>
            ))}
          </aside>
        )}
        <Card title={titles[view]} size="small" className="ps-list-card">
          <div className="ps-filters" role="group" aria-label="筛选条件">
            <FilterField title="人员搜索" wide>
              <div className="ps-search">
                <Input
                  allowClear
                  aria-label="搜索姓名或员工编号"
                  placeholder="姓名或员工编号"
                  value={filters.search ?? ''}
                  onChange={(e) => update({ search: e.target.value })}
                />
                <Button onClick={() => setBatch(filters.search ?? '')}>批量搜索</Button>
              </div>
            </FilterField>
            <FilterField title={statusTitle}>
              <Select
                aria-label="状态筛选"
                allowClear
                placeholder="全部状态"
                options={choices(statusOptions(view)).map(o => view === 'history' && o.value === 'PENDING' ? {...o,label:'待投递'} : o)}
                value={query.status}
                onChange={(status) => {
                  if (publishedShortcut) selectProjectScope();
                  update({ status });
                }}
              />
            </FilterField>
            {view === 'roster' && (
              <>
                <FilterField title="人员类型">
                  <Select
                    allowClear
                    aria-label="人员类型"
                    placeholder="全部类型"
                    options={choices(['FULL_TIME', 'INTERN'])}
                    value={filters.classification}
                    onChange={(classification) => update({ classification })}
                  />
                </FilterField>
                <FilterField title="人员归属">
                  <Select
                    allowClear
                    aria-label="人员归属"
                    placeholder="全部归属"
                    options={choices(['OWN', 'BORROWED'])}
                    value={filters.relation}
                    onChange={(relation) => update({ relation })}
                  />
                </FilterField>
              </>
            )}
            {list && (
              <FilterField title={pmTitle}>
                <Select
                  allowClear
                  showSearch={{ optionFilterProp: 'label' }}
                  aria-label={`筛选${pmTitle}`}
                  placeholder="全部 PM"
                  options={managers.map((m) => ({ value: m.id, label: m.name }))}
                  value={filters.manager_id}
                  onChange={(manager_id) => update({ manager_id })}
                />
              </FilterField>
            )}
            {view === 'fulltime' && (
              <FilterField title="可用时间">
                <Select
                  allowClear
                  placeholder="全部时间"
                  aria-label="可用时间"
                  options={[
                    { value: 'now', label: '今日及以前' },
                    { value: 'future', label: '未来可用' },
                  ]}
                  value={filters.availability}
                  onChange={(availability) => update({ availability })}
                />
              </FilterField>
            )}
            {!list && !props.caseId && !props.arrangementId && (
              <FilterField title="项目">
                <Select
                  allowClear
                  placeholder="全部项目"
                  aria-label="项目筛选"
                  options={projects.map((p) => ({ value: p.id, label: p.name }))}
                  value={project}
                  onChange={selectProjectScope}
                />
              </FilterField>
            )}
            {view !== 'history' && (
              <FilterField title={dateTitles[view]} wide>
                <DatePicker.RangePicker
                  value={
                    filters.starts_from && filters.starts_to
                      ? [dayjs(filters.starts_from), dayjs(filters.starts_to)]
                      : null
                  }
                  aria-label={dateTitles[view]}
                  placeholder={['起始日期', '结束日期']}
                  onChange={(_, d) => update({ starts_from: d[0] || undefined, starts_to: d[1] || undefined })}
                />
              </FilterField>
            )}
            <div className="ps-filter-footer">
              <Button
                type="link"
                onClick={() => {
                  if (publishedShortcut) selectProjectScope();
                  setFilters({});
                  setDrag([]);
                }}
              >
                重置筛选
              </Button>
              {list && <p className="ps-note">能力标签、学历及专业：来源待接入。</p>}
            </div>
          </div>
          <Rows
            key={JSON.stringify(query)}
            {...props}
            query={query}
            setDrag={setDrag}
            setManagers={setManagers}
          />
        </Card>
      </div>
      <Modal
        title="批量搜索姓名或员工编号"
        open={batch !== null}
        onCancel={() => setBatch(null)}
        onOk={() => {
          update({ search: batch ?? '' });
          setBatch(null);
        }}
        okText="应用搜索"
      >
        <Input.TextArea
          aria-label="批量搜索内容"
          rows={5}
          value={batch ?? ''}
          placeholder="每行一项，也可用空格或逗号分隔"
          onChange={(e) => setBatch(e.target.value)}
        />
      </Modal>
    </>
  );
}

type RowsProps = Props & {
  query: Query;
  setDrag: (r: Row[]) => void;
  setManagers: (managers: { id: number; name: string }[]) => void;
};

function Rows(props: RowsProps) {
  const [page, setPage] = useState(1);
  const [detail, setDetail] = useState<Row | null>(null);
  return <ListResults key={props.revision} {...props} page={page} setPage={setPage} detail={detail} setDetail={setDetail} />;
}

function ListResults({
  query, setDrag, open, navigate, canReadPerson, onDenied, projects, setManagers, page, setPage, detail, setDetail,
  workspaceReady,
}: RowsProps & {
  page: number;
  setPage: (page: number) => void;
  detail: Row | null;
  setDetail: (row: Row | null) => void;
}) {
  const [selected, setSelected] = useState<Row[]>([]);
  const [selectError, setSelectError] = useState(''),
    [selecting, setSelecting] = useState(false);
  const selectController = useRef<AbortController | null>(null);
  useEffect(() => () => selectController.current?.abort(), []);
  const queryKey = JSON.stringify(query);
  const stableQuery = useRef(query);
  const state = useResource(
    useCallback(
      (signal) => schedulingApi.rows({ ...stableQuery.current, offset: (page - 1) * 10, limit: 10 }, signal),
      [page],
    ),
    { refreshOnPermissionsChanged: true },
  );
  useEffect(() => {
    if (state.error && 'status' in state.error && [401, 403].includes(Number(state.error.status))) onDenied(state.error);
  }, [state.error, onDenied]);
  useEffect(() => {
    if (state.data) setManagers(state.data.managers ?? []);
  }, [state.data, setManagers]);
  if (!workspaceReady) return null;
  if (!state.data) return <ResourceState error={state.error} reload={state.reload} />;
  const { items, total } = state.data,
    view = query.view;
  const writable = projects.some((p) => p.actions.length) || items.some((r) => r.actions.length);
  const dragAction = dragActions[view];
  const canDrag = (row: Row) => !!dragAction && row.actions.includes(dragAction) &&
    projects.some((p) => eligibleTarget(p, dragAction, [row]));
  const columns = columnsFor(view);
  const personColumns: TableColumnsType<Row> = dragAction ? [
    {
      ...personnelColumn,
      width: 165,
      render: (_, row) => (
        <div className="ps-person">
          {canDrag(row) && (
            <span className="ps-drag-handle" draggable role="img" aria-label={`拖动${row.name}`} title="拖到目标项目">
              <HolderOutlined aria-hidden="true" />
            </span>
          )}
          <div>{renderPersonnelIdentity(row)}</div>
        </div>
      ),
    },
    ...columns.slice(1),
  ] : columns;
  const enabledActions = selected.length && new Set(selected.map((r) => r.person_id)).size === selected.length
    ? selected[0].actions.filter(
        (a) => selected.every((r) => r.actions.includes(a)) && (selected.length === 1 || a !== 'backfill'),
      )
    : [];
  const loadedActions = new Set([...items, ...selected].flatMap((row) => row.actions));
  loadedActions.delete('backfill');
  const persistentActions = Object.entries(batchGrants[view] ?? {}).filter(([action, grant]) =>
    loadedActions.has(action) || projects.some((p) => p.actions.includes(grant)),
  ).map(([action]) => action);
  const batchActions = new Set([...persistentActions, ...loadedActions, ...enabledActions]);
  const act = (action: string, rows: Row[]) => {
    const withdrawsDetail =
      view === 'fulltime' && action === 'withdraw' && rows.length === 1 && rows[0].key === detail?.key;
    open({
      action,
      rows,
      target: query.project_id ?? undefined,
      onSuccess: withdrawsDetail ? () => setDetail(null) : undefined,
    });
  };
  const selectAll = async () => {
    selectController.current?.abort();
    const controller = new AbortController();
    selectController.current = controller;
    setSelecting(true);
    setSelectError('');
    try {
      const result = await schedulingApi.rows({ ...query, select_all: true }, controller.signal);
      if (!controller.signal.aborted) setSelected(result.items.filter((r) => r.actions.length));
    } catch (e) {
      if (!controller.signal.aborted && e instanceof Error) {
        setSelectError(e.message);
        if ('status' in e && [401, 403, 404].includes(Number(e.status))) onDenied(e);
      }
    } finally {
      if (!controller.signal.aborted) setSelecting(false);
    }
  };
  const direct = (query.case_id || query.arrangement_id) && items[0];
  const record = detail || direct || null;
  return (
    <>
      {selectError && <Alert type="error" title={selectError} />}
      <div className="ps-batch">
        <span>
          共 {total} 条{writable && ` · 已选 ${selected.length} 人`}
        </span>
        {writable && view !== 'history' && (
          <>
            <Button size="small" disabled={!total} loading={selecting} onClick={selectAll}>
              全选搜索结果
            </Button>
            {selected.length > 0 && (
              <Button type="link" onClick={() => setSelected([])}>
                清空
              </Button>
            )}
            {[...batchActions].map((a) => (
              <Button
                key={a}
                size="small"
                disabled={!enabledActions.includes(a) ||
                  (targetActions.includes(a) && !projects.some((p) => eligibleTarget(p, a, selected)))}
                onClick={() => act(a, selected)}
              >
                批量{label(a)}
              </Button>
            ))}
          </>
        )}
      </div>
      <Table<Row>
        size="small"
        rowKey="key"
        dataSource={items}
        scroll={{ x: view === 'rests' ? 1275 : 830 }}
        locale={{ emptyText: '暂无符合条件的记录' }}
        pagination={{
          current: page,
          pageSize: 10,
          total,
          showSizeChanger: false,
          onChange: setPage,
          hideOnSinglePage: true,
        }}
        rowSelection={
          writable && view !== 'history'
            ? {
                preserveSelectedRowKeys: true,
                selectedRowKeys: selected.map((r) => r.key),
                onChange: (keys) => setSelected((prev) => mergePageSelection(prev, items, keys)),
                getCheckboxProps: (r) => ({ disabled: !r.actions.length }),
              }
            : undefined
        }
        onRow={(r) => canDrag(r) ? {
          draggable: true,
          onDragStart: (e) => {
            e.dataTransfer.setData('text/plain', queryKey);
            setDrag(selected.some((s) => s.key === r.key) ? selected : [r]);
          },
          onDragEnd: () => setDrag([]),
        } : {}}
        columns={[
          ...personColumns,
          {
            title: '操作',
            width: 210,
            render: (_, r) => (
              <Space wrap size={0}>
                <Button type="link" onClick={() => setDetail(r)}>
                  详情
                </Button>
                {r.actions.map((a) => (
                  <Button type="link" key={a} onClick={() => act(a, [r])}>
                    {label(a)}
                  </Button>
                ))}
              </Space>
            ),
          },
        ]}
      />
      {view === 'requests' && (
        <Alert
          type="info"
          title="同线与跨线采用同一原 PM 确认流程。预计归还日为借调最后一天，次日自动结束。"
        />
      )}
      {record && (
        <Drawer
          open
          title="安排详情"
          onClose={() => {
            setDetail(null);
            if (direct) navigate(window.location.pathname);
          }}
        >
          <SchedulingDetail
            key={record.key}
            query={query}
            rowKey={record.key}
            navigate={navigate}
            canReadPerson={canReadPerson}
            act={act}
            onDenied={onDenied}
          />
        </Drawer>
      )}
    </>
  );
}
