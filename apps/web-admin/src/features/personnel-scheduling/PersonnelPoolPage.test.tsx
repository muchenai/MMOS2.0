import { fireEvent, render, screen } from '@testing-library/react';
import { beforeEach, expect, it, vi } from 'vitest';
import { ConfigProvider } from 'antd';
import { PilotNavigationProvider } from '../../shared/navigation/PilotNavigationProvider';
import PersonnelPoolPage from './PersonnelPoolPage';
import { schedulingApi, type Row } from './api';
import { ApiError } from '../projects/api';

vi.mock('./api', () => ({ schedulingApi: { workspace: vi.fn(), rows: vi.fn(), action: vi.fn() } }));
beforeEach(() => {
  sessionStorage.clear();
  vi.clearAllMocks();
  window.history.replaceState(null, '', '/project-intern-pool');
  vi.mocked(schedulingApi.workspace).mockResolvedValue({
    projects: [
      { id: 7, name: '项目七', pm_id: 9, pm_name: '经理甲', actions: ['release'], eligible_target: true, current: true },
    ],
    fulltime: 1,
    can_handle_assigned: false,
    interns: 0,
    confirm: 0,
    reviews: 0,
  });
  vi.mocked(schedulingApi.rows).mockResolvedValue({ total: 0, items: [] });
});

const releaseRow: Row = {
  key: 'a:1',
  person_id: 1,
  project_id: 7,
  project_name: '项目七',
  manager_id: 9,
  manager_name: '经理甲',
  name: '甲',
  employee_no: 'A0',
  actions: ['withdraw'],
  kind: 'RELEASE',
  status: 'PUBLISHED',
  arrangement_id: 11,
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
};

it('可用人员只有调休实习生和已释放全职两个人员池，不渲染左侧项目栏与批量搜索按钮', async () => {
  render(<PersonnelPoolPage navigate={vi.fn()} />);
  expect(await screen.findByRole('tab', { name: '调休实习生' })).toHaveAttribute('aria-selected', 'true');
  expect(screen.getAllByRole('tab').map((tab) => tab.textContent)).toEqual(['调休实习生', '已释放全职']);
  expect(screen.queryByRole('complementary')).toBeNull();
  expect(screen.queryByRole('button', { name: '批量搜索' })).toBeNull();
  expect(screen.queryByText('批量搜索姓名或员工编号')).toBeNull();
  expect(screen.getByRole('combobox', { name: '项目筛选' })).toBeInTheDocument();
  expect(schedulingApi.rows).toHaveBeenLastCalledWith(expect.objectContaining({ view: 'intern' }), expect.any(AbortSignal));
  fireEvent.click(screen.getByRole('tab', { name: '已释放全职' }));
  expect(screen.queryByRole('complementary')).toBeNull();
  expect(screen.queryByRole('button', { name: '批量搜索' })).toBeNull();
  expect(screen.getByRole('combobox', { name: '项目筛选' })).toBeInTheDocument();
  expect(schedulingApi.rows).toHaveBeenLastCalledWith(expect.objectContaining({ view: 'fulltime' }), expect.any(AbortSignal));
});

it.each([
  ['intern', '字幕', 'A 公司实习负责短视频字幕审核。'],
  ['fulltime', '语音转写', '项目实践：负责中文语音转写。'],
])('%s 搜索时在姓名下方显示命中句并加粗 %s', async (view, keyword, sentence) => {
  const navigate = vi.fn();
  window.history.replaceState(null, '', `/project-intern-pool?view=${view}`);
  vi.mocked(schedulingApi.rows).mockImplementation(async (query) => ({
    total: query.search ? 1 : 0,
    items: query.search ? [{ ...releaseRow, workExperienceMatch: query.search.includes(keyword) ? sentence : null }] : [],
  }));
  render(<PersonnelPoolPage navigate={navigate} canReadPerson />);
  const search = await screen.findByRole('textbox', { name: '搜索姓名、员工编号或工作经历' });
  for (const value of [keyword, `${releaseRow.employee_no},${keyword}`]) {
    fireEvent.change(search, { target: { value } });
    const match = await screen.findByText(keyword, { selector: 'strong' });
    expect(match.parentElement?.textContent).toBe(sentence);
    expect(schedulingApi.rows).toHaveBeenLastCalledWith(expect.objectContaining({ view, search: value }), expect.any(AbortSignal));
    expect(screen.getAllByRole('link', { name: releaseRow.name })).toHaveLength(1);
  }
  fireEvent.click(screen.getByRole('link', { name: releaseRow.name }));
  expect(navigate).toHaveBeenCalledWith(`/people/${releaseRow.person_id}`);
  fireEvent.change(search, { target: { value: releaseRow.employee_no } });
  expect(await screen.findByText(releaseRow.name, { selector: 'strong' })).toBeVisible();
  expect(screen.queryByText(keyword)).not.toBeInTheDocument();
});

