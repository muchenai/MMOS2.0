import { expect, it } from 'vitest';
import { buildNavigation } from '../../app/navigation';
import { activeNavigationKey } from '../../app/router';
import { EMPTY_CAPABILITIES } from '../projects/permissions';
import { canViewSettlements } from './access';
it('gives HR a module-only menu and denies PMO finance access', () => {
  const hr = { ...EMPTY_CAPABILITIES, operations: { 'annotation.view_part_time_settlements_all': true } };
  const menu = buildNavigation({ capabilities: hr, canReadAudit: false });
  const finance = menu.find(item => item.key === 'finance-management');
  expect(finance?.children?.map(item => item.key)).toEqual(['/finance/part-time-settlements']);
  expect(activeNavigationKey('/finance/part-time-settlements/7')).toBe('/finance/part-time-settlements');
  expect(canViewSettlements({ ...EMPTY_CAPABILITIES, manage_all_projects: true })).toBe(false);
});
