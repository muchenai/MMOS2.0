import { fireEvent, render, screen, within } from '@testing-library/react';
import { expect, it, vi } from 'vitest';
import { AppProviders } from '../../app/AppProviders';
import { RolePermissionPicker } from './RolePermissionPicker';
import type { State } from './api';

const permissions: State['catalog'] = [
  { code: 'annotation.view_project', name: '查看项目', module: 'annotation', object: 'project', action: 'view', scope_description: "按业务归属限定范围", supported_scopes: ['self','all'], deprecated: false, integration_status: 'integrated' },
  { code: 'hr.manage_people', name: '维护人员', module: 'hr', object: 'person', action: 'manage', scope_description: "按业务归属限定范围", supported_scopes: ['all'], deprecated: false, integration_status: 'integrated' },
  { code: 'old', name: '历史权限', module: 'iam', object: 'old', action: 'view', scope_description: "按业务归属限定范围", supported_scopes: ['all'], deprecated: true, integration_status: 'historical' },
];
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
it('cancel and deprecated controls cannot grant permissions', () => {
  const change=vi.fn();
  render(<AppProviders><RolePermissionPicker permissions={permissions} selectedCodes={[]} onChange={change} /></AppProviders>);
  fireEvent.click(screen.getByRole('button',{name:'添加权限'}));
  expect(screen.getByRole('checkbox',{name:'历史权限'})).toBeDisabled();
  fireEvent.click(screen.getByRole('checkbox',{name:'查看项目'}));
  fireEvent.click(screen.getByRole('button',{name:'取消'}));
  expect(change).not.toHaveBeenCalled();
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
