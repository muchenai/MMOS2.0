import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { beforeEach, expect, it, vi } from 'vitest';
import { AppProviders } from '../../app/AppProviders';
import { fullFinanceAccess } from '../../test/financeFixtures';
import { BankTransfers } from './BankTransfers';
import { PERMISSIONS_CHANGED_EVENT } from '../projects/permissions';
import { act } from '@testing-library/react';

const { get, post } = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn() }));
vi.mock('../../shared/api/client', () => ({ erpApi: { GET: get, POST: post } }));
const entry = { entry_id: 31, entry_version: 4, account_id: 1, account_label: '转出户', amount: '12.00', direction: 'EXPENSE', business_date: '2026-11-12' };
const intent = { ...entry, id: 7, version: 2, status: 'ACTIVE', target_account_id: 2, target_account_label: '转入户', field_access: fullFinanceAccess('bank') };
const ok = (data: unknown) => ({ data, response: new Response() });

beforeEach(() => {
  vi.clearAllMocks();
  get.mockImplementation(async (path: string) => ok(path.endsWith('/bank-account-options') ? { items: [{ id: 1, bank_name: '合成银行', name: '转出户', status: 'ACTIVE', field_access: fullFinanceAccess('bank') }, { id: 2, bank_name: '合成银行', name: '转入户', status: 'ACTIVE', field_access: fullFinanceAccess('bank') }], count: 2 } : { items: [], count: 0, transfers: [{ id: 8, version: 3, status: 'ACTIVE', outgoing_entry_id: 31, incoming_entry_id: 32 }], entries: [entry], entries_count: 42, intents: [{ ...intent, field_access: fullFinanceAccess('bank_transfer') }], intents_count: 1, field_access: fullFinanceAccess('bank_transfer') }));
  post.mockResolvedValue(ok(intent));
});

it('marks a single real cash entry in transit only after explicit target confirmation', async () => {
  render(<AppProviders><BankTransfers canManage onChanged={vi.fn()} /></AppProviders>);
  fireEvent.click(await screen.findByRole('button', { name: '标记在途' }));
  const dialog = await screen.findByRole('dialog');
  fireEvent.mouseDown(within(dialog).getByRole('combobox', { name: '目标账户' }));
  fireEvent.click(await screen.findByText('合成银行 · 转入户'));
  expect(post).not.toHaveBeenCalled();
  fireEvent.click(within(dialog).getByRole('button', { name: /确\s*认/ }));
  await waitFor(() => expect(post).toHaveBeenCalledWith('/api/v1/annotation-projects/bank-transfers/intents', expect.objectContaining({ body: expect.objectContaining({ entry_id: 31, entry_version: 4, target_account_id: 2 }) })));
});

it('keeps an in-transit cancellation reason and request key through a recoverable failure', async () => {
  post.mockResolvedValue({ error: { detail: '暂时失败' }, response: new Response(null, { status: 503 }) });
  render(<AppProviders><BankTransfers canManage onChanged={vi.fn()} /></AppProviders>);
  fireEvent.click(await screen.findByRole('button', { name: '撤销在途' }));
  const dialog = await screen.findByRole('dialog');
  expect(within(dialog).getByRole('button', { name: /撤\s*销/ })).toBeDisabled();
  fireEvent.change(within(dialog).getByLabelText('撤销原因'), { target: { value: '已核对为其他收支' } });
  fireEvent.click(within(dialog).getByRole('button', { name: /撤\s*销/ }));
  await within(dialog).findByText('暂时失败');
  const firstBody = post.mock.calls[0][1].body;
  fireEvent.click(within(dialog).getByRole('button', { name: /撤\s*销/ }));
  await waitFor(() => expect(post).toHaveBeenCalledTimes(2));
  expect(post.mock.calls[1][1].body).toEqual(firstBody);
});

it('hides transfer mutation actions without management permission', async () => {
  render(<AppProviders><BankTransfers canManage={false} onChanged={vi.fn()} /></AppProviders>);
  await screen.findByRole('heading', { name: '在途转账' });
  expect(screen.queryByRole('button', { name: '标记在途' })).not.toBeInTheDocument();
  expect(screen.queryByRole('button', { name: '撤销在途' })).not.toBeInTheDocument();
});

it('preserves active pair status through the generated-client boundary and allows cancellation', async () => {
  render(<AppProviders><BankTransfers canManage onChanged={vi.fn()} /></AppProviders>);
  expect(await screen.findByText('已配对')).toBeInTheDocument();
  fireEvent.click(screen.getByRole('button', { name: '撤销配对' }));
  const dialog = await screen.findByRole('dialog');
  fireEvent.change(within(dialog).getByLabelText('撤销原因'), { target: { value: '重新核对' } });
  fireEvent.click(within(dialog).getByRole('button', { name: /撤\s*销/ }));
  await waitFor(() => expect(post).toHaveBeenCalledWith('/api/v1/annotation-projects/bank-transfers/{transfer_id}/cancel', expect.objectContaining({ params: { path: { transfer_id: 8 } }, body: expect.objectContaining({ version: 3, reason: '重新核对' }) })));
});

it('requests later candidate and single-leg pages from the server', async () => {
  render(<AppProviders><BankTransfers canManage onChanged={vi.fn()} /></AppProviders>);
  fireEvent.click(await screen.findByTitle('2'));
  await waitFor(() => expect(get).toHaveBeenCalledWith('/api/v1/annotation-projects/bank-transfers/candidates', expect.objectContaining({ params: { query: { offset: 20, limit: 20 } } })));
});

it.each(['标记在途', '撤销在途', '撤销配对'])('clears the %s draft immediately when permissions change', async action => {
  render(<AppProviders><BankTransfers canManage onChanged={vi.fn()} /></AppProviders>);
  fireEvent.click(await screen.findByRole('button', { name: action }));
  expect(await screen.findByRole('dialog')).toBeInTheDocument();
  act(() => window.dispatchEvent(new Event(PERMISSIONS_CHANGED_EVENT)));
  await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument());
  await screen.findByRole('button', { name: '标记在途' });
  expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
  expect(post).not.toHaveBeenCalled();
});

it('removes an open transfer draft when management permission is revoked', async () => {
  const view = render(<AppProviders><BankTransfers canManage onChanged={vi.fn()} /></AppProviders>);
  fireEvent.click(await screen.findByRole('button', { name: '标记在途' }));
  expect(await screen.findByRole('dialog')).toBeInTheDocument();
  view.rerender(<AppProviders><BankTransfers canManage={false} onChanged={vi.fn()} /></AppProviders>);
  expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
  expect(post).not.toHaveBeenCalled();
});
