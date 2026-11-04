import { useCallback, useEffect, useState } from 'react';
import { Alert, Button, Checkbox, Form, Modal, Pagination, Select, Space, Table, Tag, Typography } from 'antd';
import { DateInput } from '@mmos/ui';
import { createIdempotencyKey } from '../../shared/api/idempotencyKey';
import { ApiError, type Schema } from '../projects/api';
import { useResource } from '../projects/useResource';
import { outputPersonTypeApi, type TypePreview } from './api';
import { useTypeMutation } from './useTypeMutation';

const kindLabels: Record<string, string> = { internal: '内部人员', external: '外部人员', unknown: '待核对' };
const reasonLabels: Record<string, string> = { IDENTITY_CONFLICT: '人员身份冲突', SOURCE_TYPE_CONFLICT: '来源类型冲突', TYPE_UNRESOLVED: '类型未识别', TYPE_DISABLED: '类型已停用', EXTERNAL_TYPE_UNRESOLVED: '外部类型未识别' };
type Filters = { project_id?: number; date_from?: string; date_to?: string };
export function OutputPersonTypeReclassification({ onClose, onDenied }: { onClose: () => void; onDenied: (error: Error) => void }) {
  const [filters, setFilters] = useState<Filters>({});
  const [query, setQuery] = useState({ search: '', offset: 0, limit: 20 });
  const options = useResource(useCallback((signal: AbortSignal) => outputPersonTypeApi.projects(query, signal), [query]));
  const [preview, setPreview] = useState<{ data: TypePreview; key: string }>();
  const [acknowledged, setAcknowledged] = useState(false);
  const [notice, setNotice] = useState<string>();
  const [now, setNow] = useState(Date.now);
  const clearPreview = useCallback(() => { setPreview(undefined); setAcknowledged(false); }, []);
  const mutation = useTypeMutation(onDenied, clearPreview);
  useEffect(() => {
    if (options.error instanceof ApiError && [401, 403, 404].includes(options.error.status)) onDenied(options.error);
  }, [options.error, onDenied]);
  useEffect(() => {
    const timer = window.setInterval(() => setNow(Date.now()), 1000);
    return () => window.clearInterval(timer);
  }, []);
  const change = (next: Partial<Filters>) => { setFilters(previous => ({ ...previous, ...next })); clearPreview(); setNotice(undefined); };
  const invalidDates = Boolean(filters.date_from && filters.date_to && filters.date_from > filters.date_to);
  const expired = Boolean(preview && new Date(preview.data.expires_at).getTime() <= now);
  const data = preview?.data;
  return <Modal open title="重新识别历史产出" width={980} onCancel={mutation.pending ? undefined : onClose} footer={<Button disabled={mutation.pending} onClick={onClose}>关闭</Button>}>
    <div className="output-type-reclassification">
      <Typography.Paragraph>仅处理所选项目当前产出来源中已入库的明细，可按工作日期限定。每次最多10000条，超过时请缩小日期范围；未入库的同步错误需重新同步源表处理。</Typography.Paragraph>
      <Form layout="vertical" disabled={mutation.pending}>
        <Form.Item label="选择项目" required><Select id="output-type-project" aria-label="选择项目" placeholder="搜索并选择一个有权查看产出的项目" value={filters.project_id} loading={options.loading} allowClear
          showSearch={{ filterOption: false, onSearch: search => setQuery({ ...query, search, offset: 0 }) }}
          options={options.data?.items.map(project => ({ value: project.id, label: `${project.code} · ${project.name}` })) ?? []}
          onChange={project_id => change({ project_id })} /></Form.Item>
        {options.error && <Alert type="error" title={options.error.message} action={<Button onClick={options.reload}>重试项目列表</Button>} />}
        {options.data && options.data.total > query.limit && <Pagination size="small" current={query.offset / query.limit + 1} pageSize={query.limit} total={options.data.total} showSizeChanger={false} onChange={page => setQuery({ ...query, offset: (page - 1) * query.limit })} />}
        <div className="output-type-dates"><Form.Item label="开始日期"><DateInput aria-label="开始日期" value={filters.date_from} onChange={date_from => change({ date_from: date_from ?? undefined })} /></Form.Item><Form.Item label="结束日期"><DateInput aria-label="结束日期" value={filters.date_to} onChange={date_to => change({ date_to: date_to ?? undefined })} /></Form.Item></div>
      </Form>
      {invalidDates && <Alert type="error" title="结束日期不能早于开始日期" />}
      {mutation.error && <Alert type="error" showIcon title={mutation.error.message} description={mutation.error instanceof ApiError && mutation.error.status === 409 ? '原预览已失效，请检查当前来源并重新生成预览。所选项目和日期已保留。' : undefined} />}
      {notice && <Alert type="success" showIcon title={notice} />}
      <Button disabled={!filters.project_id || invalidDates || mutation.pending} loading={mutation.pending} onClick={() => {
        const project_id = filters.project_id;
        if (!project_id || invalidDates) return;
        clearPreview(); setNotice(undefined);
        void mutation.run(() => outputPersonTypeApi.preview({ project_id, date_from: filters.date_from || null, date_to: filters.date_to || null }), next => {
          setNow(Date.now()); setPreview({ data: next, key: createIdempotencyKey() });
        });
      }}>{data ? '重新生成预览' : '生成预览'}</Button>
      {data && <section aria-label="重新识别预览" className="output-type-preview">
        <h3>{data.project_name} · 预览结果</h3>
        <Space wrap>{[`已检查 ${data.total_count}`, `变更 ${data.changed_count}`, `冲突 ${data.conflict_count}`, `未变 ${data.unchanged_count}`, `受影响周报 ${data.affected_report_count}`].map(label => <Tag key={label}>{label}</Tag>)}</Space>
        <Typography.Paragraph type="secondary">字典版本 {data.registry_version}。预览有效期30分钟，有效至 {new Date(data.expires_at).toLocaleString('zh-CN')}。{data.items_truncated ? '仅展示前100条明细，以上数量包含全部已检查记录。' : ''}</Typography.Paragraph>
        {expired && <Alert type="warning" showIcon title="预览已过期，请重新生成预览" />}
        <Table<Schema['OutputPersonTypePreviewItemOut']> size="small" rowKey="fact_id" scroll={{ x: 1000 }} dataSource={data.items} pagination={{ pageSize: 10, showSizeChanger: false }} columns={[
          { title: '日期', dataIndex: 'work_date', width: 105 }, { title: '姓名', dataIndex: 'person_name', width: 120 },
          { title: '来源人员类型', dataIndex: 'source_type', width: 130 }, { title: '来源外部类型', dataIndex: 'source_external_type', width: 130 },
          { title: '原分类', dataIndex: 'before_kind', width: 100, render: (kind: string) => kindLabels[kind] ?? kind },
          { title: '新分类 / 类型', width: 160, render: (_, row) => <>{kindLabels[row.after_kind] ?? row.after_kind}{row.type_name && ` / ${row.type_name}`}</> },
          { title: '处理说明', width: 210, render: (_, row) => row.reason ? reasonLabels[row.reason] ?? row.reason : row.can_apply ? '可应用；未变记录保留' : '冲突保留原记录' },
        ]} />
        <Alert type="info" showIcon title="冲突记录保留原记录，仅应用合法变更" description={`确认后将重新计算 ${data.affected_report_count} 份受影响周报，原计算结果会保留供追溯。不会修改飞书源表、人员主库或人工关联的外部人员。`} />
        <Checkbox checked={acknowledged} disabled={mutation.pending || expired} onChange={event => setAcknowledged(event.target.checked)}>我已核对变更、冲突及周报影响，确认应用合法变更并重算受影响周报</Checkbox>
        <Button type="primary" disabled={!acknowledged || data.changed_count === 0 || expired || mutation.pending} loading={mutation.pending} onClick={() => {
          if (!preview || !acknowledged || data.changed_count === 0 || new Date(data.expires_at).getTime() <= Date.now()) return;
          void mutation.run(() => outputPersonTypeApi.confirm(data.id, preview.key), result => {
            clearPreview(); setNotice(`已更新 ${result.updated_count} 条，保留 ${result.conflict_count} 条冲突，${result.affected_report_count} 份受影响周报将重新计算，原计算结果会保留供追溯。`);
          });
        }}>确认应用重新识别</Button>
      </section>}
    </div>
  </Modal>;
}
