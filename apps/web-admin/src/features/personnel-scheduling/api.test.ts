import { expect, it, vi } from 'vitest';
import { erpApi } from '../../shared/api/client';
import { PERMISSIONS_CHANGED_EVENT } from '../projects/permissions';
import { schedulingApi } from './api';

it('无权读取稳定业务编号时返回403且不会重新加载整页', async () => {
  const changed = vi.fn();
  window.addEventListener(PERMISSIONS_CHANGED_EVENT, changed);
  const get = vi.spyOn(erpApi as unknown as { GET: (...args: never[]) => Promise<unknown> }, 'GET').mockResolvedValue({response:new Response(null,{status:403}),error:{detail:'禁止'}});
  try {
    const rows = schedulingApi.rows as unknown as (query: Record<string, unknown>) => Promise<unknown>;
    await expect(rows({view:'requests',project_id:2,arrangement_id:53})).rejects.toMatchObject({status:403});
    await new Promise((resolve)=>setTimeout(resolve,10));
    expect(changed).not.toHaveBeenCalled();
  } finally {
    window.removeEventListener(PERMISSIONS_CHANGED_EVENT, changed);
    get.mockRestore();
  }
});
