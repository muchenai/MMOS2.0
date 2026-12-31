import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { AppProviders } from '../../app/AppProviders';
import { clearAllPersistedPageStates } from '../../shared/navigation/pageStateStore';
import type { Schema } from '../projects/api';
import { OfferMaterialsPage } from '../hr/OfferMaterialsPage';
import { hrApi } from '../hr/api';
import { ContractTemplatesTab } from './ContractTemplatesTab';
import { CertificateTemplatesTab } from './CertificateTemplatesTab';
import { ContractDispatchBatchesTab } from './ContractDispatchBatchesTab';
import { OnboardingContracts } from './ContractsPage';
import { contractTemplatesApi, type ContractTemplateItem } from './contractTemplatesApi';
import { certificatesApi, type CertificateTemplateItem } from './certificatesApi';
import {
  contractDispatchApi,
  type ContractDispatchBatchDetail,
  type ContractDispatchBatchSummary,
} from './contractDispatchApi';

const materialSubmissionsSpy = vi.spyOn(hrApi, 'materialSubmissions');
const deleteMaterialSpy = vi.spyOn(hrApi, 'deleteOnboardingMaterial');
const onboardingContractsSpy = vi.spyOn(hrApi, 'localOnboardingContractsPage');

const listContractTemplatesSpy = vi.spyOn(contractTemplatesApi, 'listTemplates');
const getContractTemplateSpy = vi.spyOn(contractTemplatesApi, 'getTemplate');
const deleteContractTemplateSpy = vi.spyOn(contractTemplatesApi, 'deleteTemplate');
const contractVarsSpy = vi.spyOn(contractTemplatesApi, 'variables');

const listCertBaseplatesSpy = vi.spyOn(certificatesApi, 'listBaseplates');
const listCertTemplatesSpy = vi.spyOn(certificatesApi, 'listTemplates');
const getCertTemplateSpy = vi.spyOn(certificatesApi, 'getTemplate');
const deleteCertTemplateSpy = vi.spyOn(certificatesApi, 'deleteTemplate');
const certVarsSpy = vi.spyOn(certificatesApi, 'variables');

const listBatchesSpy = vi.spyOn(contractDispatchApi, 'listBatches');
const getBatchDetailSpy = vi.spyOn(contractDispatchApi, 'getBatchDetail');
const cancelSigningSpy = vi.spyOn(contractDispatchApi, 'cancelSigningTask');

function makeContractTemplate(overrides: Partial<ContractTemplateItem>): ContractTemplateItem {
  return {
    id: 1,
    code: 'tpl_draft_1',
    name: '草稿合同模板',
    contract_type: '劳动合同',
    status: 'DRAFT',
    current_version_id: 11,
    current_version_no: 1,
    signing_order: 'EMPLOYEE_FIRST',
    enable_cross_page_seal: false,
    cross_page_seal_config: {},
    sign_anchors: {},
    default_term_config: {},
    allow_manual_select: true,
    active_rule_count: 0,
    total_rule_count: 0,
    version_count: 1,
    can_delete: true,
    updated_by_name: '张三',
    created_at: '2026-12-30T08:00:00Z',
    updated_at: '2026-12-30T08:00:00Z',
    ...overrides,
  };
}

function makeCertTemplate(overrides: Partial<CertificateTemplateItem>): CertificateTemplateItem {
  return {
    id: 21,
    code: 'cert_draft_1',
    name: '草稿证明模板',
    company_id: 1,
    company_name: '重庆沐晨人工智能科技有限公司',
    certificate_type: '在职证明',
    baseplate_id: null,
    baseplate_name: '',
    baseplate_status: '',
    status: 'DRAFT',
    current_version_id: 211,
    current_version_no: 1,
    allow_manual_select: true,
    version_count: 1,
    can_delete: true,
    updated_by_name: '张三',
    created_at: '2026-12-30T08:00:00Z',
    updated_at: '2026-12-30T08:00:00Z',
    ...overrides,
  };
}

beforeEach(() => {
  clearAllPersistedPageStates();
  vi.clearAllMocks();
});

