import { ConfigProvider } from 'antd';
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { beforeEach, expect, it, vi } from 'vitest';
import { ApiError } from '../projects/api';
import { schedulingApi, type Project, type Row } from './api';
import { label } from './labels';
import ProjectPeoplePage from './ProjectPeoplePage';
import { SchedulingActionModal } from './SchedulingActionModal';
import { SchedulingDetail } from './SchedulingDetail';

vi.mock('./api', () => ({
  schedulingApi: {
    workspace: vi.fn(),
    rows: vi.fn(),
    action: vi.fn(),
    retryNotice: vi.fn(),
  },
}));

const projects: Project[] = [
  {
    id: 7,
    project_code: 'PRJ-07',
    name: '项目七',
    pm_id: 2,
    pm_name: 'PM甲',
    eligible_target: true,
    current: true,
    actions: ['release', 'request', 'confirm', 'change', 'return', 'backfill'],
  },
  {
    id: 9,
    project_code: 'PRJ-09',
    name: '项目九',
    pm_id: 3,
    pm_name: 'PM乙',
    eligible_target: true,
    current: true,
    actions: ['release', 'request', 'confirm', 'change', 'return', 'backfill'],
  },
];

const baseRow = (overrides: Partial<Row> = {}): Row => ({
  key: 'p:7:1',
  person_id: 1,
  name: '甲',
  employee_no: 'A0',
  project_id: 7,
  project_name: '项目七',
  manager_id: 2,
  manager_name: 'PM甲',
  classification: 'FULL_TIME',
  classification_reason: '',
  relation: 'OWN',
  kind: 'PERSON',
  status: 'PUBLISHED',
  starts_on: '2026-12-01',
  ends_on: '2026-12-05',
  arrangement_id: 11,
  case_id: null,
  version: 3,
  actions: ['withdraw'],
  actor_name: 'PA甲',
  authorizer_name: 'PM甲',
  historical: false,
  recorded_at: '2026-12-01 10:00:00',
  reason: '',
  overdue: false,
  ...overrides,
});

const pageProps = {
  navigate: (path: string) => window.history.replaceState(null, '', path),
  canReadSchedule: true,
  canViewDirectory: false,
  canReadPerson: true,
};

beforeEach(() => {
  vi.resetAllMocks();
  window.history.replaceState(null, '', '/project-people');
  vi.mocked(schedulingApi.workspace).mockResolvedValue({
    projects,
    can_handle_assigned: true,
    fulltime: 2,
    interns: 1,
    confirm: 3,
    reviews: 2,
    todo_confirm: 3,
    backfill: 1,
    returns: 4,
    coordination: 0,
  });
  vi.mocked(schedulingApi.rows).mockResolvedValue({
    items: [baseRow()],
    total: 1,
    scope_total: 1,
  });
});

it('HXFP-138/216: 展示工作区四项待办汇总条与三类统计计数', async () => {
  render(<ProjectPeoplePage {...pageProps} />);
  expect(await screen.findByText('待我确认')).toBeVisible();
  expect(screen.getByText('3 项')).toBeVisible();
  expect(screen.getByText('短期使用待归还')).toBeVisible();
  expect(screen.getByText('4 项')).toBeVisible();
  expect(screen.getByText('实际用人待补办')).toBeVisible();
  expect(screen.getByText('1 项')).toBeVisible();
  expect(screen.getByText('产出待核实')).toBeVisible();
  expect(screen.getByText('2 项')).toBeVisible();

  vi.mocked(schedulingApi.rows).mockResolvedValue({
    items: [baseRow()],
    total: 1,
    scope_total: 8,
  });
  fireEvent.change(screen.getByRole('textbox', { name: '搜索姓名或员工编号' }), {
    target: { value: 'A0' },
  });
  expect(await screen.findByText(/当前范围 8 人 · 符合条件 1 人 · 已选 0 人/)).toBeVisible();
});

it('HXFP-014: 区分权限范围为空与筛选条件无匹配两类空态文案', async () => {
  vi.mocked(schedulingApi.rows).mockResolvedValue({ items: [], total: 0, scope_total: 0 });
  render(<ProjectPeoplePage {...pageProps} />);
  expect(await screen.findByText('当前范围没有可查看人员')).toBeVisible();

  vi.mocked(schedulingApi.rows).mockResolvedValue({ items: [], total: 0, scope_total: 5 });
  fireEvent.change(screen.getByRole('textbox', { name: '搜索姓名或员工编号' }), {
    target: { value: '无匹配' },
  });
  expect(await screen.findByText('暂无符合条件的记录')).toBeVisible();
});

