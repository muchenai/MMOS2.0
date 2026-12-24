import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, expect, it, vi } from 'vitest';
import { AppProviders } from '../../app/AppProviders';
import { PilotNavigationProvider } from '../../shared/navigation/PilotNavigationProvider';
import ProjectPersonnelSummary from './ProjectPersonnelSummary';

const { get } = vi.hoisted(() => ({ get: vi.fn() }));
vi.mock('../../shared/api/client', () => ({ erpApi: { GET: get } }));

beforeEach(() => {
  sessionStorage.clear();
  get.mockReset();
  get.mockResolvedValue({ data: { count: 2, people_count: 1, items: [{
    key: 'person:1', project_id: 12, project_code: 'TEST-12', project_name: '合成项目',
    name: '合成人员', employee_no: 'MCE00000001', position: '标注员', member_type: 'INTERNAL',
    work_types: ['标注'], special_plans: ['晨星计划'], training_stage: 'passed',
    onboarding_anomalies: ['MATERIAL_INCOMPLETE'], relation_review_state: 'NORMAL',
  }] }, response: new Response() });
});

it('shows project associations and distinct people with overlapping markers', async () => {
  const navigate = vi.fn();
  render(<AppProviders><ProjectPersonnelSummary navigate={navigate} /></AppProviders>);
  expect(await screen.findByRole('cell', { name: /合成人员/ })).toBeInTheDocument();
  expect(screen.getByText('共 1 人，2 条项目关系')).toBeInTheDocument();
  expect(screen.getByText('晨星计划')).toBeInTheDocument();
  expect(screen.getByText('培训通过')).toBeInTheDocument();
  expect(screen.getByText('资料不全')).toBeInTheDocument();
  fireEvent.click(screen.getByRole('button', { name: 'TEST-12 合成项目' }));
  expect(navigate).toHaveBeenCalledWith('/projects/12/personnel');
});

it('sends the entered name or number filter to the shared personnel query', async () => {
  render(<AppProviders><ProjectPersonnelSummary navigate={vi.fn()} /></AppProviders>);
  await screen.findByRole('cell', { name: /合成人员/ });
  const search = screen.getByRole('searchbox', { name: '搜索项目人员' });
  fireEvent.change(search, { target: { value: 'MCE00000001' } });
  fireEvent.keyDown(search, { key: 'Enter', code: 'Enter' });
  await waitFor(() => expect(get).toHaveBeenLastCalledWith('/api/v1/annotation-projects/project-personnel', expect.objectContaining({ params: { query: expect.objectContaining({ search: 'MCE00000001' }) } })));
});

it('opens the person history with all authorized projects selected from the summary', async () => {
  get.mockResolvedValueOnce({ data: { count: 1, people_count: 1, items: [{
    key: 'person:1', project_id: 12, project_code: 'TEST-12', project_name: '合成项目',
    name: '合成人员', employee_no: 'MCE00000001', position: '标注员', roles: ['标注员'],
    onboarding_id: 9,
  }] }, response: new Response() }).mockResolvedValueOnce({ data: {
    count: 0, items: [], projects: [{ id: 12, name: '合成项目' }],
  }, response: new Response() });
  const navigate = vi.fn();
  render(<AppProviders><ProjectPersonnelSummary navigate={navigate} /></AppProviders>);
  fireEvent.click(await screen.findByRole('button', { name: '合成人员' }));
  expect(await screen.findByRole('combobox', { name: '历史产出项目' })).toBeInTheDocument();
  expect(get).toHaveBeenCalledWith(
    '/api/v1/annotation-projects/projects/{project_id}/personnel/{key}/output-history',
    expect.objectContaining({ params: { path: { project_id: 12, key: 'person:1' }, query: { offset: 0, limit: 20 } } }),
  );
  fireEvent.click(screen.getByRole('button', { name: '查看本次办理' }));
  expect(navigate).toHaveBeenCalledWith('/hr/onboarding/9');
});

