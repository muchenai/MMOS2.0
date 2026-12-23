import { expect, it } from 'vitest';
import { displayActions, eligibleTargets } from './access';
import type { Project, Row } from './api';

const target: Project = {
  id: 2,
  name: '目标',
  pm_id: 8,
  pm_name: 'PM',
  actions: ['request', 'change', 'extract'],
  eligible_target: true,
  current: true,
};
const member: Pick<Row, 'kind' | 'project_id' | 'manager_id'> = {
  kind: 'PERSON',
  project_id: 1,
  manager_id: 7,
};
function eligibleTarget(project: Project, action: string, rows: (typeof member)[]) {
  return eligibleTargets([project], action, rows).length > 0;
}

it('修改调配时须有当前安排项目的修改权，且新目标归同一位现任经理', () => {
  const row = { ...member, kind: 'TRANSFER' };
  const current = { ...target, id: row.project_id };
  const former = { ...target, id: 3, pm_id: row.manager_id };
  expect(eligibleTargets([current, target, former], 'edit_transfer', [row])).toEqual([current, target]);
  expect(eligibleTargets([former], 'edit_transfer', [row])).toEqual([]);
  expect(eligibleTargets([{ ...current, actions: [] }, target, former], 'edit_transfer', [row])).toEqual([]);
});

it('按钮与拖动共用目标校验，同 PM 内部调配及跨 PM 公开资源分别校验', () => {
  expect(eligibleTarget(target, 'transfer', [member])).toBe(false);
  expect(eligibleTarget({ ...target, pm_id: 7 }, 'transfer', [member])).toBe(true);
  expect(eligibleTarget(target, 'loan', [{ ...member, kind: 'RELEASE' }])).toBe(true);
  expect(eligibleTarget({ ...target, pm_id: 7 }, 'loan', [{ ...member, kind: 'RELEASE' }])).toBe(false);
  expect(eligibleTarget({ ...target, actions: [] }, 'claim', [member])).toBe(false);
  expect(eligibleTarget({ ...target, eligible_target: false }, 'claim', [member])).toBe(false);
});

it('发起调配只能选择对跨 PM 预计释放人员有申请权的目标项目', () => {
  const release = { ...member, kind: 'RELEASE' };
  expect(eligibleTarget(target, 'pick', [release])).toBe(true);
  expect(eligibleTarget({ ...target, pm_id: 7 }, 'pick', [release])).toBe(false);
  expect(eligibleTarget({ ...target, id: 1 }, 'pick', [release])).toBe(false);
  expect(eligibleTarget({ ...target, actions: ['extract'] }, 'pick', [release])).toBe(false);
});

it('全职池把长期、短期合并为一个入口，其他视图保持原动作', () => {
  expect(displayActions(['transfer', 'loan', 'withdraw'], 'fulltime')).toEqual(['pick', 'withdraw']);
  expect(displayActions(['loan'], 'fulltime')).toEqual(['pick']);
  expect(displayActions(['withdraw'], 'fulltime')).toEqual(['withdraw']);
  expect(displayActions(['transfer', 'publish'], 'roster')).toEqual(['transfer', 'publish']);
  expect(displayActions(['claim'], 'intern')).toEqual(['claim']);
});

it('预计调休领用只能选择跨 PM 且有申请或提取权的有效目标项目', () => {
  const plannedLeave = { ...member, kind: 'LEAVE' };
  expect(eligibleTarget(target, 'borrow_rest', [plannedLeave])).toBe(true);
  expect(eligibleTarget({ ...target, actions: ['extract'] }, 'borrow_rest', [plannedLeave])).toBe(true);
  expect(eligibleTarget({ ...target, pm_id: 7 }, 'borrow_rest', [plannedLeave])).toBe(false);
  expect(eligibleTarget({ ...target, id: 1 }, 'borrow_rest', [plannedLeave])).toBe(false);
  expect(eligibleTarget({ ...target, actions: ['release'] }, 'borrow_rest', [plannedLeave])).toBe(false);
});
