import { Col, Form, Input, Row, Select } from "antd";
import { DateRangePicker } from "@mmos/ui";
import type { Dayjs } from "dayjs";
import type { RefObject } from "react";
import { safeLink } from "../projects/fieldDefinitions";
import { ControlledFileUpload } from "../../shared/components/ControlledFileUpload";

import { AcceptanceTaxFields } from "./AcceptanceTax";
import type { TaxFields } from "./validation";

export type AcceptanceFields = TaxFields & {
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
      <DateRangePicker allowEmpty={[true, true]} />
    </Form.Item></Col>
    <Col xs={24} md={12}><Form.Item name="quantity_description" label="验收数据量" required rules={[{ validator: (_, value: string | undefined) => {
      const quantity = value?.trim() ?? "";
      if (!quantity) return props.requireSubmit.current ? Promise.reject(new Error("请填写验收数据量")) : Promise.resolve();
      return quantity.length <= 2000 && /^(?:[0-9]+(?:\.[0-9]+)?|\.[0-9]+)$/.test(quantity) && /[1-9]/.test(quantity)
        ? Promise.resolve() : Promise.reject(new Error("验收数据量必须是大于 0 的数字"));
    } }]}>
      <Input inputMode="decimal" placeholder="请输入大于 0 的数字，可填写小数" maxLength={2000} />
    </Form.Item></Col>
    <Col xs={24} md={12}><Form.Item name="amount" label="验收金额" validateFirst rules={[
      { required: true, message: "请填写验收金额" },
      {
        validator: (_, value) => {
          const text = value == null ? "" : String(value).trim();
          if (!text) return Promise.resolve();
          return /^(?:0|[1-9]\d{0,11})(?:\.\d{1,2})?$/.test(text)
            ? Promise.resolve()
            : Promise.reject(new Error("金额须为零或正数，不支持前导零，最多 12 位整数和 2 位小数"));
        },
      },
    ]}>
      <Input inputMode="decimal" placeholder="可以为 0" suffix="元" />
    </Form.Item></Col>
    <Col span={24}><AcceptanceTaxFields layout="row" required={() => props.requireSubmit.current} /></Col>
    <Col span={24}><Form.Item label="验收依据截图" required extra="支持选择文件或粘贴截图（PNG、JPG、WEBP，不超过 2MB）">
      <ControlledFileUpload projectId={props.projectId} purpose="EVIDENCE" value={props.evidenceId} originalName={props.evidenceName} disabled={props.pending} defaultPasteTarget onChange={props.onEvidenceChange} onPendingChange={props.onEvidencePending} />
      {props.missingEvidence && props.evidenceId == null && <span role="alert" style={{ color: "var(--status-red-text)" }}>请上传验收截图</span>}
    </Form.Item></Col>
    <Col xs={24} md={12}><Form.Item label="验收单文件（选填）" extra="支持选择文件或点击粘贴区粘贴截图（图片 ≤2MB，文档 ≤20MB）">
      <ControlledFileUpload projectId={props.projectId} purpose="ACCEPTANCE" value={props.attachmentId} originalName={props.attachmentName} disabled={props.pending} onChange={props.onAttachmentChange} onPendingChange={props.onAttachmentPending} />
    </Form.Item></Col>
    <Col xs={24} md={12}><Form.Item name="acceptance_url" label="验收单链接（选填）" rules={[{ validator: (_, value: string | undefined) => !value?.trim() || safeLink(value.trim()) ? Promise.resolve() : Promise.reject(new Error("请填写有效的 HTTP(S) 链接")) }]}>
      <Input placeholder="选填" maxLength={2000} />
    </Form.Item></Col>
    <Col span={24}><Form.Item name="remarks" label="备注（选填）"><Input.TextArea placeholder="选填" autoSize={{ minRows: 2 }} /></Form.Item></Col>
  </Row>;
}
