import type { Schema } from '../projects/api';

function readableSourceValue(value: unknown): string | undefined {
  if (typeof value === 'string') return value.trim() || undefined;
  if (typeof value === 'number') return String(value);
  if (typeof value === 'boolean') return value ? '是' : '否';
  if (Array.isArray(value)) return value.map(readableSourceValue).filter(Boolean).join('、') || undefined;
  if (value && typeof value === 'object') {
    const item = value as Record<string, unknown>;
    return readableSourceValue(item.text ?? item.name ?? item.value);
  }
}

export function personnelSourceValue(source: Schema['PersonFeishuSource'] | null | undefined, name: string) {
  const field = source?.fields?.find(item => item.name === name);
  return field && !field.redacted ? readableSourceValue(field.value) : undefined;
}

export function personnelSourceAttachments(source: Schema['PersonFeishuSource'] | null | undefined, name: string) {
  const field = source?.fields?.find(item => item.name === name);
  if (!field || field.redacted || !Array.isArray(field.value)) return [];
  return field.value.filter((item): item is Schema['PersonSourceAttachmentView'] =>
    typeof item?.name === 'string' && typeof item.download_url === 'string'
    && /^\/api\/v1\/hr\/people\/\d+\/feishu-source\/attachments\/[A-Za-z0-9_-]+\/[0-9a-f]{64}$/.test(item.download_url));
}
