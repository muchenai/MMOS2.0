// Isolated UI test only. No production login, sessions or source integration.
import { Alert } from 'antd';
import { erpApi } from '../../shared/api/client';
import type { Schema } from '../../features/projects/api';
import { createRoot } from 'react-dom/client';
import { AppProviders } from '../../app/AppProviders';
import { EMPTY_CAPABILITIES } from '../../features/projects/permissions';
import { WorkLocationsPage } from '../../features/work-locations/WorkLocationsPage';
// 仅开发服务器中的显式预览参数启用；不建立Session、不访问后端数据库。
const preview = import.meta.env.DEV && new URLSearchParams(location.search).get('preview') === '1';
if (preview) {
  type Row = Schema['WorkLocationOut'];
  const rows: Row[] = [{ id: 1, code: 'DEMO-001', name: '演示地点（线上）', address: '演示数据', status: 'IN_USE', validity_mode: 'ALWAYS_ENABLED', valid_from: null, valid_until: null, version: 1, selectable: true, source_code: '', source_changed_location: '' }];
  const requests = new Map<string, { body: string; row: Row }>();
  erpApi.use({
    async onRequest({ request }) {
      const url = new URL(request.url);
      const base = '/api/v1/organization/work-locations';
      const reply = (body: unknown, status = 200) => Response.json(body, { status });
      // 预览中所有业务请求在浏览器内终止，未支持的请求也不会发往服务器。
      if (url.pathname !== base && !url.pathname.startsWith(base + '/')) return reply({ detail: '演示页不接入该接口' }, 503);
      const businessDay = new Intl.DateTimeFormat('sv-SE', { timeZone: 'Asia/Shanghai' }).format(new Date());
      if (request.method === 'GET' && url.pathname === base) {
        return reply({ items: rows.map(row => ({ ...row, selectable: row.status === 'IN_USE' && (row.validity_mode === 'ALWAYS_ENABLED' || row.validity_mode === 'DATE_RANGE' && !!row.valid_from && !!row.valid_until && row.valid_from <= businessDay && businessDay <= row.valid_until) })), business_day: businessDay });
      }
      if (request.method === 'DELETE') {
        const id = Number(url.pathname.slice(base.length + 1));
        const row = rows.find(item => item.id === id);
        if (!row) return reply({ detail: '演示地点不存在' }, 404);
        const body = await request.clone().json() as { expected_version: number };
        if (body.expected_version !== row.version) return reply({ detail: '地点已更新，请重新加载后编辑' }, 409);
        rows.splice(rows.indexOf(row), 1);
        return reply({ deleted: true });
      }
      if (!['POST', 'PUT'].includes(request.method)) return reply({ detail: '演示页不支持该操作' }, 405);
      const body = await request.clone().json() as Schema['WorkLocationCreate'] & { expected_version?: number };
      const name = body.name?.trim();
      if (!name || !['IN_USE', 'PREPARING', 'ABANDONED'].includes(body.status) || !['DATE_RANGE', 'ALWAYS_ENABLED', 'ALWAYS_DISABLED'].includes(body.validity_mode)) return reply({ detail: '请检查名称、状态和有效性模式' }, 422);
      if (body.validity_mode === 'DATE_RANGE' && (!body.valid_from || !body.valid_until || body.valid_from > body.valid_until)) return reply({ detail: '请填写有效起止日期' }, 422);
      const id = request.method === 'PUT' ? Number(url.pathname.slice(base.length + 1)) : undefined;
      const current = rows.find(row => row.id === id);
      const signature = JSON.stringify(body);
      if (request.method === 'POST') {
        const replay = requests.get(body.idempotency_key);
        if (replay) return replay.body === signature ? reply(replay.row) : reply({ detail: '演示请求编号已使用' }, 409);
      } else if (!current) return reply({ detail: '演示地点不存在' }, 404);
      else if (body.expected_version !== current.version) return reply({ detail: '地点已更新，请重新加载后编辑' }, 409);
      if (rows.some(row => row.id !== id && row.name === name)) return reply({ detail: '工作地点名称已存在' }, 409);
      const values = { name, address: body.address ?? '', status: body.status, validity_mode: body.validity_mode, valid_from: body.valid_from ?? null, valid_until: body.valid_until ?? null };
      if (current) {
        Object.assign(current, values, { version: current.version + 1 });
        return reply(current);
      }
      const nextId = Math.max(0, ...rows.map(row => row.id)) + 1;
      const row: Row = { ...values, id: nextId, code: `DEMO-${String(nextId).padStart(3, '0')}`, version: 1, selectable: true, source_code: '', source_changed_location: '' };
      rows.push(row);
      requests.set(body.idempotency_key, { body: signature, row: { ...row } });
      return reply(row);
    },
  });
}
const capabilities = { ...EMPTY_CAPABILITIES, permissions_mode: 'GRANULAR' as const, operations: { 'organization.view_work_locations': true, 'organization.create_work_location': true, 'organization.edit_work_location': true, 'organization.delete_work_location': true } };
createRoot(document.getElementById('root')!).render(<AppProviders><main style={{ padding: 16, minWidth: 0 }}>{preview && <Alert type="warning" showIcon title="界面预览：全部为演示数据，不连接数据库或飞书。刷新浏览器会重置数据。" style={{ marginBottom: 16 }} />}<WorkLocationsPage capabilities={capabilities} /></main></AppProviders>);