it('全职池保留来源项目和原经理，另列已确认的去向与生效日', async () => {
  window.history.replaceState(null, '', '/project-intern-pool?view=fulltime');
  vi.mocked(schedulingApi.rows).mockResolvedValue({
    total: 1,
    items: [{
      ...releaseRow, actions: [], confirmed_plan_kind: 'TRANSFER', confirmed_plan_status: 'CONFIRMED',
      confirmed_plan_project_name: '接收项目', confirmed_plan_starts_on: '2026-12-19',
    }],
  });
  render(<PersonnelPoolPage navigate={vi.fn()} />);
  const row = await screen.findByRole('row', { name: /甲.*A0/ });
  expect(row).toHaveTextContent('项目七');
  expect(row).toHaveTextContent('经理甲');
  expect(row).toHaveTextContent('已确认待生效');
  expect(row).toHaveTextContent('已确认去向（长期使用）：接收项目 · 2026-12-19');
});

it('view=fulltime 直接打开已释放全职', async () => {
  window.history.replaceState(null, '', '/project-intern-pool?view=fulltime');
  render(<PersonnelPoolPage navigate={vi.fn()} />);
  expect(await screen.findByRole('tab', { name: '已释放全职' })).toHaveAttribute('aria-selected', 'true');
});

it.each(['intern', 'fulltime'] as const)('%s 支持按项目名称和编号搜索并多选项目、状态、PM 后重置', async (view) => {
  vi.mocked(schedulingApi.rows).mockResolvedValue({
    total: 2,
    project_options: [
      { id: 7, name: '项目七', project_code: 'PRJ-007', current: true },
      { id: 8, name: '项目八', project_code: 'PRJ-008', current: true },
    ],
    managers: [
      { id: 9, name: '经理甲' },
      { id: 10, name: '经理乙' },
    ],
    items: [{ ...releaseRow, project_code: 'PRJ-007' }],
  });
  window.history.replaceState(null, '', `/project-intern-pool?view=${view}`);
  render(<PersonnelPoolPage navigate={vi.fn()} />);
  const projectCombo = await screen.findByRole('combobox', { name: '项目筛选' });
  expect(screen.queryByRole('complementary')).toBeNull();
  expect(await screen.findByText('PRJ-007')).toBeVisible();

  fireEvent.mouseDown(projectCombo);
  fireEvent.change(projectCombo, { target: { value: 'PRJ-007' } });
  fireEvent.click(
    await screen.findByText('项目七 · PRJ-007', { selector: '.ant-select-item-option-content' }),
  );
  expect(schedulingApi.rows).toHaveBeenLastCalledWith(
    expect.objectContaining({ view, project_ids: [7] }),
    expect.any(AbortSignal),
  );

  fireEvent.change(projectCombo, { target: { value: '项目八' } });
  fireEvent.click(
    await screen.findByText('项目八 · PRJ-008', { selector: '.ant-select-item-option-content' }),
  );
  expect(schedulingApi.rows).toHaveBeenLastCalledWith(
    expect.objectContaining({ view, project_ids: [7, 8] }),
    expect.any(AbortSignal),
  );

  const pmCombo = screen.getByRole('combobox', {
    name: view === 'intern' ? '筛选调休来源PM' : '筛选当前所属 PM',
  });
  fireEvent.mouseDown(pmCombo);
  fireEvent.click(await screen.findByText('经理甲', { selector: '.ant-select-item-option-content' }));
  fireEvent.click(await screen.findByText('经理乙', { selector: '.ant-select-item-option-content' }));
  expect(schedulingApi.rows).toHaveBeenLastCalledWith(
    expect.objectContaining({ view, project_ids: [7, 8], manager_ids: [9, 10] }),
    expect.any(AbortSignal),
  );

  fireEvent.click(screen.getByRole('button', { name: '重置筛选' }));
  expect(vi.mocked(schedulingApi.rows).mock.lastCall?.[0]).toEqual({ view, offset: 0, limit: 10 });
});

it.each([
  ['?arrangement_id=5&project_id=7', '/project-people?arrangement_id=5&project_id=7&view=rests'],
  ['?arrangement_id=5&project_id=7&view=cases', '/project-people?arrangement_id=5&project_id=7&view=cases'],
  ['?case_id=35&project_id=7', '/project-people?case_id=35&project_id=7'],
  ['?view=requests', '/project-people?view=requests'],
  ['?view=history', '/project-people?view=history'],
])('旧记录链接 %s 转到在项人员的对应页签', (search, target) => {
  window.history.replaceState(null, '', '/project-intern-pool' + search);
  const navigate = vi.fn();
  render(<PersonnelPoolPage navigate={navigate} />);
  expect(navigate).toHaveBeenCalledWith(target, { replace: true });
  expect(schedulingApi.workspace).not.toHaveBeenCalled();
  expect(screen.queryByRole('tab')).toBeNull();
});