it('loads sanitized project profile in participation drawer without personal phone or HR person endpoint', async () => {
  get.mockImplementation((path: string) => {
    if (path === '/api/v1/annotation-projects/project-personnel') {
      return Promise.resolve({
        data: {
          count: 1,
          people_count: 1,
          items: [{
            key: 'person:1', person_id: 1, project_id: 12, project_code: 'TEST-12', project_name: '合成项目',
            name: '合成人员', employee_no: 'MCE00000001', position: '标注员', roles: ['标注员'],
          }],
        },
        response: new Response(),
      });
    }
    if (path === '/api/v1/annotation-projects/projects/{project_id}/personnel/{key}/profile') {
      return Promise.resolve({
        data: {
          key: 'person:1',
          person_id: 1,
          employee_no: 'MCE00000001',
          name: '合成人员',
          position: '标注员',
          has_master_profile: true,
          department_name: '交付二部',
          position_name: '高级标注员',
          company_feishu_account: 'fs-001',
          company_feishu_account_conflict: false,
          work_email: 'user@muchen.test',
        },
        response: new Response(),
      });
    }
    return Promise.resolve({
      data: { count: 0, items: [], projects: [{ id: 12, name: '合成项目' }] },
      response: new Response(),
    });
  });

  render(<AppProviders><ProjectPersonnelSummary navigate={vi.fn()} /></AppProviders>);
  fireEvent.click(await screen.findByRole('button', { name: '合成人员' }));

  expect(await screen.findByText('交付二部')).toBeVisible();
  expect(screen.getByText('fs-001')).toBeVisible();
  expect(screen.getByText('user@muchen.test')).toBeVisible();
  expect(screen.queryByText('联系方式')).not.toBeInTheDocument();
  expect(get).toHaveBeenCalledWith(
    '/api/v1/annotation-projects/projects/{project_id}/personnel/{key}/profile',
    expect.objectContaining({ params: { path: { project_id: 12, key: 'person:1' } } }),
  );
  expect(get.mock.calls.some(([path]) => String(path).startsWith('/api/v1/hr/people/'))).toBe(false);
});

it('translates English work type codes and deduplicates repeated labels', async () => {
  get.mockResolvedValueOnce({ data: { count: 1, people_count: 1, items: [{
    key: 'person:2', project_id: 12, project_code: 'TEST-12', project_name: '超长合成项目名称展示验证',
    name: '英文类型人员', employee_no: 'MCE00000002', position: '标注员', member_type: 'INTERNAL',
    work_types: ['ANNOTATION', '标注', 'TRIAL'], special_plans: [], training_stage: '',
    onboarding_anomalies: [], relation_review_state: 'NORMAL',
  }] }, response: new Response() });
  render(<AppProviders><ProjectPersonnelSummary navigate={vi.fn()} /></AppProviders>);
  expect(await screen.findByText('标注、试标')).toBeInTheDocument();
  expect(screen.queryByText(/ANNOTATION/)).not.toBeInTheDocument();
});

