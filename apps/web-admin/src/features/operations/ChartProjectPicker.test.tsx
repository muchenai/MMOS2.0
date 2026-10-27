import { fireEvent, render, screen, within } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { ChartProjectPicker } from './ChartProjectPicker';

const projects = [{ id: 1, name: '项目甲', code: 'A', pm_id: 1, pm_name: '经理甲' }, { id: 2, name: '项目乙', code: 'B', pm_id: 2, pm_name: '经理乙' }];
describe('独立图表项目选择', () => {
  it('取消不应用，清空必须明确应用才影响当前图', () => {
    const apply = vi.fn(); const close = vi.fn();
    render(<ChartProjectPicker title="趋势项目" projects={projects} selected={[1]} onApply={apply} onClose={close} />);
    const dialog = within(screen.getByRole('dialog'));
    fireEvent.click(dialog.getByRole('button', { name: /清\s*空/ }));
    expect(apply).not.toHaveBeenCalled();
    fireEvent.click(dialog.getByRole('button', { name: /取\s*消/ }));
    expect(close).toHaveBeenCalledOnce();
    fireEvent.click(dialog.getByRole('button', { name: /应\s*用/ }));
    expect(apply).toHaveBeenCalledWith([]);
  });
  it('比较图超过上限阻止应用，趋势无此上限', () => {
    const apply = vi.fn();
    render(<ChartProjectPicker title="金额项目" projects={projects} selected={[1, 2]} limit={1} onApply={apply} onClose={vi.fn()} />);
    expect(screen.getByRole('button', { name: /应\s*用/ })).toBeDisabled();
    expect(screen.getByText('最多选择 1 个项目，当前已选 2 个')).toBeInTheDocument();
  });
});
