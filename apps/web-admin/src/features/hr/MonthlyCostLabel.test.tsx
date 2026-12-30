import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { ConfigProvider } from 'antd';
import { beforeEach, expect, it, vi } from 'vitest';
import { FUNCTIONAL_OVERRIDE_WARNING, MonthlyCostLabel } from './MonthlyCostLabel';

const { get, put } = vi.hoisted(() => ({ get: vi.fn(), put: vi.fn() }));
vi.mock('../../shared/api/client', () => ({ erpApi: { GET: get, PUT: put } }));

const record = { month: '2026-12-01', label: '', version: 2, delivery_line: '方言交付线', pending: true, source: 'FEISHU' as const };
beforeEach(() => {
  get.mockReset();
  put.mockReset();
});

it('edits a pending monthly label using the version displayed to the operator and required reason', async () => {
  const reload = vi.fn();
  put.mockResolvedValue({ data: { ...record, label: 'QA', pending: false, version: 3 }, response: new Response() });
  render(<MonthlyCostLabel personId={8} record={record} options={['QA', 'L3']} editable reload={reload} deny={vi.fn()} />);
  fireEvent.click(screen.getByRole('button', { name: '补填' }));
  fireEvent.mouseDown(screen.getByRole('combobox', { name: '选择成本标签' }));
  fireEvent.click(await screen.findByRole('option', { name: 'QA' }));
  const reason = screen.getByRole('textbox', { name: '纠错原因' });
  fireEvent.change(reason, { target: { value: '  过短  ' } });
  expect(screen.getByRole('button', { name: /保\s*存/ })).toBeDisabled();
  fireEvent.change(reason, { target: { value: '  补填质检组长标签  ' } });
  fireEvent.click(screen.getByRole('button', { name: /保\s*存/ }));
  await waitFor(() => expect(reload).toHaveBeenCalledOnce());
  expect(put).toHaveBeenCalledWith('/api/v1/hr/people/{person_id}/monthly-cost-label', {
    params: { path: { person_id: 8 } },
    body: { month: '2026-12-01', expected_version: 2, label: 'QA', reason: '补填质检组长标签' },
  });
});

it('shows the saved value without offering a write outside the maintenance scope', () => {
  render(<MonthlyCostLabel personId={8} record={{ ...record, label: 'QA', pending: false }} options={[]} editable={false} reload={vi.fn()} deny={vi.fn()} />);
  expect(screen.getByText('QA')).toBeVisible();
  expect(screen.queryByRole('button')).toBeNull();
});

it.each([
  ['补填', 'EXEMPT', '', 'L0'],
  ['纠错', 'MANUAL', 'L0', 'L1'],
] as const)('confirms a functional %s and keeps the editor on cancel', async (action, status, label, next) => {
  const reload = vi.fn();
  const current = { ...record, label, status, pending: false, delivery_line: '', requires_functional_confirmation: true };
  put.mockResolvedValue({ data: { ...current, label: next, version: 3 }, response: new Response() });
  render(
    <ConfigProvider theme={{ token: { motion: false } }}>
      <MonthlyCostLabel personId={8} personName="李明" record={current} options={['L0', 'L1']} editable reload={reload} deny={vi.fn()} />
    </ConfigProvider>,
  );
  fireEvent.click(screen.getByRole('button', { name: action }));
  fireEvent.mouseDown(screen.getByRole('combobox', { name: '选择成本标签' }));
  fireEvent.click(await screen.findByRole('option', { name: next }));
  fireEvent.change(screen.getByLabelText('纠错原因'), { target: { value: '追溯历史交付错账' } });
  const save = screen.getByRole('button', { name: /保\s*存/ });
  fireEvent.click(save);
  const modal = await screen.findByRole('dialog');
  expect(modal).toHaveTextContent(`李明 2026-12 的成本级别将从「${label || '无'}」调整为「${next}」`);
  fireEvent.click(within(modal).getByRole('button', { name: /取\s*消/ }));
  await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull());
  expect(put).not.toHaveBeenCalled();
  expect(reload).not.toHaveBeenCalled();
  expect(screen.getByLabelText('纠错原因')).toHaveValue('追溯历史交付错账');
  fireEvent.click(save);
  fireEvent.click(within(await screen.findByRole('dialog')).getByRole('button', { name: '确认例外维护' }));
  await waitFor(() => expect(reload).toHaveBeenCalledOnce());
  expect(put).toHaveBeenCalledOnce();
  expect(put.mock.calls[0][1].body).toMatchObject({ label: next, confirm_functional_override: true });
});

