import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { beforeEach, expect, it, vi } from 'vitest';
import { ConfigProvider } from 'antd';
import { PilotNavigationProvider } from '../../shared/navigation/PilotNavigationProvider';
import { PAGE_STATE_PREFIX } from '../../shared/navigation/pageStateStore';
import { ReconciliationEvidence } from './ReconciliationPanel';
import ProjectPeoplePage from './ProjectPeoplePage';
import { schedulingApi, type Row } from './api';
import { label } from './labels';
import { ApiError } from '../projects/api';
import { PERMISSIONS_CHANGED_EVENT } from '../projects/permissions';

vi.mock('./api', () => ({ schedulingApi: { workspace: vi.fn(), rows: vi.fn(), action: vi.fn() } }));
const schedulingProps = {
  canReadSchedule: true,
  canViewDirectory: false,
  navigate: (path: string) => window.history.pushState(null, '', path),
};
const readOnlyWorkspace = {
  projects: [],
  can_handle_assigned: false,
  fulltime: 0,
  interns: 0,
  confirm: 0,
  reviews: 0,
};
beforeEach(() => {
  sessionStorage.clear();
  vi.clearAllMocks();
  window.history.replaceState(null, '', '/project-people');
  vi.mocked(schedulingApi.workspace).mockResolvedValue(readOnlyWorkspace);
  vi.mocked(schedulingApi.rows).mockResolvedValue({ total: 0, items: [] });
});
it('工作区尚未就绪时已发起首屏列表查询，列表只在授权后展示', async () => {
  let finishWorkspace = () => {};
  vi.mocked(schedulingApi.workspace).mockReturnValueOnce(new Promise((resolve) => {
    finishWorkspace = () => resolve(readOnlyWorkspace);
  }));
  render(<ProjectPeoplePage {...schedulingProps} />);
  await waitFor(() => expect(schedulingApi.rows).toHaveBeenCalledTimes(1));
  expect(screen.queryByText('暂无符合条件的记录')).toBeNull();
  finishWorkspace();
  expect(await screen.findByText('暂无符合条件的记录')).toBeVisible();
  expect(schedulingApi.rows).toHaveBeenCalledTimes(1);
});

it('只读空结果保留页签，隐藏办理动作和顶部提示', async () => {
  render(<ProjectPeoplePage {...schedulingProps} />);
  expect(await screen.findByRole('tab', { name: '人员调配' })).toBeVisible();
  expect(screen.getAllByRole('tab').map((tab) => tab.textContent)).toEqual([
    '人员调配', '申请记录', '调休记录', '产出核实与补办', '通知与日志',
  ]);
  expect(screen.queryByText(/当前身份只读/)).not.toBeInTheDocument();
  expect(await screen.findByText('暂无符合条件的记录')).toBeVisible();
  expect(screen.queryByRole('button', { name: /设置预计释放|取消预计释放|批量安排调休|全选搜索结果/ })).toBeNull();
  expect(screen.queryByRole('checkbox')).toBeNull();
});
it('权限更改后隐藏旧详情并显示查询失败', async () => {
  window.history.replaceState(null, '', '/project-people?case_id=35&project_id=7');
  render(<ProjectPeoplePage {...schedulingProps} />);
  await waitFor(() => expect(schedulingApi.rows).toHaveBeenCalled());
  vi.mocked(schedulingApi.workspace).mockRejectedValue(new Error('权限已收回'));
  fireEvent(window, new Event(PERMISSIONS_CHANGED_EVENT));
  expect(await screen.findByText('权限已收回')).toBeVisible();
  expect(screen.queryByRole('tab', { name: '人员调配' })).toBeNull();
});

function publishedRows() {
  const rows: Row[] = ['甲', '乙'].map((name, index) => ({
    key: 'a:' + (index + 1),
    person_id: index + 1,
    project_id: 7,
    project_name: '项目七',
    manager_id: 9,
    manager_name: '经理甲',
    name,
    employee_no: 'A' + index,
    actions: ['withdraw'],
    kind: 'RELEASE',
    status: 'PUBLISHED',
    arrangement_id: index + 11,
    version: 3,
    classification: 'FULL_TIME',
    classification_reason: '',
    relation: 'OWN',
    reason: '',
    recorded_at: '',
    actor_name: '',
    authorizer_name: '',
    historical: false,
    overdue: false,
  }));
  vi.mocked(schedulingApi.workspace).mockResolvedValue({
    projects: [
      { id: 7, name: '项目七', pm_id: 9, pm_name: '经理甲', actions: ['release'], eligible_target: true, current: true },
    ],
    fulltime: 2,
    can_handle_assigned: false,
    interns: 0,
    confirm: 0,
    reviews: 0,
  });
  vi.mocked(schedulingApi.rows).mockImplementation(async (query) => ({
    total: query.search ? 0 : 2,
    items: query.search ? [] : query.select_all ? rows : [rows[0]],
  }));
  return rows;
}

it('申请列表按原 PM 到用人 PM 展示长期与短期使用，原 PM 缺失时标记待核实', async () => {
  const [transfer, loan] = publishedRows();
  const rows = [
    { ...transfer, kind: 'TRANSFER', status: 'PENDING', original_pm_name: '原经理', actions: [] },
    { ...loan, kind: 'SECONDMENT', status: 'PENDING', actions: [] },
  ];
  vi.mocked(schedulingApi.rows).mockResolvedValue({ items: rows, total: rows.length });
  render(<ProjectPeoplePage {...schedulingProps} />);
  fireEvent.click(await screen.findByRole('tab', { name: '申请记录' }));
  expect(await screen.findByRole('columnheader', { name: '原 PM → 用人 PM' })).toBeVisible();
  expect(screen.getAllByRole('columnheader').map((cell) => cell.textContent).filter(Boolean)).toEqual([
    '人员 / 申请', '原 PM → 用人 PM', '项目 / 时段', '状态', '操作',
  ]);
  expect(screen.getByRole('cell', { name: /甲.*A0.*长期使用/ })).toBeVisible();
  expect(screen.getByRole('cell', { name: /乙.*A1.*短期使用/ })).toBeVisible();
  expect(screen.getByRole('cell', { name: '原经理 → 经理甲' })).toBeVisible();
  expect(screen.getByRole('cell', { name: '待核实 → 经理甲' })).toBeVisible();
  expect(screen.getByText(/短期使用到期不会自动结束，须由借入 PM 或其项目 PA 归还/)).toBeVisible();
});

it('申请记录按待办范围重查，重置其他筛选时保留所选范围', async () => {
  render(<ProjectPeoplePage {...schedulingProps} />);
  fireEvent.click(await screen.findByRole('tab', { name: '申请记录' }));
  const lastQuery = () => vi.mocked(schedulingApi.rows).mock.lastCall?.[0];
  await waitFor(() => expect(lastQuery()?.view).toBe('requests'));
  expect(lastQuery()?.todo).toBeUndefined();
  const scope = within(screen.getByRole('radiogroup', { name: '申请记录范围' }));
  fireEvent.click(scope.getByText('待我确认'));
  await waitFor(() => expect(lastQuery()).toMatchObject({ view: 'requests', todo: 'confirm' }));
  fireEvent.change(screen.getByRole('textbox', { name: '搜索姓名或员工编号' }), { target: { value: '甲' } });
  await waitFor(() => expect(lastQuery()).toMatchObject({ search: '甲', todo: 'confirm' }));
  fireEvent.click(screen.getByRole('button', { name: '重置筛选' }));
  await waitFor(() => expect(lastQuery()?.search).toBeUndefined());
  expect(lastQuery()?.todo).toBe('confirm');
  fireEvent.click(scope.getByText('待归还'));
  await waitFor(() => expect(lastQuery()?.todo).toBe('return'));
  fireEvent.click(scope.getByText('全部记录'));
  await waitFor(() => expect(lastQuery()?.todo).toBeUndefined());
});

