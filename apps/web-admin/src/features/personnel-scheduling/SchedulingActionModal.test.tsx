import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import { SchedulingActionModal } from './SchedulingActionModal';
import PersonnelSchedulingPage from './PersonnelSchedulingPage';
import { SchedulingDetail } from './SchedulingDetail';
import { schedulingApi, type Row } from './api';

afterEach(() => vi.restoreAllMocks());

function renderBackfill(workDates: string[]) {
  const row: Row = {
    key: 'case:1', name: '甲', employee_no: 'A1', project_name: '目标', project_id: 7,
    person_id: 11, manager_id: 9, manager_name: '乙', actions: ['backfill'],
    version: 1, kind: 'CASE', status: 'OPEN', classification: 'FULL_TIME', classification_reason: '', relation: '',
    actor_name: '', authorizer_name: '', historical: true, recorded_at: '', reason: '',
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

it('拖已选组和未选人员仅预填目标项目，取消后没有提交', async () => {
  const rows: Row[] = ['甲', '乙', '丙'].map((name, i) => ({
    key: 'release:' + i, name, employee_no: 'D' + i, project_name: '原项目', project_id: 7,
    person_id: i + 1, manager_id: 9, manager_name: '原PM', actions: ['transfer'],
    version: 1, kind: 'RELEASE', status: 'PUBLISHED', classification: 'FULL_TIME', classification_reason: '', relation: '',
    actor_name: '', authorizer_name: '', historical: false, recorded_at: '', reason: '',
  }));
  vi.spyOn(schedulingApi, 'workspace').mockResolvedValue({
    projects: [
      { id: 2, name: '接收项目', project_code: 'P-02', pm_id: 3, pm_name: 'PM乙', actions: ['request'], eligible_target: true },
      { id: 3, name: '另一目标', project_code: 'P-03', pm_id: 4, pm_name: 'PM丙', actions: ['request'], eligible_target: true },
    ],
    fulltime: 3, can_handle_assigned: true, interns: 0, confirm: 0, reviews: 0,
  });
  vi.spyOn(schedulingApi, 'rows').mockResolvedValue({ items: rows, total: 3 });
  const action = vi.spyOn(schedulingApi, 'action').mockResolvedValue([]);
  render(<PersonnelSchedulingPage pool navigate={vi.fn()} />);
  fireEvent.click(await screen.findByRole('tab', { name: '全职员工' }));
  const rowFor = (name: string) => screen.getByText(name, {exact: true}).closest('tr')!;
  await screen.findByText('甲');
  for (const name of ['甲','乙']) fireEvent.click(within(rowFor(name)).getByRole('checkbox'));
  for (const [name, n] of [['甲', 2],['丙', 1]] as const) {
    const handle = within(rowFor(name)).getByLabelText(`拖动${name}`);
    expect(handle).toBeVisible();
    expect(handle).toHaveAttribute('draggable', 'true');
    fireEvent.dragStart(handle, {dataTransfer: {setData: vi.fn()}});
    expect(screen.getByText('拖入人员后填写办理日期')).toBeVisible();
    const target = screen.getByRole('button', {name: /接收项目.*P-02/});
    expect(fireEvent.dragOver(target)).toBe(false);
    fireEvent.drop(target);
    const modal = await screen.findByRole('dialog');
    expect(within(modal).getByText('本次办理 '+n+' 人')).toBeInTheDocument();
    expect(within(modal).getByText('接收项目')).toBeInTheDocument();
    expect(within(modal).getByLabelText('开始 / 生效日期')).toBeRequired();
    expect(within(modal).getByText(new RegExp('^'+name+' ·'))).toBeInTheDocument();
    if (n === 2) expect(within(modal).getByText(/^乙 ·/)).toBeInTheDocument();
    fireEvent.click(within(modal).getByRole('button', {name: /取消|Cancel/}));
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull());
  }
  expect(action).not.toHaveBeenCalled();
});

it('已生效安排独立显示待核实及业务日', async () => {
  vi.spyOn(schedulingApi, 'rows').mockResolvedValue({ total: 1, items: [{
    key: 'a:4', version: 3, name: '甲', employee_no: 'D1', project_name: '目标项目',
    person_id: 3, project_id: 2, manager_id: 5, manager_name: 'PM乙', actions: [],
    kind: 'TRANSFER', status: 'ACTIVE', classification: '', classification_reason: '', relation: '',
    actor_name: '', authorizer_name: '', historical: false, recorded_at: '', reason: '',
    output_check: { status: 'NEEDS_VERIFICATION', work_date: '2026-11-19', projects: [] },
  }]});
  render(<SchedulingDetail query={{view:'requests',project_id:2}} rowKey="a:4"
    navigate={vi.fn()} act={vi.fn()} onDenied={vi.fn()} canReadPerson={false}/>);
  expect(await screen.findByText(/2026-11-19.*待核实/)).toBeInTheDocument();
  expect(screen.getByText('生效中')).toBeInTheDocument();
});