it('persists multi-select directory filters and selected project labels across remount and clears cleanly', async () => {
  get.mockImplementation((path: string) => Promise.resolve({
    data: path.endsWith('/projects')
      ? {
          count: 2,
          items: [
            { project_id: 12, project_name: '合成项目' },
            { project_id: 15, project_name: '评测项目', project_code: 'EVAL-15' },
          ],
        }
      : {
          count: 1, people_count: 1, items: [{
            key: 'person:1', project_id: 12, project_code: 'TEST-12', project_name: '合成项目',
            name: '合成人员', employee_no: 'MCE00000001', position: '标注员', member_type: 'INTERNAL',
            work_types: ['标注'], special_plans: ['晨星计划'], training_stage: '', onboarding_anomalies: [], relation_review_state: 'NORMAL',
          }],
        },
    response: new Response(),
  }));
  const renderSummary = () => (
    <AppProviders>
      <PilotNavigationProvider path="/project-people?view=directory" userId={7}>
        <ProjectPersonnelSummary navigate={vi.fn()} />
      </PilotNavigationProvider>
    </AppProviders>
  );
  const view = render(renderSummary());
  await screen.findByRole('cell', { name: /合成人员/ });

  fireEvent.mouseDown(screen.getByRole('combobox', { name: '项目筛选' }));
  fireEvent.click(await screen.findByText('合成项目', { selector: '.ant-select-item-option-content' }));
  fireEvent.click(await screen.findByText('评测项目 · EVAL-15', { selector: '.ant-select-item-option-content' }));

  fireEvent.mouseDown(screen.getByRole('combobox', { name: '人员类别' }));
  fireEvent.click(await screen.findByText('内部人员', { selector: '.ant-select-item-option-content' }));
  fireEvent.click(await screen.findByText('外部人员', { selector: '.ant-select-item-option-content' }));

  fireEvent.mouseDown(screen.getByRole('combobox', { name: '培训阶段' }));
  fireEvent.click(await screen.findByText('培训通过', { selector: '.ant-select-item-option-content' }));

  fireEvent.mouseDown(screen.getByRole('combobox', { name: '入职异常' }));
  fireEvent.click(await screen.findByText('资料不全', { selector: '.ant-select-item-option-content' }));

  const planCombo = screen.getByRole('combobox', { name: '特殊计划' });
  fireEvent.mouseDown(planCombo);
  fireEvent.click(await screen.findByText('晨星计划', { selector: '.ant-select-item-option-content' }));

  const workTypeCombo = screen.getByRole('combobox', { name: '工作类型' });
  fireEvent.mouseDown(workTypeCombo);
  fireEvent.click(await screen.findByText('标注', { selector: '.ant-select-item-option-content' }));

  const search = screen.getByRole('searchbox', { name: '搜索项目人员' });
  fireEvent.change(search, { target: { value: 'MCE00000001' } });
  fireEvent.keyDown(search, { key: 'Enter', code: 'Enter' });
  await waitFor(() => expect(get).toHaveBeenLastCalledWith(
    '/api/v1/annotation-projects/project-personnel',
    expect.objectContaining({
      params: {
        query: expect.objectContaining({
          project_ids: [12, 15],
          member_types: ['INTERNAL', 'EXTERNAL'],
          training_stages: ['passed'],
          anomalies: ['MATERIAL_INCOMPLETE'],
          special_plans: ['晨星计划'],
          work_types: ['标注'],
          search: 'MCE00000001',
        }),
      },
    }),
  ));
  view.unmount();

  // Remount — persisted multi-select query is restored immediately and selected project options keep readable labels.
  render(renderSummary());
  await waitFor(() => expect(get).toHaveBeenLastCalledWith(
    '/api/v1/annotation-projects/project-personnel',
    expect.objectContaining({
      params: {
        query: expect.objectContaining({
          project_ids: [12, 15],
          member_types: ['INTERNAL', 'EXTERNAL'],
          training_stages: ['passed'],
          anomalies: ['MATERIAL_INCOMPLETE'],
          special_plans: ['晨星计划'],
          work_types: ['标注'],
          search: 'MCE00000001',
        }),
      },
    }),
  ));
  fireEvent.mouseDown(screen.getByRole('combobox', { name: '项目筛选' }));
  expect(await screen.findByText('合成项目', { selector: '.ant-select-item-option-selected .ant-select-item-option-content' })).toBeInTheDocument();
  expect(screen.getByText('评测项目 · EVAL-15', { selector: '.ant-select-item-option-selected .ant-select-item-option-content' })).toBeInTheDocument();
  expect(screen.getByRole('searchbox', { name: '搜索项目人员' })).toHaveValue('MCE00000001');

  fireEvent.click(screen.getByRole('button', { name: '清除条件' }));
  expect(screen.getByRole('searchbox', { name: '搜索项目人员' })).toHaveValue('');
  await waitFor(() => {
    const [path, options] = get.mock.lastCall ?? [];
    expect(path).toBe('/api/v1/annotation-projects/project-personnel');
    expect(options?.params?.query).toMatchObject({ search: '', offset: 0 });
    expect(options?.params?.query?.project_ids).toBeUndefined();
  });
});