describe('入职资料表：删除未关联孤立提交记录', () => {
  it('shows delete only on unlinked rows with permission, enforces reason, and reloads after delete', async () => {
    const unlinkedRow: Schema['MaterialReviewRow'] = {
      id: 101,
      source_key: 'manual:1',
      recruitment_number: 'R-UNLINKED',
      submitted_at: '2026-12-30T09:00:00Z',
      match_status: 'PENDING',
      match_issue: '',
      has_registered_binding: false,
      can_delete: true,
      name: '孤立提交人',
      phone: '13800138001',
      employee_no: null,
      enterprise_account_linked: null,
      material_check: { state: 'COMPLETE', missing_fields: [] },
    };
    const linkedRow: Schema['MaterialReviewRow'] = {
      id: 102,
      source_key: 'offer:2',
      recruitment_number: 'R-LINKED',
      submitted_at: '2026-12-30T09:05:00Z',
      match_status: 'MATCHED',
      match_issue: '',
      has_registered_binding: true,
      can_delete: false,
      name: '已关联员工',
      phone: '13800138002',
      employee_no: 'MCE000102',
      enterprise_account_linked: true,
      material_check: { state: 'COMPLETE', missing_fields: [] },
    };

    materialSubmissionsSpy.mockResolvedValue({
      count: 2,
      offer_sync_available: false,
      items: [unlinkedRow, linkedRow],
    });
    deleteMaterialSpy.mockResolvedValue({
      deleted: true,
      intake_id: 101,
      receipt_deleted: true,
      offer_source_deleted: true,
    });

    render(
      <AppProviders>
        <OfferMaterialsPage canReview canIssue={false} />
      </AppProviders>,
    );

    const trUnlinked = (await screen.findByText('孤立提交人')).closest('tr')!;
    const trLinked = screen.getByText('已关联员工').closest('tr')!;

    expect(within(trUnlinked).getByRole('button', { name: '删除' })).toBeInTheDocument();
    expect(within(trLinked).queryByRole('button', { name: '删除' })).not.toBeInTheDocument();

    fireEvent.click(within(trUnlinked).getByRole('button', { name: '删除' }));

    const dialog = (await screen.findByText('删除未关联入职资料')).closest('[role="dialog"]') as HTMLElement;
    const confirmBtn = within(dialog).getByRole('button', { name: '确认删除' });
    expect(confirmBtn).toBeDisabled();

    const reasonInput = within(dialog).getByLabelText('删除原因（必填）');
    fireEvent.change(reasonInput, { target: { value: '   ' } });
    expect(confirmBtn).toBeDisabled();

    fireEvent.change(reasonInput, { target: { value: '测试误提交孤立记录' } });
    expect(confirmBtn).not.toBeDisabled();

    fireEvent.click(confirmBtn);
    await waitFor(() =>
      expect(deleteMaterialSpy).toHaveBeenCalledWith(101, '测试误提交孤立记录'),
    );
    await waitFor(() => expect(materialSubmissionsSpy).toHaveBeenCalledTimes(2));
  });
});

