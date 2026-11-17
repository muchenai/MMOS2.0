import { createRoot } from 'react-dom/client';
import { AppProviders } from '../../app/AppProviders';
import { OrganizationPage } from '../../features/projects/OrganizationPage';
import { EMPTY_CAPABILITIES } from '../../features/projects/permissions';

// 只用于浏览器验收：请求由Playwright提供合成响应，没有生产登录入口。
const actions = ['view_departments', 'view_positions', 'create_department', 'edit_department', 'reparent_department', 'set_department_status', 'delete_department', 'create_position', 'edit_position', 'set_position_status', 'delete_position', 'view_work_locations'];
const capabilities = { ...EMPTY_CAPABILITIES, permissions_mode: 'GRANULAR' as const, operations: Object.fromEntries(actions.map(action => [`organization.${action}`, true])) };
createRoot(document.getElementById('root')!).render(<AppProviders><OrganizationPage capabilities={capabilities} /></AppProviders>);
