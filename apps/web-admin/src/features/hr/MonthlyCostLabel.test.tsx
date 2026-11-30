import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, expect, it, vi } from 'vitest';
import { MonthlyCostLabel } from './MonthlyCostLabel';

const { put } = vi.hoisted(() => ({ put: vi.fn() }));
vi.mock('../../shared/api/client', () => ({ erpApi: { PUT: put } }));

const record = { month: '2026-12-01', label: '', version: 2, delivery_line: '方言交付线', pending: true, source: 'FEISHU' as const };
beforeEach(() => put.mockReset());

it('edits a pending monthly label using the version displayed to the operator', async () => {
  const reload = vi.fn();
  put.mockResolvedValue({ data: { ...record, label: 'QA', pending: false, version: 3 }, response: new Response() });
  render(<MonthlyCostLabel personId={8} record={record} options={['QA', 'L3']} editable reload={reload} deny={vi.fn()} />);
  fireEvent.click(screen.getByRole('button', { name: '补填' }));
  fireEvent.mouseDown(screen.getByRole('combobox', { name: '选择成本标签' }));
  fireEvent.click(await screen.findByRole('option', { name: 'QA' }));
  fireEvent.click(screen.getByRole('button', { name: /保\s*存/ }));
  await waitFor(() => expect(reload).toHaveBeenCalledOnce());
  expect(put).toHaveBeenCalledWith('/api/v1/hr/people/{person_id}/monthly-cost-label', {
    params: { path: { person_id: 8 } }, body: { month: '2026-12-01', expected_version: 2, label: 'QA' },
  });
});

it('shows the saved value without offering a write outside the maintenance scope', () => {
  render(<MonthlyCostLabel personId={8} record={{ ...record, label: 'QA', pending: false }} options={[]} editable={false} reload={vi.fn()} deny={vi.fn()} />);
  expect(screen.getByText('QA')).toBeVisible();
  expect(screen.queryByRole('button')).toBeNull();
});
