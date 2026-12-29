import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { ConfigProvider } from 'antd';
import { buildBreadcrumbs } from '../../app/breadcrumbs';
import { clearAllPersistedPageStates, createAccountPageStore } from '../../shared/navigation/pageStateStore';
import { legacyCapabilities } from '../../test/fixtures';
import { ApprovalDetailPage } from './ApprovalDetailPage';
import { ApprovalSectionPage } from './ApprovalSectionPage';
import {
  clearActiveApprovalDetailContext,
  clearApprovalReturnPath,
  HR_APPROVAL_ROOT,
  lastApprovalReturnPath,
  rememberApprovalReturnPath,
  setActiveApprovalDetailContext,
  type ApprovalDirectory,
} from './approvalSections';

const { get } = vi.hoisted(() => ({ get: vi.fn() }));
vi.mock('../../shared/api/client', () => ({ erpApi: { GET: get, POST: vi.fn() } }));

const navWithApprovals = [
  {
    key: HR_APPROVAL_ROOT,
    label: '人事审批',
    children: [
      { key: '/hr-approvals/types/RESIGNATION', label: '离职' },
      { key: '/hr-approvals/types/LEAVE_REQUEST', label: '请假' },
    ],
  },
];

describe('HR Approval Cache Flicker Prevention', () => {
  beforeEach(() => {
    vi.resetAllMocks();
    clearAllPersistedPageStates();
    clearApprovalReturnPath();
    clearActiveApprovalDetailContext();
  });

  it('shows neutral detail title and breadcrumb while loading instead of flashing stale sessionStorage category', async () => {
    rememberApprovalReturnPath('/hr-approvals/types/RESIGNATION');
    // Breadcrumb before detail loads MUST be neutral, never '离职 / 离职详情'
    const loadingCrumbs = buildBreadcrumbs('/hr-approvals/INST-LEAVE-1', 'MMOS', navWithApprovals);
    expect(loadingCrumbs.map(c => c.label)).toEqual(['MMOS', '人事审批', '人事审批详情']);

    let resolveDetail!: (value: unknown) => void;
    get.mockImplementationOnce(() => new Promise(resolve => { resolveDetail = resolve; }));
    const navigate = vi.fn();

    render(
      <ConfigProvider theme={{ token: { motion: false } }}>
        <ApprovalDetailPage
          instanceCode="INST-LEAVE-1"
          capabilities={legacyCapabilities}
          navigate={navigate}
        />
      </ConfigProvider>,
    );

    // While loading, title is neutral '人事审批详情', NOT '离职详情', and back button goes to HR_APPROVAL_ROOT
    expect(screen.getByText('人事审批详情')).toBeInTheDocument();
    expect(screen.queryByText('离职详情')).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: /返回审批列表/ }));
    expect(navigate).toHaveBeenCalledWith(HR_APPROVAL_ROOT);

    await act(async () => {
      resolveDetail({
        data: {
          instance_code: 'INST-LEAVE-1',
          serial_number: 'LV-001',
          approval_type: 'LEAVE',
          person_id: 1,
          person_name: '测试员工',
          employee_no: 'MCE001',
          feishu_status: 'APPROVED',
          erp_status: 'OBSERVED',
          metadata_status: 'READ',
          received_at: '2027-01-05T02:00:00Z',
          timeline: [],
          personnel_change_ids: [],
          target: {},
          can_retry_execution: false,
        },
        response: new Response(),
      });
    });

    // Once loaded, title & breadcrumb switch accurately to 请假
    expect(await screen.findByText('请假详情')).toBeInTheDocument();
    const loadedCrumbs = buildBreadcrumbs('/hr-approvals/INST-LEAVE-1', 'MMOS', navWithApprovals);
    expect(loadedCrumbs.map(c => c.label)).toEqual(['MMOS', '人事审批', '请假', '请假详情']);
  });

  it('prevents breadcrumbs from flashing "页面不存在或无权访问" while capabilities or approvalDirectory are loading', () => {
    const loadingApprovalCrumbs = buildBreadcrumbs('/hr-approvals/types/LEAVE_REQUEST', 'MMOS', [], '', { loading: true });
    expect(loadingApprovalCrumbs.map(c => c.label)).toEqual(['MMOS', '人事审批']);
    expect(loadingApprovalCrumbs.map(c => c.label)).not.toContain('页面不存在或无权访问');

    const loadingOtherCrumbs = buildBreadcrumbs('/position-costs', 'MMOS', [], '', { loading: true });
    expect(loadingOtherCrumbs.map(c => c.label)).toEqual(['MMOS']);
    expect(loadingOtherCrumbs.map(c => c.label)).not.toContain('页面不存在或无权访问');
  });

  it('renders loading state instead of 1 frame of list page when redirecting from /hr-approvals root', async () => {
    const navigate = vi.fn();
    const directory: ApprovalDirectory = {
      data: {
        items: [
          {
            category: 'LEAVE_REQUEST',
            name: '请假',
            route: '/hr-approvals/types/LEAVE_REQUEST',
            records_status: 'SUPPORTED',
            can_read_records: true,
            records_query_type: 'LEAVE',
            reason_text: '',
          },
        ],
      } as ApprovalDirectory['data'],
      reload: vi.fn(),
    };

    render(
      <ConfigProvider theme={{ token: { motion: false } }}>
        <ApprovalSectionPage path={HR_APPROVAL_ROOT} directory={directory} navigate={navigate} />
      </ConfigProvider>,
    );

    // Must NOT fire ApprovalListPage API call or render list content while redirecting
    expect(get).not.toHaveBeenCalled();
    await waitFor(() => expect(navigate).toHaveBeenCalledWith('/hr-approvals/types/LEAVE_REQUEST', { replace: true }));
  });

  it('clears both sessionStorage and in-memory rememberedReturnPath on clearAllPersistedPageStates and account switch', () => {
    rememberApprovalReturnPath('/hr-approvals/types/RESIGNATION');
    setActiveApprovalDetailContext('INST-9', 'RESIGNATION');
    expect(lastApprovalReturnPath()).toBe('/hr-approvals/types/RESIGNATION');

    clearAllPersistedPageStates();
    expect(sessionStorage.getItem('mmos:hr-approval-return-path')).toBeNull();
    // In-memory cache MUST also observe sessionStorage removal and return null
    expect(lastApprovalReturnPath()).toBeNull();

    // Account switch pruning in pageStateStore also clears legacy approval return path
    const storeA = createAccountPageStore('user-A');
    storeA.write('some-slot', { ok: true });
    rememberApprovalReturnPath('/hr-approvals/types/LEAVE_REQUEST');
    createAccountPageStore('user-B');
    expect(sessionStorage.getItem('mmos:hr-approval-return-path')).toBeNull();
    expect(lastApprovalReturnPath()).toBeNull();
  });
});
