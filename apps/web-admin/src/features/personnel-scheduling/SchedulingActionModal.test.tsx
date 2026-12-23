import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import { SchedulingActionModal } from './SchedulingActionModal';
import PersonnelPoolPage from './PersonnelPoolPage';
import { SchedulingDetail } from './SchedulingDetail';
import { schedulingApi, type Project, type Row } from './api';

afterEach(() => vi.restoreAllMocks());

function renderBackfill(workDates: string[]) {
  const row: Row = {
    key: 'case:1', name: '甲', employee_no: 'A1', project_name: '目标', project_id: 7,
    person_id: 11, manager_id: 9, manager_name: '乙', actions: ['backfill'],
    version: 1, kind: 'CASE', status: 'OPEN', classification: 'FULL_TIME', classification_reason: '', relation: '',
    actor_name: '', authorizer_name: '', historical: true, recorded_at: '', reason: '', overdue: false,
    starts_on: '2026-11-18', ends_on: '2026-11-23',
    origin_choices: [{ id: 1, name: '原项目' }],
    details: workDates.map((workDate, index) => ({
      evidence_id: 5 + index, work_date: workDate, attendance_hours: '3',
      source_version: '1', source_revision_id: null, previous_evidence_id: null,
      previous_hours: null, resolved: false, pending: false, current_reason: 'UNCOVERED',
    })),
  };
  const saved = vi.fn();
  const deny = vi.fn();
  render(<SchedulingActionModal operation={{ action: 'backfill', rows: [row] }} projects={[]}
    close={vi.fn()} saved={saved} deny={deny} />);
  return { saved, deny };
}

it('补办从借调切为换项仅发送所选出勤的核实期间', async () => {
  const action = vi.spyOn(schedulingApi, 'action').mockResolvedValue([]);
  renderBackfill(['2026-11-20', '2026-11-18', '2026-11-21']);
  expect(await screen.findByText('核实截止日期（含当日）')).toBeInTheDocument();
  fireEvent.click(screen.getByRole('radio', {name: '正式换项'}));
  await waitFor(() => expect(screen.queryByText('核实截止日期（含当日）')).toBeNull());
  fireEvent.click(screen.getByText('2026-11-21 · 3 小时').closest('.ant-select-selection-item')!
    .querySelector('.ant-select-selection-item-remove')!);
  fireEvent.click(screen.getByRole('button', {name: '确认办理'}));
  await waitFor(() => expect(action).toHaveBeenCalledTimes(1));
  const [kind, body] = action.mock.calls[0];
  expect(kind).toBe('backfill_transfer');
  const sent = JSON.parse(JSON.stringify(body.rows[0]));
  expect(sent).not.toHaveProperty('ends_on');
  expect(sent.evidence_ids).toEqual([5, 6]);
  expect(sent.verified_through).toBe('2026-11-20');
});

it.each([
  { workDates: ['2026-11-19'], startsOn: '2026-11-20' },
  { workDates: ['2026-11-18', '2026-11-20'], startsOn: '2026-11-19' },
])('换项开始日晚于所选出勤时保留表单并阻止提交（$workDates / $startsOn）', async ({ workDates, startsOn }) => {
  const action = vi.spyOn(schedulingApi, 'action').mockResolvedValue([]);
  const { saved, deny } = renderBackfill(workDates);
  fireEvent.click(screen.getByRole('radio', { name: '正式换项' }));
  const start = screen.getByLabelText('开始 / 生效日期');
  fireEvent.change(start, { target: { value: startsOn } });
  fireEvent.keyDown(start, { key: 'Enter', code: 'Enter' });
  fireEvent.blur(start);
  expect(start).toHaveValue(startsOn);
  fireEvent.click(screen.getByRole('button', { name: '确认办理' }));

  const dialog = within(screen.getByRole('dialog'));
  await waitFor(() => {
    expect(action).not.toHaveBeenCalled();
    expect(dialog.getByRole('alert')).toHaveTextContent('开始日期不能晚于任一所选出勤日期');
  });
  expect(start).toHaveValue(startsOn);
  for (const workDate of workDates) {
    expect(dialog.getByText(`${workDate} · 3 小时`)).toBeInTheDocument();
  }
  expect(saved).not.toHaveBeenCalled();
  expect(deny).not.toHaveBeenCalled();
});

