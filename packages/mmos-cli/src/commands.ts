import { readFileSync } from 'node:fs';
import { isDeepStrictEqual } from 'node:util';
import { CliError } from './runtime/output.js';

interface Field {
  $ref?: string;
  const?: unknown;
  type?: string;
  anyOf?: Field[];
  enum?: unknown[];
  minimum?: number;
  maximum?: number;
  exclusiveMinimum?: number;
  maxLength?: number;
  minLength?: number;
  pattern?: string;
  format?: string;
  items?: Field;
  properties?: Record<string, Field>;
  required?: string[];
  additionalProperties?: boolean;
  minItems?: number;
  maxItems?: number;
}
interface CommandSpec {
  command_id: string;
  scope: string;
  cli_path: string[];
  operation_revision: string;
  pagination_mode: string;
  risk?: string;
  availability?: string;
  confirmation_mode?: string;
  reason?: string | null;
  reason_code?: string | null;
  transport?: string;
  idempotency_mode?: string;
  idempotency_key_schema?: Field | null;
  domain_idempotency_key?: { parameter: string; mapping: string; must_match: boolean } | null;
  input_schema: { properties: Record<string, Field>; required?: string[]; $defs?: Record<string, Field> };
}
// The build copies the server-owned contract. Source execution is used by Vitest only.
const manifestUrl = new URL(import.meta.url.includes('/dist/') ? './manifest.json' : '../../../contracts/cli/manifest.json', import.meta.url);
export const manifest = JSON.parse(readFileSync(manifestUrl, 'utf8')) as { contract_version: string; commands: CommandSpec[] };

export function commandSpec(id: string): CommandSpec {
  const spec = manifest.commands.find(command => command.command_id === id);
  if (!spec) throw new CliError('UNKNOWN_COMMAND', 2, 'Use schema to list available operation IDs');
  return spec;
}
function resolvedField(field: Field, schema: CommandSpec['input_schema']): Field {
  if (!field.$ref) return field;
  const name = field.$ref.replace('#/$defs/', '');
  const resolved = schema.$defs?.[name];
  if (!resolved) throw new CliError('UNSUPPORTED_SCHEMA', 6);
  return resolved;
}
function parameterType(field: Field, schema: CommandSpec['input_schema']): string | undefined {
  const resolved = resolvedField(field, schema);
  return resolved.anyOf ? parameterType(resolved.anyOf.find(option => option.type !== 'null')!, schema) : resolved.type;
}
function matchesField(field: Field, value: unknown, schema: CommandSpec['input_schema']): boolean {
  const resolved = resolvedField(field, schema);
  if (resolved.anyOf) return resolved.anyOf.some(option => matchesField(option, value, schema));
  if (resolved.enum && !resolved.enum.includes(value)) return false;
  if (Object.hasOwn(resolved, 'const') && value !== resolved.const) return false;
  switch (resolved.type) {
    case 'null': return value === null;
    case 'boolean': return typeof value === 'boolean';
    case 'integer': return Number.isSafeInteger(value) &&
      (resolved.minimum === undefined || (value as number) >= resolved.minimum) &&
      (resolved.maximum === undefined || (value as number) <= resolved.maximum) &&
      (resolved.exclusiveMinimum === undefined || (value as number) > resolved.exclusiveMinimum);
    case 'number': return typeof value === 'number' && Number.isFinite(value) &&
      (resolved.minimum === undefined || value >= resolved.minimum) && (resolved.maximum === undefined || value <= resolved.maximum) &&
      (resolved.exclusiveMinimum === undefined || value > resolved.exclusiveMinimum);
    case 'array': return Array.isArray(value) && (resolved.minItems === undefined || value.length >= resolved.minItems) &&
      (resolved.maxItems === undefined || value.length <= resolved.maxItems) && value.every(item => !resolved.items || matchesField(resolved.items, item, schema));
    case 'object': {
      if (!value || typeof value !== 'object' || Array.isArray(value)) return false;
      const object = value as Record<string, unknown>;
      return (resolved.required ?? []).every(key => Object.hasOwn(object, key)) && Object.entries(object).every(([key, item]) =>
        resolved.properties?.[key] ? matchesField(resolved.properties[key], item, schema) : resolved.additionalProperties !== false);
    }
    case 'string': return typeof value === 'string' && (resolved.maxLength === undefined || value.length <= resolved.maxLength) &&
      (resolved.minLength === undefined || value.length >= resolved.minLength) && (!resolved.pattern || new RegExp(resolved.pattern).test(value)) &&
      (resolved.format !== 'uuid' || /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i.test(value));
    default: throw new CliError('UNSUPPORTED_SCHEMA', 6);
  }
}
export function validateParams(id: string, params: unknown): asserts params is Record<string, unknown> {
  const schema = commandSpec(id).input_schema;
  if (!params || typeof params !== 'object' || Array.isArray(params)) throw new CliError('INVALID_PARAMS');
  const object = params as Record<string, unknown>;
  for (const required of schema.required ?? []) {
    if (!Object.hasOwn(object, required)) throw new CliError('MISSING_PARAMETER', 2, `Required parameter ${required}`);
  }
  for (const [key, value] of Object.entries(object)) {
    const field = schema.properties[key];
    if (!field) throw new CliError('UNKNOWN_PARAMETER', 2, `Unknown parameter ${key}`);
    if (!matchesField(field, value, schema)) throw new CliError('INVALID_PARAMETER', 2, `Invalid parameter ${key}`);
  }
}

