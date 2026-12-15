import { readFileSync } from 'node:fs';
import { isDeepStrictEqual } from 'node:util';
import { CliError } from './runtime/output.js';

export interface Field {
  $ref?: string;
  const?: unknown;
  type?: string;
  anyOf?: Field[];
  oneOf?: Field[];
  allOf?: Field[];
  enum?: unknown[];
  minimum?: number;
  maximum?: number;
  exclusiveMinimum?: number;
  exclusiveMaximum?: number;
  maxLength?: number;
  minLength?: number;
  pattern?: string;
  format?: string;
  items?: Field;
  properties?: Record<string, Field>;
  patternProperties?: Record<string, Field>;
  propertyNames?: Field;
  minProperties?: number;
  maxProperties?: number;
  required?: string[];
  additionalProperties?: boolean | Field;
  minItems?: number;
  maxItems?: number;
}
export interface DomainMeta {
  domain: string;
  label: string;
  order: number;
  command_count: number;
  available_count: number;
  not_enabled_count: number;
}
export interface ScopeMeta {
  scope: string;
  domain: string;
  domain_label: string;
  group: string;
  group_label: string;
  label: string;
  risk: string;
  confirmation_mode: string;
  availability: string;
  commands: string[];
}
export interface ScopePreset {
  name: string;
  label: string;
  group: string;
  risk: string;
  scopes: string[];
}
export interface CommandSpec {
  command_id: string;
  domain?: string;
  group?: string;
  title_zh?: string;
  scope: string;
  cli_path: string[];
  operation_revision: string;
  pagination_mode: string;
  risk?: string;
  availability?: string;
  confirmation_mode?: string;
  reason?: string | null;
  reason_code?: string | null;
  replacement_commands?: string[];
  transport?: string;
  async_mode?: string;
  binary_spec?: { file_field?: string; max_bytes?: number; file_optional?: boolean } | null;
  idempotency_mode?: string;
  idempotency_key_schema?: Field | null;
  domain_idempotency_key?: { parameter: string; mapping: string; must_match: boolean } | null;
  input_schema: { properties: Record<string, Field>; required?: string[]; $defs?: Record<string, Field> };
}
export interface Manifest {
  contract_version: string;
  domains?: DomainMeta[];
  scopes?: ScopeMeta[];
  scope_presets?: ScopePreset[];
  commands: CommandSpec[];
}
// The build copies the server-owned contract. Source execution is used by Vitest only.
const manifestUrl = new URL(import.meta.url.includes('/dist/') ? './manifest.json' : '../../../contracts/cli/manifest.json', import.meta.url);
export const manifest = JSON.parse(readFileSync(manifestUrl, 'utf8')) as Manifest;

export function commandSpec(id: string): CommandSpec {
  const spec = manifest.commands.find(command => command.command_id === id);
  if (!spec) throw new CliError('UNKNOWN_COMMAND', 2, 'Use schema to list available operation IDs');
  return spec;
}
function hasReplacements(spec: CommandSpec): spec is CommandSpec & { replacement_commands: string[] } {
  return spec.availability === 'not_enabled' && Boolean(spec.replacement_commands?.length);
}

export function disabledHint(spec: CommandSpec): string {
  const reason = `${spec.reason_code}: ${spec.reason}`;
  return hasReplacements(spec)
    ? `${reason} 正式入口：${spec.replacement_commands.join('、')}。查看新参数：mmos-cli schema ${spec.command_id} --replacements`
    : reason;
}

export function replacementGuide(specs: CommandSpec[]) {
  const items = [];
  for (const spec of specs) {
    if (!hasReplacements(spec)) continue;
    const replacements = spec.replacement_commands.map(id => {
      const target = commandSpec(id);
      return {
        command_id: id,
        cli_path: target.cli_path.join(' '),
        title_zh: target.title_zh,
        risk: target.risk,
        scope: target.scope,
        confirmation_mode: target.confirmation_mode,
        idempotency_mode: target.idempotency_mode,
        required: target.input_schema.required ?? [],
        schema_command: `mmos-cli schema ${id}`,
      };
    });
    items.push({ command_id: spec.command_id, reason_code: spec.reason_code, reason: spec.reason, replacements });
  }
  return { count: items.length, items };
}

