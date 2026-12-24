import { useState } from "react";
import { Alert, Button, DatePicker, Form, Input, Modal, Table } from "antd";
import type { Dayjs } from "dayjs";
import { FileUploadButton } from "../../shared/components/FileUploadButton";
import { hrApi, type CandidateCopyInput, type CandidateCopyResult } from "./api";

type CopyForm = { json: string; arrival?: [Dayjs | null, Dayjs | null] | null };
const outcomes = { internal: "可导入", external: "兼职分流", review: "待核对", skip: "跳过" };
const links = {
  ready: "已核验", missing: "缺少招聘编号", duplicate: "招聘编号重复",
  incomplete: "招聘编号待核验", not_applicable: "—",
};

export function CandidateCopySupplement({ close, onApplied }: { close: () => void; onApplied: () => void }) {
  const [form] = Form.useForm<CopyForm>();
  const [payload, setPayload] = useState<CandidateCopyInput>();
  const [rows, setRows] = useState<CandidateCopyResult>([]);
  const [busy, setBusy] = useState(false);
  const [applied, setApplied] = useState(false);
  const [error, setError] = useState("");
  const [selectedFileName, setSelectedFileName] = useState("");

  function resetPreview() {
    setPayload(undefined);
    setRows([]);
    setApplied(false);
    setError("");
  }

  async function readFile(file: File) {
    resetPreview();
    setSelectedFileName(file.name);
    form.setFieldValue("json", "");
    if (file.size > 200000) {
      setError("请选择小于或等于 200 KB 的 JSON 文件。");
      return;
    }
    setBusy(true);
    try {
      form.setFieldValue("json", await file.text());
    } catch {
      setError("无法读取文件，请重试。");
    } finally {
      setBusy(false);
    }
  }

  async function submit(input: CandidateCopyInput) {
    if (busy) return;
    setBusy(true);
    setError("");
    try {
      const result = await hrApi.supplementCandidateCopy(input);
      setRows(result);
      setPayload(input);
      setApplied(input.apply ?? false);
      if (input.apply) onApplied();
    } catch {
      setError("导入请求失败，请检查文件格式、日期和操作权限。");
    } finally {
      setBusy(false);
    }
  }

  function preview({ json, arrival }: CopyForm) {
    const start = arrival?.[0];
    const end = arrival?.[1];
    if (!start || !end) {
      setError("请选择完整的到岗日期区间。");
      return;
    }
    try {
      const records: unknown = JSON.parse(json);
      if (!Array.isArray(records) || records.length < 1 || records.length > 200) {
        throw new Error();
      }
      // 确认时复用这次预检的记录和日期区间。
      void submit({
        records,
        apply: false,
        arrival_from: start.format("YYYY-MM-DD"),
        arrival_through: end.format("YYYY-MM-DD"),
      });
    } catch {
      setError("请输入包含 1 至 200 条脱敏记录的 JSON 数组。");
    }
  }

  return <Modal open title="从文件导入候选人" width={800} onCancel={close} footer={[
    <Button key="close" onClick={close}>关闭</Button>,
    <Button key="apply" type="primary" loading={busy}
      disabled={!payload || applied || !rows.some(row => row.outcome === "internal")}
      onClick={() => { if (payload) void submit({ ...payload, apply: true }); }}>确认导入</Button>,
  ]}>
    <Form<CopyForm> form={form} layout="vertical" onFinish={preview} disabled={busy}
      onValuesChange={resetPreview}>
      <Form.Item label="选择候选人文件（JSON）" extra="请使用脱敏文件。选择到岗日期后，先预览结果，再确认导入。" htmlFor="candidate-copy-file">
        <FileUploadButton
          id="candidate-copy-file"
          accept=".json,application/json"
          disabled={busy}
          fileName={selectedFileName}
          placeholder="支持 .json 文件，不超过 200 KB"
          onClear={() => {
            setSelectedFileName("");
            form.setFieldValue("json", "");
            resetPreview();
          }}
          onFileChange={(file, event) => {
            event.currentTarget.value = "";
            if (file) void readFile(file);
          }}
        />
      </Form.Item>
      <Form.Item name="json" label="文件内容（也可直接粘贴 JSON）" rules={[{ required: true }]}>
        <Input.TextArea rows={4} maxLength={200000} />
      </Form.Item>
      <Form.Item name="arrival" label="到岗日期区间" rules={[{ required: true }]}>
        <DatePicker.RangePicker />
      </Form.Item>
      <Button htmlType="submit" loading={busy}>预览</Button>
    </Form>
    {error && <Alert type="error" title={error} showIcon />}
    {payload && <Table<CandidateCopyResult[number]> rowKey="source_row" dataSource={rows}
      pagination={{ pageSize: 10, showSizeChanger: false }} columns={[
        { title: "来源记录", render: (_, row) => row.source_record_id || `第 ${row.source_row} 条` },
        { title: "导入结果", render: (_, row) => applied && row.outcome === "internal"
          ? row.created ? "已入库" : "已在库"
          : outcomes[row.outcome] },
        { title: "招聘编号核验", render: (_, row) => links[row.recruitment_link] },
        { title: "待核对原因", render: (_, row) => row.issue || "—" },
      ]} />}
  </Modal>;
}
