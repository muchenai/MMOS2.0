import dayjs from 'dayjs';

export function incentiveTime(value?: string | null) {
  return value && dayjs(value).isValid() ? dayjs(value).format('YYYY-MM-DD HH:mm') : '—';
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
  attachment_partial: '部分附件未归档，可重试同步', attachment_unavailable: '附件暂不可读取', attachment_storage_unavailable: '附件存储暂不可用',
  attachment_host_unconfirmed: '附件来源域名尚未核实', attachment_shape_unconfirmed: '附件格式尚未通过真实实例验证',
  required_attachment_missing: '审批缺少必需附件', attachment_operational_count_limit: '附件数量超过运行限制', attachment_operational_size_limit: '附件大小超过运行限制',
  source_unavailable: '飞书来源暂不可用', source_rejected: '飞书拒绝读取，请检查应用权限', project_app_not_configured: '项目应用尚未配置',
  source_identity_invalid: '来源身份校验未通过', tenant_mismatch: '飞书租户不匹配', fields_changed: '审批字段已变化，需重新核实', definition_changed: '审批定义已变化',
  worker_lease_expired: '处理超时，可重试同步', project_incentive_source_changed: '来源配置已变化，请重新加载',
  project_incentive_retry_not_available: '当前状态不可重试，请刷新任务', project_incentive_retry_conflict: '重试请求发生冲突，请刷新任务',
};
export function incentiveFailure(value: string) {
  if (!value) return '—';
  return failures[value] ?? (/[\u4e00-\u9fff]/.test(value) ? value : '同步未完成，请联系集成管理员核查');
}
