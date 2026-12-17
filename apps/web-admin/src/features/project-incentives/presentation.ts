import dayjs from 'dayjs';

export function incentiveTime(value?: string | null) {
  return value && dayjs(value).isValid() ? dayjs(value).format('YYYY-MM-DD HH:mm') : '—';
}

export function formatAttachmentSize(size?: number | null) {
  if (size == null || !Number.isFinite(size) || size < 0) return '';
  if (size < 1024) return `${size} B`;
  if (size < 1024 * 1024) return `${(size / 1024).toFixed(size >= 10 * 1024 ? 0 : 1)} KB`;
  return `${(size / (1024 * 1024)).toFixed(1)} MB`;
}

export function formatCompanyTenant(companyName?: string | null, tenantName?: string | null) {
  const company = companyName?.trim() || '';
  const tenant = tenantName?.trim() || '';
  if (company && tenant && company !== tenant) return `${company} / ${tenant}`;
  return company || tenant || '未命名公司';
}

export function officialIncentiveEntry(value?: string | null) {
  if (!value) return undefined;
  try {
    const url = new URL(value);
    const params = url.searchParams;
    if (url.origin !== 'https://applink.feishu.cn' || url.username || url.password || url.hash || url.pathname !== '/client/mini_program/open') return undefined;
    if (params.size !== 3 || params.get('mode') !== 'appCenter' || params.get('appId') !== 'cli_9cb844403dbb9108') return undefined;
    return /^pc\/pages\/in-process\/index\?instanceId=(?:[0-9]+|[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})$/i.test(params.get('path') ?? '') ? value : undefined;
  } catch { return undefined; }
}

const failures: Record<string, string> = {
  attachment_partial: '部分附件未同步，可重新同步', attachment_unavailable: '飞书附件暂不可读取', attachment_storage_unavailable: '文件存储服务暂不可用',
  attachment_host_unconfirmed: '附件来源待管理员确认', attachment_shape_unconfirmed: '附件格式待管理员确认',
  required_attachment_missing: '审批单缺少必需附件', attachment_operational_count_limit: '附件数量超出上限', attachment_operational_size_limit: '附件大小超出上限',
  source_unavailable: '飞书服务暂不可用', source_rejected: '飞书拒绝读取，请检查授权', project_app_not_configured: '飞书应用尚未完成配置',
  source_identity_invalid: '飞书授权校验未通过', tenant_mismatch: '所属飞书企业不匹配', fields_changed: '飞书审批表单字段已变更，请联系管理员', definition_changed: '飞书审批模板已变更，请联系管理员',
  worker_lease_expired: '同步超时，可重新同步', project_incentive_source_changed: '同步设置已更新，请刷新页面',
  project_incentive_retry_not_available: '当前状态无需重新同步，请刷新列表', project_incentive_retry_conflict: '已提交过重新同步，请刷新列表',
};
export function incentiveFailure(value: string) {
  if (!value) return '—';
  return failures[value] ?? (/[\u4e00-\u9fff]/.test(value) ? value : '同步未完成，请联系管理员核查');
}