it('从已释放全职详情成功取消预计释放后收起抽屉并保留当前查询', async () => {
  const row = releaseRow;
  let withdrawn = false;
  vi.mocked(schedulingApi.rows).mockImplementation(async (query) => {
    if (withdrawn && query.row_key) throw new ApiError(404, undefined);
    return { total: withdrawn ? 0 : 1, items: withdrawn ? [] : [row] };
  });
  vi.mocked(schedulingApi.action).mockImplementation(async () => {
    withdrawn = true;
    return [{ person_id: row.person_id!, status: 'SUCCEEDED', version: 4, error_code: '' }];
  });
  render(
    <ConfigProvider theme={{ token: { motion: false } }}>
      <PersonnelPoolPage navigate={vi.fn()} />
    </ConfigProvider>,
  );
  fireEvent.click(await screen.findByRole('tab', { name: '已释放全职' }));
  const search = screen.getByRole('textbox', { name: '搜索姓名、员工编号或工作经历' });
  fireEvent.change(search, { target: { value: row.employee_no } });
  fireEvent.click(await screen.findByRole('button', { name: '详情' }));
  await screen.findByText('安排详情');
  expect(screen.queryByText('业务编号')).toBeNull();
  fireEvent.click(screen.getAllByRole('button', { name: '取消预计释放' }).at(-1)!);
  fireEvent.click(await screen.findByRole('button', { name: '确认办理' }));
  expect(await screen.findByText('甲 · 成功')).toBeVisible();
  expect(await screen.findByText('暂无符合条件的记录')).toBeVisible();
  expect(screen.getByRole('textbox', { name: '搜索姓名、员工编号或工作经历' })).toHaveValue(row.employee_no);
  expect(screen.queryByText('安排详情')).toBeNull();
});

it('persists fulltime pool tab and multi-select project filter across returning from person detail', async () => {
  vi.mocked(schedulingApi.rows).mockResolvedValue({
    total: 1,
    project_options: [{ id: 7, name: '项目七', project_code: 'PRJ-007', current: true }],
    items: [{ ...releaseRow, project_code: 'PRJ-007' }],
  });
  const renderPool = () => (
    <PilotNavigationProvider path="/project-intern-pool" userId={7}>
      <PersonnelPoolPage navigate={vi.fn()} canReadPerson />
    </PilotNavigationProvider>
  );
  const view = render(renderPool());
  fireEvent.click(await screen.findByRole('tab', { name: '已释放全职' }));
  const search = screen.getByRole('textbox', { name: '搜索姓名、员工编号或工作经历' });
  fireEvent.change(search, { target: { value: '语音转写' } });
  const projectCombo = screen.getByRole('combobox', { name: '项目筛选' });
  fireEvent.mouseDown(projectCombo);
  fireEvent.click(
    await screen.findByText('项目七 · PRJ-007', { selector: '.ant-select-item-option-content' }),
  );
  expect(await screen.findByRole('tab', { name: '已释放全职' })).toHaveAttribute('aria-selected', 'true');
  view.unmount();

  // Bare URL return from /people/:id restores fulltime tab and its search & project_ids queries.
  window.history.replaceState(null, '', '/project-intern-pool');
  vi.mocked(schedulingApi.rows).mockClear();
  render(renderPool());
  expect(await screen.findByRole('tab', { name: '已释放全职' })).toHaveAttribute('aria-selected', 'true');
  expect(screen.getByRole('textbox', { name: '搜索姓名、员工编号或工作经历' })).toHaveValue('语音转写');
  expect(schedulingApi.rows).toHaveBeenCalledWith(
    expect.objectContaining({ view: 'fulltime', search: '语音转写', project_ids: [7] }),
    expect.any(AbortSignal),
  );
});