export function isDownloadSpec(spec: CommandSpec): boolean {
  return spec.transport === 'download' || spec.transport === 'export' || spec.command_id === 'file.download';
}
export function expandRequestedScopes(requested?: string[]): string[] {
  if (requested === undefined) {
    // Consent can narrow these scopes. The server checks the employee's current permissions on every call.
    const enabled = (manifest.scopes ?? []).filter(item => item.availability === 'available');
    if (!enabled.length) throw new CliError('INVALID_SCOPE', 2, '当前契约没有可用的 CLI 权限');
    return enabled.map(item => item.scope);
  }
  const presets = new Map((manifest.scope_presets ?? []).map(preset => [preset.name, preset.scopes]));
  const known = new Set(manifest.commands.map(command => command.scope));
  const expanded: string[] = [];
  for (const raw of requested) {
    const token = raw.trim();
    if (!token) throw new CliError('INVALID_SCOPE');
    const presetScopes = presets.get(token);
    if (presetScopes) {
      for (const scope of presetScopes) expanded.push(scope);
    } else if (known.has(token)) {
      expanded.push(token);
    } else {
      throw new CliError('INVALID_SCOPE', 2, `Unknown scope or preset: ${token}`);
    }
  }
  if (!expanded.length) throw new CliError('INVALID_SCOPE');
  return [...new Set(expanded)];
}
export function filterManifest(options: { domain?: string; search?: string; list?: boolean; replacements?: boolean }) {
  const domain = options.domain?.trim().toLowerCase();
  const search = options.search?.trim().toLowerCase();
  const filtered = manifest.commands.filter(spec => {
    if (domain && spec.domain?.toLowerCase() !== domain && spec.group?.toLowerCase() !== domain) return false;
    if (search) {
      const haystack = `${spec.command_id} ${spec.cli_path.join(' ')} ${spec.scope} ${spec.title_zh ?? ''}`.toLowerCase();
      if (!haystack.includes(search)) return false;
    }
    return true;
  });
  if (options.replacements) return replacementGuide(filtered);
  if (options.list) {
    return {
      contract_version: manifest.contract_version,
      count: filtered.length,
      items: filtered.map(spec => ({
        command_id: spec.command_id,
        cli_path: spec.cli_path.join(' '),
        domain: spec.domain ?? 'annotation',
        group: spec.group ?? '',
        title_zh: spec.title_zh ?? '',
        scope: spec.scope,
        risk: spec.risk ?? 'read',
        confirmation_mode: spec.confirmation_mode ?? 'none',
        transport: spec.transport ?? 'json',
        availability: spec.availability ?? 'available',
      })),
    };
  }
  return {
    ...manifest,
    commands: filtered,
  };
}
export function listScopes(domain?: string) {
  const filter = domain?.trim().toLowerCase();
  const scopes = (manifest.scopes ?? []).filter(item =>
    !filter || item.domain.toLowerCase() === filter || item.group.toLowerCase() === filter,
  );
  const presets = (manifest.scope_presets ?? []).filter(preset =>
    !filter || preset.group === 'all' || preset.group.toLowerCase() === filter,
  );
  return { domains: manifest.domains ?? [], presets, scopes };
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
  if (resolved.allOf?.length) return parameterType(resolved.allOf[0]!, schema);
  const union = resolved.anyOf ?? resolved.oneOf;
  if (union) {
    const nonNull = union.find(option => resolvedField(option, schema).type !== 'null');
    return nonNull ? parameterType(nonNull, schema) : undefined;
  }
  return resolved.type;
}
function isValidIsoDate(value: string): boolean {
  if (!/^\d{4}-\d{2}-\d{2}$/.test(value)) return false;
  const [y, m, d] = value.split('-').map(Number);
  const dt = new Date(Date.UTC(y, m - 1, d));
  return dt.getUTCFullYear() === y && dt.getUTCMonth() === m - 1 && dt.getUTCDate() === d;
}
function matchesFormat(format: string | undefined, value: string): boolean {
  if (!format) return true;
  if (format === 'uuid') return /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i.test(value);
  if (format === 'date') return isValidIsoDate(value);
  if (format === 'date-time') {
    if (!/^\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|[+-]\d{2}:\d{2})?$/i.test(value)) return false;
    return isValidIsoDate(value.slice(0, 10)) && Number.isFinite(Date.parse(value));
  }
  if (format === 'time') return /^(?:[01]\d|2[0-3]):[0-5]\d(?::[0-5]\d(?:\.\d+)?)?(?:Z|[+-]\d{2}:\d{2})?$/i.test(value);
  return true;
}
function matchesField(field: Field, value: unknown, schema: CommandSpec['input_schema']): boolean {
  const resolved = resolvedField(field, schema);
  if (resolved.allOf) return resolved.allOf.every(option => matchesField(option, value, schema));
  if (resolved.anyOf) return resolved.anyOf.some(option => matchesField(option, value, schema));
  if (resolved.oneOf) return resolved.oneOf.filter(option => matchesField(option, value, schema)).length === 1;
  if (resolved.enum && !resolved.enum.includes(value)) return false;
  if (Object.hasOwn(resolved, 'const') && value !== resolved.const) return false;
  if (resolved.type === undefined) return true;
  switch (resolved.type) {
    case 'null': return value === null;
    case 'boolean': return typeof value === 'boolean';
    case 'integer': return Number.isSafeInteger(value) &&
      (resolved.minimum === undefined || (value as number) >= resolved.minimum) &&
      (resolved.maximum === undefined || (value as number) <= resolved.maximum) &&
      (resolved.exclusiveMinimum === undefined || (value as number) > resolved.exclusiveMinimum) &&
      (resolved.exclusiveMaximum === undefined || (value as number) < resolved.exclusiveMaximum);
    case 'number': return typeof value === 'number' && Number.isFinite(value) &&
      (resolved.minimum === undefined || value >= resolved.minimum) &&
      (resolved.maximum === undefined || value <= resolved.maximum) &&
      (resolved.exclusiveMinimum === undefined || value > resolved.exclusiveMinimum) &&
      (resolved.exclusiveMaximum === undefined || value < resolved.exclusiveMaximum);
    case 'array': return Array.isArray(value) && (resolved.minItems === undefined || value.length >= resolved.minItems) &&
      (resolved.maxItems === undefined || value.length <= resolved.maxItems) && value.every(item => !resolved.items || matchesField(resolved.items, item, schema));
    case 'object': {
      if (!value || typeof value !== 'object' || Array.isArray(value)) return false;
      const object = value as Record<string, unknown>;
      const entries = Object.entries(object);
      if (resolved.minProperties !== undefined && entries.length < resolved.minProperties) return false;
      if (resolved.maxProperties !== undefined && entries.length > resolved.maxProperties) return false;
      return (resolved.required ?? []).every(key => Object.hasOwn(object, key)) && entries.every(([key, item]) => {
        if (resolved.propertyNames && !matchesField(resolved.propertyNames, key, schema)) return false;
        let matchedKnown = false;
        if (resolved.properties && Object.hasOwn(resolved.properties, key)) {
          matchedKnown = true;
          if (!matchesField(resolved.properties[key], item, schema)) return false;
        }
        if (resolved.patternProperties) {
          for (const [pattern, patternField] of Object.entries(resolved.patternProperties)) {
            if (new RegExp(pattern).test(key)) {
              matchedKnown = true;
              if (!matchesField(patternField, item, schema)) return false;
            }
          }
        }
        if (matchedKnown) return true;
        if (resolved.additionalProperties === false) return false;
        if (resolved.additionalProperties && typeof resolved.additionalProperties === 'object') {
          return matchesField(resolved.additionalProperties, item, schema);
        }
        return true;
      });
    }
    case 'string': return typeof value === 'string' && !value.includes('\0') && (resolved.maxLength === undefined || value.length <= resolved.maxLength) &&
      (resolved.minLength === undefined || value.length >= resolved.minLength) && (!resolved.pattern || new RegExp(resolved.pattern).test(value)) &&
      matchesFormat(resolved.format, value);
    default: throw new CliError('UNSUPPORTED_SCHEMA', 6);
  }
}
export function containsNullByte(value: unknown): boolean {
  const stack: unknown[] = [value];
  while (stack.length > 0) {
    const current = stack.pop();
    if (typeof current === 'string') {
      if (current.includes('\0')) return true;
    } else if (Array.isArray(current)) {
      for (const item of current) stack.push(item);
    } else if (current && typeof current === 'object') {
      for (const [key, item] of Object.entries(current as Record<string, unknown>)) {
        if (key.includes('\0')) return true;
        stack.push(item);
      }
    }
  }
  return false;
}
export function validateParams(id: string, params: unknown): asserts params is Record<string, unknown> {
  const schema = commandSpec(id).input_schema;
  if (!params || typeof params !== 'object' || Array.isArray(params)) throw new CliError('INVALID_PARAMS');
  const object = params as Record<string, unknown>;
  for (const required of schema.required ?? []) {
    if (!Object.hasOwn(object, required)) throw new CliError('MISSING_PARAMETER', 2, `Required parameter ${required}`);
  }
  for (const [key, value] of Object.entries(object)) {
    if (key.includes('\0')) throw new CliError('INVALID_PARAMETER', 2, 'Parameters must not contain NUL bytes');
    if (!Object.hasOwn(schema.properties, key)) throw new CliError('UNKNOWN_PARAMETER', 2, `Unknown parameter ${key}`);
    if (containsNullByte(value)) throw new CliError('INVALID_PARAMETER', 2, `Parameter ${key} must not contain NUL bytes`);
    const field = schema.properties[key];
    if (!matchesField(field, value, schema)) throw new CliError('INVALID_PARAMETER', 2, `Invalid parameter ${key}`);
  }
}

