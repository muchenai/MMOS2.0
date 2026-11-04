import { fireEvent, render, screen } from '@testing-library/react';
import { expect, it, vi } from 'vitest';
import { PositionCostBatchRows } from './PositionCostBatchRows';
it('lets one month choose a different mode and invalidates its parent preview', () => {
  const changed = vi.fn();
  render(<PositionCostBatchRows commands={[{ position_id: 1, month: '2026-10', operation: 'CREATE', expected_version: 0, mode: 'FORWARD', daily_cost: '10' }, { position_id: 1, month: '2026-11', operation: 'CREATE', expected_version: 0, mode: 'FORWARD', daily_cost: '10' }]} disabled={false} onChange={changed} />);
  fireEvent.change(screen.getByLabelText('岗位1 2026-11 调整方式'), { target: { value: 'MONTH_ONLY' } });
  expect(changed).toHaveBeenCalledWith(1, expect.objectContaining({ mode: 'MONTH_ONLY' }));
});