export interface Parsed {
  path: string[]; id?: string; params: Record<string, unknown>;
  flags: Record<string, string | boolean>; format: string;
}
const booleanFlags = new Set(['json', 'dry-run', 'page-all', 'no-wait', 'help', 'version', 'overwrite']);
const valueFlags = new Set(['profile', 'format', 'data', 'limit', 'max-pages', 'id', 'project-id', 'offset', 'search', 'url', 'request-id', 'output', 'idempotency-key', 'command-id', 'scopes', 'decision']);
const globalFlags = ['profile', 'json', 'format', 'help', 'version'];
export function parseCommand(argv: string[]): Parsed {
  const flags: Parsed['flags'] = {};
  const fieldFlags = new Map(manifest.commands.flatMap(command => Object.entries(command.input_schema.properties).map(([key, field]) => [key.replaceAll('_', '-'), parameterType(field, command.input_schema)] as const)));
  const path: string[] = [];
  for (let i = 0; i < argv.length; i++) {
    const argument = argv[i];
    if (!argument.startsWith('--')) { path.push(argument); continue; }
    const name = argument.slice(2);
    if (Object.hasOwn(flags, name)) throw new CliError('DUPLICATE_FLAG');
    if (name === 'version' && argv[i + 1] && !argv[i + 1].startsWith('--')) flags[name] = argv[++i];
    else if (booleanFlags.has(name)) flags[name] = true;
    else if (fieldFlags.get(name) === 'boolean') {
      const value = argv[i + 1];
      flags[name] = value === 'true' || value === 'false' ? argv[++i] === 'true' : true;
    }
    else if ((valueFlags.has(name) || fieldFlags.has(name)) && argv[i + 1] && !argv[i + 1].startsWith('--')) flags[name] = argv[++i];
    else throw new CliError('INVALID_FLAG', 2, `Invalid flag ${name}`);
  }
  const format = String(flags.format ?? 'json');
  if (!['json', 'table'].includes(format) || (flags.json && flags.format)) throw new CliError('INVALID_FORMAT');
  if (flags.help || flags.version === true) return { path, params: {}, flags, format };
  let id: string | undefined;
  let allowed: string[] = [];
  if (path[0] === 'call' && path.length === 2) id = commandSpec(path[1]).command_id;
  else id = manifest.commands.find(command => command.cli_path.join(' ') === path.join(' '))?.command_id;
  const params: Record<string, unknown> = {};
  if (id) {
    if (commandSpec(id).transport === 'multipart' && flags.data !== undefined) throw new CliError('MULTIPART_REQUIRED', 2, 'Use multipart upload flags --project-id ID --purpose PURPOSE --file PATH --idempotency-key KEY');
    const properties = commandSpec(id).input_schema.properties;
    allowed = ['data', 'dry-run', ...Object.keys(properties).map(key => key.replaceAll('_', '-'))];
    if (commandSpec(id).pagination_mode === 'offset') allowed.push('page-all', 'max-pages');
    for (const [name, field] of Object.entries(properties)) {
      const value = flags[name.replaceAll('_', '-')];
      const actualType = parameterType(field, commandSpec(id).input_schema);
      if (value === undefined) continue;
      if (actualType === 'array' || actualType === 'object') {
        try { params[name] = JSON.parse(String(value)); }
        catch { throw new CliError('INVALID_PARAMETER', 2, `Invalid parameter ${name}`); }
      } else params[name] = actualType === 'integer' ? (/^-?\d+$/.test(String(value)) ? Number(value) : NaN) : value;
    }
    if (commandSpec(id).risk === 'write') allowed.push('idempotency-key');
    if (id === 'file.download') allowed.push('output', 'overwrite');
    if (commandSpec(id).domain_idempotency_key && flags['idempotency-key'] !== undefined) {
      const domainKey = commandSpec(id).domain_idempotency_key!.parameter;
      params[domainKey] = flags['idempotency-key'];
    }
    if (!flags.data) validateParams(id, params);
  } else {
    const key = path.slice(0, 2).join(' ');
    if (key === 'project +brief' && path.length === 2) {
      allowed = ['id'];
      if (!/^\d+$/.test(String(flags.id)) || !Number.isSafeInteger(Number(flags.id)) || Number(flags.id) < 1) throw new CliError('INVALID_PARAMETER');
      params.id = Number(flags.id);
    } else if (key === 'work +today' && path.length === 2) { /* no arguments */ }
    else if (path[0] === 'schema' && path.length <= 2) { if (path[1]) commandSpec(path[1]); }
    else if (['whoami', 'doctor', 'capabilities'].includes(path[0]) && path.length === 1) { /* no command flags */ }
    else if (key === 'profile add' && path.length === 3) allowed = ['url'];
    else if (key === 'profile use' && path.length === 3) { /* positional name */ }
    else if (key === 'profile list' && path.length === 2) { /* no arguments */ }
    else if (key === 'auth login' && path.length === 2) allowed = ['no-wait', 'scopes'];
    else if (key === 'file upload-result' && path.length === 2) {
      allowed = ['idempotency-key'];
      const spec = commandSpec('file.upload');
      if (!spec.idempotency_key_schema || !matchesField(spec.idempotency_key_schema, flags['idempotency-key'], spec.input_schema)) throw new CliError('INVALID_IDEMPOTENCY_KEY');
    }
    else if (key === 'operation plan' && path.length === 2) {
      allowed = ['command-id', 'data', 'dry-run'];
      if (typeof flags['command-id'] !== 'string') throw new CliError('MISSING_PARAMETER');
      id = commandSpec(flags['command-id']).command_id;
      if (!flags.data) validateParams(id, params);
    }
    else if (['operation get', 'operation execute'].includes(key) && path.length === 2) {
      allowed = key === 'operation get' ? ['id'] : ['id', 'idempotency-key'];
      if (typeof flags.id !== 'string' || !/^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i.test(flags.id)) throw new CliError('INVALID_PARAMETER');
      if (key === 'operation execute' && (typeof flags['idempotency-key'] !== 'string' || !/^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$/.test(flags['idempotency-key']))) throw new CliError('INVALID_IDEMPOTENCY_KEY');
    }
    else if (key === 'approval review' && path.length === 2) {
      allowed = ['task-id', 'decision', 'version', 'reason', 'period-start', 'period-end'];
      if (!['approve','return'].includes(String(flags.decision))) throw new CliError('INVALID_PARAMETER');
      for (const name of ['task-id','version']) {
        if (!/^\d+$/.test(String(flags[name])) || !Number.isSafeInteger(Number(flags[name])) || Number(flags[name]) < 1) throw new CliError('INVALID_PARAMETER');
        params[name.replaceAll('-','_')] = Number(flags[name]);
      }
      for (const name of ['reason','period-start','period-end']) if (flags[name] !== undefined) params[name.replaceAll('-','_')] = flags[name];
    }
    else if (key === 'operation result' && path.length === 2) {
      allowed = ['command-id', 'idempotency-key'];
      if (typeof flags['command-id'] !== 'string' || commandSpec(flags['command-id']).risk !== 'write' || typeof flags['idempotency-key'] !== 'string') throw new CliError('MISSING_PARAMETER');
      const spec = commandSpec(flags['command-id']);
      if (!spec.idempotency_key_schema || !matchesField(spec.idempotency_key_schema, flags['idempotency-key'], spec.input_schema)) throw new CliError('INVALID_IDEMPOTENCY_KEY');
    }
    else if (key === 'auth wait' && path.length === 2) allowed = ['request-id'];
    else if (['auth status', 'auth logout', 'skills list'].includes(key) && path.length === 2) { /* no arguments */ }
    else if (key === 'skills read' && path.length === 3) { /* positional skill */ }
    else throw new CliError('UNKNOWN_COMMAND');
  }
  for (const flag of Object.keys(flags)) {
    if (![...globalFlags, ...allowed].includes(flag)) throw new CliError('UNSUPPORTED_FLAG', 2, `Unsupported flag ${flag}`);
  }
  if (flags['max-pages'] !== undefined && (!/^\d+$/.test(String(flags['max-pages'])) || Number(flags['max-pages']) < 1 || Number(flags['max-pages']) > 100)) throw new CliError('INVALID_MAX_PAGES');
  return { path, id, params, flags, format };
}

