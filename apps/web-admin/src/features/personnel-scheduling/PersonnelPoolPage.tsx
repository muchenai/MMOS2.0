import { useEffect } from 'react';
import { Tabs } from 'antd';
import { PageState } from '@mmos/ui';
import { useUrlSyncedPersistedState } from '../../shared/navigation/usePersistedState';
import { PersonnelLists } from './PersonnelLists';
import { useLocationSearch, useSchedulingWorkspace } from './useSchedulingWorkspace';
import { WorkspaceFrame } from './WorkspaceFrame';

type Navigate = (path: string, options?: { replace?: boolean }) => void;
type Props = { navigate: Navigate; canReadPerson?: boolean };
type PoolView = 'intern' | 'fulltime';
const recordViews = ['requests', 'rests', 'cases', 'history'];

/** 记录页签只在在项人员中提供；旧通知和书签里的记录深链转到对应页签。 */
function recordRedirect(search: string) {
  const params = new URLSearchParams(search);
  if (Number(params.get('arrangement_id'))) {
    // 可用人员中的安排深链原本都打开调休记录（产出核实深链除外）。
    if (params.get('view') !== 'cases') params.set('view', 'rests');
  } else if (!Number(params.get('case_id')) && !recordViews.includes(params.get('view') ?? '')) {
    return null;
  }
  return `/project-people?${params}`;
}

function PoolRedirect({ to, navigate }: { to: string; navigate: Navigate }) {
  useEffect(() => {
    navigate(to + window.location.hash, { replace: true });
  }, [to, navigate]);
  return <PageState state="loading" />;
}

const POOL_OWNED_PARAMS = ['view'] as const;

function readPoolView(params: URLSearchParams): PoolView {
  return params.get('view') === 'fulltime' ? 'fulltime' : 'intern';
}

function writePoolView(value: PoolView, params: URLSearchParams): void {
  if (value === 'fulltime') params.set('view', 'fulltime');
}

function normalizePoolView(raw: unknown): PoolView {
  return raw === 'fulltime' ? 'fulltime' : 'intern';
}

/** 可用人员：只有人员池，分调休实习生和已释放全职两类。 */
export default function PersonnelPoolPage(props: Props) {
  const search = useLocationSearch();
  const to = recordRedirect(search);
  if (to) return <PoolRedirect to={to} navigate={props.navigate} />;
  return <PersonnelPool {...props} search={search} />;
}

function PersonnelPool({ navigate, canReadPerson = false, search }: Props & { search: string }) {
  const params = new URLSearchParams(search);
  const projectId = Number(params.get('project_id')) || undefined;
  const [view, setView] = useUrlSyncedPersistedState<PoolView>({
    slotKey: 'scheduling.pool.view',
    defaultValue: 'intern',
    ownedParams: POOL_OWNED_PARAMS,
    readFromUrl: readPoolView,
    writeToUrl: writePoolView,
    normalize: normalizePoolView,
  });
  const ws = useSchedulingWorkspace(navigate);
  return (
    <WorkspaceFrame ws={ws}>
      <Tabs
        activeKey={view}
        onChange={(v) => {
          setView(v === 'fulltime' ? 'fulltime' : 'intern');
          ws.setOperation(null);
        }}
        items={[
          { key: 'intern', label: '调休实习生' },
          { key: 'fulltime', label: '已释放全职' },
        ]}
      />
      <PersonnelLists
        key={`${view}:${projectId ?? ''}:${ws.permissionsRevision}`}
        workspaceReady={!!ws.state.data}
        revision={ws.revision}
        view={view}
        projects={ws.projects}
        navigate={ws.go}
        open={ws.setOperation}
        onDenied={ws.deny}
        initialProject={projectId}
        canReadPerson={canReadPerson}
      />
    </WorkspaceFrame>
  );
}
