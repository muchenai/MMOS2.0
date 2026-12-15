import { readFile } from 'node:fs/promises';
import { describe, expect, test } from 'vitest';
import {
  expandRequestedScopes,
  filterManifest,
  isDownloadSpec,
  listScopes,
  manifest,
  parseCommand,
  type CommandSpec,
  type Field,
} from '../src/commands.js';
import { shortcut } from '../src/shortcuts.js';

function assertSchemaSupported(field: Field, schema: CommandSpec['input_schema'], trail: string): void {
  const resolved = field.$ref
    ? schema.$defs?.[field.$ref.replace('#/$defs/', '')]
    : field;
  expect(resolved, `Unresolved $ref at ${trail}`).toBeDefined();
  if (!resolved) return;
  if (resolved.allOf) {
    for (const option of resolved.allOf) assertSchemaSupported(option, schema, `${trail}.allOf`);
    return;
  }
  if (resolved.anyOf) {
    for (const option of resolved.anyOf) assertSchemaSupported(option, schema, `${trail}.anyOf`);
    return;
  }
  if (resolved.oneOf) {
    for (const option of resolved.oneOf) assertSchemaSupported(option, schema, `${trail}.oneOf`);
    return;
  }
  if (resolved.type === undefined) return; // unconstrained Any / {}
  expect(['null', 'boolean', 'integer', 'number', 'array', 'object', 'string']).toContain(resolved.type);
  if (resolved.type === 'array' && resolved.items) {
    assertSchemaSupported(resolved.items, schema, `${trail}[]`);
  }
  if (resolved.type === 'object') {
    for (const [k, prop] of Object.entries(resolved.properties ?? {})) {
      assertSchemaSupported(prop, schema, `${trail}.${k}`);
    }
    if (resolved.additionalProperties && typeof resolved.additionalProperties === 'object') {
      assertSchemaSupported(resolved.additionalProperties, schema, `${trail}.*`);
    }
  }
}

describe('Phase 1 Project Center CLI integration', () => {
  test('all 262 manifest commands have unique paths and supported input schemas', () => {
    expect(manifest.commands.length).toBeGreaterThanOrEqual(262);
    const paths = new Set<string>();
    for (const spec of manifest.commands) {
      const joined = spec.cli_path.join(' ');
      expect(paths.has(joined), `Duplicate cli_path ${joined}`).toBe(false);
      paths.add(joined);
      for (const [name, field] of Object.entries(spec.input_schema.properties)) {
        assertSchemaSupported(field, spec.input_schema, `${spec.command_id}.${name}`);
      }
    }
  });

  test('domain and group filtering covers all 5 Phase 1 project-center groups', () => {
    for (const group of ['project', 'execution', 'output', 'attendance', 'operating']) {
      const filtered = filterManifest({ domain: group, list: true });
      expect('items' in filtered && filtered.items.length > 0, `Empty group ${group}`).toBe(true);
    }
    const scopes = listScopes('attendance');
    expect(scopes.scopes.some(s => s.scope === 'part-time-settlement:identity:read')).toBe(true);
  });

  test('account login includes sensitive reads while read-only presets still exclude them', () => {
    expect(expandRequestedScopes()).toContain('part-time-settlement:identity:read');
    const reads = expandRequestedScopes(['all:read']);
    expect(reads).not.toContain('part-time-settlement:identity:read');
    expect(reads).not.toContain('iam:authorization:preview');
    expect(reads).not.toContain('requirement:write');
    expect(reads).toEqual(expect.arrayContaining(['output:read', 'attendance:read', 'operating:read', 'scheduling:read']));

    const preset = expandRequestedScopes(['attendance:read-all']);
    expect(preset).toContain('attendance:read');
    expect(preset).toContain('part-time-settlement:read');
    expect(preset).not.toContain('part-time-settlement:identity:read');

    const explicit = expandRequestedScopes(['attendance:read-all', 'part-time-settlement:identity:read']);
    expect(explicit).toContain('part-time-settlement:identity:read');
  });

  test('download and async job commands parse flags cleanly', () => {
    const dl = parseCommand([
      'project',
      'contract',
      'attachment',
      'download',
      '--contract-id',
      '9',
      '--attachment-id',
      '4',
      '--output',
      'contract.pdf',
    ]);
    expect(dl.id).toBe('project.contract.attachment.download');
    expect(dl.params).toEqual({ contract_id: 9, attachment_id: 4 });
    expect(dl.flags.output).toBe('contract.pdf');
    expect(isDownloadSpec(manifest.commands.find(c => c.command_id === dl.id)!)).toBe(true);

    const refresh = manifest.commands.find(c => c.command_id === 'part-time-settlement.refresh');
    expect(refresh?.async_mode).toBe('job');
  });

  test('Phase 1 shortcuts output +summary, attendance +month, and operating +dashboard parse and aggregate', async () => {
    const p1 = parseCommand(['output', '+summary', '--project-id', '7', '--date-from', '2026-11-01']);
    expect(p1.params).toEqual({ project_id: 7, date_from: '2026-11-01' });

    const p2 = parseCommand(['attendance', '+month', '--month', '2026-11', '--owner-pm-id', '3']);
    expect(p2.params).toEqual({ month: '2026-11', owner_pm_id: 3 });
    expect(() => parseCommand(['attendance', '+month', '--month', 'bad'])).toThrow();

    const p3 = parseCommand(['operating', '+dashboard', '--kind', 'month', '--pm-id', '5']);
    expect(p3.params).toEqual({ kind: 'month', pm_id: 5 });

    const called: string[] = [];
    const outputRes = await shortcut('output', p1.params, async (id) => {
      called.push(id);
      return { ok: true };
    });
    expect(outputRes.partial).toBe(false);
    expect(called).toEqual([
      'output.config.get',
      'output.summary',
      'output.metrics.get',
      'output.jobs.list',
      'output.metrics.data-issues',
    ]);

    const attCalled: string[] = [];
    const attRes = await shortcut('attendance', p2.params, async (id) => {
      attCalled.push(id);
      return { items: [], count: 0, has_more: false };
    });
    expect(attRes.partial).toBe(false);
    expect(attCalled).toEqual([
      'attendance.months.capabilities',
      'attendance.months.list',
      'attendance.months.summary',
      'attendance.months.duplicates',
    ]);

    const opCalled: string[] = [];
    const opRes = await shortcut('operating', p3.params, async (id) => {
      opCalled.push(id);
      return { items: [], count: 0, has_more: false };
    });
    expect(opRes.partial).toBe(false);
    expect(opCalled).toEqual([
      'operating.capabilities',
      'operating.dashboard.read',
      'operating.issues',
      'operating.unsubmitted.list',
    ]);
  });

  test('Phase 1 Skills exist and are readable', async () => {
    for (const skill of ['mmos-output', 'mmos-attendance', 'mmos-operating', 'mmos-scheduling']) {
      const content = await readFile(new URL(`../skills/${skill}/SKILL.md`, import.meta.url), 'utf8');
      expect(content).toContain(`name: ${skill}`);
    }
  });
});