export interface Parsed {
  path: string[]; id?: string; params: Record<string, unknown>;
  flags: Record<string, string | boolean>; format: string;
}
type FlagKind = 'boolean' | 'value' | 'schema-boolean';
const globalFlags = ['profile', 'json', 'format', 'help', 'version'];
const globalValueFlags = new Set(['profile', 'format']);
const globalBooleanFlags = new Set(['json', 'help']);
const operationKeyPattern = /^[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}$/;

function extractLeadingPath(argv: string[]): { path: string[]; hasHelp: boolean; hasTopLevelVersion: boolean } {
  const path: string[] = [];
  let hasHelp = false;
  let hasTopLevelVersion = false;
  for (let i = 0; i < argv.length; i++) {
    const token = argv[i];
    if (!token.startsWith('--')) {
      path.push(token);
      continue;
    }
    const name = token.slice(2);
    if (name === 'help') { hasHelp = true; continue; }
    if (name === 'version' && path.length === 0 && (!argv[i + 1] || argv[i + 1].startsWith('--'))) {
      hasTopLevelVersion = true;
      continue;
    }
    if (globalBooleanFlags.has(name)) continue;
    if (globalValueFlags.has(name)) {
      if (argv[i + 1] === undefined || argv[i + 1].startsWith('--')) break;
      i++;
      continue;
    }
    break;
  }
  return { path, hasHelp, hasTopLevelVersion };
}

