import { expect, test } from '@playwright/test';
import { fullFinanceAccess } from '../../../apps/web-admin/src/test/financeFixtures';

const access = fullFinanceAccess('bank');
const rowAccess = Object.fromEntries(['transaction_at', 'income', 'expense', 'bank_balance', 'counterparty_name', 'counterparty_account', 'summary', 'bank_reference', 'bank_name', 'original_name'].map(key => [key, { read: 'full', editable: true, exportable: true }]));

test('explicitly mark a transfer in transit, pair the real legs and cancel the pair', async ({ page }) => {
  const transferAccess = fullFinanceAccess('bank_transfer');
  let phase = 'initial';
  const actions: string[] = [];
  const accounts = [1, 2].map(id => ({ id, bank_id: 1, bank_name: '合成银行', name: id === 1 ? '转出户' : '转入户', status: 'ACTIVE', currency: 'CNY', version: 1, field_access: access }));
  const entry = { entry_id: 31, entry_version: 4, account_id: 1, account_label: '转出户', amount: '12.00', direction: 'EXPENSE', business_date: '2026-11-12' };
  const intent = { ...entry, id: 7, version: 2, status: 'ACTIVE', target_account_id: 2, target_account_label: '转入户', field_access: transferAccess };
  const pair = { id: 8, version: 3, status: 'ACTIVE', outgoing_entry_id: 31, incoming_entry_id: 32 };
  await page.route('**/api/**', async route => {
    const request = route.request(); const path = new URL(request.url()).pathname;
    if (!path.startsWith('/api/')) return route.continue();
    if (request.method() === 'POST') {
      const body = request.postDataJSON();
      if (path.endsWith('/bank-transfers/intents')) {
        expect(body).toMatchObject({ entry_id: 31, entry_version: 4, target_account_id: 2 });
        phase = 'intransit'; actions.push('intent'); return route.fulfill({ json: intent });
      }
      if (path.endsWith('/bank-transfers')) {
        expect(body).toMatchObject({ outgoing_entry_id: 31, incoming_entry_id: 32, outgoing_version: 5, incoming_version: 1 });
        phase = 'paired'; actions.push('pair'); return route.fulfill({ json: pair });
      }
      if (path.endsWith('/bank-transfers/8/cancel')) {
        expect(body).toMatchObject({ version: 3, reason: '重新核对原始流水' });
        phase = 'cancelled'; actions.push('cancel'); return route.fulfill({ json: { ...pair, status: 'CANCELLED', version: 4 } });
      }
      return route.fulfill({ status: 500, json: { detail: 'Unexpected synthetic action' } });
    }
    if (path.endsWith('/bank-transfers/candidates')) return route.fulfill({ json: {
      entries: phase === 'initial' ? [entry] : [], entries_count: phase === 'initial' ? 1 : 0,
      intents: ['intransit', 'cancelled'].includes(phase) ? [intent] : [], intents_count: ['intransit', 'cancelled'].includes(phase) ? 1 : 0,
      items: phase === 'intransit' ? [{ outgoing_entry_id: 31, incoming_entry_id: 32, outgoing_version: 5, incoming_version: 1, outgoing_account_label: '转出户', incoming_account_label: '转入户', amount: '12.00', outgoing_date: '2026-11-12', incoming_date: '2026-11-12' }] : [],
      count: phase === 'intransit' ? 1 : 0, transfers: phase === 'paired' ? [pair] : [], field_access: transferAccess,
    } });
    if (path.endsWith('/bank-accounts') || path.endsWith('/bank-account-options')) return route.fulfill({ json: { count: 2, items: accounts, account_mode_active: true, field_access: access } });
    if (path.endsWith('/bank-balances')) return route.fulfill({ json: { items: [], total_balance: '100.00', account_mode_active: true, version: 1, field_access: access } });
    return route.fulfill({ json: { items: [], count: 0 } });
  });
  await page.goto('/test/browser/banking.html');
  await page.getByRole('tab', { name: '内部转账', exact: true }).click();
  await page.getByRole('button', { name: '标记在途', exact: true }).click();
  let dialog = page.getByRole('dialog');
  await expect(dialog.getByRole('button', { name: /^确\s*认$/ })).toBeDisabled();
  await dialog.getByRole('combobox', { name: '目标账户', exact: true }).click();
  await page.getByText('合成银行 · 转入户', { exact: true }).click();
  expect(actions).toEqual([]);
  await dialog.getByRole('button', { name: /^确\s*认$/ }).click();
  await expect(page.getByRole('button', { name: '撤销在途', exact: true })).toBeVisible();
  await page.getByRole('button', { name: '确认配对', exact: true }).click();
  dialog = page.getByRole('dialog');
  await dialog.getByRole('button', { name: /^确\s*认$/ }).click();
  await expect(page.getByText('已配对', { exact: true })).toBeVisible();
  await page.getByRole('button', { name: '撤销配对', exact: true }).click();
  dialog = page.getByRole('dialog');
  await expect(dialog.getByRole('button', { name: /^撤\s*销$/ })).toBeDisabled();
  await dialog.getByLabel('撤销原因').fill('重新核对原始流水');
  await dialog.getByRole('button', { name: /^撤\s*销$/ }).click();
  await expect(page.getByRole('button', { name: '撤销在途', exact: true })).toBeVisible();
  expect(actions).toEqual(['intent', 'pair', 'cancel']);
});

