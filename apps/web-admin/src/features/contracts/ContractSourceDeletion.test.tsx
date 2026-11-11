import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { beforeEach, expect, it, vi } from 'vitest';
import { AppProviders } from '../../app/AppProviders';
import { ContractSyncPanel } from './ContractSyncPanel';

const api = vi.hoisted(() => ({ companies: vi.fn(), sources: vi.fn(), remove: vi.fn(), historySources: vi.fn(), history: vi.fn() }));
vi.mock('./api', () => ({ contractsApi: api }));
const source = { id: 1, company_id: 1, mapping_version: 3, sync_enabled: false, base_id: 'formal-base', table_id: 'contracts', field_mapping: {} };
beforeEach(() => {
  vi.resetAllMocks();
  api.companies.mockResolvedValue([{ id: 1, name: '公司' }]);
  api.sources.mockResolvedValue({ items: [source], count: 1 });
  api.historySources.mockResolvedValue({ items: [{ id: 1 }], count: 1 });
  api.history.mockResolvedValue({ items: [], count: 0 });
});

it('confirms configuration deletion without deleting contracts and reloads the list', async () => {
  api.remove.mockResolvedValue({ id: '1', state: 'DELETED' });
  render(<AppProviders><ContractSyncPanel caps={{ configure: true, delete: true }} onDenied={vi.fn()} /></AppProviders>);
  fireEvent.click(await screen.findByRole('button', { name: '删除配置' }));
  const dialog = screen.getByRole('dialog', { name: '删除同步配置' });
  expect(within(dialog).getByText(/合同和附件会保留/)).toBeInTheDocument();
  expect(api.remove).not.toHaveBeenCalled();
  api.sources.mockResolvedValue({ items: [], count: 0 });
  fireEvent.click(within(dialog).getByRole('button', { name: '删除配置' }));
  await waitFor(() => expect(api.remove).toHaveBeenCalledWith(1, { expected_version: 3, reason: '' }));
  expect(await screen.findByRole('button', { name: '配置同步' })).toBeInTheDocument();
});

it('shows one configuration without source numbering or an add-another action', async () => {
  render(<AppProviders><ContractSyncPanel caps={{ configure: true, history: true }} onDenied={vi.fn()} /></AppProviders>);
  await screen.findByText('公司');
  expect(screen.queryByRole('button', { name: '新增来源' })).not.toBeInTheDocument();
  expect(screen.queryByText('来源 1')).not.toBeInTheDocument();
  expect(screen.queryByRole('button', { name: '删除配置' })).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole('tab', { name: '同步记录' }));
  await waitFor(() => expect(api.history).toHaveBeenCalledWith(1, expect.any(AbortSignal), 0));
  expect(screen.queryByRole('combobox', { name: '同步来源' })).not.toBeInTheDocument();
});

it('allows a delete-only operator to remove a configuration without editing it', async () => {
  render(<AppProviders><ContractSyncPanel caps={{ delete: true }} onDenied={vi.fn()} /></AppProviders>);
  expect(await screen.findByRole('button', { name: '删除配置' })).toBeInTheDocument();
  expect(screen.queryByRole('button', { name: '编辑调度' })).not.toBeInTheDocument();
  expect(screen.queryByRole('button', { name: '配置同步' })).not.toBeInTheDocument();
});
