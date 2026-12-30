import { fireEvent, render, screen, within } from '@testing-library/react';
import { expect, it, vi } from 'vitest';
import { AppProviders } from '../../app/AppProviders';
import { RolePermissionPicker } from './RolePermissionPicker';
import type { State } from './api';
import { catalogPermission, menuPagesFixture } from '../../test/permissionCatalogFixtures';
import { MenuPagesContext } from './permissionLocator';

const permissions: State['catalog'] = [
  catalogPermission({ code: 'annotation.view_project', name: '查看项目', object: 'project', action: 'view', scope_description: "按业务归属限定范围", supported_scopes: ['self','all'], page_key: 'projects' }),
  catalogPermission({ code: 'hr.manage_people', name: '维护人员', object: 'person', action: 'manage', scope_description: "按业务归属限定范围", page_key: 'people' }),
  catalogPermission({ code: 'old', name: '历史权限', object: 'old', action: 'view', scope_description: "按业务归属限定范围", deprecated: true, integration_status: 'historical' }),
];
const located: State['catalog'] = [
  catalogPermission({ code: 'annotation.view_bank_accounts', name: '查看银行账户', object: 'bank_accounts', action: 'view', page_key: 'banking', kind: 'entry', kind_label: '页面入口' }),
  catalogPermission({ code: 'annotation.reconcile_bank_accounts', name: '核对银行余额', object: 'bank_accounts', action: 'reconcile', page_key: 'banking' }),
  catalogPermission({ code: 'annotation.view_application', name: '查看申请', object: 'application', action: 'view', page_key: 'applications' }),
  ...permissions.slice(0, 2),
];
const openPicker = (rows: State['catalog']) => {
  render(<AppProviders><MenuPagesContext.Provider value={menuPagesFixture}><RolePermissionPicker permissions={rows} selectedCodes={[]} onChange={vi.fn()} /></MenuPagesContext.Provider></AppProviders>);
  fireEvent.click(screen.getByRole('button',{name:'添加权限'}));
  return screen.getByRole('dialog',{name:'添加角色权限'});
};
it('filters by menu section and page and shows where each permission lives', () => {
  const dialog = openPicker(located);
  const nav = within(within(dialog).getByRole('navigation',{name:'菜单位置'}));
  // antd spaces out two-character button labels ("全 部"), so compare without whitespace.
  expect(nav.getAllByRole('button').map(button => button.textContent?.replace(/\s/g, ''))).toEqual(['全部','项目中心','人事管理','财务']);
  fireEvent.click(nav.getByRole('button',{name:'项目中心'}));
  expect(nav.getByRole('button',{name:'项目管理 › 立项申请'})).toBeInTheDocument();
  fireEvent.click(nav.getByRole('button',{name:'项目管理 › 立项申请'}));
  expect(within(dialog).getByRole('checkbox',{name:'查看申请'})).toBeInTheDocument();
  expect(within(dialog).queryByRole('checkbox',{name:'查看项目'})).not.toBeInTheDocument();
  fireEvent.click(nav.getByRole('button',{name:'财务'}));
  expect(within(dialog).getByRole('checkbox',{name:'查看银行账户'})).toBeInTheDocument();
  expect(within(dialog).getAllByText('财务 › 银行管理').length).toBeGreaterThan(0);
});
it('requires every search keyword and matches the menu path', () => {
  const dialog = openPicker(located);
  fireEvent.change(within(dialog).getByRole('searchbox'),{target:{value:'银行管理 余额'}});
  expect(within(dialog).getByRole('checkbox',{name:'核对银行余额'})).toBeInTheDocument();
  expect(within(dialog).queryByRole('checkbox',{name:'查看银行账户'})).not.toBeInTheDocument();
  expect(within(dialog).queryByRole('checkbox',{name:'查看申请'})).not.toBeInTheDocument();
});
it('keeps selections across search and commits only on explicit confirmation', () => {
  const change=vi.fn();
  render(<AppProviders><RolePermissionPicker permissions={permissions} selectedCodes={[]} onChange={change} /></AppProviders>);
  fireEvent.click(screen.getByRole('button',{name:'添加权限'}));
  const dialog=screen.getByRole('dialog',{name:'添加角色权限'});
  fireEvent.click(within(dialog).getByRole('checkbox',{name:'查看项目'}));
  fireEvent.change(within(dialog).getByRole('searchbox'),{target:{value:'维护人员'}});
  fireEvent.click(within(dialog).getByRole('checkbox',{name:'维护人员'}));
  expect(change).not.toHaveBeenCalled();
  fireEvent.click(within(dialog).getByRole('button',{name:'加入待保存配置'}));
  expect(change).toHaveBeenCalledWith(['annotation.view_project','hr.manage_people']);
});
it('hides deprecated permissions and cancel cannot grant permissions', () => {
  const change=vi.fn();
  render(<AppProviders><RolePermissionPicker permissions={permissions} selectedCodes={[]} onChange={change} /></AppProviders>);
  fireEvent.click(screen.getByRole('button',{name:'添加权限'}));
  expect(screen.queryByRole('checkbox',{name:'历史权限'})).not.toBeInTheDocument();
  expect(screen.queryByText('历史权限 · 只读')).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole('checkbox',{name:'查看项目'}));
  fireEvent.click(screen.getByRole('button',{name:'取消'}));
  expect(change).not.toHaveBeenCalled();
});

