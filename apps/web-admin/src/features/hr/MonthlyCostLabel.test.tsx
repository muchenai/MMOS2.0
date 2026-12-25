import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, expect, it, vi } from 'vitest';
import { MonthlyCostLabel } from './MonthlyCostLabel';

const { get, put } = vi.hoisted(() => ({ get: vi.fn(), put: vi.fn() }));
vi.mock('../../shared/api/client', () => ({ erpApi: { GET: get, PUT: put } }));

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

it('loads the effective label for the chosen month before saving that month and version', async () => {
  get.mockResolvedValue({ data: { ...record, month: '2027-02-01', label: 'L3', version: 9 }, response: new Response() });
  put.mockResolvedValue({ data: { ...record, month: '2027-02-01', label: 'QA', version: 10 }, response: new Response() });
  render(<MonthlyCostLabel personId={8} record={record} options={['QA', 'L3']} editable reload={vi.fn()} deny={vi.fn()} />);
  fireEvent.click(screen.getByRole('button', { name: '补填' }));
  const monthInput = screen.getByLabelText('生效月份');
  fireEvent.mouseDown(monthInput);
  fireEvent.change(monthInput, { target: { value: '2027-02' } });
  fireEvent.keyDown(monthInput, { key: 'Enter', code: 'Enter' });
  fireEvent.blur(monthInput);
  await waitFor(() => expect(get).toHaveBeenCalledWith('/api/v1/hr/people/{person_id}/monthly-cost-label',
    expect.objectContaining({ params: { path: { person_id: 8 }, query: { month: '2027-02-01' } } })));
  fireEvent.mouseDown(screen.getByRole('combobox', { name: '选择成本标签' }));
  fireEvent.click(await screen.findByRole('option', { name: 'QA' }));
  fireEvent.click(screen.getByRole('button', { name: /保\s*存/ }));
  await waitFor(() => expect(put).toHaveBeenCalledWith('/api/v1/hr/people/{person_id}/monthly-cost-label', {
    params: { path: { person_id: 8 } }, body: { month: '2027-02-01', expected_version: 9, label: 'QA' },
  }));
});