it('待办深链打开申请记录并带上待办范围，其他页签不发送该筛选', async () => {
  window.history.replaceState(null, '', '/project-people?view=requests&todo=return');
  render(<ProjectPeoplePage {...schedulingProps} />);
  expect(await screen.findByRole('tab', { name: '申请记录' })).toHaveAttribute('aria-selected', 'true');
  expect(schedulingApi.rows).toHaveBeenCalledWith(
    expect.objectContaining({ view: 'requests', todo: 'return' }),
    expect.any(AbortSignal),
  );
  const scope = within(screen.getByRole('radiogroup', { name: '申请记录范围' }));
  expect(scope.getByRole('radio', { name: '待归还' })).toBeChecked();
  fireEvent.click(screen.getByRole('tab', { name: '人员调配' }));
  await waitFor(() => expect(vi.mocked(schedulingApi.rows).mock.lastCall?.[0].view).toBe('roster'));
  expect(vi.mocked(schedulingApi.rows).mock.lastCall?.[0].todo).toBeUndefined();
  expect(screen.queryByRole('radiogroup', { name: '申请记录范围' })).toBeNull();
});

it('无效的待办参数按全部记录查询', async () => {
  window.history.replaceState(null, '', '/project-people?view=requests&todo=backfill');
  render(<ProjectPeoplePage {...schedulingProps} />);
  await waitFor(() => expect(schedulingApi.rows).toHaveBeenCalled());
  expect(vi.mocked(schedulingApi.rows).mock.lastCall?.[0]).toMatchObject({ view: 'requests' });
  expect(vi.mocked(schedulingApi.rows).mock.lastCall?.[0].todo).toBeUndefined();
});

it('调休记录区分计划日、实际日、零天和接收安排待核实', async () => {
  const [base] = publishedRows();
  const start = '2026-11-17';
  const summary: NonNullable<Row['rest_summary']> = {
    starts_on: start, restored_on: null, planned_resume_on: null, rest_days: null,
    original_pm_name: '前任经理', receiver_project_name: null, receiver_pm_name: null,
  };
  const rows: Row[] = [
    { ...base, key: 'a:11', name: '实际恢复', kind: 'LEAVE', status: 'RESTORED', actions: [],
      rest_summary: { ...summary, restored_on: start, rest_days: 0 } },
    { ...base, key: 'a:12', name: '未来恢复', kind: 'LEAVE', status: 'CLAIMED', actions: [],
      rest_summary: { ...summary, planned_resume_on: '2026-11-25', rest_days: 8,
        receiver_project_name: '目标项目', receiver_pm_name: '接收经理' } },
    { ...base, key: 'a:13', name: '开放调休', kind: 'LEAVE', status: 'ACTIVE', actions: [], rest_summary: summary },
    { ...base, key: 'a:14', name: '撤销提取', kind: 'EXTRACT', status: 'CANCELLED', actions: [],
      manager_name: '已取消接收经理', project_name: '已取消接收项目', rest_summary: summary },
    { ...base, key: 'a:15', name: '旧记录', kind: 'LEAVE', status: 'RESTORED', actions: [], rest_summary: null },
  ];
  vi.mocked(schedulingApi.rows).mockResolvedValue({ items: rows, total: rows.length });
  render(<ProjectPeoplePage {...schedulingProps} />);
  fireEvent.click(await screen.findByRole('tab', { name: '调休记录' }));
  await screen.findByRole('columnheader', { name: '原开始日期' });
  const actual = within(screen.getByRole('row', { name: /实际恢复/ }));
  expect(actual.getByRole('cell', { name: start })).toBeVisible();
  expect(actual.getByRole('cell', { name: `实际 ${start}` })).toBeVisible();
  expect(actual.getByRole('cell', { name: '实际 0 天' })).toBeVisible();
  expect(actual.getByRole('cell', { name: '接收方待核实' })).toBeVisible();
  const planned = within(screen.getByRole('row', { name: /未来恢复/ }));
  expect(planned.getByRole('cell', { name: '计划 2026-11-25' })).toBeVisible();
  expect(planned.getByRole('cell', { name: '计划 8 天' })).toBeVisible();
  expect(planned.getByRole('cell', { name: '前任经理' })).toBeVisible();
  expect(planned.getByRole('cell', { name: /目标项目.*接收经理/ })).toBeVisible();
  const open = within(screen.getByRole('row', { name: /开放调休/ }));
  expect(open.getByRole('cell', { name: '未提取' })).toBeVisible();
  expect(open.getByRole('cell', { name: '期间未结束' })).toBeVisible();
  const cancelled = within(screen.getByRole('row', { name: /撤销提取/ }));
  expect(cancelled.getByRole('cell', { name: '提取已取消' })).toBeVisible();
  expect(cancelled.queryByText(/已取消接收经理|已取消接收项目/)).toBeNull();
  expect(screen.getByRole('row', { name: /旧记录/ })).not.toHaveTextContent('0 天');
});

it('调休深链打开调休记录页签，关闭详情回到该页签列表', async () => {
  const [base] = publishedRows();
  const navigate = vi.fn();
  window.history.replaceState(null, '', '/project-people?view=rests&arrangement_id=11&project_id=7');
  vi.mocked(schedulingApi.rows).mockResolvedValue({
    items: [{ ...base, kind: 'LEAVE', status: 'ACTIVE', actions: [], rest_summary: null }],
    total: 1,
  });
  render(<ProjectPeoplePage {...schedulingProps} navigate={navigate} />);
  expect(await screen.findByText('安排详情')).toBeVisible();
  expect(screen.queryByText('业务编号')).toBeNull();
  expect(screen.getByRole('tab', { name: '调休记录' })).toHaveAttribute('aria-selected', 'true');
  expect(schedulingApi.rows).toHaveBeenCalledWith(
    expect.objectContaining({ view: 'rests', arrangement_id: 11, project_id: 7 }),
    expect.any(AbortSignal),
  );
  fireEvent.click(screen.getByRole('button', { name: /Close|关闭/ }));
  expect(navigate).toHaveBeenCalledWith('/project-people?view=rests');
});

it('在项人员移除左侧项目栏与批量搜索按钮，筛选栏支持项目和状态等多选搜索并可重置', async () => {
  const [base] = publishedRows();
  vi.mocked(schedulingApi.workspace).mockResolvedValue({
    projects: [
      { id: 7, name: '项目七', pm_id: 9, pm_name: '经理甲', project_code: 'PRJ-007', actions: ['release'], eligible_target: true, current: true },
      { id: 12, name: '项目十二', pm_id: 9, pm_name: '经理甲', project_code: 'PRJ-012', actions: ['release'], eligible_target: true, current: true },
    ],
    fulltime: 2, can_handle_assigned: false, interns: 0, confirm: 0, reviews: 0,
  });
  vi.mocked(schedulingApi.rows).mockResolvedValue({
    total: 1,
    items: [{ ...base, project_code: 'PRJ-007' }],
  });
  render(<ProjectPeoplePage {...schedulingProps} />);
  const projectCombo = await screen.findByRole('combobox', { name: '项目筛选' });
  expect(screen.queryByRole('complementary', { name: '当前身份项目' })).toBeNull();
  expect(screen.queryByRole('button', { name: '批量搜索' })).toBeNull();
  expect(screen.queryByRole('button', { name: '已设预计释放' })).toBeNull();
  expect(await screen.findByText('PRJ-007')).toBeVisible();

  const lastQuery = () => vi.mocked(schedulingApi.rows).mock.lastCall?.[0];
  fireEvent.mouseDown(projectCombo);
  fireEvent.change(projectCombo, { target: { value: 'PRJ-007' } });
  fireEvent.click(await screen.findByText('项目七 · PRJ-007', { selector: '.ant-select-item-option-content' }));
  await waitFor(() => expect(lastQuery()?.project_ids).toEqual([7]));

  fireEvent.change(projectCombo, { target: { value: '项目十二' } });
  fireEvent.click(await screen.findByText('项目十二 · PRJ-012', { selector: '.ant-select-item-option-content' }));
  await waitFor(() => expect(lastQuery()?.project_ids).toEqual([7, 12]));

  fireEvent.mouseDown(screen.getByRole('combobox', { name: '状态筛选' }));
  fireEvent.click(await screen.findByText('未发布', { selector: '.ant-select-item-option-content' }));
  fireEvent.click(await screen.findByText('已发布', { selector: '.ant-select-item-option-content' }));
  await waitFor(() =>
    expect(lastQuery()).toMatchObject({ project_ids: [7, 12], statuses: ['UNPUBLISHED', 'PUBLISHED'] }),
  );

  fireEvent.click(screen.getByRole('button', { name: '重置筛选' }));
  await waitFor(() => {
    expect(lastQuery()?.project_ids).toBeUndefined();
    expect(lastQuery()?.statuses).toBeUndefined();
  });
  expect(screen.queryByText(/来源待接入/)).toBeNull();
  const toggleMore = screen.getByRole('button', { name: '更多筛选' });
  expect(toggleMore).toHaveAttribute('aria-expanded', 'false');
  expect(screen.queryByLabelText('人员类型')).toBeNull();
  fireEvent.click(toggleMore);
  expect(screen.getByLabelText('人员类型')).toBeInTheDocument();
  expect(screen.getByLabelText('预计可用日期起始日期')).toBeVisible();

  fireEvent.click(screen.getByRole('tab', { name: '调休记录' }));
  expect(screen.queryByRole('button', { name: '批量搜索' })).toBeNull();
  expect(screen.queryByRole('button', { name: /更多筛选|收起筛选/ })).toBeNull();
  expect(screen.getByRole('combobox', { name: '项目筛选' })).toBeInTheDocument();
  expect(screen.getByLabelText('调休 / 提取开始日期起始日期')).toBeVisible();
});