it.each(['intern', 'fulltime'] as const)(
  '可用人员 %s 默认展开全部筛选并支持能力标签、学历、专业多选与列表展示',
  async (view) => {
    vi.mocked(schedulingApi.rows).mockResolvedValue({
      total: 1,
      education_options: ['大专', '成人本科', '本科', '硕士研究生', '博士研究生'],
      ability_tag_options: ['双语评测', '代码质检'],
      major_options: ['软件工程', '计算机科学与技术'],
      items: [
        {
          ...releaseRow,
          education: '本科',
          major: '软件工程',
          ability_tags: ['双语评测', '代码质检'],
        },
      ],
    });
    window.history.replaceState(null, '', `/project-intern-pool?view=${view}`);
    render(<PersonnelPoolPage navigate={vi.fn()} />);

    // 可用人员默认展开高级筛选行，且不再显示“来源待接入”
    expect(await screen.findByRole('button', { name: '收起筛选' })).toHaveAttribute(
      'aria-expanded',
      'true',
    );
    expect(screen.queryByText(/来源待接入/)).toBeNull();
    expect(screen.getByRole('combobox', { name: '能力标签筛选' })).toBeInTheDocument();
    expect(screen.getByRole('combobox', { name: '学历筛选' })).toBeInTheDocument();
    expect(screen.getByRole('combobox', { name: '专业筛选' })).toBeInTheDocument();

    expect(screen.getByRole('columnheader', { name: '学历 / 专业' })).toBeVisible();
    expect(screen.getByRole('columnheader', { name: '能力标签' })).toBeVisible();
    expect(await screen.findByText('本科')).toBeVisible();
    expect(screen.getByText('软件工程')).toBeVisible();
    expect(screen.getByText('双语评测')).toBeVisible();

    fireEvent.mouseDown(screen.getByRole('combobox', { name: '能力标签筛选' }));
    fireEvent.click(
      await screen.findByText('代码质检', { selector: '.ant-select-item-option-content' }),
    );
    expect(schedulingApi.rows).toHaveBeenLastCalledWith(
      expect.objectContaining({ view, ability_tags: ['代码质检'] }),
      expect.any(AbortSignal),
    );

    fireEvent.mouseDown(screen.getByRole('combobox', { name: '学历筛选' }));
    fireEvent.click(
      await screen.findByText('本科', { selector: '.ant-select-item-option-content' }),
    );

    const majorCombo = screen.getByRole('combobox', { name: '专业筛选' });
    fireEvent.mouseDown(majorCombo);
    fireEvent.click(
      await screen.findByText('软件工程', { selector: '.ant-select-item-option-content' }),
    );
    fireEvent.change(majorCombo, { target: { value: '英语' } });
    fireEvent.keyDown(majorCombo, { key: 'Enter', code: 'Enter', keyCode: 13, which: 13 });

    expect(schedulingApi.rows).toHaveBeenLastCalledWith(
      expect.objectContaining({
        view,
        ability_tags: ['代码质检'],
        educations: ['本科'],
        majors: ['软件工程', '英语'],
      }),
      expect.any(AbortSignal),
    );

    fireEvent.click(screen.getByRole('button', { name: '重置筛选' }));
    expect(vi.mocked(schedulingApi.rows).mock.lastCall?.[0]).toEqual({ view, offset: 0, limit: 10 });
  },
);

it('调休实习生池区分直接调休（无所属PM+调休来源）与预计调休（保留原PM+预计天数）', async () => {
  window.history.replaceState(null, '', '/project-intern-pool?view=intern');
  vi.mocked(schedulingApi.rows).mockResolvedValue({
    total: 2,
    items: [
      {
        ...releaseRow,
        key: 'a:21',
        name: '直休生',
        employee_no: 'I01',
        kind: 'LEAVE',
        rest_mode: 'DIRECT',
        source_pm_name: '经理甲',
        status: 'ACTIVE',
        classification: 'INTERN',
        starts_on: '2026-12-01',
        actions: ['claim'],
      },
      {
        ...releaseRow,
        key: 'a:22',
        name: '预休生',
        employee_no: 'I02',
        kind: 'LEAVE',
        rest_mode: 'PLANNED',
        source_pm_name: '经理甲',
        status: 'ACTIVE',
        classification: 'INTERN',
        starts_on: '2026-12-01',
        ends_on: '2026-12-05',
        actions: ['borrow_rest'],
      },
    ],
  });
  render(<PersonnelPoolPage navigate={vi.fn()} />);
  const directRow = await screen.findByRole('row', { name: /直休生.*I01/ });
  expect(directRow).toHaveTextContent('无所属PM');
  expect(directRow).toHaveTextContent('调休来源：经理甲');
  expect(directRow).toHaveTextContent('直接调休');

  const plannedRow = await screen.findByRole('row', { name: /预休生.*I02/ });
  expect(plannedRow).toHaveTextContent('经理甲');
  expect(plannedRow).toHaveTextContent('预计调休保留归属');
  expect(plannedRow).toHaveTextContent('预计调休');
  expect(plannedRow).toHaveTextContent('预计 5 天');
  expect(plannedRow).toHaveTextContent('领用');
});