test('create a bank, account, opening and explicit cutover', async ({ page }) => {
  let bankCreated = false; let accountCreated = false; let opened = false; let active = false;
  const bank = () => ({ id: 1, name: '合成银行', is_active: true, version: 1, field_access: access });
  const account = () => ({ id: 1, bank_id: 1, bank_name: '合成银行', name: '合成基本户', holder_name: '合成公司', branch_name: '测试支行', account_number: '000123456789', currency: 'CNY', status: 'ACTIVE', version: opened ? 2 : 1, opening_version: opened ? 1 : 0, opening_date: opened ? '2026-11-01' : null, opening_amount: opened ? '100.00' : null, current_balance: opened ? '100.00' : null, readiness: opened ? 'READY' : 'OPENING_UNCONFIRMED', field_access: access, can_manage: true, can_open: true, can_reconcile: true });
  await page.route('**/api/**', async route => {
    const request = route.request(); const path = new URL(request.url()).pathname;
    if (!path.startsWith('/api/')) return route.continue();
    if (request.method() === 'POST') {
      const body = request.postDataJSON();
      if (path.endsWith('/banks')) { expect(body.name).toBe('合成银行'); bankCreated = true; return route.fulfill({ json: bank() }); }
      if ((path.endsWith('/bank-accounts') || path.endsWith('/bank-account-options'))) { expect(body.account_number).toBe('000123456789'); accountCreated = true; return route.fulfill({ json: account() }); }
      if (path.endsWith('/opening')) { expect(body).toMatchObject({ opening_date: '2026-11-01', opening_amount: '100', version: 1 }); opened = true; return route.fulfill({ json: account() }); }
      if (path.endsWith('/activate')) { expect(opened).toBe(true); expect(body.opening_date).toBe('2026-11-01'); active = true; return route.fulfill({ json: {} }); }
      return route.fulfill({ status: 500, json: { detail: 'Unexpected synthetic action' } });
    }
    if (path.endsWith('/banks')) return route.fulfill({ json: { count: bankCreated ? 1 : 0, items: bankCreated ? [bank()] : [], field_access: access } });
    if ((path.endsWith('/bank-accounts') || path.endsWith('/bank-account-options'))) return route.fulfill({ json: { count: accountCreated ? 1 : 0, items: accountCreated ? [account()] : [], account_mode_active: active, field_access: access } });
    if (path.endsWith('/bank-balances')) return route.fulfill({ json: { items: accountCreated ? [account()] : [], total_balance: active ? '100.00' : null, account_mode_active: active, opening_date: active ? '2026-11-01' : null, version: active ? 1 : 0, can_activate: !active, field_access: access } });
    return route.fulfill({ json: { items: [], count: 0 } });
  });
  await page.goto('/test/browser/banking.html');
  await page.getByRole('tab', { name: '银行机构' }).click();
  await page.getByRole('button', { name: '新增银行', exact: true }).click();
  await page.getByLabel('银行名称', { exact: true }).fill('合成银行');
  await page.getByRole('dialog').getByRole('button', { name: /^保\s*存$/ }).click();
  await expect(page.getByRole('dialog')).toHaveCount(0);
  await page.getByRole('tab', { name: '银行账户' }).click();
  await page.getByRole('button', { name: '新增账户', exact: true }).click();
  const editor = page.getByRole('dialog');
  await editor.getByLabel('银行机构', { exact: true }).click();
  await page.getByText('合成银行', { exact: true }).last().click();
  await editor.getByLabel('账户名称', { exact: true }).fill('合成基本户');
  await editor.getByLabel('开户名称', { exact: true }).fill('合成公司');
  await editor.getByLabel('开户支行', { exact: true }).fill('测试支行');
  await editor.getByLabel('银行账号', { exact: true }).fill('000123456789');
  await editor.getByRole('button', { name: /^保\s*存$/ }).click();
  await expect(editor).toHaveCount(0);
  await expect(page.getByText('000123456789', { exact: true })).toBeVisible();
  await page.getByRole('button', { name: '确认期初', exact: true }).click();
  await page.getByLabel('期初日期', { exact: true }).fill('2026-11-01');
  await page.getByLabel('期初日期', { exact: true }).press('Enter');
  await page.getByLabel('期初金额', { exact: true }).fill('100');
  await page.getByLabel('凭证依据', { exact: true }).fill('合成期初凭证');
  await page.getByLabel('处理原因', { exact: true }).fill('合成核对');
  await page.getByRole('dialog').getByRole('button', { name: /^确\s*认$/ }).click();
  await expect(page.getByRole('dialog')).toHaveCount(0);
  expect(active).toBe(false);
  await page.getByRole('button', { name: '启用账户', exact: true }).click();
  await page.getByLabel('启用日期', { exact: true }).fill('2026-11-01');
  await page.getByLabel('启用日期', { exact: true }).press('Enter');
  await page.getByLabel('启用依据', { exact: true }).fill('合成切换凭证');
  await page.getByLabel('处理原因', { exact: true }).fill('明确切换');
  await page.getByRole('dialog').getByRole('button', { name: /^确\s*认$/ }).click();
  await expect(page.getByText('账户模式', { exact: true })).toBeVisible();
});