describe('合同模板库 & 证明模板库：删除从未发布 0 引用草稿模板', () => {
  it('ContractTemplatesTab shows delete draft only for unreferenced DRAFT in drawer and menu, requiring reason', async () => {
    const draftTpl = makeContractTemplate({ id: 1, name: '纯草稿模板', status: 'DRAFT', can_delete: true });
    const publishedTpl = makeContractTemplate({
      id: 2,
      code: 'tpl_pub_2',
      name: '已发布模板',
      status: 'PUBLISHED',
      can_delete: false,
    });
    const referencedDraftTpl = makeContractTemplate({
      id: 3,
      code: 'tpl_ref_3',
      name: '有引用草稿模板',
      status: 'DRAFT',
      total_rule_count: 1,
      can_delete: false,
    });

    listContractTemplatesSpy.mockResolvedValue({
      total: 3,
      page: 1,
      page_size: 20,
      items: [draftTpl, publishedTpl, referencedDraftTpl],
      contract_types: ['劳动合同'],
    });
    contractVarsSpy.mockResolvedValue({
      groups: [],
      items: [],
      default_sign_anchors: {},
      deprecated_variables: [],
    });
    getContractTemplateSpy.mockResolvedValue({
      ...draftTpl,
      current_version: null,
      versions: [],
    });
    deleteContractTemplateSpy.mockResolvedValue({
      deleted: true,
      template_id: 1,
      code: 'tpl_draft_1',
      name: '纯草稿模板',
    });

    render(
      <AppProviders>
        <ContractTemplatesTab canManage canDispatch={false} />
      </AppProviders>,
    );

    await screen.findByText('纯草稿模板');

    // Open detail drawer for unreferenced DRAFT -> should show 删除草稿
    const draftRow = screen.getByText('纯草稿模板').closest('tr')!;
    fireEvent.click(within(draftRow).getByRole('button', { name: '查看与配置' }));

    const deleteBtn = await screen.findByRole('button', { name: '删除草稿' });
    fireEvent.click(deleteBtn);

    const modal = (await screen.findByText('删除合同模板草稿')).closest('[role="dialog"]') as HTMLElement;
    const confirmBtn = within(modal).getByRole('button', { name: '确认删除草稿' });
    expect(confirmBtn).toBeDisabled();

    fireEvent.change(within(modal).getByLabelText('删除原因（必填）'), {
      target: { value: '误建测试草稿' },
    });
    expect(confirmBtn).not.toBeDisabled();

    fireEvent.click(confirmBtn);
    await waitFor(() => expect(deleteContractTemplateSpy).toHaveBeenCalledWith(1, '误建测试草稿'));
    await waitFor(() => expect(listContractTemplatesSpy).toHaveBeenCalledTimes(2));

    // Check published template drawer does NOT show 删除草稿 (only 停用模板)
    getContractTemplateSpy.mockResolvedValueOnce({
      ...publishedTpl,
      current_version: null,
      versions: [],
    });
    const pubRow = screen.getByText('已发布模板').closest('tr')!;
    fireEvent.click(within(pubRow).getByRole('button', { name: '查看与配置' }));
    await screen.findByRole('button', { name: '停用模板' });
    expect(screen.queryByRole('button', { name: '删除草稿' })).not.toBeInTheDocument();
  });

  it('CertificateTemplatesTab shows delete draft only for unreferenced DRAFT rows and requires reason', async () => {
    const draftCert = makeCertTemplate({ id: 21, name: '纯草稿证明', status: 'DRAFT', can_delete: true });
    const publishedCert = makeCertTemplate({
      id: 22,
      code: 'cert_pub_22',
      name: '已发布证明',
      status: 'PUBLISHED',
      can_delete: false,
    });
    const referencedDraftCert = makeCertTemplate({
      id: 23,
      code: 'cert_ref_23',
      name: '有引用草稿证明',
      status: 'DRAFT',
      can_delete: false,
    });

    listCertBaseplatesSpy.mockResolvedValue({
      total: 0,
      items: [],
      company_options: [{ id: 1, name: '重庆沐晨人工智能科技有限公司', code: 'MC' }],
    });
    listCertTemplatesSpy.mockResolvedValue({
      total: 3,
      offset: 0,
      limit: 20,
      items: [draftCert, publishedCert, referencedDraftCert],
    });
    getCertTemplateSpy.mockResolvedValue({
      template: draftCert,
      versions: [],
    });
    certVarsSpy.mockResolvedValue({
      groups: [],
      items: [],
      default_certificate_types: ['在职证明'],
    });
    deleteCertTemplateSpy.mockResolvedValue({
      deleted: true,
      template_id: 21,
      code: 'cert_draft_1',
      name: '纯草稿证明',
    });

    render(
      <AppProviders>
        <CertificateTemplatesTab canManage canIssue={false} />
      </AppProviders>,
    );

    const draftRow = (await screen.findByText('纯草稿证明')).closest('tr')!;
    const pubRow = screen.getByText('已发布证明').closest('tr')!;
    const refRow = screen.getByText('有引用草稿证明').closest('tr')!;

    expect(within(draftRow).getByRole('button', { name: '删除草稿' })).toBeInTheDocument();
    expect(within(pubRow).queryByRole('button', { name: '删除草稿' })).not.toBeInTheDocument();
    expect(within(refRow).queryByRole('button', { name: '删除草稿' })).not.toBeInTheDocument();

    fireEvent.click(within(draftRow).getByRole('button', { name: '删除草稿' }));
    const modal = (await screen.findByText('删除证明模板草稿')).closest('[role="dialog"]') as HTMLElement;
    const confirmBtn = within(modal).getByRole('button', { name: '确认删除草稿' });
    expect(confirmBtn).toBeDisabled();

    fireEvent.change(within(modal).getByLabelText('删除原因（必填）'), {
      target: { value: '重复建立的测试证明草稿' },
    });
    fireEvent.click(confirmBtn);
    await waitFor(() =>
      expect(deleteCertTemplateSpy).toHaveBeenCalledWith(21, '重复建立的测试证明草稿'),
    );
    await waitFor(() => expect(listCertTemplatesSpy).toHaveBeenCalledTimes(2));
  });
});

