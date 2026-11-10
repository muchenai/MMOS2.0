import { render, screen, within } from '@testing-library/react';
import { beforeEach, expect, it, vi } from 'vitest';
import { ReceiptList, ReceivableList } from './FinanceLedgers';
import { ProjectFinancialRead } from '../../shared/finance/ProjectFinancialRead';
import type { FieldAccessMap } from '../../shared/finance/fieldAccess';

const { get } = vi.hoisted(() => ({ get: vi.fn() }));
vi.mock('../../shared/api/client', () => ({ erpApi: { GET: get } }));
const full = { read: 'full' as const, editable: false, exportable: false };
const hidden = { ...full, read: 'hidden' as const };
beforeEach(() => { vi.clearAllMocks(); window.history.replaceState(null, '', '/'); });
it.each(['full', 'hidden', 'missing'] as const)('uses receipt-specific %s decisions and the cash amount association alias', async mode => {
  const field_access: FieldAccessMap = mode === 'missing' ? {} : Object.fromEntries(['reference', 'source_kind', 'received_on', 'cash_amount'].map(key => [key, mode === 'full' ? full : hidden]));
  get.mockResolvedValue({ data: { count: 1, items: [{ id: 1, reference: 'R-1', source_kind: 'INTERNAL_TRANSFER', received_on: '2026-11-01', cash_entry_id: 17, field_access }] }, response: new Response() });
  render(<ReceiptList canRecord={false} projectId={undefined} />);
  const table = await screen.findByRole('table');
  if (mode === 'full') for (const value of ['R-1', '历史内部转预收', '2026-11-01', '#17']) expect(within(table).getByText(value)).toBeVisible();
  else {
    for (const value of ['R-1', '银行到账', '历史独立记录', '历史内部转预收', '2026-11-01', '#17']) expect(within(table).queryByText(value)).not.toBeInTheDocument();
    expect(within(table).getAllByText('无权限').length).toBeGreaterThanOrEqual(4);
  }
});
it.each(['full', 'hidden', 'missing'] as const)('uses receivable-specific %s decisions', async mode => {
  get.mockResolvedValue({ data: { count: 1, items: [{ id: 1, overdue_amount: '25.00', is_overdue: true, field_access: mode === 'missing' ? {} : { overdue_amount: mode === 'full' ? full : hidden, is_overdue: hidden } }] }, response: new Response() });
  render(<ReceivableList />);
  const table = await screen.findByRole('table');
  if (mode === 'full') expect(within(table).getByText('25.00')).toBeVisible();
  else { expect(within(table).queryByText('25.00')).not.toBeInTheDocument(); expect(within(table).getAllByText('无权限').length).toBeGreaterThanOrEqual(8); }
});
it('retains receipt facts from the dedicated project response without finance metadata', async () => {
  get.mockResolvedValue({ data: { count: 1, items: [{ id: 1, reference: 'R-project', source_kind: 'INTERNAL_TRANSFER', received_on: '2026-11-01', cash_entry_id: null }] }, response: new Response() });
  render(<ProjectFinancialRead><ReceiptList canRecord={false} projectId={4} /></ProjectFinancialRead>);
  expect(await screen.findByText('R-project')).toBeVisible();
  expect(screen.getByText('历史内部转预收')).toBeVisible();
  expect(get).toHaveBeenCalledWith('/api/v1/annotation-projects/projects/{project_id}/settlement/receipts', expect.objectContaining({ params: expect.objectContaining({ path: { project_id: 4 } }) }));
});
it('does not apply a surrounding project provider to the financial receipt endpoint', async () => {
  get.mockResolvedValue({ data: { count: 1, items: [{ id: 1, reference: null, source_kind: null, cash_entry_id: null, field_access: {} }] }, response: new Response() });
  render(<ProjectFinancialRead><ReceiptList canRecord={false} /></ProjectFinancialRead>);
  const table = await screen.findByRole('table');
  expect(within(table).queryByText('银行到账')).not.toBeInTheDocument();
  expect(within(table).queryByText('历史独立记录')).not.toBeInTheDocument();
});
