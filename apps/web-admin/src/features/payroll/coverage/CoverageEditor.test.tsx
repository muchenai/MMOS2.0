import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { expect, it, vi } from 'vitest';
import { CoverageEditor } from './CoverageEditor';
import { coverageApi, type PersonRow } from './coverageApi';

it.each([false, true])('核实基数不覆盖旧备注，明确清空仍可保存（清空：%s）', async (clear) => {
  const row: PersonRow = {
    id: 4, person_id: 9, entity_id: 1, entity_name: '合成主体', state: 'ACTIVE', version: 2,
    created_at: '2026-12-01T10:00:00Z', city: '合成城市', employee_no: 'SYN-09', name: '合成甲',
    company_name: '', department: '', position: '', document_tail: '', employment_status: '',
    employment_type: '', entity_enabled: true, workflow_state: '', work_no: '', location: '',
    start_month: null, stop_month: null, effective_on: null, account_tail: '0001',
    base: '1000.00', personal_rate: '5', employer_rate: '5', note: '异地代缴',
  };
  const request = vi.spyOn(coverageApi, 'profile').mockResolvedValue({ id: 12, object_id: 4, version: 3, count: 1, status: 'ACTIVE' });
  try {
    render(<CoverageEditor target={{ mode: 'profile', row }} kind="FUND" month="2026-12" entities={[]} close={vi.fn()} done={vi.fn()} denied={vi.fn()} />);
    const note = screen.getByLabelText('异地／代缴说明');
    expect(note).toHaveValue('异地代缴');
    fireEvent.change(screen.getByLabelText('完整缴存账号（加密保存）'), { target: { value: '00000001' } });
    fireEvent.change(screen.getByLabelText('缴存基数（元）'), { target: { value: '1200.00' } });
    if (clear) fireEvent.change(note, { target: { value: '' } });
    fireEvent.click(screen.getByRole('button', { name: /确\s*认/ }));
    await waitFor(() => expect(request).toHaveBeenCalledTimes(1));
    const [, payload] = request.mock.calls[0];
    expect(payload.base).toBe('1200.00');
    if (clear) expect(payload.note).toBe(''); else expect(payload).not.toHaveProperty('note');
  } finally {
    request.mockRestore();
  }
});

it('责任险手工账单按下方明细实时自动汇总缴费与退费合计', async () => {
  const spyOpts = vi.spyOn(coverageApi, 'personOptions').mockResolvedValue({
    items: [{ person_id: 1, name: '实习甲', employee_no: 'INT-01' }],
  });
  try {
    render(
      <CoverageEditor
        target={{ mode: 'bill' }}
        kind="LIABILITY"
        month="2026-12"
        entities={[{ id: 1, name: '沐晨' }]}
        close={vi.fn()}
        done={vi.fn()}
        denied={vi.fn()}
      />,
    );
    fireEvent.change(screen.getByLabelText('缴费（元）'), { target: { value: '35.50' } });
    fireEvent.change(screen.getByLabelText('退费（元）'), { target: { value: '5.25' } });
    await waitFor(() => expect(screen.getByLabelText('账单缴费合计（元）')).toHaveValue('35.50'));
    expect(screen.getByLabelText('账单退费合计（元）')).toHaveValue('5.25');
  } finally {
    spyOpts.mockRestore();
  }
});

it('配置办理规则隐藏内部主体编码并提供证件号脱敏默认值', () => {
  render(
    <CoverageEditor
      target={{ mode: 'config' }}
      kind="FUND"
      month="2026-12"
      entities={[{ id: 1, name: '沐晨' }]}
      allEntities={[{ id: 1, name: '沐晨' }]}
      companies={[{ id: 2, name: '沐晨信息' }]}
      close={vi.fn()}
      done={vi.fn()}
      denied={vi.fn()}
    />,
  );
  expect(screen.queryByText(/来源主体键/)).not.toBeInTheDocument();
  expect(screen.queryByText(/payroll:1/)).not.toBeInTheDocument();
  expect(screen.getByText('导出名单证件号脱敏设置')).toBeInTheDocument();
  expect(screen.getByText('默认仅导出证件尾号后 4 位（推荐）')).toBeInTheDocument();
});

it('责任险配置选择按日历天折算时展示退保起算日并随规则一起提交', async () => {
  const spyCfg = vi.spyOn(coverageApi, 'config').mockResolvedValue({
    id: 1, object_id: 1, version: 1, count: 1, status: 'SAVED',
  });
  try {
    render(
      <CoverageEditor
        target={{ mode: 'config' }}
        kind="LIABILITY"
        month="2026-12"
        entities={[{ id: 1, name: '沐晨' }]}
        allEntities={[{ id: 1, name: '沐晨' }]}
        companies={[{ id: 2, name: '沐晨信息' }]}
        ruleConfig={{ source_ref: '2026规则', opt_in_person_ids: [9], variance_threshold: '50.00' }}
        close={vi.fn()}
        done={vi.fn()}
        denied={vi.fn()}
      />,
    );
    fireEvent.mouseDown(screen.getByLabelText('退费模式'));
    fireEvent.click(await screen.findByText('按日历天折算', { selector: '.ant-select-item-option-content' }));
    expect(await screen.findByLabelText('退保折算起算日')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: /确\s*认/ }));
    await waitFor(() => expect(spyCfg).toHaveBeenCalledTimes(1));
    const [, body] = spyCfg.mock.calls[0];
    expect(body).toMatchObject({
      kind: 'LIABILITY',
      billing_mode: 'FIXED',
      refund_mode: 'CALENDAR_PRORATA',
      refund_starts: 'DAY_AFTER_STOP',
      opt_in_person_ids: [9],
      variance_threshold: '50.00',
    });
  } finally {
    spyCfg.mockRestore();
  }
});
