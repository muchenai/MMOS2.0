import { CliError } from './runtime/output.js';

interface Part {
  status: 'ok' | 'forbidden' | 'not_applicable' | 'unavailable' | 'error';
  read_at: string;
  version?: unknown;
  data?: unknown;
  error_code?: string;
}
type Query = (id: string, params: Record<string, unknown>) => Promise<unknown>;

const FATAL_SHORTCUT_ERROR_CODES = new Set([
  'SECURE_STORE_UNSUPPORTED',
  'SECURE_STORE_UNAVAILABLE',
  'SECURE_STORE_FAILED',
  'CREDENTIAL_LOCKED',
  'LOCAL_STATE_INVALID',
]);

export async function shortcut(
  kind: string,
  params: Record<string, unknown>,
  query: Query,
): Promise<{ partial: boolean; parts: Record<string, Part> }> {
  const parts: Record<string, Part> = {};
  let partial = false;
  const read = async (
    name: string,
    command: string,
    values: Record<string, unknown>,
    required = false,
  ) => {
    try {
      const data = await query(command, values);
      const object = data as {
        version?: unknown;
        partial?: boolean;
        truncated?: boolean;
        has_more?: boolean;
        total?: unknown;
        items?: unknown;
      };
      parts[name] = {
        status: 'ok',
        read_at: new Date().toISOString(),
        data,
        ...(object?.version === undefined ? {} : { version: object.version }),
      };
      const pageTruncated =
        typeof object?.total === 'number' &&
        Array.isArray(object?.items) &&
        object.items.length < object.total;
      if (object?.partial === true || object?.truncated || object?.has_more || pageTruncated) partial = true;
      return data;
    } catch (error) {
      if (
        error instanceof CliError &&
        (error.exitCode === 3 || FATAL_SHORTCUT_ERROR_CODES.has(error.code))
      ) {
        throw error;
      }
      if (required) throw error;
      const known = error as CliError;
      let status: Part['status'] = 'error';
      if (known.exitCode === 4) status = 'forbidden';
      else if (['UNKNOWN_COMMAND', 'CLI_UNAVAILABLE', 'COMMAND_NOT_ENABLED'].includes(known.code)) status = 'unavailable';
      parts[name] = {
        status,
        read_at: new Date().toISOString(),
        error_code: known.code ?? 'READ_FAILED',
      };
      partial = true;
    }
  };
  if (kind === 'project') {
    const project = await read('project', 'project.get', { id: params.id }, true) as {
      project_type: string;
      non_applicable_stages: string[];
    };
    if (project.project_type === 'SUBPROJECT' || project.non_applicable_stages?.some(stage => stage.toLowerCase() === 'trial')) {
      parts.trial = { status: 'not_applicable', read_at: new Date().toISOString() };
    } else {
      await read('trial', 'trial.get', { project_id: params.id });
    }
    await read('quotation', 'quotation.context', { project_id: params.id });
    await read('acceptance', 'acceptance.list', { project_id: params.id, limit: 20 });
    await read('settlement', 'settlement.summary', { project_id: params.id });
  } else if (kind === 'output') {
    const projectId = params.project_id;
    const range: Record<string, unknown> = { project_id: projectId };
    if (params.date_from !== undefined) range.date_from = params.date_from;
    if (params.date_to !== undefined) range.date_to = params.date_to;
    await read('config', 'output.config.get', { project_id: projectId });
    await read('summary', 'output.summary', range);
    await read('metrics', 'output.metrics.get', range);
    await read('jobs', 'output.jobs.list', { project_id: projectId, limit: 10 });
    await read('data_issues', 'output.metrics.data-issues', { ...range, limit: 10 });
  } else if (kind === 'attendance') {
    const filter: Record<string, unknown> = { month: params.month, limit: 20 };
    if (params.owner_pm_id !== undefined) filter.owner_pm_id = params.owner_pm_id;
    await read('capabilities', 'attendance.months.capabilities', {});
    await read('months', 'attendance.months.list', filter);
    await read('summary', 'attendance.months.summary', filter);
    await read('duplicates', 'attendance.months.duplicates', { month: params.month, limit: 20 });
  } else if (kind === 'operating') {
    await read('capabilities', 'operating.capabilities', {});
    await read('dashboard', 'operating.dashboard.read', params);
    await read('issues', 'operating.issues', { limit: 20 });
    await read('unsubmitted', 'operating.unsubmitted.list', { limit: 20 });
  } else if (kind === 'finance') {
    const range: Record<string, unknown> = {};
    if (params.date_from !== undefined) range.date_from = params.date_from;
    if (params.date_to !== undefined) range.date_to = params.date_to;
    await read('cash_overview', 'cash.overview', range);
    await read('cash_summary', 'cash-journal.summary', {});
    await read('bank_balances', 'bank.balances', range);
    await read('invoices_summary', 'settlement.invoices.summary', {});
    await read('receivables_summary', 'settlement.receivables.summary', {});
    await read('invoice_matters', 'finance.invoice-matters.list', { limit: 20 });
  } else if (kind === 'customer') {
    const customerId = params.id;
    await read('customer', 'customer.get', { customer_id: customerId }, true);
    await read('companies', 'customer-company.list', { customer_id: customerId, limit: 20 });
    await read('contacts', 'customer-contact.list', { customer_id: customerId, limit: 20 });
    await read('projects', 'customer-projects.list', { customer_id: customerId, limit: 20 });
  } else if (kind === '+person-brief') {
    const personId = params.id;
    await read('person', 'hr.person.get', { person_id: personId }, true);
    await read('assignments', 'hr.person.assignments.list', { person_id: personId });
    await read('work_locations', 'hr.person.onboarding-work-locations', { person_id: personId });
  } else if (kind === '+onboarding-today') {
    const arrivalParams: Record<string, unknown> = {};
    if (params.day !== undefined) arrivalParams.day = params.day;
    await read('onboarding_page', 'hr.onboarding.page', { page: 1, page_size: 20 });
    await read('arrivals', 'hr.candidate.arrivals', arrivalParams);
    await read('checkouts', 'hr.training-checkout.list', { page: 1, page_size: 20 });
  } else {
    await read('approval', 'approval.list', { tab: 'PENDING', limit: 20 });
    await read('summary', 'project.summary', {});
  }
  return { partial, parts };
}
