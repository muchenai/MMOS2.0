import { expect, it } from 'vitest';
import { commandSpec, filterManifest, manifest, parseCommand, replacementGuide } from '../src/commands.js';

const invoice = [
  'billing-application.create',
  'finance.billing-application.confirm-company',
  'billing-application.invoice.create',
];
const zero = ['billing-application.create', 'finance.billing-application.complete-zero'];
const expected: Record<string, string[]> = {
  'settlement.invoice.create': invoice,
  'settlement.group-invoice.create': invoice,
  'settlement.billing-request.complete-zero': zero,
  'settlement.group.complete-zero': zero,
  'settlement.receipt.create': ['settlement.income.create', 'settlement.invoice.register-receipt'],
  'settlement.receipt.allocate': ['settlement.income.allocate'],
  'project.create': [
    'requirement.claim', 'application.submit', 'approval.application.approve',
    'application.pmo.create', 'application.direct-initiate',
    'subproject.inheritance', 'subproject.application.save',
    'subproject.application.submit', 'approval.subproject.approve', 'subproject.application.direct-initiate',
  ],
  'quotation.signing.confirm': ['project.signing.get', 'project.signing.update'],
  'acceptance.group.approve': ['approval.pending-inbox', 'approval.get', 'approval.acceptance.approve'],
  'cash-balance.opening.preview': ['bank-account.opening'],
  'cash-balance.opening.confirm': ['bank-account.opening'],
  'cash-balance.reconciliations.create': ['bank-account.reconciliations.create'],
  'cash-journal.update': ['cash-journal.correct'],
  'cash-journal.void': ['cash-journal.correct'],
  'integration.feishu.directory.items.legacy-resolve': [
    'integration.feishu.directory.batches.get',
    'integration.feishu.directory.items.list',
    'integration.feishu.directory.items.decide',
  ],
};

it('只公布 15 个旧业务入口的正式命令及其当前契约', () => {
  const guide = replacementGuide(manifest.commands);
  expect(guide.count).toBe(15);
  expect(guide.items.map(item => item.command_id).sort()).toEqual(Object.keys(expected).sort());
  for (const item of guide.items) {
    expect(item.replacements.map(target => target.command_id)).toEqual(expected[item.command_id]);
    for (const target of item.replacements) {
      const current = commandSpec(target.command_id);
      expect(current.availability).toBe('available');
      expect(target).toMatchObject({
        scope: current.scope,
        confirmation_mode: current.confirmation_mode,
        idempotency_mode: current.idempotency_mode,
        required: current.input_schema.required ?? [],
        schema_command: `mmos-cli schema ${current.command_id}`,
      });
    }
  }
});

it('离线指引给出子项目分流和验收业务版本来源', () => {
  const project = replacementGuide([commandSpec('project.create')]).items[0];
  for (const field of [
    'parent_id', 'parent_version', 'inheritance_token', 'project_name', 'pm_id',
    'application_id', 'version', 'can_submit', 'can_direct_initiate',
  ]) {
    expect(project.reason).toContain(field);
  }
  const acceptance = replacementGuide([commandSpec('acceptance.group.approve')]).items[0];
  expect(acceptance.reason).toContain('acceptance.version');
  expect(acceptance.reason).toMatch(/子项目.*ERP.*待办/);
});

it('按原命令所属领域、业务组和搜索词筛选迁移关系', () => {
  expect(filterManifest({ replacements: true, domain: 'annotation' })).toMatchObject({ count: 14 });
  expect(filterManifest({ replacements: true, domain: 'project' })).toMatchObject({ count: 3 });
  expect(filterManifest({ replacements: true, domain: 'settlement', search: 'settlement.receipt.create' }))
    .toMatchObject({ count: 1, items: [{ command_id: 'settlement.receipt.create' }] });
  expect(filterManifest({ replacements: true, domain: 'hr' })).toEqual({ count: 0, items: [] });
});

it.each(Object.keys(expected))('%s 的回执按原 ID 和原键查询', id => {
  const lookup = (key: string) => parseCommand(['operation', 'result', '--command-id', id, '--idempotency-key', key]);
  expect(lookup('original-key').flags).toMatchObject({ 'command-id': id, 'idempotency-key': 'original-key' });
  for (const invalid of ['bad key', 'a'.repeat(129)]) {
    expect(() => lookup(invalid)).toThrowError(expect.objectContaining({ code: 'INVALID_IDEMPOTENCY_KEY' }));
  }
});

it('正常命令查询回执时仍须遵守自身较短的幂等键长度上限', () => {
  const args = ['operation', 'result', '--command-id', 'billing-application.create', '--idempotency-key'];
  expect(() => parseCommand([...args, 'a'.repeat(65)])).toThrowError(expect.objectContaining({ code: 'INVALID_IDEMPOTENCY_KEY' }));
});

it.each(Object.keys(expected))('%s 的友好命令、call 和 plan 均在读取旧参数前给出指引', id => {
  for (const argv of [
    commandSpec(id).cli_path,
    ['call', id, '--old-flag', '1'],
    ['operation', 'plan', '--command-id', id, '--data', '@missing-old-payload.json'],
  ]) {
    expect(() => parseCommand(argv)).toThrowError(expect.objectContaining({
      code: 'COMMAND_NOT_ENABLED',
      exitCode: 5,
      message: expect.stringContaining(`mmos-cli schema ${id} --replacements`),
    }));
  }
});