it('在项人员默认收起高级筛选，支持能力标签、学历、专业、人员类型与归属多选及收起态标签关闭', async () => {
  const [base] = publishedRows();
  vi.mocked(schedulingApi.rows).mockResolvedValue({
    total: 1,
    education_options: ['大专', '成人本科', '本科', '硕士研究生', '博士研究生'],
    ability_tag_options: ['双语评测', '代码质检', 'RLHF标注'],
    major_options: ['计算机科学与技术', '软件工程'],
    items: [
      {
        ...base,
        kind: 'PERSON',
        education: '硕士研究生',
        major: '计算机科学与技术',
        ability_tags: ['双语评测', '代码质检', 'RLHF标注'],
      },
    ],
  });
  render(<ProjectPeoplePage {...schedulingProps} />);
  expect(await screen.findByRole('columnheader', { name: '学历 / 专业' })).toBeVisible();
  expect(screen.getByRole('columnheader', { name: '能力标签' })).toBeVisible();
  expect(screen.queryByText(/来源待接入/)).toBeNull();

  const row = within(await screen.findByRole('row', { name: /甲.*A0/ }));
  expect(row.getByText('硕士研究生')).toBeVisible();
  expect(row.getByText('计算机科学与技术')).toBeVisible();
  expect(row.getByText('双语评测')).toBeVisible();
  expect(row.getByText('代码质检')).toBeVisible();
  expect(row.getByText('+1')).toBeVisible();

  // 在项人员默认收起进“更多筛选”
  const moreBtn = screen.getByRole('button', { name: '更多筛选' });
  expect(moreBtn).toHaveAttribute('aria-expanded', 'false');
  expect(screen.queryByRole('combobox', { name: '能力标签筛选' })).toBeNull();

  fireEvent.click(moreBtn);
  expect(screen.getByRole('button', { name: '收起筛选' })).toHaveAttribute('aria-expanded', 'true');

  const lastQuery = () => vi.mocked(schedulingApi.rows).mock.lastCall?.[0];
  fireEvent.mouseDown(screen.getByRole('combobox', { name: '能力标签筛选' }));
  fireEvent.click(await screen.findByText('RLHF标注', { selector: '.ant-select-item-option-content' }));
  await waitFor(() => expect(lastQuery()?.ability_tags).toEqual(['RLHF标注']));

  // 命中的第 3 个能力标签自动前置高亮展示
  expect(within(await screen.findByRole('row', { name: /甲.*A0/ })).getByText('RLHF标注')).toBeVisible();

  fireEvent.mouseDown(screen.getByRole('combobox', { name: '学历筛选' }));
  fireEvent.click(await screen.findByText('硕士研究生', { selector: '.ant-select-item-option-content' }));
  await waitFor(() => expect(lastQuery()?.educations).toEqual(['硕士研究生']));

  const majorCombo = screen.getByRole('combobox', { name: '专业筛选' });
  fireEvent.mouseDown(majorCombo);
  fireEvent.click(await screen.findByText('计算机科学与技术', { selector: '.ant-select-item-option-content' }));
  fireEvent.change(majorCombo, { target: { value: '软件' } });
  fireEvent.keyDown(majorCombo, { key: 'Enter', code: 'Enter', keyCode: 13, which: 13 });

  fireEvent.mouseDown(screen.getByRole('combobox', { name: '人员类型' }));
  fireEvent.click(await screen.findByText('全职', { selector: '.ant-select-item-option-content' }));

  await waitFor(() =>
    expect(lastQuery()).toMatchObject({
      ability_tags: ['RLHF标注'],
      educations: ['硕士研究生'],
      majors: ['计算机科学与技术', '软件'],
      classifications: ['FULL_TIME'],
    }),
  );

  // 收起筛选后展示激活计数及可单独移除的条件标签
  fireEvent.click(screen.getByRole('button', { name: '收起筛选 (4)' }));
  expect(screen.getByRole('button', { name: '更多筛选 (4)' })).toHaveAttribute('aria-expanded', 'false');
  const majorChip = screen.getByText('专业：计算机科学与技术、软件');
  expect(majorChip).toBeVisible();
  fireEvent.click(majorChip.closest('.ant-tag')!.querySelector('.ant-tag-close-icon')!);
  await waitFor(() => expect(lastQuery()?.majors).toBeUndefined());
  expect(screen.getByRole('button', { name: '更多筛选 (3)' })).toBeVisible();
});

function withEndedProject() {
  vi.mocked(schedulingApi.workspace).mockResolvedValue({
    projects: [
      { id: 7, name: '项目七', pm_id: 9, pm_name: '经理甲', project_code: 'PRJ-007', actions: ['release'], eligible_target: true, current: true },
      // 已结束项目仍随授权返回，供遗留人员办理和查历史。
      { id: 8, name: '已结项目', pm_id: 9, pm_name: '经理甲', project_code: 'PRJ-008', actions: ['release'], eligible_target: false, current: false },
    ],
    fulltime: 1, can_handle_assigned: false, interns: 0, confirm: 0, reviews: 0,
  });
}

it('无左侧项目栏时已结束项目上的遗留人员仍在全量列表中由原 PM 办理', async () => {
  const [base] = publishedRows();
  withEndedProject();
  vi.mocked(schedulingApi.rows).mockResolvedValue({
    items: [{ ...base, project_id: 8, project_name: '已结项目', project_code: 'PRJ-008' }],
    total: 1,
  });
  vi.mocked(schedulingApi.action).mockResolvedValue([
    { person_id: 1, status: 'SUCCEEDED', version: 4, error_code: '' },
  ]);
  render(
    <ConfigProvider theme={{ token: { motion: false } }}>
      <ProjectPeoplePage {...schedulingProps} />
    </ConfigProvider>,
  );
  await screen.findByRole('combobox', { name: '项目筛选' });
  expect(screen.queryByRole('complementary')).toBeNull();
  fireEvent.click(within(await screen.findByRole('row', { name: /甲.*A0/ })).getByRole('checkbox'));
  fireEvent.click(screen.getByRole('button', { name: '批量取消预计释放' }));
  await waitFor(() => expect(screen.getByText('甲 · A0 · 已结项目')).toBeVisible());
  fireEvent.click(screen.getByRole('button', { name: '确认办理' }));
  expect(await screen.findByText('甲 · 成功')).toBeVisible();
  expect(vi.mocked(schedulingApi.rows).mock.calls.every(([query]) => query.project_id === undefined)).toBe(true);
  // 办理上下文仍从完整项目列表取已结束项目的 PM。
  expect(vi.mocked(schedulingApi.action).mock.calls[0][1].rows).toEqual([
    expect.objectContaining({ person_id: 1, project_id: 8, represented_pm_id: 9, arrangement_id: 11 }),
  ]);
});

