import { render, screen } from '@testing-library/react';
import { expect, it, vi } from 'vitest';
import { PersonMoneyComparison } from './PersonMoneyComparison';

vi.mock('../operations/OperatingChart', () => ({
  OperatingChart: ({ option }: { option: { series: { name: string; data: (number | null)[] }[] } }) =>
    <output>{JSON.stringify(option.series.map(({ name, data }) => [name, data]))}</output>,
}));

it.each(['产值', '成本'] as const)('plots signed daily profit and leaves incomplete dates blank from the %s modal', async metric => {
  const row = (id: number, date: string, amount: string | null, employee = 'E1') => ({
    id, date, employee, amount, kind: 'internal', name: '林清', source: {},
  });
  const values = [row(1, '2026-11-19', '0.1'), row(2, '2026-11-19', '0.2'),
    row(3, '2026-11-20', null), row(4, '2026-11-20', '4'), row(5, '2026-11-22', '0.10'), row(6, '2026-11-23', '0')];
  const costs = [row(7, '2026-11-19', '0.2'), row(8, '2026-11-20', '1'), row(9, '2026-11-21', '3.75'),
    row(10, '2026-11-22', '0.30'), row(11, '2026-11-23', '0')];
  const [lines, other] = metric === '产值' ? [values, costs] : [costs, values];
  render(<PersonMoneyComparison lines={lines} metric={metric} loadOther={async () => [...other, row(12, '2026-11-19', '99', 'E2')]} />);
  expect(await screen.findByText(JSON.stringify([
    ['产值', [0.3, null, null, 0.1, 0]], ['成本', [0.2, 1, 3.75, 0.3, 0]],
  ]))).toBeVisible();
  expect(screen.getByText(JSON.stringify([['利润', [0.1, null, null, -0.2, 0]]]))).toBeVisible();
});

it('keeps the value chart when no day has enough data to plot profit', async () => {
  const row = { id: 1, date: '2026-11-19', employee: 'E1', amount: '3', kind: 'internal', name: '林清', source: {} };
  render(<PersonMoneyComparison lines={[row]} metric="产值" loadOther={async () => []} />);
  expect(await screen.findByText('所选期间暂无同日完整的个人产值和成本')).toBeVisible();
  expect(await screen.findByText(JSON.stringify([['产值', [3]], ['成本', [null]]]))).toBeVisible();
});
