import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { ConfigProvider } from 'antd';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { ProjectExternalPeopleTools } from '../external-people/ProjectExternalPeopleTools';
import { ContractInternRetentionTab } from './ContractInternRetentionTab';
import { ContractSpecialScenariosTab } from './ContractSpecialScenariosTab';

const { get, post, patch } = vi.hoisted(() => ({
  get: vi.fn(),
  post: vi.fn(),
  patch: vi.fn(),
}));

vi.mock('../../shared/api/client', () => ({
  AUTH_EXPIRED_EVENT: 'mmos:auth-expired',
  csrfCookie: () => 'csrf-token',
  erpApi: { GET: get, POST: post, PATCH: patch },
}));

const ok = (data: unknown) => ({ data, response: new Response() });

describe('MMOS 2.18.0 Loop C frontend scenarios', () => {
  beforeEach(() => {
    get.mockReset();
    post.mockReset();
    patch.mockReset();
  });

  it('TC-15: displays 65.25 days "/" exemption, excluded overtime, and saves HR confirmation', async () => {
    get.mockImplementation((url: string) => {
      if (url === '/api/v1/hr/contract-scenarios/intern-retentions') {
        return Promise.resolve(
          ok({
            total: 1,
            offset: 0,
            limit: 20,
            items: [
              {
                id: 11,
                person_id: 101,
                person_name: '林留任',
                employee_no: 'MCE-RET-1',
                approval_instance_key: 'APPR-RET-101',
                source_intern_contract_id: 501,
                target_company_id: 1,
                target_company_name: '重庆沐晨人工智能科技有限公司',
                attendance_source: 'PAYROLL_FUSION',
                verified_effective_days: '65.25',
                overtime_hours_excluded: '24.00',
                deducted_months: '3.0000',
                suggested_probation_display: '/',
                confirmed_probation_months: '',
                confirmed_regular_salary: null,
                confirmed_probation_salary: null,
                agreed_start_date: '2027-01-01',
                status: 'DRAFT',
                field_overrides: {},
                created_at: '2026-12-21T01:00:00Z',
                updated_at: '2026-12-21T01:00:00Z',
              },
            ],
          }),
        );
      }
      if (url === '/api/v1/hr/contract-scenarios/options') {
        return Promise.resolve(
          ok({
            companies: [{ id: 1, name: '重庆沐晨人工智能科技有限公司', code: 'MC' }],
            templates: [],
          }),
        );
      }
      return Promise.resolve(ok({ items: [], total: 0 }));
    });
    patch.mockResolvedValueOnce(
      ok({
        id: 11,
        status: 'READY',
        confirmed_probation_months: '/',
      }),
    );

    render(
      <ConfigProvider theme={{ token: { motion: false } }}>
        <ContractInternRetentionTab canDispatch onDispatchDraft={vi.fn()} />
      </ConfigProvider>,
    );

    expect(await screen.findByText('林留任')).toBeVisible();
    expect(screen.getByText('65.25 天')).toBeVisible();
    expect(screen.getByText('/（满 65.25 天免试用）')).toBeVisible();
    expect(screen.getByText(/已剔除加班 24\.00h/)).toBeVisible();

    fireEvent.click(screen.getByRole('button', { name: '核定编辑' }));
    const drawer = await screen.findByRole('dialog');
    const regularSalaryInput = within(drawer).getByLabelText('人事核定转正基本工资（元/月）');
    fireEvent.change(regularSalaryInput, { target: { value: '8500' } });
    fireEvent.click(within(drawer).getByRole('button', { name: '保存核定' }));

    await waitFor(() =>
      expect(patch).toHaveBeenCalledWith(
        '/api/v1/hr/contract-scenarios/intern-retentions/{draft_id}',
        expect.objectContaining({
          params: { path: { draft_id: 11 } },
          body: expect.objectContaining({
            confirmed_probation_months: '/',
            confirmed_regular_salary: 8500,
          }),
        }),
      ),
    );
  });

  it('TC-16 & TC-22: renders cross-company resign form and enforces OTHER detail on social security confirmation', async () => {
    get.mockImplementation((url: string) => {
      if (url === '/api/v1/hr/contract-scenarios/options') {
        return Promise.resolve(
          ok({
            companies: [
              { id: 1, name: '重庆沐晨人工智能科技有限公司', code: 'A' },
              { id: 2, name: '成都橙晨数据科技有限公司', code: 'B' },
            ],
            templates: [
              { id: 10, name: '解除协议模板', contract_type: '解除劳动合同协议' },
              { id: 20, name: '劳动合同模板', contract_type: '劳动合同' },
            ],
          }),
        );
      }
      return Promise.resolve(ok({ total: 0, offset: 0, limit: 20, items: [] }));
    });

    render(
      <ConfigProvider theme={{ token: { motion: false } }}>
        <ContractSpecialScenariosTab canDispatch />
      </ConfigProvider>,
    );

    expect(await screen.findByText('跨公司换签分体独立用章红线（§1.3）')).toBeVisible();
    expect(screen.getByRole('button', { name: '预检双文书与主体用章' })).toBeVisible();

    // Switch to 社保专项确认书 tab
    fireEvent.click(screen.getByRole('tab', { name: '社保专项确认书' }));
    expect(await screen.findByText(/人事手动发起社保专项确认书/)).toBeVisible();
    expect(screen.queryByLabelText('其他原因具体说明')).not.toBeInTheDocument();

    // Select OTHER reason -> dynamic required detail input appears
    const reasonSelect = screen.getByRole('combobox', { name: '社保专项原因' });
    fireEvent.mouseDown(reasonSelect);
    fireEvent.click(await screen.findByText('其他原因（须手填说明）'));
    expect(await screen.findByLabelText('其他原因具体说明')).toBeVisible();

    // Attempt submit without other_reason_detail -> validation blocks API call
    fireEvent.click(screen.getByRole('button', { name: '发起社保专项确认书' }));
    expect(await screen.findByText('选择「其他原因」时必须填写具体说明')).toBeVisible();
    expect(post).not.toHaveBeenCalled();
  });

  it('TC-13: PM part-time exception submission dialog submits to HR review and has no dispatch/seal actions', async () => {
    get.mockImplementation((url: string) => {
      if (url.includes('reconcile-capabilities')) {
        return Promise.resolve(ok({ can_reconcile: true }));
      }
      if (url === '/api/v1/annotation-projects/external-people') {
        return Promise.resolve(
          ok({
            items: [{ id: 77, display_name: '外部兼职老周', subject_code: 'EXT-77' }],
            total: 1,
          }),
        );
      }
      return Promise.resolve(ok({ items: [], total: 0 }));
    });
    post.mockResolvedValueOnce(
      ok({
        project_id: 9,
        created_count: 1,
        duplicate_count: 0,
        error_count: 0,
        results: [{ index: 0, outcome: 'created', message: '已提报至人事审核', request: { id: 33 } }],
      }),
    );

    render(
      <ConfigProvider theme={{ token: { motion: false } }}>
        <ProjectExternalPeopleTools projectId={9} onDenied={vi.fn()} onApplied={vi.fn()} />
      </ConfigProvider>,
    );

    fireEvent.click(await screen.findByRole('button', { name: '提报纯兼职例外签约' }));
    const modal = await screen.findByRole('dialog');
    // Strictly NO direct dispatch or seal buttons in PM UI
    expect(within(modal).queryByRole('button', { name: /发合同|发送电子合同|盖章|签章/ })).not.toBeInTheDocument();

    fireEvent.change(within(modal).getByLabelText('签署人姓名'), {
      target: { value: '外部兼职老周' },
    });
    fireEvent.change(within(modal).getByLabelText('申请例外签约原因'), {
      target: { value: '项目客户审计要求签署兼职协议' },
    });
    fireEvent.click(within(modal).getByRole('button', { name: '提交人事审核' }));

    await waitFor(() =>
      expect(post).toHaveBeenCalledWith(
        '/api/v1/hr/contract-scenarios/part-time-exceptions/submit',
        expect.objectContaining({
          body: expect.objectContaining({
            project_id: 9,
            items: [
              expect.objectContaining({
                signer_name: '外部兼职老周',
                reason: '项目客户审计要求签署兼职协议',
              }),
            ],
          }),
        }),
      ),
    );
  });
});
