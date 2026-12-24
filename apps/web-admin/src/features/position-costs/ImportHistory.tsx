import { FilePreviewLink } from "../../shared/files/FilePreviewLink";
import { FileUploadButton } from "../../shared/components/FileUploadButton";
import { useCallback, useEffect, useRef, useState } from 'react';
import { Alert, App, Button, Input, Modal, Space, Table, Tabs } from 'antd';
import { ApiError, type Schema } from '../projects/api';
import { ResourceState } from '../projects/ResourceState';
import { useMutation, useResource } from '../projects/useResource';
import { positionCostApi } from './api';

type ImportResult = Schema['PositionCostImportOut'];
type Props = { onClose: () => void; onSaved: () => void; onDenied: (error: Error) => void };

function FileLinks({ original, submitted }: { original?: number | null; submitted?: number | null }) {
  return <Space wrap>
    {original && <FilePreviewLink fileId={original} label="原始文件" />}
    {submitted && <FilePreviewLink fileId={submitted} label="提交内容" />}
  </Space>;
}

function ArchiveHistory({ onDenied }: Pick<Props, 'onDenied'>) {
  const [offset, setOffset] = useState(0);
  const history = useResource(useCallback((signal: AbortSignal) => positionCostApi.archives({ offset, limit: 20 }, signal), [offset]), { refreshOnPermissionsChanged: true });
  useEffect(() => {
    if (history.error instanceof ApiError && [401, 403, 404].includes(history.error.status)) onDenied(history.error);
  }, [history.error, onDenied]);
  if (!history.data) return <ResourceState error={history.error} reload={history.reload} />;
  return <Table<Schema['PositionCostImportArchiveRow']>
    rowKey="id" dataSource={history.data.items} loading={history.loading} scroll={{ x: 600 }}
    pagination={{ current: offset / 20 + 1, pageSize: 20, total: history.data.total, showSizeChanger: false, onChange: page => setOffset((page - 1) * 20) }}
    columns={[
      { title: '原件', dataIndex: 'original_name', render: name => name ?? '纯文本导入' },
      { title: '提交时间', dataIndex: 'created_at', render: value => new Date(value).toLocaleString('zh-CN', { timeZone: 'Asia/Shanghai' }) },
      { title: '提交人', dataIndex: 'actor_name' },
      { title: '归档文件', render: (_, row) => <FileLinks original={row.original_file_id} submitted={row.submitted_file_id} /> },
    ]}
  />;
}

