import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { beforeEach, expect, it, vi } from 'vitest';
import { AppProviders } from '../../app/AppProviders';
import { fullFinanceAccess } from '../../test/financeFixtures';
import { PERMISSIONS_CHANGED_EVENT } from '../projects/permissions';
import { CashDetail } from './CashRecords';

const { get, post } = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn() }));
vi.mock('../../shared/api/client', () => ({ erpApi: { GET: get, POST: post } }));
const ok = (data: unknown) => ({ data, response: new Response() });
const candidate = { outgoing_entry_id: 31, incoming_entry_id: 32, outgoing_version: 4, incoming_version: 2, outgoing_account_label: '转出户', incoming_account_label: '转入户', outgoing_date: '2026-11-12', incoming_date: '2026-11-13', amount: '12.00' };
let allowed = true;
let paired = false;
beforeEach(() => {
  vi.clearAllMocks(); allowed = true; paired = false;
  get.mockImplementation(async (path: string) => ok(path.endsWith('/bank-transfers/candidates') ? {
    items: paired ? [] : [candidate], count: paired ? 0 : 21, entries: [], intents: [],
    transfers: paired ? [{ id: 8, version: 3, status: 'ACTIVE', outgoing_entry_id: 31, incoming_entry_id: 32 }] : [],
    field_access: fullFinanceAccess('bank_transfer'),
  } : path.endsWith('/bank-account-options') ? { items: [], count: 0 } : {
    id: 31, version: 4, business_date: '2026-11-12', income: '0.00', expense: '12.00',
    bank_account_id: 1, account_label: '转出户', status: 'ACTIVE', inclusion_state: 'POSTED',
    source_kind: 'BANK_IMPORT', allocations: [], unallocated_amount: '12.00', can_manage_transfer: allowed,
    transfer_id: paired ? 8 : null, transfer_status: paired ? 'PAIRED' : null,
    field_access: fullFinanceAccess('cash'),
  }));
  post.mockResolvedValue(ok({ id: 8, version: 1, status: 'ACTIVE' }));
});
// rc-dialog uses the same generated title id for nested modals in NODE_ENV=test.
const transferDialog = async () => {
  await waitFor(() => expect(screen.getAllByRole('dialog')).toHaveLength(2));
  return screen.getAllByRole('dialog')[1];
};
const open = () => render(<AppProviders><CashDetail entryId={31} canManage onChanged={vi.fn()} onClose={vi.fn()} /></AppProviders>);

it('pairs an existing opposite leg from the journal using both current versions', async () => {
  open(); fireEvent.click(await screen.findByRole('button', { name: '关联转账' }));
  await screen.findByText('转入户');
  expect(get).toHaveBeenCalledWith('/api/v1/annotation-projects/bank-transfers/candidates', expect.objectContaining({ params: { query: { entry_id: 31, offset: 0, limit: 20 } } }));
  expect(post).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole('button', { name: /关\s*联$/ }));
  await waitFor(() => expect(post).toHaveBeenCalledWith('/api/v1/annotation-projects/bank-transfers', expect.objectContaining({ body: expect.objectContaining({ outgoing_entry_id: 31, incoming_entry_id: 32, outgoing_version: 4, incoming_version: 2 }) })));
});

it('pages only the current journal entry candidates', async () => {
  open(); fireEvent.click(await screen.findByRole('button', { name: '关联转账' }));
  fireEvent.click(await screen.findByTitle('2'));
  await waitFor(() => expect(get).toHaveBeenCalledWith('/api/v1/annotation-projects/bank-transfers/candidates', expect.objectContaining({ params: { query: { entry_id: 31, offset: 20, limit: 20 } } })));
});

it('cancels the journal pair with a required reason and preserves retry identity', async () => {
  paired = true; post.mockResolvedValue({ error: { detail: '暂时失败' }, response: new Response(null, { status: 503 }) });
  open(); fireEvent.click(await screen.findByRole('button', { name: '查看转账' }));
  const dialog = await transferDialog();
  const cancel = await within(dialog).findByRole('button', { name: '撤销关联' });
  expect(cancel).toBeDisabled();
  fireEvent.change(within(dialog).getByLabelText('撤销原因'), { target: { value: '重新核对' } });
  fireEvent.click(cancel); await screen.findByText('暂时失败');
  fireEvent.click(cancel); await waitFor(() => expect(post).toHaveBeenCalledTimes(2));
  expect(post.mock.calls[1]).toEqual(post.mock.calls[0]);
  expect(post.mock.calls[0][1]).toMatchObject({ params: { path: { transfer_id: 8 } }, body: { version: 3, reason: '重新核对' } });
  expect(screen.queryByRole('button', { name: '关联业务' })).not.toBeInTheDocument();
});

it('does not expose transfer actions or fetch candidates without transfer permission', async () => {
  allowed = false; open(); await screen.findByText('转出户');
  expect(screen.queryByRole('button', { name: '关联转账' })).not.toBeInTheDocument();
  expect(get.mock.calls.some(([path]) => path.endsWith('/bank-transfers/candidates'))).toBe(false);
});

it('clears the transfer draft immediately on a permission change', async () => {
  open(); fireEvent.click(await screen.findByRole('button', { name: '关联转账' }));
  await transferDialog();
  act(() => window.dispatchEvent(new Event(PERMISSIONS_CHANGED_EVENT)));
  await waitFor(() => expect(screen.getAllByRole('dialog')).toHaveLength(1));
  expect(post).not.toHaveBeenCalled();
});

it('marks an unpaired journal leg without inventing another cash entry', async () => {
  const original = get.getMockImplementation()!;
  get.mockImplementation((path: string, options: unknown) => path.endsWith('/bank-account-options') ? Promise.resolve(ok({ items: [{ id: 2, bank_name: '测试银行', name: '对方户', status: 'ACTIVE', field_access: fullFinanceAccess('bank') }], count: 1 })) : original(path, options));
  open(); fireEvent.click(await screen.findByRole('button', { name: '关联转账' }));
  fireEvent.click(await screen.findByRole('button', { name: '标记转账' }));
  expect(screen.getByRole('button', { name: '确认标记' })).toBeDisabled();
  fireEvent.mouseDown(await screen.findByRole('combobox', { name: '对方账户' }));
  fireEvent.click(await screen.findByTitle('测试银行 · 对方户'));
  fireEvent.click(screen.getByRole('button', { name: '确认标记' }));
  await waitFor(() => expect(post).toHaveBeenCalledWith('/api/v1/annotation-projects/bank-transfers/intents', expect.objectContaining({ body: expect.objectContaining({ entry_id: 31, entry_version: 4, target_account_id: 2 }) })));
  expect(post).toHaveBeenCalledTimes(1);
});
