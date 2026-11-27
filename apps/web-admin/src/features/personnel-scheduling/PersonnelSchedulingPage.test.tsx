import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { beforeEach, expect, it, vi } from 'vitest';
import { ConfigProvider } from 'antd';
import { ReconciliationEvidence } from './ReconciliationPanel';
import PersonnelSchedulingPage from './PersonnelSchedulingPage';
import { schedulingApi, type Row } from './api';
import { ApiError } from '../projects/api';
import { PERMISSIONS_CHANGED_EVENT } from '../projects/permissions';

vi.mock('./api', () => ({ schedulingApi: { workspace: vi.fn(), rows: vi.fn(), action: vi.fn() } }));
const readOnlyWorkspace = {
  projects: [],
  can_handle_assigned: false,
  fulltime: 0,
  interns: 0,
  confirm: 0,
  reviews: 0,
};
beforeEach(() => {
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
  render(<PersonnelSchedulingPage pool={false} navigate={vi.fn()} />);
  await waitFor(() => expect(schedulingApi.rows).toHaveBeenCalledTimes(1));
  expect(screen.queryByText('暂无符合条件的记录')).toBeNull();
  finishWorkspace();
  expect(await screen.findByText('暂无符合条件的记录')).toBeVisible();
  expect(schedulingApi.rows).toHaveBeenCalledTimes(1);
});

