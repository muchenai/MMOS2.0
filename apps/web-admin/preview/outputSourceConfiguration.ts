import { randomUUID } from 'node:crypto';
import { isRow, type Row } from './contractSamples';

type Reply = { status: number; body: unknown };
type FileMetadata = ReadonlyMap<number, Row>;
type SourceOption = {
  label: string;
  canonical_url: string;
  resource_kind: 'SHEETS' | 'BASE';
  document_id: string;
  table_id: string;
  view_id: string;
};

export const demoOutputCanonicalColumns = [
  '工号', '日期', '姓名', '人员类型', '项目标识', '子项目标识', '项目名称', '子项目名称',
  '项目角色', '工作类型', '子任务名称', '备注', '特殊人员备注', '出勤工时', '项目结算工时',
  '目标产量', '产出量', '有效产出量', '质检通过量', '外部人员类型', '被抽检量', '返修量',
  '准确率', '是否审核', '优秀绩效', '试标成本', '确认状态',
];
const requiredColumns = ['日期', '姓名', '项目名称', '工作类型', '出勤工时'];
const aliases: Record<string, string[]> = {
  产出量: ['实际产量', '产出量（实际）'],
  有效产出量: ['有效产量'],
  项目结算工时: ['结算工时'],
  项目角色: ['职务'],
  被抽检量: ['被抽检量（质检填写）'],
};

// These are local demonstration headers. Uploaded bytes and Feishu are not read.
export function demoOutputSourceHeaders(kind: 'FEISHU' | 'FILE' = 'FILE', trial = false): string[] {
  const columns = [
    '日期', '工号', '姓名', '人员类型', '项目标识', '项目名称', '项目角色', '工作类型',
    '子任务名称', '出勤工时', kind === 'FILE' ? '结算时长' : '结算工时', kind === 'FILE' ? '产出量' : '实际产量',
    kind === 'FILE' ? '有效产出量' : '有效产量', '质检通过量', '被抽检量', '返修量',
    '准确率', '确认状态', '备注',
  ];
  return trial ? [...columns, '试标成本'] : columns;
}

export function demoOutputSourceMapping(): Record<string, string> {
  return { 项目结算工时: '结算时长' };
}

class SourceError extends Error {
  constructor(message: string, readonly status = 422) { super(message); }
}
const rejected = (error: unknown): Reply => ({
  status: error instanceof SourceError ? error.status : 422,
  body: { detail: error instanceof Error ? error.message : '产出来源校验失败' },
});

function optionsFor(value: unknown): SourceOption[] {
  if (typeof value !== 'string' || !value.trim() || value.length > 2000)
    throw new SourceError('请填写有效的飞书表格 HTTPS 链接');
  let url: URL;
  try { url = new URL(value.trim()); }
  catch { throw new SourceError('请填写有效的飞书表格 HTTPS 链接'); }
  const route = /^\/(sheets|base|wiki)\/([A-Za-z0-9_-]{1,128})\/?$/.exec(url.pathname);
  if (url.protocol !== 'https:' || url.username || url.password || url.port || url.hash ||
      !/^[a-z0-9-]+(?:\.[a-z0-9-]+)*\.(?:feishu\.cn|larkoffice\.com|larksuite\.com)$/.test(url.hostname) || !route)
    throw new SourceError('请填写有效的飞书表格 HTTPS 链接');
  for (const key of ['sheet', 'table', 'view']) {
    const values = url.searchParams.getAll(key);
    if (values.length > 1 || values.some(item => !/^[A-Za-z0-9_-]{1,128}$/.test(item)))
      throw new SourceError('飞书子表或视图标识无效，请重新复制准确链接');
  }
  const document = route[2];
  const sheet = url.searchParams.get('sheet');
  const table = url.searchParams.get('table');
  const view = url.searchParams.get('view');
  // Wiki links point to either a sheet or a Base. Demo links use their locator.
  const kind = route[1] === 'base' || route[1] === 'wiki' && (table || view) ? 'BASE' : 'SHEETS';
  if ((kind === 'SHEETS' && (table || view)) || (kind === 'BASE' && sheet))
    throw new SourceError('链接中的子表或视图类型不匹配');
  const tableLabel = (id: string) => id.includes('trial') ? '试标产出明细' : '每日产出明细';
  const entries = kind === 'SHEETS'
    ? (sheet ? [sheet] : ['demo_daily', 'demo_trial']).map(id => ({
        label: tableLabel(id), table: id, view: '',
      }))
    : (table ? [table] : ['tbl_demo_daily', 'tbl_demo_trial']).flatMap(id =>
        (view ? [view] : ['vew_demo_all', 'vew_demo_confirmed']).map(viewId => ({
          label: tableLabel(id) + ' / ' + (viewId.includes('confirmed') ? '已确认记录' : '全部记录'),
          table: id, view: viewId,
        })),
      );
  return entries.map(entry => {
    const canonical = new URL('/' + (kind === 'BASE' ? 'base' : 'sheets') + '/' + document, url.origin);
    if (kind === 'SHEETS') canonical.searchParams.set('sheet', entry.table);
    else {
      canonical.searchParams.set('table', entry.table);
      canonical.searchParams.set('view', entry.view);
    }
    return {
      label: entry.label, canonical_url: canonical.href, resource_kind: kind,
      document_id: document, table_id: entry.table, view_id: entry.view,
    };
  });
}

