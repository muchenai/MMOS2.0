import { canReadField, canOpenOriginal } from "../../shared/finance/fieldAccess";
import { contractSourceKeys } from "../../shared/finance/fieldKeys";
import { useCallback } from 'react';
import { Button, Collapse, Drawer } from 'antd';
import { ApiError, type Schema } from '../projects/api';
import { ResourceState } from '../projects/ResourceState';
import { useResource } from '../projects/useResource';
import { contractsApi } from './api';
import { ContractAttachments } from './ContractAttachments';
import { formatDateTime } from '../../shared/presentation/dateTime';

type Field = keyof Schema['ContractValues'];
const groups: { title: string; fields: Field[]; folded?: boolean }[] = [
  { title: '基本信息', fields: ['合同编号', '申请编号', '合同名称', '合同类型', '申请事由', '工位数', '合同状态'] },
  { title: '合同文件', fields: ['合同扫描件', '双签合同附件', '合同附件（超链接）', '合同扫描件附件'] },
  { title: '日期期限', fields: ['签订日期', '合同开始日期', '合同到期日期', '合同期'] },
  { title: '合同双方', fields: ['甲方名称', '乙方名称', '甲方银行账户信息', '乙方银行账户信息（含账号、开户行、名称）'] },
  { title: '标的条款', fields: ['单价', '数量（面积/台数等）', '合同总金额', '标的物（项目/用途/地点）', '合同主要条款（付款周期/单价/计价方式/付款周期及方式等）'] },
  { title: '费用采购', fields: ['合同月数', '月均费用', '预算科目', '本月费用', '采购发生月份', '采购发生金额', '是否物资采购'] },
  { title: '负责人及记录信息', fields: ['负责人', '创建人', '创建时间', '最后更新时间'] },
  // Document-recognition diagnostics: folded by default so business fields come first.
  { title: '识别复核信息', fields: ['AI提取结果', '人工已复核', '智能文档处理错误', '智能文档处理文件ID', '智能文档处理状态'], folded: true },
];
// Feishu column names stay as data keys; these are the plain-language labels shown to users.
const fieldLabels: Partial<Record<Field, string>> = {
  'AI提取结果': '自动识别结果', '智能文档处理错误': '识别错误', '智能文档处理文件ID': '识别文件编号', '智能文档处理状态': '识别状态',
};

function safeLink(value: string): string | undefined {
  try {
    const url = new URL(value);
    return ['http:', 'https:'].includes(url.protocol) && !url.username && !url.password ? url.href : undefined;
  } catch { return undefined; }
}

function display(value: unknown, link = false): React.ReactNode {
  if (value === null || value === undefined || value === '') return '未提供';
  if (typeof value === 'boolean') return value ? '是' : '否';
  if (typeof value === 'string' && link) {
    const href = safeLink(value);
    return href ? <a href={href} target="_blank" rel="noreferrer">打开链接</a> : '链接不可用';
  }
  if (typeof value === 'string' || typeof value === 'number') return String(value);
  if (Array.isArray(value)) return value.length ? value.map((item, index) => <div key={index}>{display(item, link)}</div>) : '未提供';
  if (typeof value === 'object') {
    if ('url' in value && typeof value.url === 'string') {
      const href = safeLink(value.url);
      return href ? <a href={href} target="_blank" rel="noreferrer">{'text' in value && typeof value.text === 'string' ? value.text : '打开链接'}</a> : '链接不可用';
    }
    if ('id' in value) return 'name' in value && typeof value.name === 'string' ? value.name : String(value.id);
    if ('name' in value || 'mime' in value || 'size' in value) return `${'name' in value && typeof value.name === 'string' && value.name ? value.name : '附件'}（待归档）`;
  }
  return '链接不可用';
}

export function ContractDetail({ id, onClose, onDenied }: { id: number; onClose: () => void; onDenied: (error: Error) => void }) {
  const state = useResource(useCallback(async (signal: AbortSignal) => {
    try { return await contractsApi.detail(id, signal); }
    catch (error) {
      if (!signal.aborted && error instanceof ApiError && [401, 403].includes(error.status)) { onDenied(error); onClose(); }
      throw error;
    }
  }, [id, onClose, onDenied]), { refreshOnPermissionsChanged: true });
  const data = state.data;
  return <Drawer open title="合同详情" onClose={onClose} size="large" destroyOnHidden>
    {!data ? <ResourceState error={state.error} reload={state.reload} /> : <div className="contract-detail">
      {data.missing_from_scan && <p>最近一次完整扫描未读取到此记录；保留上次成功数据。</p>}
      <p>上次成功读取（北京时间）：{data.last_success_at ? formatDateTime(data.last_success_at) : '未提供'}</p>
      <p>{canOpenOriginal(data.field_access, "source_entry_url") && data.source_entry_url && safeLink(data.source_entry_url) ? <a href={data.source_entry_url} target="_blank" rel="noreferrer">查看飞书来源</a> : '来源入口不可用，请联系来源管理员。'}</p>
      {!!data.attachments?.length && <Button size="small" onClick={state.reload}>刷新附件状态</Button>}
      {groups.map(group => {
        const fields = <dl>
          {group.fields.filter(field => canReadField(data.field_access, contractSourceKeys[field])).map(field => {
            const attachments = data.attachments?.filter(attachment => attachment.field === field) ?? [];
            const hasCurrentAttachments = attachments.some(attachment => attachment.current);
            const value = data.field_status[field]?.status === 'source_unavailable' ? '源字段未提供' : (['创建时间', '最后更新时间'].includes(field) && typeof data.values[field] === 'string' ? formatDateTime(data.values[field]) : display(data.values[field], ['申请编号', '双签合同附件', '合同附件（超链接）'].includes(field)));
            return <div key={field}><dt>{fieldLabels[field] ?? field}</dt><dd>{!hasCurrentAttachments && value}{attachments.length > 0 && <ContractAttachments contractId={id} attachments={attachments} reload={state.reload} onDenied={error => { onDenied(error); onClose(); }} />}</dd></div>;
          })}
        </dl>;
        return group.folded
          ? <Collapse key={group.title} items={[{ key: 'fields', label: group.title, children: fields }]} />
          : <section key={group.title}><h3>{group.title}</h3>{fields}</section>;
      })}
    </div>}
  </Drawer>;
}