it('applies dedicated table and wrapping link classes and handles missing project code cleanly', async () => {
  get.mockResolvedValueOnce({ data: { count: 2, people_count: 2, items: [
    {
      key: 'person:10', project_id: 21, project_code: 'MS20261130307', project_name: 'zerobench出题',
      name: '张检闻', employee_no: 'MCE00002687', position: 'AI训练与评测专员(线下实习生)', member_type: 'INTERNAL',
      work_types: ['标注', '试标'], special_plans: [], training_stage: '',
      onboarding_anomalies: [], relation_review_state: 'NORMAL',
    },
    {
      key: 'person:11', project_id: 22, project_code: '', project_name: '无编号测试项目',
      name: '李四', employee_no: 'MCE00002400', position: 'AI训练与评测专员(线上实习生)', member_type: 'INTERNAL',
      work_types: ['标注'], special_plans: [], training_stage: '',
      onboarding_anomalies: [], relation_review_state: 'NORMAL',
    },
  ] }, response: new Response() });

  const { container } = render(<AppProviders><ProjectPersonnelSummary navigate={vi.fn()} /></AppProviders>);
  const projectBtn = await screen.findByRole('button', { name: 'MS20261130307 zerobench出题' });
  expect(container.querySelector('.project-personnel-summary-table')).not.toBeNull();
  expect(projectBtn).toHaveClass('project-personnel-link');
  const noCodeBtn = screen.getByRole('button', { name: '无编号测试项目' });
  expect(noCodeBtn.textContent).toBe('无编号测试项目');
  const nameBtn = screen.getByRole('button', { name: '张检闻' });
  expect(nameBtn).toHaveClass('project-personnel-link');
  const identity = nameBtn.closest('.roster-identity');
  expect(identity).not.toBeNull();
  expect(identity?.querySelector('small')?.textContent).toBe('MCE00002687');
  expect(screen.getByText('AI训练与评测专员(线下实习生)')).toBeInTheDocument();
});

it('keeps the 8 directory column widths and scroll.x within 1120px so relation and action columns stay visible at 1440px', async () => {
  get.mockResolvedValueOnce({ data: { count: 2, people_count: 2, items: [
    {
      key: 'person:20', project_id: 21, project_code: 'C0015202610280003', project_name: 'DF筛题评测-质检',
      name: '杨婧雯', employee_no: 'MCE00000870', position: 'AI训练与评测专员', member_type: 'INTERNAL',
      work_types: ['有产值质检'], special_plans: [], training_stage: '',
      onboarding_anomalies: [], relation_review_state: 'NORMAL',
      can_assess_training: true, candidate_id: 301,
    },
    {
      key: 'person:21', project_id: 21, project_code: 'C0015202610280003', project_name: 'DF筛题评测-质检',
      name: '周锃', employee_no: 'MCE00002141', position: 'AI训练与评测专员(线下实习生)', member_type: 'INTERNAL',
      work_types: ['有产值质检', '试标'], special_plans: [], training_stage: '',
      onboarding_anomalies: [], relation_review_state: 'PENDING_REVIEW',
      can_assess_training: false, candidate_id: null,
    },
  ] }, response: new Response() });

  const { container } = render(<AppProviders><ProjectPersonnelSummary navigate={vi.fn()} /></AppProviders>);
  expect(await screen.findByText('正常')).toBeInTheDocument();
  expect(screen.getByText('待核对')).toBeInTheDocument();
  expect(screen.getByRole('button', { name: '培训评定' })).toBeInTheDocument();

  const table = container.querySelector<HTMLTableElement>('.project-personnel-summary-table .ant-table-content table')
    ?? container.querySelector<HTMLTableElement>('.project-personnel-summary-table table');
  expect(table).not.toBeNull();
  const scrollWidthPx = Number.parseInt(table!.style.width, 10);
  expect(scrollWidthPx).toBe(1080);
  expect(scrollWidthPx).toBeLessThanOrEqual(1120);

  const colWidths = Array.from(table!.querySelectorAll<HTMLTableColElement>('colgroup col'))
    .map(col => Number.parseInt(col.style.width, 10))
    .filter(width => !Number.isNaN(width));
  expect(colWidths).toEqual([235, 140, 70, 155, 115, 180, 90, 95]);
  expect(colWidths.reduce((sum, width) => sum + width, 0)).toBe(scrollWidthPx);

  const headerTitles = Array.from(table!.querySelectorAll('thead th'))
    .map(th => th.textContent?.trim());
  expect(headerTitles).toEqual(['项目', '姓名 / 人员编号', '类别', '岗位', '工作类型', '培训 / 入职 / 计划', '关系', '操作']);
});

