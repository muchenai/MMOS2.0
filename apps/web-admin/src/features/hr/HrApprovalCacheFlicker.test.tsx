import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { useCallback } from 'react';
import { ConfigProvider } from 'antd';
import { buildBreadcrumbs } from '../../app/breadcrumbs';
import { AuthenticatedApp } from '../../app/AuthenticatedApp';
import { clearAllPersistedPageStates, createAccountPageStore } from '../../shared/navigation/pageStateStore';
import { PilotNavigationProvider } from '../../shared/navigation/PilotNavigationProvider';
import { legacyCapabilities } from '../../test/fixtures';
import { ApiError } from '../projects/api';
import {
  PERMISSIONS_CHANGED_EVENT,
  writeCachedCapabilities,
} from '../projects/permissions';
import { useResource } from '../projects/useResource';
import { ApprovalDetailPage } from './ApprovalDetailPage';
import { ApprovalListPage } from './ApprovalListPage';
import { ApprovalSectionPage } from './ApprovalSectionPage';
import {
  clearActiveApprovalDetailContext,
  clearApprovalReturnPath,
  clearCachedApprovalDirectory,
  HR_APPROVAL_ROOT,
  lastApprovalReturnPath,
  readCachedApprovalDirectory,
  rememberApprovalReturnPath,
  setActiveApprovalDetailContext,
  writeCachedApprovalDirectory,
  type ApprovalDirectory,
} from './approvalSections';

