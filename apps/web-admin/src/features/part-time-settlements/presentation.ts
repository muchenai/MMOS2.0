export const attachmentStates = {
  PENDING: '未读取', PROCESSING: '读取中', PARTIAL: '部分成功', READ: '读取成功', FAILED: '读取失败',
  UNAVAILABLE: '附件清单暂不可用',
};

export function processingStateLabel(status: string | null | undefined) {
  const labels: Record<string, string> = {
    PENDING: '待处理', PROCESSING: '处理中', READ: '读取成功', PARTIAL: '部分成功',
    DOWNLOADING: '下载中', ARCHIVED: '已归档', PARSING: '解析中', PARSED: '解析成功',
    FORMAT_ERROR: '格式错误', RUNNING: '匹配中', SUCCEEDED: '处理成功',
    FAILED: '处理失败', EXHAUSTED: '重试用尽', MATCHED: '已关联',
  };
  return status ? labels[status] ?? status : '未知';
}

export function attachmentLabel(ordinal: number | null, name: string | null, occurrence: string) {
  return ordinal == null ? occurrence : `${ordinal}. ${name || '附件'}`;
}
