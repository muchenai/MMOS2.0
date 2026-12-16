import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, expect, it, vi } from 'vitest';
import { AppProviders } from '../../app/AppProviders';
import ProjectPeoplePage from './ProjectPeoplePage';
import { schedulingApi } from './api';

const { get } = vi.hoisted(() => ({ get: vi.fn() }));
vi.mock('../../shared/api/client', () => ({ erpApi: { GET: get } }));
vi.mock('./api', () => ({ schedulingApi: { workspace: vi.fn(), rows: vi.fn() } }));

function mount(canReadSchedule: boolean, canViewDirectory: boolean) {
  const navigate = (path: string) => window.history.pushState(null, '', path);
  return render(<AppProviders><ProjectPeoplePage {...{ navigate, canReadSchedule, canViewDirectory }} /></AppProviders>);
}

beforeEach(() => {
  window.history.replaceState(null, '', '/project-people');
  vi.clearAllMocks();
  vi.mocked(schedulingApi.workspace).mockResolvedValue({
    projects: [], can_handle_assigned: false, fulltime: 0, interns: 0, confirm: 0, reviews: 0,
  });
  vi.mocked(schedulingApi.rows).mockResolvedValue({ total: 0, items: [] });
  get.mockResolvedValue({ data: { count: 0, people_count: 0, items: [] }, response: new Response() });
});

it('只有项目查看权时从菜单直接进入名册，不请求调配工作区', async () => {
  mount(false, true);
  expect(await screen.findByRole('tab', { name: '项目人员名册', selected: true })).toBeVisible();
  expect(await screen.findByText('共 0 人，0 条项目关系')).toBeVisible();
  expect(screen.queryByRole('tab', { name: '人员调配' })).toBeNull();
  expect(schedulingApi.workspace).not.toHaveBeenCalled();
  expect(schedulingApi.rows).not.toHaveBeenCalled();
});

it.each([
  [true, false, '?view=directory'],
  [false, true, '?arrangement_id=11&project_id=7'],
  [false, true, '?view=requests&todo=return'],
  [false, true, '?view=cases&digest_id=123'],
  [false, false, ''],
] as const)('授权 %s/%s 时拒绝无权深链 %s，不查询业务数据', async (schedule, directory, search) => {
  window.history.replaceState(null, '', '/project-people' + search);
  mount(schedule, directory);
  expect(screen.getByText('对象不存在或当前账号无权访问')).toBeVisible();
  expect(screen.queryByRole('tab')).toBeNull();
  expect(get).not.toHaveBeenCalled();
  expect(schedulingApi.workspace).not.toHaveBeenCalled();
  expect(schedulingApi.rows).not.toHaveBeenCalled();
});

it('调配默认打开，切换到同层名册、后退和前进均恢复对应页签', async () => {
  mount(true, true);
  expect(await screen.findByRole('tab', { name: '人员调配', selected: true })).toBeVisible();
  expect(get).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole('tab', { name: '项目人员名册' }));
  expect(window.location.search).toBe('?view=directory');
  expect(await screen.findByText('共 0 人，0 条项目关系')).toBeVisible();
  const search = screen.getByRole('searchbox', { name: '搜索项目人员' });
  fireEvent.change(search, { target: { value: 'A01' } });
  fireEvent.keyDown(search, { key: 'Enter', code: 'Enter' });
  await waitFor(() => expect(get).toHaveBeenLastCalledWith('/api/v1/annotation-projects/project-personnel',
    expect.objectContaining({ params: { query: expect.objectContaining({ search: 'A01' }) } })));
  await act(async () => window.history.back());
  await screen.findByRole('tab', { name: '人员调配', selected: true });
  await act(async () => window.history.forward());
  await screen.findByRole('tab', { name: '项目人员名册', selected: true });
});

it('调配服务出错时仍可打开有权名册', async () => {
  vi.mocked(schedulingApi.workspace).mockRejectedValueOnce(new Error('调配读取失败'));
  mount(true, true);
  await screen.findByText('调配读取失败');
  fireEvent.click(screen.getByRole('tab', { name: '项目人员名册' }));
  expect(await screen.findByText('共 0 人，0 条项目关系')).toBeVisible();
});
