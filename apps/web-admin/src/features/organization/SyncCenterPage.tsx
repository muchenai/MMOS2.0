import { useState } from "react";
import { Alert, Button, Descriptions, Input, Popconfirm, Space, Table, Tag, Typography } from "antd";
import { EntityListPage } from "@enterprise-erp/ui";
import { organizationApi, type Batch, type Preview } from "./api";

function parseRoots(value: string): Record<string, number> {
  const roots: Record<string, number> = {};
  for (const line of value.split(/\r?\n/).map((row) => row.trim()).filter(Boolean)) {
    const match = /^([^=\s]+)\s*=\s*([1-9]\d*)$/.exec(line);
    if (!match) throw new Error("每行请输入“飞书顶层部门 ID=ERP 公司 ID”。");
    roots[match[1]] = Number(match[2]);
  }
  if (!Object.keys(roots).length) throw new Error("请先填写至少一条公司根节点映射。");
  return roots;
}

export function SyncCenterPage() {
  const [roots, setRoots] = useState("");
  const [batchInput, setBatchInput] = useState("");
  const [positionInput, setPositionInput] = useState("");
  const [titleInput, setTitleInput] = useState("");
  const [preview, setPreview] = useState<Preview | null>(null);
  const [previewKind, setPreviewKind] = useState<"IMPORT" | "PUSH" | null>(null);
  const [importedBatchId, setImportedBatchId] = useState<number | null>(null);
  const [batch, setBatch] = useState<Batch | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  async function run(work: () => Promise<void>) {
    setBusy(true);
    setError("");
    setNotice("");
    try { await work(); }
    catch (cause) { setError(cause instanceof Error ? cause.message : "请求失败，请重试。"); }
    finally { setBusy(false); }
  }
  async function loadBatch(id: number) {
    const detail = await organizationApi.batch(id);
    setBatch(detail);
    setBatchInput(String(id));
  }
  const canExecute = preview?.status === "PREVIEWED";
  const hasFailed = batch?.items.some((item) => item.status === "FAILED") ?? false;
  const cutoverBatchId = importedBatchId ??
    (batch?.direction === "IMPORT" && batch.status === "APPLIED" ? batch.batch_id : null);
  return <EntityListPage
    title="组织同步中心"
    description="首次从飞书建立基线；核对后切换为 ERP 主数据。此后所有回写都先预览、再确认。"
  >
    <Space direction="vertical" size="large" style={{ width: "100%" }}>
      {error && <Alert type="error" showIcon title={error} />}
      {notice && <Alert type="success" showIcon title={notice} />}
      <section aria-label="首次导入">
        <Typography.Title level={4}>首次导入</Typography.Title>
        <Typography.Paragraph type="secondary">每行填写一个飞书顶层部门 ID 与 ERP 公司 ID，格式：od_xxx=1。执行前核对预览数量与冲突。</Typography.Paragraph>
        <Input.TextArea aria-label="公司根节点映射" value={roots} onChange={(event) => setRoots(event.target.value)} rows={3} placeholder="od_xxx=1" style={{ maxWidth: 560 }} />
        <div style={{ marginTop: 12 }}><Button disabled={busy} onClick={() => void run(async () => {
          const next = await organizationApi.previewImport(parseRoots(roots));
          setPreview(next); setPreviewKind("IMPORT"); setBatch(null); setImportedBatchId(null);
        })}>预览飞书导入</Button></div>
      </section>
      {cutoverBatchId !== null && <section aria-label="ERP 主数据切换">
        <Alert type="warning" showIcon title={`导入批次 ${cutoverBatchId} 已执行。请先核对部门、职位和抽样任职，再切换 ERP 主数据。`} />
        <Popconfirm title="已核对导入结果并切换 ERP 为唯一主数据？" onConfirm={() => void run(async () => {
          await organizationApi.cutover(cutoverBatchId);
          setNotice("已切换为 ERP 主数据。");
          setImportedBatchId(null);
          setBatch(null);
        })}><Button disabled={busy} style={{ marginTop: 12 }}>核对后切换 ERP 主数据</Button></Popconfirm>
      </section>}
      <section aria-label="ERP 回写">
        <Typography.Title level={4}>ERP 回写飞书</Typography.Title>
        <Button disabled={busy} onClick={() => void run(async () => {
          const next = await organizationApi.previewPush();
          setPreview(next); setPreviewKind("PUSH"); setBatch(null);
        })}>预览待同步变更</Button>
      </section>
      <section aria-label="关联已有飞书职务">
        <Typography.Title level={5}>关联已有飞书职务</Typography.Title>
        <Typography.Paragraph type="secondary">仅在回写提示职位需要映射时使用。先在飞书核对职务名称及唯一性，再填写 ERP 职位 ID 和飞书职务 ID；关联会记入审计，之后请重新预览同步。</Typography.Paragraph>
        <Space wrap>
          <Input aria-label="ERP 职位 ID" value={positionInput} onChange={(event) => setPositionInput(event.target.value)} placeholder="ERP 职位 ID" style={{ width: 150 }} />
          <Input aria-label="飞书职务 ID" value={titleInput} onChange={(event) => setTitleInput(event.target.value)} placeholder="飞书职务 ID" style={{ width: 200 }} />
          <Popconfirm title="确认已核对这两个 ID 与职务名称？" onConfirm={() => void run(async () => {
            await organizationApi.linkFeishuTitle(Number(positionInput), titleInput.trim());
            setNotice("飞书职务已关联，请重新预览待同步变更。");
            setPreview(null);
          })}>
            <Button disabled={busy || !/^[1-9]\d*$/.test(positionInput) || !titleInput.trim()}>核对后关联</Button>
          </Popconfirm>
        </Space>
      </section>
      {preview && <section aria-label="同步预览">
        <Typography.Title level={5}>批次 {preview.batch_id} · {previewKind === "IMPORT" ? "飞书导入" : "ERP 回写"}</Typography.Title>
        <Tag color={preview.status === "PREVIEWED" ? "blue" : "red"}>{preview.status}</Tag>
        <Descriptions size="small" column={2} items={Object.entries(preview.counts).map(([key, value]) => ({ key, label: key, children: value }))} />
        {preview.conflicts.length > 0 && <Table rowKey={(_, index) => String(index)} size="small" pagination={false} dataSource={preview.conflicts} columns={[{ title: "对象", dataIndex: "kind" }, { title: "原因", dataIndex: "code" }, { title: "严重度", dataIndex: "severity" }]} />}
        <Table rowKey={(_, index) => String(index)} size="small" dataSource={preview.items ?? []} scroll={{ x: 760 }}
          pagination={{ pageSize: 10, showSizeChanger: false }} columns={[
            { title: "类型", dataIndex: "kind" },
            { title: "飞书 ID", dataIndex: "external_id" },
            { title: "当前 ERP / 飞书值", dataIndex: "before", render: (value: object) => <pre>{JSON.stringify(value, null, 2)}</pre> },
            { title: "拟写入值", dataIndex: "after", render: (value: object) => <pre>{JSON.stringify(value, null, 2)}</pre> },
          ]} />
        <Space style={{ marginTop: 12 }}>
          <Popconfirm title={previewKind === "IMPORT" ? "确认执行首次导入？" : "确认将 ERP 变更写入飞书？"} onConfirm={() => void run(async () => {
            if (previewKind === "IMPORT") {
              await organizationApi.executeImport(preview.batch_id, preview.version);
              setImportedBatchId(preview.batch_id);
              setNotice(`导入批次 ${preview.batch_id} 已执行，请核对后再切换主数据。`);
            } else {
              await organizationApi.confirmPush(preview.batch_id, preview.version);
              setNotice(`回写批次 ${preview.batch_id} 已入队。`);
            }
            await loadBatch(preview.batch_id);
            setPreview(null);
          })}>
            <Button type="primary" disabled={!canExecute || busy}>确认{previewKind === "IMPORT" ? "导入" : "同步"}</Button>
          </Popconfirm>
        </Space>
      </section>}
      <section aria-label="批次查询">
        <Typography.Title level={4}>批次与对账</Typography.Title>
        <Space wrap>
          <Input aria-label="批次编号" value={batchInput} onChange={(event) => setBatchInput(event.target.value)} placeholder="批次编号" style={{ width: 150 }} />
          <Button disabled={busy || !/^\d+$/.test(batchInput)} onClick={() => void run(async () => loadBatch(Number(batchInput)))}>查看批次</Button>
          <Button disabled={busy} onClick={() => void run(async () => {
            const result = await organizationApi.reconcile();
            await loadBatch(result.batch_id);
          })}>运行对账</Button>
        </Space>
        {batch && <div style={{ marginTop: 16 }}>
          <Typography.Text>批次 {batch.batch_id} · {batch.direction} · {batch.status}</Typography.Text>
          <Table rowKey="id" size="small" pagination={false} dataSource={batch.items} scroll={{ x: 560 }} columns={[
            { title: "类型", dataIndex: "kind" }, { title: "ERP ID", dataIndex: "internal_id" },
            { title: "状态", dataIndex: "status" }, { title: "错误码", dataIndex: "error_code" },
            { title: "尝试次数", dataIndex: "attempt_count" },
            { title: "原值", dataIndex: "before", render: (value: object) => <pre>{JSON.stringify(value, null, 2)}</pre> },
            { title: "目标值", dataIndex: "after", render: (value: object) => <pre>{JSON.stringify(value, null, 2)}</pre> },
          ]} />
          <Button disabled={busy || !hasFailed} onClick={() => void run(async () => {
            await organizationApi.retry(batch.batch_id);
            await loadBatch(batch.batch_id);
          })}>重试失败项</Button>
          {batch.direction === "RECONCILE" && batch.status === "CONFLICT" &&
            <Button disabled={busy} onClick={() => void run(async () => {
              const next = await organizationApi.previewRepush(batch.batch_id);
              setPreview(next);
              setPreviewKind("PUSH");
              setBatch(null);
            })}>按 ERP 值重新推送预览</Button>}
        </div>}
      </section>
    </Space>
  </EntityListPage>;
}