it('链接选中的已结束项目展示可关闭的限定标签，关闭后恢复全范围查询', async () => {
  withEndedProject();
  window.history.replaceState(null, '', '/project-people?project_id=8');
  render(<ProjectPeoplePage {...schedulingProps} />);
  const tagText = await screen.findByText('限定项目：已结项目 · PRJ-008（已结束）');
  expect(tagText).toBeVisible();
  await waitFor(() => expect(vi.mocked(schedulingApi.rows).mock.lastCall?.[0].project_id).toBe(8));
  const closeIcon = tagText.closest('.ant-tag')?.querySelector('.ant-tag-close-icon');
  expect(closeIcon).not.toBeNull();
  fireEvent.click(closeIcon!);
  await waitFor(() => expect(screen.queryByText(/限定项目：已结项目/)).toBeNull());
  expect(vi.mocked(schedulingApi.rows).mock.lastCall?.[0].project_id).toBeUndefined();
});

it('列表视图忽略旧缓存的 projectScope 并自动迁移旧单选缓存为多选数组', async () => {
  withEndedProject();
  sessionStorage.setItem(
    `${PAGE_STATE_PREFIX}7:scheduling.view.roster`,
    JSON.stringify({ projectScope: 7, filters: { status: 'PUBLISHED', major: '计算机' }, page: 1, pageSize: 10 }),
  );
  render(
    <PilotNavigationProvider path="/project-people" userId={7}>
      <ProjectPeoplePage {...schedulingProps} />
    </PilotNavigationProvider>,
  );
  await screen.findByRole('combobox', { name: '项目筛选' });
  await waitFor(() => {
    const query = vi.mocked(schedulingApi.rows).mock.lastCall?.[0];
    expect(query).toMatchObject({ view: 'roster', statuses: ['PUBLISHED'], majors: ['计算机'] });
    expect(query?.project_id).toBeUndefined();
    expect(query?.project_ids).toBeUndefined();
  });
});

it('记录页项目筛选把已结束项目单独分组，展示编号并支持按编号搜索多选', async () => {
  withEndedProject();
  render(<ProjectPeoplePage {...schedulingProps} />);
  fireEvent.click(await screen.findByRole('tab', { name: '申请记录' }));
  const combo = await screen.findByRole('combobox', { name: '项目筛选' });
  fireEvent.mouseDown(combo);
  expect(await screen.findByText('已结束项目', { selector: '.ant-select-item-group' })).toBeInTheDocument();
  const option = (name: string) =>
    screen.getByText(name, { selector: '.ant-select-item-option-content' }).closest('.ant-select-item-option');
  expect(option('项目七 · PRJ-007')).not.toHaveClass('ant-select-item-option-grouped');
  expect(option('已结项目 · PRJ-008')).toHaveClass('ant-select-item-option-grouped');
  fireEvent.change(combo, { target: { value: 'PRJ-008' } });
  await waitFor(() =>
    expect(screen.queryByText('项目七 · PRJ-007', { selector: '.ant-select-item-option-content' })).toBeNull(),
  );
  fireEvent.click(screen.getByText('已结项目 · PRJ-008', { selector: '.ant-select-item-option-content' }));
  await waitFor(() =>
    expect(vi.mocked(schedulingApi.rows).mock.lastCall?.[0]).toMatchObject({ view: 'requests', project_ids: [8] }),
  );
  fireEvent.change(combo, { target: { value: '' } });
  fireEvent.click(await screen.findByText('项目七 · PRJ-007', { selector: '.ant-select-item-option-content' }));
  await waitFor(() =>
    expect(vi.mocked(schedulingApi.rows).mock.lastCall?.[0]).toMatchObject({ view: 'requests', project_ids: [8, 7] }),
  );
});

it('全选查询范围的对象后修改搜索会清空勾选', async () => {
  publishedRows();
  render(<ProjectPeoplePage {...schedulingProps} />);
  expect(await screen.findByRole('button', { name: '批量取消预计释放' })).toBeDisabled();
  expect(screen.getByRole('button', { name: '批量设置预计释放' })).toBeDisabled();
  fireEvent.click(await screen.findByRole('button', { name: '全选搜索结果' }));
  await waitFor(() => expect(screen.getByRole('button', { name: '批量取消预计释放' })).toBeEnabled());
  expect(screen.getByRole('button', { name: '批量设置预计释放' })).toBeDisabled();
  fireEvent.change(screen.getByRole('textbox', { name: '搜索姓名或员工编号' }), {
    target: { value: '无匹配姓名' },
  });
  expect(await screen.findByText('暂无符合条件的记录')).toBeVisible();
  expect(screen.getByRole('button', { name: '批量取消预计释放' })).toBeDisabled();
});

it('在项人员的修改预计释放时间入口常驻，仅在所选人员均可办理时启用', async () => {
  const [published, unpublished] = publishedRows();
  const rows = [
    { ...published, kind: 'PERSON', actions: ['withdraw', 'release_date'] },
    { ...unpublished, kind: 'PERSON', status: 'UNPUBLISHED', actions: ['publish'] },
  ];
  vi.mocked(schedulingApi.rows).mockResolvedValue({ items: rows, total: rows.length });
  render(<ProjectPeoplePage {...schedulingProps} />);
  const action = await screen.findByRole('button', { name: '批量修改预计释放时间' });
  expect(action).toBeDisabled();
  fireEvent.click(within(screen.getByRole('row', { name: /甲.*A0/ })).getByRole('checkbox'));
  expect(action).toBeEnabled();
  fireEvent.click(within(screen.getByRole('row', { name: /乙.*A1/ })).getByRole('checkbox'));
  expect(action).toBeDisabled();
});

it('在项人员以预计释放列展示，实习生不显示计划，不能办理时写明原因', async () => {
  const [base] = publishedRows();
  const person = (index: number, updates: Partial<Row>): Row => ({
    ...base, key: `p:7:${index}`, person_id: index, name: `员工${index}`, employee_no: `P${index}`,
    kind: 'PERSON', status: 'UNPUBLISHED', actions: [], ...updates,
  });
  const rows = [
    person(1, {}),
    person(2, { classification: 'INTERN', status: '' }),
    person(3, { classification: 'UNKNOWN', classification_reason: 'EMPLOYMENT_TYPE_UNMAPPED' }),
    person(4, { classification: 'FULL_TIME', classification_reason: 'NO_MANAGEMENT_PERIOD' }),
  ];
  vi.mocked(schedulingApi.rows).mockImplementation(async (query) => {
    const items = query.row_key ? rows.filter((row) => row.key === query.row_key) : rows;
    return { items, total: items.length };
  });
  render(<ProjectPeoplePage {...schedulingProps} />);
  expect(await screen.findByRole('columnheader', { name: '预计释放' })).toBeVisible();
  expect(screen.queryByRole('columnheader', { name: '状态' })).toBeNull();
  const fulltime = within(screen.getByRole('row', { name: /员工1.*P1/ }));
  expect(fulltime.getByRole('cell', { name: '全职' })).toBeVisible();
  expect(fulltime.getByRole('cell', { name: '未发布' })).toBeVisible();
  const intern = within(screen.getByRole('row', { name: /员工2.*P2/ }));
  expect(intern.getByRole('cell', { name: '实习生' })).toBeVisible();
  const releaseColIndex = screen
    .getAllByRole('columnheader')
    .findIndex((th) => th.textContent === '预计释放');
  expect(intern.getAllByRole('cell')[releaseColIndex]).toHaveTextContent('—');
  expect(intern.queryByText('未发布')).toBeNull();
  const unknown = within(screen.getByRole('row', { name: /员工3.*P3/ }));
  expect(unknown.getByText('员工类型未对应')).toBeVisible();
  expect(unknown.getByRole('cell', { name: /^待核实/ })).toHaveTextContent('待核实员工类型未对应');
  // 员工类型已对应但缺少管理期间时，显示主库类型并写明不能办理的原因。
  const unmanaged = within(screen.getByRole('row', { name: /员工4.*P4/ }));
  expect(unmanaged.getByRole('cell', { name: /^全职/ })).toHaveTextContent('全职缺少管理期间');
  fireEvent.click(intern.getByRole('button', { name: '详情' }));
  await screen.findByText('安排详情');
  expect(screen.queryByText('业务编号')).toBeNull();
  const field = screen.getByText('预计释放', { selector: '.ant-descriptions-item-label' });
  expect(field.closest('.ant-descriptions-item')).toHaveTextContent('预计释放—');
});

