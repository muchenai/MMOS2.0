import { useCallback, useEffect, useState, useSyncExternalStore } from 'react';
import { useResource } from '../projects/useResource';
import { PERMISSIONS_CHANGED_EVENT } from '../projects/permissions';
import { refreshTodos } from '../todos/api';
import type { Operation } from './SchedulingActionModal';
import { schedulingApi, type Outcome, type Row } from './api';

function subscribe(fn: () => void) {
  window.addEventListener('popstate', fn);
  return () => window.removeEventListener('popstate', fn);
}
const currentSearch = () => window.location.search;
/** 当前地址的查询串；页面按它重新挂载，使深链参数总是生效。 */
export const useLocationSearch = () => useSyncExternalStore(subscribe, currentSearch);

/** 在项人员和待分配人员共用的工作区状态：项目授权、办理弹窗与逐人结果。 */
export function useSchedulingWorkspace(navigate: (path: string) => void) {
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
  const go = (path: string) => {
    navigate(path);
    if (window.location.pathname === path.split('?')[0]) window.dispatchEvent(new PopStateEvent('popstate'));
  };
  const { projects = [], reviews } = state.data ?? {};
  return {
    state,
    projects,
    reviews,
    operation,
    setOperation,
    outcomes,
    setOutcomes,
    revision,
    permissionsRevision,
    deny,
    saved,
    go,
  };
}
export type SchedulingWorkspace = ReturnType<typeof useSchedulingWorkspace>;