describe('人员合同管理：在途法大大合同一键撤销签署', () => {
  it('ContractDispatchBatchesTab shows cancel signing only for active SENT_TO_FADADA items and enforces reason', async () => {
    const batchSummary: ContractDispatchBatchSummary = {
      id: 88,
      idempotency_key: 'batch-88',
      entry_source: 'ONBOARDING_LIST',
      selection_mode: 'RULE_MATCHED',
      default_template_id: null,
      default_template_name: '',
      sample_person_id: null,
      preview_fingerprint: '',
      confirmed_scope_summary: {},
      total_count: 2,
      queued_count: 0,
      dispatched_count: 2,
      failed_count: 0,
      needs_review_count: 0,
      skipped_count: 0,
      signed_count: 1,
      created_by_name: 'HR',
      created_at: '2026-12-30T10:00:00Z',
      updated_at: '2026-12-30T10:00:00Z',
    };
    const batchDetail: ContractDispatchBatchDetail = {
      ...batchSummary,
      items: [
        {
          id: 881,
          person_id: 1,
          employee_no: 'MCE001',
          person_name: '在途签署人',
          onboarding_id: 10,
          renewal_id: null,
          intern_retention_draft_id: null,
          part_time_exception_request_id: null,
          replaces_contract_id: null,
          scene: 'ONBOARDING',
          company_id: 1,
          company_name: '重庆沐晨科技',
          template_id: 1,
          template_name: '劳动合同标准版',
          template_version_id: 11,
          template_version_no: 1,
          contract_id: 501,
          contract_state: 'launched',
          task_id: 'fdd-task-501',
          item_status: 'SENT_TO_FADADA',
          error_code: '',
          error_message: '',
          template_switch_reason: '',
          can_get_signing_url: true,
          can_cancel_signing: true,
          can_retry: false,
          can_rollback_source: false,
          created_at: '2026-12-30T10:00:00Z',
          updated_at: '2026-12-30T10:00:00Z',
        },
        {
          id: 882,
          person_id: 2,
          employee_no: 'MCE002',
          person_name: '已签归档人',
          onboarding_id: 11,
          renewal_id: null,
          intern_retention_draft_id: null,
          part_time_exception_request_id: null,
          replaces_contract_id: null,
          scene: 'ONBOARDING',
          company_id: 1,
          company_name: '重庆沐晨科技',
          template_id: 1,
          template_name: '劳动合同标准版',
          template_version_id: 11,
          template_version_no: 1,
          contract_id: 502,
          contract_state: 'archived',
          task_id: 'fdd-task-502',
          item_status: 'SIGNED',
          error_code: '',
          error_message: '',
          template_switch_reason: '',
          can_get_signing_url: false,
          can_cancel_signing: false,
          can_retry: false,
          can_rollback_source: false,
          created_at: '2026-12-30T10:00:00Z',
          updated_at: '2026-12-30T10:00:00Z',
        },
      ],
    };

    listBatchesSpy.mockResolvedValue({ total: 1, offset: 0, limit: 20, items: [batchSummary] });
    getBatchDetailSpy.mockResolvedValue(batchDetail);
    cancelSigningSpy.mockResolvedValue({
      contract_id: 501,
      task_id: 'fdd-task-501',
      state: 'revoked',
      provider_status: 'revoked',
      already_revoked_remotely: false,
    });

    render(
      <AppProviders>
        <ContractDispatchBatchesTab canDispatch />
      </AppProviders>,
    );

    fireEvent.click(await screen.findByRole('button', { name: '查看明细' }));

    const signingRow = (await screen.findByText('在途签署人')).closest('tr')!;
    const signedRow = screen.getByText('已签归档人').closest('tr')!;

    expect(within(signingRow).getByRole('button', { name: '撤销签署' })).toBeInTheDocument();
    expect(within(signedRow).queryByRole('button', { name: '撤销签署' })).not.toBeInTheDocument();

    fireEvent.click(within(signingRow).getByRole('button', { name: '撤销签署' }));
    const modal = (await screen.findByText('撤销法大大签署任务')).closest('[role="dialog"]') as HTMLElement;
    expect(within(modal).getByText(/不可恢复/)).toBeInTheDocument();

    const confirmBtn = within(modal).getByRole('button', { name: '确认撤销签署' });
    expect(confirmBtn).toBeDisabled();

    fireEvent.change(within(modal).getByLabelText('撤销原因（必填）'), {
      target: { value: '模板选择错误需重发' },
    });
    expect(confirmBtn).not.toBeDisabled();

    fireEvent.click(confirmBtn);
    await waitFor(() => expect(cancelSigningSpy).toHaveBeenCalledWith(501, '模板选择错误需重发'));
    await waitFor(() => expect(getBatchDetailSpy).toHaveBeenCalledTimes(2));
  });

  it('OnboardingContracts shows cancel signing only when canDispatchContracts and can_cancel_signing are true', async () => {
    onboardingContractsSpy.mockResolvedValue({
      total: 2,
      page: 1,
      page_size: 20,
      filter_options: { contract_types: ['劳动合同'] },
      items: [
        {
          id: 701,
          onboarding_id: 71,
          person_name: '待签员工',
          recruitment_number: 'R-701',
          contract_type: '劳动合同',
          task_id: 'fdd-task-701',
          launch_status: 'launched',
          contract_status: 'unsigned',
          can_cancel_signing: true,
          is_revoked: false,
          can_verify_retry: false,
          can_relaunch: false,
          can_view_original: false,
        },
        {
          id: 702,
          onboarding_id: 72,
          person_name: '已签员工',
          recruitment_number: 'R-702',
          contract_type: '劳动合同',
          task_id: 'fdd-task-702',
          launch_status: 'launched',
          contract_status: 'signed',
          can_cancel_signing: false,
          is_revoked: false,
          can_verify_retry: false,
          can_relaunch: false,
          can_view_original: false,
        },
      ],
    });
    cancelSigningSpy.mockResolvedValue({
      contract_id: 701,
      task_id: 'fdd-task-701',
      state: 'revoked',
      provider_status: 'revoked',
      already_revoked_remotely: false,
    });

    render(
      <AppProviders>
        <OnboardingContracts navigate={vi.fn()} canDispatchContracts />
      </AppProviders>,
    );

    const unsignedRow = (await screen.findByText('待签员工')).closest('tr')!;
    const signedRow = screen.getByText('已签员工').closest('tr')!;

    expect(within(unsignedRow).getByRole('button', { name: '撤销签署' })).toBeInTheDocument();
    expect(within(signedRow).queryByRole('button', { name: '撤销签署' })).not.toBeInTheDocument();

    fireEvent.click(within(unsignedRow).getByRole('button', { name: '撤销签署' }));
    const modal = (await screen.findByText('撤销法大大签署任务')).closest('[role="dialog"]') as HTMLElement;
    fireEvent.change(within(modal).getByLabelText('撤销原因（必填）'), {
      target: { value: '入职延期取消本次签署' },
    });
    fireEvent.click(within(modal).getByRole('button', { name: '确认撤销签署' }));

    await waitFor(() =>
      expect(cancelSigningSpy).toHaveBeenCalledWith(701, '入职延期取消本次签署'),
    );
    await waitFor(() => expect(onboardingContractsSpy).toHaveBeenCalledTimes(2));
  });

  it('keeps modal open and shows error Alert when cancel API rejects, and hides cancel button without permission', async () => {
    onboardingContractsSpy.mockResolvedValue({
      total: 1,
      page: 1,
      page_size: 20,
      filter_options: { contract_types: ['劳动合同'] },
      items: [
        {
          id: 703,
          onboarding_id: 73,
          person_name: '报错测试员工',
          recruitment_number: 'R-703',
          contract_type: '劳动合同',
          task_id: 'fdd-task-703',
          launch_status: 'launched',
          contract_status: 'unsigned',
          can_cancel_signing: true,
          is_revoked: false,
          can_verify_retry: false,
          can_relaunch: false,
          can_view_original: false,
        },
      ],
    });
    cancelSigningSpy.mockRejectedValueOnce(new Error('法大大侧已完成签署，无法撤销，请刷新同步'));

    const { unmount } = render(
      <AppProviders>
        <OnboardingContracts navigate={vi.fn()} canDispatchContracts />
      </AppProviders>,
    );

    const row = (await screen.findByText('报错测试员工')).closest('tr')!;
    fireEvent.click(within(row).getByRole('button', { name: '撤销签署' }));
    const modal = (await screen.findByText('撤销法大大签署任务')).closest('[role="dialog"]') as HTMLElement;
    fireEvent.change(within(modal).getByLabelText('撤销原因（必填）'), {
      target: { value: '并发报错测试' },
    });
    fireEvent.click(within(modal).getByRole('button', { name: '确认撤销签署' }));

    expect(
      await within(modal).findByText('法大大侧已完成签署，无法撤销，请刷新同步'),
    ).toBeInTheDocument();
    expect(modal).toBeInTheDocument();
    unmount();

    // Without permission -> cancel button hidden
    render(
      <AppProviders>
        <OnboardingContracts navigate={vi.fn()} canDispatchContracts={false} />
      </AppProviders>,
    );
    const readonlyRow = (await screen.findByText('报错测试员工')).closest('tr')!;
    expect(within(readonlyRow).queryByRole('button', { name: '撤销签署' })).not.toBeInTheDocument();
  });
});
