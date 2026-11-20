import { expect, it } from 'vitest';
import { eligibleTarget } from './access';
import type { Project, Row } from './api';

const target: Project = {
  id: 2,
  name: '目标',
  pm_id: 8,
  pm_name: 'PM',
  actions: ['request', 'change', 'extract'],
  eligible_target: true,
};
const member: Pick<Row, 'kind' | 'project_id' | 'manager_id'> = {
  kind: 'PERSON',
  project_id: 1,
  manager_id: 7,
};
it('按钮与拖动共用目标校验，同 PM 内部调配及跨 PM 公开资源分别校验', () => {
  expect(eligibleTarget(target, 'transfer', [member])).toBe(false);
  expect(eligibleTarget({ ...target, pm_id: 7 }, 'transfer', [member])).toBe(true);
  expect(eligibleTarget(target, 'loan', [{ ...member, kind: 'RELEASE' }])).toBe(true);
  expect(eligibleTarget({ ...target, pm_id: 7 }, 'loan', [{ ...member, kind: 'RELEASE' }])).toBe(false);
  expect(eligibleTarget({ ...target, actions: [] }, 'claim', [member])).toBe(false);
  expect(eligibleTarget({ ...target, eligible_target: false }, 'claim', [member])).toBe(false);
});