it('超期借入人员留在借入项目名单，标记待归还并由借入方办理归还', async () => {
  const [base] = publishedRows();
  const borrowed: Row = {
    ...base, key: 'p:7:5', person_id: 5, name: '丙', employee_no: 'B1', kind: 'PERSON', status: '',
    relation: 'BORROWED', overdue: true, overdue_days: 5, actions: ['return'], arrangement_id: 21, version: 2,
    starts_on: '2026-11-01', ends_on: '2026-11-20',
  };
  vi.mocked(schedulingApi.rows).mockResolvedValue({ items: [borrowed], total: 1 });
  vi.mocked(schedulingApi.action).mockResolvedValue([
    { person_id: 5, status: 'SUCCEEDED', version: 3, error_code: '' },
  ]);
  render(
    <ConfigProvider theme={{ token: { motion: false } }}>
      <ProjectPeoplePage {...schedulingProps} />
    </ConfigProvider>,
  );
  const row = within(await screen.findByRole('row', { name: /丙.*B1/ }));
  expect(row.getByText('借入人员')).toBeVisible();
  expect(row.getByText('超期未归还（超期 5 天）')).toBeVisible();
  fireEvent.click(row.getByRole('button', { name: '归还' }));
  const modal = within(await screen.findByRole('dialog'));
  await waitFor(() =>
    expect(
      modal.getByText(/为本次最后有效使用日，次日起不再覆盖出勤，人员使用权交还原所属PM/),
    ).toBeVisible(),
  );
  fireEvent.click(modal.getByRole('button', { name: '确认办理' }));
  expect(await screen.findByText('丙 · 成功')).toBeVisible();
  const [command, body] = vi.mocked(schedulingApi.action).mock.calls[0];
  expect(command).toBe('return');
  expect(body.rows).toEqual([
    expect.objectContaining({ person_id: 5, project_id: 7, represented_pm_id: 9, arrangement_id: 21, version: 2 }),
  ]);
});

it('目标项目改派后，新经理可修改已确认调配，提交使用当前负责人', async () => {
  const [first] = publishedRows();
  const row = {
    ...first, kind: 'TRANSFER', status: 'CONFIRMED', starts_on: '2099-01-01', actions: ['edit_transfer'],
  };
  vi.mocked(schedulingApi.workspace).mockResolvedValue({
    ...readOnlyWorkspace,
    projects: [
      { id: 7, name: '项目七', pm_id: 10, pm_name: '新经理', actions: ['change'], eligible_target: true, current: true },
    ],
  });
  vi.mocked(schedulingApi.rows).mockResolvedValue({ items: [row], total: 1 });
  vi.mocked(schedulingApi.action).mockResolvedValue([
    { person_id: 1, status: 'SUCCEEDED', version: 4, error_code: '' },
  ]);
  render(<ProjectPeoplePage {...schedulingProps} />);
  fireEvent.click(await screen.findByRole('tab', { name: '申请记录' }));
  fireEvent.click(within(await screen.findByRole('row', { name: /甲.*A0/ })).getByRole('checkbox'));
  const edit = screen.getByRole('button', { name: '批量修改安排' });
  expect(edit).toBeEnabled();
  fireEvent.click(edit);
  const modal = within(await screen.findByRole('dialog'));
  fireEvent.click(modal.getByRole('button', { name: '确认办理' }));
  await waitFor(() => expect(schedulingApi.action).toHaveBeenCalledWith(
    'edit_transfer',
    expect.objectContaining({
      rows: [expect.objectContaining({
        person_id: 1, project_id: 7, new_project_id: 7, represented_pm_id: 10, arrangement_id: 11, version: 3,
      })],
    }),
  ));
});

it('批量修改安排需要所有选中人员共用一个符合条件的目标项目', async () => {
  const [first, second] = publishedRows();
  const rows = [
    { ...first, kind: 'TRANSFER', status: 'CONFIRMED', actions: ['edit_transfer'] },
    { ...second, project_id: 8, project_name: '项目八', manager_id: 10, manager_name: '经理乙',
      kind: 'TRANSFER', status: 'CONFIRMED', actions: ['edit_transfer'] },
  ];
  vi.mocked(schedulingApi.workspace).mockResolvedValue({
    projects: [
      { id: 7, name: '项目七', pm_id: 9, pm_name: '经理甲', actions: ['change'], eligible_target: true, current: true },
      { id: 8, name: '项目八', pm_id: 10, pm_name: '经理乙', actions: ['change'], eligible_target: true, current: true },
    ],
    fulltime: 0, can_handle_assigned: true, interns: 0, confirm: 0, reviews: 0,
  });
  vi.mocked(schedulingApi.rows).mockResolvedValue({ items: rows, total: rows.length });
  render(<ProjectPeoplePage {...schedulingProps} />);
  fireEvent.click(await screen.findByRole('tab', { name: '申请记录' }));
  const firstCheckbox = within(await screen.findByRole('row', { name: /甲.*A0/ })).getByRole('checkbox');
  const secondCheckbox = within(screen.getByRole('row', { name: /乙.*A1/ })).getByRole('checkbox');
  const action = () => screen.getByRole('button', { name: '批量修改安排' });
  fireEvent.click(firstCheckbox);
  expect(action()).toBeEnabled();
  fireEvent.click(secondCheckbox);
  expect(action()).toBeDisabled();
  fireEvent.click(firstCheckbox);
  expect(action()).toBeEnabled();
});

function groupedClockIns() {
  const [base] = publishedRows();
  const reason = 'CLOCKIN_WITHOUT_OUTPUT';
  const part = (caseId: number, projectId: number, date: string) => ({
    case_id: caseId,
    project_id: projectId,
    project_name: projectId === 7 ? '项目七' : '项目八',
    project_code: `P-${projectId}`,
    manager_id: projectId + 2,
    manager_name: projectId === 7 ? '经理甲' : '经理乙',
    work_dates: [date],
    details: [{
      evidence_id: caseId + 100, current_reason: reason, resolved: false, pending: false,
      work_date: date, attendance_hours: '8', source_version: '1', source_revision_id: null,
      previous_evidence_id: null, previous_hours: null,
    }],
  });
  return {
    ...base, key: 'g:1:CLOCKIN_WITHOUT_OUTPUT', kind: 'CASE', status: 'OPEN', reason,
    actions: [], arrangement_id: null, case_id: null, starts_on: '2026-11-30', ends_on: '2026-12-05',
    unresolved_count: 4, unresolved_hours: '32',
    case_parts: [
      part(51, 7, '2026-12-01'), part(52, 8, '2026-11-30'), part(53, 7, '2026-11-30'),
      part(54, 7, '2026-12-02'), part(55, 8, '2026-12-05'),
    ],
  } satisfies Row;
}