function findOptionValue(argv: string[], optionName: string): string | undefined {
  for (let i = 0; i < argv.length; i++) {
    if (argv[i] === `--${optionName}` && argv[i + 1] !== undefined && !argv[i + 1].startsWith('--')) return argv[i + 1];
  }
  return undefined;
}

function buildFlagKinds(path: string[], spec?: CommandSpec): Map<string, FlagKind> {
  const kinds = new Map<string, FlagKind>([
    ['profile', 'value'],
    ['format', 'value'],
    ['json', 'boolean'],
    ['help', 'boolean'],
  ]);
  if (path.length === 0) kinds.set('version', 'boolean');
  if (spec) {
    kinds.set('data', 'value');
    kinds.set('dry-run', 'boolean');
    if (path.join(' ') === 'operation plan') kinds.set('command-id', 'value');
    if (spec.pagination_mode === 'offset') {
      kinds.set('page-all', 'boolean');
      kinds.set('max-pages', 'value');
    }
    if (spec.risk === 'write') kinds.set('idempotency-key', 'value');
    if (isDownloadSpec(spec)) {
      kinds.set('output', 'value');
      kinds.set('overwrite', 'boolean');
    }
    for (const [key, field] of Object.entries(spec.input_schema.properties)) {
      const flagName = key.replaceAll('_', '-');
      kinds.set(flagName, parameterType(field, spec.input_schema) === 'boolean' ? 'schema-boolean' : 'value');
    }
    return kinds;
  }
  const key = path.slice(0, 2).join(' ');
  if (path[0] === 'schema') {
    kinds.set('domain', 'value');
    kinds.set('search', 'value');
    kinds.set('list', 'boolean');
    kinds.set('replacements', 'boolean');
  } else if (path[0] === 'capabilities' || key === 'scopes list') {
    kinds.set('domain', 'value');
  } else if (key === 'project +brief' || key === 'customer +brief' || key === 'hr +person-brief') {
    kinds.set('id', 'value');
  } else if (key === 'hr +onboarding-today') {
    kinds.set('day', 'value');
  } else if (key === 'finance +overview') {
    kinds.set('date-from', 'value');
    kinds.set('date-to', 'value');
  } else if (key === 'output +summary') {
    kinds.set('project-id', 'value');
    kinds.set('date-from', 'value');
    kinds.set('date-to', 'value');
  } else if (key === 'attendance +month') {
    kinds.set('month', 'value');
    kinds.set('owner-pm-id', 'value');
  } else if (key === 'operating +dashboard') {
    kinds.set('kind', 'value');
    kinds.set('selected-date', 'value');
    kinds.set('custom-end', 'value');
    kinds.set('pm-id', 'value');
    kinds.set('project-ids', 'value');
    kinds.set('group-ids', 'value');
  } else if (key === 'profile add') {
    kinds.set('url', 'value');
  } else if (key === 'auth login') {
    kinds.set('no-wait', 'boolean');
    kinds.set('scopes', 'value');
  } else if (key === 'auth wait') {
    kinds.set('request-id', 'value');
  } else if (key === 'file upload-result') {
    kinds.set('idempotency-key', 'value');
  } else if (key === 'operation plan') {
    kinds.set('command-id', 'value');
    kinds.set('data', 'value');
    kinds.set('dry-run', 'boolean');
  } else if (key === 'operation get') {
    kinds.set('id', 'value');
  } else if (key === 'operation execute') {
    kinds.set('id', 'value');
    kinds.set('idempotency-key', 'value');
  } else if (key === 'operation result') {
    kinds.set('command-id', 'value');
    kinds.set('idempotency-key', 'value');
  } else if (key === 'approval review') {
    for (const name of ['task-id', 'decision', 'version', 'reason', 'period-start', 'period-end']) {
      kinds.set(name, 'value');
    }
  }
  return kinds;
}