for (const width of [1280, 390]) test(`preview and explicitly post one statement (${width}px)`, async ({ page }) => {
  await page.setViewportSize({ width, height: 900 });
  const errors: string[] = []; page.on('pageerror', error => errors.push(error.message));
  let posted = false; let confirmations = 0;
  const account = () => ({ id: 1, bank_id: 1, bank_name: '合成银行', name: '合成基本户', holder_name: '合成公司', branch_name: '', account_number: '000123456789', currency: 'CNY', status: 'ACTIVE', version: 2, opening_version: 1, opening_date: '2026-11-01', opening_amount: '100.00', current_balance: posted ? '110.00' : '100.00', readiness: 'READY', field_access: access, can_manage: true, can_open: true, can_reconcile: true });
  const batch = () => ({ id: 8, version: posted ? 2 : 1, status: posted ? 'CONFIRMED' : 'PREVIEW', account_id: 1, bank_name: '合成银行', original_name: 'synthetic.xlsx', format: 'ICBC', source_count: 1, income: '10.00', expense: '0.00', warnings: [], completeness_pending: false, created_at: '2026-11-12T09:00:00+08:00', confirmed_at: posted ? '2026-11-12T09:01:00+08:00' : null, cancelled_at: null, field_access: rowAccess, capabilities: { can_confirm: !posted, can_post: !posted, can_match: !posted, can_cancel: true, can_download: true }, rows: [{ id: 9, row_number: 3, transaction_at: '2026-11-02T09:00:00+08:00', income: '10.00', expense: '0.00', bank_balance: '110.00', counterparty_name: '合成付款方', counterparty_account: '0009999', summary: '合成原始摘要', bank_reference: 'SYNTH', status: posted ? 'POSTED' : 'READY', message: '', candidate_entry_ids: [], entry_id: posted ? 10 : null }] });
  await page.route('**/api/**', async route => {
    const request = route.request(); const path = new URL(request.url()).pathname;
    if (!path.startsWith('/api/')) return route.continue();
    if (request.method() === 'POST') {
      if (path.endsWith('/bank-imports/preview')) return route.fulfill({ json: batch() });
      if (path.endsWith('/bank-imports/8/confirm')) { expect(request.postDataJSON()).toMatchObject({ version: 1, decisions: [{ row_id: 9, action: 'POST' }] }); confirmations += 1; posted = true; return route.fulfill({ json: batch() }); }
      return route.fulfill({ status: 500, json: { detail: 'Unexpected synthetic action' } });
    }
    if (path.endsWith('/banks')) return route.fulfill({ json: { count: 1, items: [{ id: 1, name: '合成银行', is_active: true, version: 1, field_access: access }], field_access: access } });
    if ((path.endsWith('/bank-accounts') || path.endsWith('/bank-account-options'))) return route.fulfill({ json: { count: 1, items: [account()], account_mode_active: true, field_access: access } });
    if (path.endsWith('/bank-balances')) return route.fulfill({ json: { items: [account()], total_balance: posted ? '110.00' : '100.00', account_mode_active: true, opening_date: '2026-11-01', version: 1, can_activate: false, field_access: access } });
    if (path.endsWith('/bank-imports')) return route.fulfill({ json: { count: 1, items: [batch()] } });
    if (path.endsWith('/bank-imports/8')) return route.fulfill({ json: batch() });
    return route.fulfill({ json: { items: [], count: 0 } });
  });
  await page.goto('/test/browser/banking.html');
  await page.getByRole('button', { name: '导入流水', exact: true }).click();
  const dialog = page.getByRole('dialog', { name: '导入流水', exact: true });
  await dialog.getByRole('combobox', { name: '银行账户', exact: true }).click();
  await page.locator('.ant-select-dropdown:visible').getByTitle('合成银行 · 合成基本户 · 0001…6789', { exact: true }).click();
  await dialog.getByRole('button', { name: '下一步' }).click();
  await dialog.getByLabel('流水文件', { exact: true }).setInputFiles({ name: 'synthetic.xlsx', mimeType: 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet', buffer: Buffer.from('synthetic frontend fixture; parser separately tested') });
  await expect(dialog.getByRole('checkbox', { name: '确认本方账户' })).toHaveCount(0);
  await dialog.getByRole('button', { name: /^预\s*览$/ }).click();
  await expect(dialog.getByText('合成原始摘要', { exact: true })).toBeVisible();
  await expect(dialog.getByRole('button', { name: '确认入账' })).toBeDisabled();
  await page.screenshot({ path: test.info().outputPath(`banking-preview-${width}.png`), fullPage: true, animations: 'disabled' });
  expect(posted).toBe(false);
  await dialog.getByRole('combobox', { name: '第3行处理' }).click();
  await page.getByText('入账', { exact: true }).click();
  await dialog.getByRole('button', { name: '确认入账' }).click();
  await expect(dialog.getByRole('button', { name: /^完\s*成$/ })).toBeVisible();
  await dialog.getByRole('button', { name: /^完\s*成$/ }).click();
  await expect(page.getByText('公司总余额：110.00 CNY', { exact: true })).toBeVisible();
  expect(confirmations).toBe(1);
  await page.screenshot({ path: test.info().outputPath(`banking-${width}.png`), fullPage: true, animations: 'disabled' });
  expect(errors).toEqual([]);
});

for (const width of [1280, 390]) test(`finds import batches only under the account detail (${width}px)`, async ({ page }) => {
  await page.setViewportSize({ width, height: 900 });
  const errors: string[] = []; page.on('pageerror', error => errors.push(error.message));
  const batchQueries: (string | null)[] = [];
  const account = { id: 1, bank_id: 1, bank_name: '合成银行', name: '合成基本户', holder_name: '合成公司', branch_name: '', account_number: '000123456789', currency: 'CNY', status: 'ACTIVE', version: 2, opening_version: 1, opening_date: '2026-11-01', opening_amount: '100.00', current_balance: '100.00', readiness: 'READY', field_access: access, can_manage: true, can_open: true, can_reconcile: true };
  const batch = { id: 8, version: 1, status: 'PREVIEW', account_id: 1, bank_name: '合成银行', original_name: 'synthetic.xlsx', format: 'ICBC', source_count: 1, income: '10.00', expense: '0.00', warnings: [], completeness_pending: false, created_at: '2026-11-12T09:00:00+08:00', confirmed_at: null, cancelled_at: null, field_access: rowAccess, capabilities: { can_confirm: true, can_post: true, can_match: true, can_cancel: true, can_download: true }, rows: [{ id: 9, row_number: 3, transaction_at: '2026-11-02T09:00:00+08:00', income: '10.00', expense: '0.00', bank_balance: '110.00', counterparty_name: '合成付款方', counterparty_account: '0009999', summary: '合成原始摘要', bank_reference: 'SYNTH', status: 'READY', message: '', candidate_entry_ids: [], entry_id: null }] };
  await page.route('**/api/**', async route => {
    const url = new URL(route.request().url()); const path = url.pathname;
    if (!path.startsWith('/api/')) return route.continue();
    if (route.request().method() !== 'GET') return route.fulfill({ status: 500, json: { detail: 'Unexpected synthetic write' } });
    if (path.endsWith('/bank-imports/8')) return route.fulfill({ json: batch });
    if (path.endsWith('/bank-imports')) { batchQueries.push(url.searchParams.get('account_id')); return route.fulfill({ json: { count: 1, items: [batch] } }); }
    if (path.endsWith('/banks')) return route.fulfill({ json: { count: 1, items: [{ id: 1, name: '合成银行', is_active: true, version: 1, field_access: access }], field_access: access } });
    if (path.endsWith('/bank-accounts') || path.endsWith('/bank-account-options')) return route.fulfill({ json: { count: 1, items: [account], account_mode_active: true, field_access: access } });
    if (path.endsWith('/bank-balances')) return route.fulfill({ json: { items: [account], total_balance: '100.00', account_mode_active: true, opening_date: '2026-11-01', version: 1, can_activate: false, field_access: access } });
    return route.fulfill({ json: { items: [], count: 0 } });
  });
  await page.goto('/test/browser/banking.html');
  const banking = page.getByRole('region', { name: '银行管理' });
  await expect(banking.getByRole('tab')).toHaveText(['银行汇总', '银行账户']);
  await banking.getByRole('tab', { name: '银行账户', exact: true }).click();
  // The two similar balance actions explain themselves on hover, fully inside the viewport.
  for (const [name, hint] of [['确认期初', '设定账户的计算起点'], ['余额核对', '只做记录，不修改余额']] as const) {
    await banking.getByRole('button', { name, exact: true }).first().hover();
    const tooltip = page.getByRole('tooltip').filter({ hasText: hint });
    await expect(tooltip).toBeVisible();
    await expect(tooltip).toBeInViewport({ ratio: 1 });
    // Wait for the fade-in so the screenshot shows the tooltip, not its first animation frame.
    await expect(page.locator('.ant-tooltip').filter({ hasText: hint })).toHaveCSS('opacity', '1');
    await page.screenshot({ path: test.info().outputPath(`balance-hint-${name}-${width}.png`), animations: 'disabled' });
    await page.mouse.move(0, 0);
    await expect(tooltip).toBeHidden();
  }
  await banking.getByRole('button', { name: '账户详情', exact: true }).first().click();
  const detail = page.getByRole('dialog', { name: '账户详情', exact: true });
  await detail.getByRole('tab', { name: '导入记录', exact: true }).click();
  await expect(detail.getByRole('cell', { name: 'synthetic.xlsx', exact: true })).toBeVisible();
  await expect(detail.getByText('待入账', { exact: true })).toBeVisible();
  expect(batchQueries).toEqual(['1']);
  await page.screenshot({ path: test.info().outputPath(`account-import-records-${width}.png`), animations: 'disabled' });
  await detail.getByRole('button', { name: /^查\s*看$/ }).click();
  const review = page.getByRole('dialog', { name: '导入批次 #8', exact: true });
  await expect(review.getByText('合成原始摘要', { exact: true })).toBeVisible();
  await expect(review.getByRole('button', { name: '确认入账' })).toBeDisabled();
  expect(errors).toEqual([]);
});

for (const width of [1280, 390]) test(`one click posts a whole batch after a summary (${width}px)`, async ({ page }) => {
  await page.setViewportSize({ width, height: 900 });
  const errors: string[] = []; page.on('pageerror', error => errors.push(error.message));
  const confirmations: unknown[] = [];
  const account = { id: 1, bank_id: 1, bank_name: '合成银行', name: '合成基本户', holder_name: '合成公司', branch_name: '', account_number: '000123456789', currency: 'CNY', status: 'ACTIVE', version: 2, opening_version: 1, opening_date: '2026-11-01', opening_amount: '100.00', current_balance: '100.00', readiness: 'READY', field_access: access, can_manage: true, can_open: true, can_reconcile: true };
  const line = { transaction_at: '2026-11-02T09:00:00+08:00', income: '10.00', expense: '0.00', bank_balance: '110.00', counterparty_name: '合成付款方', counterparty_account: '0009999', bank_reference: 'SYNTH', message: '', candidate_entry_ids: [], entry_id: null };
  const batch = (posted: boolean) => ({ id: 8, version: posted ? 2 : 1, status: posted ? 'CONFIRMED' : 'PREVIEW', account_id: 1, opening_confirmed: true, bank_name: '合成银行', original_name: 'synthetic.xlsx', format: 'ICBC', source_count: 2, income: '20.00', expense: '0.00', warnings: [], completeness_pending: false, created_at: '2026-11-12T09:00:00+08:00', confirmed_at: null, cancelled_at: null, field_access: rowAccess, capabilities: { can_confirm: !posted, can_post: !posted, can_match: !posted, can_cancel: true, can_download: true }, rows: [{ ...line, id: 9, row_number: 3, summary: '合成新到账', status: posted ? 'POSTED' : 'READY' }, { ...line, id: 10, row_number: 4, summary: '合成重复到账', status: posted ? 'SKIPPED' : 'DUPLICATE' }] });
  await page.route('**/api/**', async route => {
    const request = route.request(); const path = new URL(request.url()).pathname;
    if (!path.startsWith('/api/')) return route.continue();
    if (request.method() === 'POST') {
      if (path.endsWith('/bank-imports/preview')) return route.fulfill({ json: batch(false) });
      if (path.endsWith('/bank-imports/8/confirm')) { confirmations.push(request.postDataJSON()); return route.fulfill({ json: batch(true) }); }
      return route.fulfill({ status: 500, json: { detail: 'Unexpected synthetic action' } });
    }
    if (path.endsWith('/banks')) return route.fulfill({ json: { count: 1, items: [{ id: 1, name: '合成银行', is_active: true, version: 1, field_access: access }], field_access: access } });
    if (path.endsWith('/bank-accounts') || path.endsWith('/bank-account-options')) return route.fulfill({ json: { count: 1, items: [account], account_mode_active: true, field_access: access } });
    if (path.endsWith('/bank-balances')) return route.fulfill({ json: { items: [account], total_balance: '100.00', account_mode_active: true, opening_date: '2026-11-01', version: 1, can_activate: false, field_access: access } });
    return route.fulfill({ json: { items: [], count: 0 } });
  });
  await page.goto('/test/browser/banking.html');
  await page.getByRole('button', { name: '导入流水', exact: true }).click();
  const wizard = page.getByRole('dialog', { name: '导入流水', exact: true });
  await wizard.getByRole('combobox', { name: '银行账户', exact: true }).click();
  await page.locator('.ant-select-dropdown:visible').getByTitle('合成银行 · 合成基本户 · 0001…6789', { exact: true }).click();
  await wizard.getByRole('button', { name: '下一步' }).click();
  await wizard.getByLabel('流水文件', { exact: true }).setInputFiles({ name: 'synthetic.xlsx', mimeType: 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet', buffer: Buffer.from('synthetic frontend fixture; parser separately tested') });
  await wizard.getByRole('button', { name: /^预\s*览$/ }).click();
  await expect(wizard.getByText('合成新到账', { exact: true })).toBeVisible();
  await wizard.getByRole('button', { name: '一键入账', exact: true }).click();
  const summary = page.locator('.ant-modal-confirm');
  await expect(summary).toContainText('将入账 1 条、匹配已有 0 条、跳过 1 条，确认后写入日记账。');
  await expect(summary).toHaveCSS('opacity', '1');
  await expect(summary.getByRole('button', { name: '确认入账', exact: true })).toBeInViewport();
  expect(confirmations).toEqual([]);
  await page.screenshot({ path: test.info().outputPath(`one-click-summary-${width}.png`), animations: 'disabled' });
  await summary.getByRole('button', { name: '确认入账', exact: true }).click();
  await expect(wizard.getByRole('button', { name: /^完\s*成$/ })).toBeVisible();
  expect(confirmations).toEqual([{ version: 1, idempotency_key: expect.any(String), decisions: [{ row_id: 9, action: 'POST', reason: '' }, { row_id: 10, action: 'SKIP', reason: '重复流水' }] }]);
  expect(errors).toEqual([]);
});
