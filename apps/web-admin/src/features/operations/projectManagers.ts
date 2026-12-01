import type { Schema } from '../projects/api';

export type ChartProject = Pick<Schema['OperatingProject'], 'id' | 'name' | 'code' | 'group_id' | 'managers' | 'pm_id' | 'pm_name'>;

export function managersOf(project: ChartProject): Schema['OperatingPeriodManager'][] {
  return project.managers ?? (project.pm_id == null ? [] : [{ id: project.pm_id, name: project.pm_name }]);
}

export function managerOptions(projects: ChartProject[]) {
  const names = new Map<number, string>();
  for (const project of projects) {
    for (const manager of managersOf(project)) names.set(manager.id, manager.name);
  }
  return Array.from(names, ([value, label]) => ({ value, label }));
}
