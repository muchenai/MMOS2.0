import { expect, it } from 'vitest';
import { operatingAmount } from './amountDisplay';

it('保留大金额精度、缺失和零值，展示时才舍入', () => {
  expect(operatingAmount('999999999999999999.995')).toBe('1,000,000,000,000,000,000.00');
  expect(operatingAmount('-1.235')).toBe('-1.24');
  expect(operatingAmount('0')).toBe('0.00');
  expect(operatingAmount(null)).toBe('—');
});