it('HXFP-012/220: 起止日期单边缺失或倒挂时给出错误提示且不发起无效区间查询', async () => {
  render(<ProjectPeoplePage {...pageProps} />);
  await screen.findByText('甲');
  const callsBefore = vi.mocked(schedulingApi.rows).mock.calls.length;

  fireEvent.click(screen.getByRole('button', { name: '更多筛选' }));
  const startInput = screen.getByLabelText('预计可用日期起始日期');
  const endInput = screen.getByLabelText('预计可用日期结束日期');

  fireEvent.change(startInput, { target: { value: '2026-12-10' } });
  fireEvent.keyDown(startInput, { key: 'Enter', code: 'Enter' });
  expect(await screen.findByText('请同时选择起始与结束日期')).toBeVisible();
  expect(vi.mocked(schedulingApi.rows).mock.calls.length).toBe(callsBefore);

  fireEvent.change(endInput, { target: { value: '2026-12-05' } });
  fireEvent.keyDown(endInput, { key: 'Enter', code: 'Enter' });
  expect(await screen.findByText('结束日期不能早于开始日期，请修正')).toBeVisible();
  expect(vi.mocked(schedulingApi.rows).mock.calls.length).toBe(callsBefore);
});

it('HXFP-017/104/133: 核实页无可执行动作时隐藏复选框列，展示实际用人 PM/未解决明细数/待补办/工号缺失细分与申请链接', async () => {
  const caseRows: Row[] = [
    baseRow({
      key: 'c:10',
      kind: 'CASE',
      case_id: 10,
      arrangement_id: null,
      status: 'OPEN',
      reason: 'UNCOVERED',
      unresolved_count: 2,
      unresolved_hours: '8.00',
      pending_request_ids: [88],
      actions: [],
    }),
    baseRow({
      key: 'c:11',
      person_id: 2,
      name: '乙',
      employee_no: '',
      kind: 'CASE',
      case_id: 11,
      arrangement_id: null,
      status: 'OPEN',
      reason: 'IDENTITY_UNVERIFIED',
      reason_detail: 'EMPLOYEE_NO_MISSING',
      unresolved_count: 1,
      unresolved_hours: '3.00',
      actions: [],
    }),
  ];
  vi.mocked(schedulingApi.rows).mockResolvedValue({
    items: caseRows,
    total: 2,
    scope_total: 2,
  });
  window.history.replaceState(null, '', '/project-people?view=cases');
  render(<ProjectPeoplePage {...pageProps} />);
  expect(await screen.findByRole('columnheader', { name: '实际用人 PM' })).toBeVisible();
  expect(screen.getByRole('columnheader', { name: '未解决明细数' })).toBeVisible();
  expect(screen.getByText('待补办')).toBeVisible();
  expect(screen.getByText(/2 条 · 8\.00 小时/)).toBeVisible();
  expect(screen.getByText('工号缺失')).toBeVisible();
  expect(screen.getByRole('button', { name: '查看申请进度' })).toBeVisible();
  expect(screen.queryAllByRole('checkbox')).toHaveLength(0);
});

it('HXFP-018/217: 支持分页条数切换且总条数缩减时自动回退到有效末页', async () => {
  let totalRows = 12;
  vi.mocked(schedulingApi.rows).mockImplementation(async (query) => {
    if (query.offset === 10) {
      return {
        items: totalRows > 10 ? [baseRow({ key: 'p:7:2', person_id: 2, name: '第二页人员' })] : [],
        total: totalRows,
        scope_total: totalRows,
      };
    }
    return { items: [baseRow()], total: totalRows, scope_total: totalRows };
  });
  vi.mocked(schedulingApi.action).mockResolvedValue([
    { person_id: 2, status: 'SUCCEEDED', version: 4, error_code: '' },
  ]);
  render(
    <ConfigProvider theme={{ token: { motion: false } }}>
      <ProjectPeoplePage {...pageProps} />
    </ConfigProvider>,
  );
  await screen.findByText('甲');
  expect(document.querySelector('.ant-pagination-options-size-changer')).not.toBeNull();
  fireEvent.click(screen.getByText('2', { selector: '.ant-pagination-item a' }));
  expect(await screen.findByText('第二页人员')).toBeVisible();
  totalRows = 5;
  fireEvent.click(screen.getByRole('button', { name: '取消预计释放' }));
  fireEvent.click(await screen.findByRole('button', { name: '确认办理' }));
  await waitFor(() =>
    expect(vi.mocked(schedulingApi.rows).mock.calls.at(-1)?.[0]).toMatchObject({ offset: 0, limit: 10 }),
  );
  expect(await screen.findByText('甲')).toBeVisible();
});

