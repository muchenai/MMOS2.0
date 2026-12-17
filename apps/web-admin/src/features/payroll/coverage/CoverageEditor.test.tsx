import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { expect, it, vi } from 'vitest';
import { CoverageEditor } from './CoverageEditor';
import { coverageApi, type PersonRow } from './coverageApi';

it.each([false, true])('核实基数不覆盖旧备注，明确清空仍可保存（清空：%s）', async (clear) => {
  const row: PersonRow = { id: 4, person_id: 9, entity_id: 1, entity_name: '合成主体', state: 'ACTIVE', version: 2, created_at: '2026-12-01T10:00:00Z', city: '合成城市', employee_no: 'SYN-09', name: '合成甲', company_name: '', department: '', position: '', document_tail: '', employment_status: '', employment_type: '', entity_enabled: true, workflow_state: '', work_no: '', location: '', start_month: null, stop_month: null, effective_on: null, account_tail: '0001', base: '1000.00', personal_rate: '5', employer_rate: '5', note: '异地代缴' };
  const request = vi.spyOn(coverageApi, 'profile').mockResolvedValue({id: 12, object_id: 4, version: 3, count: 1, status: 'ACTIVE'});
  try {
    render(<CoverageEditor target={{mode: 'profile', row}} kind="FUND" month="2026-12" entities={[]} close={vi.fn()} done={vi.fn()} denied={vi.fn()}/>);
    const note = screen.getByLabelText('异地／代缴说明');
    expect(note).toHaveValue('异地代缴');
    fireEvent.change(screen.getByLabelText('完整缴存账号（加密保存）'), {target: {value: '00000001'}});
    fireEvent.change(screen.getByLabelText('缴存基数（元）'), {target: {value: '1200.00'}});
    if (clear) fireEvent.change(note, {target: {value: ''}});
    fireEvent.click(screen.getByRole('button', {name: /确\s*认/}));
    await waitFor(() => expect(request).toHaveBeenCalledTimes(1));
    const [, payload] = request.mock.calls[0];
    expect(payload.base).toBe('1200.00');
    if (clear) expect(payload.note).toBe(''); else expect(payload).not.toHaveProperty('note');
  } finally { request.mockRestore(); }
});
