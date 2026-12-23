import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { hrApi } from './api';
import { PersonBankPanel } from './PersonBenefitsPanel';

vi.mock('./api', () => ({
  hrApi: {
    revealPersonBankAccount: vi.fn(),
  },
}));

vi.mock('../payroll/api', () => ({
  payrollApi: {
    bankCards: vi.fn(),
    personProfileSummary: vi.fn(),
  },
}));

vi.mock('../payroll/socialSecurityApi', () => ({
  socialSecurityApi: {
    personSummary: vi.fn(),
  },
}));

describe('PersonBankPanel Wave 1 #5 & #6', () => {
  beforeEach(() => {
    vi.resetAllMocks();
  });

  it('does not mark placeholder values as 已提供 and renders readable source_details attachments directly', async () => {
    const data = {
      bank_accounts: [
        {
          account_id: 101,
          bank_name: '待接入',
          account_number: '****9012',
          branch_name: '待核对',
          attachment: '待接入',
          attachment_url: null,
          source: 'FEISHU_PERSONNEL_MASTER',
          state: 'PENDING_REVIEW',
          is_payroll_card: true,
          reason: null,
          source_records: ['feishu:snap-1:工商银行卡号'],
          source_details: [
            {
              source: 'FEISHU_PERSONNEL_MASTER',
              reference: 'feishu:snap-1:工商银行卡号',
              bank_name: '中国工商银行',
              branch_name: '',
              has_attachment: true,
              attachments: [
                {
                  name: '工商银行卡正面.jpg',
                  download_url: '/api/v1/hr/people/7/source-attachments/tok-1',
                  source_field: '银行卡附件',
                },
              ],
            },
          ],
        },
      ],
    } as never;

    render(<PersonBankPanel personId={7} data={data} canViewBankDetails={false} active />);

    expect(await screen.findByText('****9012')).toBeVisible();
    // Only account_number and attachment have real values -> exactly 2 green 已提供 tags
    // Placeholder bank_name='待接入' and branch_name='待核对' must NOT be marked 已提供
    expect(screen.getAllByText('已提供')).toHaveLength(2);
    expect(screen.getByText('待接入')).toBeVisible();
    expect(screen.getAllByText('待核对').length).toBeGreaterThanOrEqual(1);

    // Source attachment is directly clickable in main view without expanding <details>
    const attachmentLinks = screen.getAllByRole('link', { name: /工商银行卡正面\.jpg/ });
    expect(attachmentLinks.length).toBeGreaterThanOrEqual(1);
    expect(attachmentLinks[0]).toHaveAttribute(
      'href',
      '/api/v1/hr/people/7/source-attachments/tok-1',
    );
    // Without canViewBankDetails, no reveal button is rendered
    expect(screen.queryByRole('button', { name: '查看完整卡号' })).not.toBeInTheDocument();
  });

  it('reveals plaintext card number on click, hides on toggle, and aborts/clears on tab leave', async () => {
    const data = {
      bank_accounts: [
        {
          account_id: 202,
          bank_name: '中国工商银行',
          account_number: '****4321',
          branch_name: '重庆两江支行',
          attachment: null,
          attachment_url: null,
          source: 'ONBOARDING_MATERIAL',
          state: 'VERIFIED',
          is_payroll_card: true,
          reason: null,
          source_records: [],
          source_details: [],
        },
      ],
    } as never;

    let resolveReveal!: (value: {
      person_id: number;
      account_id: number;
      account_number: string;
    }) => void;
    let capturedSignal: AbortSignal | undefined;
    vi.mocked(hrApi.revealPersonBankAccount).mockImplementation((_pid, _aid, signal) => {
      capturedSignal = signal;
      return new Promise(resolve => {
        resolveReveal = resolve;
      });
    });

    const { rerender } = render(
      <PersonBankPanel personId={7} data={data} canViewBankDetails active />,
    );
    expect(await screen.findByText('****4321')).toBeVisible();

    fireEvent.click(screen.getByRole('button', { name: '查看完整卡号' }));
    expect(hrApi.revealPersonBankAccount).toHaveBeenCalledWith(7, 202, expect.any(AbortSignal));

    await act(async () => {
      resolveReveal({ person_id: 7, account_id: 202, account_number: '6222021234564321' });
    });
    expect(await screen.findByText('6222021234564321')).toBeVisible();

    // Hide clears plaintext
    fireEvent.click(screen.getByRole('button', { name: '隐藏' }));
    expect(screen.queryByText('6222021234564321')).not.toBeInTheDocument();
    expect(screen.getByText('****4321')).toBeVisible();

    // Start reveal again, then leave tab (active=false) while in-flight -> aborts & drops stale result
    fireEvent.click(screen.getByRole('button', { name: '查看完整卡号' }));
    expect(capturedSignal?.aborted).toBe(false);
    rerender(<PersonBankPanel personId={7} data={data} canViewBankDetails active={false} />);
    await waitFor(() => expect(capturedSignal?.aborted).toBe(true));

    await act(async () => {
      resolveReveal({ person_id: 7, account_id: 202, account_number: '6222021234564321' });
    });
    expect(screen.queryByText('6222021234564321')).not.toBeInTheDocument();
  });
});
