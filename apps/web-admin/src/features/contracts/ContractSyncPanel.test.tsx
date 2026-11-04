import { act, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import { AppProviders } from '../../app/AppProviders';
import { ContractSyncPanel } from './ContractSyncPanel';

const { history, historySources } = vi.hoisted(() => ({ history: vi.fn(), historySources: vi.fn() }));
vi.mock('./api', () => ({ contractsApi: { history, historySources } }));

afterEach(() => { vi.useRealTimers(); vi.restoreAllMocks(); history.mockReset(); historySources.mockReset(); });

it('resumes bounded polling when an active task becomes visible again', async () => {
  let visible = true;
  vi.spyOn(document, 'visibilityState', 'get').mockImplementation(() => visible ? 'visible' : 'hidden');
  historySources.mockResolvedValue({ items: [{ id: 3, company_id: 1 }, { id: 4, company_id: 1 }], count: 2, offset: 0, limit: 20 });
  history.mockResolvedValue({ items: [{ id: 'job', state: 'PENDING', created_count: 0, updated_count: 0, unchanged_count: 0, failed_count: 0, error_code: '', last_success_at: null, diagnostics: [], diagnostics_total: 0, diagnostics_truncated: false, history_diagnostics: [], history_diagnostics_total: 0, history_diagnostics_truncated: false }], count: 1, offset: 0, limit: 20 });
  render(<AppProviders><ContractSyncPanel caps={{ history: true }} onDenied={vi.fn()} /></AppProviders>);
  fireEvent.mouseDown(await screen.findByRole('combobox', { name: '同步来源' }));
  fireEvent.click(await screen.findByText('来源 3'));
  expect(await screen.findByText('已排队')).toBeInTheDocument();
  expect(history).toHaveBeenCalledTimes(1);
  vi.useFakeTimers();
  await act(async () => {
    fireEvent.mouseDown(screen.getByRole('combobox', { name: '同步来源' }));
    fireEvent.click(screen.getByText('来源 4'));
    await Promise.resolve();
  });
  expect(history).toHaveBeenCalledTimes(2);
  visible = false;
  await act(async () => { await vi.advanceTimersByTimeAsync(5000); });
  expect(history).toHaveBeenCalledTimes(2);
  visible = true;
  await act(async () => { document.dispatchEvent(new Event('visibilitychange')); });
  expect(history).toHaveBeenCalledTimes(3);
  for (let i = 0; i < 20; i++) {
    await act(async () => { await vi.advanceTimersByTimeAsync(5000); });
  }
  expect(history).toHaveBeenCalledTimes(14);
  await act(async () => { document.dispatchEvent(new Event('visibilitychange')); });
  expect(history).toHaveBeenCalledTimes(14);
});