it('日报深链独立于普通筛选，搜索、分页和分组详情保留日报范围，退出后恢复普通列表', async () => {
  const row = groupedClockIns();
  vi.mocked(schedulingApi.rows).mockResolvedValue({ items: [row], total: 12 });
  const lastQuery = () => vi.mocked(schedulingApi.rows).mock.lastCall?.[0];
  const renderPage = () => render(
    <PilotNavigationProvider path="/project-people" userId={7}>
      <ProjectPeoplePage {...schedulingProps} />
    </PilotNavigationProvider>,
  );
  window.history.replaceState(null, '', '/project-people?view=cases');
  const normal = renderPage();
  fireEvent.change(await screen.findByLabelText('搜索姓名或员工编号'), { target: { value: '旧筛选' } });
  await waitFor(() => expect(lastQuery()?.search).toBe('旧筛选'));
  normal.unmount();

  window.history.replaceState(null, '', '/project-people?view=cases&digest_id=123');
  renderPage();
  const search = await screen.findByLabelText('搜索姓名或员工编号');
  expect(lastQuery()).toMatchObject({ view: 'cases', digest_id: 123, offset: 0 });
  expect(search).toHaveValue('');
  expect(screen.queryByRole('dialog')).toBeNull();
  fireEvent.change(search, { target: { value: 'A0' } });
  await waitFor(() => expect(lastQuery()).toMatchObject({ search: 'A0', digest_id: 123, offset: 0 }));
  fireEvent.click(await screen.findByText('2', { selector: '.ant-pagination-item a' }));
  await waitFor(() => expect(lastQuery()).toMatchObject({ search: 'A0', digest_id: 123, offset: 10 }));
  fireEvent.click(await screen.findByRole('button', { name: '详情' }));
  await screen.findByRole('dialog');
  expect(lastQuery()).toMatchObject({ view: 'cases', row_key: 'g:1:CLOCKIN_WITHOUT_OUTPUT', digest_id: 123, search: 'A0' });
  expect(lastQuery()?.case_id).toBeUndefined();
  expect(lastQuery()?.project_id).toBeUndefined();
  fireEvent.click(screen.getByRole('button', { name: /Close|关闭/ }));
  expect(window.location.search).toBe('?view=cases&digest_id=123');
  fireEvent.click(screen.getByRole('button', { name: '全部记录' }));
  await waitFor(() => expect(lastQuery()).toMatchObject({ view: 'cases', search: '旧筛选' }));
  expect(lastQuery()?.digest_id).toBeUndefined();
  expect(window.location.search).toBe('?view=cases');
});

it.each(['0', '-1', '1.5', '1e2', '9007199254740993'])('忽略无效日报编号 %s', async (id) => {
  window.history.replaceState(null, '', '/project-people?view=cases&digest_id=' + id);
  render(<ProjectPeoplePage {...schedulingProps} />);
  await screen.findByText('暂无符合条件的记录');
  expect(vi.mocked(schedulingApi.rows).mock.lastCall?.[0].digest_id).toBeUndefined();
});

it('多项目打卡按实际日期去重，跨月连续日期可合并，断开的日期单列，工时沿用去重结果', async () => {
  const row = groupedClockIns();
  vi.mocked(schedulingApi.rows).mockResolvedValue({ items: [row], total: 1 });
  window.history.replaceState(null, '', '/project-people?view=cases');
  render(<ProjectPeoplePage {...schedulingProps} />);
  const record = await screen.findByRole('row', { name: /甲.*A0/ });
  expect(record).toHaveTextContent('项目七、项目八');
  expect(record).toHaveTextContent('经理甲、经理乙');
  expect(record).toHaveTextContent('4 天');
  expect(record).toHaveTextContent('2026-11-30 至 2026-12-02、2026-12-05');
  expect(record).toHaveTextContent('32 小时');
  expect(record).not.toHaveTextContent(/40 小时|2026-11-30 至 2026-12-05/);
  expect(within(record).queryByRole('button', { name: '办理历史补办' })).toBeNull();
});

it('筛选到一张核实单仍用分组键，保留已解决的证据但不计入待核实日期', async () => {
  const row = groupedClockIns();
  const part = row.case_parts[0];
  const previous = { ...part.details[0], evidence_id: 91, work_date: '2026-11-28', resolved: true };
  const single = {
    ...row, case_id: part.case_id, unresolved_count: 1, unresolved_hours: '8',
    case_parts: [{ ...part, details: [previous, ...part.details] }],
  };
  vi.mocked(schedulingApi.rows).mockResolvedValue({ items: [single], total: 1 });
  window.history.replaceState(null, '', '/project-people?view=cases&digest_id=123&project_id=7');
  render(<ProjectPeoplePage {...schedulingProps} />);
  const record = await screen.findByRole('row', { name: /甲.*A0/ });
  expect(record).toHaveTextContent('1 天 · 2026-12-01');
  expect(record).not.toHaveTextContent('2026-11-28');
  fireEvent.click(within(record).getByRole('button', { name: '详情' }));
  const drawer = within(await screen.findByRole('dialog'));
  expect(await drawer.findByRole('row', { name: /2026-11-28.*已解决/ })).toBeVisible();
  expect(drawer.getByText('1 天 · 2026-12-01')).toBeVisible();
  const query = vi.mocked(schedulingApi.rows).mock.lastCall?.[0];
  expect(query).toMatchObject({ row_key: 'g:1:CLOCKIN_WITHOUT_OUTPUT', project_id: 7, digest_id: 123 });
  expect(query?.case_id).toBeUndefined();
});

it('协调待办从分组入口直接查看多个项目', async () => {
  const row = groupedClockIns();
  vi.mocked(schedulingApi.rows).mockResolvedValue({ items: [row], total: 1 });
  window.history.replaceState(null, '', '/project-people?view=cases&row_key=' + row.key);
  render(<ProjectPeoplePage {...schedulingProps} />);
  const drawer = within(await screen.findByRole('dialog'));
  expect(await drawer.findByRole('region', { name: '项目八' })).toBeVisible();
  expect(vi.mocked(schedulingApi.rows).mock.lastCall?.[0]).toMatchObject({ view: 'cases', row_key: row.key });
});

it('分组详情按项目列明日期、原始证据与核实单，可直达具体项目的原单', async () => {
  const row = groupedClockIns();
  vi.mocked(schedulingApi.rows).mockResolvedValue({ items: [row], total: 1 });
  window.history.replaceState(null, '', '/project-people?view=cases');
  render(<ProjectPeoplePage {...schedulingProps} />);
  fireEvent.click(await screen.findByRole('button', { name: '详情' }));
  const drawer = within(await screen.findByRole('dialog'));
  const seven = within(await drawer.findByRole('region', { name: '项目七' }));
  const eight = within(drawer.getByRole('region', { name: '项目八' }));
  expect(seven.getByText('2026-12-01')).toBeVisible();
  expect(seven.queryByText('证据编号')).toBeNull();
  expect(seven.queryByText('证据版本')).toBeNull();
  expect(seven.queryByText('来源修订编号')).toBeNull();
  expect(eight.getByText('2026-12-05')).toBeVisible();
  expect(drawer.queryByText('截止日期')).toBeNull();
  expect(drawer.getAllByRole('link', { name: /核实单/ })).toHaveLength(5);
  const link = eight.getByRole('link', { name: '核实单 #55' });
  expect(link).toHaveAttribute('href', '/project-people?case_id=55&project_id=8');
  const single = { ...row, ...row.case_parts[4], key: 'c:55', case_parts: [] };
  vi.mocked(schedulingApi.rows).mockResolvedValue({ items: [single], total: 1 });
  fireEvent.click(link);
  await waitFor(() => expect(vi.mocked(schedulingApi.rows).mock.lastCall?.[0]).toMatchObject({
    view: 'cases', case_id: 55, project_id: 8, row_key: 'c:55',
  }));
  expect(await screen.findByText('安排详情')).toBeVisible();
  expect(screen.queryByText('业务编号')).toBeNull();
});

