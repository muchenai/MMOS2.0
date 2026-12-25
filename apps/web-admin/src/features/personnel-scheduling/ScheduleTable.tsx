import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { Alert, Button, Drawer, Empty, Space, Table, Tooltip, Typography } from 'antd';
import type { TableColumnsType } from 'antd';
import { formatDateTime } from '../../shared/presentation/dateTime';
import { useClampPage } from '../../shared/navigation/usePersistedState';
import { outputSyncErrorLabel } from '../output/presentation';
import { ResourceState } from '../projects/ResourceState';
import { useResource } from '../projects/useResource';
import { schedulingApi, type Project, type ProjectOption, type Query, type Row } from './api';
import { mergePageSelection } from './selection';
import { label } from './labels';
import type { Operation } from './SchedulingActionModal';
import { displayActions, eligibleTargets, targetActions } from './access';
import { personnelColumn, renderPersonnelIdentity } from './SchedulingRequests';
import { SchedulingDetail } from './SchedulingDetail';
import {
  abilityTagsColumnKey,
  batchGrants,
  isListView,
  renderAbilityTagsCell,
  viewColumns,
} from './viewConfig';

const BATCH_ACTION_PREREQUISITES: Record<string, string> = {
  publish: '请先勾选本人管辖项目下的在职全职人员（且尚未设置预计释放）',
  rest: '请先勾选本人管辖项目下的在职实习生',
  withdraw: '请先勾选已设置预计释放且由本人管辖的全职人员',
  pick: '请先勾选非本人管辖的可调配全职人员',
  claim: '请先勾选处于直接调休状态的实习生',
  borrow_rest: '请先勾选非本人管辖且处于预计调休状态的实习生',
  decide_transfer: '请先勾选待本人确认的长期使用申请',
  decide_loan: '请先勾选待本人确认的短期使用申请',
};

