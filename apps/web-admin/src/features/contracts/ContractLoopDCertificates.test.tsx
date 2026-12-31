import { setImmediate } from 'node:timers/promises';
import { afterAll, afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { CertificateBatchDispatchModal } from './CertificateBatchDispatchModal';
import { CertificateRecordsTab } from './CertificateRecordsTab';
import { CertificateTemplatesTab } from './CertificateTemplatesTab';
import { ContractTemplatesTab } from './ContractTemplatesTab';
import { HrContractsWorkspace } from './HrContractsWorkspace';
import { SchoolDocumentsTab } from './SchoolDocumentsTab';
import { TemplateFieldMappingsEditor } from './TemplateFieldMappingsEditor';
import {
  CERTIFICATE_LOCKED_SYSTEM_VARS,
  type TemplateFieldMappingItem,
} from './templateFieldMappings';
import { contractDispatchApi } from './contractDispatchApi';
import { contractTemplatesApi } from './contractTemplatesApi';
import { certificatesApi } from './certificatesApi';
import { PersonContractsPanel } from '../hr/PersonContractsPanel';

describe('MMOS 2.18.0 Loop D Frontend Components', () => {
  beforeEach(() => {
    vi.restoreAllMocks();
    if (!URL.createObjectURL) {
      Object.defineProperty(URL, 'createObjectURL', {
        writable: true,
        value: vi.fn(() => 'blob:mock-pdf'),
      });
    } else {
      vi.spyOn(URL, 'createObjectURL').mockReturnValue('blob:mock-pdf');
    }
    if (!URL.revokeObjectURL) {
      Object.defineProperty(URL, 'revokeObjectURL', {
        writable: true,
        value: vi.fn(),
      });
    } else {
      vi.spyOn(URL, 'revokeObjectURL').mockImplementation(() => undefined);
    }
  });

  // React schedules passive effects with setImmediate. Drain them before jsdom drops window.
  afterAll(async () => {
    await setImmediate();
  });

  afterEach(() => {
    cleanup();
  });

  it('TemplateFieldMappingsEditor locks controlled system fields and supports adding custom manual variables', () => {
    const onChange = vi.fn();
    const initial: TemplateFieldMappingItem[] = [
      {
        var: '员工姓名',
        source: 'system',
        required: true,
        default_value: '',
        empty_display: '',
        format: '',
      },
      {
        var: '证明用途',
        source: 'manual',
        required: true,
        default_value: '',
        empty_display: '',
        format: '',
      },
    ];
    render(
      <TemplateFieldMappingsEditor
        value={initial}
        onChange={onChange}
        lockedSystemVars={CERTIFICATE_LOCKED_SYSTEM_VARS}
        allowApplicationSource
      />,
    );

    expect(screen.getByText('{{员工姓名}}')).toBeTruthy();
    expect(screen.getByText('{{证明用途}}')).toBeTruthy();
    // Locked system var default_value input is disabled
    const lockedInput = screen.getByLabelText('默认值-员工姓名') as HTMLInputElement;
    expect(lockedInput.disabled).toBe(true);
    // Custom manual var default_value input is editable
    const manualInput = screen.getByLabelText('默认值-证明用途') as HTMLInputElement;
    expect(manualInput.disabled).toBe(false);

    fireEvent.change(screen.getByLabelText('新增自定义字段名'), {
      target: { value: '自定义备注' },
    });
    fireEvent.click(screen.getByRole('button', { name: '添加自定义字段' }));
    expect(onChange).toHaveBeenCalledWith(
      expect.arrayContaining([
        expect.objectContaining({ var: '自定义备注', source: 'manual', required: true }),
      ]),
    );
  });

  it('CertificateTemplatesTab distinguishes preview with and without a baseplate', async () => {
    vi.spyOn(certificatesApi, 'listBaseplates').mockResolvedValue({
      total: 0,
      items: [],
      company_options: [{ id: 1, name: '重庆沐晨人工智能科技有限公司', code: 'MC' }],
    });
    const template = {
      id: 21,
      code: 'mc_in_service',
      name: '沐晨在职证明标准版',
      company_id: 1,
      company_name: '重庆沐晨人工智能科技有限公司',
      certificate_type: '在职证明',
      baseplate_id: null,
      baseplate_name: '',
      baseplate_status: '',
      status: 'DRAFT' as const,
      current_version_id: 31,
      current_version_no: 1,
      allow_manual_select: true,
      version_count: 1,
      can_delete: true,
      updated_by_name: '管理员',
      created_at: '2026-12-20T09:00:00Z',
      updated_at: '2026-12-20T09:00:00Z',
    };
    vi.spyOn(certificatesApi, 'listTemplates').mockResolvedValue({
      total: 1,
      offset: 0,
      limit: 100,
      items: [template],
    });
    vi.spyOn(certificatesApi, 'variables').mockResolvedValue({
      groups: [],
      items: [],
      default_certificate_types: ['在职证明'],
    });
    vi.spyOn(certificatesApi, 'getTemplate').mockResolvedValue({
      template,
      versions: [
        {
          id: 31,
          template_id: 21,
          version_no: 1,
          file_name: 'in_service.docx',
          file_sha256: 'hash',
          change_note: '',
          inspection_ok: true,
          inspection_errors: [],
          baseplate_id: null,
          baseplate_name: '',
          created_by_name: '管理员',
          created_at: '2026-12-20T09:00:00Z',
          declared_variables: [],
          field_mappings: [],
          inspection_warnings: [],
        },
      ],
    });
    vi.spyOn(certificatesApi, 'previewTemplatePdf').mockResolvedValue({
      blob: new Blob(['%PDF-1.4'], { type: 'application/pdf' }),
      pages: 1,
      baseplateApplied: false,
      baseplateSource: 'NONE',
    });

    render(<CertificateTemplatesTab canManage />);
    await waitFor(() => expect(screen.getByText('沐晨在职证明标准版')).toBeTruthy());
    fireEvent.click(screen.getByRole('button', { name: '查看与配置' }));
    const drawer = await screen.findByRole('dialog');
    fireEvent.click(within(drawer).getByRole('button', { name: '试填预览 PDF' }));
    expect(
      await screen.findByText(/未绑定预盖章底板.*不能作为可发送成品/),
    ).toBeInTheDocument();
  });

  it('CertificateTemplatesTab renders baseplates and templates with internal-only baseplate notice', async () => {
    vi.spyOn(certificatesApi, 'listBaseplates').mockResolvedValue({
      total: 1,
      items: [
        {
          id: 11,
          code: 'mc_bp_2026',
          name: '重庆沐晨红头底板',
          company_id: 1,
          company_name: '重庆沐晨人工智能科技有限公司',
          file_name: 'mc_bp.pdf',
          file_sha256: 'abc',
          file_type: 'PDF',
          status: 'APPROVED',
          approved_by_name: '管理员',
          approved_at: '2026-12-20T09:00:00Z',
          created_by_name: '管理员',
          created_at: '2026-12-20T08:00:00Z',
          updated_at: '2026-12-20T09:00:00Z',
        },
      ],
      company_options: [{ id: 1, name: '重庆沐晨人工智能科技有限公司', code: 'MC' }],
    });
    vi.spyOn(certificatesApi, 'listTemplates').mockResolvedValue({
      total: 1,
      offset: 0,
      limit: 100,
      items: [
        {
          id: 21,
          code: 'mc_in_service',
          name: '沐晨在职证明标准版',
          company_id: 1,
          company_name: '重庆沐晨人工智能科技有限公司',
          certificate_type: '在职证明',
          baseplate_id: 11,
          baseplate_name: '重庆沐晨红头底板',
          baseplate_status: 'APPROVED',
          status: 'PUBLISHED',
          current_version_id: 31,
          current_version_no: 1,
          allow_manual_select: true,
          version_count: 1,
          can_delete: false,
          updated_by_name: '管理员',
          created_at: '2026-12-20T09:00:00Z',
          updated_at: '2026-12-20T09:00:00Z',
        },
      ],
    });
    vi.spyOn(certificatesApi, 'variables').mockResolvedValue({
      groups: [],
      items: [],
      default_certificate_types: ['在职证明', '收入证明', '全职离职证明', '实习证明'],
    });

    const onBatch = vi.fn();
    render(
      <CertificateTemplatesTab
        canManage
        canIssue
        onBatchDispatchTemplate={onBatch}
      />,
    );

    await waitFor(() => {
      expect(screen.getByText('沐晨在职证明标准版')).toBeTruthy();
      expect(screen.getAllByText('重庆沐晨红头底板').length).toBeGreaterThan(0);
    });
    expect(screen.getByText(/绝不向员工开放下载/)).toBeTruthy();

    fireEvent.click(screen.getByRole('button', { name: '批量发送' }));
    expect(onBatch).toHaveBeenCalledWith(expect.objectContaining({ id: 21 }));
  });

  it('CertificateBatchDispatchModal enforces Feishu-only banner, 5-step flow, and sample preview before dispatch', async () => {
    vi.spyOn(certificatesApi, 'dispatchOptions').mockResolvedValue({
      total: 1,
      items: [
        {
          id: 21,
          code: 'mc_in_service',
          name: '沐晨在职证明标准版',
          company_id: 1,
          company_name: '重庆沐晨人工智能科技有限公司',
          certificate_type: '在职证明',
          baseplate_id: 11,
          baseplate_name: '重庆沐晨红头底板',
          current_version_id: 31,
          current_version_no: 1,
          declared_variables: ['员工姓名', '公司名称', '证明用途'],
          field_mappings: [],
        },
      ],
    });
    vi.spyOn(contractDispatchApi, 'resolvePeople').mockResolvedValue({
      matched: [
        {
          person_id: 101,
          employee_no: 'MCE1001',
          name: '张三',
          department_name: '数据中心',
          position_name: '标注工程师',
          employment_status: 'EMPLOYED',
          employment_type: 'FULL_TIME',
          company_id: 1,
          company_name: '重庆沐晨人工智能科技有限公司',
        },
      ],
      ambiguous: [],
      unmatched: [],
      duplicate_count: 0,
      total: 1,
      page: 1,
      page_size: 20,
    });
    vi.spyOn(certificatesApi, 'preflightBatch').mockResolvedValue({
      template_id: 21,
      template_name: '沐晨在职证明标准版',
      template_version_id: 31,
      template_version_no: 1,
      certificate_type: '在职证明',
      company_id: 1,
      company_name: '重庆沐晨人工智能科技有限公司',
      baseplate_id: 11,
      baseplate_name: '重庆沐晨红头底板',
      delivery_channel: 'FEISHU_BOT',
      total_count: 1,
      sendable_count: 1,
      blocked_count: 0,
      skipped_count: 0,
      preflight_fingerprint: 'fp_12345',
      all_variables: ['员工姓名', '公司名称', '证明用途'],
      editable_variables: ['证明用途'],
      readonly_variables: ['员工姓名', '公司名称'],
      personal_unique_variables: ['员工姓名'],
      items: [
        {
          item_key: 'person:101',
          person_id: 101,
          employee_no: 'MCE1001',
          person_name: '张三',
          department_name: '数据中心',
          position_name: '标注工程师',
          company_id: 1,
          company_name: '重庆沐晨人工智能科技有限公司',
          source_contract_id: 501,
          baseplate_id: 11,
          baseplate_name: '重庆沐晨红头底板',
          issue_date: '2026-12-21',
          application_id: 901,
          application_no: 'CERT-001',
          manual_application_no: '',
          manual_evidence_note: '',
          candidate_applications: [
            {
              id: 901,
              application_no: 'CERT-001',
              source_channel: 'APPROVAL_SYNC',
              approval_status: 'APPROVED',
              is_approval_readonly: true,
              evidence_note: '',
              created_at: '2026-12-20T00:00:00Z',
            },
          ],
          recipient_ok: true,
          recipient_error_code: '',
          recipient_error_message: '',
          recipient_app_id: 'cli_hr',
          recipient_receive_id_type: 'user_id',
          recipient_receive_id_masked: 'u_em***hr',
          recipient_receive_id_hash: 'hash1',
          skip: false,
          skip_reason: '',
          blocked: false,
          blockers: [],
          missing_fields: [],
          system_fields: { 员工姓名: '张三', 公司名称: '重庆沐晨人工智能科技有限公司' },
          field_overrides: {},
          resolved_fields: { 员工姓名: '张三', 公司名称: '重庆沐晨人工智能科技有限公司', 证明用途: '签证' },
          field_metas: [],
        },
      ],
    });
    vi.spyOn(certificatesApi, 'previewBatchPdf').mockResolvedValue({
      blob: new Blob(['%PDF-1.4'], { type: 'application/pdf' }),
      pages: 1,
      fingerprint: 'fp_12345',
      samplePersonId: 101,
      sampleItemKey: 'person:101',
      previewToken: 'tok_preview_123',
    });
    const dispatchSpy = vi
      .spyOn(certificatesApi, 'dispatchBatch')
      .mockRejectedValueOnce(new Error('网络抖动，请重试'))
      .mockResolvedValue({
        id: 88,
        idempotency_key: 'k',
        template_id: 21,
        template_name: '沐晨在职证明标准版',
        template_version_id: 31,
        template_version_no: 1,
        certificate_type: '在职证明',
        sample_person_id: 101,
        preview_fingerprint: 'fp_12345',
        confirmed_scope_summary: {},
        total_count: 1,
        queued_count: 1,
        sent_count: 0,
        failed_count: 0,
        result_pending_count: 0,
        needs_review_count: 0,
        skipped_count: 0,
        created_by_name: '管理员',
        created_at: '2026-12-21T00:00:00Z',
        records: [],
      });

    render(
      <CertificateBatchDispatchModal
        open
        initialTemplateId={21}
        onClose={vi.fn()}
      />,
    );

    await waitFor(() => {
      expect(screen.getByText(/投递渠道锁定：飞书机器人单聊推送本人/)).toBeTruthy();
    });
    expect(screen.queryByPlaceholderText(/邮箱/)).toBeNull();

    // Step 1 -> Step 2
    fireEvent.click(screen.getByRole('button', { name: '下一步：选人与粘贴名单' }));
    await waitFor(() => {
      expect(screen.getByText('张三')).toBeTruthy();
    });

    // Paste & resolve person
    fireEvent.change(screen.getByLabelText('粘贴员工名单'), { target: { value: 'MCE1001' } });
    fireEvent.click(screen.getByRole('button', { name: '识别并加入名单' }));
    await waitFor(() => {
      expect(screen.getByText('已选 1 / 100 人')).toBeTruthy();
    });

    // Step 2 -> Step 3
    fireEvent.click(screen.getByRole('button', { name: '下一步：核对人员信息' }));
    await waitFor(() => {
      expect(screen.getByText('已核验 u_em***hr')).toBeTruthy();
    });

    // Step 3 -> Step 4 (Sample PDF preview)
    fireEvent.click(screen.getByRole('button', { name: '下一步：成品样例预览' }));
    await waitFor(() => {
      expect(screen.getByTitle('证明批量发送样例预览 PDF')).toBeTruthy();
    });

    // Step 4 -> Step 5 (First confirm fails; second confirm MUST reuse identical idempotency_key + preview_token!)
    fireEvent.click(screen.getByRole('button', { name: /确认批量开具并推送飞书本人/ }));
    await waitFor(() => {
      expect(screen.getByText('网络抖动，请重试')).toBeTruthy();
      expect(
        (screen.getByRole('button', { name: /确认批量开具并推送飞书本人/ }) as HTMLButtonElement)
          .disabled,
      ).toBe(false);
    });
    fireEvent.click(screen.getByRole('button', { name: /确认批量开具并推送飞书本人/ }));
    await waitFor(() => {
      expect(dispatchSpy).toHaveBeenCalledTimes(2);
      const firstCall = dispatchSpy.mock.calls[0]?.[0];
      const secondCall = dispatchSpy.mock.calls[1]?.[0];
      expect(firstCall.idempotency_key).toBeTruthy();
      expect(secondCall.idempotency_key).toBe(firstCall.idempotency_key);
      expect(secondCall.preview_token).toBe('tok_preview_123');
      expect(secondCall.preview_fingerprint).toBe('fp_12345');
      expect(screen.getByText(/批次 #88 已受理/)).toBeTruthy();
    });
  });

  it('CertificateRecordsTab distinguishes RESULT_PENDING check vs FAILED single retry', async () => {
    vi.spyOn(certificatesApi, 'listRecords').mockResolvedValue({
      total: 2,
      offset: 0,
      limit: 20,
      can_issue: true,
      items: [
        {
          id: 1,
          batch_id: 88,
          person_id: 101,
          person_name: '张三',
          employee_no: 'MCE1001',
          application_id: 901,
          application_no: 'CERT-001',
          application_source: 'FEISHU_APPROVAL',
          certificate_type: '在职证明',
          company_id: 1,
          company_name: '重庆沐晨人工智能科技有限公司',
          source_contract_id: 501,
          template_id: 21,
          template_name: '沐晨在职证明',
          template_version_id: 31,
          template_version_no: 1,
          baseplate_id: 11,
          baseplate_name: '红头底板',
          issue_date: '2026-12-21',
          has_pdf: true,
          pdf_sha256: 'sha1',
          delivery_channel: 'FEISHU_BOT',
          status: 'RESULT_PENDING',
          skip_or_block_reason: '飞书响应超时',
          latest_message_id: '',
          latest_sent_at: null,
          verified_receive_id_masked: 'u_em***hr',
          latest_error_code: 'DELIVERY_UNCONFIRMED',
          latest_error_message: '超时',
          attempt_count: 1,
          can_retry: false,
          can_reverify: false,
          can_query_delivery: true,
          created_by_name: '管理员',
          created_at: '2026-12-21T00:00:00Z',
          updated_at: '2026-12-21T00:00:00Z',
          attempts: [],
        },
        {
          id: 2,
          batch_id: 88,
          person_id: 102,
          person_name: '李四',
          employee_no: 'MCE1002',
          application_id: 902,
          application_no: 'CERT-002',
          application_source: 'FEISHU_APPROVAL',
          certificate_type: '在职证明',
          company_id: 1,
          company_name: '重庆沐晨人工智能科技有限公司',
          source_contract_id: 502,
          template_id: 21,
          template_name: '沐晨在职证明',
          template_version_id: 31,
          template_version_no: 1,
          baseplate_id: 11,
          baseplate_name: '红头底板',
          issue_date: '2026-12-21',
          has_pdf: true,
          pdf_sha256: 'sha2',
          delivery_channel: 'FEISHU_BOT',
          status: 'FAILED',
          skip_or_block_reason: '明确拒收',
          latest_message_id: '',
          latest_sent_at: null,
          verified_receive_id_masked: 'u_li***hr',
          latest_error_code: 'bot_send_rejected',
          latest_error_message: '拒收',
          attempt_count: 1,
          can_retry: true,
          can_reverify: false,
          can_query_delivery: false,
          created_by_name: '管理员',
          created_at: '2026-12-21T00:00:00Z',
          updated_at: '2026-12-21T00:00:00Z',
          attempts: [],
        },
      ],
    });

    render(<CertificateRecordsTab canIssue />);
    await waitFor(() => {
      expect(screen.getByText('核查结果')).toBeTruthy();
      expect(screen.getByText('单条重试')).toBeTruthy();
    });
  });

  it('SchoolDocumentsTab renders 3-type originals and seal management action', async () => {
    vi.spyOn(certificatesApi, 'listSchoolDocuments').mockResolvedValue({
      total: 1,
      offset: 0,
      limit: 20,
      can_manage: true,
      company_options: [{ id: 1, name: '重庆沐晨人工智能科技有限公司', code: 'MC' }],
      items: [
        {
          id: 71,
          person_id: 102,
          person_name: '李四',
          employee_no: 'MCE1002',
          doc_type: 'INTERNSHIP_TRIPARTITE',
          doc_type_label: '学校实习三方协议',
          internship_period_start: '2025-06-01',
          internship_period_end: '2025-12-31',
          source_contract_id: 502,
          company_id: 1,
          company_name: '重庆沐晨人工智能科技有限公司',
          company_resolution_note: '命中唯一实习期合同',
          original_file_name: 'tripartite.pdf',
          original_file_sha256: 'abc',
          seal_requested: false,
          seal_status: 'NOT_REQUESTED',
          seal_approval_ref: '',
          has_final_file: false,
          final_file_name: '',
          remark: '',
          uploaded_by_name: '管理员',
          created_at: '2026-12-21T00:00:00Z',
          updated_at: '2026-12-21T00:00:00Z',
        },
      ],
    });

    render(<SchoolDocumentsTab canManage />);
    await waitFor(() => {
      expect(screen.getByText('学校实习三方协议')).toBeTruthy();
      expect(screen.getByText('tripartite.pdf')).toBeTruthy();
      expect(screen.getByText('盖章管理')).toBeTruthy();
    });
  });

  it('HrContractsWorkspace hides certificate records tab when user only has hr.view_certificate_templates', async () => {
    vi.spyOn(certificatesApi, 'listBaseplates').mockResolvedValue({
      total: 0,
      items: [],
      company_options: [],
    });
    vi.spyOn(certificatesApi, 'listTemplates').mockResolvedValue({
      total: 0,
      offset: 0,
      limit: 100,
      items: [],
    });
    vi.spyOn(certificatesApi, 'variables').mockResolvedValue({
      groups: [],
      items: [],
      default_certificate_types: [],
    });

    render(
      <HrContractsWorkspace
        navigate={vi.fn()}
        canViewOnboarding={false}
        canReadHistory={false}
        canViewTemplates={false}
        canManageTemplates={false}
        canViewCertTemplates
        canIssueCertificates={false}
      />,
    );

    await waitFor(() => {
      expect(screen.getByText('证明模板库')).toBeTruthy();
    });
    expect(screen.queryByText('证明办理记录')).toBeNull();
  });

  it('ContractTemplatesTab create modal supports adding custom manual variables and submits field_mappings_json', async () => {
    vi.spyOn(contractTemplatesApi, 'listTemplates').mockResolvedValue({
      total: 0,
      page: 1,
      page_size: 20,
      items: [],
      contract_types: ['劳动合同'],
    });
    vi.spyOn(contractTemplatesApi, 'variables').mockResolvedValue({
      groups: [],
      items: [],
      deprecated_variables: [],
      default_sign_anchors: {},
    });
    const createSpy = vi.spyOn(contractTemplatesApi, 'createTemplate').mockResolvedValue({
      id: 99,
      code: 'custom_tpl_1',
      name: '含自定义变量合同',
      contract_type: '劳动合同',
      status: 'DRAFT',
      signing_order: 'corp_first',
      version_count: 1,
      can_delete: true,
      allow_manual_select: true,
      enable_cross_page_seal: false,
      cross_page_seal_config: {},
      default_term_config: {},
      sign_anchors: {},
      current_version_id: 1,
      current_version_no: 1,
      active_rule_count: 0,
      total_rule_count: 0,
      updated_by_name: '管理员',
      created_at: '2026-12-21T00:00:00Z',
      updated_at: '2026-12-21T00:00:00Z',
      current_version: {
        id: 1,
        template_id: 99,
        version_no: 1,
        source_file_path: 'hr/contract-templates/x.docx',
        file_name: 't.docx',
        file_sha256: 'abc',
        declared_variables: ['自定义补贴'],
        field_mappings: [],
        detected_anchors: {},
        sign_anchors_snapshot: {},
        enable_cross_page_seal_snapshot: false,
        cross_page_seal_config_snapshot: {},
        default_term_config_snapshot: {},
        inspection_ok: true,
        inspection_errors: [],
        change_note: '',
        created_by_id: 1,
        created_by_name: '管理员',
        created_at: '2026-12-21T00:00:00Z',
      },
      versions: [],
    });

    render(<ContractTemplatesTab canManage />);
    fireEvent.click(screen.getByRole('button', { name: '新建合同模板' }));
    await waitFor(() => {
      expect(screen.getByLabelText('新增自定义字段名')).toBeTruthy();
    });

    fireEvent.change(screen.getByPlaceholderText('例如 重庆沐晨-全职劳动合同（标准版）'), {
      target: { value: '含自定义变量合同' },
    });
    fireEvent.change(screen.getByLabelText('新增自定义字段名'), {
      target: { value: '自定义补贴' },
    });
    fireEvent.click(screen.getByRole('button', { name: '添加自定义字段' }));

    const fileInput = screen.getByLabelText('选择新建模板Word文件') as HTMLInputElement;
    const docxFile = new File(['PK'], 'tpl.docx', {
      type: 'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
    });
    fireEvent.change(fileInput, { target: { files: [docxFile] } });
    fireEvent.click(screen.getByRole('button', { name: '上传并检查' }));

    await waitFor(() => {
      expect(createSpy).toHaveBeenCalledTimes(1);
      const fd = createSpy.mock.calls[0]?.[0] as FormData;
      expect(String(fd.get('code') ?? '')).toMatch(/^tpl_\d{8}_[a-z0-9]{6}$/);
      const mappingsJson = String(fd.get('field_mappings_json') ?? '');
      expect(mappingsJson).toContain('自定义补贴');
    });
  });

  it('PersonContractsPanel renders Chinese status labels for certificates and school documents', async () => {
    vi.spyOn(certificatesApi, 'listRecords').mockResolvedValue({
      total: 1,
      offset: 0,
      limit: 50,
      can_issue: false,
      items: [
        {
          id: 10,
          batch_id: 1,
          person_id: 101,
          person_name: '张三',
          employee_no: 'MCE1001',
          application_id: 1,
          application_no: 'C-1',
          application_source: 'HR_MANUAL_EVIDENCE',
          certificate_type: '在职证明',
          company_id: 1,
          company_name: '重庆沐晨人工智能科技有限公司',
          source_contract_id: 1,
          template_id: 1,
          template_name: '在职证明',
          template_version_id: 1,
          template_version_no: 1,
          baseplate_id: 1,
          baseplate_name: '底板',
          issue_date: '2026-12-21',
          has_pdf: true,
          pdf_sha256: 'abc',
          delivery_channel: 'FEISHU_BOT',
          status: 'RESULT_PENDING',
          skip_or_block_reason: '',
          latest_message_id: '',
          latest_sent_at: null,
          verified_receive_id_masked: '',
          latest_error_code: '',
          latest_error_message: '',
          attempt_count: 1,
          can_retry: false,
          can_reverify: false,
          can_query_delivery: false,
          created_by_name: '管理员',
          created_at: '2026-12-21T00:00:00Z',
          updated_at: '2026-12-21T00:00:00Z',
          attempts: [],
        },
      ],
    });
    vi.spyOn(certificatesApi, 'listSchoolDocuments').mockResolvedValue({
      total: 1,
      offset: 0,
      limit: 50,
      can_manage: false,
      company_options: [],
      items: [
        {
          id: 20,
          person_id: 101,
          person_name: '张三',
          employee_no: 'MCE1001',
          doc_type: 'INTERNSHIP_APPRAISAL',
          doc_type_label: '学校实习鉴定表',
          internship_period_start: null,
          internship_period_end: null,
          source_contract_id: null,
          company_id: 1,
          company_name: '重庆沐晨人工智能科技有限公司',
          company_resolution_note: '',
          original_file_name: 'a.pdf',
          original_file_sha256: 'abc',
          seal_requested: true,
          seal_status: 'SEALED',
          seal_approval_ref: '',
          has_final_file: true,
          final_file_name: 'a_sealed.pdf',
          remark: '',
          uploaded_by_name: '管理员',
          created_at: '2026-12-21T00:00:00Z',
          updated_at: '2026-12-21T00:00:00Z',
        },
      ],
    });

    render(
      <PersonContractsPanel
        personId={101}
        readOnboarding={false}
        readHistorical={false}
        readCertificates
        readSchoolDocuments
      />,
    );

    await waitFor(() => {
      expect(screen.getByText('结果待查')).toBeTruthy();
      expect(screen.getByText('已用章归档')).toBeTruthy();
    });
  });

  it('rapid consecutive search abort does not swallow the second request or show AbortError', async () => {
    vi.spyOn(certificatesApi, 'dispatchOptions').mockResolvedValue({
      total: 1,
      items: [
        {
          id: 21,
          code: 'mc_in_service',
          name: '沐晨在职证明标准版',
          company_id: 1,
          company_name: '重庆沐晨人工智能科技有限公司',
          certificate_type: '在职证明',
          baseplate_id: 11,
          baseplate_name: '红头底板',
          current_version_id: 31,
          current_version_no: 1,
          declared_variables: ['员工姓名'],
          field_mappings: [],
        },
      ],
    });

    const signals: (AbortSignal | undefined)[] = [];
    const resolveSpy = vi
      .spyOn(contractDispatchApi, 'resolvePeople')
      .mockImplementation((body, signal) => {
        signals.push(signal);
        if (body.query === '张') {
          return new Promise((_resolve, reject) => {
            signal?.addEventListener('abort', () => {
              const err = new Error('The user aborted a request.');
              err.name = 'AbortError';
              reject(err);
            });
          });
        }
        return Promise.resolve({
          matched:
            body.query === '李四'
              ? [
                  {
                    person_id: 102,
                    employee_no: 'MCE1002',
                    name: '李四',
                    department_name: '研发中心',
                    position_name: '工程师',
                    employment_status: 'EMPLOYED',
                    employment_type: 'FULL_TIME',
                    company_id: 1,
                    company_name: '重庆沐晨人工智能科技有限公司',
                  },
                ]
              : [],
          ambiguous: [],
          unmatched: [],
          duplicate_count: 0,
          total: body.query === '李四' ? 1 : 0,
          page: 1,
          page_size: 20,
        });
      });

    render(
      <CertificateBatchDispatchModal open initialTemplateId={21} onClose={vi.fn()} />,
    );
    await waitFor(() => {
      expect(screen.getByRole('button', { name: '下一步：选人与粘贴名单' })).toBeTruthy();
    });
    fireEvent.click(screen.getByRole('button', { name: '下一步：选人与粘贴名单' }));
    await waitFor(() => {
      expect(screen.getByLabelText('搜索员工姓名或工号')).toBeTruthy();
    });

    // Trigger slow query '张', then immediately switch to '李四' before '张' settles
    const input = screen.getByLabelText('搜索员工姓名或工号');
    fireEvent.change(input, { target: { value: '张' } });
    fireEvent.change(input, { target: { value: '李四' } });

    await waitFor(() => {
      expect(screen.getByText('李四')).toBeTruthy();
    });
    expect(resolveSpy.mock.calls.some(c => c[0]?.query === '李四')).toBe(true);
    expect(signals.some(s => s?.aborted === true)).toBe(true);
    expect(screen.queryByText(/AbortError|aborted/i)).toBeNull();
  });
});