it('历史补办在批量栏仅为单选核实记录提供既有入口', async () => {
  const rows = publishedRows().map((row) => ({
    ...row, key: `c:${row.person_id}`, case_id: row.person_id!, kind: 'CASE', status: 'OPEN', actions: ['backfill'],
  }));
  window.history.replaceState(null, '', '/project-people?view=cases');
  vi.mocked(schedulingApi.rows).mockResolvedValue({ items: rows, total: rows.length });
  render(<ProjectPeoplePage {...schedulingProps} />);
  const first = within(await screen.findByRole('row', { name: /甲.*A0/ }));
  const second = within(screen.getByRole('row', { name: /乙.*A1/ }));
  const action = () => screen.queryByRole('button', { name: '批量办理历史补办' });
  expect(first.getByRole('button', { name: '办理历史补办' })).toBeVisible();
  expect(action()).toBeNull();
  fireEvent.click(first.getByRole('checkbox'));
  expect(action()).toBeEnabled();
  fireEvent.click(second.getByRole('checkbox'));
  expect(action()).toBeNull();
});

it('产出核实原因显示中文文案而不是原因代码', async () => {
  const reasons = ['UNCONFIRMED', 'PROJECT_PM_UNVERIFIED'];
  const rows = publishedRows().map((row, index) => ({
    ...row, key: `c:${row.person_id}`, case_id: row.person_id!, kind: 'CASE', status: 'OPEN', actions: [],
    reason: reasons[index],
  }));
  window.history.replaceState(null, '', '/project-people?view=cases');
  vi.mocked(schedulingApi.rows).mockResolvedValue({ items: rows, total: rows.length });
  render(<ProjectPeoplePage {...schedulingProps} />);
  expect(within(await screen.findByRole('row', { name: /甲.*A0/ })).getByText('出勤未确认')).toBeVisible();
  expect(within(screen.getByRole('row', { name: /乙.*A1/ })).getByText('项目当日 PM 未核实')).toBeVisible();
  expect(screen.queryByText(/UNCONFIRMED|PROJECT_PM_UNVERIFIED/)).toBeNull();
  // 后端 refresh_output_cases 会为这些原因生成核实记录，每个都必须有中文文案。
  const caseReasons = [
    'IDENTITY_UNVERIFIED', 'SOURCE_INACTIVE', 'SOURCE_UNVERIFIED', 'UNCONFIRMED', 'MISSING_HOURS',
    'ZERO_HOURS', 'NEGATIVE_HOURS', 'WITHDRAWN', 'FUTURE_ATTENDANCE', 'PROJECT_PM_UNVERIFIED',
    'MANAGEMENT_UNVERIFIED', 'CLASSIFICATION_UNVERIFIED', 'UNCOVERED', 'CROSS_PROJECT_HOURS',
  ];
  expect(caseReasons.filter((code) => label(code) === code)).toEqual([]);
});

it('办理前列出跨页人员，双击只发送一次并分别展示每人结果', async () => {
  publishedRows();
  vi.mocked(schedulingApi.action).mockResolvedValue([
    { person_id: 1, status: 'SUCCEEDED', version: 4, error_code: '' },
    { person_id: 2, status: 'FAILED', version: 4, error_code: 'VERSION_CONFLICT' },
  ]);
  render(
    <ConfigProvider theme={{ token: { motion: false } }}>
      <ProjectPeoplePage {...schedulingProps} />
    </ConfigProvider>,
  );
  fireEvent.click(await screen.findByRole('button', { name: '全选搜索结果' }));
  fireEvent.click(await screen.findByRole('button', { name: '批量取消预计释放' }));
  await waitFor(() => expect(screen.getByText('乙 · A1 · 项目七')).toBeVisible());
  const confirm = screen.getByRole('button', { name: '确认办理' });
  fireEvent.click(confirm);
  fireEvent.click(confirm);
  expect(await screen.findByText('甲 · 成功')).toBeVisible();
  expect(screen.getByText(/乙 · 失败 · 记录已更新/)).toBeVisible();
  expect(schedulingApi.action).toHaveBeenCalledTimes(1);
  expect(
    vi
      .mocked(schedulingApi.action)
      .mock.calls[0][1].rows.map((r) => [r.person_id, r.arrangement_id, r.version]),
  ).toEqual([
    [1, 11, 3],
    [2, 12, 3],
  ]);
});

it('打开详情重查稳定业务键，权限收回时清除旧人员字段', async () => {
  const rows = publishedRows();
  window.history.replaceState(null, '', '/project-people?arrangement_id=11&project_id=7');
  vi.mocked(schedulingApi.rows).mockResolvedValue({ items: rows.slice(0, 1), total: 1 });
  render(<ProjectPeoplePage {...schedulingProps} />);
  expect(await screen.findByText('安排详情')).toBeVisible();
  expect(screen.queryByText('业务编号')).toBeNull();
  expect(screen.getByRole('tab', { name: '申请记录' })).toHaveAttribute('aria-selected', 'true');
  expect(schedulingApi.rows).toHaveBeenCalledWith(
    expect.objectContaining({ view: 'requests', arrangement_id: 11, row_key: 'a:1', project_id: 7 }),
    expect.any(AbortSignal),
  );
  // 单条记录深链不叠加待办筛选。
  expect(screen.queryByRole('radiogroup', { name: '申请记录范围' })).toBeNull();
  vi.mocked(schedulingApi.workspace).mockRejectedValue(new Error('授权已撤回'));
  fireEvent(window, new Event(PERMISSIONS_CHANGED_EVENT));
  expect(await screen.findByText('授权已撤回')).toBeVisible();
  expect(screen.queryByText('安排详情')).toBeNull();
  expect(screen.queryByText('甲')).toBeNull();
});

it('第二页筛选详情办理后重查同一页和业务编号', async () => {
  const rows = publishedRows();
  vi.mocked(schedulingApi.rows).mockImplementation(async () => ({items: rows.slice(0,1), total: 12}));
  vi.mocked(schedulingApi.action).mockResolvedValue([{person_id:1,status:'SUCCEEDED',version:4,error_code:''}]);
  render(<ConfigProvider theme={{ token: { motion: false } }}><ProjectPeoplePage {...schedulingProps} /></ConfigProvider>);
  fireEvent.change(await screen.findByRole('textbox',{name:'搜索姓名或员工编号'}),{target:{value:'A0'}});
  fireEvent.click(await screen.findByText('2',{selector:'.ant-pagination-item a'}));
  fireEvent.click(await screen.findByRole('button',{name:'详情'}));
  await screen.findByText('安排详情');
  fireEvent.click(screen.getAllByRole('button',{name:'取消预计释放'}).at(-1)!);
  fireEvent.click(await screen.findByRole('button',{name:'确认办理'}));
  await screen.findByText('甲 · 成功');
  await waitFor(()=> expect(vi.mocked(schedulingApi.rows).mock.calls.filter(([q])=>q.search==='A0' && q.offset===10)).toHaveLength(2));
  expect(screen.getByText('安排详情')).toBeVisible();
  expect(vi.mocked(schedulingApi.rows).mock.calls.filter(([q])=>q.row_key==='a:1')).toHaveLength(2);
});

it('无权稳定业务编号停止加载并清除工作区数据', async () => {
  window.history.replaceState(null, '', '/project-people?arrangement_id=53&project_id=2');
  vi.mocked(schedulingApi.rows).mockRejectedValue(new ApiError(403, undefined));
  render(<ProjectPeoplePage {...schedulingProps} />);
  await screen.findByText(/当前无权访问/);
  expect(screen.queryByRole('tab', { name: '人员调配' })).toBeNull();
  expect(schedulingApi.rows).toHaveBeenCalledTimes(1);
  expect(schedulingApi.workspace).toHaveBeenCalledTimes(1);
});