it('HXFP-028: 二次刷新遇非鉴权异常时保留上次成功列表并提示数据截至时间与重试，403 仍清除数据', async () => {
  render(
    <ConfigProvider theme={{ token: { motion: false } }}>
      <ProjectPeoplePage {...pageProps} />
    </ConfigProvider>,
  );
  expect(await screen.findByText('甲')).toBeVisible();

  vi.mocked(schedulingApi.workspace).mockRejectedValueOnce(new Error('工作区暂时不可用'));
  vi.mocked(schedulingApi.rows).mockRejectedValueOnce(new Error('列表刷新波动'));
  vi.mocked(schedulingApi.action).mockResolvedValueOnce([
    { person_id: 1, status: 'SUCCEEDED', version: 4, error_code: '' },
  ]);
  fireEvent.click(screen.getByRole('button', { name: '取消预计释放' }));
  fireEvent.click(await screen.findByRole('button', { name: '确认办理' }));
  expect(await screen.findByText('工作区暂时不可用')).toBeVisible();
  expect(await screen.findByText('列表刷新波动')).toBeVisible();
  expect(screen.getAllByText(/已保留上次成功数据，数据截至/).length).toBeGreaterThanOrEqual(2);
  // 旧列表依然可见
  expect(screen.getByText('甲')).toBeVisible();

  // 403 鉴权失败必须清空数据
  vi.mocked(schedulingApi.workspace).mockRejectedValueOnce(new ApiError(403, undefined));
  fireEvent.click(screen.getAllByRole('button', { name: /重\s*试/ })[0]);
  expect(await screen.findByText(/当前无权访问/)).toBeVisible();
  expect(screen.queryByRole('tab', { name: '人员调配' })).toBeNull();
});

it('HXFP-048/145: 短期使用实时展示含首尾日历天数，全部失败时保留弹窗并展示冲突项目与区间', async () => {
  vi.mocked(schedulingApi.action).mockResolvedValue([
    {
      person_id: 1,
      status: 'FAILED',
      version: 3,
      error_code: 'SECONDMENT_OVERLAP',
      conflict: {
        kind: 'SECONDMENT',
        status: 'CONFIRMED',
        project_name: '冲突项目X',
        starts_on: '2026-12-01',
        ends_on: '2026-12-05',
      },
    },
  ]);
  const saved = vi.fn();
  render(
    <ConfigProvider theme={{ token: { motion: false } }}>
      <SchedulingActionModal
        projects={projects}
        operation={{
          action: 'pick',
          rows: [baseRow({ kind: 'RELEASE', actions: ['transfer', 'loan'] })],
          target: 9,
        }}
        close={vi.fn()}
        saved={saved}
        deny={vi.fn()}
      />
    </ConfigProvider>,
  );
  fireEvent.click(screen.getByRole('radio', { name: '短期使用' }));
  const end = await screen.findByLabelText('计划使用至（含当日）');
  const start = screen.getByLabelText('开始 / 生效日期');
  fireEvent.change(start, { target: { value: '2026-12-01' } });
  fireEvent.keyDown(start, { key: 'Enter', code: 'Enter' });
  fireEvent.blur(start);
  fireEvent.change(end, { target: { value: '2026-12-05' } });
  fireEvent.keyDown(end, { key: 'Enter', code: 'Enter' });
  fireEvent.blur(end);
  expect(await screen.findByText(/共 5 天（含首尾日历日，仅作计划展示，不折算出勤工时）/)).toBeVisible();

  fireEvent.click(screen.getByRole('button', { name: '确认办理' }));
  expect(await screen.findByText(/甲：与已有短期使用时间重叠/)).toBeVisible();
  expect(screen.getByText(/冲突项目X/)).toBeVisible();
  expect(screen.getByText(/2026-12-01 至 2026-12-05/)).toBeVisible();
  expect(saved).not.toHaveBeenCalled();
});

