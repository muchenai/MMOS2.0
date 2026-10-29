import { useEffect, useRef, useState } from "react";
import { Alert, Button, Checkbox, Modal, Space, Table, Typography } from "antd";
import { ObjectDetailPage } from "@mmos/ui";
import { api, ApiError, options, type Schema } from "./api";
import { PmoPmSelect } from "./PmoPmSelect";
import { RemoteSelect } from "./RemoteSelect";
import { ResourceState } from "./ResourceState";
import { useResource } from "./useResource";
import { historicalImportExample, readHistoricalImportFile } from "./historicalImportFile";
import { safeLink } from "./fieldDefinitions";

type Row = Schema["HistoricalProjectImportRow"];
const customerOptions: typeof options = async (kind, query, signal) => {
  const page = await options(kind, query, signal);
  return { ...page, items: page.items.map(row => ({ ...row, label: `${row.label}（ID ${row.id}）` })) };
};
export function HistoricalProjectImport({ navigate }: { navigate: (path: string) => void }) {
  const capability = useResource(api.historicalImportCapabilities, { refreshOnPermissionsChanged: true });
  const [rows, setRows] = useState<Row[]>([]);
  const [customerId, setCustomerId] = useState<number>();
  const [batchPm, setBatchPm] = useState<number>();
  const [preview, setPreview] = useState<Schema["HistoricalProjectImportPreviewOut"]>();
  const [created, setCreated] = useState<Schema["HistoricalProjectImportConfirmOut"]>();
  const [error, setError] = useState<string>();
  const [pendingPreview, setPendingPreview] = useState(false);
  const [readingFile, setReadingFile] = useState(false);
  const [fileName, setFileName] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [confirmOpen, setConfirmOpen] = useState(false);
  const [page, setPage] = useState(1);
  const revision = useRef(0);
  const fileRevision = useRef(0);
  const confirmation = useRef<{ token: string; key: string } | undefined>(undefined);
  const submitLock = useRef(false);
  const fileReadLock = useRef(false);
  const fileInput = useRef<HTMLInputElement>(null);
  const active = useRef(true);
  useEffect(() => {
    active.current = true;
    revision.current++; fileRevision.current++;
    return () => { active.current = false; };
  }, []);
  const editingLocked = readingFile || submitting;
  const selected = rows.filter(row => row.selected);
  const selectable = rows.filter(row => !row.hold_reason);
  const selectedEligible = selectable.filter(row => row.selected).length;
  const invalidLocal = selected.some(row => !row.pm_id || !!row.hold_reason);
  const invalidate = () => { revision.current++; setPreview(undefined); setPendingPreview(false); confirmation.current = undefined; setConfirmOpen(false); };
  const replaceRows = (next: Row[]) => { invalidate(); setRows(next); };
  const changeRows = (next: Row[]) => { if (!fileReadLock.current && !submitLock.current) replaceRows(next); };
  async function loadFile(file: File) {
    if (fileReadLock.current || submitLock.current) return;
    fileReadLock.current = true; setReadingFile(true); setFileName(file.name);
    invalidate(); setError(undefined);
    const version = ++fileRevision.current;
    try {
      const next = await readHistoricalImportFile(file);
      if (!active.current || version !== fileRevision.current || submitLock.current) return;
      replaceRows(next); setPage(1);
    } catch (cause) {
      if (active.current && version === fileRevision.current && !submitLock.current) { setRows([]); setFileName(""); setError(cause instanceof Error ? cause.message : "候选文件读取失败。"); }
    } finally {
      if (version === fileRevision.current) { fileReadLock.current = false; if (active.current) setReadingFile(false); }
    }
  }
  async function check() {
    if (!customerId || !rows.length || submitLock.current || fileReadLock.current || pendingPreview) return;
    invalidate(); const version = revision.current;
    setPendingPreview(true); setError(undefined);
    try {
      const response = await api.previewHistoricalImport({ customer_id: customerId, rows });
      if (!active.current || version !== revision.current) return;
      setPreview(response);
      if (response.confirmation_token) confirmation.current = { token: response.confirmation_token, key: crypto.randomUUID() };
    } catch (cause) {
      if (active.current && version === revision.current) setError(cause instanceof Error ? cause.message : "预检失败，请重试。");
    } finally { if (active.current && version === revision.current) setPendingPreview(false); }
  }
  async function confirm() {
    const attempt = confirmation.current;
    if (!attempt || invalidLocal || !selected.length || submitLock.current || fileReadLock.current || !capability.data?.allowed) return;
    const version = revision.current;
    const fileVersion = fileRevision.current;
    submitLock.current = true; setSubmitting(true); setError(undefined);
    try {
      const result = await api.confirmHistoricalImport({ confirmation_token: attempt.token, idempotency_key: attempt.key });
      if (!active.current || version !== revision.current || fileVersion !== fileRevision.current) return;
      setCreated(result);
      const completed = new Set(result.items.map(row => row.row_key));
      replaceRows(rows.map(row => completed.has(row.row_key) ? { ...row, selected: false } : row));
    } catch (cause) {
      if (!active.current || version !== revision.current || fileVersion !== fileRevision.current) return;
      if (cause instanceof ApiError && cause.status === 409) { invalidate(); setError("项目或人员资料已变化，请重新预检后确认导入。"); }
      else if (cause instanceof ApiError && [401, 403, 404].includes(cause.status)) { invalidate(); capability.deny(cause); }
      else { setError(`${cause instanceof Error ? cause.message : "确认结果未知。"} 可重试本次确认，系统会核对是否已完成。`); }
    } finally { submitLock.current = false; if (active.current) setSubmitting(false); }
  }
  if (!capability.data) return <ResourceState error={capability.error} reload={capability.reload} />;
  if (!capability.data.allowed) return <Alert type="warning" title="当前无权导入历史项目" />;
  const findings = new Map(preview?.rows.map(row => [row.row_key, row]));
  return <ObjectDetailPage title="历史项目导入" description="保留原项目编号，以进行中状态进入项目主库。先选择客户和 PM，再预检全部候选。" actions={<Button disabled={editingLocked} onClick={() => navigate("/projects")}>返回项目主库</Button>}>
    <Space orientation="vertical" size="large" style={{ width: "100%" }}>
      <Alert type="info" showIcon title="只上传项目候选 JSON" description="最多 500 条、1 MiB。暂缓原因会保留；每个所选项目都必须明确选择有效 PM。导入不补造立项、试标或报价审批记录。" />
      <Space wrap align="end">
        <div><label htmlFor="historical-customer">导入客户</label><div style={{ width: 280 }}><RemoteSelect id="historical-customer" kind="customers" loadOptions={customerOptions} value={customerId} disabled={editingLocked} onChange={value => { if (fileReadLock.current || submitLock.current) return; invalidate(); setCustomerId(value); }} /></div></div>
        <div><label htmlFor="historical-file">候选 JSON 文件</label><input ref={fileInput} hidden id="historical-file" type="file" accept=".json,application/json" disabled={editingLocked} onChange={event => { const file = event.target.files?.[0]; if (file) void loadFile(file); event.target.value = ""; }} /><Space wrap><Button aria-label="选择候选文件" loading={readingFile} disabled={editingLocked} onClick={() => fileInput.current?.click()}>选择候选文件</Button><Typography.Text type="secondary" role={readingFile ? "status" : undefined} style={{ maxWidth: 280, overflowWrap: "anywhere" }}>{readingFile ? `正在读取 ${fileName}，请稍候。` : fileName ? `已载入 ${fileName}` : "尚未选择候选文件"}</Typography.Text></Space></div>
        <Typography.Link download="historical-project-import.example.json" href={`data:application/json;charset=utf-8,${encodeURIComponent(historicalImportExample)}`}>下载 JSON 样例</Typography.Link>
      </Space>
      <Typography.Text type="secondary">先搜索“字节”定位客户，再明确选择客户记录；同名客户须核实 ID。PM 选项包含工号，请按真实人员选择。</Typography.Text>
      {error && <Alert type="error" showIcon title={error} />}
      {created && <Alert type="success" showIcon title={`已导入 ${created.created_count} 个项目${created.replayed ? "（已核对上次结果）" : ""}`} description={<Space wrap>{created.items.map(row => <Typography.Link key={row.row_key} href={`/projects/${row.project_id}`} onClick={event => { event.preventDefault(); navigate(`/projects/${row.project_id}`); }}>{row.project_code}</Typography.Link>)}</Space>} />}
      <Space wrap align="end">
        <div><label htmlFor="historical-batch-pm">批量选择 PM</label><div style={{ width: 260 }}><PmoPmSelect id="historical-batch-pm" value={batchPm} disabled={editingLocked} onChange={value => { if (!fileReadLock.current && !submitLock.current) setBatchPm(value); }} /></div></div>
        <Button disabled={editingLocked || !batchPm || !selected.length} onClick={() => changeRows(rows.map(row => row.selected ? { ...row, pm_id: batchPm ?? null } : row))}>应用到所选候选</Button>
        <Checkbox disabled={editingLocked || !selectable.length} checked={!!selectable.length && selectedEligible === selectable.length} indeterminate={selectedEligible > 0 && selectedEligible < selectable.length} onChange={event => changeRows(rows.map(row => ({ ...row, selected: event.target.checked && !row.hold_reason })))}>选择全部可处理候选</Checkbox>
      </Space>
      <Space wrap><Typography.Text>共 {rows.length} 条，已选 {selected.length} 条</Typography.Text>{preview && <Typography.Text>可导入 {preview.ready_count} 条，问题 {preview.blocked_count} 条</Typography.Text>}</Space>
      <Table<Row> rowKey="row_key" size="small" dataSource={rows} scroll={{ x: 1100 }} rowSelection={{ selectedRowKeys: selected.map(row => row.row_key), preserveSelectedRowKeys: true, getCheckboxProps: row => ({ disabled: editingLocked || !!row.hold_reason }), onChange: keys => changeRows(rows.map(row => ({ ...row, selected: keys.includes(row.row_key) }))) }} pagination={{ current: page, pageSize: 20, total: rows.length, showSizeChanger: false, onChange: setPage }} columns={[
        { title: "源行键", dataIndex: "row_key", width: 140 },
        { title: "原项目编号", dataIndex: "project_code", width: 150 },
        { title: "项目名称", dataIndex: "project_name", width: 220 },
        { title: "项目 PM", width: 250, render: (_, row) => <PmoPmSelect id={`historical-pm-${row.row_key}`} value={row.pm_id ?? undefined} initialLabel={findings.get(row.row_key)?.pm_label} disabled={editingLocked} onChange={value => changeRows(rows.map(item => item.row_key === row.row_key ? { ...item, pm_id: value ?? null } : item))} /> },
        { title: "来源", width: 150, render: (_, row) => safeLink(row.source_url) ? <Typography.Link href={row.source_url} target="_blank" rel="noreferrer">{row.source_label || "查看源记录"}</Typography.Link> : row.source_label || "—" },
        { title: "预检问题 / 暂缓原因", width: 250, render: (_, row) => <Space orientation="vertical">{Array.from(new Set([row.hold_reason, ...(findings.get(row.row_key)?.issues ?? [])])).filter(Boolean).map(issue => <Typography.Text type="danger" key={issue}>{issue}</Typography.Text>)}</Space> },
      ]} />
      <Space wrap><Button aria-label="预检" loading={pendingPreview} disabled={editingLocked || !customerId || !rows.length} onClick={() => void check()}>预检</Button><Button type="primary" disabled={editingLocked || !preview?.confirmation_token || invalidLocal || !selected.length} onClick={() => { if (!fileReadLock.current && !submitLock.current) setConfirmOpen(true); }}>确认导入</Button></Space>
      <Modal title="确认导入历史项目" open={confirmOpen} okText="导入所选项目" cancelText="返回检查" confirmLoading={submitting} cancelButtonProps={{ disabled: submitting }} closable={!submitting} mask={{ closable: !submitting }} onCancel={() => { if (!submitting) setConfirmOpen(false); }} onOk={() => void confirm()}>
        <Typography.Paragraph>将导入 {selected.length} 个项目，保留原编号，状态为进行中。所有所选候选必须同时通过复核。</Typography.Paragraph>
        {error && <Alert type="error" showIcon title={error} />}
      </Modal>
    </Space>
  </ObjectDetailPage>;
}