it('PRJ-10: renders a dash placeholder for empty markers and hides the action column when no row has inline actions', async () => {
  get.mockResolvedValueOnce({ data: { count: 1, people_count: 1, items: [
    {
      key: 'person:30', project_id: 21, project_code: 'C0015202610280003', project_name: '空标记项目',
      name: '普通成员', employee_no: 'MCE00009999', position: '标注员', member_type: 'INTERNAL',
      work_types: ['标注'], special_plans: [], training_stage: '',
      onboarding_anomalies: [], relation_review_state: 'NORMAL',
      can_assess_training: false, candidate_id: null,
    },
  ] }, response: new Response() });

  const { container } = render(<AppProviders><ProjectPersonnelSummary navigate={vi.fn()} /></AppProviders>);
  expect(await screen.findByText('普通成员')).toBeInTheDocument();
  const headerTitles = Array.from(container.querySelectorAll('.project-personnel-summary-table thead th'))
    .map(th => th.textContent?.trim());
  expect(headerTitles).toEqual(['项目', '姓名 / 人员编号', '类别', '岗位', '工作类型', '培训 / 入职 / 计划', '关系']);
  expect(headerTitles).not.toContain('操作');
  const dataRow = screen.getByText('普通成员').closest('tr');
  expect(dataRow).not.toBeNull();
  const rowCells = Array.from(dataRow!.querySelectorAll('td'))
    .map(td => td.textContent?.trim());
  expect(rowCells[5]).toBe('—');
});

it('re-queries after clearing a project that no longer exists', async () => {
  get.mockImplementation((path: string, input) => {
    if (path.endsWith('/projects'))
      return Promise.resolve({
        data: { count: 1, items: [{ project_id: 12, project_name: '待移除项目' }] },
        response: new Response(),
      });
    if (input.params.query.project_ids?.length)
      return Promise.resolve({ error: { detail: 'gone' }, response: new Response(null, { status: 404 }) });
    return Promise.resolve({ data: { count: 0, people_count: 0, items: [] }, response: new Response() });
  });
  render(
    <AppProviders>
      <ProjectPersonnelSummary navigate={vi.fn()} />
    </AppProviders>,
  );
  await screen.findByText(/共 0 人/);
  fireEvent.mouseDown(screen.getByRole('combobox', { name: '项目筛选' }));
  fireEvent.click(await screen.findByText('待移除项目', { selector: '.ant-select-item-option-content' }));
  await screen.findByText(/当前无权访问或记录不存在/);
  fireEvent.click(screen.getByRole('button', { name: '清除条件' }));
  await waitFor(() => expect(screen.queryByRole('button', { name: '清除条件' })).not.toBeInTheDocument());
  const calls = () =>
    get.mock.calls
      .filter(([path]) => path.endsWith('/project-personnel'))
      .map(([, input]) => input.params.query.project_ids ?? []);
  await waitFor(() => expect(calls()).toEqual([[], [12], []]));
  expect(await screen.findByText(/共 0 人/)).toBeInTheDocument();
});
