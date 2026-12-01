import { fireEvent, render, screen, within } from '@testing-library/react';
import { beforeEach, expect, it, vi } from 'vitest';
import { ConfigProvider } from 'antd';
import PersonnelPoolPage from './PersonnelPoolPage';
import { schedulingApi, type Row } from './api';
import { ApiError } from '../projects/api';

vi.mock('./api', () => ({ schedulingApi: { workspace: vi.fn(), rows: vi.fn(), action: vi.fn() } }));
beforeEach(() => {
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

it('待分配人员只有调休实习生和已释放全职两个人员池', async () => {
  render(<PersonnelPoolPage navigate={vi.fn()} />);
  expect(await screen.findByRole('tab', { name: '调休实习生' })).toHaveAttribute('aria-selected', 'true');
  expect(screen.getAllByRole('tab').map((tab) => tab.textContent)).toEqual(['调休实习生', '已释放全职']);
  expect(schedulingApi.rows).toHaveBeenLastCalledWith(expect.objectContaining({ view: 'intern' }), expect.any(AbortSignal));
  fireEvent.click(screen.getByRole('tab', { name: '已释放全职' }));
  expect(await screen.findByRole('complementary', { name: '目标项目' })).toBeVisible();
  expect(schedulingApi.rows).toHaveBeenLastCalledWith(expect.objectContaining({ view: 'fulltime' }), expect.any(AbortSignal));
});

it('view=fulltime 直接打开已释放全职', async () => {
  window.history.replaceState(null, '', '/project-intern-pool?view=fulltime');
  render(<PersonnelPoolPage navigate={vi.fn()} />);
  expect(await screen.findByRole('tab', { name: '已释放全职' })).toHaveAttribute('aria-selected', 'true');
});

it('目标项目栏不列已结束项目', async () => {
  vi.mocked(schedulingApi.workspace).mockResolvedValue({
    projects: [
      { id: 7, name: '项目七', pm_id: 9, pm_name: '经理甲', actions: ['release'], eligible_target: true, current: true },
      { id: 8, name: '已结项目', pm_id: 9, pm_name: '经理甲', actions: ['release'], eligible_target: false, current: false },
    ],
    fulltime: 1,
    can_handle_assigned: false,
    interns: 0,
    confirm: 0,
    reviews: 0,
  });
  window.history.replaceState(null, '', '/project-intern-pool?view=fulltime');
  render(<PersonnelPoolPage navigate={vi.fn()} />);
  const sidebar = within(await screen.findByRole('complementary', { name: '目标项目' }));
  expect(await sidebar.findByRole('button', { name: /项目七/ })).toBeVisible();
  expect(sidebar.queryByRole('button', { name: /已结项目/ })).toBeNull();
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
  const search = screen.getByRole('textbox', { name: '搜索姓名或员工编号' });
  fireEvent.change(search, { target: { value: row.employee_no } });
  fireEvent.click(await screen.findByRole('button', { name: '详情' }));
  await screen.findByText('业务编号');
  fireEvent.click(screen.getAllByRole('button', { name: '取消预计释放' }).at(-1)!);
  fireEvent.click(await screen.findByRole('button', { name: '确认办理' }));
  expect(await screen.findByText('甲 · 成功')).toBeVisible();
  expect(await screen.findByText('暂无符合条件的记录')).toBeVisible();
  expect(screen.getByRole('textbox', { name: '搜索姓名或员工编号' })).toHaveValue(row.employee_no);
  expect(screen.queryByText('安排详情')).toBeNull();
});
