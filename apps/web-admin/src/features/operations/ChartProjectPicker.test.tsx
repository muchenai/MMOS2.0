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
  it('按所选期间展示和搜索历任经理，区分空名单与旧版响应', () => {
    const candidates = [
      { ...projects[0], managers: [{ id: 8, name: '前任经理' }, { id: 9, name: '继任经理' }] },
      { ...projects[1], managers: [] },
      { id: 3, name: '项目丙', code: 'C', pm_id: 3, pm_name: '经理丙' },
    ];
    render(<ChartProjectPicker title="趋势项目" projects={candidates} selected={[]} onApply={vi.fn()} onClose={vi.fn()} />);
    expect(screen.getByRole('checkbox', { name: /项目甲.*前任经理、继任经理/ })).toBeInTheDocument();
    expect(screen.getByRole('checkbox', { name: /项目乙.*未指定经理/ })).toBeInTheDocument();
    expect(screen.getByRole('checkbox', { name: /项目丙.*经理丙/ })).toBeInTheDocument();
    const search = screen.getByLabelText('搜索图表项目');
    fireEvent.change(search, { target: { value: '前任经理' } });
    expect(screen.getAllByRole('checkbox')).toHaveLength(1);
    expect(screen.getByRole('checkbox', { name: /项目甲/ })).toBeInTheDocument();
    fireEvent.change(search, { target: { value: '经理乙' } });
    expect(screen.queryByRole('checkbox')).not.toBeInTheDocument();
    expect(screen.getByText('没有匹配的项目')).toBeInTheDocument();
  });
  it('比较图超过上限阻止应用，趋势无此上限', () => {
    const apply = vi.fn();
    render(<ChartProjectPicker title="金额项目" projects={projects} selected={[1, 2]} limit={1} onApply={apply} onClose={vi.fn()} />);
    expect(screen.getByRole('button', { name: /应\s*用/ })).toBeDisabled();
    expect(screen.getByText('最多选择 1 个项目，当前已选 2 个')).toBeInTheDocument();
  });
});
