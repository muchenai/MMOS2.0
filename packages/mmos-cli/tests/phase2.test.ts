import { describe, expect, it } from 'vitest';
import {
  commandSpec,
  filterManifest,
  manifest,
  parseCommand,
  validateParams,
} from '../src/commands.js';
import { requireConfirmation, requireEnabled } from '../src/operations.js';
import { shortcut } from '../src/shortcuts.js';
import { CliError } from '../src/runtime/output.js';

describe('Phase 2 Finance, Banking & Customer CRM CLI contract', () => {
  it('registers all 375 commands with unique cli_path and supported schemas', () => {
    expect(manifest.commands.length).toBeGreaterThanOrEqual(375);
    const seenPaths = new Set<string>();
    for (const spec of manifest.commands) {
      const joined = spec.cli_path.join(' ');
      expect(seenPaths.has(joined), `duplicate cli_path: ${joined}`).toBe(false);
      seenPaths.add(joined);
      // Verify schema parser never throws UNSUPPORTED_SCHEMA for any registered command
      try {
        validateParams(spec.command_id, {});
      } catch (error) {
        expect(error).toBeInstanceOf(CliError);
        expect((error as CliError).code).not.toBe('UNSUPPORTED_SCHEMA');
      }
    }
  });

  it('filters settlement and customer groups and detects multipart/download/retired metadata', () => {
    const settlement = filterManifest({ domain: 'settlement', list: true });
    expect(settlement.items.length).toBeGreaterThanOrEqual(90);

    const customer = filterManifest({ domain: 'customer', list: true });
    expect(customer.items.length).toBeGreaterThanOrEqual(27);

    const preview = commandSpec('bank-import.preview');
    expect(preview.transport).toBe('multipart');
    expect(preview.binary_spec?.file_field).toBe('file');

    const sourceDl = commandSpec('bank-import.source.download');
    expect(sourceDl.transport).toBe('download');

    const invoiceCreate = commandSpec('billing-application.invoice.create');
    expect(invoiceCreate.confirmation_mode).toBe('session');
    expect(() => requireConfirmation('billing-application.invoice.create')).toThrow(CliError);

    const retired = commandSpec('cash-balance.opening.preview');
    expect(retired.availability).toBe('not_enabled');
    expect(retired.reason_code).toBe('BANK_ACCOUNT_OPENING_REQUIRED');
    expect(() => requireEnabled('cash-balance.opening.preview')).toThrow(CliError);
  });

  it('parses Phase 2 commands and shortcuts cleanly', () => {
    const bankImport = parseCommand([
      'bank-import', 'preview',
      '--account-id', '7',
      '--file', '/tmp/statement.xlsx',
      '--idempotency-key', 'bi-key-1',
    ]);
    expect(bankImport.id).toBe('bank-import.preview');
    expect(bankImport.params).toEqual({ account_id: 7, file: '/tmp/statement.xlsx' });

    const financeOverview = parseCommand([
      'finance', '+overview', '--date-from', '2026-12-01', '--date-to', '2026-12-10',
    ]);
    expect(financeOverview.path).toEqual(['finance', '+overview']);
    expect(financeOverview.params).toEqual({ date_from: '2026-12-01', date_to: '2026-12-10' });

    const customerBrief = parseCommand(['customer', '+brief', '--id', '42']);
    expect(customerBrief.path).toEqual(['customer', '+brief']);
    expect(customerBrief.params).toEqual({ id: 42 });
  });

  it.each([false, true])('propagates the completeness of successful finance totals (partial=%s)', async (partial) => {
    const totals = { month_issued_amount: '10.00', partial };
    const result = await shortcut('finance', {}, async (id) =>
      id === 'settlement.invoices.summary' ? totals : { partial: false },
    );
    expect(result.partial).toBe(partial);
    expect(result.parts.invoices_summary).toMatchObject({ status: 'ok', data: totals });
  });

  it('runs finance +overview and customer +brief shortcuts with partial resilience', async () => {
    const calls: string[] = [];
    const fin = await shortcut('finance', { date_from: '2026-12-01' }, async (id) => {
      calls.push(id);
      if (id === 'bank.balances') throw new CliError('FORBIDDEN', 4);
      return { ok: true };
    });
    expect(calls).toEqual([
      'cash.overview',
      'cash-journal.summary',
      'bank.balances',
      'settlement.invoices.summary',
      'settlement.receivables.summary',
      'finance.invoice-matters.list',
    ]);
    expect(fin.partial).toBe(true);
    expect(fin.parts.bank_balances.status).toBe('forbidden');
    expect(fin.parts.cash_overview.status).toBe('ok');

    const custCalls: string[] = [];
    const cust = await shortcut('customer', { id: 9 }, async (id) => {
      custCalls.push(id);
      return { id: 9, version: 2 };
    });
    expect(custCalls).toEqual([
      'customer.get',
      'customer-company.list',
      'customer-contact.list',
      'customer-projects.list',
    ]);
    expect(cust.partial).toBe(false);
    expect(cust.parts.customer.version).toBe(2);
  });
});