export function parseCommand(argv: string[]): Parsed {
  if (argv.some(argument => argument.includes('\0'))) {
    throw new CliError('INVALID_PARAMETER', 2, 'Parameters must not contain NUL bytes');
  }
  const { path: initialPath, hasHelp, hasTopLevelVersion } = extractLeadingPath(argv);
  if (hasHelp || hasTopLevelVersion) {
    const flags: Parsed['flags'] = {};
    if (hasHelp) flags.help = true;
    if (hasTopLevelVersion) flags.version = true;
    for (let i = 0; i < argv.length; i++) {
      if (argv[i] === '--json') flags.json = true;
      else if (argv[i] === '--format' && argv[i + 1] !== undefined && !argv[i + 1].startsWith('--')) flags.format = argv[++i];
    }
    const format = String(flags.format ?? 'json');
    if (!['json', 'table'].includes(format) || (flags.json && flags.format)) throw new CliError('INVALID_FORMAT');
    return { path: initialPath, params: {}, flags, format };
  }

  // Stage 1: resolve command identity before parsing command-specific flags.
  let spec: CommandSpec | undefined;
  const key = initialPath.slice(0, 2).join(' ');
  if (initialPath[0] === 'call' && initialPath.length === 2) {
    spec = commandSpec(initialPath[1]);
  } else if (key === 'operation plan' && initialPath.length === 2) {
    const cmdId = findOptionValue(argv, 'command-id');
    if (cmdId) spec = commandSpec(cmdId);
  } else {
    spec = manifest.commands.find(command => command.cli_path.join(' ') === initialPath.join(' '));
  }

  // 仅迁移提示：不读取旧 payload，不把旧授权、参数或幂等键转交给新入口。
  if (spec && hasReplacements(spec)) {
    throw new CliError('COMMAND_NOT_ENABLED', 5, disabledHint(spec));
  }

  // Stage 2: strictly parse argv using only global + matched command flags.
  const flagKinds = buildFlagKinds(initialPath, spec);
  const flags: Parsed['flags'] = {};
  const path: string[] = [];
  for (let i = 0; i < argv.length; i++) {
    const argument = argv[i];
    if (!argument.startsWith('--')) {
      path.push(argument);
      continue;
    }
    const name = argument.slice(2);
    if (Object.hasOwn(flags, name)) throw new CliError('DUPLICATE_FLAG');
    const kind = flagKinds.get(name);
    if (!kind) throw new CliError('UNSUPPORTED_FLAG', 2, `Unsupported flag ${name}`);
    if (kind === 'boolean') {
      flags[name] = true;
    } else if (kind === 'schema-boolean') {
      const value = argv[i + 1];
      flags[name] = value === 'true' || value === 'false' ? argv[++i] === 'true' : true;
    } else if (argv[i + 1] !== undefined && !argv[i + 1].startsWith('--')) {
      flags[name] = argv[++i];
    } else {
      throw new CliError('INVALID_FLAG', 2, `Invalid flag ${name}`);
    }
  }
  if (path.length !== initialPath.length) {
    throw new CliError('UNKNOWN_COMMAND', 2, 'Unexpected positional arguments');
  }
  const format = String(flags.format ?? 'json');
  if (!['json', 'table'].includes(format) || (flags.json && flags.format)) throw new CliError('INVALID_FORMAT');
  if (flags.help || flags.version === true) return { path, params: {}, flags, format };

  let id = spec?.command_id;
  let allowed: string[] = [];
  const params: Record<string, unknown> = {};
  if (id && key !== 'operation plan') {
    const active = commandSpec(id);
    if (active.transport === 'multipart' && flags.data !== undefined) {
      throw new CliError('MULTIPART_REQUIRED', 2, 'Use multipart upload flags with --file PATH --idempotency-key KEY');
    }
    const properties = active.input_schema.properties;
    allowed = ['data', 'dry-run', ...Object.keys(properties).map(prop => prop.replaceAll('_', '-'))];
    if (active.pagination_mode === 'offset') allowed.push('page-all', 'max-pages');
    for (const [name, field] of Object.entries(properties)) {
      const value = flags[name.replaceAll('_', '-')];
      const actualType = parameterType(field, active.input_schema);
      if (value === undefined) continue;
      if (actualType === 'array' || actualType === 'object') {
        try { params[name] = JSON.parse(String(value)); }
        catch { throw new CliError('INVALID_PARAMETER', 2, `Invalid parameter ${name}`); }
      } else if (actualType === 'integer') {
        params[name] = /^-?\d+$/.test(String(value)) ? Number(value) : NaN;
      } else if (actualType === 'number') {
        params[name] = /^-?\d+(?:\.\d+)?$/.test(String(value)) ? Number(value) : NaN;
      } else {
        params[name] = value;
      }
    }
    if (active.risk === 'write') allowed.push('idempotency-key');
    if (isDownloadSpec(active)) allowed.push('output', 'overwrite');
    if (
      active.domain_idempotency_key &&
      active.domain_idempotency_key.mapping === 'identity' &&
      Object.hasOwn(properties, active.domain_idempotency_key.parameter) &&
      flags['idempotency-key'] !== undefined
    ) {
      const domainKey = active.domain_idempotency_key.parameter;
      params[domainKey] = flags['idempotency-key'];
    }
    if (!flags.data) validateParams(id, params);
  } else if (key === 'operation plan' && path.length === 2) {
    allowed = ['command-id', 'data', 'dry-run'];
    if (typeof flags['command-id'] !== 'string') throw new CliError('MISSING_PARAMETER');
    id = commandSpec(flags['command-id']).command_id;
    const properties = commandSpec(id).input_schema.properties;
    allowed.push(...Object.keys(properties).map(prop => prop.replaceAll('_', '-')));
    for (const [name, field] of Object.entries(properties)) {
      const value = flags[name.replaceAll('_', '-')];
      const actualType = parameterType(field, commandSpec(id).input_schema);
      if (value === undefined) continue;
      if (actualType === 'array' || actualType === 'object') {
        try { params[name] = JSON.parse(String(value)); }
        catch { throw new CliError('INVALID_PARAMETER', 2, `Invalid parameter ${name}`); }
      } else if (actualType === 'integer') {
        params[name] = /^-?\d+$/.test(String(value)) ? Number(value) : NaN;
      } else if (actualType === 'number') {
        params[name] = /^-?\d+(?:\.\d+)?$/.test(String(value)) ? Number(value) : NaN;
      } else {
        params[name] = value;
      }
    }
    if (!flags.data) validateParams(id, params);
  } else {
    if ((key === 'project +brief' || key === 'customer +brief' || key === 'hr +person-brief') && path.length === 2) {
      allowed = ['id'];
      if (!/^\d+$/.test(String(flags.id)) || !Number.isSafeInteger(Number(flags.id)) || Number(flags.id) < 1) throw new CliError('INVALID_PARAMETER');
      params.id = Number(flags.id);
    } else if (key === 'hr +onboarding-today' && path.length === 2) {
      allowed = ['day'];
      if (typeof flags.day === 'string') params.day = flags.day;
    } else if (key === 'finance +overview' && path.length === 2) {
      allowed = ['date-from', 'date-to'];
      if (typeof flags['date-from'] === 'string') params.date_from = flags['date-from'];
      if (typeof flags['date-to'] === 'string') params.date_to = flags['date-to'];
    } else if (key === 'output +summary' && path.length === 2) {
      allowed = ['project-id', 'date-from', 'date-to'];
      if (!/^\d+$/.test(String(flags['project-id'])) || !Number.isSafeInteger(Number(flags['project-id'])) || Number(flags['project-id']) < 1) throw new CliError('INVALID_PARAMETER');
      params.project_id = Number(flags['project-id']);
      if (typeof flags['date-from'] === 'string') params.date_from = flags['date-from'];
      if (typeof flags['date-to'] === 'string') params.date_to = flags['date-to'];
    } else if (key === 'attendance +month' && path.length === 2) {
      allowed = ['month', 'owner-pm-id'];
      if (typeof flags.month !== 'string' || !/^\d{4}-\d{2}$/.test(flags.month)) throw new CliError('INVALID_PARAMETER');
      params.month = flags.month;
      if (flags['owner-pm-id'] !== undefined) {
        if (!/^\d+$/.test(String(flags['owner-pm-id'])) || !Number.isSafeInteger(Number(flags['owner-pm-id'])) || Number(flags['owner-pm-id']) < 1) throw new CliError('INVALID_PARAMETER');
        params.owner_pm_id = Number(flags['owner-pm-id']);
      }
    } else if (key === 'operating +dashboard' && path.length === 2) {
      allowed = ['kind', 'selected-date', 'custom-end', 'pm-id', 'project-ids', 'group-ids'];
      for (const name of ['kind', 'selected-date', 'custom-end', 'project-ids', 'group-ids']) {
        if (typeof flags[name] === 'string') params[name.replaceAll('-', '_')] = flags[name];
      }
      if (flags['pm-id'] !== undefined) {
        if (!/^\d+$/.test(String(flags['pm-id'])) || !Number.isSafeInteger(Number(flags['pm-id'])) || Number(flags['pm-id']) < 1) throw new CliError('INVALID_PARAMETER');
        params.pm_id = Number(flags['pm-id']);
      }
    } else if (key === 'work +today' && path.length === 2) { /* no arguments */ }
    else if (path[0] === 'schema' && path.length <= 2) {
      allowed = ['domain', 'search', 'list', 'replacements'];
      if (path[1]) commandSpec(path[1]);
    }
    else if (path[0] === 'capabilities' && path.length === 1) { allowed = ['domain']; }
    else if (key === 'scopes list' && path.length === 2) { allowed = ['domain']; }
    else if (['whoami', 'doctor'].includes(path[0]) && path.length === 1) { /* no command flags */ }
    else if (key === 'profile add' && path.length === 3) allowed = ['url'];
    else if (key === 'profile use' && path.length === 3) { /* positional name */ }
    else if (key === 'profile list' && path.length === 2) { /* no arguments */ }
    else if (key === 'auth login' && path.length === 2) allowed = ['no-wait', 'scopes'];
    else if (key === 'file upload-result' && path.length === 2) {
      allowed = ['idempotency-key'];
      const uploadSpec = commandSpec('file.upload');
      if (!uploadSpec.idempotency_key_schema || !matchesField(uploadSpec.idempotency_key_schema, flags['idempotency-key'], uploadSpec.input_schema)) throw new CliError('INVALID_IDEMPOTENCY_KEY');
    }
    else if (['operation get', 'operation execute'].includes(key) && path.length === 2) {
      allowed = key === 'operation get' ? ['id'] : ['id', 'idempotency-key'];
      if (typeof flags.id !== 'string' || !/^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i.test(flags.id)) throw new CliError('INVALID_PARAMETER');
      if (key === 'operation execute' && (typeof flags['idempotency-key'] !== 'string' || !operationKeyPattern.test(flags['idempotency-key']))) throw new CliError('INVALID_IDEMPOTENCY_KEY');
    }
    else if (key === 'approval review' && path.length === 2) {
      allowed = ['task-id', 'decision', 'version', 'reason', 'period-start', 'period-end'];
      if (!['approve', 'return'].includes(String(flags.decision))) throw new CliError('INVALID_PARAMETER');
      for (const name of ['task-id', 'version']) {
        if (!/^\d+$/.test(String(flags[name])) || !Number.isSafeInteger(Number(flags[name])) || Number(flags[name]) < 1) throw new CliError('INVALID_PARAMETER');
        params[name.replaceAll('-', '_')] = Number(flags[name]);
      }
      for (const name of ['reason', 'period-start', 'period-end']) if (flags[name] !== undefined) params[name.replaceAll('-', '_')] = flags[name];
    }
    else if (key === 'operation result' && path.length === 2) {
      allowed = ['command-id', 'idempotency-key'];
      const receiptKey = flags['idempotency-key'];
      if (typeof flags['command-id'] !== 'string' || typeof receiptKey !== 'string') throw new CliError('MISSING_PARAMETER');
      const resultSpec = commandSpec(flags['command-id']);
      if (resultSpec.risk !== 'write') throw new CliError('MISSING_PARAMETER');
      // 迁移后可能只保留命令标识。历史回执仍按服务端的原命令和原键查询。
      const validKey = resultSpec.idempotency_key_schema
        ? matchesField(resultSpec.idempotency_key_schema, receiptKey, resultSpec.input_schema)
        : hasReplacements(resultSpec) && operationKeyPattern.test(receiptKey);
      if (!validKey) throw new CliError('INVALID_IDEMPOTENCY_KEY');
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
  if (containsNullByte(payload)) throw new CliError('INVALID_PARAMETER', 2, 'Parameters must not contain NUL bytes');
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