export function demoOutputSourceOptions(input: Row): Reply {
  try { return { status: 200, body: { options: optionsFor(input.url) } }; }
  catch (error) { return rejected(error); }
}

function checkVersion(projectId: number, input: Row, current: Row) {
  if (current.can_edit === false) throw new SourceError('当前项目已无来源维护权限', 403);
  if (current.project_id != null && current.project_id !== projectId)
    throw new SourceError('演示项目产出来源不存在', 404);
  if (!Number.isInteger(input.version) || Number(input.version) < 0)
    throw new SourceError('来源版本无效');
  if (input.version !== Number(current.version ?? 0))
    throw new SourceError('来源配置已更新，请刷新版本后重试', 409);
}

function sourceFor(projectId: number, input: Row, current: Row, files?: FileMetadata) {
  const kind = input.kind ?? 'FEISHU';
  if (kind === 'FEISHU') {
    const options = optionsFor(input.table_url);
    if (options.length !== 1) throw new SourceError('请选择子表或视图');
    const selected = options[0];
    return {
      kind: 'FEISHU', table_url: selected.canonical_url, resource_kind: selected.resource_kind,
      document_id: selected.document_id, table_id: selected.table_id, view_id: selected.view_id,
      file_id: null, file_name: '', sheet_name: '',
      headers: demoOutputSourceHeaders('FEISHU', selected.table_id.includes('trial')),
    };
  }
  if (kind !== 'FILE') throw new SourceError('来源类型无效');
  if (!Number.isInteger(input.file_id) || Number(input.file_id) <= 0)
    throw new SourceError('请选择本项目可用的产出文件');
  const fileId = Number(input.file_id);
  const metadata = files?.get(fileId);
  const isCurrent = current.kind === 'FILE' && current.file_id === fileId;
  if (metadata ? metadata.project_id !== projectId || metadata.purpose !== 'OUTPUT' || metadata.status !== 'READY' : !isCurrent)
    throw new SourceError('请选择本项目可用的产出文件');
  if (typeof input.sheet_name !== 'string' && input.sheet_name != null)
    throw new SourceError('工作表名称无效');
  const sheet = String(input.sheet_name ?? '').trim();
  if (sheet.length > 255) throw new SourceError('工作表名称过长');
  const fileName = String(metadata?.original_name ?? metadata?.file_name ?? (isCurrent ? current.file_name : '') ?? '');
  if (!/\.(csv|xlsx)$/i.test(fileName)) throw new SourceError('产出文件仅支持 CSV、XLSX');
  const headers = metadata?.headers;
  return {
    kind: 'FILE', table_url: '', resource_kind: 'FILE', document_id: '', table_id: '', view_id: '',
    file_id: fileId, file_name: fileName, sheet_name: sheet,
    headers: Array.isArray(headers) && headers.every(item => typeof item === 'string') ? headers as string[] : demoOutputSourceHeaders('FILE'),
  };
}