it('HXFP-114/145/147: 详情展示真实审批时间与含首尾天数，通知日志支持失败单条补发并提示站内投递口径', async () => {
  vi.mocked(schedulingApi.rows).mockResolvedValueOnce({
    items: [
      baseRow({
        key: 'a:11',
        kind: 'SECONDMENT',
        status: 'CONFIRMED',
        starts_on: '2026-12-01',
        ends_on: '2026-12-03',
        decided_at: '2026-11-30T08:15:00Z',
        origin_project_name: '原项目A',
      }),
    ],
    total: 1,
    scope_total: 1,
  });
  render(
    <SchedulingDetail
      query={{ view: 'requests', project_id: 7 }}
      rowKey="a:11"
      navigate={vi.fn()}
      act={vi.fn()}
      onDenied={vi.fn()}
      canReadPerson={false}
    />,
  );
  expect(await screen.findByText('真实审批时间')).toBeVisible();
  expect(screen.getByText('原项目A')).toBeVisible();
  expect(screen.getByText(/共 3 天（含首尾日历日/)).toBeVisible();

  vi.mocked(schedulingApi.rows).mockResolvedValue({
    items: [
      baseRow({
        key: 'e:99',
        kind: 'transfer_confirmed',
        status: 'FAILED',
        delivery_attempts: 1,
        notice_id: 55,
        recipient_name: 'PM甲',
        notice_error_code: 'RuntimeError',
        notice_title: 'PA甲已代办 · 长期使用已同意',
        actions: ['retry_notice'],
      }),
    ],
    total: 1,
    scope_total: 1,
  });
  vi.mocked(schedulingApi.retryNotice).mockResolvedValue({
    notice_id: 55,
    status: 'SENT',
    attempts: 2,
    error_code: '',
  });
  window.history.replaceState(null, '', '/project-people?view=history');
  render(<ProjectPeoplePage {...pageProps} />);
  expect(await screen.findByText(/仅代表站内投递记录/)).toBeVisible();
  expect(screen.getByText('失败原因：RuntimeError')).toBeVisible();
  fireEvent.click(screen.getByRole('button', { name: '补发通知' }));
  await waitFor(() => expect(schedulingApi.retryNotice).toHaveBeenCalledWith(55));
  expect(await screen.findByText(/通知已补发（累计投递 2 次，未重复触发业务动作）/)).toBeVisible();
});

it('跨日补发加入日报队列时显示待发送状态', async () => {
  vi.mocked(schedulingApi.rows).mockResolvedValue({
    items: [baseRow({
      key: 'e:99', kind: 'clockin_without_output', status: 'FAILED', notice_id: 55,
      recipient_name: 'PM甲', actions: ['retry_notice'],
    })], total: 1, scope_total: 1,
  });
  window.history.replaceState(null, '', '/project-people?view=history');
  render(<ProjectPeoplePage {...pageProps} />);
  vi.mocked(schedulingApi.retryNotice).mockResolvedValueOnce({
    notice_id: 55, status: 'PENDING', attempts: 2, error_code: '',
  });
  fireEvent.click(await screen.findByRole('button', { name: '补发通知' }));
  expect(await screen.findByText('已加入下一次异常日报')).toBeVisible();
});

it('HXFP-035: 取消预计释放弹窗提示保留原项目、原 PM 与已提交申请', () => {
  render(
    <ConfigProvider theme={{ token: { motion: false } }}>
      <SchedulingActionModal
        projects={projects}
        operation={{ action: 'withdraw', rows: [baseRow()] }}
        close={vi.fn()}
        saved={vi.fn()}
        deny={vi.fn()}
      />
    </ConfigProvider>,
  );
  expect(
    screen.getByText(/取消预计释放后，人员仍保留在原项目与原 PM 名下，已提交的长期\/短期使用申请将继续保留待审批状态/),
  ).toBeInTheDocument();
});

it('HXFP-045: 无可选目标项目时提示无有效接收项目并禁用提交按钮', () => {
  render(
    <ConfigProvider theme={{ token: { motion: false } }}>
      <SchedulingActionModal
        projects={[projects[0]]}
        operation={{
          action: 'transfer',
          rows: [baseRow({ project_id: 7, manager_id: 2, actions: ['transfer'] })],
        }}
        close={vi.fn()}
        saved={vi.fn()}
        deny={vi.fn()}
      />
    </ConfigProvider>,
  );
  expect(screen.getByText('无有效接收项目，无法发起办理。')).toBeInTheDocument();
  expect(screen.getByRole('button', { name: '确认办理' })).toBeDisabled();
});

