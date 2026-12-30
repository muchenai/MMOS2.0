import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { beforeEach, expect, it, vi } from 'vitest';
import { ConfigProvider } from 'antd';
import { AppProviders } from '../../app/AppProviders';
import { fullFinanceAccess } from '../../test/financeFixtures';
import { legacyCapabilities } from '../../test/fixtures';
import { fillDateInput } from '../../test/dateInput';
import PositionCostsPage from './PositionCostsPage';

const { get, put } = vi.hoisted(() => ({ get: vi.fn(), put: vi.fn() }));
vi.mock('../../shared/api/client', () => ({ erpApi: { GET: get, PUT: put } }));
const endpoint = '/api/v1/payroll/cost-grade-rates';
const grades = ['L0', 'L1', 'L2', 'L3', 'L4', 'L5', 'L6', 'L7', 'L8', '线上实习生', '线下实习生', '小语种实习生线上', '小语种实习生线下', 'QA', 'PA', 'PM'];
const apiPage = { month: '2026-12', can_edit: true, items: grades.map(label => ({
  label, daily_rate: '517.50', hourly_rate: '64.6875', effective_month: '2026-12', version: 'revision-A',
})) };
const mount = () => render(<AppProviders><ConfigProvider theme={{ token: { motion: false } }}><PositionCostsPage capabilities={{ ...legacyCapabilities,
  finance_fields: { position_cost: fullFinanceAccess('position_cost') }, position_costs: { view_position_costs: true },
}} /></ConfigProvider></AppProviders>);

beforeEach(() => {
  vi.resetAllMocks();
  get.mockImplementation(async (path: string) => ({ data: path === endpoint ? apiPage : { items: [], total: 0 }, response: new Response() }));
});

it('uses the published grade standards as the default and keeps historical positions reachable', async () => {
  mount();
  const rows = await screen.findAllByRole('row');
  expect(rows.slice(1).map(row => within(row).getAllByRole('cell')[0].textContent)).toEqual(grades);
  expect(get.mock.calls.every(([path]) => path === endpoint)).toBe(true);
  const controls = within(screen.getByRole('region', { name: '筛选条件' }));
  const history = controls.getByRole('button', { name: '历史岗位标准' });
  expect(controls.getByLabelText('适用月份')).toAppearBefore(history);
  expect(screen.queryByRole('button', { name: /^刷\s*新$/ })).not.toBeInTheDocument();
  fireEvent.click(history);
  await waitFor(() => expect(get).toHaveBeenCalledWith('/api/v1/payroll/position-costs', expect.objectContaining({
    params: { query: expect.objectContaining({ month: '2026-11' }) },
  })));
});

it('confirms the month and grade then prices it using the displayed revision', async () => {
  put.mockResolvedValue({ data: apiPage, response: new Response() });
  mount();
  const grade = await screen.findByRole('row', { name: /^L3\s/ });
  fireEvent.click(within(grade).getByRole('button', { name: '改价' }));
  const dialog = await screen.findByRole('dialog');
  await waitFor(() => expect(within(dialog).getByText(/整月.*重算|重算.*整月/)).toBeVisible());
  fireEvent.change(within(dialog).getByLabelText('日成本'), { target: { value: '520.50' } });
  fireEvent.click(within(dialog).getByRole('button', { name: '确认改价' }));
  await waitFor(() => expect(put).toHaveBeenCalledWith(endpoint + '/{label}', {
    params: { path: { label: 'L3' } }, body: { month: '2026-12', daily_rate: '520.50', expected_version: 'revision-A' },
  }));
});

it('requires a refresh after another operator has changed the grade', async () => {
  put.mockResolvedValue({ error: { detail: '价格已变更' }, response: new Response(null, { status: 409 }) });
  mount();
  const grade = await screen.findByRole('row', { name: /^L3\s/ });
  fireEvent.click(within(grade).getByRole('button', { name: '改价' }));
  const dialog = await screen.findByRole('dialog');
  fireEvent.change(within(dialog).getByLabelText('日成本'), { target: { value: '520' } });
  fireEvent.click(within(dialog).getByRole('button', { name: '确认改价' }));
  await within(dialog).findByText('价格已变更');
  expect(within(dialog).getByRole('button', { name: /确认改价/ })).toBeDisabled();
  fireEvent.click(within(dialog).getByRole('button', { name: /刷\s*新/ }));
  await waitFor(() => expect(get).toHaveBeenCalledTimes(2));
});

it('changes the selected month while preserving the inherited price month', async () => {
  get.mockImplementation(async (_path: string, options: { params: { query: { month?: string } } }) => ({
    data: { ...apiPage, month: options.params.query.month ?? apiPage.month }, response: new Response(),
  }));
  mount();
  await screen.findByRole('row', { name: /^L3\s/ });
  const monthInput = screen.getByLabelText('适用月份');
  await waitFor(() => expect(monthInput).toHaveValue('2026-12'));
  fillDateInput(monthInput, '2027-02');
  await waitFor(() => expect(get).toHaveBeenCalledWith(endpoint, expect.objectContaining({ params: { query: { month: '2027-02' } } })));
  const row = await screen.findByRole('row', { name: /^L3\s/ });
  expect(within(row).getByText('2026-12')).toBeVisible();
  fireEvent.click(within(row).getByRole('button', { name: '改价' }));
  expect(await screen.findByRole('dialog', { name: /L3.*2027-02/ })).toBeInTheDocument();
});

it('formats hourly rates uniformly to two decimals while exposing exact values in hover tooltips (UI-C05)', async () => {
  get.mockResolvedValue({
    data: {
      month: '2026-12',
      can_edit: false,
      items: [
        { label: 'L0', daily_rate: '363.47', hourly_rate: '45.43375', effective_month: '2026-12', version: 'v1' },
        { label: 'L3', daily_rate: '517.50', hourly_rate: '64.6875', effective_month: '2026-12', version: 'v2' },
        { label: 'L8', daily_rate: '802.56', hourly_rate: '100.32', effective_month: '2026-12', version: 'v3' },
        { label: 'PM', daily_rate: null, hourly_rate: null, effective_month: null, version: 'v4' },
      ],
    },
    response: new Response(),
  });
  mount();
  const l0Display = await screen.findByText('45.43');
  const l3Display = screen.getByText('64.69');
  expect(screen.getByText('100.32')).toBeVisible();
  expect(screen.queryByText('45.43375')).not.toBeInTheDocument();
  expect(screen.queryByText('64.6875')).not.toBeInTheDocument();
  expect(screen.getAllByText('待补价')).toHaveLength(2);

  fireEvent.mouseOver(l0Display);
  expect(await screen.findByText('精确小时成本：45.43375 元/小时')).toBeInTheDocument();
  fireEvent.mouseOut(l0Display);

  fireEvent.mouseOver(l3Display);
  expect(await screen.findByText('精确小时成本：64.6875 元/小时')).toBeInTheDocument();
});