it('通过批量与行内发起调配打开弹窗，表格无拖拽手柄，只开放所选人员可用的使用方式，取消后没有提交', async () => {
  window.history.replaceState(null, '', '/project-intern-pool');
  const rows: Row[] = ['甲', '乙', '丙'].map((name, i) => ({
    key: 'release:' + i, name, employee_no: 'D' + i, project_name: '原项目', project_id: 7,
    person_id: i + 1, manager_id: 9, manager_name: '原PM', actions: ['transfer'],
    version: 1, kind: 'RELEASE', status: 'PUBLISHED', classification: 'FULL_TIME', classification_reason: '', relation: '',
    actor_name: '', authorizer_name: '', historical: false, recorded_at: '', reason: '', overdue: false,
  }));
  vi.spyOn(schedulingApi, 'workspace').mockResolvedValue({
    projects: [
      { id: 2, name: '接收项目', project_code: 'P-02', pm_id: 3, pm_name: 'PM乙', actions: ['request'], eligible_target: true, current: true },
      { id: 3, name: '另一目标', project_code: 'P-03', pm_id: 4, pm_name: 'PM丙', actions: ['request'], eligible_target: true, current: true },
    ],
    fulltime: 3, can_handle_assigned: true, interns: 0, confirm: 0, reviews: 0,
  });
  vi.spyOn(schedulingApi, 'rows').mockResolvedValue({ items: rows, total: 3 });
  const action = vi.spyOn(schedulingApi, 'action').mockResolvedValue([]);
  render(<PersonnelPoolPage navigate={vi.fn()} />);
  fireEvent.click(await screen.findByRole('tab', { name: '已释放全职' }));
  const rowFor = (name: string) => screen.getByText(name, { exact: true }).closest('tr')!;
  await screen.findByText('甲');
  expect(screen.queryByRole('complementary')).toBeNull();
  expect(screen.queryByLabelText(/拖动/)).toBeNull();
  // 全职池合并长期、短期为一个入口。
  expect(within(rowFor('甲')).getByRole('button', { name: '发起调配' })).toBeVisible();
  expect(within(rowFor('甲')).queryByRole('button', { name: /长期使用|短期使用|调整项目/ })).toBeNull();
  for (const name of ['甲', '乙']) fireEvent.click(within(rowFor(name)).getByRole('checkbox'));
  const triggers: [string, number, () => void][] = [
    ['甲', 2, () => fireEvent.click(screen.getByRole('button', { name: '批量发起调配' }))],
    ['丙', 1, () => fireEvent.click(within(rowFor('丙')).getByRole('button', { name: '发起调配' }))],
  ];
  for (const [name, n, trigger] of triggers) {
    trigger();
    const modal = await screen.findByRole('dialog');
    expect(within(modal).getByText('本次办理 ' + n + ' 人')).toBeInTheDocument();
    expect(within(modal).getByLabelText('目标项目')).toBeInTheDocument();
    expect(within(modal).getByLabelText('开始 / 生效日期')).toBeRequired();
    expect(within(modal).getByRole('radio', { name: '长期使用' })).toBeChecked();
    expect(within(modal).getByRole('radio', { name: '短期使用' })).toBeDisabled();
    expect(within(modal).getByText('跨 PM 需原 PM 或其项目 PA 审批；PA 办理后会通知原 PM。')).toBeInTheDocument();
    expect(within(modal).getByText(new RegExp('^' + name + ' ·'))).toBeInTheDocument();
    if (n === 2) expect(within(modal).getByText(/^乙 ·/)).toBeInTheDocument();
    fireEvent.click(within(modal).getByRole('button', { name: /取消|Cancel/ }));
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull());
  }
  expect(action).not.toHaveBeenCalled();
});

