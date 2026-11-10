import { fullFinanceAccess } from "../../test/financeFixtures";
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, expect, it, vi } from 'vitest';
import { AppProviders } from '../../app/AppProviders';
import { ContractAttachments } from './ContractAttachments';
import { ApiError } from '../projects/api';

const { retry } = vi.hoisted(() => ({ retry: vi.fn() }));
vi.mock('./api', () => ({ contractsApi: { retryAttachment: retry } }));
beforeEach(() => { retry.mockReset(); });

const attachment = {
  field_key: "scan", field_access: fullFinanceAccess("contract"),
  id: 4, field: '合同扫描件', name: '合同.pdf', size: 2048, content_type: 'application/pdf',
  status: 'READY' as const, error_code: '', error_message: '', current: true, can_retry: false,
  download_url: '/api/v1/annotation-projects/contracts/1/attachments/4',
  preview_url: '/api/v1/annotation-projects/contracts/1/attachments/4?preview=true',
};

it('offers authenticated preview and download for an archived file', () => {
  render(<AppProviders><ContractAttachments contractId={1} attachments={[attachment]} reload={vi.fn()} onDenied={vi.fn()} /></AppProviders>);
  expect(screen.getByText('合同.pdf')).toBeInTheDocument();
  expect(screen.getByText('2 KB')).toBeInTheDocument();
  expect(screen.getByText('已归档')).toBeInTheDocument();
  expect(screen.getByRole('link', { name: '查看 合同.pdf' })).toHaveAttribute('href', attachment.preview_url);
  expect(screen.getByRole('link', { name: '查看 合同.pdf' })).toHaveAttribute('target', '_blank');
  expect(screen.getByRole('link', { name: '下载 合同.pdf' })).toHaveAttribute('href', attachment.download_url);
});

it('never exposes external archive URLs or previews unsupported file types', () => {
  render(<AppProviders><ContractAttachments contractId={1} attachments={[{ ...attachment, content_type: 'text/html', download_url: 'https://files.example.com/private', preview_url: attachment.preview_url }]} reload={vi.fn()} onDenied={vi.fn()} /></AppProviders>);
  expect(screen.queryByRole('link')).not.toBeInTheDocument();
});

it('retains archived historical downloads under a collapsed history section', () => {
  render(<AppProviders><ContractAttachments contractId={1} attachments={[{ ...attachment, status: 'FAILED', download_url: null, preview_url: null }, { ...attachment, id: 5, current: false, name: '旧版.pdf', download_url: '/api/v1/annotation-projects/contracts/1/attachments/5', preview_url: null }]} reload={vi.fn()} onDenied={vi.fn()} /></AppProviders>);
  const history = screen.getByText('历史附件（1）').closest('details')!;
  expect(history).not.toHaveAttribute('open');
  fireEvent.click(screen.getByText('历史附件（1）'));
  expect(screen.getByRole('link', { name: '下载 旧版.pdf' })).toHaveAttribute('href', '/api/v1/annotation-projects/contracts/1/attachments/5');
  expect(screen.queryByRole('link', { name: '下载 合同.pdf' })).not.toBeInTheDocument();
});

it('routes access denial through the contract detail permission handler', async () => {
  const error = new ApiError(403, '无权访问');
  retry.mockRejectedValue(error);
  const onDenied = vi.fn();
  const reload = vi.fn();
  render(<AppProviders><ContractAttachments contractId={1} attachments={[{ ...attachment, status: 'FAILED', can_retry: true }]} reload={reload} onDenied={onDenied} /></AppProviders>);
  fireEvent.click(screen.getByRole('button', { name: '重试归档 合同.pdf' }));
  await waitFor(() => expect(onDenied).toHaveBeenCalledWith(error));
  expect(reload).not.toHaveBeenCalled();
});

it('shows pending status without file actions and hides retry without permission', () => {
  render(<AppProviders><ContractAttachments contractId={1} attachments={[{ ...attachment, status: 'PENDING' }, { ...attachment, id: 5, name: '失败.pdf', status: 'FAILED', error_code: 'source_denied', error_message: '请联系来源管理员检查附件读取权限。' }]} reload={vi.fn()} onDenied={vi.fn()} /></AppProviders>);
  expect(screen.getByText('等待归档')).toBeInTheDocument();
  expect(screen.getByText(/source_denied/)).toBeInTheDocument();
  expect(screen.getByText(/请联系来源管理员/)).toBeInTheDocument();
  expect(screen.queryByRole('link')).not.toBeInTheDocument();
  expect(screen.queryByRole('button', { name: /重试/ })).not.toBeInTheDocument();
});

it('queues an authorized retry, prevents duplicate submission and refreshes status', async () => {
  let resolve!: (value: unknown) => void;
  retry.mockReturnValue(new Promise(done => { resolve = done; }));
  const reload = vi.fn();
  render(<AppProviders><ContractAttachments contractId={1} attachments={[{ ...attachment, status: 'FAILED', can_retry: true }]} reload={reload} onDenied={vi.fn()} /></AppProviders>);
  const button = screen.getByRole('button', { name: '重试归档 合同.pdf' });
  fireEvent.click(button);
  fireEvent.click(button);
  expect(retry).toHaveBeenCalledTimes(1);
  expect(retry).toHaveBeenCalledWith(1, 4, expect.any(AbortSignal));
  resolve({ ...attachment, status: 'PENDING' });
  await waitFor(() => expect(reload).toHaveBeenCalledTimes(1));
});

it('shows a retry failure instead of claiming success', async () => {
  retry.mockRejectedValueOnce(new Error('服务暂不可用，请稍后重试'));
  const reload = vi.fn();
  render(<AppProviders><ContractAttachments contractId={1} attachments={[{ ...attachment, status: 'FAILED', can_retry: true }]} reload={reload} onDenied={vi.fn()} /></AppProviders>);
  fireEvent.click(screen.getByRole('button', { name: '重试归档 合同.pdf' }));
  expect(await screen.findByRole('alert')).toHaveTextContent('服务暂不可用');
  expect(reload).not.toHaveBeenCalled();
});

it('suppresses stale retry completion after closing', async () => {
  const reload = vi.fn();
  let resolve!: (value: unknown) => void;
  retry.mockReturnValue(new Promise(done => { resolve = done; }));
  const view = render(<AppProviders><ContractAttachments contractId={1} attachments={[{ ...attachment, status: 'FAILED', can_retry: true }]} reload={reload} onDenied={vi.fn()} /></AppProviders>);
  fireEvent.click(screen.getByRole('button', { name: '重试归档 合同.pdf' }));
  const signal = retry.mock.calls[0][2] as AbortSignal;
  view.unmount();
  expect(signal.aborted).toBe(true);
  resolve(attachment);
  await Promise.resolve();
  expect(reload).not.toHaveBeenCalled();
});
