import { useCallback, useEffect, useState, useSyncExternalStore } from 'react';
import { Alert, Card, Tabs } from 'antd';
import { useResource } from '../projects/useResource';
import { ResourceState } from '../projects/ResourceState';
import { PERMISSIONS_CHANGED_EVENT } from '../projects/permissions';
import { refreshTodos } from '../todos/api';
import { PersonnelLists } from './PersonnelLists';
import { SchedulingActionModal, type Operation } from './SchedulingActionModal';
import { schedulingApi, type Outcome, type Row, type View } from './api';
import { label } from './labels';
import './personnel-scheduling.css';

function subscribe(fn: () => void) {
  window.addEventListener('popstate', fn);
  return () => window.removeEventListener('popstate', fn);
}
const currentSearch = () => window.location.search;
type Props = { pool: boolean; navigate: (path: string) => void; canReadPerson?: boolean };
export default function PersonnelSchedulingPage(props: Props) {
  const search = useSyncExternalStore(subscribe, currentSearch);
  return <Workspace key={String(props.pool) + search} {...props} search={search} />;
}
function Workspace({ pool, navigate, canReadPerson = false, search }: Props & { search: string }) {
  const params = new URLSearchParams(search);
  const arrangementId = Number(params.get('arrangement_id')) || undefined,
    caseId = Number(params.get('case_id')) || undefined;
  const listView = pool ? 'intern' : 'roster';
  const [view, setView] = useState<View>(
    caseId || params.get('view') === 'cases'
      ? 'cases'
      : arrangementId
        ? pool
          ? 'rests'
          : 'requests'
        : params.get('view') === 'requests'
          ? 'requests'
          : listView,
  );
  const [operation, setOperation] = useState<Operation | null>(null),
    [outcomes, setOutcomes] = useState<{ name: string; result: Outcome }[]>([]);
  const [revision, setRevision] = useState(0);
  const [permissionsRevision, setPermissionsRevision] = useState(0);
  const state = useResource(
    useCallback((signal) => schedulingApi.workspace(signal), []),
    { refreshOnPermissionsChanged: true, preserveDataOnReload: true },
  );
  useEffect(() => {
    const clear = () => {
      setOperation(null);
      setOutcomes([]);
      setPermissionsRevision((n) => n + 1);
    };
    window.addEventListener(PERMISSIONS_CHANGED_EVENT, clear);
    return () => window.removeEventListener(PERMISSIONS_CHANGED_EVENT, clear);
  }, []);
  const deny = (error: Error) => {
    setOperation(null);
    setOutcomes([]);
    state.deny(error);
  };
  const saved = (results: Outcome[], rows: Row[]) => {
    setOperation(null);
    setOutcomes(
      results.map((r) => ({
        result: r,
        name:
          r.error_code === 'FORBIDDEN'
            ? '权限已变更'
            : (rows.find((row) => row.person_id === r.person_id)?.name ?? String(r.person_id)),
      })),
    );
    setRevision((n) => n + 1);
    state.reload();
    refreshTodos();
  };
  if (state.error) return <ResourceState error={state.error} reload={state.reload} />;
  const { projects = [], fulltime, interns, confirm, reviews } = state.data ?? {};
  const go = (path: string) => {
    navigate(path);
    if (window.location.pathname === path.split('?')[0]) window.dispatchEvent(new PopStateEvent('popstate'));
  };
  const changeView = (v: View) => {
    setView(v);
    setOperation(null);
    if (caseId || arrangementId)
      go(window.location.pathname + (v === 'cases' || v === 'requests' ? `?view=${v}` : ''));
  };
  return (
    <>
    {!state.data && <ResourceState reload={state.reload} />}
    <section className="ps-workspace" hidden={!state.data}>
      <header>
        <div className="ps-context">项目 · 人员安排</div>
        <h1>{pool ? '待分配人员' : '在项人员'}</h1>
        <p>预释放、正式换项、临时借调与实习生调休</p>
      </header>
      {state.data && !state.data.can_handle_assigned && !projects.some((p) => p.actions.length) && (
        <Alert type="info" title="当前身份只读，可查看授权范围内的人员与安排。" />
      )}
      <div className="ps-stats">
        {[
          ['公开可用全职', fulltime],
          ['调休中实习生', interns],
          ['待确认申请', confirm],
          ['待补办 / 待核实', reviews],
        ].map(([title, n]) => (
          <Card size="small" key={title}>
            <span>{title}</span>
            <strong>{n}</strong>
          </Card>
        ))}
      </div>
      {!!outcomes.length && (
        <Alert
          type={outcomes.some((r) => r.result.status !== 'SUCCEEDED') ? 'warning' : 'success'}
          title="逐人办理结果"
          closable
          onClose={() => setOutcomes([])}
          description={
            <ul>
              {outcomes.map(({ name, result: r }) => (
                <li key={r.person_id}>
                  {name} · {label(r.status)}
                  {r.error_code && ` · ${label(r.error_code)}`}
                </li>
              ))}
            </ul>
          }
        />
      )}
      <Tabs
        activeKey={view === 'fulltime' ? listView : view}
        onChange={(v) => changeView(v as View)}
        items={[
          { key: listView, label: pool ? '待分配列表' : '在项人员' },
          { key: 'requests', label: '换项 / 借调申请' },
          { key: 'rests', label: '调休记录' },
          { key: 'cases', label: reviews ? '产出核实与补办 · 待处理' : '产出核实与补办' },
          { key: 'history', label: '通知与日志' },
        ]}
      />
      <PersonnelLists
        key={`${view}:${permissionsRevision}`}
        workspaceReady={!!state.data}
        revision={revision}
        view={view}
        setView={changeView}
        projects={projects}
        navigate={go}
        pool={pool}
        open={setOperation}
        onDenied={deny}
        initialProject={Number(params.get('project_id')) || undefined}
        arrangementId={arrangementId}
        caseId={caseId}
        canReadPerson={canReadPerson}
      />
      {operation && (
        <SchedulingActionModal
          projects={projects}
          operation={operation}
          close={() => setOperation(null)}
          saved={saved}
          deny={deny}
        />
      )}
    </section>
    </>
  );
}
