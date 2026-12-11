import { describe, expect, it } from 'vitest';
import { commandSpec, filterManifest, manifest, parseCommand } from '../src/commands.js';
import { shortcut } from '../src/shortcuts.js';

describe('Phase 4 HR full lifecycle CLI contracts & shortcuts', () => {
  it('registers HR commands and excludes sensitive PII scopes from read presets', () => {
    const hr = filterManifest({ domain: 'hr' });
    expect(hr.commands.length).toBeGreaterThanOrEqual(132);
    expect(commandSpec('hr.person.feishu-source.sync.status').scope).toBe('hr:person:read');
    expect(commandSpec('hr.onboarding-material.offer-sources.sync.status').scope).toBe(
      'hr:onboarding-material:read',
    );
    expect(commandSpec('hr.onboarding.company-account.request').async_mode).toBe('job');
    expect(commandSpec('hr.onboarding.register').confirmation_mode).toBe('session');
    expect(commandSpec('hr.historical-contract.create').transport).toBe('multipart');
    expect(commandSpec('hr.historical-contract.create').binary_spec?.file_optional).toBe(true);
    expect(commandSpec('hr.onboarding-material.attachment-corrections.create').transport).toBe('multipart');
    expect(commandSpec('hr.onboarding-material.attachment-corrections.create').binary_spec?.file_optional).toBeUndefined();

    const restricted = [
      'hr:bank-account:read',
      'hr:onboarding-material:sensitive:read',
      'hr:candidate:attachment:read',
      'hr:person:attachment:read',
    ];
    for (const preset of manifest.scope_presets ?? []) {
      for (const scope of restricted) {
        expect(preset.scopes).not.toContain(scope);
      }
    }
  });

  it('parses and executes hr +person-brief and hr +onboarding-today shortcuts without restricted scopes', async () => {
    const briefCmd = parseCommand(['hr', '+person-brief', '--id', '42']);
    expect(briefCmd.path).toEqual(['hr', '+person-brief']);
    expect(briefCmd.params).toEqual({ id: 42 });

    const called: Array<[string, Record<string, unknown>]> = [];
    const brief = await shortcut('+person-brief', briefCmd.params, async (id, params) => {
      called.push([id, params]);
      return { ok: true };
    });
    expect(brief.partial).toBe(false);
    expect(called.map(([id]) => id)).toEqual([
      'hr.person.get',
      'hr.person.assignments.list',
      'hr.person.onboarding-work-locations',
    ]);
    expect(called.map(([id]) => id)).not.toContain('hr.person.bank-accounts');

    const todayCmd = parseCommand(['hr', '+onboarding-today', '--day', '2026-12-10']);
    expect(todayCmd.params).toEqual({ day: '2026-12-10' });
    const todayCalls: string[] = [];
    const today = await shortcut('+onboarding-today', todayCmd.params, async (id) => {
      todayCalls.push(id);
      return { items: [] };
    });
    expect(today.partial).toBe(false);
    expect(todayCalls).toEqual([
      'hr.onboarding.page',
      'hr.candidate.arrivals',
      'hr.training-checkout.list',
    ]);
  });

  it('validates optional file on historical contract create vs required file on attachment correction', () => {
    const parsedNoFile = parseCommand([
      'hr',
      'historical-contract',
      'create',
      '--person-id',
      '1',
      '--request-key',
      '11111111-1111-4111-8111-111111111111',
      '--reason',
      'paper contract archive',
      '--dry-run',
    ]);
    expect(parsedNoFile.id).toBe('hr.historical-contract.create');

    expect(() =>
      parseCommand([
        'hr',
        'onboarding-material',
        'attachment-corrections',
        'create',
        '--intake-id',
        '1',
        '--field',
        'identity_file',
        '--expected-version',
        '1',
        '--reason',
        'reupload',
        '--request-id',
        '11111111-1111-4111-8111-111111111111',
      ]),
    ).toThrow();
  });
});