function mappingFor(headers: string[], input: Row) {
  const provided = input.field_mapping ?? {};
  if (!isRow(provided) || Object.keys(provided).length > 22 || new Set(headers).size !== headers.length)
    throw new SourceError('字段映射无效或来源列名重复');
  const mapping: Record<string, string> = {};
  for (const [target, source] of Object.entries(provided)) {
    if (!demoOutputCanonicalColumns.includes(target) || typeof source !== 'string' || !headers.includes(source))
      throw new SourceError('字段映射包含不存在的列或不支持的目标');
    if (headers.includes(target) && source !== target) throw new SourceError('来源已包含标准列，请使用原字段');
    mapping[target] = source;
  }
  const available = demoOutputCanonicalColumns.filter(target => headers.includes(mapping[target] || target));
  const used = available.map(target => mapping[target] || target);
  if (new Set(used).size !== used.length) throw new SourceError('同一来源列不能映射到多个目标');
  const missingRequired = requiredColumns.filter(target => !available.includes(target));
  if (!available.includes('工号') && !available.includes('人员类型')) missingRequired.push('工号', '人员类型');
  const suggestions: Record<string, string> = {};
  for (const [target, names] of Object.entries(aliases)) {
    const candidates = names.filter(name => headers.includes(name));
    if (!headers.includes(target) && !mapping[target] && candidates.length === 1 && !used.includes(candidates[0]))
      suggestions[target] = candidates[0];
  }
  return {
    read_mode: 'STANDARD', actual_columns: headers, canonical_columns: demoOutputCanonicalColumns,
    required_columns: requiredColumns, mapped_columns: available,
    missing_columns: demoOutputCanonicalColumns.filter(target => !available.includes(target)),
    missing_required_columns: missingRequired, field_mapping: mapping, suggested_mapping: suggestions,
  };
}

export function demoOutputMappingPreview(projectId: number, input: Row, current: Row, files?: FileMetadata): Reply {
  try {
    checkVersion(projectId, input, current);
    const source = sourceFor(projectId, input, current, files);
    return { status: 200, body: mappingFor(source.headers, input) };
  } catch (error) { return rejected(error); }
}

export function demoSaveOutputConfiguration(projectId: number, input: Row, current: Row, files?: FileMetadata): Reply {
  try {
    checkVersion(projectId, input, current);
    if (isRow(input.field_mapping) && Object.keys(input.field_mapping).length && input.mapping_confirmed !== true)
      throw new SourceError('请显式确认字段映射');
    if ((input.kind ?? 'FEISHU') === 'FEISHU' && !String(input.table_url ?? '').trim()) {
      mappingFor([], input);
      return { status: 200, body: {
        ...current, project_id: projectId, version: Number(current.version ?? 0) + 1,
        status: 'DISABLED', sync_ready: false, schema_status: 'NOT_READ', schema_error_code: '',
      } };
    }
    const source = sourceFor(projectId, input, current, files);
    const preview = mappingFor(source.headers, input);
    if (preview.missing_required_columns.length)
      throw new SourceError('缺少产出必填字段：' + preview.missing_required_columns.join('、') + '；原有配置已保留');
    const identity = (row: Row) => JSON.stringify([row.kind, row.resource_kind, row.document_id, row.table_id, row.view_id, row.file_id, row.sheet_name]);
    const sameSource = identity(current) === identity(source);
    const { headers, ...saved } = source;
    return { status: 200, body: {
      ...current, ...saved, project_id: projectId, version: Number(current.version ?? 0) + 1,
      status: 'CONFIGURED', can_edit: current.can_edit !== false, sync_ready: true,
      logical_source_id: sameSource && current.logical_source_id ? current.logical_source_id : 'DEMO-OUTPUT-' + projectId + '-' + randomUUID(),
      present_columns: headers, missing_columns: preview.missing_columns,
      required_columns: preview.required_columns, missing_required_columns: [],
      field_mapping: preview.field_mapping, validated_at: new Date().toISOString(),
      collection_status: sameSource ? current.collection_status || 'NOT_CONNECTED' : 'NOT_CONNECTED',
      schema_status: 'NOT_READ', schema_error_code: '',
    } };
  } catch (error) { return rejected(error); }
}
