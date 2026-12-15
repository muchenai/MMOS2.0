import { describe, expect, it } from 'vitest';
import { execFile } from 'node:child_process';
import { promisify } from 'node:util';
import { fileURLToPath } from 'node:url';
import { commandSpec, filterManifest, manifest, parseCommand } from '../src/commands.js';

const execute = promisify(execFile);
const entry = fileURLToPath(new URL('../dist/main.js', import.meta.url));

describe('Phase 5 Integration, Feishu, IAM, Audit & CLI release contracts', () => {
  it('exposes complete 8-domain catalog (685+ commands, 220+ scopes)', () => {
    const domainSum = (manifest.domains ?? []).reduce((sum, item) => sum + item.command_count, 0);
    expect(manifest.domains?.length).toBe(8);
    expect(manifest.commands.length).toBeGreaterThanOrEqual(685);
    expect(manifest.commands.length).toBe(domainSum);
    expect(manifest.scopes?.length).toBeGreaterThanOrEqual(220);
    expect(filterManifest({ domain: 'integration' }).commands.length).toBeGreaterThanOrEqual(94);
    expect(filterManifest({ domain: 'iam' }).commands.length).toBeGreaterThanOrEqual(15);
    expect(filterManifest({ domain: 'audit' }).commands.length).toBeGreaterThanOrEqual(1);
    expect(commandSpec('integration.feishu.approvals.rematch').scope).toBe(
      'integration:feishu:approval:write',
    );
    expect(commandSpec('integration.feishu.outing-approvals.rematch').scope).toBe(
      'integration:feishu:outing:write',
    );

    // Async jobs & Session-confirmed mutations
    expect(commandSpec('integration.contract-source.sync').async_mode).toBe('job');
    expect(commandSpec('integration.candidate-sync.create').async_mode).toBe('job');
    expect(commandSpec('integration.feishu.person-links.preview.create').async_mode).toBe('job');
    expect(commandSpec('integration.project-incentive.backfill.confirm').async_mode).toBe('job');
    expect(commandSpec('integration.project-incentive.backfill.confirm').confirmation_mode).toBe('session');
    expect(commandSpec('iam.authorization.save').confirmation_mode).toBe('session');
    expect(commandSpec('iam.person-link.create').confirmation_mode).toBe('session');
    expect(commandSpec('integration.feishu.directory.batches.confirm').confirmation_mode).toBe('session');

    // Deprecated protocol tombstone
    const legacy = commandSpec('integration.feishu.directory.items.legacy-resolve');
    expect(legacy.availability).toBe('not_enabled');
    expect(legacy.reason_code).toBe('DEPRECATED_PROTOCOL');
  });

  it('parses audit, iam and integration commands via two-stage parser', () => {
    const auditCmd = parseCommand(['audit', 'security-events', '--page', '2', '--outcome', 'failure']);
    expect(auditCmd.id).toBe('audit.security-events');
    expect(auditCmd.params).toEqual({ page: 2, outcome: 'failure' });

    const iamCmd = parseCommand(['iam', 'authorization', 'person', 'explain', '--person-id', '7']);
    expect(iamCmd.id).toBe('iam.authorization.person.explain');
    expect(iamCmd.params).toEqual({ person_id: 7 });

    const feishuCmd = parseCommand(['integration', 'feishu', 'approvals', 'list', '--limit', '10']);
    expect(feishuCmd.id).toBe('integration.feishu.approvals.list');
    expect(feishuCmd.params).toEqual({ limit: 10 });
  });

  it('identifies the account-scope release and explains how to request read-only access', async () => {
    const { stdout } = await execute(process.execPath, [entry, '--version']);
    expect(stdout.trim()).toBe('0.2.1');
    const help = await execute(process.execPath, [entry, '--help']);
    expect(help.stdout).toContain('账号实时权限');
    expect(help.stdout).toContain('--scopes all:read');
  });
});