it('HXFP-049: 批量审批支持同批逐人分别同意与拒绝并填写各自拒绝原因', async () => {
  vi.mocked(schedulingApi.action).mockResolvedValue([
    { person_id: 1, status: 'SUCCEEDED', version: 4, error_code: '' },
    { person_id: 2, status: 'SUCCEEDED', version: 4, error_code: '' },
  ]);
  const saved = vi.fn();
  const rows = [
    baseRow({
      key: 'a:11',
      person_id: 1,
      name: '甲',
      arrangement_id: 11,
      action_project_id: 7,
      action_pm_id: 2,
      actions: ['decide_transfer'],
    }),
    baseRow({
      key: 'a:12',
      person_id: 2,
      name: '乙',
      employee_no: 'A1',
      arrangement_id: 12,
      action_project_id: 7,
      action_pm_id: 2,
      actions: ['decide_transfer'],
    }),
  ];
  render(
    <ConfigProvider theme={{ token: { motion: false } }}>
      <SchedulingActionModal
        projects={projects}
        operation={{ action: 'decide_transfer', rows }}
        close={vi.fn()}
        saved={saved}
        deny={vi.fn()}
      />
    </ConfigProvider>,
  );
  const bGroup = screen.getByRole('radiogroup', { name: '乙确认意见' });
  fireEvent.click(bGroup.querySelector('input[value="false"]') ?? screen.getAllByLabelText('拒绝')[1]);
  const reasonBox = await screen.findByLabelText('乙拒绝原因（最多 1000 字）');
  fireEvent.change(reasonBox, { target: { value: '原项目暂无法释放' } });
  fireEvent.click(screen.getByRole('button', { name: '确认办理' }));
  await waitFor(() => expect(schedulingApi.action).toHaveBeenCalledTimes(1));
  const [, payload] = vi.mocked(schedulingApi.action).mock.calls[0];
  expect(payload.rows).toEqual([
    expect.objectContaining({ person_id: 1, approved: true, reason: '' }),
    expect.objectContaining({ person_id: 2, approved: false, reason: '原项目暂无法释放' }),
  ]);
  expect(saved).toHaveBeenCalledTimes(1);
});

it('HXFP-087/120/220: REST_OCCUPIED 显示中文原因、核实页展示来源失败与截至时间、前任 PM 缺失展示未记录', async () => {
  vi.mocked(schedulingApi.action).mockResolvedValue([
    { person_id: 1, status: 'FAILED', version: 3, error_code: 'REST_OCCUPIED' },
  ]);
  render(
    <ConfigProvider theme={{ token: { motion: false } }}>
      <SchedulingActionModal
        projects={projects}
        operation={{ action: 'rest', rows: [baseRow({ classification: 'INTERN', actions: ['rest'] })] }}
        close={vi.fn()}
        saved={vi.fn()}
        deny={vi.fn()}
      />
    </ConfigProvider>,
  );
  fireEvent.click(screen.getByRole('button', { name: '确认办理' }));
  expect(await screen.findByText(/已有有效调休安排，时间重叠/)).toBeInTheDocument();

  vi.mocked(schedulingApi.rows).mockResolvedValue({
    items: [baseRow({ key: 'c:20', kind: 'CASE', case_id: 20, status: 'OPEN', reason: 'UNCOVERED', actions: [] })],
    total: 1,
    scope_total: 1,
    source_sync: {
      last_success_at: '2026-12-02T04:00:00Z',
      latest_failed_at: '2026-12-02T08:00:00Z',
      latest_error_code: 'upstream_timeout',
      failed_project_names: ['项目七'],
    },
  });
  window.history.replaceState(null, '', '/project-people?view=cases');
  render(<ProjectPeoplePage {...pageProps} />);
  expect(await screen.findByText(/产出来源最近一次同步失败（项目七）/)).toBeVisible();
  expect(screen.getByText(/已保留上次成功数据，数据截至/)).toBeVisible();
  expect(screen.getByText(/上游同步响应超时/)).toBeVisible();
  expect(screen.queryByText(/upstream_timeout/)).not.toBeInTheDocument();

  vi.mocked(schedulingApi.rows).mockResolvedValue({
    items: [baseRow({ key: 'c:21', kind: 'CASE', case_id: 21, status: 'OPEN', reason: 'UNCOVERED', actions: [] })],
    total: 1,
    scope_total: 1,
    source_sync: {
      last_success_at: '2026-12-02T04:00:00Z',
      latest_failed_at: '2026-12-02T08:00:00Z',
      latest_error_code: 'row_errors',
      failed_project_names: ['项目一', '项目二', '项目三', '项目四', '项目五'],
    },
  });
  render(<ProjectPeoplePage {...pageProps} />);
  expect(await screen.findByText(/项目一、项目二、项目三 等 5 个项目/)).toBeVisible();
  expect(screen.getByText(/存在数据行校验异常/)).toBeVisible();
  expect(screen.queryByText(/row_errors/)).not.toBeInTheDocument();
  expect(screen.queryByText(/项目五/)).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole('button', { name: '展开全部' }));
  expect(screen.getByText(/项目五/)).toBeVisible();
  fireEvent.click(screen.getByRole('button', { name: '收起' }));
  expect(screen.queryByText(/项目五/)).not.toBeInTheDocument();

  vi.mocked(schedulingApi.rows).mockResolvedValue({
    items: [
      baseRow({
        key: 'a:30',
        kind: 'LEAVE',
        status: 'ACTIVE',
        manager_id: null,
        manager_name: '',
        actions: [],
        rest_summary: {
          starts_on: '2026-12-01',
          restored_on: null,
          planned_resume_on: null,
          rest_days: null,
          original_pm_name: null,
          receiver_project_name: null,
          receiver_pm_name: null,
        },
      }),
    ],
    total: 1,
    scope_total: 1,
  });
  window.history.replaceState(null, '', '/project-people?view=rests');
  render(<ProjectPeoplePage {...pageProps} />);
  expect(await screen.findByText('未记录')).toBeVisible();
});

