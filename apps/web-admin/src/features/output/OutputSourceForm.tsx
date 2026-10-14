import { useEffect, useRef, useState } from "react";
import { Alert, Button, Descriptions, Form, Input, Popconfirm, Select, Space, Tag } from "antd";
import { ApiError } from "../projects/api";
import { outputApi, sourceStatus, type OutputConfig } from "./api";
export function OutputSourceSummary({ config }: { config: OutputConfig }) {
  return <Space orientation="vertical" style={{ width: "100%" }}><Descriptions size="small" column={1} items={[
    { key: "status", label: "来源状态", children: <Tag color={config.status === "CONFIGURED" ? "success" : config.status === "NEEDS_VALIDATION" ? "warning" : "default"}>{sourceStatus[config.status] || "未配置"}</Tag> },
    { key: "source", label: "产出来源", children: <span style={{ overflowWrap: "anywhere" }}>{config.kind === "FILE" ? config.file_name || "未选择文件" : config.table_url || "未配置"}</span> },
    { key: "validation", label: "最近校验", children: config.validated_at ? new Date(config.validated_at).toLocaleString() : "尚未校验" },
    { key: "present", label: "已有列", children: config.present_columns?.join("、") || "—" },
    { key: "missing", label: "缺失列", children: config.missing_columns?.join("、") || "—" },
  ]} />{Boolean(config.missing_columns?.length) && <Alert type="warning" showIcon title="来源已保存，部分字段缺失" description="缺失字段保持为空，不计为 0。可在来源中补齐后重新保存校验。" />}</Space>;
}
export function OutputSourceForm({ config, onSaved, onDenied }: { config: OutputConfig; onSaved: () => void; onDenied: (error: Error) => void }) {
  const [form] = Form.useForm();
  const kind = Form.useWatch("kind", form);
  const [pending, setPending] = useState(false);
  const [error, setError] = useState<Error>();
  const [filename, setFilename] = useState(config.file_name);
  const lock = useRef(false), active = useRef(true);
  useEffect(() => { active.current = true; return () => { active.current = false; }; }, []);
  const fail = (cause: unknown) => {
    if (!active.current) return;
    const failure = cause instanceof Error ? cause : new Error("请求失败，请重试");
    if (failure instanceof ApiError && [401, 403, 404].includes(failure.status)) { active.current = false; form.resetFields(); onDenied(failure); }
    else setError(failure);
  };
  const upload = async (file: File) => {
    if (lock.current || !config.can_edit || !active.current) return;
    if (!/\.(csv|xlsx)$/i.test(file.name)) { setError(new Error("产出文件仅支持 CSV、XLSX")); return; }
    lock.current = true; setPending(true); setError(undefined);
    try { const data = await outputApi.upload(config.project_id, file); if (active.current) { form.setFieldValue("file_id", data.file_id); setFilename(data.original_name); } }
    catch (cause) { fail(cause); }
    finally { lock.current = false; if (active.current) setPending(false); }
  };
  const save = async () => {
    if (lock.current || !config.can_edit || !active.current) return;
    lock.current = true; setPending(true); setError(undefined);
    try {
      const values = await form.validateFields();
      if (values.kind === "FILE" && !values.file_id) throw new Error("请选择 CSV 或 XLSX 文件");
      await outputApi.save(config.project_id, { version: config.version, kind: values.kind, table_url: values.kind === "FEISHU" ? values.table_url || "" : "", file_id: values.kind === "FILE" ? values.file_id : null, sheet_name: values.kind === "FILE" ? values.sheet_name || "" : "" });
      if (active.current) onSaved();
    } catch (cause) { if (!(cause && typeof cause === "object" && "errorFields" in cause)) fail(cause); }
    finally { lock.current = false; if (active.current) setPending(false); }
  };
  const disable = async () => {
    if (lock.current || !active.current || !config.can_edit) return;
    lock.current = true; setPending(true); setError(undefined);
    try { await outputApi.save(config.project_id, { version: config.version, kind: "FEISHU", table_url: "", file_id: null, sheet_name: "" }); if (active.current) onSaved(); }
    catch (cause) { fail(cause); }
    finally { lock.current = false; if (active.current) setPending(false); }
  };
  if (!config.can_edit) return <OutputSourceSummary config={config} />;
  return <Form form={form} layout="vertical" disabled={pending} initialValues={{ kind: config.kind || "FEISHU", table_url: config.table_url, file_id: config.file_id, sheet_name: config.sheet_name }}>
    <Form.Item name="kind" label="来源类型"><Select options={[{ value: "FEISHU", label: "飞书表格" }, { value: "FILE", label: "文件上传" }]} /></Form.Item>
    {kind !== "FILE" ? <Form.Item name="table_url" label="飞书产出表格链接" rules={[{ required: true, message: "请填写来源表格链接" }, { max: 2000 }, { validator: async (_, value: string) => {
      if (!value) return;
      let url: URL; try { url = new URL(value); } catch { throw new Error("请输入完整 HTTPS 链接"); }
      if (url.protocol !== "https:") throw new Error("请输入完整 HTTPS 链接");
      if (url.pathname.includes("/sheets/") && !url.searchParams.get("sheet")) throw new Error("电子表格链接必须包含 sheet 参数");
      if (url.pathname.includes("/base/") && !url.searchParams.get("view")) throw new Error("多维表格链接必须包含 view 参数");
    } }]}><Input placeholder="包含子表或视图的飞书表格 / Wiki 链接" /></Form.Item> : <>
      <Form.Item name="file_id" hidden><Input /></Form.Item>
      <label htmlFor={`output-file-${config.project_id}`}>产出文件</label>
      <input id={`output-file-${config.project_id}`} aria-label="上传产出文件" type="file" accept=".csv,.xlsx" disabled={pending} onChange={event => { const file = event.target.files?.[0]; if (file) void upload(file); event.target.value = ""; }} />
      {filename && <div style={{ overflowWrap: "anywhere", marginTop: 8 }}>{filename}</div>}
      <Form.Item name="sheet_name" label="Excel 工作表名称" extra="包含多个有数据的工作表时，必须指定名称；CSV 可留空。"><Input /></Form.Item>
    </>}
    {error && <Alert type="error" showIcon title={error.message} />}
    <Space style={{ marginTop: 16 }}><Button type="primary" loading={pending} onClick={() => void save()}>保存产出配置</Button>{!["UNCONFIGURED", "DISABLED"].includes(config.status) && <Popconfirm title="停用当前产出来源？" description="历史产出保留，后续任务不再使用此配置。" onConfirm={() => void disable()} disabled={pending}><Button danger disabled={pending}>停用来源</Button></Popconfirm>}</Space>
  </Form>;
}