function renderPick() {
  const row: Row = {
    key: 'r:31', name: '丁', employee_no: 'E1', project_name: '原项目', project_id: 7,
    person_id: 11, manager_id: 9, manager_name: '原PM', actions: ['transfer', 'loan'],
    arrangement_id: 31, version: 2, kind: 'RELEASE', status: 'PUBLISHED', classification: 'FULL_TIME',
    classification_reason: '', relation: 'OWN', actor_name: '', authorizer_name: '', historical: false,
    recorded_at: '', reason: '', overdue: false, starts_on: '2026-11-30',
  };
  const projects: Project[] = [
    { id: 2, name: '接收项目', project_code: 'P-02', pm_id: 3, pm_name: 'PM乙', actions: ['request'], eligible_target: true, current: true },
  ];
  const action = vi.spyOn(schedulingApi, 'action').mockResolvedValue([
    { person_id: 11, status: 'SUCCEEDED', version: 3, error_code: '' },
  ]);
  render(<SchedulingActionModal operation={{ action: 'pick', rows: [row], target: 2 }} projects={projects}
    close={vi.fn()} saved={vi.fn()} deny={vi.fn()} />);
  return action;
}
function pickDate(label: string, value: string) {
  const input = screen.getByLabelText(label);
  fireEvent.change(input, { target: { value } });
  fireEvent.keyDown(input, { key: 'Enter', code: 'Enter' });
  fireEvent.blur(input);
}

it('发起调配须选择使用方式，短期使用必填计划使用至并映射为 loan', async () => {
  const action = renderPick();
  expect(screen.getByRole('dialog', { name: '发起调配' })).toBeInTheDocument();
  expect(screen.getByRole('radio', { name: '长期使用' })).not.toBeChecked();
  expect(screen.getByRole('radio', { name: '短期使用' })).not.toBeChecked();
  pickDate('开始 / 生效日期', '2026-12-01');
  fireEvent.click(screen.getByRole('button', { name: '确认办理' }));
  expect(await screen.findByText('请选择使用方式')).toBeInTheDocument();
  fireEvent.click(screen.getByRole('radio', { name: '短期使用' }));
  expect(await screen.findByText(/短期使用到期不会自动结束，须由你或本项目 PA 主动归还/)).toBeInTheDocument();
  expect(screen.getByLabelText('计划使用至（含当日）')).toBeRequired();
  fireEvent.click(screen.getByRole('button', { name: '确认办理' }));
  expect(await screen.findByText('请选择截止日期')).toBeInTheDocument();
  expect(action).not.toHaveBeenCalled();
  pickDate('计划使用至（含当日）', '2026-12-15');
  fireEvent.click(screen.getByRole('button', { name: '确认办理' }));
  await waitFor(() => expect(action).toHaveBeenCalledTimes(1));
  const [kind, body] = action.mock.calls[0];
  expect(kind).toBe('loan');
  expect(body.rows).toEqual([expect.objectContaining({
    person_id: 11, project_id: 2, represented_pm_id: 3, original_project_id: 7, release_id: 31,
    arrangement_id: 31, version: 2, starts_on: '2026-12-01', ends_on: '2026-12-15',
  })]);
});

it('发起调配选择长期使用时映射为 transfer，不发送截止日期', async () => {
  const action = renderPick();
  fireEvent.click(screen.getByRole('radio', { name: '长期使用' }));
  expect(await screen.findByText('审批通过并生效后，此人的管理 PM 变更为目标项目 PM。')).toBeInTheDocument();
  expect(screen.queryByLabelText('计划使用至（含当日）')).toBeNull();
  pickDate('开始 / 生效日期', '2026-12-01');
  fireEvent.click(screen.getByRole('button', { name: '确认办理' }));
  await waitFor(() => expect(action).toHaveBeenCalledTimes(1));
  const [kind, body] = action.mock.calls[0];
  expect(kind).toBe('transfer');
  const sent = JSON.parse(JSON.stringify(body.rows[0]));
  expect(sent).not.toHaveProperty('ends_on');
  expect(sent).toMatchObject({ project_id: 2, represented_pm_id: 3, original_project_id: 7, release_id: 31, starts_on: '2026-12-01' });
});

it('已生效安排独立显示待核实及业务日', async () => {
  vi.spyOn(schedulingApi, 'rows').mockResolvedValue({ total: 1, items: [{
    key: 'a:4', version: 3, name: '甲', employee_no: 'D1', project_name: '目标项目',
    person_id: 3, project_id: 2, manager_id: 5, manager_name: 'PM乙', actions: [],
    kind: 'TRANSFER', status: 'ACTIVE', classification: '', classification_reason: '', relation: '',
    actor_name: '', authorizer_name: '', historical: false, recorded_at: '', reason: '', overdue: false,
    output_check: { status: 'NEEDS_VERIFICATION', work_date: '2026-11-19', projects: [] },
  }]});
  render(<SchedulingDetail query={{view:'requests',project_id:2}} rowKey="a:4"
    navigate={vi.fn()} act={vi.fn()} onDenied={vi.fn()} canReadPerson={false}/>);
  expect(await screen.findByText(/2026-11-19.*待核实/)).toBeInTheDocument();
  expect(screen.getByText('生效中')).toBeInTheDocument();
});