function batchDisabledTooltip(
  action: string,
  selected: Row[],
  actionsOf: (row: Row) => string[],
  hasDuplicatePerson: boolean,
  hasTarget: boolean,
): string {
  const prerequisite = BATCH_ACTION_PREREQUISITES[action] ?? '请先勾选满足条件的记录';
  if (selected.length === 0) return prerequisite;
  if (hasDuplicatePerson) return '所选记录包含同一人员的多条记录，请取消重复勾选后再执行批量操作';
  if (!selected.every((row) => actionsOf(row).includes(action))) {
    return `当前所选人员不满足该操作条件：${prerequisite.replace(/^请先勾选/, '仅支持')}`;
  }
  if (!hasTarget) return '当前所选人员无可用的目标接收项目';
  return '当前所选对象不兼容，请调整选择';
}
function WorkExperienceMatch({ sentence, search }: { sentence: string; search: string }) {
  const terms = search.split(/[\s,，;；、]+/).filter(Boolean).sort((a, b) => b.length - a.length);
  if (!terms.length) return null;
  const alternatives = terms.map((term) => term.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')).join('|');
  return <small className="ps-work-experience-match">{sentence.split(new RegExp(`(${alternatives})`, 'giu')).map((part, index) =>
    index % 2 ? <strong key={index}>{part}</strong> : part,
  )}</small>;
}

export type ScheduleTableProps = {
  revision: number;
  workspaceReady: boolean;
  query: Query;
  page?: number;
  onPageChange?: (page: number) => void;
  pageSize?: number;
  onPageSizeChange?: (size: number) => void;
  projects: Project[];
  open: (op: Operation) => void;
  navigate: (url: string) => void;
  canReadPerson: boolean;
  onDenied: (e: Error) => void;
  setManagers: (managers: { id: number; name: string }[]) => void;
  setProjectOptions?: (options: ProjectOption[]) => void;
  setEducationOptions?: (options: string[]) => void;
  setAbilityTagOptions?: (options: string[]) => void;
  setMajorOptions?: (options: string[]) => void;
};

/** 分页、每页条数与详情抽屉跨办理结果刷新保留；列表本身随 revision 保留旧数据原地重查。 */
export function ScheduleTable(props: ScheduleTableProps) {
  const [localPage, setLocalPage] = useState(1);
  const [localPageSize, setLocalPageSize] = useState(10);
  const [detail, setDetail] = useState<Row | null>(null);
  const page = props.page ?? localPage;
  const setPage = props.onPageChange ?? setLocalPage;
  const pageSize = props.pageSize ?? localPageSize;
  const setPageSize = props.onPageSizeChange ?? setLocalPageSize;
  return (
    <ListResults
      {...props}
      page={page}
      setPage={setPage}
      pageSize={pageSize}
      setPageSize={setPageSize}
      detail={detail}
      setDetail={setDetail}
    />
  );
}

function ListResults({
  revision,
  query,
  open,
  navigate,
  canReadPerson,
  onDenied,
  projects,
  setManagers,
  setProjectOptions,
  setEducationOptions,
  setAbilityTagOptions,
  setMajorOptions,
  page,
  setPage,
  pageSize,
  setPageSize,
  detail,
  setDetail,
  workspaceReady,
}: ScheduleTableProps & {
  page: number;
  setPage: (page: number) => void;
  pageSize: number;
  setPageSize: (size: number) => void;
  detail: Row | null;
  setDetail: (row: Row | null) => void;
}) {
  const queryKey = JSON.stringify(query);
  const normalizedQuery = useMemo(() => JSON.parse(queryKey) as Query, [queryKey]);
  const [selectedState, setSelectedState] = useState<{ key: string; rows: Row[] }>({ key: queryKey, rows: [] });
  const selected = selectedState.key === queryKey ? selectedState.rows : [];
  const setSelected = useCallback(
    (action: Row[] | ((prev: Row[]) => Row[])) => {
      setSelectedState((current) => {
        const prevRows = current.key === queryKey ? current.rows : [];
        const nextRows = typeof action === 'function' ? action(prevRows) : action;
        return { key: queryKey, rows: nextRows };
      });
    },
    [queryKey],
  );
  const [selectError, setSelectError] = useState(''),
    [selecting, setSelecting] = useState(false);
  const [retryingNoticeId, setRetryingNoticeId] = useState<number | null>(null);
  const [noticeFeedback, setNoticeFeedback] = useState<{ type: 'success' | 'info' | 'error'; text: string } | null>(null);
  const [failedProjectsExpanded, setFailedProjectsExpanded] = useState(false);
  const selectController = useRef<AbortController | null>(null);
  useEffect(() => () => selectController.current?.abort(), []);
  const state = useResource(
    useCallback(
      (signal) =>
        schedulingApi.rows({ ...normalizedQuery, offset: (page - 1) * pageSize, limit: pageSize }, signal),
      [normalizedQuery, page, pageSize],
    ),
    { refreshOnPermissionsChanged: true, preserveDataOnReload: true, preserveDataOnError: true },
  );
  const { reload } = state;
  const lastRevision = useRef(revision);
  useEffect(() => {
    if (lastRevision.current === revision) return;
    lastRevision.current = revision;
    setSelected([]);
    reload();
  }, [revision, reload, setSelected]);
  useEffect(() => {
    if (state.error && 'status' in state.error && [401, 403].includes(Number(state.error.status))) onDenied(state.error);
  }, [state.error, onDenied]);
  useEffect(() => {
    if (state.data) {
      setManagers(state.data.managers ?? []);
      if (setProjectOptions) {
        if (state.data.project_options?.length) {
          setProjectOptions(state.data.project_options);
        } else {
          const fallbackById = new Map<number, ProjectOption>();
          for (const item of state.data.items) {
            if (!fallbackById.has(item.project_id)) {
              fallbackById.set(item.project_id, {
                id: item.project_id,
                name: item.project_name,
                project_code: item.project_code ?? null,
                current: true,
              });
            }
          }
          setProjectOptions([...fallbackById.values()]);
        }
      }
      setEducationOptions?.(state.data.education_options ?? []);
      setAbilityTagOptions?.(state.data.ability_tag_options ?? []);
      if (setMajorOptions) {
        if (state.data.major_options?.length) {
          setMajorOptions(state.data.major_options);
        } else {
          const fallbackMajors = [
            ...new Set(
              state.data.items
                .map((item) => item.major?.trim())
                .filter((value): value is string => Boolean(value)),
            ),
          ].sort();
          setMajorOptions(fallbackMajors);
        }
      }
    }
  }, [
    state.data,
    setManagers,
    setProjectOptions,
    setEducationOptions,
    setAbilityTagOptions,
    setMajorOptions,
  ]);
  useClampPage(state.data?.total, page, pageSize, setPage);
  if (!workspaceReady) return null;
  if (!state.data) return <ResourceState error={state.error} reload={state.reload} />;
  const { items, total } = state.data,
    view = query.view;
  const scopeTotal = state.data.scope_total ?? total;
  const listView = isListView(view);
  const actionsOf = (row: Row) => displayActions(row.actions, view);
  const writable = projects.some((p) => p.actions.length) || items.some((r) => r.actions.length);
  const columns = viewColumns[view];
  const personColumns: TableColumnsType<Row> = listView
    ? [
        {
          ...personnelColumn,
          width: 165,
          render: (_, row) => (
            <div className="ps-person">
              <div>
                {renderPersonnelIdentity(row, false, row.workExperienceMatch && canReadPerson && row.person_id ? (
                  <Typography.Link href={`/people/${row.person_id}`} onClick={(event) => {
                    if (event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
                    event.preventDefault();
                    navigate(`/people/${row.person_id}`);
                  }}>{row.name}</Typography.Link>
                ) : undefined, row.workExperienceMatch && (
                  <WorkExperienceMatch sentence={row.workExperienceMatch} search={query.search ?? ''} />
                ))}
              </div>
            </div>
          ),
        },
        ...columns.slice(1).map((col) =>
          col.key === abilityTagsColumnKey
            ? { ...col, render: (_: unknown, row: Row) => renderAbilityTagsCell(row.ability_tags, query.ability_tags) }
            : col,
        ),
      ]
    : columns;
  const hasDuplicatePerson =
    selected.length > 0 && new Set(selected.map((r) => r.person_id)).size !== selected.length;
  const enabledActions =
    selected.length && !hasDuplicatePerson
      ? actionsOf(selected[0]).filter(
          (a) => selected.every((r) => actionsOf(r).includes(a)) && (selected.length === 1 || a !== 'backfill'),
        )
      : [];
  const loadedActions = new Set([...items, ...selected].flatMap(actionsOf));
  loadedActions.delete('backfill');
  loadedActions.delete('retry_notice');
  const persistentActions = Object.entries(batchGrants[view] ?? {})
    .filter(([action, grant]) => loadedActions.has(action) || projects.some((p) => p.actions.includes(grant)))
    .map(([action]) => action);
  const batchActions = new Set([...persistentActions, ...loadedActions, ...enabledActions]);
  const selectable =
    writable &&
    view !== 'history' &&
    (view === 'cases'
      ? items.some((r) => r.actions.length > 0)
      : view === 'rests'
        ? batchActions.size > 0 && items.some((r) => actionsOf(r).length > 0)
        : batchActions.size > 0);
  const executableBatchActions = [...batchActions].filter(
    (a) =>
      enabledActions.includes(a) &&
      (!targetActions.includes(a) || eligibleTargets(projects, a, selected).length > 0),
  );
  const incompatibleSelection = selectable && selected.length > 0 && executableBatchActions.length === 0;
  const act = (action: string, rows: Row[]) => {
    const withdrawsDetail =
      view === 'fulltime' && action === 'withdraw' && rows.length === 1 && rows[0].key === detail?.key;
    open({
      action,
      rows,
      target:
        query.project_id ??
        (query.project_ids?.length === 1 ? query.project_ids[0] : undefined),
      onSuccess: withdrawsDetail ? () => setDetail(null) : undefined,
    });
  };
  const retryNotice = async (noticeId: number) => {
    setRetryingNoticeId(noticeId);
    setNoticeFeedback(null);
    try {
      const res = await schedulingApi.retryNotice(noticeId);
      if (res.status === 'PENDING') {
        setNoticeFeedback({ type: 'info', text: '已加入下一次异常日报' });
      } else if (res.status === 'CANCELLED') {
        setNoticeFeedback({ type: 'info', text: '异常已失效，无需补发' });
      } else if (res.error_code === 'DELIVERY_UNCONFIRMED') {
        setNoticeFeedback({ type: 'info', text: label(res.error_code) });
      } else if (res.status === 'SENT') {
        setNoticeFeedback({ type: 'success', text: `通知已补发（累计投递 ${res.attempts} 次，未重复触发业务动作）。` });
      } else {
        setNoticeFeedback({
          type: 'error',
          text: `通知补发失败（累计投递 ${res.attempts} 次${res.error_code ? `，原因：${res.error_code}` : ''}），业务结果保持不变。`,
        });
      }
      state.reload();
    } catch (e) {
      if (e instanceof Error) {
        if ('status' in e && [401, 403, 404].includes(Number(e.status))) onDenied(e);
        setNoticeFeedback({ type: 'error', text: e.message });
      }
    } finally {
      setRetryingNoticeId(null);
    }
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
  const direct = (query.case_id || query.arrangement_id || query.row_key) && items[0];
  const record = detail || direct || null;
  const countUnit = listView ? '人' : '条';
  const emptyText =
    listView && state.data.scope_total === 0 ? '当前范围没有可查看人员' : '暂无符合条件的记录';
  const emptyHint =
    listView && state.data.scope_total === 0
      ? view === 'intern'
        ? '当前暂无处于调休状态的实习生，可切换至「已释放全职」或稍后再查看'
        : view === 'fulltime'
          ? '当前暂无已发布预计释放的全职人员，可稍后再查看'
          : '可调整筛选条件或联系管理员确认项目查看范围'
      : '可调整筛选条件或点击「重置筛选」查看全部记录';
  return (
    <>
      {state.error && (
        <Alert
          className="ps-refresh-banner"
          type="error"
          showIcon
          title={state.error.message}
          description={
            state.loadedAt
              ? `已保留上次成功数据，数据截至 ${formatDateTime(state.loadedAt.toISOString())}`
              : '已保留上次成功数据，请重试。'
          }
          action={<Button size="small" onClick={state.reload}>重试</Button>}
        />
      )}
      {view === 'cases' && state.data.source_sync && (
        state.data.source_sync.failed_project_names?.length ? (() => {
          const failedNames = state.data.source_sync.failed_project_names;
          const collapsible = failedNames.length > 3;
          const visibleNames = collapsible && !failedProjectsExpanded ? failedNames.slice(0, 3) : failedNames;
          const errorLabel = state.data.source_sync.latest_error_code
            ? outputSyncErrorLabel(state.data.source_sync.latest_error_code)
            : '';
          return (
            <Alert
              className="ps-refresh-banner"
              type="warning"
              showIcon
              title={
                <>
                  产出来源最近一次同步失败（{visibleNames.join('、')}
                  {collapsible && !failedProjectsExpanded ? ` 等 ${failedNames.length} 个项目` : ''}）
                  {collapsible && (
                    <Button
                      type="link"
                      size="small"
                      style={{ padding: '0 4px', height: 'auto' }}
                      onClick={() => setFailedProjectsExpanded((value) => !value)}
                    >
                      {failedProjectsExpanded ? '收起' : '展开全部'}
                    </Button>
                  )}
                </>
              }
              description={
                <>
                  已保留上次成功数据
                  {state.data.source_sync.last_success_at
                    ? `，数据截至 ${formatDateTime(state.data.source_sync.last_success_at)}`
                    : '（尚无历史成功同步记录）'}
                  {errorLabel && ` · 失败原因：${errorLabel}`}
                </>
              }
            />
          );
        })() : state.data.source_sync.last_success_at ? (
          <Alert
            className="ps-refresh-banner"
            type="info"
            showIcon
            title={`产出来源数据截至 ${formatDateTime(state.data.source_sync.last_success_at)}`}
          />
        ) : null
      )}
      {noticeFeedback && (
        <Alert
          className="ps-refresh-banner"
          type={noticeFeedback.type}
          showIcon
          closable
          onClose={() => setNoticeFeedback(null)}
          title={noticeFeedback.text}
        />
      )}
      {selectError && <Alert type="error" title={selectError} />}
      <div className="ps-batch">
        <span>
          当前范围 {scopeTotal} {countUnit} · 符合条件 {total} {countUnit}
          {selectable && ` · 已选 ${selected.length} ${listView ? '人' : '项'}`}
        </span>
        {selectable && (
          <>
            <Button size="small" disabled={!total} loading={selecting} onClick={selectAll}>
              全选搜索结果
            </Button>
            {selected.length > 0 && (
              <Button type="link" onClick={() => setSelected([])}>
                清空
              </Button>
            )}
            {[...batchActions].map((a) => {
              const disabled = !executableBatchActions.includes(a);
              const hasTarget = !targetActions.includes(a) || eligibleTargets(projects, a, selected).length > 0;
              return (
                <Tooltip
                  key={a}
                  title={
                    disabled
                      ? batchDisabledTooltip(a, selected, actionsOf, hasDuplicatePerson, hasTarget)
                      : undefined
                  }
                >
                  <span style={{ display: 'inline-block' }}>
                    <Button
                      size="small"
                      disabled={disabled}
                      onClick={() => act(a, selected)}
                    >
                      批量{label(a)}
                    </Button>
                  </span>
                </Tooltip>
              );
            })}
            {incompatibleSelection && (
              <Typography.Text type="warning" role="status" className="ps-batch-hint">
                当前所选对象类型不兼容或无共同可执行动作，请调整选择
              </Typography.Text>
            )}
          </>
        )}
      </div>
      <Table<Row>
        size="small"
        rowKey="key"
        dataSource={items}
        loading={state.loading}
        scroll={{
          x:
            view === 'rests'
              ? 1380
              : view === 'history'
                ? 1360
                : view === 'cases'
                  ? 1120
                  : listView
                    ? 1440
                    : 1040,
        }}
        locale={{
          emptyText: (
            <Empty
              image={Empty.PRESENTED_IMAGE_SIMPLE}
              description={
                <div className="ps-empty-description">
                  <div>{emptyText}</div>
                  <Typography.Text type="secondary" style={{ fontSize: 12 }}>
                    {emptyHint}
                  </Typography.Text>
                </div>
              }
            />
          ),
        }}
        pagination={
          total > 0
            ? {
                current: page,
                pageSize,
                total,
                showSizeChanger: true,
                pageSizeOptions: [10, 20, 50],
                onChange: (nextPage, nextSize) => {
                  if (nextSize !== pageSize) {
                    setPageSize(nextSize);
                    const maxPage = Math.max(1, Math.ceil(total / nextSize));
                    setPage(Math.min(nextPage, maxPage));
                  } else {
                    setPage(nextPage);
                  }
                },
              }
            : false
        }
        rowSelection={
          selectable
            ? {
                preserveSelectedRowKeys: true,
                selectedRowKeys: selected.map((r) => r.key),
                onChange: (keys) => setSelected((prev) => mergePageSelection(prev, items, keys)),
                getCheckboxProps: (r) => ({ disabled: !r.actions.length }),
              }
            : undefined
        }
        columns={[
          ...personColumns,
          {
            title: '操作',
            width: 200,
            fixed: 'right',
            render: (_, r) => (
              <Space wrap size={0}>
                <Button type="link" onClick={() => setDetail(r)}>
                  详情
                </Button>
                {view === 'cases' && !!r.pending_request_ids?.length && (
                  <Button
                    type="link"
                    onClick={() =>
                      navigate(
                        `/project-people?view=requests&arrangement_id=${r.pending_request_ids![0]}&project_id=${r.project_id}`,
                      )
                    }
                  >
                    查看申请进度
                  </Button>
                )}
                {actionsOf(r).map((a) =>
                  a === 'retry_notice' && r.notice_id ? (
                    <Button
                      type="link"
                      key={a}
                      loading={retryingNoticeId === r.notice_id}
                      onClick={() => void retryNotice(r.notice_id!)}
                    >
                      {label(a)}
                    </Button>
                  ) : (
                    <Button type="link" key={a} onClick={() => act(a, [r])}>
                      {label(a)}
                    </Button>
                  ),
                )}
              </Space>
            ),
          },
        ]}
      />
      {view === 'requests' && (
        <Alert
          type="info"
          title="跨 PM 的长期、短期使用均需原 PM 或其项目 PA 审批。短期使用到期不会自动结束，须由借入 PM 或其项目 PA 归还；归还前不能再安排此人。"
        />
      )}
      {view === 'history' && (
        <Alert
          className="ps-history-note"
          type="info"
          title="页面「本人投递」状态仅代表站内投递记录，不等同生产飞书真实送达；点击「补发通知」仅重发通知，不重复执行换项、调休或恢复等业务动作。"
        />
      )}
      {record && (
        <Drawer
          open
          title={record.case_parts?.length ? '核实详情' : '安排详情'}
          size={record.kind === 'CASE' || record.case_parts?.length ? 'min(960px, 100vw)' : 'min(720px, 100vw)'}
          onClose={() => {
            setDetail(null);
            // 深链进入时关闭详情回到对应页签的列表。
            if (direct) navigate(window.location.pathname + (view !== 'roster' ? `?view=${view}` : ''));
          }}
        >
          <SchedulingDetail
            key={record.key}
            revision={revision}
            query={query}
            rowKey={record.key}
            navigate={navigate}
            canReadPerson={canReadPerson}
            act={act}
            onRetryNotice={retryNotice}
            retryingNoticeId={retryingNoticeId}
            onDenied={onDenied}
          />
        </Drawer>
      )}
    </>
  );
}
