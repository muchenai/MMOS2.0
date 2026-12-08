import { fireEvent, render, screen } from '@testing-library/react';
import { expect, it, vi } from 'vitest';
import { PositionCostBatchRows } from './PositionCostBatchRows';
it('lets one month choose a different mode and invalidates its parent preview', async () => {
  const changed = vi.fn();
  render(<PositionCostBatchRows commands={[{ position_id: 1, month: '2026-10', operation: 'CREATE', expected_version: 0, mode: 'FORWARD', daily_cost: '10' }, { position_id: 1, month: '2026-11', operation: 'CREATE', expected_version: 0, mode: 'FORWARD', daily_cost: '10' }]} disabled={false} onChange={changed} />);
  fireEvent.mouseDown(screen.getByRole('combobox', { name: '岗位1 2026-11 调整方式' }));
  fireEvent.click(await screen.findByText('仅调整某个月', { selector: '.ant-select-item-option-content' }));
  expect(changed).toHaveBeenCalledWith(1, expect.objectContaining({ mode: 'MONTH_ONLY' }));
});