it('实习生安排调休支持切换预计调休并必填预计调休至，领用自动带出截止日并提交 borrow_rest', async () => {
  const internRow: Row = {
    key: 'p:7:21',
    name: '实习生甲',
    employee_no: 'INT1',
    project_name: '原项目',
    project_id: 7,
    person_id: 21,
    manager_id: 9,
    manager_name: '原PM',
    actions: ['rest'],
    arrangement_id: 41,
    version: 1,
    kind: 'PERSON',
    status: '',
    classification: 'INTERN',
    classification_reason: '',
    relation: 'OWN',
    actor_name: '',
    authorizer_name: '',
    historical: false,
    recorded_at: '',
    reason: '',
    overdue: false,
  };
  const projects: Project[] = [
    { id: 7, name: '原项目', project_code: 'P-07', pm_id: 9, pm_name: '原PM', actions: ['leave', 'change'], eligible_target: true, current: true },
    { id: 2, name: '领用项目', project_code: 'P-02', pm_id: 3, pm_name: 'PM乙', actions: ['request'], eligible_target: true, current: true },
  ];
  const action = vi.spyOn(schedulingApi, 'action').mockResolvedValue([
    { person_id: 21, status: 'SUCCEEDED', version: 2, error_code: '' },
  ]);
  const { unmount } = render(
    <SchedulingActionModal
      operation={{ action: 'rest', rows: [internRow] }}
      projects={projects}
      close={vi.fn()}
      saved={vi.fn()}
      deny={vi.fn()}
    />,
  );
  expect(screen.getByRole('radio', { name: '直接调休（无归队计划）' })).toBeChecked();
  expect(screen.queryByLabelText('预计调休至（含当日）')).toBeNull();
  fireEvent.click(screen.getByRole('radio', { name: '预计调休（计划归队）' }));
  expect(await screen.findByLabelText('预计调休至（含当日）')).toBeRequired();
  pickDate('开始 / 生效日期', '2026-12-01');
  pickDate('预计调休至（含当日）', '2026-12-10');
  fireEvent.click(screen.getByRole('button', { name: '确认办理' }));
  await waitFor(() => expect(action).toHaveBeenCalledTimes(1));
  expect(action.mock.calls[0][0]).toBe('rest');
  expect(action.mock.calls[0][1].rows[0]).toMatchObject({
    person_id: 21,
    project_id: 7,
    represented_pm_id: 9,
    rest_mode: 'PLANNED',
    starts_on: '2026-12-01',
    ends_on: '2026-12-10',
  });
  unmount();

  action.mockClear();
  const plannedLeaveRow: Row = {
    ...internRow,
    key: 'a:41',
    kind: 'LEAVE',
    rest_mode: 'PLANNED',
    status: 'ACTIVE',
    starts_on: '2026-12-01',
    ends_on: '2026-12-10',
    actions: ['borrow_rest'],
  };
  render(
    <SchedulingActionModal
      operation={{ action: 'borrow_rest', rows: [plannedLeaveRow], target: 2 }}
      projects={projects}
      close={vi.fn()}
      saved={vi.fn()}
      deny={vi.fn()}
    />,
  );
  expect(screen.getByRole('dialog', { name: '领用' })).toBeInTheDocument();
  expect(screen.getByLabelText('计划使用至（含当日）')).toHaveValue('2026-12-10');
  pickDate('开始 / 生效日期', '2026-12-03');
  fireEvent.click(screen.getByRole('button', { name: '确认办理' }));
  await waitFor(() => expect(action).toHaveBeenCalledTimes(1));
  expect(action.mock.calls[0][0]).toBe('borrow_rest');
  expect(action.mock.calls[0][1].rows[0]).toMatchObject({
    person_id: 21,
    project_id: 2,
    represented_pm_id: 3,
    arrangement_id: 41,
    version: 1,
    starts_on: '2026-12-03',
    ends_on: '2026-12-10',
  });
});
