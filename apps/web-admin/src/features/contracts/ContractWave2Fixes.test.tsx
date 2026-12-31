import { afterEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { ContractInternRetentionTab } from './ContractInternRetentionTab';
import { CertificateRecordsTab } from './CertificateRecordsTab';
import { ContractDispatchBatchesTab } from './ContractDispatchBatchesTab';
import { ContractPartTimeExceptionsTab } from './ContractPartTimeExceptionsTab';
import { ContractSpecialScenariosTab } from './ContractSpecialScenariosTab';
import { CertificateTemplatesTab } from './CertificateTemplatesTab';
import { ContractDispatchRulesTab } from './ContractDispatchRulesTab';
import { ContractTemplatesTab } from './ContractTemplatesTab';
import { contractDispatchApi } from './contractDispatchApi';
import { contractScenariosApi } from './contractScenariosApi';
import { certificatesApi } from './certificatesApi';
import { contractTemplatesApi } from './contractTemplatesApi';

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

describe('Wave 2 P1 + P2 contract & certificate fixes', () => {
  it('P1-1: ContractInternRetentionTab provides 新建留任核定 entry with searchable employee selector', async () => {
    vi.spyOn(contractScenariosApi, 'listInternRetentions').mockResolvedValue({
      total: 0,
      offset: 0,
      limit: 20,
      items: [],
    });
    vi.spyOn(contractScenariosApi, 'options').mockResolvedValue({
      companies: [{ id: 1, name: '重庆沐晨人工智能科技有限公司', code: 'MC' }],
      templates: [],
    });
    vi.spyOn(contractDispatchApi, 'resolvePeople').mockResolvedValue({
      matched: [
        {
          person_id: 201,
          employee_no: 'MCE2001',
          name: '林实习',
          company_id: 1,
          company_name: '重庆沐晨人工智能科技有限公司',
          department_name: '数据交付部',
          position_name: '数据标注实习生',
          employment_type: 'INTERN',
          employment_status: 'EMPLOYED',
        },
      ],
      ambiguous: [],
      unmatched: [],
      duplicate_count: 0,
      total: 1,
      page: 1,
      page_size: 30,
    });
    vi.spyOn(contractScenariosApi, 'listPersonContracts').mockResolvedValue({
      person_id: 201,
      total: 1,
      items: [
        {
          id: 901,
          contract_type: '实习生协议',
          contract_category: 'MAIN',
          contract_category_label: '主合同',
          company_id: 1,
          company_name: '重庆沐晨人工智能科技有限公司',
          starts_on: '2026-06-01',
          ends_on: '2026-12-31',
          state: 'archived',
          state_label: '已归档',
          is_main: true,
          label: '实习生协议｜主合同｜重庆沐晨人工智能科技有限公司｜2026-06-01 ~ 2026-12-31｜已归档',
        },
      ],
    });
    const createSpy = vi.spyOn(contractScenariosApi, 'createInternRetention').mockResolvedValue({
      id: 88,
      person_id: 201,
      person_name: '林实习',
      employee_no: 'MCE2001',
      approval_instance_key: 'FEISHU-RET-88',
      source_intern_contract_id: 901,
      target_company_id: 1,
      target_company_name: '重庆沐晨人工智能科技有限公司',
      attendance_source: 'MANUAL_IMPORT',
      attendance_period_start: null,
      attendance_period_end: null,
      attendance_period_key: '',
      verified_effective_days: '65.25',
      overtime_hours_excluded: '0.00',
      deducted_months: '3.00',
      suggested_probation_display: '/',
      confirmed_probation_months: '',
      confirmed_regular_salary: null,
      confirmed_probation_salary: null,
      agreed_start_date: null,
      status: 'DRAFT',
      dispatch_batch_id: null,
      dispatched_contract_id: null,
      field_overrides: {},
      created: true,
      created_at: '2026-12-23T00:00:00Z',
      updated_at: '2026-12-23T00:00:00Z',
    });

    render(<ContractInternRetentionTab canDispatch onDispatchDraft={vi.fn()} />);

    // Accurate copy (no false auto-sync claim)
    expect(screen.getByText(/支持手动新建留任核定记录/)).toBeTruthy();
    const openBtn = await screen.findByRole('button', { name: '新建留任核定' });
    fireEvent.click(openBtn);

    await waitFor(() => {
      expect(screen.getByText('新建实习留任核定')).toBeTruthy();
      expect(contractDispatchApi.resolvePeople).toHaveBeenCalled();
    });

    // No raw numeric person_id field label
    expect(screen.queryByText('员工 ID')).toBeNull();
    expect(screen.getByText('选择实习生')).toBeTruthy();

    // Fill approval key and pick employee
    const empSelect = screen.getByLabelText('选择留任实习生');
    fireEvent.mouseDown(empSelect);
    const opt = await screen.findByText(/林实习（MCE2001/);
    fireEvent.click(opt);

    const approvalInput = screen.getByPlaceholderText(/FEISHU-RETENTION/);
    fireEvent.change(approvalInput, { target: { value: 'FEISHU-RET-88' } });

    fireEvent.click(screen.getByRole('button', { name: '创建核定记录' }));
    await waitFor(() => {
      expect(createSpy).toHaveBeenCalledWith(
        expect.objectContaining({
          person_id: 201,
          approval_instance_key: 'FEISHU-RET-88',
        }),
      );
    });
  });

  it('P1-2 & P2-1: CertificateRecordsTab exposes reverify action, resignation trigger, and applications sub-tab', async () => {
    vi.spyOn(certificatesApi, 'listRecords').mockResolvedValue({
      total: 1,
      offset: 0,
      limit: 20,
      can_issue: true,
      items: [
        {
          id: 501,
          batch_id: null,
          person_id: 101,
          person_name: '王离职',
          employee_no: 'MCE3001',
          application_id: 701,
          application_no: '',
          application_source: 'RESIGNATION_AUTO',
          certificate_type: '全职离职证明',
          company_id: 1,
          company_name: '重庆沐晨人工智能科技有限公司',
          source_contract_id: 11,
          template_id: null,
          template_name: '',
          template_version_id: null,
          template_version_no: null,
          baseplate_id: null,
          baseplate_name: '',
          issue_date: '2026-12-23',
          has_pdf: false,
          pdf_sha256: '',
          delivery_channel: 'FEISHU_BOT',
          status: 'NEEDS_REVIEW',
          skip_or_block_reason: '缺少已发布模板',
          latest_message_id: '',
          latest_sent_at: null,
          verified_receive_id_masked: '',
          latest_error_code: '',
          latest_error_message: '',
          attempt_count: 0,
          can_retry: false,
          can_reverify: true,
          can_query_delivery: false,
          created_by_name: '管理员',
          created_at: '2026-12-23T00:00:00Z',
          updated_at: '2026-12-23T00:00:00Z',
          attempts: [],
        },
      ],
    });
    vi.spyOn(certificatesApi, 'listApplications').mockResolvedValue({
      total: 1,
      offset: 0,
      limit: 20,
      items: [
        {
          id: 701,
          person_id: 101,
          person_name: '王离职',
          employee_no: 'MCE3001',
          certificate_type: '在职证明',
          application_no: 'CERT-2026-999',
          source_channel: 'HR_MANUAL_EVIDENCE',
          approval_status: 'APPROVED',
          evidence_note: '飞书单号核验通过',
          applicable_period_start: null,
          applicable_period_end: null,
          is_approval_readonly: false,
          application_fields: {},
          created_by_name: '人事甲',
          created_at: '2026-12-23T00:00:00Z',
        },
      ],
    });
    const reverifySpy = vi.spyOn(certificatesApi, 'reverifyRecord').mockResolvedValue({
      id: 501,
      batch_id: null,
      person_id: 101,
      person_name: '王离职',
      employee_no: 'MCE3001',
      application_id: 701,
      application_no: '',
      application_source: 'RESIGNATION_AUTO',
      certificate_type: '全职离职证明',
      company_id: 1,
      company_name: '重庆沐晨人工智能科技有限公司',
      source_contract_id: 11,
      template_id: 21,
      template_name: '离职证明模板',
      template_version_id: 31,
      template_version_no: 1,
      baseplate_id: 11,
      baseplate_name: '底板',
      issue_date: '2026-12-23',
      has_pdf: false,
      pdf_sha256: '',
      delivery_channel: 'FEISHU_BOT',
      status: 'QUEUED',
      skip_or_block_reason: '',
      latest_message_id: '',
      latest_sent_at: null,
      verified_receive_id_masked: '',
      latest_error_code: '',
      latest_error_message: '',
      attempt_count: 0,
      can_retry: false,
      can_reverify: false,
      can_query_delivery: false,
      created_by_name: '管理员',
      created_at: '2026-12-23T00:00:00Z',
      updated_at: '2026-12-23T00:00:00Z',
      attempts: [],
    });

    render(<CertificateRecordsTab canIssue />);

    const reverifyBtn = await screen.findByText('重新核验并重发');
    fireEvent.click(reverifyBtn);
    await waitFor(() => {
      expect(reverifySpy).toHaveBeenCalledWith(501);
    });

    // Resignation trigger entry exists
    expect(screen.getByRole('button', { name: '离职证明核验/触发' })).toBeTruthy();

    // Applications sub-tab renders listApplications result
    const appTab = await screen.findByText(/证明申请记录/);
    fireEvent.click(appTab);
    await waitFor(() => {
      expect(screen.getByText('CERT-2026-999')).toBeTruthy();
    });
  });

  it('P1-5: ContractDispatchBatchesTab shows 重试发单 & 退回原申请 on failed batch item', async () => {
    vi.spyOn(contractDispatchApi, 'listBatches').mockResolvedValue({
      total: 1,
      offset: 0,
      limit: 20,
      items: [
        {
          id: 77,
          idempotency_key: 'k-77',
          entry_source: 'CONTRACT_MANAGEMENT',
          selection_mode: 'UNIFIED_TEMPLATE',
          default_template_id: 1,
          default_template_name: '标准劳动合同',
          sample_person_id: 101,
          preview_fingerprint: 'fp',
          confirmed_scope_summary: {},
          total_count: 1,
          queued_count: 0,
          dispatched_count: 0,
          failed_count: 1,
          needs_review_count: 0,
          skipped_count: 0,
          signed_count: 0,
          created_by_name: '人事甲',
          created_at: '2026-12-23T00:00:00Z',
          updated_at: '2026-12-23T00:00:00Z',
        },
      ],
    });
    const detailPayload = {
      id: 77,
      idempotency_key: 'k-77',
      entry_source: 'CONTRACT_MANAGEMENT',
      selection_mode: 'UNIFIED_TEMPLATE',
      default_template_id: 1,
      default_template_name: '标准劳动合同',
      sample_person_id: 101,
      preview_fingerprint: 'fp',
      confirmed_scope_summary: {},
      total_count: 1,
      queued_count: 0,
      dispatched_count: 0,
      failed_count: 1,
      needs_review_count: 0,
      skipped_count: 0,
      signed_count: 0,
      created_by_name: '人事甲',
      created_at: '2026-12-23T00:00:00Z',
      updated_at: '2026-12-23T00:00:00Z',
      items: [
        {
          id: 771,
          person_id: 101,
          employee_no: 'MCE101',
          person_name: '赵失败',
          onboarding_id: null,
          renewal_id: null,
          intern_retention_draft_id: 88,
          part_time_exception_request_id: null,
          replaces_contract_id: null,
          scene: 'CONVERSION',
          company_id: 1,
          company_name: '重庆沐晨人工智能科技有限公司',
          template_id: 1,
          template_name: '标准劳动合同',
          template_version_id: 2,
          template_version_no: 1,
          contract_id: 301,
          contract_state: 'failed',
          task_id: '',
          item_status: 'FAILED',
          error_code: 'FADADA_BAD_REQ',
          error_message: '法大大参数异常',
          template_switch_reason: '',
          can_get_signing_url: false,
          can_cancel_signing: false,
          can_retry: true,
          can_rollback_source: true,
          created_at: '2026-12-23T00:00:00Z',
          updated_at: '2026-12-23T00:00:00Z',
        },
      ],
    };
    vi.spyOn(contractDispatchApi, 'getBatchDetail').mockResolvedValue(detailPayload);
    const retrySpy = vi
      .spyOn(contractDispatchApi, 'retryBatchItem')
      .mockResolvedValue(detailPayload);

    render(<ContractDispatchBatchesTab canDispatch />);
    fireEvent.click(await screen.findByText('查看明细'));

    const retryBtn = await screen.findByText('重试发单');
    expect(screen.getByText('退回原申请')).toBeTruthy();
    fireEvent.click(retryBtn);
    await waitFor(() => {
      expect(retrySpy).toHaveBeenCalledWith(77, 771);
    });
  });

  it('P1-3 & P2-2 & P2-3: ContractSpecialScenariosTab replaces raw IDs, renders cross-company missing fields, and clarifies social security archive copy', async () => {
    vi.spyOn(contractScenariosApi, 'options').mockResolvedValue({
      companies: [
        { id: 1, name: '公司A', code: 'A' },
        { id: 2, name: '公司B', code: 'B' },
      ],
      templates: [
        { id: 11, name: '解除协议模板', contract_type: '解除协议', current_version_no: 1 },
        { id: 12, name: '新劳动合同模板', contract_type: '劳动合同', current_version_no: 1 },
      ],
    });
    vi.spyOn(contractDispatchApi, 'resolvePeople').mockResolvedValue({
      matched: [
        {
          person_id: 101,
          employee_no: 'MCE1001',
          name: '张换签',
          company_id: 1,
          company_name: '公司A',
          department_name: '研发部',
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
    });
    vi.spyOn(contractScenariosApi, 'listPersonContracts').mockResolvedValue({
      person_id: 101,
      total: 1,
      items: [
        {
          id: 501,
          contract_type: '全职劳动合同',
          contract_category: 'MAIN',
          contract_category_label: '主合同',
          company_id: 1,
          company_name: '公司A',
          starts_on: '2025-01-01',
          ends_on: '2028-01-01',
          state: 'archived',
          state_label: '已归档',
          is_main: true,
          label: '全职劳动合同｜主合同｜公司A｜2025-01-01 ~ 2028-01-01｜已归档',
        },
      ],
    });
    vi.spyOn(contractScenariosApi, 'listSocialSecurityConfirmations').mockResolvedValue({
      total: 1,
      offset: 0,
      limit: 20,
      items: [
        {
          contract_id: 601,
          person_id: 101,
          person_name: '张换签',
          employee_no: 'MCE1001',
          company_id: 1,
          company_name: '公司A',
          contract_category: 'SPECIAL_CONFIRMATION',
          contract_type: '社保专项确认书',
          labor_relation_stage: 'ESTABLISHED',
          reason_code: 'PRIOR_EMPLOYER_NOT_STOPPED',
          reason_label: '原单位未停保',
          other_reason_detail: '',
          material_deadline: '2026-12-31',
          template_id: null,
          created_at: '2026-12-23T00:00:00Z',
        },
      ],
    });
    vi.spyOn(contractScenariosApi, 'listMissingMainContracts').mockResolvedValue({
      total: 1,
      offset: 0,
      limit: 20,
      items: [
        {
          person_id: 102,
          employee_no: 'MCE1002',
          name: '李缺合同',
          employment_type: 'FULL_TIME',
          employment_status: 'EMPLOYED',
          company_id: 1,
          company_name: '公司A',
          department_name: '研发部',
          hire_date: '2026-01-01',
          reason: '在职缺少主合同',
        },
      ],
    });

    render(<ContractSpecialScenariosTab canDispatch canAddHistorical />);

    // No raw numeric ID labels or §1.3 jargon
    await waitFor(() => {
      expect(screen.getByText('跨公司换签分体独立用章规则')).toBeTruthy();
    });
    expect(screen.queryByText('员工 ID')).toBeNull();
    expect(screen.queryByText(/原主合同 ID/)).toBeNull();
    expect(screen.queryByText(/§1\.3/)).toBeNull();

    // Switch to Social Security Confirmation tab -> clear archive wording + 查看详情
    fireEvent.click(screen.getByRole('tab', { name: '社保专项确认书' }));
    await waitFor(() => {
      expect(screen.getByRole('button', { name: '登记留档确认书' })).toBeTruthy();
      expect(screen.getByText('查看详情')).toBeTruthy();
    });
    fireEvent.click(screen.getByText('查看详情'));
    await waitFor(() => {
      expect(screen.getByText('社保专项确认书留档详情：张换签')).toBeTruthy();
    });

    // Switch to Missing Main Contracts -> FULL_TIME translated to 全职
    fireEvent.click(screen.getByRole('tab', { name: '应签缺主合同提醒' }));
    await waitFor(() => {
      expect(screen.getByText('全职')).toBeTruthy();
    });
    expect(screen.queryByText('FULL_TIME')).toBeNull();
  });

  it('P1-4 & P2-4: ContractTemplatesTab & CertificateTemplatesTab support 发布为当前版本 and 变量速查', async () => {
    const baseVer = {
      template_id: 10,
      source_file_path: 'hr/contract-templates/tpl_1/v1.docx',
      declared_variables: ['员工姓名'],
      field_mappings: [],
      detected_anchors: {},
      sign_anchors_snapshot: {},
      enable_cross_page_seal_snapshot: false,
      cross_page_seal_config_snapshot: {},
      default_term_config_snapshot: {},
      inspection_ok: true,
      inspection_errors: [],
      created_by_id: 1,
      created_by_name: '管理员',
    };
    const baseTpl = {
      id: 10,
      code: 'tpl_1',
      name: '标准劳动合同',
      contract_type: '劳动合同',
      status: 'PUBLISHED',
      current_version_id: 101,
      current_version_no: 1,
      signing_order: 'EMPLOYEE_FIRST',
      enable_cross_page_seal: false,
      cross_page_seal_config: {},
      sign_anchors: {},
      default_term_config: {},
      allow_manual_select: true,
      active_rule_count: 0,
      total_rule_count: 0,
      version_count: 2,
      can_delete: false,
      updated_by_name: '管理员',
      created_at: '2026-12-20T00:00:00Z',
      updated_at: '2026-12-20T00:00:00Z',
    };
    vi.spyOn(contractTemplatesApi, 'listTemplates').mockResolvedValue({
      total: 1,
      page: 1,
      page_size: 20,
      contract_types: ['劳动合同'],
      items: [baseTpl],
    });
    vi.spyOn(contractTemplatesApi, 'variables').mockResolvedValue({
      groups: [],
      items: [],
      default_sign_anchors: {},
      deprecated_variables: [],
    });
    vi.spyOn(contractTemplatesApi, 'getTemplate').mockResolvedValue({
      ...baseTpl,
      current_version: {
        ...baseVer,
        id: 101,
        version_no: 1,
        file_name: 'v1.docx',
        file_sha256: 'a',
        change_note: '初版',
        created_at: '2026-12-20T00:00:00Z',
      },
      versions: [
        {
          ...baseVer,
          id: 102,
          version_no: 2,
          file_name: 'v2.docx',
          file_sha256: 'b',
          change_note: '新版待发',
          created_at: '2026-12-21T00:00:00Z',
        },
        {
          ...baseVer,
          id: 101,
          version_no: 1,
          file_name: 'v1.docx',
          file_sha256: 'a',
          change_note: '初版',
          created_at: '2026-12-20T00:00:00Z',
        },
      ],
    });

    const { unmount } = render(<ContractTemplatesTab canManage />);
    fireEvent.click(await screen.findByText('查看与配置'));
    await waitFor(() => {
      expect(screen.getByText('发布为当前版本')).toBeTruthy();
    });
    unmount();

    // CertificateTemplatesTab 变量速查 button opens drawer
    vi.spyOn(certificatesApi, 'listBaseplates').mockResolvedValue({
      total: 0,
      items: [],
      company_options: [{ id: 1, name: '公司A', code: 'A' }],
    });
    vi.spyOn(certificatesApi, 'listTemplates').mockResolvedValue({
      total: 0,
      offset: 0,
      limit: 20,
      items: [],
    });
    vi.spyOn(certificatesApi, 'variables').mockResolvedValue({
      groups: [{ key: 'person', label: '员工信息' }],
      items: [
        {
          name: '员工姓名',
          placeholder: '{{员工姓名}}',
          group: 'person',
          group_label: '员工信息',
          source_type: 'system',
          resolver_key: 'person.name',
          description: '员工真实姓名',
          format_rule: '',
          mock_value: '张三',
          default_required: true,
          default_empty_display: '',
        },
      ],
      default_certificate_types: ['在职证明'],
    });

    render(<CertificateTemplatesTab canManage />);
    fireEvent.click(await screen.findByRole('button', { name: '变量速查' }));
    await waitFor(() => {
      expect(screen.getByText('证明模板可用字段速查')).toBeTruthy();
      expect(screen.getByText('{{员工姓名}}')).toBeTruthy();
    });
  });

  it('P2-5: ContractPartTimeExceptionsTab displays stored masked mobile and ID in review drawer', async () => {
    vi.spyOn(contractScenariosApi, 'listPartTimeExceptions').mockResolvedValue({
      total: 1,
      offset: 0,
      limit: 20,
      can_review: true,
      items: [
        {
          id: 91,
          project_id: 1,
          project_name: '标注项目甲',
          external_subject_id: null,
          external_subject_code: '',
          signer_name: '陈兼职',
          signer_identifier: 'ext_91',
          signer_mobile_masked: '138****8000',
          signer_id_masked: '5001**********1234',
          has_verified_identity: true,
          signer_address: '重庆市渝北区',
          company_id: 1,
          company_name: '公司A',
          pay_unit: 'DAILY',
          salary_amount: '220.00',
          reason: '短期支援',
          status: 'PENDING_HR_REVIEW',
          submitted_by_name: '项目经理甲',
          reviewed_by_name: '—',
          review_note: '',
          dispatched_contract_id: null,
          created_at: '2026-12-23T00:00:00Z',
          updated_at: '2026-12-23T00:00:00Z',
        },
      ],
    });
    vi.spyOn(contractScenariosApi, 'options').mockResolvedValue({
      companies: [{ id: 1, name: '公司A', code: 'A' }],
      templates: [],
    });

    render(<ContractPartTimeExceptionsTab canDispatch onDispatchException={vi.fn()} />);
    fireEvent.click(await screen.findByText('审核核实'));
    await waitFor(() => {
      expect(screen.getByText('已留存脱敏手机号')).toBeTruthy();
      expect(screen.getByText('138****8000')).toBeTruthy();
      expect(screen.getByText('已留存脱敏身份证号')).toBeTruthy();
      expect(screen.getByText('5001**********1234')).toBeTruthy();
    });
  });

  it('P1-3: Cross-company resign renders editable inputs for missing_fields and passes overrides on re-preflight', async () => {
    vi.spyOn(contractScenariosApi, 'options').mockResolvedValue({
      companies: [
        { id: 1, name: '公司A', code: 'A' },
        { id: 2, name: '公司B', code: 'B' },
      ],
      templates: [
        { id: 11, name: '解除协议模板', contract_type: '解除协议', current_version_no: 1 },
        { id: 12, name: '新劳动合同模板', contract_type: '劳动合同', current_version_no: 1 },
      ],
    });
    vi.spyOn(contractDispatchApi, 'resolvePeople').mockResolvedValue({
      matched: [
        {
          person_id: 101,
          employee_no: 'MCE1001',
          name: '张换签',
          company_id: 1,
          company_name: '公司A',
          department_name: '研发部',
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
    });
    vi.spyOn(contractScenariosApi, 'listPersonContracts').mockResolvedValue({
      person_id: 101,
      total: 1,
      items: [
        {
          id: 501,
          contract_type: '全职劳动合同',
          contract_category: 'MAIN',
          contract_category_label: '主合同',
          company_id: 1,
          company_name: '公司A',
          starts_on: '2025-01-01',
          ends_on: '2028-01-01',
          state: 'archived',
          state_label: '已归档',
          is_main: true,
          label: '全职劳动合同｜主合同｜公司A｜2025-01-01 ~ 2028-01-01｜已归档',
        },
      ],
    });
    vi.spyOn(contractScenariosApi, 'listSocialSecurityConfirmations').mockResolvedValue({
      total: 0,
      offset: 0,
      limit: 20,
      items: [],
    });
    vi.spyOn(contractScenariosApi, 'listMissingMainContracts').mockResolvedValue({
      total: 0,
      offset: 0,
      limit: 20,
      items: [],
    });
    const preflightSpy = vi
      .spyOn(contractScenariosApi, 'preflightCrossCompanyResignBatch')
      .mockResolvedValueOnce({
        total_count: 1,
        sendable_count: 0,
        blocked_count: 1,
        items: [
          {
            person_id: 101,
            person_name: '张换签',
            employee_no: 'MCE1001',
            ok: false,
            original_contract_id: 501,
            original_contract_label: '全职劳动合同｜主合同｜公司A｜2025-01-01 ~ 2028-01-01｜已归档',
            available_main_contracts: [
              {
                id: 501,
                contract_type: '全职劳动合同',
                contract_category: 'MAIN',
                contract_category_label: '主合同',
                company_id: 1,
                company_name: '公司A',
                starts_on: '2025-01-01',
                ends_on: '2028-01-01',
                state: 'archived',
                state_label: '已归档',
                is_main: true,
                label: '全职劳动合同｜主合同｜公司A｜2025-01-01 ~ 2028-01-01｜已归档',
              },
            ],
            termination_company_id: 1,
            termination_company_name: '公司A',
            new_company_id: 2,
            new_company_name: '公司B',
            blockers: ['缺少必填字段：解除原因'],
            termination_document: {
              doc_role: 'TERMINATION',
              contract_category: 'TERMINATION',
              company_id: 1,
              company_name: '公司A',
              signing_entity_config_id: 1,
              template_id: 11,
              template_name: '解除协议模板',
              template_version_id: 111,
              template_version_no: 1,
              contract_type: '解除协议',
              blocked: true,
              blockers: ['缺少必填字段：解除原因'],
              missing_fields: ['解除原因'],
              resolved_fields: {},
            },
            new_contract_document: {
              doc_role: 'NEW_CONTRACT',
              contract_category: 'MAIN',
              company_id: 2,
              company_name: '公司B',
              signing_entity_config_id: 2,
              template_id: 12,
              template_name: '新劳动合同模板',
              template_version_id: 121,
              template_version_no: 1,
              contract_type: '劳动合同',
              blocked: false,
              blockers: [],
              missing_fields: [],
              resolved_fields: {},
            },
          },
        ],
      })
      .mockResolvedValueOnce({
        total_count: 1,
        sendable_count: 1,
        blocked_count: 0,
        items: [
          {
            person_id: 101,
            person_name: '张换签',
            employee_no: 'MCE1001',
            ok: true,
            original_contract_id: 501,
            original_contract_label: '全职劳动合同｜主合同｜公司A｜2025-01-01 ~ 2028-01-01｜已归档',
            available_main_contracts: [],
            termination_company_id: 1,
            termination_company_name: '公司A',
            new_company_id: 2,
            new_company_name: '公司B',
            blockers: [],
            termination_document: {
              doc_role: 'TERMINATION',
              contract_category: 'TERMINATION',
              company_id: 1,
              company_name: '公司A',
              signing_entity_config_id: 1,
              template_id: 11,
              template_name: '解除协议模板',
              template_version_id: 111,
              template_version_no: 1,
              contract_type: '解除协议',
              blocked: false,
              blockers: [],
              missing_fields: [],
              resolved_fields: { 解除原因: '跨主体换签协商解除' },
            },
            new_contract_document: {
              doc_role: 'NEW_CONTRACT',
              contract_category: 'MAIN',
              company_id: 2,
              company_name: '公司B',
              signing_entity_config_id: 2,
              template_id: 12,
              template_name: '新劳动合同模板',
              template_version_id: 121,
              template_version_no: 1,
              contract_type: '劳动合同',
              blocked: false,
              blockers: [],
              missing_fields: [],
              resolved_fields: {},
            },
          },
        ],
      });

    render(<ContractSpecialScenariosTab canDispatch />);

    fireEvent.mouseDown(await screen.findByLabelText('换签选择员工'));
    fireEvent.click(await screen.findByText(/张换签（MCE1001/));
    fireEvent.mouseDown(screen.getByLabelText('新合同甲方公司（公司 B）'));
    fireEvent.click(await screen.findByText('公司B'));
    fireEvent.change(screen.getByLabelText('新合同生效日（旧约于前一日止）'), {
      target: { value: '2027-01-01' },
    });
    fireEvent.mouseDown(screen.getByLabelText('解除协议模板（公司 A）'));
    const tOpts = await screen.findAllByText('解除协议模板（解除协议）');
    fireEvent.click(tOpts[tOpts.length - 1]!);
    fireEvent.mouseDown(screen.getByLabelText('新劳动合同模板（公司 B）'));
    const nOpts = await screen.findAllByText('新劳动合同模板（劳动合同）');
    fireEvent.click(nOpts[nOpts.length - 1]!);

    // First preflight returns missing_fields: ['解除原因'] -> input rendered, confirm disabled
    fireEvent.click(screen.getByRole('button', { name: '核对解除协议与新合同信息' }));
    const missingInput = await screen.findByLabelText('文书一：原公司 A 解除协议-解除原因');
    expect(screen.getByRole('button', { name: /确认批量发起跨公司双文书/ })).toBeDisabled();

    // Fill missing field & re-preflight -> per_person_overrides passed, confirm enabled
    fireEvent.change(missingInput, { target: { value: '跨主体换签协商解除' } });
    fireEvent.click(screen.getByRole('button', { name: '核对解除协议与新合同信息' }));
    await waitFor(() => {
      expect(preflightSpy).toHaveBeenLastCalledWith(
        expect.objectContaining({
          per_person_overrides: {
            '101': expect.objectContaining({
              termination_field_overrides: { 解除原因: '跨主体换签协商解除' },
            }),
          },
        }),
      );
      expect(screen.getByRole('button', { name: /确认批量发起跨公司双文书（1 人）/ })).not.toBeDisabled();
    });
  });

  it('Frontend P2-1 & P2-4: CertificateRecordsTab translates APPROVAL_SYNC and hides duplicate records toolbar on applications tab', async () => {
    vi.spyOn(certificatesApi, 'listRecords').mockResolvedValue({
      total: 0,
      offset: 0,
      limit: 20,
      can_issue: true,
      items: [],
    });
    vi.spyOn(certificatesApi, 'listApplications').mockResolvedValue({
      total: 1,
      offset: 0,
      limit: 20,
      items: [
        {
          id: 801,
          person_id: 101,
          person_name: '李同步',
          employee_no: 'MCE4001',
          certificate_type: '在职证明',
          application_no: 'FS-SYNC-001',
          source_channel: 'APPROVAL_SYNC',
          approval_status: 'APPROVED',
          evidence_note: '',
          applicable_period_start: null,
          applicable_period_end: null,
          is_approval_readonly: true,
          application_fields: {},
          created_by_name: '系统',
          created_at: '2026-12-23T00:00:00Z',
        },
      ],
    });

    render(<CertificateRecordsTab canIssue />);
    // On records tab, records search input is visible
    expect(screen.getByLabelText('搜索员工或申请单号')).toBeTruthy();

    // Switch to applications tab -> records filter bar hidden & APPROVAL_SYNC translated to 中文
    fireEvent.click(await screen.findByText(/证明申请记录/));
    await waitFor(() => {
      expect(screen.getByText('FS-SYNC-001')).toBeTruthy();
      expect(screen.getByText('飞书审批同步')).toBeTruthy();
      expect(screen.queryByLabelText('搜索员工或申请单号')).toBeNull();
    });
  });

  it('Frontend P2-2: ContractDispatchRulesTab translates template status extra labels to Chinese', async () => {
    vi.spyOn(contractTemplatesApi, 'listRules').mockResolvedValue({
      total: 0,
      items: [],
      shadow_warnings: [],
      company_options: [{ id: 1, code: 'MC', name: '重庆沐晨人工智能科技有限公司', extra: '' }],
      department_options: [],
      position_options: [],
      employment_type_options: [{ value: 'FULL_TIME', label: '全职' }],
      template_options: [
        { id: 10, code: 'tpl_1', name: '草稿合同模板', extra: 'DRAFT' },
        { id: 11, code: 'tpl_2', name: '已停用模板', extra: 'DISABLED' },
      ],
    });

    render(<ContractDispatchRulesTab canManage />);
    fireEvent.click(await screen.findByRole('button', { name: '新建发送规则' }));

    const tplSelect = await screen.findByLabelText('绑定合同模板');
    fireEvent.mouseDown(tplSelect);
    await waitFor(() => {
      expect(screen.getByText('草稿合同模板（tpl_1 / 草稿）')).toBeTruthy();
      expect(screen.getByText('已停用模板（tpl_2 / 已停用）')).toBeTruthy();
      expect(screen.queryByText(/DRAFT/)).toBeNull();
    });
  });

  it('Frontend P2-5: ContractDispatchBatchesTab clears retry error alert when closing or switching batches', async () => {
    vi.spyOn(contractDispatchApi, 'listBatches').mockResolvedValue({
      total: 1,
      offset: 0,
      limit: 20,
      items: [
        {
          id: 91,
          idempotency_key: 'k-91',
          entry_source: 'CONTRACT_MANAGEMENT',
          selection_mode: 'UNIFIED_TEMPLATE',
          default_template_id: 1,
          default_template_name: '标准劳动合同',
          sample_person_id: 101,
          preview_fingerprint: 'fp',
          confirmed_scope_summary: {},
          total_count: 1,
          queued_count: 0,
          dispatched_count: 0,
          failed_count: 1,
          needs_review_count: 0,
          skipped_count: 0,
          signed_count: 0,
          created_by_name: '人事甲',
          created_at: '2026-12-23T00:00:00Z',
          updated_at: '2026-12-23T00:00:00Z',
        },
      ],
    });
    vi.spyOn(contractDispatchApi, 'getBatchDetail').mockResolvedValue({
      id: 91,
      idempotency_key: 'k-91',
      entry_source: 'CONTRACT_MANAGEMENT',
      selection_mode: 'UNIFIED_TEMPLATE',
      default_template_id: 1,
      default_template_name: '标准劳动合同',
      sample_person_id: 101,
      preview_fingerprint: 'fp',
      confirmed_scope_summary: {},
      total_count: 1,
      queued_count: 0,
      dispatched_count: 0,
      failed_count: 1,
      needs_review_count: 0,
      skipped_count: 0,
      signed_count: 0,
      created_by_name: '人事甲',
      created_at: '2026-12-23T00:00:00Z',
      updated_at: '2026-12-23T00:00:00Z',
      items: [
        {
          id: 911,
          person_id: 101,
          employee_no: 'MCE101',
          person_name: '测试失败',
          onboarding_id: null,
          renewal_id: null,
          intern_retention_draft_id: null,
          part_time_exception_request_id: null,
          replaces_contract_id: null,
          scene: 'ONBOARDING',
          company_id: 1,
          company_name: '公司A',
          template_id: 1,
          template_name: '标准劳动合同',
          template_version_id: 2,
          template_version_no: 1,
          contract_id: 301,
          contract_state: 'failed',
          task_id: '',
          item_status: 'FAILED',
          error_code: 'FADADA_BAD_REQ',
          error_message: '参数错误',
          template_switch_reason: '',
          can_get_signing_url: false,
          can_cancel_signing: false,
          can_retry: true,
          can_rollback_source: false,
          created_at: '2026-12-23T00:00:00Z',
          updated_at: '2026-12-23T00:00:00Z',
        },
      ],
    });
    vi.spyOn(contractDispatchApi, 'retryBatchItem').mockRejectedValue(
      new Error('同员工已存在另一条在途合同，请勿重复重试'),
    );

    render(<ContractDispatchBatchesTab canDispatch />);
    fireEvent.click(await screen.findByText('查看明细'));
    fireEvent.click(await screen.findByText('重试发单'));

    expect(await screen.findByText('同员工已存在另一条在途合同，请勿重复重试')).toBeTruthy();

    // Re-open / close drawer -> stale error alert must be cleared
    fireEvent.click(screen.getByRole('button', { name: 'Close' }));
    fireEvent.click(await screen.findByText('查看明细'));
    await waitFor(() => {
      expect(screen.queryByText('同员工已存在另一条在途合同，请勿重复重试')).toBeNull();
    });
  });
});