it('HXFP-020: 混选不兼容类型时禁用全部批量按钮并显示调整选择提示', async () => {
  vi.mocked(schedulingApi.workspace).mockResolvedValue({
    projects,
    can_handle_assigned: false,
    fulltime: 1,
    interns: 1,
    confirm: 0,
    reviews: 0,
  });
  vi.mocked(schedulingApi.rows).mockResolvedValue({
    items: [
      baseRow({ key: 'p:7:1', person_id: 1, name: '全职甲', classification: 'FULL_TIME', actions: ['publish'] }),
      baseRow({ key: 'p:7:2', person_id: 2, name: '实习乙', classification: 'INTERN', status: '', actions: ['rest'] }),
    ],
    total: 2,
    scope_total: 2,
  });
  window.history.replaceState(null, '', '/project-people');
  render(<ProjectPeoplePage {...pageProps} />);
  await screen.findByText('全职甲');
  const checkboxes = screen.getAllByRole('checkbox');
  fireEvent.click(checkboxes[1]);
  fireEvent.click(checkboxes[2]);
  expect(
    await screen.findByText('当前所选对象类型不兼容或无共同可执行动作，请调整选择'),
  ).toBeVisible();
  expect(screen.getByRole('button', { name: '批量设置预计释放' })).toBeDisabled();
  expect(screen.getByRole('button', { name: '批量安排调休' })).toBeDisabled();
});

it('HXFP-027/185/190/191: 提交遇到 FORBIDDEN 撤权时关闭弹窗并清除旧详情，新增异常原因具备中文标签', async () => {
  expect(label('SETTLEMENT_EXCEEDS_ATTENDANCE')).toBe('项目结算工时大于出勤工时');
  expect(label('OUTPUT_WITHOUT_CLOCKIN')).toBe('有产出或项目出勤但无飞书打卡');
  expect(label('CLOCKIN_WITHOUT_OUTPUT')).toBe('有飞书打卡但无产出或项目出勤');

  vi.mocked(schedulingApi.workspace).mockResolvedValue({
    projects,
    can_handle_assigned: false,
    fulltime: 1,
    interns: 0,
    confirm: 0,
    reviews: 0,
  });
  vi.mocked(schedulingApi.rows).mockResolvedValue({
    items: [
      baseRow({
        key: 'a:77',
        person_id: 1,
        name: '敏感人员甲',
        kind: 'RELEASE',
        status: 'PUBLISHED',
        arrangement_id: 77,
        actions: ['withdraw'],
      }),
    ],
    total: 1,
    scope_total: 1,
  });
  vi.mocked(schedulingApi.action).mockResolvedValue([
    { person_id: 1, status: 'FAILED', version: 3, error_code: 'FORBIDDEN' },
  ]);
  window.history.replaceState(null, '', '/project-people');
  render(
    <ConfigProvider theme={{ token: { motion: false } }}>
      <ProjectPeoplePage {...pageProps} />
    </ConfigProvider>,
  );
  fireEvent.click(await screen.findByRole('button', { name: '详情' }));
  expect(await screen.findByText('安排详情')).toBeVisible();
  expect(screen.queryByText('业务编号')).toBeNull();

  // 打开办理弹窗后权限被收回，后端返回 FORBIDDEN -> 弹窗关闭、清空逐人结果、关闭旧详情抽屉并重新读取工作区
  fireEvent.click(screen.getAllByRole('button', { name: '取消预计释放' }).at(-1)!);
  const confirmBtn = await screen.findByRole('button', { name: '确认办理' });
  vi.mocked(schedulingApi.rows).mockResolvedValue({ items: [], total: 0, scope_total: 0 });
  fireEvent.click(confirmBtn);

  await waitFor(() => expect(screen.queryByRole('button', { name: '确认办理' })).toBeNull());
  expect(screen.queryByText('安排详情')).toBeNull();
  expect(screen.queryByText(/敏感人员甲 ·/)).toBeNull();
});