export function ImportHistory({ onClose, onSaved, onDenied }: Props) {
  const [tab, setTab] = useState('import');
  const [content, setContent] = useState('');
  const [preview, setPreview] = useState<ImportResult>();
  const [receipt, setReceipt] = useState<ImportResult>();
  const [selectedFile, setSelectedFile] = useState<File>();
  const [source, setSource] = useState<Schema['PositionCostImportFileOut']>();
  const [fileError, setFileError] = useState('');
  const [uploadError, setUploadError] = useState('');
  const [fileReading, setFileReading] = useState(false);
  const [uploading, setUploading] = useState(false);
  const picker = useRef<HTMLInputElement>(null);
  const revision = useRef(0);
  const selection = useRef(0);
  const active = useRef(true);
  useEffect(() => {
    active.current = true;
    return () => { active.current = false; };
  }, []);
  const mutation = useMutation(onDenied);
  const { message } = App.useApp();
  const changeContent = (value: string) => {
    revision.current++;
    setContent(value);
    setPreview(undefined);
    setReceipt(undefined);
  };
  function editText(value: string) {
    if (fileError) {
      // 只丢弃未通过校验或无法读取的原件；有效原件的上传失败仍须重试归档。
      selection.current++;
      setSelectedFile(undefined);
      setFileError('');
      if (picker.current) picker.current.value = '';
    }
    changeContent(value);
  }
  const currentSelection = (token: number) => active.current && token === selection.current;

  async function upload(file: File, token: number) {
    setUploading(true);
    setUploadError('');
    try {
      const result = await positionCostApi.upload(file);
      if (currentSelection(token)) setSource(result);
    } catch (cause) {
      if (!currentSelection(token)) return;
      const error = cause instanceof Error ? cause : new Error('原件上传失败，请重试');
      if (error instanceof ApiError && [401, 403, 404].includes(error.status)) onDenied(error);
      else setUploadError(error.message);
    } finally {
      if (currentSelection(token)) setUploading(false);
    }
  }

  async function chooseFile(file?: File) {
    const token = ++selection.current;
    changeContent('');
    setSelectedFile(file);
    setSource(undefined);
    setFileError('');
    setUploadError('');
    setFileReading(false);
    setUploading(false);
    if (!file) return;
    if (file.size > 1024 * 1024) { setFileError('CSV 文件不能超过 1 MiB'); return; }
    if (!file.name.toLowerCase().endsWith('.csv')) { setFileError('请选择 CSV 文件'); return; }
    setFileReading(true);
    try {
      const value = await file.text();
      if (!currentSelection(token)) return;
      setContent(value);
    } catch {
      if (currentSelection(token)) setFileError('文件读取失败，请重新选择');
      return;
    } finally {
      if (currentSelection(token)) setFileReading(false);
    }
    if (currentSelection(token)) await upload(file, token);
  }

  const tooLarge = new TextEncoder().encode(content).length > 1024 * 1024;
  const blocked = fileReading || uploading || Boolean(selectedFile && !source) || !content.trim() || tooLarge || Boolean(fileError);
  function run(apply: boolean) {
    if (blocked || (apply && !preview)) return;
    const token = revision.current;
    void mutation.run(() => positionCostApi.import({
      content, apply,
      ...(source ? { archive_id: source.archive_id } : {}),
      ...(apply && preview ? { preview_digest: preview.digest } : {}),
    }), result => {
      if (token !== revision.current) return;
      if (apply) {
        setReceipt(result);
        setPreview(undefined);
        void message.success(`导入完成：新增 ${result.created_count} 条，未变更 ${result.unchanged_count} 条，待补齐 ${result.missing_count} 条`);
        onSaved();
      } else setPreview(result);
    });
  }

  return <Modal open title="导入历史数据" onCancel={() => { if (!mutation.pending) onClose(); }} closable={!mutation.pending} keyboard={!mutation.pending} mask={{ closable: !mutation.pending }} footer={null} width={760} destroyOnHidden>
    <Tabs activeKey={tab} onChange={setTab} items={[
      { key: 'import', label: '导入 CSV', disabled: mutation.pending },
      { key: 'history', label: '导入记录', disabled: mutation.pending },
    ]} />
    <div hidden={tab !== 'import'}>
      <Space orientation="vertical" className="cost-import-fields">
        <label htmlFor="cost-csv-file">选择 CSV 文件（最大 1 MiB）</label>
        <FileUploadButton
          inputRef={picker}
          id="cost-csv-file"
          accept=".csv,text/csv"
          disabled={mutation.pending}
          fileName={selectedFile?.name}
          placeholder="支持 .csv 格式，最大 1 MiB"
          onClear={() => { void chooseFile(undefined); }}
          onFileChange={picked => { void chooseFile(picked); }}
        />
        {source && <span>已归档原件 {source.original_name}</span>}
        <label htmlFor="cost-csv-content">CSV内容</label>
        <Input.TextArea id="cost-csv-content" value={content} onChange={event => editText(event.target.value)} rows={9} disabled={mutation.pending || fileReading} />
        {fileReading && <span role="status">正在读取 CSV 文件…</span>}
        {uploading && <span role="status">正在归档原始文件…</span>}
        <span className="cost-note">CSV 表头：生效月份,岗位名称,日成本（元/人天）,小时成本展示值（元/小时）。历史缺失成本可留空；0 表示零成本。</span>
        {(fileError || tooLarge) && <Alert type="error" title={fileError || 'CSV内容不能超过 1 MiB'} description={fileError ? '可重新选择文件，或直接在 CSV内容 中粘贴文本后预览。' : undefined} />}
        {uploadError && <Alert type="error" title={uploadError} action={<Button disabled={uploading} onClick={() => { if (selectedFile) void upload(selectedFile, selection.current); }}>重试上传</Button>} />}
        {mutation.error && <Alert type="error" showIcon title={mutation.error.message} />}
        {preview && <Alert type="info" title={`共 ${preview.total_count} 条：新增 ${preview.created_count} 条，未变更 ${preview.unchanged_count} 条，待补齐 ${preview.missing_count} 条`} />}
        {receipt && <Alert type="success" title="导入回执" description={<Space orientation="vertical">
          <span>新增 {receipt.created_count} 条，未变更 {receipt.unchanged_count} 条，待补齐 {receipt.missing_count} 条</span>
          <FileLinks original={receipt.original_file_id} submitted={receipt.submitted_file_id} />
        </Space>} />}
        <Space wrap>
          <Button onClick={() => run(false)} loading={mutation.pending} disabled={blocked}>预览导入</Button>
          <Button type="primary" onClick={() => run(true)} loading={mutation.pending} disabled={blocked || !preview}>确认导入</Button>
          <Button onClick={onClose} disabled={mutation.pending}>{receipt ? '关闭' : '取消'}</Button>
        </Space>
      </Space>
    </div>
    {tab === 'history' && <ArchiveHistory onDenied={onDenied} />}
  </Modal>;
}
