import { test, expect } from '@playwright/test';
import { EMPTY_CAPABILITIES } from '../../../apps/web-admin/src/features/projects/permissions';

test('one-step requirement creation preserves input on failure and needs only create permission', async ({ page }) => {
 const errors: string[] = [];
 const creates: Record<string,unknown>[] = [];
 const unexpected: string[] = [];
 page.on('pageerror', error => errors.push(error.message));
 await page.route('**/api/v1/**', async route => {
  const request=route.request(); const p=new URL(request.url()).pathname;
  if(request.method()==='POST' && p==='/api/v1/annotation-projects/requirements') {
   creates.push(request.postDataJSON());
   if(creates.length===1) return route.fulfill({status:409,json:{detail:'需求名称已存在，请使用其他名称'}});
   return route.fulfill({json:{id:71,name:creates.at(-1)?.name,status:'AVAILABLE',version:1,requirement_code:'REQ-00000071'}});
  }
  if(request.method()!=='GET') unexpected.push(p);
  const data: Record<string,unknown>={
   '/api/v1/iam/session':{authenticated:true,configured:true,user:{id:1,employee_no:'TEST',display_name:'测试用户',permissions:[]}},
   '/api/v1/annotation-projects/capabilities':{...EMPTY_CAPABILITIES,operations:{'annotation.create_requirement':true}},
   '/api/v1/annotation-projects/options/customers':{count:1,items:[{id:1,label:'KH-1 · 测试客户'}]},
   '/api/v1/approvals/todos/count':{count:0}
  }; return route.fulfill({status:p in data?200:404,json:data[p]??{detail:'mock'}});
 });
 await page.goto('/requirements/new');
 await expect(page.getByRole('button',{name:'创建需求',exact:true})).toBeVisible();
 await page.screenshot({path:'.tmp/requirement-antd-desktop.png',fullPage:true});
 await page.getByRole('button',{name:'创建需求',exact:true}).click();
 expect(creates).toHaveLength(0);
 await page.getByLabel('需求名称',{exact:true}).fill('重复需求');
 await page.getByLabel('业务类型',{exact:true}).fill('标注');
 await page.getByRole('combobox', {name: /客户/}).click();
 await page.locator('.ant-select-item-option-content').filter({hasText:'KH-1 · 测试客户'}).click();
 await page.getByRole('button',{name:'创建需求',exact:true}).click();
 await expect(page.getByLabel('需求名称',{exact:true})).toHaveValue('重复需求');
 expect(errors).toEqual([]);
 await expect(page.getByText('需求名称已存在，请使用其他名称').first()).toBeVisible();
 await page.getByLabel('需求名称',{exact:true}).fill('新建需求');
 await page.getByRole('button',{name:'创建需求',exact:true}).click();
 await expect(page.getByText('创建成功',{exact:true})).toBeVisible();
 expect(creates).toHaveLength(2);
 expect(creates[1].idempotency_key).toBeTruthy();
 expect(creates[1].customer_id).toBe(1);
 expect(unexpected).toEqual([]);
 expect(errors).toEqual([]);
 await page.getByRole('button',{name:'继续创建',exact:true}).click();
 await page.setViewportSize({width:390,height:844});
 await expect(page.getByRole('button',{name:'创建需求',exact:true})).toBeVisible();
 expect(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1)).toBe(true);
 await expect(page.locator('.ant-message')).toHaveCount(0, { timeout: 10000 });
 await page.screenshot({path:'.tmp/requirement-antd-mobile.png',fullPage:true});
});


test('mobile recognition preserves manual input and transport retry reuses the request key', async ({ page }) => {
 await page.addInitScript(() => { Object.defineProperty(crypto, 'randomUUID', { value: undefined, configurable: true }); });
 const creates: Record<string, unknown>[] = [];
 const errors: string[] = [];
 page.on('pageerror', error => errors.push(error.message));
 await page.setViewportSize({ width: 390, height: 844 });
 await page.route('**/api/v1/**', async route => {
  const path = new URL(route.request().url()).pathname;
  if (route.request().method() === 'POST' && path.endsWith('/requirements')) {
   creates.push(route.request().postDataJSON());
   if (creates.length === 1) return route.abort('failed');
   return route.fulfill({ json: { id: 72, name: '人工名称', status: 'AVAILABLE', version: 1 } });
  }
  const data: Record<string, unknown> = {
   '/api/v1/iam/session': { authenticated: true, configured: true, user: { id: 1, employee_no: 'TEST', display_name: '测试用户', permissions: [] } },
   '/api/v1/annotation-projects/capabilities': { ...EMPTY_CAPABILITIES, operations: { 'annotation.create_requirement': true } },
   '/api/v1/annotation-projects/options/customers': { count: 1, items: [{ id: 1, label: 'KH-1 · 测试客户' }] },
   '/api/v1/approvals/todos/count': { count: 0 },
  };
  return route.fulfill({ status: path in data ? 200 : 404, json: data[path] ?? { detail: 'mock' } });
 });
 await page.goto('/requirements/new');
 await page.getByLabel('需求名称', { exact: true }).fill('人工名称');
 await page.getByLabel('需求原文', { exact: true }).fill('项目名称：识别名称\n客户：测试客户\n业务类型：标注\n需求人数：12人\n接受兼职：否');
 await page.getByRole('button', { name: '识别填充', exact: true }).click();
 await expect(page.getByLabel('业务类型', { exact: true })).toHaveValue('标注');
 await expect(page.getByLabel('需求名称', { exact: true })).toHaveValue('人工名称');
 await expect(page.getByText('KH-1 · 测试客户', { exact: true })).toBeVisible();
 await page.getByRole('button', { name: '创建需求', exact: true }).click();
 await expect(page.locator('.ant-alert-title')).toContainText(/fetch|请求|网络/i);
 await expect(page.getByLabel('需求名称', { exact: true })).toHaveValue('人工名称');
 await page.getByRole('button', { name: '创建需求', exact: true }).click();
 await expect(page.getByText('创建成功', { exact: true })).toBeVisible();
 expect(creates).toHaveLength(2);
 expect(creates[0]).toEqual(creates[1]);
 expect(creates[1].headcount).toBe(12);
 expect(creates[1].accepts_part_time).toBe(false);
 expect(errors).toEqual([]);
});
