import { Col, DatePicker, Form, Input, Row, Select } from "antd";
import type { Dayjs } from "dayjs";
import type { RefObject } from "react";
import { safeLink } from "../projects/fieldDefinitions";
import { ControlledFileUpload } from "../../shared/components/ControlledFileUpload";
import "./acceptance-form.css";

export type AcceptanceFields = {
  acceptance_type?: "STAGE" | "FINAL";
  period?: [Dayjs | null, Dayjs | null];
  quantity_description?: string;
  amount?: string;
  acceptance_url?: string;
  remarks?: string;
};

type Props = {
  projectId: number;
  pending: boolean;
  requireSubmit: RefObject<boolean>;
  evidenceId: number | null;
  attachmentId: number | null;
  evidenceName?: string;
  attachmentName?: string;
  missingEvidence: boolean;
  onEvidenceChange: (id: number | null) => void;
  onAttachmentChange: (id: number | null) => void;
  onEvidencePending: (pending: boolean) => void;
  onAttachmentPending: (pending: boolean) => void;
};

export function AcceptanceFormFields(props: Props) {
  return <Row gutter={[16, 0]}>
    <Col xs={24} md={12}><Form.Item name="acceptance_type" label="验收类型" rules={[{ required: true, message: "请选择验收类型" }]}>
      <Select placeholder="阶段验收或最终验收" options={[{ value: "STAGE", label: "阶段验收" }, { value: "FINAL", label: "最终验收" }]} />
    </Form.Item></Col>
    <Col xs={24} md={12}><Form.Item name="period" label="本批数据起止时间" required rules={[{ validator: (_, value: AcceptanceFields["period"]) => !props.requireSubmit.current || (value?.[0]?.isValid() && value[1]?.isValid()) ? Promise.resolve() : Promise.reject(new Error("请填写本批数据起止时间")) }]}>
      <DatePicker.RangePicker classNames={{ popup: { root: "acceptance-period-popup" } }} style={{ width: "100%" }} placeholder={["开始日期", "结束日期"]} format="YYYY-MM-DD" allowEmpty={[true, true]} />
    </Form.Item></Col>
    <Col xs={24} md={12}><Form.Item name="quantity_description" label="验收数据量" required rules={[{ validator: (_, value: string | undefined) => !props.requireSubmit.current || value?.trim() ? Promise.resolve() : Promise.reject(new Error("请填写验收数据量")) }]}>
      <Input.TextArea placeholder="必填，例如：1000 条" autoSize={{ minRows: 1 }} maxLength={2000} />
    </Form.Item></Col>
    <Col xs={24} md={12}><Form.Item name="amount" label="验收金额" rules={[{ required: true, message: "请填写验收金额" }, { validator: (_, value) => /^(?:0|[1-9]\d{0,15})(?:\.\d{1,2})?$/.test(String(value)) ? Promise.resolve() : Promise.reject(new Error("金额须为零或正数，最多两位小数")) }]}>
      <Input inputMode="decimal" placeholder="可以为 0" suffix="元" />
    </Form.Item></Col>
    <Col span={24}><Form.Item label="验收依据截图" required extra="支持 PNG、JPG、WEBP，不超过 2MB">
      <ControlledFileUpload projectId={props.projectId} purpose="EVIDENCE" value={props.evidenceId} originalName={props.evidenceName} disabled={props.pending} onChange={props.onEvidenceChange} onPendingChange={props.onEvidencePending} />
      {props.missingEvidence && props.evidenceId == null && <span role="alert" style={{ color: "#cf1322" }}>请上传验收截图</span>}
    </Form.Item></Col>
    <Col xs={24} md={12}><Form.Item label="验收单文件（选填）">
      <ControlledFileUpload projectId={props.projectId} purpose="ACCEPTANCE" value={props.attachmentId} originalName={props.attachmentName} disabled={props.pending} onChange={props.onAttachmentChange} onPendingChange={props.onAttachmentPending} />
    </Form.Item></Col>
    <Col xs={24} md={12}><Form.Item name="acceptance_url" label="验收单链接（选填）" rules={[{ validator: (_, value: string | undefined) => !value?.trim() || safeLink(value.trim()) ? Promise.resolve() : Promise.reject(new Error("请填写有效的 HTTP(S) 链接")) }]}>
      <Input placeholder="选填" maxLength={2000} />
    </Form.Item></Col>
    <Col span={24}><Form.Item name="remarks" label="备注（选填）"><Input.TextArea placeholder="选填" autoSize={{ minRows: 2 }} /></Form.Item></Col>
  </Row>;
}
