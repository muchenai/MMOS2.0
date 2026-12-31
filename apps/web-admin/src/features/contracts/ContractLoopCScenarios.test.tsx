import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { ConfigProvider } from 'antd';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { ProjectExternalPeopleTools } from '../external-people/ProjectExternalPeopleTools';
import { ContractInternRetentionTab } from './ContractInternRetentionTab';
import { ContractPartTimeExceptionsTab } from './ContractPartTimeExceptionsTab';
import { ContractSpecialScenariosTab } from './ContractSpecialScenariosTab';

const { get, post, patch } = vi.hoisted(() => ({
  get: vi.fn(),
  post: vi.fn(),
  patch: vi.fn(),
}));
const backfillMockResponse = {
  bound_count: 0,
  pending_review_count: 1,
  duplicate_count: 0,
  error_count: 1,
  results: [
    {
      index: 0,
      outcome: 'pending_review',
      contract_id: 901,
      person_id: 5,
      employee_no: 'MCE-5',
      pending_review: true,
      message: '已落库待核对：缺少明确签约主体公司',
    },
    {
      index: 1,
      outcome: 'error',
      contract_id: null,
      person_id: null,
      employee_no: 'MCE-NONE',
      pending_review: false,
      message: '未在可见范围内匹配到对应员工',
    },
  ],
};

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
    expect(screen.getByText('3 月')).toBeVisible();
    expect(screen.queryByText('3.0000 月')).not.toBeInTheDocument();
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

    expect(await screen.findByText('跨公司换签分体独立用章规则')).toBeVisible();
    expect(screen.getByRole('button', { name: '核对解除协议与新合同信息' })).toBeVisible();

    // Switch to 社保专项确认书 tab
    fireEvent.click(screen.getByRole('tab', { name: '社保专项确认书' }));
    expect(await screen.findByText(/登记社保专项确认书留档/)).toBeVisible();
    expect(screen.queryByLabelText('其他原因具体说明')).not.toBeInTheDocument();

    // Select OTHER reason -> dynamic required detail input appears
    const reasonSelect = screen.getByRole('combobox', { name: '社保专项原因' });
    fireEvent.mouseDown(reasonSelect);
    fireEvent.click(await screen.findByText('其他原因（须手填说明）'));
    expect(await screen.findByLabelText('其他原因具体说明')).toBeVisible();

    // Attempt submit without other_reason_detail -> validation blocks API call
    fireEvent.click(screen.getByRole('button', { name: '登记留档确认书' }));
    expect(await screen.findByText('选择「其他原因」时必须填写具体说明')).toBeVisible();
    expect(post).not.toHaveBeenCalledWith(
      '/api/v1/hr/contract-scenarios/social-security-confirmations',
      expect.anything(),
    );
  });

  it('TC-13: PM part-time exception submission dialog submits to HR review and has no dispatch/seal actions', async () => {
    get.mockImplementation((url: string) => {
      if (url.includes('reconcile-capabilities')) {
        return Promise.resolve(ok({ can_reconcile: false, can_submit_part_time_exception: true }));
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

    fireEvent.click(await screen.findByRole('button', { name: '申请兼职签约' }));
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

  it('Audit P0: ContractPartTimeExceptionsTab resets mobile/ID across people and omits identity fields on REJECT', async () => {
    get.mockImplementation((url: string) => {
      if (url === '/api/v1/hr/contract-scenarios/part-time-exceptions') {
        return Promise.resolve(
          ok({
            total: 2,
            offset: 0,
            limit: 20,
            can_review: true,
            items: [
              {
                id: 101,
                project_id: 9,
                project_name: '项目一',
                external_subject_code: 'EXT-101',
                signer_name: '兼职甲',
                signer_identifier: 'ext:EXT-101',
                signer_mobile_masked: '',
                signer_id_masked: '',
                has_verified_identity: false,
                signer_address: '地址甲',
                company_id: 1,
                company_name: '重庆沐晨人工智能科技有限公司',
                pay_unit: 'DAILY',
                salary_amount: '200.00',
                reason: '原因甲',
                status: 'PENDING_HR_REVIEW',
                submitted_by_name: '项目经理',
                reviewed_by_name: '—',
                review_note: '',
                created_at: '2026-12-21T01:00:00Z',
                updated_at: '2026-12-21T01:00:00Z',
              },
              {
                id: 102,
                project_id: 9,
                project_name: '项目一',
                external_subject_code: 'EXT-102',
                signer_name: '兼职乙',
                signer_identifier: 'ext:EXT-102',
                signer_mobile_masked: '',
                signer_id_masked: '',
                has_verified_identity: false,
                signer_address: '地址乙',
                company_id: 1,
                company_name: '重庆沐晨人工智能科技有限公司',
                pay_unit: 'DAILY',
                salary_amount: '220.00',
                reason: '原因乙',
                status: 'PENDING_HR_REVIEW',
                submitted_by_name: '项目经理',
                reviewed_by_name: '—',
                review_note: '',
                created_at: '2026-12-21T01:05:00Z',
                updated_at: '2026-12-21T01:05:00Z',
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
    post.mockResolvedValue(ok({ id: 102, status: 'REJECTED' }));

    render(
      <ConfigProvider theme={{ token: { motion: false } }}>
        <ContractPartTimeExceptionsTab canDispatch onDispatchException={vi.fn()} />
      </ConfigProvider>,
    );

    const reviewButtons = await screen.findAllByRole('button', { name: '审核核实' });
    async function approvalFields(drawer: HTMLElement) {
      const form = within(drawer);
      // Form.useWatch mounts both controls after the drawer and decision field.
      await form.findByRole('radio', { name: '核实通过并批准', checked: true });
      const mobile = await form.findByPlaceholderText('输入新手机号或留空沿用已留存号码');
      const idNumber = await form.findByPlaceholderText('输入新身份证号或留空沿用已留存证件号');
      expect(mobile).toBeVisible();
      expect(idNumber).toBeVisible();
      return { mobile, idNumber };
    }
    // Open Person A and type mobile & ID
    fireEvent.click(reviewButtons[0]!);
    const drawerA = await screen.findByRole('dialog');
    const a = await approvalFields(drawerA);
    fireEvent.change(a.mobile, { target: { value: '13800001111' } });
    fireEvent.change(a.idNumber, { target: { value: '500101199901011111' } });
    expect(a.mobile).toHaveValue('13800001111');
    expect(a.idNumber).toHaveValue('500101199901011111');

    // Close Drawer A and open Person B -> mobile & ID MUST be empty (never leaked from A!)
    fireEvent.click(within(drawerA).getByRole('button', { name: 'Close' }));
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument());

    fireEvent.click(reviewButtons[1]!);
    const drawerB = await screen.findByRole('dialog');
    const b = await approvalFields(drawerB);
    expect(b.mobile).toHaveValue('');
    expect(b.idNumber).toHaveValue('');

    // Switch to REJECT -> submit ONLY decision & review_note (no identity/company/salary keys)
    fireEvent.click(within(drawerB).getByLabelText('驳回提报'));
    await waitFor(() => expect(b.mobile).not.toBeInTheDocument());
    expect(b.idNumber).not.toBeInTheDocument();
    fireEvent.change(within(drawerB).getByPlaceholderText('填写核实说明或驳回原因'), {
      target: { value: '不符合破例签约条件' },
    });
    fireEvent.click(within(drawerB).getByRole('button', { name: '提交审核结果' }));

    await waitFor(() =>
      expect(post).toHaveBeenCalledWith(
        '/api/v1/hr/contract-scenarios/part-time-exceptions/{request_id}/review',
        expect.objectContaining({
          params: { path: { request_id: 102 } },
          body: {
            decision: 'REJECT',
            review_note: '不符合破例签约条件',
          },
        }),
      ),
    );
    expect(Object.keys(post.mock.calls[0]![1].body).sort()).toEqual(['decision', 'review_note']);
  });

  it('Audit P1: ContractSpecialScenariosTab shows dual-doc preflight, clears stale plan on edit, displays dispatch card and per-row backfill results', async () => {
    get.mockImplementation((url: string) => {
      if (url === '/api/v1/hr/contract-scenarios/options') {
        return Promise.resolve(
          ok({
            companies: [
              { id: 1, name: '重庆沐晨人工智能科技有限公司', code: 'A' },
              { id: 2, name: '成都橙晨数据科技有限公司', code: 'B' },
            ],
            templates: [
              { id: 10, name: 'A公司解除协议模板', contract_type: '解除劳动合同协议' },
              { id: 20, name: 'B公司新劳动合同模板', contract_type: '劳动合同' },
            ],
          }),
        );
      }
      if (url === '/api/v1/hr/contract-scenarios/people/{person_id}/contracts') {
        return Promise.resolve(
          ok({
            person_id: 5,
            total: 2,
            items: [
              {
                id: 88,
                contract_type: '全职劳动合同',
                contract_category: 'MAIN',
                contract_category_label: '主合同',
                company_id: 1,
                company_name: '重庆沐晨人工智能科技有限公司',
                starts_on: '2025-01-01',
                ends_on: '2028-01-01',
                state: 'archived',
                state_label: '已归档',
                is_main: true,
                label: '全职劳动合同｜主合同｜重庆沐晨人工智能科技有限公司｜2025-01-01 ~ 2028-01-01｜已归档',
              },
              {
                id: 89,
                contract_type: '全职劳动合同',
                contract_category: 'MAIN',
                contract_category_label: '主合同',
                company_id: 1,
                company_name: '重庆沐晨人工智能科技有限公司',
                starts_on: '2026-01-01',
                ends_on: '2029-01-01',
                state: 'archived',
                state_label: '已归档',
                is_main: true,
                label: '全职劳动合同｜主合同｜重庆沐晨人工智能科技有限公司｜2026-01-01 ~ 2029-01-01｜已归档',
              },
            ],
          }),
        );
      }
      return Promise.resolve(ok({ total: 0, offset: 0, limit: 20, items: [] }));
    });

    post.mockImplementation((url: string) => {
      if (url === '/api/v1/hr/contract-batches/resolve-people') {
        return Promise.resolve(
          ok({
            matched: [
              {
                person_id: 5,
                employee_no: 'MCE-5',
                name: '王换签',
                company_id: 1,
                company_name: '重庆沐晨人工智能科技有限公司',
                department_name: '数据交付部',
                position_name: '工程师',
                employment_type: 'FULL_TIME',
                employment_status: 'EMPLOYED',
              },
            ],
            ambiguous: [],
            unmatched: [],
            duplicate_count: 0,
            total: 1,
            page: 1,
            page_size: 30,
          }),
        );
      }
      if (url === '/api/v1/hr/contract-scenarios/cross-company-resign/batch-preflight') {
        return Promise.resolve(
          ok({
            total_count: 1,
            sendable_count: 1,
            blocked_count: 0,
            items: [
              {
                person_id: 5,
                person_name: '王换签',
                employee_no: 'MCE-5',
                ok: true,
                original_contract_id: 88,
                original_contract_label:
                  '全职劳动合同｜主合同｜重庆沐晨人工智能科技有限公司｜2025-01-01 ~ 2028-01-01｜已归档',
                available_main_contracts: [],
                termination_company_id: 1,
                termination_company_name: '重庆沐晨人工智能科技有限公司',
                new_company_id: 2,
                new_company_name: '成都橙晨数据科技有限公司',
                blockers: [],
                termination_document: {
                  doc_role: 'TERMINATION',
                  contract_category: 'TERMINATION',
                  company_id: 1,
                  company_name: '重庆沐晨人工智能科技有限公司',
                  template_id: 10,
                  template_name: 'A公司解除协议模板',
                  template_version_no: 2,
                  blocked: false,
                  blockers: [],
                  missing_fields: [],
                  resolved_fields: {},
                },
                new_contract_document: {
                  doc_role: 'NEW_CONTRACT',
                  contract_category: 'MAIN',
                  company_id: 2,
                  company_name: '成都橙晨数据科技有限公司',
                  template_id: 20,
                  template_name: 'B公司新劳动合同模板',
                  template_version_no: 3,
                  blocked: false,
                  blockers: [],
                  missing_fields: [],
                  resolved_fields: {},
                },
              },
            ],
          }),
        );
      }
      if (url === '/api/v1/hr/contract-scenarios/cross-company-resign/batch-dispatch') {
        return Promise.resolve(
          ok({
            total_count: 1,
            dispatched_count: 1,
            skipped_count: 0,
            failed_count: 0,
            results: [
              {
                person_id: 5,
                person_name: '王换签',
                employee_no: 'MCE-5',
                cross_company_resign_group_id: 'ccr-group-999',
                batch_id: 77,
                termination_contract_id: 501,
                new_contract_id: 502,
                replayed: false,
              },
            ],
            skipped_items: [],
          }),
        );
      }
      if (url === '/api/v1/hr/contract-scenarios/historical-backfill') {
        return Promise.resolve(ok(backfillMockResponse));
      }
      return Promise.resolve(ok({}));
    });

    render(
      <ConfigProvider theme={{ token: { motion: false } }}>
        <ContractSpecialScenariosTab canDispatch canAddHistorical />
      </ConfigProvider>,
    );

    // Fill cross-company resign form via searchable multi-select employee selector
    fireEvent.mouseDown(await screen.findByLabelText('换签选择员工'));
    fireEvent.click(await screen.findByText(/王换签（MCE-5/));
    fireEvent.mouseDown(screen.getByLabelText('新合同甲方公司（公司 B）'));
    fireEvent.click(await screen.findByText('成都橙晨数据科技有限公司'));
    {
      const newStartsOn = screen.getByLabelText('新合同生效日（旧约于前一日止）');
      fireEvent.change(newStartsOn, { target: { value: '2027-01-01' } });
      fireEvent.keyDown(newStartsOn, { key: 'Enter' });
    }
    fireEvent.mouseDown(screen.getByLabelText('解除协议模板（公司 A）'));
    const termTplOpts = await screen.findAllByText('A公司解除协议模板（解除劳动合同协议）');
    fireEvent.click(termTplOpts[termTplOpts.length - 1]!);
    fireEvent.mouseDown(screen.getByLabelText('新劳动合同模板（公司 B）'));
    const newTplOpts = await screen.findAllByText('B公司新劳动合同模板（劳动合同）');
    fireEvent.click(newTplOpts[newTplOpts.length - 1]!);

    fireEvent.click(screen.getByRole('button', { name: '核对解除协议与新合同信息' }));
    expect(await screen.findByText('文书一：原公司 A 解除协议')).toBeVisible();
    expect(screen.getByText('文书二：新公司 B 新劳动合同')).toBeVisible();
    expect(screen.getByText('A公司解除协议模板（v2）')).toBeVisible();
    expect(screen.getByText('B公司新劳动合同模板（v3）')).toBeVisible();

    // Changing any field clears stale plan & disables confirm dispatch
    fireEvent.mouseDown(screen.getByLabelText('原签约公司 A'));
    const compAOpts = await screen.findAllByText('重庆沐晨人工智能科技有限公司', {
      selector: '.ant-select-item-option-content',
    });
    fireEvent.click(compAOpts[compAOpts.length - 1]!);
    await waitFor(() =>
      expect(screen.queryByText('文书一：原公司 A 解除协议')).not.toBeInTheDocument(),
    );
    expect(screen.getByRole('button', { name: /确认批量发起跨公司双文书/ })).toBeDisabled();

    // Re-preflight and dispatch -> persistent result card appears
    fireEvent.click(screen.getByRole('button', { name: '核对解除协议与新合同信息' }));
    expect(await screen.findByText('文书一：原公司 A 解除协议')).toBeVisible();
    fireEvent.click(screen.getByRole('button', { name: /确认批量发起跨公司双文书（1 人）/ }));
    expect(await screen.findByText('跨公司换签双文书发起结果')).toBeVisible();
    expect(screen.getByText('ccr-group-999')).toBeVisible();
    expect(screen.getByText('#501')).toBeVisible();
    expect(screen.getByText('#502')).toBeVisible();

    // Switch to historical backfill tab and verify per-row error & pending_review rendering
    fireEvent.click(screen.getByRole('tab', { name: '纸质扫描与历史补录' }));
    fireEvent.change(await screen.findByPlaceholderText('例如 MCE00001234'), {
      target: { value: 'MCE-5' },
    });
    fireEvent.change(await screen.findByLabelText('补录来源依据'), {
      target: { value: '纸质档整理补录' },
    });
    const signedAt = screen.getByLabelText('实际签署日期');
    fireEvent.mouseDown(signedAt);
    fireEvent.change(signedAt, { target: { value: '2026-12-24' } });
    fireEvent.keyDown(signedAt, { key: 'Enter' });
    fireEvent.click(screen.getByRole('button', { name: '提交补录' }));
    expect(await screen.findByText('已落库待核对：缺少明确签约主体公司')).toBeVisible();
    expect(screen.getByText('未在可见范围内匹配到对应员工')).toBeVisible();
  });

  it('requires actual signed date before submitting a historical main contract', async () => {
    get.mockImplementation((url: string) => {
      if (url === '/api/v1/hr/contract-scenarios/options') {
        return Promise.resolve(ok({ companies: [], templates: [] }));
      }
      return Promise.resolve(ok({}));
    });
    render(
      <ConfigProvider theme={{ token: { motion: false } }}>
        <ContractSpecialScenariosTab canDispatch canAddHistorical />
      </ConfigProvider>,
    );
    fireEvent.click(screen.getByRole('tab', { name: '纸质扫描与历史补录' }));
    fireEvent.change(await screen.findByPlaceholderText('例如 MCE00001234'), {
      target: { value: 'MCE-5' },
    });
    fireEvent.change(screen.getByLabelText('补录来源依据'), {
      target: { value: '纸质档整理补录' },
    });
    fireEvent.click(screen.getByRole('button', { name: '提交补录' }));
    expect(await screen.findByText('请选择实际签署日期')).toBeVisible();
    expect(
      post.mock.calls.some(([url]) =>
        String(url).includes('/contract-scenarios/historical-backfill'),
      ),
    ).toBe(false);
  });

  it('Audit R2 P2: clears stale ccPlan on failed re-preflight, catches form validation, and requires target_company_id when retention status is READY', async () => {
    let preflightCalls = 0;
    get.mockImplementation((url: string) => {
      if (url === '/api/v1/hr/contract-scenarios/options') {
        return Promise.resolve(
          ok({
            companies: [
              { id: 1, name: '重庆沐晨人工智能科技有限公司', code: 'A' },
              { id: 2, name: '成都橙晨数据科技有限公司', code: 'B' },
            ],
            templates: [
              { id: 10, name: 'A公司解除协议模板', contract_type: '解除劳动合同协议' },
              { id: 20, name: 'B公司新劳动合同模板', contract_type: '劳动合同' },
            ],
          }),
        );
      }
      if (url === '/api/v1/hr/contract-scenarios/intern-retentions') {
        return Promise.resolve(
          ok({
            total: 1,
            offset: 0,
            limit: 20,
            items: [
              {
                id: 22,
                person_id: 202,
                person_name: '陈无主体',
                employee_no: 'MCE-RET-22',
                approval_instance_key: 'APPR-RET-202',
                source_intern_contract_id: null,
                target_company_id: null,
                target_company_name: '',
                attendance_source: 'MANUAL_IMPORT',
                verified_effective_days: '65.25',
                overtime_hours_excluded: '0.00',
                deducted_months: '3.0000',
                suggested_probation_display: '/',
                confirmed_probation_months: '/',
                confirmed_regular_salary: '8500.00',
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
      if (url === '/api/v1/hr/contract-scenarios/people/{person_id}/contracts') {
        return Promise.resolve(
          ok({
            person_id: 5,
            total: 1,
            items: [
              {
                id: 88,
                contract_type: '全职劳动合同',
                contract_category: 'MAIN',
                contract_category_label: '主合同',
                company_id: 1,
                company_name: '重庆沐晨人工智能科技有限公司',
                starts_on: '2025-01-01',
                ends_on: '2028-01-01',
                state: 'archived',
                state_label: '已归档',
                is_main: true,
                label: '全职劳动合同｜主合同｜重庆沐晨人工智能科技有限公司｜2025-01-01 ~ 2028-01-01｜已归档',
              },
            ],
          }),
        );
      }
      return Promise.resolve(ok({ total: 0, offset: 0, limit: 20, items: [] }));
    });
    post.mockImplementation((url: string) => {
      if (url === '/api/v1/hr/contract-batches/resolve-people') {
        return Promise.resolve(
          ok({
            matched: [
              {
                person_id: 5,
                employee_no: 'MCE-5',
                name: '王换签',
                company_id: 1,
                company_name: '重庆沐晨人工智能科技有限公司',
                department_name: '数据交付部',
                position_name: '工程师',
                employment_type: 'FULL_TIME',
                employment_status: 'EMPLOYED',
              },
              {
                person_id: 6,
                employee_no: 'MCE-6',
                name: '赵换签',
                company_id: 1,
                company_name: '重庆沐晨人工智能科技有限公司',
                department_name: '数据交付部',
                position_name: '工程师',
                employment_type: 'FULL_TIME',
                employment_status: 'EMPLOYED',
              },
            ],
            ambiguous: [],
            unmatched: [],
            duplicate_count: 0,
            total: 2,
            page: 1,
            page_size: 30,
          }),
        );
      }
      if (url === '/api/v1/hr/contract-scenarios/cross-company-resign/batch-preflight') {
        preflightCalls += 1;
        if (preflightCalls === 1) {
          return Promise.resolve(
            ok({
              total_count: 1,
              sendable_count: 1,
              blocked_count: 0,
              items: [
                {
                  person_id: 5,
                  person_name: '王换签',
                  employee_no: 'MCE-5',
                  ok: true,
                  original_contract_id: 88,
                  original_contract_label:
                    '全职劳动合同｜主合同｜重庆沐晨人工智能科技有限公司｜2025-01-01 ~ 2028-01-01｜已归档',
                  available_main_contracts: [],
                  termination_company_id: 1,
                  termination_company_name: '重庆沐晨人工智能科技有限公司',
                  new_company_id: 2,
                  new_company_name: '成都橙晨数据科技有限公司',
                  blockers: [],
                  termination_document: {
                    doc_role: 'TERMINATION',
                    contract_category: 'TERMINATION',
                    company_id: 1,
                    company_name: '重庆沐晨人工智能科技有限公司',
                    template_id: 10,
                    template_name: 'A公司解除协议模板',
                    template_version_no: 2,
                    blocked: false,
                    blockers: [],
                    missing_fields: [],
                    resolved_fields: {},
                  },
                  new_contract_document: {
                    doc_role: 'NEW_CONTRACT',
                    contract_category: 'MAIN',
                    company_id: 2,
                    company_name: '成都橙晨数据科技有限公司',
                    template_id: 20,
                    template_name: 'B公司新劳动合同模板',
                    template_version_no: 3,
                    blocked: false,
                    blockers: [],
                    missing_fields: [],
                    resolved_fields: {},
                  },
                },
              ],
            }),
          );
        }
        return Promise.resolve({
          data: undefined,
          error: { detail: '主体签章配置失效' },
          response: new Response(null, { status: 422 }),
        });
      }
      return Promise.resolve(ok({}));
    });

    const { unmount } = render(
      <ConfigProvider theme={{ token: { motion: false } }}>
        <ContractSpecialScenariosTab canDispatch />
      </ConfigProvider>,
    );

    // 1) Clicking preflight on empty form handles validation rejection cleanly without API call
    fireEvent.click(await screen.findByRole('button', { name: '核对解除协议与新合同信息' }));
    expect(await screen.findByText('请至少选择 1 名员工')).toBeVisible();
    expect(post).not.toHaveBeenCalledWith(
      '/api/v1/hr/contract-scenarios/cross-company-resign/batch-preflight',
      expect.anything(),
    );

    // 2) Fill form -> first preflight succeeds -> confirm button enabled
    fireEvent.mouseDown(screen.getByLabelText('换签选择员工'));
    fireEvent.click(await screen.findByText(/王换签（MCE-5/));
    fireEvent.mouseDown(screen.getByLabelText('新合同甲方公司（公司 B）'));
    fireEvent.click(await screen.findByText('成都橙晨数据科技有限公司'));
    {
      const newStartsOn = screen.getByLabelText('新合同生效日（旧约于前一日止）');
      fireEvent.change(newStartsOn, { target: { value: '2027-01-01' } });
      fireEvent.keyDown(newStartsOn, { key: 'Enter' });
    }
    fireEvent.mouseDown(screen.getByLabelText('解除协议模板（公司 A）'));
    const termOpts = await screen.findAllByText('A公司解除协议模板（解除劳动合同协议）');
    fireEvent.click(termOpts[termOpts.length - 1]!);
    fireEvent.mouseDown(screen.getByLabelText('新劳动合同模板（公司 B）'));
    const newOpts = await screen.findAllByText('B公司新劳动合同模板（劳动合同）');
    fireEvent.click(newOpts[newOpts.length - 1]!);

    fireEvent.click(screen.getByRole('button', { name: '核对解除协议与新合同信息' }));
    expect(await screen.findByText('文书一：原公司 A 解除协议')).toBeVisible();
    expect(
      screen.getByRole('button', { name: /确认批量发起跨公司双文书（1 人）/ }),
    ).not.toBeDisabled();

    // 3) Second preflight fails -> stale ccPlan cleared & confirm disabled; editing clears error
    fireEvent.click(screen.getByRole('button', { name: '核对解除协议与新合同信息' }));
    expect(await screen.findByText('主体签章配置失效')).toBeVisible();
    expect(screen.queryByText('文书一：原公司 A 解除协议')).not.toBeInTheDocument();
    expect(screen.getByRole('button', { name: /确认批量发起跨公司双文书/ })).toBeDisabled();

    fireEvent.mouseDown(screen.getByLabelText('换签选择员工'));
    fireEvent.click(await screen.findByText(/赵换签（MCE-6/));
    await waitFor(() =>
      expect(screen.queryByText('主体签章配置失效')).not.toBeInTheDocument(),
    );
    unmount();

    // 4) ContractInternRetentionTab requires target_company_id when status is READY
    render(
      <ConfigProvider theme={{ token: { motion: false } }}>
        <ContractInternRetentionTab canDispatch onDispatchDraft={vi.fn()} />
      </ConfigProvider>,
    );
    expect(await screen.findByText('陈无主体')).toBeVisible();
    fireEvent.click(screen.getByRole('button', { name: '核定编辑' }));
    const drawer = await screen.findByRole('dialog');
    fireEvent.click(within(drawer).getByRole('button', { name: '保存核定' }));
    expect(await within(drawer).findByText('请选择目标签约主体公司')).toBeVisible();
    expect(patch).not.toHaveBeenCalled();
  });

  it('P1-FE-5 & P2-14: preserves PER_HOUR/PER_MONTH pay_unit on review, deduplicates status filter, and falls back unknown pay_unit', async () => {
    get.mockImplementation((url: string) => {
      if (url === '/api/v1/hr/contract-scenarios/options') {
        return Promise.resolve(
          ok({
            companies: [{ id: 1, name: '重庆沐晨科技有限公司' }],
            templates: [],
          }),
        );
      }
      if (url === '/api/v1/hr/contract-scenarios/part-time-exceptions') {
        return Promise.resolve(
          ok({
            total: 3,
            offset: 0,
            limit: 20,
            items: [
              {
                id: 301,
                project_id: 10,
                project_name: '标注项目A',
                company_id: 1,
                company_name: '重庆沐晨科技有限公司',
                signer_name: '时薪兼职甲',
                external_subject_code: 'EXT-301',
                has_verified_identity: true,
                signer_mobile_masked: '138****0001',
                signer_id_masked: '5001**********1234',
                signer_address: '重庆渝北',
                pay_unit: 'PER_HOUR',
                salary_amount: '50.00',
                reason: '客户要求签约',
                submitted_by_name: '张PM',
                status: 'PENDING_HR_REVIEW',
                review_note: '',
              },
              {
                id: 302,
                project_id: 10,
                project_name: '标注项目A',
                company_id: 1,
                company_name: '重庆沐晨科技有限公司',
                signer_name: '月薪兼职丙',
                external_subject_code: 'EXT-302',
                has_verified_identity: true,
                signer_mobile_masked: '138****0002',
                signer_id_masked: '5001**********5678',
                signer_address: '重庆渝北',
                pay_unit: 'PER_MONTH',
                salary_amount: '4500.00',
                reason: '客户要求签约',
                submitted_by_name: '张PM',
                status: 'PENDING_HR_REVIEW',
                review_note: '',
              },
              {
                id: 303,
                project_id: 10,
                project_name: '标注项目A',
                company_id: 1,
                company_name: '重庆沐晨科技有限公司',
                signer_name: '未知单位乙',
                external_subject_code: 'EXT-303',
                has_verified_identity: true,
                signer_mobile_masked: '138****0003',
                signer_id_masked: '5001**********9012',
                signer_address: '重庆渝北',
                pay_unit: 'CUSTOM_UNIT',
                salary_amount: '3000.00',
                reason: '客户要求签约',
                submitted_by_name: '张PM',
                status: 'PENDING_HR_REVIEW',
                review_note: '',
              },
            ],
          }),
        );
      }
      return Promise.resolve(ok({ total: 0, offset: 0, limit: 20, items: [] }));
    });
    post.mockResolvedValue(ok({ id: 301, status: 'APPROVED' }));

    render(
      <ConfigProvider theme={{ token: { motion: false } }}>
        <ContractPartTimeExceptionsTab canDispatch onDispatchException={vi.fn()} />
      </ConfigProvider>,
    );

    expect(await screen.findByText('时薪兼职甲')).toBeVisible();
    // Unknown pay_unit displays 按约定 rather than raw code
    expect(screen.getByText('按约定 ¥3000.00')).toBeVisible();

    // Status filter dropdown only shows canonical PENDING_HR_REVIEW (no duplicate 待审核)
    fireEvent.mouseDown(screen.getByRole('combobox', { name: '筛选兼职签约状态' }));
    expect(await screen.findByText('待人事审核', { selector: '.ant-select-item-option-content' })).toBeInTheDocument();
    expect(screen.queryByText('待审核', { selector: '.ant-select-item-option-content' })).not.toBeInTheDocument();

    // 1) Open review drawer for PER_HOUR row -> payload preserves HOURLY (not DAILY)
    const reviewButtons = screen.getAllByRole('button', { name: '审核核实' });
    fireEvent.click(reviewButtons[0]!);
    const drawer1 = await screen.findByRole('dialog');
    fireEvent.click(within(drawer1).getByRole('button', { name: '提交审核结果' }));

    await waitFor(() =>
      expect(post).toHaveBeenCalledWith(
        '/api/v1/hr/contract-scenarios/part-time-exceptions/{request_id}/review',
        expect.objectContaining({
          params: { path: { request_id: 301 } },
          body: expect.objectContaining({
            decision: 'APPROVE',
            pay_unit: 'HOURLY',
          }),
        }),
      ),
    );

    // 2) Open review drawer for PER_MONTH row -> payload preserves MONTHLY (not DAILY)
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument());
    const reloadedReviewBtns = await screen.findAllByRole('button', { name: '审核核实' });
    fireEvent.click(reloadedReviewBtns[1]!);
    const drawer2 = await screen.findByRole('dialog');
    fireEvent.click(within(drawer2).getByRole('button', { name: '提交审核结果' }));

    await waitFor(() =>
      expect(post).toHaveBeenCalledWith(
        '/api/v1/hr/contract-scenarios/part-time-exceptions/{request_id}/review',
        expect.objectContaining({
          params: { path: { request_id: 302 } },
          body: expect.objectContaining({
            decision: 'APPROVE',
            pay_unit: 'MONTHLY',
          }),
        }),
      ),
    );
  });

  it('DEEP-L02: resets social security confirmation form cleanly after submit without flashing required errors or retaining note', async () => {
    get.mockImplementation((url: string) => {
      if (url === '/api/v1/hr/contract-scenarios/options') {
        return Promise.resolve(
          ok({
            companies: [{ id: 1, name: '重庆沐晨人工智能科技有限公司', code: 'A' }],
            templates: [],
          }),
        );
      }
      return Promise.resolve(ok({ total: 0, offset: 0, limit: 20, items: [] }));
    });
    post.mockImplementation((url: string) => {
      if (url === '/api/v1/hr/contract-batches/resolve-people') {
        return Promise.resolve(
          ok({
            total: 1,
            page: 1,
            limit: 50,
            matched: [{ person_id: 88, name: '社保测试员', employee_no: 'MCE-SS88' }],
            unmatched: [],
          }),
        );
      }
      if (url === '/api/v1/hr/contract-scenarios/social-security-confirmations/batch-create') {
        return Promise.resolve(
          ok({
            total_count: 1,
            succeeded_count: 1,
            failed_count: 0,
            succeeded_items: [{ contract_id: 501, person_id: 88 }],
            failed_items: [],
          }),
        );
      }
      return Promise.resolve(ok({}));
    });

    render(
      <ConfigProvider theme={{ token: { motion: false } }}>
        <ContractSpecialScenariosTab canDispatch />
      </ConfigProvider>,
    );

    fireEvent.click(await screen.findByRole('tab', { name: '社保专项确认书' }));
    const personCombo = await screen.findByRole('combobox', { name: '社保确认书选择员工' });
    fireEvent.mouseDown(personCombo);
    fireEvent.change(personCombo, { target: { value: '社保测试员' } });
    fireEvent.click(
      await screen.findByText('社保测试员（MCE-SS88）', {
        selector: '.ant-select-item-option-content',
      }),
    );

    const deadlineInput = screen.getByLabelText('资料提交期限');
    fireEvent.mouseDown(deadlineInput);
    fireEvent.change(deadlineInput, { target: { value: '2027-01-15' } });
    fireEvent.keyDown(deadlineInput, { key: 'Enter', code: 'Enter' });

    const noteInput = screen.getByPlaceholderText('补充沟通进展或资料补齐约定');
    fireEvent.change(noteInput, { target: { value: '上一条残留备注说明' } });
    expect(noteInput).toHaveValue('上一条残留备注说明');

    fireEvent.click(screen.getByRole('button', { name: '登记留档确认书' }));

    await waitFor(() =>
      expect(post).toHaveBeenCalledWith(
        '/api/v1/hr/contract-scenarios/social-security-confirmations/batch-create',
        expect.objectContaining({
          body: expect.objectContaining({
            person_ids: [88],
            material_deadline: '2027-01-15',
            note: '上一条残留备注说明',
          }),
        }),
      ),
    );

    await waitFor(() =>
      expect(screen.getByPlaceholderText('补充沟通进展或资料补齐约定')).toHaveValue(''),
    );
    expect(screen.queryByText('请搜索并选择员工')).not.toBeInTheDocument();
    expect(screen.queryByText('请选择资料提交期限')).not.toBeInTheDocument();
  });

  it('supports paste-list bulk add, skip-blocked cross-company batch dispatch, and partial-failure social security batch create', async () => {
    get.mockImplementation((url: string) => {
      if (url === '/api/v1/hr/contract-scenarios/options') {
        return Promise.resolve(
          ok({
            companies: [
              { id: 1, name: '重庆沐晨人工智能科技有限公司', code: 'A' },
              { id: 2, name: '成都橙晨数据科技有限公司', code: 'B' },
            ],
            templates: [
              { id: 10, name: 'A公司解除协议模板', contract_type: '解除劳动合同协议' },
              { id: 20, name: 'B公司新劳动合同模板', contract_type: '劳动合同' },
            ],
          }),
        );
      }
      return Promise.resolve(ok({ total: 0, offset: 0, limit: 20, items: [] }));
    });
    post.mockImplementation((url: string, opts?: { body?: Record<string, unknown> }) => {
      if (url === '/api/v1/hr/contract-batches/resolve-people') {
        const rawLines = opts?.body?.raw_lines as string[] | undefined;
        if (rawLines && rawLines.length > 0) {
          return Promise.resolve(
            ok({
              matched: [
                { person_id: 11, name: '批量甲', employee_no: 'MCE-B11', department_name: '交付部' },
                { person_id: 12, name: '批量乙', employee_no: 'MCE-B12', department_name: '交付部' },
              ],
              ambiguous: [],
              unmatched: ['查无此人'],
              duplicate_count: 0,
              total: 2,
            }),
          );
        }
        return Promise.resolve(ok({ matched: [], ambiguous: [], unmatched: [], total: 0 }));
      }
      if (url === '/api/v1/hr/contract-scenarios/cross-company-resign/batch-preflight') {
        return Promise.resolve(
          ok({
            total_count: 2,
            sendable_count: 1,
            blocked_count: 1,
            items: [
              {
                person_id: 11,
                person_name: '批量甲',
                employee_no: 'MCE-B11',
                ok: true,
                original_contract_id: 101,
                original_contract_label: '劳动合同｜主合同｜公司A｜2026-01-01 ~ 2028-12-31｜已签署',
                available_main_contracts: [],
                termination_company_id: 1,
                termination_company_name: '重庆沐晨人工智能科技有限公司',
                new_company_id: 2,
                new_company_name: '成都橙晨数据科技有限公司',
                blockers: [],
                termination_document: null,
                new_contract_document: null,
              },
              {
                person_id: 12,
                person_name: '批量乙',
                employee_no: 'MCE-B12',
                ok: false,
                original_contract_id: null,
                original_contract_label: '',
                available_main_contracts: [],
                termination_company_id: null,
                termination_company_name: '',
                new_company_id: 2,
                new_company_name: '成都橙晨数据科技有限公司',
                blockers: ['未找到有效原主合同'],
                termination_document: null,
                new_contract_document: null,
              },
            ],
          }),
        );
      }
      if (url === '/api/v1/hr/contract-scenarios/cross-company-resign/batch-dispatch') {
        return Promise.resolve(
          ok({
            total_count: 2,
            dispatched_count: 1,
            skipped_count: 1,
            failed_count: 0,
            results: [
              {
                person_id: 11,
                person_name: '批量甲',
                employee_no: 'MCE-B11',
                cross_company_resign_group_id: 'grp-batch-11',
                batch_id: 901,
                termination_contract_id: 911,
                new_contract_id: 912,
                replayed: false,
              },
            ],
            skipped_items: [
              {
                person_id: 12,
                person_name: '批量乙',
                employee_no: 'MCE-B12',
                reason: '未找到有效原主合同',
              },
            ],
          }),
        );
      }
      if (url === '/api/v1/hr/contract-scenarios/social-security-confirmations/batch-create') {
        return Promise.resolve(
          ok({
            total_count: 2,
            succeeded_count: 1,
            failed_count: 1,
            succeeded_items: [{ contract_id: 701, person_id: 11 }],
            failed_items: [
              {
                person_id: 12,
                person_name: '批量乙',
                employee_no: 'MCE-B12',
                error_message: '社保专项确认书甲方与当前有效主合同主体不一致，已拦截',
              },
            ],
          }),
        );
      }
      return Promise.resolve(ok({}));
    });

    render(
      <ConfigProvider theme={{ token: { motion: false } }}>
        <ContractSpecialScenariosTab canDispatch />
      </ConfigProvider>,
    );

    // 1) Cross-company tab: paste list -> matched 2 + unmatched 1 -> apply -> preflight -> skip blocked -> dispatch
    fireEvent.click(await screen.findByRole('button', { name: '粘贴姓名 / 工号批量添加' }));
    const pasteModal = await screen.findByRole('dialog');
    fireEvent.change(await within(pasteModal).findByLabelText('粘贴员工姓名或工号列表'), {
      target: { value: 'MCE-B11\nMCE-B12\n查无此人' },
    });
    fireEvent.click(within(pasteModal).getByRole('button', { name: '识别名单' }));
    expect(await within(pasteModal).findByText('查无此人')).toBeInTheDocument();
    const applyCrossBtn = await within(pasteModal).findByRole('button', {
      name: '加入已选名单（2 人）',
    });
    expect(applyCrossBtn).toBeInTheDocument();
    fireEvent.click(applyCrossBtn);
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument());
    expect(await screen.findByText('已选 2 人')).toBeInTheDocument();

    fireEvent.mouseDown(screen.getByLabelText('新合同甲方公司（公司 B）'));
    fireEvent.click(await screen.findByText('成都橙晨数据科技有限公司'));
    const startsOn = screen.getByLabelText('新合同生效日（旧约于前一日止）');
    fireEvent.change(startsOn, { target: { value: '2027-01-01' } });
    fireEvent.keyDown(startsOn, { key: 'Enter' });
    fireEvent.mouseDown(screen.getByLabelText('解除协议模板（公司 A）'));
    const tOpts = await screen.findAllByText('A公司解除协议模板（解除劳动合同协议）');
    fireEvent.click(tOpts[tOpts.length - 1]!);
    fireEvent.mouseDown(screen.getByLabelText('新劳动合同模板（公司 B）'));
    const nOpts = await screen.findAllByText('B公司新劳动合同模板（劳动合同）');
    fireEvent.click(nOpts[nOpts.length - 1]!);

    fireEvent.click(screen.getByRole('button', { name: '核对解除协议与新合同信息' }));
    expect(await screen.findByText(/共 2 人，可发起 1 人，暂不可发起 1 人/)).toBeVisible();
    const dispatchBtn = screen.getByRole('button', { name: /确认批量发起跨公司双文书（1 人）/ });
    expect(dispatchBtn).toBeDisabled();

    fireEvent.click(screen.getByRole('checkbox', { name: /跳过暂不可发起人员（1 人）/ }));
    expect(dispatchBtn).not.toBeDisabled();
    fireEvent.click(dispatchBtn);

    expect(await screen.findByText('grp-batch-11')).toBeVisible();
    expect(screen.getByText('已跳过 / 失败人员明细')).toBeVisible();

    // 2) Social security tab: paste 2 people -> dynamic button -> partial failure feedback card
    fireEvent.click(screen.getByRole('tab', { name: '社保专项确认书' }));
    const pasteBtns = await screen.findAllByRole('button', { name: '粘贴姓名 / 工号批量添加' });
    fireEvent.click(pasteBtns[pasteBtns.length - 1]!);
    const ssModal = await screen.findByRole('dialog');
    fireEvent.change(await within(ssModal).findByLabelText('粘贴员工姓名或工号列表'), {
      target: { value: 'MCE-B11\nMCE-B12' },
    });
    fireEvent.click(within(ssModal).getByRole('button', { name: '识别名单' }));
    const applySsBtn = await within(ssModal).findByRole('button', {
      name: '加入已选名单（2 人）',
    });
    expect(applySsBtn).toBeInTheDocument();
    fireEvent.click(applySsBtn);
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument());

    const deadlineInput = screen.getByLabelText('资料提交期限');
    fireEvent.mouseDown(deadlineInput);
    fireEvent.change(deadlineInput, { target: { value: '2027-02-01' } });
    fireEvent.keyDown(deadlineInput, { key: 'Enter', code: 'Enter' });

    const ssSubmitBtn = screen.getByRole('button', { name: '批量登记留档（2 人）' });
    fireEvent.click(ssSubmitBtn);

    expect(await screen.findByText('社保专项确认书批量登记结果')).toBeVisible();
    expect(
      screen.getByText('社保专项确认书甲方与当前有效主合同主体不一致，已拦截'),
    ).toBeVisible();
    // Only failed person remains selected (1 人)
    await waitFor(() =>
      expect(screen.getByRole('button', { name: '登记留档确认书' })).toBeVisible(),
    );
  });

  it('L-02: social security confirmation submit clears note and resets cleanly with zero validation errors', async () => {
    get.mockImplementation((url: string) => {
      if (url === '/api/v1/hr/contract-scenarios/options') {
        return Promise.resolve(
          ok({
            companies: [{ id: 1, name: '重庆沐晨人工智能科技有限公司', code: 'MC' }],
            templates: [],
          }),
        );
      }
      return Promise.resolve(ok({ total: 0, offset: 0, limit: 20, items: [] }));
    });
    post.mockImplementation((url: string) => {
      if (url === '/api/v1/hr/contract-batches/resolve-people') {
        return Promise.resolve(
          ok({
            matched: [
              {
                person_id: 301,
                name: '社保测试人',
                employee_no: 'MCE-SS01',
                department_name: '交付部',
                position_name: '标注专员',
                employment_status: 'EMPLOYED',
              },
            ],
            ambiguous: [],
            unmatched: [],
            duplicate_count: 0,
            total: 1,
            page: 1,
            page_size: 20,
          }),
        );
      }
      if (url === '/api/v1/hr/contract-scenarios/social-security-confirmations/batch-create') {
        return Promise.resolve(
          ok({
            total_count: 1,
            succeeded_count: 1,
            failed_count: 0,
            succeeded_items: [{ person_id: 301, confirmation_id: 901 }],
            failed_items: [],
          }),
        );
      }
      return Promise.resolve(ok({}));
    });

    const { container } = render(
      <ConfigProvider theme={{ token: { motion: false } }}>
        <ContractSpecialScenariosTab canDispatch />
      </ConfigProvider>,
    );

    fireEvent.click(await screen.findByRole('tab', { name: '社保专项确认书' }));
    const pasteBtns = await screen.findAllByRole('button', { name: '粘贴姓名 / 工号批量添加' });
    fireEvent.click(pasteBtns[pasteBtns.length - 1]!);
    const ssModal = await screen.findByRole('dialog');
    fireEvent.change(await within(ssModal).findByLabelText('粘贴员工姓名或工号列表'), {
      target: { value: 'MCE-SS01' },
    });
    fireEvent.click(within(ssModal).getByRole('button', { name: '识别名单' }));
    fireEvent.click(await within(ssModal).findByRole('button', { name: '加入已选名单（1 人）' }));
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument());

    const deadlineInput = screen.getByLabelText('资料提交期限');
    fireEvent.mouseDown(deadlineInput);
    fireEvent.change(deadlineInput, { target: { value: '2027-03-01' } });
    fireEvent.keyDown(deadlineInput, { key: 'Enter', code: 'Enter' });

    const noteInput = screen.getByLabelText('备注说明（可选）');
    fireEvent.change(noteInput, { target: { value: '已约定下周五前补齐停保证明' } });
    expect(noteInput).toHaveValue('已约定下周五前补齐停保证明');

    fireEvent.click(screen.getByRole('button', { name: '登记留档确认书' }));

    await waitFor(() =>
      expect(post).toHaveBeenCalledWith(
        '/api/v1/hr/contract-scenarios/social-security-confirmations/batch-create',
        expect.objectContaining({
          body: expect.objectContaining({
            person_ids: [301],
            note: '已约定下周五前补齐停保证明',
          }),
        }),
      ),
    );

    await waitFor(() => expect(screen.getByLabelText('备注说明（可选）')).toHaveValue(''));
    expect(screen.getAllByText('已选 0 人').length).toBeGreaterThanOrEqual(2);
    expect(container.querySelectorAll('.ant-form-item-explain-error')).toHaveLength(0);
    expect(screen.queryByText('请搜索并选择员工')).not.toBeInTheDocument();
    expect(screen.queryByText('请选择资料提交期限')).not.toBeInTheDocument();
  });
});