const { get } = vi.hoisted(() => ({ get: vi.fn() }));
vi.mock('../../shared/api/client', () => ({
  AUTH_EXPIRED_EVENT: 'erp:auth-expired',
  erpApi: { GET: get, POST: vi.fn() },
}));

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
    clearCachedApprovalDirectory();
    window.history.replaceState(null, '', '/');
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

  it('keeps existing resource data during PERMISSIONS_CHANGED_EVENT reload when preserveDataOnPermissionRefresh is true and clears on 403', async () => {
    let resolveReload!: (value: string) => void;
    let rejectThird!: (err: Error) => void;
    const loader = vi
      .fn<(signal: AbortSignal) => Promise<string>>()
      .mockResolvedValueOnce('initial-rows')
      .mockImplementationOnce(() => new Promise(resolve => { resolveReload = resolve; }))
      .mockImplementationOnce(() => new Promise((_, reject) => { rejectThird = reject; }));

    function Probe() {
      const resource = useResource(
        useCallback((signal: AbortSignal) => loader(signal), []),
        {
          refreshOnPermissionsChanged: true,
          preserveDataOnReload: true,
          preserveDataOnPermissionRefresh: true,
        },
      );
      return (
        <div>
          <span data-testid="loading">{String(resource.loading)}</span>
          <span data-testid="data">{resource.data ?? 'EMPTY'}</span>
          <span data-testid="error">{resource.error?.message ?? ''}</span>
        </div>
      );
    }

    render(<Probe />);
    expect(await screen.findByTestId('data')).toHaveTextContent('initial-rows');

    // Trigger permission refresh -> MUST keep data while loading instead of flashing EMPTY
    act(() => {
      window.dispatchEvent(new Event(PERMISSIONS_CHANGED_EVENT));
    });
    expect(screen.getByTestId('loading')).toHaveTextContent('true');
    expect(screen.getByTestId('data')).toHaveTextContent('initial-rows');

    await act(async () => {
      resolveReload('refreshed-rows');
    });
    await waitFor(() => expect(screen.getByTestId('data')).toHaveTextContent('refreshed-rows'));
    expect(screen.getByTestId('loading')).toHaveTextContent('false');

    // Subsequent 403 MUST clear data and enter terminal denial
    act(() => {
      window.dispatchEvent(new Event(PERMISSIONS_CHANGED_EVENT));
    });
    await act(async () => {
      rejectThird(new ApiError(403, '无权访问'));
    });
    await waitFor(() => expect(screen.getByTestId('data')).toHaveTextContent('EMPTY'));
    expect(screen.getByTestId('error')).toHaveTextContent('无权访问');
  });

  it('hydrates HR approval submenu from sessionStorage on F5 reload and clears cache on 403 or logout/account switch', async () => {
    const cachedDefs = {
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
        {
          category: 'OVERTIME_REQUEST',
          name: '加班',
          route: '/hr-approvals/types/OVERTIME_REQUEST',
          records_status: 'SUPPORTED',
          can_read_records: true,
          records_query_type: 'OVERTIME',
          reason_text: '',
        },
      ],
    } as NonNullable<ApprovalDirectory['data']>;

    writeCachedApprovalDirectory(42, cachedDefs);
    expect(readCachedApprovalDirectory(42)?.items).toHaveLength(2);
    // Writing another account prunes previous account's cache
    writeCachedApprovalDirectory(99, cachedDefs);
    expect(readCachedApprovalDirectory(42)).toBeUndefined();
    expect(readCachedApprovalDirectory(99)?.items).toHaveLength(2);
    clearAllPersistedPageStates();
    expect(readCachedApprovalDirectory(99)).toBeUndefined();

    // Seed cache for user 42 before F5 reload on /hr-approvals/types/LEAVE_REQUEST
    writeCachedApprovalDirectory(42, cachedDefs);
    window.history.replaceState(null, '', '/hr-approvals/types/LEAVE_REQUEST');

    let resolveDefinitions!: (value: unknown) => void;
    get.mockImplementation((url: string) => {
      if (url === '/api/v1/annotation-projects/capabilities') {
        return Promise.resolve({
          data: {
            ...legacyCapabilities,
            permissions_mode: 'GRANULAR',
            operations: {
              'hr.view_people': true,
              'integration.view_approval_events': true,
            },
          },
          response: new Response(),
        });
      }
      if (url === '/api/v1/integrations/feishu/hr-approval-definitions') {
        return new Promise(resolve => { resolveDefinitions = resolve; });
      }
      if (url === '/api/v1/todos/count') {
        return Promise.resolve({ data: { count: 0 }, response: new Response() });
      }
      if (url === '/api/v1/reminders/unread-count') {
        return Promise.resolve({ data: { count: 0 }, response: new Response() });
      }
      if (url === '/api/v1/integrations/feishu/approvals') {
        return Promise.resolve({
          data: { count: 0, items: [], form_kind_options: [] },
          response: new Response(),
        });
      }
      return Promise.resolve({ data: { items: [], count: 0 }, response: new Response() });
    });

    const auth = {
      session: {
        authenticated: true,
        user: {
          id: 42,
          display_name: '测试人事',
          employee_no: 'MCE042',
          permissions: [],
          avatar_url: null,
          avatar_refresh_pending: false,
        },
      },
      loading: false,
      error: '',
      loggingOut: false,
      login: vi.fn(),
      logout: vi.fn(),
    } as unknown as Parameters<typeof AuthenticatedApp>[0]['auth'];

    render(
      <ConfigProvider theme={{ token: { motion: false } }}>
        <AuthenticatedApp auth={auth} />
      </ConfigProvider>,
    );

    // While /api/v1/hr/approval-definitions is still pending, cached submenu items already render
    expect(await screen.findByText('加班')).toBeInTheDocument();
    expect(screen.getAllByText('请假').length).toBeGreaterThan(0);

    // If backend returns 403, cached directory is cleared immediately
    await act(async () => {
      resolveDefinitions({
        error: { detail: '无权查看审批目录' },
        response: new Response(null, { status: 403 }),
      });
    });
    await waitFor(() => expect(readCachedApprovalDirectory(42)).toBeUndefined());
  });

  it('hydrates capabilities from sessionStorage on F5 so the HR approval submenu stays open', async () => {
    // Seed cached capabilities (GRANULAR + hr.view_people + integration.view_approval_events)
    // and a cached approval directory for user 42 before an F5 reload.
    writeCachedCapabilities(42, {
      ...legacyCapabilities,
      permissions_mode: 'GRANULAR',
      operations: {
        'hr.view_people': true,
        'integration.view_approval_events': true,
      },
    });
    const cachedDefs = {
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
    } as NonNullable<ApprovalDirectory['data']>;
    writeCachedApprovalDirectory(42, cachedDefs);
    window.history.replaceState(null, '', '/hr-approvals/types/LEAVE_REQUEST');

    // Keep the capabilities request pending to simulate the F5 window before the shell resolves.
    let resolveCapabilities!: (value: unknown) => void;
    get.mockImplementation((url: string) => {
      if (url === '/api/v1/annotation-projects/capabilities') {
        return new Promise(resolve => { resolveCapabilities = resolve; });
      }
      if (url === '/api/v1/integrations/feishu/hr-approval-definitions') {
        return Promise.resolve({ data: cachedDefs, response: new Response() });
      }
      if (url === '/api/v1/todos/count') {
        return Promise.resolve({ data: { count: 0 }, response: new Response() });
      }
      if (url === '/api/v1/reminders/unread-count') {
        return Promise.resolve({ data: { count: 0 }, response: new Response() });
      }
      return Promise.resolve({ data: { items: [], count: 0 }, response: new Response() });
    });

    const auth = {
      session: {
        authenticated: true,
        user: {
          id: 42,
          display_name: '测试人事',
          employee_no: 'MCE042',
          permissions: [],
          avatar_url: null,
          avatar_refresh_pending: false,
        },
      },
      loading: false,
      error: '',
      loggingOut: false,
      login: vi.fn(),
      logout: vi.fn(),
    } as unknown as Parameters<typeof AuthenticatedApp>[0]['auth'];

    render(
      <ConfigProvider theme={{ token: { motion: false } }}>
        <AuthenticatedApp auth={auth} />
      </ConfigProvider>,
    );

    // While capabilities are still pending, cached capabilities keep the submenu rendered
    // (the sidebar must not collapse and then re-expand after the shell resolves).
    expect((await screen.findAllByText('请假')).length).toBeGreaterThan(0);

    await act(async () => {
      resolveCapabilities({
        data: {
          ...legacyCapabilities,
          permissions_mode: 'GRANULAR',
          operations: {
            'hr.view_people': true,
            'integration.view_approval_events': true,
          },
        },
        response: new Response(),
      });
    });
    await waitFor(() => expect(screen.getAllByText('请假').length).toBeGreaterThan(0));
  });

  it('suppresses empty-table flash when persisted ApprovalListPage offset exceeds count before clamping', async () => {
    const store = createAccountPageStore('77');
    store.write('hr.approvals.LEAVE', { offset: 40 });

    let resolveClamped!: (value: unknown) => void;
    get.mockImplementation((_url: string, opts?: { params?: { query?: { offset?: number } } }) => {
      const offset = opts?.params?.query?.offset ?? 0;
      if (offset >= 20) {
        return Promise.resolve({
          data: { count: 15, items: [], form_kind_options: [] },
          response: new Response(),
        });
      }
      return new Promise(resolve => { resolveClamped = resolve; });
    });

    render(
      <ConfigProvider theme={{ token: { motion: false } }}>
        <PilotNavigationProvider userId={77} path="/hr-approvals/types/LEAVE_REQUEST">
          <ApprovalListPage approvalType="LEAVE" title="请假" navigate={vi.fn()} />
        </PilotNavigationProvider>
      </ConfigProvider>,
    );

    // Wait for first request (offset=40) to trigger clamping request (offset=0)
    await waitFor(() => expect(get).toHaveBeenCalledTimes(2));
    // Must NOT flash "暂无符合条件的审批记录" while clamping to page 1
    expect(screen.queryByText('暂无符合条件的审批记录')).not.toBeInTheDocument();

    await act(async () => {
      resolveClamped({
        data: {
          count: 15,
          items: [
            {
              instance_code: 'INST-CLAMP-1',
              serial_number: 'LV-CLAMP-001',
              approval_type: 'LEAVE',
              person_id: 1,
              person_name: '夹紧页员工',
              employee_no: 'MCE077',
              feishu_status: 'APPROVED',
              erp_status: 'OBSERVED',
              metadata_status: 'READ',
              received_at: '2027-01-05T02:00:00Z',
            },
          ],
          form_kind_options: [],
        },
        response: new Response(),
      });
    });

    expect(await screen.findByText('夹紧页员工')).toBeInTheDocument();
  });
});
