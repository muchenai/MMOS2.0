import type { Capabilities } from '../projects/api';
import { hasBusinessAccess } from '../projects/permissions';
import type { Project, Row } from './api';

export const canReadScheduling = (capabilities: Capabilities) =>
  hasBusinessAccess(capabilities, 'annotation.read_personnel_schedule');

export const targetActions = ['transfer', 'loan', 'claim', 'borrow_rest', 'edit_transfer', 'pick'];
/** 长期使用对应 transfer（管理 PM 变更），短期使用对应 loan（管理 PM 不变）。 */
export const usageActions = ['transfer', 'loan'];

/** 全职池共用“发起调配”入口，在弹窗内选择长期或短期使用。 */
export function displayActions(actions: string[], view: string) {
  if (view !== 'fulltime' || !actions.some((a) => usageActions.includes(a))) return actions;
  return ['pick', ...actions.filter((a) => !usageActions.includes(a))];
}

export function eligibleTargets(
  projects: Project[],
  action: string,
  rows: Pick<Row, 'kind' | 'project_id' | 'manager_id'>[],
) {
  if (action === 'borrow_rest') {
    return projects
      .filter(
        (p) =>
          p.eligible_target &&
          (p.actions.includes('request') || p.actions.includes('extract')),
      )
      .filter((project) =>
        rows.every(
          (row) => row.project_id !== project.id && row.manager_id !== project.pm_id,
        ),
      );
  }
  const grant = action === 'claim' ? 'extract' : action === 'edit_transfer' ? 'change' : 'request';
  const authorized = projects.filter((p) => p.actions.includes(grant));
  const targets = authorized.filter((p) => p.eligible_target);
  if (action === 'claim') return targets;
  if (action === 'edit_transfer') {
    // 改派后安排仍保留原经理，修改时以当前项目的办理权限和负责人为准。
    const managers = new Map(authorized.map((p) => [p.id, p.pm_id]));
    return targets.filter((p) => p.pm_id && rows.every((row) => managers.get(row.project_id) === p.pm_id));
  }
  return targets.filter((project) =>
    rows.every(
      (row) =>
        row.project_id !== project.id &&
        (row.kind === 'RELEASE' ? row.manager_id !== project.pm_id : row.manager_id === project.pm_id),
    ),
  );
}
