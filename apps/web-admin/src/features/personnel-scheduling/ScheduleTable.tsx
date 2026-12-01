import { useCallback, useEffect, useRef, useState } from 'react';
import { Alert, Button, Drawer, Space, Table, Typography } from 'antd';
import { HolderOutlined } from '@ant-design/icons';
import type { TableColumnsType } from 'antd';
import { ResourceState } from '../projects/ResourceState';
import { useResource } from '../projects/useResource';
import { schedulingApi, type Project, type Query, type Row } from './api';
import { mergePageSelection } from './selection';
import { label } from './labels';
import type { Operation } from './SchedulingActionModal';
import { displayActions, eligibleTarget, targetActions } from './access';
import { personnelColumn, renderPersonnelIdentity } from './SchedulingRequests';
import { SchedulingDetail } from './SchedulingDetail';
import { batchGrants, dragActions, viewColumns } from './viewConfig';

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
  projects: Project[];
  open: (op: Operation) => void;
  navigate: (url: string) => void;
  canReadPerson: boolean;
  onDenied: (e: Error) => void;
  setDrag: (r: Row[]) => void;
  setManagers: (managers: { id: number; name: string }[]) => void;
};

/** 分页和详情抽屉跨办理结果刷新保留；列表本身随 revision 重新加载。 */
export function ScheduleTable(props: ScheduleTableProps) {
  const [page, setPage] = useState(1);
  const [detail, setDetail] = useState<Row | null>(null);
  return (
    <ListResults key={props.revision} {...props} page={page} setPage={setPage} detail={detail} setDetail={setDetail} />
  );
}

function ListResults({
  query,
  setDrag,
  open,
  navigate,
  canReadPerson,
  onDenied,
  projects,
  setManagers,
  page,
  setPage,
  detail,
  setDetail,
  workspaceReady,
}: ScheduleTableProps & {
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
  const actionsOf = (row: Row) => displayActions(row.actions, view);
  const writable = projects.some((p) => p.actions.length) || items.some((r) => r.actions.length);
  const dragAction = dragActions[view];
  const canDrag = (row: Row) =>
    !!dragAction && actionsOf(row).includes(dragAction) && projects.some((p) => eligibleTarget(p, dragAction, [row]));
  const columns = viewColumns[view];
  const personColumns: TableColumnsType<Row> = dragAction
    ? [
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
        ...columns.slice(1),
      ]
    : columns;
  const enabledActions =
    selected.length && new Set(selected.map((r) => r.person_id)).size === selected.length
      ? actionsOf(selected[0]).filter(
          (a) => selected.every((r) => actionsOf(r).includes(a)) && (selected.length === 1 || a !== 'backfill'),
        )
      : [];
  const loadedActions = new Set([...items, ...selected].flatMap(actionsOf));
  loadedActions.delete('backfill');
  const persistentActions = Object.entries(batchGrants[view] ?? {})
    .filter(([action, grant]) => loadedActions.has(action) || projects.some((p) => p.actions.includes(grant)))
    .map(([action]) => action);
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
                disabled={
                  !enabledActions.includes(a) ||
                  (targetActions.includes(a) && !projects.some((p) => eligibleTarget(p, a, selected)))
                }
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
        onRow={(r) =>
          canDrag(r)
            ? {
                draggable: true,
                onDragStart: (e) => {
                  e.dataTransfer.setData('text/plain', queryKey);
                  setDrag(selected.some((s) => s.key === r.key) ? selected : [r]);
                },
                onDragEnd: () => setDrag([]),
              }
            : {}
        }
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
                {actionsOf(r).map((a) => (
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
          title="跨 PM 的长期、短期使用均需原 PM 或其项目 PA 审批。短期使用到期不会自动结束，须由借入 PM 或其项目 PA 归还；归还前不能再安排此人。"
        />
      )}
      {record && (
        <Drawer
          open
          title="安排详情"
          onClose={() => {
            setDetail(null);
            // 深链进入时关闭详情回到对应页签的列表。
            if (direct) navigate(window.location.pathname + (view !== 'roster' ? `?view=${view}` : ''));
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
