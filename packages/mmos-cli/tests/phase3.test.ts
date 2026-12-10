import { describe, expect, it } from 'vitest';
import {
  commandSpec,
  filterManifest,
  manifest,
  parseCommand,
  validateParams,
} from '../src/commands.js';
import { requireConfirmation } from '../src/operations.js';
import { CliError } from '../src/runtime/output.js';

describe('Phase 3 Approval Governance, Organization & Payroll CLI contract', () => {
  it('registers all 445+ commands with unique cli_path and supported schemas', () => {
    expect(manifest.commands.length).toBeGreaterThanOrEqual(445);
    const seenPaths = new Set<string>();
    for (const spec of manifest.commands) {
      const joined = spec.cli_path.join(' ');
      expect(seenPaths.has(joined), `duplicate cli_path: ${joined}`).toBe(false);
      seenPaths.add(joined);
      try {
        validateParams(spec.command_id, {});
      } catch (error) {
        expect(error).toBeInstanceOf(CliError);
        expect((error as CliError).code).not.toBe('UNSUPPORTED_SCHEMA');
      }
    }
  });

  it('filters approval, organization, and payroll domains with expected counts and gating', () => {
    expect(filterManifest({ domain: 'approval', list: true }).items.length).toBe(36);
    expect(filterManifest({ domain: 'organization', list: true }).items.length).toBe(30);
    expect(filterManifest({ domain: 'payroll', list: true }).items.length).toBe(13);

    const payrollUpload = commandSpec('payroll.position-cost.import.upload');
    expect(payrollUpload.transport).toBe('multipart');

    for (const sensitiveId of [
      'approval.subproject.approve',
      'approval.output-backfill.approve',
      'approval.attendance-month.approve',
      'approval.quotation-amendment.approve',
      'approval.contract-renewal.approve',
      'approval.recruitment-request.approve',
      'approval.routing.save',
      'approval.reassignment.save',
      'approval.quotation-policy.save',
      'org.structure.department.delete',
      'org.work-location.delete',
      'org.calendar.annual.apply',
      'payroll.cost-grade-rates.update',
      'payroll.position-cost.batch.apply',
    ]) {
      expect(commandSpec(sensitiveId).confirmation_mode).toBe('session');
      expect(() => requireConfirmation(sensitiveId)).toThrow(CliError);
    }
  });

  it('parses Phase 3 commands cleanly', () => {
    const inbox = parseCommand(['approval', 'pending-inbox', '--limit', '20']);
    expect(inbox.id).toBe('approval.pending-inbox');
    expect(inbox.params).toEqual({ limit: 20 });

    const cal = parseCommand([
      'org', 'calendar', 'list',
      '--company-id', '1',
      '--date-from', '2026-12-01',
      '--date-to', '2026-12-31',
    ]);
    expect(cal.id).toBe('org.calendar.list');
    expect(cal.params).toEqual({ company_id: 1, date_from: '2026-12-01', date_to: '2026-12-31' });

    const upload = parseCommand([
      'payroll', 'position-cost', 'import', 'upload',
      '--file', '/tmp/costs.csv',
      '--idempotency-key', 'pc-up-1',
    ]);
    expect(upload.id).toBe('payroll.position-cost.import.upload');
    expect(upload.params).toEqual({ file: '/tmp/costs.csv' });
  });
});
