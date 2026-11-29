import { fireEvent, render, screen } from '@testing-library/react';
import { expect, it, vi } from 'vitest';
import { schedulingApi } from '../personnel-scheduling/api';
import { SchedulingTodoLinks } from './SchedulingTodoLinks';

vi.mock('../personnel-scheduling/api', () => ({ schedulingApi: { counts: vi.fn() } }));

it('人员待办计数跳到与计数口径一致的申请记录筛选', async () => {
  vi.mocked(schedulingApi.counts).mockResolvedValue({ confirm: 2, backfill: 1, coordination: 0, returns: 3 });
  const navigate = vi.fn();
  render(<SchedulingTodoLinks navigate={navigate} />);
  fireEvent.click(await screen.findByRole('button', { name: '人员调配待确认（2）' }));
  fireEvent.click(screen.getByRole('button', { name: '实际用人待补办（1）' }));
  fireEvent.click(screen.getByRole('button', { name: '短期使用待归还（3）' }));
  expect(navigate.mock.calls.map(([path]) => path)).toEqual([
    '/project-people?view=requests&todo=confirm',
    '/project-people?view=cases',
    '/project-people?view=requests&todo=return',
  ]);
});