it('P3 回归：通知与日志记录时间格式化为 YYYY-MM-DD HH:mm，单项目产出核实详情使用宽抽屉', async () => {
  vi.mocked(schedulingApi.rows).mockImplementation(async (query) => {
    if (query.view === 'history') {
      return {
        items: [
          baseRow({
            key: 'e:901',
            kind: '发布预计释放',
            status: 'SENT',
            recorded_at: '2026-12-16T08:36:09.883716+00:00',
            delivery_attempts: 1,
            actions: [],
          }),
        ],
        total: 1,
        scope_total: 1,
      };
    }
    if (query.view === 'cases') {
      return {
        items: [
          baseRow({
            key: 'c:55',
            case_id: 55,
            kind: 'CASE',
            status: 'OPEN',
            reason: 'UNCOVERED',
            unresolved_count: 1,
            unresolved_hours: '8',
            actions: [],
            details: [
              {
                evidence_id: 701,
                source_version: 'v1',
                source_revision_id: 12,
                previous_evidence_id: null,
                previous_hours: null,
                work_date: '2026-12-10',
                attendance_hours: '8',
                resolved: false,
                current_reason: 'UNCOVERED',
                pending: false,
                source_employee_no: 'A0',
                source_record_key: 'rk-1',
              },
            ],
          }),
        ],
        total: 1,
        scope_total: 1,
      };
    }
    return { items: [baseRow()], total: 1, scope_total: 1 };
  });

  render(
    <ConfigProvider theme={{ token: { motion: false } }}>
      <ProjectPeoplePage {...pageProps} />
    </ConfigProvider>,
  );

  fireEvent.click(await screen.findByRole('tab', { name: '通知与日志' }));
  expect(await screen.findByText('2026-12-16 16:36')).toBeVisible();
  expect(screen.queryByText(/883716/)).toBeNull();

  fireEvent.click(screen.getByRole('tab', { name: /产出核实与补办/ }));
  await screen.findByRole('columnheader', { name: '核实原因' });
  await waitFor(() => expect(screen.getByText('待补办')).toBeVisible());
  fireEvent.click(screen.getByRole('button', { name: '详情' }));
  expect(await screen.findByRole('columnheader', { name: '业务日期' })).toBeVisible();
  const drawerWrapper = document.querySelector('.ant-drawer-content-wrapper');
  expect(drawerWrapper?.getAttribute('style')).toContain('960px');
});