it('逐行区分未提交、待确认、已替代和已解决并显示更正依据', () => {
  const base = publishedRows()[0];
  const details = ['UNCOVERED', 'UNCOVERED', 'SUPERSEDED', 'COVERED'].map((reason, index) => ({
    evidence_id: index + 1, current_reason: reason, resolved: index > 1, pending: index === 1,
    work_date: '2026-11-16', attendance_hours: '4', source_version: String(index + 1),
    source_revision_id: null, previous_evidence_id: index === 1 ? 1 : null, previous_hours: index === 1 ? '3' : null,
  }));
  render(<ReconciliationEvidence row={{...base,details}} />);
  for (const status of ['待复核','已提交待原 PM 确认','已被更正替代','已解决','3']) {
    expect(screen.getByText(status)).toBeVisible();
  }
  expect(screen.queryByText('证据编号')).toBeNull();
  expect(screen.queryByText('证据版本')).toBeNull();
  expect(screen.queryByText('来源修订编号')).toBeNull();
});

it('日志详情显示零次本人投递', async () => {
  const [row] = publishedRows();
  vi.mocked(schedulingApi.rows).mockResolvedValue({
    items: [{ ...row, key: 'e:11', kind: 'loan_started', status: 'PENDING', delivery_attempts: 0, actions: [] }],
    total: 1,
  });
  render(<ProjectPeoplePage {...schedulingProps} />);
  fireEvent.click(await screen.findByRole('tab', { name: '通知与日志' }));
  fireEvent.click(await screen.findByRole('button', { name: '详情' }));
  const field = await screen.findByText('本人投递次数');
  expect(field.closest('.ant-descriptions-item')).toHaveTextContent('本人投递次数0');
});

it('身份未匹配异常跳转到产出同步诊断路由', () => {
  const [base] = publishedRows();
  const navigate = vi.fn();
  render(<ReconciliationEvidence row={{ ...base, project_id: 7, reason: 'IDENTITY_UNVERIFIED', details: [] }} navigate={navigate} />);
  fireEvent.click(screen.getByRole('button', { name: '查看产出同步诊断' }));
  expect(navigate).toHaveBeenCalledExactlyOnceWith('/outputs/projects/7');
});

it('persists view, filters, page and pageSize across remount and keeps pageSize when filters change', async () => {
  const rows = publishedRows();
  vi.mocked(schedulingApi.rows).mockImplementation(async () => ({ items: rows.slice(0, 1), total: 45, scope_total: 45 }));
  const renderPage = () => (
    <PilotNavigationProvider path="/project-people" userId={7}>
      <ProjectPeoplePage {...schedulingProps} />
    </PilotNavigationProvider>
  );
  const view = render(renderPage());
  await screen.findByText('甲');

  // Switch page size to 20, advance to page 2, then filter — page resets to 1 while pageSize stays 20!
  const sizeChanger = document.querySelector<HTMLElement>('.ant-pagination-options-size-changer')!;
  fireEvent.mouseDown(within(sizeChanger).getByRole('combobox'));
  fireEvent.click(await screen.findByText(/^20\s*(\/|条)/, { selector: '.ant-select-item-option-content' }));
  await waitFor(() => expect(vi.mocked(schedulingApi.rows).mock.lastCall?.[0]).toMatchObject({ limit: 20, offset: 0 }));

  fireEvent.click(await screen.findByText('2', { selector: '.ant-pagination-item a' }));
  await waitFor(() => expect(vi.mocked(schedulingApi.rows).mock.lastCall?.[0]).toMatchObject({ limit: 20, offset: 20 }));

  fireEvent.change(screen.getByRole('textbox', { name: '搜索姓名或员工编号' }), { target: { value: 'A0' } });
  await waitFor(() => expect(vi.mocked(schedulingApi.rows).mock.lastCall?.[0]).toMatchObject({ search: 'A0', limit: 20, offset: 0 }));

  // Switch tab to requests so view persistence is also exercised.
  fireEvent.click(screen.getByRole('tab', { name: '申请记录' }));
  await waitFor(() => expect(vi.mocked(schedulingApi.rows).mock.lastCall?.[0]).toMatchObject({ view: 'requests' }));
  view.unmount();

  // Remount at bare /project-people -> restores view=requests and mirrors URL.
  window.history.replaceState(null, '', '/project-people');
  vi.mocked(schedulingApi.rows).mockClear();
  const remounted = render(renderPage());
  expect(await screen.findByRole('tab', { name: '申请记录' })).toHaveAttribute('aria-selected', 'true');
  await waitFor(() => expect(window.location.search).toBe('?view=requests'));

  // Switch back to roster -> previously persisted search + pageSize=20 are restored!
  fireEvent.click(screen.getByRole('tab', { name: '人员调配' }));
  await waitFor(() => expect(vi.mocked(schedulingApi.rows).mock.lastCall?.[0]).toMatchObject({ view: 'roster', search: 'A0', limit: 20, offset: 0 }));
  expect(screen.getByRole('textbox', { name: '搜索姓名或员工编号' })).toHaveValue('A0');
  remounted.unmount();
});

it('出勤未确认与产出来源失效等异常展示处理指引并可直达项目产出配置页', async () => {
  const [base] = publishedRows();
  const navigate = vi.fn();
  const unconfirmedRow = {
    ...base,
    key: 'c:77',
    kind: 'CASE',
    case_id: 77,
    arrangement_id: null,
    project_id: 1297,
    project_name: 'zerobench出题-2',
    manager_id: null,
    manager_name: '',
    status: 'OPEN',
    reason: 'UNCONFIRMED',
    actions: [],
    details: [],
  };
  vi.mocked(schedulingApi.rows).mockResolvedValue({ items: [unconfirmedRow], total: 1, scope_total: 1 });
  window.history.replaceState(null, '', '/project-people?case_id=77&project_id=1297');
  render(<ProjectPeoplePage {...schedulingProps} navigate={navigate} />);

  expect(await screen.findByText(/尚未标记为“已确认”/)).toBeVisible();
  expect(screen.getAllByText('待产出有效后核实').length).toBeGreaterThanOrEqual(1);
  fireEvent.click(screen.getByRole('button', { name: '前往项目产出配置与同步' }));
  expect(navigate).toHaveBeenCalledWith('/outputs/projects/1297');
});

it('基线未初始化或人员类型未核实异常展示对应处置说明', () => {
  const [base] = publishedRows();
  const navigate = vi.fn();
  const { rerender } = render(
    <ReconciliationEvidence row={{ ...base, project_id: 7, reason: 'PROJECT_PM_UNVERIFIED', details: [] }} navigate={navigate} />,
  );
  expect(screen.getByText(/缺少已核实的项目 PM 期间基线/)).toBeVisible();
  expect(screen.queryByRole('button', { name: '前往项目产出配置与同步' })).toBeNull();

  rerender(
    <ReconciliationEvidence row={{ ...base, project_id: 7, reason: 'MANAGEMENT_UNVERIFIED', details: [] }} navigate={navigate} />,
  );
  expect(screen.getByText(/缺少已核实的管理 PM 期间基线/)).toBeVisible();

  rerender(
    <ReconciliationEvidence row={{ ...base, project_id: 7, reason: 'CLASSIFICATION_UNVERIFIED', details: [] }} navigate={navigate} />,
  );
  expect(screen.getByText(/请先在人员主库核实员工类型/)).toBeVisible();
});

it('人员主库缺少直属经理及直属经理校验错误展示对应中文标签', async () => {
  expect(label('NO_MANAGER')).toBe('未设置直属经理');
  expect(label('INVALID_MANAGER')).toBe('目标项目 PM 不能设为该人员的直属经理');
  expect(label('MANAGER_CYCLE')).toBe('目标项目 PM 不能是本人或形成汇报循环');
  expect(label('MANAGER_EVIDENCE_CONFLICT')).toBe('人员主库直属经理凭据冲突');

  const [base] = publishedRows();
  vi.mocked(schedulingApi.rows).mockResolvedValue({
    items: [
      {
        ...base,
        key: 'p:7:99',
        kind: 'PERSON',
        status: 'UNPUBLISHED',
        manager_id: null,
        manager_name: '',
        classification: 'FULL_TIME',
        classification_reason: 'NO_MANAGER',
        actions: [],
      },
    ],
    total: 1,
    scope_total: 1,
  });
  render(<ProjectPeoplePage {...schedulingProps} />);
  expect(await screen.findByText('未设置直属经理')).toBeVisible();
});
