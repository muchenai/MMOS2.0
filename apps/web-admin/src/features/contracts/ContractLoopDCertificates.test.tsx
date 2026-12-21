import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { CertificateBatchDispatchModal } from './CertificateBatchDispatchModal';
import { CertificateRecordsTab } from './CertificateRecordsTab';
import { CertificateTemplatesTab } from './CertificateTemplatesTab';
import { SchoolDocumentsTab } from './SchoolDocumentsTab';
import { TemplateFieldMappingsEditor } from './TemplateFieldMappingsEditor';
import {
  CERTIFICATE_LOCKED_SYSTEM_VARS,
  type TemplateFieldMappingItem,
} from './templateFieldMappings';
import { contractDispatchApi } from './contractDispatchApi';
import { certificatesApi } from './certificatesApi';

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

    fireEvent.change(screen.getByLabelText('新增自定义占位变量名'), {
      target: { value: '自定义备注' },
    });
    fireEvent.click(screen.getByRole('button', { name: '添加人工填变量' }));
    expect(onChange).toHaveBeenCalledWith(
      expect.arrayContaining([
        expect.objectContaining({ var: '自定义备注', source: 'manual', required: true }),
      ]),
    );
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
              source_channel: 'FEISHU_APPROVAL',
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
    });
    const dispatchSpy = vi.spyOn(certificatesApi, 'dispatchBatch').mockResolvedValue({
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
    fireEvent.click(screen.getByRole('button', { name: '下一步：逐人预检与核对' }));
    await waitFor(() => {
      expect(screen.getByText('已核验 u_em***hr')).toBeTruthy();
    });

    // Step 3 -> Step 4 (Sample PDF preview)
    fireEvent.click(screen.getByRole('button', { name: '下一步：成品样例预览' }));
    await waitFor(() => {
      expect(screen.getByTitle('证明批量发送样例预览 PDF')).toBeTruthy();
    });

    // Step 4 -> Step 5 (Dispatch)
    fireEvent.click(screen.getByRole('button', { name: '确认批量开具并推送飞书本人' }));
    await waitFor(() => {
      expect(dispatchSpy).toHaveBeenCalledWith(
        expect.objectContaining({
          template_id: 21,
          preview_fingerprint: 'fp_12345',
        }),
      );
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
});