export function mergePayload(command: Parsed, payload: unknown): Record<string, unknown> {
  if (!command.id) throw new CliError('UNKNOWN_COMMAND');
  if (!payload || typeof payload !== 'object' || Array.isArray(payload)) throw new CliError('INVALID_PARAMS');
  const merged: Record<string, unknown> = { ...payload };
  for (const [key, value] of Object.entries(command.params)) {
    if (Object.hasOwn(merged, key) && !isDeepStrictEqual(merged[key], value)) throw new CliError('PARAMETER_CONFLICT', 2, `Conflicting parameter ${key}`);
    merged[key] = value;
  }
  validateParams(command.id, merged);
  return merged;
}

export function invocationPayload(command: Parsed, params: Record<string, unknown>) {
  const spec = commandSpec(command.id!);
  if (spec.risk !== 'write') return { params, operation_revision: spec.operation_revision };
  const domainParameter = spec.domain_idempotency_key?.parameter;
  const supplied = command.flags['idempotency-key'];
  const embedded = domainParameter ? params[domainParameter] : undefined;
  if (supplied !== undefined && embedded !== undefined && supplied !== embedded) throw new CliError('IDEMPOTENCY_KEY_CONFLICT');
  const key = supplied ?? embedded;
  if (!spec.idempotency_key_schema || !matchesField(spec.idempotency_key_schema, key, spec.input_schema)) throw new CliError('INVALID_IDEMPOTENCY_KEY');
  return { params, operation_revision: spec.operation_revision, idempotency_key: key };
}