it('requires explicit confirmation for an override when the selected month is functional', async () => {
  get.mockResolvedValue({
    data: { ...record, month: '2027-02-01', label: 'L3', version: 9, requires_functional_confirmation: true },
    response: new Response(),
  });
  put.mockResolvedValue({ data: { ...record, month: '2027-02-01', label: 'QA', version: 10 }, response: new Response() });
  render(<MonthlyCostLabel personId={8} record={record} options={['QA', 'L3']} editable reload={vi.fn()} deny={vi.fn()} />);
  fireEvent.click(screen.getByRole('button', { name: '补填' }));
  const monthInput = screen.getByLabelText('生效月份');
  fireEvent.mouseDown(monthInput);
  fireEvent.change(monthInput, { target: { value: '2027-02' } });
  fireEvent.keyDown(monthInput, { key: 'Enter', code: 'Enter' });
  fireEvent.blur(monthInput);
  await waitFor(() => expect(get).toHaveBeenCalledWith('/api/v1/hr/people/{person_id}/monthly-cost-label',
    expect.objectContaining({ params: { path: { person_id: 8 }, query: { month: '2027-02-01' } } })));
  fireEvent.mouseDown(screen.getByRole('combobox', { name: '选择成本标签' }));
  fireEvent.click(await screen.findByRole('option', { name: 'QA' }));
  fireEvent.change(screen.getByRole('textbox', { name: '纠错原因' }), { target: { value: '追溯历史交付错账' } });
  fireEvent.click(screen.getByRole('button', { name: /保\s*存/ }));
  const modal = await screen.findByRole('dialog');
  expect(within(modal).getByText(FUNCTIONAL_OVERRIDE_WARNING)).toBeInTheDocument();
  expect(put).not.toHaveBeenCalled();
  fireEvent.click(within(modal).getByRole('button', { name: '确认例外维护' }));
  await waitFor(() => expect(put).toHaveBeenCalledWith('/api/v1/hr/people/{person_id}/monthly-cost-label', {
    params: { path: { person_id: 8 } },
    body: { month: '2027-02-01', expected_version: 9, label: 'QA', reason: '追溯历史交付错账', confirm_functional_override: true },
  }));
});

it('requires strong confirmation modal on 409 functional staff override and resubmits with confirm_functional_override=true', async () => {
  const reload = vi.fn();
  put
    .mockResolvedValueOnce({
      error: { detail: FUNCTIONAL_OVERRIDE_WARNING },
      response: new Response(null, { status: 409 }),
    })
    .mockResolvedValueOnce({
      data: { ...record, label: 'L3', pending: false, version: 3 },
      response: new Response(),
    });
  render(<MonthlyCostLabel personId={8} record={record} options={['QA', 'L3']} editable reload={reload} deny={vi.fn()} />);
  fireEvent.click(screen.getByRole('button', { name: '补填' }));
  fireEvent.mouseDown(screen.getByRole('combobox', { name: '选择成本标签' }));
  fireEvent.click(await screen.findByRole('option', { name: 'L3' }));
  fireEvent.change(screen.getByLabelText('纠错原因'), { target: { value: '历史交付错账追溯例外补录' } });
  fireEvent.click(screen.getByRole('button', { name: /保\s*存/ }));
  const modal = await screen.findByRole('dialog');
  expect(within(modal).getByText(FUNCTIONAL_OVERRIDE_WARNING)).toBeInTheDocument();
  fireEvent.click(within(modal).getByRole('button', { name: '确认例外维护' }));
  await waitFor(() => expect(reload).toHaveBeenCalledOnce());
  expect(put).toHaveBeenLastCalledWith('/api/v1/hr/people/{person_id}/monthly-cost-label', {
    params: { path: { person_id: 8 } },
    body: {
      month: '2026-12-01',
      expected_version: 2,
      label: 'L3',
      reason: '历史交付错账追溯例外补录',
      confirm_functional_override: true,
    },
  });
});

it('opens the masked person cost grade change timeline drawer when showTimeline is enabled', async () => {
  get.mockResolvedValue({
    data: {
      person_id: 8,
      person_name: '张三',
      employee_no: 'MCE008',
      total: 1,
      page: 1,
      limit: 20,
      items: [
        {
          id: 11,
          effective_month: '2027-01',
          before_label: '',
          before_status: 'EXEMPT',
          after_label: 'L2',
          after_status: 'AUTO_STANDARD',
          source_mode: 'TRANSFER_INTO_DELIVERY',
          source_mode_label: '职能转入交付定级',
          trigger_ref: '调岗审批 #A-1',
          reason: '转入交付中心',
          actor_name: '系统',
          is_system: true,
          specialist_m_nonzero: false,
          location_conflict: false,
          created_at: '2027-01-05T02:00:00Z',
        },
      ],
    },
    response: new Response(),
  });
  render(
    <MonthlyCostLabel
      personId={8}
      personName="张三"
      record={{ ...record, label: 'L2', pending: false }}
      options={['L2']}
      editable={false}
      showTimeline
      reload={vi.fn()}
      deny={vi.fn()}
    />,
  );
  fireEvent.click(screen.getByRole('button', { name: '查看变更时间轴' }));
  expect(await screen.findByText('职能转入交付定级')).toBeVisible();
  expect(screen.getByText('无（职能豁免）')).toBeVisible();
  expect(screen.getByText('调岗审批 #A-1')).toBeVisible();
});

it('renders backend LabelStatus enum values EXEMPT and CANCELLED accurately', () => {
  const { rerender } = render(
    <MonthlyCostLabel
      personId={8}
      record={{ ...record, label: '', pending: false, status: 'EXEMPT' }}
      options={[]}
      editable={false}
      reload={vi.fn()}
      deny={vi.fn()}
    />,
  );
  expect(screen.getByText('无（职能豁免）')).toBeVisible();
  rerender(
    <MonthlyCostLabel
      personId={8}
      record={{ ...record, label: '', pending: false, status: 'CANCELLED' }}
      options={[]}
      editable={false}
      reload={vi.fn()}
      deny={vi.fn()}
    />,
  );
  expect(screen.getByText('已取消（转出至职能）')).toBeVisible();
});