it('R25-01/02/04/05/07/08/09/10: 统一PM口径、隐藏数字编号、宽抽屉时间轴、脱零工时、空值占位与调休无批量隐藏勾选列', async () => {
  vi.mocked(schedulingApi.rows).mockImplementation(async (query) => {
    if (query.row_key === 'p:7:1') {
      return {
        items: [
          baseRow({
            key: 'p:7:1',
            arrangement_id: 34,
            manager_id: null,
            manager_name: '',
            actions: [],
            timeline: [
              {
                action: 'loan_confirmed',
                actor_name: '项目经理甲',
                recorded_at: '2026-12-02T10:36:13.203167+00:00',
                before: {
                  version: '1',
                  ends_on: '2026-12-03',
                  project_id: '303',
                  status: 'PENDING',
                },
                after: {
                  version: '2',
                  ends_on: '2026-12-03',
                  project_id: '303',
                  project_name: '电商语音项目',
                  status: 'CONFIRMED',
                  decided_at: '2026-12-02T10:36:13.203167+00:00',
                },
              },
            ],
          }),
        ],
        total: 1,
        scope_total: 1,
      };
    }
    if (query.view === 'rests') {
      return {
        items: [
          baseRow({
            key: 'a:88',
            kind: 'LEAVE',
            status: 'ENDED',
            actions: [],
            rest_summary: {
              starts_on: '2026-12-01',
              restored_on: '2026-12-05',
              planned_resume_on: null,
              rest_days: 4,
              original_pm_name: '经理甲',
              receiver_project_name: null,
              receiver_pm_name: null,
            },
          }),
        ],
        total: 1,
        scope_total: 1,
      };
    }
    if (query.view === 'history') {
      return {
        items: [
          baseRow({
            key: 'e:902',
            kind: 'loan_started',
            status: 'SENT',
            actor_name: '系统',
            authorizer_name: '',
            manager_name: '',
            recipient_name: '',
            recorded_at: '2026-12-16T08:36:09+00:00',
            delivery_attempts: 1,
            actions: [],
          }),
        ],
        total: 1,
        scope_total: 1,
      };
    }
    if (query.view === 'cases') {
      return {
        items: [
          baseRow({
            key: 'c:66',
            case_id: 66,
            kind: 'CASE',
            status: 'OPEN',
            reason: 'UNCOVERED',
            unresolved_count: 1,
            unresolved_hours: '4',
            actions: [],
            details: [
              {
                evidence_id: 211,
                source_version: '1',
                source_revision_id: 13272,
                previous_evidence_id: 200,
                previous_hours: '2.500000',
                work_date: '2026-12-10',
                attendance_hours: '4.000000',
                resolved: false,
                current_reason: 'UNCOVERED',
                pending: false,
                source_employee_no: 'A0',
                source_record_key: 'rk-211',
              },
            ],
          }),
        ],
        total: 1,
        scope_total: 1,
      };
    }
    return {
      items: [baseRow({ key: 'p:7:1', manager_id: null, manager_name: '', actions: [] })],
      total: 1,
      scope_total: 1,
    };
  });

  render(
    <ConfigProvider theme={{ token: { motion: false } }}>
      <ProjectPeoplePage {...pageProps} />
    </ConfigProvider>,
  );

  // R25-10: 操作列固定在右侧；R25-01: 空 PM 在列表与抽屉统一为“未记录”且隐藏业务编号
  const actionHeader = await screen.findByRole('columnheader', { name: '操作' });
  expect(actionHeader).toHaveClass('ant-table-cell-fix-end');
  expect(screen.getByText('未记录')).toBeVisible();

  fireEvent.click(screen.getByRole('button', { name: '详情' }));
  const drawer = await screen.findByRole('dialog');
  const wrapper = document.querySelector('.ant-drawer-content-wrapper');
  expect(wrapper?.getAttribute('style')).toContain('720px');
  expect(within(drawer).queryByText('业务编号')).toBeNull();
  const pmLabel = within(drawer).getByText('当前所属 PM', { selector: '.ant-descriptions-item-label' });
  expect(pmLabel.closest('.ant-descriptions-item')).toHaveTextContent('当前所属 PM未记录');

  // R25-08: 办理记录时间轴、北京时间、隐藏业务版本/项目编号303、过滤 A -> A 冗余 diff
  expect(within(drawer).getByText('2026-12-02 18:36')).toBeVisible();
  expect(within(drawer).queryByText(/10:36:13|\+00:00/)).toBeNull();
  expect(within(drawer).queryByText('业务版本')).toBeNull();
  expect(within(drawer).queryByText(/2026-12-03 → 2026-12-03/)).toBeNull();
  expect(within(drawer).getByText('电商语音项目')).toBeVisible();
  expect(within(drawer).getByText('待确认 → 已确认待生效')).toBeVisible();

  fireEvent.click(within(drawer).getByRole('button', { name: /Close|关闭/ }));

  // R25-02: 调休记录无批量动作时隐藏勾选列与全选搜索结果按钮
  fireEvent.click(screen.getByRole('tab', { name: '调休记录' }));
  expect(await screen.findByRole('columnheader', { name: '调休日数（恢复日不计）' })).toBeVisible();
  expect(screen.queryByRole('button', { name: '全选搜索结果' })).toBeNull();
  expect(screen.queryAllByRole('checkbox')).toHaveLength(0);

  // R25-04: 通知与日志空值统一展示“—”
  fireEvent.click(screen.getByRole('tab', { name: '通知与日志' }));
  const logRow = await screen.findByRole('row', { name: /甲.*A0/ });
  const dashes = within(logRow).getAllByText('—');
  expect(dashes.length).toBeGreaterThanOrEqual(3);

  // R25-09: 产出核实明细工时去尾随零，隐藏 3 列底层编号
  fireEvent.click(screen.getByRole('tab', { name: /产出核实与补办/ }));
  await screen.findByRole('columnheader', { name: '核实原因' });
  fireEvent.click(screen.getByRole('button', { name: '详情' }));
  const caseDrawer = await screen.findByRole('dialog');
  expect(await within(caseDrawer).findByText('4')).toBeVisible();
  expect(within(caseDrawer).getByText('2.5')).toBeVisible();
  expect(within(caseDrawer).queryByText('4.000000')).toBeNull();
  expect(within(caseDrawer).queryByText('证据编号')).toBeNull();
  expect(within(caseDrawer).queryByText('证据版本')).toBeNull();
  expect(within(caseDrawer).queryByText('来源修订编号')).toBeNull();
});