it('只读空结果保留页签，隐藏办理动作和顶部提示', async () => {
  render(<PersonnelSchedulingPage pool={false} navigate={vi.fn()} />);
  expect(await screen.findByRole('tab', { name: '在项人员' })).toBeVisible();
  expect(screen.queryByText(/当前身份只读/)).not.toBeInTheDocument();
  expect(await screen.findByText('暂无符合条件的记录')).toBeVisible();
  expect(screen.queryByRole('button', { name: /预释放|批量安排调休|批量撤回发布|全选搜索结果/ })).toBeNull();
  expect(screen.queryByRole('checkbox')).toBeNull();
});
it('权限更改后隐藏旧详情并显示查询失败', async () => {
  window.history.replaceState(null, '', '/project-people?case_id=35&project_id=7');
  render(<PersonnelSchedulingPage pool={false} navigate={vi.fn()} />);
  await waitFor(() => expect(schedulingApi.rows).toHaveBeenCalled());
  vi.mocked(schedulingApi.workspace).mockRejectedValue(new Error('权限已收回'));
  fireEvent(window, new Event(PERMISSIONS_CHANGED_EVENT));
  expect(await screen.findByText('权限已收回')).toBeVisible();
  expect(screen.queryByText('公开可用全职')).toBeNull();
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
  }));
  vi.mocked(schedulingApi.workspace).mockResolvedValue({
    projects: [
      { id: 7, name: '项目七', pm_id: 9, pm_name: '经理甲', actions: ['release'], eligible_target: true },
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

it('申请列表按原 PM 到用人 PM 展示，原 PM 缺失时标记待核实', async () => {
  const [transfer, loan] = publishedRows();
  const rows = [
    { ...transfer, kind: 'TRANSFER', status: 'PENDING', original_pm_name: '原经理', actions: [] },
    { ...loan, kind: 'SECONDMENT', status: 'PENDING', actions: [] },
  ];
  vi.mocked(schedulingApi.rows).mockResolvedValue({ items: rows, total: rows.length });
  render(<PersonnelSchedulingPage pool={false} navigate={vi.fn()} />);
  fireEvent.click(await screen.findByRole('tab', { name: '换项 / 借调申请' }));
  expect(await screen.findByRole('columnheader', { name: '原 PM → 用人 PM' })).toBeVisible();
  expect(screen.getAllByRole('columnheader').map((cell) => cell.textContent).filter(Boolean)).toEqual([
    '人员 / 申请', '原 PM → 用人 PM', '项目 / 时段', '状态', '操作',
  ]);
  expect(screen.getByRole('cell', { name: /甲.*A0.*正式换项/ })).toBeVisible();
  expect(screen.getByRole('cell', { name: /乙.*A1.*临时借调/ })).toBeVisible();
  expect(screen.getByRole('cell', { name: '原经理 → 经理甲' })).toBeVisible();
  expect(screen.getByRole('cell', { name: '待核实 → 经理甲' })).toBeVisible();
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
  render(<PersonnelSchedulingPage pool={false} navigate={vi.fn()} />);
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

it('项目栏显示编号及所属 PM，发布快捷筛选和项目筛选互斥', async () => {
  publishedRows();
  vi.mocked(schedulingApi.workspace).mockResolvedValue({
    projects: [{ id: 7, name: '项目七', pm_id: 9, pm_name: '经理甲', project_code: 'PRJ-007', actions: ['release'], eligible_target: true }],
    fulltime: 2, can_handle_assigned: false, interns: 0, confirm: 0, reviews: 0,
  });
  render(<PersonnelSchedulingPage pool={false} navigate={vi.fn()} />);
  await screen.findByRole('button', { name: /项目七.*PRJ-007.*经理甲/ });
  const project = () => screen.getByRole('button', { name: /项目七.*PRJ-007.*经理甲/ });
  const shortcut = () => screen.getByRole('button', { name: '已发布可用计划' });
  const all = () => screen.getByRole('button', { name: '全部项目' });
  const expectQuery = (project_id?: number, status?: string) => waitFor(() => {
    const query = vi.mocked(schedulingApi.rows).mock.lastCall?.[0];
    expect(query?.project_id).toBe(project_id);
    expect(query?.status).toBe(status);
  });
  fireEvent.click(project());
  await expectQuery(7);
  fireEvent.click(shortcut());
  await expectQuery(undefined, 'PUBLISHED');
  expect(shortcut()).toHaveAttribute('aria-pressed', 'true');
  expect(all()).toHaveAttribute('aria-pressed', 'false');
  fireEvent.click(all());
  await expectQuery();
  fireEvent.click(shortcut());
  await expectQuery(undefined, 'PUBLISHED');
  fireEvent.click(project());
  await expectQuery(7);
  expect(project()).toHaveAttribute('aria-pressed', 'true');
  expect(shortcut()).toHaveAttribute('aria-pressed', 'false');
  fireEvent.mouseDown(screen.getByRole('combobox', { name: '状态筛选' }));
  fireEvent.click(await screen.findByText('未发布', { selector: '.ant-select-item-option-content' }));
  await expectQuery(7, 'UNPUBLISHED');
  fireEvent.click(shortcut());
  await expectQuery(undefined, 'PUBLISHED');
  fireEvent.click(all());
  await expectQuery(undefined, 'UNPUBLISHED');
  expect(screen.getByText('预计可用日期', { selector: '.ps-filter-title' })).toBeVisible();
  expect(screen.getByText('人员类型', { selector: '.ps-filter-title' })).toBeVisible();
  fireEvent.click(screen.getByRole('tab', { name: '调休记录' }));
  expect(screen.queryByRole('button', { name: '已发布可用计划' })).toBeNull();
  expect(screen.getByText('调休 / 提取开始日期', { selector: '.ps-filter-title' })).toBeVisible();
});

it('全选查询范围的对象后修改搜索会清空勾选', async () => {
  publishedRows();
  render(<PersonnelSchedulingPage pool={false} navigate={vi.fn()} />);
  expect(await screen.findByRole('button', { name: '批量撤回发布' })).toBeDisabled();
  expect(screen.getByRole('button', { name: '批量预释放' })).toBeDisabled();
  fireEvent.click(await screen.findByRole('button', { name: '全选搜索结果' }));
  await waitFor(() => expect(screen.getByRole('button', { name: '批量撤回发布' })).toBeEnabled());
  expect(screen.getByRole('button', { name: '批量预释放' })).toBeDisabled();
  fireEvent.change(screen.getByRole('textbox', { name: '搜索姓名或员工编号' }), {
    target: { value: '无匹配姓名' },
  });
  expect(await screen.findByText('暂无符合条件的记录')).toBeVisible();
  expect(screen.getByRole('button', { name: '批量撤回发布' })).toBeDisabled();
});

it('在项人员的修改可用日期入口常驻，仅在所选人员均可办理时启用', async () => {
  const [published, unpublished] = publishedRows();
  const rows = [
    { ...published, kind: 'PERSON', actions: ['withdraw', 'release_date'] },
    { ...unpublished, kind: 'PERSON', status: 'UNPUBLISHED', actions: ['publish'] },
  ];
  vi.mocked(schedulingApi.rows).mockResolvedValue({ items: rows, total: rows.length });
  render(<PersonnelSchedulingPage pool={false} navigate={vi.fn()} />);
  const action = await screen.findByRole('button', { name: '批量修改可用日期' });
  expect(action).toBeDisabled();
  fireEvent.click(within(screen.getByRole('row', { name: /甲.*A0/ })).getByRole('checkbox'));
  expect(action).toBeEnabled();
  fireEvent.click(within(screen.getByRole('row', { name: /乙.*A1/ })).getByRole('checkbox'));
  expect(action).toBeDisabled();
});

it('在项人员以可用计划列展示，实习生不显示计划，不能办理时写明原因', async () => {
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
  render(<PersonnelSchedulingPage pool={false} navigate={vi.fn()} />);
  expect(await screen.findByRole('columnheader', { name: '可用计划' })).toBeVisible();
  expect(screen.queryByRole('columnheader', { name: '状态' })).toBeNull();
  const fulltime = within(screen.getByRole('row', { name: /员工1.*P1/ }));
  expect(fulltime.getByRole('cell', { name: '全职' })).toBeVisible();
  expect(fulltime.getByRole('cell', { name: '未发布' })).toBeVisible();
  const intern = within(screen.getByRole('row', { name: /员工2.*P2/ }));
  expect(intern.getByRole('cell', { name: '实习生' })).toBeVisible();
  expect(intern.getByRole('cell', { name: '—' })).toBeVisible();
  expect(intern.queryByText('未发布')).toBeNull();
  const unknown = within(screen.getByRole('row', { name: /员工3.*P3/ }));
  expect(unknown.getByText('员工类型未对应')).toBeVisible();
  expect(unknown.getByRole('cell', { name: /^待核实/ })).toHaveTextContent('待核实员工类型未对应');
  // 员工类型已对应但缺少管理期间时，显示主库类型并写明不能办理的原因。
  const unmanaged = within(screen.getByRole('row', { name: /员工4.*P4/ }));
  expect(unmanaged.getByRole('cell', { name: /^全职/ })).toHaveTextContent('全职缺少管理期间');
  fireEvent.click(intern.getByRole('button', { name: '详情' }));
  await screen.findByText('业务编号');
  const field = screen.getByText('可用计划', { selector: '.ant-descriptions-item-label' });
  expect(field.closest('.ant-descriptions-item')).toHaveTextContent('可用计划—');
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
      { id: 7, name: '项目七', pm_id: 9, pm_name: '经理甲', actions: ['change'], eligible_target: true },
      { id: 8, name: '项目八', pm_id: 10, pm_name: '经理乙', actions: ['change'], eligible_target: true },
    ],
    fulltime: 0, can_handle_assigned: true, interns: 0, confirm: 0, reviews: 0,
  });
  vi.mocked(schedulingApi.rows).mockResolvedValue({ items: rows, total: rows.length });
  render(<PersonnelSchedulingPage pool={false} navigate={vi.fn()} />);
  fireEvent.click(await screen.findByRole('tab', { name: '换项 / 借调申请' }));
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

it('历史补办在批量栏仅为单选核实记录提供既有入口', async () => {
  const rows = publishedRows().map((row) => ({
    ...row, key: `c:${row.person_id}`, case_id: row.person_id!, kind: 'CASE', status: 'OPEN', actions: ['backfill'],
  }));
  window.history.replaceState(null, '', '/project-people?view=cases');
  vi.mocked(schedulingApi.rows).mockResolvedValue({ items: rows, total: rows.length });
  render(<PersonnelSchedulingPage pool={false} navigate={vi.fn()} />);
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

it('办理前列出跨页人员，双击只发送一次并分别展示每人结果', async () => {
  publishedRows();
  vi.mocked(schedulingApi.action).mockResolvedValue([
    { person_id: 1, status: 'SUCCEEDED', version: 4, error_code: '' },
    { person_id: 2, status: 'FAILED', version: 4, error_code: 'VERSION_CONFLICT' },
  ]);
  render(
    <ConfigProvider theme={{ token: { motion: false } }}>
      <PersonnelSchedulingPage pool={false} navigate={vi.fn()} />
    </ConfigProvider>,
  );
  fireEvent.click(await screen.findByRole('button', { name: '全选搜索结果' }));
  fireEvent.click(await screen.findByRole('button', { name: '批量撤回发布' }));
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
  render(<PersonnelSchedulingPage pool={false} navigate={vi.fn()} />);
  expect(await screen.findByText('业务编号')).toBeVisible();
  expect(schedulingApi.rows).toHaveBeenCalledWith(
    expect.objectContaining({ arrangement_id: 11, row_key: 'a:1', project_id: 7 }),
    expect.any(AbortSignal),
  );
  vi.mocked(schedulingApi.workspace).mockRejectedValue(new Error('授权已撤回'));
  fireEvent(window, new Event(PERMISSIONS_CHANGED_EVENT));
  expect(await screen.findByText('授权已撤回')).toBeVisible();
  expect(screen.queryByText('业务编号')).toBeNull();
  expect(screen.queryByText('甲')).toBeNull();
});

it('第二页筛选详情办理后重查同一页和业务编号', async () => {
  const rows = publishedRows();
  vi.mocked(schedulingApi.rows).mockImplementation(async () => ({items: rows.slice(0,1), total: 12}));
  vi.mocked(schedulingApi.action).mockResolvedValue([{person_id:1,status:'SUCCEEDED',version:4,error_code:''}]);
  render(<ConfigProvider theme={{ token: { motion: false } }}><PersonnelSchedulingPage pool={false} navigate={vi.fn()} /></ConfigProvider>);
  fireEvent.change(await screen.findByRole('textbox',{name:'搜索姓名或员工编号'}),{target:{value:'A0'}});
  fireEvent.click(await screen.findByText('2',{selector:'.ant-pagination-item a'}));
  fireEvent.click(await screen.findByRole('button',{name:'详情'}));
  await screen.findByText('业务编号');
  fireEvent.click(screen.getAllByRole('button',{name:'撤回发布'}).at(-1)!);
  fireEvent.click(await screen.findByRole('button',{name:'确认办理'}));
  await screen.findByText('甲 · 成功');
  await waitFor(()=> expect(vi.mocked(schedulingApi.rows).mock.calls.filter(([q])=>q.search==='A0' && q.offset===10)).toHaveLength(2));
  expect(screen.getByText('业务编号')).toBeVisible();
  expect(vi.mocked(schedulingApi.rows).mock.calls.filter(([q])=>q.row_key==='a:1')).toHaveLength(2);
});

it('无权稳定业务编号停止加载并清除工作区数据', async () => {
  window.history.replaceState(null, '', '/project-people?arrangement_id=53&project_id=2');
  vi.mocked(schedulingApi.rows).mockRejectedValue(new ApiError(403, undefined));
  render(<PersonnelSchedulingPage pool={false} navigate={vi.fn()} />);
  await screen.findByText(/当前无权访问/);
  expect(screen.queryByText('公开可用全职')).toBeNull();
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
  for (const status of ['待复核','已提交待原 PM 确认','已被更正替代','已解决','#1 / 3']) {
    expect(screen.getByText(status)).toBeVisible();
  }
});

it('从全职公共池详情成功撤回后收起抽屉并保留当前查询', async () => {
  const [row] = publishedRows();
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
      <PersonnelSchedulingPage pool navigate={vi.fn()} />
    </ConfigProvider>,
  );
  fireEvent.click(await screen.findByRole('tab', { name: '全职员工' }));
  const search = screen.getByRole('textbox', { name: '搜索姓名或员工编号' });
  fireEvent.change(search, { target: { value: row.employee_no } });
  fireEvent.click(await screen.findByRole('button', { name: '详情' }));
  await screen.findByText('业务编号');
  fireEvent.click(screen.getAllByRole('button', { name: '撤回发布' }).at(-1)!);
  fireEvent.click(await screen.findByRole('button', { name: '确认办理' }));
  expect(await screen.findByText('甲 · 成功')).toBeVisible();
  expect(await screen.findByText('暂无符合条件的记录')).toBeVisible();
  expect(screen.getByRole('textbox', { name: '搜索姓名或员工编号' })).toHaveValue(row.employee_no);
  expect(screen.queryByText('安排详情')).toBeNull();
});

it('日志详情显示零次本人投递', async () => {
  const [row] = publishedRows();
  vi.mocked(schedulingApi.rows).mockResolvedValue({
    items: [{ ...row, key: 'e:11', kind: 'loan_started', status: 'PENDING', delivery_attempts: 0, actions: [] }],
    total: 1,
  });
  render(<PersonnelSchedulingPage pool={false} navigate={vi.fn()} />);
  fireEvent.click(await screen.findByRole('tab', { name: '通知与日志' }));
  fireEvent.click(await screen.findByRole('button', { name: '详情' }));
  const field = await screen.findByText('本人投递次数');
  expect(field.closest('.ant-descriptions-item')).toHaveTextContent('本人投递次数0');
});
