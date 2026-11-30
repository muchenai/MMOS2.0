import type { Capabilities } from '../projects/api';
import { hasBusinessAccess } from '../projects/permissions';
import type { Project, Row } from './api';

export const canReadScheduling = (capabilities: Capabilities) =>
  hasBusinessAccess(capabilities, 'annotation.read_personnel_schedule');

export const targetActions = ['transfer', 'loan', 'claim', 'edit_transfer', 'pick'];
/** 长期使用对应 transfer（管理 PM 变更），短期使用对应 loan（管理 PM 不变）。 */
export const usageActions = ['transfer', 'loan'];

/** 全职池把长期、短期两个入口合并为“提到我的项目”，在弹窗内选择使用方式。 */
export function displayActions(actions: string[], view: string) {
  if (view !== 'fulltime' || !actions.some((a) => usageActions.includes(a))) return actions;
  return ['pick', ...actions.filter((a) => !usageActions.includes(a))];
}

export function eligibleTarget(
  project: Project,
  action: string,
  rows: Pick<Row, 'kind' | 'project_id' | 'manager_id'>[],
) {
  const grant = action === 'claim' ? 'extract' : action === 'edit_transfer' ? 'change' : 'request';
  if (!project.eligible_target || !project.actions.includes(grant)) return false;
  if (action === 'claim') return true;
  if (action === 'edit_transfer') return rows.every((row) => row.manager_id === project.pm_id);
  return rows.every(
    (row) =>
      row.project_id !== project.id &&
      (row.kind === 'RELEASE' ? row.manager_id !== project.pm_id : row.manager_id === project.pm_id),
  );
}