it('excludes the retired payroll export from code search and select all in a new role', () => {
  const change = vi.fn();
  const retired = catalogPermission({
    code: 'payroll.export_salary_settlement', name: '旧版发薪与报税文件（历史权限）',
    object: 'payslip_desk', action: 'settlement_export', deprecated: true,
  });
  const bank = catalogPermission({
    code: 'payroll.export_salary_bank', name: '按发薪主体导出四列发薪表',
    object: 'payslip_desk', action: 'bank_export',
  });
  render(<AppProviders><RolePermissionPicker permissions={[retired, bank]} selectedCodes={[]} onChange={change} /></AppProviders>);
  fireEvent.click(screen.getByRole('button', { name: '添加权限' }));
  const dialog = within(screen.getByRole('dialog', { name: '添加角色权限' }));
  fireEvent.change(dialog.getByRole('searchbox'), { target: { value: retired.code } });
  expect(dialog.queryByRole('checkbox', { name: retired.name })).not.toBeInTheDocument();
  fireEvent.click(dialog.getByRole('button', { name: '一键全选全部权限' }));
  fireEvent.click(dialog.getByRole('button', { name: '加入待保存配置' }));
  expect(change).toHaveBeenCalledWith([bank.code]);
});

it('prevents selecting pending permissions while preserving an existing pending selection', () => {
  const change=vi.fn();
  const pending={...permissions[1],integration_status:'pending'};
  render(<AppProviders><RolePermissionPicker permissions={[permissions[0],pending]} selectedCodes={[pending.code]} onChange={change} /></AppProviders>);
  fireEvent.click(screen.getByRole('button',{name:'添加权限'}));
  expect(screen.getByRole('checkbox',{name:pending.name})).toBeChecked();
  expect(screen.getByRole('checkbox',{name:pending.name})).toBeDisabled();
  fireEvent.click(screen.getByRole('checkbox',{name:'选择当前筛选结果'}));
  fireEvent.click(screen.getByRole('button',{name:'加入待保存配置'}));
  expect(change).toHaveBeenCalledWith([pending.code,permissions[0].code]);
});

it('supports one-click select all for finance-only filters and across the full catalog while preserving read-only codes', () => {
  const change = vi.fn();
  const financeRows: State['catalog'] = [
    catalogPermission({ code: 'iam.fin_bank_account_view', name: '银行账户 · 账号 · 完整查看', module: 'iam', object: 'bank', action: 'view', page_key: 'banking', finance_resource: 'bank', finance_resource_label: '银行账户', finance_field: 'account', finance_field_name: '账号', finance_action: 'view', finance_action_label: '完整查看' }),
    catalogPermission({ code: 'iam.fin_bank_account_edit', name: '银行账户 · 账号 · 修改', module: 'iam', object: 'bank', action: 'edit', page_key: 'banking', finance_resource: 'bank', finance_resource_label: '银行账户', finance_field: 'account', finance_field_name: '账号', finance_action: 'edit', finance_action_label: '修改' }),
  ];
  const allRows = [...permissions, ...financeRows];
  render(<AppProviders><MenuPagesContext.Provider value={menuPagesFixture}><RolePermissionPicker permissions={allRows} selectedCodes={['old']} onChange={change} /></MenuPagesContext.Provider></AppProviders>);
  fireEvent.click(screen.getByRole('button', { name: '添加权限' }));
  const dialog = within(screen.getByRole('dialog', { name: '添加角色权限' }));
  expect(dialog.queryByRole('checkbox', { name: '历史权限' })).not.toBeInTheDocument();
  fireEvent.click(within(dialog.getByRole('navigation', { name: '菜单位置' })).getByRole('button', { name: '财务' }));
  // Only finance rows match, so no standard table renders; top select-all still selects every finance permission.
  fireEvent.click(dialog.getByRole('checkbox', { name: '选择当前筛选结果' }));
  expect(dialog.getByText('已选择 2 项（另保留 1 项历史权限）')).toBeInTheDocument();
  // One-click select all across the entire catalog works even while filtered.
  fireEvent.click(dialog.getByRole('button', { name: '一键全选全部权限' }));
  expect(dialog.getByText('已选择 4 项（另保留 1 项历史权限）')).toBeInTheDocument();
  // Clearing removes only grantable permissions and preserves the read-only historical permission.
  fireEvent.click(dialog.getByRole('button', { name: '清空已选' }));
  expect(dialog.getByText('已选择 0 项（另保留 1 项历史权限）')).toBeInTheDocument();
  fireEvent.click(dialog.getByRole('button', { name: '一键全选全部权限' }));
  fireEvent.click(dialog.getByRole('button', { name: '加入待保存配置' }));
  expect(change).toHaveBeenCalledWith(['old', 'annotation.view_project', 'hr.manage_people', 'iam.fin_bank_account_view', 'iam.fin_bank_account_edit']);
});
