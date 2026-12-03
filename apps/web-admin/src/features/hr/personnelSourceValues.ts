import type { Schema } from '../projects/api';

const shanghaiDateFormatter = new Intl.DateTimeFormat('zh-CN', {
  timeZone: 'Asia/Shanghai',
  year: 'numeric',
  month: '2-digit',
  day: '2-digit',
});

const MS_TIMESTAMP_MIN = 946656000000; // 2000-01-01T00:00:00Z
const MS_TIMESTAMP_MAX = 4102444800000; // 2100-01-01T00:00:00Z

function formatTimestampMs(ms: number): string | undefined {
  if (!Number.isFinite(ms) || ms < MS_TIMESTAMP_MIN || ms > MS_TIMESTAMP_MAX) return undefined;
  const parts = Object.fromEntries(
    shanghaiDateFormatter.formatToParts(new Date(ms)).map(({ type, value }) => [type, value]),
  );
  if (!parts.year || !parts.month || !parts.day) return undefined;
  return `${parts.year}-${parts.month}-${parts.day}`;
}

function isPlainTextSegment(value: unknown): value is { text: string; type?: unknown } {
  if (!value || typeof value !== 'object') return false;
  const record = value as Record<string, unknown>;
  return typeof record.text === 'string' && !('id' in record) && !('download_url' in record) && !('avatar_url' in record);
}

export function readableSourceValue(value: unknown): string | undefined {
  if (value === null || value === undefined || value === '') return undefined;
  if (typeof value === 'boolean') return value ? '是' : '否';
  if (typeof value === 'number') {
    return formatTimestampMs(value) ?? String(value);
  }
  if (typeof value === 'string') {
    const trimmed = value.trim();
    if (!trimmed) return undefined;
    if (/^\d{13}$/.test(trimmed)) {
      return formatTimestampMs(Number(trimmed)) ?? trimmed;
    }
    return trimmed;
  }
  if (Array.isArray(value)) {
    if (!value.length) return undefined;
    if (value.every(isPlainTextSegment)) {
      const joined = value.map(item => item.text).join('').trim();
      if (!joined) return undefined;
      return /^\d{13}$/.test(joined) ? (formatTimestampMs(Number(joined)) ?? joined) : joined;
    }
    const items = value.map(readableSourceValue).filter((item): item is string => Boolean(item));
    return items.length ? items.join('、') : undefined;
  }
  if (typeof value === 'object') {
    const item = value as Record<string, unknown>;
    if ('link_record_ids' in item) {
      const ids = Array.isArray(item.link_record_ids) ? item.link_record_ids.filter(Boolean) : [];
      return ids.length ? `已关联 ${ids.length} 条记录` : undefined;
    }
    if ('value' in item) {
      return readableSourceValue(item.value);
    }
    if ('name' in item || 'en_name' in item || 'avatar_url' in item) {
      return readableSourceValue(item.name ?? item.en_name ?? item.text);
    }
    if ('text' in item || 'label' in item) {
      return readableSourceValue(item.text ?? item.label);
    }
  }
  return undefined;
}

export function personnelSourceValue(source: Schema['PersonFeishuSource'] | null | undefined, name: string) {
  const field = source?.fields?.find(item => item.name === name);
  return field && !field.redacted ? readableSourceValue(field.value) : undefined;
}

export function isSourceAttachmentList(value: unknown): value is Schema['PersonSourceAttachmentView'][] {
  if (!Array.isArray(value) || value.length === 0) return false;
  return value.every(item =>
    Boolean(item && typeof item === 'object'
      && typeof (item as Record<string, unknown>).name === 'string'
      && typeof (item as Record<string, unknown>).download_url === 'string'
      && /^\/api\/v1\/hr\/people\/\d+\/feishu-source\/attachments\/[A-Za-z0-9_-]+\/[0-9a-f]{64}$/.test(
        String((item as Record<string, unknown>).download_url),
      )));
}

export function personnelSourceAttachments(source: Schema['PersonFeishuSource'] | null | undefined, name: string) {
  const field = source?.fields?.find(item => item.name === name);
  if (!field || field.redacted || !isSourceAttachmentList(field.value)) return [];
  return field.value;
}
